"""ontology-plugin-sdk —— 领域包唯一允许依赖的包。

这条边界是本次改造的终点，也是判断"领域到底解耦了没有"的唯一标准：

    领域包 import 的东西，必须全部来自这里（或标准库 / rdflib）。

主框架的任何模块（引擎实现、FastAPI 出口、MCP 装配、被分析的仓库路径）
都不该出现在领域包的 import 里。反过来，本包**不知道**宿主是做什么的——
它没有 `DEFAULT_NS`、没有 `ONTO_PATH`、没有领域名。

分层：
    protocol.py   适配器契约：AdapterBase / 方法清单 / 缺失判定（三态）/
                  实体 schema 与通用 create
    semantic.py   语义配置容器与 JSON 加载（纯 dataclass）
    derivation.py 推导链规则解释器（纯函数）
    abox.py       ABox 事务仓库（事务与落盘由它管，业务谓词由领域给）
    context.py    PluginContext（门面）+ ToolRegistrar（MCP 最小面）
    engine.py     EngineProtocol + local / resolve_ns / pick_label / 属性链路径判定
    fakes.py      FakeEngine（脱离宿主单测用，刻意不推理）
    process.py    过程内核：事件形状、三态转移、轮次结论与时间线断档（零领域词、零 IO）
    cq/           CQ 工位：出题、质检、TBox 草稿引导与 L1-L5 校验

兼容性契约（PLUGIN_API）：
    本包对外冻结的是 `PLUGIN_API` 这个整数主版本，不是文件结构。次版本可以
    加符号（领域不受影响），主版本才允许改签名或删符号。

    领域包可声明 `PLUGIN_API = "2"`；不声明视为按当前主版本加载（P0–P3 的
    领域包都没写，不能因为加了版本校验就让它们加载失败）。宿主加载器读到
    不匹配的主版本应当拒绝加载并给出明确原因——静默降级会让领域在运行时
    才以 AttributeError 暴露问题，那时离根因已经很远了。
"""

from __future__ import annotations

from .abox import AboxStore
from .context import PluginContext, ToolRegistrar
from .derivation import each, expand, render_step, resolve, step, when
from .engine import (
    EngineProtocol, chain_properties, find_chain_path, local, pick_label,
    pick_label_from, resolve_ns,
)
from .fakes import FakeEngine
from .protocol import (
    BUSINESS_METHODS,
    CAPABILITIES,
    DEFAULT_GUIDE_FILE,
    GUIDE_VERSION,
    QUERY_HANDLERS_ATTR,
    APPLY_HANDLERS_ATTR,
    ENTITY_SCHEMA_ATTR,
    FRAMEWORK_METHODS,
    REQUIRED_METHODS,
    AdapterBase,
    AdapterProtocol,
    DomainGuideError,
    DomainGuideVersionError,
    apply_handlers,
    conflicting_handlers,
    create_entity,
    dangling_capabilities,
    default_explain,
    default_graph_export,
    entity_schema,
    graph_group_members,
    graph_layout_config,
    missing_methods,
    normalize_entity_payload,
    query_handlers,
    read_domain_guide,
    supports,
    undeclared_missing,
    validate_domain_guide,
    validate_entity_schema,
)
from .semantic import (
    DerivationConfig,
    DomainConfig,
    SemanticConfig,
    load_derivation_config,
    load_domain_config,
)
from . import process
from .process import (
    ACTION_STATUSES,
    CRITERION_RESULTS,
    CRITERION_UNKNOWN_DETAILS,
    DEFAULT_ENUMS,
    DECISION_BASES,
    DECISION_CONCLUSIONS,
    DECISION_STATUSES,
    DERIVED_ROUND_OUTCOMES,
    ENVELOPE_KEYS,
    EVENT_SHAPES,
    FEEDBACK_SOURCES,
    OPEN_ITEM_KINDS,
    ROUND_OUTCOMES,
    ProcessValidationError,
    Vocabulary,
    already_registered,
    decision_status,
    derive_round_outcome,
    detect_timeline_gaps,
    event_kind,
    mint_timeline_id,
    next_envelope,
    normalize_event,
    project_ledger,
    replay,
    transition_status,
    validate_event,
)

# CQ 工位（`cq` 子包）：放在最后导入，让上面各模块先完成绑定。
# 它内部要 `from ..engine import local, resolve_ns`，顺序反了会拿到半初始化的模块。
from . import cq

