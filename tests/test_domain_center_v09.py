"""#689 install/activate 语义、#690 legacy claim、#691 团队设置。"""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

from domain_center import auth, store
from domain_center import team as team_mod

ROOT = Path(__file__).resolve().parent.parent
MINIMAL = ROOT / "examples" / "_minimal"


def _zip_package(name: str, version: str = "0.1.0", marker: str = "") -> bytes:
    buffer = io.BytesIO()
    files = {
        path.relative_to(MINIMAL).as_posix(): path.read_text(encoding="utf-8")
        for path in MINIMAL.rglob("*")
        if path.is_file() and "__pycache__" not in path.parts
    }
    init = files["__init__.py"].replace('NAME = "minimal"', f'NAME = "{name}"')
    init = init.replace('VERSION = "0.1.0"', f'VERSION = "{version}"')
    if marker:
        init = init.replace('DESCRIPTION = "', f'DESCRIPTION = "{marker} ')
    files["__init__.py"] = init
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        for rel, content in sorted(files.items()):
            zf.writestr(rel, content)
    return buffer.getvalue()


def _create_project(client, name: str = "项目", **extra) -> dict:
    res = client.post("/api/domain-projects", json={"name": name, **extra})
    assert res.status_code == 200, res.text
    return res.json()


def _release_pipeline(client, pid: str, data: bytes, version: str, key: str | None = None) -> dict:
    res = client.post(
        f"/api/domain-projects/{pid}/artifacts",
        files={"file": ("pkg.zip", data, "application/zip")},
        data={"idempotency_key": key or f"k-{version}-{len(data)}"},
    )
    assert res.status_code == 200, res.text
    seq = res.json()["artifact_seq"]
    v = client.post(f"/api/domain-projects/{pid}/validate", json={"artifact_seq": seq})
    assert v.status_code == 200 and v.json()["status"] == "installable", v.text
    assert client.post(f"/api/domain-projects/{pid}/reviews", json={
        "artifact_seq": seq, "decision": "approve", "comment": "ok",
    }).status_code == 200
    rel = client.post(f"/api/domain-projects/{pid}/releases", json={"version": version, "artifact_seq": seq})
    assert rel.status_code == 200, rel.text
    return rel.json()


# ---------------------------------------------------------------- #689

