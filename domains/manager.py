"""领域运行态管理器：当前领域的唯一真相源，以及热切换的实现位置。

为什么需要这一层（此前没有）：
    改造前 `api/main.py` 用模块级 `ENGINE` / `ADAPTER` 常量持有运行态，
    换领域意味着给这两个名字重新赋值——散落在 6 处 `global` 声明里，
    没有"当前是哪个领域"这个概念，也就没有可供切换的入口。管理器把
    "当前领域"变成一个可被显式操作的对象，切换才有落点。

热切换的三个层级（方案第七节）：
    L1 内容重载  本体 .owl / extensions/ 变了 → reload_ontology()
    L2 同包重载  领域代码 adapter.py / config.json 变了 → reload()
    L3 跨包切换  切到另一个已安装领域 → activate(name)

失败的语义（比成功更重要）：
    activate / reload **先构造、后替换**。构造期任何异常都直接抛出，
    `self._current` 一字不动——旧领域继续服务。宁可让一次切换失败，
    也不能让服务停在"半个新领域"上。

与引导链的关系：
    本模块属于 domains 包，`reasoner/__init__.py` 会在 import 期固化
    ONTO_PATH。因此这里**不在顶层 import reasoner**，引擎类的引用一律
    延迟到函数内（同 registry.py 的约束，见该文件头说明）。
"""

from __future__ import annotations

import sys
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from types import ModuleType
from typing import Any

from config import DomainConfig
from domains.registry import (
    DomainContractError,
    DomainNotFoundError,
    _package_dir,
    _purge,
    domain_drift,
    engine_for_domain,
    file_content_hash,
    get_config,
    load_domain,
    load_domain_guide,
    load_domain_module,
    package_content_hash,
    package_onto_path,
)

__all__ = ["DomainHandle", "DomainManager", "DomainSnapshot", "IMPORTED_DOMAIN_NAME"]

# 框架内置「导入的本体」领域的内部标识。它不是磁盘上的包，`installed()`
# 不会列出它；对外的展示名来自 domains.imported.DISPLAY_NAME。
IMPORTED_DOMAIN_NAME = "imported"


def _is_sample_domain(name: str) -> bool:
    """内置示例领域（#736）：与仓库 examples/ 下随版本发布的包同名。"""
    try:
        examples_root = Path(__file__).resolve().parent.parent / "examples"
        return any(
            entry.is_dir() and not entry.name.startswith("_") and entry.name == name
            for entry in examples_root.iterdir()
        )
    except OSError:
        return False


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _onto_of(module: ModuleType) -> str | None:
    """模块声明的 ONTO_FILE（绝对值直接用，相对名按包目录解析）。

    包内声明优先于"包里唯一那个 .owl"的约定——领域包自带多个本体文件
    （例如核心本体 + 形状文件）时，约定会猜错。
    """
    declared = getattr(module, "ONTO_FILE", None)
    if not isinstance(declared, str) or not declared.strip():
        return None
    raw = Path(declared.strip())
    if raw.is_absolute():
        return str(raw) if raw.is_file() else None
    base = Path(module.__file__).parent if getattr(module, "__file__", None) else None
    if base is None:
        return None
    target = (base / raw).resolve()
    try:
        target.relative_to(base.resolve())     # 拒绝指到包外
    except ValueError:
        return None
    return str(target) if target.is_file() else None


