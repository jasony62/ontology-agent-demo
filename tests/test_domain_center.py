"""#679–#685 领域包中心：双 token、项目协作、安装闭环、版本生命周期、外部来源。"""

from __future__ import annotations

import io
import json
import shutil
import time
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import api.main as M
from domain_center import auth, store

ROOT = Path(__file__).resolve().parent.parent
MINIMAL = ROOT / "examples" / "_minimal"


def _zip_package(name: str = "demo_center", version: str = "0.1.0", *, marker: str = "", extra: dict[str, str] | None = None) -> bytes:
    """以 examples/_minimal 为底生成一个可安装的领域包 zip（顶层直接是包根）。"""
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
    files.update(extra or {})
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        for rel, content in sorted(files.items()):
            zf.writestr(rel, content)
    return buffer.getvalue()


def _create_project(client: TestClient, name: str = "测试项目", **extra) -> dict:
    body = {"name": name, **extra}
    res = client.post("/api/domain-projects", json=body)
    assert res.status_code == 200, res.text
    return res.json()


def _upload(client: TestClient, project_id: str, data: bytes, *, key: str | None = None, filename: str = "pkg.zip") -> dict:
    res = client.post(
        f"/api/domain-projects/{project_id}/artifacts",
        files={"file": (filename, data, "application/zip")},
        data={"idempotency_key": key or f"k-{time.time_ns()}"},
    )
    assert res.status_code == 200, res.text
    return res.json()


def _release_pipeline(client: TestClient, project_id: str, data: bytes, version: str) -> dict:
    artifact = _upload(client, project_id, data)
    seq = artifact["artifact_seq"]
    validation = client.post(f"/api/domain-projects/{project_id}/validate", json={"artifact_seq": seq})
    assert validation.status_code == 200, validation.text
    assert validation.json()["status"] == "installable", validation.text
    review = client.post(
        f"/api/domain-projects/{project_id}/reviews",
        json={"artifact_seq": seq, "decision": "approve", "comment": "ok"},
    )
    assert review.status_code == 200, review.text
    release = client.post(
        f"/api/domain-projects/{project_id}/releases",
        json={"version": version, "artifact_seq": seq},
    )
    assert release.status_code == 200, release.text
    return release.json()


def test_domain_center_read_surfaces_and_installed_details(isolated_api):
    client = isolated_api.client
    domains = client.get("/api/domains").json()
    assert domains["installed"]
    detail = {item["name"]: item for item in domains["installed_details"]}
    first = detail[domains["installed"][0]]
    for key in (
        "name", "display_name", "version", "source", "status", "health",
        "capabilities", "capabilities_count", "cq_coverage",
        "last_validated_at", "updated_at", "checksum",
        "owner_project_id", "current_release",
    ):
        assert key in first, key

    installed_name = domains["installed"][0]
    one = client.get(f"/api/domains/{installed_name}")
    assert one.status_code == 200, one.text
    body = one.json()
    for key in ("identity", "health", "content", "releases", "guide", "audit"):
        assert key in body
    health = client.get(f"/api/domains/{installed_name}/health")
    assert health.status_code == 200 and health.json()["installed"] is True
    audit = client.get(f"/api/domains/{installed_name}/audit")
    assert audit.status_code == 200 and "entries" in audit.json()
    export = client.get(f"/api/domains/{installed_name}/export")
    assert export.status_code == 200 and export.headers["content-type"].startswith("application/zip")
    with zipfile.ZipFile(io.BytesIO(export.content)) as zf:
        assert "__init__.py" in zf.namelist()

    # authoring 读面：契约 / 模板 / 兼容矩阵；_minimal 可下载
    contract = client.get("/api/authoring/contract").json()
    assert "create_adapter_ctx" in json.dumps(contract, ensure_ascii=False)
    assert contract["validation_scope"].startswith("P0 只做契约校验")
    templates = client.get("/api/authoring/templates").json()
    assert templates["_minimal"]["id"] == "_minimal"
    assert "__init__.py" in templates["_minimal"]["files"]
    download = client.get("/api/authoring/templates/_minimal")
    assert download.status_code == 200 and download.headers["content-type"].startswith("application/zip")
    compat = client.get("/api/authoring/compat").json()
    assert compat["matrix"] and compat["p0_scope"] == "P0 只做契约校验"


