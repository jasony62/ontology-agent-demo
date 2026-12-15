"""发布清单与内容身份（#560 / #561 / #563）。

这里只做一件事：把「发布版本」与「内容身份」分成两层，并让它们可被查询。

- **发布版本**（`version`）：人命名、可排序的发布序列，例如 `0.14.0`；
- **内容身份**（`content_id`）：由内容算出的指纹，统一写成 `sha256:<hex>`；
- **契约版本**（`PLUGIN_API`）：领域包按哪一版插件契约编写；
- **格式版本**（`schema_version`）：题库文件按哪套格式编写。

四个词各有唯一含义，互不兼任。发布清单只记录内容身份，不复制内容；序列通过
`previous` 指针形成。

**账本跟着所有权走（#567）**：领域包的发布账本默认写在**领域包内**
`<pkg>/releases/manifest.json`——用户维护 `domains/<name>/` 就记在那里，
导出时账本随包一起走，系统侧不产生本该进公共仓库的 diff。仓库根
`releases/manifest.json` 降级为**系统自身发布索引**：只记框架/系统发布了
哪些版本，不再存用户领域包的内容身份。解析顺序：显式参数 > 环境变量
`ONTOLOGY_RELEASE_MANIFEST` > 领域包内路径 > 系统索引。

领域包内容身份（`domain`）按整包目录算，但**排除运行期派生物目录**
（`releases/`、`cq_ci/`）：账本与 CI 留痕描述内容、不参与内容本身，否则每写
一次账本 / 导一次 CI 就会把内容身份改掉，形成「记录即失配」的自指。

本模块不依赖任何领域词汇，也不导入 `reasoner` / `api`。读运行态领域包时
才延迟导入 `config` / `domains.registry`。
"""

from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path

__all__ = [
    "CONTENT_PREFIX",
    "DOMAIN_SCOPE",
    "MATCH_KINDS",
    "PACKAGE_LEDGER_DIR",
    "PACKAGE_LEDGER_NAME",
    "SYSTEM_SCOPE",
    "UNKNOWN",
    "create_release",
    "create_system_release",
    "current_content_ids",
    "cq_content_id",
    "diff_releases",
    "domain_content_id",
    "domain_manifest",
    "file_content_id",
    "latest_release",
    "load_manifest",
    "manifest_path",
    "materials_content_id",
    "ontology_content_id",
    "package_manifest_path",
    "release_for_content_id",
    "release_sequence",
    "release_status",
    "releases_matching_content",
    "save_manifest",
    "tree_content_id",
    "version_for_content_id",
]

ROOT = Path(__file__).resolve().parents[1]
MANIFEST_ENV = "ONTOLOGY_RELEASE_MANIFEST"
DEFAULT_MANIFEST = ROOT / "releases" / "manifest.json"
CONTENT_PREFIX = "sha256:"
UNKNOWN = "未知"
MANIFEST_VERSION = 1

# #567：领域包内账本位置与清单角色。
PACKAGE_LEDGER_DIR = "releases"
PACKAGE_LEDGER_NAME = "manifest.json"
DOMAIN_SCOPE = "domain"
SYSTEM_SCOPE = "system"


def package_manifest_path(package: str | os.PathLike) -> Path:
    """领域包内账本路径：`<pkg>/releases/manifest.json`。"""
    return Path(package).expanduser().resolve() / PACKAGE_LEDGER_DIR / PACKAGE_LEDGER_NAME


def _package_manifest(domain: str) -> Path | None:
    package = _package_dir(domain)
    return package_manifest_path(package) if package is not None else None


def manifest_path(
    path: str | os.PathLike | None = None,
    *,
    domain: str = "",
    package: str | os.PathLike | None = None,
) -> Path:
    """发布清单位置：显式参数 > 环境变量 > 领域包内账本 > 系统索引。

    `package` 直接给包目录（仓库外私有包也适用）；`domain` 给安装名，
    按运行态 root 解析出包目录。两者都没有才回落到仓库根的系统索引。
    """
    if path is not None:
        return Path(path).expanduser()
    override = os.environ.get(MANIFEST_ENV, "").strip()
    if override:
        return Path(override).expanduser()
    if package is not None:
        return package_manifest_path(package)
    if domain:
        found = _package_manifest(domain)
        if found is not None:
            return found
    return DEFAULT_MANIFEST


