"""轮次维度（#442）：round_opened / round_closed、可选 round_id 与按轮过滤。"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import os

import pytest
from fastapi.testclient import TestClient

import api.main as M
from cq import cq_store, training_log, training_service
from cq.training_log import read_events

_SERVER_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "mcp", "mcp_server.py"
)
_spec = importlib.util.spec_from_file_location("_mcp_server_round_test", _SERVER_PATH)
mcp_server = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mcp_server)


@pytest.fixture()
def ws(monkeypatch, tmp_path):
    monkeypatch.setenv("ONTOLOGY_WORKSPACES_ROOT", str(tmp_path))
    cq_store.save_set("agent_task", {
        "suite": "t", "version": 1,
        "cases": [{"id": "Q1", "cq": "本体里有哪些类？", "expected_type": "retrieval"}],
    })
    return "agent_task"


def _write(event: str, content: dict, ws: str = "agent_task") -> dict:
    return training_service.training_write(ws, event, content)


def _round_items(round_id: str, ws: str = "agent_task", **kwargs) -> dict:
    return training_service.timeline(ws, round_id=round_id, **kwargs)


def _event_count(ws: str = "agent_task") -> int:
    return len(read_events(ws))


def test_round_opened_and_events_are_filtered_by_round(ws):
    """验收 1：开轮 + 同轮事件，按轮查询只回这一轮，条数与写入一致。"""
    _write("round_opened", {
        "round_id": "R01-x", "snapshot_ref": "snapshots/R01", "baseline": "v0.11.1",
        "note": "首轮试跑",
    })
    _write("gate_result", {"gate": "G1", "status": "pass", "round_id": "R01-x"})
    _write("evidence_recorded", {
        "kind": "manual", "evidence_ref": "evidence/x.json", "round_id": "R01-x",
    })
    _write("round_closed", {"round_id": "R01-x", "outcome": "closed"})

    body = _round_items("R01-x")
    assert len(body["items"]) == 4
    assert {item["round_id"] for item in body["items"]} == {"R01-x"}
    assert body["round"]["id"] == "R01-x"
    assert body["round"]["event_count"] == 4
    assert body["round"]["opened"] is True
    assert body["round"]["closed"] is True
    assert body["round"]["outcome"] == "closed"
    assert body["round"]["warning"] == ""
    summaries = [item["summary"] for item in body["items"]]
    assert "开轮：R01-x：首轮试跑" in summaries
    assert "收轮：R01-x（已收口）" in summaries


def test_unassigned_events_are_excluded_from_round_and_queryable(ws):
    """验收 2 / 3：按轮查不到无轮事件；漏轮业务计入未归属，体验埋点单列。"""
    _write("round_opened", {"round_id": "R02-x"})
    _write("gate_result", {"gate": "G1", "status": "pass", "round_id": "R02-x"})
    _write("workbench_viewed", {"pending": False})
    _write("gate_result", {"gate": "G2", "status": "pass"})  # 真漏轮的业务事件

    round_body = _round_items("R02-x")
    assert len(round_body["items"]) == 2
    assert all(item["round_id"] == "R02-x" for item in round_body["items"])
    # #446：未归属统计覆盖四源，fixture 建集写的那条审计也在内。
    # #458：workbench_viewed 不计入漏轮，单独进 round_agnostic_by_source。
    assert round_body["unassigned_count"] == 2
    assert round_body["unassigned_by_source"]["training"] == 1
    assert round_body["unassigned_by_source"]["audit"] == 1
    assert round_body["round_agnostic_by_source"]["training"] == 1

    loose = _round_items(training_service.UNASSIGNED_ROUND)
    assert len(loose["items"]) == 3
    assert {item["source"] for item in loose["items"]} == {"training", "audit"}
    training_kinds = {
        item["kind"] for item in loose["items"] if item["source"] == "training"
    }
    assert training_kinds == {"workbench_viewed", "gate_result"}
    workbench = next(
        item for item in loose["items"] if item["kind"] == "workbench_viewed"
    )
    assert workbench["round_id"] == ""
    assert loose["round"] == {
        "id": "", "unassigned": True, "event_count": 2,
        "opened": False, "closed": False,
        "opened_count": 0, "closed_count": 0, "post_close_count": 0,
        "warning": "", "warning_text": "",
    }


def test_workbench_views_are_round_agnostic(ws):
    """验收 1：真人打开训练页两次，只进 round_agnostic，不污染漏轮统计。"""
    _write("round_opened", {"round_id": "R05"})
    _write("workbench_viewed", {"pending": False})
    _write("workbench_viewed", {"pending": True})

    body = _round_items("R05")
    assert body["unassigned_by_source"]["training"] == 0
    assert body["round_agnostic_by_source"]["training"] == 2
    # fixture 建集写的那条 seed 审计仍在未归属里。
    assert body["unassigned_count"] == 1


def test_case_suite_authored_is_observation_and_round_tracked(ws):
    """#463：整集入库事件归轮、进观测类，摘要不是空占位。"""
    _write("round_opened", {"round_id": "R07"})
    _write("case_suite_authored", {
        "suite": "第 2 轮整集", "summary": "8 题", "round_id": "R07",
    })

    body = _round_items("R07")
    item = next(i for i in body["items"] if i["kind"] == "case_suite_authored")
    assert item["category"] == "observations"
    assert item["summary"] == "整集入库：第 2 轮整集（8 题）"
    assert body["unassigned_by_source"]["training"] == 0


