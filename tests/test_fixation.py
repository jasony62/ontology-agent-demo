"""#564：训练成果固化候选——只生成候选，人类批准才写源码。"""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pytest

from domains import fixation
from domains.release import file_content_id

ROOT = Path(__file__).resolve().parents[1]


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
    assert result["warnings"] == []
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


# ---------------------------------------------------------------- 落点校验（#644）


def test_target_outside_source_dir_is_rejected_on_create(tmp_path):
    """反例：target_file 指向运行态副本时 create 拒绝，不落候选文件。"""
    source = tmp_path / "examples" / "agent_task"
    source.mkdir(parents=True)
    runtime = tmp_path / "domains" / "agent_task"
    runtime.mkdir(parents=True)
    target = runtime / "cq_tests.json"
    target.write_text("{}", encoding="utf-8")

    with pytest.raises(fixation.FixationError, match="源码包"):
        fixation.create(
            "ontology_patch",
            source_domain="agent_task",
            source_dir=source,
            target_file=target,
            base_content_id=file_content_id(target),
            summary="把成果落进运行副本",
            payload={"content": "{}"},
            directory=tmp_path / "candidates",
        )
    assert not list((tmp_path / "candidates").glob("*.json"))


def test_target_outside_source_dir_is_rejected_on_approve(tmp_path):
    """反例：创建后被改道到运行副本的候选，批准时仍被拒绝且不写盘。"""
    item, target = _candidate(tmp_path)
    runtime = tmp_path / "domains" / "agent_task"
    runtime.mkdir(parents=True)
    runtime_target = runtime / "onto.owl"
    runtime_target.write_text("old-source\n", encoding="utf-8")
    record_path = tmp_path / "candidates" / f"{item['id']}.json"
    record = json.loads(record_path.read_text(encoding="utf-8"))
    record["target_file"] = str(runtime_target)
    record["base_content_id"] = file_content_id(runtime_target)
    record_path.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")

    with pytest.raises(fixation.FixationError, match="源码包"):
        fixation.approve(item["id"], directory=tmp_path / "candidates", install=False)
    assert runtime_target.read_text(encoding="utf-8") == "old-source\n"
    assert fixation.get(item["id"], directory=tmp_path / "candidates")["status"] == "pending"


def test_missing_source_dir_warns_but_does_not_block_approve(tmp_path):
    """边界：source_dir 缺省（老候选）只给 warning，不阻断批准。"""
    item, target = _candidate(tmp_path)
    record_path = tmp_path / "candidates" / f"{item['id']}.json"
    record = json.loads(record_path.read_text(encoding="utf-8"))
    record["source_dir"] = ""
    record_path.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")

    result = fixation.approve(item["id"], directory=tmp_path / "candidates", install=False)
    assert target.read_text(encoding="utf-8") == "new-source\n"
    assert result["candidate"]["status"] == "approved"
    assert result["warnings"] and "source_dir" in result["warnings"][0]


