#!/usr/bin/env python3
"""本体推理 MCP Server（内嵌引擎，零服务依赖）——通用出口层。

架构：通用引擎（reasoner.engine，与本体无关） + 领域适配器（domains/，运行时动态加载）。
本模块不包含任何领域词汇；领域工具随领域包走（domains/<name>/mcp.py 注册），
启动时按 --domain 动态加载——换领域无需改动本文件。

    领域工具（domains/<name>/mcp.py，默认 domains/agent_task）：
        capability_match  能力匹配（R1/R2）：哪些智能体可执行该任务，附推导链
        orchestrate       任务编排（R3）：拆解依赖链并逐环节匹配执行者
        assign            任务分配 + R4 合规冲突检测
        classify          新增任务个体、重推理、自动分类
        consistency       全量一致性 / 合规冲突检查
        explain           最近一次查询的推导链（中文）
        ontology          本体结构（类/个体/边）
        status            本体状态（只读，REQ-02 一致性判据）
        entities          可用实体短名清单（辅助智能体正确选参）
        validate_shapes   SHACL 数据体检（只校验断言图，不含推理闭包）
    通用工具（引擎直接提供，与本体定义无关，任意 .owl 可用）：
        query_sparql / individuals / classes / types_of / property_values / infer /
        explain_proof / predefined_queries / run_predefined_query / active_facts /
        guard_status / pipeline_gate / run_rules / list_rules / merge_check /
        mcp_status（MCP 自省：#277）
        +（护栏启用时）全部通用工具附带预算/循环/缓存/审计防护

领域包约定（domains/<name>/ 必须暴露）：
    NAME / DESCRIPTION / ONTO_FILE / create_adapter_ctx(ctx) / mcp.register_tools(server, get_adapter)

热重载（002 批次，REQ-01.2，双通道）：
    · kill -HUP <pid> → 重建引擎（核心 + extensions/）与适配器，工具调用即时生效；
      失败时保持旧状态并记录日志。工具闭包绑定 get_* 工厂，不绑定实例。
    · --watch 文件监听 → 本体文件变化自动重载（环境无关，部分运行环境信号机制被抑制时
      的可靠通道；改文件即生效）。
    信号实现说明（macOS/Python 实测）：signal.signal() 注册的 handler 在
    asyncio/同步阻塞场景均不执行（PEP 475 自动重试系统调用），必须用
    loop.add_signal_handler()（asyncio 程序捕获信号的唯一可靠方式）。
    因此本模块不用 server.run()，而是自行 asyncio.run + add_signal_handler。

传输与端点（#171 / #702）：
    默认 streamable-http，同进程内构建三个 MCPServer 实例、共享同一个引擎：
      /mcp/ontology  本体推理领域工具 + 通用 / 建议 / 资料 / 抽取 / 能力卡工具（与旧版 /mcp 一致）
      /mcp/cq        CQ 集管理 / 出题质检 / TBox 校验 / 回归 / 审计（#172）
      /mcp/project   建域项目管理工具（#702；按项目级 AGENT_TOKEN 鉴权，#703/#704）
    旧客户端仍可连接 /mcp（兼容别名，指向本体推理端点）。
    --transport stdio 供本地 MCP client / Claude Desktop 使用；stdio 只有单通道，
    CQ 工具、项目管理工具与本体工具注册在同一个 server 上（工具名不冲突）。
    #702 起 project 工具不再挂 /mcp/ontology，仅经 /mcp/project（stdio 并入单通道）。

导入本体（#171）：
    --domain imported 不加载任何领域包，直接绑定当前导入工作区
    （`api.workspaces._current.json` + `source.owl`）；CQ 身份用工作区 uuid，
    与 REST 的 #164 解析一致。
    #438：当前导入态被删除后重启 MCP，不再 exit 2——自动降级到默认领域启动，
    并在 /control/status 标 `degraded=true` + `degraded_reason`（与 API 回退对齐）。

用法（在项目根执行）:
    .venv/bin/python mcp/mcp_server.py                                # 默认领域 agent_task，HTTP
    .venv/bin/python mcp/mcp_server.py --domain agent_task --port 9000
    .venv/bin/python mcp/mcp_server.py --domain imported --port 9000  # 当前导入的本体
    .venv/bin/python mcp/mcp_server.py --watch                       # 文件监听热重载（推荐）
    .venv/bin/python mcp/mcp_server.py --transport stdio              # stdio
"""

import argparse
import asyncio
import contextlib
import importlib
import os
import re
import signal
import sys
import threading
import time
from pathlib import Path

# 项目根 = mcp/ 的父目录；加载 reasoner 包、domains 包与领域本体（领域包自包含）
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from reasoner.engine import OntologyEngine, SparqlTimeoutError
from reasoner.merge_check import run_merge_check
from reasoner.pipeline_gate import run_gates
from reasoner.proof import build_proof
from reasoner import rules as rules_mod
from config import load_config
from config.version import ontology_version, project_version
from cq import cq_store
from domains import load_domain, load_domain_module, package_onto_path
from domains.registry import (
    engine_for_domain,
    file_content_hash,
    package_content_hash,
)
from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
import mcp_sessions

# 本地受控语义策略与调用护栏（mcp/policy.py、mcp/tool_guard.py）。注：仓库的 mcp/ 目录
# 与 pip 的 mcp SDK 同名，`from mcp import policy` 会被 SDK 包遮蔽——改为从本文件
# 同目录加载独立模块。
_policy_spec = importlib.util.spec_from_file_location(
    "_mcp_policy", os.path.join(os.path.dirname(os.path.abspath(__file__)), "policy.py"))
_policy_mod = importlib.util.module_from_spec(_policy_spec)
_policy_spec.loader.exec_module(_policy_mod)
policy_mod = _policy_mod

_guard_spec = importlib.util.spec_from_file_location(
    "_mcp_tool_guard", os.path.join(os.path.dirname(os.path.abspath(__file__)), "tool_guard.py"))
_guard_mod = importlib.util.module_from_spec(_guard_spec)
_guard_spec.loader.exec_module(_guard_mod)
guard_mod = _guard_mod

# CQ 工具面（#171/#172）同样从本目录加载：仓库的 mcp/ 与 SDK 同名，
# `from mcp import cq_tools` 会命中 SDK 包。
_cq_spec = importlib.util.spec_from_file_location(
    "_mcp_cq_tools", os.path.join(os.path.dirname(os.path.abspath(__file__)), "cq_tools.py"))
_cq_mod = importlib.util.module_from_spec(_cq_spec)
_cq_spec.loader.exec_module(_cq_mod)
cq_tools_mod = _cq_mod

# 本体改进建议工具面（#392）同理：名字冲突会命中 SDK 包，加前缀走动态加载。
_advice_spec = importlib.util.spec_from_file_location(
    "_mcp_advice_tools", os.path.join(os.path.dirname(os.path.abspath(__file__)), "advice_tools.py"))
_advice_mod = importlib.util.module_from_spec(_advice_spec)
_advice_spec.loader.exec_module(_advice_mod)
advice_tools_mod = _advice_mod

# 资料只读工具面（#622）同理：框架级，随本体走，换域后重挂。
_materials_spec = importlib.util.spec_from_file_location(
    "_mcp_materials_tools", os.path.join(os.path.dirname(os.path.abspath(__file__)), "materials_tools.py"))
_materials_mod = importlib.util.module_from_spec(_materials_spec)
_materials_spec.loader.exec_module(_materials_mod)
materials_tools_mod = _materials_mod

# 语义抽取工具面（#623）：ontology_extract 只读 + extraction_save 写草稿。
_extraction_spec = importlib.util.spec_from_file_location(
    "_mcp_extraction_tools", os.path.join(os.path.dirname(os.path.abspath(__file__)), "extraction_tools.py"))
_extraction_mod = importlib.util.module_from_spec(_extraction_spec)
_extraction_spec.loader.exec_module(_extraction_mod)
extraction_tools_mod = _extraction_mod

# 能力卡只读工具面（#632）：框架级静态教学文档，随本体走，换域后重挂。
_cards_spec = importlib.util.spec_from_file_location(
    "_mcp_capability_cards_tools", os.path.join(os.path.dirname(os.path.abspath(__file__)), "capability_cards_tools.py"))
_cards_mod = importlib.util.module_from_spec(_cards_spec)
_cards_spec.loader.exec_module(_cards_mod)
capability_cards_tools_mod = _cards_mod

# 建域项目管理 13 工具（#682 / #702 / #703 / #704 / #708）：按项目级 AGENT_TOKEN 鉴权，
# 独立挂 /mcp/project；stdio 单通道时并入本体 server。
_domain_project_spec = importlib.util.spec_from_file_location(
    "_mcp_domain_project_tools", os.path.join(os.path.dirname(os.path.abspath(__file__)), "domain_project_tools.py"))
_domain_project_mod = importlib.util.module_from_spec(_domain_project_spec)
_domain_project_spec.loader.exec_module(_domain_project_mod)
domain_project_tools_mod = _domain_project_mod