def test_plan_project_state_guard_allows_and_rejects(isolated_api):
    """#747：plan_project 只在允许状态生成任务包；拒绝时 409 且不改原状态/任务包。"""
    client = isolated_api.client

    # 1) brief_ready → planned，时间线带 from_status / reason；planned 可再规划
    p = _create_project(client, "守卫项目", brief={"goal": "验证状态守卫"})
    pid = p["id"]
    assert p["status"] == "brief_ready"
    first = client.post(
        f"/api/domain-projects/{pid}/plan",
        json={"package_name": "demo_guard", "reason": "首轮生成"},
    )
    assert first.status_code == 200, first.text
    detail = first.json()
    assert detail["status"] == "planned"
    planned_events = [item for item in detail["timeline"] if item["action"] == "project.planned"]
    assert planned_events[0]["from_status"] == "brief_ready"
    assert planned_events[0]["reason"] == "首轮生成"
    again = client.post(f"/api/domain-projects/{pid}/plan", json={"reason": "重新规划"})
    assert again.status_code == 200, again.text
    latest_event = [item for item in again.json()["timeline"] if item["action"] == "project.planned"][0]
    assert latest_event["from_status"] == "planned"
    assert latest_event["reason"] == "重新规划"

    # 2) needs_fix 且有 review_feedback → 允许按上一轮反馈重新生成
    art = _upload(client, pid, _zip_package("demo_guard", "0.1.0"))
    returned = client.post(
        f"/api/domain-projects/{pid}/reviews",
        json={"artifact_seq": art["artifact_seq"], "decision": "return", "comment": "补契约"},
    )
    assert returned.status_code == 200, returned.text
    assert client.get(f"/api/domain-projects/{pid}").json()["status"] == "needs_fix"
    retry = client.post(f"/api/domain-projects/{pid}/plan", json={"reason": "回灌反馈"})
    assert retry.status_code == 200, retry.text
    retry_event = [item for item in retry.json()["timeline"] if item["action"] == "project.planned"][0]
    assert retry_event["from_status"] == "needs_fix"
    assert retry_event["reason"] == "回灌反馈"
    assert retry.json()["status"] == "planned"

    # 3) approved → 409 TASK_PACKET_STATE_CONFLICT，状态和任务包不变
    approved_project = _create_project(client, "已批准项目", brief={"goal": "验证批准后拒绝"})
    apid = approved_project["id"]
    assert client.post(
        f"/api/domain-projects/{apid}/plan", json={"package_name": "demo_approved"},
    ).status_code == 200
    a_art = _upload(client, apid, _zip_package("demo_approved", "0.1.0"))
    assert client.post(
        f"/api/domain-projects/{apid}/validate", json={"artifact_seq": a_art["artifact_seq"]},
    ).json()["status"] == "installable"
    assert client.post(
        f"/api/domain-projects/{apid}/reviews",
        json={"artifact_seq": a_art["artifact_seq"], "decision": "approve", "comment": "ok"},
    ).status_code == 200
    before = client.get(f"/api/domain-projects/{apid}").json()
    assert before["status"] == "approved"
    before_packet = json.dumps(before["task_packet"], sort_keys=True, ensure_ascii=False)
    before_planned = len([x for x in before["timeline"] if x["action"] == "project.planned"])
    blocked = client.post(f"/api/domain-projects/{apid}/plan", json={"reason": "不应执行"})
    assert blocked.status_code == 409, blocked.text
    assert blocked.json()["detail"]["code"] == "TASK_PACKET_STATE_CONFLICT"
    assert "不能重生成任务包" in blocked.json()["detail"]["message"]
    after = client.get(f"/api/domain-projects/{apid}").json()
    assert after["status"] == "approved"
    assert json.dumps(after["task_packet"], sort_keys=True, ensure_ascii=False) == before_packet
    assert len([x for x in after["timeline"] if x["action"] == "project.planned"]) == before_planned

    # 4) archived → 409，状态保持 archived
    archived_project = _create_project(client, "归档项目", brief={"goal": "验证归档后拒绝"})
    xid = archived_project["id"]
    assert client.post(f"/api/domain-projects/{xid}/plan", json={}).status_code == 200
    assert client.post(f"/api/domain-projects/{xid}/archive").status_code == 200
    archived_before = client.get(f"/api/domain-projects/{xid}").json()
    archived_blocked = client.post(f"/api/domain-projects/{xid}/plan", json={"reason": "不应执行"})
    assert archived_blocked.status_code == 409, archived_blocked.text
    assert archived_blocked.json()["detail"]["code"] == "TASK_PACKET_STATE_CONFLICT"
    archived_after = client.get(f"/api/domain-projects/{xid}").json()
    assert archived_after["status"] == "archived"
    assert json.dumps(archived_after["task_packet"], sort_keys=True, ensure_ascii=False) == json.dumps(
        archived_before["task_packet"], sort_keys=True, ensure_ascii=False,
    )

    # 5) active → 409，不回退为 planned
    active_project = _create_project(client, "激活项目", brief={"goal": "验证激活后拒绝"})
    act_id = active_project["id"]
    assert client.post(
        f"/api/domain-projects/{act_id}/plan", json={"package_name": "demo_active"},
    ).status_code == 200
    _release_pipeline(client, act_id, _zip_package("demo_active", "0.1.0"), "1.0.0")
    assert client.post(f"/api/domain-projects/{act_id}/releases/1.0.0/install").status_code == 200
    activated = client.post(f"/api/domain-projects/{act_id}/releases/1.0.0/activate")
    assert activated.status_code == 200, activated.text
    active_before = client.get(f"/api/domain-projects/{act_id}").json()
    assert active_before["status"] == "active"
    active_blocked = client.post(f"/api/domain-projects/{act_id}/plan", json={"reason": "不应执行"})
    assert active_blocked.status_code == 409, active_blocked.text
    assert active_blocked.json()["detail"]["code"] == "TASK_PACKET_STATE_CONFLICT"
    active_after = client.get(f"/api/domain-projects/{act_id}").json()
    assert active_after["status"] == "active"
    assert json.dumps(active_after["task_packet"], sort_keys=True, ensure_ascii=False) == json.dumps(
        active_before["task_packet"], sort_keys=True, ensure_ascii=False,
    )


