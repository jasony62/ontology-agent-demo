"""领域包中心 FastAPI 路由（薄封装，不复制安装逻辑）。"""

from __future__ import annotations

import io
import json
import tempfile
import zipfile
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Body, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response

from domain_center import authoring, auth, store
from domain_center.auth import AuthError, Principal, require_admin, require_principal, require_project_scope

router = APIRouter()


def _main():
    import importlib

    return importlib.import_module("api.main")


def _actor(request: Request) -> str:
    principal = require_principal(request)
    request.state.principal = principal
    return principal.actor


def _ok_audit(request: Request, action: str, **fields: Any) -> None:
    principal = require_principal(request)
    try:
        store.record_audit({
            "action": action,
            "actor": principal.actor,
            "role": principal.role,
            "project_id": principal.project_id,
            "result": "ok",
            **fields,
        })
    except Exception:  # noqa: BLE001
        pass


# ---------------------------------------------------------------- 鉴权状态 / token 管理

@router.get("/api/auth/status", tags=["领域包中心"], summary="鉴权模式状态")
def auth_status():
    return auth.auth_status()


@router.get("/api/admin/agent-tokens", tags=["领域包中心"], summary="项目级 AGENT_TOKEN 列表（不含明文）")
def list_tokens(request: Request, project_id: str = Query("")):
    require_admin(request)
    return {"tokens": auth.list_agent_tokens(project_id=project_id or None)}


@router.post("/api/admin/agent-tokens", tags=["领域包中心"], summary="签发项目级 AGENT_TOKEN（明文只返回一次）")
def issue_token(request: Request, payload: dict = Body(...)):
    principal = require_admin(request)
    project_id = str(payload.get("project_id") or "").strip()
    if not project_id:
        raise HTTPException(status_code=400, detail="project_id 必填")
    # 校验项目存在；跨项目 token 不应签发给不存在项目。
    store.get_project(project_id)
    ttl = payload.get("expires_in_seconds", payload.get("ttl_seconds"))
    if ttl is not None:
        try:
            ttl = int(ttl)
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail="expires_in_seconds 必须是整数")
    try:
        issued = auth.issue_agent_token(
            project_id,
            actor=str(payload.get("actor") or "").strip() or None,
            ttl_seconds=ttl,
            expires_at=str(payload.get("expires_at") or "").strip() or None,
            agent_id=str(payload.get("agent_id") or "").strip() or None,
            role_group=str(payload.get("role_group") or "").strip() or None,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    _ok_audit(request, "token.issued", project_id=project_id, token_id=issued.get("token_id"),
              expires_at=issued.get("expires_at"), actor=principal.actor,
              agent_id=issued.get("agent_id"), role_group=issued.get("role_group"))
    return {**issued, "warning": "明文只显示一次，请妥善保存；服务端只存哈希"}


@router.delete("/api/admin/agent-tokens/{token_id}", tags=["领域包中心"], summary="吊销 AGENT_TOKEN")
def revoke_token(token_id: str, request: Request):
    require_admin(request)
    try:
        record = auth.revoke_agent_token(token_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc.args[0] if exc.args else exc))
    _ok_audit(request, "token.revoked", project_id=record.get("project_id"), token_id=token_id)
    return {"ok": True, "token": record}


# ---------------------------------------------------------------- Authoring 读面

@router.get("/api/authoring/contract", tags=["领域包中心"], summary="领域包开发契约")
def authoring_contract():
    return authoring.CONTRACT


@router.get("/api/authoring/templates", tags=["领域包中心"], summary="领域包模板（含 _minimal）")
def authoring_templates():
    return authoring.templates_payload()


@router.get("/api/authoring/templates/{template_name}", tags=["领域包中心"], summary="下载领域包模板 zip")
def authoring_template_download(template_name: str):
    try:
        data = authoring.template_zip(template_name)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"模板不存在：{template_name}")
    return Response(
        content=data,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{template_name}.zip"'},
    )


@router.get("/api/authoring/compat", tags=["领域包中心"], summary="最小兼容矩阵")
def authoring_compat():
    return authoring.COMPAT


# ---------------------------------------------------------------- 全局注册表与全局审计

def _enrich_package(entry: dict) -> dict:
    main_mod = _main()
    try:
        installed_list = main_mod.DOMAINS.installed()
        details = {item["name"]: item for item in main_mod.DOMAINS.installed_details()}
    except Exception:  # noqa: BLE001
        installed_list, details = [], {}
    name = entry.get("name")
    detail = details.get(name) or {}
    return {
        **entry,
        **store.legacy_claim_state(name),
        "installed": name in installed_list,
        "installed_version": detail.get("version"),
        "health": detail.get("health"),
        "source": detail.get("source"),
    }


@router.get("/api/packages", tags=["领域包中心"], summary="全局包注册表")
def list_packages(request: Request):
    require_admin(request)
    entries = [_enrich_package(item) for item in store.registry_entries()]
    return {"packages": entries, "count": len(entries)}


@router.get("/api/packages/{name}", tags=["领域包中心"], summary="全局包详情")
def package_detail(name: str, request: Request):
    require_admin(request)
    entry = store.registry_entry(name)
    if entry is None:
        raise HTTPException(status_code=404, detail=f"包不存在：{name}")
    enriched = _enrich_package(entry)
    project = None
    owner_id = entry.get("owner_project_id")
    if owner_id:
        try:
            project = store.get_project(str(owner_id))
        except store.StoreError:
            project = None
    return {
        "package": enriched,
        "project": project,
        "legacyClaim": enriched.get("legacyClaim", False),
        "legacy_claim": enriched.get("legacy_claim", False),
        "legacy_project_id": enriched.get("legacy_project_id"),
        "claimable_projects": enriched.get("claimable_projects", []),
    }


@router.post("/api/packages/{name}/claim", tags=["领域包中心"], summary="ADMIN 一次性认领 legacy 包名")
def claim_legacy_package(name: str, request: Request, payload: dict = Body(...)):
    principal = require_admin(request)
    target = str((payload or {}).get("target_project_id") or "").strip()
    result = store.claim_package(name, target_project_id=target, actor=principal.actor)
    return result


# ---------------------------------------------------------------- DomainProject

