"""#563：发布清单序列、内容身份差异与训练轮版本锚；#567：账本随包走。"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from cq import artifact_repo, training_service
from domains import release

ROOT = Path(__file__).resolve().parents[1]


def _make_package(root: Path, name: str) -> Path:
    package = root / name
    package.mkdir(parents=True)
    (package / "__init__.py").write_text(f'NAME = "{name}"\n', encoding="utf-8")
    (package / "demo.owl").write_text(
        '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"/>\n',
        encoding="utf-8",
    )
    (package / "cq_tests.json").write_text(
        '{"schema_version": 1, "content_version": 1, "cases": []}\n', encoding="utf-8",
    )
    return package


def test_release_sequence_and_diff_by_content_id(tmp_path):
    manifest = tmp_path / "manifest.json"
    onto = tmp_path / "onto.owl"
    cq = tmp_path / "cq_tests.json"
    onto.write_text("<rdf:RDF/>\n", encoding="utf-8")
    cq.write_text('{"suite": "t", "cases": []}\n', encoding="utf-8")

    first = release.create_release(
        "1.0.0", domain="demo", plugin_api="2", onto_path=onto, cq_path=cq,
        manifest_path_override=manifest,
    )
    assert first["previous"] == ""
    onto.write_text("<rdf:RDF>\n</rdf:RDF>\n", encoding="utf-8")
    second = release.create_release(
        "1.1.0", domain="demo", plugin_api="2", onto_path=onto, cq_path=cq,
        manifest_path_override=manifest,
    )
    assert second["previous"] == "1.0.0"

    data = release.load_manifest(manifest)
    sequence = release.release_sequence(data)
    assert [item["version"] for item in sequence] == ["1.1.0", "1.0.0"]
    diff = release.diff_releases("1.0.0", "1.1.0", data)
    assert diff["changes"]["ontology"]["changed"] is True
    assert diff["changes"]["cq"]["changed"] is False

    status = release.release_status(
        domain="demo", onto_path=onto, cq_path=cq, path=manifest,
    )
    assert status["available"] is True
    assert status["version"] == "1.1.0"
    assert status["content_ids"]["ontology"] == second["content_ids"]["ontology"]


def test_missing_manifest_reports_unknown_without_mtime(tmp_path):
    onto = tmp_path / "onto.owl"
    onto.write_text("<rdf:RDF/>\n", encoding="utf-8")
    status = release.release_status(
        domain="demo", onto_path=onto, cq_path=None, path=tmp_path / "missing.json",
    )
    assert status["available"] is False
    assert status["version"] == "未知"
    assert status["content_ids"]["ontology"].startswith("sha256:")


def test_default_ledger_lands_in_domain_package(tmp_path, monkeypatch):
    """#567：不传 --manifest、不设环境变量时，账本写进当前领域包。"""
    root = tmp_path / "domains"
    package = _make_package(root, "demo")
    monkeypatch.setenv("ONTOLOGY_DOMAINS_ROOT", str(root))
    # 系统侧根索引保持不动：默认落点必须解析到包内。
    system_before = release.DEFAULT_MANIFEST.read_bytes()

    entry = release.create_release(
        "2.0.0", domain="demo",
        onto_path=package / "demo.owl", cq_path=package / "cq_tests.json",
    )
    ledger = package / "releases" / "manifest.json"
    assert ledger.is_file()
    assert release.manifest_path(domain="demo") == ledger
    assert release.load_manifest(domain="demo")["scope"] == release.DOMAIN_SCOPE
    assert release.load_manifest(domain="demo")["releases"][-1]["version"] == "2.0.0"
    assert release.DEFAULT_MANIFEST.read_bytes() == system_before
    assert entry["content_ids"]["domain"].startswith("sha256:")


def test_ledger_write_does_not_change_domain_content_id(tmp_path, monkeypatch):
    """#567：账本描述内容、不参与内容本身，写账本不能把自己写失配。"""
    root = tmp_path / "domains"
    package = _make_package(root, "demo")
    monkeypatch.setenv("ONTOLOGY_DOMAINS_ROOT", str(root))

    first = release.create_release(
        "1.0.0", domain="demo",
        onto_path=package / "demo.owl", cq_path=package / "cq_tests.json",
    )
    content_id = release.domain_content_id("demo")
    assert content_id == first["content_ids"]["domain"]

    second = release.create_release(
        "1.1.0", domain="demo",
        onto_path=package / "demo.owl", cq_path=package / "cq_tests.json",
    )
    assert second["content_ids"]["domain"] == content_id
    assert release.domain_content_id("demo") == content_id
    status = release.release_status(
        domain="demo",
        onto_path=package / "demo.owl", cq_path=package / "cq_tests.json",
    )
    assert status["available"] is True
    assert status["matches_latest"] is True


