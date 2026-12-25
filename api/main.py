"""推理 API（FastAPI）：暴露本体的查询、推理与解释接口。

架构：通用引擎（reasoner.engine，与本体无关） + 领域适配器（domains/，运行时动态加载）。

端点一览：
    领域层（`/api/domains/current/*`：适配器由运行态配置决定，不再绑定某个具体领域；
    热切换后同一 URL 指向另一个领域的实现）：
        GET  /                 前端 Demo 页面（图谱展示）
        GET  /api/health       健康检查（运维探针，不随领域模式变化）
        GET  /api/domains/current/ontology     本体结构（图谱渲染数据）
        GET  /api/domains/current/guide        当前领域使用说明（guide.json + 运行态 + 对账）
        GET  /api/domains/current/ontology/graph-groups 领域声明的图谱分组（前端上色 / 图例）
        POST /api/domains/current/capabilities/query 领域能力查询（纯读，不改图、不落盘，可安全重试）
        POST /api/domains/current/capabilities/apply 领域能力变更（改图，persist=true 落盘，不保证幂等）
        GET  /api/domains/current/entities/schema 实体 schema（字段 / 类型 / 必填 + creatable）
        POST /api/domains/current/entities     按领域 schema 新建实体（校验 → 写图 → 推理）
        POST /api/domains/current/explain      最近一次推理的推导链
        POST /api/domains/current/consistency  一致性 / 合规冲突检查
    领域管理（P2：热切换，领域层端点随当前领域变化）：
        GET  /api/domains                 已安装领域 + 当前领域
        POST /api/domains/reload          L2 同包重载（领域代码改了）
        POST /api/domains/{name}/activate L3 跨包切换（失败则旧领域继续服务）
    通用层（引擎直接提供，与本体定义无关，任意 .owl 可用）：
        POST /api/query        SPARQL 查询
        POST /api/individuals  指定类的个体列表
        POST /api/classes      全部类层次
        POST /api/types        个体的推理后类型
        POST /api/property     主体-属性取值
        POST /api/infer        重新执行推理并返回统计
    CQ 出题（工作区级，写操作仅接受回环来源）：
        GET/PUT/DELETE /api/domains/current/cq/prompts      出题配比 / 措辞 / 描述
        POST           /api/domains/current/cq/prompts/preview 出题指令预览（只读）
        GET/PUT        /api/domains/current/cq/requirements 人沉淀的出题要求
    本体管理（通用层扩展）：
        POST /api/ontology/load         上传本体并切换为「导入的本体」只读领域（格式按内容嗅探）
        POST/DELETE /api/ontology/session-graph 会话级临时图：提交记录 / 清空（重载基线）
        GET  /api/ontology/session-graph/audit  会话图写入 / 清空审计
        POST/GET /api/ontology/judgements       判定检查落 run / 历史回查（与 CQ 回归分目录）
        GET  /api/ontology/materialized 物化 diff：原始断言 / 推理新增 / 统计
        GET  /api/ontology/source       当前本体原始文本（format / media_type / extension）
        GET  /api/ontology/export       导出物化后完整本体（turtle / rdfxml / n3）
    在线编辑（编辑模型 / 保存写回 / 下载）：
        GET  /api/ontology/edit-model   当前本体 → 结构化编辑模型 JSON（rdflib 全量提取）
        POST /api/ontology/save         编辑模型 → RDF/XML 写盘 + 重建引擎 + 重推理（new/overwrite）
        GET  /api/ontology/download     下载 data/uploads/ 内保存的本体文件（防路径穿越）
"""

import hashlib
import importlib.util
import ipaddress
import json
import logging
import os
import re
import shutil
import tempfile
import time
import uuid
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, UploadFile, File, Query, Path as ApiPath, Body, Request, Form, Header
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from rdflib import Graph, Literal, RDF, OWL, RDFS, URIRef


class LazyStaticFiles(StaticFiles):
    """允许挂载目录在运行时才出现（API 先于前端构建启动）。

    Starlette 的 StaticFiles(check_dir=False) 仅跳过【构造期】目录检查；
    lifespan 启动时仍会执行 check_config() 并 os.stat 目录，目录不存在会抛
    RuntimeError 导致服务启动失败。覆盖 check_config 为 no-op，使挂载
    真正延迟生效：目录出现后请求即自动可服务，无需重启。
    """

    async def check_config(self) -> None:
        pass

from reasoner.engine import (
    NameResolutionError,
    OntologyEngine,
    SparqlTimeoutError,
    get_engine,
    local,
)
from reasoner import rdf_format
from reasoner.cq_axioms import ItemInvalid, ItemNotFound, item_axioms
from reasoner.cq_locate import locate_cq
from reasoner.proof import build_proof
from reasoner.protocol import (
    REQUIRED_METHODS,
    apply_handlers,
    dangling_capabilities,
    entity_schema,
    graph_group_members,
    graph_layout_config,
    query_handlers,
    supports,
    undeclared_missing,
    validate_entity_schema,
)
from config.version import ontology_version, project_version
from domains import DomainManager, DomainContractError, DomainNotFoundError
from domains.imported import display_filename
from domains.registry import engine_for_domain
from . import workspaces
from . import cowork
import capability_cards as capability_cards_mod
import mcp_sessions
from . import session_graph
from . import judgement
from . import ontology_audit
from domain_center import auth as domain_auth
from domain_center import store as domain_store
from domain_center import team as domain_team
from domain_center.auth import AuthError, ensure_startup_auth
from domain_center.router import router as domain_center_router
from migration.router import router as migration_router
from domain_center.store import StoreError
from cq import artifact_repo, cq_runner, cq_store, prompts_store, requirements as requirements_store, training_log, training_service
from cq import advice_rounds
from cq import disposition
from cq import agenda as cq_agenda
from cq import coverage as cq_coverage
from cq import lifecycle as cq_lifecycle
from advice import context as advice_context
from advice import diff as advice_diff
from advice import disposition as advice_disposition
from advice import preflight as advice_preflight
from advice import prompts_store as advice_prompts
from advice import requirements as advice_requirements
from advice import store as advice_store
from materials import store as materials_store
from extraction import prompts_store as extraction_prompts
from extraction import schema as extraction_schema
from extraction import scoring as extraction_scoring
from extraction import store as extraction_store
from extraction.schema import ExtractionError
from .schemas import (
    ApplyRequest, CapabilityQueryRequest, EntityRequest,
    SparqlRequest, IndividualsRequest, TypesRequest, PropertyRequest,
    DescribeRequest, SaveOntologyRequest, EditModel, SimulationRequest, CqLocateRequest,
    CqPromptsRequest, CqPromptsPreviewRequest, CqRequirementsRequest, CqRequirementsMergeRequest, CqDispositionRequest, CqDecisionRequest,
    CqRoundOpenRequest, CqRoundCloseRequest, CqArtifactExportRequest,
    AdviceDispositionRequest, AdviceRequestCreate,
    AdviceRoundOpenRequest, AdviceRoundCloseRequest,
    AdvicePromptsRequest, AdvicePromptsPreviewRequest, AdviceRequirementsRequest, AdviceRequirementsMergeRequest,
    QueryVisualRequest, RulesPreviewRequest, MaterialTagsRequest,
    ExtractionPromptsRequest, ExtractionPromptsPreviewRequest,
    ExtractionScoringRequest, ExtractionScoringPreviewRequest, ExtractionBatchRequest,
)
from .response_schemas import (
    ClassesResponse,
    CqAxiomsResponse,
    CqExplainResponse,
    CqLocateResponse,
    DomainActivateResponse,
    DomainReloadResponse,
    ErrorResponse,
    OntologyDescribeResponse,
    GraphGroupsResponse,
    HealthResponse,
    IndividualsResponse,
    OntologyLoadResponse,
    OntologyReloadResponse,
    OntologySaveResponse,
    OntologySourceResponse,
    OntologyStatusResponse,
    OpenEnvelope,
    PropertyValuesResponse,
    QueryVisualResponse,
    SparqlResultsResponse,
    TypesResponse,
)

logger = logging.getLogger(__name__)
# #681：远程模式缺 ADMIN_TOKEN 直接拒绝启动；本机模式给出明确提示。
_AUTH_STARTUP = ensure_startup_auth()
if _AUTH_STARTUP.get("mode") == "local":
    logger.warning("%s", _AUTH_STARTUP.get("warning"))
else:
    logger.info("%s", _AUTH_STARTUP.get("warning"))

# 领域运行态：唯一真相源（名字、引擎、适配器、加载时刻都在里面）。
DOMAINS = DomainManager(eager=True)


def _seed_cq_prompts(workspace_id: str) -> None:
    """#317：给工作区播种出题配置；已有文件不覆盖。

    配置播种是附加工件，失败不得回滚本体导入 / 领域激活，因此这里吞掉
    异常（原因会在下一次读配置时以「回落到出厂默认」体现）。
    """
    try:
        if workspace_id:
            prompts_store.ensure_seeded(workspace_id)
    except Exception:  # noqa: BLE001 —— 配置播种不影响主流程
        pass


def _seed_current_prompts(handle=None) -> None:
    """按当前领域身份播种：导入态用工作区 id，安装领域用领域名。"""
    handle = handle or DOMAINS.current()
    if handle.is_imported:
        current = workspaces.get_current() or {}
        _seed_cq_prompts(str(current.get("current_id") or ""))
    else:
        _seed_cq_prompts(handle.name)


def _restore_imported_workspace() -> None:
    """#149：启动时恢复上次对外服务的导入本体（`_current.json`）。

    只有导入态、且 `source.owl` 仍存在时才恢复；任何异常都回退默认领域，
    不让一个损坏的工作区阻止服务启动。
    """
    current = workspaces.get_current()
    if not current or current.get("mode") != "imported":
        return
    workspace_id = current.get("current_id")
    source = workspaces.source_path(workspace_id)
    meta = workspaces.read_meta(workspace_id)
    if meta is None or not source.is_file():
        return
    try:
        engine = OntologyEngine(str(source), extensions_dir=None)
        DOMAINS.activate_imported(
            engine,
            filename=meta.get("original_filename") or f"{workspace_id}.owl",
        )
    except Exception:  # noqa: BLE001 —— 损坏的工作区不应阻止启动
        return


_restore_imported_workspace()
# #317：启动即给当前领域的工作区播种出题配置（失败不影响服务启动）。
_seed_current_prompts()


# 领域运行态快照（#550）：模块级 ENGINE / ADAPTER 曾是**全局**快照，中间件在
# 每请求入口对齐。问题是全局只有一个：慢请求进行中发生领域切换，后半段会读到
# 新领域；判据（in_domain_mode）与数据（ENGINE/ADAPTER）也可能不同源。
#
# 现在每个请求在 ContextVar 里持有一份 _RuntimeSnapshot，端点一律经
# current_engine() / current_adapter() 读取。模块级全局保留为"最近一次同步结果"
# 的镜像：既有测试会 monkeypatch `M.ENGINE`，_sync_runtime() 检测到镜像被替换
# 时以镜像为准重建快照，不把测试替身悄悄顶掉。
@dataclass(frozen=True)
class _RuntimeSnapshot:
    engine: Any
    adapter: Any
    domain_name: str
    loaded_at: str
    domain_mode: bool
    epoch: str
    package_dir: str | None = None


_RUNTIME: ContextVar[_RuntimeSnapshot | None] = ContextVar(
    "api_runtime_snapshot", default=None
)


def _snapshot_from_view(view) -> _RuntimeSnapshot:
    return _RuntimeSnapshot(
        engine=view.engine,
        adapter=view.adapter,
        domain_name=view.name,
        loaded_at=view.loaded_at,
        domain_mode=view.domain_mode,
        epoch=view.epoch,
        package_dir=getattr(view, "package_dir", None),
    )


ENGINE = DOMAINS.engine
ADAPTER = DOMAINS.adapter
DOMAIN_NAME = DOMAINS.name
ENGINE_LOADED_AT = DOMAINS.loaded_at

# #245：CQ 播种时记「来源本体」的身份指纹。cq_store 不 import 引擎，由宿主注册
# 一个动态取当前领域的 lambda；热切换后无需重新注册。
cq_store.set_fingerprint_provider(
    lambda: cq_store.ontology_fingerprint(current_engine())
)


_SYNCED_VERSION = -1


def _sync_runtime(force: bool = False) -> None:
    """把模块级镜像与请求快照对齐到 DOMAINS 的当前领域。

    三级判据：
      1. 版本变了（activate / reload / use_engine）→ 从 DOMAINS 建快照；
      2. 版本没变但调用方替换过镜像（测试 monkeypatch `M.ENGINE`）→ 以镜像
         为准重建快照；
      3. 两者都没变 → 保持现有快照。
    """
    global ENGINE, ADAPTER, DOMAIN_NAME, ENGINE_LOADED_AT, _SYNCED_VERSION
    if force or _SYNCED_VERSION != DOMAINS.version:
        view = DOMAINS.snapshot()
        ENGINE = view.engine
        ADAPTER = view.adapter
        DOMAIN_NAME = view.name
        ENGINE_LOADED_AT = view.loaded_at
        _SYNCED_VERSION = view.version
        _RUNTIME.set(_snapshot_from_view(view))
        return
    snap = _RUNTIME.get()
    if snap is None or snap.engine is not ENGINE or snap.adapter is not ADAPTER:
        view = DOMAINS.snapshot()
        _RUNTIME.set(_RuntimeSnapshot(
            engine=ENGINE,
            adapter=ADAPTER,
            domain_name=DOMAIN_NAME,
            loaded_at=ENGINE_LOADED_AT,
            domain_mode=view.domain_mode,
            epoch=view.epoch,
            package_dir=getattr(view, "package_dir", None),
        ))


def _runtime_snapshot() -> _RuntimeSnapshot:
    """当前请求的领域快照；无请求上下文时退回模块级镜像（脚本 / 单测直接调用）。"""
    snap = _RUNTIME.get()
    if snap is not None:
        return snap
    return _RuntimeSnapshot(
        engine=ENGINE,
        adapter=ADAPTER,
        domain_name=DOMAIN_NAME,
        loaded_at=ENGINE_LOADED_AT,
        domain_mode=DOMAINS.in_domain_mode(),
        epoch=DOMAINS.epoch,
        package_dir=getattr(DOMAINS.snapshot(), "package_dir", None),
    )


def current_engine():
    return _runtime_snapshot().engine


def current_adapter():
    return _runtime_snapshot().adapter


def current_domain_name() -> str:
    return _runtime_snapshot().domain_name


def current_loaded_at() -> str:
    return _runtime_snapshot().loaded_at


def _in_domain_mode() -> bool:
    """与端点数据同源的模式判据（#550）：不再实时读 DOMAINS。"""
    return _runtime_snapshot().domain_mode


# OpenAPI 分组：既是 /docs 的目录，也是工作台「服务能力」面板的数据源。
# 分组按使用场景而非 HTTP 方法划分——调用方找的是「我要做什么」。
OPENAPI_TAGS = [
    {"name": "系统", "description": "健康检查与运行状态。"},
    {"name": "领域推理", "description": "当前领域包的查询（capabilities/query）与变更（capabilities/apply）能力；导入的本体只声明通用只读能力、旧版通用模式下整体不可用，均返回 400。"},
    {"name": "通用查询", "description": "任意 OWL 本体可用的 SPARQL、类、个体与属性查询。"},
    {"name": "本体管理", "description": "本体加载、编辑、保存、导出、重载与物化。"},
    {"name": "领域管理", "description": "已安装领域清单、L2 重载与 L3 原子切换。"},
    {"name": "资料管理", "description": "领域资料的台账、原始件、转换产物、检索、标签与删除（#622）；写操作仅接受本地回环来源并校验领域 epoch。"},
    {"name": "语义抽取", "description": "语义抽取提示词（可编辑段 / 只读契约段）、原料评分配置与原料人审流转（#623 / #624）；写操作仅接受本地回环来源并校验领域 epoch。"},
    {"name": "协同入口", "description": "人机协同呈现层（#632）：工作台首页状态聚合、智能体名册只读投影与能力卡静态文档（四面同源）；只读、不管理流程、不落任务资产。"},
    {"name": "领域包中心", "description": "领域包中心（#679–#685）：已安装 / 导入本体 / 契约模板 / 审计读取面、DomainProject 协作、安装 / 回滚 / 更新 / 卸载、双 token 与外部来源快照。"},
]

# 业务错误响应：按「会抛的端点」组合，而不是给 30 个装饰器复制粘贴
# 同一段字面量（复制粘贴正是文档与代码分叉的常见来源）。
ERROR_400 = {
    400: {
        "model": ErrorResponse,
        "description": (
            "请求参数不合法、当前为通用模式、领域未声明该能力，"
            "或领域校验失败；detail 给出中文原因。"
        ),
    },
}
ERROR_404 = {
    404: {
        "model": ErrorResponse,
        "description": "目标资源不存在（本体文件缺失或 data/uploads/ 下没有该文件）。",
    },
}
ERROR_408 = {
    408: {
        "model": ErrorResponse,
        "description": "SPARQL 查询超时；detail 为结构化对象（error / kind / limit_ms / hint）。",
    },
}
ERROR_501 = {
    501: {
        "model": ErrorResponse,
        "description": "领域声明了能力，但没有实现对应的契约方法；detail 列出缺失清单。",
    },
}

app = FastAPI(
    title="本体 × 智能体协作 Demo API",
    description=(
        "智能体任务编排本体的推理 API：能力匹配 / 编排 / 冲突检测 / 推导链 + "
        "通用本体查询 + 本体管理。\n\n"
        "本页由 FastAPI 按 OpenAPI 3.1 规范自动生成；工作台「服务能力」面板读取 "
        "`/openapi.json` 渲染同一份文档，并支持在线调用。"
    ),
    # #364：系统版本只认 pyproject.toml（与 git tag 对齐）。这里曾是手工维护的
    # "1.4.0"，与发版号各说各话，OpenAPI 面板因此显示一个不存在的版本。
    version=project_version(),
    openapi_tags=OPENAPI_TAGS,
    # /redoc 是 FastAPI 默认注册的第三个文档入口：纯阅读、依赖 CDN、
    # 对 OpenAPI 3.1 仅基础支持。保留 /docs 与工作台 /api-docs 两个入口。
    redoc_url=None,
    swagger_ui_parameters={
        # Swagger UI 的请求体默认停在「Example Value」标签页——那里只有示例
        # JSON，逐字段说明藏在「Schema」标签页里，很容易被当成「没有说明」。
        # 这里把模型/Schema 的默认渲染切到 model，并在下面的
        # _describe_request_bodies 里把字段说明提升到请求体描述上，
        # 展开端点即可看到，不再依赖用户主动切标签页。
        "defaultModelRendering": "model",
        "defaultModelsExpandDepth": 2,
        "defaultModelExpandDepth": 2,
        "displayRequestDuration": True,
    },
)


@app.exception_handler(NameResolutionError)
async def _name_resolution_error(request, exc: NameResolutionError):
    """短名解析失败统一转 400（#120）：不能与「查询结果为空」混为一谈。"""
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.exception_handler(cq_store.SeedFormatError)
async def _seed_format_error(request, exc: cq_store.SeedFormatError):
    """领域包种子格式非法 → 422 + 可操作文案（#275）：不 500、也不静默降级。"""
    return JSONResponse(status_code=422, content={"detail": str(exc)})


@app.exception_handler(cq_store.ReviewPendingError)
async def _review_pending_error(request, exc: cq_store.ReviewPendingError):
    """必审未过 → 400 + 结构化 detail（#285）：前端按 code 定向提示。"""
    return JSONResponse(status_code=400, content={"detail": exc.payload()})


APP_DIST = Path(__file__).resolve().parent.parent / "frontend" / "app" / "dist"
UPLOAD_DIR = Path(__file__).resolve().parent.parent / "data" / "uploads"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

# 本体写盘前备份（#108）：backups/<timestamp>/<原文件名>，只留最近 BACKUP_KEEP 份。
# backups/ 里还有 domains/（领域包安装备份）等非时间戳目录，清理时只认时间戳。
BACKUP_DIR = Path(__file__).resolve().parent.parent / "backups"
BACKUP_KEEP = 10
_BACKUP_STAMP = re.compile(r"^\d{8}-\d{6}-\d{6}(?:-\d+)?$")


def _prune_ontology_backups(keep: int | None = None) -> None:
    """只保留最近 keep 份时间戳备份目录（名字即时间，字典序=时间序）。"""
    keep = BACKUP_KEEP if keep is None else keep
    if keep <= 0 or not BACKUP_DIR.is_dir():
        return
    stamps = sorted(
        p.name for p in BACKUP_DIR.iterdir()
        if p.is_dir() and _BACKUP_STAMP.match(p.name)
    )
    for name in stamps[:-keep]:
        shutil.rmtree(BACKUP_DIR / name, ignore_errors=True)


def _backup_ontology(target: Path) -> Path | None:
    """写盘前把目标文件复制到 backups/<timestamp>/；文件不存在则无需备份。"""
    if not target.is_file():
        return None
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    dest_dir = BACKUP_DIR / stamp
    suffix = 1
    while dest_dir.exists():       # 同一微秒内多次保存：加序号，别覆盖上一份
        suffix += 1
        dest_dir = BACKUP_DIR / f"{stamp}-{suffix}"
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / target.name
    shutil.copy2(target, dest)
    _prune_ontology_backups()
    return dest


def _write_ontology_file(target: Path, content: str) -> None:
    """同目录临时文件 + os.replace 原子落盘：写一半崩了不会留下半个本体。"""
    tmp = target.with_name(f".{target.name}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        tmp.write_bytes(content.encode("utf-8"))
        os.replace(tmp, target)
    except OSError:
        tmp.unlink(missing_ok=True)
        raise


def _schema_type_label(prop: dict) -> str:
    """取一个人类可读的类型名；可空字段是 anyOf[原类型, null]，取非 null 那个。"""
    if prop.get("type"):
        return str(prop["type"])
    for variant in prop.get("anyOf", []):
        kind = variant.get("type")
        if kind and kind != "null":
            return str(kind)
    return ""


def _describe_request_bodies(spec: dict) -> None:
    """把字段说明提升到请求体描述上，展开端点即可看到。

    FastAPI 已经把每个 Pydantic 字段的 description 写进
    `components.schemas`，但 Swagger UI 的请求体默认停在「Example Value」
    标签页——那里只有示例 JSON，逐字段说明要手动切到「Schema」才看得到，
    很容易被当成「参数没有说明」。这里从同一份 schema 生成请求体级别的
    描述（字段名 + 类型 + 说明），不必依赖渲染器的默认标签页。

    纯展示层增强：只补 `requestBody.description`，不改校验行为。
    """
    schemas = spec.get("components", {}).get("schemas", {})
    for item in spec.get("paths", {}).values():
        for op in item.values():
            if not isinstance(op, dict):
                continue
            body = op.get("requestBody")
            if not body or body.get("description"):
                continue
            lines: list[str] = []
            for media in body.get("content", {}).values():
                schema = media.get("schema", {})
                if "$ref" in schema:
                    schema = schemas.get(schema["$ref"].rsplit("/", 1)[-1], {})
                for name, prop in schema.get("properties", {}).items():
                    desc = prop.get("description")
                    if not desc:
                        continue
                    kind = _schema_type_label(prop)
                    lines.append(f"- `{name}`" + (f"（{kind}）" if kind else "") + f"：{desc}")
            if lines:
                body["description"] = "**请求体字段**\n\n" + "\n".join(lines)


_build_openapi = app.openapi


_BINARY_DOMAIN_CENTER_PATHS = {
    "/api/authoring/templates/{template_name}",
    "/api/domains/{name}/export",
    "/api/domains/{name}/export-bundle",
    "/api/ontology/workspaces/{workspace_id}/source",
    "/api/ontology/workspaces/{workspace_id}/export-bundle",
}


def _enrich_domain_center_docs(spec: dict) -> None:
    """#679–#685：领域包中心路由补齐文档契约（说明 / 参数说明 / 成功响应 schema）。"""
    schemas = spec.setdefault("components", {}).setdefault("schemas", {})
    if "OpenEnvelope" not in schemas:
        schemas["OpenEnvelope"] = {
            "type": "object",
            "description": "通用 JSON 响应信封（字段由具体端点定义）。",
            "additionalProperties": True,
        }
    for path, item in spec.get("paths", {}).items():
        for method, op in item.items():
            if not isinstance(op, dict) or "领域包中心" not in (op.get("tags") or []):
                continue
            if not op.get("description"):
                op["description"] = str(op.get("summary") or f"{method.upper()} {path}")
            for param in op.get("parameters") or []:
                if not param.get("description"):
                    param["description"] = f"参数 {param.get('name')}（{op.get('summary') or path}）"
            responses = op.setdefault("responses", {})
            success = responses.get("200")
            if not isinstance(success, dict):
                success = {}
                responses["200"] = success
            if not success.get("description") or success.get("description") == "Successful Response":
                success["description"] = f"{op.get('summary') or path}：成功返回。"
            content = success.setdefault("content", {})
            if path in _BINARY_DOMAIN_CENTER_PATHS:
                content.clear()
                content["application/zip" if "export" in path or "templates" in path else "application/octet-stream"] = {
                    "schema": {"type": "string", "format": "binary"},
                }
            else:
                if not any(media.get("schema") for media in content.values()):
                    content["application/json"] = {
                        "schema": {"$ref": "#/components/schemas/OpenEnvelope"},
                    }
            # 请求体 / 参数描述兜底（Form / UploadFile 等）
            for field in ("400", "401", "403", "404", "409"):
                responses.setdefault(field, {"description": "鉴权 / 参数 / 状态错误，detail 给出中文原因。"})


def _openapi_with_field_docs() -> dict:
    spec = _build_openapi()
    _enrich_domain_center_docs(spec)
    _describe_request_bodies(spec)
    return spec


app.openapi = _openapi_with_field_docs


@app.middleware("http")
async def _domain_sync_middleware(request, call_next):
    """每个请求进入时锁定本请求的领域快照（#550）。

    快照存进 ContextVar 后，请求体内再发生领域切换也不会改变本请求看到的
    引擎 / 适配器；并发请求各自的快照互不覆盖。放在中间件而不是每个端点里，
    是因为"忘记刷新"这种漏改不会有测试报错，只会表现为跨领域数据。
    """
    _sync_runtime()
    token = _RUNTIME.set(_runtime_snapshot())
    try:
        return await call_next(request)
    finally:
        _RUNTIME.reset(token)


@app.exception_handler(AuthError)
async def _auth_error_handler(request, exc: AuthError):
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": {"code": exc.code, "message": exc.detail}},
    )


@app.exception_handler(StoreError)
async def _domain_center_error_handler(request, exc: StoreError):
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": {"code": exc.code, "message": exc.detail}},
    )


@app.middleware("http")
async def _auth_middleware(request, call_next):
    """#681 双 token 权限矩阵：解析 principal、拦截 401/403 并写审计。"""
    try:
        request.state.principal = domain_auth.enforce_request_policy(request)
    except AuthError as exc:
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": {"code": exc.code, "message": exc.detail}},
        )
    return await call_next(request)


CQ_API_PREFIX = "/api/domains/current/cq/"


def _record_cq_api_call(path: str, status: int, duration_ms: float) -> None:
    """CQ 接口调用埋点（#247）：成功记 cq_api_call，失败再记 cq_api_error。

    只落盘、不改响应；任何异常都吞掉——观测不能拖垮业务接口。分母只数
    cq_api_call，避免「错误事件自己进了分母」把报错率稀释。
    """
    try:
        ontology_id, _ = _cq_identity()
        payload = {
            "endpoint": path,
            "status": status,
            "ok": status < 400,
            "duration_ms": round(duration_ms, 1),
        }
        cq_store.record_metric(ontology_id, "cq_api_call", payload)
        if status >= 400:
            cq_store.record_metric(ontology_id, "cq_api_error", {
                "endpoint": path,
                "status": status,
                "error_code": f"http_{status}",
            })
    except Exception:  # noqa: BLE001 —— 观测失败不影响接口
        return


@app.middleware("http")
async def _cq_telemetry_middleware(request, call_next):
    """CQ 接口调用 / 失败埋点（#247）；只覆盖 `/cq/` 前缀。"""
    path = request.url.path
    if not path.startswith(CQ_API_PREFIX):
        return await call_next(request)
    started = time.perf_counter()
    status = 500
    try:
        response = await call_next(request)
        status = response.status_code
        return response
    finally:
        _record_cq_api_call(path, status, (time.perf_counter() - started) * 1000)


@app.middleware("http")
async def _no_cache_docs_middleware(request, call_next):
    """文档类响应禁止浏览器缓存。

    `/openapi.json` 没有 ETag / Last-Modified，浏览器会按启发式规则缓存，
    结果后端补了字段说明、前端刷新却还是旧规范（Swagger UI 看起来像
    「参数没有说明」）。文档本来就是随代码变化的，直接 no-store 最省事。
    """
    response = await call_next(request)
    if request.url.path in {"/openapi.json", "/docs", "/api-docs"}:
        response.headers["Cache-Control"] = "no-store"
    return response


def _uri(name: str):
    if not name:
        raise HTTPException(status_code=400, detail="个体短名不能为空")
    return current_engine().NS[name]


def _require_default_ontology():
    """领域推理端点守卫：通用模式下（引擎不属于当前领域）领域端点不可用。

    判据是**引擎实例同一性**而非路径相等（P2-3）：路径相同而实例不同，
    说明本体被覆盖重写过、适配器还指着旧图；反过来路径不同（如另存后
    又切回）也不该误判。实例同一性能同时覆盖这两种情形。
    """
    if not _in_domain_mode():
        raise HTTPException(
            status_code=400,
            detail="当前为通用模式（已加载自定义本体），领域推理仅默认本体可用；"
                   "图谱/物化/SPARQL 等通用能力不受影响。"
                   "可切换领域（POST /api/domains/{name}/activate）回到领域模式。",
        )


def _require_capability(capability: str, hint: str | None = None):
    """领域端点门禁（P0-0）：适配器契约缺失返 501，能力未声明返 400。

    `hint` 只用于 400（能力未声明）：告诉调用方下一步能做什么，而不是让
    「未声明能力」成为死胡同（#403 的 create 端点即需要它）。

    契约见 reasoner/protocol.py。此前的行为是直接调用方法——
    领域漏实现时抛 AttributeError → 500，错误信息对集成方毫无指引。

    判据用 `undeclared_missing` 而不是 `missing_methods`（P2 修正）：
    后者按全量契约方法检查，会让"只声明 graph_export 的最小领域"在调
    某个未声明的能力时拿到 501（契约破损）——但它明明在 CAPABILITIES 里
    说过不提供，该给的是 400（未声明）。501 只在"声明了却没实现"时给。
    """
    # 错误文案用对外展示名（导入的本体），不把内部标识 imported 抛给调用方
    display = getattr(DOMAINS.current(), "display_name", None) or getattr(current_adapter(), "NAME", "?")
    missing = undeclared_missing(current_adapter())
    if capability in missing:
        raise HTTPException(
            status_code=501,
            detail=f"当前领域「{display}」未实现契约方法 "
                   f"{capability}；缺失清单：{', '.join(missing)}",
        )
    if not supports(current_adapter(), capability):
        detail = f"当前领域「{display}」未声明能力 {capability}"
        if hint:
            detail = f"{detail}；{hint}"
        raise HTTPException(status_code=400, detail=detail)


