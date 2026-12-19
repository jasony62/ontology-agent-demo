"""#686 DomainProject 资料快照与发布链路（input/materials → artifact → release → install）。"""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

from domain_center import materials as project_materials
from domain_center import store
from materials import store as material_store

ROOT = Path(__file__).resolve().parent.parent
MINIMAL = ROOT / "examples" / "_minimal"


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


def _zip_package(name: str = "mat_pkg", version: str = "0.1.0", marker: str = "") -> bytes:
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


def _create_project(client, name: str = "资料项目", brief: dict | None = None) -> dict:
    res = client.post("/api/domain-projects", json={"name": name, "brief": brief or {"goal": "资料驱动建模"}})
    assert res.status_code == 200, res.text
    return res.json()


def _upload_project_material(client, pid: str, filename: str, data: bytes, tags: str = ""):
    return client.post(
        f"/api/domain-projects/{pid}/materials",
        files={"file": (filename, data, "application/octet-stream")},
        data={"tags": tags},
    )


def _approve_artifact(client, pid: str, data: bytes, *, evidence: list | None = None, key: str | None = None) -> dict:
    import uuid
    form = {"idempotency_key": key or f"k-{uuid.uuid4().hex}"}
    if evidence is not None:
        form["evidence"] = json.dumps(evidence, ensure_ascii=False)
    res = client.post(
        f"/api/domain-projects/{pid}/artifacts",
        files={"file": ("pkg.zip", data, "application/zip")},
        data=form,
    )
    assert res.status_code == 200, res.text
    art = res.json()
    v = client.post(f"/api/domain-projects/{pid}/validate", json={"artifact_seq": art["artifact_seq"]})
    assert v.status_code == 200, v.text
    return {"artifact": art, "validation": v.json()}


def _rewrite_zip(zip_path: Path, *, drop: str | None = None, replace: dict[str, bytes] | None = None) -> None:
    with zipfile.ZipFile(zip_path) as zf:
        items = {info.filename: zf.read(info) for info in zf.infolist() if not info.is_dir()}
    if drop:
        items.pop(drop, None)
    for name, content in (replace or {}).items():
        items[name] = content
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, content in sorted(items.items()):
            zf.writestr(name, content)


