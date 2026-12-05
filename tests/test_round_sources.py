"""轮次载体覆盖四源（#446）：题集审计 / 回归 run / 迭代档案也贴 round_id。"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import os

import pytest
from fastapi.testclient import TestClient

import api.main as M
from cq import cq_store, training_service
from cq.training_log import read_events

ROUND = "R01-20261205"

_SERVER_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "mcp", "mcp_server.py"
)
_spec = importlib.util.spec_from_file_location("_mcp_server_round_sources_test", _SERVER_PATH)
mcp_server = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mcp_server)


@pytest.fixture()
def ws(monkeypatch, tmp_path):
    monkeypatch.setenv("ONTOLOGY_WORKSPACES_ROOT", str(tmp_path))
    oid, _ = M._cq_identity()
    cq_store.save_set(oid, {
        "suite": "t", "version": 1,
        "cases": [{"id": "Q1", "cq": "本体里有哪些类？", "expected_type": "retrieval"}],
    })
    return oid


def _run(run_id: str, *, round_id: str = "") -> dict:
    run = {
        "run_id": run_id,
        "ran_at": "2026-12-05T10:00:00+00:00",
        "suite": "t",
        "total": 1, "pass": 1, "fail": 0, "cannot_tell": 0, "not_tested": 0,
        "coverage_real": 1.0,
        "cases": [{"id": "Q1", "state": "pass"}],
        "actor_type": "human",
        "actor": "web",
    }
    if round_id:
        run["round_id"] = round_id
    return run


def _save_run(ws: str, run: dict) -> None:
    path = cq_store.save_run(ws, run)
    training_service.auto_regression_event(ws, run, f"runs/{path.name}")


def test_round_query_returns_training_audit_regression_iteration(ws):
    """验收 1：同轮四源各写一条，按轮查询四类 source 都在。"""
    training_service.training_write(ws, "gate_result", {
        "gate": "G1", "status": "pass", "round_id": ROUND,
    })
    cq_store.save_set(ws, cq_store.get_set(ws), round_id=ROUND)
    _save_run(ws, _run("r-round", round_id=ROUND))
    training_service.iteration_write(
        ws, business_translation="补齐轮次载体", status="applied", round_id=ROUND,
    )

    body = training_service.timeline(ws, round_id=ROUND, limit=1000)
    assert {item["source"] for item in body["items"]} == {
        "training", "audit", "regression", "iteration",
    }
    assert all(item["round_id"] == ROUND for item in body["items"])
    # 题集审计行真的带出了轮次号，不只是时间线视图。
    audits = cq_store.read_audit(ws, limit=1000)
    assert any(entry.get("round_id") == ROUND for entry in audits)


def test_regression_rest_round_id_lands_on_run_and_event(ws):
    """验收 2：REST 全量回归传 round_id → run 与 regression_run 事件同值，两处都能查到。"""
    client = TestClient(M.app)
    response = client.post("/api/domains/current/cq/regression/run", json={"round_id": ROUND})
    assert response.status_code == 200, response.text
    assert response.json()["round_id"] == ROUND

    latest = cq_store.list_runs(ws, limit=1)[0]
    assert latest["round_id"] == ROUND
    events = [event for event in read_events(ws) if event["event"] == "regression_run"]
    assert events[-1]["content"]["round_id"] == ROUND

    body = training_service.timeline(ws, round_id=ROUND, limit=1000)
    kinds = [item["kind"] for item in body["items"] if item["source"] == "regression"]
    assert "regression_run" in kinds


def test_sources_without_round_id_stay_legacy_and_are_counted(ws):
    """验收 3：不传 round_id 仍可写 / 可读；按轮查询排除它们，按源拆分里能看到。"""
    _save_run(ws, _run("r-legacy"))
    training_service.iteration_write(ws, business_translation="旧调用方")
    training_service.training_write(ws, "gate_result", {
        "gate": "G2", "status": "pass", "round_id": ROUND,
    })

    body = training_service.timeline(ws, round_id=ROUND, limit=1000)
    assert [item["source"] for item in body["items"]] == ["training"]
    assert body["unassigned_by_source"]["audit"] == 1  # fixture 建集审计
    assert body["unassigned_by_source"]["regression"] == 1
    assert body["unassigned_by_source"]["iteration"] == 1
    assert body["unassigned_by_source"]["training"] >= 1  # 迭代事件 + 无轮次的回归事件
    assert body["unassigned_count"] == sum(body["unassigned_by_source"].values())


def test_unassigned_query_covers_all_four_sources(ws):
    """验收 4：__unassigned__ 返回四源里没贴轮次的条目，按源计数与返回条数对得上。"""
    _save_run(ws, _run("r-loose"))
    training_service.iteration_write(ws, business_translation="未归属迭代")
    training_service.training_write(ws, "gate_result", {"gate": "G3", "status": "pass"})

    body = training_service.timeline(
        ws, round_id=training_service.UNASSIGNED_ROUND, limit=1000,
    )
    assert {item["source"] for item in body["items"]} == {
        "training", "audit", "regression", "iteration",
    }
    assert all(item["round_id"] == "" for item in body["items"])
    counts = {
        source: sum(1 for item in body["items"] if item["source"] == source)
        for source in training_service.TIMELINE_SOURCES
    }
    assert body["unassigned_by_source"] == counts
    assert body["unassigned_count"] == len(body["items"])


def test_invalid_round_id_is_rejected_by_all_four_writes(ws):
    """验收 5：空格 / 中文 / 超长按同一把尺子拒绝，四源都不落盘。"""
    before_events = len(read_events(ws))
    before_audits = len(cq_store.read_audit(ws, limit=1000))
    before_runs = len(cq_store.list_runs(ws, limit=1000))

    with pytest.raises(ValueError, match="round_id"):
        cq_store.save_set(ws, cq_store.get_set(ws), round_id="R 01")
    with pytest.raises(ValueError, match="round_id"):
        cq_store.import_set(
            ws, cq_store.export_text(ws).encode("utf-8"), round_id="轮次一",
        )
    with pytest.raises(training_service.TrainingError) as iteration_error:
        training_service.iteration_write(
            ws, business_translation="坏轮次", round_id="R" * 65,
        )
    assert iteration_error.value.code == "invalid_round_id"

    client = TestClient(M.app)
    response = client.post(
        "/api/domains/current/cq/regression/run", json={"round_id": "R 01"},
    )
    assert response.status_code == 400
    assert "round_id" in response.text

    server = mcp_server.build_cq_server(lambda: None, lambda: (ws, None))
    for tool, payload in (
        ("cq_set_write", {"suite": "t", "cases": [], "round_id": "R 01"}),
        ("cq_regression", {"round_id": "R 01"}),
        ("cq_iteration_write", {"business_translation": "x", "round_id": "R 01"}),
    ):
        result = asyncio.run(server.call_tool(tool, payload))
        body = result.structured_content
        if body is None:
            body = json.loads(result.content[0].text)
        assert body["ok"] is False
        assert body["error"]["code"] == "invalid_round_id"

    assert len(read_events(ws)) == before_events
    assert len(cq_store.read_audit(ws, limit=1000)) == before_audits
    assert len(cq_store.list_runs(ws, limit=1000)) == before_runs


def _cache_audit(ws: str) -> dict:
    """`record_run_cache` 写回覆盖率的那条审计行（system/system 的整集 save）。"""
    rows = [
        entry for entry in cq_store.read_audit(ws, limit=1000)
        if entry.get("action") == "save"
        and entry.get("actor_type") == "system"
        and entry.get("actor") == "system"
        and (entry.get("after") or {}).get("run")
    ]
    assert rows, "没有找到覆盖率写回的审计行"
    return rows[0]


def test_record_run_cache_audit_carries_round_rest(ws):
    """验收 1 / 4：REST 带 round_id 时，写回缓存的审计行也归轮，按轮只剩 seed 未归属。"""
    client = TestClient(M.app)
    response = client.post("/api/domains/current/cq/regression/run", json={"round_id": ROUND})
    assert response.status_code == 200, response.text

    audit = _cache_audit(ws)
    assert audit["round_id"] == ROUND
    # 写回是系统内部行为，actor 不跟着轮次变。
    assert (audit["actor_type"], audit["actor"]) == ("system", "system")

    body = training_service.timeline(ws, round_id=ROUND, limit=1000)
    # fixture 建集那条 seed/save 审计没有轮次，是唯一未归属的审计行。
    assert body["unassigned_by_source"]["audit"] == 1
    assert all(
        item["round_id"] == ROUND
        for item in body["items"] if item["source"] == "audit"
    )


def test_record_run_cache_audit_carries_round_mcp(ws):
    """验收 1：MCP 路径同一条写回审计行也带 round_id（run 与事件已由 #446 覆盖）。"""
    server = mcp_server.build_cq_server(
        lambda: M.DOMAINS.current().engine, lambda: (ws, None),
    )
    result = asyncio.run(server.call_tool("cq_regression", {"round_id": ROUND}))
    payload = result.structured_content
    if payload is None:
        payload = json.loads(result.content[0].text)
    assert payload["ok"] is True, payload

    audit = _cache_audit(ws)
    assert audit["round_id"] == ROUND
    assert (audit["actor_type"], audit["actor"]) == ("system", "system")

    body = training_service.timeline(ws, round_id=ROUND, limit=1000)
    assert body["unassigned_by_source"]["audit"] == 1


