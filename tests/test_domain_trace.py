"""领域工具留痕与回放（#558）。

覆盖四件事：
    - 开关关闭时一个字节都不写；开启时落在工作区，不碰 examples/ 与 domains/；
    - 记录形状 `{tool, params, result, timestamp, content_hash}`；
    - 两份记录对比只列 changed_fields，易变字段不刷屏；
    - 离线（FakeEngine）/ 在线（真实引擎）两种回放口径明确区分。
"""

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from domains import trace  # noqa: E402


@pytest.fixture(autouse=True)
def workspace(tmp_path, monkeypatch):
    root = tmp_path / "workspaces"
    monkeypatch.setenv("ONTOLOGY_WORKSPACES_ROOT", str(root))
    monkeypatch.setenv(trace.ENV_RUN, "run-a")
    monkeypatch.delenv(trace.ENV_ENABLED, raising=False)
    return root


def _enable(monkeypatch):
    monkeypatch.setenv(trace.ENV_ENABLED, "1")


def _entries(domain="demo"):
    return trace.read_run(domain, "run-a")


def _make_domain(tmp_path: Path, name: str = "demo") -> Path:
    from domains.diagnostics import write_scaffold

    pkg = tmp_path / name
    write_scaffold(pkg, name)
    (pkg / "mcp.py").write_text(
        '''"""回放测试用领域工具。"""

from ontology_plugin_sdk import ToolRegistrar


def register_tools(registrar: ToolRegistrar, get_adapter) -> None:
    @registrar.tool(description="回显文本")
    def echo(text: str, persist: bool = False) -> dict:
        return {"echo": text, "count": len(text)}
''',
        encoding="utf-8",
    )
    return pkg


# ---------------------------------------------------------------- 留痕


def test_disabled_recording_writes_nothing(workspace):
    assert trace.record("demo", "echo", {"text": "hi"}, {"echo": "hi"}) is None
    assert not workspace.exists()


def test_record_writes_under_workspace_with_contract_fields(monkeypatch, workspace):
    _enable(monkeypatch)

    entry = trace.record("demo", "echo", {"text": "hi"}, {"echo": "hi", "count": 2})

    assert entry is not None
    path = workspace / "demo" / trace.TRACE_DIR / "run-a.jsonl"
    assert path.is_file()
    stored = json.loads(path.read_text(encoding="utf-8").splitlines()[0])
    assert stored["tool"] == "echo"
    assert stored["params"] == {"text": "hi"}
    assert stored["result"] == {"echo": "hi", "count": 2}
    assert stored["timestamp"]
    assert stored["content_hash"].startswith("sha256:")
    assert stored["channel"] == "mcp"


def test_record_never_raises_on_unserializable_result(monkeypatch):
    _enable(monkeypatch)

    entry = trace.record("demo", "echo", {"text": "hi"}, {1, 2, 3})

    assert entry is not None
    assert sorted(entry["result"]) == [1, 2, 3]


def test_trace_never_pollutes_package_dirs(monkeypatch, tmp_path, workspace):
    _enable(monkeypatch)
    pkg = _make_domain(tmp_path)

    trace.record("demo", "echo", {"text": "hi"}, {"echo": "hi"})

    assert (workspace / "demo" / trace.TRACE_DIR).is_dir()
    assert not list(pkg.rglob("*.jsonl"))


def test_list_runs_reports_recorded_runs(monkeypatch):
    _enable(monkeypatch)
    trace.record("demo", "echo", {"text": "hi"}, {"echo": "hi"})

    runs = trace.list_runs("demo")

    assert [item["run_id"] for item in runs] == ["run-a"]
    assert runs[0]["calls"] == 1


# ---------------------------------------------------------------- 对比


def test_diff_reports_only_changed_fields_and_ignores_volatile():
    before = {"agents": ["a", "b"], "elapsed_ms": 10, "nested": {"ok": True, "v": 1}}
    after = {"agents": ["a", "b"], "elapsed_ms": 99, "nested": {"ok": True, "v": 2}}

    diff = trace.diff_results(before, after)

    assert diff["same"] is False
    assert diff["changed_fields"] == ["nested.v"]