def _scope(data: dict) -> str:
    """清单角色：显式 `scope` 优先，缺失按领域包账本兼容旧文件。"""
    scope = str(data.get("scope") or "").strip()
    return scope or DOMAIN_SCOPE


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _with_prefix(value: str | None) -> str | None:
    if not value:
        return None
    text = str(value)
    return text if text.startswith(CONTENT_PREFIX) else f"{CONTENT_PREFIX}{text}"


def file_content_id(path: str | os.PathLike | None) -> str | None:
    """文件内容身份；文件不存在时返回 None（不猜、不用 mtime）。"""
    if path is None:
        return None
    target = Path(path)
    try:
        data = target.read_bytes()
    except OSError:
        return None
    return f"{CONTENT_PREFIX}{hashlib.sha256(data).hexdigest()}"


def tree_content_id(
    path: str | os.PathLike | None,
    *,
    exclude: tuple[str, ...] = (),
) -> str | None:
    """目录内容身份：复用领域包的 `tree_hash`（相对路径 + 内容）。

    `exclude` 传相对目录名（如账本目录 `releases`），用于把描述内容的元数据
    从内容身份里剔除，避免「写账本 → 内容身份变化 → 账本立刻失配」。
    """
    if path is None:
        return None
    target = Path(path)
    if not target.is_dir():
        return None
    from domains.registry import tree_hash

    return f"{CONTENT_PREFIX}{tree_hash(target, exclude=exclude)}"


def _domain_tree_id(path: str | os.PathLike) -> str:
    """领域包内容身份：整包目录，排除运行期派生物（`releases/`、`cq_ci/`）。

    与安装记录 / 漂移判据共用 `domains.registry.package_content_hash`，
    避免发布侧与漂移侧各写一套排除口径（#575）。
    """
    from domains.registry import package_content_id

    return package_content_id(path)


def _package_dir(name: str) -> Path | None:
    from config import load_config

    cfg = load_config()
    try:
        directory = cfg.domain_dir(name)
    except Exception:  # noqa: BLE001 —— 只做内容身份，非法名交回调用方
        return None
    return directory if directory.is_dir() else None


def domain_content_id(name_or_path: str | os.PathLike | None) -> str | None:
    """领域包内容身份：安装名（查运行态 root）或直接给目录。"""
    if name_or_path is None:
        return None
    text = str(name_or_path)
    candidate = Path(text)
    if candidate.is_dir():
        return _domain_tree_id(candidate)
    package = _package_dir(text)
    if package is not None:
        return _domain_tree_id(package)
    # 工作区 id / 导入态等不是领域包：没有内容身份，不伪造。
    return None


def ontology_content_id(path: str | os.PathLike | None) -> str | None:
    return file_content_id(path)


def cq_content_id(path: str | os.PathLike | None) -> str | None:
    return file_content_id(path)


def materials_content_id(package_dir: str | os.PathLike | None) -> str | None:
    """资料资产指纹（#622）：没有 materials 目录时返回 None（不伪造空哈希）。"""
    if package_dir is None:
        return None
    try:
        from materials import store as materials_store

        return materials_store.materials_fingerprint(package_dir)
    except Exception:  # noqa: BLE001 —— 账本损坏不应让发布信息接口 500
        return None


def current_content_ids(
    *,
    domain: str = "",
    onto_path: str | os.PathLike | None = None,
    cq_path: str | os.PathLike | None = None,
    package: str | os.PathLike | None = None,
) -> dict:
    """当前内容身份（本体 / 题库 / 领域包 / 资料）。取不到就是 None，如实报「未知」。"""
    materials_package: Path | None = None
    if package is not None:
        materials_package = Path(package)
    elif domain:
        materials_package = _package_dir(domain)
    elif onto_path is not None:
        materials_package = Path(onto_path).expanduser().resolve().parent
    elif cq_path is not None:
        materials_package = Path(cq_path).expanduser().resolve().parent
    return {
        "ontology": ontology_content_id(onto_path),
        "cq": cq_content_id(cq_path),
        "domain": domain_content_id(domain) if domain else None,
        # #622：资料资产不可重建，单列指纹；package_content_hash 排除 materials。
        "materials": materials_content_id(materials_package),
    }


