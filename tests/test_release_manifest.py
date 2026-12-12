"""#563：发布清单序列、内容身份差异与训练轮版本锚。"""

from __future__ import annotations

import json
from pathlib import Path

from cq import artifact_repo, training_service
from domains import release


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
    assert "release_version" in summary