def test_install_records_only_and_activate_backs_up_and_switches(isolated_api):
    client = isolated_api.client
    project = _create_project(client, "安装激活项目")
    pid = project["id"]
    _release_pipeline(client, pid, _zip_package("act_pkg", "0.1.0", marker="v1"), "1.0.0", key="v1")
    pkg_dir = isolated_api.root / "act_pkg"
    assert not pkg_dir.exists()

    # activate 未安装 release -> 409
    not_installed = client.post(f"/api/domain-projects/{pid}/releases/1.0.0/activate")
    assert not_installed.status_code == 409
    assert "install" in not_installed.text.lower()

    # install 只写记录：不改 domains/，不产生 backup，响应无 backup_id/health/mcp_sync
    rec = client.post(f"/api/domain-projects/{pid}/releases/1.0.0/install")
    assert rec.status_code == 200, rec.text
    body = rec.json()
    assert body["recorded"] is True and body["activated"] is False
    assert body["install_record_id"] and body["release_version"] == "1.0.0"
    for forbidden in ("backup_id", "health", "mcp_sync", "activated", "activated_at"):
        if forbidden == "activated":
            assert body["activated"] is False
        else:
            assert forbidden not in body, forbidden
    assert not pkg_dir.exists()
    assert client.get("/api/domains").json()["current"] != "act_pkg"
    detail = client.get(f"/api/domain-projects/{pid}").json()
    install_records = detail["install_records"]
    assert len(install_records) == 1
    irec = install_records[0]
    assert irec["install_record_id"] == body["install_record_id"]
    assert "backup_id" not in irec and "health" not in irec and "mcp_sync" not in irec
    assert irec["submitted_by"] and irec["validated_by"] and irec["approved_by"] and irec["installed_by"]
    assert detail["releases"][0]["install_recorded"] is True
    assert detail["releases"][0]["pending_activation"] is True
    assert detail["releases"][0]["activated"] is False
    assert detail["activated_version"] is None
    assert detail["status"] == "installed"
    assert detail["install_records"] and detail["activate_records"] == []

    # 同 release install 幂等
    rec_again = client.post(f"/api/domain-projects/{pid}/releases/1.0.0/install")
    assert rec_again.status_code == 200
    assert rec_again.json()["idempotent"] is True
    assert rec_again.json()["install_record_id"] == body["install_record_id"]
    assert len(client.get(f"/api/domain-projects/{pid}").json()["install_records"]) == 1

    # activate：真正备份/替换/L3 全局切换，返回 backup_id/health/mcp_sync
    act = client.post(f"/api/domain-projects/{pid}/releases/1.0.0/activate")
    assert act.status_code == 200, act.text
    abody = act.json()
    assert abody["release_version"] == "1.0.0"
    assert "backup_id" in abody and "health" in abody and "mcp_sync" in abody
    assert abody["activate_record_id"]
    assert pkg_dir.is_dir()
    assert "0.1.0" in (pkg_dir / "__init__.py").read_text(encoding="utf-8")
    assert client.get("/api/domains").json()["current"] == "act_pkg"
    detail2 = client.get(f"/api/domain-projects/{pid}").json()
    assert detail2["activate_records"][0]["activate_record_id"] == abody["activate_record_id"]
    assert "backup_id" in detail2["activate_records"][0]
    assert detail2["releases"][0]["activated"] is True
    assert detail2["releases"][0]["pending_activation"] is False
    assert detail2["activated_version"] == "1.0.0"
    # first activation has no previous version -> no backup dir; 1.1.0 activation does
    _release_pipeline(client, pid, _zip_package("act_pkg", "0.2.0", marker="v2"), "1.1.0", key="v2")
    r11 = client.post(f"/api/domain-projects/{pid}/releases/1.1.0/install")
    assert r11.status_code == 200 and "backup_id" not in r11.json()
    # before activate runtime still 1.0.0
    assert "0.1.0" in (pkg_dir / "__init__.py").read_text(encoding="utf-8")
    a11 = client.post(f"/api/domain-projects/{pid}/releases/1.1.0/activate")
    assert a11.status_code == 200, a11.text
    assert a11.json()["backup_id"]
    assert a11.json()["from_version"] == "1.0.0"
    assert "0.2.0" in (pkg_dir / "__init__.py").read_text(encoding="utf-8")


def test_activate_failure_keeps_install_record_and_old_domain_serving(isolated_api):
    client = isolated_api.client
    project = _create_project(client, "激活失败项目")
    pid = project["id"]
    _release_pipeline(client, pid, _zip_package("fail_act_pkg", "0.1.0", marker="v1"), "1.0.0", key="v1")
    assert client.post(f"/api/domain-projects/{pid}/releases/1.0.0/install").status_code == 200
    assert client.post(f"/api/domain-projects/{pid}/releases/1.0.0/activate").status_code == 200
    _release_pipeline(client, pid, _zip_package("fail_act_pkg", "0.2.0", marker="v2"), "1.1.0", key="v2")
    assert client.post(f"/api/domain-projects/{pid}/releases/1.1.0/install").status_code == 200

    # 篡改 1.1.0 的 package.zip，activate 在落盘前失败
    project_dir = Path(store.projects_root()) / pid
    art_manifest = json.loads((project_dir / "artifacts" / "2" / "manifest.json").read_text(encoding="utf-8"))
    assert art_manifest["artifact_seq"] == 2
    zip_path = project_dir / "artifacts" / "2" / "package.zip"
    with zipfile.ZipFile(zip_path, "a") as zf:
        zf.writestr("tamper.txt", "x")
    failed = client.post(f"/api/domain-projects/{pid}/releases/1.1.0/activate")
    assert failed.status_code == 400
    # 旧领域继续服务，运行态仍是 1.0.0，install record 保留；失败 activate 有记录
    assert "0.1.0" in (isolated_api.root / "fail_act_pkg" / "__init__.py").read_text(encoding="utf-8")
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/domains").json()["current"] == "fail_act_pkg"
    detail = client.get(f"/api/domain-projects/{pid}").json()
    assert any(r.get("version") == "1.1.0" for r in detail["install_records"])
    failed_activates = [r for r in detail["activate_records"] if r.get("version") == "1.1.0"]
    assert failed_activates and failed_activates[0]["result"] == "failed"


