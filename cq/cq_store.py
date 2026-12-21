"""CQ 集受管存储（#150 / #154 / #157 / #181）：框架级、领域无关。

存储位置：`workspaces/<ontology_id>/cq_set.json`。导入的本体用工作区 id；
预置领域用领域名（首次访问时从包内 `cq_tests.json` 播种）。

同目录还有：
  - `cq_set.audit.jsonl`：追加式变更审计（#157，REST / MCP 写路径共用）；
  - `runs/<ts>.json`：回归执行历史（#156）；
  - `metrics.jsonl`：北极星事件（#156）。

边界：不认任何领域字段。写入按单一 schema 强制校验（#179/#180/#181）：
只允许 `regression{query, expect}` 断言；旧 `tool`+`params`、平铺
`query`/`expect`、`anchor_terms` / `priority` / `note` 一律 400；
题型 / 状态缺省补 unknown / unset，填错则报错并给出合法枚举。
写操作一律「先写集、再 append 审计」，保证两者在同一写路径内顺序完成。
"""

from __future__ import annotations

import functools
import hashlib
import json
import os
import threading
import uuid
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from rdflib import OWL, RDF

from api import workspaces
from cq import requirements
from cq import cq_fixtures
from cq.constants import (
    DECISION_KINDS,
    REVIEW_FIELDS,
    REVIEW_STATES,
    EXPECTED_TYPE_ALIASES,
    EXPECTED_TYPE_UNKNOWN,
    EXPECTED_TYPE_VALUES,
    REGRESSION_EXPECT_TYPES,
    STATUS_CONTRACT_VALUES,
    STATUS_UNSET,
)
from cq.graduation import graduation_view
from cq.training_log import validate_round_id
from reasoner.cq_locate import locate_cq
from ontology_plugin_sdk.cq import tbox

# #258：评审包里的中文口径；码本身仍原样落盘。
EXPECTED_TYPE_LABELS = {
    "retrieval": "检索类",
    "derived": "推导类",
    "counting": "计数类",
    "negative": "反例类",
    "unknown": "未分型",
}
DECISION_KIND_LABELS = {
    "semantic": "语义",
    "expectation": "预期",
    "priority": "优先级",
    "term": "术语",
    "scope": "范围",
}

# #258 / #261：目标题量的初版估算法——每个本体关键术语折算 0.5 题，最低 20 题。
# 这是待校准的内部参数，页面只用人话「按本体规模估算（可调）」；k 与下限只在
# 技术细节里出现，避免把未定稿参数当成结论展示。
TARGET_QUESTIONS_K = 0.5
TARGET_QUESTIONS_MIN = 20

FILE_NAME = "cq_set.json"
AUDIT_FILE = "cq_set.audit.jsonl"
RUNS_DIR = "runs"
METRICS_FILE = "metrics.jsonl"

# 宿主（api / mcp）启动时注册「当前本体身份」提供者：cq_store 不 import engine，
# 也不认领域；播种时调用一次拿指纹，运行期换领域后由宿主 lambda 再取当前引擎。
_FINGERPRINT_PROVIDER = None


def set_fingerprint_provider(provider) -> None:
    """注册当前本体的指纹提供者（返回 dict 或 None）；传 None 可清除。"""
    global _FINGERPRINT_PROVIDER
    _FINGERPRINT_PROVIDER = provider


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# #462：同一工作区的「读-改-写」必须串行，否则并发 upsert 会各自基于旧快照
# 回写，后写覆盖前写，返回值却仍是 ok。进程内 RLock 覆盖单进程部署（当前形态）；
# 多进程部署需再换文件锁或单写队列。可重入让 add/update/delete 能包住 save_set。
_LOCKS: dict[str, threading.RLock] = {}
_LOCKS_GUARD = threading.Lock()


@contextmanager
def ontology_lock(ontology_id: str):
    """按工作区串行化读-改-写（#462）；同线程可重入。"""
    key = str(ontology_id or "")
    with _LOCKS_GUARD:
        lock = _LOCKS.setdefault(key, threading.RLock())
    with lock:
        yield


def _serialized_write(fn):
    """把首参为 `ontology_id` 的写函数包进工作区锁（#462）。"""
    @functools.wraps(fn)
    def wrapper(ontology_id, *args, **kwargs):
        with ontology_lock(ontology_id):
            return fn(ontology_id, *args, **kwargs)
    return wrapper


def _tmp_path(path: Path) -> Path:
    """唯一临时文件名（#462）：固定 `.json.tmp` 在并发写时会互相截断。"""
    return path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")


def ontology_fingerprint(engine) -> dict:
    """本体身份指纹：名称 + `owl:Ontology` IRI。

    只做**身份**哈希，不做内容哈希——否则任何一次本体编辑都会把题集判成
    「来自另一个本体」，告警天天响。判等要的是「还是不是同一份本体」，
    不是「内容有没有变」。
    """
    path = getattr(engine, "onto_path", None)
    label = os.path.basename(str(path)) if path else ""
    base_iri = ""
    graph = getattr(engine, "g", None)
    if graph is not None:
        try:
            subject = next(graph.subjects(RDF.type, OWL.Ontology), None)
            if subject is not None:
                base_iri = str(subject)
        except Exception:  # noqa: BLE001 —— 指纹失败不该挡住读写
            base_iri = ""
    digest = hashlib.sha256(f"{label}\n{base_iri}".encode("utf-8")).hexdigest()
    return {"label": label, "base_iri": base_iri, "digest": digest}


def _current_ontology_fingerprint() -> dict | None:
    provider = _FINGERPRINT_PROVIDER
    if provider is None:
        return None
    try:
        value = provider()
    except Exception:  # noqa: BLE001
        return None
    return value if isinstance(value, dict) else None


def provenance_view(engine, seeded_from) -> dict:
    """题集来源对照：种它的本体 vs 现在加载的本体（#245）。

    `stale=True` 时页面必须告警、CQM 不可用；`known=False` 表示没有来源记录
    （人工导入 / 老数据），此时不误报，只是「无法判断」。
    """
    seeded = seeded_from if isinstance(seeded_from, dict) else None
    current = ontology_fingerprint(engine) if engine is not None else {
        "label": "", "base_iri": "", "digest": "",
    }
    seed_digest = str((seeded or {}).get("ontology_digest") or "")
    stale = bool(
        seed_digest and current.get("digest") and seed_digest != current["digest"]
    )
    return {
        "known": bool(seeded) and bool(seed_digest),
        "stale": stale,
        "seed_domain": (seeded or {}).get("domain"),
        "seed_ontology": (seeded or {}).get("ontology_label"),
        "seed_base_iri": (seeded or {}).get("ontology_base_iri"),
        "seeded_at": (seeded or {}).get("seeded_at"),
        "current_ontology": current.get("label"),
        "current_base_iri": current.get("base_iri"),
    }


def _versions(
    data: dict,
    *,
    default_schema: int = 1,
    default_content: int = 1,
) -> tuple[int, int]:
    """读 CQ 集的两个版本（#561）：格式版本与内容版本互不顶替。

    旧文件只有 `version`，按格式版本读；内容版本缺省为 1。格式升级只改
    `schema_version`，不连带把 `content_version` 抬高。
    """
    raw_schema = data.get("schema_version", data.get("version", default_schema))
    raw_content = data.get("content_version", default_content)
    try:
        schema_version = int(raw_schema)
    except (TypeError, ValueError):
        schema_version = default_schema
    try:
        content_version = int(raw_content)
    except (TypeError, ValueError):
        content_version = default_content
    return max(1, schema_version), max(1, content_version)


def versions_of(data: dict) -> tuple[int, int]:
    """公开读版本对（#561）：`(schema_version, content_version)`。

    `build_view` / 导出等只读消费方应走这里，避免各自写一份「用 version 兜底」
    而把格式版本误当内容版本。
    """
    return _versions(data if isinstance(data, dict) else {})


def empty_set() -> dict:
    # #561：#560 的语义分层落地——`schema_version` 是格式版本，`content_version`
    # 是内容版本；`version` 仅作为旧读侧兼容别名保留。
    return {
        "suite": "",
        "schema_version": 1,
        "content_version": 1,
        "version": 1,
        "cases": [],
    }


def set_path(ontology_id: str) -> Path:
    return workspaces.workspace_dir(ontology_id) / FILE_NAME


def audit_path(ontology_id: str) -> Path:
    return workspaces.workspace_dir(ontology_id) / AUDIT_FILE


