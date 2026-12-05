"""轮次维度（#442）：round_opened / round_closed、可选 round_id 与按轮过滤。"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import os

import pytest
from fastapi.testclient import TestClient

import api.main as M
from cq import cq_store, training_log, training_service
from cq.training_log import read_events

_SERVER_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "mcp", "mcp_server.py"
)
_spec = importlib.util.spec_from_file_location("_mcp_server_round_test", _SERVER_PATH)
mcp_server = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mcp_server)


@pytest.fixture()
def ws(monkeypatch, tmp_path):
    monkeypatch.setenv("ONTOLOGY_WORKSPACES_ROOT", str(tmp_path))
    cq_store.save_set("agent_task", {
        "suite": "t", "version": 1,
        "cases": [{"id": "Q1", "cq": "本体里有哪些类？", "expected_type": "retrieval"}],
    })
    return "agent_task"


def _write(event: str, content: dict, ws: str = "agent_task") -> dict:
    return training_service.training_write(ws, event, content)


def _round_items(round_id: str, ws: str = "agent_task", **kwargs) -> dict:
    return training_service.timeline(ws, round_id=round_id, **kwargs)


def _event_count(ws: str = "agent_task") -> int:
    return len(read_events(ws))


def test_round_opened_and_events_are_filtered_by_round(ws):
    """验收 1：开轮 + 同轮事件，按轮查询只回这一轮，条数与写入一致。"""
    _write("round_opened", {
        "round_id": "R01-x", "snapshot_ref": "snapshots/R01", "baseline": "v0.11.1",
        "note": "首轮试跑",
    })
    _write("gate_result", {"gate": "G1", "status": "pass", "round_id": "R01-x"})
    _write("evidence_recorded", {
        "kind": "manual", "evidence_ref": "evidence/x.json", "round_id": "R01-x",
    })
    _write("round_closed", {"round_id": "R01-x", "outcome": "closed"})

    body = _round_items("R01-x")
    assert len(body["items"]) == 4
    assert {item["round_id"] for item in body["items"]} == {"R01-x"}
    assert body["round"]["id"] == "R01-x"
    assert body["round"]["event_count"] == 4
    assert body["round"]["opened"] is True
    assert body["round"]["closed"] is True
    assert body["round"]["outcome"] == "closed"
    assert body["round"]["warning"] == ""
    summaries = [item["summary"] for item in body["items"]]
    assert "开轮：R01-x：首轮试跑" in summaries
    assert "收轮：R01-x（已收口）" in summaries


def test_unassigned_events_are_excluded_from_round_and_queryable(ws):
    """验收 2 / 3：按轮查不到无轮事件；漏轮业务计入未归属，体验埋点单列。"""
    _write("round_opened", {"round_id": "R02-x"})
    _write("gate_result", {"gate": "G1", "status": "pass", "round_id": "R02-x"})
    _write("workbench_viewed", {"pending": False})
    _write("gate_result", {"gate": "G2", "status": "pass"})  # 真漏轮的业务事件

    round_body = _round_items("R02-x")
    assert len(round_body["items"]) == 2
    assert all(item["round_id"] == "R02-x" for item in round_body["items"])
    # #446：未归属统计覆盖四源，fixture 建集写的那条审计也在内。
    # #458：workbench_viewed 不计入漏轮，单独进 round_agnostic_by_source。
    assert round_body["unassigned_count"] == 2
    assert round_body["unassigned_by_source"]["training"] == 1
    assert round_body["unassigned_by_source"]["audit"] == 1
    assert round_body["round_agnostic_by_source"]["training"] == 1

    loose = _round_items(training_service.UNASSIGNED_ROUND)
    assert len(loose["items"]) == 3
    assert {item["source"] for item in loose["items"]} == {"training", "audit"}
    training_kinds = {
        item["kind"] for item in loose["items"] if item["source"] == "training"
    }
    assert training_kinds == {"workbench_viewed", "gate_result"}
    workbench = next(
        item for item in loose["items"] if item["kind"] == "workbench_viewed"
    )
    assert workbench["round_id"] == ""
    assert loose["round"] == {
        "id": "", "unassigned": True, "event_count": 2,
        "opened": False, "closed": False, "warning": "", "warning_text": "",
    }


def test_workbench_views_are_round_agnostic(ws):
    """验收 1：真人打开训练页两次，只进 round_agnostic，不污染漏轮统计。"""
    _write("round_opened", {"round_id": "R05"})
    _write("workbench_viewed", {"pending": False})
    _write("workbench_viewed", {"pending": True})

    body = _round_items("R05")
    assert body["unassigned_by_source"]["training"] == 0
    assert body["round_agnostic_by_source"]["training"] == 2
    # fixture 建集写的那条 seed 审计仍在未归属里。
    assert body["unassigned_count"] == 1


def test_case_suite_authored_is_observation_and_round_tracked(ws):
    """#463：整集入库事件归轮、进观测类，摘要不是空占位。"""
    _write("round_opened", {"round_id": "R07"})
    _write("case_suite_authored", {
        "suite": "第 2 轮整集", "summary": "8 题", "round_id": "R07",
    })

    body = _round_items("R07")
    item = next(i for i in body["items"] if i["kind"] == "case_suite_authored")
    assert item["category"] == "observations"
    assert item["summary"] == "整集入库：第 2 轮整集（8 题）"
    assert body["unassigned_by_source"]["training"] == 0


