"""人机协同入口层（#632）：首页状态 / 智能体名册 / 能力卡四面同源。

覆盖验收线：
  - 能力卡 REST / MCP / CLI 同源逐字一致，坏文件与未知 id/category 正确拒错；
  - MCP 拉能力卡无 actor 参数、不留会话调用痕，描述与 capability_match 可区分；
  - 首页状态只读纯查、空系统如实空态、四徽标与各页筛选同口径同数；
  - 名册五类卡片、human/system/CLI/测试残留默认隐藏、匿名占比、岗位徽标、
    AU 无智能体卡（指标挂 human）、三屏向导、可重放（重复请求卡片一致）。
"""

from __future__ import annotations

import asyncio
import importlib.util
import inspect
import io
import json
import os
import shutil
import subprocess
import sys
import types
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import capability_cards  # noqa: E402
from advice import store as advice_store  # noqa: E402
from cq import cq_store, training_log  # noqa: E402
from extraction import store as extraction_store  # noqa: E402
import mcp_sessions  # noqa: E402


# ---------------------------------------------------------------- 工具与夹具


def _mcp_module(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(
        name, os.path.join(str(ROOT), "mcp", filename),
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _FakeServer:
    """兼容两种装饰器用法：`@server.tool(description=...)` 与带 `name=`。"""

    def __init__(self):
        self.tools: dict[str, object] = {}
        self.descriptions: dict[str, str] = {}

    def tool(self, description=None, *, name=None, **kwargs):
        def deco(fn):
            tool_name = name or fn.__name__
            self.tools[tool_name] = fn
            self.descriptions[tool_name] = str(description or "")
            return fn

        return deco


def _broken_docx_bytes() -> bytes:
    """容器合法但 document.xml 非法 → 转换失败。"""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("[Content_Types].xml", "<Types/>")
        zf.writestr("word/document.xml", "not xml at all")
    return buf.getvalue()


@pytest.fixture()
def cowork_api(isolated_api, tmp_path, monkeypatch):
    """空工作区 + 空资料区 + 临时包副本；不碰运行态 domains/。"""
    ws_root = tmp_path / "workspaces"
    ws_root.mkdir()
    monkeypatch.setenv("ONTOLOGY_WORKSPACES_ROOT", str(ws_root))
    shutil.rmtree(isolated_api.package / "materials", ignore_errors=True)
    isolated_api.ws_root = ws_root
    oid, _ = cq_store.identity_for(isolated_api.name, None)
    isolated_api.oid = oid
    return isolated_api


def _run_cli(*args: str) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    return subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "ontologyctl.py"), *args],
        cwd=ROOT, capture_output=True, text=True, env=env, timeout=120,
    )


def _events(oid: str) -> list[dict]:
    return training_log.read_events(oid)


# ---------------------------------------------------------------- 能力卡：静态文档


def test_capability_cards_document_has_six_lines_and_required_contract():
    doc = capability_cards.load()
    assert doc["version"] >= 1
    assert len(doc["cards"]) == 6
    assert len(doc["categories"]) == 6
    ids = [card["id"] for card in doc["cards"]]
    assert ids == [
        "modeling-advice", "materials-extracts", "extraction-scoring",
        "cq-training", "quality-gates", "service-open",
    ]
    for card in doc["cards"]:
        for key in capability_cards.CARD_REQUIRED_KEYS:
            assert key in card
        assert card["inputs"] and card["outputs"] and card["acceptance"]
        assert card["responsibility"]["human"] and card["responsibility"]["agent"]
        assert card["entrance"]["human"] and card["entrance"]["agent"]
        assert card["example_prompt"].strip()
        assert card["minimal_sequence"]