def _empty_manifest(domain: str = "", scope: str = DOMAIN_SCOPE) -> dict:
    return {
        "manifest_version": MANIFEST_VERSION,
        "scope": scope,
        "domain": domain,
        "releases": [],
    }


def load_manifest(
    path: str | os.PathLike | None = None,
    *,
    domain: str = "",
    package: str | os.PathLike | None = None,
) -> dict:
    """读发布清单；缺失 / 损坏时返回空结构，读接口不因此 500。"""
    target = manifest_path(path, domain=domain, package=package)
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return _empty_manifest()
    if not isinstance(data, dict):
        return _empty_manifest()
    base = _empty_manifest(
        str(data.get("domain") or ""),
        scope=_scope(data),
    )
    releases = data.get("releases")
    if isinstance(releases, list):
        normalized: list[dict] = []
        for raw in releases:
            if not isinstance(raw, dict):
                continue
            item = dict(raw)
            # #622：老账本条目没有 materials_id；读侧归一为 None 并附 note（不重写历史文件）。
            if "materials_id" not in item:
                item["materials_id"] = None
                existing_note = str(item.get("note") or "").strip()
                legacy = "旧账本条目未记录资料指纹（materials_id），读侧归一为 null。"
                item["note"] = f"{legacy} {existing_note}".strip() if existing_note else legacy
            normalized.append(item)
        base["releases"] = normalized
    base["manifest_version"] = int(data.get("manifest_version") or MANIFEST_VERSION)
    return base


def domain_manifest(domain: str) -> dict | None:
    """当前领域包内账本；包不存在或没写账本时返回 None（不伪造）。"""
    target = _package_manifest(domain)
    if target is None or not target.exists():
        return None
    return load_manifest(target)


def save_manifest(
    data: dict,
    path: str | os.PathLike | None = None,
    *,
    domain: str = "",
    package: str | os.PathLike | None = None,
) -> Path:
    target = manifest_path(path, domain=domain, package=package)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(target.suffix + ".tmp")
    try:
        tmp.write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        os.replace(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)
    return target


def latest_release(manifest: dict | None = None) -> dict | None:
    data = manifest if isinstance(manifest, dict) else load_manifest()
    releases = data.get("releases") or []
    return releases[-1] if releases else None


def release_sequence(manifest: dict | None = None) -> list[dict]:
    """按 `previous` 从最新一版往回走，返回可遍历序列（新 → 旧）。"""
    data = manifest if isinstance(manifest, dict) else load_manifest()
    by_version = {
        str(item.get("version") or ""): item
        for item in data.get("releases") or []
        if item.get("version")
    }
    current = latest_release(data)
    if not current:
        return []
    sequence: list[dict] = []
    seen: set[str] = set()
    while current:
        version = str(current.get("version") or "")
        if not version or version in seen:
            break
        seen.add(version)
        sequence.append(current)
        previous = str(current.get("previous") or "")
        current = by_version.get(previous) if previous else None
    return sequence


def _entry_by_version(version: str, manifest: dict | None = None) -> dict | None:
    data = manifest if isinstance(manifest, dict) else load_manifest()
    for item in data.get("releases") or []:
        if str(item.get("version") or "") == str(version):
            return item
    return None


def _resolve_manifest(manifest: dict | None, domain: str) -> dict:
    if isinstance(manifest, dict):
        return manifest
    # 领域包账本优先（按所有权），没有时回落到系统索引 / 环境变量。
    if domain:
        found = domain_manifest(domain)
        if found is not None:
            return found
    return load_manifest()