def test_invalid_round_values_are_rejected_without_writing(ws):
    """验收 3：非法收口状态 / 轮次标识返回 invalid_event，不落盘。"""
    before = _event_count()
    with pytest.raises(training_service.TrainingError) as bad_outcome:
        _write("round_closed", {"round_id": "R03", "outcome": "unknown"})
    assert bad_outcome.value.code == "invalid_event"
    with pytest.raises(training_service.TrainingError) as bad_round:
        _write("round_opened", {"round_id": "R 03"})
    assert bad_round.value.code == "invalid_event"
    with pytest.raises(training_service.TrainingError, match="round_id"):
        _write("round_opened", {"round_id": "R" * 65})
    with pytest.raises(training_service.TrainingError, match="round_id"):
        _write("workbench_viewed", {"pending": False, "round_id": "bad round"})
    with pytest.raises(training_service.TrainingError, match="snapshot_ref"):
        _write("round_opened", {"round_id": "R03", "snapshot_ref": " "})
    with pytest.raises(training_service.TrainingError, match="next_round"):
        _write("round_closed", {"round_id": "R03", "outcome": "carried", "next_round": ""})
    assert _event_count() == before


def test_round_without_opened_is_weakly_consistent(ws):
    """验收 4：不写开轮也能写同轮事件，但回读标记「无开轮记录」。"""
    _write("gate_result", {"gate": "G2", "status": "pass", "round_id": "R04"})
    body = _round_items("R04")
    assert len(body["items"]) == 1
    assert body["round"]["opened"] is False
    assert body["round"]["warning"] == "no_round_opened"
    assert "没有开轮记录" in body["round"]["warning_text"]


def test_round_combines_with_kinds_since_and_limit(ws):
    """验收 5：round 与 kinds / since / limit 组合过滤正确。"""
    _write("round_opened", {"round_id": "R05"})
    _write("gate_result", {"gate": "G1", "status": "pass", "round_id": "R05"})
    training_log.append_event("agent_task", "decision_asked", {
        "decision_id": "d-round", "kind": "expectation", "question": "口径？",
        "options": ["A", "B"], "recommended": "A", "reason": "A 与本体一致",
        "background": "确认口径", "round_id": "R05",
    }, actor_type="agent", actor="mcp")

    observations = _round_items("R05", kinds=["observations"])
    assert [item["kind"] for item in observations["items"]].sort() == [
        "gate_result", "round_opened",
    ].sort()
    decisions = _round_items("R05", kinds=["decisions"])
    assert [item["kind"] for item in decisions["items"]] == ["decision_asked"]

    future = _round_items("R05", since="2099-01-01T00:00:00+00:00")
    assert future["items"] == []
    assert future["round"]["event_count"] == 3

    limited = _round_items("R05", limit=1)
    assert len(limited["items"]) == 1


def test_legacy_write_without_round_id_is_unchanged(ws):
    """验收 6：旧客户端不传 round_id，事件结构与默认 timeline 行为不变。"""
    written = _write("workbench_viewed", {"pending": True})
    assert set(written) == {"event", "evidence_ref"}
    assert set(written["event"]) == set(training_log.EVENT_KEYS)
    assert "round_id" not in written["event"]["content"]
    assert written["event"]["content"]["pending"] is True

    body = training_service.timeline("agent_task", kinds=["observations"])
    assert [item["kind"] for item in body["items"]] == ["workbench_viewed"]
    # #458：打开工作台是体验埋点，不算漏轮业务。
    assert body["unassigned_count"] == 0
    assert body["unassigned_by_source"]["training"] == 0
    assert body["round_agnostic_by_source"]["training"] == 1
    assert "round" not in body


def test_rest_and_mcp_timeline_expose_round_filter(ws):
    """REST / MCP 两个入口都透传 round_id，并返回回读标记。"""
    _write("round_opened", {"round_id": "R06"})
    _write("gate_result", {"gate": "G1", "status": "pass", "round_id": "R06"})

    client = TestClient(M.app)
    body = client.get("/api/domains/current/cq/timeline?round=R06").json()
    assert len(body["items"]) == 2
    assert body["round"]["opened"] is True

    server = mcp_server.build_cq_server(lambda: None, lambda: ("agent_task", None))
    result = asyncio.run(server.call_tool("cq_timeline", {"round_id": "R06"}))
    payload = result.structured_content
    if payload is None:
        payload = json.loads(result.content[0].text)
    assert len(payload["items"]) == 2
    assert payload["round"]["id"] == "R06"