def test_compare_two_recorded_runs(monkeypatch):
    _enable(monkeypatch)
    trace.record("demo", "echo", {"text": "hi"}, {"echo": "hi", "count": 2})
    monkeypatch.setenv(trace.ENV_RUN, "run-b")
    trace.record("demo", "echo", {"text": "hi"}, {"echo": "hi", "count": 3})

    result = trace.replay("demo", "run-a", compare="run-b")

    assert result["mode"] == "compare"
    assert result["ok"] is False
    call = result["calls"][0]
    assert call["same"] is False
    assert call["changed_fields"] == ["count"]
    assert call["before"] == {"echo": "hi", "count": 2}
    assert result["note"]


def test_compare_identical_runs_is_same():
    assert trace.diff_results({"a": 1}, {"a": 1}) == {"same": True, "changed_fields": []}


# ---------------------------------------------------------------- 回放


def _record_echo(tmp_path: Path, name: str = "demo"):
    _make_domain(tmp_path, name)
    trace.record(name, "echo", {"text": "hi"}, {"echo": "hi", "count": 2})


def _write_record(name: str, entry: dict, run: str = "run-a") -> None:
    path = trace.trace_path(name, run)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(entry, ensure_ascii=False) + "\n", encoding="utf-8")


def test_offline_replay_uses_fake_engine_and_states_no_reasoning(tmp_path):
    _make_domain(tmp_path)
    _write_record("demo", {
        "tool": "echo", "params": {"text": "hi"},
        "result": {"echo": "hi", "count": 2}, "timestamp": "t",
        "content_hash": trace.content_hash({"echo": "hi", "count": 2}), "channel": "mcp",
    })

    result = trace.replay("demo", "run-a", offline=True, root=tmp_path)

    assert result["mode"] == "offline"
    assert "未含推理结论" in result["note"]
    assert result["calls"][0]["same"] is True
    assert result["ok"] is True


def test_offline_replay_detects_shape_change(tmp_path):
    pkg = _make_domain(tmp_path)
    _write_record("demo", {
        "tool": "echo", "params": {"text": "hi"},
        "result": {"echo": "hi", "count": 2}, "timestamp": "t",
        "content_hash": "x", "channel": "mcp",
    })
    (pkg / "mcp.py").write_text(
        '''"""回放测试用领域工具（改版后少了 count）。"""

from ontology_plugin_sdk import ToolRegistrar


def register_tools(registrar: ToolRegistrar, get_adapter) -> None:
    @registrar.tool(description="回显文本")
    def echo(text: str) -> dict:
        return {"echo": text}
''',
        encoding="utf-8",
    )

    result = trace.replay("demo", "run-a", offline=True, root=tmp_path)

    assert result["calls"][0]["same"] is False
    assert result["ok"] is False


def test_online_replay_uses_real_engine_and_labels_it(tmp_path):
    _make_domain(tmp_path)
    _write_record("demo", {
        "tool": "echo", "params": {"text": "hi"},
        "result": {"echo": "hi", "count": 2}, "timestamp": "t",
        "content_hash": "x", "channel": "mcp",
    })

    result = trace.replay("demo", "run-a", offline=False, root=tmp_path)

    assert result["mode"] == "online"
    assert "真实引擎" in result["note"]
    assert result["calls"][0]["same"] is True