def test_two_domains_keep_separate_ledgers(tmp_path, monkeypatch):
    root = tmp_path / "domains"
    alpha = _make_package(root, "alpha")
    beta = _make_package(root, "beta")
    monkeypatch.setenv("ONTOLOGY_DOMAINS_ROOT", str(root))

    release.create_release(
        "1.0.0", domain="alpha",
        onto_path=alpha / "demo.owl", cq_path=alpha / "cq_tests.json",
    )
    release.create_release(
        "9.0.0", domain="beta",
        onto_path=beta / "demo.owl", cq_path=beta / "cq_tests.json",
    )
    assert release.latest_release(release.load_manifest(domain="alpha"))["version"] == "1.0.0"
    assert release.latest_release(release.load_manifest(domain="beta"))["version"] == "9.0.0"


def test_package_locates_ledger_outside_runtime_root(tmp_path):
    """#567：仓库外私有包用 --package 定位，账本随包走。"""
    package = _make_package(tmp_path, "private")
    entry = release.create_release(
        "0.1.0", package=package,
        onto_path=package / "demo.owl", cq_path=package / "cq_tests.json",
    )
    assert entry["domain"] == "private"
    assert (package / "releases" / "manifest.json").is_file()
    status = release.release_status(
        package=package,
        onto_path=package / "demo.owl", cq_path=package / "cq_tests.json",
    )
    assert status["available"] is True and status["version"] == "0.1.0"


def test_root_manifest_is_system_index_without_domain_content_ids(tmp_path):
    """#567：根清单降级为系统索引；领域发布不得写进根。"""
    import pytest

    root_data = release.load_manifest(release.DEFAULT_MANIFEST)
    assert root_data["scope"] == release.SYSTEM_SCOPE
    assert root_data.get("domain") == ""
    for item in root_data["releases"]:
        assert "content_ids" not in item

    system = tmp_path / "system.json"
    system.write_text(json.dumps({
        "manifest_version": 1, "scope": "system", "releases": [],
    }), encoding="utf-8")
    with pytest.raises(ValueError):
        release.create_release(
            "0.0.1", domain="agent_task", manifest_path_override=system,
        )

    entry = release.create_system_release(
        "9.9.9", previous="", git_ref="v9.9.9",
        manifest_path_override=system,
    )
    assert "content_ids" not in entry
    data = release.load_manifest(system)
    assert data["scope"] == release.SYSTEM_SCOPE
    assert data.get("domain") == ""


def test_example_ledger_distinguishes_releases_by_domain_content_id():
    """#567/#598：两条历史记录随示例包下沉；同本体、同题库的两版只能靠领域包身份区分。"""
    package = ROOT / "examples" / "agent_task"
    ledger = release.load_manifest(package=package)
    versions = [item["version"] for item in release.release_sequence(ledger)]
    assert versions == ["0.14.0", "0.13.1"]

    entries = {item["version"]: item for item in ledger["releases"]}
    assert len({item["content_ids"]["ontology"] for item in ledger["releases"]}) == 1
    assert len({item["content_ids"]["cq"] for item in ledger["releases"]}) == 1
    for version, entry in entries.items():
        found = release.release_for_content_id(
            "domain", entry["content_ids"]["domain"], ledger,
        )
        assert found["version"] == version

    status = release.release_status(
        package=package,
        onto_path=package / "agent_task_ontology.owl",
        cq_path=package / "cq_tests.json",
    )
    # 示例包内容在 0.14.0 之后发生过改动（如 #590 登记 rules/manifest.json），
    # 三块联合匹配不到任何一版时如实报「未知」，不因本体相同就报成最新一版。
    assert status["available"] is False
    assert status["version"] == release.UNKNOWN
    assert status["matches_latest"] is False
    assert status["ambiguous"] is False


def _two_version_ledger(tmp_path, monkeypatch):
    """同一本体 + 同一题库、只有领域包内容不同的两版（#598 受控实验）。"""
    root = tmp_path / "domains"
    package = _make_package(root, "demo")
    monkeypatch.setenv("ONTOLOGY_DOMAINS_ROOT", str(root))
    onto = package / "demo.owl"
    cq = package / "cq_tests.json"

    first = release.create_release(
        "1.0.0", domain="demo", onto_path=onto, cq_path=cq,
    )
    # 留存 v1 的包内容副本：v1.1.0 发布后仍要能按 v1 内容反查到 v1.0.0。
    v1_package = tmp_path / "v1"
    shutil.copytree(package, v1_package, ignore=shutil.ignore_patterns("releases"))

    (package / "__init__.py").write_text('NAME = "demo"\nBUILD = 2\n', encoding="utf-8")
    second = release.create_release(
        "1.1.0", domain="demo", onto_path=onto, cq_path=cq,
    )
    ledger = release.manifest_path(domain="demo")
    status_v1 = release.release_status(
        domain="", package=v1_package,
        onto_path=v1_package / "demo.owl", cq_path=v1_package / "cq_tests.json",
        path=ledger,
    )
    return onto, cq, first, status_v1, second, ledger


