"""写盘事务边界（#502）：审计失败回滚、重建失败恢复、持久化与残缺行容错。"""

from __future__ import annotations

import hashlib
import json
import logging
from pathlib import Path

import pytest

import api.main as M
from api import ontology_audit


@pytest.fixture(autouse=True)
def _isolated_workspaces(monkeypatch, tmp_path):
    monkeypatch.setenv("ONTOLOGY_WORKSPACES_ROOT", str(tmp_path / "workspaces"))


def _edit_model(client) -> dict:
    response = client.get("/api/ontology/edit-model")
    assert response.status_code == 200, response.text
    return response.json()


def _source(client) -> str:
    response = client.get("/api/ontology/source")
    assert response.status_code == 200, response.text
    return response.json()["content"]


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def test_audit_failure_rolls_back_overwrite(isolated_api, monkeypatch, caplog):
    """验收 1：审计追加失败 → 返回错误，文件与运行态都回到写盘前。"""
    caplog.set_level(logging.ERROR, logger="api.main")
    client = isolated_api.client
    model = _edit_model(client)
    before = _source(client)
    before_hash = _sha(before)
    model["classes"][0]["label"] = "审计失败时不应留下的类名"

    def _boom(*_args, **_kwargs):
        raise OSError("审计目录不可写")

    monkeypatch.setattr(M.ontology_audit, "record", _boom)
    response = client.post("/api/ontology/save", json={
        "model": model, "mode": "overwrite", "reason": "触发审计失败",
    })

    assert response.status_code == 500
    assert "回滚" in response.json()["detail"]
    assert _source(client) == before
    assert _sha(_source(client)) == before_hash
    # 运行态也回到旧引擎：修改后的类名没有生效。
    again = _edit_model(client)
    assert all(item["label"] != "审计失败时不应留下的类名" for item in again["classes"])
    # 审计侧写不进去，服务端日志必须留下可查的失败痕迹。
    assert any("审计写入失败" in record.message for record in caplog.records)


def test_rebuild_failure_restores_backup_and_audits_blocked(isolated_api, monkeypatch):
    """验收 2：引擎重建失败 → 文件从备份恢复，审计 blocked 且无 after_hash。"""
    client = isolated_api.client
    model = _edit_model(client)
    before = _source(client)
    before_hash = _sha(before)
    model["classes"][0]["label"] = "重建失败时不应留下的类名"

    class _BoomEngine:
        def __init__(self, *_args, **_kwargs):
            raise RuntimeError("引擎重建失败")

    monkeypatch.setattr(M, "engine_for_domain", _BoomEngine)
    response = client.post("/api/ontology/save", json={
        "model": model, "mode": "overwrite", "reason": "触发重建失败",
    })

    assert response.status_code == 400
    assert _source(client) == before
    assert _sha(_source(client)) == before_hash

    entry = client.get("/api/ontology/audit").json()["entries"][0]
    assert entry["outcome"] == "blocked"
    assert entry["before_hash"] == before_hash
    assert entry["after_hash"] == ""
    assert "重建失败" in entry["detail"]


def test_success_audit_hashes_match_real_file(isolated_api):
    """验收 3：成功后 after_hash 等于真实文件哈希，before_hash 等于写盘前。"""
    client = isolated_api.client
    model = _edit_model(client)
    before = _source(client)
    before_hash = _sha(before)
    model["classes"][0]["label"] = "成功保存后的类名"

    response = client.post("/api/ontology/save", json={
        "model": model, "mode": "overwrite", "reason": "成功路径",
    })
    assert response.status_code == 200, response.text

    after = _source(client)
    entry = client.get("/api/ontology/audit").json()["entries"][0]
    assert entry["outcome"] == "ok"
    assert entry["before_hash"] == before_hash
    assert entry["after_hash"] == _sha(after)
    assert entry["before_hash"] != entry["after_hash"]


