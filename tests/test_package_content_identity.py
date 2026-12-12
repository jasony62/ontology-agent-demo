"""#575：运行期派生物（releases/、cq_ci/）不参与内容身份，也不该触发漂移。"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from domains import installer, release
from domains.registry import (
    domain_drift,
    package_content_hash,
    package_content_id,
    tree_hash,
)

ROOT = Path(__file__).resolve().parents[1]


def _install_minimal(tmp_path, monkeypatch):
    src = tmp_path / "src" / "minimal"
    shutil.copytree(
        ROOT / "examples" / "_minimal", src,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    root = tmp_path / "domains"
    root.mkdir()
    monkeypatch.setenv("ONTOLOGY_DOMAINS_ROOT", str(root))
    installer.install(src, root=root, name="minimal")
    return root, root / "minimal"


def test_derived_writes_do_not_cause_drift(tmp_path, monkeypatch):
    """正常回流写 releases/ 与 cq_ci/ 后，drift 仍为 false，且与发布侧一致。"""
    root, pkg = _install_minimal(tmp_path, monkeypatch)
    assert domain_drift("minimal", root=root)["drift"] is False

    # 模拟 cq export-ci 与 release create 的落点。
    (pkg / "cq_ci").mkdir()
    (pkg / "cq_ci" / "cq_test.json").write_text("{}\n", encoding="utf-8")
    release.create_release(
        "0.1.0",
        domain="minimal",
        plugin_api="2",
        onto_path=pkg / "minimal.owl",
        package=pkg,
    )

    view = domain_drift("minimal", root=root)
    assert view["drift"] is False
    assert view["actual_checksum"] == package_content_hash(pkg)
    # 漂移判据与发布内容身份共用同一份排除口径。
    assert release.domain_content_id("minimal") == package_content_id(pkg)


def test_real_content_change_still_reports_drift(tmp_path, monkeypatch):
    """保护不能丢：手工改受管内容后仍报 drift=true。"""
    root, pkg = _install_minimal(tmp_path, monkeypatch)
    (pkg / "minimal.owl").write_text("<rdf:RDF/>\n<!-- tampered -->\n", encoding="utf-8")

    view = domain_drift("minimal", root=root)
    assert view["drift"] is True
    assert view["actual_checksum"] != view["checksum"]


def test_legacy_full_tree_record_ignores_derived_only_difference(tmp_path, monkeypatch):
    """旧安装记录按全量目录算时，仅派生物差异不算漂移（升级不误报）。"""
    root, pkg = _install_minimal(tmp_path, monkeypatch)
    # 先制造派生物，再把安装记录写成「全量目录哈希」——正是旧版安装器的行为。
    (pkg / "cq_ci").mkdir()
    (pkg / "cq_ci" / "cq_test.json").write_text("{}\n", encoding="utf-8")
    record_path = root / ".installed" / "minimal.json"
    record = json.loads(record_path.read_text(encoding="utf-8"))
    record["checksum"] = tree_hash(pkg)
    record_path.write_text(json.dumps(record), encoding="utf-8")

    view = domain_drift("minimal", root=root)
    assert view["drift"] is False
    assert view["legacy_full_checksum"] == tree_hash(pkg)
    assert view["actual_checksum"] == package_content_hash(pkg)