class _ToolNameGuard:
    """包装 MCPServer.tool：同一个领域内重复工具名直接失败。

    此前重复装饰器只在启动日志里留一句 "Tool already exists"，最终哪个
    描述生效取决于 SDK 实现——这类 merge 残留应该在注册时暴露。

    #552：这里只暴露 `tool`，**不做属性转发**。以前 `__getattr__` 把
    `_server` 的全部属性透传给领域包，"最小注册面"只是纸面约定；领域包能
    顺手拿到 `remove_tool` 之类的框架内部方法，换 MCP 实现就断。领域需要
    的新能力应该先加到 SDK 的 `ToolRegistrar` 协议里。

    #558：传入 `domain` 时给每个工具套一层留痕。留痕是旁路——开关关闭、
    写盘失败都只返回 None，不影响工具返回值；`functools.wraps` 保留原签名，
    MCP SDK 的 `tools/list` 形状不变。
    """

    def __init__(self, server, domain: str | None = None):
        self._server = server
        self._names: set[str] = set()
        self._domain = domain

    def tool(self, *args, **kwargs):
        def deco(fn):
            name = kwargs.get("name") or (args[0] if args else None) or fn.__name__
            if name in self._names:
                raise ValueError(f"领域 MCP 工具重复注册：{name}")
            self._names.add(name)
            exposed = self._traced(name, fn) if self._domain else fn
            return self._server.tool(*args, **kwargs)(exposed)
        return deco

    def _traced(self, name: str, fn):
        import functools
        import inspect

        from domains import trace

        @functools.wraps(fn)
        def wrapper(*a, **kw):
            result = fn(*a, **kw)
            try:
                bound = inspect.signature(fn).bind_partial(*a, **kw)
                bound.apply_defaults()
                params = dict(bound.arguments)
            except (TypeError, ValueError):
                params = {"args": list(a), "kwargs": kw}
            trace.record(self._domain, name, params, result, channel="mcp")
            return result

        return wrapper


# #718：HTTP 传输安全白名单（Host / Origin），与 --host 绑定地址解耦。
# 默认值与 SDK 回环自动值一致；追加项由 --allowed-hosts / --allowed-origins 提供。
DEFAULT_ALLOWED_HOSTS = ("127.0.0.1:*", "localhost:*", "[::1]:*")
DEFAULT_ALLOWED_ORIGINS = ("http://127.0.0.1:*", "http://localhost:*", "http://[::1]:*")
_ALLOWED_HOST_RE = re.compile(r"^(?:\[[0-9A-Fa-f:.]+\]|[A-Za-z0-9._-]+)(?::(?:\*|\d{1,5}))?$")
_ALLOWED_ORIGIN_RE = re.compile(r"^https?://(?:\[[0-9A-Fa-f:.]+\]|[A-Za-z0-9._-]+)(?::(?:\*|\d{1,5}))?$")


def _merge_allowlist(values, defaults) -> list[str]:
    out = list(defaults)
    seen = set(out)
    for value in values or ():
        item = str(value).strip()
        if item and item not in seen:
            out.append(item)
            seen.add(item)
    return out


def build_transport_security(allowed_hosts=None, allowed_origins=None) -> TransportSecuritySettings:
    """#718：显式构造传输安全设置；默认保留回环三项保护，追加项不替换默认值。"""
    return TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=_merge_allowlist(allowed_hosts, DEFAULT_ALLOWED_HOSTS),
        allowed_origins=_merge_allowlist(allowed_origins, DEFAULT_ALLOWED_ORIGINS),
    )


def _split_allowlist_args(values) -> list[str]:
    out: list[str] = []
    for raw in values or ():
        for part in str(raw).split(","):
            item = part.strip()
            if item and item not in out:
                out.append(item)
    return out


def _validate_allowlists(parser, raw_hosts, raw_origins) -> tuple[list[str], list[str]]:
    hosts = _split_allowlist_args(raw_hosts)
    origins = _split_allowlist_args(raw_origins)
    for item in hosts:
        if "://" in item or "/" in item or not _ALLOWED_HOST_RE.fullmatch(item):
            parser.error(
                f"--allowed-hosts 非法值：{item!r}（不得含协议头或路径；"
                "允许 hostname、hostname:9000、hostname:*、127.0.0.1:*、[::1]:*）"
            )
    for item in origins:
        if not _ALLOWED_ORIGIN_RE.fullmatch(item):
            parser.error(
                f"--allowed-origins 非法值：{item!r}（必须以 http:// 或 https:// 开头，"
                "允许 :* 端口通配，如 https://mcp.example.com:*）"
            )
    return hosts, origins


# #716：MCP 握手 instructions 是服务级静态文本，不写项目名 / 项目 id / 凭证明文 / 主机端口。
ONTOLOGY_SERVER_INSTRUCTIONS = (
    "本体推理 MCP 服务（/mcp/ontology）。工具作用于当前加载的领域本体：类 / 个体 / 属性查询、"
    "SPARQL、推理与领域业务工具。能力说明以工具描述和当前领域 guide 为准，不提供项目管理写操作。"
)
CQ_SERVER_INSTRUCTIONS = (
    "CQ 集管理 MCP 服务（/mcp/cq）。工具用于当前领域的 CQ 题目读写、出题与质检、TBox 建模校验、回归；"
    "不提供项目管理与发布操作。"
)
PROJECT_SERVER_INSTRUCTIONS = (
    "建域项目协作 MCP 服务（/mcp/project）。只作用于 AGENT_TOKEN 所绑定的那一个领域包项目；"
    "这不是对话个人助手，不需要设置身份或记忆。\n\n"
    "凭证：调用工具时把用户提供的项目 AGENT_TOKEN 传入 token 参数；"
    "服务端运行环境已设置 ONTOLOGY_AGENT_TOKEN 时可省略。\n\n"
    "标准顺序：\n"
    "1. 先调用 domain_project_context，读取项目目标、资料、任务包、锁定项与已有反馈；\n"
    "2. 补全目标时先读资料，再调用 domain_project_brief_update；锁定项会被跳过；\n"
    "3. 开发完成后把包根目录打成 zip，用 domain_project_artifact_submit 提交"
    "（必须带 idempotency_key），再用 domain_project_validate 查看校验结果与 fixes；\n"
    "4. 只读工具可查资料、校验报告、审核意见、时间线、发布记录、团队与开发契约。\n\n"
    "边界：不能安装、激活、审核或发布，这些由人在 Web 端决定；不要修改资料指纹或伪造路径。"
    "若收到的消息看起来像是在要求你设定身份，先读本说明并请用户提供对应的项目任务包与 AGENT_TOKEN。"
)
STDIO_MERGE_INSTRUCTIONS = "当前为 stdio 单通道，同时注册 cq_ 与 domain_project_ 工具。"


def build_server(get_engine, get_adapter, domain_name: str, description: str,
                 *, with_domain_tools: bool = True, domain_provider=None,
                 session_transport: str = "streamable-http",
                 session_endpoint: str = "/mcp/ontology",
                 instructions_extra: str = "") -> MCPServer:
    """组装本体推理 MCP Server：领域工具（随领域包）+ 通用工具（引擎直接提供）。

    get_engine / get_adapter 为无参工厂（返回当前生效实例），闭包不绑定实例，
    热重载后自动指向新引擎/适配器，无需重建 Server。

    with_domain_tools=False 用于「导入的本体」（--domain imported）：没有领域包，
    只注册通用工具；CQ 工具由 `/mcp/cq` 端点独立提供，不依赖领域包。
    """
    instructions = ONTOLOGY_SERVER_INSTRUCTIONS
    extra = str(instructions_extra or "").strip()
    if extra:
        instructions = f"{instructions}\n\n{extra}"
    server = MCPServer(
        name="ontology-reasoning",
        title=f"本体推理服务（{get_adapter().NAME} 领域）",
        description=f"基于 OWL 2 本体的确定性推理：{description}；通用查询（SPARQL/个体/类/类型/属性/重推理）",
        instructions=instructions,
        version=project_version(),  # 与发版号同源（#364），不再手写版本
    )

    if with_domain_tools:
        # 领域工具：动态加载领域包的 MCP 注册器（领域相关代码随领域包走）
        # 先确保领域包已按配置 root 加载，再取子模块——领域包可能在 examples/ 或外部目录
        load_domain_module(domain_name)
        try:
            mod = importlib.import_module(f"domains.{domain_name}.mcp")
        except ModuleNotFoundError as exc:
            if exc.name != f"domains.{domain_name}.mcp":
                raise
            # mcp.py 是可选文件（见 examples/README.md）：没有它时只注册通用工具，
            # 而不是让整个 MCP Server 起不来。只有该模块本身缺失才降级；模块内部
            # 缺依赖仍原样抛出，避免把真实错误伪装成"领域没提供工具"。
            print(
                f"[mcp] 领域「{domain_name}」未提供 mcp.py，仅注册通用工具",
                file=sys.stderr, flush=True,
            )
        else:
            guard = _ToolNameGuard(server, domain=domain_name)
            mod.register_tools(guard, get_adapter)
            server._domain_tool_names = set(guard._names)
    if not hasattr(server, "_domain_tool_names"):
        server._domain_tool_names = set()

    # 通用工具（L1：与本体定义无关，任意 .owl 可用）；受控语义策略与调用护栏随领域包走
    _register_generic_tools(server, get_engine,
                             policy_mod.load_policy(domain_name),
                             guard_mod.load_guard_config(domain_name))
    install_session_middleware(
        server,
        endpoint=session_endpoint,
        transport=session_transport,
        domain_provider=domain_provider or (lambda: domain_name),
    )
    return server


