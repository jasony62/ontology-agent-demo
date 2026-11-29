"""#407：判定结论落成资源——逐条裁决 + 明细 + 内容哈希 + actor。

验收对应 issue §四：
  1. 返回逐条裁决、命中行数、明细、内容哈希、actor；
  2. 回查仍在，actor 是调用方显式传的值；
  3. 同一批数据重判生成两条可对照的 run，可按批次哈希回查；
  4. 判定 fail（发现违规）与 CQ fail（答案不符）不混，run 分目录存放；
  5. 不改 CQ 回归的 expect 方向与现有 run 形状。
"""

import os
import sys

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from api.main import app  # noqa: E402
from api import workspaces  # noqa: E402

client = TestClient(app)

ONTOLOGY = """@prefix ex: <http://example.org/jd#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .

<http://example.org/jd#> a owl:Ontology .
ex:Contract a owl:Class .
ex:Party a owl:Class .
ex:party a owl:ObjectProperty .
ex:amount a owl:DatatypeProperty .
ex:existing_party a ex:Party .
"""

GOOD_BATCH = {
    "records": [{
        "id": "contract_1",
        "types": ["Contract"],
        "literals": {"amount": 100},
        "links": {"party": "existing_party"},
    }],
}

BAD_BATCH = {
    "records": [{
        "id": "contract_2",
        "types": ["Contract"],
        "literals": {"amount": 50},
    }],
}

CHECKS = [
    {
        "id": "C1",
        "title": "合同必须有甲方",
        "severity": "high",
        "query": """
            SELECT ?record ?slot WHERE {
              ?record a <http://example.org/jd#Contract> .
              FILTER NOT EXISTS { ?record <http://example.org/jd#party> ?party }
              BIND("party" AS ?slot)
            }
        """,
    },
    {
        "id": "C2",
        "title": "合同必须有金额",
        "severity": "medium",
        "query": """
            SELECT ?record WHERE {
              ?record a <http://example.org/jd#Contract> .
              FILTER NOT EXISTS { ?record <http://example.org/jd#amount> ?amount }
            }
        """,
    },
]


def _upload(text: str = ONTOLOGY, name: str = "contracts.ttl"):
    return client.post(
        "/api/ontology/load",
        files={"file": (name, text.encode("utf-8"), "text/plain")},
    )


def _judge(records=None, checks=None, **extra):
    payload = {"checks": checks or CHECKS, "actor_type": "agent", "actor": "review-bot", **extra}
    if records is not None:
        payload["records"] = records
    return client.post("/api/ontology/judgements", json=payload)


def test_judgement_finds_violations_with_details(restore_engine):
    assert _upload().status_code == 200
    r = _judge(records=BAD_BATCH["records"])
    assert r.status_code == 200, r.text
    run = r.json()

    assert run["kind"] == "judgement"
    assert run["verdict"] == "fail"
    assert run["summary"] == {"checks": 2, "pass": 1, "fail": 1, "error": 0, "violations": 1}
    assert run["actor"] == "review-bot"
    assert run["actor_type"] == "agent"
    assert run["batch_hash"].startswith("sha256:")
    assert run["hash_scope"] == "batch"
    assert run["record_count"] == 1

    c1 = next(item for item in run["checks"] if item["id"] == "C1")
    assert c1["verdict"] == "fail"
    assert c1["hit_count"] == 1
    assert c1["details"] == [{"record": "contract_2", "slot": "party"}]
    assert c1["truncated"] is False
    assert c1["error"] is None

    c2 = next(item for item in run["checks"] if item["id"] == "C2")
    assert c2["verdict"] == "pass"
    assert c2["hit_count"] == 0


def test_judgement_pass_when_no_violation(restore_engine):
    assert _upload().status_code == 200
    r = _judge(records=GOOD_BATCH["records"])
    assert r.status_code == 200, r.text
    assert r.json()["verdict"] == "pass"
    assert r.json()["summary"]["violations"] == 0


def test_judgement_is_queryable_by_batch_hash(restore_engine):
    assert _upload().status_code == 200
    first = _judge(records=BAD_BATCH["records"]).json()
    second = _judge(records=BAD_BATCH["records"]).json()
    assert first["run_id"] != second["run_id"]
    assert first["batch_hash"] == second["batch_hash"]

    r = client.get("/api/ontology/judgements", params={"batch_hash": first["batch_hash"]})
    assert r.status_code == 200
    runs = r.json()["runs"]
    assert {first["run_id"], second["run_id"]} <= {run["run_id"] for run in runs}
    assert all(run["batch_hash"] == first["batch_hash"] for run in runs)
    assert all(run["actor"] == "review-bot" for run in runs)


def test_judgement_writes_separate_runs_dir(restore_engine):
    """判定 run 与 CQ run 分目录：CQ 的 list_runs / JUnit 不会被污染。"""
    assert _upload().status_code == 200
    run = _judge(records=GOOD_BATCH["records"]).json()

    current = workspaces.get_current()
    directory = workspaces.workspace_dir(current["current_id"]) / "runs"
    assert (directory / "judgement" / f"{run['run_id']}.json").is_file()
    # CQ 回归目录顶层不应出现判定 run
    assert list(directory.glob("*.json")) == []

    cq_runs = client.get("/api/domains/current/cq/runs").json()["runs"]
    assert cq_runs == []


def test_judgement_batch_hash_matches_session_graph(restore_engine):
    assert _upload().status_code == 200
    session = client.post("/api/ontology/session-graph", json=BAD_BATCH)
    assert session.status_code == 200
    run = _judge(records=BAD_BATCH["records"]).json()
    assert run["batch_hash"] == session.json()["batch_hash"]


def test_judgement_graph_scope_without_records():
    """不带记录也能判定当前图；哈希口径如实标 graph（不假装是批次）。"""
    r = _judge(checks=[{
        "id": "C1",
        "query": "SELECT ?s WHERE { ?s a <http://example.org/nope#Nothing> }",
    }])
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["hash_scope"] == "graph"
    assert body["verdict"] == "pass"


def test_judgement_rejects_non_select_and_duplicate_ids():
    r = _judge(checks=[{"id": "X", "query": "ASK { ?s ?p ?o }"}])
    assert r.status_code == 400
    assert "SELECT" in r.json()["detail"]

    r = _judge(checks=[
        {"id": "X", "query": "SELECT ?s WHERE { ?s ?p ?o }"},
        {"id": "X", "query": "SELECT ?s WHERE { ?s ?p ?o }"},
    ])
    assert r.status_code == 400
    assert "重复" in r.json()["detail"]


def test_judgement_check_error_does_not_count_as_pass(restore_engine):
    assert _upload().status_code == 200
    bad = _judge(checks=[{
        "id": "BROKEN",
        "query": "SELECT ?s WHERE { this is not sparql }",
    }])
    assert bad.status_code == 200, bad.text
    body = bad.json()
    # 跑挂不能读成「通过」：整体 error，明细里带错误原因
    assert body["verdict"] == "error"
    assert body["summary"]["error"] == 1
    assert body["checks"][0]["error"]
