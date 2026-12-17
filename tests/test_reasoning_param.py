"""#416：`reasoning` 参数——断言图（none）vs 推理闭包（owlrl）。

验收对应 issue §四：
  1. 缺类型检查在 none 上 1 行、owlrl 上 0 行；run.reasoning / hash 对应实际图；
  2. 同一会话两次判定（无写入）哈希相同；切换 reasoning 后哈希变化且可复算；
  3. materialized 的 asserted 口径含会话断言，source 口径另给；
  4. reasoning 传 true/false 或其他值 → 400。
"""

import os
import sys

from fastapi.testclient import TestClient

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import api.main as M  # noqa: E402
from api import session_graph as SG  # noqa: E402
from api.main import app  # noqa: E402

client = TestClient(app)

ONTOLOGY = """@prefix ex: <http://example.org/rs#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .

<http://example.org/rs#> a owl:Ontology .
ex:Contract a owl:Class .
ex:Party a owl:Class .
ex:party a owl:ObjectProperty ; rdfs:range ex:Party .
"""

BATCH = {
    "records": [{
        "id": "c1",
        "types": ["Contract"],
        "links": {"party": "p1"},
    }],
}

MISSING_TYPE = """
SELECT ?p WHERE {
  ?c a <http://example.org/rs#Contract> ;
     <http://example.org/rs#party> ?p .
  FILTER NOT EXISTS { ?p a <http://example.org/rs#Party> }
}
"""


def _upload():
    return client.post(
        "/api/ontology/load",
        files={"file": ("rs.ttl", ONTOLOGY.encode("utf-8"), "text/plain")},
    )


def _apply():
    return client.post("/api/ontology/session-graph", json={
        **BATCH, "actor_type": "agent", "actor": "review-bot",
    })


def _judge(reasoning_marker="__default__", **extra):
    payload = {
        "checks": [{"id": "MISSING", "query": MISSING_TYPE}],
        "actor_type": "agent",
        "actor": "review-bot",
        **extra,
    }
    if reasoning_marker != "__default__":
        payload["reasoning"] = reasoning_marker
    return client.post("/api/ontology/judgements", json=payload)


def test_query_reasoning_none_vs_owlrl(restore_engine):
    assert _upload().status_code == 200
    assert _apply().status_code == 200

    none = client.post("/api/query", json={"sparql": MISSING_TYPE, "reasoning": "none"})
    assert none.status_code == 200
    # p1 断言上没有 Party；none 如实返回缺类型
    assert none.json()["results"] == [{"p": "p1"}]

    # /api/query 默认仍是 owlrl（既有调用方不变）
    default = client.post("/api/query", json={"sparql": MISSING_TYPE})
    assert default.json()["results"] == []

    owl = client.post("/api/query", json={"sparql": MISSING_TYPE, "reasoning": "owlrl"})
    assert owl.json()["results"] == []


def test_judgement_default_none_and_hash_covers_judged_graph(restore_engine):
    assert _upload().status_code == 200
    assert _apply().status_code == 200

    none = _judge().json()
    assert none["reasoning"] == "none"
    assert none["verdict"] == "fail"
    assert none["checks"][0]["hit_count"] == 1
    assert none["batch_hash"] == SG.canonical_hash(M.ENGINE.asserted)

    owl = _judge("owlrl").json()
    assert owl["reasoning"] == "owlrl"
    assert owl["verdict"] == "pass"
    assert owl["checks"][0]["hit_count"] == 0
    assert owl["batch_hash"] == SG.canonical_hash(M.ENGINE.g)
    assert owl["batch_hash"] != none["batch_hash"]

    # 同一图两次判定（无写入）哈希相同
    again = _judge().json()
    assert again["batch_hash"] == none["batch_hash"]


def test_materialized_asserted_includes_session_assertions(restore_engine):
    assert _upload().status_code == 200
    base = client.get("/api/ontology/materialized").json()["stats"]
    assert base["triples_source"] == base["triples_asserted"]

    assert _apply().status_code == 200
    stats = client.get("/api/ontology/materialized").json()["stats"]
    # 两条会话断言：c1 的类型 + party 边
    assert stats["triples_source"] == base["triples_source"]
    assert stats["triples_asserted"] == base["triples_asserted"] + 2
    # #646 P0-1：统一集合差口径（BNode 重标识时不能再做 len(g)-len(asserted)）。
    assert stats["inferred_added"] == stats["triples_materialized"] - stats["asserted_in_graph"]

    asserted = client.get("/api/ontology/materialized").json()["asserted"]
    node_ids = {node["id"] for node in asserted["nodes"]}
    assert {"c1", "p1"} <= node_ids


def test_invalid_reasoning_is_400(restore_engine):
    assert _upload().status_code == 200
    for value in (True, False, "nope", 1, None):
        r = client.post("/api/query", json={"sparql": "ASK { ?s ?p ?o }", "reasoning": value})
        assert r.status_code == 400, (value, r.text)
        assert "reasoning" in str(r.json()["detail"])

    for value in (True, False, "nope", None):
        r = _judge(value)
        assert r.status_code == 400, (value, r.text)
        assert "reasoning" in str(r.json()["detail"])
