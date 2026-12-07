"""出题要求资产（#306 第 1 期）：人的评价沉淀成智能体出题时能读到的约束。

落点：`data/workspaces/<id>/cq_requirements.json`，与 `cq_set.json` 共址。

为什么单独成一个资产，而不是塞进 `cq_prompts.json`：
    配比 / 措辞规则是领域模板，属于「出厂口味」；出题要求是人一次次评价
    沉淀出来的运营知识，需要单独可见、可改、可删，也便于跨领域继承。
    两者混在一起会让「恢复默认」把人的评价一起抹掉。

三类写入方：
    review    审核意见（`review.comment`，随题集写入自动收集）
    feedback  裁决反馈（训练场驳回/反馈文本，随事件流写入自动收集）
    manual    人在工作台手写的要求

自动收集按 `(source, source_id)` 去重：同一道题 / 同一个决策只保留最新一条，
人改过的条目不再被自动覆盖；人删掉自动条目时记一条抑制键，避免下次写题集
又把同一条意见收回来。

边界：本模块负责「沉淀 + 注入 + 人可见」，并给每条要求一个**可选**机检描述
（`check`，只收禁用词 / 必需词 / 字数 / 结尾这类确定性形态）。真正扫描题干在
SDK `gen.check_requirements` / `validate_cqs`，只输出「疑似违反（请复核）」，
不保证 LLM 遵守、不拦截入库；纯语义要求如实标注「不可机检」。
转换用的是机械启发式，原文与规则并列保存，供人核对后手改。
"""

from __future__ import annotations

import json
import os
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path

from api import workspaces
from cq import prompts_store

FILE_NAME = "cq_requirements.json"
VERSION = 1
# 一屏能看完的量；超出让人先归纳，避免出题指引无限膨胀。
MAX_ITEMS = 100
MAX_TEXT = 500
MAX_RULE = 300
SOURCES = ("review", "feedback", "manual")

# #510：通用 / 领域两级。通用要求落工作区根下的 `_common/`，与任何领域解耦；
# 领域要求仍落各工作区。合并时领域级优先加载，通用级补足。
COMMON_SCOPE = "common"
DOMAIN_SCOPE = "domain"
SCOPES = (DOMAIN_SCOPE, COMMON_SCOPE)
COMMON_ID = "_common"
# #510：注入指引时的加载上限。超出时如实回传「本次加载 N / 共 M」。
LOAD_LIMIT = 50

# #509：可机检描述。只收确定性形态，语义问题交给「不可机检」。
CHECK_KINDS = ("forbid_terms", "require_terms", "max_chars", "must_end_with")
MAX_CHECK_TERMS = 20
MAX_CHECK_TERM_LEN = 40

_NEGATION = re.compile(r"^(?:不要|别|禁止|不得|不能|不可以|勿|避免)")
_COMPLAINT = re.compile(r"^(?:问法|题干|题目|问题)(?:太|过于|有点|总是|老是)(.+)$")
_SPACES = re.compile(r"\s+")
_QUOTED = re.compile(r"[「『\"“]([^」』\"”]{1,40})[」』\"”]")
_LENGTH_HINT = re.compile(r"(?:不超过|最多|至多|少于|小于)\s*(\d{1,3})\s*(?:字|个字符)")
_END_WITH = re.compile(r"(?:以|用)\s*([？?。！!])\s*(?:结尾|结束)")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def path(ontology_id: str) -> Path:
    """工作区内的要求文件路径；resolve 后校验仍在工作区根之内。"""
    checked = prompts_store.validate_id(ontology_id)
    root = workspaces.root().resolve()
    target = (workspaces.workspace_dir(checked) / FILE_NAME).resolve()
    try:
        target.relative_to(root)
    except ValueError as exc:
        raise ValueError(f"出题要求路径越界：{target} 不在 {root} 之内") from exc
    return target