def test_capability_cards_validate_rejects_bad_shapes():
    doc = capability_cards.load()
    broken = json.loads(json.dumps(doc))
    broken["cards"][0].pop("acceptance")
    with pytest.raises(ValueError, match="acceptance"):
        capability_cards.validate(broken)

    broken = json.loads(json.dumps(doc))
    broken["cards"][0]["category"] = "unknown"
    with pytest.raises(ValueError, match="category"):
        capability_cards.validate(broken)

    broken = json.loads(json.dumps(doc))
    broken["cards"][1]["id"] = broken["cards"][0]["id"]
    with pytest.raises(ValueError, match="重复"):
        capability_cards.validate(broken)


def test_capability_cards_rest_list_detail_filter_and_errors(cowork_api, tmp_path, monkeypatch):
    client = cowork_api.client
    r = client.get("/api/domains/current/capability-cards")
    assert r.status_code == 200
    body = r.json()
    assert body["count"] == 6
    assert len(body["cards"]) == 6
    assert body["cards"] == capability_cards.load()["cards"]

    r = client.get("/api/domains/current/capability-cards", params={"id": "modeling-advice"})
    assert r.status_code == 200
    detail = r.json()["card"]
    assert detail["id"] == "modeling-advice"
    assert detail == body["cards"][0]
    # 中文名同样可查
    assert client.get(
        "/api/domains/current/capability-cards", params={"id": "建模与建议"},
    ).json()["card"] == detail

    r = client.get("/api/domains/current/capability-cards", params={"category": "cq"})
    assert r.status_code == 200
    assert r.json()["count"] == 1
    assert r.json()["cards"][0]["id"] == "cq-training"

    r = client.get("/api/domains/current/capability-cards", params={"id": "missing-card"})
    assert r.status_code == 404
    assert "missing-card" in r.json()["detail"]

    r = client.get("/api/domains/current/capability-cards", params={"category": "nope"})
    assert r.status_code == 400
    assert "未知能力线" in r.json()["detail"]

    bad = tmp_path / "bad_cards.json"
    bad.write_text("{not json", encoding="utf-8")
    monkeypatch.setattr(capability_cards, "CARDS_FILE", bad)
    r = client.get("/api/domains/current/capability-cards")
    assert r.status_code == 500
    assert "能力卡文件无法读取" in r.json()["detail"]


# ---------------------------------------------------------------- 能力卡：四面同源


def test_capability_cards_four_surfaces_are_verbatim_identical(cowork_api):
    client = cowork_api.client
    rest_list = client.get("/api/domains/current/capability-cards").json()
    rest_detail = client.get(
        "/api/domains/current/capability-cards", params={"id": "cq-training"},
    ).json()["card"]

    # MCP 工具：名称精确为 capability_cards，无 actor 参数，描述与能力匹配可区分
    server = _FakeServer()
    _mcp_module("_cards_tools_test", "capability_cards_tools.py").register_tools(server)
    assert set(server.tools) == {"capability_cards"}
    fn = server.tools["capability_cards"]
    assert list(inspect.signature(fn).parameters) == ["category"]
    desc = server.descriptions["capability_cards"]
    assert "取能力卡文档" in desc
    assert "capability_match" in desc
    assert "不是" in desc

    mcp_all = fn(category="")
    assert mcp_all["ok"] is True
    assert mcp_all["cards"] == rest_list["cards"]
    mcp_cq = fn(category="cq")
    assert mcp_cq["cards"] == [rest_detail]
    assert fn(category="nope")["ok"] is False

    # CLI show JSON 卡片与 REST 详情逐字一致
    proc = _run_cli("cards", "show", "cq-training")
    assert proc.returncode == 0, proc.stderr
    cli_card = json.loads(proc.stdout)["card"]
    assert cli_card == rest_detail

    # CLI list --category 与 REST filtered / MCP filtered 一致
    proc = _run_cli("cards", "list", "--category", "cq")
    assert proc.returncode == 0, proc.stderr
    cli_list = json.loads(proc.stdout)
    assert cli_list["cards"] == mcp_cq["cards"]
    assert cli_list["cards"] == client.get(
        "/api/domains/current/capability-cards", params={"category": "cq"},
    ).json()["cards"]

    # CLI show --prompt 输出纯文本示例指令（支持管道复制，不等于 JSON）
    proc = _run_cli("cards", "show", "modeling-advice", "--prompt")
    assert proc.returncode == 0, proc.stderr
    expected_prompt = client.get(
        "/api/domains/current/capability-cards", params={"id": "modeling-advice"},
    ).json()["card"]["example_prompt"]
    assert proc.stdout == expected_prompt + "\n"
    assert not proc.stdout.lstrip().startswith("{")