def _ctx_param(params, key: str, default=None):
    """从原始 params（dict / pydantic 模型）稳当读字段。"""
    if params is None:
        return default
    if isinstance(params, dict):
        return params.get(key, default)
    getter = getattr(params, "get", None)
    if callable(getter):
        try:
            return getter(key, default)
        except Exception:  # noqa: BLE001
            pass
    return getattr(params, key, default)


def _session_id_for(ctx) -> str:
    """取当前请求的 MCP 会话 id；stdio / 无头请求按连接对象生成稳定兜底。"""
    session = getattr(ctx, "session", None)
    sid = ""
    if session is not None:
        sid = str(getattr(session, "_ontology_mcp_session_id", "") or "")
        if not sid:
            connection = getattr(session, "_connection", None)
            if connection is None:
                connection = getattr(session, "connection", None)
            if connection is not None:
                sid = str(getattr(connection, "session_id", "") or "")
        if not sid:
            request = getattr(ctx, "request", None)
            headers = getattr(request, "headers", None)
            if headers:
                sid = str(
                    headers.get("mcp-session-id")
                    or headers.get("Mcp-Session-Id")
                    or ""
                )
        if not sid:
            import uuid
            sid = f"local-{uuid.uuid4().hex[:16]}"
        try:
            setattr(session, "_ontology_mcp_session_id", sid)
        except Exception:  # noqa: BLE001
            pass
        return sid
    request = getattr(ctx, "request", None)
    headers = getattr(request, "headers", None)
    if headers:
        sid = str(
            headers.get("mcp-session-id")
            or headers.get("Mcp-Session-Id")
            or ""
        )
    if not sid:
        import uuid
        sid = f"local-{uuid.uuid4().hex[:16]}"
    return sid


def install_session_middleware(server, *, endpoint: str, transport: str,
                               domain_provider=None) -> None:
    """挂会话登记中间件（#632）：initialize 登记、tools/call 更新计数。

    旁路纪律：登记失败绝不影响 MCP 协议；`capability_cards` 等无痕工具完全跳过。
    不在 initialize 里 await 服务端到客户端请求（会死锁）。
    """
    async def _session_middleware(ctx, call_next):
        method = str(getattr(ctx, "method", "") or "")
        response = await call_next(ctx)
        try:
            if method == "initialize":
                params = getattr(ctx, "params", None)
                client_name, client_version = mcp_sessions.client_info_text(params)
                protocol_version = str(
                    _ctx_param(params, "protocolVersion", "")
                    or getattr(ctx, "protocol_version", "")
                    or ""
                )
                domain = ""
                if domain_provider is not None:
                    try:
                        domain = str(domain_provider() or "")
                    except Exception:  # noqa: BLE001
                        domain = ""
                mcp_sessions.record_session(
                    session_id=_session_id_for(ctx),
                    client_name=client_name,
                    client_version=client_version,
                    protocol_version=protocol_version,
                    endpoint=endpoint,
                    transport=transport,
                    domain=domain,
                )
            elif method == "tools/call":
                params = getattr(ctx, "params", None)
                tool_name = str(_ctx_param(params, "name", "") or "")
                if tool_name and tool_name not in mcp_sessions.NO_TRACE_TOOLS:
                    mcp_sessions.record_tool_call(
                        tool_name, session_id=_session_id_for(ctx),
                    )
        except Exception:  # noqa: BLE001 —— 会话登记是旁路，不影响协议
            pass
        return response

    server.middleware.append(_session_middleware)


def _tool_names(server) -> set[str]:
    """读取当前已注册工具名（SDK 内部注册表；用于换域时精确增删）。"""
    manager = getattr(server, "_tool_manager", None)
    tools = getattr(manager, "_tools", None)
    return set(tools.keys()) if isinstance(tools, dict) else set()


def register_domain_tools(server, domain_name: str, get_adapter) -> set[str]:
    """把某个领域包的 mcp.py 工具注册到现有 server，返回注册名集合（#277）。"""
    load_domain_module(domain_name)
    try:
        mod = importlib.import_module(f"domains.{domain_name}.mcp")
    except ModuleNotFoundError as exc:
        if exc.name != f"domains.{domain_name}.mcp":
            raise
        print(f"[mcp] 领域「{domain_name}」未提供 mcp.py，仅注册通用工具",
              file=sys.stderr, flush=True)
        return set()
    guard = _ToolNameGuard(server, domain=domain_name)
    mod.register_tools(guard, get_adapter)
    return set(guard._names)


def _content_hash(imported: bool, onto: str, mod) -> str | None:
    """加载时内容指纹（#552）：安装领域取包目录内容哈希，导入本体取源文件哈希。

    必须在**加载时**计算并存入 runtime，而不是在 `/control/status` 里现算：
    状态查询只能回答"磁盘现在是什么"，回答不了"正在跑的是哪一版"。
    """
    try:
        if imported:
            return file_content_hash(onto) if onto and os.path.isfile(onto) else None
        package_file = getattr(mod, "__file__", None)
        if not package_file:
            return None
        return package_content_hash(Path(package_file).resolve().parent)
    except OSError:
        return None


def _runtime_status(runtime: dict) -> dict:
    """运行时自省快照：mcp_status / `/control/status` 与换域回执共用。

    #450：补 `system_version` / `ontology_version`，与 `GET /api/health` 同名同义。
    每次调用都从 `runtime` 现读引擎与本体路径，因此换域、热重载后自然跟随
    当前本体；`system_version` 取发版号，不随本体变化。

    #552：`epoch = domain:content_hash`，跨进程同步判据用它替代领域名。
    """
    server = runtime.get("server")
    tools = _tool_names(server) if server is not None else set()
    engine = runtime["engine"]
    onto_path = runtime.get("onto") or getattr(engine, "onto_path", "")
    content_hash = runtime.get("content_hash")
    return {
        "domain": runtime["domain"],
        "source": "imported" if runtime["imported"] else "installed",
        "adapter": getattr(runtime["adapter"], "NAME", runtime["domain"]),
        "installed": runtime["settings"].installed(),
        "content_hash": content_hash,
        "epoch": (
            f"{runtime['domain']}:{content_hash}"
            if content_hash else runtime["domain"]
        ),
        "domain_tools": len(runtime["domain_tools"]),
        "generic_tools": len(runtime["generic_tools"]),
        "extra_tools": len(runtime["extra_tools"]),
        "tools": len(tools),
        "loaded_at": runtime["loaded_at"],
        "ontology": os.path.basename(onto_path or ""),
        "system_version": project_version(),
        "ontology_version": ontology_version(engine.g, onto_path, domain=runtime["domain"]),
        # #438：启动期降级（--domain imported 但无导入态本体）。
        "degraded": bool(runtime.get("degraded_reason")),
        "degraded_reason": runtime.get("degraded_reason"),
    }


def register_status_tool(server, status_provider) -> None:
    """通用自省工具 mcp_status（#277 R4）：不随领域变，任何领域下都可用。"""
    @server.tool(description=(
        "MCP 自省：当前领域 / 领域来源（installed / imported）/ 系统版本与本体版本 /"
        "已注册领域工具数与通用工具数 / 载入时间 / 可切换的已安装领域。"))
    def mcp_status() -> dict:
        return status_provider()


def reregister_tools(server, runtime: dict, *, get_engine, get_adapter,
                     status_provider) -> None:
    """换域后只换注册表（不重建 server / 不断会话）。

    #436：工具按生命周期分三类，移除时取并集，重挂时各走各的注册器：
      - `domain_tools`：随领域包走，换域时增删；
      - `generic_tools`：框架通用工具（引擎直接提供）+ `mcp_status`；
      - `extra_tools`：框架级、随本体走的工具集（建议工具等），由
        `runtime["extra_tool_registrars"]` 重新挂载。
    旧实现把 advice 工具混进 `generic_tools`，换域时按并集删除、却只重挂通用
    工具，6 个 `ontology_advice_*` 静默消失且无法自愈。
    """
    if server is None:
        return
    removable = (
        set(runtime.get("domain_tools") or ())
        | set(runtime.get("generic_tools") or ())
        | set(runtime.get("extra_tools") or ())
    )
    for name in removable:
        server.remove_tool(name)
    runtime["domain_tools"] = set()
    runtime["generic_tools"] = set()
    runtime["extra_tools"] = set()
    if not runtime.get("imported"):
        runtime["domain_tools"] = register_domain_tools(
            server, runtime["domain"], get_adapter,
        )
    before = _tool_names(server)
    _register_generic_tools(
        server, get_engine,
        policy_mod.load_policy(runtime["domain"]),
        guard_mod.load_guard_config(runtime["domain"]),
    )
    register_status_tool(server, status_provider)
    runtime["generic_tools"] = _tool_names(server) - before
    for registrar in runtime.get("extra_tool_registrars") or ():
        before = _tool_names(server)
        registrar(server)
        runtime["extra_tools"] |= _tool_names(server) - before


