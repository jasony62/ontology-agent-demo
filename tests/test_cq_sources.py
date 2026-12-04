"""CQ 集来源登记与批次维度（#437）：sources[] / source_id / 按来源统计。"""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from cq import cq_runner, cq_store
import api.main as M


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("ONTOLOGY_WORKSPACES_ROOT", str(tmp_path))
    return TestClient(M.app)


SOURCES = [
    {
        "id": "src-contract",
        "kind": "manual",
        "name": "2026Q4 合同法务评审清单",
        "ref": "docs/legal/2026q4-review.xlsx",
        "registered_at": "2026-12-04T10:00:00+08:00",
        "actor": "yang",
        "note": "法务提供，含 12 条判定口径",
    },
    {
        "id": "src-review",
        "kind": "review",
        "name": "评审会补充",
    },
]


def _payload() -> dict:
    return {
        "suite": "多来源题集",
        "version": 1,
        "sources": SOURCES,
        "cases": [
            {
                "id": "Q1",
                "cq": "合同有哪些当事方？",
                "expected_type": "retrieval",
                "status": "active",
                "source_id": "src-contract",
                "coverage_cache": {"conclusion": 1, "ran_at": "2026-12-04T11:00:00+08:00"},
                "regression": {"query": "SELECT ?s WHERE { ?s ?p ?o }", "expect": {"type": "count", "value": 1}},
            },
            {
                "id": "Q2",
                "cq": "合同金额怎么算？",
                "expected_type": "derived",
                "status": "draft",
                "source_id": "src-contract",
            },
            {
                "id": "Q3",
                "cq": "评审会提了哪些问题？",
                "expected_type": "retrieval",
                "status": "active",
                "source_id": "src-review",
            },
            {
                "id": "Q4",
                "cq": "存量题没有来源。",
                "expected_type": "retrieval",
                "status": "active",
            },
        ],
    }


def test_save_set_registers_sources_and_case_source_id(tmp_path, monkeypatch):
    monkeypatch.setenv("ONTOLOGY_WORKSPACES_ROOT", str(tmp_path))
    saved = cq_store.save_set("ws-src", _payload())
    assert saved["sources"] == SOURCES
    stored = cq_store.get_set("ws-src")
    assert stored["sources"] == SOURCES
    assert [case.get("source_id") for case in stored["cases"]] == [
        "src-contract", "src-contract", "src-review", None,
    ]


def test_sources_survive_single_case_crud(tmp_path, monkeypatch):
    """单题增删改不传 sources 时沿用磁盘登记，不能被静默清空。"""
    monkeypatch.setenv("ONTOLOGY_WORKSPACES_ROOT", str(tmp_path))
    cq_store.save_set("ws-src", _payload())
    cq_store.update_case("ws-src", "Q4", {**cq_store.get_set("ws-src")["cases"][3], "status": "draft"})
    assert cq_store.get_set("ws-src")["sources"] == SOURCES
    cq_store.add_case("ws-src", {"cq": "新增题目", "source_id": "src-review"})
    stored = cq_store.get_set("ws-src")
    assert stored["sources"] == SOURCES
    assert stored["cases"][-1]["source_id"] == "src-review"


def test_import_keeps_sources_and_resets_when_absent(tmp_path, monkeypatch):
    monkeypatch.setenv("ONTOLOGY_WORKSPACES_ROOT", str(tmp_path))
    payload = _payload()
    cq_store.import_set("ws-src", json.dumps(payload).encode("utf-8"))
    assert cq_store.get_set("ws-src")["sources"] == SOURCES

    # 不传 sources 的整集导入 = 新集，来源重置（与 seeded_from 语义一致）。
    plain = {key: value for key, value in payload.items() if key != "sources"}
    cq_store.import_set("ws-src", json.dumps(plain).encode("utf-8"))
    assert "sources" not in cq_store.get_set("ws-src")


@pytest.mark.parametrize(
    "sources, match",
    [
        ([{"id": "a"}], "name 不能为空"),
        ([{"id": "a", "name": "A", "unknown": 1}], "未知字段"),
        ([{"id": "a", "name": "A"}, {"id": "a", "name": "B"}], "id 重复"),
        ([{"id": "a", "name": "A", "kind": "spreadsheet"}], "kind 非法"),
        ([{"name": "A"}], "id 不能为空"),
    ],
)
def test_validate_rejects_bad_sources(tmp_path, monkeypatch, sources, match):
    monkeypatch.setenv("ONTOLOGY_WORKSPACES_ROOT", str(tmp_path))
    with pytest.raises(ValueError, match=match):
        cq_store.save_set("ws-src", {"suite": "s", "cases": [], "sources": sources})