def _require_method(method: str):
    """A-box 操作门禁：领域未实现该方法时返 501，而不是 AttributeError → 500。

    为什么**不**复用 `_require_capability()`：后者会查领域 `CAPABILITIES`
    声明，而 A-box 方法不都是契约方法，现有领域也未必声明这些名字——套用
    会把端点对所有领域变成 400。这里只做方法存在性检查：服务端能力不足
    （该领域没有实现）→ 501，与契约缺失同一语义，而不是客户端参数错误。
    """
    if not callable(getattr(current_adapter(), method, None)):
        raise HTTPException(
            status_code=501,
            detail=f"当前领域「{getattr(current_adapter(), 'NAME', '?')}」未实现 A-box 方法 "
                   f"{method}；该端点仅对提供此方法的领域可用。",
        )


def _frontend_index():
    # 优先返回新前端（frontend/app/dist，Vite 构建产物）；
    # 未构建时给出明确提示，避免「静默回退旧页 → 误以为仍停在 demo 页」的误解。
    if APP_DIST.exists() and (APP_DIST / "index.html").exists():
        # index.html 引用的是带内容哈希的 /assets/*：重新构建后旧文件名会消失。
        # 浏览器若继续用缓存的旧 index.html，就会请求到 404 的旧哈希 → 整页空白。
        # no-cache 让浏览器每次先用 ETag/Last-Modified 校验，而不是直接复用。
        return FileResponse(
            str(APP_DIST / "index.html"),
            headers={"Cache-Control": "no-cache"},
        )
    return {
        "message": "工作台前端未构建：请先运行 cd frontend/app && npm install && npm run build，然后刷新页面",
        "hint": "API 已运行；前端构建完成后无需重启服务，直接刷新即可加载 /assets/*",
    }


@app.get("/", include_in_schema=False)
def index():
    return _frontend_index()


@app.get("/api-docs", include_in_schema=False)
def api_docs():
    """独立 OpenAPI 文档页：复用 SPA 入口，由前端按 pathname 渲染文档组件。

    与 `/docs`（Swagger UI）并存：`/api-docs` 是工作台自己的在线文档页，
    支持分组、在线调用和复制 curl；`/docs` 保留给习惯 Swagger UI 的调试者。
    """
    return _frontend_index()


def _baseline_hash() -> str:
    """本体基线（核心 .owl + extensions/ 全部文件）内容哈希——两端一致性判据。"""
    files = [DOMAINS.current().onto_path]
    if current_engine().extensions_dir and os.path.isdir(current_engine().extensions_dir):
        files += [os.path.join(current_engine().extensions_dir, f)
                  for f in sorted(os.listdir(current_engine().extensions_dir))]
    h = hashlib.sha256()
    for f in files:
        with open(f, "rb") as fh:
            h.update(fh.read())
    return h.hexdigest()


def _ontology_version() -> str:
    """本体版本：与 MCP `mcp_status` 共用同一解析（#450）。

    #567：带上当前领域名，优先读该领域包内的发布账本，而不是根系统索引。
    """
    handle = DOMAINS.current()
    return ontology_version(current_engine().g, handle.onto_path, domain=handle.name)


def _count(method: str) -> int:
    """领域可选统计：领域没有这个方法时给 0，而不是让 /api/health 500。

    health 是运维探针，切换领域后它必须还能查。agents() / tasks() 是
    agent_task 的领域方法而非契约方法，只声明 graph_export 的最小领域
    没有它们——这不是错误，是"该领域没有这类个体"。
    """
    fn = getattr(current_adapter(), method, None)
    if not callable(fn):
        return 0
    try:
        return len(fn())
    except Exception:  # noqa: BLE001 —— 探针端点不因某个统计失败而整体失败
        return 0


def _class_count(field: str) -> int:
    """按语义配置统计某类个体；领域未配置该类时为 0。"""
    c = getattr(current_adapter(), "c", None)
    name = getattr(c, field, None)
    if not name:
        return 0
    try:
        return len(current_adapter().engine.individuals_of(name))
    except Exception:  # noqa: BLE001
        return 0


@app.get(
    "/api/health",
    tags=["系统"],
    summary="健康检查",
    responses={
        200: {
            "model": HealthResponse,
            "description": (
                "服务状态、系统版本 / 本体版本、脏标记、当前领域与契约探针"
                "（含 contract.query_kinds / contract.apply_kinds 可用能力）。"
            ),
        },
    },
)
def health():
    """返回服务状态、系统版本 / 本体版本、脏标记、当前领域与契约探针。

    给调用方：`system_version` 是发版号（与 git tag / pyproject.toml 对齐），
    `ontology_version` 才是本体自身的版本；回归记录的「版本」字段请用前者（#364）。
    另外，`contract.query_kinds` 是 `POST /api/domains/current/capabilities/query`
    当前可用只读能力的权威清单，`contract.apply_kinds` 对应
    `POST /api/domains/current/capabilities/apply`；两者都按领域 `CAPABILITIES` 过滤过。
    `counts` 与顶层 agents / tasks / assignments 是领域可选统计，领域没有
    这些方法时为 0，而不是报错。
    """
    # 顶层保留 v1.x 的 agents/tasks/assignments 字段（既有调用方兼容）；
    # 新增 REQ-03 字段：version / loaded_at / dirty / pending_changes / changelog / counts
    # rules：激活时规则层（rules/*.ttl）的执行报告（领域处理快照的 rules_report）。
    # 领域无规则文件时为 None。哪个文件坏、什么错、是否触顶都从这里能看到。
    rules = getattr(DOMAINS.current(), "rules_report", None)
    domain_info = DOMAINS.info()
    return {
        "status": "ok",
        "ontology": os.path.basename(current_engine().onto_path),
        # #364：系统版本（发版号，与 git tag / pyproject.toml 一致）与本体版本
        # 分开报。此前 health.version 其实是本体版本，回归记录抄错后无法跨版本比较。
        "system_version": project_version(),
        "ontology_version": _ontology_version(),
        "loaded_at": current_loaded_at(),
        # #549 / #552：正在跑的是哪一版（加载时哈希 + epoch），以及运行态副本
        # 是否仍与安装记录一致。drift=None 表示没有安装记录，不是"一致"。
        "content_hash": domain_info.get("content_hash"),
        "epoch": domain_info.get("epoch"),
        "drift": domain_info.get("drift"),
        "checksum": domain_info.get("checksum"),
        "actual_checksum": domain_info.get("actual_checksum"),
        "reasoner": getattr(current_adapter(), "REASONER_SUMMARY", None) or "OWL 2 RL (owlrl)",
        "domain": current_adapter().NAME,
        # P0-0 契约探针：空列表 = 适配器实现了全部框架要求的方法
        "contract": {
            "missing": undeclared_missing(current_adapter()),
            "declared": list(getattr(current_adapter(), "CAPABILITIES", []) or []) or None,
            # 声明了却没有落点的能力（加载器本该拒绝；这里再暴露一次，
            # 便于排查运行期手动换上的适配器）
            "dangling": dangling_capabilities(current_adapter()),
            # 实际可从 POST /api/domains/current/capabilities/query 触达的只读能力：
            # 框架内置 ∪ 领域 QUERY_HANDLERS，再按领域声明过滤。
            "query_kinds": sorted(k for k in _query_kinds(current_adapter()) if supports(current_adapter(), k)),
            # 实际可从 POST /api/domains/current/capabilities/apply 触达的变更能力：
            # 框架内置 ∪ 领域 APPLY_HANDLERS，再按领域声明过滤。
            "apply_kinds": sorted(k for k in _apply_kinds(current_adapter()) if supports(current_adapter(), k)),
            # 实体创建：schema 的类 + 字段名清单。完整形状看
            # GET /api/domains/current/entities/schema（这里只做"有没有、有哪些字段"的快照）
            "entity_schema": _schema_summary(current_adapter()),
        },
        "dirty": current_adapter().change_count > 0,
        "pending_changes": current_adapter().change_count,
        "changelog": current_adapter().changelog[-5:],
        "agents": _count("agents"),
        "tasks": _count("tasks"),
        "assignments": len(getattr(current_adapter(), "assignments", None) or {}),
        "counts": {
            "agents": _count("agents"),
            "tasks": _count("tasks"),
            "capabilities": _class_count("capability_class"),
            "constraints": _class_count("constraint_class"),
            "assignments": len(getattr(current_adapter(), "assignments", None) or {}),
            "inferred_triples": current_engine().triple_accounting()["inferred"],
        },
        "rules": rules,
        # #733：运行开关的当前状态。只报状态、不报值——令牌明文、路径白名单、
        # 绝对路径都不进响应。team_p1_enabled 直接取 team_p1_enabled()，
        # 与团队视图同一读面，避免两处判断漂移。
        "runtime_flags": {
            "team_p1_enabled": domain_team.team_p1_enabled(),
            "remote_mode": domain_auth.remote_mode(),
            "admin_token_configured": bool(domain_auth.admin_token()),
            "auth_mode": domain_auth.auth_mode(),
        },
    }


@app.get(
    "/api/domains/current/ontology",
    tags=["领域推理"],
    summary="领域图谱结构",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": (
                "图谱结构（classes / individuals / edges）；分组与额外字段由"
                "当前领域的 graph_export 决定，不在此冻结。"
            ),
        },
        **ERROR_400,
        **ERROR_501,
    },
)
def ontology():
    """当前领域的图谱结构（类 / 个体 / 边），供图谱渲染。

    给调用方：`inferred` 标识该边/节点来自推理而非断言；分组与额外字段由
    领域的 graph_export 决定。通用模式下本端点返回 400，改用
    `GET /api/ontology/materialized`。
    """
    _require_default_ontology()
    _require_capability("graph_export")
    return current_adapter().graph_export()


@app.get(
    "/api/domains/current/ontology/graph-groups",
    tags=["领域推理"],
    summary="图谱分组",
    responses={
        200: {
            "model": GraphGroupsResponse,
            "description": (
                "当前领域的分组 → 该组（含子类）个体短名列表；"
                "分组由领域 graph_groups 声明，未声明时为空对象。"
            ),
        },
        **ERROR_400,
        **ERROR_501,
    },
)
def ontology_graph_groups():
    """当前领域声明的图谱分组：group → 该类（含子类）的个体短名。

    前端据此给节点上色、渲染图例。为什么单独一个端点而不塞进
    `/api/ontology/materialized`：后者是**引擎**的通用产物（断言图 / 推理图），
    对任意 .owl 都成立；分组是**领域**的展示约定，只有装配了适配器才存在。
    把领域信息混进通用产物，等于让通用端点依赖领域——正是这轮改造在拆的东西。

    未声明 `graph_groups` 时返回空列表而不是 400：分组是可选的，没有它
    前端回落到按 类/个体 上色，图照样画得出来。
    """
    _require_default_ontology()
    _require_capability("graph_export")
    return {"groups": graph_group_members(current_adapter())}


# 能力表按副作用拆成两张（读写分离）。
#
# 旧版只有一张推理能力表：同一个 URL、同样的 POST，只靠请求体里的 `type`
# 换一个值，行为就从"读图"变成"改图甚至落盘"。调用方从外面分不出两者，
# 重试策略、缓存、权限、审计全都无从下手。拆成两张之后，"读端点永不改图"
# 成为可验证的硬约束，而不是靠约定。
#
# #497 起两张表默认**为空**：框架不再内置任何领域动作（能力匹配 / 编排 /
# 分配已下沉到领域包）。领域通过 `QUERY_HANDLERS` / `APPLY_HANDLERS` 注册
# 自己的动作，运行时分别并入对应表，见 `_query_kinds()` / `_apply_kinds()`。
# 框架只保留与本体无关的通用查询端点（SPARQL / 类 / 个体等）。
QUERY_KINDS: dict = {}
APPLY_KINDS: dict = {}

QUERY_ENDPOINT = "POST /api/domains/current/capabilities/query"
APPLY_ENDPOINT = "POST /api/domains/current/capabilities/apply"

# 示例题可以引用的框架级通用只读端点（#109）。它们不属于领域 CAPABILITIES——
# SDK 的 guide 契约明确允许题库引用 query_sparql 这类内置查询工具；但「引用」
# 不等于「可页内试跑」，这里登记能力名 → 端点路径，_guide_examples 据此把题目
# 判为可跑，前端按 endpoint 派发、请求体就是题目的 params 原样
# （字段形状见 api/schemas.py 的 SparqlRequest / IndividualsRequest 等）。
GUIDE_GENERIC_ENDPOINTS = {
    "query_sparql": "/api/query",
    "individuals": "/api/individuals",
    "types_of": "/api/types",
    "property_values": "/api/property",
    # #119 §7.6：此前漏登记「类层次」与「重新推理」，导入的本体生成的
    # 看结构 / 看推理题因此没有可派发端点。
    "classes": "/api/classes",
    "infer": "/api/infer",
    # 查依据是 GET + 查询串；值里带方法，_guide_examples 原样使用。
    "proof": "GET /api/ontology/proof",
}


def _origin(capability: str) -> str:
    """能力来源：`framework`（系统自带）/ `domain`（当前领域包声明，#521）。

    只认框架自己的表——`GUIDE_GENERIC_ENDPOINTS` ∪ 框架内置 `QUERY_KINDS` /
    `APPLY_KINDS`；不看合并后的 `_query_kinds()` / `_apply_kinds()`，那两张表含
    领域处理器注册的动作（如 `orchestrate`），按表判定会把领域能力误读成框架。

    判据是能力名归属，不由「包有没有写 note」决定：包给 `query_sparql` 补了
    说明也仍是框架能力。
    """
    if (
        capability in GUIDE_GENERIC_ENDPOINTS
        or capability in QUERY_KINDS
        or capability in APPLY_KINDS
    ):
        return "framework"
    return "domain"


def _query_kinds(adapter) -> dict:
    """当前适配器可用的只读能力表：框架内置（默认空）∪ 领域 `QUERY_HANDLERS`。

    领域处理器不能覆盖框架内置键——同名时以内置为准。框架内置表保留给
    与领域无关的引擎能力；领域动作（能力匹配 / 编排等）全部由领域注册。
    """
    table = dict(QUERY_KINDS)
    for kind, handler in query_handlers(adapter).items():
        table.setdefault(kind, handler)
    return table


def _apply_kinds(adapter) -> dict:
    """当前适配器可用的变更能力表：框架内置（默认空）∪ 领域 `APPLY_HANDLERS`。"""
    table = dict(APPLY_KINDS)
    for kind, handler in apply_handlers(adapter).items():
        table.setdefault(kind, handler)
    return table


def _resolve_capability(kind: str, table: dict, endpoint: str,
                        other_table: dict, other_endpoint: str,
                        other_label: str):
    """在本端能力表里取处理器；传到另一端的能力名要明确指路。

    跨端点调用只回"不支持"等于让调用方猜。只读能力传给变更端点时，
    真正的问题是"读能力走错了门"，不是"这个名字不认识"。
    """
    handler = table.get(kind)
    if handler is not None:
        return handler
    if kind in other_table:
        raise HTTPException(
            status_code=400,
            detail=f"{kind} 是{other_label}，请改用 {other_endpoint}",
        )
    declared = set(getattr(current_adapter(), "CAPABILITIES", None) or ())
    supported = sorted(set(table) & declared)
    raise HTTPException(
        status_code=400,
        detail=(
            f"不支持的能力名: {kind}；{endpoint} 当前可用："
            f"{supported or '（无）'}"
        ),
    )


def _run_capability(req, table: dict, endpoint: str, other_table: dict,
                    other_endpoint: str, other_label: str) -> dict:
    """三态门禁 + 分派：未知能力名 400、声明未实现 501、实现未声明 400。"""
    handler = _resolve_capability(
        req.kind, table, endpoint, other_table, other_endpoint, other_label
    )
    _require_capability(req.kind)
    try:
        result = handler(current_adapter(), req)
    except ValueError as exc:
        # 领域处理器的参数校验失败属于**客户端**错误。不让它冒成 500：
        # 领域包不该为了给个正确的状态码去 import FastAPI。
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    # #558：领域工具调用留痕（旁路，默认关闭）。REST 能力与 MCP 工具分开标注
    # channel，回放时能说清这条调用来自哪一侧；写盘失败不影响响应。
    try:
        from domains import trace as domain_trace

        domain_trace.record(
            DOMAINS.current().name, req.kind, req.params, result, channel="rest",
        )
    except Exception:  # noqa: BLE001 —— 留痕永远不能影响业务响应
        pass
    return result


def _schema_summary(adapter) -> dict | None:
    """实体 schema 的一句话摘要（health 用）；无声明或声明坏了都返回 None。

    health 是运维探针：schema 写错已经在加载期被拒，这里只可能碰上运行期
    手动换上的适配器，不能让探针本身因为一条坏 schema 变成 500。
    """
    raw = entity_schema(adapter)
    if raw is None:
        return None
    try:
        schema = validate_entity_schema(raw)
    except ValueError:
        return None
    return {
        "class": schema["class"],
        "fields": [f["name"] for f in schema["fields"]],
    }


# ---------------------------------------------------------------- 当前领域使用说明
#
# `GET /api/domains/current/guide` 是"当前这个包提供了什么"的**唯一真源**：
# 声明（guide.json）、实测（当前领域句柄）、对账（框架算）一次返回。
# 前端不读包内文件、不拼 `/api/health` 等多个端点、不硬编码领域文案；
# 换包成功后重拉一次，六问整体跟着换。
#
# 只读契约：不写盘、不触发推理、可安全重试。通用模式下同样返回——
# 说明仍在，能力整组由前端按 `mode` 标为不可用。


def _declared_capabilities(adapter) -> list[str]:
    """领域声明的能力清单；未声明 CAPABILITIES 时视为全量契约方法。"""
    declared = getattr(adapter, "CAPABILITIES", None)
    if declared is None:
        return list(REQUIRED_METHODS)
    return list(declared)


def _runtime_counts(engine) -> dict:
    """通用计数：不出现任何领域词汇（agents / tasks 这类统计留在 health）。

    #121 R1：推理新增必须与 `runtime.inference.total` 同源。此前这里用
    `len(g) - len(raw)`（减法），而 breakdown 用 `set(g) - set(raw)`（差集）；
    BNode 被重新标识时 raw 不是 g 的子集，两个数会差出几十条，同屏自相矛盾。
    #121 R2：类计数复用 `classes()` 的口径（排除 owl:Nothing），否则会
    比 `/api/classes` 多 1。
    #130 R3：owl:Thing 是类树的兜底根，不是用户写的业务类。`classes()` 保留
    它（前端类树需要根），而示例题 IMP-01 的「共 N 个类」不含它；统计卡若只
    给总数，同一页会出现 4 与 3 两个都对却互相矛盾的数字。业务类单列。
    """
    classes = engine.classes()
    accounting = engine.triple_accounting()
    return {
        "triples": accounting["triples"],
        "asserted": accounting["declared_file"],
        "asserted_loaded": accounting["asserted_loaded"],
        "asserted_in_graph": accounting["asserted_in_graph"],
        "inferred": accounting["inferred"],
        "classes": len(classes),
        "business_classes": sum(1 for item in classes if item["name"] != "Thing"),
        # #121：口径只有一份（引擎），/api/infer、说明页与示例题报同一个数。
        "individuals": engine.individual_count(),
    }


def _runtime_individuals(engine) -> list[str]:
    """当前图里的个体短名（示例题参数下拉的真实候选值）。"""
    return engine.individual_names()


def _ontology_basename(engine, handle) -> str:
    """当前对外服务的本体文件名（通用模式下是上传 / 保存的那一份）。"""
    return os.path.basename(getattr(engine, "onto_path", None) or handle.onto_path)


def _ontology_health(engine, examples: list[dict]) -> dict:
    """本体体检（#129）：实现见 `reasoner.health`。

    说明页与 MCP 建议上下文（#392）必须拿到同一份三数，判定逻辑因此归到
    引擎层；这里保留这个名字，历史调用点与测试不用改。
    """
    from reasoner.health import ontology_health

    return ontology_health(engine, examples)


def _rules_summary(report: dict | None) -> dict | None:
    """规则执行报告的使用视角摘要：不暴露包内绝对路径。"""
    if not report:
        return None
    files = []
    for item in report.get("files", []) or []:
        path = item.get("file")
        files.append({
            "file": os.path.basename(str(path)) if path else "?",
            # #534：业务语义 / 派生样例 / 可复制查询一并透出，界面不再只有文件名。
            "label": item.get("label") or "",
            "comment": item.get("comment") or "",
            "rule_count": item.get("rule_count", len(item.get("rules") or [])),
            "derived": item.get("derived_new"),
            "derived_triples": item.get("derived_triples") or [],
            "derived_truncated": bool(item.get("derived_truncated")),
            "sample_query": item.get("sample_query"),
            "error": item.get("error"),
        })
    return {
        "ok": report.get("ok"),
        "total_derived": report.get("total_derived"),
        "exceeded_iterations": report.get("exceeded_iterations"),
        "elapsed_ms": report.get("elapsed_ms"),
        "materialize_ms": report.get("materialize_ms"),
        "files": files,
        "note": report.get("note"),
    }


# #536：白名单的生效 / 不生效通道是框架属性，不随领域变化。
POLICY_CHANNELS = ("MCP 语义白名单工具",)
POLICY_NOT_APPLIED = ("REST /api/query", "界面 SPARQL 面板")

_POLICY_MODULE = None


def _mcp_policy_module():
    """按文件路径加载 `mcp/policy.py`（仓库的 mcp/ 与 pip 的 mcp SDK 同名）。"""
    global _POLICY_MODULE
    if _POLICY_MODULE is None:
        path = Path(__file__).resolve().parents[1] / "mcp" / "policy.py"
        spec = importlib.util.spec_from_file_location("_api_mcp_policy", path)
        if spec is None or spec.loader is None:
            raise ImportError(f"无法加载语义白名单模块：{path}")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _POLICY_MODULE = module
    return _POLICY_MODULE


def _gates_summary(handle) -> dict:
    """#536 / #542：06 问「系统实测」的闸门行。

    四道闸门都已接通，所以三组由**当前运行态**派生，而不是写在展示层：

    - `verified`：资产齐备，写入预检会真正执行（G1/G2 始终可执行）；
    - `skipped`：缺资产（如没有 `gates_smoke.json` / `shapes/*.ttl`）或导入态，
      理由与预检的 skipped 文案同源；
    - `closed`：`pipeline/gates.json` 里关掉的闸门。

    「跳过」不是「通过」，展示层按组渲染即可，不再拼「第二期接入」。
    """
    from reasoner.pipeline_gate import (
        GATE_LABELS,
        gate_asset_status,
        gate_switches,
    )

    try:
        switches = gate_switches()
    except Exception:  # noqa: BLE001 —— 展示信息不能拖垮整页说明
        switches = {}
    domain = "" if getattr(handle, "is_imported", False) else handle.name
    assets = gate_asset_status(domain)
    verified: list[dict] = []
    skipped: list[dict] = []
    closed: list[dict] = []
    for gate in advice_preflight.CONNECTED_GATES:
        item = {"id": gate, "name": GATE_LABELS.get(gate, gate)}
        if not switches.get(gate, True):
            closed.append({**item, "reason": "已在 pipeline/gates.json 关闭"})
            continue
        reason = assets.get(gate)
        if reason:
            skipped.append({**item, "reason": reason})
        else:
            verified.append({**item, "enabled": True})
    return {"verified": verified, "skipped": skipped, "closed": closed}


def _policy_summary(domain_name: str) -> dict:
    """#536：06 问「系统实测」的白名单行。

    `available=false` 表示本包没有 `access_policy.json`（MCP 出口层直通）；
    策略文件损坏时 `available=false` 并给出 `error`，不让说明页 500。
    """
    summary = {
        "available": False,
        "classes": [],
        "predicates": [],
        "channels": list(POLICY_CHANNELS),
        "not_applied": list(POLICY_NOT_APPLIED),
    }
    try:
        policy = _mcp_policy_module().load_policy(domain_name)
    except Exception:  # noqa: BLE001 —— 坏策略文件只影响这一行
        summary["error"] = "access_policy.json 无法解析，白名单未生效；请检查领域包里的策略文件。"
        return summary
    if policy is not None:
        summary["available"] = True
        summary["classes"] = policy.visible_classes()
        summary["predicates"] = policy.visible_predicates()
    return summary


def _paradigm_check(profile: dict, engine) -> list[dict]:
    """#538：01 问「范式要素对照」的本体名核对（只读，按当前引擎实测）。

    作者在 `ontology_refs` 点名要核的短名；框架只回答「在不在当前图里」，
    不从 `in_ontology` 的自由文本抽名字。四态由后端判定，前端不推断。
    """
    rows = profile.get("paradigm_map") or []
    if not rows:
        return []
    try:
        classes = {item.get("name") for item in engine.classes()}
        predicates = {local(pred) for pred in engine.g.predicates()}
    except Exception:  # noqa: BLE001 —— 通用模式 / 读取异常时不让说明页失败
        return []
    out: list[dict] = []
    for row in rows:
        element = row.get("element") or ""
        if row.get("kind") == "implementation":
            out.append({
                "element": element,
                "kind": "implementation",
                "refs": [],
                "status": "implementation",
            })
            continue
        names = [name for name in row.get("ontology_refs") or [] if name]
        if not names:
            out.append({
                "element": element,
                "kind": "ontology",
                "refs": [],
                "status": "unverifiable",
            })
            continue
        refs: list[dict] = []
        missing: list[str] = []
        for name in names:
            if name in classes:
                refs.append({"name": name, "exists": True, "as": "class"})
            elif name in predicates:
                refs.append({"name": name, "exists": True, "as": "predicate"})
            else:
                refs.append({"name": name, "exists": False, "as": None})
                missing.append(name)
        item = {
            "element": element,
            "kind": "ontology",
            "refs": refs,
            "status": "verified" if not missing else "mismatch",
        }
        if missing:
            item["missing"] = missing
        out.append(item)
    return out


def _simulation_node(value, kind: str, ns):
    """推演改动的取值节点：IRI 短名 / 字面量（尽量沿用原字面量 datatype）。"""
    if kind == "iri":
        text = str(value)
        return URIRef(text if text.startswith(("http://", "https://")) else str(ns) + text)
    if isinstance(value, bool):
        return Literal(value)
    if isinstance(value, int):
        return Literal(value)
    if isinstance(value, float):
        return Literal(value)
    return Literal(str(value))


def _simulation_match(old, value, kind: str, ns) -> bool:
    """remove 编辑的匹配口径：IRI 按短名 / 全名，字面量按文本（布尔忽略大小写）。"""
    if kind == "iri":
        text = str(value)
        target = text if text.startswith(("http://", "https://")) else str(ns) + text
        return isinstance(old, URIRef) and str(old) == target
    return str(old).strip().lower() == str(value).strip().lower()


def _apply_simulation_edits(graph, edits: list[dict], ns) -> None:
    """在断言图**副本**上施加编辑；主体 / 谓词 / 待删三元组不存在即报错。

    失败必须显式：静默 no-op 会让推演给出「看起来合理但错误」的答案。
    """
    for edit in edits:
        if not isinstance(edit["value"], (str, int, float, bool)):
            raise ValueError(f"推演取值必须是字符串 / 数字 / 布尔：{edit['subject']} {edit['predicate']}")
        subject = ns[edit["subject"]]
        predicate = ns[edit["predicate"]]
        if not any(True for _ in graph.triples((subject, RDF.type, None))):
            raise ValueError(f"推演主体不存在或不是个体：{edit['subject']}")
        if not any(True for _ in graph.triples((None, predicate, None))):
            raise ValueError(f"推演谓词不存在：{edit['predicate']}")
        existing = list(graph.objects(subject, predicate))
        op = edit.get("op", "set")
        if op == "set":
            for old in existing:
                graph.remove((subject, predicate, old))
        if op in ("set", "add"):
            # set 用原值 datatype（如 xsd:integer）续写，避免 3 变成裸字面量后
            # SPARQL 数值比较失效——这正是「改动被静默吞掉」的经典来源。
            node = _simulation_node(edit["value"], edit["kind"], ns)
            if isinstance(node, Literal) and isinstance(edit["value"], str):
                for old in existing:
                    if isinstance(old, Literal) and old.datatype is not None:
                        node = Literal(str(edit["value"]), datatype=old.datatype)
                        break
            graph.add((subject, predicate, node))
        else:
            hits = [old for old in existing
                    if _simulation_match(old, edit["value"], edit["kind"], ns)]
            if not hits:
                raise ValueError(
                    f"要删除的断言不存在：{edit['subject']} {edit['predicate']} "
                    f"{edit['value']}"
                )
            for old in hits:
                graph.remove((subject, predicate, old))


def _run_read_capability(engine, adapter, capability: str, params: dict) -> dict:
    """在给定引擎 / 适配器上跑一次只读能力（推演基线与副本共用同一口径）。"""
    if capability == "property_values":
        subject = str(params.get("subject", "") or "")
        prop = str(params.get("property", "") or "")
        if not subject or not prop:
            raise ValueError("能力 property_values 缺少必填参数：params.subject / params.property")
        return {"subject": subject, "property": prop,
                "values": engine.property_values(subject, prop)}
    table = _query_kinds(adapter)
    handler = table.get(capability)
    if handler is None:
        raise ValueError(f"推演不支持该只读能力：{capability}")
    return handler(adapter, CapabilityQueryRequest(kind=capability, params=params))


# 能力槽位的五态（#139）。状态由框架按运行态判定，领域包不得自填：
#   runnable        当前可页内试跑（只读能力或系统自带只读端点）
#   no_example      能力可用，但当前本体内容造不出示例题
#   blocked_generic 通用模式下领域能力整组不可用
#   write_only      变更能力：会改本体，不提供页内试跑
#   not_wired       已声明，但没有注册只读 / 变更处理器（#526：不再猜「仅 MCP」）
CAPABILITY_SLOT_STATES = (
    "runnable", "no_example", "blocked_generic", "write_only", "not_wired",
)


def _slot_step(action: str, label: str, target: str | None = None) -> dict:
    """槽位的下一步：前端按 `action` 渲染，不硬编码端点路径或切包步骤。"""
    step = {"action": action, "label": label}
    if target:
        step["target"] = target
    return step


def _no_example_reason(counts: dict, capability: str | None = None) -> str:
    """能力可用但没有示例题时，指向当前本体的具体事实（#139 §6 / #145）。"""
    if counts.get("individuals", 0) == 0:
        return "这是一份术语层本体，没有业务个体可验证；返回空集是正常结论"
    if capability == "property_values":
        # #145：示例没覆盖到不等于「不能查」——POST /api/property 对字面量同样可用。
        return (
            "示例没有覆盖到这条个体的属性值（字面量属性也可以直接查）；"
            "可用 POST /api/property 查任意个体的任意属性"
        )
    return (
        "当前本体有个体，但缺少这类问题需要的内容"
        "（业务类下没有个体，或焦点个体没有属性关系）"
    )


