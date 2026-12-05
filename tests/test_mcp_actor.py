"""MCP 写动作 actor（#440）：角色自报、默认回落、格式校验与两处留痕一致。"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import os
from concurrent.futures import ThreadPoolExecutor

import pytest

from cq import cq_store, training_service
from cq.training_log import read_events

_SERVER_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "mcp", "mcp_server.py"
)
_spec = importlib.util.spec_from_file_location("_mcp_server_actor_test", _SERVER_PATH)
mcp_server = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mcp_server)


class _FakeServer:
    def __init__(self):
        self.tools = {}

    def tool(self, description=None, **kwargs):
        def deco(fn):
            self.tools[fn.__name__] = fn
            return fn
        return deco


@pytest.fixture()
def ws(monkeypatch, tmp_path):
    monkeypatch.setenv("ONTOLOGY_WORKSPACES_ROOT", str(tmp_path))
    cq_store.save_set("agent_task", {
        "suite": "t", "version": 1,
        "cases": [{"id": "Q1", "cq": "本体里有哪些类？", "expected_type": "retrieval"}],
    })
    return "agent_task"


def _cq_tools(engine=None):
    server = _FakeServer()
    mcp_server.cq_tools_mod.register_tools(
        server, lambda: engine, lambda: ("agent_task", None),
    )
    return server.tools


def _advice_tools():
    import api.main as M

    server = _FakeServer()
    mcp_server.advice_tools_mod.register_tools(
        server,
        lambda: M.DOMAINS.current().engine,
        lambda: ("agent_task", M.DOMAINS.current().name, []),
    )
    return server.tools


def _audit() -> list[dict]:
    path = cq_store.audit_path("agent_task")
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def _event(name: str) -> dict:
    return [item for item in read_events("agent_task") if item["event"] == name][-1]


_CQ_INVALID_CALLS = [
    ("cq_set_write", {}),
    ("cq_case_upsert", {"case": {}}),
    ("cq_case_remove", {"case_id": "Q1"}),
    ("cq_decision", {"action": "ask"}),
    ("cq_action_complete", {"action_id": "a1"}),
    ("cq_training_write", {"event": "evidence_recorded"}),
    ("cq_iteration_write", {"business_translation": "改一处"}),
    ("cq_regression", {}),
]


@pytest.mark.parametrize(("name", "kwargs"), _CQ_INVALID_CALLS)
def test_cq_write_tools_reject_invalid_actor(ws, name, kwargs):
    """非法格式返回结构化 invalid_actor，不是裸异常。"""
    result = _cq_tools()[name](actor="Bad Actor", **kwargs)
    assert result["ok"] is False
    assert result["error"]["code"] == "invalid_actor"


def test_advice_submit_rejects_invalid_actor():
    result = _advice_tools()["ontology_advice_submit"](
        title="", category="", diff={}, source=[], actor="Bad Actor",
    )
    assert result["ok"] is False
    assert result["error"]["code"] == "invalid_actor"


def test_cq_case_actor_matches_audit_and_event(ws):
    """题对象 / case_authored 事件 / 审计三处 actor 一致（#440 隐式不一致）。"""
    tools = _cq_tools()
    added = tools["cq_case_upsert"](
        case={"cq": "哪些智能体可以执行登录模块开发？", "status": "active"},
        actor="chutiguan",
    )
    assert added["ok"] is True
    case_id = added["case"]["id"]

    audit = _audit()[-1]
    assert audit["action"] == "add"
    assert audit["actor"] == "chutiguan"
    event = _event("case_authored")
    assert event["content"]["case_id"] == case_id
    assert event["actor"] == "chutiguan"


def test_cq_actor_defaults_to_mcp(ws):
    """不传 actor 时回落 mcp，旧客户端行为不变。"""
    tools = _cq_tools()
    result = tools["cq_case_upsert"](case={"cq": "本体里有哪些类？", "status": "active"})
    assert result["ok"] is True
    assert _audit()[-1]["actor"] == "mcp"
    assert _event("case_authored")["actor"] == "mcp"