def test_project_install_release_rollback_update_lifecycle(isolated_api):
    client = isolated_api.client
    project = _create_project(client, "演示包项目", brief={"goal": "验证安装闭环"})
    pid = project["id"]

    # plan / task packet
    planned = client.post(f"/api/domain-projects/{pid}/plan", json={"package_name": "demo_center", "dev_agent": "coder-1"})
    assert planned.status_code == 200, planned.text
    packet = planned.json()["task_packet"]
    assert packet["template"] == "_minimal" and "markdown" in packet and "P0 只做契约校验" in packet["markdown"]

    # 不校验 / 未批准不能直接发布或安装
    artifact = _upload(client, pid, _zip_package("demo_center", "0.1.0", marker="v1"), key="v1")
    seq = artifact["artifact_seq"]
    assert "package_zip" not in artifact and artifact["artifact_seq"] == 1
    bad_release = client.post(f"/api/domain-projects/{pid}/releases", json={"version": "1.0.0", "artifact_seq": seq})
    assert bad_release.status_code == 400

    # 幂等键重复提交返回同一 artifact
    replay = _upload(client, pid, _zip_package("demo_center", "0.1.0", marker="v1"), key="v1")
    assert replay["artifact_seq"] == seq and replay.get("idempotent_replay") is True

    validation = client.post(f"/api/domain-projects/{pid}/validate", json={"artifact_seq": seq})
    assert validation.status_code == 200
    v = validation.json()
    assert v["status"] == "installable" and v["ok"] is True
    assert v["content_id"] == v["content_id"] and v["checksum"]

    review = client.post(f"/api/domain-projects/{pid}/reviews", json={"artifact_seq": seq, "decision": "approve", "comment": "通过"})
    assert review.status_code == 200
    release = client.post(f"/api/domain-projects/{pid}/releases", json={"version": "1.0.0", "artifact_seq": seq})
    assert release.status_code == 200, release.text
    assert release.json()["domain"] == "demo_center"

    # 同项目同版本冲突
    conflict = client.post(f"/api/domain-projects/{pid}/releases", json={"version": "1.0.0", "artifact_seq": seq})
    assert conflict.status_code == 409

    # #689：install 只记账，不动 domains/ 与 backup/health/mcp_sync
    installed = client.post(f"/api/domain-projects/{pid}/releases/1.0.0/install")
    assert installed.status_code == 200, installed.text
    result = installed.json()
    assert result["recorded"] is True and result["activated"] is False
    assert result["release_version"] == "1.0.0" and result["install_record_id"]
    assert "backup_id" not in result and "health" not in result and "mcp_sync" not in result
    assert result["checksum"] and result["content_id"].startswith("sha256:")
    assert result["submitted_by"] == "local-admin" and result["installed_by"] == "local-admin"
    assert result["validated_by"] == "local-admin" and result["approved_by"] == "local-admin"
    assert "demo_center" not in client.get("/api/domains").json()["installed"]
    assert not (isolated_api.root / "demo_center").exists()
    # 同 release 重复 install 幂等返回同一 install_record_id
    again = client.post(f"/api/domain-projects/{pid}/releases/1.0.0/install")
    assert again.status_code == 200
    assert again.json()["idempotent"] is True
    assert again.json()["install_record_id"] == result["install_record_id"]

    activated = client.post(f"/api/domain-projects/{pid}/releases/1.0.0/activate")
    assert activated.status_code == 200, activated.text
    act = activated.json()
    assert act["release_version"] == "1.0.0" and "backup_id" in act
    assert "health" in act and "mcp_sync" in act
    assert act["activate_record_id"]
    assert "demo_center" in client.get("/api/domains").json()["installed"]
    assert client.get("/api/domains/demo_center").json()["identity"]["owner_project_id"] == pid
    packages = client.get("/api/packages").json()["packages"]
    assert any(p["name"] == "demo_center" and p["owner_project_id"] == pid and p["current_release"] == "1.0.0" for p in packages)
    assert client.get("/api/packages/demo_center").status_code == 200

    # 1.1.0 上传 → 安装 → 回滚上一 release 1.0.0（不依赖 backup，package.zip 仍在）
    _release_pipeline(client, pid, _zip_package("demo_center", "1.1.0", marker="v2"), "1.1.0")
    rec11 = client.post("/api/domain-projects/{}/releases/1.1.0/install".format(pid))
    assert rec11.status_code == 200, rec11.text
    assert "backup_id" not in rec11.json()
    upd = client.post("/api/domain-projects/{}/releases/1.1.0/activate".format(pid))
    assert upd.status_code == 200, upd.text
    assert upd.json()["release_version"] == "1.1.0"
    assert upd.json()["backup_id"]
    rolled = client.post("/api/domains/demo_center/rollback", json={})
    assert rolled.status_code == 200, rolled.text
    assert rolled.json()["release_version"] == "1.0.0"
    assert (isolated_api.root / "demo_center").is_dir()
    # release 引用的 package.zip 保留
    detail = client.get(f"/api/domain-projects/{pid}").json()
    assert detail["releases"][0]["package_zip_exists"] is True

    # #683：update 必须引用已存在 release；不可只传新版本号
    bad_update = client.post("/api/domains/demo_center/update", json={"version": "9.9.9"})
    assert bad_update.status_code == 404
    no_version = client.post("/api/domains/demo_center/update", json={})
    assert no_version.status_code == 400
    good_update = client.post("/api/domains/demo_center/update", json={"project_id": pid, "version": "1.1.0"})
    assert good_update.status_code == 200 and good_update.json()["release_version"] == "1.1.0"

    # #683：弃用 / 撤回后不能新安装，但已安装版本可回滚
    revoke = client.post(f"/api/domain-projects/{pid}/releases/1.1.0/revoke", json={"reason": "有缺陷"})
    assert revoke.status_code == 200
    blocked = client.post(f"/api/domain-projects/{pid}/releases/1.1.0/install")
    assert blocked.status_code == 409
    # 撤回不阻止已安装版本回滚：先回上一版 1.0.0，再指定回滚到已撤回的 1.1.0
    prev = client.post("/api/domains/demo_center/rollback", json={})
    assert prev.status_code == 200 and prev.json()["release_version"] == "1.0.0"
    rolled_back = client.post("/api/domains/demo_center/rollback", json={"target_version": "1.1.0"})
    assert rolled_back.status_code == 200, rolled_back.text
    assert rolled_back.json()["release_version"] == "1.1.0"
    # 任意版本回滚 + 版本对比
    diff = client.get(f"/api/domain-projects/{pid}/releases/diff", params={"old": "1.0.0", "new": "1.1.0"})
    assert diff.status_code == 200 and diff.json()["any_change"] is True

    # 审计四字段与 install records 字段齐全
    audit = client.get("/api/domains/demo_center/audit").json()
    actions = {entry["action"] for entry in audit["entries"]}
    assert any("install" in a or "rollback" in a for a in actions)
    records = client.get(f"/api/domain-projects/{pid}").json()["install_records"]
    assert records
    for field in ("submitted_by", "validated_by", "approved_by", "installed_by", "version", "checksum"):
        assert field in records[0]

    # 当前生效领域禁止直接卸载；先切回 agent_task 再验证
    assert client.post("/api/domains/agent_task/activate").status_code == 200
    active_uninstall = client.delete("/api/domains/agent_task", params={"confirm": "agent_task"})
    assert active_uninstall.status_code == 409
    # #746：当前领域卸载拒绝保留可读 code + message，前端映射为切换路径
    assert active_uninstall.json()["detail"]["code"] == "DOMAIN_ACTIVE"
    assert "当前生效领域" in active_uninstall.json()["detail"]["message"]
    uninstalled = client.delete("/api/domains/demo_center", params={"confirm": "demo_center"})
    assert uninstalled.status_code == 200, uninstalled.text
    assert uninstalled.json()["backup_id"]
    assert "demo_center" not in client.get("/api/domains").json()["installed"]
    # 未安装项目才可删除；卸载后可删除
    deleted = client.delete(f"/api/domain-projects/{pid}")
    assert deleted.status_code == 200