def test_invalid_round_values_are_rejected_without_writing(ws):
    """验收 3：非法收口状态 / 轮次标识返回 invalid_event，不落盘。"""
    before = _event_count()
    with pytest.raises(training_service.TrainingError) as bad_outcome:
        _write("round_closed", {"round_id": "R03", "outcome": "unknown"})
    assert bad_outcome.value.code == "invalid_event"
    with pytest.raises(training_service.TrainingError) as bad_round:
        _write("round_opened", {"round_id": "R 03"})
    assert bad_round.value.code == "invalid_event"
    with pytest.raises(training_service.TrainingError, match="round_id"):
        _write("round_opened", {"round_id": "R" * 65})
    with pytest.raises(training_service.TrainingError, match="round_id"):
        _write("workbench_viewed", {"pending": False, "round_id": "bad round"})
    with pytest.raises(training_service.TrainingError, match="snapshot_ref"):
        _write("round_opened", {"round_id": "R03", "snapshot_ref": " "})
    with pytest.raises(training_service.TrainingError, match="next_round"):
        _write("round_closed", {"round_id": "R03", "outcome": "carried", "next_round": ""})
    assert _event_count() == before


def test_round_without_opened_is_weakly_consistent(ws):
    """验收 4：不写开轮也能写同轮事件，但回读标记「无开轮记录」。"""
    _write("gate_result", {"gate": "G2", "status": "pass", "round_id": "R04"})
    body = _round_items("R04")
    assert len(body["items"]) == 1
    assert body["round"]["opened"] is False
    assert body["round"]["warning"] == "no_round_opened"
    assert "没有开轮记录" in body["round"]["warning_text"]


def test_round_combines_with_kinds_since_and_limit(ws):
    """验收 5：round 与 kinds / since / limit 组合过滤正确。"""
    _write("round_opened", {"round_id": "R05"})
    _write("gate_result", {"gate": "G1", "status": "pass", "round_id": "R05"})
    training_log.append_event("agent_task", "decision_asked", {
        "decision_id": "d-round", "kind": "expectation", "question": "口径？",
        "options": ["A", "B"], "recommended": "A", "reason": "A 与本体一致",
        "background": "确认口径", "round_id": "R05",
    }, actor_type="agent", actor="mcp")

    observations = _round_items("R05", kinds=["observations"])
    assert [item["kind"] for item in observations["items"]].sort() == [
        "gate_result", "round_opened",
    ].sort()
    decisions = _round_items("R05", kinds=["decisions"])
    assert [item["kind"] for item in decisions["items"]] == ["decision_asked"]

    future = _round_items("R05", since="2099-01-01T00:00:00+00:00")
    assert future["items"] == []
    assert future["round"]["event_count"] == 3

    limited = _round_items("R05", limit=1)
    assert len(limited["items"]) == 1


def test_legacy_write_without_round_id_is_unchanged(ws):
    """验收 6：旧客户端不传 round_id，事件结构与默认 timeline 行为不变。"""
    written = _write("workbench_viewed", {"pending": True})
    assert set(written) == {"event", "evidence_ref"}
    assert set(written["event"]) == set(training_log.EVENT_KEYS)
    assert "round_id" not in written["event"]["content"]
    assert written["event"]["content"]["pending"] is True

    body = training_service.timeline("agent_task", kinds=["observations"])
    assert [item["kind"] for item in body["items"]] == ["workbench_viewed"]
    # #458：打开工作台是体验埋点，不算漏轮业务。
    assert body["unassigned_count"] == 0
    assert body["unassigned_by_source"]["training"] == 0
    assert body["round_agnostic_by_source"]["training"] == 1
    assert "round" not in body


