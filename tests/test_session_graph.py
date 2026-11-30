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
    # #417：响应回显实际采用的 actor
    assert body["actor_type"] == "agent"
    assert body["actor"] == "review-bot"

    assert _rows() == [{"contract": "contract_1", "amount": "100"}]

    # 不落盘：源文件字节不变，不新增 extensions/
    assert source.read_bytes() == before
    assert not (workspaces.workspace_dir(workspace_id) / "extensions").exists()

    # 审计：actor 是调用方显式传的值，不是默认 web
    audit = client.get("/api/ontology/session-graph/audit").json()["entries"]
    write_entry = next(item for item in audit if item["action"] == "session_graph_write")
    assert write_entry["actor"] == "review-bot"
    assert write_entry["actor_type"] == "agent"
    assert write_entry["actor_source"] == "body"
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


# ---------------------------------------------------------------- #412 重建 / 替换

TYPED_TTL = """@prefix ex: <http://example.org/typed#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .

<http://example.org/typed#> a owl:Ontology .
ex:Invoice a owl:Class .
ex:amount a owl:DatatypeProperty ; rdfs:range xsd:decimal .
ex:count a owl:DatatypeProperty ; rdfs:range xsd:integer .
ex:signed a owl:DatatypeProperty ; rdfs:range xsd:date .
"""


def test_session_graph_repeat_does_not_grow_derived_edges(restore_engine):
    """#412 P5：同一批断言连提四次，图规模恒定（派生不跨批累积）。"""
    assert _upload(BASE_TTL).status_code == 200
    totals = []
    added = []
    for _ in range(4):
        r = client.post("/api/ontology/session-graph", json=BATCH)
        assert r.status_code == 200, r.text
        totals.append(r.json()["triples_total"])
        added.append(r.json()["triples_added"])
    assert len(set(totals)) == 1
    assert added[0] > 0
    assert added[1:] == [0, 0, 0]


def test_session_graph_replace_only_affected_records(restore_engine):
    """#412 P3：replace 只替换本批记录名，其他记录保留。"""
    assert _upload(BASE_TTL).status_code == 200
    first = {"records": [
        {"id": "c1", "types": ["Contract"], "literals": {"amount": 100}},
        {"id": "c2", "types": ["Contract"], "literals": {"amount": 200}},
    ]}
    assert client.post("/api/ontology/session-graph", json=first).status_code == 200

    replaced = {"records": [
        {"id": "c1", "types": ["Contract"], "literals": {"amount": 300}},
    ], "replace": True}
    r = client.post("/api/ontology/session-graph", json=replaced)
    assert r.status_code == 200, r.text
    assert r.json()["replace"] is True

    rows = client.post("/api/query", json={"sparql": """
        SELECT ?c ?amount WHERE {
          ?c a <http://example.org/sg#Contract> ;
             <http://example.org/sg#amount> ?amount .
        } ORDER BY ?c
    """}).json()["results"]
    assert rows == [
        {"c": "c1", "amount": "300"},
        {"c": "c2", "amount": "200"},
    ]


def test_session_graph_replace_removes_stale_derived_types(restore_engine):
    """#412：替换断言后，上一批派生类型不再残留。"""
    assert _upload(BASE_TTL).status_code == 200
    assert client.post("/api/ontology/session-graph", json={
        "records": [{"id": "c1", "types": ["Contract"]}],
    }).status_code == 200
    types = client.post("/api/types", json={"individual": "c1"}).json()["types"]
    assert {"Contract", "Party"} <= set(types)

    replaced = {"records": [{"id": "c1", "types": ["Party"]}], "replace": True}
    assert client.post("/api/ontology/session-graph", json=replaced).status_code == 200
    types = client.post("/api/types", json={"individual": "c1"}).json()["types"]
    assert "Party" in types
    assert "Contract" not in types