def _normalize_record_audit(record: dict) -> dict:
    """安装 / 激活记录转成审计条目形状（与前端原有聚合口径一致）。"""
    return {
        "id": record.get("record_id"),
        "timestamp": record.get("activated_at") or record.get("installed_at"),
        "action": f"{record.get('action') or 'install'}.{record.get('result') or 'unknown'}",
        "package": record.get("name") or record.get("package"),
        "version": record.get("version"),
        "actor": record.get("installed_by") or record.get("actor"),
        "role": "admin",
        "project_id": record.get("project_id"),
        "checksum": record.get("checksum"),
        "backup_id": record.get("backup_id"),
        "result": record.get("result"),
        "error": record.get("error"),
        "submitted_by": record.get("submitted_by"),
        "validated_by": record.get("validated_by"),
        "approved_by": record.get("approved_by"),
        "installed_by": record.get("installed_by"),
        "from_version": record.get("from_version"),
    }


def _audit_dedupe_key(item: dict) -> str:
    return str(
        item.get("id")
        or f"{item.get('timestamp')}|{item.get('action')}|{item.get('package')}|{item.get('version')}"
    )


def _merge_audit_entries(entries: list[dict], records: list[dict], *, package: str = "") -> list[dict]:
    """合并审计与安装 / 激活记录：按 id 规则去重，按时间倒序。"""
    normalized = list(entries)
    for record in records:
        item = _normalize_record_audit(record)
        if package and item.get("package") != package:
            continue
        normalized.append(item)
    normalized.sort(key=lambda item: str(item.get("timestamp") or ""), reverse=True)
    seen: set[str] = set()
    out: list[dict] = []
    for item in normalized:
        key = _audit_dedupe_key(item)
        if key in seen:
            continue
        seen.add(key)
        out.append(item)
    return out


def global_audit_entries(*, package: str = "") -> list[dict]:
    """#756：全局审计 + 安装 / 激活记录在服务端合并去重并倒序。"""
    records = [*store.list_install_records(), *store.list_activate_records()]
    return _merge_audit_entries(
        store.read_audit(package=package), records, package=package,
    )


@router.get("/api/domain-projects/audit", tags=["领域包中心"], summary="全局审计与安装记录（服务端分页）")
def global_audit(
    request: Request,
    limit: int = Query(20, ge=1, le=200),
    offset: int = Query(0, ge=0),
    package: str = Query("", description="按包名过滤（可选）"),
):
    require_admin(request)
    merged = global_audit_entries(package=package.strip())
    total = len(merged)
    return {
        "entries": merged[offset:offset + limit],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@router.get("/api/domain-projects", tags=["领域包中心"], summary="领域包项目清单")
def list_domain_projects(request: Request, include_archived: bool = Query(True)):
    require_admin(request)
    projects = store.list_projects(include_archived=include_archived)
    return {"projects": projects, "count": len(projects)}


@router.post("/api/domain-projects", tags=["领域包中心"], summary="创建领域包项目")
def create_domain_project(request: Request, payload: dict = Body(...)):
    principal = require_admin(request)
    project = store.create_project(payload, actor=principal.actor)
    return project


@router.post("/api/domain-projects/from-imported/{workspace_id}", tags=["领域包中心"], summary="从导入本体创建领域包项目")
def create_project_from_imported(workspace_id: str, request: Request):
    principal = require_admin(request)
    return store.from_imported(workspace_id, actor=principal.actor)


def _project_mcp_endpoint() -> str:
    """#712：项目详情里的 MCP 端点，端口取运行态配置（与 _cowork_mcp_config 同源）。"""
    port = 9000
    try:
        port = int(_main().DOMAINS.settings.server_port("mcp_port", 9000))
    except Exception:  # noqa: BLE001 —— 装配异常不阻断项目详情
        port = 9000
    return f"http://127.0.0.1:{port}/mcp/project"


@router.get("/api/domain-projects/{project_id}", tags=["领域包中心"], summary="项目详情")
def domain_project_detail(project_id: str, request: Request):
    principal = require_principal(request)
    require_project_scope(principal, project_id)
    return {**store.get_project(project_id), "mcp_endpoint": _project_mcp_endpoint()}


@router.patch("/api/domain-projects/{project_id}", tags=["领域包中心"], summary="更新项目 brief / 名称")
def patch_domain_project(project_id: str, request: Request, payload: dict = Body(...)):
    principal = require_principal(request)
    require_project_scope(principal, project_id)
    if principal.role == "agent":
        # #708：goal 必须由人填写；agent 只能更新 7 项可回填字段（及 brief / dev_agent）。
        allowed = {"brief", *store.BACKFILL_BRIEF_KEYS, "dev_agent"}
        forbidden = sorted(key for key in payload if key not in allowed)
        if forbidden:
            raise AuthError(403, f"AGENT_TOKEN 只能更新项目目标的补全项，不能修改：{', '.join(forbidden)}", code="FORBIDDEN")
        brief_payload = payload.get("brief")
        if isinstance(brief_payload, dict) and "goal" in brief_payload:
            raise AuthError(403, "AGENT_TOKEN 不能修改 goal", code="FORBIDDEN")
        payload = {key: value for key, value in payload.items() if key in allowed}
        # #708 双层过滤（服务端写路径）：两条写入路径都按 brief_locks 剔除锁定键。
        payload, _skipped = store.filter_locked_brief_patch(payload, store.brief_locks(project_id))
    return store.update_project(project_id, payload, actor=principal.actor, actor_role=principal.role)


@router.post("/api/domain-projects/{project_id}/plan", tags=["领域包中心"], summary="人工/管理员填写 plan 并生成任务包")
def plan_domain_project(project_id: str, request: Request, payload: dict | None = Body(None)):
    principal = require_admin(request)
    return store.plan_project(project_id, payload or {}, actor=principal.actor)


@router.post("/api/domain-projects/{project_id}/archive", tags=["领域包中心"], summary="归档项目")
def archive_domain_project(project_id: str, request: Request):
    principal = require_admin(request)
    return store.archive_project(project_id, actor=principal.actor)


@router.delete("/api/domain-projects/{project_id}", tags=["领域包中心"], summary="删除未安装项目")
def delete_domain_project(project_id: str, request: Request):
    principal = require_admin(request)
    return store.delete_project(project_id, actor=principal.actor)


@router.get("/api/domain-projects/{project_id}/artifacts", tags=["领域包中心"], summary="项目产物列表")
def list_project_artifacts(project_id: str, request: Request):
    principal = require_principal(request)
    require_project_scope(principal, project_id)
    return {"artifacts": store.list_artifacts(project_id)}


@router.get("/api/domain-projects/{project_id}/artifact-files", tags=["领域包中心"], summary="读取待审产物包内白名单判断材料（只读）")
def read_project_artifact_files(
    project_id: str,
    request: Request,
    artifact_seq: int | None = Query(None, description="产物编号；缺省取当前待审产物"),
    kind: str = Query("", description="判断材料类型：spec / cases / checks / structure；留空返回全部白名单文件"),
    name: str = Query("", description="可选：只读取指定白名单文件的包内相对路径"),
    path: str = Query("", description="name 的兼容别名：指定白名单文件的包内相对路径"),
):
    principal = require_principal(request)
    require_project_scope(principal, project_id)
    return store.read_artifact_files(project_id, artifact_seq=artifact_seq, kind=kind, name=name or path)


@router.post("/api/domain-projects/{project_id}/artifacts", tags=["领域包中心"], summary="提交产物 zip")
async def submit_project_artifact(
    project_id: str,
    request: Request,
    file: UploadFile | None = File(None, description="领域包 zip 产物（顶层直接是包根）"),
    idempotency_key: str = Form("", description="幂等键：同一键重复提交返回同一 artifact"),
    evidence: str = Form("", description="可选：kind=material 证据数组 JSON 字符串"),
):
    principal = require_principal(request)
    require_project_scope(principal, project_id)
    if file is None:
        raise HTTPException(status_code=400, detail="必须上传 package.zip")
    data = await file.read()
    try:
        await file.close()
    except Exception:  # noqa: BLE001
        pass
    evidence_value = None
    if evidence.strip():
        try:
            evidence_value = json.loads(evidence)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=f"evidence 不是合法 JSON：{exc}")
    artifact = store.submit_artifact(
        project_id,
        filename=file.filename or "package.zip",
        data=data,
        idempotency_key=idempotency_key or None,
        actor=principal.actor,
        evidence=evidence_value,
    )
    return artifact


