"""CQ 集受管存储与 REST（#150）：空集、导入导出、概览两档覆盖率。"""

import json

import pytest
from fastapi.testclient import TestClient

from cq import cq_store, training_log, training_service
import api.main as M


# #750：agent_task 领域包种子声明了运行时夹具，整集导入需与之一致。
FIXTURE = {
    "id": "edge_today",
    "kind": "valid_until_today",
    "holder": "edge_agent_today",
    "issued_by": "sec_team",
    "label": "当天到期合规认证（R2a 边界例载体）",
}


@pytest.fixture()
def client(tmp_path, monkeypatch):
    # 每次用独立工作区根，避免与其他用例的 CQ 集互相影响。
    monkeypatch.setenv("ONTOLOGY_WORKSPACES_ROOT", str(tmp_path))
    return TestClient(M.app)


def test_assertion_summary_speaks_business_language():
    """#210：断言读视图用「是 / 否 / 几条 / 列举」表达，不暴露判分类型名。"""
    assert cq_store.assertion_summary(None) == "还没有可自动验收的检查"
    assert "是" in cq_store.assertion_summary({"query": "ASK {}", "expect": True})
    assert "3 条" in cq_store.assertion_summary(
        {"query": "SELECT {}", "expect": {"type": "count", "value": 3}})
    values = cq_store.assertion_summary(
        {"query": "SELECT {}", "expect": {"type": "values", "values": ["甲", "乙"]}})
    assert "甲、乙" in values
    contains = cq_store.assertion_summary(
        {"query": "SELECT {}", "expect": {"type": "contains", "values": ["甲"]}})
    assert "包含" in contains
    for summary in (values, contains):
        assert "type" not in summary and "values" not in summary


def test_empty_set_is_a_formal_skeleton(tmp_path, monkeypatch):
    monkeypatch.setenv("ONTOLOGY_WORKSPACES_ROOT", str(tmp_path))
    data = cq_store.get_set("no-such-workspace")
    assert data["cases"] == []
    view = cq_store.build_view(M.ENGINE, data)
    assert view["summary"]["total"] == 0
    assert view["summary"]["coverage_light"] == 0.0
    assert view["summary"]["coverage_real"] == 0.0


def test_import_then_export_roundtrips_verbatim(client):
    payload = {
        "suite": "demo",
        "version": 1,
        "fixtures": [FIXTURE],
        "cases": [
            {
                "id": "Q1",
                "cq": "哪些智能体可以执行「登录模块开发」？",
                "expected_type": "retrieval",
                "status": "active",
            },
            {
                "id": "Q2",
                "cq": "这条结论凭什么成立？",
                "expected_type": "derived",
                "status": "draft",
                "regression": {"query": "ASK { ?s ?p ?o }", "expect": True},
                "coverage_cache": {"conclusion": 2, "ran_at": "2026-11-14T00:00:00"},
            },
        ],
    }
    raw = json.dumps(payload, ensure_ascii=False, indent=2)
    r = client.post(
        "/api/domains/current/cq/import",
        files={"file": ("cq_set.json", raw.encode("utf-8"), "application/json")},
    )
    assert r.status_code == 200, r.text
    assert r.json()["cases"] == 2

    view = client.get("/api/domains/current/cq/set").json()
    assert view["suite"] == "demo"
    assert view["summary"]["total"] == 2
    assert view["summary"]["by_type"] == {"derived": 1, "retrieval": 1}
    assert view["summary"]["by_status"] == {"active": 1, "draft": 1}
    # 两档覆盖率分开计算：定位到的题数 / 有回归且上次结论 > 0 的题数
    assert 0 <= view["summary"]["coverage_light"] <= 1
    assert 0 <= view["summary"]["coverage_real"] <= 1
    q2 = next(case for case in view["cases"] if case["id"] == "Q2")
    assert q2["answerable"] is True
    assert q2["regression"]["query"] == "ASK { ?s ?p ?o }"
    assert "located" in q2 and "location" in q2

    exported = client.get("/api/domains/current/cq/export")
    assert exported.status_code == 200
    assert exported.text == raw


