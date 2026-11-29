"""会话级临时图（#406）：导入态只读承诺的有界开口。

场景：一份本体 + 多批待判定记录，逐批提交、分别查询 / 判定，互不覆盖。
整图上传做不到这件事——每批都替换源文件，上一批从图里消失。

边界（代码与文档同一口径）：
  - 只在「导入的本体」只读态可用；
  - 只写个体（ABox）：类型 / 对象属性 / 字面量，不写 TBox；
  - 主体只认本体默认命名空间下的短名；宾语若本体里已有同短名个体则复用它；
  - 只在进程内，不落 `extensions/`、不覆盖源文件、重启即失；
  - 清空 = 从源文件重载基线（rdflib 无增量推理回滚，逐条删会留孤儿派生边）；
  - 每次写入 / 清空记审计（`session_graph.audit.jsonl`，actor 不落空）。

对外措辞：导入的本体文件不变，会话内可提交待判定数据，退出即清——这是
**输入缓冲**，不是「导入本体可写了」。
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path

from rdflib import Graph, Literal, OWL, RDF, RDFS, URIRef
from rdflib.compare import to_canonical_graph

from api import workspaces
from reasoner.engine import NameNotFound, NameResolutionError

AUDIT_FILE = "session_graph.audit.jsonl"

_ALLOWED_RECORD_KEYS = {"id", "types", "literals", "links"}
_ALLOWED_TRIPLE_KEYS = {"subject", "predicate", "kind", "object", "value"}
_SHORT_NAME = re.compile(r"^[^\s:/#<>]+$")
_META_PREFIXES = (str(RDF), str(RDFS), str(OWL))


class SessionGraphError(ValueError):
    """会话级临时图的输入 / 边界错误（REST 层转 400）。"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _short_name(value, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise SessionGraphError(f"{field} 不能为空，需要本体短名")
    name = value.strip()
    if not _SHORT_NAME.match(name):
        raise SessionGraphError(
            f"{field}「{value}」不是短名：会话级临时图只接受本体默认命名空间下的"
            "短名，不接受完整 IRI 或前缀写法（如 ex:Thing）"
        )
    return name


def _resolve(engine, name: str, field: str):
    try:
        return engine.resolve(name)
    except NameResolutionError as exc:
        raise SessionGraphError(f"{field}「{name}」不在本体里：{exc}") from exc


def _class_iri(engine, name: str):
    iri = _resolve(engine, name, "类")
    graph = engine.g
    declared = (iri, RDF.type, OWL.Class) in graph or (iri, RDF.type, RDFS.Class) in graph
    used = any(graph.triples((None, RDF.type, iri)))
    if not (declared or used):
        raise SessionGraphError(
            f"「{name}」不是本体里的类（TBox 未声明，也没有个体以它为类型）"
        )
    return iri


def _property_iri(engine, name: str):
    iri = _resolve(engine, name, "属性")
    if str(iri).startswith(_META_PREFIXES):
        raise SessionGraphError(
            f"属性「{name}」属于 RDF / RDFS / OWL 元层：会话级临时图只写个体，不改 TBox"
        )
    graph = engine.g
    declared = any(
        (iri, RDF.type, kind) in graph
        for kind in (OWL.ObjectProperty, OWL.DatatypeProperty, OWL.AnnotationProperty)
    )
    used = any(graph.triples((None, iri, None)))
    if not (declared or used):
        raise SessionGraphError(
            f"「{name}」不是本体里的属性（未声明，也没在图里出现过）"
        )
    return iri


def _literal_value(value, field: str):
    if isinstance(value, bool) or isinstance(value, (int, float, str)):
        return value
    raise SessionGraphError(f"{field} 的值必须是字符串 / 数字 / 布尔，实际 {type(value).__name__}")


def _individual_iri(engine, name: str):
    """宾语个体：本体里已有同短名就用它的 IRI，否则按默认命名空间新建。"""
    try:
        return engine.resolve(name)
    except NameNotFound:
        return engine.NS[name]