def _capability_slots(
    notes: dict, declared: list[str], examples: list[dict],
    query_kinds: list[str], apply_kinds: list[str], *,
    domain_mode: bool, counts: dict,
) -> list[dict]:
    """把「领域声明的能力」补成固定槽位视图（#139 R1/R2）。

    槽位全集 = `capability_notes` 的键 ∪ `runtime.declared_capabilities`
    ∪ 示例题引用到的能力名：前两者与题目解耦，题目可按本体内容为 0 道，
    槽位始终在；第三路只为「有题就必须有落点」，否则题目会从 02 区消失。
    状态、原因与下一步同样由框架按运行态算，换任意领域 / 本体都成立。
    #521：每个槽位带 `origin`（framework / domain），前端据此分流说明文案。
    """
    query = set(query_kinds)
    apply = set(apply_kinds)
    by_capability: dict[str, list[dict]] = {}
    for example in examples:
        by_capability.setdefault(example["capability"], []).append(example)

    order = list(notes)
    order += [cap for cap in declared if cap not in notes]
    # 示例题可能引用框架级通用只读能力（例如 query_sparql / property_values），
    # 这些不在领域声明里，但既然有题就必须有落点，否则题目会从 02 区消失。
    order += [cap for cap in by_capability if cap not in order]

    slots: list[dict] = []
    for capability in order:
        items = by_capability.get(capability, [])
        if not domain_mode:
            state = "blocked_generic"
            reason = "当前为通用模式，领域能力整组不可用"
            steps = [
                _slot_step("reload_domain", "重载领域，回到领域包"),
                _slot_step("open_endpoint", "先看可用端点（第 05 问）"),
            ]
        elif capability in query or capability in GUIDE_GENERIC_ENDPOINTS:
            if items:
                state, reason, steps = "runnable", None, []
            else:
                state = "no_example"
                reason = _no_example_reason(counts, capability)
                if capability == "property_values":
                    steps = [
                        _slot_step("open_endpoint", "看 POST /api/property 请求（第 05 问）", "property"),
                        _slot_step("import_ontology", "导入含属性值的本体"),
                    ]
                else:
                    steps = [
                        _slot_step("open_endpoint", "直接调用通用只读端点（第 05 问）"),
                        _slot_step("import_ontology", "导入含业务个体的本体"),
                    ]
        elif capability in apply:
            state = "write_only"
            reason = "该能力会修改本体，不提供页内试跑"
            steps = [
                _slot_step("open_write_flow", "看写入确认流程（第 03 问）"),
                _slot_step("open_endpoint", "看请求参数与示例（第 05 问）"),
            ]
        else:
            # #526：这里能确定的只是「没有注册处理器」，MCP 有没有同名工具
            # 无法靠能力名比对（工具名与能力名不同源）。按事实说「未接入
            # 调用通道」，不猜「仅 MCP」，也不把用户引到查不到答案的 05 问。
            state = "not_wired"
            reason = (
                "该能力已声明，但没有注册只读 / 变更处理器："
                "页内没有可调用的通用端点"
            )
            steps = [_slot_step("open_declaration", "看声明清单（第 03 问）")]

        slots.append({
            "capability": capability,
            # #521：来源是能力名归属，不由「有没有 note」决定；前端据此分流文案。
            "origin": _origin(capability),
            "note": notes.get(capability),
            "state": state,
            "reason": reason,
            "next_steps": steps,
            "examples": items,
        })
    return slots


def _guide_examples(
    profile: dict, query_kinds: list[str], apply_kinds: list[str], *,
    domain_mode: bool,
) -> list[dict]:
    """把声明里的示例题加工成可渲染视图，并由框架判定 `safe`。

    `safe` 只由运行态决定，领域包不得自填（guide.json 写了 safe 会被加载期拒绝）：
      - 通用模式下领域端点整组不可用 → 全部不可试跑；
      - 能力名在只读能力清单里 → 可页内试跑，endpoint 指向纯读端点；
      - 能力名是框架级通用只读端点（query_sparql / individuals / types_of /
        property_values）→ 同样可页内试跑，endpoint 指向通用端点，请求体是
        题目的 params 原样（#109：这些题此前一律「页内不可跑」，约束类判定
        全部点不开）；
      - 只在变更能力清单里 → 不可试跑，reason 说明会改本体；
      - 两边都没有 → 不可试跑，reason 说明当前不可用。
    """
    query = set(query_kinds)
    apply = set(apply_kinds)
    out: list[dict] = []
    for item in profile.get("examples", []):
        capability = item["capability"]
        if not domain_mode:
            safe = False
            reason = "当前为通用模式，领域能力不可用"
            endpoint = None
        elif capability in query:
            safe, reason, endpoint = True, None, QUERY_ENDPOINT
        elif capability in GUIDE_GENERIC_ENDPOINTS:
            safe, reason = True, None
            spec = GUIDE_GENERIC_ENDPOINTS[capability]
            # 映射值可以只写路径（默认 POST），也可以写成 "GET /path"
            # （推导依据这类查询串端点）。前端按 endpoint 的第一个词派发。
            endpoint = spec if " " in spec else f"POST {spec}"
        elif capability in apply:
            safe = False
            reason = "该能力会修改本体，不提供页内试跑"
            endpoint = None
        else:
            safe = False
            reason = "该能力当前不可用（已声明，但没有注册只读 / 变更处理器）"
            endpoint = None
        out.append({
            "id": item["id"],
            "question": item["question"],
            "capability": capability,
            "params": item["params"],
            "answer_hint": item["answer_hint"],
            "via": item["via"],
            "endpoint": endpoint,
            "safe": safe,
            "reason": reason,
            **({"predict": item["predict"]} if "predict" in item else {}),
            **({"group": item["group"]} if "group" in item else {}),
            **({"simulate": item["simulate"]} if "simulate" in item else {}),
        })
    return out


def _domain_display_name(handle) -> str:
    """当前领域的统一展示名：#637 全站只读这一口径。

    优先级：guide.json 顶层 display_name → handle.display_name（模块
    DISPLAY_NAME / 导入态生成名）→ 内部标识 handle.name。读 guide 失败时
    不阻断端点，按后两层回落。
    """
    try:
        guide = handle.guide
        if isinstance(guide, dict):
            declared = str(guide.get("display_name") or "").strip()
            if declared:
                return declared
    except Exception:  # noqa: BLE001 —— 契约错误由 guide 端点单独报，这里只取展示名
        pass
    return handle.display_name or handle.name


def _cowork_mcp_config(handle) -> dict:
    """MCP 接入参数（框架级约定，端口来自运行态配置；与 guide 同源）。"""
    mcp_port = DOMAINS.settings.server_port("mcp_port", 9000)
    mcp_domain = (
        DOMAINS.settings.effective_default() or handle.name
        if handle.is_imported
        else handle.name
    )
    mcp = {
        "transport": "streamable-http",
        "url": f"http://127.0.0.1:{mcp_port}/mcp/ontology",
        "cq_url": f"http://127.0.0.1:{mcp_port}/mcp/cq",
        "domain": mcp_domain,
        "port": mcp_port,
        "start_command": (
            f".venv/bin/python mcp/mcp_server.py --domain {mcp_domain} "
            f"--port {mcp_port}"
        ),
        "stdio_command": (
            f".venv/bin/python mcp/mcp_server.py --domain {mcp_domain} "
            "--transport stdio"
        ),
    }
    if handle.is_imported:
        mcp["note"] = (
            "MCP 工具在启动时按领域注册；导入的本体没有领域适配器，"
            "上面的命令启动的是默认领域的工具，通用查询能力仍可用。"
        )
    return mcp


@app.get(
    "/api/domains/current/capability-cards",
    tags=["协同入口"],
    summary="能力卡文档（列表 / 详情）",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": (
                "六条能力线的静态教学卡：定义 / 输入 / 产物 / 验收口径 / 责任分工 / "
                "入口 / 示例指令 / 最小调用序列 / 岗位映射。传 id 返回单卡详情；只读、"
                "无 actor 参数、不留痕，与 MCP capability_cards / CLI cards / Web 抽屉同源。"
            ),
        },
        **ERROR_400,
        **ERROR_404,
    },
)
def capability_cards_endpoint(
    card_id: str = Query("", alias="id", description="可选卡片 id / 中文名 / category；传则返回单卡详情。"),
    category: str = Query("", description="可选能力线过滤：modeling / materials / extraction / cq / quality / service。"),
):
    """能力卡静态文档只读入口（框架级，不随领域包变化）。"""
    key = str(card_id or "").strip()
    try:
        if key:
            try:
                card = capability_cards_mod.get_card(key)
            except KeyError:
                raise HTTPException(
                    status_code=404,
                    detail=(
                        f"能力卡不存在：{key}；可用：{', '.join(capability_cards_mod.card_names())}"
                    ),
                )
            doc = capability_cards_mod.load()
            return {"version": doc["version"], "card": card}
        return capability_cards_mod.list_cards(category)
    except HTTPException:
        raise
    except ValueError as exc:
        if str(exc).startswith("未知能力线"):
            raise HTTPException(status_code=400, detail=str(exc))
        raise HTTPException(status_code=500, detail=f"能力卡文件无法读取：{exc}")


@app.get(
    "/api/home/status",
    tags=["协同入口"],
    summary="工作台首页状态聚合",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": (
                "五项状态计数徽标（待审原料 / 待决建议 / 待裁定 CQ / 资料转换失败 等）"
                "与空系统判定；只呈现现状、不排序不建议，计数与各页筛选同口径。只读纯查。"
            ),
        },
    },
)
def home_status_endpoint():
    """工作台首页状态聚合（只读投影；与各页筛选同口径）。"""
    snap = _runtime_snapshot()
    handle = DOMAINS.current()
    cq_identity, cq_seed = _cq_identity()
    mcp_synced = bool(_mcp_sync_view().get("synced"))
    return cowork.home_status(
        domain_name=snap.domain_name,
        display_name=_domain_display_name(handle),
        imported=handle.is_imported,
        package_dir=snap.package_dir,
        engine=snap.engine,
        cq_identity=cq_identity,
        cq_seed=cq_seed,
        advice_identity=_advice_identity(),
        extraction_identity=_extraction_identity(snap),
        mcp_synced=mcp_synced,
        sample=bool(DOMAINS.info().get("sample")),
    )


@app.get(
    "/api/home/activity",
    tags=["协同入口"],
    summary="最近活动（时间倒序）",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": (
                "最近活动条目（训练事件 / 建议事件与请求 / 抽取 provenance / 本体保存审计），"
                "经 process.normalize_event 归一后按时间倒序；只读纯查。"
            ),
        },
    },
)
def home_activity_endpoint(
    limit: int = Query(8, ge=1, le=50, description="返回条数，默认 8。"),
):
    """工作台概览最近活动（#637）：只读、按时间倒序，不按 actor 过滤。"""
    snap = _runtime_snapshot()
    handle = DOMAINS.current()
    cq_identity, _cq_seed = _cq_identity()
    return cowork.home_activity(
        domain_name=snap.domain_name,
        display_name=_domain_display_name(handle),
        cq_identity=cq_identity,
        advice_identity=_advice_identity(),
        extraction_identity=_extraction_identity(snap),
        limit=limit,
    )


@app.get(
    "/api/agents",
    tags=["协同入口"],
    summary="智能体名册（只读投影、可重算）",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": (
                "version 2 名册投影：账本事件（事件身份卡 + summary.events）、当前领域 MCP 连接"
                "（clients[] 按客户端名归并 + summary.connections）、其它通道聚合（other_channels）与"
                "项目开发只读维度（project_development）；另含岗位映射与接入向导（复制配置 / 连接验证 / 第一单）。"
                "四个维度各算各的、不相加；只读纯查，可重放。"
            ),
        },
    },
)
def agents_endpoint():
    """智能体名册：从会话登记与事件流投影聚合，可重算、可重放。"""
    snap = _runtime_snapshot()
    handle = DOMAINS.current()
    cq_identity, cq_seed = _cq_identity()
    return cowork.build_agents(
        domain_name=snap.domain_name,
        display_name=_domain_display_name(handle),
        imported=handle.is_imported,
        engine=snap.engine,
        cq_identity=cq_identity,
        cq_seed=cq_seed,
        advice_identity=_advice_identity(),
        extraction_identity=_extraction_identity(snap),
        mcp_config=_cowork_mcp_config(handle),
        sessions=mcp_sessions.list_sessions(),
    )


@app.get(
    "/api/domains/current/guide",
    tags=["领域推理"],
    summary="当前领域使用说明",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": (
                "当前领域包的使用视角说明：包声明（guide.json）、运行态实测"
                "（能力 / 计数 / 规则 / 实体字段 / 图谱分组）、对账结果与示例题"
                "（含框架判定的 safe）一次返回。只读、可重复调用；通用模式下"
                "同样返回，领域能力按 mode 标为不可用。"
            ),
        },
    },
)
def domain_guide():
    """当前领域「能替我做什么」的唯一出口（只读）。

    给调用方：`profile` 是领域包声明的人话内容，`runtime` 是框架按当前句柄
    实时算的事实，`reconcile` 是两者的偏差，`examples[].safe` 由框架判定。
    前端只认这一份响应；包内文件与第二个说明端点都不该成为真源。
    """
    handle = DOMAINS.current()
    try:
        guide = handle.guide
    except DomainContractError as exc:
        raise HTTPException(
            status_code=500,
            detail=f"当前领域 {handle.name!r} 的说明文件无法读取：{exc}",
        ) from exc

    query_kinds = sorted(k for k in _query_kinds(current_adapter()) if supports(current_adapter(), k))
    apply_kinds = sorted(k for k in _apply_kinds(current_adapter()) if supports(current_adapter(), k))
    declared = _declared_capabilities(current_adapter())
    domain_mode = _in_domain_mode()
    examples = _guide_examples(
        guide, query_kinds, apply_kinds, domain_mode=domain_mode
    )
    profile = {k: v for k, v in guide.items() if k != "guide_version"}
    notes = profile["capability_notes"]
    counts = _runtime_counts(current_engine())
    # #139：槽位来自领域声明（能力说明 ∪ 已声明能力），与示例题解耦；
    # 原因 / 下一步由框架按运行态判定，包不自填。
    capability_slots = _capability_slots(
        notes, declared, examples, query_kinds, apply_kinds,
        domain_mode=domain_mode, counts=counts,
    )

    # 对账由框架算，前端只渲染：说明里写了但能力表没有、能力表有但没写说明、
    # 以及当前不可试跑的示例题。三者都来自同一份响应。
    note_keys = set(notes)
    callable_or_declared = set(declared) | set(query_kinds) | set(apply_kinds)
    reconcile = {
        "notes_without_capability": [
            {"capability": key, "note": notes[key]}
            for key in sorted(note_keys - callable_or_declared)
        ],
        "capabilities_without_note": [
            cap for cap in declared if cap not in note_keys
        ],
        "unavailable_examples": [
            {"id": ex["id"], "reason": ex["reason"]}
            for ex in examples if not ex["safe"]
        ],
    }

    # #539：与 /entities/schema 共用同一份可写判定，guide 不再绕过 create 门禁。
    try:
        entity_schema_view = _entity_schema_view(
            current_adapter(), _domain_display_name(handle)
        )
    except (TypeError, ValueError):
        # 声明不合法：说明页不能 500，前端拿不到 schema 区块。
        entity_schema_view = None

    # MCP 接入参数是框架级约定（端口来自运行态配置），不属于领域声明；
    # 放在 runtime 里让「怎么接进去」页跟当前领域一起换，不在前端写死。
    mcp_port = DOMAINS.settings.server_port("mcp_port", 9000)
    # MCP 工具在启动时按领域注册；「导入的本体」没有领域适配器，不能把
    # --domain imported 当成可运行的启动参数。这里退回配置里的默认领域，
    # 并显式说明原因（宁可少一段炫技，也不给一条跑不通的命令）。
    mcp_domain = (
        DOMAINS.settings.effective_default() or handle.name
        if handle.is_imported
        else handle.name
    )
    mcp = {
        "transport": "streamable-http",
        # #398：对外给真端点，不再给兼容别名 `/mcp`；CQ 工具另开一个端点，
        # 一份配置无法同时覆盖两类工具（stdio 例外，见下）。
        "url": f"http://127.0.0.1:{mcp_port}/mcp/ontology",
        "cq_url": f"http://127.0.0.1:{mcp_port}/mcp/cq",
        "domain": mcp_domain,
        "port": mcp_port,
        "start_command": (
            f".venv/bin/python mcp/mcp_server.py --domain {mcp_domain} "
            f"--port {mcp_port}"
        ),
        "stdio_command": (
            f".venv/bin/python mcp/mcp_server.py --domain {mcp_domain} "
            f"--transport stdio"
        ),
    }
    if handle.is_imported:
        mcp["note"] = (
            "MCP 工具在启动时按领域注册；导入的本体没有领域适配器，"
            "上面的命令启动的是默认领域的工具，通用查询能力仍可用。"
        )

    # #372：与图谱补齐孤立节点共用同一份计算，三个数字同源。
    isolated = current_engine().isolated_individuals()

    return {
        "domain": handle.name,
        "display_name": _domain_display_name(handle),
        "imported": handle.is_imported,
        "mode": "domain" if domain_mode else "generic",
        "loaded_at": handle.loaded_at,
        "guide_version": guide["guide_version"],
        "contract_ok": True,
        "profile": profile,
        "runtime": {
            "query_kinds": query_kinds,
            "apply_kinds": apply_kinds,
            "declared_capabilities": declared,
            # #521：框架自带的通用只读能力全量清单，直接由框架给出，不从槽位
            # 反推——否则 `classes` / `infer` / `proof` 这类当前题库没引用的能力
            # 会从页面上消失，用户看不出系统具备它们。
            "generic_capabilities": [
                {
                    "capability": cap,
                    "endpoint": endpoint,
                    "state": "available",
                    "example_count": sum(
                        1 for ex in examples if ex["capability"] == cap
                    ),
                }
                for cap, endpoint in GUIDE_GENERIC_ENDPOINTS.items()
            ],
            "other_capabilities": [
                cap for cap in declared
                if cap not in query_kinds and cap not in apply_kinds
            ],
            "entity_schema": entity_schema_view,
            # 当前对外服务的本体文件（通用模式下是上传/保存的那一份）
            "ontology": _ontology_basename(current_engine(), handle),
            # #131：给用户看的原始文件名（去掉上传副本的 uuid 前缀）；
            # 完整落盘名保留在 ontology 里，供排查与下载对账。
            "ontology_display": (
                workspaces.display_name_for_path(getattr(current_engine(), "onto_path", ""))
                or display_filename(_ontology_basename(current_engine(), handle))
            ),
            "mcp": mcp,
            "counts": counts,
            # #372：宽口径个体里在断言图上没有任何连线的那部分（游离个体）。
            # 与图谱节点数同源，避免同一份本体在两页报两个个体数。
            "isolated_individuals": {
                "count": len(isolated),
                "individuals": isolated,
            },
            # #121：推理新增拆成自反 / 元层 / 业务；单给总数会把 1000 条
            # 「A 等于 A」当成卖点。三层互斥且相加等于 counts.inferred。
            "inference": current_engine().inference_breakdown(),
            "rules": _rules_summary(handle.rules_report),
            # #536：包作者声明与系统实测分开——闸门 / 白名单是框架侧事实，
            # 读实际开关与领域包策略文件，不在展示层写死。
            "gates": _gates_summary(handle),
            "policy": _policy_summary(handle.name),
            # #538：01 问对照表的核对结果，按 element 与 profile.paradigm_map 对齐。
            "paradigm_check": _paradigm_check(profile, current_engine()),
            # #129：本体体检——分型 / 预期 / 下一步，导入后用户不必读文档
            # 就能知道哪些功能有得看、哪些没得看。
            "health": _ontology_health(current_engine(), examples),
            "graph_groups": graph_group_members(current_adapter()),
            # #666：领域 config.json 顶层 graph_layout；导入的本体 / 通用模式为空对象。
            "graph_layout": graph_layout_config(current_adapter()) if domain_mode else {},
            # 示例题参数下拉的真实候选值；框架不解释 params 的键，只提供值域。
            "individuals": _runtime_individuals(current_engine()),
        },
        "reconcile": reconcile,
        # #139：固定槽位视图——02 区按它渲染，题目挂在槽位下，可为空。
        "capability_slots": capability_slots,
        "examples": examples,
    }


@app.post(
    "/api/domains/current/capabilities/query",
    tags=["领域推理"],
    summary="领域能力查询",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": (
                "查询结果；纯读——不改图、不落盘，可安全重试与缓存。"
                "形状随 kind 与当前领域处理器而变，可用能力名见 "
                "GET /api/health 的 contract.query_kinds。能力参数一律放在 "
                "params 里，键名由当前领域包的文档定义；框架不再内置领域动作。"
            ),
        },
        **ERROR_400,
        **ERROR_501,
    },
)
def capabilities_query(req: CapabilityQueryRequest):
    """领域能力查询：按 `kind` 分派到只读处理器，返回形状随领域而变。

    副作用契约：**不改图、不落盘**。处理器来自框架内置 QUERY_KINDS ∪ 领域
    `QUERY_HANDLERS`；本端点看不到 `APPLY_HANDLERS` 里的写逻辑，因此可以
    安全重试、缓存、给只读权限。

    给调用方：可用能力名见 `GET /api/health` 的 `contract.query_kinds`；
    能力参数一律放在 `params` 里，键名由当前领域包的文档定义；框架不再
    内置领域动作。能力名未知或领域未声明能力返回 400，声明了却未实现返回
    501；把变更能力传到这里会得到指路 400，而不是笼统的"不支持"。
    """
    _require_default_ontology()
    return _run_capability(
        req,
        _query_kinds(current_adapter()),
        QUERY_ENDPOINT,
        _apply_kinds(current_adapter()),
        APPLY_ENDPOINT,
        "变更能力",
    )


@app.post(
    "/api/domains/current/simulate",
    tags=["领域推理"],
    summary="只读推演",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": (
                "只读推演结果：baseline 为当前模型返回，simulated 为在断言图副本上"
                "施加 edits 后重新物化 + 跑规则再查询的返回。形状随 capability 而变；"
                "推演不改活图、不落盘、不新增 apply 能力名。"
            ),
        },
        **ERROR_400,
    },
)
def simulate_capability(req: SimulationRequest):
    """只读推演：断言图副本上施加改动 → 重推理 → 跑一次只读能力 → 丢弃副本。

    #115 的三条硬约束：
      1. 从**断言图**（current_engine().raw）起，而不是物化图——否则旧派生标记不会撤回；
      2. 编辑必须落在断言谓词上（如 has_risk_level，不是导出的 risk_level）；
      3. 不调用 apply：副本与活图完全隔离，失败 / 并发都不留下脏状态。
    """
    _require_default_ontology()
    capability = req.capability
    if capability in _apply_kinds(current_adapter()):
        raise HTTPException(
            status_code=400,
            detail=f"{capability} 是变更能力，不能用于只读推演；推演只接受只读能力",
        )
    allowed = set(_query_kinds(current_adapter())) | {"property_values"}
    if capability not in allowed:
        raise HTTPException(
            status_code=400,
            detail=(
                f"推演不支持该能力：{capability}；可用："
                f"{', '.join(sorted(allowed))}"
            ),
        )

    edits = []
    for edit in req.edits:
        item = edit.model_dump()
        if item.get("kind") is None:
            item["kind"] = (
                "literal" if isinstance(item["value"], (bool, int, float)) else "iri"
            )
        edits.append(item)
    params = dict(req.params)
    started = time.perf_counter()
    try:
        baseline = _run_read_capability(current_engine(), current_adapter(), capability, params)

        # 1) 只复制断言图；BNode / 注释 / 公理 / 本体头全部随图保留。
        graph = Graph()
        for triple in current_engine().raw:
            graph.add(triple)
        for prefix, uri in current_engine().raw.namespaces():
            graph.bind(prefix, uri)
        _apply_simulation_edits(graph, edits, current_engine().NS)

        # 2) 副本落临时目录 → 新引擎（owlrl 物化）→ 跑本领域规则 → 新适配器。
        #    临时目录退出即删；活图与 extensions/ 一笔不写。
        handle = DOMAINS.current()
        with tempfile.TemporaryDirectory(prefix="onto-sim-") as tmp:
            path = Path(tmp) / "simulation.owl"
            graph.serialize(destination=str(path), format="xml")
            sim_engine = OntologyEngine(str(path), extensions_dir=None)
            rules_dir = Path(handle.module.__file__).parent / "rules"
            if rules_dir.is_dir():
                from reasoner.rules import apply_rules
                apply_rules(sim_engine, sorted(rules_dir.glob("*.ttl")))
            from ontology_plugin_sdk import PluginContext
            ctx = PluginContext.for_module(handle.module, sim_engine, None)
            sim_adapter = handle.module.create_adapter_ctx(ctx)
            simulated = _run_read_capability(sim_engine, sim_adapter, capability, params)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return {
        "capability": capability,
        "params": params,
        "edits": edits,
        "baseline": baseline,
        "simulated": simulated,
        "elapsed_ms": round((time.perf_counter() - started) * 1000, 1),
        "readonly": True,
    }


@app.post(
    "/api/domains/current/capabilities/apply",
    tags=["领域推理"],
    summary="领域能力变更",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": (
                "变更结果；会改图，persist=true 时写入 extensions/，不保证幂等。"
                "形状随 kind 与当前领域处理器而变，可用能力名见 "
                "GET /api/health 的 contract.apply_kinds。能力参数一律放在 "
                "params 里，键名由当前领域包的文档定义；框架不再内置领域动作。"
            ),
        },
        **ERROR_400,
        **ERROR_501,
    },
)
def capabilities_apply(req: ApplyRequest):
    """领域能力变更：按 `kind` 分派到变更处理器，返回形状随领域而变。

    副作用契约：**会改图**（可能新增/删除三元组）；`persist=true` 时把增量
    写入 `extensions/`，重启后仍在。不保证幂等——调用方请自行防重，
    不要按纯读端点的策略盲目重试。

    给调用方：可用能力名见 `GET /api/health` 的 `contract.apply_kinds`；
    能力参数一律放在 `params` 里，键名由当前领域包的文档定义；框架不再
    内置领域动作。能力名未知或领域未声明能力返回 400，声明了却未实现返回
    501；把只读能力传到这里会得到指路 400。
    """
    _require_default_ontology()
    return _run_capability(
        req,
        _apply_kinds(current_adapter()),
        APPLY_ENDPOINT,
        _query_kinds(current_adapter()),
        QUERY_ENDPOINT,
        "查询能力",
    )


_ENTITY_CREATE_ENDPOINT = "POST /api/domains/current/entities"


def _entity_example_payload(schema: dict) -> dict:
    """从规范化 schema 生成最小示例 payload（只含必填字段）。

    集成方可照抄后替换示例值；可选字段不塞进来，避免把「示例」误读成
    「必填」。node 字段写的是短名占位，指向哪个个体由调用方决定。
    """
    samples = {"str": "示例值", "int": 1, "float": 1.0, "bool": True}
    example: dict = {}
    for field in schema["fields"]:
        if not field["required"]:
            continue
        name = field["name"]
        if field["kind"] == "node":
            value: object = "示例个体短名"
        else:
            value = samples.get(field["type"], "示例值")
        if name == schema["id_field"] and isinstance(value, str):
            value = "示例名称"
        example[name] = [value] if field["many"] else value
    return example


def _entity_schema_unavailable(adapter, code: str, message: str, why: str) -> dict:
    """没有 create 时的结构化回答：能不能建、为什么不能、还能干什么（#403）。

    只列**真实可用**的写入口：导入态一条都没有就是空数组，不粉饰；hints 也
    只指向任何本体都成立的通用端点，不写「另存后可写」这类假话。
    """
    # 优先如实转述领域声明的能力清单（导入的本体即 7 个通用只读能力）；
    # 领域没声明 CAPABILITIES 时才回落到框架只读表。
    declared = getattr(adapter, "CAPABILITIES", None)
    capabilities = (
        list(declared)
        if declared
        else sorted(kind for kind in _query_kinds(adapter) if supports(adapter, kind))
    )
    apply_kinds = sorted(
        kind for kind in _apply_kinds(adapter) if supports(adapter, kind)
    )
    return {
        "creatable": False,
        "reason": {"code": code, "message": message, "why": why},
        "available": {
            "capabilities": capabilities,
            "write_paths": (
                ["POST /api/domains/current/capabilities/apply"] if apply_kinds else []
            ),
            "hints": [
                "查个体：POST /api/individuals；查类型：POST /api/types",
                "SPARQL 查询：POST /api/query",
                "本体导出：GET /api/ontology/export",
            ],
        },
    }


def _entity_schema_view(adapter, display: str) -> dict:
    """实体 schema 的可写 / 不可写判定（#539：两个通道共用这一份）。

    guide 与 `/entities/schema` 以前各算一次：guide 绕过 create 门禁，同一份
    本体两个说法。这里把四段判定收成一个入口；schema 不合法时抛 ValueError，
    由调用方决定转 400（端点）还是降级成 None（说明页不 500）。
    """
    schema = entity_schema(adapter)
    if schema is None:
        return _entity_schema_unavailable(
            adapter,
            "no_entity_schema",
            f"当前领域「{display}」未声明实体创建形状（ENTITY_SCHEMA），不提供通用创建",
            "通用创建要求领域适配器声明 ENTITY_SCHEMA 并实现 create；"
            "当前领域没有声明这份形状，因此无法给出可校验的字段。",
        )
    normalized = validate_entity_schema(schema)
    if not supports(adapter, "create"):
        return _entity_schema_unavailable(
            adapter,
            "create_not_declared",
            f"当前领域「{display}」声明了实体形状，但未提供 create 能力",
            "ENTITY_SCHEMA 只描述字段形状；写入还需要领域声明 create 能力，"
            "当前领域没有声明，因此这份形状暂时没有写入口。",
        )
    return {
        "creatable": True,
        **normalized,
        "example_payload": _entity_example_payload(normalized),
        "create_endpoint": _ENTITY_CREATE_ENDPOINT,
    }


@app.get(
    "/api/domains/current/entities/schema",
    tags=["领域推理"],
    summary="实体 schema",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": (
                "`creatable` 在第一问位置；可写领域返回 class / id_field / fields"
                "（形状由 ENTITY_SCHEMA 决定）与 example_payload / create_endpoint；"
                "只读或未声明 schema 的领域返回 creatable:false + reason + available。"
            ),
        },
        **ERROR_400,
    },
)
def entity_schema_endpoint():
    """当前领域的实体 schema（字段名 / 类型 / 是否必填）+ 能不能建。

    schema 回答「实体长什么样」，create 回答「能不能写」——两者解耦（#403）：
    只读领域（如导入的本体）不再因为没声明 create 就被拒绝查询，而是拿到
    `creatable: false` + 原因 + 可用只读能力。集成方据此构造 payload，
    `POST /api/domains/current/entities` 的校验规则就是这里返回的 fields。

    400 只留给「声明了 schema 但声明不合法」的真异常。
    """
    _require_default_ontology()
    # 用领域句柄的展示名（导入的本体 / 包声明的 DISPLAY_NAME），
    # 不要把内部标识 imported 抛给调用方。
    display = getattr(DOMAINS.current(), "display_name", None) or getattr(current_adapter(), "NAME", "当前领域")
    try:
        return _entity_schema_view(current_adapter(), display)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post(
    "/api/domains/current/entities",
    tags=["领域推理"],
    summary="新建实体",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": (
                "新建实体后的结果；形状由领域的 create 处理器决定，"
                "通常含 individual / types / 推理分类与推导链。"
            ),
        },
        **ERROR_400,
        **ERROR_501,
    },
)
def create_entity_endpoint(req: EntityRequest):
    """按当前领域的 ENTITY_SCHEMA 新建实体（校验 → 写图 → 推理）。

    与 `/api/domains/current/capabilities/apply` 一样，领域的 ValueError
    一律转 400：payload 不合领域声明的形状属于客户端错误。
    """
    _require_default_ontology()
    _require_capability(
        "create",
        hint="该领域没有写入口；可改用只读端点查询"
             "（POST /api/individuals、POST /api/query），"
             "或查看 GET /api/domains/current/entities/schema 的 available 段。",
    )
    try:
        return current_adapter().create(req.payload, persist=req.persist)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post(
    "/api/domains/current/explain",
    tags=["领域推理"],
    summary="推导链解释（模板填槽）",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": (
                "最近一次查询的推导链（query_kind + derivation 等），形状由领域的 explain 决定。"
                "翻译自模板填槽，不是公理级反查；查询响应本身已带 derivation，可直接取用。"
            ),
        },
        **ERROR_400,
        **ERROR_501,
    },
)
def explain():
    """返回最近一次查询的中文推导链。

    定性（刻意保留，不是读写分离意义上的"写"）：读能力会更新进程内的
    `last_query_kind` / `last_derivation` 会话态缓存，本端点读它；不改图、
    不落盘，重试只是覆盖同一个缓存。

    给调用方：推导链来自**模板填槽**，非公理反查；查询响应本身已经带
    `derivation`，可直接取用，不必再调本端点。需要可担保的形式证明请走
    MCP 的 `explain_proof` 工具。
    """
    _require_default_ontology()
    _require_capability("explain")
    return current_adapter().explain()