def test_validation_fix_conflicts_and_failure_keeps_old_domain(isolated_api):
    client = isolated_api.client
    project = _create_project(client, "坏包项目")
    pid = project["id"]

    # 无 __init__.py 的 zip 提交后校验为 fix，并给出可操作 fixes
    bad_zip = io.BytesIO()
    with zipfile.ZipFile(bad_zip, "w") as zf:
        zf.writestr("readme.txt", "hello")
    artifact = _upload(client, pid, bad_zip.getvalue())
    res = client.post(f"/api/domain-projects/{pid}/validate", json={"artifact_seq": artifact["artifact_seq"]})
    assert res.status_code == 200
    report = res.json()
    assert report["status"] == "fix" and report["ok"] is False
    assert report["errors"] and report["fixes"]
    # 校验失败不能 approve
    assert client.post(
        f"/api/domain-projects/{pid}/reviews",
        json={"artifact_seq": artifact["artifact_seq"], "decision": "approve"},
    ).status_code == 400

    # 路径穿越 zip 直接拒绝
    evil = io.BytesIO()
    with zipfile.ZipFile(evil, "w") as zf:
        zf.writestr("../evil.py", "x = 1")
    reject = client.post(
        f"/api/domain-projects/{pid}/artifacts",
        files={"file": ("evil.zip", evil.getvalue(), "application/zip")},
        data={"idempotency_key": "evil"},
    )
    assert reject.status_code == 400

    # 裸装被拒绝
    bare = client.post("/api/domains/install")
    assert bare.status_code == 400

    # 同名跨项目冲突：p1 已占用 conflict_pkg，p2 发布同包名被拒（同名冲突）
    p1 = _create_project(client, "项目一")
    p2 = _create_project(client, "项目二")
    _release_pipeline(client, p1["id"], _zip_package("conflict_pkg", "0.1.0"), "1.0.0")
    a2 = _upload(client, p2["id"], _zip_package("conflict_pkg", "0.2.0"))
    assert client.post(f"/api/domain-projects/{p2['id']}/validate", json={"artifact_seq": a2["artifact_seq"]}).json()["status"] == "installable"
    client.post(f"/api/domain-projects/{p2['id']}/reviews", json={"artifact_seq": a2["artifact_seq"], "decision": "approve"})
    conflict = client.post(f"/api/domain-projects/{p2['id']}/releases", json={"version": "2.0.0"})
    assert conflict.status_code == 409
    assert "冲突" in conflict.text or "占用" in conflict.text

    # 安装失败保留旧领域：篡改 release 文件 checksum 后安装失败，已安装旧包仍在
    good = _create_project(client, "失败回滚项目")
    _release_pipeline(client, good["id"], _zip_package("safe_pkg", "0.1.0"), "1.0.0")
    ok = client.post(f"/api/domain-projects/{good['id']}/releases/1.0.0/install")
    assert ok.status_code == 200
    ok_act = client.post(f"/api/domain-projects/{good['id']}/releases/1.0.0/activate")
    assert ok_act.status_code == 200, ok_act.text
    release_file = isolated_api.root.parent  # placeholder
    proj_dir = Path(store.projects_root()) / good["id"]
    rel_path = proj_dir / "releases" / "1.0.0.json"
    rel_data = json.loads(rel_path.read_text(encoding="utf-8"))
    rel_data["checksum"] = "0" * 64
    rel_path.write_text(json.dumps(rel_data), encoding="utf-8")
    # 再发布一个 1.1.0 并篡改其 release checksum 模拟安装失败
    _release_pipeline(client, good["id"], _zip_package("safe_pkg", "1.1.0"), "1.1.0")
    rel_path2 = proj_dir / "releases" / "1.1.0.json"
    rel2 = json.loads(rel_path2.read_text(encoding="utf-8"))
    rel2["checksum"] = "f" * 64
    rel_path2.write_text(json.dumps(rel2), encoding="utf-8")
    failed = client.post(f"/api/domain-projects/{good['id']}/releases/1.1.0/install")
    assert failed.status_code == 400
    assert "safe_pkg" in client.get("/api/domains").json()["installed"]
    # 失败也写审计
    audit = client.get("/api/domains/safe_pkg/audit").json()
    assert any(item.get("result") == "failed" for item in audit["entries"])


