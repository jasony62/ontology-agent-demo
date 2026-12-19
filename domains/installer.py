"""领域包安装器：把任意路径下的领域包复制进运行态 root。

设计要点：
    - **先校验后落盘**：先复制到 root/.staging/<uuid>，校验通过才 rename 到
      目标位置；任何一步失败都清掉 staging，不会留下半成品。
    - **ONTO_FILE 必须在包内**：`ONTO_FILE = "../../etc/passwd"` 能把包外文件
      带进来，安装前用 resolve + relative_to 拒绝。
    - **覆盖前先备份**：force 时把旧版本整体移到
      backups/domains/<name>-<YYYYmmdd-HHMMSS>-<micro>/，而不是删除——装错了还能
      拿回来。备份名由 unique_backup_path() 生成，极短时间内连续重装（同一微秒）
      会追加 -2、-3 后缀，不覆盖前一份。
    - **写安装记录**：root/.installed/<name>.json 保存来源、时间、内容哈希，
      供后续 list / 升级检测。

用法：
    from domains.installer import install
    install("./examples/agent_task", root=Path("domains"))
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from types import ModuleType

from config import ConfigError, check_domain_name
from domains.registry import (
    PACKAGE_DERIVED_DIRS,
    PACKAGE_RUNTIME_ASSET_DIRS,
    build_probe_adapter,
    forbidden_host_imports,
    package_content_hash,
    package_gate_assets,
    tree_hash,
)

__all__ = [
    "InstallError",
    "check_rules_manifest",
    "export_package",
    "install",
    "package_content_hash",
    "prune_backup",
    "rollback",
    "tree_hash",
    "unique_backup_path",
    "uninstall",
    "validate_package",
]

_IGNORE = shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo", ".git", ".DS_Store", "*.egg-info")


class InstallError(ConfigError):
    """安装失败：源不是领域包、契约不满足、目标冲突等。"""


# ---------------------------------------------------------------- 校验


def _purge_probe(module: ModuleType) -> None:
    prefix = module.__name__
    for key in [
        key for key in list(sys.modules)
        if key == prefix or key.startswith(prefix + ".")
    ]:
        del sys.modules[key]


def _package_prefix(label: str | None) -> str:
    """#698：校验错误里的包名上下文；没有真实包名时用中性「领域包」，不拿暂存目录名冒充。"""
    if not label or label == "领域包":
        return "领域包"
    return f"领域包 {label!r}"


def _probe_import(pkg_dir: Path, label: str | None = None) -> ModuleType:
    """临时导入包做契约校验。

    模块名用随机前缀而非 `domains.<name>`：源目录名可能不是合法标识符
    （如 `my-domain`），也不该污染 domains 命名空间。

    **导入期间禁用字节码写入**。校验会对源目录和 staging 各导入一次，若允许写
    pyc，就会在用户给的那个包里留下 `__pycache__`——安装器"只读源、只改 root"
    的承诺当场破掉，装完的副本里也会带上 `__pycache__`（CI 的
    test_install_excludes_pycache 正是这么红的）。这个副作用在开发机上看不见，
    因为 WorkBuddy 注入的 sitecustomize 把 sys.dont_write_bytecode 设成了 True。
    """
    name = f"_onto_probe_{uuid.uuid4().hex[:8]}"
    spec = importlib.util.spec_from_file_location(
        name,
        pkg_dir / "__init__.py",
        submodule_search_locations=[str(pkg_dir)],
    )
    if spec is None or spec.loader is None:
        raise InstallError(f"无法为 {pkg_dir} 构建导入规格")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    prev_dont_write = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        spec.loader.exec_module(module)
    except Exception as exc:
        _purge_probe(module)
        raise InstallError(
            f"{_package_prefix(label)} 导入失败：{type(exc).__name__}: {exc}"
        ) from exc
    finally:
        sys.dont_write_bytecode = prev_dont_write
    return module