def _entry_identity(item: dict, kind: str) -> str | None:
    """取账本条目的某一类内容身份；materials 单列在顶层 materials_id。"""
    if kind == "materials":
        return _with_prefix(item.get("materials_id"))
    return _with_prefix((item.get("content_ids") or {}).get(kind))


def release_for_content_id(
    kind: str,
    content_id: str | None,
    manifest: dict | None = None,
    *,
    domain: str = "",
) -> dict | None:
    """按某一类内容身份找发布版本；匹配不到返回 None（不是猜最近一版）。"""
    wanted = _with_prefix(content_id)
    if not wanted:
        return None
    for item in release_sequence(_resolve_manifest(manifest, domain)):
        if _entry_identity(item, kind) == wanted:
            return item
    return None


def version_for_content_id(
    kind: str,
    content_id: str | None,
    manifest: dict | None = None,
    *,
    domain: str = "",
) -> str | None:
    found = release_for_content_id(kind, content_id, manifest, domain=domain)
    return str(found.get("version")) if found else None


MATCH_KINDS = ("ontology", "cq", "domain", "materials")


def releases_matching_content(
    content_ids: dict,
    manifest: dict | None = None,
    *,
    domain: str = "",
) -> tuple[list[dict], list[str]]:
    """按当前内容身份联合匹配发布，返回 ``(候选列表, 参与匹配的块)``。

    #598：只比较**当前能取到**的内容身份块，缺一块时不假装匹配；同一份本体
    对应多版（题库 / 领域包不同）时返回多个候选，由调用方如实报「无法唯一
    判定」，而不是静默取最新一版。块齐全时就是「本体 + 题库 + 领域包」三者
    全等的联合匹配。
    """
    wanted = {kind: _with_prefix(content_ids.get(kind)) for kind in MATCH_KINDS}
    kinds = [kind for kind in MATCH_KINDS if wanted[kind]]
    if not kinds:
        return [], []
    candidates = [
        item
        for item in release_sequence(_resolve_manifest(manifest, domain))
        if all(
            _entry_identity(item, kind) == wanted[kind]
            for kind in kinds
        )
    ]
    return candidates, kinds


def _rules_coverage(package: Path | None, domain: str) -> dict:
    """#594：发布账本里的规则覆盖快照（软记录，失败只降级不改发布）。

    只写 ``releases/manifest.json``，不碰 ``rules/manifest.json``——后者计入
    ``domain`` content_id，写回会让「跑一次报告」改变包身份。
    """
    collected_at = _now()
    if package is None:
        return {
            "available": False,
            "reason": "找不到领域包目录",
            "collected_at": collected_at,
        }
    try:
        from domains import rules_catalog

        if not rules_catalog.manifest_path(package).is_file():
            return {
                "available": False,
                "reason": "包内无 rules/manifest.json",
                "collected_at": collected_at,
            }
        report = rules_catalog.coverage_rules(package, domain=domain or None)
    except Exception as exc:  # noqa: BLE001 —— 只做记录，采集失败不拦发布
        return {
            "available": False,
            "reason": f"{type(exc).__name__}: {exc}",
            "collected_at": collected_at,
        }
    matrix = report.get("matrix") or []
    zero_case = [
        row["id"] for row in matrix
        if row.get("positive", 0) + row.get("negative", 0) + row.get("boundary", 0) == 0
    ]
    return {
        "available": True,
        "any_positive": report["coverage"]["any_positive"],
        "all_three": report["coverage"]["all_three"],
        "zero_case_rules": zero_case,
        "manifest_inconsistent": bool(report.get("manifest_inconsistent")),
        "collected_at": collected_at,
    }