def runs_dir(ontology_id: str, kind: str = "cq") -> Path:
    """回归历史目录；`kind` 区分 CQ 回归与判定结论（#407）。

    默认 `cq` 仍读 `runs/*.json`，不迁移旧数据；其它 kind 放
    `runs/<kind>/`。判定 run 与 CQ run 形状不同（逐条违规 vs 答案不符），
    混在同一层会让 `list_runs(limit=1)`、JUnit 导出、议程都读错。
    """
    base = workspaces.workspace_dir(ontology_id) / RUNS_DIR
    return base if kind == "cq" else base / kind


def metrics_path(ontology_id: str) -> Path:
    return workspaces.workspace_dir(ontology_id) / METRICS_FILE


def _read_json(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _summary(case: dict | None) -> dict | None:
    if not isinstance(case, dict):
        return None
    review = case.get("review") if isinstance(case.get("review"), dict) else None
    summary = {
        "id": case.get("id"),
        "cq": case.get("cq"),
        "expected_type": case.get("expected_type"),
        "status": case.get("status"),
        # #437：审计里能还原题目来源。
        "source_id": case.get("source_id"),
        # #245：删除时刻的毕业快照，留存率护栏只认这一份（见 graduated_snapshot）
        "graduated": graduated_snapshot(case),
    }
    if review:
        # #285：审核变化必须能在审计链上还原；by/at 一并保留，避免只看到状态。
        summary["review"] = {
            key: review.get(key)
            for key in ("required", "state", "by", "at")
            if review.get(key) is not None
        }
    return summary


def graduated_snapshot(case: dict) -> bool:
    """「这一刻是否已毕业」的审计快照（#245 毕业留存率专用）。

    **仅用于毕业留存率，不用于交付判定 / CQM / 列表。** 与 `cq.graduation`
    的 blockers 口径有意不同：审计只落集内字段，没有本次定位结果，所以这里
    用「已分型 + 有断言 + 上次评估通过 + 未归档」判定，不含锚点复核。
    交付与 CQM 一律走 `graduation.is_graduated`（#308），两者不要互相替代。
    """
    if not isinstance(case, dict):
        return False
    if _display_expected_type(case.get("expected_type")) == EXPECTED_TYPE_UNKNOWN:
        return False
    if _display_status(case.get("status")) == "archived":
        return False
    if _regression(case) is None:
        return False
    cache = case.get("coverage_cache") if isinstance(case.get("coverage_cache"), dict) else {}
    return str(cache.get("earl") or "") == "pass"


def _audit(
    ontology_id: str,
    action: str,
    *,
    actor_type: str = "human",
    actor: str = "web",
    case_id: str | None = None,
    before: dict | None = None,
    after: dict | None = None,
    round_id: str = "",
) -> None:
    round_id = validate_round_id(round_id)
    line = {
        "ts": _now(),
        "ontology_id": ontology_id,
        "actor_type": actor_type,
        "actor": actor,
        "action": action,
        "case_id": case_id,
        "before": before,
        "after": after,
    }
    # #446：轮次只在传了才写，旧审计行结构逐字节不变。
    if round_id:
        line["round_id"] = round_id
    path = audit_path(ontology_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(line, ensure_ascii=False) + "\n")


def record_audit(
    ontology_id: str,
    action: str,
    *,
    actor_type: str = "human",
    actor: str = "web",
    case_id: str | None = None,
    before: dict | None = None,
    after: dict | None = None,
    round_id: str = "",
) -> None:
    """公开的审计写入（#276）：本体工作区生命周期事件复用同一份格式。"""
    _audit(
        ontology_id, action, actor_type=actor_type, actor=actor,
        case_id=case_id, before=before, after=after, round_id=round_id,
    )


def short_id_for(index: int) -> str:
    """稳定短号（#289）：Q01、Q02…；排序变化不改，哈希只作机器字段。"""
    return f"Q{index:02d}" if index < 100 else f"Q{index}"


def _ensure_short_ids(cases: list) -> None:
    """给缺短号的题补稳定短号；已有短号一律保留（不因排序 / 删除重排）。"""
    used: set[str] = set()
    highest = 0
    for case in cases:
        if not isinstance(case, dict):
            continue
        current = str(case.get("short_id") or "").strip()
        if current.startswith("Q") and current[1:].isdigit():
            used.add(current)
            highest = max(highest, int(current[1:]))
    # 不复用已删除的号：新号总取最大号 + 1，避免评审引用撞车。
    next_number = highest + 1 if highest else 1
    for case in cases:
        if not isinstance(case, dict):
            continue
        if str(case.get("short_id") or "").strip():
            continue
        while short_id_for(next_number) in used:
            next_number += 1
        case["short_id"] = short_id_for(next_number)
        used.add(case["short_id"])
        next_number += 1


def _ensure_ids(cases: list) -> bool:
    """给缺少稳定 id 的 case 补 uuid；返回是否有改动（#154）。"""
    changed = False
    for case in cases:
        if isinstance(case, dict) and not str(case.get("id") or "").strip():
            case["id"] = uuid.uuid4().hex
            changed = True
    return changed


def _display_expected_type(value) -> str:
    """只读展示归一：历史 set / 任意旧值 → unknown（写入路径会拒绝，见 #181）。"""
    raw = str(value or "").strip()
    if raw in EXPECTED_TYPE_ALIASES:
        return EXPECTED_TYPE_ALIASES[raw]
    return raw if raw in EXPECTED_TYPE_VALUES else EXPECTED_TYPE_UNKNOWN


def _display_status(value) -> str:
    raw = str(value or "").strip()
    return raw if raw in STATUS_CONTRACT_VALUES else STATUS_UNSET


def assertion_summary(regression: dict | None) -> str:
    """把机器断言翻译成一句业务话（#210 读视图字段，不落盘）。

    只描述「应该看到什么」，不出现 SPARQL / 判分类型名；未识别时给诚实兜底。
    """
    if not isinstance(regression, dict) or not regression:
        return "还没有可自动验收的检查"
    expect = regression.get("expect")
    if isinstance(expect, bool):
        return f"应判定为「{'是' if expect else '否'}」"
    if isinstance(expect, int):
        return f"应正好查到 {expect} 条"
    if isinstance(expect, dict):
        kind = str(expect.get("type") or "")
        if kind == "boolean":
            value = expect.get("value", True)
            return f"应判定为「{'是' if value else '否'}」"
        if kind == "exists":
            value = expect.get("value", True)
            return f"应判定为「{'存在' if value else '不存在'}」"
        if kind == "count":
            return f"应正好查到 {int(expect.get('value') or 0)} 条"
        if kind in {"values", "set_exact"}:
            values = expect.get("values") or expect.get("set") or []
            joined = "、".join(str(item) for item in values)
            return f"结果应正好是：{joined or '（空）'}"
        if kind == "contains":
            values = expect.get("values") or expect.get("contains") or []
            joined = "、".join(str(item) for item in values)
            return f"结果应包含：{joined or '（空）'}"
    return "已有一条自动检查"


# CQ 题目的合法字段（#180/#181）：只保留真正被消费的字段。
# #569：公开为单一字段契约，写入侧（毕业题回写）必须复用，不再各维护一份。
CASE_FIELDS = frozenset({
    "id", "short_id", "cq", "expected_type", "status", "requirement",
    "regression", "rule", "coverage_cache",
    # #597：例类（positive / negative / boundary）；缺省回退题型 / 断言推断。
    "case_kind",
    # #285：审核门控字段；缺省 = 免审（存量题零影响）。
    "review",
    # #437：题目来源，指向顶层 sources[].id；缺省归入隐式 legacy。
    "source_id",
})

# #569：`build_view` 在事实字段之外附加的派生视图字段。它们可用于展示 /
# 毕业判定，但**不是**种子事实，写入前必须投影掉。
DERIVED_CASE_FIELDS = frozenset({
    "located", "answerable", "graduated", "blockers", "missing",
    "dispositions", "location", "assertion_summary", "source",
})


def public_case(case: dict) -> dict:
    """把任意题目对象投影为可写入种子的合法事实字段（#569）。"""
    return {key: value for key, value in case.items() if key in CASE_FIELDS}


def unknown_case_fields(case: dict) -> list[str]:
    """题目里不属于 `CASE_FIELDS` 的字段，升序返回。"""
    return sorted(key for key in case if key not in CASE_FIELDS)

# #437：CQ 集来源登记。sources[] 是顶层事实源，题目只存 source_id。
# kind 复用 advice/requirements.py 的值域，不另造枚举。
_SOURCE_FIELDS = {"id", "kind", "name", "ref", "registered_at", "actor", "note"}
SOURCE_KINDS = ("workspace", "manual", "review", "legacy")
LEGACY_SOURCE_ID = "legacy"
# 旧格式 / 死字段的定向报错，避免用户看到泛化的 "未知字段"。
_LEGACY_CASE_FIELDS = {
    "tool": "旧断言格式已移除：请改用 regression{query, expect}（#179）",
    "params": "旧断言格式已移除：请改用 regression{query, expect}（#179）",
    "expect": "断言必须放在 regression.expect，不能平铺在题目上（#179）",
    "query": "断言必须放在 regression.query，不能平铺在题目上（#179）",
    "anchor_terms": "anchor_terms 不再存进 CQ 集；定位由系统按题干自动计算（#180）",
    "priority": "priority 字段已移除（#180）",
    "note": "note 字段已移除；需要备注请写进题干或 requirement（#180）",
}


def _validate_expect(case_ref: str, expect) -> None:
    """校验回归期望（#181）：布尔 / 整数 / 枚举型 dict，非法值 fail-fast。"""
    if isinstance(expect, (bool, int)):
        return
    if not isinstance(expect, dict):
        raise ValueError(
            f"{case_ref}.regression.expect 必须是 bool / int / 对象，"
            f"实际为 {type(expect).__name__}"
        )
    kind = expect.get("type")
    if kind not in REGRESSION_EXPECT_TYPES:
        raise ValueError(
            f"{case_ref}.regression.expect.type 非法：{kind!r}；"
            f"合法值：{' / '.join(REGRESSION_EXPECT_TYPES)}"
        )
    if kind in {"values", "set_exact"}:
        values = expect.get("values", expect.get("set"))
        if not isinstance(values, list):
            raise ValueError(
                f"{case_ref}.regression.expect.{kind} 需要 values 数组"
            )
    elif kind == "contains":
        values = expect.get("values", expect.get("contains"))
        if not isinstance(values, list):
            raise ValueError(
                f"{case_ref}.regression.expect.contains 需要 values 数组"
            )
    elif kind == "count":
        if not isinstance(expect.get("value"), int) or isinstance(expect.get("value"), bool):
            raise ValueError(
                f"{case_ref}.regression.expect.value 必须是整数（count 判分）"
            )
    elif kind in {"boolean", "exists"}:
        value = expect.get("value", True)
        if not isinstance(value, bool):
            raise ValueError(
                f"{case_ref}.regression.expect.value 必须是布尔（{kind} 判分）"
            )


def _validate_regression(case_ref: str, regression) -> None:
    if regression is None:
        return
    if not isinstance(regression, dict):
        raise ValueError(f"{case_ref}.regression 必须是对象")
    extra = set(regression) - {"query", "expect"}
    if extra:
        raise ValueError(
            f"{case_ref}.regression 含未知字段：{', '.join(sorted(extra))}；"
            "只允许 query + expect（旧 tool/params 已移除，见 #179）"
        )
    if not str(regression.get("query") or "").strip():
        raise ValueError(f"{case_ref}.regression 缺少非空 query（只支持 SPARQL 断言）")
    if "expect" not in regression:
        raise ValueError(f"{case_ref}.regression 缺少 expect")
    _validate_expect(case_ref, regression["expect"])


def _validate_review(case_ref: str, review) -> None:
    """#285：`review` 整对象强校验；显式 null 也拒绝（缺省才是免审）。"""
    if not isinstance(review, dict):
        raise ValueError(
            f"{case_ref}.review 必须是对象（required / state / by / at / comment），"
            f"实际为 {type(review).__name__}；合法 state：{' / '.join(REVIEW_STATES)}"
        )
    extra = sorted(set(review) - set(REVIEW_FIELDS))
    if extra:
        raise ValueError(
            f"{case_ref}.review 含未知字段：{', '.join(extra)}；"
            f"允许：{', '.join(REVIEW_FIELDS)}"
        )
    required = review.get("required", False)
    if not isinstance(required, bool):
        raise ValueError(f"{case_ref}.review.required 必须是布尔值")
    state = review.get("state")
    if state is not None and state not in REVIEW_STATES:
        raise ValueError(
            f"{case_ref}.review.state 非法：{state!r}；"
            f"合法值：{' / '.join(REVIEW_STATES)}"
        )
    if required and not state:
        raise ValueError(
            f"{case_ref}.review 要求必审时必须给出 state；"
            f"合法值：{' / '.join(REVIEW_STATES)}"
        )
    for key in ("by", "at", "comment"):
        value = review.get(key)
        if value is None:
            # #306：comment 也是整对象强校验的一部分——显式 null 一律拒绝，
            # 缺省才是「没写意见」，避免把 null 当成空字符串型要求收进去。
            if key == "comment" and key in review:
                raise ValueError(f"{case_ref}.review.comment 不能为 null；不写意见请省略该字段")
            continue
        if not isinstance(value, str):
            raise ValueError(f"{case_ref}.review.{key} 必须是字符串")
    comment = review.get("comment")
    if isinstance(comment, str) and len(comment) > 2000:
        raise ValueError(f"{case_ref}.review.comment 过长（上限 2000 字）")


def _validate_sources(data: dict) -> None:
    """校验顶层 `sources[]`（#437）：未知字段 / 空 id / 重复 id / 非法 kind fail-fast。

    `sources` 缺失 = 当前行为（存量题集零影响）；显式 `[]` = 清空登记。
    `source_id` 指向不存在的来源不在这里拒绝——外部题集先导入、后补登记
    更符合实际流程，由 `build_view` 给出 `unknown_source_ids` 软提示。
    """
    sources = data.get("sources")
    if sources is None:
        return
    if not isinstance(sources, list):
        raise ValueError("sources 必须是数组")
    seen: set[str] = set()
    for index, source in enumerate(sources):
        ref = f"sources[{index}]"
        if not isinstance(source, dict):
            raise ValueError(f"{ref} 必须是对象")
        extra = set(source) - _SOURCE_FIELDS
        if extra:
            raise ValueError(
                f"{ref} 含未知字段：{', '.join(sorted(extra))}；"
                f"允许：{', '.join(sorted(_SOURCE_FIELDS))}"
            )
        source_id = str(source.get("id") or "").strip()
        if not source_id:
            raise ValueError(f"{ref}.id 不能为空")
        if source_id in seen:
            raise ValueError(f"sources 中 id 重复：{source_id}")
        seen.add(source_id)
        kind = str(source.get("kind") or "").strip()
        if kind and kind not in SOURCE_KINDS:
            raise ValueError(
                f"{ref}.kind 非法：{kind!r}；合法值：{' / '.join(SOURCE_KINDS)}"
            )
        if not str(source.get("name") or "").strip():
            raise ValueError(f"{ref}.name 不能为空")


def _source_view(source, source_id: str) -> dict:
    """来源展示视图：已登记用登记信息，缺省 / 未知来源给可读的占位名。"""
    if isinstance(source, dict):
        return {**source, "id": source_id}
    if source_id == LEGACY_SOURCE_ID:
        return {"id": LEGACY_SOURCE_ID, "kind": "legacy", "name": "未登记来源"}
    return {"id": source_id, "kind": "unknown", "name": f"未登记的来源：{source_id}"}


def _validate_case(index: int, case: dict) -> None:
    """写入前的 CQ schema 强制校验（#179/#180/#181），非法值不再静默兜底。"""
    ref = f"cases[{index}]"
    if not str(case.get("cq") or "").strip():
        raise ValueError(f"{ref} 缺少非空 cq 题干")
    for key in case:
        if key in _LEGACY_CASE_FIELDS:
            raise ValueError(f"{ref}.{key}：{_LEGACY_CASE_FIELDS[key]}")
        if key not in CASE_FIELDS:
            if key in DERIVED_CASE_FIELDS:
                raise ValueError(
                    f"{ref}.{key} 是派生视图字段，不是可写入种子的事实字段；"
                    "请运行 ontologyctl cq repair-seed 迁移存量种子"
                )
            raise ValueError(
                f"{ref}.{key} 不是 CQ 字段；允许：{', '.join(sorted(CASE_FIELDS))}"
            )
    expected_type = str(case.get("expected_type") or "").strip()
    if expected_type and expected_type not in EXPECTED_TYPE_VALUES:
        raise ValueError(
            f"{ref}.expected_type 非法：{expected_type!r}；"
            f"合法值：{' / '.join(EXPECTED_TYPE_VALUES)}"
        )
    case["expected_type"] = expected_type or EXPECTED_TYPE_UNKNOWN
    case_kind = str(case.get("case_kind") or "").strip()
    if case_kind:
        # #597：枚举只有一处来源（rules coverage 的矩阵列），这里不另造常量。
        from domains.rules_catalog import CASE_KINDS

        if case_kind not in CASE_KINDS:
            raise ValueError(
                f"{ref}.case_kind 非法：{case_kind!r}；"
                f"合法值：{' / '.join(CASE_KINDS)}"
            )
    else:
        # 缺省不注入默认值：存量题与「没写例类」的题零影响，由 coverage 推断。
        case.pop("case_kind", None)
    status = str(case.get("status") or "").strip()
    if status and status not in STATUS_CONTRACT_VALUES:
        raise ValueError(
            f"{ref}.status 非法：{status!r}；"
            f"合法值：{' / '.join(STATUS_CONTRACT_VALUES)}"
        )
    case["status"] = status or STATUS_UNSET
    if "source_id" in case:
        source_id = case.get("source_id")
        if source_id is not None and not isinstance(source_id, str):
            raise ValueError(f"{ref}.source_id 必须是字符串（sources[].id）")
        source_id = str(source_id or "").strip()
        if source_id:
            case["source_id"] = source_id
        else:
            case.pop("source_id", None)
    if "review" in case:
        _validate_review(ref, case["review"])
    _validate_regression(ref, case.get("regression"))


def _validate(data: dict) -> list:
    if not isinstance(data, dict):
        raise ValueError("CQ 集必须是 JSON 对象")
    _validate_sources(data)
    # #606：运行时夹具是顶层可选字段；显式 null 视为空，非法值 fail-fast。
    cq_fixtures.validate_fixtures(data.get("fixtures"))
    cases = data.get("cases")
    if not isinstance(cases, list):
        raise ValueError("CQ 集缺少 cases 数组")
    for index, case in enumerate(cases):
        if not isinstance(case, dict):
            raise ValueError(f"cases[{index}] 必须是对象")
        _validate_case(index, case)
    return cases


def _write_set(ontology_id: str, payload: dict) -> None:
    path = set_path(ontology_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = _tmp_path(path)
    try:
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    # #306：审核意见随题集落盘后沉淀为出题要求；失败不影响题集写入。
    try:
        requirements.collect_cases(ontology_id, payload.get("cases") or [])
    except Exception:  # noqa: BLE001 —— 要求收集是附加工件
        pass


def _review_blocking(case: dict) -> bool:
    """必审未过：`required=true` 且 state 不是 approved。"""
    review = case.get("review")
    if not isinstance(review, dict) or not review.get("required"):
        return False
    return str(review.get("state") or "none") != "approved"


# 处置动作（#332）：标签与效果由后端定义，前端只渲染与提交 action 码。
DISPOSITION_SPECS = (
    {
        "action": "approve_activate",
        "label": "审核通过并启用",
        "effect": "审核：审核已通过；状态：启用。",
    },
    {
        "action": "revise",
        "label": "修改",
        "effect": "审核：退回待审核；状态：草稿；并给智能体派一条修改待办。",
    },
    {
        "action": "reject",
        "label": "拒绝出队",
        "effect": "审核：已驳回；状态：草稿（保留可恢复，不隐藏题目）。",
    },
    {
        "action": "defer",
        "label": "暂缓",
        "effect": "审核 / 运营态不变；只记录一次暂缓，题留在原处。",
    },
)


def disposition_actions(case: dict) -> list[dict]:
    """当前题目可执行的处置动作 + 是否可点（#332）。

    可用性只按业务前置判断；具体写入仍在 `dispose_case` 里做原子校验。
    """
    review = case.get("review") if isinstance(case.get("review"), dict) else {}
    state = str(review.get("state") or "none")
    status = str(case.get("status") or "")
    results = []
    for spec in DISPOSITION_SPECS:
        action = spec["action"]
        if action == "approve_activate":
            available = not (status == "active" and state == "approved")
        elif action == "revise":
            available = status != "archived"
        elif action == "reject":
            available = not (status == "draft" and state == "rejected")
        else:
            available = True
        results.append({**spec, "available": available})
    return results


def _substantive_signature(case: dict) -> str:
    """#312：实质变更 = 题干或断言内容变化（标签 / 需求 / 题型不算）。"""
    regression = case.get("regression") if isinstance(case.get("regression"), dict) else {}
    payload = {
        "cq": str(case.get("cq") or ""),
        "query": str(regression.get("query") or ""),
        "expect": regression.get("expect"),
    }
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str)


def _apply_review_reset(previous: dict, cases: list[dict]) -> None:
    """#285 Q2 / #312：题干或断言变了 → 审核退回 pending，active 原子退回 draft。

    只比较 `cq` 与 `regression.query/expect`；改需求 / 题型 / 备注等元数据不重置。
    退回 draft 是「active + pending 非法」的唯一合法出口，避免双真相：
    审核重开与运营态降级必须在同一写入路径完成，不产生中间态。
    """
    prev_by_id = {
        str(case.get("id")): case
        for case in (previous.get("cases") or [])
        if isinstance(case, dict) and case.get("id")
    }
    for case in cases:
        prev = prev_by_id.get(str(case.get("id") or ""))
        review = case.get("review")
        if prev is None or not isinstance(review, dict):
            continue
        if not review.get("required") or str(review.get("state") or "") != "approved":
            continue
        if _substantive_signature(prev) == _substantive_signature(case):
            continue
        case["review"] = {**review, "state": "pending"}
        case["review"].pop("by", None)
        case["review"].pop("at", None)
        if str(case.get("status") or "") == "active":
            case["status"] = "draft"


def _review_gate(previous: dict, cases: list[dict]) -> None:
    """#285：只看写入 diff——结果里出现「active + 必审未过」就拒。

    存量已处于该状态的题不反复报错（祖父条款），避免历史数据一写就死锁；
    新翻成 active、或把 active 题改回 pending，都会被拦下。
    """
    prev_by_id = {
        str(case.get("id")): case
        for case in (previous.get("cases") or [])
        if isinstance(case, dict) and case.get("id")
    }
    blocking: list[dict] = []
    for case in cases:
        if str(case.get("status") or "") != "active" or not _review_blocking(case):
            continue
        prev = prev_by_id.get(str(case.get("id") or ""))
        if prev is not None and str(prev.get("status") or "") == "active" and _review_blocking(prev):
            continue  # 祖父：存量 active + 待审不因其它写入反复被拒
        review = case.get("review") or {}
        blocking.append({
            "id": str(case.get("id") or ""),
            "state": str(review.get("state") or "none"),
        })
    if not blocking:
        return
    total_pending = sum(1 for case in cases if _review_blocking(case))
    raise ReviewPendingError(blocking, total_pending)


@_serialized_write
def save_set(
    ontology_id: str,
    data: dict,
    *,
    mark_updated: bool = True,
    actor_type: str = "human",
    actor: str = "web",
    action: str = "save",
    case_id: str | None = None,
    before: dict | None = None,
    after: dict | None = None,
    round_id: str = "",
    seed_path: Path | None = None,
) -> dict:
    """校验骨架 + 补 id 后原子写，并追加审计。"""
    round_id = validate_round_id(round_id)
    validated = _validate(data)
    # 复制一份再改写（审核自动重置 / 补 id），不污染调用方传入的 dict。
    cases = [dict(item) for item in validated]
    _ensure_ids(cases)
    _ensure_short_ids(cases)
    previous = _read_json(set_path(ontology_id)) or {}
    if action != "import":
        _apply_review_reset(previous, cases)
    # seed 来自受版本管理的领域包，显式豁免；用户整集导入仍要过门（防后门）。
    if action != "seed":
        _review_gate(previous, cases)
    previous_schema, previous_content = _versions(previous)
    schema_version, content_version = _versions(
        data,
        default_schema=previous_schema if previous else 1,
        default_content=previous_content if previous else 1,
    )
    payload = {
        "suite": str(data.get("suite") or ""),
        "schema_version": schema_version,
        "content_version": content_version,
        # 旧读侧仍读 `version`：别名必须等于格式版本，不能承载内容版本。
        "version": schema_version,
        "cases": cases,
    }
    if mark_updated:
        payload["updated_at"] = _now()
    # #245：人工保存 / 单题增删改不携带来源时，沿用磁盘上已记的播种来源；
    # 整集导入视为新集，来源重置（无法证明它来自当前本体）。
    seeded_from = data.get("seeded_from")
    if (not isinstance(seeded_from, dict) or not seeded_from) and action != "import":
        stored = _read_json(set_path(ontology_id)) or {}
        seeded_from = stored.get("seeded_from")
    if isinstance(seeded_from, dict) and seeded_from:
        payload["seeded_from"] = seeded_from
    # #437：sources 与 seeded_from 同属顶层事实源。显式传了（含 []）就以传入
    # 为准；单题增删改未传则沿用磁盘；整集导入未传视为新集，来源重置。
    if "sources" in data:
        sources = data.get("sources") or []
    elif action == "import":
        sources = []
    else:
        sources = previous.get("sources") or []
    if isinstance(sources, list) and sources:
        payload["sources"] = sources
    # #606：fixtures 与 sources 同属顶层事实源。显式传了（含 []）就以传入
    # 为准；单题增删改未传则沿用磁盘；整集导入未传视为新集，夹具清空。
    seed_fixtures = (
        cq_fixtures.read_fixtures(seed_path) if seed_path is not None else []
    )
    if "fixtures" in data:
        fixtures = cq_fixtures.validate_fixtures(data.get("fixtures"))
        if seed_path is not None:
            fixtures = cq_fixtures.ensure_seed_consistent(
                seed_path, fixtures, source="题集",
            )
    elif action == "import":
        fixtures = []
        if seed_path is not None and seed_fixtures:
            fixtures = cq_fixtures.ensure_seed_consistent(
                seed_path, fixtures, source="导入的题集",
            )
    else:
        fixtures = cq_fixtures.validate_fixtures(previous.get("fixtures"))
        # #750：旧题集迁移/保存时，若盘上还没写 fixtures 而新种子已声明，
        # 以种子补齐；若两边都有声明则必须一致。
        if seed_path is not None:
            if not fixtures and seed_fixtures:
                fixtures = list(seed_fixtures)
            fixtures = cq_fixtures.ensure_seed_consistent(
                seed_path, fixtures, source="题集",
            )
    if fixtures:
        payload["fixtures"] = fixtures
    _write_set(ontology_id, payload)
    audit_after = after
    if audit_after is None and case_id is None:
        # #285：整集写入逐题记 after，避免只看到最后一题。
        audit_after = {"cases": [_summary(item) for item in cases]}
    _audit(
        ontology_id, action, actor_type=actor_type, actor=actor,
        case_id=case_id, before=before, after=audit_after, round_id=round_id,
    )
    return payload


class ReviewPendingError(ValueError):
    """必审未过却要把题翻成 active（#285）：结构化拒绝，前端按 code 定向提示。"""

    def __init__(self, blocking: list[dict], total_pending: int):
        self.blocking = blocking
        self.total_pending = total_pending
        super().__init__(f"有 {total_pending} 道题还没有审核结论，不能翻成启用")

    def payload(self) -> dict:
        return {
            "code": "review_pending",
            "message": str(self),
            "blocking": self.blocking,
            "total_pending": self.total_pending,
        }


class SeedFormatError(ValueError):
    """领域包种子 `cq_tests.json` 不符合当前 schema（#275）。

    单独成类是为了让 API 能把它转成 **422 + 可操作文案**，而不是裸 500；
    同时保留 ValueError 兼容既有调用方。
    """


def validate_set_payload(data: dict) -> dict:
    """只校验、不写盘；供播种路径与 `domain install` 复用（#275）。"""
    cases = _validate(data)
    schema_version, content_version = _versions(data)
    payload = {
        "suite": str(data.get("suite") or ""),
        "schema_version": schema_version,
        "content_version": content_version,
        "version": schema_version,
        "cases": cases,
    }
    fixtures = cq_fixtures.validate_fixtures(data.get("fixtures"))
    if fixtures:
        payload["fixtures"] = fixtures
    return payload


def repair_seed(data: dict) -> tuple[dict, dict[str, list[str]]]:
    """把存量污染种子迁移为事实字段（#569），返回 `(修复后, 每题被删字段)`。

    只删除**已知派生视图字段**（`DERIVED_CASE_FIELDS`）；遇到其他未知字段
    不擅自丢弃，直接报错要求人工确认——静默丢字段会让用户误以为成果已固化。
    """
    if not isinstance(data, dict):
        raise ValueError("CQ 集必须是 JSON 对象")
    cases = data.get("cases")
    if not isinstance(cases, list):
        raise ValueError("CQ 集缺少 cases 数组")
    removed: dict[str, list[str]] = {}
    projected: list[dict] = []
    for index, case in enumerate(cases):
        if not isinstance(case, dict):
            raise ValueError(f"cases[{index}] 必须是对象")
        extra = unknown_case_fields(case)
        if extra:
            not_derived = [key for key in extra if key not in DERIVED_CASE_FIELDS]
            if not_derived:
                ref = str(case.get("id") or f"cases[{index}]")
                raise ValueError(
                    f"{ref} 含非派生未知字段（不会自动删除）："
                    f"{', '.join(not_derived)}；请人工确认后处理"
                )
            removed[str(case.get("id") or f"cases[{index}]")] = extra
        projected.append(public_case(case))
    repaired = {**data, "cases": projected}
    # 用同一套校验确认迁移结果合法；校验会补齐 expected_type / status 默认值。
    repaired["cases"] = validate_set_payload(repaired)["cases"]
    return repaired, removed


def repair_seed_file(
    path: str | os.PathLike,
    *,
    dry_run: bool = False,
) -> dict:
    """迁移磁盘上的存量污染种子；`dry_run` 只报告不改文件（#569）。"""
    target = Path(path)
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"读取种子失败：{target}：{exc}") from exc
    repaired, removed = repair_seed(raw)
    if removed and not dry_run:
        tmp = target.with_suffix(target.suffix + ".tmp")
        try:
            tmp.write_text(
                json.dumps(repaired, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            os.replace(tmp, target)
        finally:
            tmp.unlink(missing_ok=True)
    return {
        "path": str(target),
        "changed": bool(removed),
        "dry_run": bool(dry_run),
        "removed": removed,
    }


def get_set(ontology_id: str, seed_path: Path | None = None) -> dict:
    """读当前集；工作区内没有时从领域包 `cq_tests.json` 播种（#245 带来源）。

    种子非法（例如 #179 之前的 `tool` + `params` 旧格式）时抛 `SeedFormatError`，
    **不写半截文件**；API 层负责把它转成 422 并说明怎么修。
    """
    stored = _read_json(set_path(ontology_id))
    if stored is not None:
        return stored
    seeded = _read_json(seed_path) if seed_path is not None else None
    if seeded is not None:
        seeded = dict(seeded)
        schema_version, content_version = _versions(seeded)
        seeded["schema_version"] = schema_version
        seeded["content_version"] = content_version
        # 兼容旧读侧：`version` 仍是格式版本别名。
        seeded["version"] = schema_version
        fingerprint = _current_ontology_fingerprint() or {}
        seeded["seeded_from"] = {
            "domain": ontology_id,
            "seed_version": schema_version,
            "seeded_at": _now(),
            # 宿主未注册提供者（例如纯 cq 模块单测）时留空 → 只记「不知道来源」
            "ontology_label": fingerprint.get("label", ""),
            "ontology_base_iri": fingerprint.get("base_iri", ""),
            "ontology_digest": fingerprint.get("digest", ""),
        }
        try:
            save_set(
                ontology_id, seeded, mark_updated=False,
                actor_type="system", actor="system", action="seed",
                seed_path=seed_path,
            )
        except ValueError as exc:
            raise SeedFormatError(
                f"当前领域的题库种子不符合当前格式（{seed_path}）：{exc}。"
                "若提示派生视图字段，运行 ontologyctl cq repair-seed --domain <name> 迁移；"
                "否则请用新版 cq_tests.json 覆盖该文件，或重新安装领域包。"
            ) from exc
        return seeded
    return empty_set()


def read_set(ontology_id: str, seed_path: Path | None = None) -> dict:
    """纯读：不播种、不写盘；没有存储时回落到 seed 内容或空集。

    与 `get_set` 的区别只有一个：首次访问**不会**把 seed 写进工作区。
    「题干提及覆盖」等只读分析用它，保证读接口零写入。
    """
    stored = _read_json(set_path(ontology_id))
    if stored is not None:
        return stored
    seeded = _read_json(seed_path) if seed_path is not None else None
    return seeded if seeded is not None else empty_set()


def identity_for(domain_name: str, seed_path: Path | None = None) -> tuple[str, Path | None]:
    """REST 与 MCP 共用的 CQ 身份解析（#164）。

    导入态优先用当前工作区 id（与网页一致）；预置领域用领域名，并把包内
    `cq_tests.json` 作为首次播种来源。
    """
    current = workspaces.get_current()
    if current and current.get("mode") == "imported":
        workspace_id = str(current.get("current_id") or "")
        if workspace_id and workspaces.meta_path(workspace_id).is_file():
            return workspace_id, None
    if seed_path is not None and not Path(seed_path).is_file():
        seed_path = None
    return domain_name, seed_path


def read_audit(
    ontology_id: str,
    *,
    limit: int = 50,
    offset: int = 0,
    case_id: str | None = None,
) -> list[dict]:
    """按时间倒序读取审计（#165）；坏行跳过，不阻断整个面板。"""
    path = audit_path(ontology_id)
    if not path.is_file():
        return []
    entries: list[dict] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if not isinstance(item, dict):
            continue
        if case_id and str(item.get("case_id") or "") != case_id:
            continue
        entries.append(item)
    entries.reverse()
    return entries[offset:offset + max(0, limit)]


@_serialized_write
def import_set(
    ontology_id: str,
    raw: bytes,
    *,
    actor_type: str = "human",
    actor: str = "web",
    round_id: str = "",
    seed_path: Path | None = None,
) -> dict:
    """整集导入：校验后按原字节写入（无缺 id 时导出可逐字还原）。"""
    round_id = validate_round_id(round_id)
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise ValueError(f"CQ 集不是合法 UTF-8 JSON：{exc}")
    cases = _validate(data)
    if seed_path is not None:
        cq_fixtures.ensure_seed_consistent(
            seed_path, data.get("fixtures"), source="导入的题集",
        )
    missing_ids = _ensure_ids(cases)
    if missing_ids:
        data["cases"] = cases
        saved = save_set(
            ontology_id, data, actor_type=actor_type, actor=actor,
            action="import", after={"cases": len(cases)}, round_id=round_id,
            seed_path=seed_path,
        )
        return saved
    # 直写字节分支此前绕过了 save_set 的门（#285）；补上 diff 门。
    _review_gate(_read_json(set_path(ontology_id)) or {}, cases)
    path = set_path(ontology_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = _tmp_path(path)
    try:
        tmp.write_bytes(raw)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    # #306：整集导入的直写分支同样收集审核意见。
    try:
        requirements.collect_cases(ontology_id, cases)
    except Exception:  # noqa: BLE001 —— 要求收集是附加工件
        pass
    _audit(
        ontology_id, "import", actor_type=actor_type, actor=actor,
        after={"cases": len(cases)}, round_id=round_id,
    )
    return data


def export_text(ontology_id: str, seed_path: Path | None = None) -> str:
    path = set_path(ontology_id)
    if path.is_file():
        return path.read_text(encoding="utf-8")
    seed = _read_json(seed_path) if seed_path is not None else None
    if seed is not None:
        return json.dumps(seed, ensure_ascii=False, indent=2)
    return json.dumps(empty_set(), ensure_ascii=False, indent=2)


# ---------------- 单题 CRUD（#154） ----------------


def _find(cases: list, case_id: str) -> int:
    for index, case in enumerate(cases):
        if isinstance(case, dict) and str(case.get("id") or "") == case_id:
            return index
    raise ValueError(f"题目不存在：{case_id}")


@_serialized_write
def add_case(
    ontology_id: str,
    case: dict,
    *,
    actor_type: str = "human",
    actor: str = "web",
    round_id: str = "",
) -> dict:
    if not isinstance(case, dict):
        raise ValueError("题目必须是对象")
    data = get_set(ontology_id)
    cases = data.setdefault("cases", [])
    item = dict(case)
    item["id"] = str(item.get("id") or uuid.uuid4().hex)
    if not str(item.get("cq") or "").strip():
        raise ValueError("题目缺少非空 cq 题干")
    cases.append(item)
    saved = save_set(
        ontology_id, data, actor_type=actor_type, actor=actor,
        action="add", case_id=item["id"], after=_summary(item),
        round_id=round_id,
    )
    # 返回真正落盘的那份（含服务端补的 short_id）。
    return next(
        (case for case in saved.get("cases") or [] if case.get("id") == item["id"]),
        item,
    )


@_serialized_write
def update_case(
    ontology_id: str,
    case_id: str,
    patch: dict,
    *,
    actor_type: str = "human",
    actor: str = "web",
    round_id: str = "",
) -> dict:
    if not isinstance(patch, dict):
        raise ValueError("patch 必须是对象")
    data = get_set(ontology_id)
    cases = data.get("cases") or []
    index = _find(cases, case_id)
    before = _summary(cases[index])
    item = {**cases[index], **patch, "id": case_id}
    # #285：review 禁止单键 patch 丢字段——浅合并会丢 required → fail-open。
    if "review" in patch:
        base_review = cases[index].get("review")
        patch_review = patch.get("review")
        if isinstance(base_review, dict) and isinstance(patch_review, dict):
            item["review"] = {**base_review, **patch_review}
    if not str(item.get("cq") or "").strip():
        raise ValueError("题目缺少非空 cq 题干")
    cases[index] = item
    saved = save_set(
        ontology_id, data, actor_type=actor_type, actor=actor,
        action="update", case_id=case_id, before=before, after=_summary(item),
        round_id=round_id,
    )
    # 审核自动重置可能同时改 status/review：返回真正落盘的那份。
    return next(
        (case for case in saved.get("cases") or [] if case.get("id") == case_id),
        item,
    )


@_serialized_write
def delete_case(
    ontology_id: str,
    case_id: str,
    *,
    actor_type: str = "human",
    actor: str = "web",
    round_id: str = "",
) -> dict:
    data = get_set(ontology_id)
    cases = data.get("cases") or []
    index = _find(cases, case_id)
    before = _summary(cases[index])
    removed = cases.pop(index)
    save_set(
        ontology_id, data, actor_type=actor_type, actor=actor,
        action="delete", case_id=case_id, before=before,
        round_id=round_id,
    )
    return removed


# ---------------- 回归历史 / 指标（#156） ----------------


def save_run(ontology_id: str, run: dict, kind: str = "cq") -> Path:
    directory = runs_dir(ontology_id, kind)
    directory.mkdir(parents=True, exist_ok=True)
    stamp = run.get("ran_at") or _now()
    name = str(run.get("run_id") or stamp.replace(":", "").replace("+", "_").replace(".", "-"))
    path = directory / f"{name}.json"
    if path.exists():
        # 同一秒重跑不覆盖：追加短后缀，保证「同一批数据重判生成两条可对照的 run」
        path = directory / f"{name}-{uuid.uuid4().hex[:6]}.json"
    path.write_text(json.dumps(run, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def list_runs(
    ontology_id: str, limit: int = 20, kind: str = "cq", round_id: str = "",
) -> list[dict]:
    """回归历史（新到旧）；#467 传 round_id 时只返回该轮的 run。"""
    directory = runs_dir(ontology_id, kind)
    if not directory.is_dir():
        return []
    runs = []
    for path in sorted(directory.glob("*.json"), reverse=True):
        data = _read_json(path)
        if not data:
            continue
        if round_id and str(data.get("round_id") or "") != round_id:
            continue
        runs.append(data)
        if len(runs) >= limit:
            break
    return runs


def record_metric(
    ontology_id: str, event: str, payload: dict, *, round_id: str = "",
) -> None:
    path = metrics_path(ontology_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    line = {
        "ts": _now(),
        "event": event,
        "ontology_id": ontology_id,
        **payload,
    }
    # #467：度量事件能归轮的就归轮（如回归结果）；无轮度量保持旧结构。
    if round_id:
        line["round_id"] = str(round_id)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(line, ensure_ascii=False) + "\n")


def read_metrics(ontology_id: str) -> list[dict]:
    """按行读 metrics.jsonl（坏行跳过）；护栏聚合与脚本共用同一读取口径。"""
    path = metrics_path(ontology_id)
    if not path.is_file():
        return []
    events: list[dict] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if isinstance(item, dict):
            events.append(item)
    return events


@_serialized_write
def record_run_cache(ontology_id: str, run: dict) -> dict:
    """把本次回归结论写回每题 coverage_cache，让 coverage_real 反映真实结果。"""
    data = get_set(ontology_id)
    by_id = {item.get("id"): item for item in run.get("cases", [])}
    for case in data.get("cases", []):
        result = by_id.get(case.get("id"))
        if not result:
            continue
        case["coverage_cache"] = {
            "conclusion": 1 if result.get("state") == "pass" else 0,
            "earl": result.get("state"),
            "ran_at": run.get("ran_at"),
            # #467：缓存标明来自哪一轮；按轮覆盖从 runs/<round> 回看，不覆盖写历史。
            "round_id": str(run.get("round_id") or ""),
        }
    save_set(
        ontology_id, data, actor_type="system", actor="system", action="save",
        after={"run": run.get("ran_at")},
        # #454：写回覆盖率也是本轮产生的审计行，轮次号随 run 透传；
        # run 无轮次号时传空串，validate_round_id("") 原样返回，行为不变。
        round_id=str(run.get("round_id") or ""),
    )
    return data


# ---------------- 概览 / 导出（#150 / #158） ----------------


def _regression(case: dict) -> dict | None:
    """新格式 `regression{}`、SPARQL `query/expect` 与旧平铺 tool/params/expect 都认。"""
    regression = case.get("regression")
    if isinstance(regression, dict) and regression:
        return regression
    if case.get("query"):
        return {"query": case.get("query"), "expect": case.get("expect") or {}}
    if case.get("tool"):
        return {
            "tool": case.get("tool"),
            "params": case.get("params") or {},
            "expect": case.get("expect"),
        }
    return None


def build_view(engine, data: dict) -> dict:
    """概览 + 逐题定位/可答标记；不修改持久化文件。"""
    cases = data.get("cases") if isinstance(data.get("cases"), list) else []
    declared_sources = [
        source for source in (data.get("sources") or []) if isinstance(source, dict)
    ]
    declared_by_id = {str(source.get("id")): source for source in declared_sources}
    by_type: Counter[str] = Counter()
    by_status: Counter[str] = Counter()
    source_stats: dict[str, dict] = {}
    located = answerable = 0
    enriched: list[dict] = []

    for case in cases:
        if not isinstance(case, dict):
            continue
        cq = str(case.get("cq") or "").strip()
        location = {"coverage": "no_anchors", "evidence": 0, "anchors": 0,
                    "anchor_terms": []}
        if cq:
            try:
                hit = locate_cq(engine, cq)
                location = {
                    "coverage": hit["coverage"],
                    "evidence": hit["counts"]["total"],
                    "anchors": len(hit["anchors"]),
                    # #211：保留锚点词本身，供决策卡生成「现场上下文」。
                    "anchor_terms": list(hit["anchors"])[:6],
                }
            except Exception:  # noqa: BLE001 —— 单题定位失败不影响整集
                location = {"coverage": "error", "evidence": 0, "anchors": 0,
                            "anchor_terms": []}
        is_located = location["evidence"] > 0
        cache = case.get("coverage_cache") if isinstance(case.get("coverage_cache"), dict) else {}
        regression = _regression(case)
        try:
            conclusion = int(cache.get("conclusion") or 0)
        except (TypeError, ValueError):
            conclusion = 0
        is_answerable = bool(regression) and conclusion > 0
        expected_type = _display_expected_type(case.get("expected_type"))
        status = _display_status(case.get("status"))
        # #308 / #309：毕业与 blocker 只走 graduation 单一事实源；
        # 审核状态（review）只用于写入门与预检，不再混进 blockers。
        graduation = graduation_view({
            **case,
            "expected_type": expected_type,
            "status": status,
            "regression": regression,
            "located": is_located,
            "answerable": is_answerable,
        })
        blockers = graduation["blockers"]
        by_type[expected_type] += 1
        by_status[status] += 1
        if is_located:
            located += 1
        if is_answerable:
            answerable += 1
        # #437：按来源归集覆盖 / 通过率；缺省或空 source_id 归入隐式 legacy。
        source_id = str(case.get("source_id") or "").strip() or LEGACY_SOURCE_ID
        bucket = source_stats.setdefault(
            source_id, {"total": 0, "located": 0, "answerable": 0},
        )
        bucket["total"] += 1
        if is_located:
            bucket["located"] += 1
        if is_answerable:
            bucket["answerable"] += 1
        enriched.append({
            **case,
            "short_id": str(case.get("short_id") or short_id_for(len(enriched) + 1)),
            "expected_type": expected_type,
            "status": status,
            "regression": regression,
            "located": is_located,
            "answerable": is_answerable,
            "graduated": graduation["graduated"],
            "blockers": blockers,
            "missing": graduation["missing"],
            "dispositions": disposition_actions(case),
            "location": location,
            "assertion_summary": assertion_summary(regression),
            "source_id": source_id,
            "source": _source_view(declared_by_id.get(source_id), source_id),
        })

    total = len(enriched)
    sources_view: list[dict] = []
    # 已登记来源即使暂无题目也列出（覆盖率为 0），否则刚登记完来源看不到反馈。
    for source_id in sorted(set(source_stats) | set(declared_by_id)):
        stats = source_stats.get(source_id, {"total": 0, "located": 0, "answerable": 0})
        source_total = stats["total"]
        sources_view.append({
            **_source_view(declared_by_id.get(source_id), source_id),
            "total": source_total,
            "located": stats["located"],
            "answerable": stats["answerable"],
            "coverage_light": round(stats["located"] / source_total, 3) if source_total else 0.0,
            "coverage_real": round(stats["answerable"] / source_total, 3) if source_total else 0.0,
        })
    unknown_source_ids = [
        source_id for source_id in source_stats
        if source_id != LEGACY_SOURCE_ID and source_id not in declared_by_id
    ]
    gap = total - located
    try:
        schema = tbox.schema_map(engine)
        term_count = len(schema.get("classes") or []) + len(schema.get("properties") or [])
    except Exception:  # noqa: BLE001 —— 目标题量是展示口径，失败不拖垮概览
        term_count = 0
    target_questions = (
        max(TARGET_QUESTIONS_MIN, round(term_count * TARGET_QUESTIONS_K))
        if term_count else TARGET_QUESTIONS_MIN
    )
    schema_version, content_version = _versions(data)
    return {
        "suite": data.get("suite") or "",
        "schema_version": schema_version,
        "content_version": content_version,
        # 兼容旧读侧与既有前端：`version` 只代表格式版本。
        "version": schema_version,
        "updated_at": data.get("updated_at"),
        # #245：播种来源与当前本体的对照（stale 时页面告警 + CQM 不可用）
        "provenance": provenance_view(engine, data.get("seeded_from")),
        # #437：来源登记 + 按来源统计；未知 source_id 只提示、不拒绝。
        "sources": sources_view,
        "unknown_source_ids": unknown_source_ids,
        "summary": {
            "total": total,
            "by_type": dict(sorted(by_type.items())),
            "by_status": dict(sorted(by_status.items())),
            "located": located,
            "answerable": answerable,
            "gap": gap,
            "coverage_light": round(located / total, 3) if total else 0.0,
            "coverage_real": round(answerable / total, 3) if total else 0.0,
            "target_questions": target_questions,
            "schema_terms": term_count,
        },
        "cases": enriched,
    }


def _review_label(review) -> str:
    """评审包的审核列（#285）：未要求 / 待审核 / 已通过（人·时间）/ 已驳回。"""
    if not isinstance(review, dict) or not review.get("required"):
        return "未要求"
    state = str(review.get("state") or "none")
    if state == "approved":
        by = str(review.get("by") or "").strip()
        at = str(review.get("at") or "").strip()
        suffix = " · ".join(part for part in (by, at) if part)
        return f"已通过（{suffix}）" if suffix else "已通过"
    if state == "rejected":
        return "已驳回"
    return "待审核"


def export_review_markdown(
    view: dict,
    delivery: dict,
    *,
    pending_decisions: list | None = None,
    generated_at: str = "",
) -> str:
    """#258：给非工程人员看的评审包（Markdown）。

    只读聚合，不落盘、不改题集；结论与页面顶部、CQM 差距换算同源
    （`lifecycle.delivery_verdict`），避免导出件与屏幕口径不一致。
    """
    summary = view.get("summary") or {}
    provenance = view.get("provenance") or {}
    cases = [case for case in view.get("cases") or [] if isinstance(case, dict)]
    pending = [item for item in (pending_decisions or []) if isinstance(item, dict)]
    suite = str(view.get("suite") or "").strip() or "未命名题集"
    stamp = generated_at or _now()

    def cell(value) -> str:
        text = str(value if value is not None else "").strip()
        return text.replace("|", "\\|").replace("\n", " ") or "—"

    def case_ref(case_id: str, short_id: str = "") -> str:
        return f"#{short_id or case_id}" if (short_id or case_id) else "—"

    if provenance.get("stale"):
        source_text = (
            f"来源本体「{provenance.get('seed_ontology') or '未知'}」与当前本体"
            f"「{provenance.get('current_ontology') or '未知'}」不一致，成熟度不可作为交付依据"
        )
    elif provenance.get("known"):
        source_text = (
            f"由领域包「{provenance.get('seed_domain') or '未知'}」按"
            f"「{provenance.get('seed_ontology') or '未知'}」播种"
        )
    else:
        source_text = "来源未记录（旧题集），成熟度仅供参考"

    unanchored = [str(item) for item in delivery.get("unanchored_cases") or []]
    failed = [str(item) for item in delivery.get("failed_cases") or []]
    missing = int(delivery.get("missing_questions") or 0)
    # 判定句只算一次：页面与评审包共用 delivery.verdict，保证逐字一致。
    verdict = str(delivery.get("verdict") or "").strip()
    if not verdict:
        verdict = (
            f"达到交付线：{delivery.get('graduated_questions', 0)} 题已全部可交付"
            if delivery.get("ready")
            else f"未达交付线：差 {missing} 题达到交付线"
        )

    lines = [
        f"# CQ 集评审包 — {suite}",
        "",
        f"- 生成时间：{stamp}",
        f"- 来源：{source_text}",
        f"- 交付判定：**{verdict}**",
        "",
        "## 差距分析",
        "",
        f"- 目标题量：{delivery.get('target_questions', 0)} 题"
        f"（按本体规模估算：关键术语数 × {TARGET_QUESTIONS_K}，最低 {TARGET_QUESTIONS_MIN} 题，可调）",
        f"- 已可交付：{delivery.get('graduated_questions', 0)} 题；"
        f"缺口：{delivery.get('missing_questions', 0)} 题"
        f"（未锚定 {delivery.get('unanchored_questions', 0)} · "
        f"回归未通过 {delivery.get('failed_questions', 0)}）",
        "- 建议动作：",
        ("  - 请求智能体按当前本体生成候选题（补足目标题量）"
         if delivery.get("missing_questions", 0) > 0 else "  - 题量已达标，可进入线下评审"),
        ("  - 对未锚定的题改问法或补术语后重跑"
         if delivery.get("unanchored_questions", 0) > 0 else "  - 所有题都已对上本体术语"),
        ("  - 回归未通过的题先归因，再决定改断言或改本体"
         if delivery.get("failed_questions", 0) > 0 else "  - 回归全部通过"),
        "",
        "## 概览",
        "",
        "| 指标 | 数值 |",
        "|---|---|",
        f"| 总题数 | {summary.get('total', 0)} |",
        f"| 已锚定 | {summary.get('located', 0)} |",
        f"| 可答 | {summary.get('answerable', 0)} |",
        f"| 已可交付 | {delivery.get('graduated_questions', 0)} |",
        f"| 目标题量 | {delivery.get('target_questions', 0)} |",
        f"| 成熟度 CQM | {round(float(delivery.get('cqm') or 0) * 100)}% |",
        f"| 定位覆盖 | {round(float(summary.get('coverage_light') or 0) * 100)}% |",
        f"| 可答覆盖 | {round(float(summary.get('coverage_real') or 0) * 100)}% |",
        "",
        "## 逐题清单",
        "",
        "| # | 题号 | 题干 | 考法 | 结论 | 审核 | 还差什么 |",
        "|---|---|---|---|---|---|---|",
    ]
    for index, case in enumerate(cases, start=1):
        blockers = [str(item) for item in (case.get("blockers") or [])]
        conclusion = "已可交付" if case.get("graduated") else (
            "回归通过" if case.get("answerable") else "未答"
        )
        lines.append(
            f"| {index} | {case_ref(str(case.get('id') or ''), str(case.get('short_id') or ''))} "
            f"| {cell(case.get('cq'))} "
            f"| {cell(EXPECTED_TYPE_LABELS.get(str(case.get('expected_type') or ''), '未分型'))} "
            f"| {conclusion} | {cell(_review_label(case.get('review')))} "
            f"| {cell(' / '.join(blockers) or '—')} |"
        )

    risk_rows = [
        ("未锚定", [case_ref(str(c.get("id") or "")) for c in cases if not c.get("located")]),
        ("缺断言", [case_ref(str(c.get("id") or "")) for c in cases if not c.get("regression")]),
        ("未通过", [case_ref(str(c.get("id") or "")) for c in cases if "未通过" in (c.get("blockers") or [])]),
        ("已归档", [case_ref(str(c.get("id") or "")) for c in cases if str(c.get("status") or "") == "archived"]),
    ]
    lines += ["", "## 风险清单", ""]
    for label, refs in risk_rows:
        lines.append(f"- {label}（{len(refs)}）：{'、'.join(refs) if refs else '无'}")

    lines += ["", "## 待决事项", ""]
    if pending:
        for item in pending:
            kind = DECISION_KIND_LABELS.get(str(item.get("kind") or ""), "待决")
            case_id = str(item.get("case_id") or "")
            question = str(item.get("question") or "").strip() or "（未填写问题）"
            prefix = f"{case_ref(case_id)} " if case_id else ""
            lines.append(f"- {prefix}{question}（{kind}）")
    else:
        lines.append("- 当前没有待决事项")

    lines.append("")
    return "\n".join(lines)


def _yaml_expect_lines(expect) -> list[str]:
    """#163：ASK 布尔 / count 整数 / dict / 列表都转成合法 YAML 行。"""
    if isinstance(expect, bool):
        return [f"boolean: {'true' if expect else 'false'}"]
    if isinstance(expect, (int, float)):
        return [f"count: {expect}"]
    if isinstance(expect, dict):
        return [
            f"{key}: {json.dumps(value, ensure_ascii=False)}"
            for key, value in expect.items()
        ]
    return [f"value: {json.dumps(expect, ensure_ascii=False)}"]


def export_cq_test(data: dict) -> str:
    """导出 rdf-construct `cq-test` 兼容 YAML（只导出带 SPARQL query 的题）。"""
    lines = [f"suite: {json.dumps(data.get('suite') or 'cq_set', ensure_ascii=False)}", "tests:"]
    count = 0
    for case in data.get("cases") or []:
        regression = _regression(case)
        query = (regression or {}).get("query")
        if not query:
            continue
        count += 1
        tags = case.get("tags") or []
        lines.append(f"  - id: {json.dumps(str(case.get('id') or ''), ensure_ascii=False)}")
        lines.append(f"    name: {json.dumps(str(case.get('cq') or ''), ensure_ascii=False)}")
        lines.append(f"    tags: [{', '.join(json.dumps(str(tag), ensure_ascii=False) for tag in tags)}]")
        lines.append("    query: |")
        for row in str(query).splitlines() or [""]:
            lines.append(f"      {row}")
        lines.append("    expect:")
        for line in _yaml_expect_lines((regression or {}).get("expect")):
            lines.append(f"      {line}")
        lines.append("")
    lines.append(f"# 共 {count} 道含 SPARQL 断言的题目；其余使用领域工具，未导出")
    return "\n".join(lines) + "\n"


def export_junit(run: dict) -> str:
    """把一次回归结果输出为 JUnit XML（#158 / #167）。"""
    from xml.sax.saxutils import escape, quoteattr

    cases = run.get("cases") or []
    failures = sum(1 for case in cases if case.get("state") == "fail")
    errors = sum(1 for case in cases if case.get("state") == "cannot_tell")
    skipped = sum(1 for case in cases if case.get("state") == "not_tested")
    lines = [
        '<?xml version="1.0" encoding="utf-8"?>',
        f'<testsuite name={quoteattr(str(run.get("suite") or "cq_set"))} tests="{len(cases)}" '
        f'failures="{failures}" errors="{errors}" skipped="{skipped}">',
    ]
    for case in cases:
        name = escape(str(case.get("id") or "?") + " " + str(case.get("cq") or ""))
        lines.append(f'  <testcase classname="cq" name="{name}">')
        state = case.get("state")
        if state == "fail":
            lines.append(f'    <failure message="expect/actual mismatch">{escape(json.dumps(case.get("detail") or {}, ensure_ascii=False))}</failure>')
        elif state == "cannot_tell":
            lines.append(f'    <error message="{escape(str(case.get("hint") or state))}"/>')
        elif state == "not_tested":
            lines.append(f'    <skipped message="{escape(str(case.get("hint") or "尚未编写回归断言"))}"/>')
        lines.append("  </testcase>")
    lines.append("</testsuite>")
    return "\n".join(lines)


__all__ = [
    "CASE_FIELDS",
    "DERIVED_CASE_FIELDS",
    "ReviewPendingError",
    "SeedFormatError",
    "add_case",
    "audit_path",
    "build_view",
    "delete_case",
    "empty_set",
    "export_cq_test",
    "export_junit",
    "export_review_markdown",
    "export_text",
    "get_set",
    "graduated_snapshot",
    "import_set",
    "list_runs",
    "metrics_path",
    "ontology_fingerprint",
    "provenance_view",
    "public_case",
    "read_metrics",
    "record_audit",
    "read_set",
    "record_metric",
    "repair_seed",
    "repair_seed_file",
    "unknown_case_fields",
    "set_fingerprint_provider",
    "record_run_cache",
    "runs_dir",
    "save_run",
    "save_set",
    "set_path",
    "update_case",
    "validate_set_payload",
    "versions_of",
]
