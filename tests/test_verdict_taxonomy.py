"""统一结论类型学（#601）：三处取值 → 五态映射、读侧归一与存量对账。"""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cq import cq_store, training_service, verdict_taxonomy as V  # noqa: E402
from cq.constants import CRITERION_RESULTS  # noqa: E402

ROUND = "R01-20261205"


@pytest.fixture()
def ws(monkeypatch, tmp_path):
    monkeypatch.setenv("ONTOLOGY_WORKSPACES_ROOT", str(tmp_path))
    cq_store.save_set("agent_task", {
        "suite": "t", "version": 1,
        "cases": [{"id": "Q1", "cq": "本体里有哪些类？", "expected_type": "retrieval"}],
    })
    return "agent_task"


def _write(result: str, *, criterion: str = "judge-separation", **extra) -> dict:
    return training_service.training_write("agent_task", "criterion_result", {
        "round_id": ROUND, "criterion": criterion, "result": result, **extra,
    })


# ---------------------------------------------------------------- 映射表


def _diagnostic_result_values() -> set[str]:
    """从 `domains/diagnostics.py` 收集 `_result(...)` 实际写入的结论字面量。"""
    tree = ast.parse((ROOT / "domains" / "diagnostics.py").read_text(encoding="utf-8"))
    values: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if not isinstance(node.func, ast.Name) or node.func.id != "_result":
            continue
        if len(node.args) >= 2 and isinstance(node.args[1], ast.Constant):
            values.add(str(node.args[1].value))
    # `_manual` 固定写 manual，不在 `_result(...)` 字面量里。
    values.add("manual")
    return values


def test_mapping_table_covers_all_current_values():
    """验收 1：三处现有取值无一遗漏，且都能归一到五态之一。"""
    assert set(CRITERION_RESULTS) == set(V.CRITERION_RESULT_MAP)
    assert _diagnostic_result_values() <= set(V.DIAGNOSTIC_RESULT_MAP)
    assert set(V.APP_CHECK_MAP) == {
        "passed", "violation", "evidence_only", "needs_decision", "unknown",
    }
    for source in V.SOURCE_MAPS:
        for value in V.SOURCE_MAPS[source]:
            unified, _detail = V.normalize_result(source, value)
            assert unified in V.UNIFIED_VERDICTS


@pytest.mark.parametrize(
    "source, value, unified, detail",
    [
        ("criterion_result", "pass", "pass", ""),
        ("criterion_result", "fail", "fail", ""),
        ("criterion_result", "evidence", "evidence", ""),
        ("criterion_result", "undecided", "undecided", ""),
        ("criterion_result", "deferred", "unknown", "deferred"),
        ("criterion_result", "unverified", "unknown", "unverified"),
        ("criterion_result", "not_applicable", "unknown", "not_applicable"),
        ("diagnostics", "manual", "undecided", ""),
        ("diagnostics", "skipped", "unknown", ""),
        ("app_check", "passed", "pass", ""),
        ("app_check", "violation", "fail", ""),
        ("app_check", "evidence_only", "evidence", ""),
        ("app_check", "needs_decision", "undecided", ""),
        ("app_check", "unknown", "unknown", ""),
    ],
)
def test_normalize_each_source(source, value, unified, detail):
    assert V.normalize_result(source, value) == (unified, detail)


def test_unmapped_value_and_unknown_source():
    assert V.normalize_criterion_result("maybe") == (None, "")
    with pytest.raises(ValueError, match="未知结论来源"):
        V.normalize_result("nope", "pass")


def test_count_criterion_results_keeps_unknown_details():
    counts = V.count_criterion_results(
        ["pass", "unverified", "deferred", "not_applicable", "fail", "maybe"]
    )
    assert counts["counts"]["pass"] == 1
    assert counts["counts"]["fail"] == 1
    assert counts["counts"]["unknown"] == 3
    assert counts["unknown_details"] == {
        "deferred": 1, "unverified": 1, "not_applicable": 1,
    }
    assert counts["unmapped"] == 1


# ---------------------------------------------------------------- 读侧归一


def test_timeline_projects_legacy_values_to_unknown_with_detail(ws):
    """验收 4：旧三值归一到 unknown，子原因分别落 result_detail，可分组。"""
    _write("unverified", criterion="judge-separation")
    _write("deferred", criterion="fresh-eye")
    _write("not_applicable", criterion="single-instance")
    _write("pass", criterion="three-way-parity")

    items = training_service.timeline(
        "agent_task", kinds=["criterion_result"],
    )["items"]

    projected = {
        item["content"]["criterion"]: (item["verdict"], item["result_detail"])
        for item in items
    }
    assert projected == {
        "judge-separation": ("unknown", "unverified"),
        "fresh-eye": ("unknown", "deferred"),
        "single-instance": ("unknown", "not_applicable"),
        "three-way-parity": ("pass", ""),
    }
    # 事件原文不改写：写侧仍保留旧值，读侧只加投影字段。
    assert {item["content"]["result"] for item in items} == {
        "unverified", "deferred", "not_applicable", "pass",
    }


