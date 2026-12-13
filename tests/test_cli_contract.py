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


def _run(
    script: Path,
    *args: str,
    api_base: str | None = None,
    env_extra: dict[str, str] | None = None,
) -> subprocess.CompletedProcess:
    path = Path(script)
    if not path.is_absolute():
        path = SCRIPTS / path
    env = dict(os.environ)
    if api_base is not None:
        env["DOUBAO_API_BASE"] = api_base
    if env_extra:
        env.update(env_extra)
    return subprocess.run(
        [sys.executable, str(path), *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        env=env,
        timeout=180,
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


# ================================================================ #583 验收
#
# A1/A2：status 判定；B1/B2/B3：能力发现与通用调用。
# 仍然只用桩 HTTP 服务 + 临时领域根，不依赖 8000，也不写运行态。

HEALTH_OK = {
    "domain": "agent_task",
    "dirty": False,
    "pending_changes": 0,
    "contract": {"dangling": []},
}
ONTOLOGY_OK = {
    "dirty": False,
    "pending_changes": 0,
    "baseline_file_hash": "abc123",
}
GUIDE_OK = {
    "domain": "agent_task",
    "mode": "domain",
    "runtime": {
        "query_kinds": ["capability_match", "orchestrate"],
        "apply_kinds": ["assign"],
    },
    "capability_slots": [
        {
            "capability": "capability_match",
            "state": "runnable",
            "reason": None,
            "note": "谁能做这个任务",
        },
        {
            "capability": "assign",
            "state": "write_only",
            "reason": "会改图",
            "note": "分配任务",
        },
    ],
}


def test_583_status_require_api_exits_3():
    """验收 1：停服务 + `--require api` → 退 3，unreachable 只含 api。"""
    proc = _run(
        "ontologyctl.py", "status", "--require", "api",
        api_base=f"http://127.0.0.1:{_free_port()}",
    )

    assert proc.returncode == 3
    out = _json(proc.stdout)
    assert out["ok"] is False
    assert out["exit_code"] == 3
    assert out["unreachable"] == ["api"]
    assert out["error_code"] == "ENV_UNREACHABLE"


def test_583_status_service_up_exits_0():
    """验收 2：服务健康 + 两端一致 → 退 0，ok=true。"""
    with _Stub({
        "/api/health": (200, HEALTH_OK),
        "/api/ontology/status": (200, ONTOLOGY_OK),
    }) as stub:
        proc = _run(
            "ontologyctl.py", "status",
            api_base=f"http://127.0.0.1:{stub.port}",
        )

    assert proc.returncode == 0
    out = _json(proc.stdout)
    assert out["ok"] is True
    assert out["exit_code"] == 0
    assert out["consistency"]["consistent"] is True


def test_583_status_require_consistency_mismatch_exits_4():
    """验收 4：两端 dirty 不一致 + `--require consistency` → 退 4。"""
    health = {**HEALTH_OK, "dirty": True, "pending_changes": 1}
    ontology = {**ONTOLOGY_OK, "dirty": False, "pending_changes": 0}
    with _Stub({
        "/api/health": (200, health),
        "/api/ontology/status": (200, ontology),
    }) as stub:
        proc = _run(
            "ontologyctl.py", "status", "--require", "consistency",
            api_base=f"http://127.0.0.1:{stub.port}",
        )

    assert proc.returncode == 4
    out = _json(proc.stdout)
    assert out["ok"] is False
    assert out["exit_code"] == 4
    assert out["inconsistent"] is True
    assert out["consistency"]["consistent"] is False


def _onto_root(tmp_path: Path) -> dict[str, str]:
    """临时领域根：只装 onto_playground，用它验证 `--domain` 走本地。"""
    import shutil

    target = tmp_path / "domains"
    shutil.copytree(
        ROOT / "examples" / "onto_playground",
        target / "onto_playground",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    return {"ONTOLOGY_DOMAINS_ROOT": str(target), "ONTOLOGY_DOMAIN": "onto_playground"}


def test_583_capabilities_never_borrows_another_domain(tmp_path):
    """验收 5b：服务当前是 agent_task，`--domain onto_playground` 必须走本地。"""
    env = _onto_root(tmp_path)
    with _Stub({
        "/api/health": (200, HEALTH_OK),
        "/api/domains/current/guide": (200, GUIDE_OK),
    }) as stub:
        mismatched = _run(
            "query.py", "--domain", "onto_playground", "capabilities",
            api_base=f"http://127.0.0.1:{stub.port}", env_extra=env,
        )
        serving = _run(
            "query.py", "capabilities",
            api_base=f"http://127.0.0.1:{stub.port}", env_extra=env,
        )

    assert mismatched.returncode == 0
    local = _json(mismatched.stdout)
    assert local["source"] == "local"
    assert local["domain"] == "onto_playground"
    assert local["slots"] is None                 # 本地拿不到状态就不编
    assert {"reachability", "activation_check", "compliance_check"} <= set(
        local["query_kinds"]
    )
    assert "Traceback" not in mismatched.stderr

    assert serving.returncode == 0
    served = _json(serving.stdout)
    assert served["source"] == "http"
    assert served["domain"] == "agent_task"
    assert served["query_kinds"] == ["capability_match", "orchestrate"]
    assert served["slots"] and served["slots"][0]["state"] == "runnable"


def test_583_capabilities_local_profile(tmp_path):
    """验收 5：`--local` 输出处理器表，slots 明说拿不到。"""
    env = _onto_root(tmp_path)
    proc = _run(
        "query.py", "--domain", "onto_playground", "capabilities", "--local",
        env_extra=env,
    )

    assert proc.returncode == 0
    out = _json(proc.stdout)
    assert out["source"] == "local"
    assert out["slots"] is None
    assert out["apply_kinds"] == []
    assert "reachability" in out["query_kinds"]


def test_583_call_local_matches_legacy_and_has_no_traceback(tmp_path):
    """验收 6/7：本地 call 与旧子命令逐字段一致；跨领域 call 不吐 traceback。"""
    env = _onto_root(tmp_path)
    local_call = _run(
        "query.py", "--domain", "onto_playground", "call",
        "--kind", "reachability", "--params", '{"capability":"x"}', "--local",
        env_extra=env,
    )
    assert local_call.returncode == 0
    assert local_call.stdout.strip()
    assert "Traceback" not in local_call.stderr

    called = _run(
        "query.py", "call", "--kind", "capability_match",
        "--params", '{"task":"t_login_dev"}', "--local",
    )
    legacy = _run(
        "query.py", "capability_match", "--task", "t_login_dev", "--local",
    )
    assert called.returncode == 0 and legacy.returncode == 0
    a = _json(called.stdout)
    b = _json(legacy.stdout)
    for envelope in ("domain", "channel"):
        a.pop(envelope, None)
        b.pop(envelope, None)
    assert a == b


def test_583_unknown_kind_exits_5_and_lists_available():
    """验收 8：未知 kind → 退 5，错误里列出可用 kind，fix 指向 capabilities。"""
    proc = _run("query.py", "call", "--kind", "nope", "--local")

    assert proc.returncode == 5
    out = _json(proc.stdout)
    assert out["error_code"] == "UNSUPPORTED_KIND"
    assert "capability_match" in out["error"]
    assert "capabilities" in out["fix"]
    assert "Traceback" not in proc.stderr


def test_583_write_capability_on_read_endpoint_is_not_swallowed():
    """验收 9：服务端 400「是变更能力」原样透出，退 5，不回退本地。"""
    detail = "assign 是变更能力，请改用 /api/domains/current/capabilities/apply"
    with _Stub({
        "/api/health": (200, HEALTH_OK),
        "/api/domains/current/capabilities/query": (400, {"detail": detail}),
    }) as stub:
        proc = _run(
            "query.py", "call", "--kind", "assign",
            "--params", '{"task":"t","agent":"a"}',
            api_base=f"http://127.0.0.1:{stub.port}",
        )

    assert proc.returncode == 5
    out = _json(proc.stdout)
    assert out["error_code"] == "UNSUPPORTED_KIND"
    assert "是变更能力" in out["error"]
    assert out["channel"] == "http"
    assert "Traceback" not in proc.stderr


def test_583_server_error_exits_1():
    """5xx 是服务端错误（1），不是调用方错误（5）。"""
    with _Stub({
        "/api/health": (200, HEALTH_OK),
        "/api/domains/current/capabilities/query": (500, {"detail": "boom"}),
    }) as stub:
        proc = _run(
            "query.py", "call", "--kind", "capability_match",
            "--params", '{"task":"t_login_dev"}',
            api_base=f"http://127.0.0.1:{stub.port}",
        )

    assert proc.returncode == 1
    out = _json(proc.stdout)
    assert out["error_code"] == "HTTP_REJECTED"
    assert out["http_status"] == 500
    assert "boom" in out["error"]


def test_583_bad_params_json_is_invalid_argument():
    proc = _run("query.py", "call", "--kind", "x", "--params", "{not json", "--local")

    assert proc.returncode == 5
    out = _json(proc.stdout)
    assert out["error_code"] == "INVALID_ARGUMENT"
    assert "JSON" in out["error"]
    assert "Traceback" not in proc.stderr


def test_583_schema_http_and_local(tmp_path):
    schema = {
        "creatable": True,
        "class": "capability_class",
        "id_field": "name",
        "fields": [{"name": "name", "kind": "literal", "type": "str", "required": True}],
    }
    with _Stub({
        "/api/health": (200, HEALTH_OK),
        "/api/domains/current/entities/schema": (200, schema),
    }) as stub:
        served = _run(
            "query.py", "schema",
            api_base=f"http://127.0.0.1:{stub.port}",
        )
    assert served.returncode == 0
    assert _json(served.stdout)["class"] == "capability_class"

    env = _onto_root(tmp_path)
    local = _run("query.py", "--domain", "onto_playground", "schema", "--local",
                 env_extra=env)
    assert local.returncode == 0
    out = _json(local.stdout)
    assert out["source"] == "local"
    assert out["class"] == "capability_class"
    assert out["creatable"] is True


def test_583_http_domain_mismatch_refuses_to_impersonate(tmp_path):
    """A5：`--http` 与服务端领域不一致时直接报错退 5，不拿另一个领域的结果。"""
    env = _onto_root(tmp_path)
    with _Stub({"/api/health": (200, HEALTH_OK)}) as stub:
        proc = _run(
            "query.py", "--domain", "onto_playground", "classes", "--http",
            api_base=f"http://127.0.0.1:{stub.port}", env_extra=env,
        )

    assert proc.returncode == 5
    out = _json(proc.stdout)
    assert out["error_code"] == "CONFLICT"
    assert "DOMAIN_MISMATCH" in out["error"]
    assert out["exit_code"] == 5
    assert "Traceback" not in proc.stderr
