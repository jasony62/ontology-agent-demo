"""#712 / #713 / #714：项目详情 MCP 端点、审核反馈回灌与待审包判断材料只读读取。"""

from __future__ import annotations

import dataclasses
import io
import json
import zipfile
from pathlib import Path

import pytest

from domain_center import store

ROOT = Path(__file__).resolve().parent.parent
MINIMAL = ROOT / "examples" / "_minimal"


def _zip_package(name: str = "ux_pkg", version: str = "0.1.0", *, extra: dict[str, str] | None = None) -> bytes:
    buffer = io.BytesIO()
    files = {
        path.relative_to(MINIMAL).as_posix(): path.read_text(encoding="utf-8")
        for path in MINIMAL.rglob("*")
        if path.is_file() and "__pycache__" not in path.parts
    }
    init = files["__init__.py"].replace('NAME = "minimal"', f'NAME = "{name}"')
    init = init.replace('VERSION = "0.1.0"', f'VERSION = "{version}"')
    files["__init__.py"] = init
    files.update(extra or {})
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        for rel, content in sorted(files.items()):
            zf.writestr(rel, content)
    return buffer.getvalue()


def _create(client, name: str = "UX 项目", headers: dict | None = None, **extra) -> dict:
    res = client.post("/api/domain-projects", json={"name": name, **extra}, headers=headers)
    assert res.status_code == 200, res.text
    return res.json()


def _upload(client, pid: str, data: bytes, key: str = "k1") -> dict:
    res = client.post(
        f"/api/domain-projects/{pid}/artifacts",
        files={"file": ("pkg.zip", data, "application/zip")},
        data={"idempotency_key": key},
    )
    assert res.status_code == 200, res.text
    return res.json()


def test_project_detail_mcp_endpoint_uses_runtime_port(isolated_api, monkeypatch):
    """#712：项目详情返回 mcp_endpoint，端口取 DOMAINS.settings.server_port。"""
    client = isolated_api.client
    manager = isolated_api.manager
    replacement = dataclasses.replace(manager.settings, servers={"mcp_port": 9123})
    monkeypatch.setattr(manager, "_settings", replacement)
    project = _create(client)
    detail = client.get(f"/api/domain-projects/{project['id']}").json()
    assert detail["mcp_endpoint"] == "http://127.0.0.1:9123/mcp/project"
    # 缺省运行态配置回落 9000
    monkeypatch.setattr(manager, "_settings", dataclasses.replace(manager.settings, servers={}))
    detail2 = client.get(f"/api/domain-projects/{project['id']}").json()
    assert detail2["mcp_endpoint"] == "http://127.0.0.1:9000/mcp/project"


def test_agent_token_cannot_issue_tokens(isolated_api, monkeypatch):
    """#712 G4：ADMIN 可签发；AGENT_TOKEN 无签发权限。"""
    monkeypatch.setenv("ONTOLOGY_ADMIN_TOKEN", "admin-712")
    admin = {"Authorization": "Bearer admin-712"}
    client = isolated_api.client
    project = _create(client, "权限项目", headers=admin)
    issued = client.post(
        "/api/admin/agent-tokens", headers=admin,
        json={"project_id": project["id"], "expires_in_seconds": 600},
    )
    assert issued.status_code == 200, issued.text
    agent = {"Authorization": f"Bearer {issued.json()['token']}"}
    denied = client.post(
        "/api/admin/agent-tokens", headers=agent,
        json={"project_id": project["id"], "expires_in_seconds": 600},
    )
    assert denied.status_code == 403


