"""资料管理模块（#622）：资产模型、双轨转换、四面入口、生命周期与建议链。"""

from __future__ import annotations

import argparse
import importlib.util
import io
import json
import os
import shutil
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from materials import store as materials_store  # noqa: E402
from materials import transfer  # noqa: E402
from materials.store import MaterialError  # noqa: E402

import api.main as M  # noqa: E402
from cq import cq_store, training_log  # noqa: E402
from domains import installer, release  # noqa: E402
from domains.diagnostics import doctor  # noqa: E402
from domains.manager import DomainSnapshot  # noqa: E402
from domains.registry import domain_drift, package_content_hash  # noqa: E402


# ---------------------------------------------------------------- 样本文件


def _docx_bytes(text: str = "业务规则：任务必须指派给可用智能体。") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/word/document.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
            '</Types>',
        )
        zf.writestr(
            "_rels/.rels",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
            'Target="word/document.xml"/></Relationships>',
        )
        zf.writestr(
            "word/document.xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            f'<w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>',
        )
    return buf.getvalue()


def _broken_docx_bytes() -> bytes:
    """ZIP 容器合法（能过 magic bytes 嗅探），但 document.xml 不是 XML → 转换失败。"""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("[Content_Types].xml", "<Types/>")
        zf.writestr("word/document.xml", "not xml at all")
    return buf.getvalue()


def _xlsx_bytes() -> bytes:
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "规则"
    ws.append(["角色", "职责"])
    ws.append(["调度器", "分配任务"])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _pdf_bytes() -> bytes:
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 144] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length 60 >>\nstream\nBT /F1 12 Tf 20 100 Td (Business material PDF) Tj ET\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for index, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{index} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for offset in offsets[1:]:
        out += f"{offset:010d} 00000 n \n".encode()
    out += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
        f"startxref\n{xref}\n%%EOF\n"
    ).encode()
    return bytes(out)