def test_timeline_pagination_slices_without_loss_or_duplication(ws, monkeypatch):
    """#766：offset / total 分页切片无重无漏，越界回空页，未归属统计仍按全量。"""
    from datetime import datetime, timedelta, timezone

    base = datetime(2026, 12, 1, 0, 0, 0, tzinfo=timezone.utc)
    tick = {"n": 0}

    def fake_now() -> str:
        value = base + timedelta(seconds=tick["n"])
        tick["n"] += 1
        return value.isoformat()

    monkeypatch.setattr(training_log, "_now", fake_now)

    _write("round_opened", {"round_id": "R40"})
    for index in range(43):
        _write("gate_result", {
            "gate": f"G{index % 4 + 1}", "status": "pass", "round_id": "R40",
        })
    _write("gate_result", {"gate": "G1", "status": "pass"})  # 漏轮业务
    _write("gate_result", {"gate": "G2", "status": "fail"})  # 漏轮业务
    _write("workbench_viewed", {"pending": False})  # 体验埋点，不计漏轮

    full = training_service.timeline(ws, limit=1000)
    all_items = training_service.timeline(ws, round_id="R40", limit=1000)["items"]
    total = training_service.timeline(ws)["total"]
    assert total == full["total"] == len(training_service.timeline(ws, limit=1000)["items"])
    assert full["offset"] == 0
    assert len(all_items) == 44  # round_opened + 43 gate_result

    first = training_service.timeline(ws, limit=5)
    assert len(first["items"]) == 5
    assert first["items"] == training_service.timeline(ws, limit=1000)["items"][:5]

    # 以 7 条为一页从头翻到尾，合起来与全量严格一致（无重、无漏、顺序不变）。
    key = lambda item: (item["source"], item["ref"], item["ts"], item["summary"])
    collected = []
    for offset in range(0, total, 7):
        page = training_service.timeline(ws, limit=7, offset=offset)
        assert page["total"] == total
        assert page["offset"] == offset
        assert len(page["items"]) == min(7, total - offset)
        collected.extend(key(item) for item in page["items"])
    assert collected == [key(item) for item in training_service.timeline(ws, limit=1000)["items"]]

    # 负 offset 归一为 0。
    clamped = training_service.timeline(ws, limit=3, offset=-9)
    assert clamped["offset"] == 0
    assert [key(item) for item in clamped["items"]] == [
        key(item) for item in training_service.timeline(ws, limit=3)["items"]
    ]

    # 越界（含等号边界）返回空页，但 total 与全量统计口径不变。
    beyond = training_service.timeline(ws, limit=10, offset=total + 5)
    assert beyond["items"] == []
    assert beyond["total"] == total
    edge = training_service.timeline(ws, limit=10, offset=total)
    assert edge["items"] == []
    for body in (first, beyond, edge):
        # fixture 建集写的一条审计也计入全量未归属：2 条漏轮业务 + 1 条审计。
        assert body["unassigned_count"] == full["unassigned_count"] == 3
        assert body["unassigned_by_source"] == full["unassigned_by_source"]
        assert body["round_agnostic_by_source"] == full["round_agnostic_by_source"]
        assert body["unassigned_by_source"]["training"] == 2
        assert body["round_agnostic_by_source"]["training"] == 1

    # 轮次过滤下同样按切片分页，轮次回读标记不随页变化。
    round_first = _round_items("R40", limit=10, offset=0)
    round_last = _round_items("R40", limit=10, offset=40)
    assert round_first["total"] == round_last["total"] == len(all_items) == 44
    assert len(round_first["items"]) == 10
    assert len(round_last["items"]) == 4
    assert round_first["round"]["event_count"] == round_last["round"]["event_count"] == 44
    combined = round_first["items"] + round_last["items"]
    assert len({key(item) for item in combined}) == len(combined)


def test_rest_and_mcp_timeline_expose_round_filter(ws):
    """REST / MCP 两个入口都透传 round_id，并返回回读标记。"""
    _write("round_opened", {"round_id": "R06"})
    _write("gate_result", {"gate": "G1", "status": "pass", "round_id": "R06"})

    client = TestClient(M.app)
    body = client.get("/api/domains/current/cq/timeline?round=R06").json()
    assert len(body["items"]) == 2
    assert body["round"]["opened"] is True

    server = mcp_server.build_cq_server(lambda: None, lambda: ("agent_task", None))
    result = asyncio.run(server.call_tool("cq_timeline", {"round_id": "R06"}))
    payload = result.structured_content
    if payload is None:
        payload = json.loads(result.content[0].text)
    assert len(payload["items"]) == 2
    assert payload["round"]["id"] == "R06"


