"""导入本体工作区（#149）：稳定身份、内容哈希去重、重启恢复依据。"""

from pathlib import Path

from api import workspaces


def test_content_hash_reuses_workspace(tmp_path, monkeypatch):
    monkeypatch.setenv("ONTOLOGY_WORKSPACES_ROOT", str(tmp_path))

    first, created = workspaces.create(b"same-content", "任务工时绩效管理本体-v0.2.rdf")
    assert created is True
    assert first["display_name"] == "任务工时绩效管理本体-v0.2"
    assert workspaces.source_path(first["id"]).read_bytes() == b"same-content"

    second, created_again = workspaces.create(b"same-content", "copy.rdf")
    assert created_again is False
    assert second["id"] == first["id"]
    # 同一内容不新建目录
    assert len([p for p in Path(tmp_path).iterdir() if p.is_dir()]) == 1


def test_content_update_keeps_identity(tmp_path, monkeypatch):
    monkeypatch.setenv("ONTOLOGY_WORKSPACES_ROOT", str(tmp_path))
    meta, _ = workspaces.create(b"v1", "onto.owl")

    updated = workspaces.update_content(meta["id"], b"v2")
    assert updated["id"] == meta["id"]
    assert updated["current_content_hash"] != updated["content_hash"]
    assert updated["content_hash_history"][0] == meta["content_hash"]
    assert workspaces.source_path(meta["id"]).read_bytes() == b"v2"


def test_current_pointer_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setenv("ONTOLOGY_WORKSPACES_ROOT", str(tmp_path))
    meta, _ = workspaces.create(b"x", "x.owl")
    assert workspaces.get_current() is None
    workspaces.set_current(meta["id"], "imported")
    assert workspaces.get_current() == {"current_id": meta["id"], "mode": "imported"}
    workspaces.clear_current()
    assert workspaces.get_current() is None


def test_remove_source_keeps_meta_and_reimport_restores_same_workspace(tmp_path, monkeypatch):
    """#726：仅删源文件后重导入同内容回到同一工作区，meta 与 CQ 工件保留。"""
    monkeypatch.setenv("ONTOLOGY_WORKSPACES_ROOT", str(tmp_path))
    meta, created = workspaces.create(b"same-bytes", "onto.owl")
    assert created is True
    wid = meta["id"]
    (workspaces.workspace_dir(wid) / "cq_set.json").write_text('{"cases":[{"id":"c1"}]}', encoding="utf-8")
    (workspaces.workspace_dir(wid) / "runs").mkdir()
    (workspaces.workspace_dir(wid) / "runs" / "r1.json").write_text("{}", encoding="utf-8")

    workspaces.remove_source(wid)
    assert not workspaces.source_path(wid).exists()
    assert workspaces.meta_path(wid).is_file()
    workspace_meta = workspaces.read_meta(wid)
    assert workspace_meta and workspace_meta["id"] == wid
    assert any(item["id"] == wid for item in workspaces.list_workspaces())

    again, created_again = workspaces.create(b"same-bytes", "onto-renamed.owl")
    assert created_again is False
    assert again["id"] == wid
    assert workspaces.source_path(wid).read_bytes() == b"same-bytes"
    assert (workspaces.workspace_dir(wid) / "cq_set.json").read_text(encoding="utf-8") == '{"cases":[{"id":"c1"}]}'
    assert (workspaces.workspace_dir(wid) / "runs" / "r1.json").is_file()


def test_cascade_remove_deletes_whole_workspace(tmp_path, monkeypatch):
    monkeypatch.setenv("ONTOLOGY_WORKSPACES_ROOT", str(tmp_path))
    meta, _ = workspaces.create(b"bytes-cascade", "x.owl")
    wid = meta["id"]
    workspaces.remove_source(wid)
    assert workspaces.meta_path(wid).is_file()
    workspaces.remove(wid)
    assert not workspaces.workspace_dir(wid).exists()
    fresh, created = workspaces.create(b"bytes-cascade", "x.owl")
    assert created is True and fresh["id"] != wid