def test_put_overwrites_whole_set(client):
    r = client.put(
        "/api/domains/current/cq/set",
        json={"suite": "put", "version": 1, "cases": [{"id": "Q1", "cq": "本体里有哪些类？"}]},
    )
    assert r.status_code == 200, r.text
    assert r.json()["cases"][0]["id"] == "Q1"
    assert client.get("/api/domains/current/cq/set").json()["suite"] == "put"


def test_fixtures_must_match_package_seed(client):
    """#750：整集保存 / 导入声明的 fixtures 必须与领域包种子一致。"""
    bad = client.put(
        "/api/domains/current/cq/set",
        json={
            "suite": "bad-fixtures", "version": 1,
            "fixtures": [{**FIXTURE, "holder": "dev_agent"}],
            "cases": [{"id": "Q1", "cq": "本体里有哪些类？"}],
        },
    )
    assert bad.status_code == 400, bad.text
    assert "fixtures 与领域包种子不一致" in bad.json()["detail"]
    # 未显式声明 fixtures 的保存按种子补齐，避免再次漂移
    okay = client.put(
        "/api/domains/current/cq/set",
        json={"suite": "ok", "version": 1, "cases": [{"id": "Q1", "cq": "本体里有哪些类？"}]},
    )
    assert okay.status_code == 200, okay.text
    ontology_id, _ = M._cq_identity()
    assert cq_store.get_set(ontology_id)["fixtures"] == [FIXTURE]


def test_invalid_import_is_400(client):
    r = client.post(
        "/api/domains/current/cq/import",
        files={"file": ("bad.json", b'{"cases": "not-a-list"}', "application/json")},
    )
    assert r.status_code == 400
    r = client.post(
        "/api/domains/current/cq/import",
        files={"file": ("bad.json", b"not json", "application/json")},
    )
    assert r.status_code == 400


def test_case_crud_and_audit(client):
    raw = json.dumps({
        "suite": "crud",
        "version": 1,
        "fixtures": [FIXTURE],
        "cases": [{"id": "Q1", "cq": "原来的题干", "status": "draft"}],
    })
    client.post(
        "/api/domains/current/cq/import",
        files={"file": ("cq_set.json", raw.encode("utf-8"), "application/json")},
    )

    added = client.post("/api/domains/current/cq/cases", json={
        "cq": "新题：本体里有哪些类？", "status": "active", "expected_type": "retrieval",
    })
    assert added.status_code == 200, added.text
    new_id = added.json()["case"]["id"]
    assert new_id

    patched = client.patch(f"/api/domains/current/cq/cases/{new_id}", json={
        "cq": "改过的题干", "status": "active",
    })
    assert patched.status_code == 200, patched.text
    assert patched.json()["case"]["cq"] == "改过的题干"

    view = client.get("/api/domains/current/cq/set").json()
    assert any(case["id"] == new_id and case["cq"] == "改过的题干" for case in view["cases"])

    removed = client.delete(f"/api/domains/current/cq/cases/{new_id}")
    assert removed.status_code == 200, removed.text
    assert all(case["id"] != new_id for case in client.get("/api/domains/current/cq/set").json()["cases"])

    ontology_id, _ = M._cq_identity()
    audit = (M.cq_store.audit_path(ontology_id)).read_text(encoding="utf-8")
    actions = [json.loads(line)["action"] for line in audit.splitlines() if line.strip()]
    assert {"import", "add", "update", "delete"} <= set(actions)


def test_get_set_is_pure_read_and_ids_assigned_on_write(tmp_path, monkeypatch):
    """#166：读不补 id、不落盘、不写审计；写路径才规范化。"""
    monkeypatch.setenv("ONTOLOGY_WORKSPACES_ROOT", str(tmp_path))
    path = cq_store.set_path("pure-read")
    path.parent.mkdir(parents=True, exist_ok=True)
    legacy = {"suite": "legacy", "version": 1, "cases": [{"cq": "没有 id 的旧题"}]}
    path.write_text(json.dumps(legacy, ensure_ascii=False, indent=2), encoding="utf-8")
    before = path.read_bytes()

    data = cq_store.get_set("pure-read")
    assert "id" not in data["cases"][0]
    assert path.read_bytes() == before
    assert not cq_store.audit_path("pure-read").exists()

    saved = cq_store.save_set("pure-read", data)
    assert saved["cases"][0]["id"]
    assert cq_store.audit_path("pure-read").is_file()


