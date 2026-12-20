"""#720：领域项目包名可保存、命名规则前置、改名锁定与 STALE_ARTIFACT 可读文案。"""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

import pytest

from config import ConfigError, check_domain_name
from domain_center import store

ROOT = Path(__file__).resolve().parent.parent
MINIMAL = ROOT / "examples" / "_minimal"
BAD_NAMES = ["customer-ops", "1crm", "current", "imported", "中文包名", "Customer_Ops"]
RULE_PARTS = ("小写字母或下划线开头", "只含小写字母、数字、下划线", "不能含横线、点、空格、中文", "current / imported")


def _zip_package(name: str = "demo_pkg", version: str = "0.1.0") -> bytes:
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


def test_check_domain_name_rule_and_existing_names():
    for name in ("light_demo", "agent_task", "onto_playground", "verify_v09_tmp", "_x", "customer_ops"):
        assert check_domain_name(name) == name
    for bad in BAD_NAMES:
        with pytest.raises(ConfigError) as exc:
            check_domain_name(bad)
        for part in RULE_PARTS:
            assert part in str(exc.value)


def test_create_update_plan_reject_invalid_package_name(isolated_api):
    client = isolated_api.client
    for bad in BAD_NAMES:
        res = client.post("/api/domain-projects", json={"name": "坏包名项目", "package_name": bad})
        assert res.status_code == 400, (bad, res.text)
        body = res.json()["detail"]
        assert body["code"] == "INVALID_PACKAGE_NAME"
        assert body["message"].startswith("包名不合法：")
        for part in RULE_PARTS:
            assert part in body["message"]

    project = client.post("/api/domain-projects", json={"name": "合法项目", "package_name": "good_pkg"}).json()
    pid = project["id"]
    for bad in BAD_NAMES:
        res = client.patch(f"/api/domain-projects/{pid}", json={"package_name": bad})
        assert res.status_code == 400, (bad, res.text)
        assert res.json()["detail"]["code"] == "INVALID_PACKAGE_NAME"
        res_plan = client.post(f"/api/domain-projects/{pid}/plan", json={"package_name": bad})
        assert res_plan.status_code == 400, (bad, res_plan.text)
        assert res_plan.json()["detail"]["code"] == "INVALID_PACKAGE_NAME"
    assert client.get(f"/api/domain-projects/{pid}").json()["package_name"] == "good_pkg"


def test_package_name_save_empty_values_and_noop_no_timeline(isolated_api):
    client = isolated_api.client
    # create：空值保持 None
    empty = client.post("/api/domain-projects", json={"name": "空包名", "package_name": "   "}).json()
    assert empty["package_name"] is None
    # update：合法保存并持久化
    patched = client.patch(f"/api/domain-projects/{empty['id']}", json={"package_name": "customer_ops"})
    assert patched.status_code == 200, patched.text
    assert patched.json()["package_name"] == "customer_ops"
    assert client.get(f"/api/domain-projects/{empty['id']}").json()["package_name"] == "customer_ops"
    detail = client.get(f"/api/domain-projects/{empty['id']}").json()
    timeline = client.get(f"/api/domain-projects/{empty['id']}/timeline").json()["timeline"]
    updated = [item for item in timeline if item.get("action") == "project.updated"]
    assert updated and "package_name" in (updated[-1].get("fields") or [])
    # 空值不清空已有包名
    same = client.patch(f"/api/domain-projects/{empty['id']}", json={"package_name": "  "})
    assert same.status_code == 200 and same.json()["package_name"] == "customer_ops"
    planned = client.post(f"/api/domain-projects/{empty['id']}/plan", json={"package_name": ""})
    assert planned.status_code == 200 and planned.json()["package_name"] == "customer_ops"
    # 同值提交：不写盘、不追加时间线
    before_detail = client.get(f"/api/domain-projects/{empty['id']}").json()
    before_timeline = client.get(f"/api/domain-projects/{empty['id']}/timeline").json()["timeline"]
    noop = client.patch(f"/api/domain-projects/{empty['id']}", json={"package_name": "customer_ops"})
    assert noop.status_code == 200
    after_detail = client.get(f"/api/domain-projects/{empty['id']}").json()
    after_timeline = client.get(f"/api/domain-projects/{empty['id']}/timeline").json()["timeline"]
    assert after_detail["updated_at"] == before_detail["updated_at"] == noop.json()["updated_at"]
    assert after_timeline == before_timeline


