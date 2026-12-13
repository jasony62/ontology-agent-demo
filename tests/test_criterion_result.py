"""验收判据核对（#443 / #601）：criterion_result 事件、slug / 七值结论与跨轮聚合。"""

from __future__ import annotations

import pytest

from cq import cq_store, training_service
from cq.training_log import read_events

ROUND = "R01-20261205"


@pytest.fixture()
def ws(monkeypatch, tmp_path):
    monkeypatch.setenv("ONTOLOGY_WORKSPACES_ROOT", str(tmp_path))
    cq_store.save_set("agent_task", {
        "suite": "t", "version": 1,
        "cases": [{"id": "Q1", "cq": "本体里有哪些类？", "expected_type": "retrieval"}],
    })
    return "agent_task"


def _write(criterion: str, result: str, *, round_id: str = ROUND, **extra) -> dict:
    return training_service.training_write("agent_task", "criterion_result", {
        "round_id": round_id, "criterion": criterion, "result": result, **extra,
    })


def _items(**kwargs) -> list[dict]:
    return training_service.timeline(
        "agent_task", kinds=["criterion_result"], **kwargs,
    )["items"]


def test_six_criterion_results_are_returned_with_results(ws):
    """验收 1：同轮 6 条，按 kind 回 6 条，content.result 各自保留。"""
    results = {
        "decision-verbatim": "pass",
        "judge-separation": "unverified",
        "three-way-parity": "pass",
        "round-handoff": "pass",
        "fresh-eye": "deferred",
        "single-instance": "not_applicable",
    }
    for criterion, result in results.items():
        _write(criterion, result)

    items = _items()
    assert len(items) == 6
    assert {item["content"]["criterion"]: item["content"]["result"] for item in items} == results
    summaries = {item["summary"] for item in items}
    assert "判据 judge-separation — 未验" in summaries
    assert "判据 fresh-eye — 待验" in summaries
    assert "判据 single-instance — 不适用" in summaries
    assert "判据 decision-verbatim — 通过" in summaries


def test_invalid_result_is_rejected_without_writing(ws):
    """验收 2：result 七值封闭，maybe 返回 invalid_event 且不落盘。"""
    before = len(read_events("agent_task"))
    with pytest.raises(training_service.TrainingError) as exc:
        _write("judge-separation", "maybe")
    assert exc.value.code == "invalid_event"
    message = str(exc.value)
    for value in (
        "pass", "fail", "deferred", "unverified", "not_applicable",
        "evidence", "undecided",
    ):
        assert value in message
    assert len(read_events("agent_task")) == before


def test_evidence_and_undecided_are_writable(ws):
    """#601：统一结论新增的两个顶层态可写入；读侧不经推断。"""
    _write("judge-separation", "evidence", note="只出示原始输出")
    _write("human-triage", "undecided", note="待人裁定")

    items = {item["content"]["criterion"]: item for item in _items()}
    assert items["judge-separation"]["content"]["result"] == "evidence"
    assert items["judge-separation"]["verdict"] == "evidence"
    assert items["human-triage"]["content"]["result"] == "undecided"
    assert items["human-triage"]["verdict"] == "undecided"


def test_result_detail_is_validated(ws):
    """#601：result_detail 可选，值域是 unknown 的三类子原因。"""
    _write("judge-separation", "unverified", result_detail="unverified")
    assert _items()[0]["content"]["result_detail"] == "unverified"

    with pytest.raises(training_service.TrainingError, match="result_detail"):
        _write("judge-separation", "unverified", result_detail="looked-ok")


def test_unified_unknown_is_not_writable(ws):
    """统一态 unknown 是读侧投影值，不是写入枚举：写 `unknown` 仍被拒。"""
    before = len(read_events("agent_task"))
    with pytest.raises(training_service.TrainingError, match="result"):
        _write("judge-separation", "unknown")
    assert len(read_events("agent_task")) == before


def test_criterion_must_be_lowercase_slug(ws):
    """验收 3：C1 这类当轮序号被拒，提示合法 slug 格式。"""
    with pytest.raises(training_service.TrainingError) as exc:
        _write("C1", "pass")
    assert exc.value.code == "invalid_event"
    assert "小写字母开头" in str(exc.value)
    assert "judge-separation" in str(exc.value)


def test_same_slug_across_rounds_is_groupable(ws):
    """验收 4：同一 slug 两轮两条记录，round_id 不同——连续未关的数据前提。"""
    _write("judge-separation", "unverified", round_id="R10")
    _write("judge-separation", "deferred", round_id="R11")

    items = _items()
    assert len(items) == 2
    assert {item["content"]["criterion"] for item in items} == {"judge-separation"}
    assert {item["round_id"] for item in items} == {"R10", "R11"}

    first = _items(round_id="R10")
    assert len(first) == 1
    assert first[0]["content"]["result"] == "unverified"


def test_round_id_is_required(ws):
    """验收 5：round_id 必填；缺失 / 空串 / 非法格式都不落盘。"""
    before = len(read_events("agent_task"))
    with pytest.raises(training_service.TrainingError, match="round_id"):
        training_service.training_write("agent_task", "criterion_result", {
            "criterion": "judge-separation", "result": "pass",
        })
    with pytest.raises(training_service.TrainingError, match="round_id"):
        _write("judge-separation", "pass", round_id="")
    with pytest.raises(training_service.TrainingError, match="round_id"):
        _write("judge-separation", "pass", round_id="R 01")
    assert len(read_events("agent_task")) == before


def test_rounds_without_criterion_events_are_unchanged(ws):
    """验收 6：不写本事件的轮次照常开 / 收，不强制补齐判据核对。"""
    training_service.training_write("agent_task", "round_opened", {"round_id": ROUND})
    training_service.training_write("agent_task", "round_closed", {
        "round_id": ROUND, "outcome": "closed",
    })
    body = training_service.timeline("agent_task", round_id=ROUND)
    assert len(body["items"]) == 2
    assert body["round"]["opened"] is True
    assert body["round"]["closed"] is True
    assert _items() == []


def test_optional_fields_are_validated(ws):
    """evidence_ref / note 可选，但给了 evidence_ref 就不能是空串。"""
    _write("judge-separation", "unverified", evidence_ref="05-判据核对.md", note="单实例自证")
    body = _items()[0]["content"]
    assert body["evidence_ref"] == "05-判据核对.md"
    assert body["note"] == "单实例自证"

    with pytest.raises(training_service.TrainingError, match="evidence_ref"):
        _write("judge-separation", "unverified", evidence_ref=" ")