def test_status_joins_ontology_cq_and_domain_content_ids(tmp_path, monkeypatch):
    """#598：三块内容身份联合匹配，同本体不同领域包不再被报成最新一版。"""
    onto, cq, first, status_v1, second, _ledger = _two_version_ledger(
        tmp_path, monkeypatch,
    )

    assert first["content_ids"]["ontology"] == second["content_ids"]["ontology"]
    assert first["content_ids"]["cq"] == second["content_ids"]["cq"]
    assert first["content_ids"]["domain"] != second["content_ids"]["domain"]

    assert status_v1["available"] is True
    assert status_v1["version"] == "1.0.0"
    assert status_v1["matches_latest"] is False
    assert status_v1["ambiguous"] is False
    assert status_v1["matched_by"] == ["ontology", "cq", "domain"]

    status_v2 = release.release_status(domain="demo", onto_path=onto, cq_path=cq)
    assert status_v2["version"] == "1.1.0"
    assert status_v2["matches_latest"] is True


def test_same_ontology_without_domain_identity_is_ambiguous(tmp_path, monkeypatch):
    """领域包身份取不到时只剩本体 + 题库匹配，命中多版如实报歧义，不猜最新。"""
    onto, cq, *_rest, ledger = _two_version_ledger(tmp_path, monkeypatch)

    status = release.release_status(domain="", onto_path=onto, cq_path=cq, path=ledger)

    assert status["available"] is False
    assert status["version"] == release.UNKNOWN
    assert status["matches_latest"] is False
    assert status["ambiguous"] is True
    assert status["candidates"] == ["1.1.0", "1.0.0"]
    assert status["matched_by"] == []
    assert "无法唯一判定" in status["reason"]


def test_ontology_only_match_reports_same_ontology_reason(tmp_path, monkeypatch):
    """只有本体可匹配且命中多版时，reason 说明「本体相同、题库/领域包不同」。"""
    onto, _cq, *_rest, ledger = _two_version_ledger(tmp_path, monkeypatch)

    status = release.release_status(domain="", onto_path=onto, cq_path=None, path=ledger)

    assert status["ambiguous"] is True
    assert status["version"] == release.UNKNOWN
    assert "本体相同、题库/领域包不同" in status["reason"]


def test_training_round_exposes_content_anchors(tmp_path, monkeypatch):
    monkeypatch.setenv("ONTOLOGY_WORKSPACES_ROOT", str(tmp_path / "ws"))
    training_service.training_write(
        "anchor_ws", "round_opened", {
            "round_id": "R01",
            "base_content_id": "sha256:base",
            "result_content_id": "sha256:base",
        },
    )
    training_service.training_write(
        "anchor_ws", "round_closed", {
            "round_id": "R01", "outcome": "closed",
            "base_content_id": "sha256:base",
            "result_content_id": "sha256:result",
        },
    )
    rounds = training_service.list_rounds("anchor_ws")["rounds"]
    assert rounds[0]["base_content_id"] == "sha256:base"
    assert rounds[0]["result_content_id"] == "sha256:result"


def test_artifact_slice_carries_round_anchors(tmp_path, monkeypatch):
    monkeypatch.setenv("ONTOLOGY_WORKSPACES_ROOT", str(tmp_path / "ws"))
    monkeypatch.setenv("ONTOLOGY_ARTIFACT_ROOT", str(tmp_path / "artifacts"))
    training_service.training_write(
        "anchor_ws", "round_opened", {
            "round_id": "R02",
            "base_content_id": "sha256:base",
            "result_content_id": "sha256:result",
        },
    )
    exported = artifact_repo.export_round("anchor_ws", "R02")
    summary = exported["slice"]
    assert summary["round_anchors"] == {
        "base_content_id": "sha256:base",
        "result_content_id": "sha256:result",
    }
    # #575：没有匹配发布时如实为 null，并写明原因，不再只断言键存在。
    assert summary["release_version"] is None
    reason = summary["release_version_reason"]
    assert isinstance(reason, str) and reason
    assert "发布" in reason