def build_cq_server(get_engine, get_cq_context, *, domain_provider=None,
                    session_transport: str = "streamable-http",
                    session_endpoint: str = "/mcp/cq") -> MCPServer:
    """组装 CQ 集 MCP Server（#171/#172），与本体推理端点共享同一引擎。

    `get_cq_context()` → (ontology_id, seed_path|None)，由主进程按当前领域 /
    导入工作区提供；本函数不读领域包，`--domain imported` 下同样可用。
    """
    server = MCPServer(
        name="cq-set",
        title="CQ 集管理（本体能力问题）",
        description="CQ 集的读写 / 出题质检 / TBox 建模校验 / 回归 / 审计；与本体推理共享当前内存引擎",
        instructions=CQ_SERVER_INSTRUCTIONS,
        version=project_version(),  # 与发版号同源（#364）
    )
    cq_tools_mod.register_tools(_ToolNameGuard(server), get_engine, get_cq_context)
    install_session_middleware(
        server,
        endpoint=session_endpoint,
        transport=session_transport,
        domain_provider=domain_provider or (lambda: "cq"),
    )
    return server


def build_project_server(*, domain_provider=None,
                         session_transport: str = "streamable-http",
                         session_endpoint: str = "/mcp/project") -> MCPServer:
    """组装建域项目管理 MCP Server（#702 / #703 / #704）。

    工具全部按项目级 AGENT_TOKEN 鉴权并绑定项目；不提供 ADMIN_TOKEN 代执行，
    也不提供 install / delete 等写操作。与本体推理 / CQ 端点同进程运行，
    会话审计按 endpoint 自然分组。
    """
    server = MCPServer(
        name="domain-project",
        title="建域项目管理（项目协作 / 只读 / 开发契约）",
        description=(
            "建域项目协作与只读工具：上下文 / 产物提交与校验 / 资料 / 校验报告 / "
            "审核 / 时间线 / release / 团队 / authoring 契约；需要项目级 AGENT_TOKEN"
        ),
        instructions=PROJECT_SERVER_INSTRUCTIONS,
        version=project_version(),  # 与发版号同源（#364）
    )
    domain_project_tools_mod.register_tools(_ToolNameGuard(server))
    install_session_middleware(
        server,
        endpoint=session_endpoint,
        transport=session_transport,
        domain_provider=domain_provider or (lambda: "project"),
    )
    return server


def _extra_tool_registrars(get_engine, get_advice_context,
                           get_materials_context, get_extraction_context) -> list:
    """框架级、随本体走的 `/mcp/ontology` 附加工具注册器（#392 / #436）。

    #702 起项目管理工具迁到独立 `/mcp/project`，不在此列表内；
    换域重挂（reregister_tools）与启动注册共用同一列表。
    """
    return [
        lambda srv: advice_tools_mod.register_tools(
            _ToolNameGuard(srv), get_engine, get_advice_context,
        ),
        lambda srv: materials_tools_mod.register_tools(
            _ToolNameGuard(srv), get_materials_context,
        ),
        lambda srv: extraction_tools_mod.register_tools(
            _ToolNameGuard(srv), get_extraction_context,
        ),
        lambda srv: capability_cards_tools_mod.register_tools(
            _ToolNameGuard(srv),
        ),
    ]


