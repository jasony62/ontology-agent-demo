"""规则登记与覆盖对账（#590）——领域包模块测试。

覆盖：manifest 四查（声明 vs 文件 / ref 落点 / produces 定义 / 依赖顺序）、
`rule` 归一化四个分支、例类推断、两套覆盖口径与缺口、manifest 缺失时的降级。
全部在 `tmp_path` 的包副本上改，不碰 `examples/` 与运行态。
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from domains import rules_manifest as M  # noqa: E402

AGENT_TASK = ROOT / "examples" / "agent_task"


@pytest.fixture
def pkg(tmp_path):
    dst = tmp_path / "agent_task"
    shutil.copytree(
        AGENT_TASK, dst,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    return dst


def _manifest(pkg: Path) -> Path:
    return pkg / "rules" / "manifest.json"


def _edit_manifest(pkg: Path, mutate) -> None:
    path = _manifest(pkg)
    data = json.loads(path.read_text(encoding="utf-8"))
    mutate(data)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _rule(data: dict, rid: str) -> dict:
    return next(rule for rule in data["rules"] if rule["id"] == rid)


# ---------------------------------------------------------------- 四查


def test_check_agent_task_is_clean(pkg):
    report = M.check(pkg, domain="agent_task")

    assert report["ok"] is True, report["diffs"]
    assert report["diffs"] == []
    assert report["counts"] == {"declared": 9, "files": 7, "cases_refs": 8}


def test_rule_file_missing_from_manifest(pkg):
    def drop_r2a(data):
        data["rules"] = [r for r in data["rules"] if r["id"] != "R2a"]

    _edit_manifest(pkg, drop_r2a)
    report = M.check(pkg)

    assert report["ok"] is False
    diff = next(d for d in report["diffs"] if d["kind"] == "missing_in_manifest")
    assert diff["rule"] == "R2a"
    assert diff["detail"] == "R2a_certificate_validity.ttl 未登记"


def test_bad_rules_ref(pkg):
    _edit_manifest(pkg, lambda data: _rule(data, "R1").update(ref="R1_nope.ttl"))
    report = M.check(pkg)

    assert report["ok"] is False
    diff = next(d for d in report["diffs"] if d["kind"] == "bad_ref")
    assert diff["rule"] == "R1"
    assert "不存在" in diff["detail"]


def test_dependency_cycle_reports_path(pkg):
    def make_cycle(data):
        _rule(data, "R2").update(depends_on=["R5"])
        _rule(data, "R5").update(depends_on=["R2"])

    _edit_manifest(pkg, make_cycle)
    report = M.check(pkg)

    assert report["ok"] is False
    cycle = next(d for d in report["diffs"] if d["kind"] == "cycle")
    assert cycle["path"][0] == cycle["path"][-1]
    assert "R2" in cycle["path"] and "R5" in cycle["path"]
    assert "→" in cycle["detail"]


def test_bad_adapter_ref_uses_ast(pkg):
    _edit_manifest(
        pkg,
        lambda data: _rule(data, "R4").update(ref="AgentTaskAdapter.nope"),
    )
    report = M.check(pkg)

    assert report["ok"] is False
    diff = next(d for d in report["diffs"] if d["kind"] == "bad_ref")
    assert diff["rule"] == "R4"
    assert "AST 中未找到符号" in diff["detail"]


def test_bad_owl_ref(pkg):
    _edit_manifest(
        pkg,
        lambda data: _rule(data, "R3").update(ref="demo:depends_on#owl:FunctionalProperty"),
    )
    report = M.check(pkg)

    assert report["ok"] is False
    diff = next(d for d in report["diffs"] if d["kind"] == "bad_ref")
    assert diff["rule"] == "R3"


def test_undefined_produces(pkg):
    _edit_manifest(
        pkg,
        lambda data: _rule(data, "R1").update(produces=["demo:no_such_predicate"]),
    )
    report = M.check(pkg)

    assert report["ok"] is False
    diff = next(d for d in report["diffs"] if d["kind"] == "bad_produces")
    assert diff["rule"] == "R1"


def test_undeclared_produces_from_construct_template(pkg):
    """反例 1（#777）：规则文件 CONSTRUCT 出未登记谓词 → undeclared_produces。"""
    path = pkg / "rules" / "R6a_can_review.ttl"
    path.write_text(
        path.read_text(encoding="utf-8") + """

demo:R6a_extra a sh:SPARQLRule ;
  sh:construct \"\"\"
    PREFIX demo: <http://ontology.localhost/agent-task#>
    CONSTRUCT { ?agent demo:undeclared_output ?this }
    WHERE {
      ?this demo:needs_second_review true .
      ?agent a demo:Agent .
    }
  \"\"\" .

demo:CanReviewShape sh:rule demo:R6a_extra .
""",
        encoding="utf-8",
    )
    report = M.check(pkg)

    assert report["ok"] is False
    diff = next(d for d in report["diffs"] if d["kind"] == "undeclared_produces")
    assert diff["rule"] == "R6a"
    assert "undeclared_output" in diff["detail"]
    assert "R6a_can_review.ttl" in diff["detail"]


