"""#770：已安装领域包与导入本体的整体导出 / 跨环境导入。"""

from __future__ import annotations

import io
import json
import shutil
import zipfile
from pathlib import Path

import pytest

from api import workspaces
from domains.registry import package_content_hash
from materials import store as materials_store

ROOT = Path(__file__).resolve().parent.parent


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
        encoding="utf-8",
    )


def _seed_domain_workspace(ws_root: Path, name: str, *, include_metrics: bool = True) -> dict[str, bytes]:
    """在 data/workspaces/<name>/ 写入 §4 必带业务资产，返回期望字节。"""
    directory = ws_root / name
    directory.mkdir(parents=True, exist_ok=True)
    cq_set = {
        "suite": f"{name}_bundle",
        "schema_version": 2,
        "content_version": 2,
        "cases": [
            {"id": "Q1", "cq": "有哪些可用任务？", "status": "active", "expected_type": "retrieval"},
            {"id": "Q2", "cq": "哪些任务可委派？", "status": "active", "expected_type": "derived"},
        ],
    }
    drafts = {
        "version": 1,
        "ontology_id": name,
        "updated_at": "2026-12-20T00:00:00+00:00",
        "extracts": [
            {"extract_id": "ext_0001", "status": "raw", "category": "rule", "payload": {"x": 1}, "evidence": "原文一"},
            {"extract_id": "ext_0002", "status": "reviewed", "category": "term", "payload": {"x": 2}, "evidence": "原文二"},
            {"extract_id": "ext_0003", "status": "adopted", "category": "rule", "payload": {"x": 3}, "evidence": "原文三"},
        ],
    }
    proposals = {
        "version": 1,
        "ontology_id": name,
        "updated_at": "2026-12-20T00:00:00+00:00",
        "proposals": [
            {"id": "p1", "title": "建议一", "status": "draft", "review": "pending", "events": []},
            {"id": "p2", "title": "建议二", "status": "applied", "review": "approved", "events": []},
        ],
        "requests": [
            {"id": "r1", "status": "pending"},
            {"id": "r2", "status": "done"},
        ],
    }
    files: dict[str, bytes] = {
        "cq_set.json": json.dumps(cq_set, ensure_ascii=False, indent=2).encode("utf-8"),
        "cq_prompts.json": json.dumps({"name": name, "custom": True}, ensure_ascii=False).encode("utf-8"),
        "cq_requirements.json": json.dumps(
            {"version": 1, "items": [{"id": "req1", "text": "必须可验证"}], "suppressed": []},
            ensure_ascii=False,
        ).encode("utf-8"),
        "cq_set.audit.jsonl": (
            '{"at":"2026-12-20T00:00:00+00:00","action":"create","actor":"web"}\n'
            '{"at":"2026-12-20T00:01:00+00:00","action":"update","actor":"web"}\n'
        ).encode("utf-8"),
        "extraction_drafts.json": json.dumps(drafts, ensure_ascii=False, indent=2).encode("utf-8"),
        "ontology_proposals.json": json.dumps(proposals, ensure_ascii=False, indent=2).encode("utf-8"),
        "ontology_advice_prompts.json": json.dumps({"description": "自定义建议提示"}, ensure_ascii=False).encode("utf-8"),
        "training_log.jsonl": (
            '{"event":"e1"}\n{"event":"e2"}\n{"event":"e3"}\n'
        ).encode("utf-8"),
        "ontology.audit.jsonl": '{"action":"save","actor":"web"}\n'.encode("utf-8"),
    }
    if include_metrics:
        files["metrics.jsonl"] = '{"metric":1}\n{"metric":2}\n'.encode("utf-8")
    files["runs/r1.json"] = b'{"round":"r1","passed":2,"total":2}\n'
    files["runs/r2.json"] = b'{"round":"r2","passed":1,"total":2}\n'
    files["cq_ci/cq_test.json"] = b'{"suite":"ci"}\n'
    for rel, data in files.items():
        target = directory / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    return files


def _extract_zip(data: bytes) -> tuple[dict, dict[str, bytes]]:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        names = zf.namelist()
        manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
        files = {name: zf.read(name) for name in names if not name.endswith("/")}
    return manifest, files


def _rebuild_zip(files: dict[str, bytes], manifest: dict) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name in sorted(files):
            if name == "manifest.json":
                continue
            zf.writestr(name, files[name])
        zf.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
    return buf.getvalue()