def test_review_feedback_persisted_and_backfilled_into_task_packet(isolated_api):
    """#713：退回/拒绝写项目级反馈；重新生成任务包带入上一轮反馈段与 JSON。"""
    client = isolated_api.client
    project = _create(client, "反馈项目", brief={"goal": "回灌反馈"})
    pid = project["id"]
    # 上传并让校验失败（构造缺 __init__.py 的包）
    bad = io.BytesIO()
    with zipfile.ZipFile(bad, "w") as zf:
        zf.writestr("readme.txt", "hello")
    bad_artifact = _upload(client, pid, bad.getvalue(), key="bad2")
    validation = client.post(f"/api/domain-projects/{pid}/validate", json={"artifact_seq": bad_artifact["artifact_seq"]}).json()
    assert validation["status"] == "fix" and validation["errors"] and validation["fixes"]
    review = client.post(
        f"/api/domain-projects/{pid}/reviews",
        json={"artifact_seq": bad_artifact["artifact_seq"], "decision": "return", "comment": "请补齐领域包入口与说明文件"},
    )
    assert review.status_code == 200, review.text
    detail = client.get(f"/api/domain-projects/{pid}").json()
    fb = detail["review_feedback"]
    assert fb["artifact_seq"] == bad_artifact["artifact_seq"]
    assert fb["decision"] == "return"
    assert fb["comment"] == "请补齐领域包入口与说明文件"
    assert fb["errors"] == validation["errors"]
    assert fb["fixes"] == validation["fixes"]
    assert fb["validation"]["status"] == "fix"
    assert fb["reviewed_at"] and fb["reviewed_by"]
    assert "review_feedback" in detail
    # 重新生成任务包：Markdown 与 JSON 都带入上一轮反馈，人工意见与机器结论分开
    planned = client.post(f"/api/domain-projects/{pid}/plan", json={"package_name": "feedback_pkg"})
    assert planned.status_code == 200, planned.text
    packet = planned.json()["task_packet"]
    markdown = packet["markdown"]
    assert f"## 上一轮反馈（来自 #{bad_artifact['artifact_seq']} 产物）" in markdown
    assert "人工审核 · 退回：请补齐领域包入口与说明文件" in markdown
    assert "契约校验 · 不通过：" in markdown
    assert "修复建议：" in markdown
    assert packet["feedback"]["comment"] == "请补齐领域包入口与说明文件"
    assert packet["feedback"]["artifact_seq"] == bad_artifact["artifact_seq"]
    assert packet["feedback"]["errors"] == validation["errors"]
    # agent MCP 上下文天然带新任务包，无需新工具/参数
    issued = client.post(
        "/api/admin/agent-tokens",
        json={"project_id": pid, "expires_in_seconds": 600},
    )
    assert issued.status_code == 200, issued.text
    import importlib.util

    spec = importlib.util.spec_from_file_location("_mcp_ctx_713", ROOT / "mcp" / "domain_project_tools.py")
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    ctx = mod.domain_project_context(token=issued.json()["token"])
    assert "上一轮反馈" in ctx["task_packet"]["markdown"]
    assert ctx["task_packet"]["feedback"]["comment"] == "请补齐领域包入口与说明文件"
    # 原首个 artifact 仍在留档（每次提交新编号）
    assert {item["artifact_seq"] for item in planned.json()["artifacts"]} >= {bad_artifact["artifact_seq"]}


def test_approve_does_not_write_return_feedback(isolated_api):
    """#713：approve 不写退回反馈，任务包不带上一轮反馈段。"""
    client = isolated_api.client
    project = _create(client, "通过项目", brief={"goal": "通过"})
    pid = project["id"]
    # 先生成任务包（计划态允许），再走验收通过；approve 不得写入退回反馈。
    planned = client.post(f"/api/domain-projects/{pid}/plan", json={"package_name": "approve_pkg"})
    assert planned.status_code == 200, planned.text
    assert "上一轮反馈" not in planned.json()["task_packet"]["markdown"]
    assert "feedback" not in planned.json()["task_packet"]
    art = _upload(client, pid, _zip_package("approve_pkg"), key="ok")
    v = client.post(f"/api/domain-projects/{pid}/validate", json={"artifact_seq": art["artifact_seq"]}).json()
    assert v["status"] == "installable"
    res = client.post(
        f"/api/domain-projects/{pid}/reviews",
        json={"artifact_seq": art["artifact_seq"], "decision": "approve", "comment": "通过记录"},
    )
    assert res.status_code == 200, res.text
    detail = client.get(f"/api/domain-projects/{pid}").json()
    assert detail["review_feedback"] is None
    assert detail["status"] == "approved"
    # #747：已批准项目不能再重生成任务包（409），原任务包不写反馈段
    blocked = client.post(f"/api/domain-projects/{pid}/plan", json={"package_name": "approve_pkg"})
    assert blocked.status_code == 409, blocked.text
    assert "上一轮反馈" not in detail["task_packet"]["markdown"]
    assert "feedback" not in detail["task_packet"]