def test_reserved_round_id_is_rejected(ws):
    """#468：保留值 __unassigned__ 不能被当成真实轮次号。"""
    with pytest.raises(ValueError, match="保留"):
        training_log.validate_round_id("__unassigned__")
    with pytest.raises(training_service.TrainingError, match="保留"):
        _write("round_opened", {"round_id": "__unassigned__"})

    client = TestClient(M.app)
    response = client.post(
        "/api/domains/current/cq/rounds", json={"round_id": "__unassigned__"},
    )
    assert response.status_code == 400
    assert "保留" in response.text


def test_round_view_reports_repeat_open_close_and_post_close(ws):
    """#468：重复开收与收口后追加如实计数，不静默吞掉。"""
    _write("round_opened", {"round_id": "R08"})
    _write("round_opened", {"round_id": "R08"})
    _write("gate_result", {"gate": "G1", "status": "pass", "round_id": "R08"})
    _write("round_closed", {"round_id": "R08", "outcome": "closed"})
    _write("gate_result", {"gate": "G2", "status": "pass", "round_id": "R08"})

    view = _round_items("R08")["round"]
    assert view["opened_count"] == 2
    assert view["closed_count"] == 1
    assert view["post_close_count"] == 1
    assert view["outcome"] == "closed"


def test_rounds_endpoint_and_open_close(ws):
    """#466：轮次清单 / 开轮 / 收轮三个 HTTP 出口。"""
    client = TestClient(M.app)
    opened = client.post("/api/domains/current/cq/rounds", json={
        "round_id": "R09", "note": "本轮目标：补齐收口依据",
    })
    assert opened.status_code == 200, opened.text
    body = opened.json()
    assert body["current_round"] == "R09"
    entry = next(item for item in body["rounds"] if item["round_id"] == "R09")
    assert entry["opened_count"] == 1
    assert entry["is_current"] is True
    assert body["event"]["event"] == "round_opened"
    assert body["event"]["content"]["note"] == "本轮目标：补齐收口依据"

    listed = client.get("/api/domains/current/cq/rounds")
    assert listed.status_code == 200
    assert listed.json()["current_round"] == "R09"

    closed = client.post("/api/domains/current/cq/rounds/R09/close", json={
        "outcome": "carried", "next_round": "R10", "note": "顺延到下一轮",
    })
    assert closed.status_code == 200, closed.text
    entry = next(item for item in closed.json()["rounds"] if item["round_id"] == "R09")
    assert entry["closed_count"] == 1
    assert entry["outcome"] == "carried"
    assert entry["next_round"] == "R10"
    assert entry["note"] == "顺延到下一轮"


def test_rounds_endpoint_filters_kinds(ws):
    """#531：缺省只回 CQ 轮；显式 kind 才取得到 IR- 改进轮。

    同一份 `training_log` 投影被 CQ 页与改进页共用——前缀已能无歧义区分，
    读侧按视图过滤，CQ 页的轮次下拉与建议轮号计数不再被改进轮挤占。
    """
    client = TestClient(M.app)
    _write("round_opened", {"round_id": "R13-MVP-20261207"})
    _write("round_opened", {"round_id": "IR-20261207-01"})

    default = client.get("/api/domains/current/cq/rounds")
    assert default.status_code == 200, default.text
    body = default.json()
    assert [item["round_id"] for item in body["rounds"]] == ["R13-MVP-20261207"]
    assert body["current_round"] == "R13-MVP-20261207"
    assert len(body["rounds"]) == 1

    improvement = client.get("/api/domains/current/cq/rounds?kind=improvement")
    assert improvement.status_code == 200, improvement.text
    assert [item["round_id"] for item in improvement.json()["rounds"]] == [
        "IR-20261207-01",
    ]
    assert improvement.json()["current_round"] == "IR-20261207-01"

    all_rounds = client.get("/api/domains/current/cq/rounds?kind=all")
    assert all_rounds.status_code == 200, all_rounds.text
    assert {item["round_id"] for item in all_rounds.json()["rounds"]} == {
        "R13-MVP-20261207", "IR-20261207-01",
    }
    assert all_rounds.json()["current_round"] == "IR-20261207-01"

    bad = client.get("/api/domains/current/cq/rounds?kind=oops")
    assert bad.status_code == 400
    assert "kind" in bad.json()["detail"]