def common_path() -> Path:
    """通用要求的落点：工作区根下 `_common/`，独立于任何领域。"""
    root = workspaces.root().resolve()
    target = (workspaces.workspace_dir(COMMON_ID) / FILE_NAME).resolve()
    try:
        target.relative_to(root)
    except ValueError as exc:
        raise ValueError(f"通用要求路径越界：{target} 不在 {root} 之内") from exc
    return target


def scope_path(ontology_id: str, scope: str) -> Path:
    """按适用范围取落点；`common` 走全局文件，其余一律走领域工作区。"""
    return common_path() if str(scope) == COMMON_SCOPE else path(ontology_id)


def rule_from_comment(text: str) -> str:
    """把大白话意见机械转成正面祈使句（#306 R5）。

    只处理两种最常见形态：否定式（「别…」→「避免…」）与抱怨式
    （「问法太绕」→「问法避免绕」）。转不了的原样保留——原文另存一份，
    界面上并列展示，人可核对后就地改规则。
    """
    value = _SPACES.sub(" ", str(text or "")).strip().rstrip("。.!！?？；;，,")
    if not value:
        return ""
    complaint = _COMPLAINT.match(value)
    if complaint:
        return f"问法避免{complaint.group(1).strip()}"
    if _NEGATION.match(value):
        return "避免" + _NEGATION.sub("", value).strip()
    return value


# ---------------------------------------------------------------- 机检描述（#509）

def _clean_term(value) -> str:
    term = _SPACES.sub(" ", str(value or "")).strip()
    if not term:
        raise ValueError("机检词不能为空")
    if len(term) > MAX_CHECK_TERM_LEN:
        raise ValueError(f"机检词过长（上限 {MAX_CHECK_TERM_LEN} 字）")
    return term


def normalize_check(raw) -> dict | None:
    """校验并归一一条机检描述；`None` 表示该条不可机检。

    只接受四种确定性形态，任何语义判断都不在这里做。
    """
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ValueError("机检描述必须是对象或 null")
    kind = str(raw.get("kind") or "").strip()
    if kind not in CHECK_KINDS:
        raise ValueError(f"未知机检类型：{kind!r}；允许：{' / '.join(CHECK_KINDS)}")
    if kind in {"forbid_terms", "require_terms"}:
        terms = raw.get("terms")
        if not isinstance(terms, list) or not terms:
            raise ValueError("机检词列表不能为空")
        cleaned = [_clean_term(term) for term in terms]
        if len(cleaned) > MAX_CHECK_TERMS:
            raise ValueError(f"机检词最多 {MAX_CHECK_TERMS} 个")
        return {"kind": kind, "terms": list(dict.fromkeys(cleaned))}
    if kind == "max_chars":
        try:
            value = int(raw.get("value"))
        except (TypeError, ValueError) as exc:
            raise ValueError("字数上限必须是整数") from exc
        if value <= 0 or value > MAX_TEXT:
            raise ValueError(f"字数上限需在 1–{MAX_TEXT} 之间")
        return {"kind": kind, "value": value}
    value = str(raw.get("value") or "").strip()
    if value not in {"？", "?", "。", "！", "!"}:
        raise ValueError("结尾字符只接受 ？ / ? / 。 / ！ / !")
    return {"kind": kind, "value": value}


def derive_check(text: str, rule: str | None = None) -> dict | None:
    """从原文 / 规则里派生可机检描述；派生不出就返回 `None`（不可机检）。

    只做两种保守启发：
      - 否定句 + 引号里的词 → 禁用词（「题干不得出现『系统』」）；
      - 明确的字数 / 结尾要求 → 字数上限 / 结尾字符。
    语义类（「问法避免绕口」）不猜，避免误报。
    """
    source = f"{text or ''} {rule or ''}"
    negated = (
        bool(_NEGATION.search(str(text or "").strip()))
        or "避免" in str(rule or "")
        or any(word in str(text or "") for word in ("不得", "不要", "禁止", "不能", "避免"))
    )
    quoted = [
        term.strip()
        for term in _QUOTED.findall(source)
        if term.strip()
    ]
    if quoted and negated:
        return normalize_check({"kind": "forbid_terms", "terms": quoted[:MAX_CHECK_TERMS]})
    length = _LENGTH_HINT.search(source)
    if length:
        return normalize_check({"kind": "max_chars", "value": int(length.group(1))})
    ending = _END_WITH.search(source)
    if ending:
        return normalize_check({"kind": "must_end_with", "value": ending.group(1)})
    return None


