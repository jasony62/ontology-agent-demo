"""领域包加载器：从配置指定的 root 加载任意位置的领域包。

与旧实现的差别（旧实现只能加载包内目录）：
    旧：importlib.import_module(f"domains.{name}")——只认 domains/ 下的子目录
    新：spec_from_file_location + submodule_search_locations——可加载任意路径，
        同时保持包语义，`from . import cq` 之类相对导入仍然有效

为什么不直接用 `importlib.util.spec_from_file_location("x", "__init__.py")`：
    缺少 submodule_search_locations 时模块不是合法包，
    包内任何 `from .xxx import` 都会抛
    `ImportError: attempted relative import with no known parent package`。

模块命名约定：
    加载后的全名固定为 `domains.<name>`（无论物理位置在哪），
    这样子模块会自然注册为 `domains.<name>.mcp` 等，
    既有 `from domains.agent_task import mcp` 与 conftest 别名都无需特判。

约定（契约声明见 reasoner/protocol.py）：
    NAME          str    领域标识（缺省取目录名）
    DESCRIPTION   str    领域说明
    ONTO_FILE     str    本体文件名（可选，缺省在包内找 *.owl）
    CAPABILITIES  list   声明本领域提供哪些能力（声明即承诺，见下）
    create_adapter_ctx(ctx) -> 适配器实例（唯一工厂）

CAPABILITIES 的三态语义（P1-1 起强制校验）：
    缺省 / None   视为全量能力 → 7 个契约方法缺一个就在加载时失败
    ("a", "b")    声明即承诺 → 清单内必须实现，清单外视为不提供
    ()            零能力领域（只有通用层端点可用）

用法：
    from domains import list_domains, load_domain, load_domain_module
    list_domains()                          # [{"name","description","module"}, ...]
    adapter = load_domain("agent_task", engine)
    mod = load_domain_module("agent_task")  # 需要模块本身时（conftest/测试）
"""

from __future__ import annotations

import ast
import hashlib
import importlib
import importlib.util
import json
import logging
import shutil
import sys
import warnings
from pathlib import Path
from types import ModuleType

from config import ConfigError, DomainConfig, check_domain_name, load_config

# 注意：本模块属于**引导链**——`reasoner/__init__.py` 会在 import 期固化
# ONTO_PATH，而 ONTO_PATH 又依赖本模块的 default_onto_path()。若在此处顶层
# import reasoner.*，就形成 import 期循环，且 CI 干净检出（domains/ 为空）时
# 引擎引导路径会先被算成空路径再被缓存。契约校验不是热路径，延迟导入即可。

__all__ = [
    "PACKAGE_DERIVED_DIRS",
    "PACKAGE_RUNTIME_ASSET_DIRS",
    "DomainContractError",
    "DomainNotFoundError",
    "build_probe_adapter",
    "default_onto_path",
    "domain_drift",
    "engine_for_domain",
    "file_content_hash",
    "forbidden_host_imports",
    "get_config",
    "has_key_consistency_warnings",
    "installed_record",
    "list_domains",
    "load_domain",
    "load_domain_guide",
    "load_domain_module",
    "package_content_hash",
    "package_content_id",
    "package_gate_assets",
    "package_onto_path",
    "package_shapes_path",
    "refresh_config",
    "tree_hash",
]

_MODULE_PREFIX = "domains"
logger = logging.getLogger(__name__)
_cached_config: DomainConfig | None = None

# 领域包只允许依赖 `ontology-plugin-sdk`（与标准库 / rdflib）。这些是宿主的
# 顶层模块名：领域包一旦 `from reasoner...` / `from mcp.server...`，它就不再
# 能独立发布，换宿主实现还得跟着改。加载期用 AST 扫描拦下，比等运行时
# ImportError 更早，也比代码评审更可靠。
_HOST_MODULES = frozenset({"advice", "api", "config", "cq", "domains", "materials", "mcp", "reasoner", "scripts"})
_INSTALLED_RECORD_DIR = ".installed"


class DomainNotFoundError(ConfigError):
    """root 下找不到指定的领域包。"""


class DomainContractError(ConfigError):
    """领域包存在，但不满足最小契约。"""


# ---------------------------------------------------------------- 配置


def get_config(refresh: bool = False) -> DomainConfig:
    """当前运行态配置（进程内缓存；refresh=True 重新读取文件）。"""
    global _cached_config
    if refresh or _cached_config is None:
        _cached_config = load_config()
    return _cached_config


def refresh_config() -> DomainConfig:
    """强制重新读取配置，返回新配置。"""
    return get_config(refresh=True)


# ---------------------------------------------------------------- 包加载


def _module_name(name: str) -> str:
    return f"{_MODULE_PREFIX}.{name}"


def _ensure_parent_package() -> None:
    """确保 `domains` 父包在 sys.modules 中（相对导入依赖它）。"""
    if _MODULE_PREFIX not in sys.modules:
        importlib.import_module(_MODULE_PREFIX)


def _snapshot(full: str) -> dict[str, ModuleType]:
    """记录某包及其全部子模块的当前模块对象，用于失败回滚。"""
    return {
        key: mod
        for key, mod in list(sys.modules.items())
        if key == full or key.startswith(full + ".")
    }


