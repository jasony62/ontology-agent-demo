"""CQ 运行时夹具（#606）：题集声明、执行当天生成、只进内存图。

题集顶层可选 `fixtures` 声明「这轮回归需要哪些当天语义的个体」。
目前唯一类型 `valid_until_today`：

    {"id": "edge_today", "kind": "valid_until_today",
     "holder": "edge_agent_today", "issued_by": "sec_team",
     "label": "当天到期合规认证（R2a 边界例载体）"}

生成物（命名空间由领域本体决定）：

    证书  cert_<id>  a Certification
    cert_<id>  valid_until  "YYYY-MM-DD"^^xsd:date
    cert_<id>  issued_by    <issued_by>        （可选）
    cert_<id>  rdfs:label   label              （可选）
    holder     holds_certification  cert_<id>

注入点在引擎「解析完成、owlrl 物化之前」：夹具个体因此能参与等价类
（如 CertifiedAgent）与 SHACL 规则（如 R2a / R6a）的推导。只写内存图，
不写回本体文件；重载 / 重建时按当天的时钟重新生成。

本模块只认「给日期字段注入当天值」这一通用能力，不含任何具体领域词。
"""

from __future__ import annotations

import json
from datetime import date, datetime, timezone
from pathlib import Path

from rdflib import Graph, Literal, Namespace, RDF, RDFS
from rdflib.namespace import XSD

# 夹具类型值域：新增类型时同时补 `_build_valid_until_today`。
FIXTURE_KINDS = ("valid_until_today",)

# 每条夹具允许的字段；未知字段 fail-fast（与 CQ 题目同一风格）。
FIXTURE_FIELDS = frozenset({"id", "kind", "holder", "issued_by", "label"})
_REQUIRED_FIELDS = ("id", "kind", "holder")


def today_utc(clock=None) -> str:
    """当前 UTC 日期（`YYYY-MM-DD`）。

    `clock` 供测试注入：可返回 `datetime` / `date`；带时区的 datetime
    先换算到 UTC，保证「日期」口径与规则里的 `NOW()` 一致。
    """
    moment = clock() if clock is not None else datetime.now(timezone.utc)
    if isinstance(moment, datetime):
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        moment = moment.astimezone(timezone.utc)
        return moment.date().isoformat()
    if isinstance(moment, date):
        return moment.isoformat()
    raise TypeError(
        f"clock 必须返回 datetime / date，实际为 {type(moment).__name__}"
    )


def validate_fixtures(value) -> list[dict]:
    """校验顶层 `fixtures`；缺省 / null 视为空列表，非法值 fail-fast。"""
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError("fixtures 必须是数组")
    seen: set[str] = set()
    normalized: list[dict] = []
    for index, item in enumerate(value):
        ref = f"fixtures[{index}]"
        if not isinstance(item, dict):
            raise ValueError(f"{ref} 必须是对象")
        extra = set(item) - FIXTURE_FIELDS
        if extra:
            raise ValueError(
                f"{ref} 含未知字段：{', '.join(sorted(extra))}；"
                f"允许：{', '.join(sorted(FIXTURE_FIELDS))}"
            )
        missing = [key for key in _REQUIRED_FIELDS if not str(item.get(key) or "").strip()]
        if missing:
            raise ValueError(f"{ref} 缺少非空字段：{', '.join(missing)}")
        fixture_id = str(item.get("id") or "").strip()
        if fixture_id in seen:
            raise ValueError(f"fixtures 中 id 重复：{fixture_id}")
        seen.add(fixture_id)
        kind = str(item.get("kind") or "").strip()
        if kind not in FIXTURE_KINDS:
            raise ValueError(
                f"{ref}.kind 非法：{kind!r}；合法值：{' / '.join(FIXTURE_KINDS)}"
            )
        entry = {
            "id": fixture_id,
            "kind": kind,
            "holder": str(item.get("holder") or "").strip(),
        }
        issued_by = str(item.get("issued_by") or "").strip()
        if issued_by:
            entry["issued_by"] = issued_by
        label = str(item.get("label") or "").strip()
        if label:
            entry["label"] = label
        normalized.append(entry)
    return normalized


