"""#702/#703/#704：/mcp/project 端点、七只读工具与 authoring 契约合并工具。

REST 读面为对拍基准（同项目、同 artifact_seq）；MCP 返回统一带 `ok` 并脱敏，
所有错误走结构化 `{ok: false, error: {code, message}}`，不裸抛、不泄露宿主路径。
"""

from __future__ import annotations

import asyncio
import importlib.util
import io
import json
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parent.parent
MINIMAL = ROOT / "examples" / "_minimal"

_SERVER_PATH = ROOT / "mcp" / "mcp_server.py"
_spec = importlib.util.spec_from_file_location("_mcp_server_project_tools_test", _SERVER_PATH)
mcp_server = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mcp_server)
tools_mod = mcp_server.domain_project_tools_mod

PROJECT_TOOL_NAMES = [
    "domain_authoring_contract",
    "domain_project_artifact_submit",
    "domain_project_brief_update",
    "domain_project_context",
    "domain_project_material_read",
    "domain_project_materials",
    "domain_project_release_download",
    "domain_project_releases",
    "domain_project_reviews",
    "domain_project_status",
    "domain_project_team",
    "domain_project_timeline",
    "domain_project_validate",
    "domain_project_validation",
]


def _zip_package(name: str = "mcp_read_pkg", version: str = "0.1.0") -> bytes:
    buffer = io.BytesIO()
    files = {
        path.relative_to(MINIMAL).as_posix(): path.read_text(encoding="utf-8")
        for path in MINIMAL.rglob("*")
        if path.is_file() and "__pycache__" not in path.parts
    }
    init = files["__init__.py"].replace('NAME = "minimal"', f'NAME = "{name}"')
    init = init.replace('VERSION = "0.1.0"', f'VERSION = "{version}"')
    files["__init__.py"] = init
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        for rel, content in sorted(files.items()):
            zf.writestr(rel, content)
    return buffer.getvalue()


def _call(server, name: str, arguments: dict) -> dict:
    result = asyncio.run(server.call_tool(name, arguments))
    if getattr(result, "structured_content", None) is not None:
        return result.structured_content
    return json.loads(result.content[0].text)


def _assert_no_host_path(payload: dict) -> None:
    dumped = json.dumps(payload, ensure_ascii=False)
    assert "/Users/" not in dumped and "/private/" not in dumped


@pytest.fixture
def project_env(isolated_api, monkeypatch):
    """准备一个含资料 / 产物 / 校验 / 审核 / release 的项目，并签发 AGENT_TOKEN。"""
    monkeypatch.setenv("ONTOLOGY_ADMIN_TOKEN", "admin-mcp-project")
    admin = {"Authorization": "Bearer admin-mcp-project"}
    client = isolated_api.client

    project = client.post(
        "/api/domain-projects",
        headers=admin,
        json={"name": "MCP 读工具项目", "brief": {"goal": "只读工具对拍"}},
    ).json()
    pid = project["id"]
    planned = client.post(
        f"/api/domain-projects/{pid}/plan", headers=admin,
        json={"package_name": "mcp_read_pkg"},
    )
    assert planned.status_code == 200, planned.text

    uploaded = client.post(
        f"/api/domain-projects/{pid}/materials", headers=admin,
        files={"file": ("制度.txt", "审批阈值 500 元。".encode("utf-8"), "text/plain")},
        data={"tags": "制度"},
    )
    assert uploaded.status_code == 200, uploaded.text
    material_id = uploaded.json()["material"]["material_id"]

    artifact = client.post(
        f"/api/domain-projects/{pid}/artifacts", headers=admin,
        files={"file": ("pkg.zip", _zip_package(), "application/zip")},
        data={"idempotency_key": "mcp-read-key-1"},
    )
    assert artifact.status_code == 200, artifact.text
    seq = artifact.json()["artifact_seq"]
    validation = client.post(
        f"/api/domain-projects/{pid}/validate", headers=admin,
        json={"artifact_seq": seq},
    )
    assert validation.status_code == 200, validation.text
    assert validation.json()["status"] == "installable"

    review = client.post(
        f"/api/domain-projects/{pid}/reviews", headers=admin,
        json={"artifact_seq": seq, "decision": "approve", "comment": "同意发布"},
    )
    assert review.status_code == 200, review.text
    release = client.post(
        f"/api/domain-projects/{pid}/releases", headers=admin,
        json={"version": "1.0.0", "artifact_seq": seq},
    )
    assert release.status_code == 200, release.text

    issued = client.post(
        "/api/admin/agent-tokens", headers=admin,
        json={"project_id": pid, "expires_in_seconds": 600},
    )
    assert issued.status_code == 200, issued.text
    token = issued.json()["token"]
    monkeypatch.delenv("ONTOLOGY_AGENT_TOKEN", raising=False)
    monkeypatch.delenv("AGENT_TOKEN", raising=False)
    return SimpleNamespace(
        client=client, admin=admin, agent={"Authorization": f"Bearer {token}"},
        token=token, token_id=issued.json()["token_id"], pid=pid,
        material_id=material_id, seq=seq,
    )