def test_from_imported_and_workspace_operations(isolated_api):
    client = isolated_api.client
    ttl = "@prefix : <http://example.org/fromimp#> .\n@prefix owl: <http://www.w3.org/2002/07/owl#> .\n@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .\n<http://example.org/fromimp> a owl:Ontology .\n:A a owl:Class ; rdfs:label \"甲\" .\n"
    load = client.post("/api/ontology/load", files={"file": ("seed.ttl", ttl.encode("utf-8"), "text/turtle")})
    assert load.status_code == 200, load.text
    ws_id = load.json()["workspace_id"]

    workspaces = client.get("/api/ontology/workspaces").json()
    assert any(item["id"] == ws_id for item in workspaces["workspaces"])
    src = client.get(f"/api/ontology/workspaces/{ws_id}/source")
    assert src.status_code == 200 and "fromimp" in src.content.decode("utf-8")

    project = client.post(f"/api/domain-projects/from-imported/{ws_id}")
    assert project.status_code == 200, project.text
    body = project.json()
    assert body["origin"]["imported_workspace_id"] == ws_id
    assert (Path(store.projects_root()) / body["id"] / "input" / "seed.owl").is_file()

    # 删除源文件 / 删除工作区后项目仍在（副本已落项目目录）
    removed = client.delete(f"/api/ontology/workspaces/{ws_id}", params={"cascade_cq": "true"})
    assert removed.status_code == 200
    still = client.get(f"/api/domain-projects/{body['id']}")
    assert still.status_code == 200
    assert (Path(store.projects_root()) / body["id"] / "input" / "seed.owl").is_file()


def test_dual_token_permissions_and_audit(isolated_api, monkeypatch):
    client = isolated_api.client
    monkeypatch.setenv("ONTOLOGY_ADMIN_TOKEN", "admin-secret-679")
    admin = {"Authorization": "Bearer admin-secret-679"}

    # 无 token → 401；健康检查 / 状态公开
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/auth/status").json()["mode"] == "token"
    unauth = client.get("/api/domain-projects")
    assert unauth.status_code == 401
    denied_write = client.post("/api/domains/reload")
    assert denied_write.status_code == 401

    p1 = client.post("/api/domain-projects", headers=admin, json={"name": "A 项目"}).json()
    p2 = client.post("/api/domain-projects", headers=admin, json={"name": "B 项目"}).json()

    # 签发 AGENT_TOKEN：明文只返回一次，存储不落明文
    issued = client.post("/api/admin/agent-tokens", headers=admin, json={"project_id": p1["id"], "expires_in_seconds": 600})
    assert issued.status_code == 200, issued.text
    token = issued.json()["token"]
    token_id = issued.json()["token_id"]
    stored = auth.tokens_path().read_text(encoding="utf-8")
    assert token not in stored and token_id in stored

    agent = {"Authorization": f"Bearer {token}"}
    # 本项目的 get / update 7 项可回填字段 / artifact / validate 可用；goal 必须由人填写（#708）
    assert client.get(f"/api/domain-projects/{p1['id']}", headers=agent).status_code == 200
    patch = client.patch(f"/api/domain-projects/{p1['id']}", headers=agent, json={"brief": {"scope": ["智能体更新范围"]}})
    assert patch.status_code == 200
    assert patch.json()["brief"]["scope"] == ["智能体更新范围"]
    assert client.patch(f"/api/domain-projects/{p1['id']}", headers=agent, json={"brief": {"goal": "智能体越权"}}).status_code == 403
    assert client.patch(f"/api/domain-projects/{p1['id']}", headers=agent, json={"goal": "智能体越权"}).status_code == 403
    assert client.patch(f"/api/domain-projects/{p1['id']}", headers=agent, json={"package_name": "hack"}).status_code == 403
    # 跨项目访问拒绝
    assert client.get(f"/api/domain-projects/{p2['id']}", headers=agent).status_code == 403
    assert client.post(f"/api/domain-projects/{p2['id']}/validate", headers=agent, json={}).status_code == 403
    # AGENT 不能创建 / 归档 / 删除项目
    assert client.post("/api/domain-projects", headers=agent, json={"name": "x"}).status_code == 403
    assert client.post(f"/api/domain-projects/{p1['id']}/archive", headers=agent).status_code == 403
    assert client.delete(f"/api/domain-projects/{p1['id']}", headers=agent).status_code == 403
    # 关键管理动作一律 403 并写审计
    for method, path, payload in [
        ("post", "/api/domains/install", None),
        ("post", "/api/domains/agent_task/activate", None),
        ("post", "/api/domains/reload", None),
        ("post", f"/api/domain-projects/{p1['id']}/reviews", {"artifact_seq": 1, "decision": "approve"}),
        ("post", f"/api/domain-projects/{p1['id']}/releases", {"version": "1.0.0"}),
        ("post", f"/api/domain-projects/from-imported/x", None),
        ("post", f"/api/domain-projects/{p1['id']}/source/sync", None),
        ("get", "/api/packages", None),
    ]:
        r = getattr(client, method)(path, headers=agent, **({"json": payload} if payload is not None else {}))
        assert r.status_code == 403, (method, path, r.status_code, r.text)
    audit = client.get("/api/domain-projects/audit", headers=admin).json()
    denied = [e for e in audit["entries"] if e.get("action") == "auth.denied"]
    assert len(denied) >= 6

    # 吊销后立即失效
    revoked = client.delete(f"/api/admin/agent-tokens/{token_id}", headers=admin)
    assert revoked.status_code == 200
    assert client.get(f"/api/domain-projects/{p1['id']}", headers=agent).status_code == 401
    wrong = client.get("/api/domain-projects", headers={"Authorization": "Bearer wrong"})
    assert wrong.status_code == 401 and "wrong" not in wrong.text

    # 过期 token 失效
    issued2 = client.post("/api/admin/agent-tokens", headers=admin, json={"project_id": p1["id"], "expires_in_seconds": 60}).json()
    data = json.loads(auth.tokens_path().read_text(encoding="utf-8"))
    for rec in data["tokens"]:
        if rec["token_id"] == issued2["token_id"]:
            rec["expires_at"] = "2000-01-01T00:00:00+00:00"
    auth.tokens_path().write_text(json.dumps(data), encoding="utf-8")
    assert client.get(f"/api/domain-projects/{p1['id']}", headers={"Authorization": f"Bearer {issued2['token']}"}).status_code == 401

    # 远程模式缺 ADMIN_TOKEN 拒绝启动
    monkeypatch.delenv("ONTOLOGY_ADMIN_TOKEN")
    monkeypatch.setenv("ONTOLOGY_REMOTE_MODE", "1")
    with pytest.raises(RuntimeError):
        auth.ensure_startup_auth()
    monkeypatch.setenv("ONTOLOGY_ADMIN_TOKEN", "another-admin")
    assert auth.ensure_startup_auth()["mode"] == "token"