@router.post(
    "/api/domain-projects/{project_id}/artifacts/training-export",
    tags=["领域包中心"],
    summary="从训练后的源码生成训练固化产物（仅 ADMIN，仍需人工审核后才可发布）",
)
def create_training_export(project_id: str, request: Request):
    """#727：把训练后的源码打成训练固化产物，仍需人工审核通过后才可发布。"""
    principal = require_admin(request)
    return store.submit_training_export(project_id, actor=principal.actor)


@router.post("/api/domain-projects/{project_id}/validate", tags=["领域包中心"], summary="契约校验（P0 只做契约校验）")
def validate_project_artifact(project_id: str, request: Request, payload: dict | None = Body(None)):
    principal = require_principal(request)
    require_project_scope(principal, project_id)
    payload = payload or {}
    seq = payload.get("artifact_seq")
    try:
        seq = int(seq) if seq is not None else None
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="artifact_seq 必须是整数")
    return store.validate_artifact(project_id, artifact_seq=seq, actor=principal.actor)


# ---------------------------------------------------------------- 项目资料快照（#686）

@router.get("/api/domain-projects/{project_id}/materials", tags=["领域包中心"], summary="项目资料快照清单")
def list_project_materials(project_id: str, request: Request):
    principal = require_principal(request)
    require_project_scope(principal, project_id)
    directory, _ = store._load_project(project_id)
    from domain_center import materials as project_materials

    data = project_materials.list_project_materials(directory)
    return {**data, "project_id": project_id}


@router.post("/api/domain-projects/{project_id}/materials", tags=["领域包中心"], summary="上传项目资料（仅 ADMIN / 人工）")
async def upload_project_material(
    project_id: str,
    request: Request,
    file: UploadFile = File(..., description="待上传资料（txt / md / sql / json / docx / html / xlsx / csv / pdf）"),
    tags: str = Form("", description="可选标签，逗号分隔"),
):
    principal = require_admin(request)
    directory, _ = store._load_project(project_id)
    from domain_center import materials as project_materials

    payload = await file.read()
    try:
        await file.close()
    except Exception:  # noqa: BLE001
        pass
    result = project_materials.add_project_material(
        directory,
        file.filename or "",
        payload,
        tags=tags,
        actor=principal.actor,
    )
    store._timeline_append(directory, "material.uploaded", actor=principal.actor, detail={
        "material_id": (result.get("material") or {}).get("material_id"),
        "filename": (result.get("material") or {}).get("filename"),
        "duplicate": result.get("duplicate"),
    })
    _ok_audit(request, "project.material.uploaded", project_id=project_id,
              materials_id=result.get("materials_id"))
    return {**result, "project_id": project_id}


@router.post("/api/domain-projects/{project_id}/materials/from-domain", tags=["领域包中心"], summary="从当前领域复制资料只读快照")
def copy_project_materials_from_domain(project_id: str, request: Request, payload: dict = Body(...)):
    principal = require_admin(request)
    directory, _ = store._load_project(project_id)
    from domain_center import materials as project_materials

    main_mod = _main()
    current = main_mod.DOMAINS.current()
    requested_domain = str((payload or {}).get("domain") or "").strip() or current.name
    if current.is_imported or not main_mod.DOMAINS.snapshot().package_dir:
        raise HTTPException(status_code=400, detail="当前领域没有可复制的资料区（导入本体 / 通用模式不可用）")
    if requested_domain != current.name:
        raise HTTPException(status_code=400, detail=f"只能从当前领域复制资料快照；当前领域是 {current.name}，请求是 {requested_domain}")
    material_ids = (payload or {}).get("material_ids")
    if not isinstance(material_ids, list):
        raise HTTPException(status_code=400, detail="material_ids 必须是数组")
    source_dir = Path(main_mod.DOMAINS.package_dir())
    try:
        result = project_materials.copy_materials_from_domain(
            directory, source_dir, domain=current.name, material_ids=material_ids, actor=principal.actor,
        )
    except project_materials.MaterialError:
        raise
    store._timeline_append(directory, "materials.copied_from_domain", actor=principal.actor, detail={
        "domain": current.name, "material_ids": material_ids, "count": result.get("count"),
        "materials_id": result.get("materials_id"),
    })
    _ok_audit(request, "project.materials.from_domain", project_id=project_id,
              source_domain=current.name, count=result.get("count"))
    return {**result, "project_id": project_id}


