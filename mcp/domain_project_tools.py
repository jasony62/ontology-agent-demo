"""建域项目协作 MCP 四工具（#682）。

工具面固定四个：`domain_project_context` / `domain_project_artifact_submit` /
`domain_project_validate` / `domain_project_status`，全部按项目级 AGENT_TOKEN
绑定 project_id；不提供 domain_install / domain_delete；不能跨项目。

token 来源：显式 `token` 参数（MCP 调用方逐次传入）或环境变量
`ONTOLOGY_AGENT_TOKEN` / `AGENT_TOKEN`；明文只用于校验，不写入返回值。
返回值对宿主绝对路径做脱敏（只给相对引用）。
"""

from __future__ import annotations

import base64
import binascii
import os
import re
from typing import Any

from domain_center import auth, store

_ABS_PATH = re.compile(r"(?:/(?:Users|private|tmp|var|home|etc|opt)[^\s\"'，。；）)]*)")
_DROP_KEYS = {"backup_path", "storage_path", "package_path", "source_path", "onto_path"}


def _resolve_token(token: str | None) -> auth.Principal:
    raw = str(token or "").strip()
    if not raw:
        raw = (os.environ.get("ONTOLOGY_AGENT_TOKEN") or os.environ.get("AGENT_TOKEN") or "").strip()
    if not raw:
        raise ValueError("缺少 AGENT_TOKEN：请在调用时传入 token 或设置 ONTOLOGY_AGENT_TOKEN")
    return auth.validate_agent_token(raw)


def _sanitize(value: Any) -> Any:
    if isinstance(value, str):
        return _ABS_PATH.sub("<redacted-path>", value)
    if isinstance(value, list):
        return [_sanitize(item) for item in value]
    if isinstance(value, dict):
        return {
            key: _sanitize(item)
            for key, item in value.items()
            if key not in _DROP_KEYS
        }
    return value


def _project_view(project_id: str, principal: auth.Principal) -> dict:
    auth.require_project_scope(principal, project_id)
    detail = store.get_project(project_id)
    source = detail.get("source") or {}
    safe_source = {
        key: source.get(key)
        for key in (
            "kind", "commit", "checksum", "last_sync_at", "has_snapshot",
            "uses_snapshot_for_install", "has_unsynced_changes", "last_error",
        )
    }
    return {
        "id": detail.get("id"),
        "name": detail.get("name"),
        "status": detail.get("status"),
        "archived": detail.get("archived"),
        "dev_agent": detail.get("dev_agent"),
        "package_name": detail.get("package_name"),
        "brief": detail.get("brief"),
        "task_packet": detail.get("task_packet"),
        "source": safe_source,
        "artifact_seq": detail.get("artifact_seq"),
        "current_artifact_seq": detail.get("current_artifact_seq"),
        "approved_artifact_seq": detail.get("approved_artifact_seq"),
        "installed_version": detail.get("installed_version"),
        "materials": (detail.get("materials") or {}).get("materials") or [],
        "materials_id": (detail.get("materials") or {}).get("materials_id"),
        "timeline": (detail.get("timeline") or [])[:20],
    }


def domain_project_context(token: str | None = None) -> dict:
    """取绑定项目的 brief / 任务包 / 契约摘要；只读。"""
    principal = _resolve_token(token)
    if not principal.project_id:
        raise ValueError("AGENT_TOKEN 未绑定 project_id")
    detail = _project_view(principal.project_id, principal)
    return _sanitize({
        "ok": True,
        "project": {
            "id": detail["id"],
            "name": detail["name"],
            "status": detail["status"],
            "package_name": detail["package_name"],
            "dev_agent": detail["dev_agent"],
        },
        "brief": detail["brief"],
        "task_packet": detail["task_packet"],
        "materials": detail["materials"],
        "materials_id": detail["materials_id"],
        "evidence_schema": {
            "kind": "material",
            "material_id": "mat_0001",
            "sha256": "<hex>",
            "locator": "第 3 节 / 表 2 / 第 12 段",
            "quote": "原文摘录",
        },
        "contract": {
            "plugin_api": "2",
            "validation_scope": "P0 只做契约校验；T1–T6 gate 是 P1",
            "required_exports": [
                "NAME", "DESCRIPTION", "create_adapter_ctx", "ONTO_FILE", "GUIDE_FILE",
            ],
            "template": "_minimal",
        },
    })


def domain_project_artifact_submit(
    package_base64: str,
    idempotency_key: str,
    filename: str = "package.zip",
    token: str | None = None,
    evidence: list | None = None,
) -> dict:
    """提交领域包 zip 产物（必须带 idempotency_key；重复键返回同一 artifact）。"""
    principal = _resolve_token(token)
    if not principal.project_id:
        raise ValueError("AGENT_TOKEN 未绑定 project_id")
    key = str(idempotency_key or "").strip()
    if not key:
        raise ValueError("idempotency_key 必填：相同键重复提交会返回同一 artifact")
    raw = str(package_base64 or "").strip()
    if raw.startswith("data:") and "," in raw:
        raw = raw.split(",", 1)[1]
    try:
        data = base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError(f"package_base64 不是合法 base64：{exc}") from exc
    artifact = store.submit_artifact(
        principal.project_id,
        filename=filename or "package.zip",
        data=data,
        idempotency_key=key,
        actor=principal.actor,
        source="mcp",
        evidence=evidence,
    )
    return _sanitize({
        "ok": True,
        **artifact,
        "artifact": artifact,
        "next": "调用 domain_project_validate 查看契约校验结果（P0 只做契约校验）",
    })