def test_record_run_cache_without_round_stays_legacy(ws):
    """验收 3：不传 round_id 时审计行结构与改前一致，不写该键也不报错。"""
    client = TestClient(M.app)
    response = client.post("/api/domains/current/cq/regression/run", json={})
    assert response.status_code == 200, response.text
    assert "round_id" not in _cache_audit(ws)


def _event(kind: str, ws: str) -> dict:
    return [event for event in read_events(ws) if event["event"] == kind][-1]


def _audit_of(ws: str, action: str) -> dict:
    rows = [
        entry for entry in cq_store.read_audit(ws, limit=1000)
        if entry.get("action") == action
    ]
    assert rows, f"没有找到 {action} 审计行"
    return rows[0]  # read_audit 新到旧，取最近一条


def _add_draft(ws: str, cq: str) -> str:
    added = TestClient(M.app).post("/api/domains/current/cq/cases", json={
        "cq": cq, "expected_type": "retrieval", "status": "draft",
    })
    assert added.status_code == 200, added.text
    return str(added.json()["case"]["id"])


def test_rest_case_crud_carries_round(ws):
    """验收 1 / 6 / 7：REST 增 / 改 / 删同轮，审计与训练事件归轮，题目对象不被污染。"""
    client = TestClient(M.app)
    added = client.post(
        "/api/domains/current/cq/cases", params={"round_id": ROUND},
        json={"cq": "本体里有哪些类？", "expected_type": "retrieval", "status": "draft"},
    )
    assert added.status_code == 200, added.text
    case = added.json()["case"]
    assert case["id"]
    assert "round_id" not in case
    assert _audit_of(ws, "add")["round_id"] == ROUND
    assert _event("case_authored", ws)["content"]["round_id"] == ROUND

    patched = client.patch(
        f"/api/domains/current/cq/cases/{case['id']}",
        params={"round_id": ROUND}, json={"status": "active"},
    )
    assert patched.status_code == 200, patched.text
    assert "round_id" not in patched.json()["case"]
    assert _audit_of(ws, "update")["round_id"] == ROUND
    assert _event("case_released", ws)["content"]["round_id"] == ROUND

    deleted = client.delete(
        f"/api/domains/current/cq/cases/{case['id']}", params={"round_id": ROUND},
    )
    assert deleted.status_code == 200, deleted.text
    assert _audit_of(ws, "delete")["round_id"] == ROUND

    body = training_service.timeline(ws, round_id=ROUND, limit=1000)
    kinds = {item["kind"] for item in body["items"]}
    assert {"case_authored", "case_released"} <= kinds
    assert any(item["source"] == "audit" for item in body["items"])
    # fixture 建集那一条审计是唯一未归属；本轮 CRUD 都归轮。
    assert body["unassigned_by_source"]["audit"] == 1
    assert body["unassigned_by_source"]["training"] == 0