def test_export_handles_scalar_expect_and_junit_states():
    """#163 / #167：布尔 / 整数 expect 不崩；not_tested 记 skipped 而非 error。"""
    data = {
        "suite": "scalar",
        "version": 1,
        "cases": [
            {"id": "A", "cq": "ASK 题", "regression": {"query": "ASK { ?s ?p ?o }", "expect": True}},
            {"id": "B", "cq": "计数题", "regression": {"query": "SELECT ?s WHERE { ?s ?p ?o }", "expect": 12}},
            {"id": "C", "cq": "列表题", "regression": {"query": "SELECT ?s WHERE { ?s ?p ?o }", "expect": [1, 2]}},
        ],
    }
    yaml = cq_store.export_cq_test(data)
    assert "boolean: true" in yaml
    assert "count: 12" in yaml
    assert "value: [1, 2]" in yaml

    run = {
        "suite": "scalar",
        "cases": [
            {"id": "P", "cq": "通过", "state": "pass"},
            {"id": "F", "cq": "失败", "state": "fail", "detail": {}},
            {"id": "C", "cq": "无法判定", "state": "cannot_tell", "hint": "boom"},
            {"id": "N", "cq": "未写断言", "state": "not_tested", "hint": "补 regression"},
        ],
    }
    junit = cq_store.export_junit(run)
    assert 'errors="1"' in junit
    assert 'skipped="1"' in junit
    assert "<skipped" in junit
    assert "<error" in junit


def test_invalid_expected_type_and_status_fail_fast(client):
    """#181：非法题型 / 状态不再静默归一，写入即 400 并给出合法枚举。"""
    for case, field in (
        ({"cq": "遗留 set", "expected_type": "set", "status": "active"}, "expected_type"),
        ({"cq": "乱码", "expected_type": "whatever", "status": "active"}, "expected_type"),
        ({"cq": "乱码状态", "expected_type": "retrieval", "status": "weird"}, "status"),
    ):
        r = client.post("/api/domains/current/cq/cases", json=case)
        assert r.status_code == 400, r.text
        assert field in r.json()["detail"]
        assert "合法值" in r.json()["detail"]

    added = client.post("/api/domains/current/cq/cases", json={
        "cq": "合法新题", "expected_type": "counting", "status": "archived",
    }).json()
    assert added["case"]["expected_type"] == "counting"
    assert added["case"]["status"] == "archived"


def test_missing_type_and_status_get_formal_defaults(client):
    """未填字段补 unknown / unset（只有「填错」才拒绝）。"""
    added = client.post("/api/domains/current/cq/cases", json={"cq": "只填题干"})
    assert added.status_code == 200, added.text
    assert added.json()["case"]["expected_type"] == "unknown"
    assert added.json()["case"]["status"] == "unset"


def test_legacy_format_and_dead_fields_are_rejected(client):
    """#179/#180：旧 tool+params 与 anchor_terms/priority/note 写入即 400。"""
    for case, needle in (
        ({"cq": "旧格式", "tool": "capability_match", "params": {},
          "expect": {"type": "set_exact"}}, "regression"),
        ({"cq": "旧断言", "regression": {"tool": "proof", "params": {},
                                         "expect": {}}}, "regression"),
        ({"cq": "死字段", "anchor_terms": ["x"]}, "anchor_terms"),
        ({"cq": "死字段", "priority": "high"}, "priority"),
        ({"cq": "死字段", "note": "备忘"}, "note"),
    ):
        r = client.post("/api/domains/current/cq/cases", json=case)
        assert r.status_code == 400, (case, r.text)
        assert needle in r.json()["detail"]


def test_expect_type_is_validated(client):
    """#181：expect.type 枚举与配套字段 fail-fast，报错指向 expect。"""
    bad = [
        {"type": "unknown_mode"},
        {"type": "count", "value": "12"},
        {"type": "values"},                      # 缺 values
        {"type": "contains", "values": "x"},     # values 不是数组
    ]
    for expect in bad:
        r = client.post("/api/domains/current/cq/cases", json={
            "cq": "断言题", "regression": {"query": "ASK { ?s ?p ?o }", "expect": expect},
        })
        assert r.status_code == 400, (expect, r.text)
        assert "expect" in r.json()["detail"]

    ok = client.post("/api/domains/current/cq/cases", json={
        "cq": "合法断言", "regression": {
            "query": "SELECT ?s WHERE { ?s ?p ?o } LIMIT 1",
            "expect": {"type": "values", "values": ["s"]},
        },
    })
    assert ok.status_code == 200, ok.text


