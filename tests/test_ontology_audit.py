"""本体保存审计（#492）：成功 / 拦截留痕、before/after 哈希、按建议过滤。"""

from __future__ import annotations

import pytest
from fastapi import HTTPException

import api.main as M


@pytest.fixture(autouse=True)
def _isolated_workspaces(monkeypatch, tmp_path):
    """审计文件按工作区落盘；测试间不能共享同一个全局临时根。"""
    monkeypatch.setenv("ONTOLOGY_WORKSPACES_ROOT", str(tmp_path / "workspaces"))


def _edit_model(client) -> dict:
    response = client.get("/api/ontology/edit-model")
    assert response.status_code == 200, response.text
    return response.json()


def test_overwrite_save_writes_audit_with_hashes(isolated_api):
    """验收 1 / 3：overwrite 成功落一条，含产物标识、自报操作者、原因与前后哈希。"""
    client = isolated_api.client
    model = _edit_model(client)
    first = client.post("/api/ontology/save", json={
        "model": model, "mode": "overwrite",
        "reason": "补一条注释", "actor_type": "human", "actor": "lianluoguan",
    })
    assert first.status_code == 200, first.text

    entries = client.get("/api/ontology/audit").json()["entries"]
    assert len(entries) == 1
    entry = entries[0]
    assert entry["outcome"] == "ok"
    assert entry["mode"] == "overwrite"
    assert entry["domain"] == isolated_api.name
    assert entry["actor"] == "lianluoguan"
    assert entry["actor_self_reported"] is True
    assert entry["reason"] == "补一条注释"
    assert entry["before_hash"] and entry["after_hash"]
    assert entry["before_summary"] and entry["after_summary"]
    assert entry["path"]

    second = client.post("/api/ontology/save", json={
        "model": model, "mode": "overwrite", "reason": "再存一次",
    })
    assert second.status_code == 200, second.text
    entries = client.get("/api/ontology/audit").json()["entries"]
    assert len(entries) == 2
    assert entries[0]["reason"] == "再存一次"
    assert entries[1]["reason"] == "补一条注释"


def test_blocked_save_is_audited_without_writing(isolated_api, monkeypatch):
    """验收 2：写盘被拦截也落 outcome=blocked，文件不变。"""
    client = isolated_api.client
    model = _edit_model(client)
    before = client.get("/api/ontology/source").json()["content"]

    def blocked(_req):
        raise HTTPException(status_code=400, detail="G2 未通过，未写盘")

    monkeypatch.setattr(M, "_save_ontology_impl", blocked)
    response = client.post("/api/ontology/save", json={
        "model": model, "mode": "overwrite",
        "reason": "被闸门拦截", "actor": "lianluoguan",
    })
    assert response.status_code == 400
    after = client.get("/api/ontology/source").json()["content"]
    assert after == before

    entries = client.get("/api/ontology/audit").json()["entries"]
    assert entries[0]["outcome"] == "blocked"
    assert "G2" in entries[0]["detail"]
    assert entries[0]["reason"] == "被闸门拦截"


def test_audit_filters_by_proposal(isolated_api):
    """验收 5：按建议编号过滤，只返回触发该建议的写盘记录。"""
    client = isolated_api.client
    model = _edit_model(client)
    client.post("/api/ontology/save", json={
        "model": model, "mode": "overwrite", "proposal_id": "P-1", "reason": "建议 P-1",
    })
    client.post("/api/ontology/save", json={
        "model": model, "mode": "overwrite", "proposal_id": "P-2", "reason": "建议 P-2",
    })
    entries = client.get("/api/ontology/audit?proposal_id=P-2").json()["entries"]
    assert [entry["proposal_id"] for entry in entries] == ["P-2"]
    assert entries[0]["reason"] == "建议 P-2"