def test_declared_not_produced_when_manifest_mismatches_file(pkg):
    """反例 2（#777）：manifest 的 produces 与文件实际产出不一致。"""
    _edit_manifest(
        pkg,
        lambda data: _rule(data, "R6a").update(produces=["demo:can_own"]),
    )
    report = M.check(pkg)

    assert report["ok"] is False
    declared = next(
        d for d in report["diffs"] if d["kind"] == "declared_not_produced"
    )
    assert declared["rule"] == "R6a"
    assert "demo:can_own" in declared["detail"]
    undeclared = next(
        d for d in report["diffs"] if d["kind"] == "undeclared_produces"
    )
    assert undeclared["rule"] == "R6a"
    assert "demo:can_review" in undeclared["detail"]


def test_owl_and_adapter_produces_skip_file_reconciliation(pkg):
    """边界（#777）：home=owl / home=adapter 不参与规则文件级对账。"""
    _edit_manifest(
        pkg,
        lambda data: (
            _rule(data, "R3").update(produces=["demo:can_execute"]),
            _rule(data, "R4").update(produces=["demo:can_review"]),
        ),
    )
    report = M.check(pkg)

    assert report["ok"] is True, report["diffs"]
    assert not any(
        d["kind"] in {"undeclared_produces", "declared_not_produced"}
        for d in report["diffs"]
    )


def test_planned_rule_skips_file_produces_reconciliation(pkg):
    """边界（#777）：status=planned 的规则即使声明了 produces 也不对账。"""
    _edit_manifest(pkg, lambda data: data["rules"].append({
        "id": "R7",
        "title": "尚未实现的规则",
        "home": "rules",
        "ref": "R7_not_written_yet.ttl",
        "produces": ["demo:can_execute"],
        "depends_on": ["R6"],
        "status": "planned",
    }))

    report = M.check(pkg)
    assert report["ok"] is True, report["diffs"]


def test_dependency_order_must_follow_filename(pkg):
    """R1 排在 R2 前面，R1 依赖 R2 就是顺序倒置。"""
    _edit_manifest(pkg, lambda data: _rule(data, "R1").update(depends_on=["R2"]))
    report = M.check(pkg)

    assert report["ok"] is False
    assert any(d["kind"] == "order" for d in report["diffs"])


def test_planned_rule_may_not_exist_yet(pkg):
    """`planned` 表示「该有规则还没写」：落点暂缺不算差异。"""
    _edit_manifest(pkg, lambda data: data["rules"].append({
        "id": "R7",
        "title": "尚未实现的规则",
        "home": "rules",
        "ref": "R7_not_written_yet.ttl",
        "produces": [],
        "depends_on": ["R6"],
        "status": "planned",
    }))

    report = M.check(pkg)
    assert report["ok"] is True, report["diffs"]
    assert report["counts"]["declared"] == 10