def test_rollback_falls_back_to_backup_when_release_package_missing(isolated_api):
    client = isolated_api.client
    project = _create_project(client, "backup 回滚项目")
    pid = project["id"]
    _release_pipeline(client, pid, _zip_package("bk_pkg", "0.1.0", marker="v1"), "1.0.0", key="v1")
    assert client.post(f"/api/domain-projects/{pid}/releases/1.0.0/install").status_code == 200
    assert client.post(f"/api/domain-projects/{pid}/releases/1.0.0/activate").status_code == 200
    _release_pipeline(client, pid, _zip_package("bk_pkg", "0.2.0", marker="v2"), "1.1.0", key="v2")
    assert client.post(f"/api/domain-projects/{pid}/releases/1.1.0/install").status_code == 200
    act11 = client.post(f"/api/domain-projects/{pid}/releases/1.1.0/activate")
    assert act11.status_code == 200 and act11.json()["backup_id"]
    assert "0.2.0" in (isolated_api.root / "bk_pkg" / "__init__.py").read_text(encoding="utf-8")

    # 删除 1.0.0 release 引用的 package.zip → release 不可用，回滚改用 activate 1.1.0 的 backup
    project_dir = Path(store.projects_root()) / pid
    (project_dir / "artifacts" / "1" / "package.zip").unlink()
    rolled = client.post("/api/domains/bk_pkg/rollback", json={"target_version": "1.0.0"})
    assert rolled.status_code == 200, rolled.text
    body = rolled.json()
    assert body["release_version"] == "1.0.0"
    assert body.get("restored_from_backup_id")
    assert "0.1.0" in (isolated_api.root / "bk_pkg" / "__init__.py").read_text(encoding="utf-8")


def test_domains_install_endpoint_records_only_and_agent_403_audited(isolated_api, monkeypatch):
    client = isolated_api.client
    uploaded = client.post(
        "/api/domains/install",
        files={"file": ("conv.zip", _zip_package("conv_pkg", "0.1.0"), "application/zip")},
        data={"version": "1.0.0", "idempotency_key": "conv-1"},
    )
    assert uploaded.status_code == 200, uploaded.text
    body = uploaded.json()
    assert body["recorded"] is True and body["activated"] is False
    assert body["install_record_id"]
    assert "backup_id" not in body and "health" not in body and "mcp_sync" not in body
    assert not (isolated_api.root / "conv_pkg").exists()
    assert "conv_pkg" not in client.get("/api/domains").json()["installed"]

    # AGENT_TOKEN 调 install / activate -> 403 并写审计
    project = _create_project(client, "权限项目")
    pid = project["id"]
    _release_pipeline(client, pid, _zip_package("perm_pkg", "0.1.0"), "1.0.0", key="p1")
    monkeypatch.setenv("ONTOLOGY_ADMIN_TOKEN", "admin-689")
    admin = {"Authorization": "Bearer admin-689"}
    token = client.post("/api/admin/agent-tokens", headers=admin, json={
        "project_id": pid, "expires_in_seconds": 600,
    }).json()["token"]
    agent = {"Authorization": f"Bearer {token}"}
    assert client.post(f"/api/domain-projects/{pid}/releases/1.0.0/install", headers=agent).status_code == 403
    assert client.post(f"/api/domain-projects/{pid}/releases/1.0.0/activate", headers=agent).status_code == 403
    audit = client.get("/api/domain-projects/audit", headers=admin).json()["entries"]
    denied = [e for e in audit if e.get("action") == "auth.denied" and "/perm" not in e.get("path", "")]
    assert len([e for e in denied if e.get("path", "").endswith("/install") or e.get("path", "").endswith("/activate")]) >= 2
    # legacy claim：AGENT_TOKEN 一律 403 并写审计
    _seed_legacy_package("agent_legacy_pkg")
    assert client.post("/api/packages/agent_legacy_pkg/claim", headers=agent, json={"target_project_id": pid}).status_code == 403
    audit2 = client.get("/api/domain-projects/audit", headers=admin).json()["entries"]
    assert any(e.get("action") == "auth.denied" and "/agent_legacy_pkg/claim" in e.get("path", "") for e in audit2)


# ---------------------------------------------------------------- #690