def test_reject_feedback_and_artifact_files_readonly_whitelist(isolated_api):
    """#713：拒绝也落反馈；待审包白名单判断材料只读读取、不返回非白名单文件。"""
    client = isolated_api.client
    project = _create(client, "材料项目", brief={"goal": "读判断材料"})
    pid = project["id"]
    extra = {
        "DOMAIN_SPEC.md": "# 领域规格书\n类清单 / 关系清单 / 拟验证规则 / 不建范围",
        "cq_tests.json": json.dumps({"cases": [{"id": "Q01", "rule": "R1", "case_kind": "positive", "expect": {"type": "set_exact", "values": []}}]}, ensure_ascii=False),
        "checks.json": json.dumps({"checks": [{"id": "C-05", "mode": "decision", "rule": "R2"}]}, ensure_ascii=False),
        "STRUCTURE.md": "# 结构对照表\n与示例领域同型；偏差：无",
        "secret.txt": "不应被读取",
    }
    art = _upload(client, pid, _zip_package("materials_pkg", extra=extra), key="m1")
    # 非白名单文件即使存在也不返回
    files_res = client.get(f"/api/domain-projects/{pid}/artifact-files")
    assert files_res.status_code == 200, files_res.text
    body = files_res.json()
    assert body["artifact_seq"] == art["artifact_seq"] and body["project_id"] == pid
    names = {item["name"] for item in body["files"]}
    assert {"DOMAIN_SPEC.md", "cq_tests.json", "checks.json", "STRUCTURE.md"} <= names
    assert "secret.txt" not in names and "guide.json" not in names
    kinds = {item["kind"] for item in body["files"]}
    assert {"spec", "cases", "checks", "structure"} <= kinds
    by_name = {item["name"]: item for item in body["files"]}
    assert "领域规格书" in by_name["DOMAIN_SPEC.md"]["content"]
    assert "C-05" in by_name["checks.json"]["content"]
    assert set(body["by_kind"]) == {"spec", "cases", "checks", "structure"}
    # kind / name 过滤
    only_checks = client.get(f"/api/domain-projects/{pid}/artifact-files", params={"kind": "checks"}).json()
    assert [item["name"] for item in only_checks["files"]] == ["checks.json"]
    one = client.get(f"/api/domain-projects/{pid}/artifact-files", params={"name": "STRUCTURE.md"}).json()
    assert [item["name"] for item in one["files"]] == ["STRUCTURE.md"]
    # 白名单外 / 越界路径拒绝
    assert client.get(f"/api/domain-projects/{pid}/artifact-files", params={"name": "secret.txt"}).status_code == 400
    assert client.get(f"/api/domain-projects/{pid}/artifact-files", params={"name": "../secret.txt"}).status_code == 400
    assert client.get(f"/api/domain-projects/{pid}/artifact-files", params={"kind": "evil"}).status_code == 400
    # 只读：不改项目状态 / 产物清单 / 运行态
    after = client.get(f"/api/domain-projects/{pid}").json()
    assert after["status"] == "submitted" and after["current_artifact_seq"] == art["artifact_seq"]
    # 拒绝也写反馈
    rejected = client.post(
        f"/api/domain-projects/{pid}/reviews",
        json={"artifact_seq": art["artifact_seq"], "decision": "reject", "comment": "方向不对"},
    )
    assert rejected.status_code == 200, rejected.text
    fb = client.get(f"/api/domain-projects/{pid}").json()["review_feedback"]
    assert fb["decision"] == "reject" and fb["comment"] == "方向不对" and fb["artifact_seq"] == art["artifact_seq"]
    # 未校验时（ok/errors/fixes 为空）也不报错
    assert fb["validation"]["status"] is None and fb["errors"] == [] and fb["fixes"] == []


def test_artifact_files_without_artifact_returns_404(isolated_api):
    client = isolated_api.client
    project = _create(client, "无产物项目")
    res = client.get(f"/api/domain-projects/{project['id']}/artifact-files")
    assert res.status_code == 404