def _update_single_file(files: dict[str, bytes], manifest: dict, *, section: str, rel: str, data: bytes) -> None:
    import hashlib

    files[f"{section}/{rel}"] = data
    items = manifest[section]["files"]
    for item in items:
        if item["path"] == rel:
            item["sha256"] = hashlib.sha256(data).hexdigest()
            break
    else:
        items.append({"path": rel, "sha256": hashlib.sha256(data).hexdigest()})


@pytest.fixture()
def migration_roots(tmp_path, monkeypatch):
    ws_root = tmp_path / "workspaces"
    ws_root.mkdir()
    monkeypatch.setenv("ONTOLOGY_WORKSPACES_ROOT", str(ws_root))
    return ws_root


def _install_minimal_domain(api_root: Path, name: str = "mig_demo", *, marker: str = "v1") -> Path:
    src = ROOT / "examples" / "_minimal"
    target = api_root / name
    shutil.copytree(src, target, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    init = (target / "__init__.py").read_text(encoding="utf-8")
    init = init.replace('NAME = "minimal"', f'NAME = "{name}"')
    init = init.replace('DESCRIPTION = "', f'DESCRIPTION = "{marker} ', 1)
    (target / "__init__.py").write_text(init, encoding="utf-8")
    return target


def test_domain_bundle_export_contract_checksums_and_options(isolated_api, migration_roots):
    client = isolated_api.client
    ws_root = migration_roots
    expected = _seed_domain_workspace(ws_root, isolated_api.name)
    package_dir = isolated_api.root / isolated_api.name
    # 构造资料目录，确保 clean checkout（示例包可能没有 materials/）也能验证资料指纹与导出。
    materials_dir = package_dir / "materials"
    (materials_dir / "raw").mkdir(parents=True, exist_ok=True)
    (materials_dir / "registry.json").write_text(
        json.dumps({"version": 1, "materials": []}, ensure_ascii=False), encoding="utf-8",
    )
    (materials_dir / "raw" / "mat_0001.md").write_text("资料正文\n", encoding="utf-8")
    # 放入派生目录，确认导出排除且不影响内容身份。
    (package_dir / "releases").mkdir(exist_ok=True)
    (package_dir / "releases" / "manifest.json").write_text("{}", encoding="utf-8")
    (package_dir / "__pycache__").mkdir(exist_ok=True)
    (package_dir / "__pycache__" / "x.pyc").write_bytes(b"junk")

    res = client.get(f"/api/domains/{isolated_api.name}/export-bundle")
    assert res.status_code == 200, res.text
    assert res.headers["content-type"].startswith("application/zip")
    assert f"{isolated_api.name}-bundle-" in res.headers["content-disposition"]
    manifest, files = _extract_zip(res.content)
    assert manifest["schema_version"] == 1
    assert manifest["kind"] == "domain-bundle"
    assert manifest["package_name"] == isolated_api.name
    assert manifest["workspace"]["ontology_id"] == isolated_api.name
    assert manifest["options"] == {"include_metrics": True, "include_runs": True}
    assert "package/__init__.py" in files
    assert not any(name.startswith("package/releases/") for name in files)
    assert not any("__pycache__" in name for name in files)
    assert manifest["package"]["content_id"] == f"sha256:{package_content_hash(package_dir)}"
    assert "package/" + "materials/registry.json" in files
    assert manifest["source"]["materials_id"] == materials_store.materials_fingerprint(package_dir)
    # manifest 中每个 sha256 与实际 zip 文件字节一致。
    import hashlib

    for section in ("package", "workspace"):
        for item in manifest[section]["files"]:
            arc = f"{section}/{item['path']}"
            assert arc in files
            assert hashlib.sha256(files[arc]).hexdigest() == item["sha256"]
    # workspace 必带文件齐全
    ws_names = set(manifest["workspace"]["files"][i]["path"] for i in range(len(manifest["workspace"]["files"])))
    for required in (
        "cq_set.json", "cq_prompts.json", "cq_requirements.json", "cq_set.audit.jsonl",
        "runs/r1.json", "runs/r2.json", "cq_ci/cq_test.json", "extraction_drafts.json",
        "ontology_proposals.json", "ontology_advice_prompts.json", "training_log.jsonl",
        "metrics.jsonl", "ontology.audit.jsonl",
    ):
        assert required in ws_names
        assert files[f"workspace/{required}"] == expected[required]

    # 可选裁剪：include_metrics=false / include_runs=false，并在 options 如实记录。
    trimmed = client.get(
        f"/api/domains/{isolated_api.name}/export-bundle",
        params={"include_metrics": "false", "include_runs": "false"},
    )
    assert trimmed.status_code == 200, trimmed.text
    m2, f2 = _extract_zip(trimmed.content)
    assert m2["options"] == {"include_metrics": False, "include_runs": False}
    assert "workspace/metrics.jsonl" not in f2
    assert not any(name.startswith("workspace/runs/") for name in f2)
    assert "workspace/cq_set.json" in f2

    # 原有「导出已安装领域包 zip」通道不变（顶层即包根）。
    old_export = client.get(f"/api/domains/{isolated_api.name}/export")
    assert old_export.status_code == 200
    with zipfile.ZipFile(io.BytesIO(old_export.content)) as zf:
        assert "__init__.py" in zf.namelist()


def test_domain_bundle_import_roundtrip_order_cq_no_seed_and_overwrite(isolated_api, migration_roots, monkeypatch):
    client = isolated_api.client
    ws_root = migration_roots
    name = "mig_demo"
    pkg_dir = _install_minimal_domain(isolated_api.root, name)
    expected = _seed_domain_workspace(ws_root, name)
    # 用当前领域导出前记录导出包内容身份与资料指纹。
    exported = client.get(f"/api/domains/{name}/export-bundle", params={"include_metrics": "false"})
    assert exported.status_code == 200, exported.text
    manifest, _files = _extract_zip(exported.content)
    assert manifest["options"]["include_metrics"] is False

    # 清空目标载体（包体 + 工作区 + 安装记录），模拟空环境。
    shutil.rmtree(pkg_dir)
    installed_meta = isolated_api.root / ".installed" / f"{name}.json"
    installed_meta.unlink(missing_ok=True)
    shutil.rmtree(ws_root / name)
    assert not (ws_root / name).exists()

    imported = client.post(
        "/api/migration/import-bundle",
        files={"file": ("mig.zip", exported.content, "application/zip")},
    )
    assert imported.status_code == 200, imported.text
    report = imported.json()
    assert report["kind"] == "domain-bundle"
    assert report["package_name"] == name
    assert report["activated"] is True
    assert report["overwritten"] is False
    assert report["restored_files"] >= len(manifest["package"]["files"])
    assert report["not_included"] == ["metrics.jsonl"]
    assert report["content_id"] == manifest["package"]["content_id"]
    assert report["materials_id"] == manifest["source"]["materials_id"]
    assert report["assets"]["cq_cases"] == 2
    assert report["assets"]["extraction_drafts"] == 3
    assert report["assets"]["proposals"] == 2
    # 包体与工作区资产就位，并成为当前生效领域
    assert name in client.get("/api/domains").json()["installed"]
    assert client.get("/api/domains").json()["current"] == name
    assert (pkg_dir / "__init__.py").is_file()
    for rel, data in expected.items():
        if rel == "metrics.jsonl":
            assert not (ws_root / name / rel).exists()
        else:
            assert (ws_root / name / rel).read_bytes() == data
    assert f"sha256:{package_content_hash(pkg_dir)}" == manifest["package"]["content_id"]
    assert materials_store.materials_fingerprint(pkg_dir) == manifest["source"]["materials_id"]

    # 首次访问 CQ：不重新播种覆盖 cq_set.json，也不新增 seed 审计行。
    cq_before = (ws_root / name / "cq_set.json").read_bytes()
    audit_before = (ws_root / name / "cq_set.audit.jsonl").read_bytes()
    cq_res = client.get("/api/domains/current/cq/set")
    assert cq_res.status_code == 200, cq_res.text
    assert (ws_root / name / "cq_set.json").read_bytes() == cq_before
    audit_after = (ws_root / name / "cq_set.audit.jsonl").read_bytes()
    assert audit_after == audit_before
    assert '"action": "seed"' not in audit_after.decode("utf-8") and '"action":"seed"' not in audit_after.decode("utf-8")

    # 冲突：目标已有同名包时 409 BUNDLE_CONFLICT；confirm_overwrite=true 备份后替换。
    conflict = client.post(
        "/api/migration/import-bundle",
        files={"file": ("mig.zip", exported.content, "application/zip")},
    )
    assert conflict.status_code == 409, conflict.text
    detail = conflict.json()["detail"]
    assert detail["code"] == "BUNDLE_CONFLICT"
    assert detail["fix"]
    # 改动目标工作区内容，确认覆盖后确实替换且旧目录被备份。
    (ws_root / name / "cq_set.json").write_text('{"suite":"local","cases":[]}', encoding="utf-8")
    overwritten = client.post(
        "/api/migration/import-bundle",
        data={"confirm_overwrite": "true"},
        files={"file": ("mig.zip", exported.content, "application/zip")},
    )
    assert overwritten.status_code == 200, overwritten.text
    body = overwritten.json()
    assert body["overwritten"] is True
    assert body["backup"]["package"] and Path(body["backup"]["package"]).is_dir()
    assert body["backup"]["workspace"] and Path(body["backup"]["workspace"]).is_dir()
    assert (ws_root / name / "cq_set.json").read_bytes() == expected["cq_set.json"]
    assert json.loads((Path(body["backup"]["workspace"]) / "cq_set.json").read_text(encoding="utf-8"))["suite"] == "local"


def test_domain_bundle_contract_failure_writes_no_workspace(isolated_api, migration_roots):
    client = isolated_api.client
    ws_root = migration_roots
    name = "mig_bad"
    _install_minimal_domain(isolated_api.root, name)
    _seed_domain_workspace(ws_root, name)
    exported = client.get(f"/api/domains/{name}/export-bundle")
    assert exported.status_code == 200
    manifest, files = _extract_zip(exported.content)
    # 构造契约失败但校验和自洽的包：删掉 __init__.py，重算 content_id 与文件清单。
    del files["package/__init__.py"]
    manifest["package"]["files"] = [
        item for item in manifest["package"]["files"] if item["path"] != "__init__.py"
    ]
    with zipfile.ZipFile(io.BytesIO(_rebuild_zip(files, manifest))) as zf:
        tmp_extract = ws_root.parent / "tmp_extract"
        zf.extractall(tmp_extract)
    new_content = f"sha256:{package_content_hash(tmp_extract / 'package')}"
    manifest["package"]["content_id"] = new_content
    manifest["source"]["content_id"] = new_content
    bad = _rebuild_zip(files, manifest)
    shutil.rmtree(tmp_extract)
    shutil.rmtree(ws_root / name)

    res = client.post("/api/migration/import-bundle", files={"file": ("bad.zip", bad, "application/zip")})
    assert res.status_code == 400, res.text
    detail = res.json()["detail"]
    assert detail["code"] == "BUNDLE_PACKAGE_CONTRACT_FAILED"
    assert detail["errors"] and detail["fix"]
    assert not (ws_root / name).exists()
    # 运行态零变更：原有 agent_task 仍可用。
    assert client.get("/api/domains").json()["current"] != name


def test_domain_bundle_activation_failure_rolls_back_workspace_and_package(isolated_api, migration_roots):
    client = isolated_api.client
    ws_root = migration_roots
    name = "mig_owl_bad"
    pkg_dir = _install_minimal_domain(isolated_api.root, name)
    _seed_domain_workspace(ws_root, name)
    exported = client.get(f"/api/domains/{name}/export-bundle")
    assert exported.status_code == 200, exported.text
    manifest, files = _extract_zip(exported.content)
    # 破坏包头指向的本体内容，但保持 manifest / content_id 自洽；
    # 预检通过，安装后激活引擎失败 → 必须回滚已还原的工作区与包体。
    bad_owl = b"<rdf:RDF><broken"
    _update_single_file(files, manifest, section="package", rel="minimal.owl", data=bad_owl)
    with zipfile.ZipFile(io.BytesIO(_rebuild_zip(files, manifest))) as zf:
        tmp_extract = ws_root.parent / "tmp_extract_owl"
        zf.extractall(tmp_extract)
    new_content = f"sha256:{package_content_hash(tmp_extract / 'package')}"
    manifest["package"]["content_id"] = new_content
    manifest["source"]["content_id"] = new_content
    bad = _rebuild_zip(files, manifest)
    shutil.rmtree(tmp_extract)

    shutil.rmtree(pkg_dir)
    (isolated_api.root / ".installed" / f"{name}.json").unlink(missing_ok=True)
    shutil.rmtree(ws_root / name)
    before_current = client.get("/api/domains").json()["current"]

    res = client.post("/api/migration/import-bundle", files={"file": ("bad-owl.zip", bad, "application/zip")})
    assert res.status_code == 400, res.text
    assert res.json()["detail"]["code"] == "BUNDLE_PACKAGE_CONTRACT_FAILED"
    assert not (ws_root / name).exists()
    assert not (isolated_api.root / name).exists()
    assert not (isolated_api.root / ".installed" / f"{name}.json").exists()
    assert client.get("/api/domains").json()["current"] == before_current


def test_imported_workspace_export_and_import_roundtrip(isolated_api, migration_roots, restore_engine):
    client = isolated_api.client
    ws_root = migration_roots
    owl = (
        '@prefix : <http://example.org/mig#> .\n'
        '@prefix owl: <http://www.w3.org/2002/07/owl#> .\n'
        ':A a owl:Class .\n'
    )
    loaded = client.post(
        "/api/ontology/load",
        files={"file": ("seed.ttl", owl.encode("utf-8"), "text/turtle")},
    )
    assert loaded.status_code == 200, loaded.text
    ws_id = loaded.json()["workspace_id"]
    directory = ws_root / ws_id
    # 无 cq_set 的源工作区（如 8ec75...）也能导出，不凭空生成空文件。
    before_listing = client.get("/api/ontology/workspaces").json()
    first_meta = (directory / "meta.json").read_bytes()
    first_source = (directory / "source.owl").read_bytes()
    exported_min = client.get(f"/api/ontology/workspaces/{ws_id}/export-bundle")
    assert exported_min.status_code == 200, exported_min.text
    assert f"-bundle-" in exported_min.headers["content-disposition"]
    m_min, f_min = _extract_zip(exported_min.content)
    assert m_min["kind"] == "imported-workspace-bundle"
    assert m_min["workspace_id"] == ws_id
    assert m_min["workspace"]["ontology_id"] == ws_id
    assert "workspace/source.owl" in f_min and "workspace/meta.json" in f_min
    assert "workspace/cq_set.json" not in f_min
    assert not any(name.startswith("package/") for name in f_min)
    assert not any(name in {"workspace/_current.json", "workspace/_mcp_sessions.json"} for name in f_min)
    assert not any("materials" in name for name in f_min)

    # 逐步积累的业务资产（含 session_graph 与本体审计）与 CQ 集。
    cq_set = {
        "suite": "ws_suite",
        "schema_version": 2,
        "content_version": 2,
        "cases": [{"id": "Q1", "cq": "问题一", "status": "active"}, {"id": "Q2", "cq": "问题二", "status": "active"}],
    }
    artifacts = {
        "cq_set.json": json.dumps(cq_set, ensure_ascii=False, indent=2).encode("utf-8"),
        "cq_prompts.json": b'{"name":"ws_custom"}',
        "cq_requirements.json": '{"version":1,"items":[{"id":"r1","text":"要求"}],"suppressed":[]}'.encode("utf-8"),
        "cq_set.audit.jsonl": b'{"action":"create"}\n{"action":"update"}\n',
        "ontology_proposals.json": b'{"proposals":[{"id":"p1","status":"draft"}]}',
        "ontology_advice_prompts.json": b'{"description":"advice"}',
        "extraction_drafts.json": b'{"extracts":[{"extract_id":"e1","status":"raw"}]}',
        "training_log.jsonl": b'{"event":"e1"}\n{"event":"e2"}\n',
        "ontology.audit.jsonl": b'{"action":"save"}\n',
        "session_graph.audit.jsonl": b'{"action":"write"}\n',
        "metrics.jsonl": b'{"metric":1}\n',
        "runs/r1.json": b'{"passed":1}\n',
        "cq_ci/cq_test.json": b'{"ci":true}\n',
    }
    for rel, data in artifacts.items():
        target = directory / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)

    exported = client.get(f"/api/ontology/workspaces/{ws_id}/export-bundle")
    assert exported.status_code == 200, exported.text
    manifest, files = _extract_zip(exported.content)
    assert manifest["content_hash"] == json.loads(first_meta)["content_hash"]
    assert files["workspace/source.owl"] == first_source
    assert files["workspace/meta.json"] == first_meta
    for rel in artifacts:
        assert files[f"workspace/{rel}"] == artifacts[rel]

    # 清理源工作区（仅删源文件后仍保留 meta，不满足完整包要求；走全删），再导入。
    removed = client.delete(f"/api/ontology/workspaces/{ws_id}", params={"cascade_cq": "true"})
    assert removed.status_code == 200, removed.text
    assert workspaces.get_current() is None
    assert not (ws_root / ws_id).exists()

    imported = client.post(
        "/api/migration/import-bundle",
        files={"file": ("ws.zip", exported.content, "application/zip")},
    )
    assert imported.status_code == 200, imported.text
    report = imported.json()
    assert report["kind"] == "imported-workspace-bundle"
    assert report["workspace_id"] == ws_id
    assert report["activated"] is False
    assert report["current_workspace_changed"] is False
    assert report["assets"]["cq_cases"] == 2
    assert report["assets"]["extraction_drafts"] == 1
    assert report["assets"]["proposals"] == 1
    assert report["assets"]["training_log_lines"] == 2
    assert report["assets"]["metrics_lines"] == 1
    assert report["assets"]["runs"] == 1
    # 不自动切换当前工作区
    assert workspaces.get_current() is None
    assert (directory / "source.owl").read_bytes() == first_source
    assert (directory / "meta.json").read_bytes() == first_meta
    for rel, data in artifacts.items():
        assert (directory / rel).read_bytes() == data
    listing = client.get("/api/ontology/workspaces").json()
    assert any(item["id"] == ws_id for item in listing["workspaces"])
    assert listing["current"] is None
    # 列表中其它既有工作区不受影响
    assert before_listing["workspaces"]

    # 同 id 冲突 -> 409，confirm_overwrite 覆盖并备份。
    conflict = client.post(
        "/api/migration/import-bundle",
        files={"file": ("ws.zip", exported.content, "application/zip")},
    )
    assert conflict.status_code == 409
    assert conflict.json()["detail"]["code"] == "BUNDLE_CONFLICT"
    (directory / "cq_set.json").write_bytes(b'{"suite":"changed","cases":[]}')
    overwritten = client.post(
        "/api/migration/import-bundle",
        data={"confirm_overwrite": "true"},
        files={"file": ("ws.zip", exported.content, "application/zip")},
    )
    assert overwritten.status_code == 200, overwritten.text
    assert overwritten.json()["overwritten"] is True
    backup = Path(overwritten.json()["backup"]["workspace"])
    assert backup.is_dir()
    assert json.loads((backup / "cq_set.json").read_text(encoding="utf-8"))["suite"] == "changed"
    assert (directory / "cq_set.json").read_bytes() == artifacts["cq_set.json"]

    # 可选裁剪在导入报告里如实显示「未包含」。
    trimmed = client.get(
        f"/api/ontology/workspaces/{ws_id}/export-bundle",
        params={"include_metrics": "false", "include_runs": "false"},
    )
    assert trimmed.status_code == 200
    _, f_trimmed = _extract_zip(trimmed.content)
    assert "workspace/metrics.jsonl" not in f_trimmed
    assert not any(name.startswith("workspace/runs/") for name in f_trimmed)
    client.delete(f"/api/ontology/workspaces/{ws_id}", params={"cascade_cq": "true"})
    reimport_trimmed = client.post(
        "/api/migration/import-bundle",
        files={"file": ("trimmed.zip", trimmed.content, "application/zip")},
    )
    assert reimport_trimmed.status_code == 200, reimport_trimmed.text
    assert reimport_trimmed.json()["not_included"] == ["metrics.jsonl", "runs/"]
    assert reimport_trimmed.json()["assets"]["metrics_lines"] == 0
    assert reimport_trimmed.json()["assets"]["runs"] == 0
    # 导出时的裁剪不生成空文件
    assert not (directory / "metrics.jsonl").exists()


