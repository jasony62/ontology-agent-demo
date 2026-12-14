"""CLI 输出与错误契约（#584）。

这些用例只依赖桩 HTTP 服务，不需要真起 8000，也不碰任何领域的运行态。
覆盖：退出码、失败形状、argparse 归码、`--json` 兼容别名、`_http` 保留 detail。
"""

from __future__ import annotations

import argparse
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

    assert len(cli_contract.ERROR_CODES) == 10
    assert cli_contract.exit_code({"ok": False, "error_code": "ENV_UNREACHABLE"}) == 3
    assert cli_contract.exit_code({"ok": False, "error_code": "UNSUPPORTED_KIND"}) == 5
    assert cli_contract.exit_code({"ok": False, "error_code": "NOT_FOUND"}) == 1
    assert cli_contract.exit_code({"ok": False, "error_code": "INCONSISTENT"}) == 4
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


# ================================================================ #585 验收
#
# 三组只读命令：cq cases list/show、cq regression run、advice list/show。
# HTTP 用桩服务；--local 用临时领域根 + 临时工作区根，绝不写运行态。

CQ_URL = "/api/domains/current/cq/set"
ADVICE_URL = "/api/domains/current/advice"


def _http_cases() -> list[dict]:
    cases = []
    for index in range(1, 21):
        cases.append({
            "id": f"Q{index:02d}",
            "short_id": f"Q{index:02d}",
            "cq": f"问题 {index}",
            "rule": "R1",
            "expected_type": "retrieval",
            "status": "active" if index <= 18 else "draft",
            "review": {"required": False},
            "regression": {"query": "ASK { ?s ?p ?o }", "expect": True},
            "located": index <= 18,
            "answerable": index <= 16,
        })
    return cases


CQ_SUMMARY = {
    "total": 20,
    "by_status": {"active": 18, "draft": 2},
    "by_type": {"retrieval": 20},
    "located": 18,
    "answerable": 16,
    "gap": 2,
}


def _cq_http_body_with(cases: list[dict], summary: dict) -> dict:
    return {
        "ontology_id": "agent_task",
        "suite": "agent_task",
        "summary": summary,
        "cases": cases,
    }


def _cq_http_body() -> dict:
    return _cq_http_body_with(_http_cases(), CQ_SUMMARY)