def test_mcp_four_tools_bound_to_project(isolated_api, monkeypatch):
    import base64

    monkeypatch.setenv("ONTOLOGY_ADMIN_TOKEN", "admin-mcp")
    admin = {"Authorization": "Bearer admin-mcp"}
    client = isolated_api.client
    p1 = client.post("/api/domain-projects", headers=admin, json={"name": "MCP 项目", "brief": {"goal": "用 MCP 开发"}}).json()
    p2 = client.post("/api/domain-projects", headers=admin, json={"name": "别的项目"}).json()
    client.post(f"/api/domain-projects/{p1['id']}/plan", headers=admin, json={"package_name": "mcp_pkg"})
    token = client.post("/api/admin/agent-tokens", headers=admin, json={"project_id": p1["id"], "expires_in_seconds": 600}).json()["token"]

    # 通过动态加载引入 MCP 工具模块（仓库 mcp/ 与 SDK 同名，不走 from mcp import）
    import importlib.util

    spec = importlib.util.spec_from_file_location("_mcp_domain_project_tools", ROOT / "mcp" / "domain_project_tools.py")
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)

    ctx = mod.domain_project_context(token=token)
    assert ctx["project"]["id"] == p1["id"] and ctx["task_packet"] is not None
    with pytest.raises(Exception):
        mod.domain_project_context(token="oa_agent_bad")
    # token 绑定别的项目时看不到 p2（不存在跨项目 token 工具入口）
    data = base64.b64encode(_zip_package("mcp_pkg", "0.1.0")).decode("ascii")
    art = mod.domain_project_artifact_submit(package_base64=data, idempotency_key="mcp-key-1", filename="pkg.zip", token=token)
    replay = mod.domain_project_artifact_submit(package_base64=data, idempotency_key="mcp-key-1", filename="pkg.zip", token=token)
    assert art["artifact_seq"] == replay["artifact_seq"] and replay.get("idempotent_replay") is True
    validation = mod.domain_project_validate(token=token)
    assert validation["status"] == "installable"
    status = mod.domain_project_status(token=token)
    assert status["project"]["id"] == p1["id"] and status["validation"]["status"] == "installable"
    # 工具返回值不泄漏宿主绝对路径
    assert "/Users/" not in json.dumps(status, ensure_ascii=False) and "/private/" not in json.dumps(status, ensure_ascii=False)
    # 没有 install / delete 工具名
    source = (ROOT / "mcp" / "domain_project_tools.py").read_text(encoding="utf-8")
    assert 'name="domain_install"' not in source and 'name="domain_delete"' not in source
    assert source.count('@server.tool(') == 14


