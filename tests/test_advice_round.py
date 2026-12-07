"""图谱改进轮：轮号归属（#512）与收口判据（#514）。"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import api.main as M
from advice import store
from cq import advice_rounds, improvement_criteria as ic, training_service
from cq.training_log import read_events

WS = "agent_task"


@pytest.fixture()
def ws(monkeypatch, tmp_path):
    monkeypatch.setenv("ONTOLOGY_WORKSPACES_ROOT", str(tmp_path))
    return WS


@pytest.fixture()
def client(ws, restore_engine):
    return TestClient(M.app)


def _payload(title: str = "补一条公理") -> dict:
    return {
        "title": title,
        "category": "axiom",
        "diff": {"classes": [{"id": "X"}]},
        "source": [{"kind": "text", "ref": "测试"}],
        "why": "测试",
        "expected": "可机检",
        "risk": "低",
    }


def _create(title: str = "补一条公理") -> dict:
    return store.create(WS, _payload(title))["proposal"]


def _open(client) -> str:
    response = client.post("/api/domains/current/advice/round/open", json={})
    assert response.status_code == 200, response.text
    return response.json()["round_id"]


# ---------------- #512 轮号与归属 ----------------


def test_round_ids_are_daily_sequence(client):
    """验收 1：当日首次 -01，第二次 -02。"""
    first = _open(client)
    second = _open(client)
    assert first.startswith("IR-")
    assert first.endswith("-01")
    assert second.endswith("-02")
    assert first != second


def test_round_views_keep_cq_and_improvement_apart(client, ws):
    """#531：改进轮 endpoint 的轮次清单只含 IR- 轮，CQ 轮留在 CQ 视图。"""
    training_service.training_write(WS, "round_opened", {
        "round_id": "R13-MVP-20261207",
    })
    opened = client.post("/api/domains/current/advice/round/open", json={})
    assert opened.status_code == 200, opened.text
    body = opened.json()
    rid = body["round_id"]
    assert [item["round_id"] for item in body["rounds"]] == [rid]
    assert body["current_round"] == rid

    closed = client.post(
        "/api/domains/current/advice/round/close", json={"round_id": rid},
    )
    assert closed.status_code == 200, closed.text
    assert [item["round_id"] for item in closed.json()["rounds"]] == [rid]

    cq = client.get("/api/domains/current/cq/rounds")
    assert [item["round_id"] for item in cq.json()["rounds"]] == ["R13-MVP-20261207"]


def test_proposal_gets_current_round_and_reads_back(client):
    """验收 4：新建建议带当前轮号，详情读回同值。"""
    rid = _open(client)
    proposal = _create()
    assert proposal["round_id"] == rid
    detail = client.get(f"/api/domains/current/advice/{proposal['id']}").json()
    assert detail["proposal"]["round_id"] == rid


def test_create_without_open_round_is_empty_not_error(ws):
    """验收 4：无打开轮时字段为空串，不报错。"""
    proposal = _create("没有开轮")
    assert proposal["round_id"] == ""


def test_timeline_isolated_between_ir_and_cq_rounds(client, ws):
    """验收 2：IR 轮与 CQ 轮按 round_id 各自过滤，不串。"""
    ir = _open(client)
    _create("IR 轮建议")
    cq_round = "R13-MVP-20261207"
    training_service.training_write(WS, "round_opened", {"round_id": cq_round})
    training_service.training_write(WS, "gate_result", {
        "gate": "G1", "status": "pass", "round_id": cq_round,
    })

    ir_items = training_service.timeline(WS, round_id=ir, limit=1000)["items"]
    cq_items = training_service.timeline(WS, round_id=cq_round, limit=1000)["items"]
    assert all(item["round_id"] == ir for item in ir_items)
    assert all(item["round_id"] == cq_round for item in cq_items)
    # IR 轮里只有本轮开轮事件与建议事件，没有 CQ 轮的 gate_result。
    assert any(item["source"] == "advice" for item in ir_items)
    assert all(item["kind"] != "gate_result" for item in ir_items)
    assert {item["source"] for item in cq_items} == {"training"}