def test_project_materials_from_domain_snapshot_survives_source_delete_and_agent_readonly(isolated_api, monkeypatch):
    client = isolated_api.client
    r1 = client.post(
        "/api/domains/current/materials",
        files={"file": ("制度说明.docx", _docx_bytes("制度说明：超过 500 元需审批。"), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
        data={"tags": "制度,审批"},
    )
    assert r1.status_code == 200, r1.text
    r2 = client.post(
        "/api/domains/current/materials",
        files={"file": ("术语.txt", "智能体：可执行任务的实体。".encode("utf-8"), "text/plain")},
        data={"tags": "术语"},
    )
    assert r2.status_code == 200, r2.text
    mid1 = r1.json()["material"]["file_id"]
    mid2 = r2.json()["material"]["file_id"]

    project = _create_project(client, "从领域引用资料")
    pid = project["id"]
    copied = client.post(f"/api/domain-projects/{pid}/materials/from-domain", json={
        "domain": "agent_task", "material_ids": [mid1, mid2],
    })
    assert copied.status_code == 200, copied.text
    body = copied.json()
    assert body["project_id"] == pid and body["count"] == 2 and body["materials_id"].startswith("sha256:")

    project_dir = Path(store.projects_root()) / pid
    manifest_path = project_dir / "input" / "materials" / "manifest.json"
    assert manifest_path.is_file()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["materials_id"] == body["materials_id"]
    project_ids = [m["material_id"] for m in manifest["materials"]]
    assert len(project_ids) == 2 and all(pid_.startswith("mat_") for pid_ in project_ids)
    assert [m["origin"]["source_material_id"] for m in manifest["materials"]] == [mid1, mid2]
    for entry in manifest["materials"]:
        assert entry["origin"]["kind"] == "domain" and entry["origin"]["domain"] == "agent_task"
        assert entry["snapshot_path"].startswith("input/materials/raw/")
        assert (project_dir / entry["snapshot_path"]).is_file()
        assert entry["sha256"] and entry["filename"]
    project_mid1 = project_ids[0]

    listing = client.get(f"/api/domain-projects/{pid}/materials").json()
    assert listing["project_id"] == pid and listing["count"] == 2
    detail = client.get(f"/api/domain-projects/{pid}/materials/{project_mid1}")
    assert detail.status_code == 200 and detail.json()["material"]["material_id"] == project_mid1
    content = client.get(f"/api/domain-projects/{pid}/materials/{project_mid1}/content")
    assert content.status_code == 200 and "超过 500 元需审批" in content.json()["content"]
    assert content.json()["project_id"] == pid

    # 删除源领域资料后项目资料仍可读
    for mid in (mid1, mid2):
        assert client.delete(f"/api/domains/current/materials/{mid}").status_code == 200
    assert client.get(f"/api/domain-projects/{pid}/materials/{project_mid1}/content").json()["content"]
    assert client.get(f"/api/domain-projects/{pid}/materials").json()["count"] == 2

    # AGENT_TOKEN：只读可访问项目资料；上传 / 从领域复制 / 删除 403
    monkeypatch.setenv("ONTOLOGY_ADMIN_TOKEN", "admin-m686")
    admin = {"Authorization": "Bearer admin-m686"}
    token = client.post("/api/admin/agent-tokens", headers=admin, json={
        "project_id": pid, "expires_in_seconds": 600,
    }).json()["token"]
    agent = {"Authorization": f"Bearer {token}"}
    assert client.get(f"/api/domain-projects/{pid}/materials", headers=agent).status_code == 200
    assert client.get(f"/api/domain-projects/{pid}/materials/{project_mid1}/content", headers=agent).status_code == 200
    assert client.post(
        f"/api/domain-projects/{pid}/materials", headers=agent,
        files={"file": ("x.txt", b"x", "text/plain")},
    ).status_code == 403
    assert client.delete(f"/api/domain-projects/{pid}/materials/{project_mid1}", headers=agent).status_code == 403
    assert client.post(
        f"/api/domain-projects/{pid}/materials/from-domain", headers=agent,
        json={"domain": "agent_task", "material_ids": [mid1]},
    ).status_code == 403
    monkeypatch.delenv("ONTOLOGY_ADMIN_TOKEN")
    monkeypatch.delenv("ONTOLOGY_ADMIN_TOKEN", raising=False)


def test_project_docx_upload_brief_task_packet_and_evidence_constraints(isolated_api):
    client = isolated_api.client
    project = _create_project(client, "资料引用项目")
    pid = project["id"]
    uploaded = _upload_project_material(client, pid, "制度说明.docx", _docx_bytes("制度说明：审批阈值 500 元。"), tags="制度")
    assert uploaded.status_code == 200, uploaded.text
    material = uploaded.json()["material"]
    mid = material["material_id"]
    assert material["material_id"] == "mat_0001"
    assert material["origin"]["kind"] == "upload"
    assert material["convert_status"] == "converted"
    assert uploaded.json()["project_id"] == pid

    second = _upload_project_material(client, pid, "补充.txt", "补充资料".encode("utf-8"))
    mid2 = second.json()["material"]["material_id"]

    # brief 预留 materials[] / materials_policy
    patch = client.patch(f"/api/domain-projects/{pid}", json={
        "brief": {
            "materials": [mid],
            "materials_policy": {"require_citations": True, "allow_supplement": False},
        },
    })
    assert patch.status_code == 200, patch.text
    brief = patch.json()["brief"]
    assert brief["materials"] == [mid]
    assert brief["materials_policy"] == {"require_citations": True, "allow_supplement": False}

    planned = client.post(f"/api/domain-projects/{pid}/plan", json={"package_name": "evidence_pkg"})
    assert planned.status_code == 200, planned.text
    packet = planned.json()["task_packet"]
    assert packet["materials_policy"] == {"require_citations": True, "allow_supplement": False}
    assert packet["evidence_schema"]["kind"] == "material"
    assert packet["materials"][0]["material_id"] == mid
    assert packet["materials"][0]["order"] == 1
    assert packet["materials"][0]["referenced_in_brief"] is True
    assert packet["materials"][1]["referenced_in_brief"] is False
    assert "建模结论必须能追溯到资料" in packet["markdown"]
    assert "materials_policy" not in packet["evidence_schema"]

    # 项目详情含 materials 清单
    detail = client.get(f"/api/domain-projects/{pid}").json()
    assert detail["materials"]["count"] == 2 and detail["materials"]["materials_id"]

    built = _approve_artifact(client, pid, _zip_package("evidence_pkg", "0.1.0"))
    seq = built["artifact"]["artifact_seq"]
    assert built["validation"]["status"] == "installable"
    assert built["validation"]["materials_id"] == detail["materials"]["materials_id"]
    assert built["validation"]["materials_count"] == 2

    # 人工审核：require_citations=true 时 approve 必须带证据；sha256 不一致拒绝
    no_evidence = client.post(f"/api/domain-projects/{pid}/reviews", json={
        "artifact_seq": seq, "decision": "approve", "comment": "无证据",
    })
    assert no_evidence.status_code == 400 and "证据" in no_evidence.text
    bad_sha = client.post(f"/api/domain-projects/{pid}/reviews", json={
        "artifact_seq": seq, "decision": "approve", "comment": "坏 sha",
        "evidence": [{
            "kind": "material", "material_id": mid, "sha256": "0" * 64,
            "locator": "第 1 段", "quote": "制度说明",
        }],
    })
    assert bad_sha.status_code == 400 and "sha256" in bad_sha.text
    # allow_supplement=false：brief 之外的资料不能作为证据
    supplement = client.post(f"/api/domain-projects/{pid}/reviews", json={
        "artifact_seq": seq, "decision": "approve", "comment": "补充资料",
        "evidence": [{
            "kind": "material", "material_id": mid2, "sha256": second.json()["material"]["sha256"],
            "locator": "第 1 段", "quote": "补充资料",
        }],
    })
    assert supplement.status_code == 400 and "不允许补充" in supplement.text
    # 非 kind=material 拒绝
    wrong_kind = client.post(f"/api/domain-projects/{pid}/reviews", json={
        "artifact_seq": seq, "decision": "approve", "comment": "kind 错",
        "evidence": [{"kind": "url", "material_id": mid, "sha256": material["sha256"], "locator": "x", "quote": "y"}],
    })
    assert wrong_kind.status_code == 400 and "kind" in wrong_kind.text
    # 合法证据：approve 成功并入库，可从证据定位到项目资料正文
    valid_evidence = [{
        "kind": "material",
        "material_id": mid,
        "sha256": material["sha256"],
        "locator": "第 1 段 / 表 1",
        "quote": "制度说明：审批阈值 500 元。",
    }]
    approved = client.post(f"/api/domain-projects/{pid}/reviews", json={
        "artifact_seq": seq, "decision": "approve", "comment": "证据齐全",
        "evidence": valid_evidence,
    })
    assert approved.status_code == 200, approved.text
    review = approved.json()
    assert review["evidence"] == valid_evidence
    refreshed = client.get(f"/api/domain-projects/{pid}").json()
    assert refreshed["reviews"][0]["evidence"][0]["material_id"] == mid
    assert client.get(f"/api/domain-projects/{pid}/materials/{mid}/content").status_code == 200

    # 提交 artifact 时也可携带 evidence（审核未显式传时沿用）
    artifact_ev = _approve_artifact(client, pid, _zip_package("evidence_pkg", "0.2.0"), evidence=valid_evidence)
    assert artifact_ev["artifact"]["evidence"] == valid_evidence
    review2 = client.post(f"/api/domain-projects/{pid}/reviews", json={
        "artifact_seq": artifact_ev["artifact"]["artifact_seq"], "decision": "approve", "comment": "沿用产物证据",
    })
    assert review2.status_code == 200, review2.text
    assert review2.json()["evidence"] == valid_evidence


def test_artifact_materials_release_install_rollback_and_runtime_only(isolated_api):
    client = isolated_api.client
    project = _create_project(client, "发布资料项目")
    pid = project["id"]
    first = _upload_project_material(client, pid, "制度说明.docx", _docx_bytes("版本一制度"), tags="制度")
    assert first.status_code == 200
    mid1 = first.json()["material"]["material_id"]

    built = _approve_artifact(client, pid, _zip_package("materials_pkg", "0.1.0"), key="v1")
    art = built["artifact"]
    validation = built["validation"]
    seq = art["artifact_seq"]
    materials_id_1 = validation["materials_id"]
    assert validation["status"] == "installable", validation
    assert materials_id_1 and validation["materials_count"] == 1

    project_dir = Path(store.projects_root()) / pid
    zip_path = project_dir / "artifacts" / str(seq) / "package.zip"
    with zipfile.ZipFile(zip_path) as zf:
        names = set(zf.namelist())
        assert "materials/registry.json" in names
        assert "materials_manifest.json" in names
        assert any(name.startswith("materials/raw/") for name in names)
        pkg_manifest = json.loads(zf.read("materials_manifest.json"))
        assert pkg_manifest["materials_id"] == materials_id_1
        assert pkg_manifest["materials"][0]["snapshot_path"].startswith("materials/raw/")

    approve = client.post(f"/api/domain-projects/{pid}/reviews", json={
        "artifact_seq": seq, "decision": "approve", "comment": "v1 ok",
    })
    assert approve.status_code == 200, approve.text
    release_1 = client.post(f"/api/domain-projects/{pid}/releases", json={"version": "1.0.0", "artifact_seq": seq})
    assert release_1.status_code == 200, release_1.text
    assert release_1.json()["materials_id"] == materials_id_1

    installed = client.post(f"/api/domain-projects/{pid}/releases/1.0.0/install")
    assert installed.status_code == 200, installed.text
    assert installed.json()["recorded"] is True and "backup_id" not in installed.json()
    assert not (isolated_api.root / "materials_pkg").exists()
    activated = client.post(f"/api/domain-projects/{pid}/releases/1.0.0/activate")
    assert activated.status_code == 200, activated.text
    info1 = activated.json()
    assert info1["materials_count"] == 1
    assert info1["materials_id"] == materials_id_1
    pkg_dir = isolated_api.root / "materials_pkg"
    assert (pkg_dir / "materials" / "registry.json").is_file()
    assert list((pkg_dir / "materials" / "raw").glob("mat_0001.*"))
    # 首装记录 / 导出都保留资料
    record = json.loads((isolated_api.root / ".installed" / "materials_pkg.json").read_text(encoding="utf-8"))
    assert record["materials_count"] == 1 and record["materials_id"] == materials_id_1
    exported = client.get("/api/domains/materials_pkg/export")
    assert exported.status_code == 200
    with zipfile.ZipFile(io.BytesIO(exported.content)) as zf:
        assert "materials/registry.json" in zf.namelist()

    # 领域包详情「资料」区：materials_id / 文件数 / 来源项目 / 固化状态
    domain_detail = client.get("/api/domains/materials_pkg").json()
    mat_section = domain_detail["materials"]
    assert mat_section["materials_id"] == materials_id_1
    assert mat_section["release_materials_id"] == materials_id_1
    assert mat_section["count"] == 1
    assert mat_section["source_project_id"] == pid
    assert mat_section["solidified"] is True and mat_section["runtime_only"] is False

    # 运行态新增资料：标记 runtime-only，旧 release materials_id 不变
    runtime_added = material_store.add_material(pkg_dir, "runtime.txt", b"runtime only", tags=["运行态"])
    assert runtime_added["material"]["file_id"]
    runtime_detail = client.get("/api/domains/materials_pkg").json()["materials"]
    assert runtime_detail["runtime_only"] is True and runtime_detail["solidified"] is False
    assert runtime_detail["release_materials_id"] == materials_id_1
    old_release = json.loads((project_dir / "releases" / "1.0.0.json").read_text(encoding="utf-8"))
    assert old_release["materials_id"] == materials_id_1

    # 项目新增第二份资料 → 新 artifact（系统注入两份）→ 新 release 才更新 materials_id
    second = _upload_project_material(client, pid, "术语.txt", "术语：智能体。".encode("utf-8"))
    assert second.status_code == 200
    built2 = _approve_artifact(client, pid, _zip_package("materials_pkg", "0.2.0", marker="v2"), key="v2")
    assert built2["validation"]["status"] == "installable", built2["validation"]
    materials_id_2 = built2["validation"]["materials_id"]
    assert materials_id_2 and materials_id_2 != materials_id_1
    seq2 = built2["artifact"]["artifact_seq"]
    assert client.post(f"/api/domain-projects/{pid}/reviews", json={
        "artifact_seq": seq2, "decision": "approve", "comment": "v2 ok",
    }).status_code == 200
    release_2 = client.post(f"/api/domain-projects/{pid}/releases", json={"version": "1.1.0", "artifact_seq": seq2})
    assert release_2.status_code == 200, release_2.text
    assert release_2.json()["materials_id"] == materials_id_2
    assert client.post(f"/api/domain-projects/{pid}/releases/1.1.0/install").status_code == 200
    installed2 = client.post(f"/api/domain-projects/{pid}/releases/1.1.0/activate")
    assert installed2.status_code == 200, installed2.text
    assert installed2.json()["materials_count"] == 2
    assert installed2.json()["materials_id"] == materials_id_2

    # 回滚 1.0.0：按 release 恢复资料（只 1 份），不保留 1.1.0 / 运行态资料
    rolled = client.post("/api/domains/materials_pkg/rollback", json={"target_version": "1.0.0"})
    assert rolled.status_code == 200, rolled.text
    assert rolled.json()["materials_id"] == materials_id_1
    assert rolled.json()["materials_count"] == 1
    installed_raw = sorted(p.name for p in (pkg_dir / "materials" / "raw").glob("*"))
    assert len(installed_raw) == 1
    assert not any(name.startswith("mat_0002") for name in installed_raw)
    # 旧 release 记录 materials_id 不变
    assert json.loads((project_dir / "releases" / "1.0.0.json").read_text(encoding="utf-8"))["materials_id"] == materials_id_1


def test_tampered_materials_and_missing_manifest_fail_validation_old_domain_alive(isolated_api):
    client = isolated_api.client
    project = _create_project(client, "篡改校验项目")
    pid = project["id"]
    assert _upload_project_material(client, pid, "制度说明.docx", _docx_bytes("原始制度")).status_code == 200

    built = _approve_artifact(client, pid, _zip_package("tamper_pkg", "0.1.0"), key="t1")
    seq = built["artifact"]["artifact_seq"]
    assert built["validation"]["status"] == "installable"
    project_dir = Path(store.projects_root()) / pid
    zip_path = project_dir / "artifacts" / str(seq) / "package.zip"

    # 先装好旧领域（同一项目），篡改 artifact 后校验失败且旧领域继续服务
    assert client.post(f"/api/domain-projects/{pid}/reviews", json={
        "artifact_seq": seq, "decision": "approve", "comment": "ok",
    }).status_code == 200
    assert client.post(f"/api/domain-projects/{pid}/releases", json={"version": "1.0.0"}).status_code == 200
    assert client.post(f"/api/domain-projects/{pid}/releases/1.0.0/install").status_code == 200
    assert client.post(f"/api/domain-projects/{pid}/releases/1.0.0/activate").status_code == 200

    # 篡改包内资料：替换 raw 文件内容（校验 sha256 / materials_id）
    with zipfile.ZipFile(zip_path) as zf:
        raw_name = next(n for n in zf.namelist() if n.startswith("materials/raw/"))
    _rewrite_zip(zip_path, replace={raw_name: b"tampered content"})
    tampered = client.post(f"/api/domain-projects/{pid}/validate", json={"artifact_seq": seq})
    assert tampered.status_code == 200
    report = tampered.json()
    assert report["status"] == "fix"
    joined = "；".join(report["errors"])
    assert "sha256" in joined or "materials_id" in joined or "资料" in joined
    assert "tamper_pkg" in client.get("/api/domains").json()["installed"]
    assert client.get("/api/health").status_code == 200

    # 删掉清单文件（重新生成一个干净 artifact 后删除 materials_manifest.json）
    built2 = _approve_artifact(client, pid, _zip_package("tamper_pkg", "0.2.0", marker="v2"), key="t2")
    seq2 = built2["artifact"]["artifact_seq"]
    assert built2["validation"]["status"] == "installable"
    zip2 = project_dir / "artifacts" / str(seq2) / "package.zip"
    _rewrite_zip(zip2, drop="materials_manifest.json")
    missing = client.post(f"/api/domain-projects/{pid}/validate", json={"artifact_seq": seq2}).json()
    assert missing["status"] == "fix"
    assert any("materials_manifest.json" in item or "资料快照" in item for item in missing["errors"])
    assert "tamper_pkg" in client.get("/api/domains").json()["installed"]

    # 单元：清单每个文件存在 / 无重复 / 无孤立文件 / 路径穿越拒绝
    with zipfile.ZipFile(zip2) as zf:
        zf.extractall(project_dir / "debug_extract")
    extract_root = project_dir / "debug_extract"
    # 缺 manifest 已由上面的 missing 覆盖；这里直接构造更细的单测
    unit_dir = project_dir / "unit_pkg"
    (unit_dir / "materials" / "raw").mkdir(parents=True)
    (unit_dir / "materials" / "raw" / "mat_0001.txt").write_text("one", encoding="utf-8")
    import hashlib

    sha = hashlib.sha256(b"one").hexdigest()
    manifest = {
        "materials_id": None,
        "materials": [{
            "material_id": "mat_0001", "filename": "one.txt", "sha256": sha,
            "snapshot_path": "materials/raw/mat_0001.txt", "tags": [],
        }],
    }
    # 重复 material_id
    dup = json.loads(json.dumps(manifest))
    dup["materials"].append(dict(dup["materials"][0]))
    (unit_dir / "materials_manifest.json").write_text(json.dumps(dup), encoding="utf-8")
    res = project_materials.validate_package_materials(unit_dir)
    assert not res["ok"] and any("重复" in e for e in res["errors"])
    # 孤立文件
    (unit_dir / "materials" / "raw" / "mat_0002.txt").write_text("orphan", encoding="utf-8")
    (unit_dir / "materials_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    res = project_materials.validate_package_materials(unit_dir)
    assert not res["ok"] and any("孤立文件" in e for e in res["errors"])
    # 路径穿越
    traversal = json.loads(json.dumps(manifest))
    traversal["materials"][0]["snapshot_path"] = "../outside.txt"
    (unit_dir / "materials_manifest.json").write_text(json.dumps(traversal), encoding="utf-8")
    res = project_materials.validate_package_materials(unit_dir)
    assert not res["ok"] and any("越界" in e or "绝对路径" in e for e in res["errors"])


def test_release_materials_id_required_when_brief_declares_materials(isolated_api):
    client = isolated_api.client
    project = _create_project(client, "brief 声明资料", brief={
        "goal": "必须引用资料",
        "materials": ["mat_0001"],
        "materials_policy": {"require_citations": True, "allow_supplement": True},
    })
    pid = project["id"]
    built = _approve_artifact(client, pid, _zip_package("brief_mat_pkg", "0.1.0"), key="bm")
    assert built["validation"]["status"] == "fix"
    assert any("资料快照" in e or "materials_id" in e for e in built["validation"]["errors"])


def test_p1_gates_and_ready_conditions_have_evidence(isolated_api):
    client = isolated_api.client
    project = _create_project(client, "Gate 项目")
    pid = project["id"]
    built = _approve_artifact(client, pid, _zip_package("gates_pkg", "0.1.0"), key="g1")
    assert built["validation"]["status"] == "installable"
    res = client.get(f"/api/domain-projects/{pid}/gates")
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["project_id"] == pid and body["artifact_seq"] == built["artifact"]["artifact_seq"]
    assert {task["task"] for task in body["tasks"]} == {"T1", "T2", "T3", "T4", "T5", "T6"}
    for task in body["tasks"]:
        assert task["result"] in {"pass", "fail", "manual"}
        assert "gate" in task and "evidence" in task
    summary = body["summary"]
    assert summary["pass"] + summary["fail"] + summary["manual"] == 6
    assert body["ready"] is False  # 当前 artifact 尚未审核 / 创建 release
    keys = [item["key"] for item in body["ready_conditions"]]
    assert keys == ["contract_validation", "materials_snapshot", "artifact_approved", "release_created", "gates"]
    for cond in body["ready_conditions"]:
        assert isinstance(cond["ok"], bool) and isinstance(cond["evidence"], (dict, list))
    # 人工确认阶段：approve + release 后对应条件变为 ok，证据同步
    assert client.post(f"/api/domain-projects/{pid}/reviews", json={
        "artifact_seq": body["artifact_seq"], "decision": "approve", "comment": "ok",
    }).status_code == 200
    assert client.post(f"/api/domain-projects/{pid}/releases", json={"version": "1.0.0"}).status_code == 200
    again = client.get(f"/api/domain-projects/{pid}/gates").json()
    cond_map = {item["key"]: item for item in again["ready_conditions"]}
    assert cond_map["artifact_approved"]["ok"] is True
    assert cond_map["release_created"]["ok"] is True
    assert cond_map["release_created"]["evidence"]["version"] == "1.0.0"
    assert cond_map["contract_validation"]["evidence"]["artifact_seq"] == body["artifact_seq"]