@app.post(
    "/api/domains/current/consistency",
    tags=["领域推理"],
    summary="一致性检查",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": "一致性检查结果与冲突项；形状由领域的 consistency 实现决定。",
        },
        **ERROR_400,
        **ERROR_501,
    },
)
def consistency():
    """全量一致性 / 合规冲突检查。

    给调用方：返回是否一致、已分配数量、冲突清单与信息性提示；具体
    冲突字段由当前领域的 consistency 实现决定。
    """
    _require_default_ontology()
    _require_capability("consistency")
    return current_adapter().consistency()


# ---------------- CRUD（003 批次 REQ-09：删除 / 撤回 / 批量导入） ----------------

@app.delete(
    "/api/domains/current/ontology/individual/{name}",
    tags=["领域推理"],
    summary="删除个体",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": (
                "删除结果：individual / deleted / removed_triples / cascade / persisted；"
                "形状由框架 AboxStore 返回。"
            ),
        },
        **ERROR_400,
    },
)
def delete_individual(
    name: str = ApiPath(..., description="要删除的个体短名（也可传完整 IRI）。"),
    persist: bool = Query(False, description="是否把删除增量写入 extensions/（-del- 文件）；默认仅改内存。"),
    cascade: bool = Query(False, description="被其它个体引用时是否级联删除引用边；默认 false，存在引用则拒绝。"),
):
    """删除个体（A-box 断言）。被引用时拒绝（除非 cascade=true）。

    删除后重推理：依赖图断言的查询与一致性检查同步更新；
    persist=true 写删除增量（-del- 文件），reload 可恢复删除状态。
    """
    _require_default_ontology()
    _require_method("delete_individual")
    try:
        return current_adapter().delete_individual(name, persist=persist, cascade=cascade)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


# ---------------- 通用查询接口（L1：与本体定义无关） ----------------

@app.post(
    "/api/query",
    tags=["通用查询"],
    summary="SPARQL 查询",
    responses={
        200: {
            "model": SparqlResultsResponse,
            "description": (
                "SPARQL 结果：SELECT 返回结果行（键为变量名，IRI 值已转成短名）；"
                "ASK 返回 {askAnswer: true|false}。`reasoning` 选图：owlrl（缺省）"
                "查推理闭包，none 查断言图（源文件 + 会话断言）。"
            ),
        },
        **ERROR_400,
        **ERROR_408,
    },
)
def sparql_query(req: SparqlRequest):
    """SPARQL 查询入口（支持面见 README「SPARQL 支持边界」）。

    SELECT 返回 {results: [...]}；ASK 返回 {askAnswer: true|false}（#177）。
    `reasoning=none` 查断言图（源文件 + 会话断言），`owlrl`（缺省）查推理闭包
    （#416）——「数据里缺什么类型」类检查必须用 none。
    给调用方：两段式超时（可选，环境变量 ONTOLOGY_SPARQL_FIRST_RESULT_TIMEOUT_MS /
    ONTOLOGY_SPARQL_TOTAL_TIMEOUT_MS）：超时返回 408 与结构化详情，而非挂住。
    """
    reasoning = _reasoning_param(str(req.reasoning))
    try:
        result = current_engine().query_sparql(req.sparql, reasoning=reasoning)
        return result if isinstance(result, dict) else {"results": result}
    except SparqlTimeoutError as exc:
        raise HTTPException(
            status_code=408,
            detail={"error": "query_timeout", "kind": exc.kind,
                    "limit_ms": exc.limit_ms, "message": str(exc),
                    "hint": "请缩小查询范围或加 LIMIT，或调整两段超时环境变量"})
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"SPARQL 执行失败: {exc}")


@app.post(
    "/api/query/visual",
    tags=["通用查询"],
    summary="SPARQL 查询并在图谱上高亮命中",
    responses={
        200: {
            "model": QueryVisualResponse,
            "description": (
                "一次执行同时返回结果表与图谱命中集合：`nodes` / `edges` 可直接点亮，"
                "`unmapped` 列出字面量等无法映射到图的值。"
            ),
        },
        **ERROR_400,
        **ERROR_408,
    },
)
def sparql_query_visual(req: QueryVisualRequest):
    """SPARQL 查询 + 图谱高亮（#374），与 /api/query 同契约、同一超时口径。

    `reasoning` 与 /api/query 同口径（#534）：`owlrl` 查推理闭包（规则派生、
    物化结论可见），`none` 查断言图（源文件 + 会话断言）。高亮映射固定在断言图，
    闭包新增的边查得到、未必点亮得到，这是已知限制。

    给调用方：`edges` 依赖 SPARQL 投影变量——谓词写成常量、或 s/p/o 没全投影时
    拼不出边，只亮节点，这是查询语义决定的预期行为。
    """
    reasoning = _reasoning_param(str(req.reasoning))
    try:
        return current_engine().query_visual(req.sparql, reasoning=reasoning)
    except SparqlTimeoutError as exc:
        raise HTTPException(
            status_code=408,
            detail={"error": "query_timeout", "kind": exc.kind,
                    "limit_ms": exc.limit_ms, "message": str(exc),
                    "hint": "请缩小查询范围或加 LIMIT，或调整两段超时环境变量"})
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"SPARQL 执行失败: {exc}")


@app.post(
    "/api/domains/current/rules/preview",
    tags=["通用查询"],
    summary="只读预览单条规则文件的派生结果",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": (
                "与激活报告同形的 `files[]` 摘要（label / comment / 派生样例 / "
                "sample_query），并带 `preview: true`；引擎图与磁盘均未改动。"
            ),
        },
        **ERROR_400,
        **ERROR_404,
    },
)
def rules_preview(req: RulesPreviewRequest):
    """在引擎图副本上执行单条规则文件（#534）：不改当前本体、不写盘。

    只按文件名匹配当前领域 `rules/` 清单，不接受路径片段或绝对路径——
    否则调用方可以借这个入口读任意文件。
    """
    from reasoner.rules import apply_rules, discover_rules

    name = str(req.file or "").strip()
    if not name or Path(name).name != name:
        raise HTTPException(status_code=404, detail=f"规则文件不存在：{name or '（空）'}")
    matched = next((path for path in discover_rules() if path.name == name), None)
    if matched is None:
        raise HTTPException(status_code=404, detail=f"规则文件不存在：{name}")
    report = apply_rules(current_engine(), rules_paths=[matched], dry_run=True)
    summary = _rules_summary(report) or {}
    return {**summary, "preview": True}


@app.post(
    "/api/individuals",
    tags=["通用查询"],
    summary="类个体列表",
    responses={
        200: {
            "model": IndividualsResponse,
            "description": "指定类（含子类）的个体短名列表；类存在但没有个体时为空列表。",
        },
        **ERROR_400,
    },
)
def individuals(req: IndividualsRequest):
    """指定类（含子类）的个体短名列表。

    给调用方：`class_name` 传类短名或完整 IRI。名称解析不到、或短名命中
    多个 IRI 时返回 400 并给出候选完整 IRI（#120），与「类存在但没有个体」
    的空列表区分开。
    """
    current_engine().resolve(req.class_name)
    return {"class": req.class_name, "individuals": current_engine().individuals(req.class_name)}


@app.post(
    "/api/classes",
    tags=["通用查询"],
    summary="类层次",
    responses={
        200: {
            "model": ClassesResponse,
            "description": "全部类的层次信息：name / label / parent（直接父类短名）。",
        },
    },
)
def classes():
    """全部类的层次信息。

    给调用方：每个类返回 name / label / parent（直接父类短名），parent
    为 null 表示顶层类；可据此构造类树。
    """
    return {"classes": current_engine().classes()}


@app.post(
    "/api/types",
    tags=["通用查询"],
    summary="个体推理类型",
    responses={
        200: {
            "model": TypesResponse,
            "description": "个体推理后的全部类型短名（断言类型 ∪ 推理结论，已排序）；个体存在但没有类型时为空列表。",
        },
        **ERROR_400,
    },
)
def types(req: TypesRequest):
    """个体推理后的全部类型。

    给调用方：返回断言类型与推理结论的并集（短名，已排序），不只是
    rdf:type 显式声明的类型。个体名先做三级解析（完整 IRI → 主命名空间 →
    全图唯一后缀），解析不到或短名有歧义返回 400——不能把「名称拼错」
    伪装成「这个个体没有类型」（#120）。
    """
    current_engine().resolve(req.individual)
    return {"individual": req.individual, "types": current_engine().types_of(req.individual)}


@app.post(
    "/api/property",
    tags=["通用查询"],
    summary="属性取值",
    responses={
        200: {
            "model": PropertyValuesResponse,
            "description": "主体-属性取值列表；对象属性值转成个体短名；主体/属性存在但没有取值时为空列表。",
        },
        **ERROR_400,
    },
)
def property_values(req: PropertyRequest):
    """主体-属性取值列表。

    给调用方：主体与属性都先做三级解析，解析不到或有歧义返回 400（#120）；
    两者都存在但没有取值时才是空列表。对象属性值会转成个体短名。
    """
    current_engine().resolve(req.subject)
    current_engine().resolve(req.property)
    return {"subject": req.subject, "property": req.property,
            "values": current_engine().property_values(req.subject, req.property)}


@app.post(
    "/api/infer",
    tags=["通用查询"],
    summary="重新推理",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": (
                "重新推理后的统计；形状由引擎决定（triples_before / triples_after /"
                " added / classes / individuals / breakdown）。breakdown 把新增拆成"
                "自反 / 元层 / 业务三项（#121）。"
            ),
        },
    },
)
def infer():
    """重新执行 OWL 2 RL 物化推理并返回统计。

    给调用方：返回本次推理前后的三元组数、新增数与类/个体统计；`breakdown`
    把新增拆成自反 / 元层 / 业务，业务派生为 0 说明这份本体没有可验证的
    推理结论（#121）。个体口径与说明页一致：显式 NamedIndividual ∪ 以业务类
    为 rdf:type 的具名主语。重复调用通常新增为 0；若图在两次调用之间被修改，
    结果不一定幂等。
    """
    return current_engine().infer()


@app.post(
    "/api/domains/current/cq/locate",
    tags=["通用查询"],
    summary="CQ 依据定位",
    responses={
        200: {
            "model": CqLocateResponse,
            "description": (
                "题干在本体里命中的条目：anchors / coverage / evidence / counts / hint。"
                "只读、不落库；hint 只报事实，不判「可答 / 不可答」。"
            ),
        },
        **ERROR_400,
        **ERROR_408,
    },
)
def cq_locate(req: CqLocateRequest):
    """把一条 CQ 题干定位到当前本体里承载它的条目（#124）。

    机制是字典匹配 + 模板填空：词表来自当前图的 `rdfs:label` 与枚举值，
    锚点做最长匹配后作为**字符串常量**填入固定查询，不生成查询语句、不调
    模型。每次调用只读当前 `current_engine()`，所以导入自定义本体后同样可用，不需要
    领域适配器，也不受领域模式守卫限制。

    三条边界：不判「可答 / 不可答」；结论性字段按语义白名单（可覆盖）；
    不解析 / 不落库 CQ 文件。
    """
    try:
        return locate_cq(current_engine(), req.cq, conclusion_fields=req.conclusion_fields)
    except SparqlTimeoutError as exc:
        raise HTTPException(
            status_code=408,
            detail={
                "error": "query_timeout",
                "kind": exc.kind,
                "limit_ms": exc.limit_ms,
                "message": str(exc),
                "hint": "请缩短题干（减少锚点）或调整 SPARQL 两段超时环境变量",
            },
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get(
    "/api/domains/current/cq/axioms",
    tags=["通用查询"],
    summary="按条目取公理",
    responses={
        200: {
            "model": CqAxiomsResponse,
            "description": (
                "条目作主语的全部出边、条数与图内 Turtle 还原；只读、不进审计、不落盘。"
                "标注哪几行被定位命中由前端比对 evidence，后端不混入定位判定。"
            ),
        },
        **ERROR_400,
        **ERROR_404,
    },
)
def cq_axioms(item: str = Query(..., min_length=1, description="条目短名或完整 IRI；必须是当前图内以它作主语的条目。")):
    """按条目返回图内公理（#347），支撑「定位证据 → 本体原文」的 Turtle 展开。

    边界：只还原图内公理，不做源文件逐字定位；只接受当前图内的主语，
    图外 IRI 返回 400，条目不存在返回 404，不静默返回空数组。
    """
    try:
        return item_axioms(current_engine(), item)
    except ItemNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ItemInvalid as exc:
        raise HTTPException(status_code=400, detail=str(exc))


# ---------------- CQ 集（#150：框架级受管存储，领域无关） ----------------


def _cq_identity() -> tuple[str, Path | None]:
    """当前 CQ 集的存储身份与领域包播种文件（与 MCP 共用同一解析）。"""
    handle = DOMAINS.current()
    module_file = getattr(handle.module, "__file__", None)
    seed = Path(module_file).parent / "cq_tests.json" if module_file else None
    return cq_store.identity_for(handle.name, seed)


def _require_loopback(
    request: Request,
    *,
    message: str = "出题配置只能在本地回环地址修改；请在本机浏览器或本机 API 调用中保存。",
) -> None:
    """#319：写操作只接受本地回环来源（#622 起文案可定制）。

    API 没有登录 / token 体系；一旦开放写配置，任何能访问端口的人都能改
    提示词。因此写端点自身校验来源，而不是依赖部署时是否只监听 127.0.0.1。
    TestClient 的 host 固定为 `testclient`，按本地调用处理。
    """
    host = request.client.host if request.client else ""
    if host == "testclient":
        return
    try:
        if ipaddress.ip_address(host).is_loopback:
            return
    except ValueError:
        pass
    raise HTTPException(status_code=403, detail=message)


def _cq_prompts_view(ontology_id: str, config: dict | None = None) -> dict:
    return {
        "ontology_id": ontology_id,
        "source": prompts_store.source(ontology_id),
        "config": config if config is not None else prompts_store.load(ontology_id),
    }


@app.get(
    "/api/domains/current/cq/prompts",
    tags=["通用查询"],
    summary="当前工作区的出题配置",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": (
                "出题配置：config 为当前生效值（框架默认 → 领域包 → 工作区，"
                "逐字段深合并），source 标明来源是 workspace（工作区自定义）"
                "还是 default（出厂种子 / 框架默认）。"
            ),
        },
        **ERROR_400,
    },
)
def cq_prompts():
    """读当前工作区的出题配置；只读，不写盘。"""
    ontology_id, _ = _cq_identity()
    try:
        return _cq_prompts_view(ontology_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"出题配置无法读取：{exc}")


@app.put(
    "/api/domains/current/cq/prompts",
    tags=["通用查询"],
    summary="保存当前工作区的出题配置",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": "保存后的生效配置与来源。",
        },
        **ERROR_400,
    },
)
def cq_prompts_save(req: CqPromptsRequest, request: Request):
    """整份保存到当前工作区；只接受本地回环来源。"""
    _require_loopback(request)
    ontology_id, _ = _cq_identity()
    try:
        config = prompts_store.save(ontology_id, req.config)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"出题配置无法保存：{exc}")
    return _cq_prompts_view(ontology_id, config)


@app.delete(
    "/api/domains/current/cq/prompts",
    tags=["通用查询"],
    summary="恢复当前工作区的默认出题配置",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": "删除工作区配置后的生效值（回到出厂种子 / 框架默认）与来源。",
        },
        **ERROR_400,
    },
)
def cq_prompts_reset(request: Request):
    """删除工作区配置文件；只删这一个文件，不动题集 / 本体 / 元数据。"""
    _require_loopback(request)
    ontology_id, _ = _cq_identity()
    try:
        config = prompts_store.reset(ontology_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"出题配置无法恢复默认：{exc}")
    return _cq_prompts_view(ontology_id, config)


def _cq_requirements_view(ontology_id: str, items: list[dict] | None = None) -> dict:
    if items is not None:
        return {
            "ontology_id": ontology_id,
            "count": len(items),
            "common_count": sum(
                1 for item in items if item.get("scope") == requirements_store.COMMON_SCOPE
            ),
            "domain_count": sum(
                1 for item in items if item.get("scope") != requirements_store.COMMON_SCOPE
            ),
            "items": items,
        }
    return requirements_store.view(ontology_id)


@app.post(
    "/api/domains/current/cq/prompts/preview",
    tags=["通用查询"],
    summary="预览当前出题指令（只读）",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": (
                "与真实出题同一个拼装函数生成的 prompt 全文；可传未保存的 config / "
                "items 预览编辑后的结果。dirty 表示入参与当前工作区落盘值不同。"
            ),
        },
        **ERROR_400,
    },
)
def cq_prompts_preview(req: CqPromptsPreviewRequest):
    """只读预览：调用与 `cq_author` 相同的 `guide_cq_generation`，不写盘。

    预览必须与真实出题同源，否则用户看到的和智能体收到的会对不上（#320 补充）。
    未传 config / items 时用当前工作区生效值；传了就用传入值（支持未保存编辑）。
    """
    ontology_id, _ = _cq_identity()
    try:
        stored_config = prompts_store.load(ontology_id)
        stored_items = requirements_store.items(ontology_id)
        config = req.config if req.config is not None else stored_config
        items = req.items if req.items is not None else stored_items
        # 未保存的新要求可能只有原文：按保存时同一规则补出 rule，预览才不虚。
        prepared = []
        for item in items:
            if not isinstance(item, dict):
                continue
            rule = str(item.get("rule") or "").strip()
            text = str(item.get("text") or "").strip()
            if not rule and text:
                rule = requirements_store.rule_from_comment(text)
            if rule:
                prepared.append({**item, "rule": rule})
        from ontology_plugin_sdk.cq import gen
        guide = gen.guide_cq_generation(
            prompts=config, engine=current_engine(), requirements=prepared,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"出题配置无法预览：{exc}")
    except (KeyError, TypeError) as exc:
        raise HTTPException(status_code=400, detail=f"出题配置不完整，无法预览：{exc}")
    return {
        "ontology_id": ontology_id,
        "source": prompts_store.source(ontology_id),
        "dirty": config != stored_config or items != stored_items,
        "prompt": guide["prompt"],
        "mode": guide.get("mode"),
        "requirements_count": guide.get("requirements_count", 0),
        "requirements_loaded": guide.get("requirements_loaded", []),
    }


@app.get(
    "/api/domains/current/cq/requirements",
    tags=["通用查询"],
    summary="当前工作区的出题要求",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": (
                "人沉淀的出题要求清单：text 是原文，rule 是注入出题指引的正面祈使句，"
                "source 标明来自审核意见 / 裁决反馈 / 人手写。"
            ),
        },
        **ERROR_400,
    },
)
def cq_requirements():
    """读当前工作区的出题要求；只读，不写盘。"""
    ontology_id, _ = _cq_identity()
    try:
        return _cq_requirements_view(ontology_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"出题要求无法读取：{exc}")


@app.put(
    "/api/domains/current/cq/requirements",
    tags=["通用查询"],
    summary="保存当前工作区的出题要求",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": "整份保存后的要求清单；下一次出题指令会加载其中的 rule。",
        },
        **ERROR_400,
    },
)
def cq_requirements_save(req: CqRequirementsRequest, request: Request):
    """整份覆盖当前工作区的要求清单；只接受本地回环来源。"""
    _require_loopback(request)
    ontology_id, _ = _cq_identity()
    try:
        requirements_store.replace(ontology_id, req.items)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"出题要求无法保存：{exc}")
    return _cq_requirements_view(ontology_id)


@app.get(
    "/api/domains/current/cq/requirements/candidates",
    tags=["通用查询"],
    summary="出题要求归纳候选（只读）",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": (
                "疑似同类要求分组。只出候选，不写盘；确认前资产内容零变化，"
                "确认后走合并端点，合并条目保留 `merged_from` 溯源。"
            ),
        },
        **ERROR_400,
    },
)
def cq_requirements_candidates():
    """只读：返回疑似同类要求分组，不改任何资产。"""
    ontology_id, _ = _cq_identity()
    try:
        return requirements_store.induction_candidates(ontology_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"归纳候选无法生成：{exc}")


@app.post(
    "/api/domains/current/cq/requirements/merge",
    tags=["通用查询"],
    summary="合并出题要求（人确认后）",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": "合并后的条目；`merged_from` 指回被合并的原始条目。",
        },
        **ERROR_400,
    },
)
def cq_requirements_merge(req: CqRequirementsMergeRequest, request: Request):
    """人确认后把多条要求合并成一条；只接受本地回环来源。"""
    _require_loopback(request)
    ontology_id, _ = _cq_identity()
    try:
        item = requirements_store.merge(
            ontology_id, req.item_ids, text=req.text, rule=req.rule,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"出题要求无法合并：{exc}")
    return {"ontology_id": ontology_id, "item": item}


@app.get(
    "/api/domains/current/cq/set",
    tags=["通用查询"],
    summary="当前 CQ 集与概览",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": (
                "当前本体挂载的 CQ 集：suite / version / ontology_id / "
                "provenance（播种来源与是否 stale）/ summary（两档覆盖率）/ "
                "cases（含逐题 located / answerable / location）。"
            ),
        },
    },
)
def cq_set():
    """读 CQ 集：无集时返回空骨架；种子非法时 422 并说明怎么修（#275），不 500。"""
    ontology_id, seed = _cq_identity()
    # #194：pending_decisions / cases[].intent_pending 只在这里合并为视图字段
    return {"ontology_id": ontology_id,
            **training_service.set_view(current_engine(), ontology_id, seed)}


@app.put(
    "/api/domains/current/cq/set",
    tags=["通用查询"],
    summary="保存 CQ 集",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": "保存后的 CQ 集与重新计算的概览（PUT 为整集覆盖）。",
        },
        **ERROR_400,
    },
)
def cq_set_put(
    payload: dict = Body(..., description="cq_set.json 结构：suite / version / cases[]。"),
    round_id: str = Query("", description="轮次标识（可选，写入审计行；#446）"),
):
    """整集覆盖当前 CQ 集并立即重算概览；非法骨架返回 400。"""
    ontology_id, seed = _cq_identity()
    try:
        saved = cq_store.save_set(ontology_id, payload, round_id=round_id, seed_path=seed)
    except ValueError as exc:
        raise _cq_http_error(exc)
    return {"ontology_id": ontology_id, **cq_store.build_view(current_engine(), saved)}


@app.post(
    "/api/domains/current/cq/import",
    tags=["通用查询"],
    summary="导入 CQ 集",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": "整集导入结果：ontology_id / suite / cases 数量；导入内容原样保存。",
        },
        **ERROR_400,
    },
)
async def cq_import(
    file: UploadFile = File(..., description="cq_set.json（UTF-8 JSON，cases 数组必填）。"),
    round_id: str = Query("", description="轮次标识（可选，写入审计行；#446）"),
):
    """导入一份 CQ 集（multipart JSON，整集原子覆盖）；内容按原字节保存。"""
    ontology_id, seed = _cq_identity()
    raw = await file.read()
    try:
        data = cq_store.import_set(ontology_id, raw, round_id=round_id, seed_path=seed)
    except ValueError as exc:
        raise _cq_http_error(exc)
    return {
        "status": "ok",
        "ontology_id": ontology_id,
        "suite": data.get("suite") or "",
        "cases": len(data.get("cases") or []),
        "sources": len(data.get("sources") or []),
    }


@app.get(
    "/api/domains/current/cq/export",
    tags=["通用查询"],
    summary="导出 CQ 集",
    response_class=Response,
    responses={
        200: {
            "description": (
                "cq_set.json 原内容（json）或转换后的 cq-test YAML / JUnit XML，"
                "以及给非工程人员看的 Markdown 评审包（markdown）。"
            ),
            "content": {
                "application/json": {"schema": {"type": "string"}},
                "text/yaml": {"schema": {"type": "string"}},
                "application/xml": {"schema": {"type": "string"}},
                "text/markdown": {"schema": {"type": "string"}},
            },
        },
        **ERROR_400,
    },
)
def cq_export(format: str = Query(
    "json",
    description=(
        "json（默认，原文） / cq-test（rdf-construct 兼容 YAML） / "
        "junit（最近一次回归） / markdown（评审包）"
    ),
)):
    """导出当前 CQ 集；junit 使用最近一次 runs/ 结果，markdown 用于线下评审。"""
    ontology_id, seed = _cq_identity()
    if format == "json":
        text = cq_store.export_text(ontology_id, seed)
        return Response(
            content=text, media_type="application/json",
            headers={"Content-Disposition": f'attachment; filename="{ontology_id}-cq_set.json"'},
        )
    if format == "cq-test":
        data = cq_store.get_set(ontology_id, seed)
        return Response(
            content=cq_store.export_cq_test(data), media_type="text/yaml",
            headers={"Content-Disposition": f'attachment; filename="{ontology_id}-cq-test.yaml"'},
        )
    if format == "junit":
        runs = cq_store.list_runs(ontology_id, limit=1)
        if not runs:
            raise HTTPException(status_code=400, detail="还没有回归执行历史；请先运行评估")
        return Response(
            content=cq_store.export_junit(runs[0]), media_type="application/xml",
            headers={"Content-Disposition": f'attachment; filename="{ontology_id}-junit.xml"'},
        )
    if format == "markdown":
        data = cq_store.get_set(ontology_id, seed)
        view = cq_store.build_view(current_engine(), data)
        pending = training_service.resume(current_engine(), ontology_id, seed)["pending_decisions"]
        text = cq_store.export_review_markdown(
            view, cq_lifecycle.delivery_verdict(view), pending_decisions=pending,
        )
        return Response(
            content=text, media_type="text/markdown; charset=utf-8",
            headers={
                "Content-Disposition":
                    f'attachment; filename="{ontology_id}-review.md"',
            },
        )
    raise HTTPException(status_code=400, detail=f"不支持的导出格式：{format}")


def _cq_http_error(exc: Exception) -> HTTPException:
    """#285：审核门禁拒绝保留结构化 detail，其余 ValueError 仍是一句中文。"""
    if isinstance(exc, cq_store.ReviewPendingError):
        return HTTPException(status_code=400, detail=exc.payload())
    return HTTPException(status_code=400, detail=str(exc))


def _cq_actor(actor_type: str, actor: str) -> tuple[str, str]:
    if actor_type not in {"human", "agent"}:
        raise HTTPException(status_code=400, detail="actor_type 只能是 human / agent")
    actor = str(actor or "").strip()
    if not actor:
        raise HTTPException(status_code=400, detail="actor 不能为空")
    return actor_type, actor


def _actor_from_body(body: dict, request: Request | None = None) -> tuple[str, str, str]:
    """POST body 的 actor 取值（#414 / #417）：返回 (actor_type, actor, source)。

    - query 出现 actor / actor_type → 400 `actor_in_query`：actor 只从 body 取，
      传错位置不能静默落到缺省；
    - body 显式空值 → 400；未传才落缺省 human/web；
    - source 记 body / default，供审计排障。
    """
    if request is not None:
        for key in ("actor_type", "actor"):
            if key in request.query_params:
                raise HTTPException(
                    status_code=400,
                    detail={
                        "error": "actor_in_query",
                        "message": f"actor 只从 body 取；请把 {key} 放进请求体",
                    },
                )
    provided = "actor_type" in body or "actor" in body
    raw_type = body.get("actor_type", "human")
    raw_actor = body.get("actor", "web")
    actor_type = str(raw_type).strip() if raw_type is not None else "human"
    actor = str(raw_actor).strip() if raw_actor is not None else "web"
    actor_type, actor = _cq_actor(actor_type or "human", actor)
    return actor_type, actor, ("body" if provided else "default")


def _reasoning_param(value: str) -> str:
    """reasoning 只接受 none / owlrl（#416）；布尔或其他值给可操作 400。"""
    value = str(value).strip()
    if value not in {"none", "owlrl"}:
        raise HTTPException(
            status_code=400,
            detail=(
                "reasoning 只能是 none / owlrl：none=断言图（源文件 + 会话断言），"
                "owlrl=推理闭包；不接受 true / false 或其他值"
            ),
        )
    return value


def _actor_conflict(query_value: str, body_value: str, field: str) -> None:
    """DELETE 的 query / body actor 冲突检测（#414）：不一致就报 400。"""
    if query_value and body_value and query_value != body_value:
        raise HTTPException(
            status_code=400,
            detail={
                "error": "actor_conflict",
                "field": field,
                "message": f"query 的 {field}「{query_value}」与 body 的「{body_value}」不一致",
            },
        )


@app.post(
    "/api/domains/current/cq/cases",
    tags=["通用查询"],
    summary="新增 CQ 题目",
    responses={
        200: {"model": OpenEnvelope, "description": "新增后的题目与重新计算的概览。"},
        **ERROR_400,
    },
)
def cq_add_case(
    case: dict = Body(..., description="题目对象：至少有非空 cq；缺 id 时自动分配。"),
    actor_type: str = Query("human", description="human / agent（审计用）"),
    actor: str = Query("web", description="操作者标识（审计用）"),
    round_id: str = Query("", description="轮次标识（可选，写入审计行与训练事件）"),
):
    """新增一道 CQ：自动分配稳定 id，写回受管存储并追加审计。"""
    ontology_id, _ = _cq_identity()
    actor_type, actor = _cq_actor(actor_type, actor)
    try:
        item = cq_store.add_case(
            ontology_id, case, actor_type=actor_type, actor=actor,
            round_id=round_id,
        )
    except ValueError as exc:
        raise _cq_http_error(exc)
    training_service.auto_case_event(
        ontology_id, str(item.get("id") or ""),
        added=True, status=str(item.get("status") or ""),
        actor_type=actor_type, actor=actor, round_id=round_id,
    )
    data = cq_store.get_set(ontology_id)
    return {"case": item, **cq_store.build_view(current_engine(), data)}


@app.patch(
    "/api/domains/current/cq/cases/{case_id}",
    tags=["通用查询"],
    summary="修改 CQ 题目",
    responses={
        200: {"model": OpenEnvelope, "description": "修改后的题目与重新计算的概览。"},
        **ERROR_400,
    },
)
def cq_update_case(
    case_id: str = ApiPath(..., description="题目稳定 id"),
    patch: dict = Body(..., description="要覆盖的字段；id 不可改。"),
    actor_type: str = Query("human", description="human / agent（审计用）"),
    actor: str = Query("web", description="操作者标识（审计用）"),
    round_id: str = Query("", description="轮次标识（可选，写入审计行与训练事件）"),
):
    """修改一道 CQ：按稳定 id 合并字段，写回受管存储并追加审计。"""
    ontology_id, _ = _cq_identity()
    actor_type, actor = _cq_actor(actor_type, actor)
    previous = next(
        (case for case in cq_store.get_set(ontology_id).get("cases") or []
         if isinstance(case, dict) and str(case.get("id") or "") == case_id),
        None,
    )
    try:
        item = cq_store.update_case(
            ontology_id, case_id, patch, actor_type=actor_type, actor=actor,
            round_id=round_id,
        )
    except ValueError as exc:
        raise _cq_http_error(exc)
    if (
        item
        and str(item.get("status") or "") == "active"
        and str((previous or {}).get("status") or "") != "active"
    ):
        training_service.auto_case_event(
            ontology_id, case_id, added=False, status="active",
            actor_type=actor_type, actor=actor, round_id=round_id,
        )
    data = cq_store.get_set(ontology_id)
    return {"case": item, **cq_store.build_view(current_engine(), data)}