def effective_check(item: dict) -> dict | None:
    """生效的机检描述：显式填写的优先，存量条目按原文 / 规则派生。"""
    raw = item.get("check")
    if raw is not None:
        try:
            return normalize_check(raw)
        except ValueError:
            return None
    return derive_check(
        str(item.get("text") or ""), str(item.get("rule") or ""),
    )


def decorate(item: dict) -> dict:
    """给条目补上 `scope` / `check` / `machine_checkable`，供界面与质检共用。"""
    scope = str(item.get("scope") or DOMAIN_SCOPE)
    if scope not in SCOPES:
        scope = DOMAIN_SCOPE
    check = effective_check(item)
    return {
        **item,
        "scope": scope,
        "check": check,
        "machine_checkable": check is not None,
    }


# ---------------------------------------------------------------- 读写

def _empty() -> dict:
    return {"version": VERSION, "updated_at": None, "items": [], "suppressed": []}


def _read(path: Path) -> dict:
    if not path.is_file():
        return _empty()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        # 读侧不因坏文件打不开出题；写侧（replace）会重新校验并覆盖。
        return _empty()
    if not isinstance(data, dict):
        return _empty()
    items = data.get("items")
    suppressed = data.get("suppressed")
    return {
        "version": VERSION,
        "updated_at": data.get("updated_at"),
        "items": [item for item in items if isinstance(item, dict)]
        if isinstance(items, list) else [],
        "suppressed": [str(key) for key in suppressed if key]
        if isinstance(suppressed, list) else [],
    }


def _write(ontology_id: str, data: dict) -> None:
    _write_path(path(ontology_id), data)


def _key(source: str, source_id: str | None) -> str:
    return f"{source}:{source_id}" if source_id else ""


def load(ontology_id: str) -> dict:
    """整份读；坏文件按空清单处理，不阻断出题。"""
    return _read(path(ontology_id))


def items(ontology_id: str) -> list[dict]:
    return list(load(ontology_id)["items"])


def count(ontology_id: str) -> int:
    return len(load(ontology_id)["items"])


def _clean_text(value) -> str:
    text = _SPACES.sub(" ", str(value or "")).strip()
    if not text:
        raise ValueError("出题要求不能为空")
    if len(text) > MAX_TEXT:
        raise ValueError(f"出题要求过长（上限 {MAX_TEXT} 字）")
    return text


def _clean_rule(value) -> str:
    rule = _SPACES.sub(" ", str(value or "")).strip()
    if len(rule) > MAX_RULE:
        raise ValueError(f"出题规则过长（上限 {MAX_RULE} 字）")
    return rule


def upsert(
    ontology_id: str,
    *,
    text: str,
    source: str = "manual",
    source_id: str | None = None,
    rule: str | None = None,
    by: str = "human/web",
) -> dict | None:
    """新增或更新一条要求；人改过的条目不覆盖，被抑制的条目不再回收。"""
    if source not in SOURCES:
        raise ValueError(f"未知来源：{source!r}；允许：{' / '.join(SOURCES)}")
    cleaned = _clean_text(text)
    data = load(ontology_id)
    source_id = str(source_id).strip() if source_id else None
    key = _key(source, source_id)
    existing = None
    for item in data["items"]:
        if (
            str(item.get("source") or "") == source
            and str(item.get("source_id") or "") == str(source_id or "")
        ):
            existing = item
            break
    if existing is None:
        if key and key in data["suppressed"]:
            return None
        if len(data["items"]) >= MAX_ITEMS:
            raise ValueError(f"出题要求已达上限 {MAX_ITEMS} 条，请先归纳或删除")
        item = {
            "id": uuid.uuid4().hex[:12],
            "text": cleaned,
            "rule": _clean_rule(rule) if rule is not None else rule_from_comment(cleaned),
            "source": source,
            "source_id": source_id,
            "scope": DOMAIN_SCOPE,
            "check": None,
            "merged_from": [],
            "by": by,
            "created_at": _now(),
            "updated_at": _now(),
            "rule_auto": rule is None,
            "edited": False,
        }
        data["items"].append(item)
    else:
        if existing.get("edited"):
            return existing
        item = existing
        item["text"] = cleaned
        if rule is None:
            if item.get("rule_auto", True):
                item["rule"] = rule_from_comment(cleaned)
        else:
            item["rule"] = _clean_rule(rule)
            item["rule_auto"] = False
        item["updated_at"] = _now()
    _write(ontology_id, data)
    return item