def _register_generic_tools(server: MCPServer, get_engine, policy=None, guard=None) -> None:
    """注册通用工具（引擎直接提供，与本体定义无关）。

    policy（SemanticPolicy | None）：非空且 enabled 时启用语义白名单门禁——类/谓词
    白名单外拒绝、query_sparql 禁用、新增预定义查询；None 或未启用时逐字节向后兼容。
    guard（ToolGuard | None）：非空且 enabled 时为全部通用工具加装调用护栏
    （预算熔断/循环拦截/缓存复用/审计留痕）；None 或未启用时逐字节向后兼容
    （wrap_server_tool 关闭态原样注册，不包装、不附加 _guard 字段）。
    """

    active = policy is not None and policy.enabled
    tool = guard_mod.wrap_server_tool(server, guard)  # 关闭态等价于 server.tool

    def _deny(reason: str, **extra) -> dict:
        return {
            "denied": True,
            "reason": reason,
            "visible_classes": policy.visible_classes() if policy else [],
            "visible_predicates": policy.visible_predicates() if policy else [],
            **extra,
        }

    def _timeout_error(exc: SparqlTimeoutError) -> dict:
        """超时的结构化错误（两段式：kind=first/total + 时限 + 建议；不挂住不裸抛）。"""
        return {
            "error": "query_timeout",
            "kind": exc.kind,
            "limit_ms": exc.limit_ms,
            "message": str(exc),
            "hint": ("查询被时限拦下一次（单次超时仅放弃该查询，后续查询不受影响）；"
                     "请缩小查询范围或加 LIMIT，或调整环境变量 "
                     "ONTOLOGY_SPARQL_FIRST_RESULT_TIMEOUT_MS / ONTOLOGY_SPARQL_TOTAL_TIMEOUT_MS"),
        }

    @tool(description=(
        "SPARQL 查询（通用）：执行 SPARQL 并返回结果。SELECT → {results: [...]}（IRI 值自动转短名）；"
        "ASK → {askAnswer: true|false}。适用于任何本体，不依赖领域语义。支持面见 README"
        "「SPARQL 支持边界」。两段式超时（可选，环境变量 "
        "ONTOLOGY_SPARQL_FIRST_RESULT_TIMEOUT_MS / ONTOLOGY_SPARQL_TOTAL_TIMEOUT_MS，未设=不启用，"
        "对齐 Jena ARQ 两段式形态）：超时返回结构化错误 {error: query_timeout, kind: first|total, "
        "limit_ms, hint} 而非挂住。"))
    def query_sparql(sparql: str) -> dict:
        if active:
            return _deny("已开启语义白名单，请改用 run_predefined_query", available_queries=policy.query_names())
        try:
            result = get_engine().query_sparql(sparql)
            # #177：引擎对 ASK 返回 {"askAnswer": bool}；不要再套一层 results
            return result if isinstance(result, dict) else {"results": result}
        except SparqlTimeoutError as exc:
            return _timeout_error(exc)
        except ValueError as exc:
            # #422：SERVICE 联邦查询在解析树层被拒；MCP 用具名 error 字段回传，
            # 不把下游异常原样抛给客户端。
            return {"error": str(exc)}

    @tool(description="个体查询（通用）：返回指定类（短名，含其子类）的全部个体短名。如 individuals('Agent')。")
    def individuals(class_name: str) -> dict:
        if active and not policy.class_allowed(get_engine(), class_name):
            return _deny(f"类「{class_name}」不在语义白名单")
        return {"class": class_name, "individuals": get_engine().individuals(class_name)}

    @tool(description="类层次（通用）：返回本体全部类的 name/label/direct_parent（启用白名单时仅返回白名单类及其子类）。")
    def classes() -> dict:
        if active:
            eng = get_engine()
            return {"classes": [c for c in eng.classes() if policy.class_allowed(eng, c["name"])]}
        return {"classes": get_engine().classes()}

    @tool(description="个体类型（通用）：返回指定个体推理后的全部类型短名（含子类推理结论）。如 types_of('dev_agent')。")
    def types_of(individual: str) -> dict:
        if active:
            types = get_engine().types_of(individual)
            return {"individual": individual, "types": [t for t in types if policy.class_allowed(get_engine(), t)]}
        return {"individual": individual, "types": get_engine().types_of(individual)}

    @tool(description="属性取值（通用）：返回主体-属性 的取值列表。如 property_values('dev_agent', 'has_capability')。")
    def property_values(subject: str, property_name: str) -> dict:
        if active and not policy.predicate_allowed(property_name):
            return _deny(f"谓词「{property_name}」不在语义白名单")
        return {"subject": subject, "property": property_name,
                "values": get_engine().property_values(subject, property_name)}

    @tool(description="重新推理（通用）：重新执行 OWL 2 RL 推理与 R2 规则，返回三元组数量统计与个体数。")
    def infer() -> dict:
        return get_engine().infer()

    @tool(description=(
        "结构化证明导出（通用）：给定一个结论三元组（主体/谓词/客体短名或字面量），返回机器可读的证明 JSON"
        "——{mode, rule, axioms, premises, conclusion}。mode=asserted（本体直接断言）/ derived"
        "（推理产生，含公理依据与前提事实链）/ unproven（图中不存在）。支持 OWL 四类推理规则："
        "property_chain（属性链）、transitive（传递闭包）、class_membership（subClassOf 类型判定）、"
        "inverse_of（逆属性）；以及规则层产物（SHACL SPARQLRule，rule 为规则 id，premises 为 WHERE 前提边）。"
        "客体支持布尔/数值/带类型字面量（如 true、true^^xsd:boolean、4）。"
        "用于评测证据锚、可溯源审计与程序化问答。"))
    def explain_proof(subject: str, predicate: str, object: str) -> dict:
        return build_proof(get_engine(), subject, predicate, object)

    @tool(description=(
        "受控预定义查询清单（通用）：启用语义白名单后，列出可安全调用的预定义查询及参数说明；"
        "未启用时返回未配置提示。"))
    def predefined_queries() -> dict:
        if active:
            return {"policy_enabled": True, "available_queries": policy.query_descriptions()}
        return {"policy_enabled": False, "available_queries": [],
                "message": "未配置语义白名单（access_policy.json），请配置后启用"}

    @tool(description=(
        "执行受控预定义查询（通用）：按名调用预定义查询并传参，结果只含白名单内的业务概念字段。"
        "参数为短名（如任务/智能体短名）；渲染后由白名单复核。未启用策略时返回提示。"))
    def run_predefined_query(name: str, params: dict) -> dict:
        if not active:
            return {"policy_enabled": False, "message": "未配置语义白名单（access_policy.json），请配置后启用"}
        eng = get_engine()
        short_to_iri = lambda v: f"<{eng.NS[v]}>"
        rendered = policy.render_predefined(name, params, short_to_iri)
        if not rendered["ok"]:
            return {"denied": True, "reason": rendered["error"]}
        try:
            result = eng.query_sparql(rendered["sparql"])
            payload = result if isinstance(result, dict) else {"results": result}
            return {"query": rendered["name"], **payload}
        except SparqlTimeoutError as exc:
            return _timeout_error(exc)

    @tool(description=(
        "时序事实查询（通用）：返回指定属性在时刻 at（缺省=今天）的活跃事实。按主体级 "
        "validFrom/validTo 时间窗过滤（半开区间 [from,to)：at==from 活跃、at==to 失效）；"
        "无时间戳的事实永远活跃；失效事实进 inactive（失效而非删除，原始三元组仍在图中）；"
        "非法时间戳进 warnings。如 active_facts('assigned_to', '2026-10-22')。"))
    def active_facts(property: str, at: str | None = None) -> dict:
        return get_engine().facts_at(property, at)

    @server.tool(description=(  # 自省工具不经护栏 wrap（查询状态不应被预算熔断）
        "调用护栏状态（通用）：返回 ToolGuard 预算用量（used/limit/remaining）、循环阈值、"
        "缓存命中统计与最近审计尾部（环形缓冲保留 audit_tail 条）；护栏未配置或关闭时"
        "如实返回 enabled=false 并说明行为与无护栏版本一致，不报错。"))
    def guard_status() -> dict:
        if guard is None:
            return {"enabled": False,
                    "message": "未配置调用护栏（guard_config.json），行为与无护栏版本一致"}
        return guard.status()

    @server.tool(description=(
        "管线质量门禁（通用）：输入建模草稿 Turtle（+可选 ABox），按 docs/MODELING_GATES.md "
        "四道闸门 fail-fast 过闸——G1 DL 格式（防 OWL-Full/主键陷阱，owlready2+结构断言）→ "
        "G2 一致性（owlrl 物化+矛盾检查，HermiT 为可选增强）→ G3 物化冒烟（领域 gates_smoke.json "
        "断言集）→ G4 SHACL 形状校验（pipeline/shapes）。返回逐闸 {status, evidence, remediation}"
        "与整体结论 {overall, failed_at, next}；failed_at 一眼定位卡闸位置，未执行闸门标 not_run。"
        "gates 可选单闸调试（如 ['G3']），空列表全部 skipped（非假通过）。废品不出车间："
        "不达标打回重做，从文档图变成可执行机制。"))
    def pipeline_gate(ttl: str, abox: str | None = None,
                      gates: list[str] | None = None) -> dict:
        return run_gates(ttl, abox, gates)

    @tool(description=(
        "SHACL 业务规则执行（通用）：对当前图执行领域包 rules/*.ttl 的 SHACL 规则"
        "（W3C 标准规则语言，pyshacl 原生执行，不自造规则格式），CONSTRUCT 产出派生"
        "三元组并按文件归因（每文件独立执行 + 图差集），改规则文件即改业务口径、"
        "无需发版。max_iterations 控制连锁轮数（默认 10；触上限停止且 "
        "exceeded_iterations=true 如实报告，不静默截断）；dry_run=true 在图副本上"
        "预览产出、引擎原图不动；rules 可选指定规则文件列表（缺省=当前领域全部规则"
        "文件，无规则时如实说明）。与 validate_shapes 分工：校验管「数据合不合格」，"
        "本工具管「推出新结论」。"))
    def run_rules(max_iterations: int = 10, dry_run: bool = False,
                  rules: list[str] | None = None) -> dict:
        return rules_mod.apply_rules(get_engine(), rules,
                                     max_iterations=max_iterations, dry_run=dry_run)

    @tool(description=(
        "SHACL 业务规则清单（通用）：列出领域包 rules/*.ttl 的规则（只解析不执行）——"
        "每文件的规则 id / 类型 / 语义标注（label/comment）/ 停用状态；三元组规则"
        "（sh:TripleRule）标注 supported=false（第一版仅执行 SPARQLRule）。"
        "无规则文件时如实说明。配 run_rules 使用：先看清单再执行。"))
    def list_rules(rules: list[str] | None = None) -> dict:
        return rules_mod.list_rules(rules)

    @tool(description=(
        "模块合并冲突预检（通用）：输入外部本体 RDF 文本（默认 Turtle），与当前领域**原始"
        "声明图**（raw，不含推理物化结论）做三类"
        "冲突扫描——①同 URI 异定义（subClassOf/domain/range 签名差异，conflict 级）；"
        "②名称冲突（同 rdfs:label 或同短名但 IRI 不同：同名不同义，warning 级需人工确认）；"
        "③公理矛盾（incoming X ⊑ B 与 current X ⊑ A 且 A disjointWith B 不相容）。"
        "返回 {summary, conflicts, warnings, info} 分级清单，每条附双侧事实对照与处置建议"
        "（rename/align/skip）；纯新增实体归 info 不算冲突。只体检不合并：处置决策是人的"
        "语义判断。零交集时 overlap=0 零冲突诚实报告；语法错 fail-fast 返回 error。"))
    def merge_check(rdf_content: str, format: str = "turtle") -> dict:
        # #400：签名比较用原始声明图（raw），不用推理物化图——owlrl 会给
        # 每个类补自反 / 传递 subClassOf，逐字一致的入侧会被误报成 45 条冲突。
        return run_merge_check(get_engine().raw, rdf_content, format)


def _make_sighup_handler(reload_fn):
    """返回 SIGHUP 热重载回调（issue #6 根因修复：兼容两种注册路径的调用约定）。

    - `signal.signal(SIGHUP, h)`   → h(signum, frame)   （2 个位置参数）
    - `loop.add_signal_handler(…)` → callback()          （无参调用）
    此前固定签名 (signum, frame) 在 asyncio 路径下抛 TypeError，_reload 从未执行。
    """

    def _on_sighup(*_args):
        reload_fn("sighup")

    return _on_sighup


async def _async_main(main_async, on_sighup):
    """在事件循环内注册 SIGHUP（asyncio 可靠信号路径）后运行 MCP 服务。"""
    loop = asyncio.get_running_loop()
    try:
        loop.add_signal_handler(signal.SIGHUP, on_sighup)
        print("[info] SIGHUP 热重载已注册（事件循环，kill -HUP <pid> 生效）",
              file=sys.stderr, flush=True)
    except (NotImplementedError, RuntimeError, ValueError):
        print("[info] 当前平台不支持 SIGHUP（热重载可改走 HTTP API reload 或重启进程）",
              file=sys.stderr, flush=True)
    await main_async


def _run_server(server, transport: str, on_sighup, **kwargs):
    """替代 server.run()：自行 asyncio.run，先注入 SIGHUP 再进入服务主循环。"""
    if transport == "stdio":
        asyncio.run(_async_main(server.run_stdio_async(), on_sighup))
    else:
        asyncio.run(_async_main(server.run_streamable_http_async(**kwargs), on_sighup))


