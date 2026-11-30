"""判定资源（#407）与后续修正（#411 / #413）。

验收对应 issue：
  - #407：逐条裁决、命中行数、明细、内容哈希、actor；run 与 CQ 回归分目录；
  - #411 P1：summary 按 mode 分桶，violations 只数 violation 桶；
  - #411 P2：run 的 batch_hash 覆盖判定范围（整图），last_batch_hash 记录最后一批；
  - #413 P7：severity 自由字符串 + 可选 severity_rank 排序。
"""

import os
import sys

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import api.main as M  # noqa: E402
from api import session_graph as SG  # noqa: E402
from api import workspaces  # noqa: E402
from api.main import app  # noqa: E402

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

MIXED_CHECKS = [
    {
        "id": "V1",
        "mode": "violation",
        "title": "合同必须有甲方",
        "query": CHECKS[0]["query"],
    },
    {
        "id": "O1",
        "mode": "ok",
        "title": "至少有一份合同",
        "query": "SELECT ?record WHERE { ?record a <http://example.org/jd#Contract> }",
    },
    {
        "id": "O2",
        "mode": "ok",
        "title": "合同带甲方",
        "query": """
            SELECT ?record WHERE {
              ?record a <http://example.org/jd#Contract> ;
                      <http://example.org/jd#party> ?party .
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
    # #411 P1：summary 按 mode 分桶；缺省即 violation
    assert run["summary"]["checks"] == 2
    assert run["summary"]["errors"] == 0
    assert run["summary"]["modes"] == {
        "violation": {
            "checks": 2, "pass": 1, "fail": 1, "error": 0,
            "hits": 1, "violations": 1, "verdict": "fail",
        },
    }
    assert run["actor"] == "review-bot"
    assert run["actor_type"] == "agent"
    assert run["reasoning"] == "none"
    assert run["batch_hash"].startswith("sha256:")
    assert run["last_batch_hash"].startswith("sha256:")
    assert run["batch_hash"] != run["last_batch_hash"]
    assert run["hash_scope"] == "batch"
    assert run["record_count"] == 1

    c1 = next(item for item in run["checks"] if item["id"] == "C1")
    assert c1["mode"] == "violation"
    assert c1["verdict"] == "fail"
    assert c1["hit_count"] == 1
    assert c1["violations"] == 1
    assert c1["details"] == [{"record": "contract_2", "slot": "party"}]
    assert c1["truncated"] is False
    assert c1["error"] is None

    c2 = next(item for item in run["checks"] if item["id"] == "C2")
    assert c2["verdict"] == "pass"
    assert c2["hit_count"] == 0
    assert c2["violations"] == 0


def test_judgement_pass_when_no_violation(restore_engine):
    assert _upload().status_code == 200
    r = _judge(records=GOOD_BATCH["records"])
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["verdict"] == "pass"
    assert body["summary"]["modes"]["violation"]["violations"] == 0


def test_judgement_mixed_modes_bucket_violations_only(restore_engine):
    """#411 P1：mode=ok 的命中行不算违规；违规只数 violation 桶。"""
    assert _upload().status_code == 200
    r = _judge(records=BAD_BATCH["records"], checks=MIXED_CHECKS)
    assert r.status_code == 200, r.text
    body = r.json()

    violation = body["summary"]["modes"]["violation"]
    ok = body["summary"]["modes"]["ok"]
    assert violation == {
        "checks": 1, "pass": 0, "fail": 1, "error": 0,
        "hits": 1, "violations": 1, "verdict": "fail",
    }
    assert ok == {
        "checks": 2, "pass": 1, "fail": 1, "error": 0,
        "hits": 1, "violations": 0, "verdict": "fail",
    }
    # 总违规 = 1，而不是 1（violation）+ 1（ok 命中）
    assert sum(bucket["violations"] for bucket in body["summary"]["modes"].values()) == 1
    assert body["verdict"] == "fail"

    by_id = {item["id"]: item for item in body["checks"]}
    assert by_id["V1"]["verdict"] == "fail"
    assert by_id["V1"]["violations"] == 1
    assert by_id["O1"]["verdict"] == "pass"
    assert by_id["O1"]["violations"] == 0
    # ok 模式：没有命中 = 缺证据 → fail，但不计违规
    assert by_id["O2"]["verdict"] == "fail"
    assert by_id["O2"]["violations"] == 0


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


def test_judgement_hash_covers_judged_graph(restore_engine):
    """#411 P2 / #416 R5：batch_hash 覆盖实际判定的图，last_batch_hash 另记。"""
    assert _upload().status_code == 200
    session = client.post("/api/ontology/session-graph", json=BAD_BATCH)
    assert session.status_code == 200
    batch_hash = session.json()["batch_hash"]

    first = _judge().json()
    assert first["reasoning"] == "none"
    assert first["hash_scope"] == "session"
    assert first["batch_hash"] == SG.canonical_hash(M.ENGINE.asserted)
    assert first["last_batch_hash"] == batch_hash

    # 切换判定的图：owlrl → 闭包哈希，和 none 不同
    owl = _judge(reasoning="owlrl").json()
    assert owl["reasoning"] == "owlrl"
    assert owl["batch_hash"] == SG.canonical_hash(M.ENGINE.g)
    assert owl["batch_hash"] != first["batch_hash"]

    # 中间无写入：同一 reasoning 两次判定哈希相同
    second = _judge().json()
    assert second["batch_hash"] == first["batch_hash"]

    # 提交第二批后：断言图哈希变化，last_batch_hash 跟着最后一批走
    second_batch = {"records": [{
        "id": "contract_3", "types": ["Contract"], "literals": {"amount": 9},
    }]}
    applied = client.post("/api/ontology/session-graph", json=second_batch)
    assert applied.status_code == 200
    third = _judge().json()
    assert third["batch_hash"] != first["batch_hash"]
    assert third["batch_hash"] == SG.canonical_hash(M.ENGINE.asserted)
    assert third["last_batch_hash"] == applied.json()["batch_hash"]


def test_judgement_batch_hash_matches_session_graph(restore_engine):
    assert _upload().status_code == 200
    session = client.post("/api/ontology/session-graph", json=BAD_BATCH)
    assert session.status_code == 200
    run = _judge(records=BAD_BATCH["records"]).json()
    # 随带 records 时：整图哈希覆盖判定范围，last_batch_hash 才是这一批
    assert run["last_batch_hash"] == session.json()["batch_hash"]
    assert run["batch_hash"] != run["last_batch_hash"]


def test_judgement_graph_scope_without_records():
    """不带记录也能判定当前图；哈希口径如实标 graph（不假装是批次）。"""
    r = _judge(checks=[{
        "id": "C1",
        "query": "SELECT ?s WHERE { ?s a <http://example.org/nope#Nothing> }",
    }])
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["hash_scope"] == "graph"
    assert body["last_batch_hash"] is None
    assert body["verdict"] == "pass"


def test_judgement_severity_is_free_string_with_optional_rank(restore_engine):
    """#413 P7：领域自有分级可用；severity_rank 只影响排序。"""
    assert _upload().status_code == 200
    r = _judge(checks=[
        {"id": "S1", "severity": "一般", "severity_rank": 1,
         "query": "SELECT ?s WHERE { ?s a <http://example.org/jd#Contract> }"},
        {"id": "S2", "severity": "致命", "severity_rank": 9,
         "query": "SELECT ?s WHERE { ?s a <http://example.org/jd#Contract> }"},
    ])
    assert r.status_code == 200, r.text
    checks = r.json()["checks"]
    assert [item["id"] for item in checks] == ["S2", "S1"]
    assert checks[0]["severity"] == "致命"
    assert checks[0]["severity_rank"] == 9.0


def test_judgement_severity_and_rank_validation(restore_engine):
    assert _upload().status_code == 200
    too_long = "x" * 33
    bad_severity = _judge(checks=[{
        "id": "S", "severity": too_long,
        "query": "SELECT ?s WHERE { ?s a <http://example.org/jd#Contract> }",
    }])
    assert bad_severity.status_code == 400
    assert "severity" in bad_severity.json()["detail"]

    bad_rank = _judge(checks=[{
        "id": "S", "severity_rank": "high",
        "query": "SELECT ?s WHERE { ?s a <http://example.org/jd#Contract> }",
    }])
    assert bad_rank.status_code == 400
    assert "severity_rank" in bad_rank.json()["detail"]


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
    assert body["summary"]["errors"] == 1
    assert body["summary"]["modes"]["violation"]["error"] == 1
    assert body["checks"][0]["error"]


def test_judgement_rejects_actor_in_query():
    """#417 R1：judgements 的 actor 也只从 body 取。"""
    r = client.post(
        "/api/ontology/judgements?actor=probe",
        json={"checks": [{"id": "X", "query": "SELECT ?s WHERE { ?s ?p ?o }"}]},
    )
    assert r.status_code == 400
    assert r.json()["detail"]["error"] == "actor_in_query"
