"""#756：全局审计服务端分页、包名过滤、去重与持续增长清单。"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient

import api.main as M
from domain_center import store


def _write_audit(entries: list[dict]) -> None:
    path = store.audit_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(item, ensure_ascii=False) + "\n" for item in entries),
        encoding="utf-8",
    )


def _ts(index: int) -> str:
    base = datetime(2026, 12, 20, 0, 0, 0, tzinfo=timezone.utc)
    return (base + timedelta(seconds=index)).isoformat()


def test_global_audit_server_pagination_and_package_filter(monkeypatch):
    client = TestClient(M.app)
    entries = [
        {
            "id": f"aud_{index}",
            "timestamp": _ts(index),
            "action": "test.action",
            "package": "pkg_a" if index % 2 == 0 else "pkg_b",
            "version": "1.0.0",
            "actor": "admin",
            "result": "ok",
        }
        for index in range(450)
    ]
    _write_audit(entries)

    # 默认每页 20 条，总数 450（23 页）；按时间倒序，首屏只返回一页
    first = client.get("/api/domain-projects/audit").json()
    assert set(first) == {"entries", "total", "limit", "offset"}
    assert first["total"] == 450 and first["limit"] == 20 and first["offset"] == 0
    assert len(first["entries"]) == 20
    assert first["entries"][0]["id"] == "aud_449"
    assert first["entries"][-1]["id"] == "aud_430"
    assert (first["total"] + first["limit"] - 1) // first["limit"] == 23

    # 超过 400 条的旧记录仍可翻到，不截断；末页 10 条，越界返回空页
    old = client.get("/api/domain-projects/audit?limit=20&offset=440").json()
    assert old["total"] == 450 and len(old["entries"]) == 10
    assert old["entries"][0]["id"] == "aud_9"
    assert old["entries"][-1]["id"] == "aud_0"
    beyond = client.get("/api/domain-projects/audit?limit=20&offset=450").json()
    assert beyond["entries"] == [] and beyond["total"] == 450

    # 翻页连续：第 2 页与第 1 页不重复，顺序连续
    second = client.get("/api/domain-projects/audit?limit=20&offset=20").json()
    first_ids = {item["id"] for item in first["entries"]}
    second_ids = {item["id"] for item in second["entries"]}
    assert not (first_ids & second_ids)
    assert second["entries"][0]["id"] == "aud_429"

    # 按包名过滤：总数与条目同步收窄，翻页递推到末页
    filtered = client.get("/api/domain-projects/audit?package=pkg_a&limit=200").json()
    assert filtered["total"] == 225
    assert len(filtered["entries"]) == 200
    assert all(item["package"] == "pkg_a" for item in filtered["entries"])
    assert filtered["entries"][0]["id"] == "aud_448"
    filtered_page2 = client.get("/api/domain-projects/audit?package=pkg_a&limit=20&offset=200").json()
    assert filtered_page2["total"] == 225 and len(filtered_page2["entries"]) == 20
    assert filtered_page2["entries"][0]["id"] == "aud_48"
    filtered_last = client.get("/api/domain-projects/audit?package=pkg_a&limit=20&offset=220").json()
    assert filtered_last["total"] == 225 and len(filtered_last["entries"]) == 5
    assert filtered_last["entries"][-1]["id"] == "aud_0"

    # 参数范围守卫；未知包名返回空页但保留 total=0
    assert client.get("/api/domain-projects/audit?limit=0").status_code == 422
    assert client.get("/api/domain-projects/audit?limit=201").status_code == 422
    assert client.get("/api/domain-projects/audit?offset=-1").status_code == 422
    missing = client.get("/api/domain-projects/audit?package=nope").json()
    assert missing == {"entries": [], "total": 0, "limit": 20, "offset": 0}

    # store.list_audit 本身也支持 offset（jsonl 逐行跳过前的切片口径）
    page = store.list_audit(package="pkg_a", limit=10, offset=5)
    assert [item["id"] for item in page][0] == "aud_438"
    assert len(page) == 10


def test_global_audit_merges_install_activate_records_and_dedupes():
    client = TestClient(M.app)
    project_dir = store.projects_root() / "proj_audit"
    (project_dir / "install" / "records").mkdir(parents=True)
    (project_dir / "activate" / "records").mkdir(parents=True)
    (project_dir / "project.json").write_text(
        json.dumps({"id": "proj_audit", "name": "审计项目"}, ensure_ascii=False),
        encoding="utf-8",
    )
    (project_dir / "install" / "records" / "i1.json").write_text(
        json.dumps({
            "record_id": "rec_i1",
            "action": "install",
            "result": "success",
            "name": "pkg_a",
            "version": "1.0.0",
            "project_id": "proj_audit",
            "installed_at": "2026-12-20T02:00:00+00:00",
            "installed_by": "admin",
            "checksum": "abc",
        }),
        encoding="utf-8",
    )
    (project_dir / "activate" / "records" / "a1.json").write_text(
        json.dumps({
            "record_id": "rec_a1",
            "action": "install",
            "result": "success",
            "name": "pkg_a",
            "version": "1.0.0",
            "project_id": "proj_audit",
            "activated_at": "2026-12-20T03:00:00+00:00",
            "installed_by": "admin",
            "backup_id": "bk_a1",
        }),
        encoding="utf-8",
    )
    _write_audit([
        {
            "id": "dup_1", "timestamp": "2026-12-20T01:00:00+00:00",
            "action": "project.created", "package": "pkg_b", "actor": "admin", "result": "ok",
        },
        {
            "id": "dup_1", "timestamp": "2026-12-20T01:00:00+00:00",
            "action": "project.created", "package": "pkg_b", "actor": "admin", "result": "ok",
        },
    ])

    body = client.get("/api/domain-projects/audit").json()
    assert body["total"] == 3
    ids = [item["id"] for item in body["entries"]]
    assert ids.count("dup_1") == 1
    assert set(ids) == {"dup_1", "rec_i1", "rec_a1"}
    # 时间倒序：激活记录（03:00）→ 安装记录（02:00）→ 审计（01:00）
    assert ids == ["rec_a1", "rec_i1", "dup_1"]
    by_id = {item["id"]: item for item in body["entries"]}
    assert by_id["rec_a1"]["backup_id"] == "bk_a1"
    assert by_id["rec_a1"]["action"] == "install.success"
    assert by_id["rec_a1"]["timestamp"] == "2026-12-20T03:00:00+00:00"

    only_a = client.get("/api/domain-projects/audit?package=pkg_a").json()
    assert {item["id"] for item in only_a["entries"]} == {"rec_i1", "rec_a1"}
    only_b = client.get("/api/domain-projects/audit?package=pkg_b").json()
    assert [item["id"] for item in only_b["entries"]] == ["dup_1"]