@router.get("/api/domain-projects/{project_id}/materials/{material_id}", tags=["领域包中心"], summary="项目资料详情")
def get_project_material_detail(project_id: str, material_id: str, request: Request):
    principal = require_principal(request)
    require_project_scope(principal, project_id)
    directory, _ = store._load_project(project_id)
    from domain_center import materials as project_materials

    return {"project_id": project_id, "material": project_materials.get_project_material(directory, material_id)}


@router.get("/api/domain-projects/{project_id}/materials/{material_id}/content", tags=["领域包中心"], summary="读取项目资料正文（智能体只读）")
def get_project_material_content(
    project_id: str,
    material_id: str,
    request: Request,
    format: str = Query("", description="读取形态：空 / md = 转换产物，raw = 原始件"),
):
    principal = require_principal(request)
    require_project_scope(principal, project_id)
    directory, _ = store._load_project(project_id)
    from domain_center import materials as project_materials

    result = project_materials.read_project_material(directory, material_id, format=format)
    return {**result, "project_id": project_id, "material_id": material_id}


@router.delete("/api/domain-projects/{project_id}/materials/{material_id}", tags=["领域包中心"], summary="删除项目资料（仅 ADMIN / 人工）")
def delete_project_material(project_id: str, material_id: str, request: Request):
    principal = require_admin(request)
    directory, _ = store._load_project(project_id)
    from domain_center import materials as project_materials

    result = project_materials.delete_project_material(directory, material_id, actor=principal.actor)
    store._timeline_append(directory, "material.deleted", actor=principal.actor, detail={
        "material_id": material_id, "materials_id": result.get("materials_id"),
    })
    _ok_audit(request, "project.material.deleted", project_id=project_id, material_id=material_id)
    return {**result, "project_id": project_id}


@router.get("/api/domain-projects/{project_id}/validation", tags=["领域包中心"], summary="当前/最近校验报告")
def get_project_validation(project_id: str, request: Request, artifact_seq: int | None = Query(None)):
    principal = require_principal(request)
    require_project_scope(principal, project_id)
    directory, project = store._load_project(project_id)
    seq = artifact_seq or project.get("current_artifact_seq")
    return {"validation": store._read_validation(directory, seq)}


@router.get("/api/domain-projects/{project_id}/gates", tags=["领域包中心"], summary="P1 六任务 Gate 与 Ready 证据（只读）")
def project_gates(project_id: str, request: Request):
    """P1：T1–T6 gate 输出 pass/fail/manual；ready 每个条件都带证据。"""
    principal = require_principal(request)
    require_project_scope(principal, project_id)
    from domains import diagnostics

    directory, project = store._load_project(project_id)
    seq = project.get("current_artifact_seq")
    if not seq:
        raise HTTPException(status_code=400, detail="尚无 artifact，无法运行六任务 gate；请先提交并校验产物")
    manifest, zip_path = store._read_artifact(directory, int(seq))
    validation = store._read_validation(directory, int(seq)) or {}
    with tempfile.TemporaryDirectory(prefix="oa-gates-") as tmp:
        extracted = store._safe_extract_zip(zip_path, Path(tmp) / "extract")
        tasks = diagnostics.check_tasks(
            extracted,
            name=str(validation.get("package_name") or project.get("package_name") or "") or None,
        )
    summary = diagnostics.summarize(tasks)
    releases = store.list_releases(project_id)
    matching_release = next((rel for rel in releases if str(rel.get("artifact_seq")) == str(seq)), None)
    from domain_center import materials as project_materials

    materials_view = project_materials.list_project_materials(directory)
    brief_refs = [ref for ref in ((project.get("brief") or {}).get("materials") or []) if ref]
    conditions = [
        {
            "key": "contract_validation", "label": "契约校验 installable",
            "ok": bool(validation.get("ok")),
            "evidence": {
                "artifact_seq": seq, "status": validation.get("status"),
                "checks": validation.get("checks") or [],
                "validated_by": validation.get("validated_by"),
                "validated_at": validation.get("validated_at"),
            },
        },
        {
            "key": "materials_snapshot", "label": "资料快照与 brief 一致",
            "ok": bool(validation.get("materials_id")) if brief_refs else True,
            "evidence": {
                "materials_id": validation.get("materials_id"),
                "materials_count": validation.get("materials_count"),
                "project_materials_id": materials_view.get("materials_id"),
                "brief_materials": brief_refs,
            },
        },
        {
            "key": "artifact_approved", "label": "当前 artifact 已人工批准",
            "ok": int(project.get("approved_artifact_seq") or 0) == int(seq),
            "evidence": {"artifact_seq": seq, "approved_artifact_seq": project.get("approved_artifact_seq")},
        },
        {
            "key": "release_created", "label": "已由已批准 artifact 创建 release",
            "ok": matching_release is not None,
            "evidence": {
                "version": matching_release.get("version") if matching_release else None,
                "materials_id": matching_release.get("materials_id") if matching_release else None,
                "checksum": matching_release.get("checksum") if matching_release else None,
            },
        },
        {
            "key": "gates", "label": "T1–T6 六任务 gate 无 fail",
            "ok": summary.get("fail", 0) == 0,
            "evidence": {"summary": summary, "tasks": tasks},
        },
    ]
    return {
        "project_id": project_id,
        "artifact_seq": int(seq),
        "tasks": tasks,
        "summary": summary,
        "ready": all(item["ok"] for item in conditions),
        "ready_conditions": conditions,
        "note": "P1 gate：T1/T4/T6 需人判断，输出 manual；ready 每个条件均带证据，不折算总分。",
    }


@router.post("/api/domain-projects/{project_id}/reviews", tags=["领域包中心"], summary="人工审核 approve / return / reject")
def review_project_artifact(project_id: str, request: Request, payload: dict = Body(...)):
    principal = require_admin(request)
    seq = payload.get("artifact_seq")
    try:
        seq_int = int(seq) if seq is not None else None
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="artifact_seq 必须是整数")
    return store.submit_review(
        project_id,
        artifact_seq=seq_int,
        decision=str(payload.get("decision") or ""),
        comment=str(payload.get("comment") or payload.get("note") or ""),
        actor=principal.actor,
        evidence=payload.get("evidence"),
    )