def _seed_legacy_package(name: str = "legacy_pkg") -> None:
    data_root = auth.data_root()
    synthetic_id = f"dp_legacy_{name}"
    project_dir = store.projects_root() / synthetic_id
    project_dir.mkdir(parents=True, exist_ok=True)
    for sub in ("artifacts/1/evidence", "releases", "install/records", "activate/records", "validation", "reviews", "teams", "input/materials"):
        (project_dir / sub).mkdir(parents=True, exist_ok=True)
    now = store._now()
    project = {
        "id": synthetic_id,
        "name": f"legacy: {name}",
        "legacy": True,
        "package_name": name,
        "status": "installed",
        "archived": False,
        "brief": store._default_brief(),
        "source_ref": {"kind": "legacy"},
        "source": {"kind": "legacy"},
        "artifact_seq": 1,
        "current_artifact_seq": 1,
        "approved_artifact_seq": 1,
        "installed_version": "legacy-20260101",
        "activated_version": "legacy-20260101",
        "created_at": now,
        "updated_at": now,
        "created_by": "legacy-takeover",
    }
    store._write_json(project_dir / "project.json", project)
    store._write_json(project_dir / "artifacts" / "1" / "manifest.json", {
        "artifact_seq": 1, "filename": "legacy.zip", "checksum": "legacy", "content_id": "sha256:legacy",
        "submitted_by": "legacy-takeover", "submitted_at": now,
    })
    (project_dir / "artifacts" / "1" / "package.zip").write_bytes(_zip_package(name, "0.1.0"))
    release = {
        "version": "legacy-20260101",
        "previous": "",
        "domain": name,
        "project_id": synthetic_id,
        "artifact_seq": 1,
        "checksum": "",
        "content_id": "sha256:",
        "content_ids": {"domain": "sha256:legacy"},
        "materials_id": None,
        "generated_at": now,
        "created_at": now,
        "legacy": True,
        "status": "active",
        "deprecated": False,
        "revoked": False,
    }
    store._write_json(project_dir / "releases" / "legacy-20260101.json", release)
    store._write_json(project_dir / "releases" / "manifest.json", {
        "manifest_version": 1, "scope": "domain", "domain": name,
        "releases": [{
            "version": "legacy-20260101", "previous": "", "domain": name, "artifact_seq": 1,
            "checksum": "legacy", "content_ids": {"domain": "sha256:legacy"},
            "legacy": True, "status": "active", "generated_at": now,
        }],
    })
    registry = store._load_registry()
    registry["packages"][name] = {
        "name": name,
        "owner_project_id": synthetic_id,
        "current_release": "legacy-20260101",
        "latest_release": "legacy-20260101",
        "installed_release": None,
        "checksum": "legacy",
        "releases": ["legacy-20260101"],
        "legacy": True,
        "created_at": now,
        "updated_at": now,
    }
    store._save_registry(registry)


def test_legacy_claim_once_and_audit(isolated_api, monkeypatch):
    client = isolated_api.client
    name = "legacy_pkg"
    _seed_legacy_package(name)
    target = _create_project(client, "真实开发项目", package_name=name)
    other = _create_project(client, "包名不一致项目", package_name="other_pkg")
    pid = target["id"]

    detail = client.get(f"/api/packages/{name}")
    assert detail.status_code == 200
    pbody = detail.json()
    assert pbody["legacyClaim"] is True and pbody["package"]["legacy_claim"] is True
    assert pbody["legacy_project_id"] == f"dp_legacy_{name}"
    assert [p["id"] for p in pbody["claimable_projects"]] == [pid]

    # 目标项目不存在 -> 400；包名不一致 -> 409
    missing = client.post(f"/api/packages/{name}/claim", json={"target_project_id": "proj_missing"})
    assert missing.status_code == 400
    mismatch = client.post(f"/api/packages/{name}/claim", json={"target_project_id": other["id"]})
    assert mismatch.status_code == 409

    claimed = client.post(f"/api/packages/{name}/claim", json={"target_project_id": pid})
    assert claimed.status_code == 200, claimed.text
    cbody = claimed.json()
    assert cbody["owner_project_id"] == pid
    assert cbody["from_project_id"] == f"dp_legacy_{name}"
    assert cbody["to_project_id"] == pid
    entry = store.registry_entry(name)
    assert entry["owner_project_id"] == pid and entry["legacy_claim"] is False
    assert entry["latest_release"] is None
    assert "legacy-20260101" not in (entry.get("releases") or [])
    audit = client.get("/api/domain-projects/audit").json()["entries"]
    claim_entries = [e for e in audit if e.get("action") == "claim" and e.get("package") == name]
    assert claim_entries
    ce = claim_entries[0]
    assert ce["from_project_id"] == f"dp_legacy_{name}" and ce["to_project_id"] == pid
    assert ce["actor"] == "local-admin" and ce["result"] == "ok"
    # 重复认领 / 非 legacy owner -> 409
    assert client.post(f"/api/packages/{name}/claim", json={"target_project_id": pid}).status_code == 409

    # 合成项目历史仍可读，legacy release 仍可读
    legacy = client.get(f"/api/domain-projects/dp_legacy_{name}")
    assert legacy.status_code == 200
    legacy_releases = legacy.json()["releases"]
    assert legacy_releases and legacy_releases[0]["version"] == "legacy-20260101"
    assert legacy_releases[0].get("legacy") is True
    # 认领后真实项目创建新 release 不再被 legacy owner 阻塞
    rel = _release_pipeline(client, pid, _zip_package(name, "0.1.0"), "1.0.0", key="new-v1")
    assert rel["domain"] == name and rel["version"] == "1.0.0"
    pk = client.get(f"/api/packages/{name}").json()
    assert pk["legacyClaim"] is False
    assert pk["package"]["owner_project_id"] == pid