def test_import_rejects_tamper_traversal_symlink_oversize_and_bad_meta(isolated_api, migration_roots, monkeypatch):
    client = isolated_api.client
    name = isolated_api.name
    _seed_domain_workspace(migration_roots, name)
    exported = client.get(f"/api/domains/{name}/export-bundle")
    assert exported.status_code == 200
    manifest, files = _extract_zip(exported.content)

    # 1) 篡改任一文件字节 -> BUNDLE_CHECKSUM_MISMATCH
    tampered_files = dict(files)
    tampered_files["workspace/cq_set.json"] = b'{"tampered":true}'
    res = client.post(
        "/api/migration/import-bundle",
        files={"file": ("tampered.zip", _rebuild_zip(tampered_files, manifest), "application/zip")},
    )
    assert res.status_code == 400
    assert res.json()["detail"]["code"] == "BUNDLE_CHECKSUM_MISMATCH"

    # 2) 路径穿越 -> BUNDLE_UNSAFE
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json", json.dumps(manifest))
        zf.writestr("../evil.txt", "x")
    res = client.post("/api/migration/import-bundle", files={"file": ("t.zip", buf.getvalue(), "application/zip")})
    assert res.status_code == 400
    assert res.json()["detail"]["code"] == "BUNDLE_UNSAFE"

    # 3) 符号链接 -> BUNDLE_UNSAFE
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json", json.dumps(manifest))
        info = zipfile.ZipInfo("workspace/link")
        info.external_attr = (0o120777 << 16)
        zf.writestr(info, "/etc/passwd")
    res = client.post("/api/migration/import-bundle", files={"file": ("link.zip", buf.getvalue(), "application/zip")})
    assert res.status_code == 400
    assert res.json()["detail"]["code"] == "BUNDLE_UNSAFE"

    # 4) 超限 -> BUNDLE_UNSAFE（临时调小解压上限，避免构造 150MB 数据）
    import domain_center.store as dc_store

    original_limit = dc_store._MAX_UNCOMPRESSED
    monkeypatch.setattr(dc_store, "_MAX_UNCOMPRESSED", 10)
    res = client.post("/api/migration/import-bundle", files={"file": ("big.zip", exported.content, "application/zip")})
    assert res.status_code == 400
    assert res.json()["detail"]["code"] == "BUNDLE_UNSAFE"
    monkeypatch.setattr(dc_store, "_MAX_UNCOMPRESSED", original_limit)

    # 5) schema_version 不兼容 -> BUNDLE_SCHEMA_INVALID
    bad_version = dict(manifest)
    bad_version["schema_version"] = 999
    res = client.post(
        "/api/migration/import-bundle",
        files={"file": ("v.zip", _rebuild_zip(files, bad_version), "application/zip")},
    )
    assert res.status_code == 400
    assert res.json()["detail"]["code"] == "BUNDLE_SCHEMA_INVALID"
    assert "版本不兼容" in res.json()["detail"]["message"]

    # 6) 导入本体 meta.json 与本体哈希不符 -> BUNDLE_META_INVALID
    owl = '@prefix : <http://example.org/bad#> .\n@prefix owl: <http://www.w3.org/2002/07/owl#> .\n:A a owl:Class .\n'
    load = client.post("/api/ontology/load", files={"file": ("seed.ttl", owl.encode("utf-8"), "text/turtle")})
    ws_id = load.json()["workspace_id"]
    ws_export = client.get(f"/api/ontology/workspaces/{ws_id}/export-bundle")
    ws_manifest, ws_files = _extract_zip(ws_export.content)
    meta = json.loads(ws_files["workspace/meta.json"])
    meta["current_content_hash"] = "sha256:" + "0" * 64
    _update_single_file(
        ws_files, ws_manifest, section="workspace", rel="meta.json",
        data=json.dumps(meta, ensure_ascii=False, indent=2).encode("utf-8"),
    )
    client.delete(f"/api/ontology/workspaces/{ws_id}", params={"cascade_cq": "true"})
    res = client.post(
        "/api/migration/import-bundle",
        files={"file": ("bad-meta.zip", _rebuild_zip(ws_files, ws_manifest), "application/zip")},
    )
    assert res.status_code == 400
    assert res.json()["detail"]["code"] == "BUNDLE_META_INVALID"
    assert not (migration_roots / ws_id).exists()