def test_project_read_tools_match_rest(project_env):
    """#703：七个只读工具与对应 REST 返回一致（同项目、同 artifact_seq）。"""
    env = project_env
    client, agent, token, pid = env.client, env.agent, env.token, env.pid

    materials = tools_mod.domain_project_materials(token=token)
    assert materials.pop("ok") is True
    rest_materials = client.get(f"/api/domain-projects/{pid}/materials", headers=agent).json()
    assert materials == rest_materials
    assert materials["project_id"] == pid and materials["count"] == 1

    material_read = tools_mod.domain_project_material_read(env.material_id, token=token)
    assert material_read.pop("ok") is True
    rest_read = client.get(
        f"/api/domain-projects/{pid}/materials/{env.material_id}/content", headers=agent,
    ).json()
    assert material_read == rest_read
    assert "审批阈值 500 元" in material_read["content"]

    validation = tools_mod.domain_project_validation(artifact_seq=env.seq, token=token)
    assert validation.pop("ok") is True
    rest_validation = client.get(
        f"/api/domain-projects/{pid}/validation", headers=agent,
        params={"artifact_seq": env.seq},
    ).json()
    assert validation == rest_validation
    assert validation["validation"]["status"] == "installable"
    # 缺省 artifact_seq 取当前产物，与 REST 缺省口径一致
    assert tools_mod.domain_project_validation(token=token)["validation"] == rest_validation["validation"]

    reviews = tools_mod.domain_project_reviews(token=token)
    assert reviews.pop("ok") is True
    assert reviews == client.get(f"/api/domain-projects/{pid}/reviews", headers=agent).json()
    assert reviews["reviews"][0]["decision"] == "approve"

    timeline = tools_mod.domain_project_timeline(token=token)
    assert timeline.pop("ok") is True
    assert timeline == client.get(f"/api/domain-projects/{pid}/timeline", headers=agent).json()

    releases = tools_mod.domain_project_releases(token=token)
    assert releases.pop("ok") is True
    assert releases == client.get(f"/api/domain-projects/{pid}/releases", headers=agent).json()
    assert releases["releases"][0]["version"] == "1.0.0"

    team = tools_mod.domain_project_team(token=token)
    assert team.pop("ok") is True
    rest_team = client.get(f"/api/domain-projects/{pid}/team", headers=agent).json()
    # generated_at 是每次现取的秒级时间戳，对拍时剔除
    team.pop("generated_at", None)
    rest_team.pop("generated_at", None)
    assert team == rest_team
    assert team["can_edit"] is False and team["can_manage_p1"] is False

    for payload in (materials, material_read, validation, reviews, timeline, releases, team):
        _assert_no_host_path(payload)


def test_authoring_contract_merges_three_rest_surfaces(project_env):
    """#704：domain_authoring_contract 与三 REST 读面一致，只读不写。"""
    env = project_env
    client, agent = env.client, env.agent
    merged = tools_mod.domain_authoring_contract(token=env.token)
    assert merged.pop("ok") is True
    assert merged["contract"] == client.get("/api/authoring/contract", headers=agent).json()
    assert merged["templates"] == client.get("/api/authoring/templates", headers=agent).json()
    assert merged["compat"] == client.get("/api/authoring/compat", headers=agent).json()
    _assert_no_host_path(merged)


def test_project_server_call_tool_runs_read_and_authoring(project_env):
    """#702：/mcp/project 端点的工具清单与 call_tool 真调用可用。"""
    server = mcp_server.build_project_server()
    assert sorted(tool.name for tool in asyncio.run(server.list_tools())) == PROJECT_TOOL_NAMES
    materials = _call(server, "domain_project_materials", {"token": project_env.token})
    assert materials["ok"] is True and materials["project_id"] == project_env.pid
    contract = _call(server, "domain_authoring_contract", {"token": project_env.token})
    assert contract["ok"] is True and contract["contract"]["plugin_api"] == "2"
    read = _call(
        server, "domain_project_material_read",
        {"material_id": project_env.material_id, "token": project_env.token},
    )
    assert read["ok"] is True and "审批阈值 500 元" in read["content"]


