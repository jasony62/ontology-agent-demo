"""零建议声明事件 advice_skipped（#481）：建模官自写、按轮可读、缺字段拒收。"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import os

import pytest

from cq import cq_store, training_service
from cq.training_log import read_events

_SERVER_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "mcp", "mcp_server.py"
)
_spec = importlib.util.spec_from_file_location("_mcp_server_advice_skipped_test", _SERVER_PATH)
mcp_server = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mcp_server)

ROUND = "R30-20261206"


@pytest.fixture()
def ws(monkeypatch, tmp_path):
    monkeypatch.setenv("ONTOLOGY_WORKSPACES_ROOT", str(tmp_path))
    cq_store.save_set("agent_task", {
        "suite": "t", "version": 1,
        "cases": [{"id": "Q1", "cq": "本体里有哪些类？", "expected_type": "retrieval"}],
    })
    return "agent_task"


def _mcp_call(server, name: str, arguments: dict) -> dict:
    result = asyncio.run(server.call_tool(name, arguments))
    payload = result.structured_content
    if payload is None:
        payload = json.loads(result.content[0].text)
    return payload


def test_advice_skipped_is_written_and_read_by_round(ws):
    """验收 1：cq_training_write 写入成功，时间线按轮命中，不进未归属。"""
    server = mcp_server.build_cq_server(lambda: None, lambda: (ws, None))
    result = _mcp_call(server, "cq_training_write", {
        "event": "advice_skipped",
        "content": {
            "round_id": ROUND,
            "reason": "核对 02b 后确认本轮没有建议",
            "evidence_ref": "02b-证据包",
        },
        "actor": "jianmuguan",
    })
    assert result["ok"] is True, result
    event = read_events(ws)[-1]
    assert event["event"] == "advice_skipped"
    assert event["actor"] == "jianmuguan"
    assert event["content"]["round_id"] == ROUND
    assert event["content"]["reason"] == "核对 02b 后确认本轮没有建议"

    body = training_service.timeline(ws, round_id=ROUND, limit=1000)
    assert any(item["kind"] == "advice_skipped" for item in body["items"])
    assert body["unassigned_by_source"]["training"] == 0


def test_advice_skipped_requires_reason(ws):
    """验收 2：缺 reason 拒收，错误指名缺什么，不落盘。"""
    before = len(read_events(ws))
    with pytest.raises(training_service.TrainingError, match="reason"):
        training_service.training_write(
            ws, "advice_skipped", {"round_id": ROUND},
        )
    assert len(read_events(ws)) == before


def test_advice_skipped_requires_round_id(ws):
    """验收 2：缺 round_id 拒收，不落盘。"""
    before = len(read_events(ws))
    with pytest.raises(training_service.TrainingError, match="round_id"):
        training_service.training_write(
            ws, "advice_skipped", {"reason": "本轮无建议"},
        )
    assert len(read_events(ws)) == before


def test_advice_skipped_rejects_extra_fields(ws):
    """验收 2：schema 外字段拒收，不落盘。"""
    before = len(read_events(ws))
    with pytest.raises(training_service.TrainingError, match="未声明字段"):
        training_service.training_write(
            ws, "advice_skipped", {
                "round_id": ROUND, "reason": "本轮无建议", "count": 0,
            },
        )
    assert len(read_events(ws)) == before