def test_capability_cards_cli_errors_follow_contract():
    proc = _run_cli("cards", "show", "no-such-card")
    assert proc.returncode == 1
    out = json.loads(proc.stdout)
    assert out["ok"] is False
    assert out["error_code"] == "NOT_FOUND"

    proc = _run_cli("cards", "list", "--category", "nope")
    assert proc.returncode == 5
    out = json.loads(proc.stdout)
    assert out["ok"] is False
    assert out["error_code"] == "INVALID_ARGUMENT"


# ---------------------------------------------------------------- 能力卡：MCP 不留痕


def test_mcp_session_middleware_records_initialize_but_not_capability_cards(cowork_api):
    mod = _mcp_module("_mcp_server_cowork_test", "mcp_server.py")

    class _Server:
        def __init__(self):
            self.middleware = []

    server = _Server()
    mod.install_session_middleware(
        server,
        endpoint="/mcp/ontology",
        transport="streamable-http",
        domain_provider=lambda: cowork_api.name,
    )
    assert len(server.middleware) == 1
    mw = server.middleware[0]

    async def call_next(_ctx):
        return {"ok": True}

    session = types.SimpleNamespace()
    init_ctx = types.SimpleNamespace(
        method="initialize",
        params={
            "protocolVersion": "2025-06-18",
            "clientInfo": {"name": "codex-cli", "version": "1.2.3"},
        },
        session=session,
        protocol_version="2025-06-18",
    )
    asyncio.run(mw(init_ctx, call_next))
    sessions = mcp_sessions.read()["sessions"]
    assert len(sessions) == 1
    item = sessions[0]
    assert item["client_name"] == "codex-cli"
    assert item["endpoint"] == "/mcp/ontology"
    assert item["domain"] == cowork_api.name
    assert item["tool_calls"] == 0 and item["write_actions"] == 0

    # 拉能力卡：不增 tool_calls / write_actions，也不写 last_tool
    card_ctx = types.SimpleNamespace(
        method="tools/call",
        params={"name": "capability_cards", "arguments": {}},
        session=session,
    )
    asyncio.run(mw(card_ctx, call_next))
    item = mcp_sessions.read()["sessions"][0]
    assert item["tool_calls"] == 0
    assert item["write_actions"] == 0
    assert item["last_tool"] == ""

    # 普通只读工具：计入 tool_calls，不计写动作
    status_ctx = types.SimpleNamespace(
        method="tools/call",
        params={"name": "mcp_status", "arguments": {}},
        session=session,
    )
    asyncio.run(mw(status_ctx, call_next))
    item = mcp_sessions.read()["sessions"][0]
    assert item["tool_calls"] == 1
    assert item["write_actions"] == 0
    assert item["last_tool"] == "mcp_status"

    # 写工具：计入 write_actions
    write_ctx = types.SimpleNamespace(
        method="tools/call",
        params={"name": "extraction_save", "arguments": {}},
        session=session,
    )
    asyncio.run(mw(write_ctx, call_next))
    item = mcp_sessions.read()["sessions"][0]
    assert item["tool_calls"] == 2
    assert item["write_actions"] == 1


# ---------------------------------------------------------------- 首页状态