def combined_http_app(servers: dict[str, MCPServer], *, host: str = "127.0.0.1",
                      aliases: dict[str, str] | None = None,
                      control: dict | None = None,
                      allowed_hosts=None, allowed_origins=None):
    """把多个 MCPServer 挂到同一 ASGI 应用的不同路径（#171，单进程单引擎）。

    SDK 的 `streamable_http_app()` 每次调用会为对应 server 创建并记住一个
    session manager；这里把多个 app 的路由合并，并在同一个 lifespan 里
    依次进入各自的 `session_manager.run()`——不能分别 `run_streamable_http_async`
    （那会各起一个进程/端口，正是 issue 红线禁止的形态）。

    aliases：旧路径兼容（如 {"/mcp": "/mcp/ontology"}）。别名复用主路由的
    endpoint（同一个 session manager），不会创建第二份会话管理。

    返回的 Starlette app 由调用方交给 uvicorn 启动；`session_manager` 在
    `streamable_http_app()` 调用后才可读，所以这里先建 app 再取 manager。
    """
    from starlette.applications import Starlette
    from starlette.responses import JSONResponse
    from starlette.routing import Route

    # #718：三端点共用同一份显式传输安全设置；即使 --host 0.0.0.0 也照样校验白名单。
    transport_security = build_transport_security(allowed_hosts, allowed_origins)
    sub_apps = {
        path: server.streamable_http_app(
            streamable_http_path=path, host=host, transport_security=transport_security,
        )
        for path, server in servers.items()
    }
    routes = []
    endpoints = {}
    for path, app in sub_apps.items():
        routes.extend(app.routes)
        endpoints[path] = getattr(app.routes[0], "endpoint", None)
    for alias, primary in (aliases or {}).items():
        endpoint = endpoints.get(primary)
        if endpoint is not None:
            routes.append(Route(alias, endpoint=endpoint))

    # #277：跨进程换域控制面（不占用 MCP 协议路径，不打断已建立会话）。
    if control:
        async def _status_endpoint(_request):
            return JSONResponse(control["status"]())

        async def _switch_endpoint(request):
            try:
                body = await request.json()
            except Exception:  # noqa: BLE001 —— 空 body 也允许，按空领域处理
                body = {}
            target = str((body or {}).get("domain") or "").strip()
            try:
                result = control["switch"](target)
            except Exception as exc:  # noqa: BLE001 —— MCP 侧失败原样回报给 API
                return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
            return JSONResponse({"ok": True, **result})

        async def _reload_endpoint(_request):
            try:
                result = control["reload"]()
            except Exception as exc:  # noqa: BLE001 —— MCP 侧失败原样回报给 API
                return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
            return JSONResponse({"ok": True, **result})

        routes.append(Route("/control/status", _status_endpoint, methods=["GET"]))
        routes.append(Route("/control/switch-domain", _switch_endpoint, methods=["POST"]))
        # #548：L2 同包重载。领域名不变、代码变了，必须让 MCP 真正重读包代码。
        routes.append(Route("/control/reload-domain", _reload_endpoint, methods=["POST"]))

    @contextlib.asynccontextmanager
    async def lifespan(_app):
        async with contextlib.AsyncExitStack() as stack:
            for server in servers.values():
                await stack.enter_async_context(server.session_manager.run())
            yield

    return Starlette(routes=routes, lifespan=lifespan)


def _run_http_app(app, host: str, port: int, on_sighup):
    """在事件循环内运行组合后的 ASGI 应用（保留 SIGHUP 热重载）。"""
    async def _serve():
        import uvicorn

        config = uvicorn.Config(app, host=host, port=port, log_level="info")
        await uvicorn.Server(config).serve()

    asyncio.run(_async_main(_serve(), on_sighup))


def load_target(onto: str, mod, imported: bool, name: str, settings) -> tuple:
    """按目标领域重建引擎 + 适配器（规则层与 API 激活流水线同序）。"""
    if imported:
        # 导入的本体没有领域包 / 规则目录：只读通用适配器，不重新物化
        engine = OntologyEngine(onto_path=onto, extensions_dir=None)
        return engine, mod.ImportedOntologyAdapter(engine)
    # #606：静态领域走统一构造助手，题集 fixtures 在物化前注入；
    # 显式给出包目录，避免 MCP 与 API 读到不同副本的夹具。
    engine = engine_for_domain(
        name, onto, package_dir=os.path.dirname(mod.__file__), extensions_dir=None,
    )
    # 规则层在加载路径上：owlrl 物化 → rules/*.ttl → 适配器构造。
    # 显式传本领域包的规则目录（不走默认发现），避免读到别的包。
    rules_dir = os.path.join(os.path.dirname(mod.__file__), "rules")
    rule_paths = []
    if os.path.isdir(rules_dir):
        rule_paths = sorted(
            os.path.join(rules_dir, f) for f in os.listdir(rules_dir)
            if f.endswith(".ttl")
        )
    if rule_paths:
        report = rules_mod.apply_rules(engine, rule_paths)
        if not report.get("ok"):
            # 带诊断地降级：坏文件不影响领域起服务，但错误必须可见
            bad = ", ".join(f["file"] for f in report.get("files", []) if f.get("error"))
            print(f"[mcp] 规则文件执行有错误（{bad}），详见 run_rules 报告；领域照常加载",
                  file=sys.stderr, flush=True)
    return engine, load_domain(name, engine, settings=settings)


def load_imported_runtime():
    """加载当前导入的本体（#171）：返回 (domain 模块, 引擎, 适配器, source 路径, meta)。

    `--domain imported` 不加载任何领域包：引擎直接绑定 `workspaces/_current.json`
    指向的 `source.owl`，适配器用框架内置的 `ImportedOntologyAdapter`。
    没有导入态工作区时抛 RuntimeError（由 main 转成 argparse 错误），
    不静默退回某个预置领域——那会让用户以为在查导入的本体。
    """
    from api import workspaces
    from domains import imported as imported_mod

    current = workspaces.get_current()
    if not current or current.get("mode") != "imported":
        raise RuntimeError(
            "--domain imported 需要当前存在导入态本体：请先在网页 / API 上传 .owl，"
            "或改用 --domain <已安装领域名>"
        )
    workspace_id = str(current.get("current_id") or "")
    source = workspaces.source_path(workspace_id)
    meta = workspaces.read_meta(workspace_id)
    if meta is None or not source.is_file():
        raise RuntimeError(
            f"当前导入工作区不可用（id={workspace_id or '空'}）：source.owl 或 meta.json 缺失"
        )
    engine = OntologyEngine(str(source), extensions_dir=None)
    return imported_mod, engine, imported_mod.ImportedOntologyAdapter(engine), str(source), meta


