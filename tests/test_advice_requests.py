"""请求任务单、已响应回链、收轮预览与 actor 透传（#544）。"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os

import pytest
from fastapi.testclient import TestClient

import api.main as M
from advice import store
from cq import improvement_criteria as ic
from cq import training_service
from cq.training_log import read_events

WS = "agent_task"


@pytest.fixture()
def ws(monkeypatch, tmp_path):
    monkeypatch.setenv("ONTOLOGY_WORKSPACES_ROOT", str(tmp_path))
    return WS


@pytest.fixture()
def client(ws, restore_engine):
    return TestClient(M.app)


def _mcp_tools() -> dict:
    """按 mcp_server 的方式动态加载建议工具，读到真实注册函数。"""
    spec = importlib.util.spec_from_file_location(
        "_advice_request_tools_test",
        os.path.join(os.path.dirname(os.path.dirname(__file__)), "mcp", "advice_tools.py"),
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    class FakeServer:
        def __init__(self):
            self.tools = {}

        def tool(self, *args, **kwargs):
            def deco(fn):
                self.tools[fn.__name__] = fn
                return fn
            return deco

    server = FakeServer()
    module.register_tools(
        server, lambda: M.DOMAINS.current().engine,
        lambda: (WS, "agent_task", []),
    )
    return server.tools


def _payload(title: str = "补一条公理", **overrides) -> dict:
    payload = {
        "title": title,
        "category": "axiom",
        "diff": {"classes": [{"id": "X"}]},
        "source": [{"kind": "text", "ref": "测试"}],
        "why": "测试",
        "expected": "可机检",
        "risk": "低",
    }
    payload.update(overrides)
    return payload


def _open(client) -> str:
    response = client.post("/api/domains/current/advice/round/open", json={})
    assert response.status_code == 200, response.text
    return response.json()["round_id"]


# ---------------- 第 1 步：结构化请求与 v1 读时迁移 ----------------


def test_request_is_structured_and_title_is_required(client):
    created = client.post(
        "/api/domains/current/advice/requests",
        json={"title": "补业务公理", "detail": "范围只改断言"},
    )
    assert created.status_code == 200, created.text
    body = created.json()["request"]
    assert body["id"] == "R1"
    assert body["title"] == "补业务公理"
    assert body["detail"] == "范围只改断言"
    assert body["status"] == "pending"
    assert body["status_label"] == "待响应"
    assert body["schema_version"] == 2
    # 新对象不写 note。
    raw = json.loads(store.path(WS).read_text(encoding="utf-8"))
    assert "note" not in raw["requests"][0]

    # 旧客户端只传 note 不再被接受：title 是任务单必填。
    missing = client.post(
        "/api/domains/current/advice/requests", json={"note": "只有旧备注"},
    )
    assert missing.status_code == 422


def test_v1_request_is_projected_on_read_and_file_is_untouched(client):
    target = store.path(WS)
    target.parent.mkdir(parents=True, exist_ok=True)
    legacy = {
        "version": 1,
        "ontology_id": WS,
        "updated_at": "2026-12-01T00:00:00+00:00",
        "next_seq": 1,
        "next_request_seq": 2,
        "proposals": [],
        "requests": [{
            "id": "R1",
            "note": "补业务公理\n第二行补充说明",
            "status": "pending",
            "created_at": "2026-12-01T00:00:00+00:00",
            "created_by": {"type": "human", "name": "web"},
        }],
    }
    target.write_text(json.dumps(legacy, ensure_ascii=False, indent=2), encoding="utf-8")
    before = hashlib.sha256(target.read_bytes()).hexdigest()

    data = client.get(
        "/api/domains/current/advice", params={"request_status": "pending"},
    ).json()
    req = data["requests"][0]
    assert req["title"] == "补业务公理"
    assert req["detail"] == "第二行补充说明"
    assert req["schema_version"] == 1
    assert req["migrated_from"] == "v1"
    assert req["note"] == "补业务公理\n第二行补充说明"

    after = hashlib.sha256(target.read_bytes()).hexdigest()
    assert after == before, "v1 迁移必须只做读时投影，不能回写资产"


# ---------------- 第 2 步：已响应可见与双向回链 ----------------


def test_request_status_filter_counts_and_backlink(client):
    client.post("/api/domains/current/advice/requests", json={"title": "请求一"})
    client.post("/api/domains/current/advice/requests", json={"title": "请求二"})
    proposal = store.create(
        WS, _payload("回答请求二", request_id="R2"),
    )["proposal"]

    default = client.get("/api/domains/current/advice").json()
    assert {item["id"] for item in default["requests"]} == {"R1", "R2"}

    answered = client.get(
        "/api/domains/current/advice", params={"request_status": "answered"},
    ).json()
    assert [item["id"] for item in answered["requests"]] == ["R2"]
    assert answered["counts"]["requests"] == {
        "pending": 1, "answered": 1, "withdrawn": 0, "total": 2,
    }

    detail = client.get(f"/api/domains/current/advice/{proposal['id']}").json()
    assert detail["proposal"]["request_id"] == "R2"
    card = answered["requests"][0]
    assert card["answered_by"] == proposal["id"]
    # 验收 5：建议详情回链的请求标题与请求卡逐字一致。
    assert detail["proposal"]["request"]["title"] == card["title"] == "请求二"

    withdrawn = client.delete("/api/domains/current/advice/requests/R1")
    assert withdrawn.status_code == 200, withdrawn.text
    assert withdrawn.json()["request"]["status_label"] == "已撤销"

    default_after = client.get("/api/domains/current/advice").json()
    assert [item["id"] for item in default_after["requests"]] == ["R2"]
    only_withdrawn = client.get(
        "/api/domains/current/advice", params={"request_status": "withdrawn"},
    ).json()
    assert [item["id"] for item in only_withdrawn["requests"]] == ["R1"]


def test_mcp_context_sees_structured_requests_and_current_round(client):
    rid = _open(client)
    client.post(
        "/api/domains/current/advice/requests",
        json={"title": "补逆属性", "detail": "让双向可查"},
    )
    tools = _mcp_tools()

    opened = tools["ontology_advice_context"]()
    assert opened["ok"] is True
    assert opened["current_round"] == rid
    assert "自动挂到当前打开的改进轮" in opened["round_policy"]
    request = opened["requests"][0]
    assert request["title"] == "补逆属性"
    assert request["detail"] == "让双向可查"

    # 智能体回答后，MCP 上下文仍只含待响应请求。
    store.create(WS, _payload("回答逆属性", request_id="R1"))
    answered = tools["ontology_advice_context"]()
    assert answered["requests"] == []
    assert answered["current_round"] == rid

    client.post("/api/domains/current/advice/round/close", json={"round_id": rid})
    closed = tools["ontology_advice_context"]()
    assert closed["current_round"] == ""


# ---------------- 第 3 步：轮次预览与处置挂轮 ----------------


def test_round_preview_is_read_only_and_matches_close(client):
    rid = _open(client)
    store.create(WS, _payload("本轮建议"))
    before = len(read_events(WS))

    response = client.get(
        "/api/domains/current/advice/rounds/preview", params={"round_id": rid},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["round_id"] == rid
    assert [item["criterion"] for item in body["criteria"]] == list(ic.CRITERION_SLUGS)
    assert all(item.get("label") for item in body["criteria"])
    assert body["recommended_outcome"] in {"closed", "carried"}
    assert len(read_events(WS)) == before, "预览不能写事件"

    closed = client.post(
        "/api/domains/current/advice/round/close", json={"round_id": rid},
    ).json()
    preview_values = {
        item["criterion"]: item["result"] for item in body["criteria"]
    }
    closed_values = {
        item["criterion"]: item["result"] for item in closed["criteria"]
    }
    assert closed_values == preview_values
    assert closed["recommended_outcome"] == body["recommended_outcome"]
    persisted = training_service.timeline(
        WS, round_id=rid, kinds=["criterion_result"], limit=1000,
    )["items"]
    assert len(persisted) == len(ic.CRITERION_SLUGS)


def test_disposition_can_assign_proposal_to_round(client):
    proposal = store.create(WS, _payload("开轮前建议"))["proposal"]
    assert proposal["round_id"] == ""
    rid = _open(client)

    response = client.post(
        f"/api/domains/current/advice/{proposal['id']}/disposition",
        json={"action": "defer", "note": "归入本轮", "round_id": rid},
    )
    assert response.status_code == 200, response.text
    saved = store.get(WS, proposal["id"])
    assert saved["round_id"] == rid
    assert saved["events"][-1]["round_id"] == rid

    # 取消勾选（空串）不改归属：原本空轮的建议保持空串。
    empty = store.create(WS, _payload("保持空轮"), round_id="")["proposal"]
    assert empty["round_id"] == ""
    client.post(
        f"/api/domains/current/advice/{empty['id']}/disposition",
        json={"action": "defer", "round_id": ""},
    )
    assert store.get(WS, empty["id"])["round_id"] == ""


# ---------------- 第 4 步：actor 透传 ----------------


def test_mcp_round_actor_is_recorded_and_rest_stays_human(client):
    tools = _mcp_tools()
    opened = tools["advice_round_open"](actor="test-agent")
    assert opened["ok"] is True
    rid = opened["round_id"]
    closed = tools["advice_round_close"](round_id=rid, actor="test-agent")
    assert closed["ok"] is True

    events = read_events(WS)
    opened_event = next(item for item in events if item["event"] == "round_opened")
    closed_event = next(item for item in events if item["event"] == "round_closed")
    assert (opened_event["actor_type"], opened_event["actor"]) == ("agent", "test-agent")
    assert (closed_event["actor_type"], closed_event["actor"]) == ("agent", "test-agent")

    rest_rid = _open(client)
    client.post("/api/domains/current/advice/round/close", json={"round_id": rest_rid})
    rest_events = [
        item for item in read_events(WS)
        if str((item.get("content") or {}).get("round_id")) == rest_rid
        and item["event"] in {"round_opened", "round_closed"}
    ]
    assert rest_events
    assert all(
        (item["actor_type"], item["actor"]) == ("human", "web")
        for item in rest_events
    )