def collect_review_comment(
    ontology_id: str, case_id: str, comment: str, *, by: str = "agent/mcp"
) -> dict | None:
    """把一条审核意见收进要求清单（同一道题只留最新一条）。"""
    return upsert(
        ontology_id, text=comment, source="review", source_id=case_id, by=by,
    )


def collect_cases(ontology_id: str, cases: list, *, by: str = "agent/mcp") -> None:
    """扫一遍题集里的 `review.comment`；坏数据逐条跳过，不影响主写入。"""
    for case in cases or []:
        if not isinstance(case, dict):
            continue
        review = case.get("review")
        if not isinstance(review, dict):
            continue
        comment = review.get("comment")
        case_id = str(case.get("id") or "").strip()
        if not case_id or not isinstance(comment, str) or not comment.strip():
            continue
        try:
            collect_review_comment(ontology_id, case_id, comment, by=by)
        except ValueError:
            continue


def collect_feedback(
    ontology_id: str,
    decision_id: str,
    text: str,
    *,
    option: str = "",
    conclusion: str = "",
    by: str = "human/web",
) -> dict | None:
    """裁决理由回流（R2）：反馈原文优先；驳回且没写理由时用被否的选项。"""
    value = str(text or "").strip() or (str(option or "").strip() if conclusion == "reject" else "")
    if not decision_id or not value:
        return None
    return upsert(ontology_id, text=value, source="feedback", source_id=decision_id, by=by)


def update(
    ontology_id: str,
    item_id: str,
    *,
    text: str | None = None,
    rule: str | None = None,
    by: str = "human/web",
) -> dict:
    """人改一条要求；改过的条目从此不再被自动收集覆盖。"""
    data = load(ontology_id)
    for item in data["items"]:
        if str(item.get("id") or "") != item_id:
            continue
        if text is not None:
            item["text"] = _clean_text(text)
            if rule is None and item.get("rule_auto", True):
                item["rule"] = rule_from_comment(item["text"])
        if rule is not None:
            item["rule"] = _clean_rule(rule)
            item["rule_auto"] = False
        item["edited"] = True
        item["updated_by"] = by
        item["updated_at"] = _now()
        _write(ontology_id, data)
        return item
    raise ValueError(f"出题要求不存在：{item_id}")


def remove(ontology_id: str, item_id: str) -> dict:
    """删一条；自动收集来的同时记抑制键，避免下次写题集又回收。"""
    data = load(ontology_id)
    kept = []
    removed = None
    for item in data["items"]:
        if str(item.get("id") or "") == item_id:
            removed = item
            key = _key(str(item.get("source") or ""), item.get("source_id"))
            if key and key not in data["suppressed"]:
                data["suppressed"].append(key)
            continue
        kept.append(item)
    if removed is None:
        raise ValueError(f"出题要求不存在：{item_id}")
    data["items"] = kept
    _write(ontology_id, data)
    return removed