def test_legacy_release_remains_readable_and_rollbackable_after_claim(isolated_api):
    client = isolated_api.client
    name = "legacy_rb_pkg"
    _seed_legacy_package(name)
    target = _create_project(client, "认领后回滚项目", package_name=name)
    pid = target["id"]
    claimed = client.post(f"/api/packages/{name}/claim", json={"target_project_id": pid})
    assert claimed.status_code == 200, claimed.text
    # 合成项目历史记录仍可读
    legacy = client.get(f"/api/domain-projects/dp_legacy_{name}")
    assert legacy.status_code == 200
    assert any(rel["version"] == "legacy-20260101" and rel.get("legacy") for rel in legacy.json()["releases"])

    # 认领后发新版本并激活
    _release_pipeline(client, pid, _zip_package(name, "0.2.0", marker="new"), "1.0.0", key="rb-new")
    assert client.post(f"/api/domain-projects/{pid}/releases/1.0.0/install").status_code == 200
    act = client.post(f"/api/domain-projects/{pid}/releases/1.0.0/activate")
    assert act.status_code == 200, act.text
    assert "0.2.0" in (isolated_api.root / name / "__init__.py").read_text(encoding="utf-8")

    # 默认回滚到上一版（legacy release）仍可走旧合成项目的包体
    rolled = client.post(f"/api/domains/{name}/rollback", json={})
    assert rolled.status_code == 200, rolled.text
    assert rolled.json()["release_version"] == "legacy-20260101"
    assert "0.1.0" in (isolated_api.root / name / "__init__.py").read_text(encoding="utf-8")
    # 合成项目 legacy release 记录未被删除
    legacy_after = client.get(f"/api/domain-projects/dp_legacy_{name}").json()
    assert any(rel["version"] == "legacy-20260101" for rel in legacy_after["releases"])


# ---------------------------------------------------------------- #691