def test_session_graph_audit_records_batch_shape(restore_engine):
    """#412 验收 5：审计能看到每批断言条数与 replace 标记。"""
    assert _upload(BASE_TTL).status_code == 200
    r = client.post("/api/ontology/session-graph", json={
        **BATCH, "replace": True, "actor_type": "agent", "actor": "review-bot",
    })
    assert r.status_code == 200
    entry = next(
        item for item in client.get("/api/ontology/session-graph/audit").json()["entries"]
        if item["action"] == "session_graph_write"
    )
    assert entry["replace"] is True
    assert entry["assertions"] == 3
    assert entry["record_count"] == 1
    assert entry["actor"] == "review-bot"


# ---------------------------------------------------------------- #413 P4 字面量类型 / 标注

def test_session_graph_typed_literals_by_range(restore_engine):
    """#413 P4：按 rdfs:range 定型；decimal 的 SUM 精确、数值比较可用。"""
    assert _upload(TYPED_TTL, "typed.ttl").status_code == 200
    r = client.post("/api/ontology/session-graph", json={"records": [
        {"id": "i1", "types": ["Invoice"],
         "literals": {"amount": "0.1", "count": 1, "signed": "2024-01-05"}},
        {"id": "i2", "types": ["Invoice"],
         "literals": {"amount": "0.2", "count": 2, "signed": "2024-01-06"}},
    ]})
    assert r.status_code == 200, r.text

    total = client.post("/api/query", json={"sparql": """
        SELECT (SUM(?amount) AS ?sum) WHERE {
          ?i <http://example.org/typed#amount> ?amount .
        }
    """}).json()["results"]
    assert total == [{"sum": "0.3"}]

    filtered = client.post("/api/query", json={"sparql": """
        SELECT ?i ?amount WHERE {
          ?i <http://example.org/typed#amount> ?amount .
          FILTER(?amount > 0.15)
        }
    """}).json()["results"]
    assert filtered == [{"i": "i2", "amount": "0.2"}]

    datatypes = client.post("/api/query", json={"sparql": """
        SELECT (DATATYPE(?amount) AS ?dt) WHERE {
          ?i <http://example.org/typed#amount> ?amount .
        } LIMIT 1
    """}).json()["results"]
    assert datatypes[0]["dt"] == "decimal"

    bad = client.post("/api/ontology/session-graph", json={
        "records": [{"id": "i3", "types": ["Invoice"], "literals": {"count": 1.5}}],
    })
    assert bad.status_code == 400
    assert "count" in bad.json()["detail"] and "整数" in bad.json()["detail"]


def test_session_graph_annotation_predicates_allowed(restore_engine):
    """#413 P4：label / skos 标注可写，只进标注层，不写 TBox、不产生类型。"""
    assert _upload(BASE_TTL).status_code == 200
    r = client.post("/api/ontology/session-graph", json={
        "records": [{
            "id": "c_label",
            "literals": {"label": "合同一", "prefLabel": "C-1"},
        }],
    })
    assert r.status_code == 200, r.text
    assert r.json()["triples_added"] == 2

    labels = client.post("/api/query", json={"sparql": """
        SELECT ?label ?pref WHERE {
          <http://example.org/sg#c_label> <http://www.w3.org/2000/01/rdf-schema#label> ?label ;
              <http://www.w3.org/2004/02/skos/core#prefLabel> ?pref .
        }
    """}).json()["results"]
    assert labels == [{"label": "合同一", "pref": "C-1"}]
    assert client.post("/api/types", json={"individual": "c_label"}).json()["types"] == []


# ---------------------------------------------------------------- #414 actor 取值统一

def test_session_graph_delete_actor_from_query(restore_engine):
    assert _upload(BASE_TTL).status_code == 200
    assert client.post("/api/ontology/session-graph", json=BATCH).status_code == 200
    r = client.request(
        "DELETE", "/api/ontology/session-graph",
        params={"actor_type": "agent", "actor": "query-bot"},
    )
    assert r.status_code == 200, r.text
    entry = next(
        item for item in client.get("/api/ontology/session-graph/audit").json()["entries"]
        if item["action"] == "session_graph_clear"
    )
    assert entry["actor"] == "query-bot"
    assert entry["actor_type"] == "agent"
    assert entry["actor_source"] == "query"