def test_cross_round_disposition_does_not_overwrite_attribution(client):
    """验收 5：第 1 轮建议在第 2 轮处置，归属轮不变、事件带第 2 轮。"""
    first = _open(client)
    proposal = _create("跨轮建议")
    client.post("/api/domains/current/advice/round/close", json={"round_id": first})

    second = _open(client)
    disposed = client.post(
        f"/api/domains/current/advice/{proposal['id']}/disposition",
        json={"action": "defer", "note": "下轮再看"},
    )
    assert disposed.status_code == 200, disposed.text

    saved = store.get(WS, proposal["id"])
    assert saved["round_id"] == first
    assert saved["events"][-1]["round_id"] == second

    second_items = training_service.timeline(WS, round_id=second, limit=1000)["items"]
    assert any(
        item["source"] == "advice" and item["ref"] == proposal["id"] for item in second_items
    )
    first_items = training_service.timeline(WS, round_id=first, limit=1000)["items"]
    assert any(
        item["source"] == "advice" and item["kind"] == "submit" for item in first_items
    )


def test_zero_advice_round_has_only_open_and_close(client):
    """验收 6：零建议轮开 → 直接收，时间线 2 条。"""
    rid = _open(client)
    response = client.post(
        "/api/domains/current/advice/round/close", json={"round_id": rid},
    )
    assert response.status_code == 200, response.text
    assert response.json()["outcome"] == "closed"
    items = training_service.timeline(WS, round_id=rid, limit=1000)["items"]
    assert sorted(item["kind"] for item in items) == ["round_closed", "round_opened"]


def test_invalid_close_outcome_is_422(client):
    """验收 3：outcome 非法值在请求层被拒（422），不静默落盘。"""
    rid = _open(client)
    before = len(read_events(WS))
    response = client.post(
        "/api/domains/current/advice/round/close",
        json={"round_id": rid, "outcome": "maybe"},
    )
    assert response.status_code == 422
    assert len(read_events(WS)) == before


def test_round_id_required_for_close(client):
    rid = _open(client)
    response = client.post(
        "/api/domains/current/advice/round/close", json={"round_id": ""},
    )
    assert response.status_code in {400, 422}
    # 未收口，轮次仍打开
    assert training_service.current_advice_round(WS) == rid


# ---------------- #514 判据纯函数 ----------------


def _advice_item(pid: str, action: str, at: str, round_id: str, *, actor_type="human") -> dict:
    return {
        "source": "advice", "category": "advice", "kind": action, "ts": at,
        "ref": pid, "round_id": round_id, "actor_type": actor_type,
        "content": {"at": at, "round_id": round_id},
    }


def _run(round_id: str, passed: int, states: dict[str, str], run_id: str) -> dict:
    return {
        "run_id": run_id, "round_id": round_id, "pass": passed,
        "total": len(states),
        "cases": [{"id": cid, "short_id": cid, "state": state} for cid, state in states.items()],
    }


def test_coverage_pass_and_fail_with_missing_proposal():
    proposals = [{
        "id": "P1", "round_id": "IR-x",
        "events": [{"action": "submit", "at": "t1"}, {"action": "defer", "at": "t2", "round_id": "IR-x"}],
    }]
    items = [_advice_item("P1", "submit", "t1", "IR-x"), _advice_item("P1", "defer", "t2", "IR-x")]
    assert ic.check_event_coverage("IR-x", items, proposals)["result"] == "pass"

    result = ic.check_event_coverage("IR-x", items[:1], proposals)
    assert result["result"] == "fail"
    assert "P1/defer" in result["note"]


def test_human_adoption_fails_for_agent_or_adoption_tool():
    items = [_advice_item("P1", "approve_apply", "t1", "IR-x", actor_type="agent")]
    result = ic.check_human_adoption("IR-x", items, ())
    assert result["result"] == "fail"
    assert "P1" in result["note"]

    tool_result = ic.check_human_adoption("IR-x", [], ("ontology_advice_apply",))
    assert tool_result["result"] == "fail"
    assert "ontology_advice_apply" in tool_result["note"]