def _normalize_items(
    raw: list, existing: list[dict], *, default_scope: str = DOMAIN_SCOPE,
) -> list[dict]:
    """整份保存：已有 id 保留创建时间；被删掉的自动条目转成抑制键。"""
    if not isinstance(raw, list):
        raise ValueError("出题要求必须是数组")
    if len(raw) > MAX_ITEMS:
        raise ValueError(f"出题要求已达上限 {MAX_ITEMS} 条，请先归纳或删除")
    by_id = {str(item.get("id") or ""): item for item in existing}
    now = _now()
    normalized: list[dict] = []
    seen: set[str] = set()
    for entry in raw:
        if not isinstance(entry, dict):
            raise ValueError("出题要求条目必须是对象")
        item_id = str(entry.get("id") or "").strip()
        base = by_id.get(item_id) if item_id else None
        source = str(entry.get("source") or (base or {}).get("source") or "manual")
        if source not in SOURCES:
            raise ValueError(f"未知来源：{source!r}；允许：{' / '.join(SOURCES)}")
        text = _clean_text(entry.get("text", (base or {}).get("text")))
        supplied_rule = entry.get("rule")
        rule = _clean_rule(supplied_rule) if supplied_rule is not None else ""
        edited = bool((base or {}).get("edited"))
        rule_auto = bool((base or {}).get("rule_auto", True))
        if base is None:
            rule = rule or rule_from_comment(text)
            rule_auto = supplied_rule is None
        elif supplied_rule is not None and rule != str(base.get("rule") or ""):
            rule_auto = False
            edited = True
        if base is not None and text != str(base.get("text") or ""):
            # 人改过原文也算接管：自动收集不得把审核原话覆盖回来。
            edited = True
        if not rule:
            rule = rule_from_comment(text)
        scope = str(entry.get("scope") or (base or {}).get("scope") or default_scope)
        if scope not in SCOPES:
            raise ValueError(f"未知适用范围：{scope!r}；允许：{' / '.join(SCOPES)}")
        check = normalize_check(entry.get("check", (base or {}).get("check")))
        merged_from = entry.get("merged_from", (base or {}).get("merged_from")) or []
        item = {
            "id": item_id or uuid.uuid4().hex[:12],
            "text": text,
            "rule": rule,
            "source": source,
            "source_id": entry.get("source_id", (base or {}).get("source_id")),
            "scope": scope,
            "check": check,
            "merged_from": [
                dict(entry) for entry in merged_from if isinstance(entry, dict)
            ],
            "by": str(entry.get("by") or (base or {}).get("by") or "human/web"),
            "created_at": str((base or {}).get("created_at") or now),
            "updated_at": now,
            "rule_auto": rule_auto,
            "edited": edited,
        }
        if item["id"] in seen:
            raise ValueError(f"出题要求 id 重复：{item['id']}")
        seen.add(item["id"])
        normalized.append(item)
    return normalized


def replace(ontology_id: str, raw: list, *, by: str = "human/web") -> list[dict]:
    """整份覆盖（工作台保存）；按 scope 拆分写入通用 / 领域两份资产。

    自动条目被人删掉时记抑制键。返回值是两级合并后的视图（领域级在前）。
    """
    if not isinstance(raw, list):
        raise ValueError("出题要求必须是数组")
    data = load(ontology_id)
    common = load_common()
    common_raw = [
        entry for entry in raw
        if isinstance(entry, dict)
        and str(entry.get("scope") or DOMAIN_SCOPE) == COMMON_SCOPE
    ]
    domain_raw = [
        entry for entry in raw
        if not (
            isinstance(entry, dict)
            and str(entry.get("scope") or DOMAIN_SCOPE) == COMMON_SCOPE
        )
    ]
    normalized_domain = _normalize_items(domain_raw, data["items"], default_scope=DOMAIN_SCOPE)
    normalized_common = _normalize_items(common_raw, common["items"], default_scope=COMMON_SCOPE)

    def _retain_suppression(old: dict, kept: list[dict]) -> None:
        kept_ids = {item["id"] for item in kept}
        for item in old["items"]:
            if item.get("id") in kept_ids:
                continue
            key = _key(str(item.get("source") or ""), item.get("source_id"))
            if key and key not in old["suppressed"]:
                old["suppressed"].append(key)

    _retain_suppression(data, normalized_domain)
    _retain_suppression(common, normalized_common)
    data["items"] = normalized_domain
    _write(ontology_id, data)
    _write_path(common_path(), {**common, "items": normalized_common})
    return merged_items(ontology_id)