def create_release(
    version: str,
    *,
    domain: str = "",
    plugin_api: str = "",
    onto_path: str | os.PathLike | None = None,
    cq_path: str | os.PathLike | None = None,
    domain_path: str | os.PathLike | None = None,
    package: str | os.PathLike | None = None,
    previous: str | None = None,
    generated_at: str | None = None,
    manifest_path_override: str | os.PathLike | None = None,
) -> dict:
    """生成一版发布清单条目并写盘。

    默认落点是**当前领域包内** `<pkg>/releases/manifest.json`（#567）：
    显式给 `package` 就写到那个包，给 `domain` 就按运行态 root 解析包目录；
    两者都没有才写仓库根的系统索引。根系统索引不允许记领域内容身份，
    写入时会拒绝，提示把账本放回领域包。

    `previous` 缺省指向清单里的最新一版；显式传空串表示这是第一版。
    同一版本已存在时拒绝覆盖（发布序列不能原地改写）。
    """
    version = str(version or "").strip()
    if not version:
        raise ValueError("发布版本不能为空")
    target = manifest_path(manifest_path_override, domain=domain, package=package)
    data = load_manifest(target, domain=domain, package=package)
    if _scope(data) == SYSTEM_SCOPE:
        raise ValueError(
            "releases/manifest.json 是系统发布索引，只记框架版本；"
            "领域包发布账本请写到包内 releases/manifest.json（去掉 --manifest）"
        )
    if _entry_by_version(version, data) is not None:
        raise ValueError(f"发布版本已存在：{version}（发布序列不允许原地覆盖）")

    latest = latest_release(data)
    prev = str(latest.get("version") or "") if latest else ""
    if previous is not None:
        prev = str(previous or "")
        if prev and _entry_by_version(prev, data) is None:
            raise ValueError(f"上一版不存在：{prev}")

    if domain_path is None and package is not None:
        domain_path = package
    entry_domain = str(domain or (Path(package).name if package else "") or data.get("domain") or "")

    materials_package = domain_path if domain_path is not None else (package if package is not None else None)
    content_ids = current_content_ids(
        domain=entry_domain,
        onto_path=onto_path,
        cq_path=cq_path,
        package=materials_package,
    )
    materials_id = content_ids.pop("materials", None)
    if domain_path is not None:
        content_ids["domain"] = _domain_tree_id(domain_path)

    if domain_path is not None:
        coverage_package = Path(domain_path).expanduser().resolve()
    else:
        coverage_package = _package_dir(entry_domain) if entry_domain else None

    entry = {
        "version": version,
        "previous": prev,
        "generated_at": str(generated_at or _now()),
        "domain": entry_domain,
        "plugin_api": str(plugin_api or ""),
        "content_ids": content_ids,
        # #622：资料资产指纹单列（包指纹排除 materials，避免一上传就漂移）。
        "materials_id": materials_id,
        # #594：覆盖数字随版本入账，只供放行人参考，不参与放行判定。
        "rules_coverage": _rules_coverage(coverage_package, entry_domain),
    }
    data["scope"] = DOMAIN_SCOPE
    data.setdefault("releases", []).append(entry)
    if not data.get("domain"):
        data["domain"] = entry["domain"]
    save_manifest(data, target)
    return entry


def create_system_release(
    version: str,
    *,
    previous: str | None = None,
    git_ref: str = "",
    note: str = "",
    generated_at: str | None = None,
    manifest_path_override: str | os.PathLike | None = None,
) -> dict:
    """登记一版系统/框架发布（#567）：只记版本序列，不记领域内容身份。

    默认写仓库根 `releases/manifest.json`，条目含 `version` / `previous` /
    `generated_at` / `git_ref` / 可选 `note`；与 `pyproject.toml`、git tag 对齐。
    """
    version = str(version or "").strip()
    if not version:
        raise ValueError("发布版本不能为空")
    target = manifest_path(manifest_path_override)
    data = load_manifest(target)
    if data.get("releases") and _scope(data) != SYSTEM_SCOPE:
        raise ValueError(f"清单不是系统发布索引：{target}")
    if _entry_by_version(version, data) is not None:
        raise ValueError(f"发布版本已存在：{version}（发布序列不允许原地覆盖）")

    latest = latest_release(data)
    prev = str(latest.get("version") or "") if latest else ""
    if previous is not None:
        prev = str(previous or "")
        if prev and _entry_by_version(prev, data) is None:
            raise ValueError(f"上一版不存在：{prev}")

    entry = {
        "version": version,
        "previous": prev,
        "generated_at": str(generated_at or _now()),
        "git_ref": str(git_ref or ""),
    }
    if note:
        entry["note"] = str(note)
    data["scope"] = SYSTEM_SCOPE
    data.pop("domain", None)
    data.setdefault("releases", []).append(entry)
    save_manifest(data, target)
    return entry