def test_home_status_empty_system_is_honest_and_read_only(cowork_api, monkeypatch):
    client = cowork_api.client
    import api.main as M
    monkeypatch.setattr(M, "_mcp_sync_view", lambda: {"running": True, "synced": True})
    before = sorted(
        str(path.relative_to(cowork_api.ws_root))
        for path in cowork_api.ws_root.rglob("*")
        if path.is_file()
    )
    r = client.get("/api/home/status")
    assert r.status_code == 200
    body = r.json()
    assert body["empty"] is True
    assert body["counts"] == {
        "extracts_pending": 0,
        "advice_pending": 0,
        "cq_pending": 2,
        "materials_failed": 0,
        "mcp_unsynced": 0,
        "cq_failed": 0,
    }
    assert not any(body["signals"].values())
    assert [b["key"] for b in body["badges"]] == [
        "extracts_pending", "advice_pending", "cq_pending", "materials_failed",
        "mcp_unsynced",
    ]
    assert body["badges"][0]["href"] == "#/materials/extracts?status=raw"
    assert body["badges"][1]["href"] == "#/ontology/advice?review=pending"
    # #642：待裁定计数来自 lifecycle.summary.pending_questions，落点必须是
    # 同源展示该数字的 CQ 概览；旧的 `#/cq/cases?gap=待裁定` 不在 gap 闭集里，点进去恒空。
    assert body["badges"][2]["href"] == "#/cq/overview"
    assert body["badges"][3]["href"] == "#/materials?status=failed"
    assert body["badges"][4]["href"] == "#/access/mcp"
    raw_text = json.dumps(body, ensure_ascii=False)
    assert "建议先做" not in raw_text
    assert "先做" not in raw_text

    # 四种只读 GET 均不落盘（不播种、不写会话、不迁移）
    assert client.get("/api/agents").status_code == 200
    assert client.get("/api/domains/current/capability-cards").status_code == 200
    activity = client.get("/api/home/activity").json()
    assert activity["items"] == []
    assert activity["total"] == 0
    after = sorted(
        str(path.relative_to(cowork_api.ws_root))
        for path in cowork_api.ws_root.rglob("*")
        if path.is_file()
    )
    assert after == before == []


def test_home_status_badges_match_page_filters(cowork_api):
    client = cowork_api.client
    pkg = cowork_api.package

    # 资料：一份正常资料 + 一份转换失败资料（录一条失败记录）
    from materials import store as materials_store

    resp = client.post(
        "/api/domains/current/materials",
        files={"file": ("rules.txt", "规则：任务必须分派。".encode(), "application/octet-stream")},
    )
    assert resp.status_code == 200, resp.text
    resp = client.post(
        "/api/domains/current/materials",
        files={"file": ("broken.docx", _broken_docx_bytes(), "application/octet-stream")},
    )
    assert resp.status_code == 400
    assert resp.json()["detail"]["code"] == "CONVERSION_FAILED"
    failed_total = materials_store.list_materials(pkg, status="failed")["count"]
    assert failed_total >= 1
    materials_list = client.get("/api/domains/current/materials", params={"status": "failed"}).json()
    assert materials_list["count"] == failed_total

    # 原料：一条 raw 草稿
    extraction_store.write(cowork_api.oid, {"extracts": [{
        "extract_id": "ext_0001",
        "category": "rule",
        "source_doc": "mat_0001",
        "evidence": "规则：任务必须分派。",
        "payload": {"condition": "任务", "action": "分派"},
        "provenance": {"extractor": "mcp", "time": "2026-01-01T00:00:00+00:00"},
        "status": "raw",
    }]})
    extracts_list = client.get(
        "/api/domains/current/extracts", params={"status": "raw", "refresh": "false"},
    ).json()
    pending_extracts = extracts_list["count"] if "count" in extracts_list else len(extracts_list["extracts"])
    assert pending_extracts == 1

    # 建议：一条待审草稿
    advice_store.create(
        cowork_api.oid,
        {"title": "补一条规则", "category": "other", "diff": {"axioms": []}, "source": []},
        actor_type="agent", actor="jianmoguan",
    )
    advice_list = client.get("/api/domains/current/advice", params={"review": "pending"}).json()
    pending_advice = len(advice_list["proposals"])
    assert pending_advice == 1

    # CQ：一题有断言但上次回归结论 0 → 未通过
    cq_store.save_set(cowork_api.oid, {
        "suite": "cowork-test",
        "version": 1,
        "cases": [{
            "id": "CA-1",
            "cq": "本体里有哪些类？",
            "expected_type": "retrieval",
            "status": "active",
            "regression": {"query": "ASK { ?s ?p ?o }", "expect": True},
            "coverage_cache": {"ran_at": "2026-01-01T00:00:00+00:00", "conclusion": 0},
        }],
    })

    body = client.get("/api/home/status").json()
    assert body["empty"] is False
    assert body["counts"]["extracts_pending"] == pending_extracts
    assert body["counts"]["advice_pending"] == pending_advice
    assert body["counts"]["materials_failed"] == failed_total
    assert body["counts"]["cq_failed"] == 1
    badge_map = {b["key"]: b for b in body["badges"]}
    assert set(badge_map) == {
        "extracts_pending", "advice_pending", "cq_pending",
        "materials_failed", "mcp_unsynced",
    }
    assert badge_map["extracts_pending"]["href"] == "#/materials/extracts?status=raw"
    assert badge_map["advice_pending"]["href"] == "#/ontology/advice?review=pending"
    assert badge_map["cq_pending"]["href"] == "#/cq/overview"
    assert badge_map["materials_failed"]["href"] == "#/materials?status=failed"
    assert badge_map["mcp_unsynced"]["href"] == "#/access/mcp"
    assert body["signals"]["materials"] is True
    assert body["signals"]["extracts"] is True
    assert body["signals"]["advice"] is True
    assert body["signals"]["cq_set"] is True
    assert body["signals"]["cq_events"] is True