def test_project_tools_missing_or_bad_token_return_structured_errors(project_env, monkeypatch):
    """#702/#703/#704：无 token / 错 token 均返回结构化错误，不裸抛、不泄露路径。"""
    monkeypatch.delenv("ONTOLOGY_AGENT_TOKEN", raising=False)
    monkeypatch.delenv("AGENT_TOKEN", raising=False)
    server = mcp_server.build_project_server()
    base_args = {
        "domain_project_context": {},
        "domain_project_artifact_submit": {"package_base64": "", "idempotency_key": "k"},
        "domain_project_brief_update": {"updates_json": "{}"},
        "domain_project_validate": {},
        "domain_project_status": {},
        "domain_project_materials": {},
        "domain_project_material_read": {"material_id": "mat_0001"},
        "domain_project_validation": {},
        "domain_project_reviews": {},
        "domain_project_timeline": {},
        "domain_project_releases": {},
        "domain_project_release_download": {"version": "1.0.0"},
        "domain_project_team": {},
        "domain_authoring_contract": {},
    }
    assert sorted(base_args) == PROJECT_TOOL_NAMES
    for name, args in base_args.items():
        missing = _call(server, name, args)
        assert missing["ok"] is False, name
        assert missing["error"]["message"], name
        assert missing["error"]["code"], name
        _assert_no_host_path(missing)

        bad = _call(server, name, {**args, "token": "oa_agent_not_a_real_token"})
        assert bad["ok"] is False, name
        assert bad["error"]["message"], name
        _assert_no_host_path(bad)

    # 吊销后的 token 同样结构化失败
    revoked = project_env.client.delete(
        f"/api/admin/agent-tokens/{project_env.token_id}", headers=project_env.admin,
    )
    assert revoked.status_code == 200
    after = _call(server, "domain_project_materials", {"token": project_env.token})
    assert after["ok"] is False and after["error"]["code"] == "TOKEN_REVOKED"
    _assert_no_host_path(after)


def test_project_material_read_unknown_material_is_structured(project_env):
    """#703：资料不存在时材料业务错误被转成结构化错误，而非裸抛。"""
    server = mcp_server.build_project_server()
    result = _call(
        server, "domain_project_material_read",
        {"material_id": "mat_9999", "token": project_env.token},
    )
    assert result["ok"] is False
    assert result["error"]["message"]
    _assert_no_host_path(result)


def test_agent_writes_still_forbidden_and_audited(project_env):
    """#702 决策点 1：越权写仍 403，且 auth.denied 审计照常落盘。"""
    env = project_env
    client, agent, admin, pid = env.client, env.agent, env.admin, env.pid
    denied_requests = [
        ("post", "/api/domain-projects", {"json": {"name": "越权项目"}}),
        ("post", f"/api/domain-projects/{pid}/reviews", {"json": {"artifact_seq": env.seq, "decision": "reject"}}),
        ("post", f"/api/domain-projects/{pid}/releases", {"json": {"version": "9.9.9", "artifact_seq": env.seq}}),
        ("post", f"/api/domain-projects/{pid}/plan", {"json": {"package_name": "hack"}}),
        ("delete", f"/api/domain-projects/{pid}", {}),
        ("patch", f"/api/domain-projects/{pid}/team", {"json": {}}),
    ]
    for method, path, kwargs in denied_requests:
        res = getattr(client, method)(path, headers=agent, **kwargs)
        assert res.status_code == 403, (method, path, res.status_code, res.text)
    audit = client.get("/api/domain-projects/audit", headers=admin).json()
    denied = [entry for entry in audit["entries"] if entry.get("action") == "auth.denied"]
    assert any(entry.get("path") == "/api/domain-projects" for entry in denied)
    assert any(f"/api/domain-projects/{pid}/reviews" in str(entry.get("path") or "") for entry in denied)
    assert all(entry.get("result") == "denied" for entry in denied)


def test_project_brief_update_tool_filters_locks(project_env):
    """#708：domain_project_brief_update MCP 工具按锁过滤并返回 applied / skipped。"""
    env = project_env
    locked = env.client.patch(
        f"/api/domain-projects/{env.pid}", headers=env.admin,
        json={"brief_locks": ["cqs"]},
    )
    assert locked.status_code == 200, locked.text
    server = mcp_server.build_project_server()
    # 直接字段参数
    result = _call(server, "domain_project_brief_update", {
        "token": env.token,
        "scope": ["范围一"],
        "cqs": ["不应写入"],
    })
    assert result["ok"] is True
    assert result["applied"] == ["scope"]
    assert result["skipped"] == ["cqs"]
    assert result["brief"]["scope"] == ["范围一"]
    assert result["brief"]["cqs"] == []
    _assert_no_host_path(result)
    # updates_json 参数
    result2 = _call(server, "domain_project_brief_update", {
        "token": env.token,
        "updates_json": json.dumps({"terms": ["术语"], "cqs": ["仍不写"]}, ensure_ascii=False),
    })
    assert result2["ok"] is True
    assert result2["applied"] == ["terms"]
    assert result2["skipped"] == ["cqs"]
    assert result2["brief"]["terms"] == ["术语"]
