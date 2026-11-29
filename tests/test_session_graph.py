"""#406：会话级临时图——一份本体 + 多批记录，分别判定、互不覆盖。

验收对应 issue §五：
  1. 会话图里的记录能被同一套查询看见，结果与整图上传逐条相同；
  2. 不新增 extensions/，源文件字节不变；
  3. 新引擎（重启）里临时个体消失；
  4. 清空 = 重载基线，派生边与三元组数回到基线；
  5. 写入记审计，actor 是调用方显式传的值；
  6. 边界：只读态限定、只写 ABox、只认短名。
"""

import os
import sys

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from api.main import app  # noqa: E402
from api import workspaces  # noqa: E402
from reasoner.engine import OntologyEngine  # noqa: E402

client = TestClient(app)

BASE_TTL = """@prefix ex: <http://example.org/sg#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .

<http://example.org/sg#> a owl:Ontology .
ex:Contract a owl:Class .
ex:Party a owl:Class .
ex:Contract rdfs:subClassOf ex:Party .
ex:party a owl:ObjectProperty .
ex:amount a owl:DatatypeProperty .
ex:existing_party a ex:Party .
"""

WHOLE_TTL = BASE_TTL + """
ex:contract_1 a ex:Contract ;
    ex:amount 100 ;
    ex:party ex:existing_party .
"""

BATCH = {
    "records": [
        {
            "id": "contract_1",
            "types": ["Contract"],
            "literals": {"amount": 100},
            "links": {"party": "existing_party"},
        },
    ],
}

QUERY = """
SELECT ?contract ?amount WHERE {
  ?contract a <http://example.org/sg#Contract> ;
            <http://example.org/sg#amount> ?amount .
}
ORDER BY ?contract
"""


def _upload(text: str, name: str = "contracts.ttl"):
    return client.post(
        "/api/ontology/load",
        files={"file": (name, text.encode("utf-8"), "text/plain")},
    )


def _rows():
    r = client.post("/api/query", json={"sparql": QUERY})
    assert r.status_code == 200, r.text
    return r.json()["results"]


def _current_source():
    current = workspaces.get_current()
    assert current and current.get("mode") == "imported"
    workspace_id = current["current_id"]
    return workspace_id, workspaces.source_path(workspace_id)


def _baseline_triples() -> int:
    r = client.get("/api/ontology/materialized")
    assert r.status_code == 200
    return r.json()["stats"]["triples_materialized"]


def test_session_graph_requires_imported_mode():
    """预置领域有自己的写入口，不借用会话图（边界写死）。"""
    r = client.post("/api/ontology/session-graph", json=BATCH)
    assert r.status_code == 400
    assert "导入的本体" in r.json()["detail"]


def test_session_graph_writes_and_audits(restore_engine):
    assert _upload(BASE_TTL).status_code == 200
    workspace_id, source = _current_source()
    before = source.read_bytes()

    r = client.post("/api/ontology/session-graph", json={
        **BATCH, "actor_type": "agent", "actor": "review-bot",
    })
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["records"] == 1
    assert body["triples_added"] > 0
    assert body["batch_hash"].startswith("sha256:")
    assert body["applied_at"]

    assert _rows() == [{"contract": "contract_1", "amount": "100"}]

    # 不落盘：源文件字节不变，不新增 extensions/
    assert source.read_bytes() == before
    assert not (workspaces.workspace_dir(workspace_id) / "extensions").exists()

    # 审计：actor 是调用方显式传的值，不是默认 web
    audit = client.get("/api/ontology/session-graph/audit").json()["entries"]
    write_entry = next(item for item in audit if item["action"] == "session_graph_write")
    assert write_entry["actor"] == "review-bot"
    assert write_entry["actor_type"] == "agent"
    assert write_entry["batch_hash"] == body["batch_hash"]