def test_training_view_fields_are_read_time_only(client):
    """#194：pending_decisions / intent_pending 只在读接口合并，不写原始文件。"""
    from cq import training_service

    added = client.post("/api/domains/current/cq/cases", json={
        "cq": "本体里有哪些类？", "expected_type": "retrieval", "status": "active",
    }).json()["case"]
    ontology_id, _ = M._cq_identity()
    asked = training_service.decide(ontology_id, "ask", {
        "kind": "expectation", "question": "期望口径？", "options": ["A", "B"],
        "recommended": "A", "reason": "A", "background": "B", "case_id": added["id"],
    }, source="direct")
    training_service.decide(ontology_id, "feedback", {
        "decision_id": asked["decision_id"], "option": "A",
    }, source="direct")

    view = client.get("/api/domains/current/cq/set").json()
    # 已决的人工决策不再计入 pending；无回归断言的题会由议程生成 1 条覆盖缺口
    assert view["summary"]["pending_decisions"] == 1
    target = next(case for case in view["cases"] if case["id"] == added["id"])
    assert target["intent_pending"] is True

    raw = json.loads(cq_store.set_path(ontology_id).read_text(encoding="utf-8"))
    assert "pending_decisions" not in json.dumps(raw)
    assert "intent_pending" not in json.dumps(raw)


def test_audit_endpoint_paginates_and_filters(client):
    client.post(
        "/api/domains/current/cq/cases",
        params={"actor_type": "agent", "actor": "mcp"},
        json={"cq": "审计题", "status": "active"},
    )
    body = client.get("/api/domains/current/cq/audit?limit=1").json()
    assert body["entries"]
    latest = body["entries"][0]
    assert latest["action"] == "add"
    assert latest["actor_type"] == "agent"
    assert latest["actor"] == "mcp"
    case_id = latest["case_id"]

    filtered = client.get(f"/api/domains/current/cq/audit?case_id={case_id}").json()
    assert filtered["entries"]
    assert all(entry["case_id"] == case_id for entry in filtered["entries"])


def test_regression_run_history_metrics_and_exports(client):
    payload = {
        "suite": "runner",
        "version": 1,
        "fixtures": [FIXTURE],
        "cases": [
            {
                "id": "S1",
                "cq": "本体里有任何三元组吗？",
                "regression": {
                    "query": "SELECT ?s WHERE { ?s ?p ?o } LIMIT 1",
                    "expect": {"type": "exists", "value": True},
                },
            },
            {
                "id": "S2",
                "cq": "不存在的结论成立吗？",
                "regression": {
                    "query": "SELECT ?s WHERE { ?s <http://example.org/nope> ?o } LIMIT 1",
                    "expect": {"type": "exists", "value": True},
                },
            },
        ],
    }
    raw = json.dumps(payload, ensure_ascii=False)
    client.post(
        "/api/domains/current/cq/import",
        files={"file": ("cq_set.json", raw.encode("utf-8"), "application/json")},
    )

    run = client.post("/api/domains/current/cq/regression/run", json={"actor_type": "human"})
    assert run.status_code == 200, run.text
    body = run.json()
    assert body["total"] == 2
    assert body["pass"] == 1
    assert body["fail"] == 1
    assert body["coverage_real"] == 0.5

    view = client.get("/api/domains/current/cq/set").json()
    by_id = {case["id"]: case for case in view["cases"]}
    assert by_id["S1"]["coverage_cache"]["conclusion"] == 1
    assert by_id["S2"]["coverage_cache"]["conclusion"] == 0

    runs = client.get("/api/domains/current/cq/runs").json()["runs"]
    assert runs and runs[0]["total"] == 2

    ontology_id, _ = M._cq_identity()
    metrics = M.cq_store.metrics_path(ontology_id).read_text(encoding="utf-8")
    assert "cq_evaluated_real" in metrics

    yaml_export = client.get("/api/domains/current/cq/export?format=cq-test")
    assert yaml_export.status_code == 200
    assert "query: |" in yaml_export.text
    junit = client.get("/api/domains/current/cq/export?format=junit")
    assert junit.status_code == 200
    assert "<testsuite" in junit.text and 'failures="1"' in junit.text