def test_bundle_endpoints_admin_only(isolated_api, migration_roots, monkeypatch):
    client = isolated_api.client
    name = isolated_api.name
    _seed_domain_workspace(migration_roots, name)
    exported = client.get(f"/api/domains/{name}/export-bundle")
    assert exported.status_code == 200
    # 导入本体导出路径也需要 ADMIN
    owl = '@prefix : <http://example.org/admin#> .\n@prefix owl: <http://www.w3.org/2002/07/owl#> .\n:A a owl:Class .\n'
    load = client.post("/api/ontology/load", files={"file": ("seed.ttl", owl.encode("utf-8"), "text/turtle")})
    ws_id = load.json()["workspace_id"]
    ws_export = client.get(f"/api/ontology/workspaces/{ws_id}/export-bundle")
    assert ws_export.status_code == 200

    monkeypatch.setenv("ONTOLOGY_ADMIN_TOKEN", "admin-770")
    admin = {"Authorization": "Bearer admin-770"}
    assert client.get(f"/api/domains/{name}/export-bundle").status_code == 401
    project = client.post("/api/domain-projects", headers=admin, json={"name": "迁移权限"}).json()
    token = client.post(
        "/api/admin/agent-tokens", headers=admin,
        json={"project_id": project["id"], "expires_in_seconds": 600},
    ).json()["token"]
    agent = {"Authorization": f"Bearer {token}"}
    for method, url, kwargs in [
        ("get", f"/api/domains/{name}/export-bundle", {}),
        ("get", f"/api/ontology/workspaces/{ws_id}/export-bundle", {}),
        ("post", "/api/migration/import-bundle", {"files": {"file": ("x.zip", b"zip", "application/zip")}}),
    ]:
        res = getattr(client, method)(url, headers=agent, **kwargs)
        assert res.status_code == 403, (method, url, res.status_code, res.text)
    # 管理员 token 可正常导出
    ok = client.get(f"/api/domains/{name}/export-bundle", headers=admin)
    assert ok.status_code == 200
    # 审计记录成功动作
    audit = client.get("/api/domain-projects/audit", headers=admin).json()
    actions = [entry.get("action") for entry in audit["entries"]]
    assert "domain.export_bundle" in actions
    assert "workspace.export_bundle" in actions


