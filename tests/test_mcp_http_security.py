"""#718：MCP HTTP 传输安全 Host / Origin 白名单与启动参数。"""

from __future__ import annotations

import importlib.util
import subprocess
import sys
import types
from pathlib import Path

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
_SERVER_PATH = ROOT / "mcp" / "mcp_server.py"
_spec = importlib.util.spec_from_file_location("_mcp_server_718_test", _SERVER_PATH)
mcp_server = importlib.util.module_from_spec(_spec)
assert _spec.loader is not None
_spec.loader.exec_module(mcp_server)

HEADERS = {
    "Accept": "application/json, text/event-stream",
    "Content-Type": "application/json",
}
INITIALIZE = {
    "jsonrpc": "2.0", "id": 1, "method": "initialize",
    "params": {
        "protocolVersion": "2025-03-26", "capabilities": {},
        "clientInfo": {"name": "pytest-http-security-718", "version": "1"},
    },
}


def _app(*, host: str = "127.0.0.1", allowed_hosts=None, allowed_origins=None):
    adapter = types.SimpleNamespace(NAME="minimal")
    ontology = mcp_server.build_server(
        lambda: None, lambda: adapter, "minimal", "最小领域", with_domain_tools=False,
    )
    cq = mcp_server.build_cq_server(lambda: None, lambda: ("minimal", None))
    project = mcp_server.build_project_server()
    return mcp_server.combined_http_app(
        {
            "/mcp/ontology": ontology,
            "/mcp/cq": cq,
            "/mcp/project": project,
        },
        host=host,
        aliases={"/mcp": "/mcp/ontology"},
        allowed_hosts=allowed_hosts,
        allowed_origins=allowed_origins,
    )


def _post(client: TestClient, path: str = "/mcp/project", **extra_headers) -> int:
    headers = {**HEADERS, **extra_headers}
    return client.post(path, headers=headers, json=INITIALIZE).status_code


def test_default_transport_security_allows_loopback_and_rejects_other_hosts():
    assert mcp_server.DEFAULT_ALLOWED_HOSTS == ("127.0.0.1:*", "localhost:*", "[::1]:*")
    assert mcp_server.DEFAULT_ALLOWED_ORIGINS == (
        "http://127.0.0.1:*", "http://localhost:*", "http://[::1]:*",
    )
    with TestClient(_app(), base_url="http://127.0.0.1:9000") as client:
        for host in ("127.0.0.1:9000", "localhost:9000", "[::1]:9000"):
            assert _post(client, Host=host) == 200, host
        for path in ("/mcp/ontology", "/mcp/cq", "/mcp/project", "/mcp"):
            assert _post(client, path, Host="host.docker.internal:9000") == 421, path


def test_allowed_hosts_appends_wildcard_and_preserves_defaults():
    security = mcp_server.build_transport_security(
        ["host.docker.internal:*", "localhost:*", " 192.168.1.10:* ", "host.docker.internal:*"],
    )
    assert security.enable_dns_rebinding_protection is True
    assert security.allowed_hosts == [
        *mcp_server.DEFAULT_ALLOWED_HOSTS, "host.docker.internal:*", "192.168.1.10:*",
    ]
    assert security.allowed_origins == list(mcp_server.DEFAULT_ALLOWED_ORIGINS)
    with TestClient(
        _app(allowed_hosts=["host.docker.internal:*", "localhost:*"]),
        base_url="http://127.0.0.1:9000",
    ) as client:
        assert _post(client, Host="127.0.0.1:9000") == 200
        assert _post(client, Host="host.docker.internal:9000") == 200
        assert _post(client, Host="host.docker.internal:1234") == 200
        assert _post(client, Host="evil.example:9000") == 421


def test_exact_host_port_pattern_only_allows_that_port():
    with TestClient(
        _app(allowed_hosts=["example.com:9000"]),
        base_url="http://127.0.0.1:9000",
    ) as client:
        assert _post(client, Host="example.com:9000") == 200
        assert _post(client, Host="example.com:9001") == 421
        # 裸主机只匹配不带端口的 Host 头
        assert _post(client, Host="example.com") == 421


def test_non_loopback_bind_still_enforces_whitelist():
    with TestClient(_app(host="0.0.0.0"), base_url="http://127.0.0.1:9000") as client:
        assert _post(client, Host="evil.example:9000") == 421
        assert _post(client, Host="host.docker.internal:9000") == 421
        assert _post(client, Host="127.0.0.1:9000") == 200


def test_origin_whitelist_403_then_200_after_append():
    with TestClient(_app(), base_url="http://127.0.0.1:9000") as client:
        assert _post(client, Host="127.0.0.1:9000", Origin="http://host.docker.internal:9000") == 403
        # 不带 Origin 的请求不受影响
        assert _post(client, Host="127.0.0.1:9000") == 200
    with TestClient(
        _app(allowed_origins=["http://host.docker.internal:*"]),
        base_url="http://127.0.0.1:9000",
    ) as client:
        assert _post(client, Host="127.0.0.1:9000", Origin="http://host.docker.internal:9000") == 200
        assert _post(client, Host="127.0.0.1:9000", Origin="http://evil.example:9000") == 403


def test_cli_allowlist_normalization_and_invalid_values_exit_2():
    # 重复参数 / 逗号分隔 / 空白 / 重复项归一
    hosts, origins = mcp_server._validate_allowlists(
        None,
        ["host.docker.internal:* , 192.168.1.10:*", " host.docker.internal:* ", "", "example.com:9000"],
        ["https://mcp.example.com:*", " http://host.docker.internal:* ,https://mcp.example.com:*"],
    )
    assert hosts == ["host.docker.internal:*", "192.168.1.10:*", "example.com:9000"]
    assert origins == ["https://mcp.example.com:*", "http://host.docker.internal:*"]

    def run(*args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(_SERVER_PATH), *args],
            cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=60,
        )

    help_proc = run("--help")
    assert help_proc.returncode == 0
    assert "--allowed-hosts" in help_proc.stdout and "--allowed-origins" in help_proc.stdout
    assert "host.docker.internal:*" in help_proc.stdout

    for bad_host in ("http://evil.example", "evil.example/path"):
        proc = run("--allowed-hosts", bad_host)
        assert proc.returncode == 2, (bad_host, proc.stdout, proc.stderr)
        assert bad_host in proc.stderr
    proc = run("--allowed-origins", "mcp.example.com")
    assert proc.returncode == 2
    assert "mcp.example.com" in proc.stderr