def test_relative_target_and_source_dir_are_resolved(tmp_path, monkeypatch):
    """边界：相对路径与绝对路径两种写法都能正确判定。"""
    source = tmp_path / "src"
    source.mkdir()
    target = source / "onto.owl"
    target.write_text("old-source\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)

    item = fixation.create(
        "ontology_patch",
        source_domain="demo",
        source_dir="src",
        target_file="src/onto.owl",
        base_content_id=file_content_id(target),
        summary="相对路径",
        payload={"content": "new-source\n"},
        directory="candidates",
    )
    result = fixation.approve(item["id"], directory="candidates", install=False)
    assert target.read_text(encoding="utf-8") == "new-source\n"
    assert result["warnings"] == []


def test_candidate_summary_groups_four_kinds(tmp_path):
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
    assert summary["pending"] == 4
    assert summary["by_kind"] == {
        "ontology_patch": 1,
        "cq_graduation": 1,
        "cq_export": 1,
        "rule_patch": 1,
    }


# ---------------------------------------------------------------- rule_patch（#595）


def _rule_candidate(tmp_path, *, content: str = "new-rule\n"):
    target = tmp_path / "source" / "rules" / "R2a_cert.ttl"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("old-rule\n", encoding="utf-8")
    return fixation.create(
        "rule_patch",
        source_domain="demo",
        source_dir=tmp_path / "source",
        target_file=target,
        base_content_id=file_content_id(target),
        target_content_id=file_content_id(target),
        summary="补一条有效期边界",
        payload={"content": content, "mode": "replace"},
        directory=tmp_path / "candidates",
    ), target


def test_rule_patch_is_a_candidate_until_approved(tmp_path):
    item, target = _rule_candidate(tmp_path)
    assert item["kind"] == "rule_patch"
    assert target.read_text(encoding="utf-8") == "old-rule\n"

    result = fixation.approve(
        item["id"], directory=tmp_path / "candidates", install=False,
    )

    assert target.read_text(encoding="utf-8") == "new-rule\n"
    assert result["applied"]["kind"] == "rule_patch"
    assert result["candidate"]["status"] == "approved"


def test_rule_patch_anchor_conflict_rejects_approval(tmp_path):
    item, target = _rule_candidate(tmp_path)
    target.write_text("rule-changed-during-training\n", encoding="utf-8")

    with pytest.raises(fixation.FixationError, match="重播"):
        fixation.approve(item["id"], directory=tmp_path / "candidates", install=False)
    assert target.read_text(encoding="utf-8") == "rule-changed-during-training\n"


def test_rule_patch_requires_content(tmp_path):
    target = tmp_path / "source" / "rules" / "R1.ttl"
    target.parent.mkdir(parents=True)
    target.write_text("old\n", encoding="utf-8")
    item = fixation.create(
        "rule_patch",
        source_domain="demo",
        target_file=target,
        base_content_id=file_content_id(target),
        summary="空候选",
        payload={"content": "   "},
        directory=tmp_path / "candidates",
    )

    with pytest.raises(fixation.FixationError, match="payload.content"):
        fixation.approve(item["id"], directory=tmp_path / "candidates", install=False)


def test_approve_passes_downgrade_signal_when_reinstall_falls_back_to_record(tmp_path, monkeypatch):
    """#577：批准后自动重装若把更新的运行副本换成安装记录里的旧源包，信号要透传。"""
    from domains.installer import install

    source = tmp_path / "src" / "minimal"
    shutil.copytree(
        ROOT / "examples" / "_minimal", source,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    root = tmp_path / "domains"
    monkeypatch.setenv("ONTOLOGY_DOMAINS_ROOT", str(root))
    # 让 installed_record 的进程内配置缓存也指向本次临时 root。
    from domains import registry

    monkeypatch.setattr(registry, "_cached_config", None)
    install(source, root=root)

    target = root / "minimal" / "minimal.owl"
    # 运行副本已被训练回流更新：题库 v2 + 派生物，源包仍是初始版本。
    (root / "minimal" / "cq_tests.json").write_text(
        json.dumps({"schema_version": 1, "content_version": 2, "cases": []}),
        encoding="utf-8",
    )
    (root / "minimal" / "releases").mkdir()
    (root / "minimal" / "cq_ci").mkdir()

    item = fixation.create(
        "ontology_patch",
        source_domain="minimal",
        source_dir=tmp_path / "gone",     # 缺失 → 回退到安装记录里的 source
        target_file=target,
        base_content_id=file_content_id(target),
        target_content_id=file_content_id(target),
        summary="补一条公理",
        payload={"content": "<rdf:RDF/>\n<!-- patched -->\n"},
        directory=tmp_path / "candidates",
    )

    result = fixation.approve(item["id"], directory=tmp_path / "candidates")
    installed = result["installed"]

    assert installed["installed"] is True, installed
    assert installed["replaced"] is True
    assert installed["backup"] == installed["content_downgrade"]["backup"]
    assert installed["content_downgrade"]["seed_version"] == {"target": 2, "source": None}
    assert installed["content_downgrade"]["dropped_dirs"] == ["releases", "cq_ci"]


# ---------------------------------------------------------------- 文件权限（#610）


def _mode(path: Path) -> int:
    return path.stat().st_mode & 0o777


@pytest.mark.skipif(os.name == "nt", reason="POSIX 权限位")
def test_approved_new_file_gets_regular_mode(tmp_path):
    """验收 1：新建文件经原子写入落盘后是 644，不是 mkstemp 的 600。"""
    target = tmp_path / "source" / "rules" / "R3_new.ttl"
    item = fixation.create(
        "rule_patch",
        source_domain="demo",
        target_file=target,
        base_content_id=None,
        summary="新增规则文件",
        payload={"content": "new-rule\n", "mode": "replace"},
        directory=tmp_path / "candidates",
    )

    fixation.approve(item["id"], directory=tmp_path / "candidates", install=False)

    assert target.read_text(encoding="utf-8") == "new-rule\n"
    assert _mode(target) == 0o644


@pytest.mark.skipif(os.name == "nt", reason="POSIX 权限位")
@pytest.mark.parametrize("mode", [0o600, 0o640, 0o644])
def test_approved_existing_file_keeps_its_mode(tmp_path, mode):
    """验收 2：目标已存在时沿用其权限位，既不放宽 600，也不收紧 644。"""
    item, target = _candidate(tmp_path)
    target.chmod(mode)

    fixation.approve(item["id"], directory=tmp_path / "candidates", install=False)

    assert target.read_text(encoding="utf-8") == "new-source\n"
    assert _mode(target) == mode