def test_mcp_case_upsert_and_remove_carry_round(ws):
    """验收 2：MCP upsert 的新增 / 更新两个分支与 remove 都归轮。"""
    server = mcp_server.build_cq_server(
        lambda: M.DOMAINS.current().engine, lambda: (ws, None),
    )

    def call(name: str, arguments: dict) -> dict:
        result = asyncio.run(server.call_tool(name, arguments))
        payload = result.structured_content
        if payload is None:
            payload = json.loads(result.content[0].text)
        return payload

    added = call("cq_case_upsert", {
        "case": {"cq": "本体里有哪些类？", "expected_type": "retrieval", "status": "draft"},
        "round_id": ROUND,
    })
    assert added["ok"] is True, added
    assert "round_id" not in added["case"]
    case_id = added["case"]["id"]
    assert _audit_of(ws, "add")["round_id"] == ROUND
    assert _event("case_authored", ws)["content"]["round_id"] == ROUND

    updated = call("cq_case_upsert", {
        "case": {"id": case_id, "cq": "本体里有哪些类？", "expected_type": "retrieval",
                 "status": "active"},
        "round_id": ROUND,
    })
    assert updated["ok"] is True, updated
    assert updated["action"] == "update"
    assert _audit_of(ws, "update")["round_id"] == ROUND
    assert _event("case_released", ws)["content"]["round_id"] == ROUND

    removed = call("cq_case_remove", {"case_id": case_id, "round_id": ROUND})
    assert removed["ok"] is True, removed
    assert _audit_of(ws, "delete")["round_id"] == ROUND