def _build_valid_until_today(fixture: dict, ns: Namespace, day: str):
    """生成 `valid_until_today` 的三元组与注入记录。"""
    holder = ns[fixture["holder"]]
    cert = ns[f"cert_{fixture['id']}"]
    triples: list[tuple] = [
        (cert, RDF.type, ns["Certification"]),
        (cert, ns["valid_until"], Literal(day, datatype=XSD.date)),
        (holder, ns["holds_certification"], cert),
    ]
    if fixture.get("issued_by"):
        triples.append((cert, ns["issued_by"], ns[fixture["issued_by"]]))
    if fixture.get("label"):
        triples.append((cert, RDFS.label, Literal(fixture["label"])))
    applied = {
        "id": fixture["id"],
        "kind": fixture["kind"],
        "holder": fixture["holder"],
        "certification": f"cert_{fixture['id']}",
        "date": day,
    }
    return triples, applied


def build(ns: Namespace, fixtures: list[dict], *, today: str | None = None,
          clock=None) -> tuple[list[tuple], list[dict]]:
    """按夹具声明生成三元组（不做图操作，便于单独测试）。

    `today` 显式给定优先；否则按 `clock` / 当前 UTC 日期生成。
    """
    day = today or today_utc(clock)
    triples: list[tuple] = []
    applied: list[dict] = []
    for fixture in validate_fixtures(fixtures):
        if fixture["kind"] == "valid_until_today":
            batch, record = _build_valid_until_today(fixture, ns, day)
            triples.extend(batch)
            applied.append(record)
    return triples, applied


def make_hook(fixtures: list[dict], *, clock=None):
    """把夹具声明包装成引擎 `graph_hook(graph, ns)`；空列表返回 None。

    hook 每次被调用都重新取当天日期——跨零点重载 / 重建会拿到新的一天，
    无需人工刷新证书。
    """
    normalized = validate_fixtures(fixtures)
    if not normalized:
        return None

    def hook(graph: Graph, ns: Namespace) -> list[dict]:
        triples, applied = build(ns, normalized, clock=clock)
        for triple in triples:
            graph.add(triple)
        return applied

    return hook


def read_fixtures(seed_path) -> list[dict]:
    """读领域包种子（`cq_tests.json`）顶层的 `fixtures`；没有则空列表。"""
    if not seed_path:
        return []
    path = Path(seed_path)
    if not path.is_file():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path} 不是 JSON 对象")
    return validate_fixtures(data.get("fixtures"))


def _canonical_fixtures(fixtures: list[dict]) -> list[dict]:
    return sorted(validate_fixtures(fixtures), key=lambda item: str(item.get("id") or ""))


def ensure_seed_consistent(seed_path, fixtures, *, source: str = "题集") -> list[dict]:
    """#750：校验题集 `fixtures` 与领域包种子声明一致，避免两边再次漂移。

    返回规范化后的 fixtures；不一致时抛 ValueError（API/MCP 写路径转 400）。
    """
    expected = read_fixtures(seed_path)
    got = validate_fixtures(fixtures)
    if _canonical_fixtures(got) != _canonical_fixtures(expected):
        expected_ids = [str(item.get("id") or "") for item in expected]
        got_ids = [str(item.get("id") or "") for item in got]
        raise ValueError(
            f"{source} fixtures 与领域包种子不一致（种子：{expected_ids or '无'}；"
            f"{source}：{got_ids or '无'}）。请以领域包 cq_tests.json 为单一来源同步后再保存。"
        )
    return got


def package_hook(seed_path, *, clock=None):
    """领域包种子的夹具 hook；种子缺失 / 非法时不注入，不阻断领域加载。

    种子格式的强校验在 `cq.cq_store`（写入 / 播种）与安装器（`domain install`）
    里；这里只是运行期注入点，读不到就按「没有夹具」处理，避免领域因为
    一份坏种子起不来。坏种子仍会在首次访问 CQ 集时给出可操作的 422。
    """
    try:
        return make_hook(read_fixtures(seed_path), clock=clock)
    except (OSError, ValueError):
        return None