def _purge(full: str) -> None:
    for key in [
        key
        for key in list(sys.modules)
        if key == full or key.startswith(full + ".")
    ]:
        del sys.modules[key]


def _restore(snapshot: dict[str, ModuleType]) -> None:
    for key, mod in snapshot.items():
        sys.modules[key] = mod


def _drop_bytecode_cache(pkg_dir: Path) -> None:
    """删掉领域包内的 `__pycache__`，让 reload 真的重读源码。

    为什么非删不可：CPython 判定 .pyc 是否可用只比对（源文件 mtime 秒, 文件大小）。
    `VALUE = 1` 改成 `VALUE = 2` 这种改动**大小不变**，若编辑落在同一秒内，
    旧 pyc 被判为新鲜，reload 表面成功、实际跑的是上一版代码——热重载最不该
    出现的失败模式：不报错，只是没生效。

    这个 bug 在 macOS 开发机上一直看不见：WorkBuddy 注入的 sitecustomize 把
    `sys.dont_write_bytecode` 设成了 True，本地根本不产生 pyc。CI（Linux）上
    一跑就红。
    """
    for cache in pkg_dir.rglob("__pycache__"):
        shutil.rmtree(cache, ignore_errors=True)


# ---------------------------------------------------------------- 内容哈希 / 漂移
#
# 同一份判据同时服务三件事（#548 / #549 / #552）：
#   - 加载缓存键：内容变了就重新执行包代码，不再依赖人工 reload=True；
#   - 安装记录漂移：运行态副本是否仍是 `domain install` 写进去的那一版；
#   - 跨进程 epoch：API 与 MCP 是否跑在同一份包内容上（同名不同版本可分辨）。
# 因此哈希算法只在这里定义一次，安装器与运行时都从这里取。


def file_content_hash(path: str | Path) -> str:
    """单文件内容哈希（导入的本体用：没有包目录可遍历）。"""
    digest = hashlib.sha256()
    digest.update(Path(path).read_bytes())
    return digest.hexdigest()


# #575：运行期写入的派生物目录，不参与领域包内容身份。
# 安装记录、漂移判据、发布内容身份、加载缓存与 epoch 共用这一份口径，
# 否则「写发布账本 / 导出 CI 留痕」会被误判成内容变化。
PACKAGE_DERIVED_DIRS = ("releases", "cq_ci")

# #622：不可重建的运行态资产目录。与派生目录语义区分：派生物可重建（排除哈希
# 即可），资料须在重装时由安装器迁移保留；包内容哈希同样排除，否则每次上传
# 都会让 doctor drift 误报。
PACKAGE_RUNTIME_ASSET_DIRS = ("materials",)


