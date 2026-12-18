"""#569：毕业题回写只写事实字段，新工作区播种不再被派生视图字段拒绝。"""

from __future__ import annotations

import json

import pytest

from cq import cq_store
from domains import fixation


def _view_case(case_id: str, cq: str, *, graduated: bool) -> dict:
    """模拟 `build_view` 的富化题目：事实字段 + 派生视图字段。"""
    return {
        "id": case_id,
        "short_id": f"s-{case_id}",
        "cq": cq,
        "expected_type": "retrieval",
        "status": "active",
        "regression": {"query": "ASK {}", "expect": True},
        "source_id": "legacy",
        # 以下都是派生字段，不能写进种子。
        "located": True,
        "answerable": True,
        "graduated": graduated,
        "blockers": [],
        "missing": [],
        "dispositions": [],
        "location": {"coverage": "full", "evidence": 1, "anchors": 1,
                     "anchor_terms": ["x"]},
        "assertion_summary": "应判定为「是」",
        "source": {"id": "legacy", "kind": "legacy", "name": "未登记来源"},
    }


def _write_seed(path, cases):
    path.write_text(json.dumps({
        "suite": "t", "schema_version": 1, "content_version": 1,
        "cases": cases,
    }, ensure_ascii=False), encoding="utf-8")


def test_writeback_projects_view_fields_and_seeds_new_workspace(tmp_path, monkeypatch):
    monkeypatch.setenv("ONTOLOGY_WORKSPACES_ROOT", str(tmp_path / "ws"))
    seed = tmp_path / "cq_tests.json"
    _write_seed(seed, [{"id": "Q0", "cq": "基线题"}])

    candidate = fixation.graduation_candidate(
        domain="demo",
        source_dir=tmp_path,
        seed_path=seed,
        seed=json.loads(seed.read_text(encoding="utf-8")),
        graduated_cases=[
            _view_case("Q1", "毕业题一", graduated=True),
            _view_case("Q2", "草稿题", graduated=False),
        ],
        directory=tmp_path / "candidates",
    )
    # 毕业判定必须在投影之前完成，否则会误报「没有可回写的毕业题」。
    assert candidate["conflict"] == ""
    assert candidate["payload"]["case_ids"] == ["Q1"]

    payload_cases = candidate["payload"]["seed"]["cases"]
    assert payload_cases
    for case in payload_cases:
        assert set(case) <= cq_store.CASE_FIELDS
        assert not (set(case) & cq_store.DERIVED_CASE_FIELDS)

    fixation.approve(
        candidate["id"], directory=tmp_path / "candidates",
        install=False, verify_seed=True,
    )
    written = json.loads(seed.read_text(encoding="utf-8"))
    assert [case["id"] for case in written["cases"]] == ["Q0", "Q1"]
    assert written["cases"][1]["source_id"] == "legacy"
    assert "source" not in written["cases"][1]

    # 新工作区首次播种成功，毕业题在场、草稿题未被回写。
    seeded = cq_store.get_set("fresh_ws", seed)
    seeded_ids = [case["id"] for case in seeded["cases"]]
    assert seeded_ids == ["Q0", "Q1"]
    assert "Q2" not in seeded_ids


def test_graduation_refuses_polluted_existing_seed(tmp_path):
    seed = tmp_path / "cq_tests.json"
    _write_seed(seed, [{**_view_case("Q0", "旧题", graduated=False)}])
    with pytest.raises(fixation.FixationError, match="repair-seed"):
        fixation.graduation_candidate(
            domain="demo",
            source_dir=tmp_path,
            seed_path=seed,
            seed=json.loads(seed.read_text(encoding="utf-8")),
            graduated_cases=[_view_case("Q1", "毕业题", graduated=True)],
            directory=tmp_path / "candidates",
        )


def test_repair_seed_migrates_polluted_seed(tmp_path, monkeypatch):
    monkeypatch.setenv("ONTOLOGY_WORKSPACES_ROOT", str(tmp_path / "ws"))
    seed = tmp_path / "cq_tests.json"
    _write_seed(seed, [_view_case("Q1", "毕业题", graduated=True)])
    before = seed.read_text(encoding="utf-8")

    preview = cq_store.repair_seed_file(seed, dry_run=True)
    assert preview["changed"] is True
    assert "located" in preview["removed"]["Q1"]
    assert seed.read_text(encoding="utf-8") == before  # dry-run 不写盘

    applied = cq_store.repair_seed_file(seed)
    assert applied["changed"] is True
    repaired = json.loads(seed.read_text(encoding="utf-8"))
    for case in repaired["cases"]:
        assert set(case) <= cq_store.CASE_FIELDS

    # 迁移后新工作区可以正常播种。
    seeded = cq_store.get_set("repaired_ws", seed)
    assert [case["id"] for case in seeded["cases"]] == ["Q1"]


def test_repair_seed_refuses_unknown_non_derived_field(tmp_path):
    seed = tmp_path / "cq_tests.json"
    _write_seed(seed, [{"id": "Q1", "cq": "题", "totally_custom": 1}])
    with pytest.raises(ValueError, match="非派生未知字段"):
        cq_store.repair_seed_file(seed)


def test_cli_writeback_targets_source_package_not_runtime_copy(tmp_path, monkeypatch):
    """#644：`cq writeback --source` 的候选落点必须是源码包，不是运行态副本。"""
    import argparse
    import importlib.util
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("ontologyctl_wb", root / "scripts" / "ontologyctl.py")
    ctl = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ctl)
    ctl.PROJECT_ROOT = str(tmp_path)
    monkeypatch.delenv("ONTOLOGY_DOMAINS_ROOT", raising=False)
    monkeypatch.delenv("ONTOLOGY_DOMAIN", raising=False)
    monkeypatch.setenv("ONTOLOGY_CANDIDATES_DIR", str(tmp_path / "candidates"))

    import shutil

    runtime = tmp_path / "domains"
    source = tmp_path / "examples" / "agent_task"
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc")
    shutil.copytree(root / "examples" / "agent_task", source, ignore=ignore)
    shutil.copytree(source, runtime / "agent_task", ignore=ignore)
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "domain.json").write_text(
        json.dumps({"domains": {"root": str(runtime), "default": "agent_task"}}),
        encoding="utf-8",
    )

    result = ctl._cq_writeback(
        argparse.Namespace(to=None, domain="agent_task", source=str(source)),
    )
    candidate = result["candidate"]
    target = Path(candidate["target_file"]).resolve()
    assert target == (source / "cq_tests.json").resolve()
    assert target.is_relative_to(source.resolve())
    assert not target.is_relative_to((runtime / "agent_task").resolve())
    assert Path(candidate["source_dir"]).resolve() == source.resolve()


def test_derived_field_error_points_at_repair_command():
    with pytest.raises(ValueError, match="repair-seed"):
        cq_store.validate_set_payload({
            "suite": "t", "schema_version": 1,
            "cases": [{"id": "Q1", "cq": "题", "graduated": True}],
        })