@router.get("/api/domain-projects/{project_id}/reviews", tags=["领域包中心"], summary="项目审核列表")
def list_project_reviews(project_id: str, request: Request):
    principal = require_principal(request)
    require_project_scope(principal, project_id)
    detail = store.get_project(project_id)
    return {"reviews": detail.get("reviews") or []}


@router.get("/api/domain-projects/{project_id}/releases", tags=["领域包中心"], summary="项目 release 列表")
def list_project_releases(project_id: str, request: Request):
    principal = require_principal(request)
    require_project_scope(principal, project_id)
    return {"releases": store.list_releases(project_id)}


@router.post("/api/domain-projects/{project_id}/releases", tags=["领域包中心"], summary="创建 release（只能引用已批准产物）")
def create_project_release(project_id: str, request: Request, payload: dict = Body(...)):
    principal = require_admin(request)
    seq = payload.get("artifact_seq")
    try:
        seq_int = int(seq) if seq is not None else None
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="artifact_seq 必须是整数")
    return store.create_release(
        project_id,
        version=str(payload.get("version") or ""),
        artifact_seq=seq_int,
        actor=principal.actor,
    )


@router.get(
    "/api/domain-projects/{project_id}/releases/{version}/package",
    tags=["领域包中心"],
    summary="下载 release 包体（AGENT_TOKEN 可用，绑定项目）",
)
def download_project_release_package(project_id: str, version: str, request: Request):
    """#728：REST 流式下载 release 包体；跨项目 403、撤回 410、弃用仍可下。"""
    principal = require_principal(request)
    require_project_scope(principal, project_id)
    release = store.get_release(project_id, version)
    if release.get("revoked") or release.get("status") == "revoked":
        raise store.StoreError(410, f"release {version} 已撤回，不可下载", code="RELEASE_REVOKED")
    directory, project = store._load_project(project_id)
    seq = int(release.get("artifact_seq") or 0)
    zip_path = directory / "artifacts" / str(seq) / "package.zip"
    if not zip_path.is_file():
        raise store.StoreError(404, f"release {version} 的包体不存在", code="RELEASE_PACKAGE_MISSING")
    package = str(release.get("domain") or project.get("package_name") or "release")
    store.record_audit({
        "action": "release.downloaded",
        "project_id": project_id,
        "actor": principal.actor,
        "role": principal.role,
        "package": package,
        "version": version,
        "content_id": release.get("content_id"),
        "agent_id": principal.agent_id,
        "role_group": principal.role_group,
        "result": "ok",
    })
    return FileResponse(
        zip_path,
        filename=f"{package}-{version}.zip",
        media_type="application/zip",
    )


@router.get("/api/domain-projects/{project_id}/releases/diff", tags=["领域包中心"], summary="版本内容身份对比")
def diff_project_releases(
    project_id: str,
    request: Request,
    old: str = Query(..., description="旧版本"),
    new: str = Query(..., description="新版本"),
):
    principal = require_principal(request)
    require_project_scope(principal, project_id)
    _ = principal
    return store.diff_release_versions(project_id, old, new)


@router.post("/api/domain-projects/{project_id}/releases/{version}/install", tags=["领域包中心"], summary="记录安装指定 release（只记账，不替换运行态）")
def install_project_release(project_id: str, version: str, request: Request):
    principal = require_admin(request)
    return store.install_release(project_id, version, actor=principal.actor)


@router.post("/api/domain-projects/{project_id}/releases/{version}/activate", tags=["领域包中心"], summary="激活指定 release（备份旧版、替换 domains/、全局切换）")
def activate_project_release(project_id: str, version: str, request: Request):
    principal = require_admin(request)
    return store.activate_release(project_id, version, actor=principal.actor)


@router.post("/api/domain-projects/{project_id}/releases/{version}/deprecate", tags=["领域包中心"], summary="弃用 release")
def deprecate_project_release(project_id: str, version: str, request: Request, payload: dict | None = Body(None)):
    principal = require_admin(request)
    reason = str((payload or {}).get("reason") or (payload or {}).get("note") or "")
    return store.set_release_blocked(project_id, version, action="deprecate", reason=reason, actor=principal.actor)


@router.post("/api/domain-projects/{project_id}/releases/{version}/revoke", tags=["领域包中心"], summary="撤回 release（不删包体）")
def revoke_project_release(project_id: str, version: str, request: Request, payload: dict | None = Body(None)):
    principal = require_admin(request)
    reason = str((payload or {}).get("reason") or (payload or {}).get("note") or "")
    return store.set_release_blocked(project_id, version, action="revoke", reason=reason, actor=principal.actor)


# ---------------------------------------------------------------- 团队设置（#691 / #694）

def _require_team_p1(request: Request, principal: Principal) -> None:
    """#694：P1 团队变更默认关闭；关闭时 403 + feature.denied 审计。"""
    from domain_center import team as team_mod

    if team_mod.team_p1_enabled():
        return
    detail = {
        "code": "FEATURE_DISABLED",
        "message": "P1 团队设置未开启；设置 ONTOLOGY_ENABLE_TEAM_P1=1 后可用",
    }
    try:
        store.record_audit({
            "action": "feature.denied",
            "feature": "team_p1",
            "actor": principal.actor,
            "role": principal.role,
            "project_id": principal.project_id,
            "path": request.url.path,
            "method": request.method,
            "result": "denied",
            "error": detail["message"],
            "status_code": 403,
        })
    except Exception:  # noqa: BLE001 —— 审计失败不掩盖 403
        pass
    raise HTTPException(status_code=403, detail=detail)


@router.get("/api/domain-projects/{project_id}/team", tags=["领域包中心"], summary="项目团队视图（P0 只读）")
def get_project_team(project_id: str, request: Request):
    principal = require_principal(request)
    require_project_scope(principal, project_id)
    from domain_center import team as team_mod

    directory, project = store._load_project(project_id)
    return team_mod.team_view(directory, project, actor=principal.actor, can_manage=principal.role == "admin")


@router.patch("/api/domain-projects/{project_id}/team", tags=["领域包中心"], summary="P1 首个 RoleRun 前修改团队模板（仅 ADMIN）")
def patch_project_team(project_id: str, request: Request, payload: dict = Body(...)):
    principal = require_admin(request)
    _require_team_p1(request, principal)
    from domain_center import team as team_mod

    return team_mod.update_team_template(project_id, payload, actor=principal.actor)