def test_cq_pending_badge_lands_on_same_source_view(cowork_api):
    """#642：待裁定 CQ 徽标与 CQ 概览同源同数，落点不再是恒空的 gap 筛选。

    徽标 count 来自 `lifecycle.summary.pending_questions`；CQ 概览的「待裁定」
    数字取自同一字段。旧落点 `#/cq/cases?gap=待裁定` 的 gap 键不在题集页闭集
    （MISSING_ORDER）里，点进去恒空。
    """
    client = cowork_api.client
    body = client.get("/api/home/status").json()
    badge = {item["key"]: item for item in body["badges"]}["cq_pending"]
    resume = client.get("/api/domains/current/cq/resume").json()
    pending = resume["lifecycle"]["summary"]["pending_questions"]

    assert badge["count"] == pending
    assert badge["count"] is not None
    assert badge["href"] == "#/cq/overview"
    assert badge["filter"] == {"page": "cq/overview", "param": "", "value": ""}


def test_home_activity_normalizes_sorts_filters_and_limits(cowork_api):
    client = cowork_api.client
    oid = cowork_api.oid
    # 1) 训练事件带时间（直接写日志行，固定时间便于断言排序）
    log_path = training_log.log_path(oid)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps({
            "ts": "2026-01-03T10:00:00+00:00",
            "event": "round_opened",
            "ontology_id": oid,
            "actor_type": "human",
            "actor": "web",
            "content": {"round_id": "r1"},
        }, ensure_ascii=False) + "\n")
    # 2) 建议事件 at/action → ts/kind
    advice_store.create(
        oid,
        {"title": "补一条规则", "category": "other", "diff": {"axioms": []}, "source": []},
        actor_type="agent", actor="jianmoguan",
    )
    # 3) 抽取 provenance
    extraction_store.write(oid, {"extracts": [{
        "extract_id": "ext_0002",
        "category": "rule",
        "source_doc": "mat_0001",
        "evidence": "evidence",
        "payload": {},
        "provenance": {"extractor": "mcp", "time": "2026-01-02T00:00:00+00:00"},
        "status": "raw",
    }]})
    # 4) 本体保存审计
    from api import ontology_audit
    ontology_audit.record(
        oid, domain=cowork_api.name, target="agent_task_ontology.owl", mode="overwrite",
        outcome="ok", detail="test",
    )

    body = client.get("/api/home/activity", params={"limit": 8}).json()
    assert body["domain"] == cowork_api.name
    assert body["display_name"] == "智能体任务编排"
    items = body["items"]
    assert len(items) == 4
    ts_list = [item["ts"] for item in items]
    assert ts_list == sorted(ts_list, reverse=True)
    for item in items:
        assert item["ts"]
        assert item["action"]
        assert item["href"].startswith("#/")
        assert item["summary"]
        assert "actor" in item and "source" in item
    by_source = {item["source"]: item for item in items}
    assert by_source["training"]["href"] == "#/cq/training"
    assert by_source["advice"]["action"] == "改进建议"
    assert by_source["advice"]["href"] == "#/ontology/advice"
    assert by_source["extraction"]["href"] == "#/materials/extracts"
    assert by_source["audit"]["href"] == "#/ontology/quality"

    # limit 生效且校验范围
    assert len(client.get("/api/home/activity", params={"limit": 1}).json()["items"]) == 1
    assert client.get("/api/home/activity", params={"limit": 0}).status_code == 422
    assert client.get("/api/home/activity", params={"limit": 51}).status_code == 422