def domain_project_validate(artifact_seq: int | None = None, token: str | None = None) -> dict:
    """只跑契约校验；失败返回可操作 fixes，不提供 install。"""
    principal = _resolve_token(token)
    if not principal.project_id:
        raise ValueError("AGENT_TOKEN 未绑定 project_id")
    result = store.validate_artifact(principal.project_id, artifact_seq=artifact_seq, actor=principal.actor)
    return _sanitize({"ok": True, **result, "validation": result})


def domain_project_status(token: str | None = None) -> dict:
    """查看绑定项目当前阶段、产物、校验报告、审核与 release。"""
    principal = _resolve_token(token)
    if not principal.project_id:
        raise ValueError("AGENT_TOKEN 未绑定 project_id")
    detail = store.get_project(principal.project_id)
    project = _project_view(principal.project_id, principal)
    return _sanitize({
        "ok": True,
        "project": {
            "id": project["id"],
            "name": project["name"],
            "status": project["status"],
            "artifact_seq": project["artifact_seq"],
            "current_artifact_seq": project["current_artifact_seq"],
            "approved_artifact_seq": project["approved_artifact_seq"],
            "installed_version": project["installed_version"],
        },
        "artifacts": detail.get("artifacts") or [],
        "validation": detail.get("validation"),
        "reviews": detail.get("reviews") or [],
        "releases": detail.get("releases") or [],
        "materials": (detail.get("materials") or {}).get("materials") or [],
        "materials_id": (detail.get("materials") or {}).get("materials_id"),
        "timeline": (detail.get("timeline") or [])[:20],
    })


def register_tools(server) -> None:
    """注册四工具（只按 AGENT_TOKEN 绑定项目；不注册 install / delete）。"""

    @server.tool(
        name="domain_project_context",
        description=(
            "取建域项目上下文（brief / 任务包 / 契约摘要）。需要项目级 AGENT_TOKEN"
            "（参数 token 或环境变量 ONTOLOGY_AGENT_TOKEN）；只能读取 token 绑定的项目。"
            "P0 只做契约校验，不提供 T1–T6 gate。"
        ),
    )
    def context_tool(token: str = "") -> dict:
        try:
            return domain_project_context(token=token or None)
        except (ValueError, auth.AuthError, store.StoreError) as exc:
            return {"ok": False, "error": {"code": getattr(exc, "code", "ERROR"), "message": str(exc)}}

    @server.tool(
        name="domain_project_artifact_submit",
        description=(
            "提交领域包产物 zip（base64；必须带 idempotency_key，重复键返回同一 artifact）。"
            "只允许 token 绑定的项目；提交后请调用 domain_project_validate。"
            "不能安装 / 发布——这些由人在系统内批准。"
        ),
    )
    def artifact_submit_tool(
        package_base64: str,
        idempotency_key: str,
        filename: str = "package.zip",
        token: str = "",
        evidence_json: str = "",
    ) -> dict:
        try:
            import json as _json

            evidence = _json.loads(evidence_json) if evidence_json.strip() else None
            return domain_project_artifact_submit(
                package_base64=package_base64,
                idempotency_key=idempotency_key,
                filename=filename,
                token=token or None,
                evidence=evidence,
            )
        except (ValueError, auth.AuthError, store.StoreError) as exc:
            return {"ok": False, "error": {"code": getattr(exc, "code", "ERROR"), "message": str(exc)}}

    @server.tool(
        name="domain_project_validate",
        description=(
            "对绑定项目当前（或指定 artifact_seq）产物跑契约校验，返回 installable / fix "
            "与可操作 fixes；P0 只做契约校验，不提供 install / delete。"
        ),
    )
    def validate_tool(artifact_seq: int | None = None, token: str = "") -> dict:
        try:
            return domain_project_validate(artifact_seq=artifact_seq, token=token or None)
        except (ValueError, auth.AuthError, store.StoreError) as exc:
            return {"ok": False, "error": {"code": getattr(exc, "code", "ERROR"), "message": str(exc)}}

    @server.tool(
        name="domain_project_status",
        description="查看绑定项目当前阶段、产物、校验、审核、release 与最近时间线；只读。",
    )
    def status_tool(token: str = "") -> dict:
        try:
            return domain_project_status(token=token or None)
        except (ValueError, auth.AuthError, store.StoreError) as exc:
            return {"ok": False, "error": {"code": getattr(exc, "code", "ERROR"), "message": str(exc)}}


__all__ = [
    "domain_project_artifact_submit",
    "domain_project_context",
    "domain_project_status",
    "domain_project_validate",
    "register_tools",
]