def test_team_settings_get_patch_lock_new_team_and_agent_forbidden(isolated_api, monkeypatch):
    client = isolated_api.client
    project = _create_project(client, "团队项目")
    pid = project["id"]

    # P0 GET：轻量 + 6 个角色，can_edit=false
    team_res = client.get(f"/api/domain-projects/{pid}/team")
    assert team_res.status_code == 200, team_res.text
    t = team_res.json()
    assert t["team_template"] == "light"
    assert t["team_template_source"] == "recommended"
    assert t["team_template_locked_at"] is None
    assert t["can_edit"] is False and t["can_edit_reason"]
    assert t["agent_count"] == 1 and t["session_count"] == 1 and t["token_count"] == 0
    assert len(t["roles"]) == 6
    assert [r["label"] for r in t["roles"]] == ["知识获取", "本体建模", "证据整理", "质检/复核", "出题官", "训练管家"]
    assert all(r["agent"] == "通用开发智能体" for r in t["roles"])
    self_review_roles = {r["key"] for r in t["roles"] if r["self_review"]}
    assert self_review_roles == {"quality", "question"}
    assert t["has_self_review"] is True
    assert t["isolation"]["session_count"] == 1
    assert t["isolation"]["token_granularity"]
    assert t["compliance_required"] is False
    assert t["p1_enabled"] is False and t["can_manage_p1"] is False
    detail = client.get(f"/api/domain-projects/{pid}").json()
    assert detail["team_template"] == "light" and detail["team_template_source"] == "recommended"
    assert detail["active_team_id"]

    # #694：显式开启 P1 后，ADMIN 才有团队变更入口
    monkeypatch.setenv("ONTOLOGY_ENABLE_TEAM_P1", "1")
    team_p1 = client.get(f"/api/domain-projects/{pid}/team").json()
    assert team_p1["p1_enabled"] is True and team_p1["can_manage_p1"] is True

    # P1 PATCH：首个 RoleRun 前成功（标准 3 agent/session/token）
    patched = client.patch(f"/api/domain-projects/{pid}/team", json={
        "team_template": "standard", "expected_locked_at": None,
    })
    assert patched.status_code == 200, patched.text
    std = patched.json()
    assert std["team_template"] == "standard"
    assert std["team_template_source"] == "user_selected"
    assert std["agent_count"] == 3 and std["session_count"] == 3 and std["token_count"] == 3
    assert len({r["agent_id"] for r in std["roles"]}) == 3
    assert len({r["session_id"] for r in std["roles"]}) == 3
    assert len({r["token_id"] for r in std["roles"] if r["token_id"]}) == 3
    # #696：3 个 token 的 agent_id 与 team roles 的 3 个唯一 agent_id 一一对应
    std_role_agents = {r["agent_id"] for r in std["roles"]}
    assert len(std_role_agents) == 3
    token_list = client.get(f"/api/admin/agent-tokens?project_id={pid}").json()["tokens"]
    std_active = [x for x in token_list if x["active"]]
    assert len(std_active) == 3
    assert {x["agent_id"] for x in std_active} == std_role_agents
    assert {x["role_group"] for x in std_active} == {"knowledge", "modeling", "review"}
    assert all(x["agent_id"] and x["role_group"] for x in std_active)
    active_tokens = [x for x in auth.list_agent_tokens(project_id=pid) if x["active"]]
    assert len(active_tokens) == 3

    # PATCH 到 strict：6 个 Agent / 6 个 session / 6 个角色级 token（真实创建）
    patched2 = client.patch(f"/api/domain-projects/{pid}/team", json={
        "team_template": "strict", "expected_locked_at": None,
    })
    assert patched2.status_code == 200, patched2.text
    strict = patched2.json()
    assert strict["agent_count"] == 6 and strict["session_count"] == 6 and strict["token_count"] == 6
    assert len({r["agent_id"] for r in strict["roles"]}) == 6
    assert len({r["session_id"] for r in strict["roles"]}) == 6
    token_ids = [r["token_id"] for r in strict["roles"]]
    assert all(token_ids) and len(set(token_ids)) == 6
    assert all(r["token_mask"] for r in strict["roles"])
    active_after = [x for x in auth.list_agent_tokens(project_id=pid) if x["active"]]
    assert {x["token_id"] for x in active_after} == set(token_ids)
    # #696：6 个 token 的 agent_id 各自唯一且与 6 个角色 Agent 对齐
    strict_role_agents = {r["agent_id"] for r in strict["roles"]}
    assert len(strict_role_agents) == 6
    strict_public = client.get(f"/api/admin/agent-tokens?project_id={pid}").json()["tokens"]
    strict_active = [x for x in strict_public if x["active"]]
    assert len(strict_active) == 6
    assert {x["agent_id"] for x in strict_active} == strict_role_agents
    assert {x["role_group"] for x in strict_active} == {"knowledge", "modeling", "evidence", "quality", "question", "training"}
    assert all(r["self_review"] is False for r in strict["roles"])
    assert strict["can_edit"] is False

    # 记录首个 RoleRun 后锁定：再 PATCH -> 409 必须 POST /teams
    run = client.post(f"/api/domain-projects/{pid}/team/role-runs", json={
        "role": "knowledge", "status": "completed", "summary": "完成知识提取",
    })
    assert run.status_code == 200, run.text
    run_body = run.json()
    assert run_body["team_template_locked_at"]
    assert run_body["p1_can_edit"] is False
    assert run_body["roles"][0]["last_role_run"]["status"] == "completed"
    locked_patch = client.patch(f"/api/domain-projects/{pid}/team", json={
        "team_template": "standard", "expected_locked_at": run_body["team_template_locked_at"],
    })
    assert locked_patch.status_code == 409 and "POST" in locked_patch.text
    detail2 = client.get(f"/api/domain-projects/{pid}").json()
    assert detail2["team_template_locked_at"] == run_body["team_template_locked_at"]

    # POST /teams 新建记录保留旧记录并生效
    old_team_id = strict["team_id"]
    created = client.post(f"/api/domain-projects/{pid}/teams", json={
        "team_template": "standard", "reason": "增加复核隔离",
    })
    assert created.status_code == 200, created.text
    new_team = created.json()
    assert new_team["team_id"] != old_team_id
    assert new_team["team_template"] == "standard"
    assert new_team["team_template_locked_at"] is None
    assert new_team["role_runs"] == []
    assert (Path(store.projects_root()) / pid / "teams" / f"{old_team_id}.json").is_file()
    old_record = json.loads((Path(store.projects_root()) / pid / "teams" / f"{old_team_id}.json").read_text(encoding="utf-8"))
    assert old_record["role_runs"] and old_record["role_runs"][0]["role"] == "knowledge"
    audit = client.get("/api/domain-projects/audit").json()["entries"]
    actions = {e["action"] for e in audit}
    assert {"team_template.changed", "team.created"} <= actions

    # AGENT_TOKEN 改团队 -> 403 并写审计
    monkeypatch.setenv("ONTOLOGY_ADMIN_TOKEN", "admin-691")
    admin = {"Authorization": "Bearer admin-691"}
    token = client.post("/api/admin/agent-tokens", headers=admin, json={
        "project_id": pid, "expires_in_seconds": 600,
    }).json()["token"]
    agent = {"Authorization": f"Bearer {token}"}
    assert client.patch(f"/api/domain-projects/{pid}/team", headers=agent, json={"team_template": "light"}).status_code == 403
    assert client.post(f"/api/domain-projects/{pid}/teams", headers=agent, json={"team_template": "strict"}).status_code == 403
    assert client.post(f"/api/domain-projects/{pid}/team/role-runs", headers=agent, json={"role": "knowledge"}).status_code == 403
    # ADMIN 全链路可读/可改
    assert client.get(f"/api/domain-projects/{pid}/team", headers=admin).status_code == 200
    admin_team = client.post(f"/api/domain-projects/{pid}/teams", headers=admin, json={
        "team_template": "strict", "reason": "admin strict",
    })
    assert admin_team.status_code == 200
    assert admin_team.json()["token_count"] == 6