def test_round_scoped_runs_cache_coverage_metrics_and_cases(ws):
    """#467：回归缓存 / runs / coverage / metrics / 按轮反查都有轮次口径。"""
    run_round = {
        "ran_at": "2026-12-05T10:00:00+00:00", "suite": "t",
        "total": 1, "pass": 1, "fail": 0, "cannot_tell": 0, "not_tested": 0,
        "coverage_real": 1.0, "cases": [{"id": "Q1", "state": "pass"}],
        "round_id": "R11",
    }
    run_other = {
        **run_round, "ran_at": "2026-12-05T11:00:00+00:00", "round_id": "R12",
    }
    cq_store.save_run(ws, run_round)
    cq_store.record_run_cache(ws, run_round)
    cq_store.save_run(ws, run_other)
    cq_store.record_run_cache(ws, run_other)
    cache = cq_store.get_set(ws)["cases"][0]["coverage_cache"]
    assert cache["round_id"] == "R12"  # 缓存仍是最新一次，但标明来源轮次

    client = TestClient(M.app)
    runs = client.get("/api/domains/current/cq/runs?round=R11")
    assert runs.status_code == 200, runs.text
    assert [run["round_id"] for run in runs.json()["runs"]] == ["R11"]

    _write("case_authored", {"case_id": "Q1", "round_id": "R11"})
    cases = client.get("/api/domains/current/cq/rounds/R11/cases")
    assert cases.status_code == 200, cases.text
    assert cases.json()["case_ids"] == ["Q1"]

    coverage = client.get("/api/domains/current/cq/coverage?round=R11")
    assert coverage.status_code == 200, coverage.text
    assert coverage.json()["round_id"] == "R11"
    assert coverage.json()["summary"]["cases"] == 1

    metrics = client.get("/api/domains/current/cq/metrics?round=R11")
    assert metrics.status_code == 200, metrics.text
    assert metrics.json()["round_id"] == "R11"


def test_round_filters_reject_reserved_value(ws):
    """#468：读端点的轮次参数同样拒绝保留值。"""
    client = TestClient(M.app)
    for path in (
        "/api/domains/current/cq/runs?round=__unassigned__",
        "/api/domains/current/cq/coverage?round=__unassigned__",
        "/api/domains/current/cq/metrics?round=__unassigned__",
        "/api/domains/current/cq/rounds/__unassigned__/cases",
    ):
        response = client.get(path)
        assert response.status_code == 400, path
        assert "保留" in response.text


def _ask_decision(ws: str, round_id: str, question: str) -> dict:
    payload = {
        "kind": "expectation", "question": question, "options": ["A", "B"],
        "recommended": "A", "reason": "理由", "background": "背景",
    }
    if round_id:
        payload["round_id"] = round_id
    return training_service.decide(ws, "ask", payload)


def test_resume_projects_and_filters_round(ws):
    """#470：决策投影带 round_id；resume 按轮只返回该轮待决。"""
    in_round = _ask_decision(ws, "R20", "本轮的问题")
    legacy = _ask_decision(ws, "", "未归属的问题")

    client = TestClient(M.app)
    body = client.get("/api/domains/current/cq/resume?round=R20").json()
    assert [item["decision_id"] for item in body["pending_decisions"]] == [in_round["decision_id"]]
    assert body["pending_decisions"][0]["round_id"] == "R20"
    assert body["counts"]["pending"] == 1

    loose = client.get("/api/domains/current/cq/resume?round=__unassigned__").json()
    assert [item["decision_id"] for item in loose["pending_decisions"]] == [legacy["decision_id"]]
    assert loose["pending_decisions"][0]["round_id"] == ""

    everything = client.get("/api/domains/current/cq/resume").json()
    all_ids = {item["decision_id"] for item in everything["pending_decisions"]}
    assert {in_round["decision_id"], legacy["decision_id"]} <= all_ids


def test_regression_run_cache_and_run_carry_round(ws):
    """#471：界面传入的 round_id 落进 run 与 coverage_cache。"""
    client = TestClient(M.app)
    response = client.post(
        "/api/domains/current/cq/regression/run", json={"round_id": "R21"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["round_id"] == "R21"
    run = cq_store.list_runs(ws, limit=1)[0]
    assert run["round_id"] == "R21"
    cache = cq_store.get_set(ws)["cases"][0]["coverage_cache"]
    assert cache["round_id"] == "R21"
