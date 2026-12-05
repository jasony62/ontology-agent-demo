"""决策事件轮次归属（#451）：REST / MCP 两条通道都透传 round_id。"""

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
from reasoner.engine import ONTO_PATH, OntologyEngine

ROUND = "R02-MVP-20261205"

_SERVER_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "mcp", "mcp_server.py"
)
_spec = importlib.util.spec_from_file_location("_mcp_server_decision_round_test", _SERVER_PATH)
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


def _engine() -> OntologyEngine:
    return OntologyEngine(ONTO_PATH, extensions_dir=None)


def _events(kind: str, ws: str = "agent_task") -> list[dict]:
    return [event for event in read_events(ws) if event["event"] == kind]


def _ask_payload(round_id: str = "") -> dict:
    payload = {
        "kind": "expectation",
        "question": "这题期望什么口径？",
        "options": ["A", "B"],
        "recommended": "A",
        "reason": "A 与本体一致",
        "background": "需要确认口径",
        "case_id": "Q1",
    }
    if round_id:
        payload["round_id"] = round_id
    return payload


def _mcp_call(server, name: str, arguments: dict) -> dict:
    result = asyncio.run(server.call_tool(name, arguments))
    payload = result.structured_content
    if payload is None:
        payload = json.loads(result.content[0].text)
    return payload


def test_rest_decision_events_carry_round_and_timeline_reads_them(ws):
    """验收 1 / 5 / 6：REST 带 round_id，决策族四类事件都归轮，来源不变。"""
    client = TestClient(M.app)
    asked = client.post("/api/domains/current/cq/decision", json={
        "action": "ask", **_ask_payload(ROUND),
    })
    assert asked.status_code == 200, asked.text
    decision_id = asked.json()["decision_id"]

    feedback = client.post("/api/domains/current/cq/decision", json={
        "action": "feedback",
        "decision_id": decision_id,
        "option": "A",
        "conclusion": "adopt",
        "round_id": ROUND,
    })
    assert feedback.status_code == 200, feedback.text
    assert feedback.json()["status"] == "resolved"

    for kind in ("decision_asked", "feedback_received", "intent_pending_marked", "action_requested"):
        events = _events(kind)
        assert events, kind
        assert events[-1]["content"]["round_id"] == ROUND, kind
    assert _events("feedback_received")[-1]["content"]["source"] == "direct"

    body = training_service.timeline(ws, round_id=ROUND, limit=1000)
    kinds = {item["kind"] for item in body["items"]}
    assert {
        "decision_asked", "feedback_received", "intent_pending_marked", "action_requested",
    } <= kinds
    # 本轮产生的训练事件都已归轮；题集初始化审计仍是无轮次的旧记录。
    assert body["unassigned_by_source"]["training"] == 0


def test_mcp_decision_events_carry_round(ws):
    """验收 2 / 6：MCP 与 REST 同口径，source 仍为 agent_relay。"""
    server = mcp_server.build_cq_server(lambda: None, lambda: (ws, None))
    asked = _mcp_call(server, "cq_decision", {
        "action": "ask", **_ask_payload(ROUND),
    })
    assert asked["ok"] is True, asked
    decision_id = asked["decision_id"]

    feedback = _mcp_call(server, "cq_decision", {
        "action": "feedback",
        "decision_id": decision_id,
        "option": "A",
        "conclusion": "adopt",
        "round_id": ROUND,
    })
    assert feedback["ok"] is True, feedback

    for kind in ("decision_asked", "feedback_received", "intent_pending_marked", "action_requested"):
        assert _events(kind)[-1]["content"]["round_id"] == ROUND, kind
    assert _events("feedback_received")[-1]["content"]["source"] == "agent_relay"


def test_decision_without_round_id_keeps_legacy_behavior(ws):
    """验收 3 / 8：不传 round_id 仍落盘、不归轮，resume 的 current_round 为空串。"""
    assert training_service.resume(_engine(), ws)["current_round"] == ""

    result = training_service.decide(ws, "ask", _ask_payload())
    assert result["action"] == "ask"
    assert "round_id" not in _events("decision_asked")[-1]["content"]

    body = training_service.timeline(ws, round_id=training_service.UNASSIGNED_ROUND)
    assert any(item["kind"] == "decision_asked" for item in body["items"])
    assert body["unassigned_by_source"]["training"] == 1


def test_withdraw_decision_carries_round(ws):
    """验收 4：自答撤问同属状态族，也透传 round_id。"""
    asked = training_service.decide(ws, "ask", _ask_payload())
    result = training_service.decide(ws, "withdraw", {
        "decision_id": asked["decision_id"], "method": "已有本体定义", "round_id": ROUND,
    })
    assert result["action"] == "withdraw"
    assert _events("decision_resolved_by_self")[-1]["content"]["round_id"] == ROUND


def test_invalid_decision_round_id_is_rejected_without_writing(ws):
    """验收 4：空格 / 超长在 REST 返回 400、MCP 返回 invalid_round_id，且不落盘。"""
    before = len(read_events(ws))
    client = TestClient(M.app)
    response = client.post("/api/domains/current/cq/decision", json={
        "action": "ask", **_ask_payload("R 01"),
    })
    assert response.status_code == 400
    assert "round_id" in response.text

    server = mcp_server.build_cq_server(lambda: None, lambda: (ws, None))
    result = _mcp_call(server, "cq_decision", {
        "action": "ask", **_ask_payload("R" * 65),
    })
    assert result["ok"] is False
    assert result["error"]["code"] == "invalid_round_id"

    assert len(read_events(ws)) == before


def test_resume_current_round_follows_latest_open(ws):
    """验收 7 / 8：current_round 取最近一条开轮，无记录时为空串。"""
    assert training_service.resume(_engine(), ws)["current_round"] == ""

    training_service.training_write(ws, "round_opened", {"round_id": "R01"})
    assert training_service.resume(_engine(), ws)["current_round"] == "R01"

    training_service.training_write(ws, "round_opened", {"round_id": "R02"})
    assert training_service.resume(_engine(), ws)["current_round"] == "R02"