def diff_releases(
    old: str,
    new: str,
    manifest: dict | None = None,
) -> dict:
    """对照两版内容身份：只比较 identities，不复制内容。"""
    data = manifest if isinstance(manifest, dict) else load_manifest()
    before = _entry_by_version(old, data)
    after = _entry_by_version(new, data)
    if before is None:
        raise ValueError(f"发布版本不存在：{old}")
    if after is None:
        raise ValueError(f"发布版本不存在：{new}")
    changes = {}
    for kind in MATCH_KINDS:
        left = _entry_identity(before, kind)
        right = _entry_identity(after, kind)
        changes[kind] = {
            "before": left,
            "after": right,
            "changed": left != right,
        }
    return {
        "from": before,
        "to": after,
        "changes": changes,
        "any_change": any(item["changed"] for item in changes.values()),
    }


def release_status(
    *,
    domain: str = "",
    onto_path: str | os.PathLike | None = None,
    cq_path: str | os.PathLike | None = None,
    path: str | os.PathLike | None = None,
    package: str | os.PathLike | None = None,
) -> dict:
    """当前发布状态：发布版本 + 三块内容身份；清单缺失如实报「未知」。

    默认读 `domain` / `package` 定位到的领域包内账本，不再依赖根单例。

    #598：反查按**当前能取到的内容身份块联合匹配**（本体 + 题库 + 领域包）。
    同一份本体对应多版时不再静默取最新一版，而是 ``ambiguous=True``、
    ``version="未知"``、``candidates`` 列出全部命中版本，``reason`` 说明无法
    唯一判定；只有一块能取到时只按这一块匹配，命中多版同样报歧义。
    """
    data = load_manifest(path, domain=domain, package=package)
    latest = latest_release(data)
    content_ids = current_content_ids(
        domain=domain, onto_path=onto_path, cq_path=cq_path, package=package,
    )
    if package is not None:
        # 外部包 / 显式包定位时，领域内容身份按这个包算，而不是运行态同名单例。
        content_ids["domain"] = _domain_tree_id(package)
    materials_id = content_ids.get("materials")
    candidates, kinds = releases_matching_content(content_ids, data)
    # 同一份内容重复发布（两次发布内容身份完全相同）不算歧义：内容既然一样，
    # 取最新一版不会把「另一份内容」报成这一版；只有候选的**内容身份不同**
    # 才说明无法唯一判定（#598）。
    signatures = {
        tuple(_entry_identity(item, kind) for kind in MATCH_KINDS)
        for item in candidates
    }
    ambiguous = len(signatures) > 1
    matched = candidates[0] if candidates and not ambiguous else None
    available = matched is not None
    reason = None
    if ambiguous:
        versions = " / ".join(str(item.get("version")) for item in candidates)
        reason = (
            "本体相同、题库/领域包不同，无法唯一判定发布版本"
            if kinds == ["ontology"]
            else f"当前内容身份命中多个发布：{versions}，无法唯一判定发布版本"
        )
    elif not available:
        reason = "当前内容身份不在发布清单中；发布清单缺失或尚未记录这一版"
    return {
        "available": available,
        "version": str(matched.get("version")) if matched else UNKNOWN,
        "latest_version": str(latest.get("version")) if latest else UNKNOWN,
        "matches_latest": bool(
            latest and matched and str(latest.get("version")) == str(matched.get("version"))
        ),
        "content_ids": content_ids,
        "materials_id": materials_id,
        # #598：让调用方分辨「三块全等」与「仅部分块相等」，以及命中多版。
        "matched_by": kinds if available else [],
        "ambiguous": ambiguous,
        "candidates": [str(item.get("version")) for item in candidates] if ambiguous else [],
        "release": matched,
        "reason": reason,
    }