@router.post("/api/domain-projects/{project_id}/teams", tags=["领域包中心"], summary="P1 新建团队记录（保留旧记录）")
def create_project_team(project_id: str, request: Request, payload: dict = Body(...)):
    principal = require_admin(request)
    _require_team_p1(request, principal)
    from domain_center import team as team_mod

    return team_mod.create_team(project_id, payload, actor=principal.actor)


@router.post("/api/domain-projects/{project_id}/team/role-runs", tags=["领域包中心"], summary="记录 RoleRun（首次后锁定团队模板）")
def record_project_role_run(project_id: str, request: Request, payload: dict = Body(...)):
    principal = require_admin(request)
    _require_team_p1(request, principal)
    from domain_center import team as team_mod

    return team_mod.record_role_run(project_id, payload, actor=principal.actor)


@router.get("/api/domain-projects/{project_id}/timeline", tags=["领域包中心"], summary="项目时间线")
def project_timeline(project_id: str, request: Request):
    principal = require_principal(request)
    require_project_scope(principal, project_id)
    directory, _ = store._load_project(project_id)
    return {"timeline": store._read_timeline(directory)}


@router.post("/api/domain-projects/{project_id}/source", tags=["领域包中心"], summary="登记外部目录 / Git 来源（仅 ADMIN）")
def set_project_source(project_id: str, request: Request, payload: dict = Body(...)):
    principal = require_admin(request)
    return store.set_project_source(project_id, payload, actor=principal.actor)


@router.post("/api/domain-projects/{project_id}/source/sync", tags=["领域包中心"], summary="生成只读快照（源不可达保留最后快照）")
def sync_project_source(project_id: str, request: Request):
    principal = require_admin(request)
    return store.sync_source(project_id, actor=principal.actor)


@router.post("/api/domain-projects/{project_id}/source/convert", tags=["领域包中心"], summary="转系统托管")
def convert_project_source(project_id: str, request: Request):
    principal = require_admin(request)
    return store.convert_source(project_id, actor=principal.actor)


# ---------------------------------------------------------------- 已安装领域读面 / 生命周期

def _installed_package_dir(name: str) -> Path:
    main_mod = _main()
    if name not in main_mod.DOMAINS.installed():
        raise HTTPException(status_code=404, detail=f"未安装领域：{name}")
    return Path(main_mod.DOMAINS.settings.root) / name


def _domain_health(name: str) -> dict:
    from domains.installer import validate_package

    main_mod = _main()
    package_dir = _installed_package_dir(name)
    details = {item["name"]: item for item in main_mod.DOMAINS.installed_details()}
    detail = details.get(name) or {}
    drift = main_mod.DOMAINS.drift(name)
    contract = {"ok": None}
    try:
        info = validate_package(package_dir)
        contract = {
            "ok": True,
            "name": info.get("name"),
            "version": info.get("version"),
            "display_name": info.get("display_name"),
            "guide_version": info.get("guide_version"),
            "onto_file": info.get("onto_file"),
            "capabilities": info.get("capabilities") or [],
        }
    except Exception as exc:  # noqa: BLE001
        contract = {"ok": False, "error": str(exc)}
    checks = {
        "install_record": bool(detail.get("installed_at") or detail.get("checksum")),
        "drift": drift.get("drift") is not True,
        "contract": bool(contract.get("ok")),
    }
    return {
        "name": name,
        "installed": True,
        "ok": all(checks.values()),
        "checksum": detail.get("checksum") or drift.get("actual_checksum"),
        "expected_checksum": drift.get("checksum"),
        "actual_checksum": drift.get("actual_checksum"),
        "drift": drift.get("drift"),
        "checks": checks,
        "contract": contract,
        "rules": detail.get("rules"),
        "current": main_mod.DOMAINS.current().name == name,
    }