def test_artifact_slice_resolves_release_version_from_onto_content_id(tmp_path, monkeypatch):
    """#575：切片的 release_version 必须能按本体内容身份查到发布版本。"""
    monkeypatch.setenv("ONTOLOGY_WORKSPACES_ROOT", str(tmp_path / "ws"))
    monkeypatch.setenv("ONTOLOGY_ARTIFACT_ROOT", str(tmp_path / "artifacts"))
    root = tmp_path / "domains"
    package = _make_package(root, "demo")
    monkeypatch.setenv("ONTOLOGY_DOMAINS_ROOT", str(root))

    release.create_release(
        "0.1.1-train",
        domain="demo",
        plugin_api="2",
        onto_path=package / "demo.owl",
        cq_path=package / "cq_tests.json",
        package=package,
    )
    training_service.training_write(
        "demo", "round_opened",
        {"round_id": "R04", "base_content_id": "sha256:base",
         "result_content_id": "sha256:result"},
    )

    exported = artifact_repo.export_round(
        "demo", "R04", onto_path=package / "demo.owl",
    )
    summary = exported["slice"]
    assert summary["release_version"] == "0.1.1-train"
    assert "release_version_reason" not in summary


# ---------------- 发布账本里的规则覆盖（#594） ----------------

_RULE_TTL = """\
@prefix sh: <http://www.w3.org/ns/shacl#> .
@prefix demo: <http://example.org/demo#> .
demo:{id}_rule a sh:SPARQLRule .
"""


def _write_rules(package: Path, *, rules: tuple[str, ...] = ("R1", "R2a")) -> None:
    rules_dir = package / "rules"
    rules_dir.mkdir()
    (rules_dir / "manifest.json").write_text(json.dumps({
        "manifest_version": 1,
        "rules": [
            {
                "id": rid,
                "title": f"规则 {rid}",
                "home": "rules",
                "ref": f"{rid}_rule.ttl",
                "produces": [],
                "depends_on": [],
                "status": "active",
            }
            for rid in rules
        ],
    }, ensure_ascii=False), encoding="utf-8")
    for rid in rules:
        (rules_dir / f"{rid}_rule.ttl").write_text(
            _RULE_TTL.format(id=rid), encoding="utf-8",
        )


def test_release_entry_records_rules_coverage(tmp_path, monkeypatch):
    root = tmp_path / "domains"
    package = _make_package(root, "demo")
    monkeypatch.setenv("ONTOLOGY_DOMAINS_ROOT", str(root))
    _write_rules(package)
    _write_case(package, {"id": "T1", "rule": "R1 正例"})

    entry = release.create_release(
        "4.0.0", domain="demo",
        onto_path=package / "demo.owl", cq_path=package / "cq_tests.json",
    )

    coverage = entry["rules_coverage"]
    assert coverage["available"] is True
    assert coverage["any_positive"] == {"covered": 1, "total": 2, "ratio": 0.5}
    assert coverage["all_three"] == {"covered": 0, "total": 2, "ratio": 0.0}
    assert coverage["zero_case_rules"] == ["R2a"]
    assert coverage["manifest_inconsistent"] is False
    assert coverage["collected_at"]
    # 覆盖数字是记录，不是身份：content_ids 仍是三块。
    assert set(entry["content_ids"]) == {"ontology", "cq", "domain"}


def test_release_rules_coverage_degrades_without_manifest(tmp_path, monkeypatch):
    """没有规则清单的包照常发布，只标 available=false，不拦放行。"""
    root = tmp_path / "domains"
    package = _make_package(root, "demo")
    monkeypatch.setenv("ONTOLOGY_DOMAINS_ROOT", str(root))

    entry = release.create_release(
        "5.0.0", domain="demo",
        onto_path=package / "demo.owl", cq_path=package / "cq_tests.json",
    )

    coverage = entry["rules_coverage"]
    assert coverage["available"] is False
    assert "manifest" in coverage["reason"]
    assert release.latest_release(release.load_manifest(domain="demo"))["version"] == "5.0.0"


def test_release_rules_coverage_collection_failure_does_not_block(tmp_path, monkeypatch):
    """采集失败（题集坏了）只降级，发布照样写账本。"""
    root = tmp_path / "domains"
    package = _make_package(root, "demo")
    monkeypatch.setenv("ONTOLOGY_DOMAINS_ROOT", str(root))
    _write_rules(package)
    (package / "cq_tests.json").write_text("{broken", encoding="utf-8")

    entry = release.create_release(
        "6.0.0", domain="demo",
        onto_path=package / "demo.owl", cq_path=package / "cq_tests.json",
    )

    assert entry["rules_coverage"]["available"] is False
    assert entry["rules_coverage"]["reason"]
    assert release.latest_release(release.load_manifest(domain="demo"))["version"] == "6.0.0"


def _write_case(package: Path, case: dict) -> None:
    (package / "cq_tests.json").write_text(json.dumps({
        "schema_version": 1, "content_version": 1, "cases": [case],
    }, ensure_ascii=False), encoding="utf-8")