def test_home_activity_skips_items_without_timestamp(cowork_api):
    client = cowork_api.client
    oid = cowork_api.oid
    log_path = training_log.log_path(oid)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps({
            "ts": "",
            "event": "round_opened",
            "ontology_id": oid,
            "actor_type": "human",
            "actor": "web",
            "content": {"round_id": "r1"},
        }, ensure_ascii=False) + "\n")
    body = client.get("/api/home/activity").json()
    assert body["items"] == []
    assert body["total"] == 0


# ---------------------------------------------------------------- 智能体名册


def test_agents_empty_roster_shows_non_identity_empty_card(cowork_api):
    body = cowork_api.client.get("/api/agents").json()
    assert body["empty"] is True
    assert body["replayable"] is True
    assert len(body["cards"]) == 1
    card = body["cards"][0]
    assert card["kind"] == "empty"
    assert card["non_identity"] is True
    assert card["name"] == "尚未接入智能体"
    assert len(card["metrics"]) == 3
    assert card["metrics"][0]["display"] == "—"
    assert card["metrics"][1]["display"] == "0"
    assert card["metrics"][2]["display"] == "—"
    assert card["metrics"][2]["available"] is False
    assert body["metrics"]["trace_total"] == 0
    assert body["summary"]["trace_total_visible"] == 0
    assert body["summary"]["trace_total_hidden"] == 0
    assert body["metrics"]["recent_at_display"] == "—"
    assert body["human"]["recent_at_display"] == "—"