# ---------------------------------------------------------------- 存量对账


def _log_line(event: str, content: dict) -> str:
    return json.dumps({
        "ts": "2026-12-13T00:00:00+00:00",
        "event": event,
        "ontology_id": "ws",
        "actor_type": "system",
        "actor": "test",
        "content": content,
    }, ensure_ascii=False)


def test_scan_empty_root_is_safe(tmp_path):
    """验收 3：空集 / 不存在的目录安全退出，不报错。"""
    missing = tmp_path / "no-workspaces"
    report = V.scan_criterion_results(missing)
    assert report["events"] == 0
    assert report["offender_count"] == 0
    assert report["offenders"] == []


def test_scan_reports_offenders_and_skips_bad_lines(tmp_path):
    log = tmp_path / "ws" / "training_log.jsonl"
    log.parent.mkdir(parents=True)
    log.write_text(
        "\n".join([
            "{not json",
            _log_line("criterion_result", {"criterion": "a", "result": "pass"}),
            _log_line("criterion_result", {
                "criterion": "b", "result": "maybe", "round_id": ROUND,
            }),
            _log_line("round_opened", {"round_id": ROUND}),
        ]) + "\n",
        encoding="utf-8",
    )

    report = V.scan_criterion_results(tmp_path)

    assert report["events"] == 2
    assert report["offender_count"] == 1
    assert report["offenders"][0]["result"] == "maybe"
    assert report["offenders"][0]["criterion"] == "b"


def test_cli_verdict_check_empty_ok_and_offender_fails(tmp_path):
    script = ROOT / "scripts" / "ontologyctl.py"
    env = {**os.environ, "ONTOLOGY_WORKSPACES_ROOT": str(tmp_path)}

    ok = subprocess.run(
        [sys.executable, str(script), "verdict", "check"],
        capture_output=True, text=True, env=env, timeout=120, cwd=str(ROOT),
    )
    assert ok.returncode == 0, ok.stderr
    body = json.loads(ok.stdout)
    assert body["ok"] is True and body["offender_count"] == 0
    assert body["unified_verdicts"] == ["pass", "fail", "evidence", "undecided", "unknown"]

    log = tmp_path / "ws" / "training_log.jsonl"
    log.parent.mkdir(parents=True)
    log.write_text(
        _log_line("criterion_result", {"criterion": "b", "result": "maybe"}) + "\n",
        encoding="utf-8",
    )
    bad = subprocess.run(
        [sys.executable, str(script), "verdict", "check"],
        capture_output=True, text=True, env=env, timeout=120, cwd=str(ROOT),
    )
    assert bad.returncode == 1, bad.stderr
    body = json.loads(bad.stdout)
    assert body["ok"] is False
    assert body["error_code"] == "INCONSISTENT"
    assert body["offenders"][0]["result"] == "maybe"


# ---------------------------------------------------------------- T4 分派（#602）


def test_dispatch_buckets_keep_verifiable_out_of_unified_verdicts():
    assert V.VERIFIABLE not in V.UNIFIED_VERDICTS
    assert V.DISPATCH_BUCKETS == ("verifiable", "evidence", "undecided", "unknown")
    assert set(V.DISPATCH_BUCKETS[1:]) <= set(V.UNIFIED_VERDICTS)


@pytest.mark.parametrize(
    "expect, verdict, detail, kind",
    [
        (True, "verifiable", "", "bool"),
        (3, "verifiable", "", "int"),
        ({"type": "boolean", "value": True}, "verifiable", "", "boolean"),
        ({"type": "exists"}, "verifiable", "", "exists"),
        ({"type": "count", "value": 2}, "verifiable", "", "count"),
        ({"type": "values", "values": ["a"]}, "verifiable", "", "values"),
        ({"type": "set_exact", "values": ["a"]}, "verifiable", "", "set_exact"),
        ({"type": "contains", "values": ["a"]}, "verifiable", "", "contains"),
        ({"type": "max_rows", "value": 0}, "unknown", "unsupported_operator", "max_rows"),
        (None, "unknown", "no_expect", None),
        ({}, "unknown", "no_expect", None),
        ("whatever", "unknown", "no_expect", None),
    ],
)
def test_expect_dispatch_follows_judge_sparql(expect, verdict, detail, kind):
    assert V.expect_dispatch(expect) == (verdict, detail)
    assert V.expect_kind(expect) == kind