def test_online_replay_detects_value_change_offline_only_checks_shape(tmp_path):
    pkg = _make_domain(tmp_path)
    _write_record("demo", {
        "tool": "echo", "params": {"text": "hi"},
        "result": {"echo": "hi", "count": 2}, "timestamp": "t",
        "content_hash": "x", "channel": "mcp",
    })
    (pkg / "mcp.py").write_text(
        '''"""回放测试用领域工具（改版后数值变了、形状不变）。"""

from ontology_plugin_sdk import ToolRegistrar


def register_tools(registrar: ToolRegistrar, get_adapter) -> None:
    @registrar.tool(description="回显文本")
    def echo(text: str) -> dict:
        return {"echo": text, "count": 3}
''',
        encoding="utf-8",
    )

    offline = trace.replay("demo", "run-a", offline=True, root=tmp_path)
    online = trace.replay("demo", "run-a", offline=False, root=tmp_path)

    assert offline["calls"][0]["same"] is True, "离线只比形状，数值变化不算差异"
    assert "未含推理结论" in offline["note"]
    assert online["calls"][0]["same"] is False
    assert online["calls"][0]["changed_fields"] == ["count"]
    assert "真实引擎" in online["note"]


def test_replay_without_handler_is_reported_not_crashed(tmp_path):
    _make_domain(tmp_path)
    _write_record("demo", {
        "tool": "does_not_exist", "params": {},
        "result": {}, "timestamp": "t", "content_hash": "x", "channel": "mcp",
    })

    result = trace.replay("demo", "run-a", offline=True, root=tmp_path)

    assert result["calls"][0]["skipped"] is True
    assert "处理器路由失败" in result["calls"][0]["reason"]
    assert result["ok"] is False


def test_rest_channel_is_skipped_with_reason(tmp_path):
    _make_domain(tmp_path)
    _write_record("demo", {
        "tool": "capability_match", "params": {}, "result": {},
        "timestamp": "t", "content_hash": "x", "channel": "rest",
    })

    result = trace.replay("demo", "run-a", offline=True, root=tmp_path)

    assert result["calls"][0]["skipped"] is True
    assert "REST" in result["calls"][0]["reason"]


def test_replay_missing_run_lists_available(tmp_path):
    with pytest.raises(ValueError) as excinfo:
        trace.replay("demo", "nope", offline=True, root=tmp_path)

    assert "可用运行" in str(excinfo.value)


# ---------------------------------------------------------------- 工作区口径


def test_workspaces_root_matches_api_convention(monkeypatch, tmp_path):
    from api import workspaces

    monkeypatch.setenv("ONTOLOGY_WORKSPACES_ROOT", str(tmp_path / "ws"))

    assert trace.workspaces_root().resolve() == workspaces.root().resolve()


# ---------------------------------------------------------------- MCP 记录点


def _load_mcp_server():
    import importlib.util

    path = ROOT / "mcp" / "mcp_server.py"
    spec = importlib.util.spec_from_file_location("_mcp_server_trace_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _FakeServer:
    def __init__(self):
        self.tools = {}

    def tool(self, description=None, **kwargs):
        def deco(fn):
            self.tools[fn.__name__] = fn
            return fn

        return deco


def test_tool_name_guard_records_and_keeps_signature(monkeypatch):
    import inspect

    _enable(monkeypatch)
    mcp_server = _load_mcp_server()
    server = _FakeServer()
    guard = mcp_server._ToolNameGuard(server, domain="demo")

    @guard.tool(description="回显")
    def echo(text: str) -> dict:
        return {"echo": text}

    # tools/list 形状不变：包出去的仍是同名同签名的函数
    assert server.tools["echo"].__name__ == "echo"
    assert str(inspect.signature(server.tools["echo"])) == "(text: str) -> dict"

    assert server.tools["echo"]("hi") == {"echo": "hi"}
    stored = trace.read_run("demo", "run-a")
    assert stored[0]["tool"] == "echo"
    assert stored[0]["params"] == {"text": "hi"}
    assert stored[0]["result"] == {"echo": "hi"}
    assert stored[0]["channel"] == "mcp"


def test_tool_name_guard_without_domain_does_not_record(monkeypatch):
    _enable(monkeypatch)
    mcp_server = _load_mcp_server()
    server = _FakeServer()
    guard = mcp_server._ToolNameGuard(server)

    @guard.tool(description="回显")
    def echo(text: str) -> dict:
        return {"echo": text}

    server.tools["echo"]("hi")

    assert trace.list_runs("demo") == []