# ---------------------------------------------------------------- #694 / #696

def test_team_p1_gate_defaults_off_for_local_admin_and_audits_denied(isolated_api):
    client = isolated_api.client
    project = _create_project(client, "默认 P0 团队项目")
    pid = project["id"]

    team_res = client.get(f"/api/domain-projects/{pid}/team")
    assert team_res.status_code == 200, team_res.text
    body = team_res.json()
    assert body["can_manage_p1"] is False
    assert body["p1_enabled"] is False
    assert body["can_edit"] is False
    assert "P0 只读" in body["can_manage_reason"]
    assert "ONTOLOGY_ENABLE_TEAM_P1" in body["can_manage_reason"]

    for method, path, payload in [
        ("patch", f"/api/domain-projects/{pid}/team", {"team_template": "standard"}),
        ("post", f"/api/domain-projects/{pid}/teams", {"team_template": "strict"}),
        ("post", f"/api/domain-projects/{pid}/team/role-runs", {"role": "knowledge"}),
    ]:
        res = getattr(client, method)(path, json=payload)
        assert res.status_code == 403, res.text
        detail = res.json()["detail"]
        assert detail["code"] == "FEATURE_DISABLED"

    audit = client.get("/api/domain-projects/audit").json()["entries"]
    denied = [
        e for e in audit
        if e.get("action") == "feature.denied"
        and e.get("feature") == "team_p1"
        and pid in str(e.get("path") or "")
    ]
    assert len(denied) == 3
    assert all(e["result"] == "denied" and e["status_code"] == 403 for e in denied)
    assert not any(e.get("action") in {"team_template.changed", "team.created", "role_run.recorded"} for e in audit)
    # 拒绝后状态未变化
    after = client.get(f"/api/domain-projects/{pid}/team").json()
    assert after["team_template"] == "light"