def _write_path(target: Path, data: dict) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    data = {**data, "version": VERSION, "updated_at": _now()}
    payload = json.dumps(data, ensure_ascii=False, indent=2)
    tmp = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")
    try:
        tmp.write_text(payload, encoding="utf-8")
        os.replace(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)


def load_common() -> dict:
    """通用要求（跨领域）；不存在时返回空清单。"""
    return _read(common_path())


def merged_items(ontology_id: str) -> list[dict]:
    """两级合并：领域级在前，通用级补足；同 id 时领域级覆盖通用级。

    返回条目已补 `scope` / `check` / `machine_checkable`，界面与质检共用。
    """
    domain = [
        decorate({**item, "scope": DOMAIN_SCOPE})
        for item in load(ontology_id)["items"]
    ]
    domain_ids = {str(item.get("id") or "") for item in domain}
    common = [
        decorate({**item, "scope": COMMON_SCOPE})
        for item in load_common()["items"]
        if str(item.get("id") or "") not in domain_ids
    ]
    return domain + common


def view(ontology_id: str) -> dict:
    values = merged_items(ontology_id)
    common_count = sum(1 for item in values if item.get("scope") == COMMON_SCOPE)
    return {
        "ontology_id": ontology_id,
        "count": len(values),
        "common_count": common_count,
        "domain_count": len(values) - common_count,
        "items": values,
    }


def guidance(ontology_id: str, *, limit: int = LOAD_LIMIT) -> dict:
    """注入指引用的要求清单：两级合并后按上限加载，超限如实说明。"""
    values = merged_items(ontology_id)
    try:
        limit = max(0, int(limit))
    except (TypeError, ValueError):
        limit = LOAD_LIMIT
    loaded = values[:limit] if limit else []
    return {
        "items": loaded,
        "total": len(values),
        "loaded": len(loaded),
        "limit": limit,
        "truncated": len(values) > len(loaded),
        "notice": (
            f"本次只加载前 {len(loaded)} 条要求，其余 {len(values) - len(loaded)} 条未加载"
            f"（上限 {limit} 条）；请先归纳合并。"
            if len(values) > len(loaded) else ""
        ),
    }


def _grams(text: str) -> set[str]:
    cleaned = _SPACES.sub("", str(text or ""))
    cleaned = re.sub(r"[\s，。,.、；;：:！!？?「」『』\"“”'（）()]", "", cleaned)
    if len(cleaned) < 2:
        return {cleaned} if cleaned else set()
    return {cleaned[i:i + 2] for i in range(len(cleaned) - 1)}


def _similarity(left: str, right: str) -> float:
    a, b = _grams(left), _grams(right)
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def candidate_groups(values: list[dict], *, threshold: float = 0.45) -> list[dict]:
    """把疑似同类条目聚成候选组（纯函数，不改任何资产）。"""
    groups: list[dict] = []
    consumed: set[int] = set()
    for index, item in enumerate(values):
        if index in consumed:
            continue
        base = f"{item.get('text') or ''} {item.get('rule') or ''}"
        bucket = [index]
        for other_index in range(index + 1, len(values)):
            if other_index in consumed:
                continue
            other = values[other_index]
            if other.get("scope") != item.get("scope"):
                continue
            if _similarity(base, f"{other.get('text') or ''} {other.get('rule') or ''}") >= threshold:
                bucket.append(other_index)
        if len(bucket) < 2:
            continue
        consumed.update(bucket)
        members = [values[i] for i in bucket]
        groups.append({
            "scope": item.get("scope"),
            "items": members,
            "count": len(members),
            "suggested_text": min((m.get("text") or "" for m in members), key=len),
            "suggested_rule": min((m.get("rule") or "" for m in members), key=len),
        })
    return groups


