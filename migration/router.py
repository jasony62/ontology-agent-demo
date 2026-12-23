"""迁移包 HTTP 路由（#770）：导出两个来源 + 导入一个入口。"""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, File, Form, HTTPException, Path as ApiPath, Query, Request, UploadFile
from fastapi.responses import Response

from domain_center import store as domain_store
from domain_center.auth import require_admin
from migration import bundle as bundle_service
from migration.bundle import BundleError

router = APIRouter()


def _error_response(exc: BundleError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=exc.payload())


def _content_disposition(filename: str) -> str:
    try:
        filename.encode("ascii")
    except UnicodeEncodeError:
        fallback = filename.encode("ascii", "ignore").decode("ascii")
        fallback = fallback.lstrip("-") or "bundle.zip"
        return f"attachment; filename=\"{fallback}\"; filename*=UTF-8''{quote(filename)}"
    return f'attachment; filename="{filename}"'


def _audit(request: Request, action: str, *, principal, **fields: Any) -> None:
    try:
        domain_store.record_audit({
            "action": action,
            "actor": principal.actor,
            "role": principal.role,
            "project_id": principal.project_id,
            "result": "ok",
            **fields,
        })
    except Exception:  # noqa: BLE001 —— 审计旁路不拖垮主操作
        pass


@router.get(
    "/api/domains/{name}/export-bundle",
    tags=["领域包中心"],
    summary="导出已安装领域包完整迁移包（仅 ADMIN）",
)
def export_domain_bundle_endpoint(
    request: Request,
    name: str = ApiPath(..., description="已安装领域包名（GET /api/domains 的 installed 列表）。"),
    include_metrics: bool = Query(True, description="是否包含工作区 metrics.jsonl；false 时 manifest.options 如实记录。"),
    include_runs: bool = Query(True, description="是否包含工作区 runs/ 回归记录；false 时 manifest.options 如实记录。"),
):
    principal = require_admin(request)
    try:
        result = bundle_service.export_bundle(
            bundle_service.KIND_DOMAIN,
            name,
            include_metrics=include_metrics,
            include_runs=include_runs,
        )
    except BundleError as exc:
        raise _error_response(exc)
    _audit(
        request, "domain.export_bundle", principal=principal,
        package=result["manifest"].get("package_name"),
        include_metrics=include_metrics, include_runs=include_runs,
        filename=result["filename"], file_count=result["file_count"],
        content_id=result["manifest"].get("package", {}).get("content_id"),
        materials_id=result["manifest"].get("source", {}).get("materials_id"),
    )
    return Response(
        content=result["content"],
        media_type="application/zip",
        headers={"Content-Disposition": _content_disposition(result["filename"])},
    )


@router.get(
    "/api/ontology/workspaces/{workspace_id}/export-bundle",
    tags=["领域包中心"],
    summary="导出导入本体完整迁移包（仅 ADMIN）",
)
def export_workspace_bundle_endpoint(
    request: Request,
    workspace_id: str = ApiPath(..., description="导入工作区 id（GET /api/ontology/workspaces 返回的 id）。"),
    include_metrics: bool = Query(True, description="是否包含工作区 metrics.jsonl；false 时 manifest.options 如实记录。"),
    include_runs: bool = Query(True, description="是否包含工作区 runs/ 回归记录；false 时 manifest.options 如实记录。"),
):
    principal = require_admin(request)
    try:
        result = bundle_service.export_bundle(
            bundle_service.KIND_WORKSPACE,
            workspace_id,
            include_metrics=include_metrics,
            include_runs=include_runs,
        )
    except BundleError as exc:
        raise _error_response(exc)
    _audit(
        request, "workspace.export_bundle", principal=principal,
        workspace_id=result["manifest"].get("workspace_id"),
        display_name=result["manifest"].get("display_name"),
        include_metrics=include_metrics, include_runs=include_runs,
        filename=result["filename"], file_count=result["file_count"],
    )
    return Response(
        content=result["content"],
        media_type="application/zip",
        headers={"Content-Disposition": _content_disposition(result["filename"])},
    )


@router.post(
    "/api/migration/import-bundle",
    tags=["领域包中心"],
    summary="导入完整迁移包（仅 ADMIN）",
)
async def import_bundle_endpoint(
    request: Request,
    file: UploadFile = File(..., description="迁移包 zip（顶层含 manifest.json；domain-bundle 另含 package/，两类均含 workspace/）。"),
    confirm_overwrite: bool = Form(False, description="目标已有同名领域包或同 id 导入本体时，是否确认覆盖（覆盖前自动备份旧目录）。"),
    preflight: bool = Form(False, description="只做预检与冲突检查，返回将包含 / 未包含的资产清单与还原形态，不改运行态。"),
):
    principal = require_admin(request)
    filename = getattr(file, "filename", None)
    try:
        data = await file.read()
    finally:
        try:
            await file.close()
        except Exception:  # noqa: BLE001
            pass
    try:
        result = bundle_service.import_bundle(
            data,
            confirm_overwrite=confirm_overwrite,
            preflight=preflight,
            actor=principal.actor,
            role=principal.role,
        )
    except BundleError as exc:
        raise _error_response(exc)
    if not preflight:
        kind = result.get("kind")
        action = "domain.import_bundle" if kind == bundle_service.KIND_DOMAIN else "workspace.import_bundle"
        fields: dict[str, Any] = {
            "kind": kind,
            "restored_files": result.get("restored_files"),
            "overwritten": result.get("overwritten"),
            "not_included": result.get("not_included") or [],
            "assets": result.get("assets") or {},
            "filename": filename,
        }
        if kind == bundle_service.KIND_DOMAIN:
            fields["package"] = result.get("package_name")
            fields["content_id"] = result.get("content_id")
            fields["materials_id"] = result.get("materials_id")
        else:
            fields["workspace_id"] = result.get("workspace_id")
        _audit(request, action, principal=principal, **fields)
    return result