def test_disposition_events_and_audit_carry_round(ws):
    """验收 3：通过 / 修改 / 暂缓都归轮；暂缓只写事件、不写题集审计。"""
    client = TestClient(M.app)
    approve_id = _add_draft(ws, "处置通过")
    revise_id = _add_draft(ws, "处置修改")
    defer_id = _add_draft(ws, "处置暂缓")

    approved = client.post(
        f"/api/domains/current/cq/cases/{approve_id}/disposition",
        json={"action": "approve_activate", "round_id": ROUND},
    )
    assert approved.status_code == 200, approved.text
    assert _audit_of(ws, "dispose")["round_id"] == ROUND
    assert _event("case_disposed", ws)["content"]["round_id"] == ROUND

    revised = client.post(
        f"/api/domains/current/cq/cases/{revise_id}/disposition",
        json={"action": "revise", "round_id": ROUND},
    )
    assert revised.status_code == 200, revised.text
    assert _event("action_requested", ws)["content"]["round_id"] == ROUND
    assert _event("case_disposed", ws)["content"]["round_id"] == ROUND

    audits_before = len(cq_store.read_audit(ws, limit=1000))
    deferred = client.post(
        f"/api/domains/current/cq/cases/{defer_id}/disposition",
        json={"action": "defer", "round_id": ROUND},
    )
    assert deferred.status_code == 200, deferred.text
    assert len(cq_store.read_audit(ws, limit=1000)) == audits_before
    assert _event("case_disposed", ws)["content"]["round_id"] == ROUND
    assert _event("case_disposed", ws)["content"]["action"] == "defer"

    body = training_service.timeline(ws, round_id=ROUND, limit=1000)
    kinds = {item["kind"] for item in body["items"]}
    assert {"case_disposed", "action_requested"} <= kinds


def test_invalid_case_round_id_is_rejected_without_writes(ws):
    """验收 5：REST 400 / MCP invalid_round_id，且不落审计、不落事件。"""
    before_audits = len(cq_store.read_audit(ws, limit=1000))
    before_events = len(read_events(ws))
    client = TestClient(M.app)

    response = client.post(
        "/api/domains/current/cq/cases", params={"round_id": "R 01"},
        json={"cq": "本体里有哪些类？", "expected_type": "retrieval"},
    )
    assert response.status_code == 400
    assert "round_id" in response.text

    case_id = _add_draft(ws, "非法轮次处置")
    before_audits = len(cq_store.read_audit(ws, limit=1000))
    before_events = len(read_events(ws))
    response = client.post(
        f"/api/domains/current/cq/cases/{case_id}/disposition",
        json={"action": "defer", "round_id": "R" * 65},
    )
    assert response.status_code == 400
    assert "round_id" in response.text

    server = mcp_server.build_cq_server(
        lambda: M.DOMAINS.current().engine, lambda: (ws, None),
    )
    for tool, payload in (
        ("cq_case_upsert", {
            "case": {"cq": "本体里有哪些类？", "expected_type": "retrieval"},
            "round_id": "R 01",
        }),
        ("cq_case_remove", {"case_id": case_id, "round_id": "R 01"}),
    ):
        result = asyncio.run(server.call_tool(tool, payload))
        body = result.structured_content
        if body is None:
            body = json.loads(result.content[0].text)
        assert body["ok"] is False
        assert body["error"]["code"] == "invalid_round_id"

    assert len(cq_store.read_audit(ws, limit=1000)) == before_audits
    assert len(read_events(ws)) == before_events


def test_case_writes_without_round_stay_legacy(ws):
    """验收 4：不传 round_id 照常写，审计 / 事件不出现该键，查询不归轮。"""
    client = TestClient(M.app)
    added = client.post("/api/domains/current/cq/cases", json={
        "cq": "本体里有哪些类？", "expected_type": "retrieval", "status": "draft",
    })
    assert added.status_code == 200, added.text
    case_id = added.json()["case"]["id"]
    assert "round_id" not in _audit_of(ws, "add")
    assert "round_id" not in _event("case_authored", ws)["content"]

    patched = client.patch(
        f"/api/domains/current/cq/cases/{case_id}", json={"status": "active"},
    )
    assert patched.status_code == 200, patched.text
    assert "round_id" not in _audit_of(ws, "update")
    assert "round_id" not in _event("case_released", ws)["content"]

    deleted = client.delete(f"/api/domains/current/cq/cases/{case_id}")
    assert deleted.status_code == 200, deleted.text
    assert "round_id" not in _audit_of(ws, "delete")

    body = training_service.timeline(
        ws, round_id=training_service.UNASSIGNED_ROUND, limit=1000,
    )
    training_kinds = {
        item["kind"] for item in body["items"] if item["source"] == "training"
    }
    assert {"case_authored", "case_released"} <= training_kinds
    assert all(
        item["round_id"] == ""
        for item in body["items"] if item["source"] == "audit"
    )