def induction_candidates(ontology_id: str, *, threshold: float = 0.45) -> dict:
    """疑似同类要求分组（#510）：只出候选，不改资产、不自动合并。

    仅在同一 scope 内聚类，避免把通用要求与领域要求混成一组。人确认后走
    `merge`，合并条目用 `merged_from` 指回原始条目。
    """
    values = merged_items(ontology_id)
    groups = candidate_groups(values, threshold=threshold)
    return {
        "ontology_id": ontology_id,
        "threshold": threshold,
        "groups": groups,
        "total_candidates": sum(group["count"] for group in groups),
    }


def merge(
    ontology_id: str,
    item_ids: list[str],
    *,
    text: str,
    rule: str | None = None,
    by: str = "human/web",
) -> dict:
    """人确认后把多条要求合并成一条，并保留 `merged_from` 溯源。

    只合并同一 scope 的条目；机器永不调用本函数，必须由人触发。
    """
    ids = [str(value) for value in item_ids or [] if str(value)]
    if len(ids) < 2:
        raise ValueError("合并至少需要两条要求")
    domain = load(ontology_id)
    common = load_common()
    domain_hits = [item for item in domain["items"] if str(item.get("id")) in ids]
    common_hits = [item for item in common["items"] if str(item.get("id")) in ids]
    hits = domain_hits + common_hits
    if len(hits) != len(ids):
        raise ValueError("有要求不存在或已删除，请刷新后重试")
    scopes = {str(item.get("scope") or DOMAIN_SCOPE) for item in hits}
    if len(scopes) != 1:
        raise ValueError("只能合并同一适用范围的要求")
    scope = next(iter(scopes))
    merged_text = _clean_text(text)
    merged_rule = _clean_rule(rule) if rule is not None else rule_from_comment(merged_text)
    merged = {
        "id": uuid.uuid4().hex[:12],
        "text": merged_text,
        "rule": merged_rule,
        "source": "manual",
        "source_id": None,
        "scope": scope,
        "check": normalize_check(_merge_check(hits)),
        "merged_from": [
            {
                "id": item.get("id"),
                "text": item.get("text"),
                "rule": item.get("rule"),
                "source": item.get("source"),
                "source_id": item.get("source_id"),
            }
            for item in hits
        ],
        "by": by,
        "created_at": _now(),
        "updated_at": _now(),
        "rule_auto": rule is None,
        "edited": True,
    }
    target = common if scope == COMMON_SCOPE else domain
    target["items"] = [item for item in target["items"] if str(item.get("id")) not in ids]
    for item in hits:
        key = _key(str(item.get("source") or ""), item.get("source_id"))
        if key and key not in target["suppressed"]:
            target["suppressed"].append(key)
    target["items"].append(merged)
    if scope == COMMON_SCOPE:
        _write_path(common_path(), target)
    else:
        _write(ontology_id, target)
    return decorate(merged)


def _merge_check(hits: list[dict]) -> dict | None:
    """合并机检描述：同类禁用词取并集；其余形态不一致时降级为不可机检。"""
    checks = [effective_check(item) for item in hits]
    if not checks or any(check is None for check in checks):
        return None
    kinds = {check["kind"] for check in checks}
    if kinds == {"forbid_terms"}:
        terms: list[str] = []
        for check in checks:
            terms.extend(check.get("terms") or [])
        return {"kind": "forbid_terms", "terms": list(dict.fromkeys(terms))}
    return None


__all__ = [
    "CHECK_KINDS",
    "COMMON_SCOPE",
    "DOMAIN_SCOPE",
    "FILE_NAME",
    "LOAD_LIMIT",
    "MAX_ITEMS",
    "MAX_RULE",
    "MAX_TEXT",
    "SCOPES",
    "SOURCES",
    "VERSION",
    "collect_cases",
    "collect_feedback",
    "collect_review_comment",
    "common_path",
    "count",
    "candidate_groups",
    "decorate",
    "derive_check",
    "effective_check",
    "guidance",
    "induction_candidates",
    "items",
    "load",
    "load_common",
    "merge",
    "merged_items",
    "normalize_check",
    "path",
    "remove",
    "replace",
    "rule_from_comment",
    "scope_path",
    "update",
    "upsert",
    "view",
]