@app.post(
    "/api/domains/current/cq/cases/{case_id}/disposition",
    tags=["通用查询"],
    summary="处置 CQ 题目（审核通过并启用 / 修改 / 拒绝出队 / 暂缓）",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": (
                "处置结果：实际写入的 review / status、下一步行动与刷新后的题集概览。"
                "处置码封闭，枚举外返回 400。"
            ),
        },
        **ERROR_400,
    },
)
def cq_dispose_case(
    case_id: str = ApiPath(..., description="题目稳定 id"),
    req: CqDispositionRequest = Body(..., description="处置动作与可选说明。"),
    actor_type: str = Query("human", description="human / agent（审计用）"),
    actor: str = Query("web", description="操作者标识（审计用）"),
):
    """按处置码原子写入审核态 / 运营态；只走 save_set 正规路径。"""
    ontology_id, _ = _cq_identity()
    actor_type, actor = _cq_actor(actor_type, actor)
    try:
        result = disposition.dispose_case(
            ontology_id, case_id, req.action,
            actor_type=actor_type, actor=actor, note=req.note,
            round_id=req.round_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    data = cq_store.get_set(ontology_id)
    return {"disposition": result, **cq_store.build_view(current_engine(), data)}


@app.delete(
    "/api/domains/current/cq/cases/{case_id}",
    tags=["通用查询"],
    summary="删除 CQ 题目",
    responses={
        200: {"model": OpenEnvelope, "description": "删除结果与重新计算的概览。"},
        **ERROR_400,
    },
)
def cq_delete_case(
    case_id: str = ApiPath(..., description="题目稳定 id"),
    actor_type: str = Query("human", description="human / agent（审计用）"),
    actor: str = Query("web", description="操作者标识（审计用）"),
    round_id: str = Query("", description="轮次标识（可选，写入审计行）"),
):
    """删除一道 CQ：按稳定 id 移除，写回受管存储并追加审计。"""
    ontology_id, _ = _cq_identity()
    actor_type, actor = _cq_actor(actor_type, actor)
    try:
        removed = cq_store.delete_case(
            ontology_id, case_id, actor_type=actor_type, actor=actor,
            round_id=round_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    data = cq_store.get_set(ontology_id)
    return {"deleted": removed, **cq_store.build_view(current_engine(), data)}


@app.get(
    "/api/domains/current/cq/audit",
    tags=["通用查询"],
    summary="CQ 集变更审计",
    responses={
        200: {"model": OpenEnvelope, "description": "审计条目（新到旧），支持分页与按 case_id 过滤。"},
    },
)
def cq_audit(
    limit: int = Query(50, ge=1, le=200, description="最多返回多少条"),
    offset: int = Query(0, ge=0, description="跳过多少条（分页）"),
    case_id: str = Query("", description="只返回该题目的变更；空 = 全部"),
):
    """读取 CQ 变更审计（#165）：时间倒序、坏行跳过。"""
    ontology_id, _ = _cq_identity()
    entries = cq_store.read_audit(
        ontology_id, limit=limit, offset=offset, case_id=case_id or None,
    )
    return {"ontology_id": ontology_id, "limit": limit, "offset": offset, "entries": entries}


@app.post(
    "/api/domains/current/cq/regression/run",
    tags=["通用查询"],
    summary="运行 CQ 回归评估",
    responses={
        200: {"model": OpenEnvelope, "description": "本次回归结果、覆盖率与相对上次的趋势。"},
    },
)
def cq_regression_run(payload: dict | None = Body(None)):
    """对当前 CQ 集执行全量回归（框架级、LLM-free），写 runs/ 与 metrics。"""
    body = payload or {}
    actor_type, actor = _cq_actor(
        str(body.get("actor_type") or "human"), str(body.get("actor") or "web"),
    )
    try:
        round_id = training_log.validate_round_id(str(body.get("round_id") or ""))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    ontology_id, seed = _cq_identity()
    data = cq_store.get_set(ontology_id, seed)
    cases = data.get("cases") or []
    # #437：按来源筛选评估（runs/ 结果仍按 by_source 归集，可对照）。
    source_id = str(body.get("source_id") or "").strip()
    if source_id:
        cases = [
            case for case in cases
            if isinstance(case, dict)
            and (str(case.get("source_id") or "").strip() or "legacy") == source_id
        ]
        if not cases:
            raise HTTPException(status_code=400, detail=f"来源 {source_id!r} 下没有可评估的题目")
    previous = cq_store.list_runs(ontology_id, limit=1)
    run = cq_runner.run_suite(current_engine(), cases, suite=str(data.get("suite") or ""))
    run["actor_type"] = actor_type
    run["actor"] = actor
    # #446：run 与同轮 regression_run 事件同值；不传就不写该键。
    if round_id:
        run["round_id"] = round_id
    run["source_id"] = source_id or None
    run_path = cq_store.save_run(ontology_id, run)
    cq_store.record_run_cache(ontology_id, run)
    training_service.auto_regression_event(
        ontology_id, run, f"runs/{run_path.name}")
    trend = round(run["coverage_real"] - float(previous[0].get("coverage_real") or 0), 3) if previous else None
    if run["total"] > 0:
        cq_store.record_metric(ontology_id, "cq_evaluated_real", {
            "actor_type": actor_type,
            "actor": actor,
            "coverage_real": run["coverage_real"],
            "trend_delta": trend,
            "total": run["total"],
            "pass": run["pass"],
        }, round_id=round_id)
    return {**run, "trend_delta": trend}


@app.post(
    "/api/domains/current/cq/cases/{case_id}/regression/run",
    tags=["通用查询"],
    summary="单题回归（调试，不写评估历史）",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": (
                "只跑这一题的回归结果：state / detail / hint。调试定位用——"
                "不写 runs/、不算覆盖率、不产生回归事件、不更新最近回归缓存。"
            ),
        },
        **ERROR_400,
    },
)
def cq_regression_run_case(
    case_id: str = ApiPath(..., description="题目稳定 id"),
    actor_type: str = Query("human", description="human / agent（结果标注用）"),
    actor: str = Query("web", description="操作者标识（结果标注用）"),
):
    """对单道题执行确定性回归（#338），与全量正式评估分离。"""
    ontology_id, seed = _cq_identity()
    actor_type, actor = _cq_actor(actor_type, actor)
    data = cq_store.get_set(ontology_id, seed)
    case = next(
        (item for item in data.get("cases") or []
         if isinstance(item, dict) and str(item.get("id") or "") == case_id),
        None,
    )
    if case is None:
        raise HTTPException(status_code=404, detail=f"题目不存在：{case_id}")
    result = cq_runner.run_case(current_engine(), case)
    review = case.get("review") if isinstance(case.get("review"), dict) else {}
    excluded = (
        bool(review.get("required"))
        and str(review.get("state") or "") == "rejected"
    )
    return {
        **result,
        "case_id": case_id,
        "actor_type": actor_type,
        "actor": actor,
        # #285 / #338：正式回归会排除审核驳回的题；单题调试仍允许跑，但要标注。
        "excluded_from_formal": excluded,
        "excluded_reason": "该题审核已驳回，正式回归会排除它；本次结果只用于调试" if excluded else "",
    }


@app.post(
    "/api/domains/current/cq/cases/{case_id}/regression/explain",
    tags=["通用查询"],
    summary="单题四步轨迹（只读演示 / 试跑）",
    responses={
        200: {
            "model": CqExplainResponse,
            "description": (
                "四步真实轨迹：按什么判定 → 本体命中什么 → 期望与实际差在哪 → 结论。"
                "可带 `expect` 覆盖题面期望（结构化试跑），不写评估历史、审计或题目状态。"
            ),
        },
        **ERROR_400,
    },
)
def cq_regression_explain_case(
    case_id: str = ApiPath(..., description="题目稳定 id"),
    payload: dict | None = Body(None),
):
    """单题四步演示 / 训练试跑（#389）：确定性、只读。"""
    body = payload or {}
    expect = body.get("expect") if "expect" in body else None
    if expect is not None and not isinstance(expect, (dict, bool, int)):
        raise HTTPException(
            status_code=400,
            detail="expect 只接受结构化期望（对象 / 布尔 / 整数），不支持自然语言",
        )
    ontology_id, seed = _cq_identity()
    data = cq_store.get_set(ontology_id, seed)
    case = next(
        (item for item in data.get("cases") or []
         if isinstance(item, dict) and str(item.get("id") or "") == case_id),
        None,
    )
    if case is None:
        raise HTTPException(status_code=404, detail=f"题目不存在：{case_id}")
    return cq_runner.explain_case(current_engine(), case, expect_override=expect)


@app.get(
    "/api/domains/current/cq/runs",
    tags=["通用查询"],
    summary="CQ 回归历史",
    responses={
        200: {"model": OpenEnvelope, "description": "最近若干次回归结果（新到旧）与趋势。"},
    },
)
def cq_regression_runs(
    limit: int = Query(20, ge=1, le=100, description="最多返回多少条历史（新到旧）"),
    round: str = Query("", description="可选轮次过滤；空 = 全部"),
):
    """返回最近若干次回归结果（新到旧），供页面显示趋势；#467 支持按轮过滤。"""
    ontology_id, _ = _cq_identity()
    try:
        round_id = training_log.validate_round_id(round)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    runs = cq_store.list_runs(ontology_id, limit=limit, round_id=round_id)
    return {"ontology_id": ontology_id, "round_id": round_id, "runs": runs}


@app.get(
    "/api/domains/current/cq/coverage",
    tags=["通用查询"],
    summary="CQ 题干提及覆盖（只读）",
    responses={
        200: {"model": OpenEnvelope, "description": "类/属性的题干提及覆盖、未覆盖列表与未匹配锚点；字面口径，不代表解答依赖。"},
        **ERROR_400,
    },
)
def cq_mention_coverage(round: str = Query("", description="可选轮次过滤：只算该轮事件涉及的题目")):
    """哪些类/属性从未被任何 CQ 题干提到（#215，字面口径、纯读）；#467 支持按轮。"""
    ontology_id, seed = _cq_identity()
    try:
        round_id = training_log.validate_round_id(round)
        case_ids = (
            training_service.case_ids_for_round(ontology_id, round_id) if round_id else None
        )
        result = cq_coverage.coverage(current_engine(), ontology_id, seed, case_ids=case_ids)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"ontology_id": ontology_id, "round_id": round_id or "", **result}


@app.get(
    "/api/domains/current/cq/metrics",
    tags=["通用查询"],
    summary="CQ 协同与质量指标（只读）",
    responses={
        200: {"model": OpenEnvelope, "description": "填充率 / 采纳率 / 往返轮次 / 决策时延 / CQM 与质量分解；护栏无数据源时明确标注不可用。"},
    },
)
def cq_metrics(round: str = Query("", description="可选轮次过滤；空 = 全量口径")):
    """聚合北极星指标（#239）；只读，不写 metrics.jsonl；#467 支持按轮。"""
    ontology_id, seed = _cq_identity()
    try:
        result = training_service.metrics_for(
            current_engine(), ontology_id, seed, round_id=round,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"ontology_id": ontology_id, "round_id": training_log.validate_round_id(round), **result}


@app.post(
    "/api/domains/current/cq/telemetry/view",
    tags=["通用查询"],
    summary="记录一次工作台打开（指标底座）",
    responses={200: {"model": OpenEnvelope, "description": "已记录一次 workbench_viewed 事件。"}},
)
def cq_telemetry_view(payload: dict | None = Body(None)):
    """记录「打开工作台时是否有待决」用于填充率；由前端在训练页加载后调用。"""
    ontology_id, _ = _cq_identity()
    body = payload or {}
    try:
        result = training_service.training_write(
            ontology_id, "workbench_viewed",
            {"pending": bool(body.get("pending"))},
            actor_type="human", actor="web",
        )
    except training_service.TrainingError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    cq_store.record_metric(ontology_id, "cq_workbench_viewed", {
        "pending": bool(body.get("pending")),
    })
    return {"ontology_id": ontology_id, "ok": True, "event": result["event"]}


@app.post(
    "/api/domains/current/cq/cases/request",
    tags=["通用查询"],
    summary="请求智能体生成候选题",
    responses={200: {"model": OpenEnvelope, "description": "已写入 generate_cases 行动项，供智能体经 cq_resume 拉取。"}},
)
def cq_request_cases(payload: dict | None = Body(None)):
    """人只发起请求，不写题干（#243 / G11）。"""
    ontology_id, _ = _cq_identity()
    body = payload or {}
    result = training_service.request_case_generation(
        ontology_id, str(body.get("note") or ""),
        actor_type="human", actor="web",
    )
    return {"ontology_id": ontology_id, "ok": True, "action": result}


@app.post(
    "/api/domains/current/cq/actions/{action_id}/complete",
    tags=["通用查询"],
    summary="标记机器行动完成 / 失败 / 取消",
    responses={
        200: {"model": OpenEnvelope, "description": "写入 action_completed 事件；该行动从 next_actions 消失。"},
        **ERROR_400,
    },
)
def cq_action_complete(
    action_id: str = ApiPath(..., description="行动编号（action_requested 返回的 action_id）"),
    payload: dict | None = Body(None),
):
    """人也可以取消自己发起的请求（#264）；智能体执行完仍走 MCP `cq_action_complete`。"""
    ontology_id, _ = _cq_identity()
    body = payload or {}
    status = str(body.get("status") or "done")
    try:
        result = training_service.training_write(
            ontology_id, "action_completed",
            {"action_id": action_id, "status": status, "note": str(body.get("note") or "")},
            actor_type="human", actor="web",
        )
    except training_service.TrainingError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"ontology_id": ontology_id, "ok": True, **result}


@app.get(
    "/api/domains/current/cq/resume",
    tags=["通用查询"],
    summary="CQ 训练现场自举",
    responses={
        200: {"model": OpenEnvelope, "description": "状态摘要 / 上次回归 / 待决（含决策议程）/ 待跟进 / 熔断 / 迭代 / 缺口 / 下一步建议。"},
        **ERROR_400,
    },
)
def cq_resume(
    depth: str = Query("snapshot", description="snapshot（默认）或 full（附历史）"),
    since: str = Query("", description="full 时历史的时间下界（UTC ISO 秒）"),
    kinds: str = Query("", description="full 时历史类别过滤，逗号分隔"),
    limit: int = Query(200, ge=1, le=1000, description="full 时历史条数上限"),
    round: str = Query("", description="可选轮次过滤；传 __unassigned__ 查未归属的待决 / 行动"),
):
    """训练现场自举（#196）：实时聚合、不落快照；#470 支持按轮过滤待决与行动。"""
    ontology_id, seed = _cq_identity()
    try:
        result = training_service.resume(
            current_engine(), ontology_id, seed, depth=depth, since=since,
            kinds=[item for item in kinds.split(",") if item.strip()] or None,
            limit=limit, round_id=round,
        )
    except training_service.TrainingError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"ontology_id": ontology_id, **result}


@app.get(
    "/api/domains/current/cq/cases/{case_id}/events",
    tags=["通用查询"],
    summary="单题事件流（题卷）",
    responses={
        200: {"model": OpenEnvelope, "description": "该题的训练事件 + 审计 + 逐题回归 + 迭代线索，时间正序。"},
        **ERROR_400,
    },
)
def cq_case_events(
    case_id: str = ApiPath(..., description="题目稳定 id"),
    limit: int = Query(500, ge=1, le=1000, description="最多返回多少条"),
):
    """题卡「这道题的卷」（#219 / R4）：只读、按时间正序。"""
    ontology_id, seed = _cq_identity()
    data = cq_store.get_set(ontology_id)
    known = {
        str(case.get("id"))
        for case in data.get("cases") or []
        if isinstance(case, dict) and case.get("id")
    }
    if case_id not in known:
        raise HTTPException(status_code=404, detail=f"题目不存在：{case_id}")
    result = training_service.timeline(ontology_id, case_id=case_id, limit=limit)
    items = list(reversed(result["items"]))
    # #219：议程是读时推导、尚未物化的当前待决，也应在题卷里可见。
    agenda_item = next(
        (item for item in cq_agenda.build_agenda(current_engine(), ontology_id, seed)
         if item.get("case_id") == case_id),
        None,
    )
    if agenda_item is not None:
        items.append({
            "source": "training",
            "category": "decisions",
            "kind": "decision_agenda",
            "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "ref": agenda_item.get("decision_id"),
            "case_id": case_id,
            "summary": f"待决：{agenda_item.get('question') or ''}",
            "actor_type": "system",
            "actor": "cq",
            "content": agenda_item,
        })
    return {
        "ontology_id": ontology_id,
        "case_id": case_id,
        "items": items,
    }


@app.get(
    "/api/domains/current/cq/timeline",
    tags=["通用查询"],
    summary="CQ 训练时间线",
    responses={
        200: {"model": OpenEnvelope, "description": "训练事件 + 审计 + 回归历史 + 迭代档案聚合，新到旧。"},
    },
)
def cq_timeline(
    since: str = Query("", description="时间下界（UTC ISO 秒）"),
    kinds: str = Query("", description="类别 / 事件名过滤，逗号分隔（如 decisions）"),
    limit: int = Query(200, ge=1, le=1000, description="最多返回多少条"),
    offset: int = Query(0, ge=0, description="跳过多少条"),
    round: str = Query("", description="轮次过滤；传 __unassigned__ 查没有轮次的训练事件"),
):
    """只读聚合四源时间线（#197），不改任何来源。"""
    ontology_id, _ = _cq_identity()
    return {"ontology_id": ontology_id, **training_service.timeline(
        ontology_id, since=since,
        kinds=[item for item in kinds.split(",") if item.strip()] or None,
        limit=limit,
        offset=offset,
        round_id=round,
    )}


@app.get(
    "/api/domains/current/cq/rounds",
    tags=["通用查询"],
    summary="CQ 轮次清单",
    responses={
        200: {"model": OpenEnvelope, "description": "轮次清单（新到旧）、当前轮、开收次数与收口结论。"},
    },
)
def cq_rounds(
    kind: str = Query(
        "cq", description="轮类别视图：cq（缺省，CQ 训练轮）/ improvement（IR- 改进轮）/ all",
    ),
):
    """轮次清单（#466 / #467）：从事件流派生，不新增存储。

    #531：缺省只回 CQ 训练轮，改进轮不再混进 CQ 页的下拉与建议轮号计数。
    """
    ontology_id, _ = _cq_identity()
    try:
        data = training_service.list_rounds(ontology_id, kind=kind)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"ontology_id": ontology_id, **data}


@app.post(
    "/api/domains/current/cq/rounds",
    tags=["通用查询"],
    summary="开轮",
    responses={
        200: {"model": OpenEnvelope, "description": "写入 round_opened 后的轮次清单与事件。"},
        **ERROR_400,
    },
)
def cq_open_round(req: CqRoundOpenRequest):
    """开一轮（#466）：只写 `round_opened`，不引入轮次状态机。"""
    ontology_id, _ = _cq_identity()
    payload: dict = {"round_id": req.round_id}
    for key in ("snapshot_ref", "baseline", "note"):
        value = str(getattr(req, key) or "").strip()
        if value:
            payload[key] = value
    try:
        result = training_service.training_write(
            ontology_id, "round_opened", payload,
            actor_type="human", actor="web",
        )
    except training_service.TrainingError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {
        "ontology_id": ontology_id,
        **training_service.list_rounds(ontology_id),
        "event": result["event"],
    }


@app.post(
    "/api/domains/current/cq/rounds/{round_id}/close",
    tags=["通用查询"],
    summary="收轮",
    responses={
        200: {"model": OpenEnvelope, "description": "写入 round_closed 后的轮次清单与事件。"},
        **ERROR_400,
    },
)
def cq_close_round(
    round_id: str = ApiPath(..., description="要收口的轮次号"),
    req: CqRoundCloseRequest = Body(..., description="收口结论与可选说明。"),
):
    """收一轮（#466）：写 `round_closed`；收口后仍允许追加事件（弱一致）。"""
    ontology_id, _ = _cq_identity()
    payload: dict = {"round_id": round_id, "outcome": req.outcome}
    for key in ("next_round", "note"):
        value = str(getattr(req, key) or "").strip()
        if value:
            payload[key] = value
    try:
        result = training_service.training_write(
            ontology_id, "round_closed", payload,
            actor_type="human", actor="web",
        )
    except training_service.TrainingError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {
        "ontology_id": ontology_id,
        **training_service.list_rounds(ontology_id),
        "event": result["event"],
    }


@app.post(
    "/api/domains/current/cq/artifacts/export",
    tags=["通用查询"],
    summary="导出产物仓",
    responses={
        200: {"model": OpenEnvelope, "description": "导出指定轮次或全量重建后的切片与 manifest。"},
        **ERROR_400,
    },
)
def cq_artifacts_export(req: CqArtifactExportRequest):
    """#501：手动补导一轮，或从运行态全量重建产物仓（只读运行态、不写回）。"""
    ontology_id, _ = _cq_identity()
    try:
        if str(req.round_id or "").strip():
            result = artifact_repo.export_round(
                ontology_id, req.round_id,
                onto_path=str(current_engine().onto_path), trigger="manual",
            )
        else:
            result = artifact_repo.export_all(
                ontology_id, onto_path=str(current_engine().onto_path), trigger="manual",
            )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"ontology_id": ontology_id, **result}


@app.get(
    "/api/domains/current/cq/artifacts/manifest",
    tags=["通用查询"],
    summary="产物仓 manifest",
    responses={
        200: {"model": OpenEnvelope, "description": "按 timeline_id / subject_ref 建索引的产物仓 manifest。"},
    },
)
def cq_artifacts_manifest():
    """#501：只读产物仓 manifest；尚未导出时返回空结构。"""
    ontology_id, _ = _cq_identity()
    manifest = artifact_repo.read_manifest(ontology_id)
    return {
        "ontology_id": ontology_id,
        "exists": artifact_repo.manifest_path(ontology_id).is_file(),
        "manifest": manifest,
    }


@app.get(
    "/api/domains/current/cq/artifacts/replay",
    tags=["通用查询"],
    summary="按 subject 独立重放",
    responses={
        200: {"model": OpenEnvelope, "description": "仅从产物仓重放一个 subject 的事件子序列；可选与运行态对比。"},
        **ERROR_400,
    },
)
def cq_artifacts_replay(
    subject_ref: str = Query(..., min_length=1, description="subject 标识（如决策 / 行动 / 建议 / 题目 id）"),
    verify: bool = Query(True, description="是否同时对比运行态投影（运行态被清时如实标记不可用）"),
):
    """#501：判据 2 的独立重放入口。"""
    ontology_id, _ = _cq_identity()
    try:
        result = artifact_repo.replay_subject(ontology_id, subject_ref)
        if verify:
            result = {**result, "verify": artifact_repo.verify_subject(ontology_id, subject_ref)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if not result.get("found"):
        raise HTTPException(status_code=400, detail=f"产物仓里没有 subject_ref={subject_ref} 的事件")
    return {"ontology_id": ontology_id, **result}


@app.get(
    "/api/domains/current/cq/rounds/{round_id}/cases",
    tags=["通用查询"],
    summary="按轮反查题目",
    responses={
        200: {"model": OpenEnvelope, "description": "该轮事件涉及的题目 id（从事件流派生）。"},
        **ERROR_400,
    },
)
def cq_round_cases(
    round_id: str = ApiPath(..., description="轮次号；保留值 __unassigned__ 不支持"),
):
    """按轮反查涉及的题目（#467）：不改题目结构，只从事件流推导。"""
    ontology_id, _ = _cq_identity()
    try:
        case_ids = training_service.case_ids_for_round(ontology_id, round_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {
        "ontology_id": ontology_id,
        "round_id": round_id,
        "case_ids": sorted(case_ids),
        "count": len(case_ids),
    }


@app.post(
    "/api/domains/current/cq/decision",
    tags=["通用查询"],
    summary="CQ 决策反馈",
    responses={
        200: {"model": OpenEnvelope, "description": "决策动作结果；反馈状态由事件流投影判定。"},
        **ERROR_400,
    },
)
def cq_decision(req: CqDecisionRequest):
    """人提交反馈 / 提问 / 撤问（#195 / #198）：来源固定 direct，不接受状态参数。"""
    ontology_id, _ = _cq_identity()
    payload = req.model_dump()
    action = payload.pop("action")
    payload = {key: value for key, value in payload.items() if value not in ("", None)}
    try:
        result = training_service.decide(
            ontology_id, action, payload,
            actor_type="human", actor="web", source="direct",
        )
    except training_service.TrainingError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"ontology_id": ontology_id, **result}


# ---------------- 本体管理（v1.3.0：加载 / 物化 / 源码 / 导出） ----------------

@app.post(
    "/api/ontology/load",
    tags=["本体管理"],
    summary="上传并加载本体",
    responses={
        200: {
            "model": OntologyLoadResponse,
            "description": "上传后的加载结果：落盘路径、原始三元组数、类与个体数。",
        },
        **ERROR_400,
    },
)
async def load_ontology(request: Request, file: UploadFile = File(..., description="要加载的本体文件：.owl / .rdf / .xml / .ttl / .nt / .n3 / .jsonld（内容可嗅探）；加载后切换为「导入的本体」只读领域。")):
    """上传本体并加载到推理引擎（切换为「导入的本体」只读领域）。

    格式按内容嗅探（#405）：扩展名只作提示，`.ttl` / `.nt` / `.jsonld`
    与 RDF/XML 同等对待；落盘仍统一叫 `source.owl`，原文件字节不改。
    OWL/XML 不是 RDF 序列化（#546）：先明确拒绝并提示另存格式，不按
    RDF/XML 收下后静默丢数据。
    """
    original = os.path.basename(file.filename or "") or "ontology.owl"
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="上传文件为空")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        text = ""
    owl_xml = rdf_format.owl_xml_message(text, original)
    if owl_xml:
        raise HTTPException(status_code=400, detail=owl_xml)
    suffix_ok = Path(original).suffix.lower() in rdf_format.SUFFIX_FORMATS
    if not suffix_ok and not rdf_format.looks_like_rdf(data):
        raise HTTPException(
            status_code=400,
            detail=(
                f"仅支持 {rdf_format.supported_label()} 文件，"
                "或可识别为本体的 RDF 内容"
            ),
        )
    meta: dict | None = None
    created = False
    try:
        # #149：内容哈希去重 → 稳定 workspace id；同文件重复导入复用同一目录。
        meta, created = workspaces.create(data, original)
        source = workspaces.source_path(meta["id"])
        # 直接构造而不是 get_engine()：失败时不能把 reasoner.engine 的单例
        # 留在新引擎上（那会违反「运行态未被触碰」）。成功后才由 manager
        # 的 _commit 同步单例。
        engine = OntologyEngine(str(source), extensions_dir=None)
        # #119：导入即激活「导入的本体」领域——说明 / 能力 / 示例题与页头
        # 一起换成这份本体，不再保留上一个包的句柄。构建失败时旧领域原样服务。
        handle = DOMAINS.activate_imported(engine, filename=meta["original_filename"])
        workspaces.set_current(meta["id"], "imported")
        # #317：导入路径没有领域包配置，播种框架默认；已有配置不覆盖。
        _seed_cq_prompts(meta["id"])
    except Exception as exc:
        if created and meta is not None:
            workspaces.remove(meta["id"])
        raise HTTPException(status_code=400, detail=f"本体加载失败：{exc}")
    _domain_audit_from_request(request, "ontology.load", package="imported", workspace_id=meta["id"])
    return {
        "status": "ok",
        "path": str(workspaces.source_path(meta["id"])),
        "workspace_id": meta["id"],
        "domain": handle.name,
        "display_name": handle.display_name,
        "format": engine.source_format,
        "triples_before": len(engine.raw),
        "classes": len(engine.classes()),
        "individuals": engine.individual_count(),
        **_mcp_follow("imported"),
    }


def _require_imported_session() -> None:
    """会话级临时图只在「导入的本体」只读态可用（#406 的边界）。"""
    handle = DOMAINS.current()
    current = workspaces.get_current()
    if handle.name == "imported" and current and current.get("mode") == "imported":
        return
    display = getattr(handle, "display_name", None) or handle.name
    raise HTTPException(
        status_code=400,
        detail=(
            f"会话级临时图只在「导入的本体」只读态可用；当前领域「{display}」"
            "有自己的写入口（POST /api/domains/current/entities）。"
        ),
    )


@app.post(
    "/api/ontology/session-graph",
    tags=["本体管理"],
    summary="提交会话级临时图记录",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": (
                "写入内存图并重推理的统计：records / assertions / triples_added / "
                "triples_total / replace / batch_hash / applied_at；"
                "不落 extensions/、不改源文件。"
            ),
        },
        **ERROR_400,
    },
)
def session_graph_apply(request: Request, payload: dict | None = Body(None)):
    """把一批记录个体写入会话级临时图（仅导入的本体、仅进程内）。

    这是「先装本体、再逐条提记录」的输入缓冲：导入的本体文件不变，重启即失。
    只写 ABox（类型 / 对象属性 / 字面量），不改 TBox；清空用 DELETE，等价于
    从源文件重载基线，而不是逐条删三元组。

    `replace: true` 只替换本批涉及的记录名（#412）；其余记录与派生不受影响。
    actor 只从 body 取；query 出现 actor 报 400 `actor_in_query`（#417）。
    """
    _require_imported_session()
    body = payload or {}
    actor_type, actor, actor_source = _actor_from_body(body, request)
    ontology_id, _ = _cq_identity()
    try:
        ops, replace, subjects = session_graph.normalize(current_engine(), body)
        stats = session_graph.apply(
            current_engine(), ops, replace=replace, replace_subjects=subjects,
        )
    except session_graph.SessionGraphError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    batch_hash = session_graph.canonical_hash(session_graph.batch_graph(current_engine(), ops))
    record_count = len(subjects)
    applied_at = session_graph.now()
    current_engine().session_batch = {
        "batch_hash": batch_hash,
        "record_count": record_count,
        "replace": replace,
        "applied_at": applied_at,
    }
    session_graph.record_audit(
        ontology_id, "session_graph_write", actor_type=actor_type, actor=actor,
        actor_source=actor_source,
        batch_hash=batch_hash, record_count=record_count, replace=replace, **stats,
    )
    return {
        "status": "ok",
        "mode": "imported",
        "replace": replace,
        "actor_type": actor_type,
        "actor": actor,
        "batch_hash": batch_hash,
        "records": record_count,
        "applied_at": applied_at,
        **stats,
    }


