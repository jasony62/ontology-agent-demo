"""#727 / #728：训练固化产物 content_origin、get_release、submit_training_export、下载双通道。"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import importlib.util
import io
import json
import shutil
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from domain_center import store

ROOT = Path(__file__).resolve().parent.parent
MINIMAL = ROOT / "examples" / "_minimal"


def _zip_package(name: str = "train_pkg", version: str = "0.1.0", *, omit: tuple[str, ...] = ()) -> bytes:
    buffer = io.BytesIO()
    files = {
        path.relative_to(MINIMAL).as_posix(): path.read_text(encoding="utf-8")
        for path in MINIMAL.rglob("*")
        if path.is_file() and "__pycache__" not in path.parts
    }
    init = files["__init__.py"].replace('NAME = "minimal"', f'NAME = "{name}"')
    init = init.replace('VERSION = "0.1.0"', f'VERSION = "{version}"')
    files["__init__.py"] = init
    for rel in omit:
        files.pop(rel, None)
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        for rel, content in sorted(files.items()):
            zf.writestr(rel, content)
    return buffer.getvalue()


def _project(client, name: str = "训练固化项目", package_name: str | None = None) -> dict:
    payload = {"name": name, "brief": {"goal": "验证训练固化导出"}}
    if package_name:
        payload["package_name"] = package_name
    res = client.post("/api/domain-projects", json=payload)
    assert res.status_code == 200, res.text
    return res.json()


def _source_dir(tmp_path: Path, package_name: str, *, omit: tuple[str, ...] = ()) -> Path:
    root = tmp_path / "allowed"
    root.mkdir(exist_ok=True)
    src = root / package_name
    shutil.copytree(MINIMAL, src, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    init_path = src / "__init__.py"
    init = init_path.read_text(encoding="utf-8").replace('NAME = "minimal"', f'NAME = "{package_name}"')
    init_path.write_text(init, encoding="utf-8")
    for rel in omit:
        (src / rel).unlink(missing_ok=True)
    return src


def _artifact_manifest(project_id: str, seq: int) -> dict:
    directory, _ = store._load_project(project_id)
    return json.loads((directory / "artifacts" / str(seq) / "manifest.json").read_text(encoding="utf-8"))


def _mcp_tools_module():
    spec = importlib.util.spec_from_file_location("_mcp_tools_727_728", ROOT / "mcp" / "domain_project_tools.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_content_origin_default_validation_and_release_passthrough(isolated_api):
    client = isolated_api.client
    project = _project(client, "来源维度项目", "origin_pkg")
    pid = project["id"]

    # 非法 content_origin 直接拒绝（store 层）
    with pytest.raises(store.StoreError) as exc:
        store.submit_artifact(
            pid, filename="bad.zip", data=_zip_package("origin_pkg"), idempotency_key="bad-origin",
            actor="admin", content_origin="manual_fake",
        )
    assert exc.value.status_code == 400 and exc.value.code == "INVALID_CONTENT_ORIGIN"

    # 旧调用不传得到 agent_dev + 中文标签
    upload = client.post(
        f"/api/domain-projects/{pid}/artifacts",
        files={"file": ("pkg.zip", _zip_package("origin_pkg"), "application/zip")},
        data={"idempotency_key": "origin-default"},
    )
    assert upload.status_code == 200, upload.text
    artifact = upload.json()
    assert artifact["content_origin"] == "agent_dev"
    assert artifact["content_origin_label"] == "外部智能体开发"
    seq = artifact["artifact_seq"]
    assert client.post(f"/api/domain-projects/{pid}/validate", json={"artifact_seq": seq}).status_code == 200
    assert client.post(
        f"/api/domain-projects/{pid}/reviews",
        json={"artifact_seq": seq, "decision": "approve", "comment": "ok"},
    ).status_code == 200
    created = client.post(f"/api/domain-projects/{pid}/releases", json={"version": "1.0.0", "artifact_seq": seq})
    assert created.status_code == 200, created.text
    assert created.json()["content_origin"] == "agent_dev"
    assert created.json()["content_origin_label"] == "外部智能体开发"

    releases = client.get(f"/api/domain-projects/{pid}/releases").json()["releases"]
    one = store.get_release(pid, "1.0.0")
    assert one == releases[0]
    assert one["content_origin"] == "agent_dev"
    assert one["package_zip_exists"] is True
    with pytest.raises(store.StoreError) as missing:
        store.get_release(pid, "9.9.9")
    assert missing.value.status_code == 404 and missing.value.code == "RELEASE_NOT_FOUND"

    # 训练固化来源经 create_release 透传
    art2 = store.submit_artifact(
        pid, filename="training.zip", data=_zip_package("origin_pkg"), idempotency_key="training-art",
        actor="admin", source="admin_export", content_origin="training_export",
    )
    assert art2["content_origin"] == "training_export"
    assert art2["content_origin_label"] == "训练成果固化"
    seq2 = art2["artifact_seq"]
    assert client.post(f"/api/domain-projects/{pid}/validate", json={"artifact_seq": seq2}).status_code == 200
    assert client.post(
        f"/api/domain-projects/{pid}/reviews",
        json={"artifact_seq": seq2, "decision": "approve", "comment": "ok"},
    ).status_code == 200
    rel2 = client.post(f"/api/domain-projects/{pid}/releases", json={"version": "1.1.0", "artifact_seq": seq2})
    assert rel2.status_code == 200, rel2.text
    assert rel2.json()["content_origin"] == "training_export"
    assert rel2.json()["content_origin_label"] == "训练成果固化"
    listed = {item["version"]: item for item in client.get(f"/api/domain-projects/{pid}/releases").json()["releases"]}
    assert listed["1.1.0"]["content_origin"] == "training_export"
    assert store.get_release(pid, "1.1.0") == listed["1.1.0"]
    audit = client.get("/api/domain-projects/audit").json()["entries"]
    rel_events = [e for e in audit if e.get("action") == "release.created" and e.get("version") == "1.1.0"]
    assert rel_events and rel_events[0].get("content_origin") == "training_export"
    # 安装记录透传 content_origin
    inst = client.post(f"/api/domain-projects/{pid}/releases/1.1.0/install")
    assert inst.status_code == 200, inst.text
    assert inst.json()["content_origin"] == "training_export"


def test_training_export_linked_source_pending_material_warning_and_review_gate(isolated_api, tmp_path, monkeypatch):
    client = isolated_api.client
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    src = _source_dir(tmp_path, "train_pkg")
    monkeypatch.setenv("ONTOLOGY_ALLOWED_SOURCE_ROOTS", str(allowed))
    project = _project(client, "linked 训练项目", "train_pkg")
    pid = project["id"]
    set_src = client.post(f"/api/domain-projects/{pid}/source", json={"kind": "linked", "path": str(src)})
    assert set_src.status_code == 200, set_src.text
    # 上传项目资料但源码包没有 materials/ → warnings 提示不一致，不阻断
    mat = client.post(
        f"/api/domain-projects/{pid}/materials",
        files={"file": ("制度.txt", "阈值 500 元".encode("utf-8"), "text/plain")},
    )
    assert mat.status_code == 200, mat.text
    before_seq = client.get(f"/api/domain-projects/{pid}").json()["artifact_seq"]

    exported = client.post(f"/api/domain-projects/{pid}/artifacts/training-export")
    assert exported.status_code == 200, exported.text
    body = exported.json()
    assert body["source"] == "admin_export"
    assert body["content_origin"] == "training_export"
    assert body["content_origin_label"] == "训练成果固化"
    assert body["fallback_runtime"] is False
    assert body["warnings"] and "materials_id" in body["warnings"][0]
    assert body["artifact_seq"] == before_seq + 1
    # 产物已进 artifacts 目录并带上注入的项目资料
    directory, _ = store._load_project(pid)
    zip_path = directory / "artifacts" / str(body["artifact_seq"]) / "package.zip"
    assert zip_path.is_file()
    with zipfile.ZipFile(zip_path) as zf:
        names = zf.namelist()
        assert "materials_manifest.json" in names
        assert any(name.startswith("materials/") for name in names)

    # 绕过审核直接创建 release 仍 400
    bypass = client.post(f"/api/domain-projects/{pid}/releases", json={"version": "1.0.0", "artifact_seq": body["artifact_seq"]})
    assert bypass.status_code == 400 and bypass.json()["detail"]["code"] == "RELEASE_REQUIRES_APPROVAL"
    # 校验 + 审核通过后可发布，且来源仍是 training_export
    assert client.post(f"/api/domain-projects/{pid}/validate", json={"artifact_seq": body["artifact_seq"]}).status_code == 200
    assert client.post(
        f"/api/domain-projects/{pid}/reviews",
        json={"artifact_seq": body["artifact_seq"], "decision": "approve", "comment": "ok"},
    ).status_code == 200
    rel = client.post(f"/api/domain-projects/{pid}/releases", json={"version": "1.0.0", "artifact_seq": body["artifact_seq"]})
    assert rel.status_code == 200 and rel.json()["content_origin"] == "training_export"

    # 审计成功记录含 fallback_runtime / warnings
    audit = client.get("/api/domain-projects/audit").json()["entries"]
    exported_events = [e for e in audit if e.get("action") == "artifact.training_export" and e.get("result") == "ok"]
    assert exported_events
    assert exported_events[0]["fallback_runtime"] is False
    assert exported_events[0]["warnings"]

    # pending 候选 → 409 PENDING_CANDIDATES，消息列 id，失败也记审计
    monkeypatch.setenv("ONTOLOGY_CANDIDATES_DIR", str(tmp_path / "candidates"))
    from domains import fixation
    cand = fixation.create(
        "rule_patch", source_domain="train_pkg", target_file=src / "rules" / "x.ttl",
        base_content_id=None, summary="pending", payload={"content": "x"},
        source_dir=src,
    )
    blocked = client.post(f"/api/domain-projects/{pid}/artifacts/training-export")
    assert blocked.status_code == 409
    detail = blocked.json()["detail"]
    assert detail["code"] == "PENDING_CANDIDATES" and cand["id"] in detail["message"]
    audit = client.get("/api/domain-projects/audit").json()["entries"]
    failed_events = [e for e in audit if e.get("action") == "artifact.training_export" and e.get("result") == "failed"]
    assert any(cand["id"] in str(e.get("error") or "") and "fallback_runtime" in e and "warnings" in e for e in failed_events)
    # 处理候选（拒绝，不触发安装）后解除阻断
    fixation.reject(cand["id"], actor="admin")
    after = client.post(f"/api/domain-projects/{pid}/artifacts/training-export")
    assert after.status_code == 200, after.text


def test_training_export_fallback_runtime_bad_contract_and_admin_only(isolated_api, tmp_path, monkeypatch):
    client = isolated_api.client
    # 回退运行副本：把最小包放进 isolated_api.root 并以同名创建项目
    pkg_name = "fallback_pkg"
    runtime_dir = isolated_api.root / pkg_name
    shutil.copytree(MINIMAL, runtime_dir, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    init_path = runtime_dir / "__init__.py"
    init_path.write_text(
        init_path.read_text(encoding="utf-8").replace('NAME = "minimal"', f'NAME = "{pkg_name}"'),
        encoding="utf-8",
    )
    project = _project(client, "回退运行副本项目", pkg_name)
    pid = project["id"]
    monkeypatch.setenv("ONTOLOGY_CANDIDATES_DIR", str(tmp_path / "empty-candidates"))
    exported = client.post(f"/api/domain-projects/{pid}/artifacts/training-export")
    assert exported.status_code == 200, exported.text
    assert exported.json()["fallback_runtime"] is True
    assert exported.json()["warnings"] == []
    # 不存在运行副本 → 400 SOURCE_UNAVAILABLE，不写 artifacts
    missing_project = _project(client, "无源码项目", "no_such_runtime_pkg")
    missing = client.post(f"/api/domain-projects/{missing_project['id']}/artifacts/training-export")
    assert missing.status_code == 400
    assert missing.json()["detail"]["code"] == "SOURCE_UNAVAILABLE"
    assert client.get(f"/api/domain-projects/{missing_project['id']}").json()["artifacts"] == []

    # 契约不完整（缺 guide.json）→ 400 VALIDATION_FAILED，且不进入 artifacts 目录
    allowed = tmp_path / "allowed"
    monkeypatch.setenv("ONTOLOGY_ALLOWED_SOURCE_ROOTS", str(allowed))
    moved = _source_dir(tmp_path, "bad_pkg", omit=("guide.json",))
    bad_project = _project(client, "契约不完整项目", "bad_pkg")
    set_src = client.post(f"/api/domain-projects/{bad_project['id']}/source", json={"kind": "linked", "path": str(moved)})
    assert set_src.status_code == 200, set_src.text
    before = client.get(f"/api/domain-projects/{bad_project['id']}").json()["artifact_seq"]
    bad_export = client.post(f"/api/domain-projects/{bad_project['id']}/artifacts/training-export")
    assert bad_export.status_code == 400, bad_export.text
    assert bad_export.json()["detail"]["code"] == "VALIDATION_FAILED"
    after = client.get(f"/api/domain-projects/{bad_project['id']}").json()
    assert after["artifact_seq"] == before
    assert len(after["artifacts"]) == len(store.list_artifacts(bad_project["id"]))

    # 仅 ADMIN：AGENT_TOKEN 403
    monkeypatch.setenv("ONTOLOGY_ADMIN_TOKEN", "admin-train")
    admin = {"Authorization": "Bearer admin-train"}
    issued = client.post(
        "/api/admin/agent-tokens", headers=admin,
        json={"project_id": pid, "expires_in_seconds": 600},
    )
    assert issued.status_code == 200, issued.text
    agent = {"Authorization": f"Bearer {issued.json()['token']}"}
    denied = client.post(f"/api/domain-projects/{pid}/artifacts/training-export", headers=agent)
    assert denied.status_code == 403


def _release_with_package(
    client, pid: str, version: str = "1.0.0", *, name: str = "dl_pkg", headers: dict | None = None,
) -> dict:
    headers = headers or {}
    art = client.post(
        f"/api/domain-projects/{pid}/artifacts", headers=headers,
        files={"file": ("pkg.zip", _zip_package(name), "application/zip")},
        data={"idempotency_key": f"k-{version}"},
    )
    assert art.status_code == 200, art.text
    seq = art.json()["artifact_seq"]
    assert client.post(f"/api/domain-projects/{pid}/validate", headers=headers, json={"artifact_seq": seq}).status_code == 200
    assert client.post(
        f"/api/domain-projects/{pid}/reviews", headers=headers,
        json={"artifact_seq": seq, "decision": "approve", "comment": "ok"},
    ).status_code == 200
    rel = client.post(f"/api/domain-projects/{pid}/releases", headers=headers, json={"version": version, "artifact_seq": seq})
    assert rel.status_code == 200, rel.text
    return rel.json()


def test_release_package_rest_download_and_audit(isolated_api, monkeypatch):
    client = isolated_api.client
    monkeypatch.setenv("ONTOLOGY_ADMIN_TOKEN", "admin-dl")
    admin = {"Authorization": "Bearer admin-dl"}
    project = client.post(
        "/api/domain-projects", headers=admin,
        json={"name": "下载项目", "package_name": "dl_pkg", "brief": {"goal": "下载"}},
    ).json()
    pid = project["id"]
    other = client.post(
        "/api/domain-projects", headers=admin,
        json={"name": "另一个项目", "package_name": "other_pkg"},
    ).json()
    release = _release_with_package(client, pid, "1.0.0", name="dl_pkg", headers=admin)
    seq = release["artifact_seq"]
    directory, _ = store._load_project(pid)
    disk_bytes = (directory / "artifacts" / str(seq) / "package.zip").read_bytes()
    issued = client.post(
        "/api/admin/agent-tokens", headers=admin,
        json={"project_id": pid, "expires_in_seconds": 600, "agent_id": "team_x-agent-1", "role_group": "knowledge"},
    ).json()
    agent = {"Authorization": f"Bearer {issued['token']}"}

    # AGENT_TOKEN（绑定本项目）可下；字节与落盘一致
    res = client.get(f"/api/domain-projects/{pid}/releases/1.0.0/package", headers=agent)
    assert res.status_code == 200, res.text
    assert res.headers["content-type"].startswith("application/zip")
    assert res.content == disk_bytes
    assert hashlib.sha256(res.content).hexdigest() == hashlib.sha256(disk_bytes).hexdigest()
    audit = client.get("/api/domain-projects/audit", headers=admin).json()["entries"]
    dl = [e for e in audit if e.get("action") == "release.downloaded"]
    assert dl and dl[0]["version"] == "1.0.0" and dl[0]["agent_id"] == "team_x-agent-1"
    assert dl[0]["project_id"] == pid and dl[0]["content_id"] == release["content_id"]

    # 跨项目 403
    other_issued = client.post(
        "/api/admin/agent-tokens", headers=admin,
        json={"project_id": other["id"], "expires_in_seconds": 600},
    ).json()
    cross = client.get(
        f"/api/domain-projects/{pid}/releases/1.0.0/package",
        headers={"Authorization": f"Bearer {other_issued['token']}"},
    )
    assert cross.status_code == 403

    # 版本不存在 404
    assert client.get(f"/api/domain-projects/{pid}/releases/9.9.9/package", headers=admin).status_code == 404

    # deprecated 放行
    assert client.post(
        f"/api/domain-projects/{pid}/releases/1.0.0/deprecate", headers=admin, json={"reason": "旧"},
    ).status_code == 200
    assert client.get(f"/api/domain-projects/{pid}/releases/1.0.0/package", headers=agent).status_code == 200

    # revoked 410
    assert client.post(
        f"/api/domain-projects/{pid}/releases/1.0.0/revoke", headers=admin, json={"reason": "撤回"},
    ).status_code == 200
    revoked = client.get(f"/api/domain-projects/{pid}/releases/1.0.0/package", headers=agent)
    assert revoked.status_code == 410
    assert revoked.json()["detail"]["code"] == "RELEASE_REVOKED"


def test_mcp_release_download_matches_rest_meta_only_revoked_guard_and_errors(isolated_api, monkeypatch):
    client = isolated_api.client
    monkeypatch.setenv("ONTOLOGY_ADMIN_TOKEN", "admin-mcp-dl")
    admin = {"Authorization": "Bearer admin-mcp-dl"}
    project = client.post(
        "/api/domain-projects", headers=admin,
        json={"name": "MCP 下载项目", "package_name": "mcp_dl_pkg", "brief": {"goal": "下载"}},
    ).json()
    pid = project["id"]
    release = _release_with_package(client, pid, "1.0.0", name="mcp_dl_pkg", headers=admin)
    issued = client.post(
        "/api/admin/agent-tokens", headers=admin,
        json={"project_id": pid, "expires_in_seconds": 600},
    ).json()
    token = issued["token"]
    monkeypatch.delenv("ONTOLOGY_AGENT_TOKEN", raising=False)
    monkeypatch.delenv("AGENT_TOKEN", raising=False)
    tools = _mcp_tools_module()
    spec = importlib.util.spec_from_file_location("_mcp_server_727_728", ROOT / "mcp" / "mcp_server.py")
    mcp_server = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mcp_server)
    server = mcp_server.build_project_server()

    def call(name: str, arguments: dict) -> dict:
        result = asyncio.run(server.call_tool(name, arguments))
        if getattr(result, "structured_content", None) is not None:
            return result.structured_content
        return json.loads(result.content[0].text)

    rest = client.get(f"/api/domain-projects/{pid}/releases/1.0.0/package", headers={"Authorization": f"Bearer {token}"})
    assert rest.status_code == 200
    mcp = tools.domain_project_release_download("1.0.0", token=token)
    assert mcp["ok"] is True
    assert base64.b64decode(mcp["package_base64"]) == rest.content
    assert mcp["content_origin"] == "agent_dev"
    assert mcp["content_id"] == release["content_id"]
    assert mcp["rest_endpoint"].endswith(f"/api/domain-projects/{pid}/releases/1.0.0/package")
    assert "/Users/" not in json.dumps(mcp, ensure_ascii=False)

    meta = tools.domain_project_release_download("1.0.0", token=token, meta_only=True)
    assert meta["ok"] is True and "package_base64" not in meta
    assert meta["version"] == "1.0.0" and meta["size"] == len(rest.content)

    # 超护栏：结构化错误含 REST 引导
    monkeypatch.setattr(tools, "_MAX_MCP_PACKAGE_BYTES", 10)
    monkeypatch.setattr(mcp_server.domain_project_tools_mod, "_MAX_MCP_PACKAGE_BYTES", 10)
    too_big = call("domain_project_release_download", {"version": "1.0.0", "token": token})
    assert too_big["ok"] is False
    assert too_big["error"]["code"] == "PACKAGE_TOO_LARGE_FOR_MCP"
    assert "REST" in too_big["error"]["message"]

    # 无 / 坏 token 结构化错误，不泄宿主路径
    no_token = call("domain_project_release_download", {"version": "1.0.0"})
    assert no_token["ok"] is False and no_token["error"]["message"]
    bad_token = call("domain_project_release_download", {"version": "1.0.0", "token": "oa_agent_not_real"})
    assert bad_token["ok"] is False and bad_token["error"]["code"]
    for payload in (too_big, no_token, bad_token):
        dumped = json.dumps(payload, ensure_ascii=False)
        assert "/Users/" not in dumped and "/private/" not in dumped

    # 撤回后结构化错误
    assert client.post(
        f"/api/domain-projects/{pid}/releases/1.0.0/revoke", headers=admin, json={"reason": "撤回"},
    ).status_code == 200
    revoked = call("domain_project_release_download", {"version": "1.0.0", "token": token})
    assert revoked["ok"] is False and revoked["error"]["code"] == "RELEASE_REVOKED"

    # tools/list = 14，且注册表不出现写动作工具
    tools_list = asyncio.run(server.list_tools())
    assert len(tools_list) == 14
    assert "domain_project_release_download" in {t.name for t in tools_list}
    assert not any(t.name in {"domain_install", "domain_delete"} for t in tools_list)