def _domain_detail(name: str) -> dict:
    _installed_package_dir(name)
    main_mod = _main()
    details = {item["name"]: item for item in main_mod.DOMAINS.installed_details()}
    detail = details.get(name) or {"name": name, "display_name": name}
    package_dir = Path(main_mod.DOMAINS.settings.root) / name
    guide: dict | None = None
    try:
        raw = json.loads((package_dir / "guide.json").read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            guide = raw
    except (OSError, ValueError):
        guide = None
    files = sorted(
        str(path.relative_to(package_dir))
        for path in package_dir.rglob("*")
        if path.is_file() and "__pycache__" not in path.parts and ".git" not in path.parts
    ) if package_dir.is_dir() else []
    releases: list[dict] = []
    owner = store.registry_entry(name)
    if owner and owner.get("owner_project_id"):
        try:
            releases = store.list_releases(str(owner["owner_project_id"]))
        except store.StoreError:
            releases = []
    elif detail.get("owner_project_id"):
        try:
            releases = store.list_releases(str(detail["owner_project_id"]))
        except store.StoreError:
            releases = []
    # #686：领域包详情「资料」区：materials_id / 文件数 / 来源项目 / 是否随 release 固化
    from materials import store as material_store
    from domain_center import materials as project_materials

    runtime_materials_id = None
    material_files: list[dict] = []
    material_error = None
    try:
        if (package_dir / "materials").is_dir():
            runtime_materials_id = material_store.materials_fingerprint(package_dir)
            registry = material_store.load_registry(package_dir)
            material_files = [
                {
                    "material_id": item.get("file_id"),
                    "filename": item.get("filename"),
                    "format": item.get("format"),
                    "sha256": item.get("sha256"),
                    "tags": item.get("tags") or [],
                    "convert_status": item.get("convert_status"),
                }
                for item in registry.get("materials") or []
            ]
    except Exception as exc:  # noqa: BLE001
        material_error = str(exc)
    release_materials_id = None
    release_version = None
    current_release = None
    if releases:
        current_release = next((rel for rel in releases if rel.get("status") == "current"), None)
        if current_release is None:
            installed_version = detail.get("current_release")
            current_release = next((rel for rel in releases if rel.get("version") == installed_version), None)
        if current_release is not None:
            release_materials_id = current_release.get("materials_id")
            release_version = current_release.get("version")
    if release_materials_id is None:
        try:
            rec = json.loads((Path(main_mod.DOMAINS.settings.root) / ".installed" / f"{name}.json").read_text(encoding="utf-8"))
            release_materials_id = rec.get("release_materials_id") or rec.get("materials_id")
        except Exception:  # noqa: BLE001
            pass
    materials_info = {
        "materials_id": runtime_materials_id,
        "runtime_materials_id": runtime_materials_id,
        "release_materials_id": release_materials_id,
        "release_version": release_version,
        "count": len(material_files),
        "files": material_files,
        "source_project_id": (store.registry_entry(name) or {}).get("owner_project_id") or detail.get("owner_project_id") or (current_release or {}).get("project_id"),
        "solidified": bool(runtime_materials_id and release_materials_id and runtime_materials_id == release_materials_id),
        "runtime_only": bool(runtime_materials_id and runtime_materials_id != release_materials_id),
        "error": material_error,
        "note": (
            "运行态后续新增资料不会自动改变已发布 release 的 materials_id；需重新生成 release 才能固化。"
            if runtime_materials_id and runtime_materials_id != release_materials_id
            else "资料随当前 release 固化（运行态副本与 release 指纹一致）。"
            if runtime_materials_id and runtime_materials_id == release_materials_id
            else "当前没有资料快照。"
        ),
    }
    owner_entry = store.registry_entry(name) or {}
    owner_pid = owner_entry.get("owner_project_id") or detail.get("owner_project_id")
    install_records: list[dict] = []
    activate_records: list[dict] = []
    if owner_pid:
        try:
            install_records = store.list_install_records(str(owner_pid))
            activate_records = store.list_activate_records(str(owner_pid))
        except store.StoreError:
            install_records, activate_records = [], []
    return {
        **store.legacy_claim_state(name),
        "install_records": install_records,
        "activate_records": activate_records,
        "installed_version": detail.get("version"),
        "current_release": detail.get("current_release"),
        "name": name,
        "display_name": detail.get("display_name") or name,
        "identity": {
            "name": name,
            "display_name": detail.get("display_name") or name,
            "sample": detail.get("sample") is True,
            "version": detail.get("version"),
            "source": detail.get("source"),
            "checksum": detail.get("checksum"),
            "owner_project_id": owner_pid,
            "current_release": detail.get("current_release"),
            "updated_at": detail.get("updated_at"),
            "capabilities_count": detail.get("capabilities_count"),
            "cq_coverage": detail.get("cq_coverage"),
            "last_validated_at": detail.get("last_validated_at"),
        },
        "health": _domain_health(name),
        "content": {
            "files": files,
            "file_count": len(files),
            "onto_file": detail.get("onto_file"),
            "capabilities": detail.get("capabilities") or [],
            "cq_coverage": detail.get("cq_coverage"),
        },
        "releases": releases,
        "materials": materials_info,
        "guide": guide,
        "audit": domain_audit_entries(name),
    }


def domain_audit_entries(name: str) -> list[dict]:
    entries = list(store.list_audit(package=name, limit=500))
    records = [
        item for item in (*store.list_install_records(), *store.list_activate_records())
        if item.get("name") == name or item.get("package") == name
    ]
    return _merge_audit_entries(entries, records)


@router.get("/api/domains/{name}", tags=["领域包中心"], summary="已安装领域包详情")
def get_domain_detail(name: str, request: Request):
    require_principal(request)
    return _domain_detail(name)


@router.get("/api/domains/{name}/health", tags=["领域包中心"], summary="已安装领域健康检查")
def get_domain_health(name: str, request: Request):
    require_principal(request)
    return _domain_health(name)


@router.get("/api/domains/{name}/audit", tags=["领域包中心"], summary="领域包审计记录")
def get_domain_audit(name: str, request: Request):
    require_admin(request)
    _installed_package_dir(name)
    return {"package": name, "entries": domain_audit_entries(name)}


@router.get("/api/domains/{name}/export", tags=["领域包中心"], summary="导出已安装领域包 zip（仅 ADMIN）")
def export_domain(name: str, request: Request):
    require_admin(request)
    package_dir = _installed_package_dir(name)
    buffer = io.BytesIO()
    files = sorted(
        path for path in package_dir.rglob("*")
        if path.is_file() and "__pycache__" not in path.parts and ".git" not in path.parts
        and path.suffix not in {".pyc", ".pyo"}
    )
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in files:
            zf.write(path, path.relative_to(package_dir).as_posix())
    _ok_audit(request, "domain.export", package=name)
    return Response(
        content=buffer.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{name}.zip"'},
    )


@router.post("/api/domains/install", tags=["领域包中心"], summary="上传 zip 安装领域包（便捷封装，不接受裸装）")
async def install_domain_package(
    request: Request,
    file: UploadFile | None = File(None, description="领域包 zip（不接受无文件的裸装）"),
    project_id: str = Form("", description="已有项目 id；为空时自动创建 import 项目"),
    version: str = Form("1.0.0", description="发布版本号（默认 1.0.0）"),
    name: str = Form("", description="上传项目的名称提示（自动创建项目时使用）"),
    idempotency_key: str = Form("", description="幂等键：同一键重复提交返回同一 artifact"),
):
    principal = require_admin(request)
    if file is None:
        raise HTTPException(
            status_code=400,
            detail={"code": "BARE_INSTALL_REJECTED", "message": "不接受无项目裸装：必须上传 package.zip（或走项目 release）"},
        )
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="上传的 zip 为空")
    pid = project_id.strip()
    if not pid:
        project_name = name.strip() or Path(file.filename or "upload.zip").stem or "上传领域包"
        project = store.create_project(
            {"name": f"{project_name}（上传安装）", "source_ref": {"kind": "upload", "filename": file.filename}},
            actor=principal.actor,
        )
        pid = project["id"]
    else:
        store.get_project(pid)
    artifact = store.submit_artifact(
        pid, filename=file.filename or "package.zip", data=data,
        idempotency_key=idempotency_key or None, actor=principal.actor,
        source="upload",
    )
    seq = int(artifact["artifact_seq"])
    validation = store.validate_artifact(pid, artifact_seq=seq, actor=principal.actor)
    if not validation.get("ok"):
        _ok_audit(request, "domain.install.failed", project_id=pid, artifact_seq=seq, result="failed",
                  error="；".join(validation.get("errors") or []))
        raise HTTPException(
            status_code=400,
            detail={
                "code": "VALIDATION_FAILED",
                "message": "契约校验未通过（fix）：" + "；".join(validation.get("errors") or []),
                "validation": validation,
                "project_id": pid,
            },
        )
    store.submit_review(pid, artifact_seq=seq, decision="approve", comment="便捷安装自动批准（ADMIN）", actor=principal.actor)
    release = store.create_release(pid, version=version.strip() or "1.0.0", artifact_seq=seq, actor=principal.actor)
    result = store.install_release(pid, release["version"], actor=principal.actor)
    return {**result, "project_id": pid, "artifact": artifact, "validation": validation, "release": release}