def test_cq_case_upsert_flags_missing_id_as_add(ws):
    """#464：传入不存在的 id 时，返回值显式说明「已按新增处理」。"""
    tools = _cq_tools()
    missing_id = "id-from-previous-round"
    added = tools["cq_case_upsert"](case={
        "id": missing_id, "cq": "本体里有哪些类？", "expected_type": "retrieval",
    })
    assert added["ok"] is True
    assert added["action"] == "add"
    assert missing_id in added["id_not_found"]
    assert "不存在" in added["id_not_found"]

    updated = tools["cq_case_upsert"](case={
        "id": missing_id, "cq": "本体里有哪些类？", "expected_type": "retrieval",
    })
    assert updated["ok"] is True
    assert updated["action"] == "update"
    assert "id_not_found" not in updated


def test_concurrent_cq_case_upsert_keeps_all_cases_and_assertions(ws):
    """#462：8 条并行 upsert（不同 id）全部落盘，审计与题集一致，文件仍是合法 JSON。"""
    import api.main as M

    tools = _cq_tools(engine=M.DOMAINS.current().engine)

    def upsert(index: int) -> dict:
        return tools["cq_case_upsert"](case={
            "id": f"concurrent-{index}",
            "cq": "本体里有哪些类？",
            "expected_type": "retrieval",
            "regression": {"query": "ASK { ?s ?p ?o }", "expect": True},
        })

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(upsert, range(8)))

    assert all(result["ok"] is True for result in results), results
    cases = {str(item["id"]): item for item in cq_store.get_set(ws)["cases"]}
    for index in range(8):
        case = cases.get(f"concurrent-{index}")
        assert case is not None, f"并发写入丢失 concurrent-{index}"
        assert case["regression"] == {"query": "ASK { ?s ?p ?o }", "expect": True}
    audits = [
        entry for entry in cq_store.read_audit(ws, limit=1000)
        if entry.get("action") == "add"
    ]
    assert len(audits) == 8
    # 落盘始终是合法 JSON（固定 tmp 名并发时可能写出半截内容）。
    json.loads(cq_store.set_path(ws).read_text(encoding="utf-8"))


def test_case_suite_authored_is_round_tracked(ws):
    """#463：整集入库可用套件级事件留痕，归轮且不新增未归属。"""
    tools = _cq_tools()
    result = tools["cq_training_write"](
        event="case_suite_authored",
        content={
            "suite": "第 2 轮整集",
            "summary": "8 题，含断言",
            "round_id": "R02",
        },
        actor="chutiguan",
    )
    assert result["ok"] is True, result
    event = _event("case_suite_authored")
    assert event["actor"] == "chutiguan"
    assert event["content"]["suite"] == "第 2 轮整集"
    assert event["content"]["round_id"] == "R02"

    body = training_service.timeline(ws, round_id="R02", limit=1000)
    assert any(item["kind"] == "case_suite_authored" for item in body["items"])
    assert body["unassigned_by_source"]["training"] == 0


def test_cq_regression_records_actor_in_run_event_and_metric(ws):
    """#448：cq_regression 的 actor 同值落 run / 回归事件 / 指标三处。"""
    import api.main as M

    tools = _cq_tools(engine=M.DOMAINS.current().engine)
    result = tools["cq_regression"](actor="duanyanguan")
    assert result["ok"] is True, result

    run = cq_store.list_runs(ws, limit=1)[0]
    assert (run["actor_type"], run["actor"]) == ("agent", "duanyanguan")

    event = _event("regression_run")
    assert (event["actor_type"], event["actor"]) == ("agent", "duanyanguan")

    metric = [
        item for item in cq_store.read_metrics(ws)
        if item["event"] == "cq_evaluated_real"
    ][-1]
    assert (metric["actor_type"], metric["actor"]) == ("agent", "duanyanguan")


def test_cq_regression_defaults_actor_to_mcp(ws):
    """#448：不传 actor 时三处仍是 agent/mcp，旧调用方行为不变。"""
    import api.main as M

    tools = _cq_tools(engine=M.DOMAINS.current().engine)
    result = tools["cq_regression"]()
    assert result["ok"] is True, result

    run = cq_store.list_runs(ws, limit=1)[0]
    assert (run["actor_type"], run["actor"]) == ("agent", "mcp")

    event = _event("regression_run")
    assert (event["actor_type"], event["actor"]) == ("agent", "mcp")

    metric = [
        item for item in cq_store.read_metrics(ws)
        if item["event"] == "cq_evaluated_real"
    ][-1]
    assert (metric["actor_type"], metric["actor"]) == ("agent", "mcp")