@app.delete(
    "/api/ontology/session-graph",
    tags=["本体管理"],
    summary="清空会话级临时图",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": "从源文件重载基线后的三元组 / 个体数；临时个体与派生边一并归零。",
        },
        **ERROR_400,
    },
)
def session_graph_clear(
    payload: dict | None = Body(None),
    actor_type: str = Query("", description="human / agent（审计用；未传按 human）"),
    actor: str = Query("", description="操作者标识（审计用；未传按 web）"),
):
    """清空会话级临时图 = 重载基线（不逐条删三元组，避免孤儿派生边）。

    #414：DELETE 的 actor 以 query 为准，也接受 body；两处同时给且不一致时
    返回 400（`detail.error = actor_conflict`），不再静默落缺省 human/web。
    """
    _require_imported_session()
    if payload is not None and not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="DELETE 请求体应为对象")
    body = payload or {}
    query_type = str(actor_type or "").strip()
    query_actor = str(actor or "").strip()
    body_type = str(body.get("actor_type") or "").strip()
    body_actor = str(body.get("actor") or "").strip()
    _actor_conflict(query_actor, body_actor, "actor")
    _actor_conflict(query_type, body_type, "actor_type")
    if query_actor or query_type:
        actor_source = "query"
    elif body_actor or body_type:
        actor_source = "body"
    else:
        actor_source = "default"
    actor_type, actor = _cq_actor(
        query_type or body_type or "human",
        query_actor or body_actor or "web",
    )
    ontology_id, _ = _cq_identity()
    previous = getattr(current_engine(), "session_batch", None) or {}
    stats = session_graph.clear(current_engine())
    current_engine().session_batch = None
    session_graph.record_audit(
        ontology_id, "session_graph_clear", actor_type=actor_type, actor=actor,
        actor_source=actor_source,
        cleared_batch_hash=previous.get("batch_hash"),
        **stats,
    )
    return {"status": "ok", "cleared": True, **stats}


@app.get(
    "/api/ontology/session-graph/audit",
    tags=["本体管理"],
    summary="会话级临时图审计",
    responses={
        200: {"model": OpenEnvelope, "description": "会话图写入 / 清空审计（新到旧）。"},
    },
)
def session_graph_audit(
    limit: int = Query(50, ge=1, le=200, description="最多返回多少条"),
):
    """会话级临时图的写入审计（actor 不落空），只读。"""
    ontology_id, _ = _cq_identity()
    return {
        "ontology_id": ontology_id,
        "entries": session_graph.read_audit(ontology_id, limit=limit),
    }


@app.post(
    "/api/ontology/judgements",
    tags=["本体管理"],
    summary="提交判定并落成 run",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": (
                "判定 run：逐条检查的 verdict / hit_count / details，附 "
                "batch_hash（按 reasoning 选图后的规范化哈希）、reasoning、"
                "hash_scope、actor 与 summary；reasoning 缺省 none（断言图），"
                "可选 owlrl（推理闭包）。fail = 检查 SELECT 走 fail 分支，"
                "与 CQ 的「答案不符」方向相反。"
            ),
        },
        **ERROR_400,
    },
)
def judgement_run(request: Request, payload: dict | None = Body(None)):
    """跑一组判定检查，落一条最小 run（复用 `runs/judgement/`）。

    一条检查 = 一条 SPARQL SELECT。`mode=violation`（缺省）的每一行是违规；
    `mode=ok` 的每一行是「应有证据」，0 行才算不通过（#411 P1）。可以随带
    `records`（先写入会话级临时图，仅导入态）或引用最近的会话批次。

    `reasoning` 缺省 `none`（断言图）：判定问的是「数据里有什么、缺什么」，
    闭包会补 range / owl:Thing 类型，让「缺类型」类检查假阴性（#416 R7）。
    `batch_hash` 按实际查询的图算（none → 断言图，owlrl → 闭包）；
    `last_batch_hash` 另行记录最后一批，两个口径并存、各有所指。
    """
    body = payload or {}
    actor_type, actor, actor_source = _actor_from_body(body, request)
    # 缺省 none（判定问的是「数据里有什么、缺什么」）；显式 null / 布尔 / 其他
    # 值都算非法，给可操作 400（#416 R7 / 验收 6）。
    reasoning = _reasoning_param(str(body.get("reasoning", "none")))
    ontology_id, _ = _cq_identity()
    try:
        checks = judgement.normalize_checks(body)
    except judgement.JudgementError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    records = body.get("records")
    last_batch_hash: str | None = None
    if records:
        _require_imported_session()
        try:
            ops, _, subjects = session_graph.normalize(current_engine(), {"records": records})
            stats = session_graph.apply(current_engine(), ops)
        except session_graph.SessionGraphError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        last_batch_hash = session_graph.canonical_hash(session_graph.batch_graph(current_engine(), ops))
        record_count = len(subjects)
        applied_at = session_graph.now()
        current_engine().session_batch = {
            "batch_hash": last_batch_hash,
            "record_count": record_count,
            "applied_at": applied_at,
        }
        session_graph.record_audit(
            ontology_id, "session_graph_write", actor_type=actor_type, actor=actor,
            actor_source=actor_source, via="judgement", batch_hash=last_batch_hash,
            record_count=record_count, **stats,
        )
        hash_scope = "batch"
    else:
        session = getattr(current_engine(), "session_batch", None)
        if session:
            last_batch_hash = str(session.get("batch_hash") or "") or None
            record_count = int(session.get("record_count") or 0)
            hash_scope = "session"
        else:
            record_count = 0
            hash_scope = "graph"
    # #411 P2 / #416 R5：哈希覆盖实际查询的那张图——none=断言图，owlrl=闭包；
    # 最后一批另存 last_batch_hash，不能用它冒充判定范围的哈希。
    judged_graph = current_engine().g if reasoning == "owlrl" else current_engine().asserted
    batch_hash = session_graph.canonical_hash(judged_graph)

    results, outcome = judgement.run_checks(current_engine(), checks, reasoning=reasoning)
    ran_at = session_graph.now()
    run = judgement.build_run(
        run_id=judgement.run_id(ran_at),
        ran_at=ran_at,
        actor_type=actor_type,
        actor=actor,
        batch_hash=batch_hash,
        last_batch_hash=last_batch_hash,
        hash_scope=hash_scope,
        reasoning=reasoning,
        record_count=record_count,
        checks=results,
        verdict=outcome["verdict"],
        summary=outcome["summary"],
    )
    path = cq_store.save_run(ontology_id, run, kind="judgement")
    return {
        "ontology_id": ontology_id,
        **run,
        "path": f"runs/judgement/{path.name}",
    }


@app.get(
    "/api/ontology/judgements",
    tags=["本体管理"],
    summary="判定历史",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": "判定 run 历史（新到旧）；可按 batch_hash 过滤，同批重判可对照。",
        },
    },
)
def judgement_runs(
    batch_hash: str = Query("", description="只返回该批次内容哈希的 run；空 = 全部"),
    limit: int = Query(20, ge=1, le=100, description="最多返回多少条（新到旧）"),
):
    """回查判定历史；`batch_hash` 来自判定 / 会话图响应的规范化图哈希。"""
    ontology_id, _ = _cq_identity()
    runs = cq_store.list_runs(ontology_id, limit=1000, kind="judgement")
    if batch_hash:
        runs = [run for run in runs if run.get("batch_hash") == batch_hash]
    return {
        "ontology_id": ontology_id,
        "batch_hash": batch_hash or None,
        "runs": runs[:limit],
    }


@app.get(
    "/api/ontology/materialized",
    tags=["本体管理"],
    summary="物化 diff",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": (
                "物化 diff：断言图（源文件 + 会话断言）、推理新增图与统计"
                "（stats / asserted / inferred）。`triples_asserted` 是断言口径，"
                "`triples_source` 是源文件-only，`inferred_added` 与 `asserted` "
                "同属断言口径（#416 R6）。"
            ),
        },
    },
)
def materialized():
    """物化 diff：断言图（源文件 + 会话断言）+ 推理新增图 + 统计。"""
    return current_engine().materialized()


@app.get(
    "/api/ontology/proof",
    tags=["本体管理"],
    summary="单条三元组的推导依据",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": (
                "结构化证明：mode（asserted / derived / unproven）、rule、"
                "axioms、premises、conclusion；形状见 reasoner/proof.py。"
            ),
        },
    },
)
def ontology_proof(
    s: str = Query("", description="结论三元组的主体短名或 IRI；空值返回 400。"),
    p: str = Query("", description="结论三元组的谓词短名或 IRI（如 required_by / can_execute）；空值返回 400。"),
    o: str = Query("", description="结论三元组的客体短名、IRI 或字面量（如 true / 4 / 带类型字面量）；空值返回 400。"),
):
    """给定结论三元组短名，返回推导依据（通用，与领域无关）。

    与 materialized 一样不加领域守卫：generic 模式下推理照常可用，
    导入自定义本体的用户同样需要查依据。不存在的三元组由 build_proof
    返回 mode=unproven（不抛异常）；短名为空走 _uri 的 400。
    """
    _uri(s)
    _uri(p)
    _uri(o)
    return build_proof(current_engine(), s, p, o)


@app.get(
    "/api/ontology/source",
    tags=["本体管理"],
    summary="本体源码",
    responses={
        200: {
            "model": OntologySourceResponse,
            "description": (
                "当前本体原始文本与文件名；`format` / `media_type` / `extension` "
                "反映实际格式（RDF/XML / Turtle / JSON-LD 等，#405）。"
            ),
        },
        **ERROR_404,
    },
)
def ontology_source():
    """当前本体原始文本（格式见 `format`，不重新序列化）。

    本体文件缺失（如导入的本体文件被清理）时返回 404 + 结构化中文提示，
    避免前端误判"后端未启动"。#405：导入的 Turtle / JSON-LD 也原样回读，
    `format` / `media_type` / `extension` 让「原样备份」下载对得上实际格式。
    """
    try:
        filename = Path(current_engine().onto_path).name
        fmt = getattr(current_engine(), "source_format", None) or rdf_format.detect_file_format(
            current_engine().onto_path
        )
        meta = rdf_format.format_meta(fmt)
        # #132：filename 保留完整落盘名（排查对账）；display_name 去掉上传副本的
        # uuid 前缀，给 OWL 源码标题 / 原样备份下载名用。
        return {
            "filename": filename,
            "display_name": (
                workspaces.display_name_for_path(str(current_engine().onto_path))
                or display_filename(filename)
            ),
            "format": fmt,
            "media_type": meta["media_type"],
            "extension": meta["extension"],
            "content": current_engine().source_xml(),
        }
    except FileNotFoundError:
        raise HTTPException(
            status_code=404,
            detail=(
                f"当前本体文件不存在：{current_engine().onto_path}。"
                "请重新加载本体（POST /api/ontology/load）或重启服务恢复默认本体。"
            ),
        )


@app.post(
    "/api/ontology/describe",
    tags=["本体管理"],
    summary="节点 / 关系的原始三元组",
    responses={
        200: {
            "model": OntologyDescribeResponse,
            "description": "该 IRI 作主语（可选含作宾语）的全部三元组，N-Triples + 结构化列表。",
        },
        **ERROR_400,
    },
)
def describe_ontology(req: DescribeRequest):
    """按 IRI 取子图：同时覆盖对象属性与字面量（#144）。

    只读、不推理、不改图：与 `ontology_source` / `export_ontology` 同族。
    节点源码视角 = 它的全部三元组；关系源码视角 = 前端在 `triples` 里按
    predicate / object 定位那一条。短名解析失败由全局 handler 转 400。
    """
    # 前端图谱的类 id 可能来自草图模型的小写形式（agent ↔ 本体里的 Agent）：
    # 精确 / 后缀解析失败时，再按局部名大小写不敏感找一次；多个候选仍报 400。
    key = local(req.iri).lower()

    def _case_insensitive_subject() -> set:
        # 只认 IRI：物化图里可能混入以字面量作主语的泛化三元组，不能当候选。
        return {
            candidate for candidate in current_engine().g.subjects()
            if isinstance(candidate, URIRef) and local(candidate).lower() == key
        }

    try:
        subject = URIRef(current_engine().resolve(req.iri))
    except NameResolutionError:
        matches = _case_insensitive_subject()
        if len(matches) != 1:
            raise
        subject = next(iter(matches))
    else:
        if subject not in set(current_engine().g.subjects()):
            matches = _case_insensitive_subject()
            if len(matches) == 1:
                subject = next(iter(matches))
    graph = Graph()
    # 与 OWL 源码一致的 RDF/XML：沿用原图的命名空间前缀，避免出现 ns1/ns2。
    for prefix, namespace in current_engine().g.namespaces():
        graph.bind(prefix or "", namespace, replace=True)
    for triple in current_engine().g.triples((subject, None, None)):
        graph.add(triple)
    if req.include_as_object:
        for triple in current_engine().g.triples((None, None, subject)):
            graph.add(triple)

    triples = []
    for s, p, o in sorted(graph, key=lambda t: (str(t[0]), str(t[1]), str(t[2]))):
        triples.append({
            "subject": str(s),
            "predicate": str(p),
            "object": str(o),
            "object_kind": "literal" if isinstance(o, Literal) else "iri",
            "object_datatype": str(o.datatype) if isinstance(o, Literal) and o.datatype else None,
            "object_language": o.language if isinstance(o, Literal) else None,
        })
    rdfxml = graph.serialize(format="pretty-xml", encoding="utf-8")
    if isinstance(rdfxml, bytes):
        rdfxml = rdfxml.decode("utf-8")
    return {
        "iri": str(subject),
        "local_name": local(subject),
        "count": len(triples),
        "triples": triples,
        "ntriples": graph.serialize(format="nt"),
        # #144 后续：与「OWL 源码」同格式，供源码视角直接展示
        "rdfxml": rdfxml,
    }


@app.get(
    "/api/ontology/export",
    tags=["本体管理"],
    summary="导出物化本体",
    response_class=Response,
    responses={
        200: {
            "description": "物化后的完整本体文本；格式由 format 参数决定。",
            "content": {
                "text/turtle": {"schema": {"type": "string"}},
                "application/rdf+xml": {"schema": {"type": "string"}},
                "text/n3": {"schema": {"type": "string"}},
            },
        },
        **ERROR_400,
    },
)
def export_ontology(format: str = Query(
    "turtle",
    description="导出格式：turtle / rdfxml / n3；其它值返回 400。",
)):
    """导出推理后完整本体（含物化三元组）。format: turtle / rdfxml / n3。"""
    try:
        content = current_engine().export_graph(format)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    # media / 后缀按 format 如实映射：n3 不是 RDF/XML，之前归到 application/rdf+xml
    # 会让按规范生成客户端的调用方拿 XML 解析器去读 N3。
    media = {"turtle": "text/turtle", "rdfxml": "application/rdf+xml", "n3": "text/n3"}[format]
    suffix = {"turtle": "ttl", "rdfxml": "rdf", "n3": "n3"}[format]
    return Response(
        content=content,
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="ontology.{suffix}"'},
    )


# ---------------- 本体改进建议（#391 / #392：资产 / 处置 / 预检 / 要求 / 提示词） ----------------


def _advice_identity() -> str:
    """建议资产的本体标识（与 CQ 同口径）：导入态用工作区 id，安装领域用领域名。"""
    return advice_context.identity(DOMAINS.current().name)


def _advice_gate_domain() -> str:
    """预检跑闸门时的领域名；导入态显式传空串（G3/G4 无资产，如实 skipped）。"""
    handle = DOMAINS.current()
    return "" if handle.is_imported else handle.name


def _advice_detail_view(ontology_id: str, proposal_id: str) -> dict:
    data = advice_store.detail(ontology_id, proposal_id)
    item = data.get("proposal") or {}
    return {**data, "actions": advice_disposition.actions_for(item)}


def _advice_write_summary(saved: dict) -> dict:
    """写盘回执只留人能用的部分（materialized 全量不塞进建议事件流）。"""
    return {
        "mode": saved.get("mode"),
        "filename": saved.get("filename"),
        "workspace_id": saved.get("workspace_id"),
        "backup": saved.get("backup"),
        "stats": saved.get("stats"),
        "dropped_axioms": saved.get("dropped_axioms"),
        "inverse_impact": saved.get("inverse_impact"),
    }


def _source_ontology_target() -> tuple[Path, Path, str] | None:
    """运行态领域包的源码本体文件与包目录；导入态 / 无安装记录时返回 None。

    #564：回流的落点是**源码**（`examples/<name>/...`），不是运行态副本。
    安装记录里的 `source` 指向安装来源；老部署没有记录时如实放弃生成候选，
    不去猜一个目录。
    """
    handle = DOMAINS.current()
    if handle.is_imported:
        return None
    try:
        from domains.registry import installed_record

        record = installed_record(handle.name) or {}
    except Exception:  # noqa: BLE001
        record = {}
    source = str(record.get("source") or "")
    if not source:
        return None
    source_dir = Path(source)
    if not source_dir.is_dir():
        return None
    relative = str(record.get("onto_file") or "")
    target = source_dir / relative if relative else Path(handle.onto_path)
    return source_dir, target, str(handle.name)


def _runtime_package_dir() -> Path | None:
    """当前运行态领域包目录；优先取请求级快照，拿不到才回退本体文件所在目录。"""
    snap = _runtime_snapshot()
    if snap.package_dir:
        return Path(snap.package_dir)
    handle = DOMAINS.current()
    try:
        from config import load_config

        return load_config().domain_dir(handle.name)
    except Exception:  # noqa: BLE001 —— 只做路径分流，拿不到就不猜
        onto = str(getattr(current_engine(), "onto_path", "") or "")
        return Path(onto).parent if onto else None


def _candidate_kind(saved_path: Path, package_dir: Path | None) -> tuple[str, Path | None]:
    """#595：按保存路径分流候选类型。

    `.owl` → 本体补丁；运行态包内的 `rules/*` 或 `adapter.py` → 规则补丁。
    其余路径不猜，返回 ``("", None)``。规则补丁的第二个返回值是相对包目录的
    路径，调用方据此映射到源码目录。
    """
    if saved_path.suffix.lower() == ".owl":
        return "ontology_patch", None
    if package_dir is None:
        return "", None
    try:
        relative = saved_path.resolve().relative_to(package_dir.resolve())
    except (OSError, ValueError):
        return "", None
    if relative.parts and relative.parts[0] == "rules":
        return "rule_patch", relative
    if relative.parts == ("adapter.py",):
        return "rule_patch", relative
    return "", None


def _record_source_candidate(item: dict, saved: dict) -> dict | None:
    """采纳后生成源码补丁候选；写盘已成功，候选失败不反悔本次采纳。

    #595：落点按保存路径分流——本体改动生成 `ontology_patch`，落在
    `rules/*.ttl` / `rules/manifest.json` / `adapter.py` 的改动生成 `rule_patch`
    （全文替换，锚点校验与本体补丁相同）。
    """
    target_info = _source_ontology_target()
    if not target_info:
        return None
    source_dir, onto_target, domain = target_info
    saved_path = Path(str(saved.get("path") or ""))
    kind, relative = _candidate_kind(saved_path, _runtime_package_dir())
    if not kind:
        return None
    if kind == "rule_patch" and relative is not None:
        target = source_dir / relative
    else:
        target = onto_target
    try:
        from domains.release import file_content_id

        base_content_id = file_content_id(target)
        result_content_id = file_content_id(saved_path)
        content = saved_path.read_text(encoding="utf-8")
    except OSError:
        return None
    label = "规则源码" if kind == "rule_patch" else "源码本体"
    conflict = "" if target.is_file() else f"{label}不存在：{target}；请先恢复源码"
    try:
        from domains import fixation

        return fixation.create(
            kind,
            source_domain=domain,
            source_dir=source_dir,
            target_file=target,
            base_content_id=base_content_id,
            target_content_id=base_content_id,
            result_content_id=result_content_id,
            summary=f"采纳建议 {item.get('id') or ''}：{item.get('title') or item.get('note') or ''}",
            payload={"content": content, "mode": "replace"},
            proposal_id=str(item.get("id") or ""),
            conflict=conflict,
        )
    except Exception:  # noqa: BLE001 —— 候选是附加证据，不阻断已完成的采纳
        return None


def _advice_apply(item: dict):
    """构造采纳回调：预检 → 合并编辑模型 → 复用保存路径写盘 + 备份 + 重建。

    导入的本体（只读副本）只允许 `mode=new` 另存；这里不从请求体读 mode，
    因此调用方无法通过参数绕过这条约束。

    #564：非导入模式采纳后同时生成一份源码补丁候选。采纳仍写运行副本，
    但只有人工批准候选才写源码；未批准时重装会丢失，`domain drift` 会报出。
    """
    def apply() -> dict:
        result = advice_preflight.check(
            current_engine(), item.get("diff") or {},
            domain=_advice_gate_domain(), source=item.get("source"),
        )
        if not result.get("ok"):
            raise advice_disposition.ApplyBlocked(
                result.get("next") or "预检未通过，未写盘。", result,
            )
        model = advice_diff.merge(current_engine(), item.get("diff") or {})
        imported = DOMAINS.current().is_imported
        filename = f"{Path(getattr(current_engine(), 'onto_path', 'ontology')).stem}-improved.owl"
        try:
            saved = save_ontology(SaveOntologyRequest(
                model=model,
                mode="new" if imported else "overwrite",
                filename=filename,
                reason=f"采纳本体改进建议 {item.get('id') or ''}",
                proposal_id=str(item.get("id") or ""),
                actor_type="human",
                actor="web",
            ))
        except HTTPException as exc:
            raise advice_disposition.ApplyBlocked(str(exc.detail), result) from exc
        candidate = None if imported else _record_source_candidate(item, saved)
        # #622：采纳建议时确保资料 referenced_by 已登记（提交时已登记则幂等跳过）。
        try:
            refs = advice_diff.source_material_ids(item.get("source") or [])
            package_dir = _materials_snapshot()[1]
            if refs:
                for file_id in refs:
                    materials_store.add_reference(
                        package_dir, file_id, str(item.get("id") or ""),
                        domain_name=current_domain_name(),
                        actor_type="human", actor="web",
                    )
        except Exception:  # noqa: BLE001 —— 回链是旁路，不反悔已完成的采纳
            pass
        return {
            "preflight": result,
            "save": _advice_write_summary(saved),
            "candidate": candidate,
        }

    return apply


@app.get(
    "/api/domains/current/advice/context",
    tags=["通用查询"],
    summary="建议上下文（只读）",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": (
                "智能体提建议前该读到的一切：体检三数 + 分型、改进要求、"
                "组装好的提示词、可引用 IRI 摘要、待审编号与计数。"
                "纯只读：不调 infer()、不改活图。"
            ),
        },
        **ERROR_400,
    },
)
def advice_context_endpoint():
    """与 MCP `ontology_advice_context` 同一份装配（#392）。"""
    handle = DOMAINS.current()
    examples: list[dict] = []
    guide = getattr(handle, "guide", None)
    if isinstance(guide, dict):
        examples = [item for item in guide.get("examples") or [] if isinstance(item, dict)]
    try:
        return advice_context.context(current_engine(), examples, handle.name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"建议上下文无法读取：{exc}")


@app.get(
    "/api/domains/current/advice/requirements",
    tags=["通用查询"],
    summary="改进要求（当前本体）",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": "改进要求清单：原文与正面规则并列，标明来源与是否被人改过。",
        },
        **ERROR_400,
    },
)
def advice_requirements_get():
    """读改进要求；只读，不播种、不写盘。"""
    return advice_requirements.view(_advice_identity())


@app.put(
    "/api/domains/current/advice/requirements",
    tags=["通用查询"],
    summary="保存改进要求",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": "整份保存后的要求清单。",
        },
        **ERROR_400,
    },
)
def advice_requirements_save(req: AdviceRequirementsRequest, request: Request):
    """整份保存到当前本体；写操作只接受本地回环来源。"""
    _require_loopback(request)
    ontology_id = _advice_identity()
    try:
        advice_requirements.replace(ontology_id, req.items)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"改进要求无法保存：{exc}")
    return advice_requirements.view(ontology_id)


@app.get(
    "/api/domains/current/advice/requirements/candidates",
    tags=["通用查询"],
    summary="改进要求归纳候选（只读）",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": "疑似同类改进要求分组；只出候选，不写盘。",
        },
        **ERROR_400,
    },
)
def advice_requirements_candidates():
    """只读：返回疑似同类改进要求分组，不改任何资产。"""
    try:
        return advice_requirements.induction_candidates(_advice_identity())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"归纳候选无法生成：{exc}")


@app.post(
    "/api/domains/current/advice/requirements/merge",
    tags=["通用查询"],
    summary="合并改进要求（人确认后）",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": "合并后的条目；`merged_from` 指回被合并的原始条目。",
        },
        **ERROR_400,
    },
)
def advice_requirements_merge(req: AdviceRequirementsMergeRequest, request: Request):
    """人确认后把多条改进要求合并成一条；只接受本地回环来源。"""
    _require_loopback(request)
    ontology_id = _advice_identity()
    try:
        item = advice_requirements.merge(
            ontology_id, req.item_ids, text=req.text, rule=req.rule,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"改进要求无法合并：{exc}")
    return {"ontology_id": ontology_id, "item": item}


@app.get(
    "/api/domains/current/advice/prompts",
    tags=["通用查询"],
    summary="建议生成提示词配置",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": "生效配置（框架默认 → 领域包 → 工作区，逐字段深合并）与来源。",
        },
        **ERROR_400,
    },
)
def advice_prompts_get():
    """读当前本体的生效建议提示词；只读，不播种、不写盘。"""
    ontology_id = _advice_identity()
    try:
        return {
            "ontology_id": ontology_id,
            "source": advice_prompts.source(ontology_id),
            "config": advice_prompts.load(ontology_id),
        }
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"建议配置无法读取：{exc}")


@app.put(
    "/api/domains/current/advice/prompts",
    tags=["通用查询"],
    summary="保存建议生成提示词配置",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": "保存后的生效配置与来源；已提交建议不受影响。",
        },
        **ERROR_400,
    },
)
def advice_prompts_save(req: AdvicePromptsRequest, request: Request):
    """整份保存到当前本体；只写工作区覆盖，不动领域包。"""
    _require_loopback(request)
    ontology_id = _advice_identity()
    try:
        config = advice_prompts.save(ontology_id, req.config)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"建议配置无法保存：{exc}")
    return {
        "ontology_id": ontology_id,
        "source": advice_prompts.source(ontology_id),
        "config": config,
    }


@app.delete(
    "/api/domains/current/advice/prompts",
    tags=["通用查询"],
    summary="恢复默认建议生成提示词",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": "恢复默认后的生效配置与来源（删除工作区覆盖，回落到领域包 / 框架默认）。",
        },
        **ERROR_400,
    },
)
def advice_prompts_reset(request: Request):
    """删除工作区覆盖，回落到领域包 / 框架默认。"""
    _require_loopback(request)
    ontology_id = _advice_identity()
    try:
        config = advice_prompts.reset(ontology_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"建议配置无法恢复默认：{exc}")
    return {
        "ontology_id": ontology_id,
        "source": advice_prompts.source(ontology_id),
        "config": config,
    }


@app.post(
    "/api/domains/current/advice/prompts/preview",
    tags=["通用查询"],
    summary="建议提示词预览（只读）",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": "与真实提议同一拼装函数生成的完整提示词；不落盘。",
        },
        **ERROR_400,
    },
)
def advice_prompts_preview(req: AdvicePromptsPreviewRequest):
    """按草稿或已保存配置拼出完整提示词；不写盘。"""
    ontology_id = _advice_identity()
    try:
        return advice_prompts.preview(ontology_id, req.config, req.items)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"建议配置无法预览：{exc}")


@app.post(
    "/api/domains/current/advice/requests",
    tags=["通用查询"],
    summary="登记「请求提议」待办",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": "新建的待办占位卡；只登记请求，不代智能体创作。",
        },
        **ERROR_400,
    },
)
def advice_request_create(req: AdviceRequestCreate, request: Request):
    """人登记一条「请求提议」，只写结构化待办任务单。"""
    _require_loopback(request)
    try:
        created = advice_store.add_request(
            _advice_identity(),
            title=req.title,
            detail=req.detail,
            actor_type="human",
            actor="web",
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"请求提议无法登记：{exc}")
    return {"request": created}


@app.delete(
    "/api/domains/current/advice/requests/{request_id}",
    tags=["通用查询"],
    summary="撤销「请求提议」待办",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": "撤销后的请求；仍保留在资产里，标记 withdrawn。",
        },
        **ERROR_400,
    },
)
def advice_request_withdraw(
    request: Request,
    request_id: str = ApiPath(..., description="请求编号（如 R1）；不存在返回 400。"),
):
    """撤销自己登记的请求；资产保留，状态改 withdrawn。"""
    _require_loopback(request)
    try:
        return {"request": advice_store.withdraw_request(_advice_identity(), request_id)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get(
    "/api/domains/current/advice",
    tags=["通用查询"],
    summary="改进建议列表",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": (
                "建议概览：待审 / 已采纳 / 已拒绝计数、待办占位卡、按状态与类别过滤后的卡片摘要。"
            ),
        },
        **ERROR_400,
    },
)
def advice_list(
    review: str = Query("", description="按审核态过滤：none / pending / approved / rejected。"),
    status: str = Query("", description="按运营态过滤：draft / applied / archived。"),
    category: str = Query("", description="按建议类别过滤：axiom / terminology / instance / hygiene / other。"),
    request_status: str = Query(
        "",
        description=(
            "按请求状态过滤：pending（待响应）/ answered（已响应）/ withdrawn（已撤销）；"
            "空值返回待响应 + 已响应。"
        ),
    ),
):
    """按本体标识读建议列表；只读，不播种。"""
    try:
        return advice_store.view(
            _advice_identity(),
            review=review,
            status=status,
            category=category,
            request_status=request_status,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"建议列表无法读取：{exc}")