def test_agents_five_kinds_roles_hidden_anonymous_and_metrics(cowork_api):
    oid = cowork_api.oid
    client = cowork_api.client

    training_log.append_event(
        oid, "case_suite_authored", {"suite": "s1"},
        actor_type="agent", actor="jianmoguan",
    )
    training_log.append_event(
        oid, "case_suite_authored", {"suite": "s2"},
        actor_type="agent", actor="mcp",
    )
    training_log.append_event(
        oid, "case_suite_authored", {"suite": "s3"},
        actor_type="human", actor="web",
    )
    training_log.append_event(
        oid, "case_suite_authored", {"suite": "s4"},
        actor_type="system", actor="system",
    )
    training_log.append_event(
        oid, "case_suite_authored", {"suite": "s5"},
        actor_type="human", actor="cli",
    )
    training_log.append_event(
        oid, "case_suite_authored", {"suite": "s6"},
        actor_type="agent", actor="verify-bot",
    )
    training_log.append_event(
        oid, "regression_run",
        {"run_ref": "run-1", "total": 4, "pass": 3, "fail": 1, "cannot_tell": 0, "not_tested": 0},
        actor_type="agent", actor="guanjia",
    )
    # 手工指令留痕：extractor 不在训练事件具名 actor 中
    extraction_store.write(oid, {"extracts": [
        {
            "extract_id": "ext_0001", "category": "rule", "source_doc": "mat_0001",
            "evidence": "规则", "payload": {"condition": "c", "action": "a"},
            "provenance": {"extractor": "extractor", "time": "2026-01-02T00:00:00+00:00"},
            "status": "raw",
        },
    ]})
    # 会话①：未投产；会话②：已投产；会话③：测试残留客户端
    mcp_sessions.record_session(
        session_id="sess-idle", client_name="codex-cli", client_version="1",
        protocol_version="2025-06-18", endpoint="/mcp/ontology",
        transport="streamable-http", domain=cowork_api.name,
    )
    mcp_sessions.record_session(
        session_id="sess-active", client_name="chutiguan", client_version="1",
        protocol_version="2025-06-18", endpoint="/mcp/cq",
        transport="streamable-http", domain=cowork_api.name,
    )
    mcp_sessions.record_tool_call("extraction_save", session_id="sess-active")
    mcp_sessions.record_session(
        session_id="sess-test", client_name="verify-client",
        endpoint="/mcp/ontology", transport="streamable-http", domain=cowork_api.name,
    )

    r1 = client.get("/api/agents")
    assert r1.status_code == 200
    body = r1.json()
    assert body["empty"] is False
    assert body["replayable"] is True
    assert len(body["roles"]) == 7
    role_codes = {role["code"] for role in body["roles"]}
    assert role_codes == {"guanjia", "MD", "jianmoguan", "chutiguan", "zhengjuguan", "AD", "AU"}
    au = next(role for role in body["roles"] if role["code"] == "AU")
    assert au["has_agent_card"] is False
    assert au["non_delegable"] is True
    au_cn = {role["name"] for role in body["roles"]}
    assert len(au_cn) == 7

    cards = body["cards"]
    kinds = {card["kind"] for card in cards}
    assert {"agent", "session", "manual", "anonymous", "hidden"} <= kinds

    # ① 具名智能体卡：jianmoguan 显示岗位徽标、第三指标按岗位动态
    jian = next(c for c in cards if c["kind"] == "agent" and c["actor"] == "jianmoguan")
    assert jian["role"]["code"] == "jianmoguan"
    assert jian["role_label"] == "建模官"
    assert jian["metrics"][0]["key"] == "recent_at"
    assert jian["metrics"][1]["key"] == "trace_total"
    assert jian["metrics"][1]["display"] == "1"
    assert jian["third_metric"]["key"] == "advice_adopted_rate"
    assert jian["capability_cards"]

    guan = next(c for c in cards if c["kind"] == "agent" and c["actor"] == "guanjia")
    assert guan["role_label"] == "训练管家"
    assert guan["third_metric"]["key"] == "regression_pass_rate"
    assert guan["third_metric"]["display"] == "75%"

    # ③ 匿名通道桶：actor 空回落 mcp；未归因占比 = 1 / (1 + 2 具名事件)
    anon = next(c for c in cards if c["kind"] == "anonymous")
    assert anon["trace_total"] == 1
    assert anon["anonymous_ratio"] == round(1 / 3, 4)
    assert anon["anonymous_ratio_display"] == "33.3%"
    assert "actor" in anon["hint"] and "mcp" in anon["hint"]

    # ② 会话卡：未投产 / 已投产状态
    sessions = {c["session"]["session_id"]: c for c in cards if c["kind"] == "session"}
    assert sessions["sess-idle"]["status"] == "idle"
    assert sessions["sess-idle"]["production"] is False
    assert "未投产" in sessions["sess-idle"]["status_label"]
    assert sessions["sess-active"]["status"] == "active"
    assert sessions["sess-active"]["production"] is True
    assert sessions["sess-test"]["default_hidden"] is True
    assert sessions["sess-test"]["hidden_group"] == "test"

    # ④ 手工指令：extraction provenance.extractor 留痕
    manual = next(c for c in cards if c["kind"] == "manual")
    assert manual["name"] == "extractor"
    assert manual["trace_total"] == 1
    assert manual["third_metric"]["key"] == "extract_count"

    # hidden：human / system / CLI / 测试残留默认隐藏且可撤销（视图层）
    hidden = [c for c in cards if c["default_hidden"]]
    hidden_ids = {c["identity_kind"] for c in hidden}
    assert {"human", "system", "cli", "test"} <= hidden_ids
    assert all(c["hidden_reason"] for c in hidden)
    assert body["summary"]["hidden"] == len(hidden)
    # #639 P0-3：留痕总数闭合——可见卡 + 默认隐藏卡，差额有出处
    summary = body["summary"]
    identity_cards = [c for c in cards if c["kind"] != "empty"]
    assert summary["trace_total_visible"] == sum(
        c["trace_total"] for c in identity_cards if not c.get("default_hidden")
    )
    assert summary["trace_total_hidden"] == sum(
        c["trace_total"] for c in identity_cards if c.get("default_hidden")
    )
    assert summary["trace_total"] == summary["trace_total_visible"] + summary["trace_total_hidden"]

    # 每个身份卡都有统一的三格指标；未接入的数据面诚实显示 —
    for card in cards:
        assert len(card["metrics"]) == 3
        assert [m["key"] for m in card["metrics"][:2]] == ["recent_at", "trace_total"]
        assert card["metrics"][2] is not None
        if card["metrics"][2]["available"] is False:
            assert card["metrics"][2]["display"] == "—"

    # 三屏接入向导 + 双端点配置 + actor 命名约定
    steps = body["wizard"]["steps"]
    assert [step["id"] for step in steps] == ["connect", "verify", "first_task"]
    assert [step["order"] for step in steps] == [1, 2, 3]
    assert steps[0]["mcp"]["url"].endswith("/mcp/ontology")
    assert steps[0]["mcp"]["cq_url"].endswith("/mcp/cq")
    assert "actor" in body["actor_convention"]
    assert "mcp" in body["actor_convention"]
    assert steps[1]["sessions_count"] == 3
    assert "教学演示不落账" in steps[2]["description"]

    # 可重放：重复请求除 generated_at 外完全一致
    r2 = client.get("/api/agents")
    b1 = {k: v for k, v in body.items() if k != "generated_at"}
    b2 = {k: v for k, v in r2.json().items() if k != "generated_at"}
    assert b1 == b2