def test_remaining_cq_write_tools_record_actor(ws):
    tools = _cq_tools()

    saved = tools["cq_set_write"](
        suite="t", cases=[{"id": "Q1", "cq": "本体里有哪些类？"}], actor="guanjia",
    )
    assert saved["ok"] is True
    assert _audit()[-1]["action"] == "save"
    assert _audit()[-1]["actor"] == "guanjia"

    asked = tools["cq_decision"](
        action="ask", kind="expectation", question="这题的期望口径是什么？",
        options=["A", "B"], recommended="A", reason="A 与本体一致",
        background="需要确认口径", actor="lianluoguan",
    )
    assert asked["ok"] is True
    assert _event("decision_asked")["actor"] == "lianluoguan"

    completed = tools["cq_action_complete"](action_id="a1", actor="guanjia")
    assert completed["ok"] is True
    assert _event("action_completed")["actor"] == "guanjia"

    observed = tools["cq_training_write"](
        event="evidence_recorded",
        content={"evidence_ref": "evidence/x.json", "kind": "manual"},
        actor="zhengjuguan",
    )
    assert observed["ok"] is True
    assert _event("evidence_recorded")["actor"] == "zhengjuguan"

    iteration = tools["cq_iteration_write"](
        business_translation="补一条逆属性", actor="jianmuguan",
    )
    assert iteration["ok"] is True
    assert _event("iteration_started")["actor"] == "jianmuguan"

    removed = tools["cq_case_remove"](case_id="Q1", actor="duanyanguan")
    assert removed["ok"] is True
    assert _audit()[-1]["action"] == "delete"
    assert _audit()[-1]["actor"] == "duanyanguan"


def test_advice_submit_records_actor(ws):
    tools = _advice_tools()
    submitted = tools["ontology_advice_submit"](
        title="补一条 inverseOf",
        category="axiom",
        diff={"objectProps": [{"id": "executedBy", "inverseOf": "can_execute"}]},
        source=[{"kind": "text", "ref": "体检：业务派生不足"}],
        why="反向关系缺失",
        actor="jianmuguan",
    )
    assert submitted["ok"] is True, submitted
    profile = submitted["proposal"]
    assert profile["created_by"] == {"type": "agent", "name": "jianmuguan"}
    assert profile["events"][-1]["actor"] == "jianmuguan"
    assert profile["events"][-1]["actor_type"] == "agent"


def test_advice_submit_defaults_to_mcp(ws):
    tools = _advice_tools()
    submitted = tools["ontology_advice_submit"](
        title="补一条 inverseOf",
        category="axiom",
        diff={"objectProps": [{"id": "executedBy", "inverseOf": "can_execute"}]},
        source=[{"kind": "text", "ref": "体检：业务派生不足"}],
    )
    assert submitted["ok"] is True, submitted
    assert submitted["proposal"]["created_by"]["name"] == "mcp"


def test_actor_is_exposed_in_write_tool_schema():
    """actor 由签名生成进 inputSchema，护栏包装不吞参数。"""
    server = mcp_server.build_cq_server(lambda: None, lambda: ("agent_task", None))
    tools = {tool.name: tool for tool in asyncio.run(server.list_tools())}
    for name in (
        "cq_set_write", "cq_case_upsert", "cq_case_remove", "cq_decision",
        "cq_action_complete", "cq_training_write", "cq_iteration_write",
        "cq_regression",
    ):
        assert "actor" in tools[name].input_schema.get("properties", {}), name


def test_actor_is_exposed_in_advice_tool_schema():
    """#448：建议工具在 /mcp/ontology 上，单独取 schema，避免一份 list_tools 漏项。"""
    from mcp.server.mcpserver import MCPServer

    server = MCPServer(
        name="advice-actor-test", title="建议工具", description="测试", version="0",
    )
    mcp_server.advice_tools_mod.register_tools(
        mcp_server._ToolNameGuard(server),
        lambda: None,
        lambda: ("agent_task", "agent_task", []),
    )
    tools = {tool.name: tool for tool in asyncio.run(server.list_tools())}
    assert "actor" in tools["ontology_advice_submit"].input_schema.get("properties", {})
