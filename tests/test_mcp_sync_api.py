"""MCP 领域同步（#277）：API 侧通知、状态查询与失败降级。"""

from __future__ import annotations

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import api.main as M  # noqa: E402
from api import workspaces  # noqa: E402

client = TestClient(M.app)


class _FakeMcp(BaseHTTPRequestHandler):
    switched: list[str] = []
    reloaded: list[str] = []
    domain = "agent_task"
    epoch: str | None = None

    def log_message(self, *args):  # noqa: D401 - 静默测试输出
        return

    def _write(self, payload: dict, status: int = 200) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):  # noqa: N802 - BaseHTTPRequestHandler 约定
        if self.path == "/control/status":
            payload = {
                "domain": type(self).domain,
                "source": "installed",
                "tools": 25,
                "domain_tools": 10,
                "loaded_at": "2026-11-16T22:00:00",
            }
            if type(self).epoch is not None:
                payload["epoch"] = type(self).epoch
            self._write(payload)
        else:
            self._write({"error": "not found"}, status=404)

    def do_POST(self):  # noqa: N802
        if self.path == "/control/reload-domain":
            type(self).reloaded.append(type(self).domain)
            self._write({"ok": True, "domain": type(self).domain, "tools": 25})
            return
        if self.path != "/control/switch-domain":
            self._write({"ok": False, "error": "not found"}, status=404)
            return
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length) or b"{}")
        target = str(body.get("domain") or "")
        if target not in {"agent_task", "imported"}:
            self._write({"ok": False, "error": "领域未安装"}, status=400)
            return
        type(self).switched.append(target)
        type(self).domain = target
        self._write({"ok": True, "domain": target, "tools": 25})


@pytest.fixture()
def fake_mcp(monkeypatch):
    server = HTTPServer(("127.0.0.1", 0), _FakeMcp)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    _FakeMcp.switched = []
    _FakeMcp.reloaded = []
    _FakeMcp.domain = "agent_task"
    _FakeMcp.epoch = None
    monkeypatch.setenv("ONTOLOGY_MCP_URL", f"http://127.0.0.1:{server.server_port}")
    try:
        yield
    finally:
        server.shutdown()
        server.server_close()


def test_mcp_sync_status_reports_live_domain(fake_mcp):
    body = client.get("/api/domains/current/mcp-sync").json()
    assert body["running"] is True
    assert body["synced"] is True
    assert body["mcp_domain"] == body["api_domain"]
    assert body["tools"] == 25


def test_domain_activation_notifies_mcp(fake_mcp):
    _FakeMcp.domain = "imported"
    response = client.post("/api/domains/agent_task/activate")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["mcp_synced"] is True
    assert _FakeMcp.switched[-1] == "agent_task"

    status = client.get("/api/domains/current/mcp-sync").json()
    assert status["synced"] is True


def test_mcp_down_does_not_block_domain_switch(monkeypatch):
    monkeypatch.setenv("ONTOLOGY_MCP_URL", "http://127.0.0.1:1")
    response = client.post("/api/domains/agent_task/activate")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["mcp_synced"] is False
    assert "MCP 未同步" in body["mcp_error"]

    status = client.get("/api/domains/current/mcp-sync").json()
    assert status["running"] is False
    assert status["synced"] is False


def test_manual_sync_endpoint(fake_mcp):
    _FakeMcp.domain = "imported"
    body = client.post("/api/domains/current/mcp-sync").json()
    assert body["mcp_synced"] is True
    assert body["synced"] is True
    assert _FakeMcp.switched[-1] == body["api_domain"]


# ---------------------------------------------------------------- #548 / #552 epoch


def test_domain_reload_notifies_mcp_reload_endpoint(fake_mcp):
    """#548：L2 重载必须通知 MCP 走 /control/reload-domain，而不是只同步同名。"""
    response = client.post("/api/domains/reload")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["mcp_synced"] is True
    assert _FakeMcp.reloaded[-1] == body["domain"]
    assert body["epoch"] == M.DOMAINS.current().epoch


def test_mcp_sync_compares_epoch_not_only_name(fake_mcp):
    """#552：两侧都有 epoch 时按内容判同步，同名不同版本必须报未同步。"""
    _FakeMcp.domain = M.DOMAINS.current().name
    _FakeMcp.epoch = "agent_task:0000000000000000"
    body = client.get("/api/domains/current/mcp-sync").json()
    assert body["synced"] is False
    assert body["api_epoch"] and body["mcp_epoch"]
    assert body["api_epoch"] != body["mcp_epoch"]
    assert "epoch" in body["reason"]


def test_mcp_sync_matching_epoch_is_synced(fake_mcp):
    _FakeMcp.domain = M.DOMAINS.current().name
    _FakeMcp.epoch = M.DOMAINS.current().epoch
    body = client.get("/api/domains/current/mcp-sync").json()
    assert body["synced"] is True
    assert body["reason"] is None

# ---------------------------------------------------------------- #424 删除工作区后 MCP 跟随

WORKSPACE_OWL = """<?xml version="1.0"?>
<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
         xmlns:owl="http://www.w3.org/2002/07/owl#">
  <owl:Ontology rdf:about="http://example.org/mcp-ws#"/>
  <owl:Class rdf:about="http://example.org/mcp-ws#Person"/>
  <owl:NamedIndividual rdf:about="http://example.org/mcp-ws#alice">
    <rdf:type rdf:resource="http://example.org/mcp-ws#Person"/>
  </owl:NamedIndividual>
</rdf:RDF>
"""


def _upload_workspace() -> str:
    response = client.post(
        "/api/ontology/load",
        files={"file": ("mcp-ws.owl", WORKSPACE_OWL.encode("utf-8"), "application/rdf+xml")},
    )
    assert response.status_code == 200, response.text
    current = workspaces.get_current()
    assert current and current.get("current_id")
    return str(current["current_id"])


def test_delete_current_workspace_syncs_mcp(fake_mcp, restore_engine):
    """#424：删除当前导入工作区后，API 与 MCP 一起切回默认领域。"""
    workspace_id = _upload_workspace()
    assert _FakeMcp.domain == "imported"

    response = client.delete(f"/api/ontology/workspaces/{workspace_id}/source")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["exited"] is True
    assert body["domain"] == M._default_domain_name()
    assert body["mcp_synced"] is True
    assert body["mcp_sync"]["synced"] is True
    assert _FakeMcp.domain == M._default_domain_name()
    assert _FakeMcp.switched[-1] == M._default_domain_name()
    assert M.DOMAINS.current().name == M._default_domain_name()
    assert not workspaces.source_path(workspace_id).exists()


def test_delete_current_workspace_with_mcp_down_warns_but_deletes(
    monkeypatch, restore_engine,
):
    """#424：MCP 不可达时删除仍成功，响应带未同步告警。"""
    monkeypatch.setenv("ONTOLOGY_MCP_URL", "http://127.0.0.1:1")
    workspace_id = _upload_workspace()

    response = client.delete(f"/api/ontology/workspaces/{workspace_id}?cascade_cq=true")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["exited"] is True
    assert body["mcp_synced"] is False
    assert "MCP 未同步" in body["mcp_error"]
    assert M.DOMAINS.current().name == M._default_domain_name()
    assert not workspaces.workspace_dir(workspace_id).exists()