def test_write_audit_requires_all_fields():
    good = [{
        "proposal_id": "P1", "outcome": "ok",
        "before_hash": "a", "after_hash": "b", "reason": "采纳",
    }]
    assert ic.check_write_audit("IR-x", good, ["P1"])["result"] == "pass"

    broken = [{**good[0], "before_hash": ""}]
    result = ic.check_write_audit("IR-x", broken, ["P1"])
    assert result["result"] == "fail"
    assert "P1" in result["note"]

    assert ic.check_write_audit("IR-x", [], ["P1"])["result"] == "not_applicable"


def test_regression_boundaries():
    baseline = _run("IR-old", 8, {"Q1": "pass", "Q2": "pass", "Q3": "pass"}, "r0")
    current = _run("IR-x", 6, {"Q1": "fail", "Q2": "fail", "Q3": "pass"}, "r1")

    failed = ic.check_regression_not_degraded(
        "IR-x", [current], [baseline], has_write=True,
    )
    assert failed["result"] == "fail"
    assert "Q1" in failed["note"] and "Q2" in failed["note"]

    same = _run("IR-x", 8, {"Q1": "pass", "Q2": "pass", "Q3": "pass"}, "r2")
    assert ic.check_regression_not_degraded(
        "IR-x", [same], [baseline], has_write=True,
    )["result"] == "pass"

    assert ic.check_regression_not_degraded(
        "IR-x", [], [baseline], has_write=False,
    )["result"] == "not_applicable"

    assert ic.check_regression_not_degraded(
        "IR-x", [current], [], has_write=True,
    )["result"] == "unverified"


def _timed(
    run_id: str,
    ran_at: str,
    passed: int,
    total: int = 8,
    *,
    round_id: str = "IR-x",
) -> dict:
    """带写盘时间的回归 run（#522）；`total` 与通过数可分开指定以测规模校验。"""
    states = {
        f"Q{i}": ("pass" if i <= passed else "fail")
        for i in range(1, total + 1)
    }
    return {
        "run_id": run_id, "round_id": round_id, "pass": passed, "total": total,
        "ran_at": ran_at,
        "cases": [
            {"id": cid, "short_id": cid, "state": state}
            for cid, state in states.items()
        ],
    }


# #522：写盘时间窗为 (首次, 末次) 两次成功写盘的 ts。
WRITE_TS = ("2026-12-07T10:00:00+00:00", "2026-12-07T10:05:00+00:00")


def test_regression_uses_write_window_not_history_position():
    """验收 1 / 2：基线按写盘时间取，而非历史列表第一条。

    历史第一条是更晚（写盘后）的 8/8；旧实现会拿它当基线判 fail。
    按时间窗应取写盘前最近的 6/8，判 pass；颠倒历史顺序结论不变。
    """
    before = _timed("r-before", "2026-12-07T09:00:00+00:00", 6, 8, round_id="IR-old")
    late = _timed("r-late", "2026-12-07T11:00:00+00:00", 8, 8, round_id="IR-late")
    after = _timed("r-after", "2026-12-07T12:00:00+00:00", 7, 8)

    def result(history):
        return ic.check_regression_not_degraded(
            "IR-x", [after], history, has_write=True, write_ts=WRITE_TS,
        )

    first = result([late, before])
    assert first["result"] == "pass"
    assert "基线 6" in first["note"]

    reversed_order = result([before, late])
    assert reversed_order["result"] == "pass"
    assert reversed_order["note"] == first["note"]


def test_regression_baseline_after_first_write_is_missing():
    """验收 3：写盘后跑过回归（写在历史里）不能当基线，判 unverified。"""
    late = _timed("r-late", "2026-12-07T11:00:00+00:00", 8, 8, round_id="IR-late")
    after = _timed("r-after", "2026-12-07T12:00:00+00:00", 7, 8)

    result = ic.check_regression_not_degraded(
        "IR-x", [after], [late], has_write=True, write_ts=WRITE_TS,
    )
    assert result["result"] == "unverified"
    assert "基线缺失" in result["note"]


