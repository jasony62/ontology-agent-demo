"""#564：训练成果固化候选——只生成候选，人类批准才写源码。"""

from __future__ import annotations

import json

import pytest

from domains import fixation
from domains.release import file_content_id


def _candidate(tmp_path, *, content: str = "new-source\n", conflict: str = ""):
    target = tmp_path / "source" / "onto.owl"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("old-source\n", encoding="utf-8")
    return fixation.create(
        "ontology_patch",
        source_domain="demo",
        source_dir=tmp_path / "source",
        target_file=target,
        base_content_id=file_content_id(target),
        target_content_id=file_content_id(target),
        summary="补一条公理",
        payload={"content": content},
        conflict=conflict,
        directory=tmp_path / "candidates",
    ), target


def test_ontology_candidate_is_not_written_until_approved(tmp_path):
    item, target = _candidate(tmp_path)
    assert target.read_text(encoding="utf-8") == "old-source\n"
    assert fixation.get(item["id"], directory=tmp_path / "candidates")["status"] == "pending"

    result = fixation.approve(
        item["id"], directory=tmp_path / "candidates", install=False,
    )
    assert target.read_text(encoding="utf-8") == "new-source\n"
    assert result["candidate"]["status"] == "approved"
    assert result["candidate"]["approved_by"] == "human"
    # 重复批准不再写盘。
    with pytest.raises(fixation.FixationError):
        fixation.approve(item["id"], directory=tmp_path / "candidates", install=False)


def test_content_id_conflict_rejects_approval_and_prompts_replay(tmp_path):
    item, target = _candidate(tmp_path)
    target.write_text("source-changed-during-training\n", encoding="utf-8")
    with pytest.raises(fixation.FixationError, match="重播"):
        fixation.approve(item["id"], directory=tmp_path / "candidates", install=False)
    assert target.read_text(encoding="utf-8") == "source-changed-during-training\n"


def test_graduation_candidate_only_merges_graduated_cases(tmp_path):
    seed = tmp_path / "cq_tests.json"
    seed.write_text(json.dumps({
        "suite": "t", "schema_version": 1, "content_version": 2,
        "cases": [{"id": "Q1", "cq": "旧题", "regression": {"query": "ASK {}"}}],
    }, ensure_ascii=False), encoding="utf-8")
    candidate = fixation.graduation_candidate(
        domain="demo",
        source_dir=tmp_path,
        seed_path=seed,
        seed=json.loads(seed.read_text(encoding="utf-8")),
        graduated_cases=[
            {"id": "Q1", "cq": "旧题", "graduated": True},
            {"id": "Q2", "cq": "毕业题", "graduated": True},
            {"id": "Q3", "cq": "草稿", "graduated": False},
        ],
        directory=tmp_path / "candidates",
    )
    assert candidate["payload"]["case_ids"] == ["Q1", "Q2"]
    # 候选生成阶段不写种子。
    assert json.loads(seed.read_text(encoding="utf-8"))["content_version"] == 2

    result = fixation.approve(
        candidate["id"], directory=tmp_path / "candidates",
        install=False, verify_seed=True,
    )
    written = json.loads(seed.read_text(encoding="utf-8"))
    assert written["content_version"] == 3
    assert [case["id"] for case in written["cases"]] == ["Q1", "Q2"]
    assert "Q3" not in result["seed_case_ids"]


def test_candidate_summary_groups_three_kinds(tmp_path):
    directory = tmp_path / "candidates"
    for kind in fixation.KINDS:
        target = tmp_path / f"{kind}.txt"
        target.write_text("x", encoding="utf-8")
        fixation.create(
            kind,
            source_domain="demo",
            target_file=target,
            base_content_id=file_content_id(target),
            summary=kind,
            payload={"content": "y"},
            directory=directory,
        )
    summary = fixation.summary(directory=directory)
    assert summary["pending"] == 3
    assert summary["by_kind"] == {
        "ontology_patch": 1,
        "cq_graduation": 1,
        "cq_export": 1,
    }