@app.get(
    "/api/domains/current/advice/{proposal_id}",
    tags=["通用查询"],
    summary="改进建议详情",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": "单条建议全文、事件流、最近一次预检结果与后端下发的可用动作。",
        },
        **ERROR_400,
    },
)
def advice_detail(proposal_id: str = ApiPath(..., description="建议编号（如 P1）；不存在返回 400。")):
    """单条建议 + 事件流 + 预检结果 + 后端下发的可用动作。"""
    try:
        return _advice_detail_view(_advice_identity(), proposal_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post(
    "/api/domains/current/advice/{proposal_id}/preflight",
    tags=["通用查询"],
    summary="执行建议预检",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": (
                "预检实测：G1–G4 + 冲突扫描 + 引擎副本预演；缺资产的闸门如实标"
                " skipped（不算通过），并只拦截本次 diff 新增的失败。"
                "无论通过与否都写回建议（不改审核态），供界面展示。"
            ),
        },
        **ERROR_400,
    },
)
def advice_preflight_run(
    request: Request,
    proposal_id: str = ApiPath(..., description="建议编号（如 P1）。"),
):
    """对已存 diff 跑预检并回写实测结果；不改审核态、不写本体。"""
    _require_loopback(request)
    ontology_id = _advice_identity()
    try:
        item = advice_store.get(ontology_id, proposal_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    result = advice_preflight.check(
        current_engine(), item.get("diff") or {},
        domain=_advice_gate_domain(), source=item.get("source"),
    )
    try:
        advice_disposition.record_preflight(ontology_id, proposal_id, result)
    except ValueError:
        pass
    return {"proposal_id": proposal_id, "preflight": result}


@app.post(
    "/api/domains/current/advice/{proposal_id}/disposition",
    tags=["通用查询"],
    summary="处置改进建议（采纳并写入 / 退回 / 拒绝 / 暂缓）",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": (
                "处置结果：实际写入的审核态 / 运营态、下一步可用动作与（采纳时的）"
                "预检 + 写盘回执。处置码封闭，枚举外返回 400。"
            ),
        },
        **ERROR_400,
    },
)
def advice_dispose(
    proposal_id: str = ApiPath(..., description="建议编号（如 P1）。"),
    req: AdviceDispositionRequest = Body(..., description="处置动作与可选说明。"),
    actor_type: str = Query("human", description="human / agent（审计用）"),
    actor: str = Query("web", description="操作者标识（审计用）"),
):
    """按处置码原子写入两层状态；采纳走预检 + 保存同一条路径。"""
    ontology_id = _advice_identity()
    try:
        item = advice_store.get(ontology_id, proposal_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    try:
        result = advice_disposition.dispose(
            ontology_id, proposal_id, req.action,
            note=req.note, actor_type=actor_type, actor=actor,
            round_id=req.round_id,
            apply=_advice_apply(item),
        )
    except advice_disposition.ApplyBlocked as exc:
        # 预检 / 写盘被拦下：状态已维持 pending+draft，返回实测供界面展示
        raise HTTPException(status_code=400, detail={
            "message": str(exc) or "预检未通过，未写盘",
            "preflight": exc.preflight,
        })
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {**result, "proposal": _advice_detail_view(ontology_id, proposal_id)["proposal"]}


@app.get(
    "/api/domains/current/advice/rounds/preview",
    tags=["通用查询"],
    summary="预览收轮判据（只读）",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": "四条判据逐条结果与推荐收口结论；只读，不写任何事件。",
        },
        **ERROR_400,
    },
)
def advice_round_preview(
    round_id: str = Query(..., description="要预览的改进轮号（如 IR-20261208-01）。"),
):
    """收轮前预览（#544）：复用与 `close_round` 同一份取数与纯函数，不写盘。"""
    try:
        return advice_rounds.preview_round(_advice_identity(), round_id)
    except (training_service.TrainingError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post(
    "/api/domains/current/advice/round/open",
    tags=["通用查询"],
    summary="开一轮图谱改进",
    responses={
        200: {"model": OpenEnvelope, "description": "写入 round_opened 后的轮次清单与事件。"},
        **ERROR_400,
    },
)
def advice_round_open(req: AdviceRoundOpenRequest, request: Request):
    """开一轮（#512）：只写 `round_opened`；轮号留空时按当日序号自动分配。"""
    _require_loopback(request)
    ontology_id = _advice_identity()
    try:
        return advice_rounds.open_round(
            ontology_id,
            round_id=req.round_id,
            note=req.note,
            baseline=req.baseline,
            snapshot_ref=req.snapshot_ref,
        )
    except (training_service.TrainingError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post(
    "/api/domains/current/advice/round/close",
    tags=["通用查询"],
    summary="收一轮图谱改进（先落判据）",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": (
                "四条判据结果、推荐 / 实际收口结论、写入的 round_closed 事件与轮次清单。"
            ),
        },
        **ERROR_400,
    },
)
def advice_round_close(req: AdviceRoundCloseRequest, request: Request):
    """收一轮（#512 / #514）：先逐条写 criterion_result，再按结果推荐收口结论。"""
    _require_loopback(request)
    ontology_id = _advice_identity()
    try:
        return advice_rounds.close_round(
            ontology_id, req.round_id, outcome=req.outcome, note=req.note,
        )
    except (training_service.TrainingError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))


# ---------------- 在线编辑（v1.4.0：编辑模型 / 保存写回 / 下载） ----------------

@app.get(
    "/api/ontology/edit-model",
    tags=["本体管理"],
    summary="读取编辑模型",
    responses={
        200: {
            "model": EditModel,
            "description": (
                "当前本体的结构化编辑模型（类 / 对象属性 / 数据属性 / 个体）。"
                "只读补充（#420）：`shapes`（SHACL 具名 NodeShape；`sh:path` 只"
                "处理简单 IRI，inverse / sequence 路径表达式跳过）、`altLabels`"
                "（skos:altLabel）、对象/数据属性的 `parent`（range 沿 "
                "rdfs:subPropertyOf 回填时的来源属性）。"
            ),
        },
    },
)
def edit_model():
    """当前本体 → 结构化编辑模型 JSON（任意 OWL 可提取，默认本体完整可编辑）。"""
    return current_engine().edit_model()


def _record_save_audit(ontology_id: str, *, context: str, **fields) -> bool:
    """写一条保存审计；失败只记日志，由调用方决定是否回滚（#502）。"""
    try:
        ontology_audit.record(ontology_id, **fields)
        return True
    except Exception:  # noqa: BLE001 —— 审计不可写时保存整体失败
        logger.exception(
            "本体保存审计写入失败（%s）：ontology_id=%s target=%s outcome=%s",
            context, ontology_id, fields.get("target"), fields.get("outcome"),
        )
        return False


def _rollback_saved_ontology(
    *,
    req: SaveOntologyRequest,
    result: dict,
    before_handle,
    previous_current: dict | None,
) -> str:
    """撤回一次已生效的保存：文件 / 工作区 / 当前指针 / 领域运行态（#502）。

    只在写盘与引擎重建都已成功、审计追加失败时调用，目标是让运行态与
    保存前逐字节一致。任何一步回滚失败都写进返回说明，便于日志追查。
    """
    notes: list[str] = []
    target_text = str(result.get("path") or "")
    target = Path(target_text) if target_text else None
    backup_text = str(result.get("backup") or "")
    backup = Path(backup_text) if backup_text else None
    workspace_id = str(result.get("workspace_id") or "")

    try:
        if backup is not None and backup.is_file() and target is not None:
            shutil.copy2(backup, target)
            notes.append("已从备份恢复原文件")
        elif req.mode == "new" and workspace_id:
            workspaces.remove(workspace_id)
            notes.append("已删除本次新建的工作区")
        elif target is not None:
            target.unlink(missing_ok=True)
            notes.append("已删除本次新文件")
    except OSError as exc:
        notes.append(f"文件回滚失败：{exc}")

    try:
        if previous_current and previous_current.get("current_id"):
            workspaces.set_current(
                str(previous_current["current_id"]),
                str(previous_current.get("mode") or "imported"),
            )
        elif workspace_id:
            workspaces.clear_current()
    except Exception as exc:  # noqa: BLE001 —— 回滚说明比异常类型更重要
        notes.append(f"当前工作区回滚失败：{exc}")

    try:
        DOMAINS.restore(before_handle)
        notes.append("运行态已恢复")
    except Exception as exc:  # noqa: BLE001
        notes.append(f"运行态回滚失败：{exc}")
    return "；".join(notes) or "无需回滚"


@app.post(
    "/api/ontology/save",
    tags=["本体管理"],
    summary="保存编辑结果",
    responses={
        200: {
            "model": OntologySaveResponse,
            "description": "保存结果：目标路径、模式、推理统计与物化 diff。",
        },
        **ERROR_400,
    },
)
def save_ontology(req: SaveOntologyRequest):
    """保存编辑结果：写盘 / 重建 / 审计在同一个事务边界内（#492 / #502）。

    审计追加失败时把文件与运行态一并回滚——宁可保存失败，也不留
    「本体已改、审计缺失」的不可追溯窗口。
    """
    ontology_id, _ = _cq_identity()
    domain = str(DOMAINS.current().name)
    before_handle = DOMAINS.current()
    previous_current = workspaces.get_current()
    before_path = Path(current_engine().onto_path) if req.mode == "overwrite" else None
    before_hash = ontology_audit.sha256_file(before_path)
    try:
        before_summary = ontology_audit.model_summary(current_engine().edit_model())
    except Exception:  # noqa: BLE001 —— 摘要失败不阻断保存
        before_summary = {}
    try:
        result = _save_ontology_impl(req)
    except HTTPException as exc:
        _record_save_audit(
            ontology_id, context="被拦截", domain=domain,
            target=str(before_path or req.filename or ""),
            mode=req.mode, actor_type=req.actor_type, actor=req.actor,
            reason=req.reason, proposal_id=req.proposal_id,
            outcome="blocked", before_hash=before_hash,
            before_summary=before_summary,
            detail=str(getattr(exc, "detail", exc)),
        )
        raise
    except Exception as exc:  # noqa: BLE001 —— 未预期失败同样留痕
        _record_save_audit(
            ontology_id, context="异常", domain=domain,
            target=str(before_path or req.filename or ""),
            mode=req.mode, actor_type=req.actor_type, actor=req.actor,
            reason=req.reason, proposal_id=req.proposal_id,
            outcome="blocked", before_hash=before_hash,
            before_summary=before_summary, detail=str(exc),
        )
        raise
    target_text = str(result.get("path") or "")
    target = Path(target_text) if target_text else None
    recorded = _record_save_audit(
        ontology_id, context="成功", domain=domain,
        target=str(target_text or before_path or ""),
        mode=str(result.get("mode") or req.mode),
        actor_type=req.actor_type, actor=req.actor,
        reason=req.reason, proposal_id=req.proposal_id,
        outcome="ok", before_hash=before_hash,
        after_hash=ontology_audit.sha256_file(target),
        before_summary=before_summary,
        after_summary=ontology_audit.model_summary(req.model.model_dump()),
        detail=f"backup={result.get('backup') or ''}",
    )
    if not recorded:
        rollback = _rollback_saved_ontology(
            req=req, result=result,
            before_handle=before_handle,
            previous_current=previous_current,
        )
        raise HTTPException(
            status_code=500,
            detail=(
                "保存审计写入失败，本次保存已回滚，本体未被改动"
                f"（{rollback}）。请检查工作区审计目录是否可写、磁盘是否已满。"
            ),
        )
    return result


def _save_ontology_impl(req: SaveOntologyRequest):
    """保存编辑结果：编辑模型 → RDF/XML 写盘 → 重建引擎 + 重推理。

    mode=new    另存到 data/uploads/（切换为「导入的本体」只读领域）；
    mode=overwrite  覆盖当前已加载本体（默认本体覆盖后领域推理保留）；
                    导入的本体（只读副本）拒绝覆盖，只能另存（#128）。

    无损往返（#108）：model_to_rdf 以当前断言图为底图，只改编辑模型建模到的
    部分，未建模的公理 / 注释 / datatype 原样保留。写盘前把目标文件备份到
    backups/<timestamp>/；重建失败时从备份恢复，不再删除唯一副本。
    """
    # #128：「导入的本体」对用户承诺只读。前端已置灰覆盖入口，后端再挡一道：
    # 直接调 API 也不能把上传副本写掉（覆盖后引擎重建会把它变成当前本体，
    # 用户以为在改草稿，实际改的是服务端唯一副本）。
    if req.mode == "overwrite" and DOMAINS.current().is_imported:
        raise HTTPException(
            status_code=400,
            detail="导入的本体是只读副本，不能覆盖原文件；请用「生成新本体文件」另存后再使用。",
        )
    try:
        content = current_engine().model_to_rdf(req.model.model_dump())
        dropped_axioms = list(getattr(current_engine(), "last_dropped_axioms", []) or [])
        inverse_impact = getattr(current_engine(), "last_inverse_impact", None) or {
            "removed_pairs": [], "inferred_triples": 0,
        }
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"编辑模型非法：{exc}")

    # 文件名安全：仅 basename + 白名单扩展名（防路径穿越 / 任意文件写入）
    workspace_meta: dict | None = None
    workspace_created = False
    if req.mode == "overwrite":
        target = Path(current_engine().onto_path)
    else:
        raw_name = os.path.basename(req.filename or "")
        if not raw_name.lower().endswith((".owl", ".rdf", ".xml")):
            raw_name = f"{raw_name.rsplit('.', 1)[0] if '.' in raw_name else raw_name or 'edited'}.owl"
            if not raw_name.endswith(".owl"):
                raw_name = "edited.owl"
        # #149：另存也进工作区；内容哈希去重，同内容复用同一稳定 id。
        workspace_meta, workspace_created = workspaces.create(
            content.encode("utf-8"), raw_name,
        )
        target = workspaces.source_path(workspace_meta["id"])

    # 写盘前备份（#108）：目标文件已存在时先复制到 backups/<timestamp>/，
    # 重建失败才能把原文件恢复回去——旧实现失败时 unlink()，等于删掉唯一副本。
    backup: Path | None = None
    try:
        backup = _backup_ontology(target)
    except OSError as exc:
        raise HTTPException(status_code=400, detail=f"保存前备份失败（未改动原文件）：{exc}")

    try:
        _write_ontology_file(target, content)
    except OSError as exc:
        raise HTTPException(status_code=400, detail=f"保存失败：{exc}")

    # 重建引擎（绕过单例缓存：直接构造新实例）并重绑定运行态。
    # 构造与激活都放在同一个失败恢复块里：另存/覆盖要么整体生效，要么
    # 回到保存前的文件与领域，不能留下「文件写了、领域没换」的半套状态。
    try:
        # #608：静态领域覆盖保存后重建必须重新注入题集夹具。此前这里直接
        # 构造引擎，漏了 `graph_hook`，保存一次边界例载体就消失（回归从
        # 25 pass 掉到 22 pass）。另存新本体走导入态（没有领域包），维持
        # 直接构造——导入的本体本来就没有夹具。
        if req.mode == "overwrite" and not DOMAINS.current().is_imported:
            new_engine = engine_for_domain(
                DOMAINS.current().name, str(target),
                package_dir=DOMAINS.package_dir(),
                extensions_dir=None,
            )
        else:
            new_engine = OntologyEngine(str(target), extensions_dir=None)
        if new_engine.onto_path == DOMAINS.current().onto_path:
            # 覆盖当前本体：预置包重建适配器；导入的本体重建说明 + 示例题。
            DOMAINS.rebind(new_engine)
        else:
            # 另存到工作区：与导入同一条路径——激活「导入的本体」领域，
            # 说明 / 能力 / 页头一起换（#119），不再停在旧包的通用模式。
            DOMAINS.activate_imported(
                new_engine,
                filename=(workspace_meta or {}).get("original_filename") or target.name,
            )
            if workspace_meta is not None:
                workspaces.set_current(workspace_meta["id"], "imported")
                # #317：另存新本体同样按导入态播种；已有配置不覆盖。
                _seed_cq_prompts(workspace_meta["id"])
    except Exception as exc:
        if backup is not None:
            try:
                shutil.copy2(backup, target)
                restored = f"已从备份恢复原文件（备份在 {backup}）"
            except OSError as restore_exc:
                restored = f"备份恢复失败，原文件备份在 {backup}：{restore_exc}"
        elif workspace_meta is not None and workspace_created:
            workspaces.remove(workspace_meta["id"])
            restored = "已删除本次新建的工作区"
        else:
            target.unlink(missing_ok=True)
            restored = "已删除本次新文件"
        raise HTTPException(status_code=400, detail=f"保存后加载失败（{restored}）：{exc}")

    materialized = new_engine.materialized()
    return {
        "status": "ok",
        "path": str(target),
        "filename": (workspace_meta or {}).get("original_filename") or Path(target).name,
        "workspace_id": (workspace_meta or {}).get("id"),
        "mode": req.mode,
        "backup": str(backup) if backup is not None else None,
        "dropped_axioms": dropped_axioms,
        "inverse_impact": inverse_impact,
        "stats": {
            "triples_before": materialized["stats"]["triples_asserted"],
            "triples_after": materialized["stats"]["triples_materialized"],
            "inferred_added": materialized["stats"]["inferred_added"],
            "classes": len(new_engine.classes()),
            "individuals": new_engine.individual_count(),
        },
        "materialized": materialized,
    }


@app.get(
    "/api/ontology/audit",
    tags=["本体管理"],
    summary="本体保存审计",
    responses={
        200: {"model": OpenEnvelope, "description": "按时间倒序的本体保存历史；失败 / 被拦截也记录。"},
    },
)
def ontology_save_audit(
    domain: str = Query("", description="可选：按领域名过滤"),
    ontology_id: str = Query("", description="可选：按工作区 id 过滤；空 = 当前身份"),
    path: str = Query("", description="可选：按本体文件路径精确过滤"),
    proposal_id: str = Query("", description="可选：按触发保存的建议编号过滤"),
    limit: int = Query(50, ge=1, le=500, description="最多返回多少条（新到旧）"),
):
    """本体保存审计（#492）：成功与拦截都留痕，before/after 用内容哈希。"""
    current_id, _ = _cq_identity()
    target_id = str(ontology_id or current_id)
    return {
        "ontology_id": target_id,
        "entries": ontology_audit.read(
            target_id, limit=limit, domain=domain, target=path,
            proposal_id=proposal_id,
        ),
    }


@app.get(
    "/api/ontology/download",
    tags=["本体管理"],
    summary="下载本体文件",
    response_class=FileResponse,
    responses={
        200: {
            "description": "data/uploads/ 下保存的本体文件原内容。",
            "content": {
                "application/rdf+xml": {"schema": {"type": "string", "format": "binary"}},
            },
        },
        **ERROR_404,
    },
)
def download_ontology(
    name: str = Query(
        "",
        description="data/uploads/ 下的文件名，或工作区原始文件名；只接受 basename（防路径穿越）。",
    ),
    workspace_id: str = Query(
        "",
        description="工作区 id（#149）：优先按 id 下载 workspaces/<id>/source.owl。",
    ),
):
    """下载保存的本体文件：优先工作区，其次兼容旧的 data/uploads/。"""
    if workspace_id:
        meta = workspaces.read_meta(workspace_id)
        path = workspaces.source_path(workspace_id)
        if meta is not None and path.is_file():
            return FileResponse(
                path,
                media_type="application/rdf+xml",
                filename=meta.get("original_filename") or f"{workspace_id}.owl",
            )
        raise HTTPException(status_code=404, detail=f"工作区文件不存在：{workspace_id}")
    safe = os.path.basename(name)
    path = UPLOAD_DIR / safe
    if not path.is_file():
        raise HTTPException(status_code=404, detail=f"文件不存在：{safe}")
    return FileResponse(
        path,
        media_type="application/rdf+xml",
        filename=safe,
    )


# ---------------- 本体管理（002 批次：热重载 / 状态 / 一致性） ----------------

@app.post(
    "/api/ontology/reload",
    tags=["本体管理"],
    summary="热重载本体",
    responses={
        200: {
            "model": OntologyReloadResponse,
            "description": "重载结果：本体文件名、三元组数、个体数与耗时。",
        },
        **ERROR_400,
    },
)
def reload_ontology():
    """热重载（REQ-01.1）：重新加载核心 + extensions/ 全部增量并推理。

    原子性：新引擎构造 + 推理全部成功后才替换运行态；失败返回 400，
    旧状态继续可用（替换是整体句柄替换，在途查询不受影响）。
    """
    import time as _time
    t0 = _time.monotonic()
    try:
        handle = DOMAINS.reload_ontology()
    except (DomainContractError, ValueError, OSError) as exc:
        raise HTTPException(status_code=400, detail=f"重载失败（旧状态保持可用）：{exc}")
    elapsed = round((_time.monotonic() - t0) * 1000, 2)
    if not handle.is_imported:
        workspaces.clear_current()
    new_engine = handle.engine
    return {
        "status": "ok",
        "loaded": os.path.basename(new_engine.onto_path),
        "triples": len(new_engine.g),
        "individuals": new_engine.individual_count(),
        "elapsed_ms": elapsed,
    }


# ---------------- 资料管理（#622：领域包 materials/ 资产） ----------------


@app.exception_handler(materials_store.MaterialError)
async def _material_error(request, exc: materials_store.MaterialError):
    """资料业务错误 → 结构化 detail（404 仅用于资料不存在，其余 400）。"""
    status = 404 if exc.code == "NOT_FOUND" else 400
    return JSONResponse(status_code=status, content={"detail": exc.payload()})


@app.exception_handler(ExtractionError)
async def _extraction_error(request, exc: ExtractionError):
    """抽取 / 评分业务错误 → 结构化 detail（404 仅用于资源不存在，其余 400）。"""
    status = 404 if exc.code == "NOT_FOUND" else 400
    return JSONResponse(status_code=status, content={"detail": exc.payload()})


def _materials_snapshot():
    """资料接口的根：请求级快照里的当前安装领域包目录（#550 / #622）。"""
    snap = _runtime_snapshot()
    if not snap.domain_mode:
        raise HTTPException(
            status_code=400,
            detail="当前为通用模式；资料管理仅在已安装领域下可用。",
        )
    if not snap.package_dir:
        raise HTTPException(
            status_code=400,
            detail="当前领域没有可写的领域包目录（导入的本体不带资料区）。",
        )
    return snap, Path(snap.package_dir)


def _check_material_epoch(request: Request, explicit: str = "") -> None:
    """写操作落地前校验 epoch：旧 epoch 返回 409 + 当前领域名（#622）。"""
    supplied = (
        str(explicit or "").strip()
        or str(request.headers.get("x-domain-epoch") or "").strip()
        or str(request.query_params.get("epoch") or "").strip()
    )
    if not supplied:
        return
    snap = _runtime_snapshot()
    if supplied != snap.epoch:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "EPOCH_MISMATCH",
                "message": (
                    f"领域已切换为 {snap.domain_name}（当前 epoch {snap.epoch}），"
                    f"请求携带的旧 epoch {supplied} 已失效；请刷新资料页后重试。"
                ),
                "domain": snap.domain_name,
                "current_domain": snap.domain_name,
                "current_epoch": snap.epoch,
                "epoch": supplied,
            },
        )


def _materials_write_guard(request: Request, epoch: str = "") -> tuple[Any, Path]:
    _require_loopback(
        request,
        message="资料的上传 / 删除 / 转换 / 标签修改只能在本地回环地址操作；请在本机工作台或本机 API 调用中执行。",
    )
    _check_material_epoch(request, epoch)
    return _materials_snapshot()


def _material_response(snap, payload: dict) -> dict:
    return {**payload, "domain": snap.domain_name, "epoch": snap.epoch}


@app.get(
    "/api/domains/current/materials",
    tags=["资料管理"],
    summary="资料清单",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": "当前领域资料台账（可按 format / track / tag / status 过滤），响应带 domain 与 epoch。",
        },
        **ERROR_400,
    },
)
def materials_list(
    format: str = Query("", description="按格式过滤：txt / md / sql / json / docx / html / xlsx / csv / pdf。"),
    track: str = Query("", description="按处理轨过滤：inline / convert。"),
    tag: str = Query("", description="按标签精确过滤。"),
    status: str = Query("", description="按转换状态过滤：native / converted / failed。"),
):
    """只读：列出资料；随请求级快照解析当前领域包。"""
    snap, package_dir = _materials_snapshot()
    data = materials_store.list_materials(
        package_dir, format=format, track=track, tag=tag, status=status,
    )
    return _material_response(snap, data)


@app.post(
    "/api/domains/current/materials",
    tags=["资料管理"],
    summary="上传资料",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": "登记结果：material 台账条目与 duplicate（sha256 幂等命中时为 true），响应带 domain 与 epoch。",
        },
        **ERROR_400,
    },
)
async def materials_upload(
    request: Request,
    file: UploadFile = File(..., description="待上传资料；支持 txt / md / sql / json / docx / html / xlsx / csv / pdf。"),
    tags: str = Form("", description="可选标签，逗号分隔。"),
    epoch: str = Form("", description="可选：前端持有的领域 epoch；不一致返回 409。"),
):
    """人工上传资料（仅回环来源）：扩展名 + magic bytes 嗅探，双轨处理，sha256 幂等。"""
    snap, package_dir = _materials_write_guard(request, epoch)
    payload = await file.read()
    result = materials_store.add_material(
        package_dir,
        file.filename or "",
        payload,
        tags=tags,
        domain_name=snap.domain_name,
        actor_type="human",
        actor="web",
    )
    return _material_response(snap, result)


@app.get(
    "/api/domains/current/materials/search",
    tags=["资料管理"],
    summary="检索资料",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": "关键词级命中列表（含片段与命中位置），响应带 domain 与 epoch。",
        },
        **ERROR_400,
    },
)
def materials_search(
    q: str = Query("", description="关键词（匹配编号 / 文件名 / 标签 / 正文；空串返回全部摘要）。"),
    query: str = Query("", description="关键词别名（与 q 等价，q 优先）。"),
    limit: int = Query(20, ge=1, le=200, description="返回条数上限（1–200）。"),
    format: str = Query("", description="按格式过滤。"),
    track: str = Query("", description="按处理轨过滤：inline / convert。"),
):
    """只读：关键词检索资料。"""
    snap, package_dir = _materials_snapshot()
    data = materials_store.search_materials(
        package_dir, q or query, limit=limit, format=format, track=track,
    )
    return _material_response(snap, data)


@app.get(
    "/api/domains/current/materials/{file_id}",
    tags=["资料管理"],
    summary="资料详情",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": "单份资料的完整台账条目，响应带 domain 与 epoch。",
        },
        **ERROR_404,
    },
)
def materials_detail(file_id: str = ApiPath(..., description="资料编号（如 mat_0001）；不存在返回 404。")):
    """只读：读台账中的单份资料。"""
    snap, package_dir = _materials_snapshot()
    item = materials_store.get_material(package_dir, file_id)
    return _material_response(snap, {"material": item})


@app.delete(
    "/api/domains/current/materials/{file_id}",
    tags=["资料管理"],
    summary="删除资料",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": "删除回执：被移除的台账条目，响应带 domain 与 epoch。",
        },
        **ERROR_400,
    },
)
def materials_delete(
    request: Request,
    file_id: str = ApiPath(..., description="资料编号（如 mat_0001）。"),
    epoch: str = Query("", description="可选：前端持有的领域 epoch；不一致返回 409。"),
):
    """人工删除资料（仅回环来源）：台账 + raw + md + derived 一并移除。"""
    snap, package_dir = _materials_write_guard(request, epoch)
    result = materials_store.delete_material(
        package_dir, file_id, domain_name=snap.domain_name,
        actor_type="human", actor="web",
    )
    return _material_response(snap, result)


@app.get(
    "/api/domains/current/materials/{file_id}/content",
    tags=["资料管理"],
    summary="读取资料正文",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": (
                "资料正文：convert 轨默认读 md 产物（?format=raw 读原件），"
                "inline 轨逐字返回原件文本；响应带 domain 与 epoch。"
            ),
        },
        **ERROR_404,
    },
)
def materials_content(
    file_id: str = ApiPath(..., description="资料编号（如 mat_0001）。"),
    format: str = Query("", description="读取形态：空 / md = 转换产物，raw = 原始件。"),
):
    """只读：返回可预览的资料正文。"""
    snap, package_dir = _materials_snapshot()
    result = materials_store.read_material(package_dir, file_id, format=format)
    return _material_response(snap, result)


@app.post(
    "/api/domains/current/materials/{file_id}/convert",
    tags=["资料管理"],
    summary="重新转换资料",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": "重新执行 convert 轨转换的结果（inline 轨拒绝），响应带 domain 与 epoch。",
        },
        **ERROR_400,
    },
)
def materials_convert(
    request: Request,
    file_id: str = ApiPath(..., description="资料编号（如 mat_0001）。"),
    force: bool = Query(False, description="即使已是 converted 也强制重转。"),
    epoch: str = Query("", description="可选：前端持有的领域 epoch；不一致返回 409。"),
):
    """人工触发资料重转（仅回环来源）。"""
    snap, package_dir = _materials_write_guard(request, epoch)
    result = materials_store.convert_material(
        package_dir, file_id, domain_name=snap.domain_name,
        actor_type="human", actor="web", force=force,
    )
    return _material_response(snap, result)


@app.put(
    "/api/domains/current/materials/{file_id}/tags",
    tags=["资料管理"],
    summary="更新资料标签",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": "更新后的资料台账条目，响应带 domain 与 epoch。",
        },
        **ERROR_400,
    },
)
def materials_tags(
    request: Request,
    file_id: str = ApiPath(..., description="资料编号（如 mat_0001）。"),
    req: MaterialTagsRequest = Body(..., description="新的标签列表与可选 epoch。"),
):
    """人工修改资料标签（仅回环来源）。"""
    snap, package_dir = _materials_write_guard(request, req.epoch)
    result = materials_store.update_tags(package_dir, file_id, req.tags)
    return _material_response(snap, result)


# ---------------- 语义抽取与原料评分（#623 / #624） ----------------


def _extraction_snapshot():
    """抽取接口的根：当前安装领域包目录（导入 / 通用模式 400）。"""
    snap = _runtime_snapshot()
    if not snap.domain_mode:
        raise HTTPException(
            status_code=400,
            detail="当前为通用模式；语义抽取仅在已安装领域下可用。",
        )
    if not snap.package_dir:
        raise HTTPException(
            status_code=400,
            detail="当前领域没有可用的领域包目录（导入的本体不带资料区，无法使用语义抽取）。",
        )
    return snap, Path(snap.package_dir)


def _check_extraction_epoch(request: Request, explicit: str = "") -> None:
    """抽取写操作 epoch 校验：旧 epoch 返回 409 + 当前领域名。"""
    supplied = (
        str(explicit or "").strip()
        or str(request.headers.get("x-domain-epoch") or "").strip()
        or str(request.query_params.get("epoch") or "").strip()
    )
    if not supplied:
        return
    snap = _runtime_snapshot()
    if supplied != snap.epoch:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "EPOCH_MISMATCH",
                "message": (
                    f"领域已切换为 {snap.domain_name}（当前 epoch {snap.epoch}），"
                    f"请求携带的旧 epoch {supplied} 已失效；请刷新后重试。"
                ),
                "domain": snap.domain_name,
                "current_domain": snap.domain_name,
                "current_epoch": snap.epoch,
                "epoch": supplied,
            },
        )


def _extraction_write_guard(request: Request, epoch: str = "") -> tuple[Any, Path]:
    _require_loopback(
        request,
        message="抽取提示词 / 评分配置与原料人审写操作只能在本地回环地址操作；请在本机工作台或本机 API 调用中执行。",
    )
    _check_extraction_epoch(request, epoch)
    return _extraction_snapshot()


def _extraction_identity(snap) -> str:
    return extraction_store.identity(snap.domain_name)


def _extraction_material_ids(package_dir: Path, material_ids: list[str] | None) -> list[str]:
    ids = [str(item).strip() for item in (material_ids or []) if str(item).strip()]
    if ids:
        return ids
    try:
        listed = materials_store.list_materials(package_dir)
        return [
            str(item.get("file_id") or "")
            for item in (listed.get("materials") or [])
            if item.get("file_id")
        ]
    except Exception:  # noqa: BLE001
        return []


def _extraction_prompts_view(snap, package_dir: Path, config: dict | None = None) -> dict:
    ontology_id = _extraction_identity(snap)
    spec = extraction_schema.load_spec(package_dir)
    return {
        "ontology_id": ontology_id,
        "domain": snap.domain_name,
        "epoch": snap.epoch,
        "source": extraction_prompts.source(ontology_id),
        "config": config if config is not None else extraction_prompts.load(ontology_id, spec),
        "editable_fields": list(extraction_prompts.EDITABLE_KEYS),
        "readonly_fields": list(extraction_prompts.READONLY_KEYS),
    }


@app.get(
    "/api/domains/current/extraction/prompts",
    tags=["语义抽取"],
    summary="抽取提示词配置",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": (
                "生效配置（框架默认 → 领域包 → 工作区三层合并）与来源；"
                "editable_fields 为「怎么抽」可编辑段，readonly_fields 为由 schema / "
                "领域 extraction_spec.json 派生的只读契约段；响应带 domain 与 epoch。"
            ),
        },
        **ERROR_400,
    },
)
def extraction_prompts_get():
    """读当前本体的生效抽取提示词；只读，不播种、不写盘。"""
    snap, package_dir = _extraction_snapshot()
    return _extraction_prompts_view(snap, package_dir)


@app.put(
    "/api/domains/current/extraction/prompts",
    tags=["语义抽取"],
    summary="保存抽取提示词配置",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": "保存后的生效配置与来源；只写工作区覆盖，只读契约段提交不一致会 400。",
        },
        **ERROR_400,
    },
)
def extraction_prompts_save(req: ExtractionPromptsRequest, request: Request):
    """整份保存到当前工作区；只写可编辑段，不动领域包。"""
    snap, package_dir = _extraction_write_guard(request, req.epoch)
    ontology_id = _extraction_identity(snap)
    spec = extraction_schema.load_spec(package_dir)
    config = extraction_prompts.save(ontology_id, req.config, spec=spec)
    return _extraction_prompts_view(snap, package_dir, config)