def test_imported_workspace_bundle_not_dedup_by_hash(isolated_api, migration_roots, restore_engine):
    """不触发 find_by_hash 复用：同内容不同 id 的导入包仍按原 id 还原。"""
    client = isolated_api.client
    ws_root = migration_roots
    owl = '@prefix : <http://example.org/dedup#> .\n@prefix owl: <http://www.w3.org/2002/07/owl#> .\n:A a owl:Class .\n'
    load = client.post("/api/ontology/load", files={"file": ("seed.ttl", owl.encode("utf-8"), "text/turtle")})
    assert load.status_code == 200
    ws_id = load.json()["workspace_id"]
    exported = client.get(f"/api/ontology/workspaces/{ws_id}/export-bundle")
    manifest, files = _extract_zip(exported.content)
    new_id = "abc123def456"
    manifest["workspace_id"] = new_id
    manifest["workspace"]["ontology_id"] = new_id
    meta = json.loads(files["workspace/meta.json"])
    meta["id"] = new_id
    _update_single_file(
        files, manifest, section="workspace", rel="meta.json",
        data=json.dumps(meta, ensure_ascii=False, indent=2).encode("utf-8"),
    )
    # 保留原工作区（同内容已存在），导入不同 id 的包不应被 find_by_hash 合并。
    res = client.post(
        "/api/migration/import-bundle",
        files={"file": ("dedup.zip", _rebuild_zip(files, manifest), "application/zip")},
    )
    assert res.status_code == 200, res.text
    report = res.json()
    assert report["workspace_id"] == new_id
    assert (ws_root / new_id / "source.owl").is_file()
    ids = {item["id"] for item in client.get("/api/ontology/workspaces").json()["workspaces"]}
    assert {ws_id, new_id} <= ids


def test_existing_export_channels_unchanged(isolated_api, migration_roots):
    """既有导出 / 源文件下载 / 导入接口结构不变（不破坏既有能力）。"""
    client = isolated_api.client
    name = isolated_api.name
    _seed_domain_workspace(migration_roots, name)
    old_zip = client.get(f"/api/domains/{name}/export")
    assert old_zip.status_code == 200
    with zipfile.ZipFile(io.BytesIO(old_zip.content)) as zf:
        assert "manifest.json" not in zf.namelist()
        assert "__init__.py" in zf.namelist()
    # 导出知识接口仍可用（格式参数校验未受影响）
    spec = client.get("/openapi.json").json()
    assert "/api/ontology/export" in spec["paths"]
    assert "/api/domains/{name}/export" in spec["paths"]
    assert "/api/ontology/workspaces/{workspace_id}/source" in spec["paths"]