def test_team_p1_gate_enabled_admin_only(isolated_api, monkeypatch):
    client = isolated_api.client
    project = _create_project(client, "P1 开启团队项目")
    pid = project["id"]
    monkeypatch.setenv("ONTOLOGY_ENABLE_TEAM_P1", "1")

    # local-admin = ADMIN：可看到并执行 P1
    admin_view = client.get(f"/api/domain-projects/{pid}/team").json()
    assert admin_view["p1_enabled"] is True and admin_view["can_manage_p1"] is True
    patched = client.patch(f"/api/domain-projects/{pid}/team", json={
        "team_template": "standard", "expected_locked_at": None,
    })
    assert patched.status_code == 200, patched.text
    assert patched.json()["team_template"] == "standard"

    # AGENT_TOKEN：即使 gate 开启也只读 + 写端点 403 并审计
    issued = client.post("/api/admin/agent-tokens", json={
        "project_id": pid, "expires_in_seconds": 600, "agent_id": "agent-x",
    })
    assert issued.status_code == 200, issued.text
    agent = {"Authorization": f"Bearer {issued.json()['token']}"}
    agent_view = client.get(f"/api/domain-projects/{pid}/team", headers=agent)
    assert agent_view.status_code == 200
    assert agent_view.json()["p1_enabled"] is True
    assert agent_view.json()["can_manage_p1"] is False
    assert "仅 ADMIN" in agent_view.json()["can_manage_reason"]
    assert client.patch(f"/api/domain-projects/{pid}/team", headers=agent, json={"team_template": "light"}).status_code == 403
    assert client.post(f"/api/domain-projects/{pid}/teams", headers=agent, json={"team_template": "strict"}).status_code == 403
    assert client.post(f"/api/domain-projects/{pid}/team/role-runs", headers=agent, json={"role": "knowledge"}).status_code == 403
    audit = client.get("/api/domain-projects/audit").json()["entries"]
    assert any(e.get("action") == "auth.denied" and pid in str(e.get("path") or "") for e in audit)


def test_agent_token_agent_id_role_group_and_legacy_null(isolated_api):
    client = isolated_api.client
    project = _create_project(client, "token 字段项目")
    pid = project["id"]

    issued = client.post("/api/admin/agent-tokens", json={
        "project_id": pid,
        "expires_in_seconds": 600,
        "agent_id": "team_abc-agent-1",
        "role_group": "knowledge",
        "actor": "team:team_abc:knowledge",
    })
    assert issued.status_code == 200, issued.text
    created = issued.json()
    assert created["agent_id"] == "team_abc-agent-1"
    assert created["role_group"] == "knowledge"
    assert "token" in created
    listed = client.get(f"/api/admin/agent-tokens?project_id={pid}").json()["tokens"]
    rec = next(item for item in listed if item["token_id"] == created["token_id"])
    assert rec["agent_id"] == "team_abc-agent-1"
    assert rec["role_group"] == "knowledge"
    assert rec["actor"] == "team:team_abc:knowledge"
    assert "token" not in rec and "token_hash" not in rec

    # 旧 token record 无 agent_id / role_group：列表返回 null，不报错
    issued2 = client.post("/api/admin/agent-tokens", json={
        "project_id": pid, "expires_in_seconds": 600, "actor": "legacy-actor",
    }).json()
    store_path = auth.tokens_path()
    raw = json.loads(store_path.read_text(encoding="utf-8"))
    for item in raw["tokens"]:
        if item.get("token_id") == issued2["token_id"]:
            item.pop("agent_id", None)
            item.pop("role_group", None)
    store_path.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")
    listed2 = client.get(f"/api/admin/agent-tokens?project_id={pid}").json()["tokens"]
    legacy = next(item for item in listed2 if item["token_id"] == issued2["token_id"])
    assert legacy["agent_id"] is None and legacy["role_group"] is None
    assert legacy["actor"] == "legacy-actor"
    # 旧 token 仍可鉴权，submitted_by 来自 token actor 而非请求体
    agent_headers = {"Authorization": f"Bearer {issued2['token']}"}
    assert client.get(f"/api/domain-projects/{pid}", headers=agent_headers).status_code == 200