# 领域插件 API 主版本。整数而非 "1.2.3"：领域包只关心"还能不能用"，
# 不关心 SDK 内部改了几次文档字符串。
#
# 2：契约去掉领域形状（capability_match / orchestrate / assign 等下沉领域包），
#    `AboxStore.revoke` 参数改名；领域包须同步适配后声明 PLUGIN_API = "2"。
PLUGIN_API = "2"

# 未声明 `PLUGIN_API` 的历史领域包，等价于按这一版编写（P0–P3 都没写这行）。
# 它只用于**兼容窗口**内的加载与迁移提示，不是一个可长期依赖的默认值。
PLUGIN_API_UNDECLARED_COMPAT = "1"

# 仍接受「未声明」的 SDK 主版本窗口。SDK 主版本越过它之后，未声明一律拒绝：
# 再往后签名可能已经变了，静默按旧版加载只会把版本错位推迟到请求期。
PLUGIN_API_UNDECLARED_WINDOW = ("1", "2")


def undeclared_api_allowed(current: str | None = None) -> bool:
    """当前 SDK 主版本是否仍接受未声明 `PLUGIN_API` 的领域包（#551）。"""
    major = str(current or PLUGIN_API).strip().split(".")[0]
    return major in PLUGIN_API_UNDECLARED_WINDOW

# SDK 自身版本，仅用于诊断输出（不参与兼容性判断）。
# 与 packages/ontology-plugin-sdk/pyproject.toml 的 version 保持一致：两处都得改，
# 漏一处就会出现"装的是 1.1.0、对象自称 1.0.0"这种查起来很费劲的错位。
__version__ = "2.0.0"

__all__ = [
    # 兼容性
    "PLUGIN_API",
    "PLUGIN_API_UNDECLARED_COMPAT",
    "PLUGIN_API_UNDECLARED_WINDOW",
    "undeclared_api_allowed",
    # 契约
    "AdapterBase",
    "AdapterProtocol",
    "BUSINESS_METHODS",
    "FRAMEWORK_METHODS",
    "REQUIRED_METHODS",
    "CAPABILITIES",
    "QUERY_HANDLERS_ATTR",
    "APPLY_HANDLERS_ATTR",
    "ENTITY_SCHEMA_ATTR",
    "DEFAULT_GUIDE_FILE",
    "GUIDE_VERSION",
    "DomainGuideError",
    "DomainGuideVersionError",
    "query_handlers",
    "apply_handlers",
    "conflicting_handlers",
    "create_entity",
    "dangling_capabilities",
    "default_explain",
    "default_graph_export",
    "entity_schema",
    "graph_group_members",
    "graph_layout_config",
    "missing_methods",
    "normalize_entity_payload",
    "supports",
    "undeclared_missing",
    "validate_domain_guide",
    "read_domain_guide",
    "validate_entity_schema",
    # 引擎
    "EngineProtocol",
    "FakeEngine",
    "local",
    "resolve_ns",
    "pick_label",
    "pick_label_from",
    "chain_properties",
    "find_chain_path",
    # 配置与推导链
    "SemanticConfig",
    "DomainConfig",
    "DerivationConfig",
    "load_domain_config",
    "load_derivation_config",
    "expand",
    "render_step",
    "resolve",
    "step",
    "each",
    "when",
    # 上下文与事务
    "PluginContext",
    "ToolRegistrar",
    "AboxStore",
    # 过程内核
    "process",
    "ProcessValidationError",
    "Vocabulary",
    "EVENT_SHAPES",
    "ENVELOPE_KEYS",
    "DECISION_STATUSES",
    "DERIVED_ROUND_OUTCOMES",
    "DEFAULT_ENUMS",
    "DECISION_CONCLUSIONS",
    "DECISION_BASES",
    "FEEDBACK_SOURCES",
    "ACTION_STATUSES",
    "ROUND_OUTCOMES",
    "CRITERION_RESULTS",
    "CRITERION_UNKNOWN_DETAILS",
    "OPEN_ITEM_KINDS",
    "normalize_event",
    "event_kind",
    "validate_event",
    "transition_status",
    "decision_status",
    "replay",
    "project_ledger",
    "already_registered",
    "derive_round_outcome",
    "detect_timeline_gaps",
    "mint_timeline_id",
    "next_envelope",
    # CQ 工位
    "cq",
]