def test_regression_after_last_write_missing_is_distinguishable():
    """验收 4：末次写盘后没有 run → unverified，note 与「基线缺失」可区分。"""
    before = _timed("r-before", "2026-12-07T09:00:00+00:00", 6, 8, round_id="IR-old")

    result = ic.check_regression_not_degraded(
        "IR-x", [], [before], has_write=True, write_ts=WRITE_TS,
    )
    assert result["result"] == "unverified"
    assert "写盘后没有回归 run" in result["note"]
    assert "基线缺失" not in result["note"]


def test_regression_incomparable_totals_is_unverified_with_both_numbers():
    """验收 5：题集规模不同 → unverified，note 含两个规模数字，不判退化。"""
    before = _timed("r-before", "2026-12-07T09:00:00+00:00", 8, 8, round_id="IR-old")
    subset = _timed("r-subset", "2026-12-07T12:00:00+00:00", 2, 2)

    result = ic.check_regression_not_degraded(
        "IR-x", [subset], [before], has_write=True, write_ts=WRITE_TS,
    )
    assert result["result"] == "unverified"
    assert "本轮 2" in result["note"] and "基线 8" in result["note"]
    assert "不可比" in result["note"]


def test_regression_zero_write_stays_not_applicable():
    """验收 6：零写盘仍 not_applicable，与时间窗无关。"""
    result = ic.check_regression_not_degraded(
        "IR-x", [], [], has_write=False, write_ts=WRITE_TS,
    )
    assert result["result"] == "not_applicable"


def test_write_audit_blocked_only_is_not_no_write():
    """验收 7：有 blocked 无 ok → not_applicable，note 说「被拦截」。"""
    blocked = [{"proposal_id": "P1", "outcome": "blocked"}]
    result = ic.check_write_audit("IR-x", blocked, ["P1"])
    assert result["result"] == "not_applicable"
    assert "被拦截" in result["note"]
    assert "本轮无写盘" != result["note"]


def test_regression_without_write_ts_keeps_previous_round_semantics():
    """验收 8：不传 write_ts → 按上一轮对比，note 注明退化口径。"""
    before = _run("IR-old", 6, {"Q1": "pass", "Q2": "pass", "Q3": "pass"}, "r0")
    after = _run("IR-x", 7, {"Q1": "pass", "Q2": "pass", "Q3": "pass"}, "r1")

    result = ic.check_regression_not_degraded(
        "IR-x", [after], [before], has_write=True,
    )
    assert result["result"] == "pass"
    assert "按上一轮对比" in result["note"]


def test_regression_same_second_is_ambiguous_not_guessed():
    """验收 9：写盘与回归同一秒 → unverified，说明无法分辨先后，不猜。"""
    same = _timed("r-same", WRITE_TS[0], 7, 8)

    result = ic.check_regression_not_degraded(
        "IR-x", [same], [], has_write=True, write_ts=WRITE_TS,
    )
    assert result["result"] == "unverified"
    assert "同一秒" in result["note"]


def test_evaluate_derives_write_window_from_ok_audit():
    """验收 1 的编排侧：evaluate 从成功写盘 ts 派生时间窗并据此判 C4。"""
    rid = "IR-20261207-01"
    proposal = {
        "id": "P1", "round_id": rid,
        "events": [{"action": "submit", "at": "2026-12-07T09:00:00+00:00"}],
    }
    timeline = [{
        "source": "advice", "kind": "submit", "ref": "P1", "round_id": rid,
        "ts": "2026-12-07T09:00:00+00:00",
        "content": {"at": "2026-12-07T09:00:00+00:00"},
    }]
    audit = [{
        "proposal_id": "P1", "outcome": "ok",
        "ts": "2026-12-07T10:00:00+00:00",
        "before_hash": "a", "after_hash": "b", "reason": "采纳",
    }]
    results = ic.evaluate(
        rid,
        timeline_items=timeline,
        proposals=[proposal],
        audit_entries=audit,
        round_runs=[_timed("r-after", "2026-12-07T12:00:00+00:00", 7, 8, round_id=rid)],
        history_runs=[
            _timed("r-late", "2026-12-07T11:00:00+00:00", 8, 8, round_id="IR-late"),
            _timed("r-before", "2026-12-07T09:00:00+00:00", 6, 8, round_id="IR-old"),
        ],
        has_write=True,
    )
    c4 = next(r for r in results if r["criterion"] == "regression_not_degraded")
    assert c4["result"] == "pass"
    assert "基线 6" in c4["note"]
    assert "未提供写盘时间" not in c4["note"]