def test_manifest_schema_errors(pkg):
    _edit_manifest(pkg, lambda data: data.update(manifest_version=99))
    with pytest.raises(M.ManifestError):
        M.load_manifest(pkg)

    _edit_manifest(pkg, lambda data: data.update(manifest_version=1))
    _edit_manifest(
        pkg,
        lambda data: data["rules"].append(dict(data["rules"][0])),
    )
    with pytest.raises(M.ManifestError, match="重复"):
        M.load_manifest(pkg)


def test_check_does_not_import_domain_module(pkg):
    """adapter 用 AST 解析：一次检查不该构造领域引擎。"""
    code = (
        "import sys\n"
        f"sys.path.insert(0, {str(ROOT)!r})\n"
        "from domains import rules_manifest\n"
        f"rules_manifest.check({str(pkg)!r})\n"
        "print('domains.agent_task' in sys.modules)\n"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True, text=True, timeout=120,
        cwd=str(ROOT),
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == "False"


# ---------------------------------------------------------------- 归一化


def test_normalize_takes_longest_match():
    ids = ["R1", "R2", "R2a", "R2b"]
    assert M.normalize_rule("R2a", ids)[0] == "R2a"
    assert M.normalize_rule("R2", ids)[0] == "R2"
    assert M.normalize_rule("R9", ids)[0] is None


def test_normalize_negative_hint():
    rid, hint, rest = M.normalize_rule("R1 反例", ["R1", "R2"])
    assert (rid, hint) == ("R1", "negative")
    assert rest == "反例"


# ---------------------------------------------------------------- 例类推断


@pytest.mark.parametrize(
    "case, expected",
    [
        ({"expected_type": "negative"}, "negative"),
        ({"regression": {"expect": False}}, "negative"),
        ({"regression": {"expect": {"type": "set_exact", "values": []}}}, "negative"),
        ({"regression": {"expect": True}}, "positive"),
        ({"regression": {"expect": {"type": "set_exact", "values": ["x"]}}}, "positive"),
        # #597：显式 case_kind 优先，非法值按「没写」继续回退推断。
        ({"case_kind": "boundary"}, "boundary"),
        ({"case_kind": "positive", "expected_type": "negative"}, "positive"),
        ({"case_kind": "edge", "expected_type": "negative"}, "negative"),
        ({"regression": {}}, "unknown"),
        ({}, "unknown"),
    ],
)
def test_infer_case_kind(case, expected):
    assert M.infer_case_kind(case) == expected


def test_explicit_hint_wins():
    case = {"regression": {"expect": {"values": ["x"]}}}
    assert M.infer_case_kind(case, "negative") == "negative"


def test_explicit_case_kind_wins_over_hint():
    """题集字段比 free-text 提示更可信：rule 写「反例」但声明 boundary 就按 boundary。"""
    assert M.infer_case_kind({"case_kind": "boundary"}, "negative") == "boundary"


def test_boundary_hint_counts():
    assert M.infer_case_kind({}, "boundary") == "boundary"


# ---------------------------------------------------------------- 覆盖对账


def test_coverage_matrix_and_ratios(pkg):
    report = M.coverage(pkg, domain="agent_task")

    assert report["ok"] is True
    assert report["boundary_inferrable"] is False
    assert report["manifest_inconsistent"] is False
    assert len(report["matrix"]) == 9

    r1 = next(row for row in report["matrix"] if row["id"] == "R1")
    assert (r1["positive"], r1["negative"], r1["boundary"]) == (3, 2, 0)

    assert report["coverage"]["any_positive"] == {
        "covered": 7, "total": 9, "ratio": 0.778,
    }
    assert report["coverage"]["all_three"] == {
        "covered": 0, "total": 9, "ratio": 0.0,
    }


def test_coverage_gaps_and_normalization(pkg):
    report = M.coverage(pkg)

    assert report["gaps"]["no_case"] == ["R2a", "R6a"]
    assert report["gaps"]["no_negative"] == ["R2", "R2b", "R3"]
    assert len(report["gaps"]["no_boundary"]) == 9
    assert report["normalized"] == [
        {"case": "T2-04", "raw": "R1 反例", "id": "R1", "kind": "negative"},
    ]
    assert report["unclassified"] == []


def test_missing_rule_file_row_is_marked(pkg):
    (pkg / "rules" / "R6a_can_review.ttl").unlink()
    report = M.coverage(pkg)

    row = next(r for r in report["matrix"] if r["id"] == "R6a")
    assert row["missing"] is True
    # 缺文件不当 0 覆盖：行还在（total 不变），只是标 missing
    assert report["coverage"]["any_positive"]["total"] == 9
    assert report["manifest_inconsistent"] is True


def test_no_manifest_check_and_coverage_degrade(pkg):
    _manifest(pkg).unlink()

    checked = M.check(pkg)
    assert checked["ok"] is False
    assert any("包内无 manifest" in d["detail"] for d in checked["diffs"])

    report = M.coverage(pkg)
    assert report["ok"] is True
    assert report["manifest_inconsistent"] is True
    # 回退到规则文件：7 条；R3/R4 不在文件里，引用它们的题进 unclassified
    assert len(report["matrix"]) == 7
    assert report["coverage"]["any_positive"]["covered"] == 5
    assert {"R3", "R4"} <= {item["raw"] for item in report["unclassified"]}


def test_coverage_counts_missing_rule_as_not_covered(pkg):
    """缺文件的规则仍占分母，但不把「没测过」静默算作 0 例。"""
    (pkg / "rules" / "R6a_can_review.ttl").unlink()
    report = M.coverage(pkg)
    r6a = next(row for row in report["matrix"] if row["id"] == "R6a")
    assert r6a["missing"] is True
    assert r6a["positive"] == r6a["negative"] == r6a["boundary"] == 0


# ---------------------------------------------------------------- 例类字段（#597）


def _append_case(pkg: Path, case: dict) -> None:
    path = pkg / "cq_tests.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["cases"].append(case)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def test_explicit_case_kind_enters_boundary_column(pkg):
    """#597：显式 boundary 进矩阵，all_three 随之变化，且不再输出「测不了」标记。"""
    _append_case(pkg, {
        "id": "T-B1", "cq": "边界题", "rule": "R1 边界", "case_kind": "boundary",
    })

    report = M.coverage(pkg)

    r1 = next(row for row in report["matrix"] if row["id"] == "R1")
    assert (r1["positive"], r1["negative"], r1["boundary"]) == (3, 2, 1)
    assert report["coverage"]["all_three"] == {
        "covered": 1, "total": 9, "ratio": 0.111,
    }
    assert "R1" not in report["gaps"]["no_boundary"]
    # 含 case_kind 的题集：边界例已是显式数据，不保留「推断不出来」的标记。
    assert "boundary_inferrable" not in report


def test_case_kind_field_overrides_text_hint(pkg):
    """rule 文本写「反例」，但声明 boundary：矩阵按声明计。"""
    _append_case(pkg, {
        "id": "T-B2", "cq": "边界题", "rule": "R5 反例", "case_kind": "boundary",
    })

    report = M.coverage(pkg)

    r5 = next(row for row in report["matrix"] if row["id"] == "R5")
    assert (r5["negative"], r5["boundary"]) == (1, 1)


def test_legacy_cases_keep_boundary_inferrable_false(pkg):
    """老包（无 case_kind）逐字兼容：矩阵不变、仍带 boundary_inferrable: false。"""
    report = M.coverage(pkg)

    assert report["boundary_inferrable"] is False
    assert report["coverage"]["any_positive"]["ratio"] == 0.778
    assert report["coverage"]["all_three"]["ratio"] == 0.0
    assert report["gaps"]["no_boundary"] == [
        "R1", "R2", "R2a", "R2b", "R3", "R4", "R5", "R6", "R6a",
    ]