def test_external_linked_source_snapshot_convert_and_safety(isolated_api, tmp_path, monkeypatch):
    client = isolated_api.client
    allowed = tmp_path / "allowed-root"
    allowed.mkdir()
    external = allowed / "customer_ops"
    external.mkdir()
    (external / "__init__.py").write_text(
        'from ontology_plugin_sdk import AdapterBase, PluginContext\n'
        'NAME = "customer_ops"\nVERSION = "0.1.0"\nPLUGIN_API = "2"\n'
        'DESCRIPTION = "external"\nONTO_FILE = "minimal.owl"\nGUIDE_FILE = "guide.json"\n'
        'CAPABILITIES = ("graph_export",)\n'
        'class A(AdapterBase):\n    NAME = NAME\n    CAPABILITIES = CAPABILITIES\n'
        '    def __init__(self, engine, config):\n        self.engine = engine\n        self.c = config\n'
        'def create_adapter_ctx(ctx):\n    return A(ctx.engine, ctx.load_domain_config(ctx.path("config.json")).config)\n',
        encoding="utf-8",
    )
    for rel in ("minimal.owl", "config.json", "guide.json"):
        shutil.copy2(MINIMAL / rel, external / rel)
    monkeypatch.setenv("ONTOLOGY_ALLOWED_SOURCE_ROOTS", str(allowed))

    project = _create_project(client, "外部来源项目")
    pid = project["id"]
    set_src = client.post(f"/api/domain-projects/{pid}/source", json={"kind": "linked", "path": str(external)})
    assert set_src.status_code == 200, set_src.text
    detail = set_src.json()
    assert detail["source"]["kind"] == "linked" and detail["source"]["has_snapshot"] is True
    assert detail["source"]["checksum"]
    assert detail["artifacts"], "同步快照后应生成 artifact 供校验/安装"
    seq = detail["artifacts"][-1]["artifact_seq"]

    # 外部目录修改未同步：提示 has_unsynced_changes，但已有快照仍可用
    (external / "minimal.owl").write_text((external / "minimal.owl").read_text(encoding="utf-8") + "\n<!-- changed -->\n", encoding="utf-8")
    after_mod = client.get(f"/api/domain-projects/{pid}").json()
    assert after_mod["source"]["has_unsynced_changes"] is True
    v = client.post(f"/api/domain-projects/{pid}/validate", json={"artifact_seq": seq})
    assert v.status_code == 200 and v.json()["status"] == "installable"

    # 源不可达：保留最后快照，同步返回可读错误，项目仍可用
    shutil.move(str(external), str(allowed / "moved_away"))
    failed_sync = client.post(f"/api/domain-projects/{pid}/source/sync")
    assert failed_sync.status_code >= 400
    still = client.get(f"/api/domain-projects/{pid}").json()
    assert still["source"]["has_snapshot"] is True and still["source"]["last_error"]
    assert client.post(f"/api/domain-projects/{pid}/validate", json={"artifact_seq": seq}).json()["status"] == "installable"

    # 转系统托管后不依赖外部路径
    convert = client.post(f"/api/domain-projects/{pid}/source/convert")
    assert convert.status_code == 200, convert.text
    converted = convert.json()
    assert converted["source"]["kind"] == "managed"
    assert (Path(store.projects_root()) / pid / "managed" / "__init__.py").is_file()
    assert client.post(f"/api/domain-projects/{pid}/source/sync").status_code == 400

    # 授权根外 / 路径穿越 / 符号链接逃逸拒绝
    outside = tmp_path / "outside"
    outside.mkdir()
    p2 = _create_project(client, "越界项目")
    r = client.post(f"/api/domain-projects/{p2['id']}/source", json={"kind": "linked", "path": str(outside)})
    assert r.status_code == 403
    r2 = client.post(f"/api/domain-projects/{p2['id']}/source", json={"kind": "linked", "path": str(allowed / ".." / "outside")})
    assert r2.status_code == 403
    link_root = allowed / "linked_evil"
    link_root.mkdir()
    (link_root / "evil").symlink_to(outside)
    r3 = client.post(f"/api/domain-projects/{p2['id']}/source", json={"kind": "linked", "path": str(link_root)})
    assert r3.status_code == 403
    # git 不接受本机文件路径
    r4 = client.post(f"/api/domain-projects/{p2['id']}/source", json={"kind": "git", "url": "file:///tmp/repo"})
    assert r4.status_code in (400, 403)


def test_external_source_agent_forbidden(isolated_api, monkeypatch, tmp_path):
    client = isolated_api.client
    monkeypatch.setenv("ONTOLOGY_ADMIN_TOKEN", "admin-ext")
    admin = {"Authorization": "Bearer admin-ext"}
    p = client.post("/api/domain-projects", headers=admin, json={"name": "外部来源权限"}).json()
    token = client.post("/api/admin/agent-tokens", headers=admin, json={"project_id": p["id"], "expires_in_seconds": 600}).json()["token"]
    agent = {"Authorization": f"Bearer {token}"}
    assert client.post(f"/api/domain-projects/{p['id']}/source", headers=agent, json={"kind": "linked", "path": str(tmp_path)}).status_code == 403
    assert client.post(f"/api/domain-projects/{p['id']}/source/sync", headers=agent).status_code == 403
    assert client.post(f"/api/domain-projects/{p['id']}/source/convert", headers=agent).status_code == 403


def test_update_accepts_uploaded_artifact_and_rejects_version_only(isolated_api):
    client = isolated_api.client
    project = _create_project(client, "上传更新项目")
    pid = project["id"]
    _release_pipeline(client, pid, _zip_package("upd_pkg", "0.1.0"), "1.0.0")
    assert client.post(f"/api/domain-projects/{pid}/releases/1.0.0/install").status_code == 200
    assert client.post(f"/api/domain-projects/{pid}/releases/1.0.0/activate").status_code == 200

    # 只传新版本号（无 release / 无 artifact）拒绝
    only_version = client.post("/api/domains/upd_pkg/update", json={"version": "9.0.0"})
    assert only_version.status_code == 404
    no_body = client.post("/api/domains/upd_pkg/update", json={})
    assert no_body.status_code == 400

    # 上传新 artifact + version 走同一 update 端点（复用既有 owner project）
    uploaded = client.post(
        "/api/domains/upd_pkg/update",
        files={"file": ("upd.zip", _zip_package("upd_pkg", "0.2.0"), "application/zip")},
        data={"version": "1.1.0"},
    )
    assert uploaded.status_code == 200, uploaded.text
    assert uploaded.json()["release_version"] == "1.1.0"
    # 已持久化在 owner project 的 releases 列表里
    releases = client.get(f"/api/domain-projects/{pid}").json()["releases"]
    assert {rel["version"] for rel in releases} >= {"1.0.0", "1.1.0"}