def test_session_graph_clear_returns_to_baseline(restore_engine):
    assert _upload(BASE_TTL).status_code == 200
    baseline = _baseline_triples()
    assert client.post("/api/ontology/session-graph", json=BATCH).status_code == 200
    assert _rows()

    r = client.delete(
        "/api/ontology/session-graph",
        params={"actor_type": "agent", "actor": "review-bot"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["triples"] == baseline
    assert _rows() == []

    audit = client.get("/api/ontology/session-graph/audit").json()["entries"]
    assert any(item["action"] == "session_graph_clear" for item in audit)


def test_session_graph_restart_loses_records(restore_engine):
    assert _upload(BASE_TTL).status_code == 200
    _, source = _current_source()
    assert client.post("/api/ontology/session-graph", json=BATCH).status_code == 200

    fresh = OntologyEngine(str(source), extensions_dir=None)
    assert not any(
        str(subject).endswith("contract_1")
        for subject, _, _ in fresh.g.triples((None, None, None))
    )


def test_canonical_hash_is_serialization_order_independent():
    """哈希不能依赖三元组的插入 / 序列化顺序（CI 3.10/3.12 暴露过）。"""
    from rdflib import Graph, Literal, URIRef
    from api import session_graph

    triples = [
        (URIRef("http://example.org/sg#c1"), URIRef("http://example.org/sg#amount"), Literal(1)),
        (URIRef("http://example.org/sg#c2"), URIRef("http://example.org/sg#amount"), Literal(2)),
        (URIRef("http://example.org/sg#c1"), URIRef("http://example.org/sg#party"), URIRef("http://example.org/sg#p1")),
    ]
    forward, reverse = Graph(), Graph()
    for triple in triples:
        forward.add(triple)
    for triple in reversed(triples):
        reverse.add(triple)
    assert session_graph.canonical_hash(forward) == session_graph.canonical_hash(reverse)


def test_session_graph_batch_hash_is_order_independent(restore_engine):
    """同一批记录换顺序，规范化图哈希不变（按批次回查的前提）。"""
    assert _upload(BASE_TTL).status_code == 200
    first = {"records": [
        {"id": "c_a", "types": ["Contract"]},
        {"id": "c_b", "types": ["Contract"]},
    ]}
    second = {"records": list(reversed(first["records"]))}
    a = client.post("/api/ontology/session-graph", json=first)
    b = client.post("/api/ontology/session-graph", json=second)
    assert a.status_code == b.status_code == 200
    assert a.json()["batch_hash"] == b.json()["batch_hash"]


def test_session_graph_rejects_tbox_and_full_iri(restore_engine):
    assert _upload(BASE_TTL).status_code == 200

    tbox = client.post("/api/ontology/session-graph", json={
        "triples": [{
            "subject": "Contract", "predicate": "subClassOf",
            "object": "Party", "kind": "node",
        }],
    })
    assert tbox.status_code == 400
    assert "元层" in tbox.json()["detail"]

    full_iri = client.post("/api/ontology/session-graph", json={
        "records": [{"id": "http://example.org/sg#x", "types": ["Contract"]}],
    })
    assert full_iri.status_code == 400
    assert "短名" in full_iri.json()["detail"]

    unknown = client.post("/api/ontology/session-graph", json={
        "records": [{"id": "c1", "types": ["NotAClass"]}],
    })
    assert unknown.status_code == 400
    assert "NotAClass" in unknown.json()["detail"]


def test_session_graph_participates_in_inference(restore_engine):
    """追加后重推理：临时个体参与推理链，不是只写不进推理。"""
    assert _upload(BASE_TTL).status_code == 200
    assert client.post("/api/ontology/session-graph", json=BATCH).status_code == 200

    r = client.post("/api/types", json={"individual": "contract_1"})
    assert r.status_code == 200, r.text
    # Contract rdfs:subClassOf Party → 推理出 Party
    assert "Party" in r.json()["types"]


def test_session_graph_matches_whole_graph_upload(restore_engine):
    """验收 §五.1：会话图查询结果 = 整图上传。"""
    assert _upload(BASE_TTL).status_code == 200
    assert _rows() == []

    assert client.post("/api/ontology/session-graph", json=BATCH).status_code == 200
    session_rows = _rows()
    assert session_rows

    assert _upload(WHOLE_TTL, "contracts-full.ttl").status_code == 200
    assert _rows() == session_rows