@router.post("/api/domains/{name}/rollback", tags=["领域包中心"], summary="回滚到上一 / 指定 release")
def rollback_domain(name: str, request: Request, payload: dict | None = Body(None)):
    principal = require_admin(request)
    payload = payload or {}
    target = payload.get("target_version") or payload.get("version")
    return store.domain_rollback(name, target_version=str(target).strip() if target else None, actor=principal.actor)


@router.post("/api/domains/{name}/update", tags=["领域包中心"], summary="更新到已存在的 release 或上传的新 artifact")
async def update_domain(name: str, request: Request):
    principal = require_admin(request)
    content_type = (request.headers.get("content-type") or "").lower()
    if "multipart/form-data" in content_type:
        form = await request.form()
        upload = form.get("file")
        if upload is None or not hasattr(upload, "read"):
            raise HTTPException(status_code=400, detail="update 必须引用已存在 release 或上传 artifact，不能只传新版本号")
        data = await upload.read()
        try:
            await upload.close()
        except Exception:  # noqa: BLE001 —— 关闭失败不影响更新结果
            pass
        version = str(form.get("version") or "").strip()
        if not version:
            raise HTTPException(status_code=400, detail="上传 artifact 更新时必须提供 version")
        pid = str(form.get("project_id") or "").strip()
        if not pid:
            owner = store.registry_entry(name)
            if owner and owner.get("owner_project_id"):
                pid = str(owner["owner_project_id"])
        if not pid:
            project = store.create_project(
                {"name": f"{name} 更新（上传安装）", "package_name": name, "source_ref": {"kind": "upload"}},
                actor=principal.actor,
            )
            pid = project["id"]
        artifact = store.submit_artifact(
            pid,
            filename=getattr(upload, "filename", None) or "package.zip",
            data=data,
            idempotency_key=str(form.get("idempotency_key") or "") or None,
            actor=principal.actor,
            source="upload",
        )
        seq = int(artifact["artifact_seq"])
        validation = store.validate_artifact(pid, artifact_seq=seq, actor=principal.actor)
        if not validation.get("ok"):
            raise HTTPException(
                status_code=400,
                detail={"code": "VALIDATION_FAILED", "message": "契约校验未通过（fix）", "validation": validation},
            )
        store.submit_review(pid, artifact_seq=seq, decision="approve", comment="更新自动批准（ADMIN）", actor=principal.actor)
        store.create_release(pid, version=version, artifact_seq=seq, actor=principal.actor)
        return store.domain_update(name, {"project_id": pid, "version": version}, actor=principal.actor)
    try:
        payload = await request.json()
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=f"update 请求体不是合法 JSON：{exc}")
    if not isinstance(payload, dict) or not payload:
        raise HTTPException(status_code=400, detail="update 必须引用已存在的 release（body: project_id/version）")
    return store.domain_update(name, payload, actor=principal.actor)


@router.delete("/api/domains/{name}", tags=["领域包中心"], summary="卸载领域包（必须 confirm=包名）")
def uninstall_domain(name: str, request: Request, confirm: str = Query("")):
    principal = require_admin(request)
    return store.domain_uninstall(name, confirm=confirm, actor=principal.actor)


# ---------------------------------------------------------------- 导入工作区（#679 / #684 复用）

@router.post("/api/ontology/workspaces/{workspace_id}/activate", tags=["领域包中心"], summary="切换到已导入的工作区")
def activate_workspace(workspace_id: str, request: Request):
    require_admin(request)
    main_mod = _main()
    from api import workspaces
    from reasoner.engine import OntologyEngine

    ws_id = main_mod._workspace_id_or_404(workspace_id)
    meta = workspaces.read_meta(ws_id)
    if meta is None:
        raise HTTPException(status_code=404, detail="工作区不存在")
    source = workspaces.source_path(ws_id)
    if not source.is_file():
        raise HTTPException(status_code=400, detail="该工作区已删除本体源文件，无法切换；请用「导入」恢复")
    try:
        engine = OntologyEngine(str(source), extensions_dir=None)
        handle = main_mod.DOMAINS.activate_imported(
            engine, filename=meta.get("original_filename") or source.name,
        )
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=f"切换到导入工作区失败：{exc}") from exc
    workspaces.set_current(ws_id, "imported")
    try:
        main_mod._seed_cq_prompts(ws_id)
    except Exception:  # noqa: BLE001
        pass
    follow = main_mod._mcp_follow("imported")
    _ok_audit(request, "workspace.activate", workspace_id=ws_id, package="imported")
    return {
        "status": "ok",
        "workspace_id": ws_id,
        "domain": handle.name,
        "display_name": handle.display_name,
        "loaded_at": handle.loaded_at,
        "triples": len(handle.engine.g),
        **follow,
    }


@router.get("/api/ontology/workspaces/{workspace_id}/source", tags=["领域包中心"], summary="导出导入工作区源文件")
def download_workspace_source(workspace_id: str, request: Request):
    require_principal(request)
    main_mod = _main()
    from api import workspaces
    from fastapi.responses import FileResponse

    ws_id = main_mod._workspace_id_or_404(workspace_id)
    meta = workspaces.read_meta(ws_id)
    if meta is None:
        raise HTTPException(status_code=404, detail="工作区不存在")
    source = workspaces.source_path(ws_id)
    if not source.is_file():
        raise HTTPException(status_code=404, detail="工作区本体源文件不存在")
    filename = str(meta.get("original_filename") or "source.owl")
    return FileResponse(source, filename=filename, media_type="application/octet-stream")


__all__ = ["router", "domain_audit_entries"]