def test_validate_feedback_uses_project_package_name_and_specific_fixes(isolated_api):
    """#698：validate 报错不把暂存目录 extract 当包名；guide / ONTO_FILE / 宿主 import 的 fixes 按错误拆细。"""
    client = isolated_api.client
    project = _create_project(client, "contract_parse 项目", package_name="contract_parse")
    pid = project["id"]

    # R2：补了空 __init__.py 但没有 create_adapter_ctx → 报错使用项目包名，不含 'extract'
    empty_init = io.BytesIO()
    with zipfile.ZipFile(empty_init, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("__init__.py", 'NAME = "contract_parse"\n')
    art = _upload(client, pid, empty_init.getvalue(), key="r2-empty-init")
    report = client.post(f"/api/domain-projects/{pid}/validate", json={"artifact_seq": art["artifact_seq"]}).json()
    assert report["status"] == "fix"
    joined_errors = "\n".join(report["errors"])
    assert "领域包 'contract_parse' 未提供 create_adapter_ctx(ctx)" in joined_errors
    assert "领域包 'extract'" not in joined_errors
    assert any("create_adapter_ctx(ctx)" in fix for fix in report["fixes"])

    # 项目无 package_name 时用中性「领域包」，同样不出现 extract
    neutral_project = _create_project(client, "无包名项目")
    neutral_art = _upload(client, neutral_project["id"], empty_init.getvalue(), key="neutral-empty-init")
    neutral = client.post(
        f"/api/domain-projects/{neutral_project['id']}/validate",
        json={"artifact_seq": neutral_art["artifact_seq"]},
    ).json()
    neutral_errors = "\n".join(neutral["errors"])
    assert "'extract'" not in neutral_errors and "extract" not in neutral_errors.replace("create_adapter_ctx", "")
    assert "未提供 create_adapter_ctx(ctx)" in neutral_errors
    assert neutral["fixes"]

    # R4：__init__.py 有工厂但缺 guide.json → detail 精确，fixes 指向补 guide.json 与槽位参考
    missing_guide = io.BytesIO()
    with zipfile.ZipFile(missing_guide, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(MINIMAL.rglob("*")):
            if not path.is_file() or "__pycache__" in path.parts or path.name == "guide.json":
                continue
            rel = path.relative_to(MINIMAL).as_posix()
            content = path.read_text(encoding="utf-8")
            if rel == "__init__.py":
                content = content.replace('NAME = "minimal"', 'NAME = "contract_parse"')
            zf.writestr(rel, content)
    art4 = _upload(client, pid, missing_guide.getvalue(), key="r4-missing-guide")
    report4 = client.post(f"/api/domain-projects/{pid}/validate", json={"artifact_seq": art4["artifact_seq"]}).json()
    assert report4["status"] == "fix"
    errors4 = "\n".join(report4["errors"])
    assert "领域包 'contract_parse' 的说明文件不符合契约" in errors4
    assert "找不到说明文件 'guide.json'" in errors4
    fixes4 = report4["fixes"]
    assert any(
        "examples/_minimal/guide.json" in fix
        and "guide.json" in fix
        and "display_name" in fix
        and "covers" in fix
        and "not_covers" in fix
        for fix in fixes4
    )
    assert not any("按契约修正" in fix for fix in fixes4)
    assert not any("宿主模块" in fix for fix in fixes4)

    # _fixes_for_errors 分支按具体错误拆开，不再落回笼统契约泛述
    host_fixes = store._fixes_for_errors([
        "领域包 'contract_parse' 引用了宿主模块：__init__.py:3 → reasoner.engine。领域包只允许 ontology_plugin_sdk / 标准库 / rdflib"
    ])
    assert any("移除" in fix and "宿主模块" in fix for fix in host_fixes)
    assert not any("guide.json" in fix for fix in host_fixes)
    onto_fixes = store._fixes_for_errors(["领域包 'contract_parse' 的 ONTO_FILE 越界：'../../secret.owl' 解析到包外"])
    assert any("ONTO_FILE" in fix and "包内" in fix for fix in onto_fixes)
    assert not any("按契约修正" in fix for fix in onto_fixes)


def test_rules_source_multiline_task_packet_and_legacy_single_line(isolated_api):
    """#700：规则依据支持多行，任务包逐行输出；旧项目单行值保持单行输出。"""
    client = isolated_api.client

    multi = _create_project(client, "多行规则项目")
    patched = client.patch(
        f"/api/domain-projects/{multi['id']}",
        json={"brief": {"goal": "按制度建模", "rules_source": "制度 A 第 1 条\n\n制度 B 第 2 条\n"}},
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["brief"]["rules_source"] == "制度 A 第 1 条\n\n制度 B 第 2 条"
    planned = client.post(
        f"/api/domain-projects/{multi['id']}/plan",
        json={"package_name": "demo_center", "dev_agent": "coder-1"},
    )
    assert planned.status_code == 200, planned.text
    markdown = planned.json()["task_packet"]["markdown"]
    assert "- 规则来源：\n  - 制度 A 第 1 条\n  - 制度 B 第 2 条\n- 验收：" in markdown

    single = _create_project(
        client,
        "单行规则项目",
        brief={"goal": "按制度建模", "rules_source": "制度 A 第 1 条"},
    )
    planned_single = client.post(
        f"/api/domain-projects/{single['id']}/plan",
        json={"package_name": "demo_center"},
    )
    assert planned_single.status_code == 200, planned_single.text
    markdown_single = planned_single.json()["task_packet"]["markdown"]
    assert "- 规则来源：制度 A 第 1 条\n- 验收：" in markdown_single
    assert "- 规则来源：\n" not in markdown_single