def test_failed_criterion_recommends_carried_and_writes_note(client, ws, monkeypatch):
    """验收 7：存在 fail → 推荐 carried，round_closed.note 带失败判据。"""
    rid = _open(client)
    _create("时间线会漏一条的建议")
    # 人为制造 C1 反向：建议资产里有 submit，但按轮时间线漏掉这条。
    real_timeline = training_service.timeline

    def fake_timeline(ontology_id, **kwargs):
        body = real_timeline(ontology_id, **kwargs)
        if kwargs.get("round_id") == rid:
            body = {
                **body,
                "items": [
                    item for item in body.get("items") or []
                    if not (item.get("source") == "advice" and item.get("kind") == "submit")
                ],
            }
        return body

    monkeypatch.setattr(training_service, "timeline", fake_timeline)

    response = client.post(
        "/api/domains/current/advice/round/close", json={"round_id": rid},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["recommended_outcome"] == "carried"
    assert body["outcome"] == "carried"
    assert "advice_event_coverage" in body["event"]["content"]["note"]

    items = training_service.timeline(WS, round_id=rid, limit=1000)["items"]
    closed = next(item for item in items if item["kind"] == "round_closed")
    assert "未通过判据" in closed["content"]["note"]


def test_all_pass_recommends_closed_and_slugs_are_stable(client):
    """验收 6 / 7：正常轮推荐 closed；两个轮次的判据 slug 完全一致。"""
    first = _open(client)
    _create("正常建议一")
    one = client.post("/api/domains/current/advice/round/close", json={"round_id": first})
    assert one.status_code == 200, one.text
    assert one.json()["recommended_outcome"] == "closed"

    second = _open(client)
    _create("正常建议二")
    two = client.post("/api/domains/current/advice/round/close", json={"round_id": second})
    assert two.status_code == 200, two.text

    def slugs(round_id: str) -> set[str]:
        items = training_service.timeline(
            WS, round_id=round_id, kinds=["criterion_result"], limit=1000,
        )["items"]
        return {item["content"]["criterion"] for item in items}

    assert slugs(first) == set(ic.CRITERION_SLUGS) == slugs(second)


def test_close_override_records_reason(client):
    rid = _open(client)
    _create("覆盖推荐值")
    response = client.post(
        "/api/domains/current/advice/round/close",
        json={"round_id": rid, "outcome": "abandoned", "note": "范围调整"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["outcome"] == "abandoned"
    assert "人工覆盖推荐值" in body["event"]["content"]["note"]


def test_mcp_round_tools_are_registered_and_work(ws):
    """#512：MCP 一对工具走同一写入路径。"""
    import importlib.util
    import os

    spec = importlib.util.spec_from_file_location(
        "_advice_round_tools_test",
        os.path.join(os.path.dirname(os.path.dirname(__file__)), "mcp", "advice_tools.py"),
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    class FakeServer:
        def __init__(self):
            self.tools = {}

        def tool(self, *args, **kwargs):
            def deco(fn):
                self.tools[fn.__name__] = fn
                return fn
            return deco

    server = FakeServer()
    module.register_tools(server, lambda: M.DOMAINS.current().engine, lambda: (WS, "agent_task", []))
    opened = server.tools["advice_round_open"](note="MCP 开轮")
    assert opened["ok"] is True
    rid = opened["round_id"]
    closed = server.tools["advice_round_close"](round_id=rid)
    assert closed["ok"] is True
    assert closed["outcome"] == "closed"