def _mcp_tools(module_name: str, filename: str):
    spec = importlib.util.spec_from_file_location(
        module_name, os.path.join(str(ROOT), "mcp", filename),
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _FakeServer:
    def __init__(self):
        self.tools: dict[str, object] = {}

    def tool(self, description: str = ""):
        def decorator(fn):
            self.tools[fn.__name__] = fn
            return fn

        return decorator


def _materials_tools(get_context):
    server = _FakeServer()
    _mcp_tools("_materials_tools_test", "materials_tools.py").register_tools(
        server, get_context,
    )
    return server.tools


@pytest.fixture()
def material_api(isolated_api):
    """在 isolated_api 的 tmp 包上从空资料区开始。"""
    shutil.rmtree(isolated_api.package / "materials", ignore_errors=True)
    return isolated_api


def _upload(client, name: str, data: bytes, *, tags: str = "", headers=None):
    return client.post(
        "/api/domains/current/materials",
        files={"file": (name, data, "application/octet-stream")},
        data={"tags": tags},
        headers=headers or {},
    )


# ---------------------------------------------------------------- 双轨上传与读取


def test_two_track_upload_registers_all_formats_and_inline_is_verbatim(material_api):
    client = material_api.client
    pkg = material_api.package

    convert_samples = {
        "rules.docx": (_docx_bytes(), "业务规则"),
        "page.html": ("<html><body><h1>制度</h1><p>差旅审批</p></body></html>".encode(), "差旅审批"),
        "sheet.xlsx": (_xlsx_bytes(), "调度器"),
        "data.csv": ("角色,职责\n调度器,分配任务\n".encode(), "分配任务"),
        "manual.pdf": (_pdf_bytes(), "Business material PDF"),
    }
    inline_samples = {
        "note.txt": "第一行\n# 不是标题\n| a | b |\n正文 100%\n",
        "readme.md": "# 标题\n\n- 条目一\n- 条目二\n",
        "schema.sql": "-- 注释\nCREATE TABLE task (id INT, name VARCHAR(32));\n",
        "config.json": '{"name": "任务", "rules": ["a", "b"]}\n',
    }

    first_epoch = None
    for name, (payload, needle) in convert_samples.items():
        resp = _upload(client, name, payload, tags="制度,一期")
        assert resp.status_code == 200, (name, resp.text)
        body = resp.json()
        first_epoch = first_epoch or body["epoch"]
        assert body["domain"] == material_api.name
        assert body["epoch"] == first_epoch
        assert body["duplicate"] is False
        item = body["material"]
        assert item["track"] == "convert"
        assert item["convert_status"] == "converted"
        assert set(materials_store.REQUIRED_ENTRY_KEYS) <= set(item)
        assert item["format"] == name.rsplit(".", 1)[1]
        assert item["sha256"] and item["chars"] > 0
        assert item["tags"] == ["制度", "一期"]
        raw_file = pkg / "materials" / "raw" / f"{item['file_id']}.{item['ext']}"
        md_file = pkg / "materials" / "md" / f"{item['file_id']}.md"
        assert raw_file.read_bytes() == payload
        assert md_file.is_file()
        content = client.get(
            f"/api/domains/current/materials/{item['file_id']}/content",
        )
        assert content.status_code == 200, content.text
        read = content.json()
        assert read["source"] == "md" and read["domain"] == material_api.name
        assert needle in read["content"]

    for name, text in inline_samples.items():
        payload = text.encode("utf-8")
        resp = _upload(client, name, payload)
        assert resp.status_code == 200, (name, resp.text)
        body = resp.json()
        item = body["material"]
        assert item["track"] == "inline"
        assert item["convert_status"] == "native"
        assert item["chars"] == len(text)
        raw_file = pkg / "materials" / "raw" / f"{item['file_id']}.{item['ext']}"
        assert raw_file.read_bytes() == payload
        assert not (pkg / "materials" / "md" / f"{item['file_id']}.md").exists()
        content = client.get(
            f"/api/domains/current/materials/{item['file_id']}/content",
        )
        assert content.status_code == 200, content.text
        read = content.json()
        assert read["track"] == "inline"
        assert read["source"] == "raw"
        assert read["content"] == text

    listing = client.get("/api/domains/current/materials").json()
    assert listing["count"] == 9 and listing["total"] == 9
    registry = json.loads(
        (pkg / "materials" / "registry.json").read_text(encoding="utf-8")
    )
    assert len(registry["materials"]) == 9
    assert {item["file_id"] for item in registry["materials"]} == {
        f"mat_{index:04d}" for index in range(1, 10)
    }


def test_inline_read_keeps_bom_and_exact_bytes(tmp_path):
    text = "\ufeff首行\n第二行\n"
    payload = text.encode("utf-8")
    result = materials_store.add_material(tmp_path, "bom.txt", payload)
    read = materials_store.read_material(tmp_path, result["material"]["file_id"])
    assert read["content"] == payload.decode("utf-8")
    assert read["content"].startswith("\ufeff")


def test_duplicate_oversize_and_bad_files_are_rejected_structurally(material_api, monkeypatch):
    client = material_api.client
    pkg = material_api.package

    first = _upload(client, "ok.txt", "唯一内容".encode("utf-8"))
    assert first.status_code == 200
    file_id = first.json()["material"]["file_id"]

    duplicate = _upload(client, "copy.txt", "唯一内容".encode("utf-8"))
    assert duplicate.status_code == 200
    assert duplicate.json()["duplicate"] is True
    assert duplicate.json()["material"]["file_id"] == file_id
    assert client.get("/api/domains/current/materials").json()["count"] == 1

    monkeypatch.setenv("ONTOLOGY_MATERIALS_MAX_BYTES", "10")
    oversized = _upload(client, "big.txt", b"x" * 100)
    assert oversized.status_code == 400
    detail = oversized.json()["detail"]
    assert detail["code"] == "INVALID_ARGUMENT"
    assert detail["stage"] == "size"
    monkeypatch.delenv("ONTOLOGY_MATERIALS_MAX_BYTES")

    unsupported = _upload(client, "run.exe", b"MZ\x90\x00")
    assert unsupported.status_code == 400
    assert unsupported.json()["detail"]["code"] == "INVALID_ARGUMENT"
    assert unsupported.json()["detail"]["stage"] == "sniff"

    corrupt = _upload(client, "broken.docx", b"not a zip")
    assert corrupt.status_code == 400
    assert corrupt.json()["detail"]["code"] == "INVALID_ARGUMENT"
    assert corrupt.json()["detail"]["stage"] == "sniff"

    # 格式嗅探通过但转换失败：标 failed + 环节定位，不拖垮已有资料。
    failed = _upload(client, "bad.docx", _broken_docx_bytes())
    assert failed.status_code == 400
    detail = failed.json()["detail"]
    assert detail["code"] == "CONVERSION_FAILED"
    assert detail["stage"] == "docx"
    failed_id = detail["file_id"]
    failed_item = materials_store.get_material(pkg, failed_id)
    assert failed_item["convert_status"] == "failed"
    assert failed_item["convert_stage"] == "docx"
    assert failed_item["convert_error"]

    after = _upload(client, "after.txt", "后续资料仍然可传".encode("utf-8"))
    assert after.status_code == 200
    listing = client.get("/api/domains/current/materials").json()
    assert listing["total"] == 3
    assert {item["file_id"] for item in listing["materials"]} == {
        file_id, failed_id, after.json()["material"]["file_id"],
    }
    assert materials_store.get_material(pkg, file_id)["convert_status"] == "native"


# ---------------------------------------------------------------- epoch / MCP


def test_write_epoch_mismatch_returns_409_with_current_domain(material_api):
    client = material_api.client
    listing = client.get("/api/domains/current/materials").json()
    current_epoch = listing["epoch"]
    assert listing["domain"] == material_api.name
    stale = "agent_task:stale-epoch"

    upload = _upload(
        client, "stale.txt", b"stale", headers={"X-Domain-Epoch": stale},
    )
    assert upload.status_code == 409
    detail = upload.json()["detail"]
    assert detail["code"] == "EPOCH_MISMATCH"
    assert detail["domain"] == material_api.name
    assert detail["current_domain"] == material_api.name
    assert detail["current_epoch"] == current_epoch
    assert stale in detail["message"]

    ok = _upload(
        client, "fresh.txt", b"fresh", headers={"X-Domain-Epoch": current_epoch},
    )
    assert ok.status_code == 200
    file_id = ok.json()["material"]["file_id"]

    tags = client.put(
        f"/api/domains/current/materials/{file_id}/tags",
        json={"tags": ["新标签"], "epoch": stale},
    )
    assert tags.status_code == 409
    delete = client.delete(
        f"/api/domains/current/materials/{file_id}",
        params={"epoch": stale},
    )
    assert delete.status_code == 409
    convert = client.post(
        f"/api/domains/current/materials/{file_id}/convert",
        params={"epoch": stale},
    )
    assert convert.status_code == 409
    assert client.get("/api/domains/current/materials").json()["count"] == 1


def test_mcp_materials_tools_are_read_only_and_carry_domain_epoch(material_api):
    pkg = material_api.package
    snap = M.DOMAINS.snapshot()
    added = materials_store.add_material(
        pkg, "handbook.txt", "报销制度：超过 500 元需审批。".encode("utf-8"),
        tags="制度", domain_name=snap.name, actor_type="human", actor="cli",
    )
    file_id = added["material"]["file_id"]
    context = {
        "domain": snap.name,
        "epoch": snap.epoch,
        "package_dir": str(pkg),
    }
    tools = _materials_tools(lambda: context)
    assert set(tools) == {"materials_list", "materials_read", "materials_search"}

    listed = tools["materials_list"]()
    assert listed["ok"] is True
    assert listed["domain"] == snap.name and listed["epoch"] == snap.epoch
    assert listed["count"] == 1
    assert listed["materials"][0]["file_id"] == file_id

    read = tools["materials_read"](file_id)
    assert read["ok"] is True
    assert read["domain"] == snap.name and read["epoch"] == snap.epoch
    assert read["content"] == "报销制度：超过 500 元需审批。"

    found = tools["materials_search"]("报销")
    assert found["ok"] is True
    assert found["domain"] == snap.name and found["epoch"] == snap.epoch
    assert found["materials"][0]["file_id"] == file_id

    missing = tools["materials_read"]("mat_9999")
    assert missing["ok"] is False
    assert missing["error"]["code"] == "NOT_FOUND"
    assert missing["domain"] == snap.name and missing["epoch"] == snap.epoch

    # 导入态没有领域资料区：list 为空 + available=False，read/search 结构化报错。
    imported = _materials_tools(
        lambda: {"domain": "imported", "epoch": "imported", "package_dir": None}
    )
    imported_list = imported["materials_list"]()
    assert imported_list["ok"] is True and imported_list["available"] is False
    assert imported_list["domain"] == "imported" and imported_list["epoch"] == "imported"
    imported_read = imported["materials_read"]("mat_0001")
    assert imported_read["ok"] is False
    assert imported_read["error"]["code"] == "materials_unavailable"
    assert imported_read["domain"] == "imported" and imported_read["epoch"] == "imported"


# ---------------------------------------------------------------- 安装 / 漂移 / 卸载


def test_install_force_migrates_materials_and_keeps_drift_clean(tmp_path):
    src = tmp_path / "src" / "minimal"
    src.parent.mkdir()
    shutil.copytree(ROOT / "examples" / "_minimal", src)
    root = tmp_path / "domains"
    first = installer.install(src, root=root)
    target = Path(first["target"])
    assert first["materials_migrated"] is False and first["materials_count"] == 0

    payload = "差旅制度：市内交通按实际报销。\n".encode("utf-8")
    added = materials_store.add_material(
        target, "travel.txt", payload, tags="制度",
        domain_name="minimal", actor_type="human", actor="cli",
    )
    file_id = added["material"]["file_id"]

    # 资料上传不改变包内容身份，doctor drift 不应误报。
    assert package_content_hash(target) == first["checksum"]
    view = domain_drift("minimal", root=root)
    assert view["drift"] is False
    report = doctor(
        "minimal", target, root=root,
        http=lambda method, path: {"status": 0, "error": "offline"},
    )
    drift_check = next(item for item in report["checks"] if item["check"] == "drift")
    assert drift_check["ok"] == "pass"

    second = installer.install(src, root=root, force=True)
    assert second["materials_migrated"] is True
    assert second["materials_count"] == 1
    assert second["backup"] and Path(second["backup"]).is_dir()
    read = materials_store.read_material(target, file_id)
    assert read["content"] == payload.decode("utf-8")
    item = materials_store.get_material(target, file_id)
    assert item["tags"] == ["制度"]
    assert (target / "materials" / "raw" / f"{file_id}.txt").read_bytes() == payload
    assert package_content_hash(target) == second["checksum"]


def test_install_force_aborts_when_migrated_registry_is_corrupt(tmp_path):
    src = tmp_path / "src" / "minimal"
    src.parent.mkdir()
    shutil.copytree(ROOT / "examples" / "_minimal", src)
    root = tmp_path / "domains"
    first = installer.install(src, root=root)
    target = Path(first["target"])
    added = materials_store.add_material(target, "note.txt", b"keep me", domain_name="minimal")
    file_id = added["material"]["file_id"]
    registry_file = target / "materials" / "registry.json"
    registry_file.write_text("{broken", encoding="utf-8")

    with pytest.raises(installer.InstallError, match="资料迁移校验失败"):
        installer.install(src, root=root, force=True)

    # 旧 target 一字不动；资料仍原位保留。
    assert target.is_dir()
    assert registry_file.read_text(encoding="utf-8") == "{broken"
    raw = target / "materials" / "raw" / f"{file_id}.txt"
    assert raw.is_file() and raw.read_bytes() == b"keep me"


# ---------------------------------------------------------------- CLI / 卸载


def _load_ctl():
    path = ROOT / "scripts" / "ontologyctl.py"
    spec = importlib.util.spec_from_file_location("ontologyctl_materials_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def ctl(tmp_path, monkeypatch):
    from config import DomainConfig

    module = _load_ctl()
    monkeypatch.setattr(module, "PROJECT_ROOT", str(tmp_path))
    root = tmp_path / "domains"
    root.mkdir()
    shutil.copytree(
        ROOT / "examples" / "agent_task", root / "agent_task",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    settings = DomainConfig(
        root=root, default="agent_task", watch_enabled=False,
        watch_interval=0.0, sources={}, servers={},
    )
    monkeypatch.setattr(module, "_load_cfg", lambda args: settings)
    return module, root, settings


def test_cli_materials_subcommands_work_locally(ctl, tmp_path):
    module, root, _settings = ctl
    assert "materials" in module.SUBCOMMANDS
    source = tmp_path / "input.txt"
    exact = "第一行\n# 注释\n| a | b |\n"
    source.write_text(exact, encoding="utf-8")

    added = module.cmd_materials(argparse.Namespace(
        materials_action="add", file=str(source), file_opt="", tags="制度,一期",
    ))
    assert added["ok"] is True and added["channel"] == "local"
    assert added["domain"] == "agent_task"
    file_id = added["material"]["file_id"]
    assert added["material"]["convert_status"] == "native"

    listing = module.cmd_materials(argparse.Namespace(
        materials_action="list", format="", track="", tag="", status="",
    ))
    assert listing["ok"] is True and listing["count"] == 1

    read = module.cmd_materials(argparse.Namespace(
        materials_action="read", file_id=file_id, format="",
    ))
    assert read["ok"] is True and read["content"] == exact

    found = module.cmd_materials(argparse.Namespace(
        materials_action="search", query="注释", q="", query_opt="",
        limit=20, format="", track="",
    ))
    assert found["ok"] is True and found["materials"][0]["file_id"] == file_id

    csv_file = tmp_path / "table.csv"
    csv_file.write_text("角色,职责\n调度器,分配任务\n", encoding="utf-8")
    csv_added = module.cmd_materials(argparse.Namespace(
        materials_action="add", file=str(csv_file), file_opt="", tags="",
    ))
    assert csv_added["ok"] is True
    csv_id = csv_added["material"]["file_id"]
    converted = module.cmd_materials(argparse.Namespace(
        materials_action="convert", file_id=csv_id, force=True,
    ))
    assert converted["ok"] is True and converted["converted"] is True

    inline_convert = module.cmd_materials(argparse.Namespace(
        materials_action="convert", file_id=file_id, force=False,
    ))
    assert inline_convert["ok"] is False
    assert inline_convert["error_code"] == "INVALID_ARGUMENT"

    missing = module.cmd_materials(argparse.Namespace(
        materials_action="read", file_id="mat_9999", format="",
    ))
    assert missing["ok"] is False and missing["error_code"] == "NOT_FOUND"
    assert (root / "agent_task" / "materials" / "registry.json").is_file()


def test_uninstall_reports_kept_materials_and_backup_location(ctl, tmp_path):
    module, root, _settings = ctl
    other = root / "other"
    shutil.copytree(ROOT / "examples" / "_minimal", other)
    materials_store.add_material(other, "keep.txt", b"keep", tags="保留", domain_name="other")

    result = module._domain_uninstall(argparse.Namespace(name="other", force=False))
    assert result["ok"] is True
    assert result["materials_kept"] == 1
    location = Path(result["materials_location"])
    assert location == Path(result["backup"]) / "materials"
    assert (location / "registry.json").is_file()
    assert "资料" in result["note"] and str(location) in result["note"]


# ---------------------------------------------------------------- 事件 / 发布账本


def test_material_events_carry_actor(tmp_path, monkeypatch):
    monkeypatch.setenv("ONTOLOGY_WORKSPACES_ROOT", str(tmp_path / "ws"))
    domain = "materials_evt_demo"
    package = tmp_path / "pkg"
    package.mkdir()

    txt = materials_store.add_material(
        package, "a.txt", b"alpha", domain_name=domain,
        actor_type="human", actor="cli",
    )["material"]
    csv = materials_store.add_material(
        package, "b.csv", b"k,v\n1,2\n", domain_name=domain,
        actor_type="human", actor="web",
    )["material"]
    materials_store.delete_material(
        package, txt["file_id"], domain_name=domain,
        actor_type="human", actor="web",
    )
    materials_store.add_reference(
        package, csv["file_id"], "P-9001", domain_name=domain,
        actor_type="agent", actor="mcp",
    )

    ontology_id, _seed = cq_store.identity_for(domain, None)
    events = training_log.read_events(ontology_id)
    by_event: dict[str, list[dict]] = {}
    for event in events:
        by_event.setdefault(event["event"], []).append(event)
    assert len(by_event["material_added"]) == 2
    assert len(by_event["material_converted"]) == 1
    assert len(by_event["material_removed"]) == 1
    assert len(by_event["material_adopted"]) == 1
    added_by_id = {
        item["content"]["file_id"]: item for item in by_event["material_added"]
    }
    assert added_by_id[txt["file_id"]]["actor_type"] == "human"
    assert added_by_id[txt["file_id"]]["actor"] == "cli"
    assert added_by_id[csv["file_id"]]["actor"] == "web"
    converted = by_event["material_converted"][0]
    assert converted["content"]["file_id"] == csv["file_id"]
    assert converted["actor"] == "web"
    removed = by_event["material_removed"][0]
    assert removed["content"]["file_id"] == txt["file_id"]
    adopted = by_event["material_adopted"][0]
    assert adopted["content"] == {
        "file_id": csv["file_id"], "proposal_id": "P-9001", "event_id": adopted["content"]["event_id"],
    }
    assert adopted["actor_type"] == "agent" and adopted["actor"] == "mcp"


def test_release_ledger_adds_materials_id_and_normalizes_legacy(tmp_path, monkeypatch):
    root = tmp_path / "domains"
    package = root / "demo"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text('NAME = "demo"\n', encoding="utf-8")
    (package / "demo.owl").write_text(
        '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"/>\n',
        encoding="utf-8",
    )
    (package / "cq_tests.json").write_text(
        '{"schema_version": 1, "content_version": 1, "cases": []}\n', encoding="utf-8",
    )
    monkeypatch.setenv("ONTOLOGY_DOMAINS_ROOT", str(root))

    materials_store.add_material(package, "first.txt", b"one", domain_name="demo")
    first = release.create_release(
        "1.0.0", domain="demo",
        onto_path=package / "demo.owl", cq_path=package / "cq_tests.json",
    )
    assert first["materials_id"].startswith("sha256:")
    assert "materials" not in first["content_ids"]

    domain_id_before = release.domain_content_id("demo")
    materials_store.add_material(package, "second.txt", b"two", domain_name="demo")
    assert release.domain_content_id("demo") == domain_id_before
    second = release.create_release(
        "1.1.0", domain="demo",
        onto_path=package / "demo.owl", cq_path=package / "cq_tests.json",
    )
    assert second["materials_id"] != first["materials_id"]

    data = release.load_manifest(domain="demo")
    diff = release.diff_releases("1.0.0", "1.1.0", data)
    assert diff["changes"]["materials"]["changed"] is True
    assert diff["changes"]["domain"]["changed"] is False
    status = release.release_status(
        domain="demo",
        onto_path=package / "demo.owl", cq_path=package / "cq_tests.json",
    )
    assert status["materials_id"] == second["materials_id"]
    assert status["content_ids"]["materials"] == second["materials_id"]
    assert status["matches_latest"] is True

    legacy_path = tmp_path / "legacy.json"
    legacy_payload = {
        "manifest_version": 1,
        "scope": release.DOMAIN_SCOPE,
        "domain": "demo",
        "releases": [{
            "version": "0.9.0",
            "released_at": "2026-01-01T00:00:00+00:00",
            "content_ids": {"ontology": None, "cq": None, "domain": "sha256:x"},
            "note": "历史条目",
        }],
    }
    raw_legacy = json.dumps(legacy_payload, ensure_ascii=False)
    legacy_path.write_text(raw_legacy, encoding="utf-8")
    loaded = release.load_manifest(legacy_path)
    entry = loaded["releases"][0]
    assert entry["materials_id"] is None
    assert "materials_id" in entry["note"] and "历史条目" in entry["note"]
    assert legacy_path.read_text(encoding="utf-8") == raw_legacy


# ---------------------------------------------------------------- 建议链全链路


def test_advice_materials_full_chain(material_api):
    client = material_api.client
    pkg = material_api.package
    snap = M.DOMAINS.snapshot()
    context_tools = _materials_tools(lambda: {
        "domain": snap.name, "epoch": snap.epoch, "package_dir": str(pkg),
    })

    # 空资料区：上下文如实返回「暂无素材」。
    empty_context = client.get("/api/domains/current/advice/context")
    assert empty_context.status_code == 200, empty_context.text
    assert empty_context.json()["materials"]["summary"] == "暂无素材"
    assert empty_context.json()["materials"]["count"] == 0

    # ① 上传 → ② 智能体搜素材 / 读素材。
    text = "差旅报销制度：超过 500 元需部门负责人审批。"
    uploaded = _upload(client, "travel.txt", text.encode("utf-8"), tags="制度")
    assert uploaded.status_code == 200, uploaded.text
    file_id = uploaded.json()["material"]["file_id"]
    assert file_id == "mat_0001"

    found = context_tools["materials_search"]("报销")
    assert found["ok"] is True and found["materials"][0]["file_id"] == file_id
    read = context_tools["materials_read"](file_id)
    assert read["ok"] is True and read["content"] == text

    context = client.get("/api/domains/current/advice/context")
    assert context.status_code == 200, context.text
    block = context.json()["materials"]
    assert block["count"] == 1 and block["summary"] == "共 1 份素材"
    assert block["items"][0]["file_id"] == file_id
    assert "materials_search" in block["hint"]

    # ③ 智能体提交建议并引用素材（source_doc 入口）。
    advice_tools = _mcp_tools("_advice_tools_materials_test", "advice_tools.py")
    server = _FakeServer()
    advice_tools.register_tools(
        server,
        lambda: M.DOMAINS.current().engine,
        lambda: (snap.name, snap.name, []),
    )
    tools = server.tools
    diff = {"classes": [{"id": "MaterialEvidenceClass", "label": "资料依据类", "parent": "Agent"}]}
    validated = tools["ontology_advice_validate"](diff=diff, source_doc=file_id)
    assert validated["ok"] is True, validated
    assert validated["source_check"]["items"][0] == {
        "kind": "material", "ref": file_id, "note": "", "verified": True,
    }

    invalid = tools["ontology_advice_validate"](diff=diff, source_doc="mat_9999")
    assert invalid["ok"] is False
    assert invalid["source_check"]["ok"] is False

    submitted = tools["ontology_advice_submit"](
        title="按差旅制度建模审批类",
        category="axiom",
        diff=diff,
        source_doc=file_id,
        why="制度要求超过 500 元审批",
        expected="补齐审批约束",
        risk="无",
        actor="materials-demo",
    )
    assert submitted["ok"] is True, submitted
    proposal_id = submitted["proposal"]["id"]

    item = materials_store.get_material(pkg, file_id)
    assert proposal_id in item["referenced_by"]
    ontology_id, _seed = cq_store.identity_for(snap.name, None)
    events = training_log.read_events(ontology_id)
    adopted = [event for event in events if event["event"] == "material_adopted"]
    assert any(
        event["content"]["file_id"] == file_id
        and event["content"]["proposal_id"] == proposal_id
        and event["actor"] == "materials-demo"
        for event in adopted
    )

    # ④ 人工裁定（采纳写盘），详情里保留带核验标记的素材引用。
    applied = client.post(
        f"/api/domains/current/advice/{proposal_id}/disposition",
        json={"action": "approve_apply"},
    )
    assert applied.status_code == 200, applied.text
    assert applied.json()["status"] == "applied"
    detail = client.get(f"/api/domains/current/advice/{proposal_id}")
    assert detail.status_code == 200, detail.text
    proposal = detail.json()["proposal"]
    assert proposal["source"][0]["kind"] == "material"
    assert proposal["source"][0]["ref"] == file_id
    assert proposal["source"][0]["verified"] is True
    # 采纳后回链幂等：仍只登记一次。
    assert materials_store.get_material(pkg, file_id)["referenced_by"].count(proposal_id) == 1