def _cq_local_env(tmp_path: Path, cases: list[dict]) -> dict[str, str]:
    """临时领域根 + 临时工作区根：--local 读这里，不碰 data/。"""
    import shutil

    domains = tmp_path / "domains"
    shutil.copytree(
        ROOT / "examples" / "agent_task",
        domains / "agent_task",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    workspace = tmp_path / "workspaces" / "agent_task"
    workspace.mkdir(parents=True)
    (workspace / "cq_set.json").write_text(
        json.dumps({"suite": "agent_task", "cases": cases}, ensure_ascii=False),
        encoding="utf-8",
    )
    return {
        "ONTOLOGY_DOMAINS_ROOT": str(domains),
        "ONTOLOGY_DOMAIN": "agent_task",
        "ONTOLOGY_WORKSPACES_ROOT": str(tmp_path / "workspaces"),
    }


def test_585_cases_list_http_defaults_and_pagination():
    with _Stub({CQ_URL: (200, _cq_http_body())}) as stub:
        base = f"http://127.0.0.1:{stub.port}"
        full = _run("ontologyctl.py", "cq", "cases", "list", api_base=base)
        limited = _run("ontologyctl.py", "cq", "cases", "list", "--limit", "5",
                       api_base=base)

    assert full.returncode == 0
    out = _json(full.stdout)
    assert out["channel"] == "http" and out["derived"] is True
    assert out["total"] == 20 and out["returned"] == 20 and out["truncated"] is False
    assert out["counts"] == CQ_SUMMARY
    assert set(out["cases"][0]) == {
        "id", "short_id", "status", "cq", "rule", "located", "answerable",
    }

    assert limited.returncode == 0
    page = _json(limited.stdout)
    assert page["total"] == 20 and page["returned"] == 5 and page["truncated"] is True


def test_585_fields_projection_and_unknown_field_exits_5():
    with _Stub({CQ_URL: (200, _cq_http_body())}) as stub:
        base = f"http://127.0.0.1:{stub.port}"
        picked = _run("ontologyctl.py", "cq", "cases", "list", "--fields", "id,cq",
                      "--limit", "1", api_base=base)
        bad = _run("ontologyctl.py", "cq", "cases", "list", "--fields", "id,nope",
                   api_base=base)

    assert picked.returncode == 0
    out = _json(picked.stdout)
    assert out["total"] == 20 and out["returned"] == 1      # 元信息不被裁
    assert set(out["cases"][0]) == {"id", "cq"}

    assert bad.returncode == 5
    err = _json(bad.stdout)
    assert err["error_code"] == "INVALID_ARGUMENT"
    assert "可用字段" in err["error"]
    assert "located" in err["error"]


def test_585_answerable_filter_keeps_counts_from_set_summary():
    with _Stub({CQ_URL: (200, _cq_http_body())}) as stub:
        proc = _run("ontologyctl.py", "cq", "cases", "list", "--answerable", "no",
                    api_base=f"http://127.0.0.1:{stub.port}")

    assert proc.returncode == 0
    out = _json(proc.stdout)
    assert out["returned"] == 4 and out["total"] == 4
    assert all(item["answerable"] is False for item in out["cases"])
    assert out["counts"] == CQ_SUMMARY


def test_585_cases_local_derived_fields_are_null(tmp_path):
    env = _cq_local_env(tmp_path, _http_cases())
    proc = _run("ontologyctl.py", "cq", "cases", "list", "--local",
                env_extra=env)

    assert proc.returncode == 0
    out = _json(proc.stdout)
    assert out["channel"] == "local" and out["derived"] is False
    assert out["total"] == 20
    first = out["cases"][0]
    assert first["located"] is None and first["answerable"] is None
    assert first["cq"] == "问题 1"
    # 有数据时不该多一行噪声：空集提示只属于空集。
    assert "hint" not in out


def test_585_cases_local_reads_imported_workspace(tmp_path):
    """导入态用工作区 id 存题：按 domain.name 拼路径会读到空集。"""
    import shutil

    domains = tmp_path / "domains"
    shutil.copytree(
        ROOT / "examples" / "agent_task", domains / "agent_task",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    workspace_id = "ws-imported"
    workspace = tmp_path / "workspaces" / workspace_id
    workspace.mkdir(parents=True)
    (workspace / "meta.json").write_text(
        json.dumps({"id": workspace_id, "mode": "imported"}), encoding="utf-8",
    )
    (workspace / "cq_set.json").write_text(
        json.dumps({"suite": "w", "cases": [{"id": "W01", "cq": "导入题",
                                             "status": "active"}]},
                    ensure_ascii=False),
        encoding="utf-8",
    )
    (tmp_path / "workspaces" / "_current.json").write_text(
        json.dumps({"current_id": workspace_id, "mode": "imported"}),
        encoding="utf-8",
    )
    env = {
        "ONTOLOGY_DOMAINS_ROOT": str(domains),
        "ONTOLOGY_DOMAIN": "agent_task",
        "ONTOLOGY_WORKSPACES_ROOT": str(tmp_path / "workspaces"),
    }
    proc = _run("ontologyctl.py", "cq", "cases", "list", "--local", env_extra=env)

    assert proc.returncode == 0
    out = _json(proc.stdout)
    assert out["ontology_id"] == workspace_id
    assert [item["id"] for item in out["cases"]] == ["W01"]


def test_585_cases_local_answerable_filter_is_invalid(tmp_path):
    env = _cq_local_env(tmp_path, _http_cases())
    proc = _run("ontologyctl.py", "cq", "cases", "list", "--local",
                "--answerable", "no", env_extra=env)

    assert proc.returncode == 5
    out = _json(proc.stdout)
    assert out["error_code"] == "INVALID_ARGUMENT"
    assert "--answerable" in out["error"]


def test_585_cases_show_http_matches_local(tmp_path):
    env = _cq_local_env(tmp_path, _http_cases())
    with _Stub({CQ_URL: (200, _cq_http_body())}) as stub:
        served = _run("ontologyctl.py", "cq", "cases", "show", "Q03",
                      api_base=f"http://127.0.0.1:{stub.port}")
    local = _run("ontologyctl.py", "cq", "cases", "show", "Q03", "--local",
                 env_extra=env)

    assert served.returncode == 0 and local.returncode == 0
    http_case = _json(served.stdout)["case"]
    local_case = _json(local.stdout)["case"]
    for key in ("cq", "rule", "regression"):
        assert http_case[key] == local_case[key]
    assert local_case["located"] is None
    assert _json(served.stdout)["derived"] is True
    assert _json(local.stdout)["derived"] is False


def test_585_cases_show_unknown_id_is_not_found():
    with _Stub({CQ_URL: (200, _cq_http_body())}) as stub:
        proc = _run("ontologyctl.py", "cq", "cases", "show", "Q99",
                    api_base=f"http://127.0.0.1:{stub.port}")

    assert proc.returncode == 1
    out = _json(proc.stdout)
    assert out["error_code"] == "NOT_FOUND" and out["http_status"] is None
    assert "cq cases list" in out["fix"]


CQ_STATE_CASES = {
    "pass": {"query": "ASK { ?s ?p ?o }", "expect": True},
    "fail": {"query": "ASK { ?s ?p ?o }", "expect": False},
    "not_tested": None,
    "cannot_tell": {"query": "SELECT ?s WHERE {", "expect": True},
}


@pytest.mark.parametrize("state,expected_exit", [
    ("pass", 0), ("fail", 1), ("not_tested", 2), ("cannot_tell", 2),
])
def test_585_regression_state_to_exit_code(tmp_path, state, expected_exit):
    case = {
        "id": "Q01", "cq": "测试题", "status": "active", "rule": "R1",
        "review": {"required": False},
    }
    if CQ_STATE_CASES[state] is not None:
        case["regression"] = CQ_STATE_CASES[state]
    env = _cq_local_env(tmp_path, [case])
    proc = _run("ontologyctl.py", "cq", "regression", "run", "--case", "Q01",
                "--local", env_extra=env)

    assert proc.returncode == expected_exit
    out = _json(proc.stdout)
    assert out["state"] == state and out["exit_code"] == expected_exit
    if state == "pass":
        assert out["ok"] is True and out["error_code"] is None
    if state == "fail":
        assert out["ok"] is False and out["error_code"] is None
        assert "expect" in out["hint"] or "detail" in out["hint"]
    if state in ("not_tested", "cannot_tell"):
        assert out["ok"] is False and out["error_code"] == "UNDECIDABLE"


def test_585_regression_rejected_case_is_flagged(tmp_path):
    case = {
        "id": "Q01", "cq": "测试题", "status": "draft",
        "review": {"required": True, "state": "rejected", "by": "human",
                   "at": "2026-12-13"},
        "regression": {"query": "ASK { ?s ?p ?o }", "expect": True},
    }
    env = _cq_local_env(tmp_path, [case])
    proc = _run("ontologyctl.py", "cq", "regression", "run", "--case", "Q01",
                "--local", env_extra=env)

    assert proc.returncode == 0
    out = _json(proc.stdout)
    assert out["excluded_from_formal"] is True
    assert "正式回归会排除" in out["excluded_reason"]


def test_585_regression_http_pass_and_missing_case():
    body = {"id": "Q03", "state": "pass", "detail": {"expect": True, "actual": True}}
    routes = {
        "/api/domains/current/cq/cases/Q03/regression/run": (200, body),
    }
    with _Stub(routes) as stub:
        base = f"http://127.0.0.1:{stub.port}"
        passed = _run("ontologyctl.py", "cq", "regression", "run", "--case", "Q03",
                      api_base=base)
        missing = _run("ontologyctl.py", "cq", "regression", "run", "--case", "Q99",
                       api_base=base)

    assert passed.returncode == 0
    out = _json(passed.stdout)
    assert out["state"] == "pass" and out["channel"] == "http"

    assert missing.returncode == 1
    out = _json(missing.stdout)
    assert out["error_code"] == "NOT_FOUND" and out["http_status"] == 404


def test_585_regression_service_down_exits_3():
    proc = _run(
        "ontologyctl.py", "cq", "regression", "run", "--case", "Q03",
        api_base=f"http://127.0.0.1:{_free_port()}",
    )

    assert proc.returncode == 3
    out = _json(proc.stdout)
    assert out["error_code"] == "ENV_UNREACHABLE"
    assert "make run" in out["fix"]


ADVICE_PROPOSAL = {
    "id": "P1",
    "title": "补一条公理",
    "category": "axiom",
    "review": "pending",
    "status": "draft",
    "preflight": {"ok": False, "checked_at": "2026-12-13T00:00:00+00:00"},
    "updated_at": "2026-12-13T00:00:00+00:00",
}


def _advice_view_body() -> dict:
    return {
        "ontology_id": "agent_task",
        "counts": {"none": 0, "pending": 1, "approved": 0, "rejected": 0,
                   "total": 1, "applied": 0,
                   "requests": {"pending": 1, "answered": 0, "withdrawn": 0,
                                "total": 1}},
        "proposals": [ADVICE_PROPOSAL],
        "requests": [{"id": "R01", "title": "请求单", "status": "pending"}],
        "updated_at": "2026-12-13T00:00:00+00:00",
    }


def _advice_local_env(tmp_path: Path) -> dict[str, str]:
    import shutil

    domains = tmp_path / "domains"
    shutil.copytree(
        ROOT / "examples" / "agent_task", domains / "agent_task",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    workspace = tmp_path / "workspaces" / "agent_task"
    workspace.mkdir(parents=True)
    (workspace / "ontology_proposals.json").write_text(
        json.dumps({
            "version": 1, "next_seq": 2, "next_request_seq": 2,
            "proposals": [ADVICE_PROPOSAL],
            "requests": [{"id": "R01", "title": "请求单", "status": "pending",
                          "created_at": "2026-12-13T00:00:00+00:00"}],
        }, ensure_ascii=False),
        encoding="utf-8",
    )
    return {
        "ONTOLOGY_DOMAINS_ROOT": str(domains),
        "ONTOLOGY_DOMAIN": "agent_task",
        "ONTOLOGY_WORKSPACES_ROOT": str(tmp_path / "workspaces"),
    }


def test_585_advice_list_http_defaults_and_no_requests():
    with _Stub({ADVICE_URL: (200, _advice_view_body())}) as stub:
        base = f"http://127.0.0.1:{stub.port}"
        full = _run("ontologyctl.py", "advice", "list", api_base=base)
        quiet = _run("ontologyctl.py", "advice", "list", "--no-requests",
                     api_base=base)

    assert full.returncode == 0
    out = _json(full.stdout)
    assert out["total"] == 1 and out["returned"] == 1 and out["truncated"] is False
    assert set(out["proposals"][0]) == {
        "id", "title", "category", "review", "status", "preflight_ok", "updated_at",
    }
    assert out["requests"][0]["id"] == "R01"

    assert quiet.returncode == 0
    assert "requests" not in _json(quiet.stdout)


def test_585_advice_list_local_filters_and_limits(tmp_path):
    env = _advice_local_env(tmp_path)
    pending = _run("ontologyctl.py", "advice", "list", "--review", "pending",
                   "--local", env_extra=env)
    approved = _run("ontologyctl.py", "advice", "list", "--review", "approved",
                    "--local", env_extra=env)
    limited = _run("ontologyctl.py", "advice", "list", "--limit", "0",
                   "--local", env_extra=env)

    assert pending.returncode == 0
    out = _json(pending.stdout)
    assert out["channel"] == "local" and out["returned"] == 1
    assert out["proposals"][0]["id"] == "P1"
    assert "hint" not in out

    assert approved.returncode == 0
    # 过滤成空 ≠ 本地没有资产：不该冒充空集提示。
    assert "hint" not in _json(approved.stdout)

    assert limited.returncode == 0
    assert _json(limited.stdout)["truncated"] is False


def test_585_advice_show_local_matches_http(tmp_path):
    proposal = dict(ADVICE_PROPOSAL)
    proposal["events"] = []
    body = {"ontology_id": "agent_task", "proposal": proposal, "actions": []}
    env = _advice_local_env(tmp_path)
    with _Stub({f"{ADVICE_URL}/P1": (200, body)}) as stub:
        served = _run("ontologyctl.py", "advice", "show", "P1",
                      api_base=f"http://127.0.0.1:{stub.port}")
    local = _run("ontologyctl.py", "advice", "show", "P1", "--local", env_extra=env)

    assert served.returncode == 0 and local.returncode == 0
    http_out = _json(served.stdout)
    local_out = _json(local.stdout)
    assert http_out["channel"] == "http" and local_out["channel"] == "local"
    for key in ("id", "title", "category", "review", "status"):
        assert http_out["proposal"][key] == local_out["proposal"][key]
    assert local_out["proposal"]["id"] == "P1"


def test_585_advice_show_local(tmp_path):
    env = _advice_local_env(tmp_path)
    proc = _run("ontologyctl.py", "advice", "show", "P1", "--local", env_extra=env)

    assert proc.returncode == 0
    out = _json(proc.stdout)
    assert out["channel"] == "local"
    assert out["proposal"]["id"] == "P1"
    assert out["proposal"]["title"] == "补一条公理"
    assert "actions" in out
    # 只读入口：动作归属要说清楚，别让智能体去找不存在的 CLI 处置参数。
    assert "工作台" in out["hint"] and "MCP" in out["hint"]


def test_585_advice_show_request_id_is_not_found():
    detail = "改进建议不存在：R01"
    with _Stub({f"{ADVICE_URL}/R01": (400, {"detail": detail})}) as stub:
        proc = _run("ontologyctl.py", "advice", "show", "R01",
                    api_base=f"http://127.0.0.1:{stub.port}")

    assert proc.returncode == 1
    out = _json(proc.stdout)
    assert out["error_code"] == "NOT_FOUND"
    assert "advice list --request-status pending" in out["hint"]


def test_585_read_commands_emit_single_json_object(tmp_path):
    env = _advice_local_env(tmp_path)
    for argv in (
        ("cq", "cases", "list", "--local"),
        ("advice", "list", "--local"),
    ):
        proc = _run("ontologyctl.py", *argv, env_extra=env)
        assert proc.returncode == 0, proc.stderr
        assert proc.stdout.strip().startswith("{")
        _json(proc.stdout)          # 一行一个 JSON，没有裸 print 混入


# ---------------------------------------------------------------- #585 输出自证
#
# 空集可以返回 ok:true，但必须说清「哪份身份为空」，且不得把用户再送回同一通道；
# --answerable 与 counts.gap 是两个口径（结论有无 / 证据有无），不能读成一个。


def test_585_local_empty_cases_list_self_explains(tmp_path):
    env = _cq_local_env(tmp_path, [])
    proc = _run("ontologyctl.py", "cq", "cases", "list", "--local", env_extra=env)

    assert proc.returncode == 0
    out = _json(proc.stdout)
    assert out["total"] == 0 and out["returned"] == 0
    assert out["ontology_id"] in out["hint"]
    assert "cq_set.json" in out["hint"]
    assert "cq cases list 查可用题目 id" not in out["hint"]


def test_585_local_empty_case_show_points_at_the_copies(tmp_path):
    env = _cq_local_env(tmp_path, [])
    proc = _run("ontologyctl.py", "cq", "cases", "show", "T2-01", "--local",
                env_extra=env)

    assert proc.returncode == 1
    out = _json(proc.stdout)
    assert out["error_code"] == "NOT_FOUND"
    assert "cq_set.json" in out["hint"]
    # 空存储下「用 cq cases list 查 id」会绕回同一通道的另一个空集。
    assert "用 cq cases list 查可用题目 id" not in out["hint"]
    assert "HTTP" in out["hint"]


def test_585_local_empty_advice_list_self_explains(tmp_path):
    env = _cq_local_env(tmp_path, [])
    proc = _run("ontologyctl.py", "advice", "list", "--local", env_extra=env)

    assert proc.returncode == 0
    out = _json(proc.stdout)
    assert out["returned"] == 0
    assert out["ontology_id"] in out["hint"]
    assert "ontology_proposals.json" in out["hint"]


def test_585_local_empty_advice_show_points_at_the_copies(tmp_path):
    env = _cq_local_env(tmp_path, [])
    proc = _run("ontologyctl.py", "advice", "show", "P1", "--local", env_extra=env)

    assert proc.returncode == 1
    out = _json(proc.stdout)
    assert out["error_code"] == "NOT_FOUND"
    assert "ontology_proposals.json" in out["hint"]
    assert "HTTP" in out["hint"]


def test_585_unlocated_filter_matches_gap():
    with _Stub({CQ_URL: (200, _cq_http_body())}) as stub:
        proc = _run("ontologyctl.py", "cq", "cases", "list", "--unlocated",
                    api_base=f"http://127.0.0.1:{stub.port}")

    assert proc.returncode == 0
    out = _json(proc.stdout)
    assert out["returned"] == out["counts"]["gap"] == 2
    assert all(item["located"] is False for item in out["cases"])
    assert out["counts"] == CQ_SUMMARY            # 过滤不裁元信息


def test_585_unlocated_local_is_invalid_argument(tmp_path):
    env = _cq_local_env(tmp_path, _http_cases())
    proc = _run("ontologyctl.py", "cq", "cases", "list", "--local", "--unlocated",
                env_extra=env)

    assert proc.returncode == 5
    out = _json(proc.stdout)
    assert out["error_code"] == "INVALID_ARGUMENT"
    assert "--unlocated" in out["error"]
    assert "--local" in out["error"]


def test_585_answerable_no_without_conclusions_explains_gap_is_other():
    cases = [{**_http_cases()[index], "answerable": False} for index in range(4)]
    summary = {"total": 4, "located": 4, "answerable": 0, "gap": 0}
    with _Stub({CQ_URL: (200, _cq_http_body_with(cases, summary))}) as stub:
        proc = _run("ontologyctl.py", "cq", "cases", "list", "--answerable", "no",
                    api_base=f"http://127.0.0.1:{stub.port}")

    assert proc.returncode == 0
    out = _json(proc.stdout)
    assert out["returned"] == 4
    assert "coverage_cache.conclusion" in out["hint"]
    assert "--unlocated" in out["hint"]


def test_585_answerable_mixed_data_keeps_true_cases():
    cases = [
        {**_http_cases()[0], "id": "A1", "answerable": True},
        {**_http_cases()[1], "id": "A2", "answerable": True},
        {**_http_cases()[2], "id": "A3", "answerable": False},
        {**_http_cases()[3], "id": "A4", "answerable": False},
    ]
    summary = {"total": 4, "located": 4, "answerable": 2, "gap": 0}
    with _Stub({CQ_URL: (200, _cq_http_body_with(cases, summary))}) as stub:
        base = f"http://127.0.0.1:{stub.port}"
        yes = _run("ontologyctl.py", "cq", "cases", "list", "--answerable", "yes",
                   api_base=base)
        no = _run("ontologyctl.py", "cq", "cases", "list", "--answerable", "no",
                  api_base=base)

    assert yes.returncode == 0 and no.returncode == 0
    yes_out, no_out = _json(yes.stdout), _json(no.stdout)
    assert [item["id"] for item in yes_out["cases"]] == ["A1", "A2"]
    assert [item["id"] for item in no_out["cases"]] == ["A3", "A4"]
    # 有结论时不该给「尚无结论」的提示。
    assert "hint" not in yes_out and "hint" not in no_out


# ---------------------------------------------------------------- 跨平台探活
#
# MCP 探活曾依赖 Unix 命令 pgrep / lsof：Windows 上 subprocess 抛
# FileNotFoundError，整个 status 命令在探活开始前就以 INTERNAL 壳崩掉
# （7 个 status 用例在 Windows 稳定失败）。这些用例是该回归的平台无关
# 替身——桩掉探测手段即可在任意平台复现并锁住修复。


def _load_ontologyctl():
    """进程内加载 ontologyctl（模块级代码只有 sys.path 补齐与 import，无副作用）。"""
    import importlib

    if str(SCRIPTS) not in sys.path:
        sys.path.insert(0, str(SCRIPTS))
    return importlib.import_module("ontologyctl")


def _broken_run(cmd, **kwargs):
    """模拟探测命令不存在（Windows 无 pgrep；最小化 Unix 容器同样可能）。"""
    raise FileNotFoundError(2, "No such file or directory")


def test_mcp_probe_degrades_when_probe_tool_missing(monkeypatch):
    """探测手段缺失时不抛异常：running 为 None（未知≠未运行）+ probe_error 带原因。"""
    ctl = _load_ontologyctl()
    monkeypatch.setattr(ctl, "_run", _broken_run)

    probe = ctl._mcp_probe()

    assert probe["running"] is None
    assert probe["pids"] == []
    assert probe["probe_error"]
    assert "FileNotFoundError" in probe["probe_error"]


def test_port_listening_socket_probe():
    """端口探测是纯 socket：有监听为 True，无监听为 False（替代 lsof，两平台一致）。"""
    ctl = _load_ontologyctl()
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.listen(1)
    try:
        assert ctl._port_listening(port) is True
    finally:
        sock.close()
    assert ctl._port_listening(port, timeout=0.2) is False


def test_status_survives_probe_failure(monkeypatch):
    """探活全崩也不许污染 status 的退出码——这正是 Windows 7 个用例的原始失败模式。"""
    ctl = _load_ontologyctl()
    monkeypatch.setattr(ctl, "_run", _broken_run)
    # 本机 9000 端口若有真 MCP 在听会干扰判定；本用例只测判定链，桩掉。
    monkeypatch.setattr(ctl, "_port_listening", lambda port: False)
    with _Stub({
        "/api/health": (200, HEALTH_OK),
        "/api/ontology/status": (200, ONTOLOGY_OK),
    }) as stub:
        monkeypatch.setattr(ctl, "API_BASE", f"http://127.0.0.1:{stub.port}")
        result = ctl.cmd_status(argparse.Namespace(require=None))   # 缺省 api,ontology

    assert result["exit_code"] == 0
    assert result["ok"] is True
    assert "error_code" not in result
    assert result["mcp"]["running"] is None
    assert result["mcp"]["probe_error"]


def test_status_require_mcp_falls_back_to_port_when_probe_unknown(monkeypatch):
    """进程探测未知时 --require mcp 落到端口口径：端口未监听仍判不可达，退 3。"""
    ctl = _load_ontologyctl()
    monkeypatch.setattr(ctl, "_run", _broken_run)
    monkeypatch.setattr(ctl, "_port_listening", lambda port: False)
    with _Stub({
        "/api/health": (200, HEALTH_OK),
        "/api/ontology/status": (200, ONTOLOGY_OK),
    }) as stub:
        monkeypatch.setattr(ctl, "API_BASE", f"http://127.0.0.1:{stub.port}")
        result = ctl.cmd_status(argparse.Namespace(require="mcp"))

    assert result["exit_code"] == 3
    assert result["error_code"] == "ENV_UNREACHABLE"
    assert "mcp" in result["unreachable"]


def test_reload_never_kills_on_windows(monkeypatch):
    """Windows 无 SIGHUP：os.kill(pid, 1) 会走 TerminateProcess 直接杀进程，
    reload 在 win32 上绝不能发信号，只能报 unsupported。"""
    ctl = _load_ontologyctl()
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(ctl, "_http", lambda *a, **kw: {"status": 0, "error": "stubbed"})

    def forbidden_kill(*a, **kw):
        raise AssertionError("Windows 上不允许调用 os.kill")

    monkeypatch.setattr(ctl.os, "kill", forbidden_kill)
    # 探活即便拿到了 pid（running=True），也不许进入发信号分支。
    monkeypatch.setattr(
        ctl, "_mcp_probe",
        lambda: {"running": True, "pids": ["4242"], "port": ctl.MCP_PORT,
                 "port_listening": False, "probe_error": None},
    )
    result = ctl.cmd_reload(argparse.Namespace())

    assert result["mcp"]["sighup"] == "unsupported"
