"""#708：项目目标对话式补全与回填（brief_locks + 双层过滤 + MCP 写回）。"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

from domain_center import store

ROOT = Path(__file__).resolve().parent.parent
MCP_TOOLS = ROOT / "mcp" / "domain_project_tools.py"
BACKFILL_KEYS = ["scope", "non_goals", "cqs", "terms", "examples", "rules_source", "acceptance"]


def _load_tools():
    spec = importlib.util.spec_from_file_location("_mcp_project_tools_708", MCP_TOOLS)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def admin779(monkeypatch):
    monkeypatch.setenv("ONTOLOGY_ADMIN_TOKEN", "admin-708")
    return {"Authorization": "Bearer admin-708"}


def _project(client, admin, **payload):
    body = {"name": "回填项目", "brief": {"goal": "人定目标"}, **payload}
    res = client.post("/api/domain-projects", headers=admin, json=body)
    assert res.status_code == 200, res.text
    return res.json()


def _agent_token(client, admin, project_id):
    res = client.post(
        "/api/admin/agent-tokens",
        headers=admin,
        json={"project_id": project_id, "expires_in_seconds": 600},
    )
    assert res.status_code == 200, res.text
    return res.json()["token"]


def test_brief_locks_default_switch_persist_and_audit(isolated_api, admin779):
    client = isolated_api.client
    admin = admin779
    project = _project(client, admin)
    pid = project["id"]
    assert project["brief_locks"] == []
    assert project["brief_sources"] == {}
    assert project["brief_backfill"] is None

    patched = client.patch(
        f"/api/domain-projects/{pid}", headers=admin,
        json={"brief_locks": ["cqs", "scope", "cqs"]},
    )
    assert patched.status_code == 200, patched.text
    detail = patched.json()
    assert detail["brief_locks"] == ["scope", "cqs"]
    assert detail["brief_locks"] == client.get(f"/api/domain-projects/{pid}", headers=admin).json()["brief_locks"]
    # brief.json 不混入锁字段
    brief_file = json.loads((store.projects_root() / pid / "brief.json").read_text(encoding="utf-8"))
    assert "brief_locks" not in brief_file
    timeline = client.get(f"/api/domain-projects/{pid}/timeline", headers=admin).json()["timeline"]
    lock_events = [item for item in timeline if item.get("action") == "brief.lock_changed"]
    assert lock_events and lock_events[-1]["actor"]
    assert lock_events[-1]["before"] == [] and lock_events[-1]["after"] == ["scope", "cqs"]

    # 解除锁定同样持久化
    unlocked = client.patch(f"/api/domain-projects/{pid}", headers=admin, json={"brief_locks": ["scope"]})
    assert unlocked.status_code == 200
    assert unlocked.json()["brief_locks"] == ["scope"]

    # 非法锁字段 / 类型直接拒绝
    assert client.patch(f"/api/domain-projects/{pid}", headers=admin, json={"brief_locks": ["goal"]}).status_code == 400
    assert client.patch(f"/api/domain-projects/{pid}", headers=admin, json={"brief_locks": "scope"}).status_code == 400
    assert client.patch(f"/api/domain-projects/{pid}", headers=admin, json={"brief_locks": {"scope": True}}).status_code == 400

    # agent 不能改锁
    token = _agent_token(client, admin, pid)
    agent = {"Authorization": f"Bearer {token}"}
    denied = client.patch(f"/api/domain-projects/{pid}", headers=agent, json={"brief_locks": []})
    assert denied.status_code == 403
    assert client.get(f"/api/domain-projects/{pid}", headers=admin).json()["brief_locks"] == ["scope"]


def test_agent_lock_filtering_rest_both_paths_and_goal_forbidden(isolated_api, admin779):
    client = isolated_api.client
    admin = admin779
    project = _project(
        client, admin,
        brief={"goal": "人定目标", "scope": ["原范围"], "cqs": ["原问题"], "terms": ["原术语"]},
    )
    pid = project["id"]
    token = _agent_token(client, admin, pid)
    agent = {"Authorization": f"Bearer {token}"}
    assert client.patch(
        f"/api/domain-projects/{pid}", headers=admin, json={"brief_locks": ["scope", "cqs"]},
    ).status_code == 200

    # 路径 1：brief 字典
    res = client.patch(
        f"/api/domain-projects/{pid}", headers=agent,
        json={"brief": {"scope": ["越权范围"], "cqs": ["越权问题"], "terms": ["新术语"]}},
    )
    assert res.status_code == 200, res.text
    detail = res.json()
    assert detail["brief"]["scope"] == ["原范围"]
    assert detail["brief"]["cqs"] == ["原问题"]
    assert detail["brief"]["terms"] == ["新术语"]
    assert detail["brief_sources"]["terms"]["kind"] == "agent"

    # 路径 2：顶层散键（只挡 brief 字典会被绕过）
    res = client.patch(
        f"/api/domain-projects/{pid}", headers=agent,
        json={"scope": ["顶层越权"], "non_goals": ["不做 A"]},
    )
    assert res.status_code == 200, res.text
    detail = res.json()
    assert detail["brief"]["scope"] == ["原范围"]
    assert detail["brief"]["non_goals"] == ["不做 A"]

    # G4：agent 无法改 goal（顶层 / brief 字典都 403），状态落点不被动
    assert client.patch(f"/api/domain-projects/{pid}", headers=agent, json={"goal": "被改了"}).status_code == 403
    assert client.patch(
        f"/api/domain-projects/{pid}", headers=agent,
        json={"brief": {"goal": "被改了", "scope": ["仍被锁"]}},
    ).status_code == 403
    detail = client.get(f"/api/domain-projects/{pid}", headers=admin).json()
    assert detail["brief"]["goal"] == "人定目标"
    assert detail["brief"]["scope"] == ["原范围"]
    assert detail["status"] == "brief_ready"

    # 草稿项目：agent 不能把 goal 填进去推动状态；人填后才进入目标已填写
    draft = client.post("/api/domain-projects", headers=admin, json={"name": "草稿项目"}).json()
    draft_token = _agent_token(client, admin, draft["id"])
    draft_agent = {"Authorization": f"Bearer {draft_token}"}
    assert client.patch(f"/api/domain-projects/{draft['id']}", headers=draft_agent, json={"goal": "agent"}).status_code == 403
    assert client.patch(
        f"/api/domain-projects/{draft['id']}", headers=draft_agent,
        json={"brief": {"goal": "agent", "scope": ["范围"]}},
    ).status_code == 403
    still = client.get(f"/api/domain-projects/{draft['id']}", headers=admin).json()
    assert still["status"] == "draft" and still["brief"]["goal"] == ""
    human = client.patch(f"/api/domain-projects/{draft['id']}", headers=admin, json={"brief": {"goal": "人填目标"}})
    assert human.status_code == 200 and human.json()["status"] == "brief_ready"


def test_mcp_brief_update_applied_skipped_sources_and_goal_gate(isolated_api, admin779):
    client = isolated_api.client
    admin = admin779
    project = _project(client, admin, brief={"goal": "待补全目标"})
    pid = project["id"]
    assert client.patch(
        f"/api/domain-projects/{pid}", headers=admin, json={"brief_locks": ["scope", "cqs"]},
    ).status_code == 200
    token = _agent_token(client, admin, pid)
    mod = _load_tools()

    ctx = mod.domain_project_context(token=token)
    assert ctx["brief_locks"] == ["scope", "cqs"]
    assert ctx["brief"]["goal"] == "待补全目标"

    updates = {
        "scope": ["越权范围"],
        "non_goals": ["不做 B"],
        "cqs": ["越权问题"],
        "terms": ["术语"],
        "examples": ["示例"],
        "rules_source": "制度 A",
        "acceptance": ["可验收"],
    }
    result = mod.domain_project_brief_update(updates=updates, token=token, material_ids=["mat_0001"])
    assert result["ok"] is True
    assert result["applied"] == ["non_goals", "terms", "examples", "rules_source", "acceptance"]
    assert result["skipped"] == ["scope", "cqs"]
    assert result["brief"]["goal"] == "待补全目标"
    assert result["brief"]["scope"] == []
    assert result["brief"]["cqs"] == []
    assert result["brief"]["non_goals"] == ["不做 B"]
    assert result["brief"]["terms"] == ["术语"]

    detail = client.get(f"/api/domain-projects/{pid}", headers=admin).json()
    assert detail["brief"] == result["brief"]
    assert detail["brief_backfill"]["applied"] == result["applied"]
    assert detail["brief_backfill"]["skipped"] == result["skipped"]
    assert detail["brief_sources"]["terms"] == {
        "kind": "agent", "actor": detail["brief_sources"]["terms"]["actor"],
        "at": detail["brief_sources"]["terms"]["at"], "material_ids": ["mat_0001"],
    }
    assert "scope" not in detail["brief_sources"] and "cqs" not in detail["brief_sources"]
    # brief.json 与详情一致，时间线记录回填结果
    brief_file = json.loads((store.projects_root() / pid / "brief.json").read_text(encoding="utf-8"))
    assert brief_file == detail["brief"]
    timeline = client.get(f"/api/domain-projects/{pid}/timeline", headers=admin).json()["timeline"]
    backfill_events = [item for item in timeline if item.get("action") == "brief.backfilled"]
    assert backfill_events and backfill_events[-1]["applied"] == result["applied"]
    assert backfill_events[-1]["skipped"] == result["skipped"]

    # 人随后改 terms → 标人工确认；未改动的 examples 仍保留智能体来源
    human = client.patch(
        f"/api/domain-projects/{pid}", headers=admin,
        json={"brief": {"terms": ["人工改过的术语"], "examples": ["示例"]}},
    )
    assert human.status_code == 200, human.text
    sources = human.json()["brief_sources"]
    assert sources["terms"]["kind"] == "human"
    assert sources["examples"]["kind"] == "agent"
    assert sources["examples"]["material_ids"] == ["mat_0001"]

    # 底层函数也拒绝 goal（agent 只能回填 7 项）
    with pytest.raises(Exception):
        mod.domain_project_brief_update(token=token, brief={"terms": ["绕过锁但未锁"], "goal": "agent 写目标"})

    # 锁定项全部跳过时也返回 applied=[] / skipped 与最新回填结果
    skipped_only = mod.domain_project_brief_update(token=token, scope=["仍不写"], cqs=["仍不写"])
    assert skipped_only["applied"] == []
    assert skipped_only["skipped"] == ["scope", "cqs"]
    assert client.get(f"/api/domain-projects/{pid}", headers=admin).json()["brief"]["scope"] == []


def test_human_only_goal_then_agent_backfills_all_seven_and_plans(isolated_api, admin779):
    client = isolated_api.client
    admin = admin779
    project = client.post(
        "/api/domain-projects", headers=admin,
        json={"name": "只填目标项目", "package_name": "goal_only", "brief": {"goal": "只填目标"}},
    ).json()
    pid = project["id"]
    assert project["status"] == "brief_ready"
    token = _agent_token(client, admin, pid)
    mod = _load_tools()
    updates = {key: f"值-{key}" for key in BACKFILL_KEYS}
    result = mod.domain_project_brief_update(token=token, updates=updates)
    assert result["applied"] == BACKFILL_KEYS
    assert result["skipped"] == []
    planned = client.post(
        f"/api/domain-projects/{pid}/plan", headers=admin,
        json={"package_name": "goal_only"},
    )
    assert planned.status_code == 200, planned.text
    markdown = planned.json()["task_packet"]["markdown"]
    assert "值-scope" in markdown and "值-acceptance" in markdown
    assert planned.json()["brief"]["goal"] == "只填目标"


