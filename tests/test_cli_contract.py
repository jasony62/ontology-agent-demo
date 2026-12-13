"""CLI 输出与错误契约（#584）。

这些用例只依赖桩 HTTP 服务，不需要真起 8000，也不碰任何领域的运行态。
覆盖：退出码、失败形状、argparse 归码、`--json` 兼容别名、`_http` 保留 detail。
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
ONTOLOGYCTL = SCRIPTS / "ontologyctl.py"
QUERY = SCRIPTS / "query.py"


def _free_port() -> int:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def _run(script: Path, *args: str, api_base: str | None = None) -> subprocess.CompletedProcess:
    path = Path(script)
    if not path.is_absolute():
        path = SCRIPTS / path
    env = dict(os.environ)
    if api_base is not None:
        env["DOUBAO_API_BASE"] = api_base
    return subprocess.run(
        [sys.executable, str(path), *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        env=env,
        timeout=120,
    )


def _json(stdout: str) -> dict:
    return json.loads(stdout.strip())


class _Stub:
    """可配置路由的桩服务：`routes[path] = (status, body)`。"""

    def __init__(self, routes: dict[str, tuple[int, dict]]):
        def handle(request):
            status, body = self.httpd.routes.get(
                request.path.split("?")[0], (404, {"detail": "not found"})
            )
            raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
            request.send_response(status)
            request.send_header("Content-Type", "application/json")
            request.send_header("Content-Length", str(len(raw)))
            request.end_headers()
            request.wfile.write(raw)

        handler = type("_Handler", (BaseHTTPRequestHandler,), {
            "do_GET": handle,
            "do_POST": handle,
            "log_message": lambda *a, **kw: None,
        })
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.httpd.routes = routes
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.httpd.shutdown()
        self.httpd.server_close()


# ---------------------------------------------------------------- 退出码 / 形状


def test_status_service_down_exits_3_with_env_unreachable():
    proc = _run("ontologyctl.py", "status", api_base=f"http://127.0.0.1:{_free_port()}")

    assert proc.returncode == 3
    out = _json(proc.stdout)
    assert out["ok"] is False
    assert out["error_code"] == "ENV_UNREACHABLE"
    assert out["exit_code"] == 3
    assert "api" in out["unreachable"]
    assert "make run" in out["fix"]
    assert "Traceback" not in proc.stderr


def test_status_require_none_never_fails():
    proc = _run(
        "ontologyctl.py", "status", "--require", "none",
        api_base=f"http://127.0.0.1:{_free_port()}",
    )

    assert proc.returncode == 0
    out = _json(proc.stdout)
    assert out["ok"] is True
    assert out["judged"] is False


def test_json_alias_is_byte_identical_and_pretty_differs():
    base = f"http://127.0.0.1:{_free_port()}"
    plain = _run("ontologyctl.py", "status", api_base=base)
    alias = _run("ontologyctl.py", "status", "--json", api_base=base)
    pretty = _run("ontologyctl.py", "status", "--pretty", api_base=base)

    assert plain.stdout == alias.stdout
    assert pretty.stdout != plain.stdout
    assert "\n  " in pretty.stdout          # 只有 --pretty 才缩进


def test_argparse_error_exits_5_with_json():
    proc = _run("ontologyctl.py", "domain", "install")

    assert proc.returncode == 5
    out = _json(proc.stdout)
    assert out["ok"] is False
    assert out["error_code"] == "INVALID_ARGUMENT"
    assert "--from" in out["error"]
    assert out["fix"].endswith("--help")


# ---------------------------------------------------------------- 服务端拒绝


def test_status_keeps_http_status_and_detail():
    detail = "服务端明确拒绝的原文"
    with _Stub({"/api/health": (400, {"detail": detail}),
                "/api/ontology/status": (400, {"detail": detail})}) as stub:
        proc = _run("ontologyctl.py", "status", api_base=f"http://127.0.0.1:{stub.port}")

    assert proc.returncode == 3
    out = _json(proc.stdout)
    assert out["http_status"] == 400
    assert out["error_code"] == "HTTP_REJECTED"
    assert detail in out["error"]


def test_query_400_is_not_treated_as_unreachable():
    detail = "不支持的能力名: nope；当前可用：['capability_match']"
    with _Stub({"/api/health": (400, {"detail": detail}),
                "/api/domains/current/capabilities/query": (400, {"detail": detail})}) as stub:
        proc = _run("query.py", "capability_match", "--task", "t_login_dev",
                    api_base=f"http://127.0.0.1:{stub.port}")

    assert proc.returncode == 5
    out = _json(proc.stdout)
    assert out["error_code"] == "UNSUPPORTED_KIND"
    assert "capabilities" in out["fix"]
    assert "Traceback" not in proc.stderr


def test_query_unknown_domain_is_domain_not_found():
    proc = _run("query.py", "--domain", "definitely_not_installed", "classes")

    assert proc.returncode == 5
    out = _json(proc.stdout)
    assert out["error_code"] == "DOMAIN_NOT_FOUND"
    assert "Traceback" not in proc.stderr


# ---------------------------------------------------------------- 结构断言


def test_failure_shape_is_centralized():
    """失败形状只在 cli_contract 定义一次，命令脚本里不再手拼 `ok:false`。"""
    for script in (ONTOLOGYCTL, QUERY):
        text = script.read_text(encoding="utf-8")
        assert '"ok": False' not in text, f"{script}: 失败形状应走 cli_contract.fail()"
        assert "print(json.dumps" not in text, f"{script}: stdout 只经 cli_contract.emit()"
        assert "cli_contract.emit(" in text
    # ontologyctl 的 stdout 路径没有任何裸 print（query 的 print 只写 stderr 的 [info]）
    assert "print(" not in ONTOLOGYCTL.read_text(encoding="utf-8")
    contract = (SCRIPTS / "cli_contract.py").read_text(encoding="utf-8")
    assert '"ok": False' in contract
    assert "def emit(" in contract and "def fail(" in contract


def test_error_code_closed_set_and_exit_mapping():
    sys.path.insert(0, str(SCRIPTS))
    import cli_contract

    assert len(cli_contract.ERROR_CODES) == 9
    assert cli_contract.exit_code({"ok": False, "error_code": "ENV_UNREACHABLE"}) == 3
    assert cli_contract.exit_code({"ok": False, "error_code": "UNSUPPORTED_KIND"}) == 5
    assert cli_contract.exit_code({"ok": False, "error_code": "NOT_FOUND"}) == 1
    assert cli_contract.exit_code({"exit_code": 4}) == 4
    with pytest.raises(ValueError):
        cli_contract.fail("NOT_A_CODE", "x")


def test_select_fields_and_paginate():
    sys.path.insert(0, str(SCRIPTS))
    import cli_contract

    records = [{"id": "Q1", "cq": "a", "rule": "r"}, {"id": "Q2", "cq": "b", "rule": "r"}]
    picked, chosen = cli_contract.select_fields(
        records, "id,cq", ["id"], available=["id", "cq", "rule"],
    )
    assert chosen == ["id", "cq"]
    assert picked == [{"id": "Q1", "cq": "a"}, {"id": "Q2", "cq": "b"}]
    with pytest.raises(ValueError) as exc:
        cli_contract.select_fields(records, "id,nope", ["id"], available=["id", "cq"])
    assert "可用字段" in str(exc.value)

    kept, meta = cli_contract.paginate([1, 2, 3], 2)
    assert kept == [1, 2]
    assert meta == {"total": 3, "returned": 2, "truncated": True}
    assert cli_contract.paginate([1, 2], 0)[1]["truncated"] is False