@app.delete(
    "/api/domains/current/extraction/prompts",
    tags=["语义抽取"],
    summary="恢复默认抽取提示词",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": "恢复默认后的生效配置与来源（删除工作区覆盖，回落到领域包 / 框架默认）。",
        },
        **ERROR_400,
    },
)
def extraction_prompts_reset(
    request: Request,
    epoch: str = Query("", description="可选：前端持有的领域 epoch；不一致返回 409。"),
):
    """删除工作区覆盖，回落到领域包 / 框架默认。"""
    snap, package_dir = _extraction_write_guard(request, epoch)
    ontology_id = _extraction_identity(snap)
    spec = extraction_schema.load_spec(package_dir)
    config = extraction_prompts.reset(ontology_id, spec=spec)
    return _extraction_prompts_view(snap, package_dir, config)


@app.post(
    "/api/domains/current/extraction/prompts/preview",
    tags=["语义抽取"],
    summary="抽取提示词预览（只读）",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": (
                "按草稿或已保存配置拼装后的完整输入包（提示词 + 资料片段 + schema），不落盘；"
                "响应带 domain 与 epoch。"
            ),
        },
        **ERROR_400,
    },
)
def extraction_prompts_preview(req: ExtractionPromptsPreviewRequest):
    """按草稿或已保存配置拼出完整提示词与资料片段；不写盘。"""
    snap, package_dir = _extraction_snapshot()
    ontology_id = _extraction_identity(snap)
    spec = extraction_schema.load_spec(package_dir)
    ids = _extraction_material_ids(package_dir, req.material_ids)
    data = extraction_prompts.preview(
        ontology_id,
        req.config,
        material_ids=ids,
        package_dir=package_dir,
        spec=spec,
    )
    return {**data, "domain": snap.domain_name, "epoch": snap.epoch}


def _extraction_scoring_view(snap, package_dir: Path, config: dict | None = None) -> dict:
    ontology_id = _extraction_identity(snap)
    active = config if isinstance(config, dict) else extraction_scoring.load_config(ontology_id)
    return {
        "ontology_id": ontology_id,
        "domain": snap.domain_name,
        "epoch": snap.epoch,
        "source": extraction_scoring.source(ontology_id),
        "config": active,
        "weights": active.get("weights"),
        "thresholds": active.get("thresholds"),
        "labels": active.get("labels"),
        "default_config": extraction_scoring.default_config(),
    }


@app.get(
    "/api/domains/current/extraction/scoring",
    tags=["语义抽取"],
    summary="原料评分配置",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": (
                "生效评分配置（框架默认 → 领域包 → 工作区三层合并）：权重 D1–D5、"
                "阈值 recommend / manual、标签映射与各维度映射表；响应带 domain 与 epoch。"
            ),
        },
        **ERROR_400,
    },
)
def extraction_scoring_get():
    """读当前本体的生效评分配置；只读，不播种、不写盘。"""
    snap, package_dir = _extraction_snapshot()
    return _extraction_scoring_view(snap, package_dir)


@app.put(
    "/api/domains/current/extraction/scoring",
    tags=["语义抽取"],
    summary="保存原料评分配置",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": "保存后的生效配置与来源；权重总和须大于 0、阈值须满足 0 ≤ manual ≤ recommend ≤ 100。",
        },
        **ERROR_400,
    },
)
def extraction_scoring_save(req: ExtractionScoringRequest, request: Request):
    """整份保存到当前工作区；只写工作区覆盖，不动领域包。"""
    snap, package_dir = _extraction_write_guard(request, req.epoch)
    ontology_id = _extraction_identity(snap)
    config = extraction_scoring.save_config(ontology_id, req.config)
    return _extraction_scoring_view(snap, package_dir, config)


@app.delete(
    "/api/domains/current/extraction/scoring",
    tags=["语义抽取"],
    summary="恢复默认原料评分配置",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": "恢复默认后的生效配置与来源（删除工作区覆盖，回落到领域包 / 框架默认）。",
        },
        **ERROR_400,
    },
)
def extraction_scoring_reset(
    request: Request,
    epoch: str = Query("", description="可选：前端持有的领域 epoch；不一致返回 409。"),
):
    """删除工作区覆盖，回落到领域包 / 框架默认。"""
    snap, package_dir = _extraction_write_guard(request, epoch)
    ontology_id = _extraction_identity(snap)
    config = extraction_scoring.reset_config(ontology_id)
    return _extraction_scoring_view(snap, package_dir, config)


@app.post(
    "/api/domains/current/extraction/scoring/preview",
    tags=["语义抽取"],
    summary="原料评分预览（只读）",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": "按草稿或生效权重重算的样例条目（含五维分数 / 依据 / 合成分 / 三级标签），不落盘。",
        },
        **ERROR_400,
    },
)
def extraction_scoring_preview(req: ExtractionScoringPreviewRequest):
    """对样例条目按草稿或生效权重重算展示；不落盘。"""
    snap, package_dir = _extraction_snapshot()
    ontology_id = _extraction_identity(snap)
    spec = extraction_schema.load_spec(package_dir)
    data = extraction_scoring.preview(
        ontology_id,
        req.config,
        req.items or None,
        package_dir=package_dir,
        spec=spec,
        engine=snap.engine,
    )
    return {**data, "domain": snap.domain_name, "epoch": snap.epoch}


@app.get(
    "/api/domains/current/extracts",
    tags=["语义抽取"],
    summary="原料审核列表",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": (
                "原料草稿清单（默认按合成分降序），带 stale 实时投影、五态与标签计数；"
                "支持按 status / category / label / source_doc / q 过滤；响应带 domain 与 epoch。"
            ),
        },
        **ERROR_400,
    },
)
def extraction_extracts_list(
    status: str = Query("", description="按状态过滤（可逗号分隔）：raw / reviewed / adopted / discarded / stale / superseded。"),
    category: str = Query("", description="按分类过滤：rule / process / terminology / caliber 或领域扩展分类。"),
    label: str = Query("", description="按机器标签过滤：推荐入库 / 需人工判断 / 不建议入库。"),
    source_doc: str = Query("", description="按来源资料编号过滤（如 mat_0001）。"),
    file_id: str = Query("", description="source_doc 的别名。"),
    q: str = Query("", description="关键词（匹配编号 / 分类 / evidence / payload / 来源）。"),
    sort: str = Query("composite", description="排序：composite（默认，合成分降序）/ id / status / stale。"),
    refresh: bool = Query(True, description="是否先执行 stale 两档检测并刷新状态（默认 true）。"),
):
    """只读（带 stale 检测）：列出原料草稿与评分摘要。"""
    snap, package_dir = _extraction_snapshot()
    ontology_id = _extraction_identity(snap)
    data = extraction_store.list_extracts(
        ontology_id,
        package_dir=package_dir,
        status=status,
        category=category,
        label=label,
        source_doc=source_doc,
        file_id=file_id,
        q=q,
        sort=sort,
        refresh=refresh,
    )
    return {**data, "domain": snap.domain_name, "epoch": snap.epoch}


@app.post(
    "/api/domains/current/extracts/batch",
    tags=["语义抽取"],
    summary="原料批量流转 / 改判",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": (
                "批量流转回执：updated 为更新后的原料视图；与机器标签相左的处置写 "
                "disposition_changed 事件；响应带 domain 与 epoch。"
            ),
        },
        **ERROR_400,
    },
)
def extraction_extracts_batch(req: ExtractionBatchRequest, request: Request):
    """人工批量流转原料（人审 / stale 三处置 / 改判）；仅回环来源。"""
    snap, package_dir = _extraction_write_guard(request, req.epoch)
    ontology_id = _extraction_identity(snap)
    spec = extraction_schema.load_spec(package_dir)
    data = extraction_store.apply_batch(
        ontology_id,
        items=req.items or None,
        extract_ids=req.extract_ids or None,
        action=req.action,
        reason=req.reason,
        human_disposition=req.human_disposition,
        package_dir=package_dir,
        spec=spec,
        actor_type="human",
        actor="web",
    )
    return {**data, "domain": snap.domain_name, "epoch": snap.epoch}


@app.get(
    "/api/domains/current/extracts/{extract_id}",
    tags=["语义抽取"],
    summary="原料详情（含 evidence 原文对照）",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": (
                "单条原料视图（含五维明细 / 机器标签 / 人工处置 / stale 投影）、来源资料台账与正文，"
                "供审核界面左右对照；响应带 domain 与 epoch。"
            ),
        },
        **ERROR_404,
    },
)
def extraction_extract_detail(
    extract_id: str = ApiPath(..., description="原料编号（如 ext_0001）；不存在返回 404。"),
):
    """只读：读单条原料与来源资料正文。"""
    snap, package_dir = _extraction_snapshot()
    ontology_id = _extraction_identity(snap)
    data = extraction_store.get_extract(ontology_id, extract_id, package_dir=package_dir)
    return {**data, "domain": snap.domain_name, "epoch": snap.epoch}

# ---------------- 领域管理（P2：列表 / 重载 / 切换） ----------------

@app.get(
    "/api/domains",
    tags=["领域管理"],
    summary="领域清单",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": (
                "已安装领域清单、当前领域、运行模式与当前领域句柄信息"
                "（current / root / installed / mode / name / capabilities / triples 等）。"
            ),
        },
    },
)
def list_domains_endpoint():
    """已安装领域 + 当前领域（给工作台的领域下拉与运维排查用）。"""
    return DOMAINS.info()


@app.post(
    "/api/domains/reload",
    tags=["领域管理"],
    summary="重载领域",
    responses={
        200: {
            "model": DomainReloadResponse,
            "description": "L2 重载结果：领域名、加载时刻与三元组数。",
        },
        **ERROR_400,
    },
)
def reload_domain(request: Request):
    """L2 同包重载：重读领域代码（adapter.py / config.json）+ 重建引擎。

    与 `/api/ontology/reload`（L1，只重载本体内容）的区别：
    改了领域 Python 代码必须用这个端点，L1 不会重新执行包代码。
    """
    try:
        handle = DOMAINS.reload()
    except (DomainContractError, DomainNotFoundError, ValueError, OSError) as exc:
        raise HTTPException(status_code=400, detail=f"领域重载失败（旧领域保持可用）：{exc}")
    # #317：重载不重播种已存在的工作区配置；仅在文件缺失时补种子。
    _seed_current_prompts(handle)
    # #548：L2 只重载 API 侧不够——MCP 也是独立进程，必须显式通知它重载
    # 领域代码，否则页面说明变了而工具行为还是旧的。MCP 不可达不阻断重载。
    # 「导入的本体」没有包代码可重执行，其等价动作是让 MCP 重新绑定当前
    # 导入工作区（switch-domain imported），否则会继续读旧工作区的 source.owl。
    follow = (
        _mcp_follow(handle.name)
        if handle.is_imported
        else _mcp_follow(handle.name, reload=True)
    )
    _domain_audit_from_request(request, "domain.reload", package=handle.name)
    return {"status": "ok", "domain": handle.name, "loaded_at": handle.loaded_at,
            "triples": len(handle.engine.g), "epoch": handle.epoch, **follow}


def _domain_audit_from_request(request: Request, action: str, **fields: Any) -> None:
    try:
        principal = getattr(request.state, "principal", None) or domain_auth.require_principal(request)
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


@app.get(
    "/api/domains/current/mcp-sync",
    tags=["领域管理"],
    summary="MCP 领域同步状态",
    responses={200: {"model": OpenEnvelope, "description": "MCP 实际领域 / 工具数 / 是否与 API 一致 / 不一致原因。"}},
)
def mcp_sync_status():
    """#277 R9：页面「MCP 未同步」提示与一键修复的数据源。"""
    return _mcp_sync_view()


@app.post(
    "/api/domains/current/mcp-sync",
    tags=["领域管理"],
    summary="立即同步 MCP 领域",
    responses={200: {"model": OpenEnvelope, "description": "同步结果与同步后的状态。"}},
)
def mcp_sync_now():
    """#277 R11：页面「立即同步」按钮；MCP 不可达时如实返回未同步原因。"""
    return {**_mcp_follow(DOMAINS.current().name), **_mcp_sync_view()}


@app.post(
    "/api/domains/{name}/activate",
    tags=["领域管理"],
    summary="切换领域",
    responses={
        200: {
            "model": DomainActivateResponse,
            "description": "L3 切换结果：领域名、加载时刻、能力清单与三元组数。",
        },
        **ERROR_400,
    },
)
def activate_domain(request: Request, name: str = ApiPath(..., description="已安装领域包名；取值见 GET /api/domains 的 installed 列表。")):
    """L3 跨包切换：切到 root 下另一个已安装领域。

    失败（领域不存在 / 契约不满足 / 本体加载失败）一律 400，
    **旧领域继续服务**——切换不是"先拆后装"，而是"装好了再换"。
    """
    try:
        handle = DOMAINS.activate(name)
    except (DomainContractError, DomainNotFoundError, ValueError, OSError) as exc:
        raise HTTPException(status_code=400, detail=f"切换领域失败（当前领域保持可用）：{exc}")
    # #149：切到预置包后，重启不再恢复上一个导入本体。
    workspaces.clear_current()
    # #317：安装领域按包内 cq_prompts.json 播种；用户改过的配置不覆盖。
    _seed_cq_prompts(handle.name)
    _domain_audit_from_request(request, "domain.activate", package=handle.name)
    return {"status": "ok", "domain": handle.name, "loaded_at": handle.loaded_at,
            "capabilities": handle.capabilities, "triples": len(handle.engine.g),
            "epoch": handle.epoch, **_mcp_follow(handle.name)}


# ---------------- 导入工作区与清除（#276） ----------------

_WORKSPACE_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_LOGIC_COUNT_FILES = {
    "audit": "cq_set.audit.jsonl",
    "metrics": "metrics.jsonl",
    "training_log": "training_log.jsonl",
}


def _workspace_id_or_404(workspace_id: str) -> str:
    """只接受受限字符集，路径穿越（../）与超长 id 一律 404。"""
    if not _WORKSPACE_ID.fullmatch(str(workspace_id or "")):
        raise HTTPException(status_code=404, detail="工作区不存在")
    return workspace_id


def _count_lines(path: Path) -> int:
    if not path.is_file():
        return 0
    try:
        return sum(1 for line in path.read_text(encoding="utf-8").splitlines() if line.strip())
    except OSError:
        return 0


_SAMPLE_WORKSPACE_HINTS = ("example", "示例", "playground", "sample", "demo")
_TEST_WORKSPACE_HINTS = ("test", "测试", "mock", "fixture", "e2e", "tmp", "temp")


def _workspace_source_category(meta: dict) -> str:
    """导入工作区来源分类（#743）：示例 / 测试 / 业务。只做轻量命名推断。"""
    parts = [
        str(meta.get("display_name") or ""),
        str(meta.get("original_filename") or ""),
        str(meta.get("package_name") or ""),
    ]
    haystack = " ".join(parts).lower()
    if any(hint in haystack for hint in _SAMPLE_WORKSPACE_HINTS):
        return "example"
    if any(hint in haystack for hint in _TEST_WORKSPACE_HINTS):
        return "test"
    return "business"


def _workspace_summary(meta: dict, current_id: str | None) -> dict:
    """#276 R2：工作区详情 + 附属工件统计（只读，不触发 CQ 播种）。"""
    workspace_id = str(meta.get("id") or "")
    directory = workspaces.workspace_dir(workspace_id)
    source = directory / workspaces.SOURCE_FILE
    cq_cases = 0
    cq_set = directory / "cq_set.json"
    if cq_set.is_file():
        try:
            data = json.loads(cq_set.read_text(encoding="utf-8"))
            cq_cases = len(data.get("cases") or []) if isinstance(data, dict) else 0
        except (OSError, ValueError):
            cq_cases = 0
    runs = len(list((directory / "runs").glob("*.json"))) if (directory / "runs").is_dir() else 0
    content_hash = meta.get("content_hash")
    if not content_hash and source.is_file():
        try:
            content_hash = workspaces.content_hash(source.read_bytes())
        except OSError:
            content_hash = None
    current_content_hash = meta.get("current_content_hash") or content_hash
    return {
        "id": workspace_id,
        "display_name": meta.get("display_name") or workspace_id,
        "original_filename": meta.get("original_filename"),
        "imported_at": meta.get("imported_at"),
        "updated_at": meta.get("updated_at") or meta.get("imported_at"),
        "current": workspace_id == current_id,
        "source_deleted": not source.is_file(),
        "source_bytes": source.stat().st_size if source.is_file() else 0,
        "source_type": meta.get("source_type") or "upload",
        "source_category": _workspace_source_category(meta),
        "package_name": meta.get("package_name"),
        "content_hash": content_hash,
        "current_content_hash": current_content_hash,
        "cq_cases": cq_cases,
        "runs": runs,
        "audit_lines": _count_lines(directory / _LOGIC_COUNT_FILES["audit"]),
        "metrics_lines": _count_lines(directory / _LOGIC_COUNT_FILES["metrics"]),
        "training_log_lines": _count_lines(directory / _LOGIC_COUNT_FILES["training_log"]),
    }


def _default_domain_name() -> str:
    """#276 R7：退出导入态要回到哪个领域；不新增配置项。"""
    installed = DOMAINS.installed()
    configured = DOMAINS.settings.effective_default() or DOMAINS.settings.default
    if configured and configured in installed:
        return configured
    if installed:
        return installed[0]
    raise HTTPException(status_code=400, detail="没有可回退的已安装领域包")


def _mcp_base_url() -> str:
    """MCP 控制面地址；默认按配置端口，测试 / 多实例可用 ONTOLOGY_MCP_URL 覆盖。"""
    configured = os.environ.get("ONTOLOGY_MCP_URL")
    if configured:
        return configured.rstrip("/")
    port = DOMAINS.settings.servers.get("mcp_port", 9000)
    try:
        port = int(port)
    except (TypeError, ValueError):
        port = 9000
    return f"http://127.0.0.1:{port}"


def _mcp_http(path: str, *, method: str = "GET", payload: dict | None = None,
              timeout: float = 1.5) -> dict:
    import urllib.error
    import urllib.request

    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = urllib.request.Request(
        f"{_mcp_base_url()}{path}", data=data, method=method,
        headers={"Content-Type": "application/json"} if data else {},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")
        exc.close()   # 响应体读完即关，否则 GC 兜底时刷 ResourceWarning
        try:
            raise RuntimeError(json.loads(detail).get("error") or detail) from exc
        except ValueError:
            raise RuntimeError(detail or str(exc)) from exc


def _mcp_sync_view() -> dict:
    """#277 R9 / #552：MCP 实际领域 vs API 当前领域（只读聚合）。

    判据优先用 epoch（`domain:content_hash`）：同包重载后领域名相同、内容
    不同，只比名字会报「已同步」，恰好把最需要看见的版本错位藏起来。
    旧 MCP 没上报 epoch 时退回按领域名比较，保持兼容。
    """
    handle = DOMAINS.current()
    api_domain = handle.name
    api_epoch = handle.epoch
    try:
        status = _mcp_http("/control/status")
    except Exception as exc:  # noqa: BLE001 —— 进程没起 / 网络不通都按「未运行」处理
        return {
            "running": False, "synced": False, "api_domain": api_domain,
            "reason": f"MCP 服务未运行或不可达：{exc}",
        }
    mcp_domain = str(status.get("domain") or "")
    mcp_epoch = status.get("epoch")
    if api_epoch and mcp_epoch:
        synced = mcp_epoch == api_epoch
    else:
        synced = mcp_domain == api_domain
    if synced:
        reason = None
    elif api_epoch and mcp_epoch:
        reason = (
            f"MCP epoch 与 API 不一致：MCP={mcp_epoch}，API={api_epoch}"
            f"（领域名 {api_domain}）"
        )
    else:
        reason = f"MCP 仍是 {mcp_domain or '未知'}，API 当前是 {api_domain}"
    return {
        "running": True,
        "synced": synced,
        "api_domain": api_domain,
        "mcp_domain": mcp_domain,
        "api_epoch": api_epoch,
        "mcp_epoch": mcp_epoch,
        "tools": status.get("tools"),
        "domain_tools": status.get("domain_tools"),
        "generic_tools": status.get("generic_tools"),
        "extra_tools": status.get("extra_tools"),
        "loaded_at": status.get("loaded_at"),
        # #438：MCP 以 --domain imported 启动但无导入态本体时降级到默认领域。
        "degraded": bool(status.get("degraded")),
        "degraded_reason": status.get("degraded_reason"),
        "reason": reason,
    }


def _mcp_follow(domain: str, *, reload: bool = False) -> dict:
    """#277 R7/R8 / #548：切换或重载领域后通知 MCP；不可达不影响领域切换本身。

    `reload=True` 走 `/control/reload-domain`（L2 同包重载）：领域名没变，
    但代码内容变了，必须让 MCP 重新执行包代码，而不是按同名短路。
    """
    path = "/control/reload-domain" if reload else "/control/switch-domain"
    payload = None if reload else {"domain": domain}
    try:
        _mcp_http(path, method="POST", payload=payload or {}, timeout=10.0)
        return {"mcp_synced": True}
    except Exception as exc:  # noqa: BLE001 —— MCP 是下游，失败只做告警
        return {"mcp_synced": False, "mcp_error": f"MCP 未同步：{exc}"}


def _exit_imported_if_current(workspace_id: str) -> dict:
    """若该工作区正是当前导入态，先切回默认领域并清指针（#276 / #424）。

    返回 `{exited: False}` 或 `{exited: True, domain, mcp_synced, mcp_error?,
    mcp_sync?}`，删除端点把这些字段并入响应。MCP 是下游：不可达不影响删除，
    但响应必须带未同步告警——否则 API 已切回默认、MCP 还停在已删除的导入
    领域，集成方继续调用会命中墓碑（#424）。
    """
    current = (workspaces.get_current() or {}).get("current_id")
    if current != workspace_id:
        return {"exited": False}
    default = _default_domain_name()
    try:
        switched = DOMAINS.activate(default)
    except (DomainContractError, DomainNotFoundError, ValueError, OSError) as exc:
        raise HTTPException(
            status_code=400,
            detail=f"切回默认领域失败（当前状态未改变）：{exc}",
        )
    workspaces.clear_current()
    result: dict = {"exited": True, "domain": switched.name, **_mcp_follow(switched.name)}
    # MCP 可达时再用只读 status 复核一次：通知成功 ≠ 实际领域已对齐。
    if result.get("mcp_synced"):
        view = _mcp_sync_view()
        result["mcp_sync"] = view
        if not view.get("synced"):
            result["mcp_synced"] = False
            result["mcp_error"] = view.get("reason") or "MCP 领域未对齐"
    return result


@app.get(
    "/api/ontology/workspaces",
    tags=["本体管理"],
    summary="导入的工作区清单",
    responses={200: {"model": OpenEnvelope, "description": "全部导入工作区（含 CQ 题数 / 跑分次数 / 日志条数）与当前工作区 id。"}},
)
def list_workspace_endpoint():
    """#276 R1：只读列出历史导入工作区，删不删由用户逐个决定。"""
    current_id = (workspaces.get_current() or {}).get("current_id")
    return {
        "current": current_id,
        "workspaces": [
            _workspace_summary(meta, current_id)
            for meta in workspaces.list_workspaces()
        ],
    }


@app.get(
    "/api/ontology/workspaces/{workspace_id}",
    tags=["本体管理"],
    summary="导入工作区详情",
    responses={200: {"model": OpenEnvelope, "description": "单个工作区的本体大小与附属工件统计。"}, **ERROR_400},
)
def workspace_detail_endpoint(
    workspace_id: str = ApiPath(..., description="工作区 id（GET /api/ontology/workspaces 返回的 id）"),
):
    """#276 R2：确认弹窗的数据来源。不存在的 id / 路径穿越返回 404。"""
    workspace_id = _workspace_id_or_404(workspace_id)
    meta = workspaces.read_meta(workspace_id)
    if meta is None:
        raise HTTPException(status_code=404, detail="工作区不存在")
    current_id = (workspaces.get_current() or {}).get("current_id")
    return _workspace_summary(meta, current_id)


@app.post(
    "/api/ontology/switch-to-default-domain",
    tags=["本体管理"],
    summary="切回默认领域（不恢复导入工作区指针）",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": (
                "切换结果；目标永远是配置里的默认领域，不会回到上一个导入工作区，"
                "也不删除任何磁盘文件。"
            ),
        },
        **ERROR_400,
    },
)
def switch_to_default_domain_endpoint():
    """#276 R3 / #366：不删文件，只切到**默认领域**并清重启指针。

    这个端点此前叫 `exit-imported`（「退出导入态」），调用方容易误读成
    「回到上一个导入工作区」——实际目标是配置里的默认领域。名字与说明现在都
    直说「切回默认领域」，并明确不恢复、不保留导入工作区指针。
    """
    handle = DOMAINS.current()
    if not handle.is_imported:
        return {
            "status": "ok",
            "exited": False,
            "switched": False,
            "domain": handle.name,
            "reason": "当前不在导入态",
        }
    workspace_id = (workspaces.get_current() or {}).get("current_id") or ""
    default = _default_domain_name()
    try:
        switched = DOMAINS.activate(default)
    except (DomainContractError, DomainNotFoundError, ValueError, OSError) as exc:
        raise HTTPException(
            status_code=400,
            detail=f"切回默认领域失败（当前状态未改变）：{exc}",
        )
    workspaces.clear_current()
    if workspace_id:
        cq_store.record_audit(
            workspace_id, "exit_import",
            after={"domain": switched.name, "workspace": workspace_id},
        )
    return {
        "status": "ok",
        "exited": True,
        "switched": True,
        "domain": switched.name,
        "loaded_at": switched.loaded_at,
        "workspace": workspace_id,
        "note": "已切回默认领域；导入工作区仍保留在磁盘，可重新导入恢复。",
        **_mcp_follow(switched.name),
    }


@app.delete(
    "/api/ontology/workspaces/{workspace_id}/source",
    tags=["本体管理"],
    summary="只删导入的本体源文件（保留 CQ 题库）",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": (
                "删除范围与保留范围；若删的是当前导入态，先切回默认领域并同步 MCP，"
                "响应带 `domain` / `mcp_synced` / `mcp_error`（不可达时删除仍成功）。"
            ),
        },
        **ERROR_400,
    },
)
def delete_workspace_source_endpoint(
    request: Request,
    workspace_id: str = ApiPath(..., description="工作区 id；当前导入态会先自动退出导入"),
):
    """#276 R4：默认粒度——清本体不清题库。"""
    workspace_id = _workspace_id_or_404(workspace_id)
    meta = workspaces.read_meta(workspace_id)
    if meta is None:
        raise HTTPException(status_code=404, detail="工作区不存在")
    summary = _workspace_summary(meta, (workspaces.get_current() or {}).get("current_id"))
    exit_result = _exit_imported_if_current(workspace_id)
    cq_store.record_audit(
        workspace_id, "workspace_source_delete",
        after={
            "scope": "source", "workspace": workspace_id,
            "display_name": summary["display_name"],
            "kept_cq_cases": summary["cq_cases"],
        },
    )
    workspaces.remove_source(workspace_id)
    _domain_audit_from_request(request, "workspace.source.delete", workspace_id=workspace_id, package="imported")
    return {
        "status": "ok", **exit_result, "workspace": workspace_id,
        "deleted": ["source.owl"],
        "kept": ["meta.json", "cq_set.json", "runs/", "cq_set.audit.jsonl", "metrics.jsonl", "training_log.jsonl"],
    }


@app.delete(
    "/api/ontology/workspaces/{workspace_id}",
    tags=["本体管理"],
    summary="删除整个导入工作区（须显式 cascade_cq）",
    responses={
        200: {
            "model": OpenEnvelope,
            "description": (
                "删除范围与审计落点；若删的是当前导入态，先切回默认领域并同步 MCP，"
                "响应带 `domain` / `mcp_synced` / `mcp_error`（不可达时删除仍成功）。"
            ),
        },
        **ERROR_400,
    },
)
def delete_workspace_endpoint(
    request: Request,
    workspace_id: str = ApiPath(..., description="工作区 id；当前导入态会先自动退出导入"),
    cascade_cq: bool = Query(
        False,
        description="必须显式 true 才允许连同 CQ 题集 / 跑分 / 审计一起删除。",
    ),
):
    """#276 R5：全删是危险动作，默认拒绝，先让人看清会带走什么。"""
    workspace_id = _workspace_id_or_404(workspace_id)
    meta = workspaces.read_meta(workspace_id)
    if meta is None:
        raise HTTPException(status_code=404, detail="工作区不存在")
    summary = _workspace_summary(meta, (workspaces.get_current() or {}).get("current_id"))
    if not cascade_cq:
        raise HTTPException(
            status_code=400,
            detail=(
                f"该工作区含 {summary['cq_cases']} 道 CQ 题、{summary['runs']} 次跑分记录；"
                "要连同这些一起删除请显式传 cascade_cq=true，否则请用「仅删本体源文件」。"
            ),
        )
    exit_result = _exit_imported_if_current(workspace_id)
    audit_target = _default_domain_name()
    cq_store.record_audit(
        audit_target, "workspace_delete",
        after={"scope": "all", "workspace": workspace_id, **summary},
    )
    workspaces.remove(workspace_id)
    _domain_audit_from_request(request, "workspace.delete", workspace_id=workspace_id, package="imported")
    return {
        "status": "ok", **exit_result, "workspace": workspace_id, "audit": audit_target,
    }


@app.get(
    "/api/ontology/status",
    tags=["本体管理"],
    summary="本体状态",
    responses={
        200: {
            "model": OntologyStatusResponse,
            "description": (
                "本体状态与两端一致性判据：模式、扩展目录、基线哈希、"
                "脏标记、待提交变更与最近加载时刻。"
            ),
        },
    },
)
def ontology_status():
    """本体状态与两端一致性（REQ-02/REQ-03）。

    判据：基线文件哈希（核心 .owl + extensions/）+ 内存变更计数。
    同一份基线哈希 + 相同 dirty/pending_changes 即两端一致
    （MCP 端由只读 status 工具 / CLI 探测，见批次二文档）。
    """
    imported = DOMAINS.current().is_imported
    return {
        "ontology": os.path.basename(current_engine().onto_path),
        "mode": (
            "imported" if imported and _in_domain_mode()
            else "default" if _in_domain_mode()
            else "generic"
        ),
        "extensions_dir": current_engine().extensions_dir,
        "baseline_file_hash": _baseline_hash(),
        "dirty": current_adapter().change_count > 0,
        "pending_changes": current_adapter().change_count,
        "changelog": current_adapter().changelog[-5:],
        "last_commit": current_adapter().last_commit,
        "assignments": len(getattr(current_adapter(), "assignments", None) or {}),
        "loaded_at": current_loaded_at(),
    }


# #679–#685 领域包中心路由（放在既有路由之后，避免 /api/domains/{name} 抢匹配）。
app.include_router(domain_center_router)
# #770 迁移包导出 / 导入路由（同样放在既有路由之后）。
app.include_router(migration_router)

# 新前端静态资源（frontend/app/dist/assets）——始终挂载，不依赖启动时目录是否存在：
# API 先于前端构建启动时，LazyStaticFiles 跳过启动期目录检查；构建完成后请求即自动
# 可服务，无需重启（与 index() 的请求期动态判断保持一致）。
_assets_dir = APP_DIST / "assets"
app.mount(
    "/assets",
    LazyStaticFiles(directory=str(_assets_dir), check_dir=False),
    name="app-assets",
)
