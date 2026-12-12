"""领域工具调用留痕与回放（#558）。

两件事，彼此独立：

    留痕    把一次领域工具调用记成 `{tool, params, result, timestamp, content_hash}`，
            追加到运行态工作区 `<workspaces>/<domain>/tool_trace/<run-id>.jsonl`。
            默认关闭（`ONTOLOGY_DOMAIN_TRACE=1` 才写），关闭时**一个字节都不落盘**。
    回放    读一份记录，逐条重放调用并比对结果；`--compare` 则直接对比两份记录。

为什么落在工作区而不是产物仓：产物仓（`cq/artifact_repo.py`）是训练的**派生
副本**，只读运行态、绝不写回；调用留痕是运行观测数据，职责不同，混在一处会
让「导出的产物」多出与训练无关的目录。

为什么不 import `api.workspaces`：`api` → `domains` 是既有依赖方向，反向
import 会成环。这里只复刻同一份 env 解析规则（`ONTOLOGY_WORKSPACES_ROOT`，
缺省 `<repo>/data/workspaces`），由 `tests/test_domain_trace.py` 做一致性断言。

离线 / 在线两种回放口径刻意分开，输出里必须标注：

    离线    FakeEngine：验入参校验、处理器路由、结果形状；**未含推理结论**。
    在线    真实引擎（owlrl 物化）：逐字段 diff；可能触发领域写盘，调用前把
            `persist` 强制改成 False。
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path

ENV_ENABLED = "ONTOLOGY_DOMAIN_TRACE"
ENV_RUN = "ONTOLOGY_DOMAIN_TRACE_RUN"
TRACE_DIR = "tool_trace"

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_SAFE = re.compile(r"[^\w.-]+")

# 对比时忽略的易变字段：它们反映"这次跑了多久 / 什么时候跑的"，不是业务差异。
VOLATILE_FIELDS = frozenset({
    "elapsed", "elapsed_ms", "duration_ms", "took_ms", "timestamp", "ts",
    "loaded_at", "run_id", "trace_id", "generated_at",
})

_PROCESS_RUN: str | None = None


def _truthy(value: str | None) -> bool:
    return str(value or "").strip().lower() in {"1", "true", "yes", "on"}


def enabled() -> bool:
    """留痕开关；每次调用重新读 env，便于测试与运行期切换。"""
    return _truthy(os.environ.get(ENV_ENABLED))


def workspaces_root() -> Path:
    """工作区根目录，与 `api.workspaces.root()` 同一口径，但**不建目录**。"""
    custom = os.environ.get("ONTOLOGY_WORKSPACES_ROOT")
    return Path(custom).expanduser() if custom else _PROJECT_ROOT / "data" / "workspaces"


def _safe_part(value: str, label: str) -> str:
    text = _SAFE.sub("_", str(value or "").strip())
    if not text:
        raise ValueError(f"{label}不能为空")
    return text


def run_id() -> str:
    """本次运行的标识：显式 `ONTOLOGY_DOMAIN_TRACE_RUN` 优先，否则进程内自动生成。"""
    global _PROCESS_RUN
    explicit = os.environ.get(ENV_RUN)
    if explicit:
        return _safe_part(explicit, "运行标识")
    if _PROCESS_RUN is None:
        _PROCESS_RUN = f"auto-{os.getpid()}-{time.strftime('%Y%m%d%H%M%S')}"
    return _PROCESS_RUN


def trace_dir(domain: str) -> Path:
    return workspaces_root() / _safe_part(domain, "领域标识") / TRACE_DIR


def trace_path(domain: str, run: str | None = None) -> Path:
    return trace_dir(domain) / f"{_safe_part(run or run_id(), '运行标识')}.jsonl"


def _canonical(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)


def content_hash(value) -> str:
    return "sha256:" + hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def record(domain: str, tool: str, params, result, *, channel: str = "mcp") -> dict | None:
    """记一条调用；关闭或写入失败都只返回 None，绝不影响业务调用。

    追加写单行 JSON：调用方是同步工具函数，避免把整份记录读进内存再重写。
    """
    if not enabled():
        return None
    try:
        entry = {
            "tool": str(tool),
            "params": _jsonable(params),
            "result": _jsonable(result),
            "timestamp": _now(),
            "content_hash": content_hash(result),
            "channel": channel,
        }
        path = trace_path(domain)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False, default=str) + "\n")
        return entry
    except Exception:  # noqa: BLE001 —— 留痕是旁路，任何失败都不该冒到调用方
        return None


def _jsonable(value):
    """把工具返回值转成可 JSON 序列化的形态（集合 / 元组 / 日期等按 str 降级）。"""
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [_jsonable(v) for v in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def read_run(domain: str, run: str) -> list[dict]:
    """读一份记录；文件不存在时抛 ValueError 并列出可用运行。"""
    path = trace_path(domain, run)
    if not path.is_file():
        available = ", ".join(item["run_id"] for item in list_runs(domain)) or "（无）"
        raise ValueError(f"没有找到留痕记录 {run!r}（{path}）；可用运行：{available}")
    entries = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if isinstance(item, dict) and item.get("tool"):
            entries.append(item)
    return entries


def list_runs(domain: str) -> list[dict]:
    """列出该领域的留痕运行（按修改时间倒序，只读，不建目录）。"""
    directory = trace_dir(domain)
    if not directory.is_dir():
        return []
    out = []
    for path in directory.glob("*.jsonl"):
        try:
            stat = path.stat()
            calls = sum(1 for line in path.read_text(encoding="utf-8").splitlines() if line.strip())
        except OSError:
            continue
        out.append({
            "run_id": path.stem,
            "path": str(path),
            "calls": calls,
            "modified_at": datetime.fromtimestamp(stat.st_mtime, timezone.utc).isoformat(
                timespec="seconds"
            ),
        })
    return sorted(out, key=lambda item: item["modified_at"], reverse=True)


# ---------------------------------------------------------------- 对比


def _flatten(value, prefix: str = "", out: dict | None = None) -> dict:
    """把嵌套结果摊平成「路径 → 值」；list 整体当叶子（顺序即语义）。"""
    out = {} if out is None else out
    if isinstance(value, dict):
        for key, item in value.items():
            path = f"{prefix}.{key}" if prefix else str(key)
            if str(key) in VOLATILE_FIELDS and not prefix:
                continue
            _flatten(item, path, out)
    else:
        out[prefix] = value
    return out


def diff_results(before, after) -> dict:
    """逐字段对比两份工具结果，返回 `{same, changed_fields}`。

    只报变化的路径：未变化字段不刷屏。易变字段（耗时 / 时间戳）默认忽略。
    """
    left = _flatten(before)
    right = _flatten(after)
    changed = sorted(
        key for key in set(left) | set(right)
        if _canonical(left.get(key)) != _canonical(right.get(key))
    )
    return {"same": not changed, "changed_fields": changed}


def result_shape(value):
    """结果形状（键 / 类型），离线模式用它替代值比对。"""
    if isinstance(value, dict):
        return {str(k): result_shape(v) for k, v in sorted(value.items())}
    if isinstance(value, (list, tuple)):
        return ["list", [result_shape(v) for v in value]]
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, str):
        return "str"
    if value is None:
        return "null"
    return type(value).__name__


# ---------------------------------------------------------------- 回放


class _CaptureRegistrar:
    """最小注册面替身：只收 `@registrar.tool(...)` 注册进来的函数。"""

    def __init__(self):
        self.tools: dict[str, object] = {}

    def tool(self, *args, **kwargs):
        name = kwargs.get("name") or (args[0] if args else None)

        def deco(fn):
            self.tools[str(name or fn.__name__)] = fn
            return fn

        return deco


def _load_package(domain: str, *, settings=None, root=None):
    from domains.registry import load_domain_module, package_onto_path

    module = load_domain_module(domain, settings=settings, root=root)
    onto = package_onto_path(domain, settings=settings, root=root)
    if not onto:
        raise ValueError(f"领域 {domain!r} 没有解析到本体文件，无法回放")
    return module, onto


def _build_adapter(module, onto: str, *, offline: bool):
    from ontology_plugin_sdk import PluginContext

    if offline:
        from rdflib import Graph
        from ontology_plugin_sdk import FakeEngine
        from ontology_plugin_sdk.engine import resolve_ns

        graph = Graph().parse(onto)
        engine = FakeEngine(ns=resolve_ns(onto, graph), graph=graph)
    else:
        from reasoner.engine import OntologyEngine

        engine = OntologyEngine(onto)
    return module.create_adapter_ctx(PluginContext.for_module(module, engine))


def _domain_tools(domain: str, adapter) -> dict:
    import importlib

    try:
        mod = importlib.import_module(f"domains.{domain}.mcp")
    except ModuleNotFoundError as exc:
        if exc.name == f"domains.{domain}.mcp":
            return {}
        raise
    registrar = _CaptureRegistrar()
    mod.register_tools(registrar, lambda: adapter)
    return registrar.tools


def _invoke(fn, params: dict) -> tuple[object, str | None]:
    """按签名绑定参数并调用；`persist` 强制关闭，回放绝不写业务数据。"""
    import inspect

    try:
        signature = inspect.signature(fn)
        bound = signature.bind_partial(**dict(params or {}))
        bound.apply_defaults()
    except TypeError as exc:
        return None, f"入参校验失败：{exc}"
    call = dict(bound.arguments)
    if "persist" in call:
        call["persist"] = False
    try:
        return fn(**call), None
    except Exception as exc:  # noqa: BLE001 —— 单条失败要进报告，不能中断整份回放
        return None, f"{type(exc).__name__}: {exc}"


def _call_entry(tool: str, before: dict, after: dict, *, shape_only: bool) -> dict:
    if shape_only:
        same = result_shape(before.get("result")) == result_shape(after.get("result"))
        entry = {"tool": tool, "same": same, "changed_fields": []}
        if not same:
            entry["before"], entry["after"] = before.get("result"), after.get("result")
        return entry
    diff = diff_results(before.get("result"), after.get("result"))
    entry = {
        "tool": tool,
        "same": diff["same"],
        "changed_fields": diff["changed_fields"],
    }
    if not diff["same"]:
        entry["before"], entry["after"] = before.get("result"), after.get("result")
    return entry


def replay(
    domain: str,
    run: str,
    *,
    compare: str | None = None,
    offline: bool = True,
    settings=None,
    root=None,
) -> dict:
    """重放一份记录（`--from`），可选对比另一份（`--compare`）。"""
    before_entries = read_run(domain, run)
    if compare:
        after_entries = read_run(domain, compare)
        return _compare_runs(domain, run, compare, before_entries, after_entries)

    note = (
        "离线重放（FakeEngine）：覆盖入参校验、处理器路由与结果形状，未含推理结论。"
        if offline else
        "在线重放（真实引擎，含 OWL 2 RL 物化）：逐字段比对结果；persist 已强制关闭。"
    )
    module, onto = _load_package(domain, settings=settings, root=root)
    adapter = _build_adapter(module, onto, offline=offline)
    tools = _domain_tools(domain, adapter)
    calls = []
    for item in before_entries:
        tool = str(item.get("tool") or "")
        channel = str(item.get("channel") or "mcp")
        if channel != "mcp":
            calls.append({
                "tool": tool,
                "same": None,
                "changed_fields": [],
                "skipped": True,
                "reason": "REST 能力调用需在线服务上下文，回放跳过（记录仍保留）",
            })
            continue
        fn = tools.get(tool)
        if fn is None:
            calls.append({
                "tool": tool,
                "same": False,
                "changed_fields": ["tool"],
                "skipped": True,
                "reason": f"当前领域包未注册工具 {tool!r}（处理器路由失败）",
            })
            continue
        result, error = _invoke(fn, item.get("params") or {})
        after = {"result": result}
        entry = _call_entry(tool, item, after, shape_only=offline)
        if error:
            entry["same"] = False
            entry["error"] = error
        calls.append(entry)
    failed = any(call.get("same") is False for call in calls)
    return {
        "ok": not failed,
        "mode": "offline" if offline else "online",
        "domain": domain,
        "run_id": run,
        "note": note,
        "calls": calls,
        "summary": {
            "calls": len(calls),
            "same": sum(1 for call in calls if call.get("same") is True),
            "changed": sum(1 for call in calls if call.get("same") is False),
            "skipped": sum(1 for call in calls if call.get("skipped")),
        },
    }


def _compare_runs(domain: str, run: str, compare: str, before: list[dict],
                  after: list[dict]) -> dict:
    calls = []
    for index, left in enumerate(before):
        right = after[index] if index < len(after) else None
        tool = str(left.get("tool") or "")
        if right is None:
            calls.append({
                "tool": tool, "same": False, "changed_fields": ["$missing"],
                "skipped": True, "reason": "对比记录缺少这一条调用",
            })
            continue
        if str(right.get("tool") or "") != tool:
            calls.append({
                "tool": tool, "same": False, "changed_fields": ["tool"],
                "before": tool, "after": right.get("tool"),
            })
            continue
        calls.append(_call_entry(tool, left, right, shape_only=False))
    for right in after[len(before):]:
        calls.append({
            "tool": str(right.get("tool") or ""), "same": False,
            "changed_fields": ["$extra"], "skipped": True,
            "reason": "对比记录多出这一条调用",
        })
    failed = any(call.get("same") is False for call in calls)
    return {
        "ok": not failed,
        "mode": "compare",
        "domain": domain,
        "run_id": run,
        "compare_run_id": compare,
        "note": "对比两份留痕记录：只列变化字段，不重跑当前代码。",
        "calls": calls,
        "summary": {
            "calls": len(calls),
            "same": sum(1 for call in calls if call.get("same") is True),
            "changed": sum(1 for call in calls if call.get("same") is False),
            "skipped": sum(1 for call in calls if call.get("skipped")),
        },
    }
