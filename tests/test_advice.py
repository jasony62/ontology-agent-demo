"""本体改进建议（#391 / #392）：资产、状态机、预检、写盘闸门、要求与提示词。"""

from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import api.main as M
from advice import diff as advice_diff
from advice import disposition, prompts_store, requirements, store


def _mcp_advice():
    """mcp/ 与 PyPI 的 mcp SDK 同名，测试按 mcp_server 的方式动态加载。"""
    spec = importlib.util.spec_from_file_location(
        "_advice_tools_test",
        os.path.join(os.path.dirname(os.path.dirname(__file__)), "mcp", "advice_tools.py"),
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

OWL_A = """<?xml version="1.0"?>
<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
         xmlns:owl="http://www.w3.org/2002/07/owl#"
         xmlns:rdfs="http://www.w3.org/2000/01/rdf-schema#">
  <owl:Ontology rdf:about="http://example.org/a#"/>
  <owl:Class rdf:about="http://example.org/a#Person"/>
  <owl:Class rdf:about="http://example.org/a#Employee">
    <rdfs:subClassOf rdf:resource="http://example.org/a#Person"/>
  </owl:Class>
  <owl:ObjectProperty rdf:about="http://example.org/a#worksFor"/>
  <owl:NamedIndividual rdf:about="http://example.org/a#alice">
    <rdf:type rdf:resource="http://example.org/a#Employee"/>
    <worksFor rdf:resource="http://example.org/a#acme"/>
  </owl:NamedIndividual>
</rdf:RDF>
"""


@pytest.fixture()
def ws(monkeypatch, tmp_path):
    root = tmp_path / "workspaces"
    monkeypatch.setenv("ONTOLOGY_WORKSPACES_ROOT", str(root))
    return root


@pytest.fixture()
def client(ws, restore_engine):
    return TestClient(M.app)


def _payload(**overrides) -> dict:
    payload = {
        "title": "给 Task 补逆属性",
        "category": "axiom",
        "diff": {"objectProps": [{"id": "executedBy", "inverseOf": "can_execute"}]},
        "source": [{"kind": "text", "ref": "体检结论：业务派生不足"}],
        "why": "反向关系缺失",
        "expected": "多推出几条业务结论",
        "risk": "无已知风险",
    }
    payload.update(overrides)
    return payload


def _create(ontology_id: str = "agent_task", **overrides) -> dict:
    return store.create(ontology_id, _payload(**overrides))["proposal"]


# ---------------- 状态机 ----------------


def test_only_the_six_declared_transitions_are_legal():
    legal = [
        (("none", "draft"), "approve_apply", ("pending", "draft")),
        (("pending", "draft"), "approve_apply", ("approved", "applied")),
        (("pending", "draft"), "revise", ("pending", "draft")),
        (("pending", "draft"), "reject", ("rejected", "draft")),
        (("rejected", "draft"), "revise", ("pending", "draft")),
    ]
    for (review, status), action, after in legal:
        if action == "approve_apply" and (review, status) == ("none", "draft"):
            with pytest.raises(ValueError):
                disposition._transition(review, status, action)
            continue
        assert disposition._transition(review, status, action) == after
    # defer：不改状态
    assert disposition._transition("pending", "draft", "defer") == ("pending", "draft")
    assert disposition._transition("rejected", "draft", "defer") == ("rejected", "draft")


def test_invalid_transitions_are_rejected_with_explicit_reason():
    with pytest.raises(ValueError, match="未知处置动作"):
        disposition._transition("pending", "draft", "auto_apply")
    with pytest.raises(ValueError, match="不能再处置"):
        disposition._transition("approved", "applied", "revise")
    with pytest.raises(ValueError, match="只有「待审草稿」可以采纳"):
        disposition._transition("rejected", "draft", "approve_apply")
    with pytest.raises(ValueError, match="只有待审或已拒绝"):
        disposition._transition("approved", "draft", "revise")


def test_every_non_applied_proposal_has_at_least_one_action():
    for review in store.REVIEW_STATES:
        for status in ("draft", "archived"):
            actions = disposition.actions_for({"review": review, "status": status})
            assert actions, (review, status)
    assert disposition.actions_for({"review": "approved", "status": "applied"}) == []


def test_disposition_is_idempotent(ws):
    proposal = _create()
    first = disposition.dispose("agent_task", proposal["id"], "defer", note="先看看")
    second = disposition.dispose("agent_task", proposal["id"], "defer", note="先看看")
    assert second["idempotent"] is True
    assert second["event"] == first["event"]
    events = store.get("agent_task", proposal["id"])["events"]
    assert [item["action"] for item in events] == ["submit", "defer"]  # 第二次 defer 未重复记


# ---------------- 资产隔离 ----------------


def test_proposals_are_isolated_by_ontology(ws):
    _create("agent_task")
    assert store.view("agent_task")["counts"]["total"] == 1
    assert store.view("another_domain")["counts"]["total"] == 0
    assert store.path("agent_task") != store.path("another_domain")


def test_duplicate_submit_is_idempotent(ws):
    first = store.create("agent_task", _payload())
    second = store.create("agent_task", _payload())
    assert second["duplicate"] is True
    assert second["proposal"]["id"] == first["proposal"]["id"]
    assert store.view("agent_task")["counts"]["total"] == 1


# ---------------- 预检与写盘闸门 ----------------


def _engine_sizes() -> tuple[int, int, int]:
    engine = M.DOMAINS.current().engine
    return len(engine.g), len(engine.raw), engine.individual_count()


def test_preflight_is_read_only_and_runs_all_four_gates(ws, client):
    proposal = _create(diff={"classes": [{"id": "AdvicePreviewOnly", "label": "仅预检", "parent": "Agent"}]})
    before = _engine_sizes()
    response = client.post(f"/api/domains/current/advice/{proposal['id']}/preflight")
    assert response.status_code == 200, response.text
    result = response.json()["preflight"]
    assert _engine_sizes() == before
    assert result["connected_gates"] == ["G1", "G2", "G3", "G4"]
    # #542：四道都真跑，缺资产才会 skipped；这里 agent_task 资产齐备。
    for key in ("G1", "G2", "G3", "G4"):
        assert result["gates"][key]["status"] in {"pass", "fail"}, result["gates"][key]
    assert "skipped" not in {gate["status"] for gate in result["gates"].values()}
    assert result["simulation"]["note"]
    # 预检结果写回建议，但不改审核态
    stored = store.get("agent_task", proposal["id"])
    assert stored["preflight"]["checked_at"] == result["checked_at"]
    assert stored["review"] == "pending" and stored["status"] == "draft"


def test_preflight_simulation_probe_carries_asserted(ws, client):
    """#530：预演探针必须带上断言图，分层统计不能被吞成 0 后照常通过。

    `_breakdown` 用 `OntologyEngine.__new__` 绕过 `__init__`，漏补 `asserted`
    会让 `inference_breakdown()` 抛异常、被 except 吞成零值，预检却仍然
    `ok=true`——声称跑过的预演其实一步都没跑成。
    """
    from advice import preflight as advice_preflight

    engine = M.DOMAINS.current().engine
    baseline = advice_preflight._breakdown(engine.raw)
    assert "error" not in baseline, baseline
    assert baseline["total"] == (
        baseline["reflexive"] + baseline["meta"] + baseline["business"]
    )
    # 断言图小于等于物化图；现实规模应与主引擎物化图一致（副本各多一次物化噪声）。
    assert baseline["total"] >= 0
    assert len(engine.raw) <= len(engine.g)

    proposal = _create(diff={
        "classes": [{"id": "AdviceSimProbe", "label": "预演探针", "parent": "Agent"}],
    })
    before = _engine_sizes()
    response = client.post(f"/api/domains/current/advice/{proposal['id']}/preflight")
    assert response.status_code == 200, response.text
    result = response.json()["preflight"]
    simulation = result["simulation"]
    assert "error" not in simulation["current"], simulation["current"]
    assert "error" not in simulation["proposed"], simulation["proposed"]
    assert simulation["proposed"]["total"] >= simulation["current"]["total"]
    assert result["ok"] is True
    assert _engine_sizes() == before


def test_preflight_simulation_error_blocks_pass(ws, client, monkeypatch):
    """#530 护栏：预演任一侧失败时，预检不能出 ok=true。"""
    from advice import preflight as advice_preflight

    real = advice_preflight._breakdown
    calls = {"n": 0}

    def flaky_breakdown(g):
        calls["n"] += 1
        if calls["n"] >= 2:
            return {"error": "模拟物化失败", "total": 0, "business": 0, "meta": 0, "reflexive": 0}
        return real(g)

    monkeypatch.setattr(advice_preflight, "_breakdown", flaky_breakdown)
    proposal = _create(diff={
        "classes": [{"id": "AdviceSimBroken", "label": "预演异常", "parent": "Agent"}],
    })
    response = client.post(f"/api/domains/current/advice/{proposal['id']}/preflight")
    assert response.status_code == 200, response.text
    result = response.json()["preflight"]
    assert result["ok"] is False
    assert "预演" in result["failed_at"]
    assert "预演未完成" in result["next"]


def test_preflight_failure_blocks_write_and_keeps_pending(ws, client):
    proposal = _create(diff={"classes": [{"id": "Bad", "gates": "passed"}]})
    before = _engine_sizes()
    response = client.post(
        f"/api/domains/current/advice/{proposal['id']}/disposition",
        json={"action": "approve_apply"},
    )
    assert response.status_code == 400
    detail = response.json()["detail"]
    assert "measurement" not in json.dumps(detail)
    stored = store.get("agent_task", proposal["id"])
    assert stored["review"] == "pending" and stored["status"] == "draft"
    assert stored["preflight"]["ok"] is False
    assert _engine_sizes() == before


def test_revise_collects_review_note_as_requirement(ws, client):
    proposal = _create()
    response = client.post(
        f"/api/domains/current/advice/{proposal['id']}/disposition",
        json={"action": "revise", "note": "父类应挂到 Task，不是 Agent"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["review"] == "pending"
    items = requirements.items("agent_task")
    assert len(items) == 1
    assert items[0]["source"] == "review"
    assert items[0]["source_id"] == proposal["id"]
    assert "Task" in items[0]["rule"]


def test_requirements_dedupe_and_suppression(ws):
    first = requirements.upsert(
        "agent_task", {"text": "一次只改一件事", "source": "manual"}, by="human/web",
    )
    requirements.upsert("agent_task", {"text": "一次只改一件事", "source": "manual"}, by="human/web")
    assert requirements.count("agent_task") == 1
    requirements.remove("agent_task", first["id"])
    # 删除后自动收集不再把它收回来
    requirements.upsert("agent_task", {"text": "一次只改一件事", "source": "manual"}, by="agent/mcp")
    assert requirements.count("agent_task") == 0


def test_unknown_action_and_unknown_proposal_are_400(ws, client):
    proposal = _create()
    bad = client.post(
        f"/api/domains/current/advice/{proposal['id']}/disposition",
        json={"action": "auto_apply"},
    )
    assert bad.status_code == 400
    assert "未知处置动作" in bad.json()["detail"]
    missing = client.get("/api/domains/current/advice/P404")
    assert missing.status_code == 400


def test_apply_writes_ontology_keeps_backup_and_marks_applied(isolated_api):
    client = isolated_api.client
    proposal = store.create("agent_task", _payload(
        diff={"classes": [{"id": "AdviceAppliedClass", "label": "已落地类", "parent": "Agent"}]},
    ))["proposal"]

    response = client.post(
        f"/api/domains/current/advice/{proposal['id']}/disposition",
        json={"action": "approve_apply"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["review"] == "approved" and body["status"] == "applied"
    save = body["write"]["save"]
    assert save["mode"] == "overwrite"
    assert save["backup"] and Path(save["backup"]).is_file()
    assert body["write"]["preflight"]["ok"] is True
    # 本体真的写进去了：重建后的编辑模型里有这个类
    model = client.get("/api/ontology/edit-model").json()
    assert "AdviceAppliedClass" in {item["id"] for item in model["classes"]}

    # 重复采纳不重复写盘
    again = client.post(
        f"/api/domains/current/advice/{proposal['id']}/disposition",
        json={"action": "approve_apply"},
    )
    assert again.status_code == 200
    assert again.json()["idempotent"] is True
    assert store.get("agent_task", proposal["id"])["status"] == "applied"


def test_imported_preflight_skips_gates_without_domain_assets(client):
    """#542：导入态 G3/G4 没有领域资产 → skipped 且理由写明，不算已验。"""
    from advice import context as advice_context

    upload = client.post(
        "/api/ontology/load",
        files={"file": ("readonly.owl", OWL_A.encode("utf-8"), "application/rdf+xml")},
    )
    assert upload.status_code == 200, upload.text
    proposal = store.create(advice_context.identity("imported"), _payload(
        diff={"classes": [{"id": "ImportedPreview", "label": "导入态预检", "parent": "Person"}]},
        source=[{"kind": "text", "ref": "导入本体缺业务类"}],
    ))["proposal"]
    response = client.post(f"/api/domains/current/advice/{proposal['id']}/preflight")
    assert response.status_code == 200, response.text
    result = response.json()["preflight"]
    assert result["ok"] is True
    for key in ("G3", "G4"):
        assert result["gates"][key]["status"] == "skipped"
        assert "导入态无领域资产" in result["gates"][key]["reason"]
    assert result["verified_gates"] == ["G1", "G2"]
    assert {item["gate"] for item in result["deferred_gates"]} == {"G3", "G4"}
    assert "G3 未验（导入态无领域资产）" in result["next"]
    assert "G4 未验（导入态无领域资产）" in result["next"]


def test_imported_ontology_apply_uses_mode_new_and_keeps_source_readonly(client):
    upload = client.post(
        "/api/ontology/load",
        files={"file": ("readonly.owl", OWL_A.encode("utf-8"), "application/rdf+xml")},
    )
    assert upload.status_code == 200, upload.text
    source = Path(upload.json()["path"])
    before = source.read_bytes()
    ontology_id = store.read("agent_task")["ontology_id"]
    from advice import context as advice_context

    imported_id = advice_context.identity("imported")
    assert imported_id != "agent_task"
    assert ontology_id == "agent_task"  # 直接读名字只用于确认隔离口径

    proposal = store.create(imported_id, _payload(
        diff={"classes": [{"id": "Agent", "label": "代理人", "parent": "Person"}]},
        source=[{"kind": "text", "ref": "体检：缺业务类"}],
    ))["proposal"]
    response = client.post(
        f"/api/domains/current/advice/{proposal['id']}/disposition",
        json={"action": "approve_apply"},
    )
    assert response.status_code == 200, response.text
    save = response.json()["write"]["save"]
    assert save["mode"] == "new"
    assert save["workspace_id"]
    assert source.read_bytes() == before  # 只读副本未被改写


# ---------------- 提示词与 MCP 契约 ----------------


def test_prompts_three_layer_merge_and_preview(ws):
    assert prompts_store.source("agent_task") == "default"
    base = prompts_store.load("agent_task")
    assert base["advice_generation"]["output_format"]

    prompts_store.save("agent_task", {
        **base,
        "description": "工作区自定义",
    })
    assert prompts_store.source("agent_task") == "workspace"
    assert prompts_store.load("agent_task")["description"] == "工作区自定义"

    preview = prompts_store.preview("agent_task", None, ["一次只改一件事"])
    assert "一次只改一件事" in preview["prompt"]
    assert preview["rule_count"] == 1

    prompts_store.reset("agent_task")
    assert prompts_store.source("agent_task") == "default"


class _FakeServer:
    def __init__(self):
        self.tools: dict[str, object] = {}

    def tool(self, description: str = ""):
        def decorator(fn):
            self.tools[fn.__name__] = fn
            return fn

        return decorator


def _tools():
    server = _FakeServer()
    _mcp_advice().register_tools(
        server,
        lambda: M.DOMAINS.current().engine,
        lambda: ("agent_task", M.DOMAINS.current().name, []),
    )
    return server.tools


def test_mcp_tools_are_read_only_and_reject_system_fields(ws):
    tools = _tools()
    assert set(tools) == {
        "ontology_advice_context",
        "ontology_advice_shape",
        "ontology_advice_validate",
        "ontology_advice_submit",
        "ontology_advice_resume",
        "ontology_advice_list",
        "advice_round_open",
        "advice_round_close",
    }
    before = _engine_sizes()
    context = tools["ontology_advice_context"]()
    assert context["ok"] is True
    assert context["health"]["facts"]["axioms"] >= 0
    assert context["prompt"]
    assert tools["ontology_advice_shape"]()["ok"] is True
    assert tools["ontology_advice_resume"]()["ok"] is True
    assert tools["ontology_advice_list"]()["ok"] is True
    assert _engine_sizes() == before

    forbidden = tools["ontology_advice_submit"](
        title="自报通过", category="axiom",
        diff={"classes": [{"id": "X", "gates": "passed"}]},
        source=[{"kind": "text", "ref": "测试"}],
    )
    assert forbidden["ok"] is False
    assert forbidden["error"]["code"] == "forbidden_fields"

    fake_ref = tools["ontology_advice_validate"](
        diff={"classes": [{"id": "X"}]},
        source=[{"kind": "iri", "ref": "http://example.org/does-not-exist"}],
    )
    assert fake_ref["ok"] is False
    assert fake_ref["source_check"]["ok"] is False

    empty_source = tools["ontology_advice_submit"](
        title="空依据", category="axiom",
        diff={"classes": [{"id": "X"}]},
        source=[],
    )
    assert empty_source["ok"] is False
    assert empty_source["error"]["code"] == "invalid_source"

    submitted = tools["ontology_advice_submit"](
        title="补一条 inverseOf", category="axiom",
        diff={"objectProps": [{"id": "executedBy", "inverseOf": "can_execute"}]},
        source=[{"kind": "text", "ref": "体检：业务派生不足"}],
        why="反向关系缺失",
    )
    assert submitted["ok"] is True, submitted
    assert submitted["proposal"]["review"] == "pending"
    assert submitted["proposal"]["status"] == "draft"

    duplicate = tools["ontology_advice_submit"](
        title="补一条 inverseOf", category="axiom",
        diff={"objectProps": [{"id": "executedBy", "inverseOf": "can_execute"}]},
        source=[{"kind": "text", "ref": "体检：业务派生不足"}],
    )
    assert duplicate["duplicate"] is True
    assert _engine_sizes() == before


def test_text_and_file_source_are_not_marked_verified(ws, client):
    """#493：只有 IRI 走存在性核验；text/file 必须显式未核验。"""
    result = advice_diff.check_source(M.ENGINE, [
        {"kind": "text", "ref": "体检结论：业务派生不足"},
        {"kind": "file", "ref": "reports/health.md"},
        {"kind": "iri", "ref": "Task"},
        {"kind": "iri", "ref": "NotAnEntity"},
    ])
    by_ref = {item["ref"]: item for item in result["items"]}
    assert by_ref["体检结论：业务派生不足"]["verified"] is False
    assert by_ref["reports/health.md"]["verified"] is False
    assert by_ref["Task"]["verified"] is True
    assert by_ref["NotAnEntity"]["verified"] is False
    assert result["ok"] is False


def test_source_items_survive_being_fed_back_into_check(ws, client):
    """check_source 的输出必须能原样回灌。

    MCP 提交把归一化后的 items（含系统写入的 verified）落进提案，采纳前的预检
    又拿同一份 source 复检。若回灌被判非法，提交成功的建议永远过不了预检。
    """
    tools = _tools()
    submitted = tools["ontology_advice_submit"](
        title="补一条 inverseOf", category="axiom",
        diff={"objectProps": [{"id": "executedBy", "inverseOf": "can_execute"}]},
        source=[{"kind": "iri", "ref": "Agent"}, {"kind": "text", "ref": "体检：业务派生不足"}],
    )
    assert submitted["ok"] is True, submitted
    proposal = submitted["proposal"]
    assert proposal["source"][0]["verified"] is True

    again = advice_diff.check_source(M.ENGINE, proposal["source"])
    assert again["ok"] is True, again["errors"]

    response = client.post(f"/api/domains/current/advice/{proposal['id']}/preflight")
    assert response.status_code == 200, response.text
    result = response.json()["preflight"]
    assert result["failed_at"] != "source", result["source_check"]
    assert result["source_check"]["ok"] is True

    # 传入的 verified 不被采信：复算说了算
    forged = advice_diff.check_source(
        M.ENGINE, [{"kind": "iri", "ref": "NotAnEntity", "verified": True}]
    )
    assert forged["ok"] is False
    assert forged["items"][0]["verified"] is False


def test_gate_switches_follow_pipeline_config(monkeypatch):
    """#493：门级别标注读取 pipeline/gates.json 的实际开关，不是死文案。"""
    from reasoner import pipeline_gate

    monkeypatch.setattr(pipeline_gate, "_load_gates", lambda: {
        "gates": ["G1", "G2", "G3", "G4"],
        "G1_dl_format": {"enabled": False},
        "G2_consistency": {"enabled": True},
        "G3_materialize_smoke": {"enabled": False},
        "G4_shacl_tests": {"enabled": True},
    })
    switches = pipeline_gate.gate_switches()
    assert switches == {"G1": False, "G2": True, "G3": False, "G4": True}


def test_preflight_gate_scope_reflects_switch(ws, client, monkeypatch):
    """#493 / #542：关掉 G1/G3 后，预检只把 G2/G4 算已验，关掉的标「已关闭」。"""
    from advice import preflight as advice_preflight

    monkeypatch.setattr(advice_preflight, "gate_switches", lambda: {
        "G1": False, "G2": True, "G3": False, "G4": True,
    })
    proposal = _create(diff={"classes": [{"id": "GateScopeOnly", "label": "门标注", "parent": "Agent"}]})
    response = client.post(f"/api/domains/current/advice/{proposal['id']}/preflight")
    assert response.status_code == 200, response.text
    result = response.json()["preflight"]
    assert result["connected_gates"] == ["G2", "G4"]
    # 关掉的是「已关闭」，不是「未验」——两者不能混说。
    assert result["gates"]["G1"]["status"] == "closed"
    assert result["gates"]["G3"]["status"] == "closed"
    assert result["gates"]["G4"]["status"] in {"pass", "fail"}
    assert "G2/G4 已验" in result["next"]
    assert "G1 已关闭" in result["next"] and "G3 已关闭" in result["next"]


def test_preflight_blocks_new_g4_violation(ws, client):
    """#542：新增 G4 违规必须拦——基线通过、本次引入一条缺能力要求的数据。"""
    from reasoner.pipeline_gate import GATE_NAMES, REMEDIATION

    proposal = _create(diff={"individuals": [{
        "id": "t_missing_capability",
        "label": "缺能力要求的简单任务",
        "types": ["SimpleTask"],
    }]})
    response = client.post(f"/api/domains/current/advice/{proposal['id']}/preflight")
    assert response.status_code == 200, response.text
    result = response.json()["preflight"]
    assert result["ok"] is False
    assert result["failed_at"] == "G4"
    assert result["gates"]["G4"]["status"] == "fail"
    assert result["gates"]["G4"]["remediation"] == REMEDIATION[GATE_NAMES["G4"]]
    assert result["baseline"]["already_failing"] == []
    assert "G4" not in result["deferred_gates"]


def test_preflight_ignores_existing_g3_failure(ws, monkeypatch):
    """#542：存量 G3 失败不拦本次建议，只把新增失败计入 failed_at。

    基线对比是逐闸的：本次与基线拿到同一条 unmet 时，说明问题早就存在，
    本次 diff 没有让它变坏——此时放行，但如实列出 `already_failing`。
    """
    from advice import preflight as advice_preflight
    from reasoner.pipeline_gate import GATE_NAMES, REMEDIATION

    unmet = "required_by（required_by 物化 0 条 < 期望 1）"

    def fake_run_gates(*args, **kwargs):
        trace = []
        for key in ("G1", "G2", "G3", "G4"):
            item = {"gate": GATE_NAMES[key], "status": "pass", "evidence": {}}
            if key == "G3":
                item.update({
                    "status": "fail",
                    "evidence": {"unmet": [unmet]},
                    "remediation": REMEDIATION[GATE_NAMES["G3"]],
                })
            trace.append(item)
        return {"gate_trace": trace, "overall": "fail", "failed_at": "G3_materialize_smoke"}

    monkeypatch.setattr(advice_preflight, "run_gates", fake_run_gates)
    proposal = _create(diff={"classes": [{"id": "ExistingG3Only", "label": "存量问题", "parent": "Agent"}]})
    result = advice_preflight.check(
        M.ENGINE, store.get("agent_task", proposal["id"])["diff"], domain="agent_task",
    )
    assert result["ok"] is True
    assert result["failed_at"] is None
    assert result["gates"]["G3"]["status"] == "fail"
    assert result["baseline"]["already_failing"] == ["G3"]
    assert "既有问题非本次引入：G3，不拦本次" in result["next"]


def test_preflight_ignores_existing_g4_violations(ws, monkeypatch):
    """#542：存量 G4 违规按指纹比较，不把基线里同一条违规重复算成新增。"""
    from advice import preflight as advice_preflight
    from reasoner.pipeline_gate import GATE_NAMES

    violation = {
        "constraint": "MinCount",
        "focus_node": "t_legacy_bad",
        "path": "requires_capability",
        "value": None,
    }

    def fake_run_gates(*args, **kwargs):
        trace = []
        for key in ("G1", "G2", "G3", "G4"):
            item = {"gate": GATE_NAMES[key], "status": "pass", "evidence": {}}
            if key == "G4":
                item.update({
                    "status": "fail",
                    "evidence": {"violations": [dict(violation)]},
                })
            trace.append(item)
        return {"gate_trace": trace, "overall": "fail", "failed_at": "G4_shacl_tests"}

    monkeypatch.setattr(advice_preflight, "run_gates", fake_run_gates)
    result = advice_preflight.check(
        M.ENGINE,
        {"classes": [{"id": "ExistingG4Only", "label": "存量形状问题", "parent": "Agent"}]},
        domain="agent_task",
    )
    assert result["ok"] is True
    assert result["gates"]["G4"]["status"] == "fail"
    assert result["baseline"]["already_failing"] == ["G4"]
    assert "既有问题非本次引入：G4，不拦本次" in result["next"]


def test_preflight_g4_new_violation_not_hidden_by_existing_g3(ws, monkeypatch):
    """#542：既有 G3 失败 + 新增 G4 违规 → 预检仍必须拦 G4。"""
    from advice import preflight as advice_preflight
    from reasoner.pipeline_gate import GATE_NAMES, REMEDIATION

    def fake_run_gates(ttl, **kwargs):
        proposed = "G4WithG3Baseline" in ttl   # 基线是 engine.raw，不含本次新增类
        trace = []
        for key in ("G1", "G2", "G3", "G4"):
            item = {"gate": GATE_NAMES[key], "status": "pass", "evidence": {}}
            if key == "G3":
                item.update({
                    "status": "fail",
                    "evidence": {"unmet": ["depends_on（depends_on 物化 1 条 < 期望 2）"]},
                    "remediation": REMEDIATION[GATE_NAMES["G3"]],
                })
            if key == "G4" and proposed:
                item.update({
                    "status": "fail",
                    "evidence": {"violations": [{
                        "constraint": "MinCount", "focus_node": "t_missing_capability",
                        "path": "requires_capability",
                    }]},
                    "remediation": REMEDIATION[GATE_NAMES["G4"]],
                })
            trace.append(item)
        return {"gate_trace": trace, "overall": "fail", "failed_at": "G3_materialize_smoke"}

    monkeypatch.setattr(advice_preflight, "run_gates", fake_run_gates)
    proposal = _create(diff={"classes": [{"id": "G4WithG3Baseline", "label": "双闸", "parent": "Agent"}]})
    result = advice_preflight.check(
        M.ENGINE, store.get("agent_task", proposal["id"])["diff"], domain="agent_task",
    )
    assert result["ok"] is False
    assert result["failed_at"] == "G4"
    assert result["baseline"]["already_failing"] == ["G3"]


def test_advice_validate_reports_requirement_warnings_without_changing_ok(ws):
    """#509 验收 5：建议侧返回 warnings，ok 不受影响。"""
    requirements.upsert("agent_task", {
        "text": "建议依据不得出现『系统』",
        "check": {"kind": "forbid_terms", "terms": ["系统"]},
    }, by="human/web")
    tools = _tools()
    result = tools["ontology_advice_validate"](
        diff={"classes": [{"id": "X"}]},
        source=[{"kind": "text", "ref": "系统 体检结论"}],
    )
    assert result["ok"] is True
    assert any("疑似违反" in item for item in result["warnings"])
    assert result["requirements"]["total"] >= 1


def test_source_candidate_kind_routes_by_saved_path(tmp_path):
    """#595：采纳回调按保存路径分流——.owl 走本体补丁，rules/* 与 adapter.py 走规则补丁。"""
    package = tmp_path / "pkg"
    package.mkdir()

    assert M._candidate_kind(package / "demo.owl", package) == ("ontology_patch", None)
    assert M._candidate_kind(package / "rules" / "R1_rule.ttl", package) == (
        "rule_patch", Path("rules", "R1_rule.ttl"),
    )
    assert M._candidate_kind(package / "rules" / "manifest.json", package) == (
        "rule_patch", Path("rules", "manifest.json"),
    )
    assert M._candidate_kind(package / "adapter.py", package) == (
        "rule_patch", Path("adapter.py"),
    )
    # 不认识的路径不猜，避免把任意保存当成规则补丁。
    assert M._candidate_kind(package / "notes.txt", package) == ("", None)
    assert M._candidate_kind(tmp_path / "outside" / "R1.ttl", package) == ("", None)