def test_package_name_locked_after_release_or_install_activate(isolated_api):
    client = isolated_api.client
    # 有 release → 409 PACKAGE_NAME_LOCKED，包名不变；同请求其他字段仍更新
    p1 = client.post("/api/domain-projects", json={"name": "有发布项目", "package_name": "locked_pkg"}).json()
    pid = p1["id"]
    art = client.post(
        f"/api/domain-projects/{pid}/artifacts",
        files={"file": ("pkg.zip", _zip_package("locked_pkg"), "application/zip")},
        data={"idempotency_key": "k1"},
    ).json()
    assert client.post(f"/api/domain-projects/{pid}/validate", json={"artifact_seq": art["artifact_seq"]}).json()["status"] == "installable"
    assert client.post(f"/api/domain-projects/{pid}/reviews", json={"artifact_seq": art["artifact_seq"], "decision": "approve"}).status_code == 200
    assert client.post(f"/api/domain-projects/{pid}/releases", json={"version": "1.0.0", "artifact_seq": art["artifact_seq"]}).status_code == 200
    locked = client.patch(f"/api/domain-projects/{pid}", json={"package_name": "renamed_pkg", "name": "新名字"})
    assert locked.status_code == 409
    assert locked.json()["detail"]["code"] == "PACKAGE_NAME_LOCKED"
    assert "包名已锁定" in locked.json()["detail"]["message"]
    detail = client.get(f"/api/domain-projects/{pid}").json()
    assert detail["package_name"] == "locked_pkg"
    assert detail["name"] == "新名字"

    # installed_version / activated_version 任一非空同样锁定
    for field in ("installed_version", "activated_version"):
        p = client.post("/api/domain-projects", json={"name": f"有{field}", "package_name": "ver_pkg"}).json()
        directory, data = store._load_project(p["id"])
        data[field] = "1.0.0"
        store._save_project(directory, data)
        res = client.patch(f"/api/domain-projects/{p['id']}", json={"package_name": "renamed_pkg"})
        assert res.status_code == 409, (field, res.text)
        assert res.json()["detail"]["code"] == "PACKAGE_NAME_LOCKED"
        assert client.get(f"/api/domain-projects/{p['id']}").json()["package_name"] == "ver_pkg"


def test_rename_keeps_task_packet_and_artifact_files_and_validate_uses_new_name(isolated_api):
    client = isolated_api.client
    project = client.post("/api/domain-projects", json={"name": "改名项目", "package_name": "old_pkg", "brief": {"goal": "改名前"}}).json()
    pid = project["id"]
    planned = client.post(f"/api/domain-projects/{pid}/plan", json={"package_name": "old_pkg"})
    assert planned.status_code == 200
    art = client.post(
        f"/api/domain-projects/{pid}/artifacts",
        files={"file": ("pkg.zip", _zip_package("old_pkg"), "application/zip")},
        data={"idempotency_key": "rename-k"},
    ).json()
    directory = store.projects_root() / pid
    packet_before = (directory / "task_packet.json").read_bytes()
    zip_before = (directory / "artifacts" / str(art["artifact_seq"]) / "package.zip").read_bytes()
    renamed = client.patch(f"/api/domain-projects/{pid}", json={"package_name": "new_pkg"})
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["package_name"] == "new_pkg"
    # 改名不动历史任务包与产物文件
    assert (directory / "task_packet.json").read_bytes() == packet_before
    assert (directory / "artifacts" / str(art["artifact_seq"]) / "package.zip").read_bytes() == zip_before
    assert renamed.json()["task_packet"]["package_name"] == "old_pkg"
    # 后续校验按新包名作为 expected_name 比对 → 旧包名产物不通过
    validation = client.post(f"/api/domain-projects/{pid}/validate", json={"artifact_seq": art["artifact_seq"]}).json()
    assert validation["status"] == "fix"
    joined = " ".join(validation["errors"]) or " ".join(str(c.get("detail") or "") for c in validation["checks"])
    assert "new_pkg" in joined or "old_pkg" in joined


def test_stale_artifact_message_has_current_and_submitted_seq(isolated_api):
    client = isolated_api.client
    project = client.post("/api/domain-projects", json={"name": "过期审核项目"}).json()
    pid = project["id"]
    data = _zip_package("stale_pkg")
    first = client.post(
        f"/api/domain-projects/{pid}/artifacts",
        files={"file": ("a1.zip", data, "application/zip")},
        data={"idempotency_key": "s1"},
    ).json()
    second = client.post(
        f"/api/domain-projects/{pid}/artifacts",
        files={"file": ("a2.zip", data, "application/zip")},
        data={"idempotency_key": "s2"},
    ).json()
    assert second["artifact_seq"] == first["artifact_seq"] + 1
    res = client.post(
        f"/api/domain-projects/{pid}/reviews",
        json={"artifact_seq": first["artifact_seq"], "decision": "return", "comment": "旧版"},
    )
    assert res.status_code == 409
    detail = res.json()["detail"]
    assert detail["code"] == "STALE_ARTIFACT"
    assert f"当前最新是第 {second['artifact_seq']} 版" in detail["message"]
    assert f"你审核的是第 {first['artifact_seq']} 版" in detail["message"]
    assert "请刷新核对后再审核" in detail["message"]