def load_imported_or_fallback(settings) -> tuple:
    """#438：`--domain imported` 启动期加载；无当前导入态时降级到默认领域。

    返回 `(mod, engine, adapter, onto, imported, degraded_reason)`。能绑定导入
    工作区就按导入态启动；绑定不了（工作区被删 / 指针为空）则回退到配置的默认
    领域，并返回降级原因。没有任何可回退的默认领域时原样抛 RuntimeError，
    由 main 转成 argparse 错误——「降级」不能变成「随便猜一个领域」。
    """
    try:
        mod, engine, adapter, onto, _meta = load_imported_runtime()
        return mod, engine, adapter, onto, True, None
    except RuntimeError as exc:
        default = settings.effective_default()
        if default is None:
            raise
        mod = load_domain_module(default, settings=settings)
        onto = package_onto_path(default, settings=settings)
        if not onto:
            raise RuntimeError(
                f"导入态不可用（{exc}），且默认领域「{default}」未解析到本体文件"
            ) from exc
        engine, adapter = load_target(onto, mod, False, default, settings)
        return mod, engine, adapter, onto, False, str(exc)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="本体推理 MCP Server（内嵌引擎；/mcp/ontology 领域工具，/mcp/cq CQ 工具，/mcp/project 项目管理工具）")
    parser.add_argument("--domain", default=None,
                        help="领域包标识（缺省取配置 domains.default；未配置且 root 下唯一时自动选用；"
                             "传 imported 绑定当前导入的本体）")
    parser.add_argument("--domains-root", default=None,
                        help="领域包根目录（缺省取配置 domains.root）")
    parser.add_argument("--transport", choices=["stdio", "streamable-http"], default="streamable-http",
                        help="传输协议（默认 streamable-http，供豆包连接器；stdio 供本地 Client）")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=9000,
                        help="streamable-http 端口（默认 9000，避免与推理 API 8000 冲突）")
    parser.add_argument("--allowed-hosts", action="append", default=[], metavar="PATTERN",
                        help="追加允许的 Host 头模式（可重复或逗号分隔；追加在回环默认值之后，不替换默认值）。"
                             "示例：--allowed-hosts \"host.docker.internal:*\" --allowed-hosts \"192.168.1.10:*\"")
    parser.add_argument("--allowed-origins", action="append", default=[], metavar="ORIGIN",
                        help="追加允许的 Origin 头（必须 http:// 或 https:// 开头，可重复或逗号分隔；"
                             "示例：--allowed-origins \"https://mcp.example.com:*\"）")
    parser.add_argument("--watch", action="store_true", default=False,
                        help="文件监听热重载：本体文件（核心 owl + extensions/）变化自动重载，无需 kill -HUP")
    parser.add_argument("--watch-interval", type=float, default=2.0,
                        help="文件监听轮询间隔（秒，默认 2）")
    args = parser.parse_args()
    allowed_hosts, allowed_origins = _validate_allowlists(
        parser, args.allowed_hosts, args.allowed_origins,
    )

    # 领域包自声明本体文件；领域名与 root 由配置决定（CLI 可覆盖）。
    # imported 是保留名，不能走 check_domain_name，单独解析。
    imported_mode = args.domain == "imported"
    engine0 = adapter0 = None
    degraded_reason: str | None = None
    if imported_mode:
        settings = load_config(cli_root=args.domains_root)
        domain_name = "imported"
        try:
            domain_mod, engine0, adapter0, onto_path, imported_mode, degraded_reason = (
                load_imported_or_fallback(settings)
            )
        except RuntimeError as exc:
            parser.error(str(exc))
        if degraded_reason:
            domain_name = domain_mod.NAME
            print(
                f"[mcp] 警告：--domain imported 无法绑定当前导入态（{degraded_reason}）；"
                f"已降级到默认领域「{domain_name}」启动。"
                "上传 / 激活新的导入本体后可用 /control/switch-domain 切回 imported。",
                file=sys.stderr, flush=True,
            )
        description = domain_mod.DESCRIPTION
    else:
        settings = load_config(cli_root=args.domains_root, cli_domain=args.domain)
        domain_name = settings.effective_default()
        if domain_name is None:
            installed = settings.installed()
            if installed:
                parser.error(
                    f"未确定默认领域：{settings.root} 下已安装多个领域：{', '.join(installed)}。"
                    "请用 --domain <name> 指定，或执行 "
                    "python scripts/ontologyctl.py domain use <name>，"
                    "或在 config/domain.json 设置 domains.default。"
                )
            parser.error(
                f"未确定默认领域：{settings.root} 下尚未安装任何领域包。"
                "请执行 python scripts/ontologyctl.py domain install "
                "--from ./examples/agent_task，或用 --domain 指定。"
            )
        domain_mod = load_domain_module(domain_name, settings=settings)
        # 领域包的 ONTO_FILE 可能是相对路径（如 _minimal 的 "minimal.owl"）；
        # 统一经 package_onto_path 解析成包内绝对路径，避免 MCP 以 CWD 为基准找本体。
        onto_path = package_onto_path(domain_name, settings=settings)
        if not onto_path:
            parser.error(
                f"领域「{domain_name}」未解析到本体文件；请在包内 config.json 声明 "
                "onto_file，或确保包内恰好有一个 *.owl。"
            )
        description = domain_mod.DESCRIPTION

    # 运行态（#277）：领域 / 引擎 / 适配器放进可变 runtime；工具闭包只读它，
    # 换域时无需重启进程，也不会把旧领域实例捕获进闭包。
    runtime: dict = {
        "domain": domain_name,
        "mod": domain_mod,
        "onto": onto_path,
        "imported": imported_mode,
        "description": description,
        "settings": settings,
        "loaded_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "content_hash": None,       # #552：加载时内容指纹，状态查询不重算
        "engine": engine0,
        "adapter": adapter0,
        "server": None,
        "domain_tools": set(),
        "generic_tools": set(),
        "extra_tools": set(),
        # #436：框架级、随本体走的工具集（建议工具等）注册器。换域时按这份
        # 清单重挂，而不是只重挂「引擎直接提供」的通用工具。
        "extra_tool_registrars": [],
        # #438：启动期降级原因；正常为 None。换域成功后清空。
        "degraded_reason": degraded_reason,
    }
    switch_lock = threading.RLock()

    if engine0 is None:
        runtime["engine"], runtime["adapter"] = load_target(
            onto_path, domain_mod, imported_mode, domain_name, settings,
        )
        runtime["content_hash"] = _content_hash(imported_mode, onto_path, domain_mod)
    else:
        runtime["content_hash"] = _content_hash(
            imported_mode, onto_path, domain_mod
        )

    def get_engine() -> OntologyEngine:
        return runtime["engine"]

    def get_adapter():
        return runtime["adapter"]

    def get_cq_context() -> tuple[str, Path | None]:
        """CQ 身份（#164/#171/#277）：与 REST 共用 identity_for；换域后自动跟随。"""
        adapter = runtime["adapter"]
        name = getattr(adapter, "NAME", runtime["domain"])
        seed = None
        if not runtime["imported"]:
            package_file = getattr(runtime["mod"], "__file__", None)
            if package_file:
                candidate = Path(package_file).parent / "cq_tests.json"
                if candidate.is_file():
                    seed = candidate
        return cq_store.identity_for(name, seed)

    def get_materials_context() -> dict:
        """资料工具上下文（#622）：当前领域名、epoch 与包目录。"""
        domain = runtime["domain"]
        content_hash = runtime.get("content_hash")
        epoch = f"{domain}:{content_hash}" if content_hash else domain
        package_dir = None
        if not runtime["imported"]:
            try:
                package_dir = str(
                    runtime["settings"].domain_dir(domain)
                )
            except Exception:  # noqa: BLE001 —— 拿不到包目录时按导入态语义降级
                package_file = getattr(runtime["mod"], "__file__", None)
                package_dir = str(Path(package_file).resolve().parent) if package_file else None
        return {"domain": domain, "epoch": epoch, "package_dir": package_dir}

    def get_extraction_context() -> dict:
        """抽取工具上下文（#623）：领域名、epoch、包目录、本体标识与当前引擎。"""
        base = get_materials_context()
        ontology_id, _seed = get_cq_context()
        return {
            **base,
            "ontology_id": ontology_id,
            "engine": runtime["engine"],
        }

    def get_advice_context() -> tuple[str, str, list[dict]]:
        """建议上下文身份（#392）：本体标识 + 领域名 + 说明页示例题。

        示例题只用于体检里的「示例题 N 道」一项；取不到就传空，不能因为
        生成说明失败让建议工具不可用（三数本身与领域页同源）。
        """
        ontology_id, _seed = get_cq_context()
        examples: list[dict] = []
        try:
            if runtime["imported"]:
                from domains import imported as imported_mod

                guide = imported_mod.build_guide(
                    runtime["engine"], filename=os.path.basename(runtime["onto"] or ""),
                )
            else:
                from domains.registry import load_domain_guide

                guide = load_domain_guide(runtime["domain"], runtime["mod"])
            examples = [item for item in guide.get("examples") or [] if isinstance(item, dict)]
        except Exception:  # noqa: BLE001 —— 说明生成失败不影响建议工具
            examples = []
        return ontology_id, runtime["domain"], examples

    def _reload(trigger: str, *, force_code: bool = False,
                raise_on_error: bool = False) -> bool:
        """重建引擎 + 适配器；失败保持旧状态。SIGHUP / 文件监听 / 控制面共用。

        显式传 None（而非旧引擎的 extensions_dir）让 OntologyEngine.__init__ 总是重新
        检测 extensions/ 目录（issue #6）：MCP 启动后新建的增量目录，热重载即生效，
        无需重启进程（与 API 端 reload 行为一致）。

        `force_code=True` 时显式重执行领域包代码（L2）；`raise_on_error=True`
        供 `/control/reload-domain` 把失败原因原样回报给 API。
        """
        try:
            mod = runtime["mod"]
            if not runtime["imported"] and force_code:
                # 重执行后必须用**新模块**建适配器；否则 L2 只是把同一个旧类
                # 再实例化一遍，改 `adapter.py` 不会生效（#548 的核心症状）。
                mod = load_domain_module(
                    runtime["domain"], settings=runtime["settings"], reload=True
                )
            new_engine, new_adapter = load_target(
                runtime["onto"], mod, runtime["imported"],
                runtime["domain"], runtime["settings"],
            )
        except Exception as exc:
            print(f"[{trigger}] 重载失败（保持旧状态）: {exc}", file=sys.stderr, flush=True)
            if raise_on_error:
                raise
            return False
        runtime["mod"] = mod
        runtime["engine"], runtime["adapter"] = new_engine, new_adapter
        runtime["content_hash"] = _content_hash(
            runtime["imported"], runtime["onto"], mod
        )
        runtime["loaded_at"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
        print(f"[{trigger}] 本体已热重载：{len(new_engine.g)} 三元组，"
              f"{len(set(new_engine.g.subjects()) | set(new_engine.g.objects()))} 节点，"
              f"extensions_dir={new_engine.extensions_dir}",
              file=sys.stderr, flush=True)
        return True

    def _reload_domain_control() -> dict:
        """`/control/reload-domain`（#548 L2）：重执行领域代码并重挂工具。"""
        with switch_lock:
            if not _reload("reload-domain", force_code=True, raise_on_error=True):
                raise RuntimeError("领域重载失败（保持旧状态）")
            _reregister_tools()
            print(f"[reload-domain] 已重载 {_label()}（{runtime['domain']}）："
                  f"工具 {_status()['tools']} 个", file=sys.stderr, flush=True)
            return _status()

    def _label() -> str:
        adapter = runtime["adapter"]
        if runtime["imported"]:
            return "导入的本体"
        return f"{getattr(adapter, 'NAME', runtime['domain'])} 领域"

    def _status() -> dict:
        return _runtime_status(runtime)

    def _reregister_tools() -> None:
        """换域后只换注册表：领域 / 通用 / 框架级扩展工具各按生命周期重挂（#436）。"""
        reregister_tools(
            runtime.get("server"), runtime,
            get_engine=get_engine, get_adapter=get_adapter, status_provider=_status,
        )
        try:
            runtime["server"].title = f"本体推理服务（{_label()}）"
        except Exception:  # noqa: BLE001 —— 标题只是展示，不因它失败影响换域
            pass

    def _switch_domain(target: str) -> dict:
        """#277 R1：换域 = 重建引擎/适配器 + 重挂工具；失败回滚到旧状态。

        #548：目标等于当前领域时**不再短路**。同名不代表同内容——包被
        `install --force` 覆盖后，调同步接口必须真的重读代码；短路的代价是
        两处状态页都显示「正常」，只有工具行为还是旧的。
        """
        target = str(target or "").strip()
        if not target:
            raise ValueError("domain 不能为空")
        with switch_lock:
            snapshot = dict(runtime)
            try:
                if target == "imported":
                    mod, engine, adapter, onto, _meta = load_imported_runtime()
                    imported = True
                else:
                    installed = settings.installed()
                    if target not in installed:
                        raise ValueError(
                            f"领域 {target!r} 未安装；可切换：{', '.join(installed) or '无'}"
                        )
                    # 内容哈希变了就隐式重载（registry 的缓存判据），同名同内容则复用。
                    mod = load_domain_module(target, settings=settings)
                    onto = package_onto_path(target, settings=settings)
                    if not onto:
                        raise ValueError(f"领域「{target}」未解析到本体文件")
                    engine, adapter = load_target(onto, mod, False, target, settings)
                    imported = False
                runtime.update(
                    domain=target, mod=mod, onto=onto, imported=imported,
                    engine=engine, adapter=adapter,
                    description=getattr(mod, "DESCRIPTION", ""),
                    loaded_at=time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                    content_hash=_content_hash(imported, onto, mod),
                    degraded_reason=None,
                )
                _reregister_tools()
                print(f"[switch-domain] 已切到 {_label()}（{target}）："
                      f"工具 {_status()['tools']} 个", file=sys.stderr, flush=True)
                return _status()
            except Exception:
                runtime.clear()
                runtime.update(snapshot)
                try:
                    _reregister_tools()
                except Exception:  # noqa: BLE001 —— 回滚尽力而为，原错误继续上抛
                    pass
                raise

    _on_sighup = _make_sighup_handler(_reload)

    try:
        signal.signal(signal.SIGHUP, _on_sighup)
    except (AttributeError, ValueError):
        pass  # SIGHUP 不可用平台；事件循环内 add_signal_handler 会再次尝试并给出日志

    # 文件监听热重载（REQ-01.2 双通道）：三类指纹分别对应三种动作。
    # 环境无关（信号在部分运行环境被抑制），改文件即生效。
    if args.watch:
        def _stat_sig(paths):
            return [
                (str(p), os.path.getmtime(p), os.path.getsize(p))
                for p in paths if os.path.exists(p)
            ]

        def _package_dir() -> Path | None:
            if runtime["imported"]:
                return None
            package_file = getattr(runtime["mod"], "__file__", None)
            return Path(package_file).resolve().parent if package_file else None

        def _fingerprint():
            # engine：核心本体 + extensions/（L1，重建引擎）
            engine_paths = [runtime["onto"]]
            ext = runtime["engine"].extensions_dir
            if ext and os.path.isdir(ext):
                engine_paths += sorted(
                    os.path.join(ext, f) for f in os.listdir(ext)
                    if f.endswith((".ttl", ".owl", ".rdf", ".xml")))
            # code：领域包 .py / config.json / derivation.json / rules/*.ttl（L2）
            # guide：guide.json（只重读说明，不重建引擎）
            code_paths: list = []
            guide_paths: list = []
            pkg = _package_dir()
            if pkg is not None:
                code_paths += sorted(p for p in pkg.rglob("*.py")
                                     if "__pycache__" not in p.parts)
                for name in ("config.json", "derivation.json"):
                    candidate = pkg / name
                    if candidate.is_file():
                        code_paths.append(candidate)
                rules_dir = pkg / "rules"
                if rules_dir.is_dir():
                    code_paths += sorted(rules_dir.glob("*.ttl"))
                guide = pkg / "guide.json"
                if guide.is_file():
                    guide_paths.append(guide)
            return (
                _stat_sig(engine_paths),
                _stat_sig(code_paths),
                _stat_sig(guide_paths),
            )

        def _watch_loop():
            seen = _fingerprint()
            while True:
                time.sleep(args.watch_interval)
                try:
                    cur = _fingerprint()
                except OSError:
                    continue
                if cur == seen:
                    continue
                engine_changed = cur[0] != seen[0]
                code_changed = cur[1] != seen[1]
                guide_changed = cur[2] != seen[2]
                seen = cur
                if code_changed:
                    # L2：重执行包代码，并按新的 mcp.py 重挂工具（新增/删除工具也能生效）
                    if _reload("watch", force_code=True):
                        _reregister_tools()
                elif engine_changed:
                    _reload("watch")
                elif guide_changed:
                    # 说明页按请求现读（load_domain_guide），无需重建引擎。
                    print("[watch] 说明文件 guide.json 已更新；说明按请求现读，"
                          "无需重载引擎", file=sys.stderr, flush=True)

        threading.Thread(target=_watch_loop, daemon=True).start()
        print(f"[info] 文件监听热重载已启动（间隔 {args.watch_interval}s；"
              "核心本体 + extensions/ + 领域代码 / 说明）",
              file=sys.stderr, flush=True)

    ontology_server = build_server(
        get_engine, get_adapter, runtime["domain"], runtime["description"],
        with_domain_tools=not runtime["imported"],
        domain_provider=lambda: runtime["domain"],
        session_transport=args.transport,
        session_endpoint="stdio" if args.transport == "stdio" else "/mcp/ontology",
        instructions_extra=STDIO_MERGE_INSTRUCTIONS if args.transport == "stdio" else "",
    )
    runtime["server"] = ontology_server
    runtime["domain_tools"] = set(getattr(ontology_server, "_domain_tool_names", set()))
    # #392 / #436：建议工具是框架级（随本体走），不依赖领域包；注册器登记进
    # runtime，换域时与通用工具分开重挂，避免被当成「只删不挂」的旧集合。
    # 注意：build_server 已注册通用工具，所以先记下基线再注册建议工具，
    # 否则 extra_tools 会把通用工具也算进去（#436 的计数会失真）。
    before_extra = _tool_names(ontology_server)
    runtime["extra_tool_registrars"] = _extra_tool_registrars(
        get_engine, get_advice_context, get_materials_context, get_extraction_context,
    )
    for registrar in runtime["extra_tool_registrars"]:
        registrar(ontology_server)
    runtime["extra_tools"] = _tool_names(ontology_server) - before_extra
    register_status_tool(ontology_server, _status)
    runtime["generic_tools"] = (
        _tool_names(ontology_server) - runtime["domain_tools"] - runtime["extra_tools"]
    )
    cq_server = build_cq_server(
        get_engine, get_cq_context,
        domain_provider=lambda: runtime["domain"],
        session_transport=args.transport,
        session_endpoint="stdio" if args.transport == "stdio" else "/mcp/cq",
    )
    project_server = build_project_server(
        session_transport=args.transport,
        session_endpoint="stdio" if args.transport == "stdio" else "/mcp/project",
    )

    label = _label()
    if runtime["imported"]:
        label = f"{runtime['mod'].DISPLAY_NAME}（{Path(runtime['onto']).name}）"

    if args.transport == "stdio":
        # stdio 只有单通道：CQ 工具、项目管理工具与本体工具合并到同一个 server。
        # cq_ / domain_project_ / domain_authoring_ 前缀不冲突（重名会被 _ToolNameGuard 拦下）。
        cq_tools_mod.register_tools(_ToolNameGuard(ontology_server), get_engine, get_cq_context)
        domain_project_tools_mod.register_tools(_ToolNameGuard(ontology_server))
        print(f"[info] 本体推理 MCP Server（{label}）已启动（stdio，含 CQ / 项目管理工具）；"
              "kill -HUP / 文件监听热重载", file=sys.stderr, flush=True)
        _run_server(ontology_server, "stdio", _on_sighup)
    else:
        app = combined_http_app(
            {
                "/mcp/ontology": ontology_server,
                "/mcp/cq": cq_server,
                "/mcp/project": project_server,
            },
            host=args.host,
            aliases={"/mcp": "/mcp/ontology"},   # 旧客户端兼容；project 不设别名
            control={"status": _status, "switch": _switch_domain,
                     "reload": _reload_domain_control},
            allowed_hosts=allowed_hosts,
            allowed_origins=allowed_origins,
        )
        print(f"[info] 本体推理 MCP Server（{label}）已启动（streamable-http，单进程三端点）: "
              f"http://{args.host}:{args.port}/mcp/ontology、/mcp/cq 与 /mcp/project"
              "（/mcp 为旧路径别名）；kill -HUP / 文件监听热重载",
              file=sys.stderr, flush=True)
        effective_security = build_transport_security(allowed_hosts, allowed_origins)
        print(f"[info] MCP HTTP Host 白名单：{', '.join(effective_security.allowed_hosts)}",
              file=sys.stderr, flush=True)
        _run_http_app(app, args.host, args.port, _on_sighup)
    return 0


if __name__ == "__main__":
    sys.exit(main())