def _check_onto_file(pkg_dir: Path, onto: object, declared: str) -> str:
    """校验 ONTO_FILE 解析后落在包内，返回相对包根的路径。

    判据是「解析后必须在包内」而不是「必须是相对路径」：
    真实领域包常写成 `os.path.join(os.path.dirname(__file__), "x.owl")`，
    结果就是绝对路径且在包内，这类写法完全合法。
    而 `../../etc/passwd` 或 `/etc/passwd` 解析后落在包外，无论相对绝对都拦。
    """
    if not isinstance(onto, str) or not onto.strip():
        raise InstallError(f"{declared} 必须是非空字符串，实际为 {onto!r}")
    raw = onto.strip()
    base = pkg_dir.resolve()
    path = Path(raw)
    resolved = (path if path.is_absolute() else base / path).resolve()
    try:
        inside = resolved.relative_to(base)
    except ValueError as exc:
        raise InstallError(
            f"{declared} 越界：{raw!r} 解析到包外 {resolved}"
        ) from exc
    if not resolved.is_file():
        raise InstallError(f"{declared} 指向的文件不存在：{inside.as_posix()}")
    return inside.as_posix()


def _check_cq_tests(pkg_dir: Path, label: str | None = None) -> None:
    """安装期校验包内 `cq_tests.json`（#275）：坏种子挡在安装前，别等首次访问 500。

    延迟导入 `cq.cq_store`：安装器本身不依赖 CQ 模块，只有包带种子时才需要。
    """
    seed = pkg_dir / "cq_tests.json"
    if not seed.is_file():
        return
    try:
        from cq import cq_store

        data = json.loads(seed.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise InstallError(f"{_package_prefix(label)} 的 cq_tests.json 不是合法 JSON：{exc}") from exc
    try:
        cq_store.validate_set_payload(data)
    except ValueError as exc:
        raise InstallError(
            f"{_package_prefix(label)} 的 cq_tests.json 不符合当前 CQ schema：{exc}。"
            "请先按 #179 的 regression{query, expect} 格式更新种子。"
        ) from exc


def _check_extraction_spec(pkg_dir: Path, label: str | None = None) -> None:
    """安装期校验包内 `extraction_spec.json`（#623 E1）：坏 spec 拒装。

    骨架字段属框架不可改；领域只能新增 category 且必须自带 payload 子 schema。
    与 `_check_cq_tests` 同先例：坏配置挡在安装前，别等首次抽取才 400。
    """
    spec_file = pkg_dir / "extraction_spec.json"
    if not spec_file.is_file():
        return
    try:
        from extraction import schema as extraction_schema
    except Exception as exc:  # noqa: BLE001
        raise InstallError(
            f"{_package_prefix(label)} 的 extraction_spec.json 无法校验：{exc}"
        ) from exc
    try:
        extraction_schema.validate_spec_file(pkg_dir)
    except extraction_schema.ExtractionSpecError as exc:
        raise InstallError(
            f"{_package_prefix(label)} 的 extraction_spec.json 不合法：{exc}"
        ) from exc


def validate_package(pkg_dir: Path, *, expect_name: str | None = None) -> dict:
    """校验目录是否是可用领域包，返回其声明信息。不修改任何文件。"""
    pkg_dir = Path(pkg_dir).resolve()
    if not pkg_dir.is_dir():
        raise InstallError(f"源路径不是目录：{pkg_dir}")
    if not (pkg_dir / "__init__.py").is_file():
        named = f"（包名 {expect_name}）" if expect_name else ""
        raise InstallError(
            f"不是领域包（缺少 __init__.py）{named}；包根需包含 __init__.py，zip 顶层不要多余嵌套目录"
        )

    label = expect_name or "领域包"
    module = _probe_import(pkg_dir, label)
    try:
        declared_name = getattr(module, "NAME", None)
        if isinstance(declared_name, str) and declared_name.strip():
            label = expect_name or declared_name.strip()
        if not callable(getattr(module, "create_adapter_ctx", None)):
            raise InstallError(
                f"{_package_prefix(label)} 未提供 create_adapter_ctx(ctx)"
            )

        if declared_name is not None and not isinstance(declared_name, str):
            raise InstallError(f"NAME 必须是字符串，实际为 {type(declared_name).__name__}")

        # #561：业务版本是可选声明。未声明 = 未纳入版本管理，不报错、不猜。
        declared_version = getattr(module, "VERSION", None)
        if declared_version is not None and not isinstance(declared_version, str):
            raise InstallError(
                f"VERSION 必须是字符串，实际为 {type(declared_version).__name__}"
            )
        version = declared_version.strip() if isinstance(declared_version, str) else None
        if declared_version is not None and not version:
            raise InstallError("VERSION 不能是空串；不声明版本请直接删掉该常量")
        if expect_name and declared_name and declared_name != expect_name:
            raise InstallError(
                f"NAME 不一致：包内声明 {declared_name!r}，安装名 {expect_name!r}"
            )

        # #552：领域包只许依赖 SDK；宿主 import 装机前就拦。
        bad_imports = forbidden_host_imports(pkg_dir)
        if bad_imports:
            shown = ", ".join(
                f"{item['file']}:{item['line']} → {item['module']}"
                for item in bad_imports[:5]
            )
            raise InstallError(
                f"{_package_prefix(label)} 引用了宿主模块：{shown}。"
                "领域包只允许 ontology_plugin_sdk / 标准库 / rdflib，请改用 SDK 门面。"
            )

        # #551：安装成功的包必须能被激活。用 FakeEngine 构造一次适配器并跑
        # 与加载器相同的契约校验；「能装不能换」的包在这里就被拦下。
        try:
            probe = build_probe_adapter(
                expect_name or declared_name or pkg_dir.name, module
            )
        except ConfigError as exc:
            raise InstallError(
                f"{_package_prefix(label)} 无法通过激活期契约校验（能装不能换）：{exc}"
            ) from exc

        onto = getattr(module, "ONTO_FILE", None)
        onto_rel = _check_onto_file(pkg_dir, onto, "ONTO_FILE") if onto else None

        _check_cq_tests(pkg_dir, label)
        _check_extraction_spec(pkg_dir, label)

        # 说明文件与 ONTO_FILE 同级：安装是"复制进运行态"的唯一入口，
        # 不合格的包不该装进去、等启动时才失败。
        try:
            from ontology_plugin_sdk.protocol import (
                DEFAULT_GUIDE_FILE,
                DomainGuideError,
                read_domain_guide,
            )

            guide = read_domain_guide(
                pkg_dir, getattr(module, "GUIDE_FILE", DEFAULT_GUIDE_FILE)
            )
        except DomainGuideError as exc:
            raise InstallError(
                f"{_package_prefix(label)} 的说明文件不符合契约：{exc}"
            ) from exc

        return {
            "name": expect_name or declared_name or pkg_dir.name,
            "declared_name": declared_name,
            "version": version,
            "description": getattr(module, "DESCRIPTION", "") or "",
            "onto_file": onto_rel,
            "guide_version": guide["guide_version"],
            "display_name": guide["display_name"],
            # #551：与 list_domains / 端点门禁同源——优先读实例声明。
            "capabilities": list(
                getattr(probe, "CAPABILITIES", None)
                or getattr(module, "CAPABILITIES", [])
                or []
            ) or None,
        }
    finally:
        _purge_probe(module)


# ---------------------------------------------------------------- 工具


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def unique_backup_path(root: str | Path, name: str) -> Path:
    """备份目录的唯一落点：`<root>/<name>-<YYYYmmdd-HHMMSS>-<micro>`。

    同一微秒内再次备份时追加可读序号（`-2`、`-3`），**绝不覆盖已有备份**
    （#579：备份目录名是用户会去看、会复制路径的东西，用序号不用随机串）。
    """
    backup_root = Path(root)
    backup_root.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    candidate = backup_root / f"{name}-{stamp}"
    suffix = 1
    while candidate.exists():
        suffix += 1
        candidate = backup_root / f"{name}-{stamp}-{suffix}"
    return candidate


# #577：重装是整体替换；覆盖前先采集「运行副本是不是比源包更新」的信号。
# 只用于回报，不改变 `--force` 的覆盖语义。派生物清单与漂移判据是同一份口径
# （#575 的 `registry.PACKAGE_DERIVED_DIRS`），这里不再另写一份。


def _seed_content_version(package: Path) -> int | None:
    """读 `<pkg>/cq_tests.json` 的 `content_version`；缺失 / 损坏返回 None。"""
    try:
        data = json.loads((package / "cq_tests.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    version = data.get("content_version")
    if isinstance(version, bool) or not isinstance(version, int):
        return None
    return version


def _content_downgrade(target: Path, source: Path) -> dict | None:
    """运行副本比源包更新时返回降级信号（方向写死，不用内容哈希判断）。

    - 题库版本 target > source → 降级；
    - 版本相同但 target 有源包没有的派生物目录 → 降级；
    - target < source（正常升级）/ 版本相同且派生物不减少 → 不报。
    """
    target_version = _seed_content_version(target)
    source_version = _seed_content_version(source)
    source_dirs = {item for item in PACKAGE_DERIVED_DIRS if (source / item).is_dir()}
    dropped = [
        item for item in PACKAGE_DERIVED_DIRS
        if (target / item).is_dir() and item not in source_dirs
    ]
    newer_seed = (target_version or 0) > (source_version or 0)
    if not newer_seed and not (target_version == source_version and dropped):
        return None
    return {
        "seed_version": {"target": target_version, "source": source_version},
        "dropped_dirs": dropped,
        "backup": None,     # 覆盖后回填，保证与真实备份目录一致
    }


# ---------------------------------------------------------------- 规则清单


def check_rules_manifest(pkg_dir: str | os.PathLike) -> dict:
    """#594：装机前核验 ``rules/manifest.json``，返回可直接进结果的结构。

    降级语义与 ``rules check`` 一致：**无清单的老包照装、只带 warn**；清单存在
    但不合法（含缺规则文件）由调用方拒绝安装。校验只发生在装机入口，不挂
    运行态加载路径——manifest 不进热重载签名，装机查一次够了。
    """
    from domains import rules_catalog

    package = Path(pkg_dir)
    try:
        report = rules_catalog.check_rules(package)
    except rules_catalog.ManifestError as exc:
        return {
            "present": True,
            "ok": False,
            "warning": None,
            "error": str(exc),
            "counts": None,
            "diffs": [{"kind": "bad_manifest", "rule": None, "detail": str(exc)}],
        }
    if not report["manifest"]["present"]:
        return {
            "present": False,
            "ok": True,
            "warning": "包内无 rules/manifest.json（老包），跳过规则清单校验",
            "error": None,
            "counts": report["counts"],
            "diffs": [],
        }
    return {
        "present": True,
        "ok": bool(report["ok"]),
        "warning": None,
        "error": None,
        "counts": report["counts"],
        "diffs": report["diffs"],
    }


# ---------------------------------------------------------------- 安装


def install(
    src: str | os.PathLike,
    *,
    root: str | os.PathLike,
    name: str | None = None,
    force: bool = False,
    backup_dir: str | os.PathLike | None = None,
    migrate_materials: bool = True,
) -> dict:
    """把 src 安装到 root/<name>，返回安装结果（可直接 JSON 序列化）。"""
    src_path = Path(src).expanduser().resolve()
    root_path = Path(root).expanduser().resolve()
    pkg_name = check_domain_name(name or src_path.name)

    # 1) 先校验源（不复制垃圾）
    info = validate_package(src_path, expect_name=name)

    target = root_path / pkg_name
    if target.exists() and not force:
        raise InstallError(
            f"目标已存在：{target}（确实要覆盖请加 --force，旧版本会先备份）"
        )

    root_path.mkdir(parents=True, exist_ok=True)
    staging = root_path / ".staging" / uuid.uuid4().hex
    staging.parent.mkdir(parents=True, exist_ok=True)

    backup_path: Path | None = None
    content_downgrade: dict | None = None
    rules_manifest: dict | None = None
    gate_assets: dict | None = None
    materials_migrated = False
    materials_count = 0
    try:
        shutil.copytree(src_path, staging, ignore=_IGNORE, symlinks=False)
        # 2) 复制后再校验一次：防止复制过程中的损坏，并确保拷贝的是可加载的副本
        validate_package(staging, expect_name=name)
        # 2.4) #619：G3/G4 素材只提示不阻断——探索型包缺 gates_smoke.json /
        #      shapes 是合法状态，结果里带 warnings，安装照常成功。
        gate_assets = package_gate_assets(staging)
        # 2.5) #594：规则清单一致性 —— 有清单且不合法就拒绝装机（含缺规则
        #      文件）；无清单的老包照装并带 warn。挂在 install 的校验段，
        #      不塞进 validate_package（后者保持领域无关）。
        rules_manifest = check_rules_manifest(staging)
        if not rules_manifest["ok"]:
            detail = "；".join(
                f"{d.get('rule') or '-'}: {d.get('detail')}"
                for d in rules_manifest["diffs"]
            ) or rules_manifest.get("error") or "未知差异"
            raise InstallError(f"规则清单与规则文件不一致，拒绝安装：{detail}")
        # 2.6) #686：首装 / 覆盖都校验包内 materials/ 台账完整性，并返回真实资料数
        #      （不能只在「旧资料迁移」分支校验，首装 materials_count 必须 > 0）。
        if (staging / "materials").is_dir():
            from materials import store as materials_store

            try:
                info_materials = materials_store.validate_integrity(staging)
                materials_count = int(info_materials.get("materials") or 0)
            except materials_store.MaterialError as exc:
                raise InstallError(f"资料台账完整性校验失败，拒绝安装：{exc}") from exc
        # 3) 兜底清一遍字节码：_probe_import 已禁用写 pyc，但"安装产物里没有
        #    __pycache__"是安装器的对外承诺，不该只靠上游一处小心翼翼来维持
        for cache in staging.rglob("__pycache__"):
            shutil.rmtree(cache, ignore_errors=True)

        if target.exists():
            # #622：资料是不可重建的运行态资产——在旧 target 被移走之前迁入
            # staging（仅当源包没有 materials 时；源包自带以源包为准）。
            # 迁移后校验 registry 完整性，失败中止安装且旧 target 一字不动。
            target_materials = target / "materials"
            staging_materials = staging / "materials"
            if (migrate_materials and target_materials.is_dir()
                    and not staging_materials.exists()):
                from materials import store as materials_store

                try:
                    shutil.copytree(target_materials, staging_materials, symlinks=False)
                    materials_store.validate_integrity(staging)
                except materials_store.MaterialError as exc:
                    raise InstallError(
                        f"资料迁移校验失败，已中止安装（旧资料未动）：{exc}"
                    ) from exc
                except OSError as exc:
                    raise InstallError(
                        f"资料迁移失败，已中止安装（旧资料未动）：{exc}"
                    ) from exc
                materials_migrated = True
            if materials_migrated and staging_materials.is_dir():
                from materials import store as materials_store

                try:
                    info_materials = materials_store.validate_integrity(staging)
                    materials_count = int(info_materials.get("materials") or 0)
                except materials_store.MaterialError as exc:
                    raise InstallError(f"资料迁移校验失败，已中止安装：{exc}") from exc
            # #577：趁 target 还在，先判断这次覆盖是不是把更新的运行副本换成旧版。
            content_downgrade = _content_downgrade(target, staging)
            backup_root = Path(backup_dir) if backup_dir else (root_path.parent / "backups" / "domains")
            # #579：同一秒 / 同一微秒内连续覆盖要各留一份，备份名唯一化。
            backup_path = unique_backup_path(backup_root, pkg_name)
            os.replace(target, backup_path)   # 原子移走旧版本，不删除
            if content_downgrade is not None:
                content_downgrade["backup"] = str(backup_path)

        try:
            os.replace(staging, target)
        except Exception:
            # #689：替换失败时把已移走的旧版本放回 target，旧领域继续可用。
            if backup_path is not None and backup_path.is_dir() and not target.exists():
                try:
                    os.replace(backup_path, target)
                    backup_path = None
                except OSError:
                    pass
            raise
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise

    # 3) 安装记录（#575：内容哈希排除 releases/、cq_ci/ 等运行期派生物）
    checksum = package_content_hash(target)
    materials_id = None
    if (target / "materials").is_dir():
        try:
            from materials import store as materials_store

            materials_id = materials_store.materials_fingerprint(target)
        except Exception:  # noqa: BLE001 —— 指纹是旁路，不阻断装机
            materials_id = None
    record = {
        "name": pkg_name,
        "source": str(src_path),
        "installed_at": _utc_now(),
        "checksum": checksum,
        # #561：安装记录同时写「声明的业务版本」与「内容身份」——
        # 改一行源码后内容身份变化，声明版本可以不变，两者分别读取。
        "version": info.get("version"),
        "content_id": f"sha256:{checksum}",
        "onto_file": info["onto_file"],
        "declared_name": info["declared_name"],
        "description": info["description"],
        # #679：列表 / 详情读取面需要的声明元数据（老记录缺失时读侧回落）。
        "capabilities": info.get("capabilities") or [],
        "display_name": info.get("display_name"),
        "guide_version": info.get("guide_version"),
        "materials_id": materials_id,
        "materials_count": materials_count,
        "last_validated_at": _utc_now(),
    }
    record_dir = root_path / ".installed"
    record_dir.mkdir(parents=True, exist_ok=True)
    (record_dir / f"{pkg_name}.json").write_text(
        json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    return {
        "installed": True,
        "name": pkg_name,
        "target": str(target),
        "source": str(src_path),
        "checksum": checksum,
        "version": info.get("version"),
        "content_id": f"sha256:{checksum}",
        "onto_file": info["onto_file"],
        "description": info["description"],
        "capabilities": info["capabilities"],
        "backup": str(backup_path) if backup_path else None,
        "replaced": backup_path is not None,
        # #577：无降级也保留键（值为 None），返回结构稳定。
        "content_downgrade": content_downgrade,
        # #594：无清单也保留键（present=false + warning）。
        "rules_manifest": rules_manifest,
        # #619：G3/G4 素材状态与非阻断提示（缺素材只提示，不影响安装成功）。
        "gate_assets": gate_assets,
        # #622：资料迁移回执；#686：首装也校验台账并返回真实数量与指纹。
        "materials_migrated": materials_migrated,
        "materials_count": materials_count,
        "materials_id": materials_id,
    }


# ---------------------------------------------------------------- 导出


def _normalize_export_modes(root: Path) -> None:
    """交付包权限归位（#610）：文件 `0644`、目录 `0755`。

    固化通道原子写入在修复前留下的 `600` 文件会随逐字节复制进导出包，
    交付给他人 / 放进共享目录就不可读。导出是**用户主动带走**的通道，
    交付面统一成常规只读权限；权限不参与内容身份（`package_content_hash`
    只看相对路径与内容），因此哈希与回归结果不变。符号链接不跟随、不改。
    """
    for current, dirs, files in os.walk(root):
        base = Path(current)
        for name in dirs:
            path = base / name
            if not path.is_symlink():
                os.chmod(path, 0o755)
        for name in files:
            path = base / name
            if not path.is_symlink():
                os.chmod(path, 0o644)


def export_package(
    src: str | os.PathLike,
    to: str | os.PathLike,
    *,
    name: str | None = None,
    force: bool = False,
) -> dict:
    """#595：把包整包另存到 ``<to>/<name>``，纯只读、不回写用户源。

    与 ``install`` 的区别：这是**用户主动带走**的交付通道，不做契约校验、不改
    安装记录、不碰运行态副本；``install --force`` 自动生成的 ``backups/`` 仍是
    应急回滚通道，两者分工不同。``to`` 必须由调用方显式给出，绝不默认写回
    安装记录的 ``source``。
    """
    src_path = Path(src).expanduser().resolve()
    to_path = Path(to).expanduser().resolve()
    pkg_name = check_domain_name(name or src_path.name)
    if not src_path.is_dir():
        raise InstallError(f"源包不存在或不是目录：{src_path}")

    target = to_path / pkg_name
    if target.exists() and not force:
        raise InstallError(
            f"目标已存在：{target}（确实要覆盖请加 --force）"
        )

    to_path.mkdir(parents=True, exist_ok=True)
    token = uuid.uuid4().hex
    staging = to_path / f".{pkg_name}.export-{token}"
    previous = to_path / f".{pkg_name}.old-{token}"
    try:
        shutil.copytree(src_path, staging, ignore=_IGNORE, symlinks=False)
        # #610：交付包权限归位，不把固化通道留下的 600 带给使用者。
        _normalize_export_modes(staging)
        replaced = target.exists()
        if replaced:
            os.replace(target, previous)   # 先移走，失败还能还原
        try:
            os.replace(staging, target)
        except Exception:
            if replaced and previous.exists():
                os.replace(previous, target)
            raise
        if replaced:
            shutil.rmtree(previous, ignore_errors=True)
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise

    return {
        "exported": True,
        "name": pkg_name,
        "source": str(src_path),
        "target": str(target),
        "replaced": replaced,
    }

# ---------------------------------------------------------------- 回滚 / 卸载 / 备份清理（#680 / #683）


def rollback(
    release_package: str | os.PathLike,
    *,
    root: str | os.PathLike,
    name: str,
    backup_dir: str | os.PathLike | None = None,
) -> dict:
    """按 release 包体重装（先校验、后落盘；失败旧版保留）。

    薄封装 `install(..., force=True)`：回滚优先使用 release 引用的 package.zip，
    不依赖 backup 目录；release 不可用时由调用方决定是否退回 backup。
    """
    src = Path(release_package).expanduser().resolve()
    if not src.is_dir():
        raise InstallError(f"回滚源不存在或不是目录：{src}")
    return install(src, root=root, name=name, force=True, backup_dir=backup_dir)


def uninstall(
    name: str,
    *,
    root: str | os.PathLike,
    backup_dir: str | os.PathLike | None = None,
) -> dict:
    """卸载领域包：整体移到备份目录（保留 materials），再删安装记录。"""
    from config import check_domain_name

    pkg_name = check_domain_name(name)
    root_path = Path(root).expanduser().resolve()
    pkg = root_path / pkg_name
    if not pkg.is_dir():
        raise InstallError(f"未安装：{pkg_name}")
    materials_kept = 0
    if (pkg / "materials").is_dir():
        try:
            from materials import store as materials_store

            materials_kept = int(materials_store.list_materials(pkg).get("count") or 0)
        except Exception:  # noqa: BLE001 —— 台账损坏也仍算保留了资料目录
            materials_kept = 1
    backup_root = Path(backup_dir) if backup_dir else (root_path.parent / "backups" / "domains")
    backup = unique_backup_path(backup_root, pkg_name)
    shutil.move(str(pkg), str(backup))
    meta = root_path / ".installed" / f"{pkg_name}.json"
    if meta.is_file():
        meta.unlink()
    result = {
        "uninstalled": pkg_name,
        "backup": str(backup),
        "backup_id": backup.name,
        "materials_kept": materials_kept,
        "installed_domains": [
            entry.name
            for entry in sorted(root_path.iterdir())
            if entry.is_dir() and not entry.name.startswith(".") and (entry / "__init__.py").is_file()
        ] if root_path.is_dir() else [],
    }
    if materials_kept:
        result["materials_location"] = str(backup / "materials")
    return result


def prune_backup(backup_dir: str | os.PathLike, *, keep: int = 5) -> dict:
    """按保留策略清理旧备份目录；不动 release 引用的包体（它们不在 backups/ 下）。"""
    root = Path(backup_dir)
    if not root.is_dir():
        return {"removed": [], "kept": 0}
    entries = [item for item in root.iterdir() if item.is_dir()]
    entries.sort(key=lambda item: item.stat().st_mtime, reverse=True)
    keep = max(0, int(keep))
    removed: list[str] = []
    for item in entries[keep:]:
        shutil.rmtree(item, ignore_errors=True)
        removed.append(item.name)
    return {"removed": removed, "kept": min(len(entries), keep)}
