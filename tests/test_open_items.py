"""跨轮未关项事件（#485）：登记 / 关闭、同 item_ref 配对、schema 拒收。"""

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
_spec = importlib.util.spec_from_file_location("_mcp_server_open_items_test", _SERVER_PATH)
mcp_server = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mcp_server)

ITEM_REF = "#476"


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


def test_open_item_recorded_in_one_round_and_closed_in_next(ws):
    """验收 1 / 4：登记与关闭跨轮可回溯，同 item_ref 配对，且都归轮。"""
    server = mcp_server.build_cq_server(lambda: None, lambda: (ws, None))
    recorded = _mcp_call(server, "cq_training_write", {
        "event": "open_item_recorded",
        "content": {
            "title": "defer 路径未实测",
            "kind": "verification",
            "item_ref": ITEM_REF,
            "detail": "下一轮补一次轮级 defer 实测",
            "round_id": "R30-20261206",
        },
        "actor": "guanjia",
    })
    assert recorded["ok"] is True, recorded

    closed = _mcp_call(server, "cq_training_write", {
        "event": "open_item_closed",
        "content": {
            "item_ref": ITEM_REF,
            "evidence_ref": "R31 实测记录 §3",
            "resolution": "已实测并回归通过",
            "round_id": "R31-20261207",
        },
        "actor": "guanjia",
    })
    assert closed["ok"] is True, closed

    recorded_event = next(
        event for event in read_events(ws) if event["event"] == "open_item_recorded"
    )
    closed_event = next(
        event for event in read_events(ws) if event["event"] == "open_item_closed"
    )
    assert recorded_event["content"]["item_ref"] == ITEM_REF
    assert closed_event["content"]["item_ref"] == ITEM_REF
    assert recorded_event["content"]["round_id"] == "R30-20261206"
    assert closed_event["content"]["round_id"] == "R31-20261207"

    first = training_service.timeline(ws, round_id="R30-20261206", limit=1000)
    second = training_service.timeline(ws, round_id="R31-20261207", limit=1000)
    assert any(item["kind"] == "open_item_recorded" for item in first["items"])
    assert any(item["kind"] == "open_item_closed" for item in second["items"])
    assert first["unassigned_by_source"]["training"] == 0
    assert second["unassigned_by_source"]["training"] == 0


def test_open_item_closed_requires_evidence(ws):
    """验收 2：关闭缺 evidence_ref 被拒，不落盘。"""
    before = len(read_events(ws))
    with pytest.raises(training_service.TrainingError, match="evidence_ref"):
        training_service.training_write(
            ws, "open_item_closed", {"item_ref": ITEM_REF, "round_id": "R31"},
        )
    assert len(read_events(ws)) == before


def test_open_item_unknown_kind_is_rejected(ws):
    """验收 3：未知 kind 被拒，不落盘。"""
    before = len(read_events(ws))
    with pytest.raises(training_service.TrainingError, match="kind"):
        training_service.training_write(
            ws, "open_item_recorded", {
                "title": "未关项", "kind": "unknown", "item_ref": ITEM_REF,
                "round_id": "R30",
            },
        )
    assert len(read_events(ws)) == before


def test_open_item_rejects_extra_fields(ws):
    """验收 3：schema 外字段被拒，不落盘。"""
    before = len(read_events(ws))
    with pytest.raises(training_service.TrainingError, match="未声明字段"):
        training_service.training_write(
            ws, "open_item_recorded", {
                "title": "未关项", "kind": "issue", "item_ref": ITEM_REF,
                "owner": "chutiguan", "round_id": "R30",
            },
        )
    assert len(read_events(ws)) == before


def test_re_recording_closed_item_is_rejected(ws):
    """验收 4：关闭后再登记同一 item_ref 被拒；查重是「曾登记全量」。"""
    training_service.training_write(
        ws, "open_item_recorded", {
            "title": "跨轮未关项", "kind": "verification",
            "item_ref": ITEM_REF, "round_id": "R30",
        },
    )
    training_service.training_write(
        ws, "open_item_closed", {
            "item_ref": ITEM_REF, "evidence_ref": "R31 实测",
            "round_id": "R31",
        },
    )
    before = len(read_events(ws))
    with pytest.raises(training_service.TrainingError, match="曾登记"):
        training_service.training_write(
            ws, "open_item_recorded", {
                "title": "关闭后重新登记", "kind": "issue",
                "item_ref": ITEM_REF, "round_id": "R32",
            },
        )
    assert len(read_events(ws)) == before


def test_resume_exposes_ledger_open_items_and_recommendation(ws):
    """验收 6：收口推荐值经台账 open 视图派生；全关 closed / 有未关 carried。"""
    from reasoner.engine import ONTO_PATH, OntologyEngine

    engine = OntologyEngine(ONTO_PATH, extensions_dir=None)
    training_service.training_write(
        ws, "open_item_recorded", {
            "title": "未关项", "kind": "verification",
            "item_ref": ITEM_REF, "round_id": "R30",
        },
    )
    resume = training_service.resume(engine, ws)
    assert [item["item_ref"] for item in resume["open_items"]] == [ITEM_REF]
    assert resume["recommended_outcome"] == "carried"

    training_service.training_write(
        ws, "open_item_closed", {
            "item_ref": ITEM_REF, "evidence_ref": "R31 实测",
            "round_id": "R31",
        },
    )
    resume = training_service.resume(engine, ws)
    assert resume["open_items"] == []
    assert resume["recommended_outcome"] == "closed"