def test_regression_event_actor_comes_from_run_not_hardcoded(client):
    """#248：人在网页点回归，事件主体必须是 human/web，不能记成 agent/mcp。"""
    payload = {
        "suite": "actor",
        "version": 1,
        "fixtures": [FIXTURE],
        "cases": [{
            "id": "A1",
            "cq": "本体里有任何三元组吗？",
            "regression": {
                "query": "SELECT ?s WHERE { ?s ?p ?o } LIMIT 1",
                "expect": {"type": "exists", "value": True},
            },
        }],
    }
    raw = json.dumps(payload, ensure_ascii=False)
    client.post(
        "/api/domains/current/cq/import",
        files={"file": ("cq_set.json", raw.encode("utf-8"), "application/json")},
    )
    run = client.post(
        "/api/domains/current/cq/regression/run",
        json={"actor_type": "human", "actor": "web-tester"},
    )
    assert run.status_code == 200, run.text

    ontology_id, _ = M._cq_identity()
    events = [event for event in training_log.read_events(ontology_id)
              if event.get("event") == "regression_run"]
    assert events
    assert events[-1]["actor_type"] == "human"
    assert events[-1]["actor"] == "web-tester"


def test_regression_event_without_actor_is_unknown_not_forged(client):
    """#248：拿不到身份时显式标 unknown，不替任何一方代签。"""
    ontology_id, _ = M._cq_identity()
    training_service.auto_regression_event(ontology_id, {
        "ran_at": "2026-11-16T00:00:00+00:00",
        "total": 1, "pass": 1, "fail": 0, "cannot_tell": 0, "not_tested": 0,
    }, "runs/manual.json")
    events = [event for event in training_log.read_events(ontology_id)
              if event.get("event") == "regression_run"]
    assert events[-1]["actor_type"] == "unknown"
    assert events[-1]["actor"] == "unknown"


def test_cq_api_telemetry_records_calls_and_errors(client):
    """#247：成功的 CQ 接口记 cq_api_call，失败再记 cq_api_error（报错率分母只数调用）。"""
    assert client.get("/api/domains/current/cq/set").status_code == 200
    assert client.get("/api/domains/current/cq/export?format=bogus").status_code == 400

    ontology_id, _ = M._cq_identity()
    events = cq_store.read_metrics(ontology_id)
    calls = [event for event in events if event.get("event") == "cq_api_call"]
    errors = [event for event in events if event.get("event") == "cq_api_error"]
    assert calls
    assert errors
    assert any(
        event["endpoint"].endswith("/cq/export") and event["status"] == 400
        for event in calls
    )
    assert any(
        event["error_code"] == "http_400" and event["endpoint"].endswith("/cq/export")
        for event in errors
    )


def test_review_markdown_export_is_human_readable(client):
    """#258：导出一份非工程人员能直接拿去开会的评审包。"""
    payload = {
        "suite": "评审演示",
        "version": 1,
        "fixtures": [FIXTURE],
        "cases": [
            {"id": "M1", "cq": "哪些智能体能执行「登录模块开发」？",
             "expected_type": "retrieval", "status": "active"},
            {"id": "M2", "cq": "这条结论凭什么成立？",
             "expected_type": "retrieval", "status": "active"},
        ],
    }
    imported = client.post(
        "/api/domains/current/cq/import",
        files={"file": ("cq_set.json", json.dumps(payload).encode("utf-8"), "application/json")},
    )
    assert imported.status_code == 200, imported.text

    res = client.get("/api/domains/current/cq/export?format=markdown")
    assert res.status_code == 200, res.text
    assert res.headers["content-type"].startswith("text/markdown")
    assert "attachment" in res.headers["content-disposition"]
    text = res.text
    assert "# CQ 集评审包 — 评审演示" in text
    assert "交付判定" in text
    assert "## 差距分析" in text
    assert "目标题量" in text and "建议动作" in text
    assert "## 概览" in text and "## 逐题清单" in text
    assert "#M1" in text and "#M2" in text
    assert "检索类" in text
    assert "## 风险清单" in text and "未锚定" in text
    assert "## 待决事项" in text
    # 不把内部码当结论展示
    assert "retrieval" not in text
