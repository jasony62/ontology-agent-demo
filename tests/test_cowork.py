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
    # #738：能力地图按主线排序——资料 → 抽取 → CQ → 建模 → 质量 → 服务。
    assert ids == [
        "materials-extracts", "extraction-scoring", "cq-training",
        "modeling-advice", "quality-gates", "service-open",
    ]
    assert [item["category"] for item in doc["categories"]] == [
        "materials", "extraction", "cq", "modeling", "quality", "service",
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
    assert detail == next(card for card in body["cards"] if card["id"] == "modeling-advice")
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
    # #736 验收补充：浏览事件不算领域内容；已有一次工作台访问仍应判为空领域。
    training_log.append_event(
        cowork_api.oid, "workbench_viewed", {"pending": False},
        actor_type="human", actor="web",
    )
    before = sorted(
        str(path.relative_to(cowork_api.ws_root))
        for path in cowork_api.ws_root.rglob("*")
        if path.is_file()
    )
    assert before  # 已有一条浏览事件日志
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
    # #736：空态按当前领域判断；domain_empty 自身是「当前领域为空」的语义信号。
    assert body["domain_empty"] is True
    assert body["signals"]["domain_empty"] is True
    for key, value in body["signals"].items():
        if key != "domain_empty":
            assert value is False, key
    # #739：质量真实状态是未运行（中性），不是硬编码异常。
    assert body["quality"] == {"state": "not_run", "label": "未运行", "ran_at": None}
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

    # #736：workbench_viewed 不计入 cq_events，domain_empty 仍为 true
    assert body["signals"]["cq_events"] is False
    assert body["domain_empty"] is True

    # 四种只读 GET 均不落盘（不播种、不写会话、不迁移）
    assert client.get("/api/agents").status_code == 200
    assert client.get("/api/domains/current/capability-cards").status_code == 200
    activity = client.get("/api/home/activity").json()
    assert activity["total"] >= 1
    for item in activity["items"]:
        assert item.get("kind") != "workbench_viewed" or item.get("source") == "training"
    after = sorted(
        str(path.relative_to(cowork_api.ws_root))
        for path in cowork_api.ws_root.rglob("*")
        if path.is_file()
    )
    assert after == before


def test_home_status_domain_empty_not_suppressed_by_other_domains(cowork_api, monkeypatch):
    """#736：其它领域的导入工作区 / MCP 会话不能把当前领域的空态压掉。"""
    client = cowork_api.client
    import api.main as M
    from api import workspaces
    import mcp_sessions

    monkeypatch.setattr(M, "_mcp_sync_view", lambda: {"running": True, "synced": True})
    # 全局导入工作区（来自其它领域）
    meta, created = workspaces.create(b"<rdf:RDF/>", "other-domain-example.ttl")
    assert created and meta["id"]
    # 其它领域的 MCP 会话：不计入当前领域
    mcp_sessions.record_session(
        session_id="sess-other", client_name="other-client", endpoint="/mcp/ontology",
        domain="contract_parse",
    )
    body = client.get("/api/home/status").json()
    assert body["empty"] is True
    assert body["domain_empty"] is True
    assert body["signals"]["imported_workspace"] is True
    assert body["signals"]["mcp_sessions"] is False
    assert body["references"]["sessions"] == 0

    # 当前领域的会话才让当前领域不再为空
    mcp_sessions.record_session(
        session_id="sess-current", client_name="current-client", endpoint="/mcp/ontology",
        domain=cowork_api.name,
    )
    body2 = client.get("/api/home/status").json()
    assert body2["domain_empty"] is False
    assert body2["empty"] is False
    assert body2["signals"]["mcp_sessions"] is True
    assert body2["references"]["sessions"] == 1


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


# ---------------------------------------------------------------- 智能体名册（#725 version 2）


def test_agents_empty_roster_shows_non_identity_empty_card(cowork_api):
    body = cowork_api.client.get("/api/agents").json()
    assert body["version"] == 2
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
    assert body["summary"]["events"]["agent_total"] == 0
    assert body["summary"]["events"]["anonymous_ratio"] is None
    assert body["summary"]["connections"]["clients"] == 0
    assert body["summary"]["connections"]["total"] == 0
    assert body["summary"]["other_channels"] == {
        "connections": 0, "tool_calls": 0, "write_actions": 0, "by_domain": [],
    }
    assert body["clients"] == []
    assert body["human"]["events"] == 0
    assert body["human"]["recent_at_display"] == "—"
    assert body["project_development"]["unavailable"] is False
    assert body["project_development"]["projects"] == 0
    steps = body["wizard"]["steps"]
    assert steps[1]["clients"] == []
    assert steps[1]["sessions"] == []
    assert steps[1]["sessions_count"] == 0


def test_agents_v2_clients_grouping_domain_filter_and_event_summary(cowork_api):
    oid = cowork_api.oid
    client = cowork_api.client

    training_log.append_event(
        oid, "case_suite_authored", {"suite": "s1"},
        actor_type="agent", actor="jianmoguan",
    )
    training_log.append_event(
        oid, "case_suite_authored", {"suite": "s2"},
        actor_type="agent", actor="guanjia",
    )
    training_log.append_event(
        oid, "case_suite_authored", {"suite": "s3"},
        actor_type="agent", actor="mcp",
    )
    training_log.append_event(
        oid, "case_suite_authored", {"suite": "s4"},
        actor_type="agent", actor="",
    )
    training_log.append_event(
        oid, "case_suite_authored", {"suite": "s5"},
        actor_type="human", actor="web",
    )
    training_log.append_event(
        oid, "case_suite_authored", {"suite": "s6"},
        actor_type="system", actor="system",
    )
    training_log.append_event(
        oid, "case_suite_authored", {"suite": "s7"},
        actor_type="human", actor="cli",
    )
    training_log.append_event(
        oid, "case_suite_authored", {"suite": "s8"},
        actor_type="agent", actor="verify-bot",
    )
    extraction_store.write(oid, {"extracts": [
        {
            "extract_id": "ext_0001", "category": "rule", "source_doc": "mat_0001",
            "evidence": "规则", "payload": {"condition": "c", "action": "a"},
            "provenance": {"extractor": "extractor", "time": "2026-01-02T00:00:00+00:00"},
            "status": "raw",
        },
    ]})
    # 当前领域连接：同一客户端不同大小写归并成一条；空名归一组；测试残留整组隐藏
    for sid, cname, endpoint, writes in (
        ("sess-idle", "codex-cli", "/mcp/ontology", 0),
        ("sess-active-1", "Chutiguan", "/mcp/cq", 1),
        ("sess-active-2", "chutiguan", "/mcp/cq", 0),
        ("sess-unsigned-1", "", "/mcp/ontology", 0),
        ("sess-unsigned-2", "   ", "/mcp/ontology", 0),
        ("sess-test-1", "oa-verify", "/mcp/ontology", 0),
        ("sess-test-2", "oa-verify", "/mcp/ontology", 0),
    ):
        mcp_sessions.record_session(
            session_id=sid, client_name=cname, client_version="1",
            protocol_version="2025-06-18", endpoint=endpoint,
            transport="streamable-http", domain=cowork_api.name,
        )
        if writes:
            mcp_sessions.record_tool_call("extraction_save", session_id=sid)
    # 缺 domain 的旧记录：/mcp/cq 归当前领域；/mcp/project 归其它通道
    mcp_sessions.record_session(
        session_id="sess-legacy-cq", client_name="legacy-cq", endpoint="/mcp/cq",
        transport="streamable-http", domain="",
    )
    mcp_sessions.record_session(
        session_id="sess-project", client_name="qwenpaw", endpoint="/mcp/project",
        transport="streamable-http", domain="project",
    )
    mcp_sessions.record_session(
        session_id="sess-project-legacy", client_name="paw2", endpoint="/mcp/project",
        transport="streamable-http", domain="",
    )
    mcp_sessions.record_tool_call("domain_project_context", session_id="sess-project")
    mcp_sessions.record_tool_call("domain_project_releases", session_id="sess-project")

    r1 = client.get("/api/agents")
    assert r1.status_code == 200
    body = r1.json()
    assert body["version"] == 2
    assert body["empty"] is False
    assert body["replayable"] is True
    assert len(body["roles"]) == 7
    au = next(role for role in body["roles"] if role["code"] == "AU")
    assert au["has_agent_card"] is False and au["non_delegable"] is True

    cards = body["cards"]
    # 不再产出 session 卡；只保留事件身份
    assert not any(card["kind"] == "session" for card in cards)
    kinds = {card["kind"] for card in cards}
    assert {"agent", "manual", "anonymous", "hidden"} <= kinds
    jian = next(c for c in cards if c["kind"] == "agent" and c["actor"] == "jianmoguan")
    assert jian["role_label"] == "建模官"
    assert jian["metrics"][1]["label"] == "留痕（事件）"
    assert jian["metrics"][1]["display"] == "1"
    anon = next(c for c in cards if c["kind"] == "anonymous")
    assert anon["trace_total"] == 2  # mcp + 空 actor 两条匿名事件
    manual = next(c for c in cards if c["kind"] == "manual")
    assert manual["name"] == "extractor"

    # 事件摘要：未归属占比分母只算事件（具名 2 + 匿名 2 = 4）
    events = body["summary"]["events"]
    assert events["named"] == 2
    assert events["anonymous"] == 2
    assert events["agent_total"] == 4
    assert events["anonymous_ratio"] == 0.5
    assert events["anonymous_ratio_display"] == "50%"
    assert events["hidden_human"] == 1
    assert events["hidden_other"] == 3  # system + test(verify-bot) + ... cli 是 human bucket
    assert events["recent_at"] is not None
    assert body["human"]["events"] == 1
    assert body["human"]["recent_at"] is not None

    # 连接按客户端归并：Chutiguan + chutiguan 合并；空名合并；测试残留整组隐藏
    clients = body["clients"]
    by_id = {c["id"]: c for c in clients}
    assert "client:chutiguan" in by_id
    merged = by_id["client:chutiguan"]
    assert merged["name"].lower() == "chutiguan"
    assert merged["connections"] == 2 and merged["tool_calls"] == 1 and merged["write_actions"] == 1
    assert merged["production"] is True
    assert [s["session_id"] for s in merged["sessions"]] == ["sess-active-2", "sess-active-1"] or set(
        s["session_id"] for s in merged["sessions"]
    ) == {"sess-active-1", "sess-active-2"}
    unsigned = next(c for c in clients if c["unsigned"] is True)
    assert unsigned["id"] == "client:__unsigned__"
    assert unsigned["name"] == "未署名客户端"
    assert unsigned["connections"] == 2
    test_client = by_id["client:oa-verify"]
    assert test_client["hidden"] is True and test_client["hidden_group"] == "test"
    assert test_client["connections"] == 2
    assert "qwenpaw" not in by_id  # project 通道客户端不进当前领域名册
    assert "client:legacy-cq" in by_id  # 缺 domain 的 /mcp/cq 归当前领域
    # 排序：已投产客户端在前
    assert clients[0]["id"] == "client:chutiguan"

    # 连接摘要不含隐藏测试残留
    connections = body["summary"]["connections"]
    visible_clients = [c for c in clients if not c["hidden"]]
    assert connections["clients"] == len(visible_clients)
    assert connections["production_clients"] == 1
    assert connections["idle_clients"] == len(visible_clients) - 1
    assert connections["total"] == sum(c["connections"] for c in visible_clients)
    assert connections["tool_calls"] == 1
    assert connections["write_actions"] == 1
    assert connections["hidden_clients"] == 1
    assert connections["hidden_total"] == 2
    assert connections["recent_at"] is not None

    # 其它通道只给按通道聚合，不列客户端名
    other = body["summary"]["other_channels"]
    assert other["connections"] == 2
    assert other["tool_calls"] == 2
    assert other["write_actions"] == 0
    assert other["by_domain"] == [
        {"domain": "project", "connections": 2, "tool_calls": 2, "write_actions": 0},
    ]
    assert "qwenpaw" not in json.dumps(other, ensure_ascii=False)

    # 向导连接验证：当前领域、排除测试残留与跨域；新增 clients
    steps = body["wizard"]["steps"]
    assert [step["id"] for step in steps] == ["connect", "verify", "first_task"]
    verify = steps[1]
    assert verify["sessions_count"] == sum(c["connections"] for c in visible_clients)
    assert len(verify["clients"]) == len(visible_clients)
    assert all(s["session_id"] not in {"sess-test-1", "sess-test-2", "sess-project"} for s in verify["sessions"])
    assert "actor" in body["actor_convention"] and "mcp" in body["actor_convention"]
    assert "教学演示不落账" in steps[2]["description"]

    # 可重放：重复请求除 generated_at 外完全一致
    r2 = client.get("/api/agents")
    b1 = {k: v for k, v in body.items() if k != "generated_at"}
    b2 = {k: v for k, v in r2.json().items() if k != "generated_at"}
    assert b1 == b2


def test_agents_only_connections_is_not_empty_and_no_event_cards(cowork_api):
    mcp_sessions.record_session(
        session_id="sess-only", client_name="v", endpoint="/mcp/ontology",
        transport="streamable-http", domain=cowork_api.name,
    )
    body = cowork_api.client.get("/api/agents").json()
    assert body["empty"] is False
    assert body["summary"]["connections"]["clients"] == 1
    assert body["summary"]["connections"]["total"] == 1
    assert not any(card["kind"] == "empty" for card in body["cards"])
    assert not any(card["kind"] == "session" for card in body["cards"])
    assert body["wizard"]["steps"][1]["sessions_count"] == 1
    assert [c["name"] for c in body["wizard"]["steps"][1]["clients"]] == ["v"]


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
    assert body["human"]["events"] == 1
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


def test_project_development_snapshot_is_readonly_and_projects_team_artifacts(cowork_api, tmp_path):
    from domain_center import store as domain_store
    from domain_center import team as team_mod

    # 1) 无 teams/ 的旧项目：快照不补建团队文件、project.json 不变
    project = domain_store.create_project(
        {"name": "合同解析", "package_name": "contract_parse", "brief": {"goal": "解析合同"}},
        actor="admin",
    )
    pid = project["id"]
    directory, _ = domain_store._load_project(pid)
    # 模拟 #691 之前的旧项目：没有 teams/ 目录（当前 create_project 会初始化轻量团队）
    shutil.rmtree(directory / "teams", ignore_errors=True)
    project_file = directory / "project.json"
    before_bytes = project_file.read_bytes()
    before_mtime = project_file.stat().st_mtime_ns
    snap0 = domain_store.project_development_snapshot()
    assert snap0["unavailable"] is False
    assert snap0["projects"] == 1 and snap0["active"] == 1
    assert snap0["agents"] == 0 and snap0["submissions"] == 0
    for label in ("知识获取", "本体建模", "证据整理", "质检/复核", "出题官", "训练管家"):
        assert label in snap0["role_labels"].values()
    item0 = snap0["items"][0]
    assert item0["name"] == "合同解析" and item0["package_name"] == "contract_parse"
    assert item0["agents"] == 0 and item0["roles"] == [] and item0["team_agents"] == []
    assert item0["tokens_issued"] == 0 and item0["roles_merged"] is False
    assert item0["last_validation"] is None
    assert not (directory / "teams").exists()
    assert project_file.read_bytes() == before_bytes
    assert project_file.stat().st_mtime_ns == before_mtime

    # 2) 有团队：light 1 智能体 6 角色（合并）
    _, project = domain_store._load_project(pid)
    team = team_mod.ensure_team(directory, project)
    tid = team["team_id"]
    # 人为写入一个不带明文的 token 元信息，验证将 submitter 绑定到团队
    team_file = directory / "teams" / f"{tid}.json"
    team_data = json.loads(team_file.read_text(encoding="utf-8"))
    team_data["tokens"] = [{"token_id": "tok_demo", "agent_id": f"{tid}-agent-1", "role_group": "general", "masked": "oa_agent_…demo"}]
    team_data["token_count"] = 1
    team_file.write_text(json.dumps(team_data, ensure_ascii=False), encoding="utf-8")

    # 两份产物 + 最近一次校验失败 + 时间线
    art1 = directory / "artifacts" / "1"
    art2 = directory / "artifacts" / "2"
    art1.mkdir(parents=True)
    art2.mkdir(parents=True)
    (art1 / "manifest.json").write_text(json.dumps({
        "artifact_seq": 1, "submitted_at": "2026-12-20T01:00:00+00:00",
        "submitted_by": "team:other-tid:knowledge",
    }, ensure_ascii=False), encoding="utf-8")
    (art2 / "manifest.json").write_text(json.dumps({
        "artifact_seq": 2, "submitted_at": "2026-12-20T02:00:00+00:00",
        "submitted_by": f"team:{tid}:knowledge",
    }, ensure_ascii=False), encoding="utf-8")
    with (directory / "timeline.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({
            "ts": "2026-12-20T02:05:00+00:00", "action": "artifact.validated",
            "actor": "admin", "result": "failed", "artifact_seq": 2,
            "errors": ["包名不合法：须小写"], "checksum": "abc",
        }, ensure_ascii=False) + "\n")
        fh.write(json.dumps({
            "ts": "2026-12-20T02:10:00+00:00", "action": "artifact.validated",
            "actor": "admin", "result": "failed", "artifact_seq": 2,
            "errors": ["最新一次失败原因"], "checksum": "abc",
        }, ensure_ascii=False) + "\n")
    snap1 = domain_store.project_development_snapshot()
    item1 = snap1["items"][0]
    assert item1["id"] == pid
    assert item1["agents"] == 1
    assert item1["roles"] == ["knowledge", "modeling", "evidence", "quality", "question", "training"]
    assert item1["roles_merged"] is True
    assert len(item1["team_agents"]) == 1
    assert item1["team_agents"][0]["agent_id"] == f"{tid}-agent-1"
    assert item1["team_agents"][0]["roles"] == item1["roles"]
    assert item1["tokens_issued"] == 1
    assert item1["submissions"] == 2
    assert item1["last_submission_at"] == "2026-12-20T02:00:00+00:00"
    assert item1["submitter"] == f"team:{tid}:knowledge"
    assert item1["submitter_bound"] is True
    assert item1["last_validation"] == {
        "at": "2026-12-20T02:10:00+00:00",
        "result": "failed",
        "artifact_seq": 2,
        "message": "最新一次失败原因",
    }
    assert item1["last_activity"] and item1["last_activity"] >= "2026-12-20T02:10:00+00:00"
    assert "oa_agent_…demo" not in json.dumps(snap1, ensure_ascii=False)
    # 归档项目不进快照
    domain_store.archive_project(pid, actor="admin")
    snap_archived = domain_store.project_development_snapshot()
    assert snap_archived["projects"] == 0 and snap_archived["items"] == []

    # 3) 读取异常整体降级；名册其余字段正常
    domain_store.create_project({"name": "排序甲", "package_name": "sort_a"}, actor="admin")
    domain_store.create_project({"name": "排序乙", "package_name": "sort_b"}, actor="admin")
    original = domain_store.projects_root
    def boom():
        raise RuntimeError("projects root unreadable")
    domain_store.projects_root = boom
    try:
        degraded = domain_store.project_development_snapshot()
        assert degraded == {
            "unavailable": True, "role_labels": {}, "projects": 0, "active": 0,
            "agents": 0, "submissions": 0, "recent_at": None, "items": [],
        }
        body = cowork_api.client.get("/api/agents").json()
        assert body["project_development"] == degraded
        assert "version" in body and "summary" in body
    finally:
        domain_store.projects_root = original


def test_project_development_snapshot_truncates_at_20_and_sorts_active_first(cowork_api):
    from domain_center import store as domain_store

    ids = []
    for index in range(21):
        item = domain_store.create_project(
            {"name": f"批量项目{index:02d}", "package_name": f"batch_{index:02d}"},
            actor="admin",
        )
        ids.append(item["id"])
    # 把一个项目标记为 active（非进行中），应排到最后
    directory, project = domain_store._load_project(ids[0])
    project["status"] = "active"
    domain_store._save_project(directory, project)
    snap = domain_store.project_development_snapshot()
    assert snap["projects"] == 21
    assert snap["active"] == 20
    assert len(snap["items"]) == 20
    assert all(item["id"] != ids[0] for item in snap["items"])
    # 进行中优先：active（已安装/已激活）不在前 20
    snap_after = domain_store.project_development_snapshot()
    assert snap_after["items"][0]["status"] not in {"installed", "active"}