def tree_hash(path: str | Path, *, exclude: tuple[str, ...] = ()) -> str:
    """目录内容哈希（相对路径 + 内容，忽略 `__pycache__`）。

    以「相对路径 + 内容」而不是 mtime 参与：`domain install --force` 覆盖同一
    目录后 mtime 可能恰好相同，而内容已经换了——按时间判断会留下旧版本。

    `exclude` 传相对目录名（如领域包内的发布账本目录 `releases`）：描述内容的
    元数据不参与内容身份，否则每写一次账本都会改变内容哈希（#567）。
    """
    root = Path(path)
    skipped = tuple(item.strip("/") for item in exclude if str(item).strip("/"))
    digest = hashlib.sha256()
    for file in sorted(p for p in root.rglob("*") if p.is_file()):
        if "__pycache__" in file.parts or file.suffix in {".pyc", ".pyo"}:
            continue
        relative = file.relative_to(root).as_posix()
        if any(relative == item or relative.startswith(f"{item}/") for item in skipped):
            continue
        digest.update(relative.encode("utf-8"))
        digest.update(b"\0")
        digest.update(file.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def package_content_hash(path: str | Path) -> str:
    """领域包内容哈希：排除派生物目录（`releases/`、`cq_ci/`）与运行态资产（`materials/`）。"""
    return tree_hash(path, exclude=PACKAGE_DERIVED_DIRS + PACKAGE_RUNTIME_ASSET_DIRS)


def package_content_id(path: str | Path) -> str:
    """领域包内容身份：`sha256:<package_content_hash>`。"""
    return f"sha256:{package_content_hash(path)}"


def installed_record(
    name: str,
    *,
    settings: DomainConfig | None = None,
    root: str | Path | None = None,
) -> dict | None:
    """读取 `<root>/.installed/<name>.json`；没有记录时返回 None。

    无记录与「记录存在但不一致」是两回事：前者说明这个副本不是本安装器写进去
    的（老部署 / 手工拷贝 / 测试临时目录），不能据此报警；后者才是漂移。
    """
    base = (
        Path(root).expanduser().resolve()
        if root is not None
        else (settings or get_config()).root
    )
    record_path = base / _INSTALLED_RECORD_DIR / f"{check_domain_name(name)}.json"
    try:
        data = json.loads(record_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def domain_drift(
    name: str,
    *,
    settings: DomainConfig | None = None,
    root: str | Path | None = None,
) -> dict:
    """运行态副本与安装记录是否一致。

    返回 `{drift, checksum, actual_checksum}`：
      - `drift=True`  记录中的 checksum 与当前目录内容哈希不同；
      - `drift=False` 一致；
      - `drift=None`  没有安装记录，**不判定为漂移**（老部署不该一升级就报错）。

    内容哈希排除运行期派生物目录（`releases/`、`cq_ci/`，见
    `PACKAGE_DERIVED_DIRS`）：正常训练回流会写这两处，不能算「有人改了运行副本」。
    旧安装记录按全量目录计算时，只差派生物目录不报漂移（`legacy_full_checksum`
    标出来，便于对账）。

    这只是可观测性判据；是否阻断由 `domains.require_pristine` 决定。
    """
    pkg_dir = _package_dir(name, settings, root)
    actual = package_content_hash(pkg_dir) if pkg_dir.is_dir() else None
    expected = (installed_record(name, settings=settings, root=root) or {}).get("checksum")
    drift = None if not expected or actual is None else actual != expected
    legacy_full_checksum = None
    if drift and pkg_dir.is_dir():
        full = tree_hash(pkg_dir)
        if expected == full:
            # 旧记录按全量目录算；差异只来自排除了的派生物目录。
            drift = False
            legacy_full_checksum = full
    result = {"drift": drift, "checksum": expected, "actual_checksum": actual}
    if legacy_full_checksum:
        result["legacy_full_checksum"] = legacy_full_checksum
    return result


def forbidden_host_imports(pkg_dir: str | Path) -> list[dict]:
    """扫描领域包源码里的宿主模块 import（#552 的边界判据）。

    只认 AST 里的真实 import，不做字符串匹配：领域包常用 `"from reasoner..."` 
    作为文档示例，字符串不该让它装不上。相对导入（`from .adapter import`）是
    包内引用，天然放行。

    返回 `[{file, module, line}]`；空列表表示边界干净。
    """
    root = Path(pkg_dir)
    found: list[dict] = []
    for file in sorted(root.rglob("*.py")):
        if "__pycache__" in file.parts:
            continue
        try:
            tree = ast.parse(file.read_text(encoding="utf-8"), filename=str(file))
        except (OSError, SyntaxError):
            continue
        for node in ast.walk(tree):
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [alias.name.split(".")[0] for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                names = [node.module.split(".")[0]]
            for module in names:
                if module in _HOST_MODULES:
                    found.append({
                        "file": file.relative_to(root).as_posix(),
                        "module": module,
                        "line": getattr(node, "lineno", 0),
                    })
    return found


def build_probe_adapter(name: str, module: ModuleType):
    """在 `FakeEngine` 上构造一次适配器并跑完整契约校验（#551）。

    安装器用它把「能装」与「能换」拉到同一强度：缺契约方法、dangling 能力、
    读写表同名、非法 ENTITY_SCHEMA 都在安装阶段暴露，而不是等激活时才失败。

    依赖真实图的两项检查（`owl:hasKey` 一致性）在 FakeEngine 的空图上自然
    空转——这正是它可以当探针的原因，不是缺陷。适配器构造必须无 IO 副作用，
    这是 `PluginContext` 契约的一部分。
    """
    from ontology_plugin_sdk import FakeEngine, PluginContext

    engine = FakeEngine()
    adapter = module.create_adapter_ctx(PluginContext.for_module(module, engine))
    _validate_capability_agreement(name, module, adapter)
    _validate_adapter(name, adapter)
    return adapter


def _package_dir(name: str, settings: DomainConfig | None, root: str | Path | None) -> Path:
    if root is not None:
        base = Path(root).expanduser().resolve()
        candidate = (base / name).resolve()
        try:
            candidate.relative_to(base)
        except ValueError as exc:  # 防御：理论上 name 已过 check_domain_name
            raise ConfigError(f"领域目录越界：{candidate} 不在 {base} 之内") from exc
        return candidate
    return (settings or get_config()).domain_dir(name)


def load_domain_module(
    name: str,
    *,
    settings: DomainConfig | None = None,
    root: str | Path | None = None,
    reload: bool = False,
) -> ModuleType:
    """把领域包加载为合法的 Python 包并返回模块对象。

    - 已从同一路径加载过且未要求 reload 时直接复用，避免类对象身份分裂
      （同一进程里出现两份 `AgentTaskAdapter` 会让 isinstance 判断失效）；
    - reload=True 先移除旧模块再重建，失败则整体回滚到加载前的状态。
    """
    name = check_domain_name(name)          # 同时挡住保留名（current）
    pkg_dir = _package_dir(name, settings, root)
    init_py = pkg_dir / "__init__.py"
    if not init_py.is_file():
        hint = ""
        if root is None:
            installed = (settings or get_config()).installed()
            if installed:
                hint = f"；当前 root 下已安装：{', '.join(installed)}"
        raise DomainNotFoundError(
            f"找不到领域包 {name!r}：{init_py} 不存在{hint}"
        )

    full = _module_name(name)
    # 派生物目录（releases/、cq_ci/）不改变代码内容，不该触发重载。
    current_hash = package_content_hash(pkg_dir)

    existing = sys.modules.get(full)
    if existing is not None and not reload:
        existing_file = getattr(existing, "__file__", None)
        if (
            existing_file
            and Path(existing_file).resolve() == init_py.resolve()
            and getattr(existing, "__tree_hash__", None) == current_hash
        ):
            return existing
        # 路径相同但内容变了（`domain install --force` / 手工改文件）：
        # 按内容判据隐式重载。否则进程会一直跑上一版代码。
        reload = True

    _ensure_parent_package()
    snapshot = _snapshot(full)
    _purge(full)
    if reload:
        # reload 才清缓存：内容变了但大小 / mtime 可能没变，旧 pyc 会骗过
        # CPython。首次加载时 pyc 仍然有效，不必每次启动都多编译一遍。
        _drop_bytecode_cache(pkg_dir)

    spec = importlib.util.spec_from_file_location(
        full,
        init_py,
        submodule_search_locations=[str(pkg_dir)],  # 缺这行，包内相对导入必炸
    )
    if spec is None or spec.loader is None:
        _restore(snapshot)
        raise DomainContractError(f"无法为领域包 {name!r} 构建导入规格：{init_py}")

    module = importlib.util.module_from_spec(spec)
    sys.modules[full] = module
    try:
        spec.loader.exec_module(module)
    except Exception:
        _purge(full)
        _restore(snapshot)
        raise

    # 记录加载时内容指纹：#548 的缓存键 / #552 的 epoch 都从这里取。
    module.__tree_hash__ = current_hash
    return module


# ---------------------------------------------------------------- 契约与工厂


def _api_major(value) -> str:
    return str(value).strip().split(".")[0]


def _validate_api_version(name: str, module: ModuleType) -> None:
    """领域包声明的 `PLUGIN_API` 主版本必须与当前 SDK 兼容（P4 / #551）。

    三态，与 `CAPABILITIES` 的处理方式同构：
      - 未声明 → 历史包（P0–P3）。在兼容窗口内按 `PLUGIN_API_UNDECLARED_COMPAT`
        等价加载并告警；窗口之外拒绝，并给出迁移提示。不能永久静默放行：
        下一次 SDK 破坏性升级时，这批包会在请求期以 AttributeError 暴露；
      - 声明与当前主版本一致（如当前 "2" 时声明 "2" / "2.x"）→ 通过；
      - 声明其它主版本 → 拒绝。

    为什么必须拒绝而不是告警降级：主版本不同意味着签名可能已经变了，
    继续加载只会在某个请求进来时以 AttributeError / TypeError 暴露，
    那时离"版本不匹配"这个根因已经很远，而且现场是生产流量。
    """
    from ontology_plugin_sdk import (
        PLUGIN_API,
        PLUGIN_API_UNDECLARED_COMPAT,
        __version__,
        undeclared_api_allowed,
    )

    declared = getattr(module, "PLUGIN_API", None)
    if declared is None:
        if undeclared_api_allowed():
            warnings.warn(
                f"领域包 {name!r} 未声明 PLUGIN_API，按 {PLUGIN_API_UNDECLARED_COMPAT!r} "
                f"兼容加载；当前 SDK（{PLUGIN_API}，ontology-plugin-sdk {__version__}）"
                f"仍接受未声明。请在包内补一行 `PLUGIN_API = {PLUGIN_API!r}`，"
                f"下一次 SDK 主版本升级后未声明将被拒绝。",
                UserWarning,
                stacklevel=2,
            )
            return
        raise DomainContractError(
            f"领域包 {name!r} 未声明 PLUGIN_API；当前 SDK（{PLUGIN_API}，"
            f"ontology-plugin-sdk {__version__}）已不再接受未声明（历史包等价于 "
            f"{PLUGIN_API_UNDECLARED_COMPAT!r}）。迁移步骤：按当前 SDK 发布说明核对 "
            f"签名 / 已移除符号，改完后在 __init__.py 声明 "
            f"`PLUGIN_API = {PLUGIN_API!r}` 再加载。"
        )
    if _api_major(declared) != _api_major(PLUGIN_API):
        raise DomainContractError(
            f"领域包 {name!r} 声明 PLUGIN_API={declared!r}，"
            f"与当前 SDK（{PLUGIN_API}，ontology-plugin-sdk {__version__}）"
            f"主版本不兼容；请升级领域包或退回匹配的 SDK 版本。"
        )


def _validate_contract(name: str, module: ModuleType) -> None:
    _validate_api_version(name, module)
    if not callable(getattr(module, "create_adapter_ctx", None)):
        raise DomainContractError(
            f"领域包 {name!r} 未提供 create_adapter_ctx(ctx)，"
            f"模块 {getattr(module, '__name__', '?')} 不满足最小契约"
        )
    # #552：领域包只允许依赖 SDK。宿主模块 import 在加载期拦截，而不是等
    # 某台机器上 `import mcp` 恰好解析到别的实现时才炸。
    pkg_dir = Path(module.__file__).resolve().parent
    bad_imports = forbidden_host_imports(pkg_dir)
    if bad_imports:
        shown = ", ".join(
            f"{item['file']}:{item['line']} → {item['module']}"
            for item in bad_imports[:5]
        )
        raise DomainContractError(
            f"领域包 {name!r} 引用了宿主模块（只允许 ontology_plugin_sdk / 标准库 / rdflib）："
            f"{shown}。请改用 SDK 门面（如 ToolRegistrar、PluginContext）或把宿主逻辑"
            f"留在框架侧；领域包需要能独立发布。"
        )
    # 说明文件是契约的一部分，必须在"构建新包"阶段校验（不是页面渲染时）：
    # 切换是"先装好再换"，校验挂了也不会触碰原运行态。
    load_domain_guide(name, module)


def load_domain_guide(name: str, module: ModuleType) -> dict:
    """读取并校验领域包的 `guide.json`，返回规范化后的说明。

    与 `ONTO_FILE` / `SHAPES_FILE` 同构：包在 `__init__.py` 里声明
    `GUIDE_FILE`，缺省为 `guide.json`。解析结果必须落在包内。

    两类失败刻意分开报：
      - 格式号不认识 → `guide_version` 的问题，修法是补 / 改说明文件；
      - 槽位缺失 / 类型不符 → 契约问题，修法是对照 SDK 校验函数补齐。
    两者都不同于 `PLUGIN_API` 不匹配（那是包代码签名问题）——合并成一句
    "加载失败"会让维护人先去查签名，白折腾一轮。
    """
    from ontology_plugin_sdk.protocol import (
        DEFAULT_GUIDE_FILE,
        GUIDE_VERSION,
        DomainGuideError,
        DomainGuideVersionError,
        read_domain_guide,
    )

    pkg_dir = Path(module.__file__).resolve().parent
    declared = getattr(module, "GUIDE_FILE", DEFAULT_GUIDE_FILE)
    shown = declared if isinstance(declared, str) else DEFAULT_GUIDE_FILE
    try:
        return read_domain_guide(pkg_dir, declared)
    except DomainGuideVersionError as exc:
        raise DomainContractError(
            f"领域包 {name!r} 的说明文件 {shown!r} 格式号不受支持：{exc}；"
            f"期望 guide_version={GUIDE_VERSION!r}。"
            f"修法：把该包的说明文件升级 / 退回与当前 SDK 匹配的格式。"
            f"注意这与 PLUGIN_API 兼容性无关——PLUGIN_API 管包代码能否运行，"
            f"guide_version 管说明文件能否被可信展示。"
        ) from exc
    except DomainGuideError as exc:
        raise DomainContractError(
            f"领域包 {name!r} 的说明文件 {shown!r} 不符合契约：{exc}；"
            f"修法：在该包内补齐 {shown!r}（没有内容的槽位写 [] / {{}}），"
            f"格式见 ontology_plugin_sdk.protocol.validate_domain_guide。"
        ) from exc


def load_domain(name: str, engine, config=None, *, settings: DomainConfig | None = None):
    """按标识加载领域适配器，并**在加载时**校验契约。

    config 是**领域自己的适配器配置**（放进 PluginContext 交给领域），
    与运行态配置 DomainConfig（settings）不是一回事。

    工厂约定：领域包只暴露 `create_adapter_ctx(ctx)` 一个工厂。框架把引擎、
    包目录、配置与原语一次性交付，领域不 import 任何宿主内部模块，包内
    资源统一用 `ctx.path()` 读取。没有第二个工厂，也没有回退分支——
    契约简单到不可能"导漏一个就静默降级"。

    契约校验（P1-1）：缺方法且未在 CAPABILITIES 里显式排除 →
    DomainContractError。把"漏实现"从"某个请求 500"提前到"启动即失败"，
    代价是新领域第一次跑起来就得把契约说清楚。
    """
    module = load_domain_module(name, settings=settings)
    _validate_contract(name, module)
    # 从 SDK 取上下文，而不是绕 reasoner.plugin：后者只是兼容 shim，
    # 宿主自己再走 shim 会触发 reasoner/__init__ 的引导期副作用。
    from ontology_plugin_sdk import PluginContext

    ctx = PluginContext.for_module(module, engine, config)
    adapter = module.create_adapter_ctx(ctx)
    _validate_capability_agreement(name, module, adapter)
    _validate_adapter(name, adapter)
    _warn_missing_gate_assets(name, Path(module.__file__).resolve().parent)
    return adapter


def _warn_missing_gate_assets(name: str, pkg_dir: Path) -> None:
    """#619：加载时对缺 G3/G4 素材给非阻断提示。

    用 logging.warning 而不是 warnings.warn：这是提示不是契约错误，
    不能因为调用方开了 `-W error` 就把可加载的探索型包挡在门外。
    """
    assets = package_gate_assets(pkg_dir)
    for message in assets["warnings"]:
        logger.warning("领域包 %s：%s", name, message)


def _validate_capability_agreement(name: str, module: ModuleType, adapter) -> None:
    """模块级与适配器级 `CAPABILITIES` 都声明时必须一致（#551）。

    允许两处写就会各自演进：列表报模块那份、门禁按适配器那份执行，两边
    说的不是同一个领域。只声明一处是合法的（历史上两种写法都存在），
    同时声明且不同则拒绝——修法明确：把其中一处改成另一处，或删掉重复。
    """
    module_caps = getattr(module, "CAPABILITIES", None)
    adapter_caps = getattr(adapter, "CAPABILITIES", None)
    if module_caps is None or adapter_caps is None:
        return
    if list(module_caps) != list(adapter_caps):
        raise DomainContractError(
            f"领域包 {name!r} 的能力声明不一致：模块 CAPABILITIES="
            f"{list(module_caps)!r}，适配器 CAPABILITIES={list(adapter_caps)!r}。"
            f"列表与端点门禁必须读同一份声明；请保留一处，或让两处完全相同。"
        )


def _validate_adapter(name: str, adapter) -> None:
    from ontology_plugin_sdk import (
        conflicting_handlers,
        dangling_capabilities,
        entity_schema,
        undeclared_missing,
        validate_entity_schema,
    )

    missing = undeclared_missing(adapter)
    if missing:
        declared = getattr(adapter, "CAPABILITIES", None)
        hint = (
            "未声明 CAPABILITIES，视为要求全量能力"
            if declared is None
            else f"已声明 CAPABILITIES={list(declared)!r}，但清单内方法未实现"
        )
        raise DomainContractError(
            f"领域包 {name!r} 的适配器未满足契约：缺 {', '.join(missing)}（{hint}）。"
            f"契约见 ontology_plugin_sdk.protocol；只想实现部分能力时，用 CAPABILITIES "
            f"把不实现的能力排除，或在 AdapterBase 上继承框架默认实现。"
        )

    # 声明即承诺的第二半（P4 后补）：清单里每个名字都得有落点。
    # 上一段只审 REQUIRED_METHODS，领域自有的能力名（diagnose 这类）白名单外，
    # 写错一个字也照样加载成功——之后既不报错也不开门，最难查的一种状态。
    dangling = dangling_capabilities(adapter)
    if dangling:
        raise DomainContractError(
            f"领域包 {name!r} 声明了无法到达的能力：{', '.join(dangling)}。"
            f"名字必须至少落在以下之一：契约方法（ontology_plugin_sdk.REQUIRED_METHODS）、"
            f"QUERY_HANDLERS（只读）或 APPLY_HANDLERS（变更）里注册的处理器、"
            f"或适配器上的同名可调用属性"
            f"（只经 MCP 暴露的能力属于最后一种）。"
        )

    # 读表与写表互斥：同一个能力名同时挂在两处，读写分离就失效了——
    # 它既可能从纯读端点被调用，也可能带上写副作用，调用方无法仅凭路径
    # 判断能不能重试。这里拒绝而不是"某张表优先"，因为优先规则本身
    # 就是调用方看不见的隐含行为。
    conflicts = conflicting_handlers(adapter)
    if conflicts:
        raise DomainContractError(
            f"领域包 {name!r} 的能力同时注册进了读表与写表：{', '.join(conflicts)}。"
            f"QUERY_HANDLERS 只放只读处理器（不改图、不落盘），"
            f"APPLY_HANDLERS 只放变更处理器（改图、persist 可落盘）；"
            f"同名会让读端点执行写逻辑，读写分离失效。"
        )

    # 实体 schema（P4 遗留清单第 3 条）：create 的字段形状由领域声明，
    # 框架据此校验 payload。schema 写错属于声明错误，应当在加载期暴露——
    # 否则表现是"某个字段静默落成了字面量"或"建出来的个体少了一条边"，
    # 那类问题查起来比一条加载失败贵得多。
    raw_schema = entity_schema(adapter)
    schema = None
    if raw_schema is not None:
        try:
            schema = validate_entity_schema(raw_schema)
        except ValueError as exc:
            raise DomainContractError(
                f"领域包 {name!r} 的 ENTITY_SCHEMA 不合法：{exc}"
            ) from exc
        if not callable(getattr(adapter, "create", None)):
            raise DomainContractError(
                f"领域包 {name!r} 声明了 ENTITY_SCHEMA 却没有 create 方法——"
                f"schema 得有个入口用，继承 AdapterBase 即可白拿默认实现。"
            )

    # 本体键声明与接口主键的一致性：**只告警，不阻断**。
    # 存量领域包尚未写 owl:hasKey，若在这里抛错，所有老包都会加载失败；
    # 而且 id_field 是 API 契约，反过来由 hasKey 覆写它属于本末倒置。
    if schema is not None:
        for item in has_key_consistency_warnings(adapter, schema):
            warnings.warn(f"领域包 {name!r}：{item['message']}", stacklevel=2)


def has_key_consistency_warnings(adapter, schema: dict | None = None) -> list[dict]:
    """检查 `ENTITY_SCHEMA.id_field` 与类上 `owl:hasKey` 是否一致（非阻断）。

    只回答一个问题：本体的实例主键声明（`owl:hasKey`）是否包含接口主键
    （`ENTITY_SCHEMA.id_field` 对应属性）。返回 warning 列表，每条带
    `evidence` 供排查；**不修改 schema、不抛 DomainContractError**：

      - 无 `hasKey` → 返回空列表（主键仍由 ENTITY_SCHEMA 单方面约定，
        这是存量领域包的常态，向后兼容）；
      - `hasKey` 与 `id_field` 不一致 → 一条 warning；
      - 一致 → 空列表。

    不能让 `hasKey` 反向生成 `id_field`：后者决定 `POST /api/domains/current/entities`
    的 payload 形状，是接口契约，不是本体派生量。
    """
    if schema is None:
        from ontology_plugin_sdk import entity_schema, validate_entity_schema

        raw = entity_schema(adapter)
        if raw is None:
            return []
        try:
            schema = validate_entity_schema(raw)
        except ValueError:
            return []

    engine = getattr(adapter, "engine", None)
    graph = getattr(engine, "g", None)
    ns = getattr(engine, "NS", None)
    if graph is None or ns is None:
        return []

    # 延迟导入：registry 属于引导链，顶层 import rdflib 会拖慢引导且无必要。
    from rdflib import OWL, URIRef
    from rdflib.collection import Collection

    cfg = getattr(adapter, "c", None)
    resolve = getattr(cfg, "resolve", None)
    if not callable(resolve):
        resolve = lambda key: key  # noqa: E731 —— 与 SemanticConfig.resolve 同语义

    id_field = next(
        (f for f in schema["fields"] if f["name"] == schema["id_field"]), None
    )
    if id_field is None:
        return []

    class_uri = ns[resolve(schema["class"])]
    id_uri = ns[resolve(id_field["property"])]
    head = graph.value(class_uri, OWL.hasKey)
    if head is None:
        return []

    keys: list = []
    try:
        keys = list(Collection(graph, head))
    except Exception:  # noqa: BLE001 —— 坏 RDF 集合不应让领域加载失败
        keys = []
    if not keys and isinstance(head, URIRef):
        keys = [head]                       # 非集合写法：直接引用单个属性
    if not keys or id_uri in keys:
        return []

    return [{
        "code": "id_field_not_in_hasKey",
        "message": (
            f"ENTITY_SCHEMA.id_field={schema['id_field']!r} 对应的属性 "
            f"{id_field['property']!r} 不在类 {schema['class']!r} 的 owl:hasKey 中；"
            f"接口主键与本体键声明不一致（不阻断加载）"
        ),
        "evidence": {
            "class_uri": str(class_uri),
            "id_field": schema["id_field"],
            "id_field_property_uri": str(id_uri),
            "has_key": [str(k) for k in keys],
        },
    }]


def list_domains(*, settings: DomainConfig | None = None) -> list[dict]:
    """枚举 root 下已安装的领域包。

    单个包加载失败不拖垮整体：该条带 error 字段，其余照常返回
    （线上排查时"哪个领域坏了"比"整张列表拿不到"有用得多）。

    #551：能力清单从**适配器实例**读，而不是模块属性。端点门禁（`supports`）
    读的就是实例属性；此前列表读模块、门禁读实例，`examples/agent_task`
    实际按 8 项能力执行，列表却报「全量」。同一个概念只能有一份运行时数据。
    """
    cfg = settings or get_config()
    out: list[dict] = []
    for entry in cfg.installed():
        item = {"name": entry, "description": "", "module": entry}
        try:
            module = load_domain_module(entry, settings=cfg)
            item["name"] = getattr(module, "NAME", entry)
            item["description"] = getattr(module, "DESCRIPTION", "")
            adapter = build_probe_adapter(entry, module)
            item["capabilities"] = list(
                getattr(adapter, "CAPABILITIES", None) or ()
            ) or None
        except Exception as exc:  # noqa: BLE001 —— 单个包坏了不应影响枚举
            item["error"] = f"{type(exc).__name__}: {exc}"
        out.append(item)
    return out


# ---------------------------------------------------------------- 引导路径


def _declared_file(ddir: Path, key: str) -> str | None:
    """读领域包 config.json 里声明的包内路径（显式声明优先于约定）。

    `key` 为 `onto_file` / `shapes_file` 等；解析结果必须落在包内，
    否则视为无效声明——领域包不该通过配置指到包外的文件。
    """
    cfg_json = ddir / "config.json"
    if not cfg_json.is_file():
        return None
    try:
        data = json.loads(cfg_json.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    value = data.get(key) if isinstance(data, dict) else None
    if not isinstance(value, str) or not value.strip():
        return None
    base = ddir.resolve()
    target = (base / value.strip()).resolve()
    try:
        target.relative_to(base)          # 拒绝把解析指到包外
    except ValueError:
        return None
    return str(target) if target.is_file() else None


def _declared_onto(ddir: Path) -> str | None:
    """读领域包 config.json 的 onto_file（显式声明优先于约定）。"""
    return _declared_file(ddir, "onto_file")


def package_onto_path(
    name: str,
    *,
    settings: DomainConfig | None = None,
    root: str | Path | None = None,
) -> str | None:
    """单个领域包的核心本体路径（**不执行领域代码**）。

    解析顺序：
      1. 领域包 config.json 的 `onto_file`（显式声明，优先）
      2. 包内唯一的 *.owl（约定：一个领域一个核心本体）

    拿不到时返回 None，由调用方兜底并给出可读的错误。
    """
    ddir = _package_dir(name, settings, root)
    if not ddir.is_dir():
        return None
    declared = _declared_onto(ddir)
    if declared:
        return declared
    owls = sorted(
        p for p in ddir.glob("*.owl") if not p.name.startswith(".")
    )
    return str(owls[0].resolve()) if len(owls) == 1 else None


def engine_for_domain(
    name: str | None = None,
    onto_path: str | Path | None = None,
    *,
    package_dir: str | Path | None = None,
    extensions_dir: str | None = None,
    settings: DomainConfig | None = None,
    root: str | Path | None = None,
    clock=None,
):
    """按领域包构造引擎，并在 owlrl 物化前注入题集 `fixtures`（#606）。

    API / MCP / CLI / 测试统一走这里，避免「某个构造点漏了夹具，同一个
    领域在不同入口跑出不同结论」。`package_dir` 显式给出时优先；否则按
    `name` + settings/root 解析。包内 `cq_tests.json` 顶层的 `fixtures`
    编译成 `graph_hook`，由引擎在解析本体之后、物化之前调用。

    `clock` 仅供测试注入跨日日期；运行期缺省取 UTC 当天。
    """
    from cq import cq_fixtures              # 延迟导入：引导链不依赖 CQ 模块
    from reasoner.engine import OntologyEngine

    pkg = (
        Path(package_dir)
        if package_dir is not None
        else (_package_dir(name, settings, root) if name else None)
    )
    onto = (
        str(onto_path)
        if onto_path is not None
        else (package_onto_path(name, settings=settings, root=root) if name else None)
    )
    if not onto:
        label = name or (pkg.name if pkg is not None else "<unknown>")
        raise DomainContractError(f"领域 {label!r} 没有解析到本体文件，无法构造引擎")
    hook = None
    if pkg is not None:
        hook = cq_fixtures.package_hook(pkg / "cq_tests.json", clock=clock)
    return OntologyEngine(
        onto_path=onto, extensions_dir=extensions_dir, graph_hook=hook,
    )


def _package_shapes_file(ddir: Path) -> Path | None:
    """解析包内 SHACL 形状文件：config.json 的 shapes_file → 唯一 shapes/*.ttl。"""
    declared = _declared_file(ddir, "shapes_file")
    if declared:
        return Path(declared).resolve()
    shapes = ddir / "shapes"
    if shapes.is_dir():
        ttl = sorted(p for p in shapes.glob("*.ttl") if not p.name.startswith("."))
        if len(ttl) == 1:
            return ttl[0].resolve()
    return None


def package_shapes_path(
    name: str,
    *,
    settings: DomainConfig | None = None,
    root: str | Path | None = None,
) -> str | None:
    """领域包的 SHACL 形状文件（**不执行领域代码**）。

    解析顺序与本体一致：config.json 的 `shapes_file` → 包内 `shapes/*.ttl`（唯一）。
    形状文件随领域包走，G4 闸门与 `validate_shapes` 工具才能在任何 root 下
    找到它——此前固定 `pipeline/shapes/<domain>.ttl` 的做法要求"领域包正好
    位于仓库里"，安装到别处就静默 skipped。
    """
    ddir = _package_dir(name, settings, root)
    if not ddir.is_dir():
        return None
    found = _package_shapes_file(ddir)
    return str(found) if found else None


def package_gate_assets(pkg_dir: str | Path) -> dict:
    """检查领域包是否携带 G3 冒烟断言集 / G4 SHACL 形状（**不执行领域代码**）。

    #619：缺素材是探索型包的合法状态，不拒绝安装 / 加载，只给出非阻断提示
    （安装结果里的 `gate_assets.warnings`、加载期的 logger.warning）。
    口径与 `reasoner.pipeline_gate` 的 skipped 判据一致：G3 要求
    `gates_smoke.json` 可解析且 `expected_derived` 非空；G4 要求包内能
    按 `shapes_file` / 唯一 `shapes/*.ttl` 定位到形状文件。
    """
    base = Path(pkg_dir).resolve()
    smoke_path = base / "gates_smoke.json"
    g3_present = False
    g3_warning = None
    if not smoke_path.is_file():
        g3_warning = "本包未提供 G3 断言集（gates_smoke.json），相关闸门将跳过"
    else:
        try:
            data = json.loads(smoke_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            g3_warning = (
                f"本包未提供有效的 G3 断言集（gates_smoke.json 无法解析：{exc}），"
                "相关闸门将跳过"
            )
        else:
            expected = data.get("expected_derived") if isinstance(data, dict) else None
            if isinstance(expected, list) and expected:
                g3_present = True
            else:
                g3_warning = (
                    "本包未提供有效的 G3 断言集（gates_smoke.json 的 "
                    "expected_derived 为空），相关闸门将跳过"
                )

    shapes_file = _package_shapes_file(base) if base.is_dir() else None
    shapes_rel = None
    if shapes_file is not None:
        try:
            shapes_rel = shapes_file.relative_to(base).as_posix()
        except ValueError:
            shapes_rel = None
    g4_warning = None if shapes_rel else (
        "本包未提供 G4 形状（shapes/<domain>.ttl 缺失或不唯一），相关闸门将跳过"
    )

    warnings_list = [item for item in (g3_warning, g4_warning) if item]
    return {
        "ok": True,
        "g3_smoke": {
            "present": g3_present,
            "path": "gates_smoke.json" if g3_present else None,
            "warning": g3_warning,
        },
        "g4_shapes": {
            "present": shapes_rel is not None,
            "path": shapes_rel,
            "warning": g4_warning,
        },
        "complete": g3_present and shapes_rel is not None,
        "warnings": warnings_list,
    }


def default_onto_path() -> str | None:
    """配置默认领域的核心本体路径（**不执行领域代码**）。

    供 reasoner.engine 解析 ONTO_PATH 的引导值。engine 是通用层，不能
    import 领域适配器——adapter 会反向 `from reasoner.engine import local`，
    形成循环导入。所以这里只做路径级解析，逻辑与 package_onto_path 同源。
    """
    cfg = get_config()
    name = cfg.effective_default()
    if not name:
        return None
    return package_onto_path(name, settings=cfg)