@dataclass(frozen=True)
class DomainHandle:
    """一个已激活领域的完整运行态快照（不可变：切换 = 整体替换）。"""

    name: str
    module: ModuleType
    engine: Any
    adapter: Any
    onto_path: str
    # 激活时规则层（rules/*.ttl）的执行报告（「规则层契约」的落点之一）；
    # 无规则文件的领域为 None。规则失败不阻断激活（带诊断地降级），
    # 哪个文件、什么错、是否触顶都从这里对外（/api/health、领域 info）暴露。
    rules_report: dict | None = None
    # 第二类合法说明来源（#119 §7.1）：框架按运行态生成的说明。
    # 静态包走包内 guide.json；「导入的本体」没有包文件，生成结果缓存在句柄上。
    # 两者都在**构建期**校验过，前端只认同一份响应形状。
    guide_override: dict | None = None
    loaded_at: str = field(default_factory=_now)
    # 加载时内容指纹（#549 / #552）：安装领域为包目录 tree_hash，导入本体为
    # 源文件哈希。必须在**加载时**记录，而不是状态查询时重算——重算只能说明
    # "磁盘现在是什么"，回答不了"正在跑的是哪一版"。epoch 由它与领域名组成，
    # 让同名不同版本在跨进程同步判定里可分辨。
    content_hash: str | None = None

    @property
    def description(self) -> str:
        return getattr(self.module, "DESCRIPTION", "") or ""

    @property
    def epoch(self) -> str:
        """跨进程同步判据：`domain:content_hash`（无哈希时退回领域名）。"""
        return f"{self.name}:{self.content_hash}" if self.content_hash else self.name

    @property
    def is_imported(self) -> bool:
        """是否框架内置的「导入的本体」领域（说明由运行态生成）。"""
        return self.guide_override is not None

    @property
    def display_name(self) -> str:
        """对外展示名：guide.json 顶层 display_name → 模块 DISPLAY_NAME → 内部标识。"""
        if self.guide_override is not None:
            return str(self.guide_override.get("display_name") or self.name)
        declared = getattr(self.module, "DISPLAY_NAME", None)
        if isinstance(declared, str) and declared.strip():
            return declared
        try:
            guide = self.guide
            if isinstance(guide, dict):
                name = str(guide.get("display_name") or "").strip()
                if name:
                    return name
        except Exception:  # noqa: BLE001 —— 契约错误由 guide 端点单独报
            pass
        return self.name

    @property
    def guide(self) -> dict:
        """领域包说明文件（加载期已校验；这里按包目录重新读取，失败即契约错误）。

        不缓存在句柄上：说明文件属于包内容，L2 重载会换模块 / 句柄；按需读取
        让 `guide` 端点与包内文件始终一致。读取失败不会发生在一个已激活的
        句柄上——加载期已经拒绝过；若有人运行期删文件，端点会明确报错，
        而不是显示上一个包的内容。

        「导入的本体」没有包内文件，说明在构建期由框架生成并校验，存在
        `guide_override` 上；这条分支让两类来源对出口完全同构。
        """
        if self.guide_override is not None:
            return self.guide_override
        from domains.registry import load_domain_guide

        return load_domain_guide(self.name, self.module)

    @property
    def capabilities(self) -> list[str] | None:
        declared = getattr(self.adapter, "CAPABILITIES", None)
        return list(declared) if declared is not None else None

    def info(self) -> dict:
        """可序列化的领域描述（端点返回用，不含模块/引擎对象）。"""
        out = {
            "name": self.name,
            "display_name": self.display_name,
            "imported": self.is_imported,
            "description": self.description,
            "onto_path": self.onto_path,
            "loaded_at": self.loaded_at,
            "capabilities": self.capabilities,
            "triples": len(self.engine.g),
            "content_hash": self.content_hash,
            "epoch": self.epoch,
        }
        if self.rules_report is not None:
            out["rules"] = {
                "ok": self.rules_report.get("ok"),
                "total_derived": self.rules_report.get("total_derived"),
                "exceeded_iterations": self.rules_report.get("exceeded_iterations"),
                "elapsed_ms": self.rules_report.get("elapsed_ms"),
            }
        return out