def test_agents_au_self_reported_card_is_hidden_and_human_carries_metric(cowork_api):
    oid = cowork_api.oid
    training_log.append_event(
        oid, "case_suite_authored", {"suite": "au-test"},
        actor_type="agent", actor="AU",
    )
    training_log.append_event(
        oid, "case_suite_authored", {"suite": "human-test"},
        actor_type="human", actor="auditor",
    )
    body = cowork_api.client.get("/api/agents").json()
    au_cards = [c for c in body["cards"] if c["identity_kind"] == "named" and c["actor"] == "AU"]
    assert len(au_cards) == 1
    au_card = au_cards[0]
    assert au_card["default_hidden"] is True
    assert au_card["hidden_group"] == "non_delegable"
    assert "不可委托" in au_card["hidden_reason"]
    assert au_card["role"]["has_agent_card"] is False
    assert body["human"]["trace_total"] == 1
    assert body["human"]["recent_at"] is not None
    assert "AU" in body["human"]["note"]


def test_agents_unknown_actor_third_metric_is_honest_dash(cowork_api):
    oid = cowork_api.oid
    training_log.append_event(
        oid, "case_suite_authored", {"suite": "unknown-role"},
        actor_type="agent", actor="wanderer",
    )
    body = cowork_api.client.get("/api/agents").json()
    card = next(c for c in body["cards"] if c["kind"] == "agent" and c["actor"] == "wanderer")
    third = card["third_metric"]
    assert third["available"] is False
    assert third["display"] == "—"