def normalize(engine, payload) -> list[dict]:
    """把请求体规范成一组写图操作；所有校验都在这里，写图前完成。"""
    if not isinstance(payload, dict):
        raise SessionGraphError("请求体应为对象：{records: [...]} 或 {triples: [...]}")
    records = payload.get("records") or []
    triples = payload.get("triples") or []
    if not isinstance(records, list) or not isinstance(triples, list):
        raise SessionGraphError("records / triples 必须是数组")
    if not records and not triples:
        raise SessionGraphError("records / triples 至少给一个，空批次不写图")

    ops: list[dict] = []
    for index, record in enumerate(records):
        if not isinstance(record, dict):
            raise SessionGraphError(f"records[{index}] 应为对象")
        unknown = set(record) - _ALLOWED_RECORD_KEYS
        if unknown:
            raise SessionGraphError(
                f"records[{index}] 含未知字段：{'、'.join(sorted(unknown))}；"
                "只认 id / types / literals / links"
            )
        subject = _short_name(record.get("id"), f"records[{index}].id")

        types = record.get("types") or []
        if not isinstance(types, list):
            raise SessionGraphError(f"records[{index}].types 应为数组")
        for raw_type in types:
            type_name = _short_name(raw_type, f"records[{index}].types[]")
            ops.append({
                "kind": "type",
                "subject": subject,
                "class_iri": str(_class_iri(engine, type_name)),
            })

        literals = record.get("literals") or {}
        if not isinstance(literals, dict):
            raise SessionGraphError(f"records[{index}].literals 应为对象")
        for raw_predicate, value in literals.items():
            predicate = _short_name(raw_predicate, f"records[{index}].literals 的属性名")
            ops.append({
                "kind": "literal",
                "subject": subject,
                "predicate_iri": str(_property_iri(engine, predicate)),
                "value": _literal_value(value, f"records[{index}].literals.{raw_predicate}"),
            })

        links = record.get("links") or {}
        if not isinstance(links, dict):
            raise SessionGraphError(f"records[{index}].links 应为对象")
        for raw_predicate, raw_object in links.items():
            predicate = _short_name(raw_predicate, f"records[{index}].links 的属性名")
            object_name = _short_name(raw_object, f"records[{index}].links.{raw_predicate}")
            ops.append({
                "kind": "link",
                "subject": subject,
                "predicate_iri": str(_property_iri(engine, predicate)),
                "object_iri": str(_individual_iri(engine, object_name)),
            })

    for index, triple in enumerate(triples):
        if not isinstance(triple, dict):
            raise SessionGraphError(f"triples[{index}] 应为对象")
        unknown = set(triple) - _ALLOWED_TRIPLE_KEYS
        if unknown:
            raise SessionGraphError(
                f"triples[{index}] 含未知字段：{'、'.join(sorted(unknown))}；"
                "只认 subject / predicate / kind / object / value"
            )
        subject = _short_name(triple.get("subject"), f"triples[{index}].subject")
        predicate = _short_name(triple.get("predicate"), f"triples[{index}].predicate")
        predicate_iri = str(_property_iri(engine, predicate))
        kind = triple.get("kind") or "node"
        if kind not in {"node", "literal"}:
            raise SessionGraphError(
                f"triples[{index}].kind 只能是 node / literal，实际「{kind}」"
            )
        if kind == "literal":
            ops.append({
                "kind": "literal",
                "subject": subject,
                "predicate_iri": predicate_iri,
                "value": _literal_value(triple.get("value"), f"triples[{index}].value"),
            })
        else:
            object_name = _short_name(triple.get("object"), f"triples[{index}].object")
            ops.append({
                "kind": "link",
                "subject": subject,
                "predicate_iri": predicate_iri,
                "object_iri": str(_individual_iri(engine, object_name)),
            })
    return ops


def apply(engine, ops: list[dict]) -> dict:
    """写入内存图并重推理；返回本次实际新增的三元组数。"""
    before = len(engine.g)
    for op in ops:
        if op["kind"] == "type":
            engine.add_individual_type(op["subject"], op["class_iri"])
        elif op["kind"] == "link":
            engine.add_individual_link(op["subject"], op["predicate_iri"], op["object_iri"])
        else:
            engine.add_individual_literal(op["subject"], op["predicate_iri"], op["value"])
    added = len(engine.g) - before
    engine.reparse()
    return {"triples_added": added, "triples_total": len(engine.g)}


def batch_graph(engine, ops: list[dict]) -> Graph:
    """把一批操作还原成独立图，用于规范化哈希（不受当前图状态影响）。"""
    graph = Graph()
    for op in ops:
        subject = engine.NS[op["subject"]]
        if op["kind"] == "type":
            graph.add((subject, RDF.type, URIRef(op["class_iri"])))
        elif op["kind"] == "link":
            graph.add((subject, URIRef(op["predicate_iri"]), URIRef(op["object_iri"])))
        else:
            graph.add((subject, URIRef(op["predicate_iri"]), Literal(op["value"])))
    return graph


def canonical_hash(graph: Graph) -> str:
    """规范化图哈希（RDFC-1.0 口径，rdflib `to_canonical_graph` + sha256）。

    只做规范化还不够：`serialize(format="nt")` 的遍历顺序不保证稳定，
    同一批记录换个提交顺序会得到不同字节。这里按行排序后再哈希，确保
    「同一批数据 = 同一个 batch_hash」，回查与重判对照才成立。
    """
    canonical = to_canonical_graph(graph)
    lines = sorted(
        line for line in canonical.serialize(format="nt").splitlines() if line.strip()
    )
    data = "\n".join(lines).encode("utf-8")
    return "sha256:" + hashlib.sha256(data).hexdigest()


def clear(engine) -> dict:
    """清空 = 从源文件重载基线；不逐条删三元组。"""
    return engine.reload()


def audit_path(ontology_id: str) -> Path:
    return workspaces.workspace_dir(ontology_id) / AUDIT_FILE


def record_audit(ontology_id: str, action: str, *, actor_type: str,
                 actor: str, **fields) -> dict:
    entry = {
        "ts": now(),
        "action": action,
        "actor_type": actor_type,
        "actor": actor,
        **fields,
    }
    path = audit_path(ontology_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry


def read_audit(ontology_id: str, limit: int = 50) -> list[dict]:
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
        if isinstance(item, dict):
            entries.append(item)
    entries.reverse()
    return entries[:max(0, limit)]
