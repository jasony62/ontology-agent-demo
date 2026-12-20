"""建域项目管理 MCP 工具（#682 / #702 / #703 / #704）。

工具面共 12 个，挂 `/mcp/project`（stdio 单通道时并入本体 server）：

    - 项目协作四工具（#682）：`domain_project_context` /
      `domain_project_artifact_submit` / `domain_project_validate` /
      `domain_project_status`；
    - 只读七工具（#703）：`domain_project_materials` /
      `domain_project_material_read` / `domain_project_validation` /
      `domain_project_reviews` / `domain_project_timeline` /
      `domain_project_releases` / `domain_project_team`；
    - 开发契约一工具（#704）：`domain_authoring_contract`（合并
      `/api/authoring/contract`、`templates`、`compat` 三读面）。

全部按项目级 AGENT_TOKEN 绑定 project_id（authoring 只校验 token 有效性）；
不提供 domain_install / domain_delete；不能跨项目，也不接受 ADMIN_TOKEN 代执行。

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

from domain_center import authoring, auth, store
from domain_center import materials as project_materials
from domain_center import team as team_mod
from domain_center.materials import MaterialError

_ABS_PATH = re.compile(r"(?:/(?:Users|private|tmp|var|home|etc|opt)[^\s\"'，。；）)]*)")
_DROP_KEYS = {"backup_path", "storage_path", "package_path", "source_path", "onto_path"}


def _resolve_token(token: str | None) -> auth.Principal:
    raw = str(token or "").strip()
    if not raw:
        raw = (os.environ.get("ONTOLOGY_AGENT_TOKEN") or os.environ.get("AGENT_TOKEN") or "").strip()
    if not raw:
        raise ValueError("缺少 AGENT_TOKEN：请在调用时传入 token 或设置 ONTOLOGY_AGENT_TOKEN")
    return auth.validate_agent_token(raw)


def _bound_principal(token: str | None) -> auth.Principal:
    principal = _resolve_token(token)
    if not principal.project_id:
        raise ValueError("AGENT_TOKEN 未绑定 project_id")
    return principal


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


def _error_payload(exc: Exception) -> dict:
    return _sanitize({
        "ok": False,
        "error": {"code": getattr(exc, "code", "ERROR"), "message": str(exc)},
    })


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
    principal = _bound_principal(token)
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
    principal = _bound_principal(token)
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
    principal = _bound_principal(token)
    result = store.validate_artifact(principal.project_id, artifact_seq=artifact_seq, actor=principal.actor)
    return _sanitize({"ok": True, **result, "validation": result})


def domain_project_status(token: str | None = None) -> dict:
    """查看绑定项目当前阶段、产物、校验报告、审核与 release。"""
    principal = _bound_principal(token)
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


# ---------------------------------------------------------------- 只读七工具（#703）

def domain_project_materials(token: str | None = None) -> dict:
    """列出绑定项目的资料快照（对应 GET /materials）。"""
    principal = _bound_principal(token)
    directory, _ = store._load_project(principal.project_id)
    data = project_materials.list_project_materials(directory)
    return _sanitize({"ok": True, **data, "project_id": principal.project_id})


def domain_project_material_read(
    material_id: str, format: str = "", token: str | None = None,
) -> dict:
    """读取绑定项目资料正文（对应 GET /materials/{id}/content；空 / md / raw）。"""
    principal = _bound_principal(token)
    directory, _ = store._load_project(principal.project_id)
    result = project_materials.read_project_material(directory, material_id, format=format)
    return _sanitize({
        "ok": True,
        **result,
        "project_id": principal.project_id,
        "material_id": material_id,
    })


def domain_project_validation(artifact_seq: int | None = None, token: str | None = None) -> dict:
    """读取绑定项目当前 / 指定 artifact_seq 的校验报告（对应 GET /validation）。"""
    principal = _bound_principal(token)
    directory, project = store._load_project(principal.project_id)
    seq = artifact_seq or project.get("current_artifact_seq")
    return _sanitize({
        "ok": True,
        "validation": store._read_validation(directory, seq),
    })


def domain_project_reviews(token: str | None = None) -> dict:
    """读取绑定项目的人工审核意见（对应 GET /reviews）。"""
    principal = _bound_principal(token)
    detail = store.get_project(principal.project_id)
    return _sanitize({"ok": True, "reviews": detail.get("reviews") or []})


def domain_project_timeline(token: str | None = None) -> dict:
    """读取绑定项目的完整时间线（对应 GET /timeline；不受 context 前 20 条限制）。"""
    principal = _bound_principal(token)
    directory, _ = store._load_project(principal.project_id)
    return _sanitize({"ok": True, "timeline": store._read_timeline(directory)})


def domain_project_releases(token: str | None = None) -> dict:
    """读取绑定项目的 release 列表与内容身份（对应 GET /releases）。"""
    principal = _bound_principal(token)
    return _sanitize({"ok": True, "releases": store.list_releases(principal.project_id)})


def domain_project_team(token: str | None = None) -> dict:
    """读取绑定项目团队视图（对应 GET /team；AGENT 只读口径）。"""
    principal = _bound_principal(token)
    directory, project = store._load_project(principal.project_id)
    data = team_mod.team_view(
        directory, project, actor=principal.actor, can_manage=principal.role == "admin",
    )
    return _sanitize({"ok": True, **data})


# ---------------------------------------------------------------- Authoring 契约（#704）

def domain_authoring_contract(token: str | None = None) -> dict:
    """合并返回 authoring 契约 / 最小模板 / 兼容矩阵（对应三 REST 读面）。"""
    _resolve_token(token)
    return _sanitize({
        "ok": True,
        "contract": authoring.CONTRACT,
        "templates": authoring.templates_payload(),
        "compat": authoring.COMPAT,
    })


_EXCEPTIONS = (ValueError, auth.AuthError, store.StoreError, MaterialError)


def register_tools(server) -> None:
    """注册 12 工具（只按 AGENT_TOKEN 绑定项目；不注册 install / delete）。"""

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
        except _EXCEPTIONS as exc:
            return _error_payload(exc)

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
        except _EXCEPTIONS as exc:
            return _error_payload(exc)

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
        except _EXCEPTIONS as exc:
            return _error_payload(exc)

    @server.tool(
        name="domain_project_status",
        description="查看绑定项目当前阶段、产物、校验、审核、release 与最近时间线；只读。",
    )
    def status_tool(token: str = "") -> dict:
        try:
            return domain_project_status(token=token or None)
        except _EXCEPTIONS as exc:
            return _error_payload(exc)

    @server.tool(
        name="domain_project_materials",
        description="列出绑定项目的资料快照清单（含 material_id / 指纹 / 来源）；只读，需要 AGENT_TOKEN。",
    )
    def materials_tool(token: str = "") -> dict:
        try:
            return domain_project_materials(token=token or None)
        except _EXCEPTIONS as exc:
            return _error_payload(exc)

    @server.tool(
        name="domain_project_material_read",
        description=(
            "读取绑定项目某份资料的正文（参数 material_id 来自 domain_project_materials；"
            "format 留空或 md 取转换产物，raw 取原始件）；只读，需要 AGENT_TOKEN。"
        ),
    )
    def material_read_tool(material_id: str, format: str = "", token: str = "") -> dict:
        try:
            return domain_project_material_read(
                material_id=material_id, format=format, token=token or None,
            )
        except _EXCEPTIONS as exc:
            return _error_payload(exc)

    @server.tool(
        name="domain_project_validation",
        description=(
            "读取绑定项目当前（或指定 artifact_seq）的契约校验报告，不重新触发校验；只读，"
            "需要 AGENT_TOKEN。要触发校验请用 domain_project_validate。"
        ),
    )
    def validation_tool(artifact_seq: int | None = None, token: str = "") -> dict:
        try:
            return domain_project_validation(artifact_seq=artifact_seq, token=token or None)
        except _EXCEPTIONS as exc:
            return _error_payload(exc)

    @server.tool(
        name="domain_project_reviews",
        description="读取绑定项目的人工审核意见（approve / return / reject 与评语）；只读，需要 AGENT_TOKEN。",
    )
    def reviews_tool(token: str = "") -> dict:
        try:
            return domain_project_reviews(token=token or None)
        except _EXCEPTIONS as exc:
            return _error_payload(exc)

    @server.tool(
        name="domain_project_timeline",
        description="读取绑定项目的完整时间线（不受 context 前 20 条限制）；只读，需要 AGENT_TOKEN。",
    )
    def timeline_tool(token: str = "") -> dict:
        try:
            return domain_project_timeline(token=token or None)
        except _EXCEPTIONS as exc:
            return _error_payload(exc)

    @server.tool(
        name="domain_project_releases",
        description="读取绑定项目的 release 列表与内容身份；只读，需要 AGENT_TOKEN。",
    )
    def releases_tool(token: str = "") -> dict:
        try:
            return domain_project_releases(token=token or None)
        except _EXCEPTIONS as exc:
            return _error_payload(exc)

    @server.tool(
        name="domain_project_team",
        description="读取绑定项目的团队视图与角色绑定（AGENT 只读口径）；只读，需要 AGENT_TOKEN。",
    )
    def team_tool(token: str = "") -> dict:
        try:
            return domain_project_team(token=token or None)
        except _EXCEPTIONS as exc:
            return _error_payload(exc)

    @server.tool(
        name="domain_authoring_contract",
        description=(
            "读取领域包开发契约、最小模板与兼容矩阵的合并视图（不绑定具体项目）；"
            "只读，需要有效 AGENT_TOKEN；不提供任何 authoring 写操作。"
        ),
    )
    def authoring_contract_tool(token: str = "") -> dict:
        try:
            return domain_authoring_contract(token=token or None)
        except _EXCEPTIONS as exc:
            return _error_payload(exc)


__all__ = [
    "domain_authoring_contract",
    "domain_project_artifact_submit",
    "domain_project_context",
    "domain_project_material_read",
    "domain_project_materials",
    "domain_project_releases",
    "domain_project_reviews",
    "domain_project_status",
    "domain_project_team",
    "domain_project_timeline",
    "domain_project_validate",
    "domain_project_validation",
    "register_tools",
]