def test_session_graph_delete_actor_conflict_is_400(restore_engine):
    assert _upload(BASE_TTL).status_code == 200
    r = client.request(
        "DELETE", "/api/ontology/session-graph",
        params={"actor": "query-bot"}, json={"actor": "body-bot"},
    )
    assert r.status_code == 400
    assert r.json()["detail"]["error"] == "actor_conflict"

    # 一致时不算冲突
    ok = client.request(
        "DELETE", "/api/ontology/session-graph",
        params={"actor": "same-bot"}, json={"actor": "same-bot"},
    )
    assert ok.status_code == 200, ok.text


def test_session_graph_delete_accepts_body_actor(restore_engine):
    assert _upload(BASE_TTL).status_code == 200
    assert client.post("/api/ontology/session-graph", json=BATCH).status_code == 200
    r = client.request(
        "DELETE", "/api/ontology/session-graph", json={"actor": "body-bot"},
    )
    assert r.status_code == 200, r.text
    entry = next(
        item for item in client.get("/api/ontology/session-graph/audit").json()["entries"]
        if item["action"] == "session_graph_clear"
    )
    assert entry["actor"] == "body-bot"
    assert entry["actor_source"] == "body"


def test_session_graph_post_rejects_explicit_empty_actor(restore_engine):
    assert _upload(BASE_TTL).status_code == 200
    r = client.post("/api/ontology/session-graph", json={**BATCH, "actor": "  "})
    assert r.status_code == 400
    assert "actor" in r.json()["detail"]


def test_session_graph_replace_empty_record_clears_old_assertions(restore_engine):
    """#412：只给 id 的空记录 + replace 用来清空一条旧记录。"""
    assert _upload(BASE_TTL).status_code == 200
    assert client.post("/api/ontology/session-graph", json=BATCH).status_code == 200
    assert _rows()

    r = client.post("/api/ontology/session-graph", json={
        "records": [{"id": "contract_1"}], "replace": True,
    })
    assert r.status_code == 200, r.text
    assert r.json()["assertions"] == 0
    assert _rows() == []


# ---------------------------------------------------------------- #417 actor 传错位置

def test_session_graph_post_rejects_actor_in_query(restore_engine):
    """#417 R1：两处 POST 的 actor 只从 body 取；query 出现即 400。"""
    assert _upload(BASE_TTL).status_code == 200
    r = client.post(
        "/api/ontology/session-graph?actor=probe",
        json={"records": [{"id": "c1", "types": ["Contract"]}]},
    )
    assert r.status_code == 400
    assert r.json()["detail"]["error"] == "actor_in_query"

    # query 与 body 同时给也 400（不搞静默优先）
    r = client.post(
        "/api/ontology/session-graph?actor=aaa",
        json={"records": [{"id": "c1", "types": ["Contract"]}], "actor": "bbb"},
    )
    assert r.status_code == 400
    assert r.json()["detail"]["error"] == "actor_in_query"

    r = client.post(
        "/api/ontology/session-graph?actor_type=agent",
        json={"records": [{"id": "c1", "types": ["Contract"]}]},
    )
    assert r.status_code == 400
    assert r.json()["detail"]["error"] == "actor_in_query"


def test_session_graph_default_actor_source(restore_engine):
    """#417 R2/R3：未传 actor 时回显缺省值，审计记 default。"""
    assert _upload(BASE_TTL).status_code == 200
    r = client.post("/api/ontology/session-graph", json={
        "records": [{"id": "c1", "types": ["Contract"]}],
    })
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["actor_type"] == "human"
    assert body["actor"] == "web"
    entry = next(
        item for item in client.get("/api/ontology/session-graph/audit").json()["entries"]
        if item["action"] == "session_graph_write"
    )
    assert entry["actor_source"] == "default"


def test_session_graph_delete_default_actor_source(restore_engine):
    assert _upload(BASE_TTL).status_code == 200
    r = client.request("DELETE", "/api/ontology/session-graph")
    assert r.status_code == 200
    entry = next(
        item for item in client.get("/api/ontology/session-graph/audit").json()["entries"]
        if item["action"] == "session_graph_clear"
    )
    assert entry["actor_source"] == "default"