@dataclass(frozen=True)
class DomainSnapshot:
    """`snapshot()` 的一次性读取结果：判据与数据来自同一个临界区。

    #550 的根因是"判据读 `DOMAINS` 实时状态、端点读另一个快照"。把领域名、
    引擎、适配器、模式判定放在同一次加锁读取里，调用方就无需分别取五个
    属性（那五次读取之间可能恰好发生一次切换）。
    """

    name: str
    engine: Any
    adapter: Any
    loaded_at: str
    content_hash: str | None
    domain_mode: bool
    version: int
    # #622：请求级快照解析资料接口的 root（资料落 domains/<name>/materials/）；
    # 导入的内置本体没有包目录，为 None。
    package_dir: str | None = None

    @property
    def epoch(self) -> str:
        return f"{self.name}:{self.content_hash}" if self.content_hash else self.name


class DomainManager:
    """持有并切换"当前领域"。

    两个独立字段是刻意的：
        _current  领域句柄：领域名 + 该领域绑定的 engine / adapter
        _engine   当前对外服务的引擎

    正常态两者指向同一个引擎实例；`use_engine()` 只换后者（API 的
    "加载自定义本体 → 通用模式"就是这种状态）。于是"是否处于领域模式"
    这个判据可以精确表达为 `_engine is _current.engine`——比此前比较
    字符串路径可靠：路径相同而实例不同（本体被覆盖重写）也能分辨出来。

    写锁（#550）：`activate` / `reload` / `_commit` 串行化提交；领域构造仍在
    锁外完成。读路径通过 `snapshot()` 取一份一致视图，不逐字段读——逐字段读
    正好会把一次切换拆成"新领域名 + 旧适配器"。
    """

    def __init__(
        self,
        settings: DomainConfig | None = None,
        *,
        root: str | Path | None = None,
        eager: bool = False,
    ):
        self._settings = settings
        self._root = root
        self._current: DomainHandle | None = None
        self._engine: Any = None
        self._version = 0          # 每次运行态变化 +1：调用方据此判断快照是否过期
        self._write_lock = threading.RLock()
        if eager:
            self.current()

    # ------------------------------------------------------------ 配置

    @property
    def settings(self) -> DomainConfig:
        if self._settings is None:
            self._settings = get_config()
        return self._settings

    def refresh(self, settings: DomainConfig | None = None) -> None:
        """配置变了（domain.json 被改写）后重新读取；已激活领域不受影响。"""
        self._settings = settings or get_config(refresh=True)

    def installed(self) -> list[str]:
        return list(self.settings.installed())

    def installed_details(self) -> list[dict]:
        """已安装领域详情（#640 / #679）：展示名 + 版本 / 来源 / 健康 / 能力数 / CQ 覆盖。

        只读轻量元数据：读 guide.json、cq_tests.json 与 `.installed/<name>.json`，
        不加载模块 / 引擎；健康判据与 /api/domains 的 drift 同源。
        """
        import json
        from datetime import datetime, timezone

        from domains.registry import domain_drift, installed_record

        out: list[dict] = []
        for name in self.installed():
            display = name
            guide: dict = {}
            guide_version = None
            try:
                pkg_dir = _package_dir(name, self.settings, self._root)
            except Exception:  # noqa: BLE001
                pkg_dir = None
            if pkg_dir is not None:
                try:
                    raw = json.loads((Path(pkg_dir) / "guide.json").read_text(encoding="utf-8"))
                    if isinstance(raw, dict):
                        guide = raw
                        declared = str(raw.get("display_name") or "").strip()
                        if declared:
                            display = declared
                        guide_version = raw.get("guide_version")
                except Exception:  # noqa: BLE001 —— 枚举展示名不应拖垮领域列表
                    pass
            record = installed_record(name, settings=self.settings, root=self._root) or {}
            drift = domain_drift(name, settings=self.settings, root=self._root)
            cq_cases = 0
            cq_suite = ""
            if pkg_dir is not None:
                try:
                    cq_raw = json.loads((Path(pkg_dir) / "cq_tests.json").read_text(encoding="utf-8"))
                    if isinstance(cq_raw, dict):
                        cases = cq_raw.get("cases")
                        cq_cases = len(cases) if isinstance(cases, list) else 0
                        cq_suite = str(cq_raw.get("suite") or "")
                except Exception:  # noqa: BLE001
                    pass
            capabilities = record.get("capabilities")
            if not isinstance(capabilities, list):
                notes = guide.get("capability_notes")
                capabilities = list(notes.keys()) if isinstance(notes, dict) else []
            owner = None
            current_release = record.get("release_version")
            try:
                from domain_center import store as domain_center_store

                entry = domain_center_store.registry_entry(name)
                if entry:
                    owner = entry.get("owner_project_id")
                    current_release = entry.get("installed_release") or entry.get("current_release") or current_release
            except Exception:  # noqa: BLE001
                pass
            installed_at = record.get("installed_at")
            updated_at = record.get("updated_at") or installed_at
            if not updated_at and pkg_dir is not None and Path(pkg_dir).is_dir():
                try:
                    updated_at = datetime.fromtimestamp(
                        Path(pkg_dir).stat().st_mtime, tz=timezone.utc,
                    ).isoformat(timespec="seconds")
                except OSError:
                    updated_at = None
            last_validated_at = record.get("last_validated_at") or installed_at
            out.append({
                "name": name,
                "display_name": display,
                "sample": _is_sample_domain(name),
                "version": record.get("version"),
                "guide_version": guide_version,
                "source": record.get("source"),
                "source_kind": record.get("source_kind") or ("managed" if record.get("source") else "unknown"),
                "status": "ok" if drift.get("drift") is not True else "drift",
                "health": {
                    "ok": drift.get("drift") is not True,
                    "drift": drift.get("drift"),
                    "checksum": drift.get("checksum"),
                    "actual_checksum": drift.get("actual_checksum"),
                    "rules": record.get("rules"),
                },
                "capabilities": capabilities,
                "capabilities_count": len(capabilities),
                "cq_coverage": {"cases": cq_cases, "suite": cq_suite},
                "last_validated_at": last_validated_at,
                "updated_at": updated_at,
                "checksum": record.get("checksum"),
                "owner_project_id": owner,
                "current_release": current_release,
                "onto_file": record.get("onto_file"),
                "installed_at": installed_at,
            })
        return out

    # ------------------------------------------------------------ 当前状态

    def current(self) -> DomainHandle:
        """当前领域；首次调用时按配置解析默认领域并激活。"""
        if self._current is None:
            name = self.settings.effective_default()
            if not name:
                available = self.installed()
                if available:
                    raise DomainNotFoundError(
                        f"未确定默认领域：{self.settings.root} 下已安装 "
                        f"{len(available)} 个：{', '.join(available)}。\n"
                        "请显式指定默认领域：python scripts/ontologyctl.py domain use <name>；"
                        "或在启动时传 --domain <name> / 设置 ONTOLOGY_DOMAIN。"
                    )
                raise DomainNotFoundError(
                    f"未确定默认领域：{self.settings.root} 下尚未安装任何领域包。\n"
                    "请安装领域包：python scripts/ontologyctl.py domain install "
                    "--from ./examples/agent_task；"
                    "或在 config/domain.json 设置 domains.default。"
                )
            self.activate(name)
        return self._current

    @property
    def name(self) -> str:
        return self.current().name

    def package_dir(self, name: str | None = None) -> Path:
        """当前领域（或指定领域）的包目录。

        API 保存覆盖后重建引擎时用它定位题集 `cq_tests.json`（#608）：
        夹具从当前运行态包读取，而不是全局配置的默认包。
        """
        return _package_dir(name or self.current().name, self.settings, self._root)

    @property
    def adapter(self) -> Any:
        return self.current().adapter

    @property
    def engine(self) -> Any:
        return self._engine if self._engine is not None else self.current().engine

    @property
    def loaded_at(self) -> str:
        return self.current().loaded_at

    def snapshot(self) -> DomainSnapshot:
        """一次加锁读取完整运行态（#550）。

        `current()` 可能触发首次激活，放在锁外；真正的字段读取在锁内完成，
        保证 `_current` / `_engine` / `_version` 来自同一个提交。
        """
        self.current()
        with self._write_lock:
            cur = self._current
            engine = self._engine if self._engine is not None else cur.engine
            package_dir = (
                None
                if cur.is_imported
                else str(_package_dir(cur.name, self.settings, self._root))
            )
            return DomainSnapshot(
                name=cur.name,
                engine=engine,
                adapter=cur.adapter,
                loaded_at=cur.loaded_at,
                content_hash=cur.content_hash,
                domain_mode=self._engine is cur.engine,
                version=self._version,
                package_dir=package_dir,
            )

    @property
    def epoch(self) -> str:
        """当前领域的跨进程同步 epoch（`domain:content_hash`）。"""
        return self.current().epoch

    @property
    def version(self) -> int:
        """运行态版本号：activate / reload / use_engine 都会让它 +1。

        给"持有 ENGINE / ADAPTER 快照"的调用方（如 api/main.py）判断是否需要
        刷新——按版本号刷新而不是每次无条件覆盖，才不会把调用方自己
        （测试里 monkeypatch 的假引擎）顶掉。
        """
        return self._version

    def in_domain_mode(self) -> bool:
        """当前引擎是否就是当前领域绑定的那个（False = 通用模式）。"""
        return self.snapshot().domain_mode

    def drift(self, name: str | None = None) -> dict:
        """当前（或指定）领域运行态副本与安装记录的差异（#549）。

        「导入的本体」没有安装记录，也不该有：返回 `drift=None` 并把加载时
        文件哈希放进 `actual_checksum`，让调用方知道"无记录"而不是"一致"。
        """
        cur = self.current()
        target = name or cur.name
        if cur.is_imported and target == cur.name:
            return {
                "drift": None,
                "checksum": None,
                "actual_checksum": cur.content_hash,
            }
        return domain_drift(target, settings=self.settings, root=self._root)

    def info(self) -> dict:
        """`/api/domains` 与 `/api/health` 共用的领域状态描述。"""
        cur = self.current()
        out = {
            "current": self.name,
            "root": str(self.settings.root),
            "installed": self.installed(),
            # #640 P1-1：领域下拉用后端 display_name（原始 ID 放 title），
            # 不能只给内部标识。轻量读 guide.json，不加载引擎。
            "installed_details": self.installed_details(),
            "sample": _is_sample_domain(self.name),
            "mode": "domain" if self.in_domain_mode() else "generic",
        }
        out.update(cur.info())
        # #549：漂移是对**当前副本**的实时判断，不缓存在句柄上——磁盘被改过
        # 之后，下一次查询就该看见。
        out.update(self.drift(cur.name))
        return out

    # ------------------------------------------------------------ 切换

    def activate(self, name: str) -> DomainHandle:
        """L3：切换到另一个已安装的领域（原子，失败保持原状）。"""
        handle = self._build(name)
        self._commit(handle)
        return handle

    def activate_imported(self, engine, *, filename: str | None = None) -> DomainHandle:
        """把「导入的本体」激活为当前领域，并绑定已有的引擎（#119）。

        与 `activate(name)` 的关键差别：不按包目录建引擎，也不重新物化。
        导入端点已经构造并推理过这份引擎，这里若再建一遍，导入时做的推理
        就白做了（大本体上是分钟级浪费）。

        原子性：适配器构造 / 说明生成 / 契约校验全部在 `_commit` 之前完成。
        任何一步失败，`self._current` 与 `_engine` 一字不动，旧领域继续服务。
        """
        from domains import imported as imported_mod

        adapter = imported_mod.ImportedOntologyAdapter(engine)
        # 与静态包同一条契约校验：能力必须有落点，schema / 读写表不得冲突。
        from domains.registry import _validate_adapter

        _validate_adapter(imported_mod.NAME, adapter)
        # 生成期校验（失败即整包拒绝）；不降级成半个说明页。
        guide = imported_mod.build_guide(engine, filename=filename)
        onto_path = getattr(engine, "onto_path", "") or ""
        content_hash = None
        try:
            if onto_path and Path(onto_path).is_file():
                content_hash = file_content_hash(onto_path)
        except OSError:
            content_hash = None
        handle = DomainHandle(
            name=imported_mod.NAME,
            module=imported_mod,
            engine=engine,
            adapter=adapter,
            onto_path=onto_path,
            guide_override=guide,
            content_hash=content_hash,
        )
        self._commit(handle)
        return handle

    def restore(self, handle: DomainHandle) -> DomainHandle:
        """故障回滚：把运行态恢复为调用方此前捕获的句柄（#502）。

        只用于「同一次请求里已经完成切换、但后续步骤失败需要整体撤回」的
        场景（例如写盘成功、审计追加失败）。句柄带着旧引擎与旧适配器，
        直接提交即可：不重建、不重推理，也不清理模块。
        """
        self._commit(handle, purge_old=False)
        return handle

    def reload(self) -> DomainHandle:
        """L2：同包重载——重新执行领域代码并重建引擎（adapter.py 改了用它）。

        「导入的本体」没有包代码可重读；对它来说 L2 的等价语义是「重读当前
        导入文件并重新推理」，所以复用 L1 的实现，仍然保持原子替换。
        """
        cur = self.current()
        if cur.is_imported:
            return self.reload_ontology()
        handle = self._build(self.current().name, reload=True)
        self._commit(handle, purge_old=False)
        return handle

    def reload_ontology(self) -> DomainHandle:
        """L1：只重载本体内容（.owl / extensions/ 变了），领域代码不重读。"""
        cur = self.current()
        from reasoner.engine import OntologyEngine   # 延迟导入：见文件头说明

        started = time.perf_counter()
        try:
            if cur.is_imported:
                new_engine = OntologyEngine(
                    onto_path=cur.onto_path,
                    extensions_dir=cur.engine.extensions_dir,
                )
            else:
                # #606：静态领域重载同样重新注入当天夹具。
                new_engine = engine_for_domain(
                    cur.name, cur.onto_path,
                    package_dir=_package_dir(cur.name, self.settings, self._root),
                    extensions_dir=cur.engine.extensions_dir,
                )
        except Exception as exc:
            raise DomainContractError(f"重载失败（旧状态保持可用）：{exc}") from exc
        if cur.is_imported:
            # 说明也随运行态重建：文件被编辑后类 / 个体 / 示例题一起换。
            return self.activate_imported(
                new_engine, filename=Path(cur.onto_path).name
            )
        # 物化耗时（owlrl 展开占大头）由这里测：report 的 materialize_ms
        # 反映的是"本次引擎重建"的成本，而不是 0。
        return self.rebind(
            new_engine,
            materialize_ms=(time.perf_counter() - started) * 1000.0,
        )

    def rebind(self, engine, *, materialize_ms: float = 0.0) -> DomainHandle:
        """外部已建好引擎（本体被覆盖重写 / 编辑保存）→ 重新绑定同一领域的适配器。

        规则步骤与 _build 一致：换的引擎刚做完 owlrl 物化，规则产出也要
        跟着重建——否则 L1 重载后 can_execute 等规则派生边会整个消失，
        行为对比之前"适配器自己补规则"反而开倒车。
        """
        cur = self.current()
        if cur.is_imported:
            # 覆盖写回的是当前导入文件：说明也必须按新内容重建，
            # 否则页头 / 示例题还停在上一次导入的类与个体上。
            return self.activate_imported(
                engine, filename=Path(engine.onto_path).name
            )
        rules_report = self._run_domain_rules(cur.name, engine, materialize_ms)
        pkg_dir = _package_dir(cur.name, self.settings, self._root)
        handle = DomainHandle(
            name=cur.name,
            module=cur.module,
            engine=engine,
            adapter=load_domain(cur.name, engine, settings=self.settings),
            onto_path=engine.onto_path,
            rules_report=rules_report,
            content_hash=package_content_hash(pkg_dir) if pkg_dir.is_dir() else None,
        )
        self._commit(handle, purge_old=False)
        return handle

    def use_engine(self, engine) -> None:
        """只换对外服务的引擎，不换领域（适配器仍属旧引擎）。

        这是 #119 之前的「通用模式」入口：导入本体后当前领域仍是上一个预置包，
        说明页因此会出现混血响应。HTTP 端点已改用 `activate_imported()`；
        保留本方法只为进程内兼容 / 测试，不应再从用户动作里调用。
        """
        with self._write_lock:
            self._engine = engine
            self._sync_engine_singleton(engine)
            self._version += 1

    def restore_domain_engine(self) -> None:
        """退出通用模式：把对外引擎指回当前领域绑定的那个。"""
        with self._write_lock:
            self._engine = self.current().engine
            self._version += 1

    # ------------------------------------------------------------ 内部

    def _run_domain_rules(self, name: str, engine, materialize_ms: float) -> dict | None:
        """执行当前领域 rules/*.ttl（显式路径，不走默认发现），返回执行报告。

        为什么必须显式传路径（不能 apply_rules(engine) 让它自己 discover）：
        discover_rules() 解析的是**运行态配置的默认领域**；而 activate(name)
        在 _commit 之前默认领域还是旧的那个——自动发现会读到上一个领域的
        规则文件。这里按本领域包目录显式定位，路径永远正确。

        执行时机（「规则层契约」）：激活路径现在是
            owlrl 物化（OntologyEngine 构造）→ rules/*.ttl（文件名顺序，
            前序产出进后续规则的前提）→ 适配器构造。
        顺序不可颠倒：适配器的 direct_* 快照与 capability_match 直接读图，
        规则必须先跑完；规则的 NOT EXISTS 前件又依赖物化后的类型，
        所以必须在引擎构造之后。

        失败语义（带诊断地降级）：单文件解析/执行错误在 apply_rules 内已
        按文件隔离（error 落在该文件的报告里，其余照跑）；即便整体执行
        异常，也只把事实记进报告，不让一条坏规则把整个领域拦在门外——
        激活可用性的优先级高于"规则全对才开机"，但静默忽略不可接受，
        所以是"报告照挂、领域照起"。
        """
        rules_dir = _package_dir(name, self.settings, self._root) / "rules"
        paths = sorted(rules_dir.glob("*.ttl"))
        if not paths:
            return None
        from reasoner.rules import apply_rules   # 延迟导入：见文件头说明

        started = time.perf_counter()
        try:
            report = apply_rules(engine, paths)
        except Exception as exc:  # noqa: BLE001 —— 规则整体异常也不阻断激活
            report = {
                "ok": False,
                "dry_run": False,
                "total_derived": 0,
                "exceeded_iterations": False,
                "files": [{"file": "rules/*.ttl", "error": f"{type(exc).__name__}: {exc}"}],
                "note": "规则执行整体异常（见 files[].error），领域仍正常激活",
            }
        report = dict(report)
        started_ms = (time.perf_counter() - started) * 1000.0
        # 冷启动成本如实记录：物化耗时 / 规则耗时 / 规则产出条数三项都可从
        # 报告读出，规模上去后激活延迟不会被误判成"引擎变慢"。
        report["elapsed_ms"] = round(started_ms, 1)
        report["materialize_ms"] = round(materialize_ms, 1)
        report["rules_dir"] = str(rules_dir)
        return report

    def _build(self, name: str, *, reload: bool = False) -> DomainHandle:
        """构造一个完整领域运行态；不触碰 `self._current`。

        步骤：建引擎（含 owlrl 物化）→ 执行领域规则 rules/*.ttl → 建适配器；
        规则夹在中间，适配器读到的图才包含规则产出（见 _run_domain_rules）。

        这一步抛任何异常，调用方的旧领域都毫发无损——原子性的全部保障
        就在于"构造与提交分离"。
        """
        # #549：显式开启 require_pristine 时，运行态副本必须与安装记录一致。
        # 默认关闭——老部署 / 手工拷贝的副本不该因为一条告警起不来。
        if self.settings.require_pristine:
            drift = domain_drift(name, settings=self.settings, root=self._root)
            if drift["drift"] is True:
                raise DomainContractError(
                    f"领域包 {name!r} 的运行态副本与安装记录不一致（require_pristine 已开启）："
                    f"期望 checksum={drift['checksum']}，实际 {drift['actual_checksum']}。"
                    f"请重新安装该领域，或关闭 domains.require_pristine 后再试。"
                )
        module = load_domain_module(
            name, settings=self.settings, root=self._root, reload=reload
        )
        # 说明文件先于建引擎校验：不合格的包不该先花一次物化成本，
        # 报错也应指向"补 guide.json"，而不是被后面的本体 / 规则错误盖住。
        # 真正的完整契约校验仍在 load_domain 里（这里只是提前一次）。
        load_domain_guide(name, module)
        onto_path = _onto_of(module) or package_onto_path(
            name, settings=self.settings, root=self._root
        )
        if not onto_path:
            ddir = _package_dir(name, self.settings, self._root)
            raise DomainContractError(
                f"领域包 {name!r} 未声明本体文件：{ddir} 下既没有 config.json 的 "
                f"onto_file，也没有唯一的 *.owl"
            )
        started = time.perf_counter()
        engine = engine_for_domain(
            name, onto_path,
            package_dir=_package_dir(name, self.settings, self._root),
            extensions_dir=None,
        )
        materialize_ms = (time.perf_counter() - started) * 1000.0

        rules_report = self._run_domain_rules(name, engine, materialize_ms)
        try:
            adapter = load_domain(name, engine, settings=self.settings)
        except Exception:
            # 适配器构造失败时清掉刚建的引擎单例，避免污染 get_engine 缓存
            self._detach_engine(engine)
            raise
        return DomainHandle(
            name=name, module=module, engine=engine,
            adapter=adapter, onto_path=onto_path,
            rules_report=rules_report,
            content_hash=package_content_hash(_package_dir(name, self.settings, self._root)),
        )

    def _commit(self, handle: DomainHandle, *, purge_old: bool = True) -> None:
        """提交：同步引擎单例 → 清理旧模块 → 替换当前句柄。

        整段在写锁内完成（#550）：`snapshot()` 的读取也取同一把锁，因此
        读者要么看到完整的旧句柄，要么看到完整的新句柄，不会拼出半个领域。
        """
        with self._write_lock:
            old = self._current
            self._sync_engine_singleton(handle.engine)
            if purge_old and old is not None and old.name != handle.name:
                # 跨包切换才清理：同包重载时旧模块就是新模块的前身，清了会让
                # 外部持有的旧类对象变成孤儿（isinstance 判断静默失效）
                _purge(f"domains.{old.name}")
            self._engine = handle.engine
            self._current = handle
            self._version += 1

    def _sync_engine_singleton(self, engine) -> None:
        """把引擎挂到 `reasoner.engine._engine`（通用端点的单例来源）。

        AGENTS.md 已记录：进程里有两处引擎单例引用，不同步会让
        `/api/query` 等通用端点继续查旧图——热切换后"领域变了但查询
        还是老数据"这类诡异现象的根因就在这。
        """
        mod = sys.modules.get("reasoner.engine")
        if mod is not None and getattr(mod, "_engine", None) is not engine:
            mod._engine = engine

    @staticmethod
    def _detach_engine(engine) -> None:
        mod = sys.modules.get("reasoner.engine")
        if mod is not None and getattr(mod, "_engine", None) is engine:
            mod._engine = None