def test_record_flushes_and_fsyncs(monkeypatch, tmp_path):
    """验收 4（前半）：追加后 flush + fsync，不能只停在页缓存。"""
    synced: list[int] = []
    monkeypatch.setattr(ontology_audit.os, "fsync", lambda fd: synced.append(fd))
    entry = ontology_audit.record(
        "agent_task", domain="agent_task", target="onto.owl",
        mode="overwrite", outcome="ok", before_hash="a", after_hash="b",
    )
    assert entry["ts"]
    assert synced, "record 必须在追加后调用 fsync"


def test_read_tolerates_truncated_tail_line():
    """验收 4（后半）：截断的尾行（含残缺 UTF-8）只跳过，不影响其余记录。"""
    first = {
        "ts": "2026-12-06T00:00:00+00:00", "action": "save",
        "domain": "agent_task", "ontology_id": "agent_task",
        "path": "onto.owl", "mode": "overwrite", "outcome": "ok",
    }
    path = ontology_audit.audit_path("agent_task")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(
        json.dumps(first, ensure_ascii=False).encode("utf-8") + b"\n"
        + b'{"ts": "2026-12-06T00:00:01+00:00", "detail": "\xe6\x9c'  # 截断的多字节
    )

    entries = ontology_audit.read("agent_task")
    assert len(entries) == 1
    assert entries[0]["outcome"] == "ok"


def test_audit_endpoint_survives_truncated_tail(isolated_api):
    """验收 4：审计端点对残缺尾行容错，仍返回其余记录。"""
    client = isolated_api.client
    model = _edit_model(client)
    ok = client.post("/api/ontology/save", json={
        "model": model, "mode": "overwrite", "reason": "正常一条",
    })
    assert ok.status_code == 200, ok.text

    path = ontology_audit.audit_path(isolated_api.name)
    with path.open("ab") as handle:
        handle.write(b'{"ts": "truncated"')

    response = client.get("/api/ontology/audit")
    assert response.status_code == 200, response.text
    entries = response.json()["entries"]
    assert len(entries) == 1
    assert entries[0]["reason"] == "正常一条"


# ---------------- #511：哈希口径与写盘换行 ----------------


def test_sha256_normalizes_crlf_and_matches_text(tmp_path):
    """验收 2：同一内容的 CRLF / LF 文件哈希相等，且等于 LF 文本哈希。"""
    text = "<rdf:RDF>\n  <owl:Class rdf:about=\"#A\"/>\n</rdf:RDF>\n"
    lf = tmp_path / "lf.owl"
    crlf = tmp_path / "crlf.owl"
    lf.write_bytes(text.encode("utf-8"))
    crlf.write_bytes(text.replace("\n", "\r\n").encode("utf-8"))

    assert ontology_audit.sha256_file(crlf) == ontology_audit.sha256_file(lf)
    assert ontology_audit.sha256_file(lf) == ontology_audit.sha256_text(text)
    # 单独的 \r 也归一到 \n，不能被 \r\n 规则拆成两个换行。
    lone_cr = tmp_path / "cr.owl"
    lone_cr.write_bytes(text.replace("\n", "\r").encode("utf-8"))
    assert ontology_audit.sha256_file(lone_cr) == ontology_audit.sha256_text(text)


def test_saved_ontology_file_is_lf(isolated_api):
    """验收 3：保存后落盘字节不含 CRLF。"""
    client = isolated_api.client
    model = _edit_model(client)
    ok = client.post("/api/ontology/save", json={
        "model": model, "mode": "overwrite", "reason": "换行口径",
    })
    assert ok.status_code == 200, ok.text

    target = M.DOMAINS.current().onto_path
    assert b"\r\n" not in Path(target).read_bytes()


def test_audit_hash_matches_source_hash_after_save(isolated_api):
    """验收 4：保存后审计 after_hash 等于 LF 源码文本哈希（跨平台口径一致）。"""
    client = isolated_api.client
    model = _edit_model(client)
    ok = client.post("/api/ontology/save", json={
        "model": model, "mode": "overwrite", "reason": "哈希口径",
    })
    assert ok.status_code == 200, ok.text

    entry = ontology_audit.read(isolated_api.name)[-1]
    assert entry["outcome"] == "ok"
    assert entry["after_hash"] == ontology_audit.sha256_text(_source(client))
