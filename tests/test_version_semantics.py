"""#560 / #561：四个版本词的分层、声明位与安装记录。"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from rdflib import Graph, Literal, OWL, URIRef

from config.version import ontology_version
from cq import cq_store
from domains import installer

ROOT = Path(__file__).resolve().parents[1]


def test_terms_are_written_in_manual_and_skill_docs():
    files = [
        ROOT / "docs" / "manual" / "06-二次开发指南.md",
        ROOT / "skills" / "domain-dev" / "SKILL.md",
        ROOT / "skills" / "domain-authoring" / "SKILL.md",
    ]
    for path in files:
        text = path.read_text(encoding="utf-8")
        assert "发布版本" in text and "`version`" in text
        assert "内容身份" in text and "`content_id`" in text
        assert "契约版本" in text and "`PLUGIN_API`" in text
        assert "格式版本" in text and "`schema_version`" in text
        # 四者互不兼任的口径必须显式出现，避免退回「统一叫版本」。
        assert "互不兼任" in text


def _minimal_copy(tmp_path: Path, *, version: str | None) -> Path:
    src = tmp_path / "pkg"
    shutil.copytree(
        ROOT / "examples" / "_minimal", src,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    init = src / "__init__.py"
    text = init.read_text(encoding="utf-8")
    if version is None:
        text = text.replace('VERSION = "0.1.0"\n', "")
    else:
        text = text.replace('VERSION = "0.1.0"', f'VERSION = "{version}"')
    init.write_text(text, encoding="utf-8")
    return src


def test_install_record_keeps_declared_version_and_content_id(tmp_path):
    src = _minimal_copy(tmp_path, version="9.9.9")
    root = tmp_path / "domains"
    result = installer.install(src, root=root, name="minimal")
    assert result["version"] == "9.9.9"
    assert result["content_id"].startswith("sha256:")

    record = json.loads((root / ".installed" / "minimal.json").read_text(encoding="utf-8"))
    assert record["version"] == "9.9.9"
    assert record["content_id"] == result["content_id"]

    # 改一行源码：内容身份变化，声明版本不变。
    (src / "README.md").write_text("changed\n", encoding="utf-8")
    installer.install(src, root=root, name="minimal", force=True)
    changed = json.loads((root / ".installed" / "minimal.json").read_text(encoding="utf-8"))
    assert changed["content_id"] != record["content_id"]
    assert changed["version"] == "9.9.9"


def test_install_without_version_reports_undeclared(tmp_path):
    src = _minimal_copy(tmp_path, version=None)
    root = tmp_path / "domains"
    result = installer.install(src, root=root, name="minimal")
    assert result["version"] is None
    record = json.loads((root / ".installed" / "minimal.json").read_text(encoding="utf-8"))
    assert record["version"] is None
    assert record["content_id"].startswith("sha256:")


def test_cq_schema_and_content_versions_are_independent(tmp_path, monkeypatch):
    monkeypatch.setenv("ONTOLOGY_WORKSPACES_ROOT", str(tmp_path))
    saved = cq_store.save_set("ws", {
        "suite": "t", "version": 1,
        "cases": [{"id": "Q1", "cq": "问题？"}],
    })
    assert saved["schema_version"] == 1
    assert saved["content_version"] == 1

    # 只升格式版本：内容版本保持不变。
    upgraded = cq_store.save_set("ws", {
        "suite": "t", "schema_version": 2,
        "cases": saved["cases"],
    })
    assert upgraded["schema_version"] == 2
    assert upgraded["content_version"] == 1
    assert upgraded["version"] == 2

    # 显式改内容版本才动内容维度。
    touched = cq_store.save_set("ws", {
        "suite": "t", "schema_version": 2, "content_version": 7,
        "cases": upgraded["cases"],
    })
    assert touched["schema_version"] == 2
    assert touched["content_version"] == 7


def test_ontology_version_reads_release_manifest_not_mtime(tmp_path, monkeypatch):
    onto = tmp_path / "onto.owl"
    shutil.copyfile(ROOT / "examples" / "_minimal" / "minimal.owl", onto)
    from domains import release

    manifest = tmp_path / "manifest.json"
    monkeypatch.setenv("ONTOLOGY_RELEASE_MANIFEST", str(manifest))
    release.create_release(
        "1.2.3", domain="minimal", onto_path=onto,
        manifest_path_override=manifest,
    )
    assert ontology_version(Graph(), onto) == "1.2.3"

    # 内容变了但清单没记这一版：如实报未知，绝不回退 mtime。
    onto.write_text(onto.read_text(encoding="utf-8") + "\n<!-- changed -->\n", encoding="utf-8")
    assert ontology_version(Graph(), onto) == "未知"

    # 只有标注、没有清单时仍可读兼容；两者都没有还是未知。
    graph = Graph()
    graph.add((URIRef("urn:x"), OWL.versionInfo, Literal("R02-test")))
    assert ontology_version(graph, tmp_path / "missing.owl") == "R02-test"