def test_unknown_source_id_is_warned_not_rejected(tmp_path, monkeypatch):
    """外部题集先导入、后补登记：未知 source_id 只提示，不整体拒绝。"""
    monkeypatch.setenv("ONTOLOGY_WORKSPACES_ROOT", str(tmp_path))
    data = cq_store.save_set("ws-src", {
        "suite": "s",
        "sources": [{"id": "known", "name": "已登记"}],
        "cases": [{"id": "Q1", "cq": "题", "source_id": "missing"}],
    })
    view = cq_store.build_view(M.ENGINE, data)
    assert view["unknown_source_ids"] == ["missing"]
    assert view["cases"][0]["source"]["kind"] == "unknown"


def test_build_view_groups_coverage_by_source(tmp_path, monkeypatch):
    monkeypatch.setenv("ONTOLOGY_WORKSPACES_ROOT", str(tmp_path))
    data = cq_store.save_set("ws-src", _payload())
    view = cq_store.build_view(M.ENGINE, data)
    by_id = {item["id"]: item for item in view["sources"]}

    assert by_id["src-contract"]["total"] == 2
    assert by_id["src-contract"]["answerable"] == 1
    assert by_id["src-contract"]["coverage_real"] == 0.5
    assert by_id["src-contract"]["name"] == "2026Q4 合同法务评审清单"
    assert by_id["src-review"]["total"] == 1
    assert by_id["legacy"]["total"] == 1
    assert by_id["legacy"]["kind"] == "legacy"

    case = next(item for item in view["cases"] if item["id"] == "Q1")
    assert case["source_id"] == "src-contract"
    assert case["source"]["ref"] == "docs/legal/2026q4-review.xlsx"


def test_declared_source_without_cases_is_listed(tmp_path, monkeypatch):
    """刚登记、还没加题的来源也要出现（覆盖率 0），否则登记后看不到反馈。"""
    monkeypatch.setenv("ONTOLOGY_WORKSPACES_ROOT", str(tmp_path))
    data = cq_store.save_set("ws-src", {
        "suite": "s",
        "sources": [{"id": "empty", "kind": "manual", "name": "待补题来源"}],
        "cases": [{"id": "Q1", "cq": "题", "source_id": "legacy"}],
    })
    view = cq_store.build_view(M.ENGINE, data)
    by_id = {item["id"]: item for item in view["sources"]}
    assert by_id["empty"]["total"] == 0
    assert by_id["empty"]["coverage_light"] == 0.0
    assert by_id["legacy"]["total"] == 1


def test_run_suite_groups_results_by_source():
    run = cq_runner.run_suite(None, _payload()["cases"], suite="多来源题集")
    assert run["by_source"]["src-contract"]["total"] == 2
    # Q1 有断言（引擎为 None → cannot_tell），Q2 没有断言（not_tested）。
    assert run["by_source"]["src-contract"]["not_tested"] == 1
    assert run["by_source"]["src-contract"]["cannot_tell"] == 1
    assert run["by_source"]["src-review"]["total"] == 1
    assert run["by_source"]["legacy"]["total"] == 1


def test_api_run_can_scope_to_one_source(client):
    saved = client.put("/api/domains/current/cq/set", json=_payload())
    assert saved.status_code == 200, saved.text
    run = client.post(
        "/api/domains/current/cq/regression/run",
        json={"actor_type": "human", "source_id": "src-contract"},
    )
    assert run.status_code == 200, run.text
    body = run.json()
    assert body["source_id"] == "src-contract"
    assert body["total"] == 2
    assert set(body["by_source"]) == {"src-contract"}


def test_api_run_unknown_source_is_400(client):
    client.put("/api/domains/current/cq/set", json=_payload())
    run = client.post(
        "/api/domains/current/cq/regression/run",
        json={"source_id": "nope"},
    )
    assert run.status_code == 400
    assert "没有可评估的题目" in run.json()["detail"]
