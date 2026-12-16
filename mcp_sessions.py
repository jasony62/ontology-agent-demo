"""MCP 会话登记（#632）：initialize 登记、工具调用更新，只读投影给名册。

存在 = 连接 + 留痕。这里只登记连接事实（clientInfo / 端点 / 领域 / 时间 /
工具调用计数），不做鉴权、不做配额、不托管智能体进程。

落点：`api.workspaces.root() / "_mcp_sessions.json"`，与工作区同根，
可用 `ONTOLOGY_WORKSPACES_ROOT` 隔离测试；原子写（临时文件 + os.replace），
写失败不影响 MCP 协议本身。
"""

from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from api import workspaces

FILE_NAME = "_mcp_sessions.json"
VERSION = 1
MAX_SESSIONS = 200
_LOCK = threading.RLock()

# 写侧工具名（用于「未投产 = 零写动作」判定）；读侧工具与能力卡不在其中。
WRITE_TOOLS = frozenset({
    "ontology_advice_submit",
    "advice_round_open",
    "advice_round_close",
    "extraction_save",
    "cq_set_write",
    "cq_case_upsert",
    "cq_case_remove",
    "cq_decision",
    "cq_action_complete",
    "cq_training_write",
    "cq_iteration_write",
    "cq_regression",
    "material_adopted",  # 兼容占位（现无同名工具）
    "classify",
    "create",
    "assign",
    "add_fact",
    "add_individual",
    "delete_fact",
    "edit_ontology",
})

# 明确不登记到会话调用计数里的工具：拉能力卡必须无副作用（不留痕）。
NO_TRACE_TOOLS = frozenset({"capability_cards"})


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def path() -> Path:
    return workspaces.root() / FILE_NAME


def _empty() -> dict:
    return {"version": VERSION, "updated_at": None, "sessions": []}


def read() -> dict:
    """纯读会话登记；坏文件 / 缺失时返回空骨架，不写盘。"""
    target = path()
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return _empty()
    if not isinstance(data, dict):
        return _empty()
    items = data.get("sessions")
    sessions = [item for item in items if isinstance(item, dict)] if isinstance(items, list) else []
    return {
        "version": int(data.get("version") or VERSION),
        "updated_at": data.get("updated_at"),
        "sessions": sessions,
    }


def _write(data: dict) -> dict:
    target = path()
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "version": VERSION,
        "updated_at": _now(),
        "sessions": list(data.get("sessions") or [])[:MAX_SESSIONS],
    }
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    tmp = target.with_name(f".{target.name}.{os.getpid()}.tmp")
    try:
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, target)
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
    return payload


def list_sessions() -> list[dict]:
    """对外投影：纯读会话登记列表（可重算，按 initialized_at 倒序）。"""
    sessions = [
        dict(item) for item in read().get("sessions") or []
    ]
    sessions.sort(key=lambda item: str(item.get("initialized_at") or ""), reverse=True)
    return sessions


def _clean_session_id(value: str | None) -> str:
    raw = str(value or "").strip()
    return raw[:128]


def record_session(
    *,
    session_id: str = "",
    client_name: str = "",
    client_version: str = "",
    protocol_version: str = "",
    endpoint: str = "",
    transport: str = "",
    domain: str = "",
) -> dict | None:
    """initialize 登记（同 session_id 幂等更新，不重复建卡）。写失败返回 None。"""
    sid = _clean_session_id(session_id)
    if not sid:
        return None
    try:
        with _LOCK:
            data = read()
            sessions = data["sessions"]
            now = _now()
            existing = next(
                (item for item in sessions if str(item.get("session_id")) == sid),
                None,
            )
            if existing is None:
                existing = {
                    "session_id": sid,
                    "client_name": "",
                    "client_version": "",
                    "protocol_version": "",
                    "endpoint": "",
                    "transport": "",
                    "domain": "",
                    "initialized_at": now,
                    "last_seen_at": now,
                    "tool_calls": 0,
                    "write_actions": 0,
                    "last_tool": "",
                }
                sessions.insert(0, existing)
            if client_name:
                existing["client_name"] = str(client_name)[:120]
            if client_version:
                existing["client_version"] = str(client_version)[:64]
            if protocol_version:
                existing["protocol_version"] = str(protocol_version)[:64]
            if endpoint:
                existing["endpoint"] = str(endpoint)[:200]
            if transport:
                existing["transport"] = str(transport)[:32]
            if domain:
                existing["domain"] = str(domain)[:120]
            existing["last_seen_at"] = now
            existing.setdefault("initialized_at", now)
            data["sessions"] = sessions[:MAX_SESSIONS]
            _write(data)
            return dict(existing)
    except Exception:  # noqa: BLE001 —— 会话登记是旁路，不能影响 MCP 协议
        return None


def record_tool_call(tool_name: str, *, session_id: str = "") -> dict | None:
    """工具调用更新计数；写工具累加 write_actions。`NO_TRACE_TOOLS` 直接跳过。"""
    name = str(tool_name or "").strip()
    if not name or name in NO_TRACE_TOOLS:
        return None
    sid = _clean_session_id(session_id)
    if not sid:
        return None
    try:
        with _LOCK:
            data = read()
            sessions = data["sessions"]
            item = next(
                (entry for entry in sessions if str(entry.get("session_id")) == sid),
                None,
            )
            if item is None:
                # 无 initialize 记录的调用（例如旧客户端）也登记一条，保证不丢。
                item = {
                    "session_id": sid,
                    "client_name": "",
                    "client_version": "",
                    "protocol_version": "",
                    "endpoint": "",
                    "transport": "",
                    "domain": "",
                    "initialized_at": _now(),
                    "last_seen_at": _now(),
                    "tool_calls": 0,
                    "write_actions": 0,
                    "last_tool": "",
                }
                sessions.insert(0, item)
            item["tool_calls"] = int(item.get("tool_calls") or 0) + 1
            if name in WRITE_TOOLS or name.endswith(("_write", "_submit", "_save", "_upsert", "_remove")):
                item["write_actions"] = int(item.get("write_actions") or 0) + 1
            item["last_tool"] = name
            item["last_seen_at"] = _now()
            data["sessions"] = sessions[:MAX_SESSIONS]
            _write(data)
            return dict(item)
    except Exception:  # noqa: BLE001
        return None


def client_info_text(params: Any) -> tuple[str, str]:
    """从 initialize 请求参数里稳当读 clientInfo（兼容 camelCase / 对象 / dict）。"""
    if not isinstance(params, dict):
        return "", ""
    info = params.get("clientInfo") or params.get("client_info") or {}
    if isinstance(info, dict):
        return str(info.get("name") or ""), str(info.get("version") or "")
    name = getattr(info, "name", "")
    version = getattr(info, "version", "")
    return str(name or ""), str(version or "")


__all__ = [
    "FILE_NAME",
    "MAX_SESSIONS",
    "NO_TRACE_TOOLS",
    "VERSION",
    "WRITE_TOOLS",
    "client_info_text",
    "list_sessions",
    "path",
    "read",
    "record_session",
    "record_tool_call",
]
