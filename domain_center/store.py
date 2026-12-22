"""DomainProject 存储与领域包可安装闭环（#680 / #682 / #683 / #684）。

所有写操作都在这里落到 `data/domain-projects/<id>/` 与 `data/packages/index.json`；
安装 / 卸载 / 回滚只薄封装 `domains.installer`，不复制安装逻辑。
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from config import ConfigError, check_domain_name
from domain_center import auth

ROOT = Path(__file__).resolve().parents[1]

DEFAULT_BRIEF = {
    "goal": "",
    "scope": [],
    "non_goals": [],
    "cqs": [],
    "terms": [],
    "examples": [],
    "rules_source": "",
    "acceptance": [],
    # #686：资料引用与策略（#682 预留 materials / materials_policy 的正式落点）
    "materials": [],
    "materials_policy": {"require_citations": False, "allow_supplement": True},
    # #691：合规模块要求（团队模板的 brief 输入位）
    "compliance_required": False,
}
_LIST_BRIEF_KEYS = ("scope", "non_goals", "cqs", "terms", "examples", "acceptance")
_TRIMMED_KEYS = ("goal", "rules_source")
_BRIEF_EXTRA_KEYS = ("materials", "materials_policy", "compliance_required")
# #708：7 项说明性字段可由智能体读资料后回填；goal 不在其中（必须由人填写）。
BACKFILL_BRIEF_KEYS = ("scope", "non_goals", "cqs", "terms", "examples", "rules_source", "acceptance")
_BACKFILL_KEY_SET = frozenset(BACKFILL_BRIEF_KEYS)


def _default_brief() -> dict:
    import copy

    return copy.deepcopy(DEFAULT_BRIEF)


def _normalize_materials_refs(value: Any) -> list:
    if value is None:
        return []
    if isinstance(value, str):
        raw = [line.strip() for line in value.splitlines()]
    elif isinstance(value, (list, tuple)):
        raw = list(value)
    else:
        raw = [value]
    out: list = []
    for item in raw:
        if isinstance(item, dict):
            mid = str(item.get("material_id") or item.get("id") or "").strip()
            if mid:
                entry = dict(item)
                entry["material_id"] = mid
                out.append(entry)
        else:
            text = str(item).strip()
            if text:
                out.append(text)
    return out
_PROJECT_ID = re.compile(r"^[A-Za-z0-9_-]{4,64}$")
_VERSION_RE = re.compile(r"^[0-9A-Za-z][0-9A-Za-z._+-]{0,63}$")
_MAX_ZIP_BYTES = 50 * 1024 * 1024
_MAX_UNCOMPRESSED = 150 * 1024 * 1024
_IGNORE_SNAPSHOT = shutil.ignore_patterns(
    "__pycache__", "*.pyc", "*.pyo", ".git", ".DS_Store", "*.egg-info", "node_modules",
)
# #727：包内容来源维度（与项目来源登记 origin / origin_kind 分开，不得混用）。
CONTENT_ORIGIN_LABELS = {
    "agent_dev": "外部智能体开发",
    "training_export": "训练成果固化",
}
_CONTENT_ORIGIN_KEYS = frozenset(CONTENT_ORIGIN_LABELS)


class StoreError(Exception):
    """领域包中心业务错误（router 转 HTTPException）。"""

    def __init__(self, status_code: int, detail: str, *, code: str = "DOMAIN_CENTER_ERROR"):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail
        self.code = code


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _normalize_content_origin(value: Any, *, strict: bool = True) -> str:
    origin = str(value if value is not None else "agent_dev").strip() or "agent_dev"
    if origin in _CONTENT_ORIGIN_KEYS:
        return origin
    if strict:
        raise StoreError(
            400,
            f"content_origin 不合法：{value!r}（可选：{' / '.join(sorted(_CONTENT_ORIGIN_KEYS))}）",
            code="INVALID_CONTENT_ORIGIN",
        )
    return "agent_dev"


def _artifact_content_origin(manifest: dict) -> str:
    return _normalize_content_origin(manifest.get("content_origin"), strict=False)


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def _read_json(path: Path, default: Any = None) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


# ---------------------------------------------------------------- 路径

def projects_root() -> Path:
    path = auth.data_root() / "domain-projects"
    path.mkdir(parents=True, exist_ok=True)
    return path


def registry_path() -> Path:
    return auth.data_root() / "packages" / "index.json"


def audit_path() -> Path:
    return auth.data_root() / "domain-center" / "audit.jsonl"


def _project_dir(project_id: str) -> Path:
    pid = str(project_id or "").strip()
    if not _PROJECT_ID.fullmatch(pid):
        raise StoreError(404, "项目不存在", code="PROJECT_NOT_FOUND")
    directory = projects_root() / pid
    if not (directory / "project.json").is_file():
        raise StoreError(404, f"项目不存在：{pid}", code="PROJECT_NOT_FOUND")
    return directory


def _load_project(project_id: str) -> tuple[Path, dict]:
    directory = _project_dir(project_id)
    data = _read_json(directory / "project.json", None)
    if not isinstance(data, dict):
        raise StoreError(404, f"项目不存在：{project_id}", code="PROJECT_NOT_FOUND")
    data.setdefault("id", project_id)
    data.setdefault("brief", _default_brief())
    data.setdefault("archived", False)
    data.setdefault("activated_version", None)
    data.setdefault("team_template", "light")
    data.setdefault("team_template_source", "recommended")
    data.setdefault("team_template_locked_at", None)
    data.setdefault("active_team_id", None)
    # #708：锁 / 来源 / 最近一次回填结果都是项目顶层字段，不放进 brief。
    locks = data.get("brief_locks")
    data["brief_locks"] = (
        [key for key in BACKFILL_BRIEF_KEYS if key in {str(item) for item in locks}]
        if isinstance(locks, (list, tuple)) else []
    )
    if not isinstance(data.get("brief_sources"), dict):
        data["brief_sources"] = {}
    data.setdefault("brief_backfill", None)
    data.setdefault("review_feedback", None)
    return directory, data


def _save_project(directory: Path, project: dict) -> None:
    project["updated_at"] = _now()
    _write_json(directory / "project.json", project)


# ---------------------------------------------------------------- 审计与 timeline

def record_audit(entry: dict) -> dict:
    """追加一条全局审计（失败也落盘；排序读取时按 timestamp 倒序）。"""
    item = {
        "id": f"aud_{uuid.uuid4().hex[:12]}",
        "timestamp": _now(),
        "action": entry.get("action") or "unknown",
        "package": entry.get("package") or entry.get("name"),
        "version": entry.get("version"),
        "actor": entry.get("actor") or "unknown",
        "role": entry.get("role") or "unknown",
        "project_id": entry.get("project_id"),
        "artifact_seq": entry.get("artifact_seq"),
        "checksum": entry.get("checksum"),
        "backup_id": entry.get("backup_id"),
        "result": entry.get("result") or "ok",
        "error": entry.get("error"),
    }
    for key, value in entry.items():
        if key not in item:
            item[key] = value
    try:
        path = audit_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(item, ensure_ascii=False) + "\n")
    except OSError:
        pass
    return item


def read_audit(*, package: str = "", project_id: str = "") -> list[dict]:
    """读取全部审计记录（新到旧），供服务端合并 / 分页与按包过滤使用。"""
    path = audit_path()
    entries: list[dict] = []
    if path.is_file():
        try:
            for line in path.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                try:
                    item = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(item, dict):
                    continue
                if package and item.get("package") != package and item.get("name") != package:
                    continue
                if project_id and item.get("project_id") != project_id:
                    continue
                entries.append(item)
        except OSError:
            entries = []
    entries.reverse()
    return entries


def list_audit(
    *,
    package: str = "",
    project_id: str = "",
    limit: int = 300,
    offset: int = 0,
) -> list[dict]:
    """分页读取审计记录（新到旧）；offset 从 0 开始。"""
    entries = read_audit(package=package, project_id=project_id)
    start = max(0, int(offset or 0))
    size = max(1, min(int(limit or 300), 2000))
    return entries[start:start + size]


def _timeline_append(directory: Path, action: str, *, actor: str, detail: dict | None = None, result: str = "ok") -> dict:
    item = {
        "ts": _now(),
        "action": action,
        "actor": actor,
        "result": result,
        **(detail or {}),
    }
    try:
        with (directory / "timeline.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(item, ensure_ascii=False) + "\n")
    except OSError:
        pass
    return item


def _read_timeline(directory: Path, limit: int = 200) -> list[dict]:
    path = directory / "timeline.jsonl"
    if not path.is_file():
        return []
    out: list[dict] = []
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                item = json.loads(line)
            except ValueError:
                continue
            if isinstance(item, dict):
                out.append(item)
    except OSError:
        return []
    out.reverse()
    return out[:limit]


# ---------------------------------------------------------------- 全局注册表

def _load_registry() -> dict:
    raw = _read_json(registry_path(), None)
    if isinstance(raw, dict) and isinstance(raw.get("packages"), dict):
        return {"version": 1, "packages": raw["packages"]}
    return {"version": 1, "packages": {}}


def _save_registry(data: dict) -> None:
    _write_json(registry_path(), data)


def registry_entries() -> list[dict]:
    data = _load_registry()
    return sorted(data["packages"].values(), key=lambda item: str(item.get("name") or ""))


def registry_entry(name: str) -> dict | None:
    return _load_registry()["packages"].get(name)


def _registry_register_release(package: str, project_id: str, version: str, checksum: str) -> dict:
    data = _load_registry()
    packages = data["packages"]
    entry = packages.get(package)
    if entry and entry.get("owner_project_id") not in (None, project_id):
        raise StoreError(
            409,
            f"包名 {package!r} 已被项目 {entry.get('owner_project_id')} 占用，同名/同版本冲突拒绝",
            code="PACKAGE_CONFLICT",
        )
    if entry is None:
        entry = {
            "name": package,
            "owner_project_id": project_id,
            "current_release": version,
            "latest_release": version,
            "installed_release": None,
            "checksum": checksum,
            "releases": [],
            "created_at": _now(),
        }
        packages[package] = entry
    releases = list(entry.get("releases") or [])
    if version not in releases:
        releases.append(version)
    entry["owner_project_id"] = project_id
    entry["latest_release"] = version
    if not entry.get("current_release"):
        entry["current_release"] = version
    entry["checksum"] = checksum
    entry["releases"] = releases
    entry["updated_at"] = _now()
    _save_registry(data)
    return entry


def _registry_set_pending_install(package: str, version: str, project_id: str) -> None:
    """#689：install 只记账 —— 记录待激活 release，不改变运行态 installed_release。"""
    data = _load_registry()
    packages = data["packages"]
    entry = packages.get(package)
    if entry is None:
        entry = {
            "name": package,
            "owner_project_id": project_id,
            "current_release": version,
            "latest_release": version,
            "installed_release": None,
            "pending_install_release": version,
            "checksum": None,
            "releases": [version] if version else [],
            "created_at": _now(),
        }
        packages[package] = entry
    entry["pending_install_release"] = version
    if not entry.get("owner_project_id"):
        entry["owner_project_id"] = project_id
    entry["updated_at"] = _now()
    _save_registry(data)


def _registry_set_installed(package: str, version: str | None, project_id: str | None = None) -> None:
    data = _load_registry()
    packages = data["packages"]
    entry = packages.get(package)
    if entry is None:
        entry = {
            "name": package,
            "owner_project_id": project_id,
            "current_release": version,
            "latest_release": version,
            "installed_release": version,
            "checksum": None,
            "releases": [version] if version else [],
            "created_at": _now(),
        }
        packages[package] = entry
    entry["installed_release"] = version
    if version:
        entry["current_release"] = version
        entry["latest_release"] = entry.get("latest_release") or version
        if entry.get("pending_install_release") == version:
            entry["pending_install_release"] = None
        releases = list(entry.get("releases") or [])
        if version not in releases:
            releases.append(version)
        entry["releases"] = releases
    else:
        entry["pending_install_release"] = None
        if project_id:
            entry["owner_project_id"] = entry.get("owner_project_id") or project_id
    entry["updated_at"] = _now()
    _save_registry(data)


# ---------------------------------------------------------------- legacy 包名认领（#690）

def _legacy_owner_id(name: str) -> str:
    return f"dp_legacy_{name}"


def is_legacy_owner(name: str, entry: dict | None = None) -> bool:
    entry = entry if entry is not None else registry_entry(name)
    if not entry:
        return False
    owner = str(entry.get("owner_project_id") or "")
    if owner == _legacy_owner_id(name):
        return True
    legacy_owner = str(entry.get("legacy_owner_project_id") or "")
    return bool(legacy_owner and owner == legacy_owner and entry.get("legacy"))


def claimable_projects(name: str, *, owner_project_id: str | None = None) -> list[dict]:
    owner = owner_project_id if owner_project_id is not None else str((registry_entry(name) or {}).get("owner_project_id") or "")
    out: list[dict] = []
    for item in list_projects(include_archived=False):
        if item.get("archived"):
            continue
        pid = str(item.get("id") or "")
        if not pid or pid == owner or pid == _legacy_owner_id(name):
            continue
        if str(item.get("package_name") or "") != name:
            continue
        out.append({
            "id": pid,
            "name": item.get("name") or pid,
            "package_name": item.get("package_name"),
            "status": item.get("status"),
        })
    return out


def legacy_claim_state(name: str) -> dict:
    entry = registry_entry(name) or {}
    owner = str(entry.get("owner_project_id") or "")
    legacy = is_legacy_owner(name, entry)
    legacy_project_id = owner if legacy else (entry.get("legacy_owner_project_id") or None)
    return {
        "legacy_claim": legacy,
        "legacyClaim": legacy,
        "legacy_project_id": legacy_project_id,
        "owner_project_id": owner or None,
        "claimable_projects": claimable_projects(name, owner_project_id=owner) if legacy else [],
    }


def claim_package(name: str, *, target_project_id: str, actor: str) -> dict:
    """#690：ADMIN 一次性认领 legacy 合成项目占用的包名。"""
    entry = registry_entry(name)
    if entry is None:
        raise StoreError(404, f"包不存在：{name}", code="PACKAGE_NOT_FOUND")
    owner = str(entry.get("owner_project_id") or "")
    legacy_expected = _legacy_owner_id(name)
    if owner != legacy_expected:
        if owner == str(target_project_id or "").strip():
            raise StoreError(409, f"包名 {name} 已由项目 {owner} 拥有，不能重复认领（P0 不支持撤销或转交）", code="ALREADY_CLAIMED")
        raise StoreError(
            409,
            f"包名 {name} 当前 owner 是 {owner or '（空）'}，仅 legacy 合成项目（{legacy_expected}）可认领；P0 不提供转交",
            code="NOT_LEGACY_OWNER",
        )
    target = str(target_project_id or "").strip()
    if not target:
        raise StoreError(400, "target_project_id 必填", code="TARGET_REQUIRED")
    if target == legacy_expected:
        raise StoreError(400, "target_project_id 不能是 legacy 合成项目自身", code="INVALID_TARGET")
    try:
        target_dir, target_project = _load_project(target)
    except StoreError as exc:
        raise StoreError(400, f"目标项目不存在：{target}", code="TARGET_NOT_FOUND") from exc
    if target_project.get("archived"):
        raise StoreError(409, f"目标项目已归档：{target}", code="TARGET_ARCHIVED")
    if str(target_project.get("package_name") or "").strip() != name:
        raise StoreError(
            409,
            f"目标项目包名不一致：项目 {target_project.get('package_name')!r}，包名 {name!r}",
            code="PACKAGE_NAME_MISMATCH",
        )
    now = _now()
    data = _load_registry()
    stored_entry = data["packages"][name]
    stored_entry["legacy_owner_project_id"] = owner
    stored_entry["legacy_claim"] = False
    stored_entry["legacy_claimed_at"] = now
    stored_entry["legacy_claimed_by"] = actor
    stored_entry["owner_project_id"] = target
    # 旧合成项目的 legacy release 保留在合成项目历史中，不参与最新版本排序
    target_releases = []
    try:
        target_releases = list_releases(target)
    except StoreError:
        target_releases = []
    non_legacy = [
        str(rel.get("version")) for rel in target_releases
        if not str(rel.get("version") or "").startswith("legacy-") and not rel.get("legacy")
    ]
    legacy_versions: list[str] = []
    try:
        owner_releases = list_releases(owner)
    except StoreError:
        owner_releases = []
    for rel in owner_releases:
        version = str(rel.get("version") or "")
        if version and (version.startswith("legacy-") or rel.get("legacy")):
            legacy_versions.append(version)
    existing_releases = [str(v) for v in (stored_entry.get("releases") or [])]
    for version in existing_releases:
        if version.startswith("legacy-") and version not in legacy_versions:
            legacy_versions.append(version)
    if legacy_versions:
        stored_entry["legacy_releases"] = sorted(set((stored_entry.get("legacy_releases") or []) + legacy_versions))
    stored_entry["releases"] = [
        v for v in existing_releases if v not in legacy_versions
    ] + [v for v in non_legacy if v not in existing_releases]
    if str(stored_entry.get("latest_release") or "").startswith("legacy-"):
        stored_entry["latest_release"] = non_legacy[-1] if non_legacy else None
    if str(stored_entry.get("current_release") or "").startswith("legacy-"):
        stored_entry["current_release"] = non_legacy[-1] if non_legacy else None
    stored_entry["updated_at"] = now
    _save_registry(data)
    # 同步运行态 .installed 元数据里的 owner，包列表 / 详情刷新后立即指向真实项目。
    try:
        import importlib

        main_mod = importlib.import_module("api.main")
        meta_path = Path(main_mod.DOMAINS.settings.root) / ".installed" / f"{name}.json"
        installed_record = _read_json(meta_path, None)
        if isinstance(installed_record, dict):
            installed_record.update({
                "owner_project_id": target,
                "source": f"project:{target}",
                "source_kind": "managed",
                "updated_at": now,
            })
            _write_json(meta_path, installed_record)
    except Exception:  # noqa: BLE001 —— 运行态元数据同步失败不阻断认领结果
        pass
    target_project["claimed_from_project_id"] = owner
    target_project["legacy_claimed_at"] = now
    _save_project(target_dir, target_project)
    _timeline_append(target_dir, "package.claimed", actor=actor, detail={
        "package": name, "from_project_id": owner, "to_project_id": target,
    })
    record_audit({
        "action": "claim",
        "package": name,
        "name": name,
        "from_project_id": owner,
        "to_project_id": target,
        "actor": actor,
        "role": "admin",
        "result": "ok",
        "version": stored_entry.get("latest_release"),
    })
    return {
        "ok": True,
        "package": name,
        "from_project_id": owner,
        "to_project_id": target,
        "owner_project_id": target,
        "legacy_project_id": owner,
        "legacy_claim": False,
        "claimed_at": now,
    }


# ---------------------------------------------------------------- 项目 CRUD

def _normalize_brief(raw: dict | None) -> dict:
    incoming = raw if isinstance(raw, dict) else {}
    out = _default_brief()
    for key in _TRIMMED_KEYS:
        if key in incoming:
            value = incoming.get(key)
            out[key] = "" if value is None else str(value).strip()
    for key in _LIST_BRIEF_KEYS:
        if key not in incoming:
            continue
        value = incoming.get(key)
        if value is None:
            out[key] = []
        elif isinstance(value, str):
            out[key] = [line.strip() for line in value.splitlines() if line.strip()]
        elif isinstance(value, list):
            out[key] = [str(item).strip() for item in value if str(item).strip()]
        else:
            out[key] = [str(value)]
    if "materials" in incoming:
        out["materials"] = _normalize_materials_refs(incoming.get("materials"))
    if "materials_policy" in incoming:
        from domain_center import materials as project_materials

        out["materials_policy"] = project_materials.normalize_policy(incoming.get("materials_policy"))
    if "compliance_required" in incoming:
        value = incoming.get("compliance_required")
        out["compliance_required"] = value if isinstance(value, bool) else str(value).strip().lower() in {"1", "true", "yes", "on"}
    return out


def _normalize_brief_locks(value: Any) -> list[str]:
    """#708：brief_locks 只接受 7 个可回填字段名组成的数组（去重、保序）。"""
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        raw = list(value)
    else:
        raise StoreError(400, "brief_locks 必须是字段名数组")
    out: list[str] = []
    for item in raw:
        key = str(item or "").strip()
        if not key:
            continue
        if key not in _BACKFILL_KEY_SET:
            raise StoreError(400, f"brief_locks 不支持字段：{key}")
        if key not in out:
            out.append(key)
    return [key for key in BACKFILL_BRIEF_KEYS if key in out]


def _brief_material_ids(brief: dict) -> list[str]:
    out: list[str] = []
    for ref in brief.get("materials") or []:
        if isinstance(ref, dict):
            mid = str(ref.get("material_id") or ref.get("id") or "").strip()
        else:
            mid = str(ref).strip()
        if mid and mid not in out:
            out.append(mid)
    return out


def brief_locks(project_id: str) -> list[str]:
    """#708：读取项目当前锁定字段（供路由层 / MCP 共享）。"""
    _, project = _load_project(project_id)
    return list(project.get("brief_locks") or [])


def filter_locked_brief_patch(patch: dict, locks: list[str] | tuple[str, ...]) -> tuple[dict, list[str]]:
    """#708：从更新载荷剔除锁定字段；同时覆盖 `brief` 字典与顶层散键两条写入路径。"""
    locked = {str(item) for item in (locks or []) if str(item)}
    source = dict(patch) if isinstance(patch, dict) else {}
    out = dict(source)
    skipped: set[str] = set()
    brief = out.get("brief")
    if isinstance(brief, dict):
        filtered: dict = {}
        for key, value in brief.items():
            if key in locked:
                skipped.add(str(key))
                continue
            filtered[key] = value
        if filtered:
            out["brief"] = filtered
        else:
            out.pop("brief", None)
    for key in BACKFILL_BRIEF_KEYS:
        if key in out and key in locked:
            skipped.add(key)
            out.pop(key, None)
    ordered = [key for key in BACKFILL_BRIEF_KEYS if key in skipped]
    return out, ordered


def _project_dirs(directory: Path) -> None:
    for rel in (
        "input", "artifacts", "staging", "validation", "reviews",
        "releases", "install/records", "activate/records", "teams",
    ):
        (directory / rel).mkdir(parents=True, exist_ok=True)


def _normalize_package_name(value: Any) -> str | None:
    """#720：统一包名校验；空值返回 None，非法值 400 INVALID_PACKAGE_NAME。"""
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        return check_domain_name(text)
    except ConfigError as exc:
        raise StoreError(400, f"包名不合法：{exc}", code="INVALID_PACKAGE_NAME") from exc


def _project_package_locked(directory: Path, project: dict) -> bool:
    """#720：存在 release 或安装 / 激活记录时包名锁定。"""
    try:
        manifest = _load_releases_manifest(directory, str(project.get("package_name") or ""))
    except Exception:  # noqa: BLE001 —— 清单损坏不掩盖锁定判断
        manifest = {}
    if manifest.get("releases"):
        return True
    return bool(project.get("installed_version") or project.get("activated_version"))


def create_project(payload: dict, *, actor: str, source_ref: dict | None = None) -> dict:
    payload = payload if isinstance(payload, dict) else {}
    name = str(payload.get("name") or payload.get("project_name") or "").strip()
    if not name:
        raise StoreError(400, "项目名不能为空")
    if len(name) > 120:
        raise StoreError(400, "项目名过长（最多 120 字）")
    ref = dict(source_ref if source_ref is not None else (payload.get("source_ref") or {}))
    kind = str(ref.get("kind") or "managed").strip()
    if kind not in {"managed", "upload", "imported", "linked", "git"}:
        raise StoreError(400, f"不支持的来源类型：{kind}")
    if kind in {"linked", "git"}:
        # P1 来源登记：立刻做授权根 / URL 校验，通过后创建时生成只读快照。
        if kind == "linked":
            if not str(ref.get("path") or "").strip():
                raise StoreError(400, "linked 来源必须提供 path")
            ref["path"] = str(_check_linked_path(str(ref.get("path") or "")))
        if kind == "git":
            ref["url"] = _validate_git_url(str(ref.get("url") or ""))
            if not ref.get("url"):
                raise StoreError(400, "git 来源必须提供 url")
    origin = dict(payload.get("origin") or {})
    package_name = _normalize_package_name(payload.get("package_name"))
    project_id = f"proj_{uuid.uuid4().hex[:10]}"
    directory = projects_root() / project_id
    directory.mkdir(parents=True, exist_ok=False)
    _project_dirs(directory)
    brief = _normalize_brief(payload.get("brief") or {
        "goal": payload.get("goal") or "",
        "scope": payload.get("scope") or [],
        "non_goals": payload.get("non_goals") or [],
        "cqs": payload.get("cqs") or [],
        "terms": payload.get("terms") or [],
        "examples": payload.get("examples") or [],
        "rules_source": payload.get("rules_source") or "",
        "acceptance": payload.get("acceptance") or [],
    })
    now = _now()
    project = {
        "id": project_id,
        "name": name,
        "goal": brief.get("goal") or "",
        "dev_agent": str(payload.get("dev_agent") or "").strip(),
        "package_name": package_name,
        "source_ref": {
            "kind": kind,
            **{k: v for k, v in ref.items() if k != "kind"},
        },
        "origin": origin,
        "status": "brief_ready" if brief.get("goal") else "draft",
        "brief": brief,
        # #708：默认不锁定任何字段（7 项全部可回填）。
        "brief_locks": _normalize_brief_locks(payload.get("brief_locks")),
        "brief_sources": {},
        "brief_backfill": None,
        "review_feedback": None,
        "task_packet": None,
        "archived": False,
        "artifact_seq": 0,
        "current_artifact_seq": None,
        "approved_artifact_seq": None,
        "installed_version": None,
        "activated_version": None,
        "team_template": "light",
        "team_template_source": "recommended",
        "team_template_locked_at": None,
        "active_team_id": None,
        "created_at": now,
        "updated_at": now,
        "created_by": actor,
        "source": {
            "kind": kind,
            "path": ref.get("path"),
            "url": ref.get("url"),
            "commit": ref.get("commit"),
            "checksum": None,
            "last_sync_at": None,
            "last_error": None,
            "has_unsynced_changes": kind in {"linked", "git"},
        },
    }
    # #691：初始轻量 DeliveryTeam 记录（DomainProject 只存 active_team_id 指针与模板元数据）
    try:
        from domain_center import team as team_mod

        team_mod.ensure_team(directory, project, actor=actor, save=False)
    except Exception:  # noqa: BLE001 —— 团队初始化失败不阻断项目创建（GET /team 会补建）
        pass
    _write_json(directory / "project.json", project)
    _write_json(directory / "brief.json", brief)
    _write_json(directory / "task_packet.json", project["task_packet"])
    # #686：项目资料快照目录与初始 manifest（空清单也是合法状态）
    try:
        from domain_center import materials as project_materials

        project_materials.materials_root(directory).mkdir(parents=True, exist_ok=True)
        project_materials.sync_manifest(directory)
    except Exception:  # noqa: BLE001 —— 初始空目录失败不阻断项目创建
        pass
    if kind in {"linked", "git"}:
        # 登记时立即尝试生成只读快照；失败时项目仍可创建，错误落 source.last_error。
        try:
            sync_source(project_id, actor=actor, initial=True)
            project = _load_project(project_id)[1]
        except StoreError as exc:
            directory, project = _load_project(project_id)
            project["source"]["last_error"] = exc.detail
            _save_project(directory, project)
    _timeline_append(directory, "project.created", actor=actor, detail={"name": name, "source_kind": kind})
    record_audit({
        "action": "project.created", "project_id": project_id, "actor": actor,
        "package": project.get("package_name"), "result": "ok",
    })
    return project


def list_projects(*, include_archived: bool = True) -> list[dict]:
    root = projects_root()
    out: list[dict] = []
    for entry in sorted(root.iterdir()):
        if not entry.is_dir() or not (entry / "project.json").is_file():
            continue
        project = _read_json(entry / "project.json", None)
        if not isinstance(project, dict):
            continue
        if not include_archived and project.get("archived"):
            continue
        out.append(_project_summary(entry, project))
    out.sort(key=lambda item: str(item.get("updated_at") or ""), reverse=True)
    return out


def project_development_snapshot() -> dict:
    """#725：名册 / 岗位页 / MCP 配置页共用的项目开发只读聚合。

    只读 project.json、teams/<active_team_id>.json、artifacts/、timeline.jsonl；
    不调用 ensure_team / team_view，不补建团队文件，不读写任何文件内容。
    任何读取异常整体降级为 unavailable=true，名册其余部分不受影响。
    """
    from domain_center import team as team_mod

    degraded = {
        "unavailable": True,
        "role_labels": {},
        "projects": 0,
        "active": 0,
        "agents": 0,
        "submissions": 0,
        "recent_at": None,
        "items": [],
    }
    try:
        role_labels = dict(team_mod.ROLE_LABELS)
        template_labels = dict(team_mod.TEMPLATE_LABELS)
        root = projects_root()
        items: list[dict] = []
        total_projects = 0
        active_count = 0
        total_agents = 0
        total_submissions = 0
        all_activities: list[str] = []
        for entry in sorted(root.iterdir()):
            if not entry.is_dir() or not (entry / "project.json").is_file():
                continue
            project = _read_json(entry / "project.json", None)
            if not isinstance(project, dict) or project.get("archived"):
                continue
            total_projects += 1
            pid = str(project.get("id") or entry.name)
            status = str(project.get("status") or "draft")
            is_active = status not in {"installed", "active"}
            if is_active:
                active_count += 1
            team_file = None
            team_id = str(project.get("active_team_id") or "")
            if team_id:
                candidate = entry / "teams" / f"{team_id}.json"
                if candidate.is_file():
                    loaded = _read_json(candidate, None)
                    if isinstance(loaded, dict):
                        team_file = loaded
            team = team_file or {}
            roles_raw = team.get("roles") if isinstance(team.get("roles"), list) else []
            roles: list[str] = []
            agent_roles: dict[str, list[str]] = {}
            agent_order: list[str] = []
            agent_ids: set[str] = set()
            for role in roles_raw:
                if not isinstance(role, dict):
                    continue
                role_key = str(role.get("role") or role.get("key") or "").strip()
                if role_key and role_key not in roles:
                    roles.append(role_key)
                aid = str(role.get("agent_id") or "").strip()
                if not aid:
                    continue
                agent_ids.add(aid)
                if aid not in agent_roles:
                    agent_roles[aid] = []
                    agent_order.append(aid)
                if role_key and role_key not in agent_roles[aid]:
                    agent_roles[aid].append(role_key)
            team_agents = [
                {"agent_id": aid, "roles": agent_roles[aid]} for aid in agent_order
            ]
            agents_count = len(team_agents)
            roles_merged = bool(roles) and len(agent_ids) == 1
            tokens = team.get("tokens") if isinstance(team.get("tokens"), list) else []
            tokens_issued = len(tokens)

            artifacts: list[tuple[str, int, dict]] = []
            artifacts_dir = entry / "artifacts"
            if artifacts_dir.is_dir():
                for sub in artifacts_dir.iterdir():
                    if not sub.is_dir() or not sub.name.isdigit():
                        continue
                    manifest = _read_json(sub / "manifest.json", None)
                    if isinstance(manifest, dict):
                        artifacts.append((
                            str(manifest.get("submitted_at") or ""),
                            int(manifest.get("artifact_seq") or sub.name),
                            manifest,
                        ))
            artifacts.sort(key=lambda item: (item[0], item[1]))
            submissions = len(artifacts)
            latest_artifact = artifacts[-1][2] if artifacts else None
            last_submission_at = str(latest_artifact.get("submitted_at") or "") if latest_artifact else None
            submitter = str(latest_artifact.get("submitted_by") or "") if latest_artifact else ""
            submitter_bound = False
            if team and tokens and submitter:
                match = re.match(r"^team:([^:]+):(.+)$", submitter)
                if match and (not team.get("team_id") or str(team.get("team_id")) == match.group(1)):
                    submitter_bound = True

            last_validation = None
            timeline = _read_timeline(entry, limit=2000)
            for event in timeline:
                if not isinstance(event, dict):
                    continue
                if str(event.get("action") or "") == "artifact.validated":
                    errors = event.get("errors") if isinstance(event.get("errors"), list) else []
                    message = str(errors[0]) if errors else None
                    seq_val = event.get("artifact_seq")
                    try:
                        seq_int = int(seq_val) if seq_val is not None else None
                    except (TypeError, ValueError):
                        seq_int = None
                    last_validation = {
                        "at": event.get("ts"),
                        "result": event.get("result"),
                        "artifact_seq": seq_int,
                        "message": message,
                    }
                    break
            activity_candidates = [
                str(event.get("ts") or "") for event in timeline if isinstance(event, dict) and event.get("ts")
            ]
            if last_submission_at:
                activity_candidates.append(last_submission_at)
            last_activity = max(activity_candidates) if activity_candidates else None
            if last_activity:
                all_activities.append(last_activity)
            template = str(project.get("team_template") or team.get("team_template") or "light")
            item = {
                "id": pid,
                "name": str(project.get("name") or ""),
                "package_name": project.get("package_name"),
                "status": status,
                "team_template": template,
                "team_template_label": template_labels.get(template, template),
                "agents": agents_count,
                "roles": roles,
                "roles_merged": roles_merged,
                "team_agents": team_agents,
                "tokens_issued": tokens_issued,
                "submissions": submissions,
                "last_submission_at": last_submission_at,
                "submitter": submitter or None,
                "submitter_bound": submitter_bound,
                "last_validation": last_validation,
                "last_activity": last_activity,
            }
            total_agents += agents_count
            total_submissions += submissions
            items.append(item)
        items.sort(key=lambda item: (
            0 if str(item.get("status") or "") not in {"installed", "active"} else 1,
            _desc_key(item.get("last_activity")),
            str(item.get("name") or ""),
        ))
        return {
            "unavailable": False,
            "role_labels": role_labels,
            "projects": total_projects,
            "active": active_count,
            "agents": total_agents,
            "submissions": total_submissions,
            "recent_at": max(all_activities) if all_activities else None,
            "items": items[:20],
        }
    except Exception:  # noqa: BLE001 —— 只读投影失败整体降级，不影响名册其余部分
        return degraded


def _desc_key(value: Any) -> tuple[int, str]:
    """倒序字符串键（None / 空串排最后），用于只读聚合的稳定排序。"""
    text = str(value or "")
    if not text:
        return (1, "")
    return (0, "".join(chr(0x10FFFF - ord(ch)) for ch in text))


def _project_summary(directory: Path, project: dict) -> dict:
    status = project.get("status") or "draft"
    pending = status in {"submitted", "validating", "needs_fix", "ready_for_review", "approved"}
    summary = {
        "id": project.get("id"),
        "name": project.get("name"),
        "status": status,
        "archived": bool(project.get("archived")),
        "dev_agent": project.get("dev_agent") or "",
        "package_name": project.get("package_name"),
        "source_kind": (project.get("source_ref") or {}).get("kind") or "managed",
        "origin": project.get("origin") or {},
        "updated_at": project.get("updated_at"),
        "created_at": project.get("created_at"),
        "pending_human": pending,
        "artifact_seq": project.get("artifact_seq") or 0,
        "current_artifact_seq": project.get("current_artifact_seq"),
        "approved_artifact_seq": project.get("approved_artifact_seq"),
        "installed_version": project.get("installed_version"),
        "activated_version": project.get("activated_version"),
        "team_template": project.get("team_template") or "light",
        "goal": (project.get("brief") or {}).get("goal") or project.get("goal") or "",
        "last_activity": (_read_timeline(directory, limit=1) or [{}])[0].get("ts") if (directory / "timeline.jsonl").is_file() else project.get("updated_at"),
    }
    return summary


def get_project(project_id: str) -> dict:
    directory, project = _load_project(project_id)
    return _project_detail(directory, project)


def _project_detail(directory: Path, project: dict) -> dict:
    pid = project["id"]
    artifacts = list_artifacts(pid)
    reviews: list[dict] = []
    review_dir = directory / "reviews"
    if review_dir.is_dir():
        for path in sorted(review_dir.glob("*.json")):
            item = _read_json(path, None)
            if isinstance(item, dict):
                reviews.append(item)
    reviews.sort(key=lambda item: str(item.get("created_at") or ""), reverse=True)
    validation = _read_validation(directory, project.get("current_artifact_seq"))
    release_entries = list_releases(pid)
    records = list_install_records(pid)
    activate_records = list_activate_records(pid)
    tokens = auth.list_agent_tokens(project_id=pid)
    source_view = _source_view(directory, project)
    try:
        from domain_center import materials as project_materials

        materials_view = project_materials.list_project_materials(directory)
        materials_view["manifest"] = project_materials.read_manifest(directory)
    except Exception as exc:  # noqa: BLE001 —— 资料台账损坏不应拖垮项目详情
        materials_view = {
            "project_id": pid, "count": 0, "materials": [], "materials_id": None,
            "error": str(exc),
        }
    return {
        **project,
        "artifacts": artifacts,
        "validation": validation,
        "reviews": reviews,
        "releases": release_entries,
        "timeline": _read_timeline(directory),
        "install_records": records,
        "activate_records": activate_records,
        "tokens": tokens,
        "source": source_view,
        "materials": materials_view,
    }


def update_project(
    project_id: str,
    patch: dict,
    *,
    actor: str,
    actor_role: str = "admin",
    material_ids: list[str] | None = None,
    backfill_result: dict | None = None,
) -> dict:
    directory, project = _load_project(project_id)
    if project.get("archived") and patch.get("archived") is not False:
        raise StoreError(409, "已归档项目不可修改")
    patch = patch if isinstance(patch, dict) else {}
    old_brief = dict(project.get("brief") or _default_brief())
    package_lock_error: StoreError | None = None
    package_changed = False
    if "package_name" in patch:
        normalized_package = _normalize_package_name(patch.get("package_name"))
        if normalized_package is not None:
            old_package = str(project.get("package_name") or "").strip()
            if normalized_package != old_package:
                if _project_package_locked(directory, project):
                    package_lock_error = StoreError(
                        409,
                        "包名已锁定：项目已有发布或安装记录，版本清单与安装登记按包名落盘，改后历史版本会读不到",
                        code="PACKAGE_NAME_LOCKED",
                    )
                else:
                    project["package_name"] = normalized_package
                    package_changed = True
    # 仅提交包名时：非法/锁定直接报错；未变化（或空值）不写盘、不追加时间线。
    if set(patch.keys()) == {"package_name"}:
        if package_lock_error is not None:
            raise package_lock_error
        if not package_changed:
            return get_project(project_id)
    lock_before = list(project.get("brief_locks") or [])
    lock_changed = False
    if "brief_locks" in patch:
        lock_after = _normalize_brief_locks(patch.get("brief_locks"))
        project["brief_locks"] = lock_after
        lock_changed = True
    if "name" in patch and str(patch.get("name") or "").strip():
        project["name"] = str(patch["name"]).strip()[:120]
    if "dev_agent" in patch:
        project["dev_agent"] = str(patch.get("dev_agent") or "").strip()
    if "goal" in patch:
        project.setdefault("brief", _default_brief())["goal"] = str(patch.get("goal") or "").strip()
        project["goal"] = project["brief"]["goal"]
    if "brief" in patch and isinstance(patch.get("brief"), dict):
        merged = dict(project.get("brief") or _default_brief())
        merged.update(patch["brief"])
        project["brief"] = _normalize_brief(merged)
        project["goal"] = project["brief"].get("goal") or project.get("goal") or ""
    elif any(key in patch for key in (*_LIST_BRIEF_KEYS, *_TRIMMED_KEYS, *_BRIEF_EXTRA_KEYS)):
        incoming = {key: patch[key] for key in (*_LIST_BRIEF_KEYS, *_TRIMMED_KEYS, *_BRIEF_EXTRA_KEYS) if key in patch}
        project["brief"] = _normalize_brief({**(project.get("brief") or {}), **incoming})
        project["goal"] = project["brief"].get("goal") or project.get("goal") or ""
    new_brief = project.get("brief") or _default_brief()
    # #708：只有值真正变化的可回填字段才更新来源；人保存未改动的智能体回填值不会覆盖来源标记。
    changed_backfill = [
        key for key in BACKFILL_BRIEF_KEYS
        if old_brief.get(key) != new_brief.get(key)
    ]
    if changed_backfill:
        now = _now()
        sources = dict(project.get("brief_sources") or {})
        ref_ids = list(material_ids) if material_ids is not None else _brief_material_ids(new_brief)
        for key in changed_backfill:
            if actor_role == "agent":
                sources[key] = {
                    "kind": "agent",
                    "actor": actor,
                    "at": now,
                    "material_ids": ref_ids,
                }
            else:
                sources[key] = {"kind": "human", "actor": actor, "at": now}
        project["brief_sources"] = sources
    if backfill_result is not None:
        project["brief_backfill"] = {
            "applied": list(backfill_result.get("applied") or []),
            "skipped": list(backfill_result.get("skipped") or []),
            "at": _now(),
            "actor": actor,
        }
    if project.get("status") == "draft" and (project.get("brief") or {}).get("goal"):
        project["status"] = "brief_ready"
    _write_json(directory / "brief.json", project.get("brief") or DEFAULT_BRIEF)
    _save_project(directory, project)
    if lock_changed:
        _timeline_append(directory, "brief.lock_changed", actor=actor, detail={
            "before": lock_before,
            "after": list(project.get("brief_locks") or []),
        })
    if backfill_result is not None:
        _timeline_append(directory, "brief.backfilled", actor=actor, detail={
            "applied": list(backfill_result.get("applied") or []),
            "skipped": list(backfill_result.get("skipped") or []),
        })
    _timeline_append(directory, "project.updated", actor=actor, detail={"fields": sorted(patch.keys())})
    record_audit({"action": "project.updated", "project_id": project_id, "actor": actor, "package": project.get("package_name")})
    if package_lock_error is not None:
        raise package_lock_error
    return get_project(project_id)


def update_agent_brief(
    project_id: str,
    updates: dict,
    *,
    actor: str,
    material_ids: list[str] | None = None,
) -> dict:
    """#708：MCP 回填 7 项说明字段；按 brief_locks 过滤并返回 applied / skipped。"""
    directory, project = _load_project(project_id)
    if project.get("archived"):
        raise StoreError(409, "已归档项目不可修改")
    raw = updates if isinstance(updates, dict) else {}
    unknown = sorted(key for key in raw if key not in _BACKFILL_KEY_SET)
    if unknown:
        raise StoreError(400, f"只允许回填 7 项说明字段，不支持：{', '.join(unknown)}")
    locks = list(project.get("brief_locks") or [])
    filtered, skipped = filter_locked_brief_patch(raw, locks)
    applied = [key for key in BACKFILL_BRIEF_KEYS if key in filtered]
    if filtered:
        detail = update_project(
            project_id,
            filtered,
            actor=actor,
            actor_role="agent",
            material_ids=material_ids,
            backfill_result={"applied": applied, "skipped": skipped},
        )
    else:
        now = _now()
        project["brief_backfill"] = {
            "applied": [],
            "skipped": skipped,
            "at": now,
            "actor": actor,
        }
        _save_project(directory, project)
        _timeline_append(directory, "brief.backfilled", actor=actor, detail={
            "applied": [],
            "skipped": skipped,
        })
        detail = get_project(project_id)
    return {
        "applied": applied,
        "skipped": skipped,
        "brief": detail.get("brief") or {},
        "brief_locks": detail.get("brief_locks") or [],
        "brief_sources": detail.get("brief_sources") or {},
        "brief_backfill": detail.get("brief_backfill"),
    }


_PLAN_ALLOWED_STATUSES = {"draft", "brief_ready", "planned"}
_PLAN_FEEDBACK_STATUSES = {"needs_fix", "rejected"}
_PLAN_STATUS_LABELS = {
    "draft": "草稿",
    "brief_ready": "目标已填写",
    "planned": "已规划",
    "building": "开发中",
    "submitted": "已提交产物",
    "validating": "校验中",
    "needs_fix": "待修复",
    "ready_for_review": "待审核",
    "approved": "已批准",
    "installed": "已安装",
    "active": "已激活",
    "rejected": "已拒绝",
    "rolled_back": "已回滚",
    "archived": "已归档",
}


def _plan_state_conflict(status: str) -> StoreError:
    label = _PLAN_STATUS_LABELS.get(status, status or "未知")
    return StoreError(
        409,
        f"当前项目状态为「{label}」（{status or 'unknown'}），不能重生成任务包；"
        "如需下一轮请创建新项目或先退回。",
        code="TASK_PACKET_STATE_CONFLICT",
    )


def plan_project(project_id: str, payload: dict | None, *, actor: str) -> dict:
    directory, project = _load_project(project_id)
    payload = payload if isinstance(payload, dict) else {}
    # #747：状态守卫必须先于任何字段修改；不允许把已提交 / 已批准 / 已激活项目
    # 静默回退成 planned，也不允许覆盖其任务包。
    current_status = str(project.get("status") or "draft")
    has_feedback = bool(project.get("review_feedback"))
    if current_status in _PLAN_FEEDBACK_STATUSES:
        if not has_feedback:
            raise _plan_state_conflict(current_status)
    elif current_status not in _PLAN_ALLOWED_STATUSES:
        raise _plan_state_conflict(current_status)
    from_status = current_status
    reason = str(payload.get("reason") or "").strip() or (
        "按上一轮反馈重新生成任务包" if has_feedback else "生成任务包"
    )
    if payload.get("brief") and isinstance(payload.get("brief"), dict):
        project["brief"] = _normalize_brief({**(project.get("brief") or {}), **payload["brief"]})
        project["goal"] = project["brief"].get("goal") or ""
    elif any(key in payload for key in (*_TRIMMED_KEYS, *_LIST_BRIEF_KEYS, *_BRIEF_EXTRA_KEYS)):
        incoming = {key: payload[key] for key in (*_TRIMMED_KEYS, *_LIST_BRIEF_KEYS, *_BRIEF_EXTRA_KEYS) if key in payload}
        project["brief"] = _normalize_brief({**(project.get("brief") or {}), **incoming})
        project["goal"] = project["brief"].get("goal") or ""
    if payload.get("dev_agent"):
        project["dev_agent"] = str(payload["dev_agent"]).strip()
    if "package_name" in payload:
        normalized_package = _normalize_package_name(payload.get("package_name"))
        if normalized_package is not None:
            project["package_name"] = normalized_package
    brief = project.get("brief") or _default_brief()
    from domain_center import authoring, materials as project_materials

    materials_view = project_materials.list_project_materials(directory)
    packet = authoring.build_task_packet(
        project,
        brief,
        materials_view.get("materials") or [],
        feedback=project.get("review_feedback"),
    )
    project["task_packet"] = packet
    project["status"] = "planned"
    _write_json(directory / "brief.json", brief)
    _write_json(directory / "task_packet.json", packet)
    _save_project(directory, project)
    _timeline_append(directory, "project.planned", actor=actor, detail={
        "package_name": project.get("package_name"),
        "from_status": from_status,
        "reason": reason,
    })
    record_audit({"action": "project.planned", "project_id": project_id, "actor": actor, "package": project.get("package_name")})
    return get_project(project_id)


def archive_project(project_id: str, *, actor: str) -> dict:
    directory, project = _load_project(project_id)
    project["archived"] = True
    project["archived_at"] = _now()
    project["status"] = "archived"
    _save_project(directory, project)
    _timeline_append(directory, "project.archived", actor=actor)
    record_audit({"action": "project.archived", "project_id": project_id, "actor": actor, "package": project.get("package_name")})
    return get_project(project_id)


def delete_project(project_id: str, *, actor: str) -> dict:
    directory, project = _load_project(project_id)
    package_name = project.get("package_name")
    # 仅未安装项目允许删除：registry 里 installed_release 为空且没有成功安装记录。
    if package_name:
        entry = registry_entry(package_name)
        if entry and entry.get("installed_release"):
            raise StoreError(409, f"项目已安装为领域包 {package_name!r}，请先卸载后再删除", code="PROJECT_INSTALLED")
    records = list_install_records(project_id)
    if any(item.get("result") == "success" and item.get("action") in {"install", "update", "rollback"} for item in records):
        if package_name:
            entry = registry_entry(package_name)
            if entry and entry.get("installed_release"):
                raise StoreError(409, f"项目已安装为领域包 {package_name!r}，请先卸载后再删除", code="PROJECT_INSTALLED")
    for token in auth.list_agent_tokens(project_id=project_id):
        if token.get("active"):
            try:
                auth.revoke_agent_token(str(token["token_id"]))
            except KeyError:
                pass
    shutil.rmtree(directory, ignore_errors=True)
    record_audit({"action": "project.deleted", "project_id": project_id, "actor": actor, "package": package_name})
    return {"ok": True, "deleted": project_id}


def from_imported(workspace_id: str, *, actor: str) -> dict:
    from api import workspaces

    meta = workspaces.read_meta(workspace_id)
    if meta is None:
        raise StoreError(404, "工作区不存在", code="WORKSPACE_NOT_FOUND")
    source_file = workspaces.source_path(workspace_id)
    if not source_file.is_file():
        raise StoreError(400, "工作区源文件不存在（可能只删了本体源文件）", code="WORKSPACE_SOURCE_MISSING")
    name = f"{meta.get('display_name') or workspace_id} 领域包"
    project = create_project(
        {
            "name": name,
            "dev_agent": "",
            "brief": {"goal": f"从导入本体 {meta.get('original_filename') or workspace_id} 起步创建领域包"},
        },
        actor=actor,
        source_ref={
            "kind": "managed",
            "origin_kind": "imported",
            "imported_workspace_id": workspace_id,
        },
    )
    directory = _project_dir(project["id"])
    seed = directory / "input" / "seed.owl"
    shutil.copy2(source_file, seed)
    directory2, current = _load_project(project["id"])
    current["origin"] = {
        **(current.get("origin") or {}),
        "imported_workspace_id": workspace_id,
        "original_filename": meta.get("original_filename"),
    }
    current["input_files"] = ["input/seed.owl"]
    _save_project(directory2, current)
    _timeline_append(directory2, "project.from_imported", actor=actor, detail={"workspace_id": workspace_id})
    record_audit({"action": "project.from_imported", "project_id": project["id"], "actor": actor, "result": "ok"})
    return get_project(project["id"])


# ---------------------------------------------------------------- zip / 校验工具

def _zip_directory(src_dir: Path, zip_path: Path) -> None:
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    files = sorted(
        path for path in src_dir.rglob("*")
        if path.is_file() and "__pycache__" not in path.parts and ".git" not in path.parts
        and path.suffix not in {".pyc", ".pyo"}
    )
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in files:
            zf.write(path, path.relative_to(src_dir).as_posix())


def _safe_extract_zip(zip_path: Path, dest: Path) -> Path:
    """安全解压（拒绝路径穿越 / 符号链接 / 超限）并定位包根目录。"""
    try:
        zf = zipfile.ZipFile(zip_path)
    except (OSError, zipfile.BadZipFile) as exc:
        raise StoreError(400, f"不是合法 zip：{exc}", code="INVALID_ARTIFACT") from exc
    with zf:
        infos = zf.infolist()
        total = sum(info.file_size for info in infos)
        if total > _MAX_UNCOMPRESSED:
            raise StoreError(400, "zip 解压后过大，拒绝处理", code="ARTIFACT_TOO_LARGE")
        dest_resolved = dest.resolve()
        for info in infos:
            name = info.filename.replace("\\", "/")
            if name.startswith("/") or name.startswith("~") or ":" in name.split("/")[0]:
                raise StoreError(400, f"zip 中包含非法路径：{info.filename}", code="UNSAFE_ARTIFACT")
            parts = [part for part in name.split("/") if part not in ("", ".")]
            if any(part == ".." for part in parts):
                raise StoreError(400, f"zip 中包含路径穿越：{info.filename}", code="UNSAFE_ARTIFACT")
            # 符号链接（Unix mode 0120000）拒绝
            mode = (info.external_attr >> 16) & 0o170000
            if mode == 0o120000:
                raise StoreError(400, f"zip 中包含符号链接：{info.filename}", code="UNSAFE_ARTIFACT")
            if not parts:
                continue
            target = (dest / Path(*parts)).resolve()
            try:
                target.relative_to(dest_resolved)
            except ValueError as exc:
                raise StoreError(400, f"zip 中包含越界路径：{info.filename}", code="UNSAFE_ARTIFACT") from exc
            if info.is_dir() or name.endswith("/"):
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info) as src, target.open("wb") as out:
                shutil.copyfileobj(src, out)
    # 常见打包习惯：zip 里套一层顶级目录。单目录且顶层没有 __init__.py 时下沉。
    entries = [path for path in dest.iterdir() if path.name != "__MACOSX"]
    if len(entries) == 1 and entries[0].is_dir() and not (dest / "__init__.py").is_file():
        return entries[0]
    return dest


def _checksum_tree(root: Path) -> str:
    from domains.registry import package_content_hash

    return package_content_hash(root)


def _artifact_manifest_path(directory: Path, seq: int) -> Path:
    return directory / "artifacts" / str(seq) / "manifest.json"


def _read_artifact(directory: Path, seq: int) -> tuple[dict, Path]:
    manifest = _read_json(_artifact_manifest_path(directory, seq), None)
    if not isinstance(manifest, dict):
        raise StoreError(404, f"产物不存在：{seq}", code="ARTIFACT_NOT_FOUND")
    zip_path = directory / "artifacts" / str(seq) / "package.zip"
    if not zip_path.is_file():
        raise StoreError(404, f"产物包体不存在：{seq}", code="ARTIFACT_NOT_FOUND")
    return manifest, zip_path


def list_artifacts(project_id: str) -> list[dict]:
    directory, _ = _load_project(project_id)
    out: list[dict] = []
    artifacts_dir = directory / "artifacts"
    if not artifacts_dir.is_dir():
        return out
    for sub in sorted(artifacts_dir.iterdir(), key=lambda p: int(p.name) if p.name.isdigit() else 0):
        if not sub.is_dir() or not sub.name.isdigit():
            continue
        manifest = _read_json(sub / "manifest.json", None)
        if isinstance(manifest, dict):
            manifest = {k: v for k, v in manifest.items() if k not in {"storage_path", "package_path"}}
            out.append(manifest)
    return out


def submit_artifact(
    project_id: str,
    *,
    filename: str,
    data: bytes,
    idempotency_key: str | None,
    actor: str,
    source: str = "upload",
    evidence: Any = None,
    content_origin: str = "agent_dev",
) -> dict:
    origin = _normalize_content_origin(content_origin)
    directory, project = _load_project(project_id)
    if project.get("archived"):
        raise StoreError(409, "已归档项目不可提交产物")
    key = str(idempotency_key or "").strip()
    if key:
        existing = _find_artifact_by_key(directory, key)
        if existing is not None:
            return {**existing, "idempotent_replay": True}
    if not data:
        raise StoreError(400, "上传的 zip 为空")
    if len(data) > _MAX_ZIP_BYTES:
        raise StoreError(400, "zip 超过 50MB 上限")
    from domain_center import materials as project_materials
    from materials.store import MaterialError

    try:
        evidence_items = project_materials.validate_evidence(
            directory, evidence, brief=project.get("brief") or {}, require_for_approve=False,
        )
    except MaterialError as exc:
        raise StoreError(400, str(exc), code=exc.code) from exc
    seq = int(project.get("artifact_seq") or 0) + 1
    artifact_dir = directory / "artifacts" / str(seq)
    artifact_dir.mkdir(parents=True, exist_ok=True)
    zip_path = artifact_dir / "package.zip"
    zip_path.write_bytes(data)
    try:
        with tempfile.TemporaryDirectory(prefix="oa-artifact-") as tmp:
            extracted = _safe_extract_zip(zip_path, Path(tmp) / "extract")
            # #686：项目有资料快照时打入 package.zip（materials/ + materials_manifest.json）
            injected = project_materials.inject_project_materials(directory, extracted)
            if injected.get("injected"):
                _zip_directory(extracted, zip_path)
                final_bytes = zip_path.read_bytes()
            else:
                final_bytes = data
            checksum = _checksum_tree(extracted)
            materials_id = injected.get("materials_id")
            if not materials_id and (extracted / "materials").is_dir():
                from materials import store as material_store

                materials_id = material_store.materials_fingerprint(extracted)
    except StoreError:
        shutil.rmtree(artifact_dir, ignore_errors=True)
        raise
    except OSError as exc:
        shutil.rmtree(artifact_dir, ignore_errors=True)
        raise StoreError(400, f"产物处理失败：{exc}", code="INVALID_ARTIFACT") from exc
    sha256 = hashlib.sha256(final_bytes).hexdigest()
    manifest = {
        "artifact_seq": seq,
        "filename": str(filename or f"artifact-{seq}.zip")[:200],
        "size": len(final_bytes),
        "sha256": sha256,
        "checksum": checksum,
        "content_id": f"sha256:{checksum}",
        "materials_id": materials_id,
        "idempotency_key": key or None,
        "submitted_by": actor,
        "submitted_at": _now(),
        "source": source,
        "content_origin": origin,
        "content_origin_label": CONTENT_ORIGIN_LABELS[origin],
        "evidence": evidence_items,
    }
    _write_json(artifact_dir / "manifest.json", manifest)
    (artifact_dir / "evidence").mkdir(exist_ok=True)
    if evidence_items:
        _write_json(artifact_dir / "evidence" / "evidence.json", evidence_items)
    project["artifact_seq"] = seq
    project["current_artifact_seq"] = seq
    project["approved_artifact_seq"] = None
    project["status"] = "submitted"
    _save_project(directory, project)
    _timeline_append(directory, "artifact.submitted", actor=actor, detail={
        "artifact_seq": seq, "filename": manifest["filename"], "checksum": checksum,
        "materials_id": materials_id, "evidence": len(evidence_items),
    })
    record_audit({
        "action": "artifact.submitted", "project_id": project_id, "actor": actor,
        "artifact_seq": seq, "checksum": checksum, "package": project.get("package_name"),
        "result": "ok",
    })
    return manifest

def submit_training_export(project_id: str, *, actor: str) -> dict:
    """#727：把训练后的源码（或运行副本）打成训练固化产物，仍走同一审核闸门。"""
    directory, project = _load_project(project_id)
    warnings: list[str] = []
    fallback_runtime = False
    package_name = str(project.get("package_name") or "").strip()
    try:
        if project.get("archived"):
            raise StoreError(409, "已归档项目不可生成训练固化产物")
        if not package_name:
            raise StoreError(400, "项目缺少包名，无法生成训练固化产物", code="PACKAGE_NAME_REQUIRED")
        source_ref = project.get("source_ref") or {}
        kind = str(source_ref.get("kind") or "").strip()
        if kind == "linked" and source_ref.get("path"):
            source_dir = Path(str(source_ref["path"])).expanduser()
            if not source_dir.is_dir():
                raise StoreError(400, f"来源目录不存在：{source_dir}", code="SOURCE_UNREACHABLE")
        else:
            fallback_runtime = True
            import importlib

            main_mod = importlib.import_module("api.main")
            source_dir = Path(main_mod.DOMAINS.settings.root).expanduser() / package_name
            if not source_dir.is_dir():
                raise StoreError(
                    400,
                    f"无法取源：没有可用的本地源码目录（{source_dir}）；请先登记 linked 来源或安装该领域包",
                    code="SOURCE_UNAVAILABLE",
                )
        from domains import fixation
        from domains.installer import check_rules_manifest, validate_package

        pending = [
            item for item in fixation.list_candidates(status="pending")
            if str(item.get("source_domain") or "") == package_name
        ]
        if pending:
            ids = ", ".join(str(item.get("id") or "") for item in pending if item.get("id"))
            raise StoreError(
                409,
                f"训练成果还有待确认候选：{ids}；请先批准或拒绝后再生成训练固化产物",
                code="PENDING_CANDIDATES",
            )
        from domain_center import materials as project_materials
        from materials import store as material_store

        project_manifest = project_materials.read_manifest(directory)
        project_materials_id = project_manifest.get("materials_id")
        package_materials_id = material_store.materials_fingerprint(source_dir)
        if project_materials_id != package_materials_id:
            warnings.append(
                f"项目资料快照 materials_id（{project_materials_id or '无'}）与源码包 materials/（{package_materials_id or '无'}）不一致；"
                "提交时按项目资料快照重新注入"
            )
        with tempfile.TemporaryDirectory(prefix="oa-training-export-") as tmp:
            tmp_root = Path(tmp)
            tmp_zip = tmp_root / "training-export.zip"
            _zip_directory(source_dir, tmp_zip)
            raw = tmp_zip.read_bytes()
            errors: list[str] = []
            try:
                extracted = _safe_extract_zip(tmp_zip, tmp_root / "extract")
                project_materials.inject_project_materials(directory, extracted)
                try:
                    info = validate_package(extracted, expect_name=package_name)
                    declared = str(info.get("name") or package_name)
                    try:
                        check_domain_name(declared)
                    except Exception as exc:  # noqa: BLE001
                        errors.append(f"包名不合法：{exc}")
                except Exception as exc:  # noqa: BLE001
                    errors.append(str(exc))
                rules = check_rules_manifest(extracted)
                if not rules.get("ok"):
                    detail = rules.get("error") or "；".join(
                        f"{d.get('rule') or '-'}: {d.get('detail')}" for d in (rules.get("diffs") or [])
                    ) or "规则清单与规则文件不一致"
                    errors.append(f"规则清单不一致：{detail}")
                mat_result = project_materials.validate_package_materials(extracted)
                if not mat_result.get("ok") or mat_result.get("errors"):
                    errors.extend(str(item) for item in (mat_result.get("errors") or []))
            except StoreError as exc:
                errors.append(exc.detail)
            if errors:
                raise StoreError(
                    400,
                    "训练固化产物契约校验未通过：" + "；".join(errors),
                    code="VALIDATION_FAILED",
                )
    except StoreError as exc:
        record_audit({
            "action": "artifact.training_export", "project_id": project_id, "actor": actor,
            "package": package_name or project.get("package_name"), "result": "failed",
            "error": exc.detail, "code": exc.code,
            "fallback_runtime": fallback_runtime, "warnings": list(warnings),
        })
        raise
    try:
        artifact = submit_artifact(
            project_id,
            filename=f"{package_name}.zip",
            data=raw,
            idempotency_key=None,
            actor=actor,
            source="admin_export",
            content_origin="training_export",
        )
    except StoreError as exc:
        record_audit({
            "action": "artifact.training_export", "project_id": project_id, "actor": actor,
            "package": package_name, "result": "failed",
            "error": exc.detail, "code": exc.code,
            "fallback_runtime": fallback_runtime, "warnings": list(warnings),
        })
        raise
    result = {**artifact, "fallback_runtime": fallback_runtime, "warnings": list(warnings), "project_id": project_id}
    record_audit({
        "action": "artifact.training_export", "project_id": project_id, "actor": actor,
        "package": package_name, "artifact_seq": artifact.get("artifact_seq"),
        "checksum": artifact.get("checksum"), "content_origin": "training_export",
        "fallback_runtime": fallback_runtime, "warnings": list(warnings), "result": "ok",
    })
    return result


def _find_artifact_by_key(directory: Path, key: str) -> dict | None:
    artifacts_dir = directory / "artifacts"
    if not artifacts_dir.is_dir():
        return None
    for sub in sorted(artifacts_dir.iterdir(), reverse=True):
        manifest = _read_json(sub / "manifest.json", None)
        if isinstance(manifest, dict) and manifest.get("idempotency_key") == key:
            return manifest
    return None


def _read_validation(directory: Path, seq: int | None) -> dict | None:
    if not seq:
        return None
    data = _read_json(directory / "validation" / f"{int(seq)}.json", None)
    return data if isinstance(data, dict) else None


def _fixes_for_errors(errors: list[str]) -> list[str]:
    fixes: list[str] = []
    joined = "；".join(errors)
    lowered = joined.lower()
    if "zip" in lowered or "路径穿越" in joined or "符号链接" in joined:
        fixes.append("重新打包 zip：只含相对路径文件，不要包含 ../、绝对路径或符号链接。")
    if "__init__.py" in joined:
        fixes.append("在包根目录补 __init__.py（领域包入口），确保 zip 顶层没有多余嵌套目录。")
    if "create_adapter_ctx" in joined:
        fixes.append("在 __init__.py 导出 create_adapter_ctx(ctx) 工厂函数。")
    # #698：fixes 必须与 detail 的具体错误对应，不再用一段契约泛述兜住 guide / ONTO_FILE / 宿主 import。
    if "找不到说明文件" in joined:
        match = re.search(r"找不到说明文件\s+['\"]([^'\"]+)['\"]", joined)
        guide_name = match.group(1) if match else "guide.json"
        fixes.append(
            f"在包根补 {guide_name}（与 ONTO_FILE 同级，或用 GUIDE_FILE 指向包内文件）；"
            "槽位参照 examples/_minimal/guide.json：guide_version / display_name / summary / scenarios / "
            "covers / not_covers / capability_notes / constraints / examples / integrations 必填，"
            "没有内容的槽位显式写 [] / {}。"
        )
    elif "guide_version" in joined:
        fixes.append('把 guide.json 的 guide_version 改为 "1"（当前 SDK 认识的格式号），其余槽位参照 examples/_minimal/guide.json。')
    elif "guide.json" in joined or "说明文件" in joined or "槽位" in joined:
        if "无法解析为 JSON" in joined:
            fixes.append("把 guide.json 修正为合法 JSON 对象，槽位结构参照 examples/_minimal/guide.json。")
        else:
            fixes.append(
                "按报错修正 guide.json 的槽位：必填槽位齐全（参照 examples/_minimal/guide.json：display_name / "
                "summary / scenarios / covers / not_covers / capability_notes / constraints / examples / integrations），"
                "没有内容的槽位显式写 [] / {}。"
            )
    if "ONTO_FILE" in joined:
        fixes.append("修正 __init__.py 的 ONTO_FILE：指向包内真实存在的本体文件（相对包根路径，不能越出包目录或缺失文件）。")
    if "宿主模块" in joined:
        fixes.append("移除包内模块对宿主模块的 import：领域包只允许 ontology_plugin_sdk / 标准库 / rdflib，改用 SDK 门面。")
    if "content_id" in joined or "校验和" in joined:
        fixes.append("重新上传 zip，不要手工改 manifest；content_id 重算必须与声明的校验和一致。")
    if "规则清单" in joined:
        fixes.append("同步 rules/manifest.json 与 rules/*.ttl，或删除不一致的清单。")
    if "materials_manifest" in joined or "资料快照" in joined or "materials_id" in joined:
        fixes.append("核对 package.zip 中 materials/ 与 materials_manifest.json：清单每项文件存在、sha256 一致、无孤立文件，materials_id 由包内 materials/ 重算一致；重新上传 artifact 会自动使用项目资料快照。")
    if not fixes:
        fixes.append("按校验报告中的错误逐项修复后重新提交产物。")
    return fixes


def validate_artifact(project_id: str, *, artifact_seq: int | None = None, actor: str = "") -> dict:
    from domains.installer import InstallError, check_rules_manifest, validate_package

    directory, project = _load_project(project_id)
    seq = int(artifact_seq or project.get("current_artifact_seq") or 0)
    if seq <= 0:
        raise StoreError(404, "没有可校验的产物，请先上传 package.zip", code="ARTIFACT_NOT_FOUND")
    manifest, zip_path = _read_artifact(directory, seq)
    checks: list[dict] = []
    errors: list[str] = []
    info: dict | None = None
    actual_checksum = None
    package_name = None
    declared_version = None
    materials_id = None
    materials_count = 0
    try:
        with tempfile.TemporaryDirectory(prefix="oa-validate-") as tmp:
            extracted = _safe_extract_zip(zip_path, Path(tmp) / "extract")
            # 先重算 content_id（与产物提交时记录一致才允许安装）
            actual_checksum = _checksum_tree(extracted)
            expected_checksum = str(manifest.get("checksum") or "")
            checksum_ok = bool(actual_checksum and expected_checksum == actual_checksum)
            checks.append({
                "name": "content_id",
                "ok": checksum_ok,
                "expected": expected_checksum,
                "actual": actual_checksum,
            })
            if not checksum_ok:
                errors.append(
                    f"content_id 重算不一致：声明 {expected_checksum or '空'}，实际 {actual_checksum or '空'}"
                )
            # 契约校验（含 probe import / 宿主 import / guide / CQ schema）
            # #698：带上项目包名上下文，错误消息不把解压暂存目录名 extract 当包名。
            expected_name = str(project.get("package_name") or "").strip() or None
            try:
                info = validate_package(extracted, expect_name=expected_name)
                checks.append({"name": "contract", "ok": True, "detail": "契约校验通过"})
                package_name = str(info.get("name") or "")
                declared_version = info.get("version")
                if package_name:
                    try:
                        check_domain_name(package_name)
                    except Exception as exc:  # noqa: BLE001
                        errors.append(f"包名不合法：{exc}")
                        checks.append({"name": "name", "ok": False, "detail": str(exc)})
            except Exception as exc:  # noqa: BLE001
                detail = str(exc) if isinstance(exc, InstallError) else f"{type(exc).__name__}: {exc}"
                checks.append({"name": "contract", "ok": False, "detail": detail})
                errors.append(detail)
            # 规则清单（与 installer.install 同口径）
            try:
                rules = check_rules_manifest(extracted)
                rules_ok = bool(rules.get("ok"))
                checks.append({
                    "name": "rules_manifest",
                    "ok": rules_ok,
                    "detail": rules.get("error") or rules.get("warning") or "规则清单一致",
                    "present": rules.get("present"),
                })
                if not rules_ok:
                    detail = rules.get("error") or "；".join(
                        f"{d.get('rule') or '-'}: {d.get('detail')}" for d in (rules.get("diffs") or [])
                    ) or "规则清单与规则文件不一致"
                    errors.append(f"规则清单不一致：{detail}")
            except Exception as exc:  # noqa: BLE001
                checks.append({"name": "rules_manifest", "ok": False, "detail": str(exc)})
                errors.append(f"规则清单校验失败：{exc}")
            # #686：资料快照清单核验（存在性 / sha256 / 路径 / 孤立文件 / materials_id 重算）
            from domain_center import materials as project_materials

            mat_result = project_materials.validate_package_materials(extracted)
            materials_id = mat_result.get("materials_id")
            materials_count = int(mat_result.get("materials_count") or 0)
            mat_errors = list(mat_result.get("errors") or [])
            brief_refs: list[str] = []
            for ref in (project.get("brief") or {}).get("materials") or []:
                mid = str(ref.get("material_id") if isinstance(ref, dict) else ref).strip()
                if mid:
                    brief_refs.append(mid)
            if brief_refs and not materials_id:
                mat_errors.append("brief 声明了资料但包内缺少资料快照（materials_id 为空）")
            mat_ok = bool(mat_result.get("ok")) and not mat_errors
            checks.append({
                "name": "materials_manifest",
                "ok": mat_ok,
                "detail": (
                    f"资料快照校验通过（{materials_count} 份，materials_id={materials_id or 'null'}）"
                    if mat_ok else "；".join(mat_errors)
                ),
                "materials_id": materials_id,
                "materials_count": materials_count,
            })
            if mat_errors:
                errors.extend(f"资料快照：{item}" if not str(item).startswith("资料快照：") else str(item) for item in mat_errors)
    except StoreError as exc:
        checks.append({"name": "archive", "ok": False, "detail": exc.detail})
        errors.append(exc.detail)
    ok = not errors and all(item.get("ok") for item in checks)
    result = {
        "ok": ok,
        "status": "installable" if ok else "fix",
        "artifact_seq": seq,
        "checksum": actual_checksum or manifest.get("checksum"),
        "content_id": f"sha256:{actual_checksum or manifest.get('checksum') or ''}",
        "materials_id": materials_id,
        "materials_count": materials_count,
        "package_name": package_name,
        "declared_version": declared_version,
        "checks": checks,
        "errors": errors,
        "fixes": [] if ok else _fixes_for_errors(errors),
        "validated_by": actor or "unknown",
        "validated_at": _now(),
        "info": {
            "name": info.get("name"),
            "version": info.get("version"),
            "display_name": info.get("display_name"),
            "description": info.get("description"),
            "guide_version": info.get("guide_version"),
            "capabilities": info.get("capabilities"),
        } if info else None,
    }
    _write_json(directory / "validation" / f"{seq}.json", result)
    project["status"] = "ready_for_review" if ok else "needs_fix"
    if ok and package_name:
        project["package_name"] = package_name
    _save_project(directory, project)
    _timeline_append(directory, "artifact.validated", actor=actor, detail={
        "artifact_seq": seq, "status": result["status"], "errors": errors,
        "checksum": result["checksum"], "materials_id": materials_id,
    }, result="ok" if ok else "failed")
    record_audit({
        "action": "artifact.validated", "project_id": project_id, "actor": actor,
        "artifact_seq": seq, "package": project.get("package_name") or package_name,
        "version": declared_version, "checksum": result["checksum"],
        "result": "ok" if ok else "failed", "error": "；".join(errors) or None,
    })
    return result


def submit_review(
    project_id: str,
    *,
    artifact_seq: int | None,
    decision: str,
    comment: str,
    actor: str,
    evidence: Any = None,
) -> dict:
    from domain_center import materials as project_materials
    from materials.store import MaterialError

    directory, project = _load_project(project_id)
    decision = str(decision or "").strip().lower()
    if decision not in {"approve", "return", "reject"}:
        raise StoreError(400, "审核结论必须是 approve / return / reject")
    seq = int(artifact_seq or project.get("current_artifact_seq") or 0)
    current_seq = int(project.get("current_artifact_seq") or 0)
    if seq != current_seq:
        raise StoreError(
            409,
            f"产物已有更新：当前最新是第 {current_seq} 版，你审核的是第 {seq} 版，请刷新核对后再审核",
            code="STALE_ARTIFACT",
        )
    artifact_manifest, _ = _read_artifact(directory, seq)
    if decision == "approve":
        validation = _read_validation(directory, seq)
        if not validation or not validation.get("ok"):
            raise StoreError(400, "产物尚未通过契约校验（需 status=installable）后才能批准", code="VALIDATION_REQUIRED")
    raw_evidence = evidence if evidence is not None else artifact_manifest.get("evidence")
    try:
        evidence_items = project_materials.validate_evidence(
            directory,
            raw_evidence or [],
            brief=project.get("brief") or {},
            require_for_approve=(decision == "approve"),
        )
    except MaterialError as exc:
        raise StoreError(400, str(exc), code=exc.code) from exc
    now = _now()
    review = {
        "review_id": f"rev_{uuid.uuid4().hex[:8]}",
        "project_id": project_id,
        "artifact_seq": seq,
        "decision": decision,
        "comment": str(comment or "").strip(),
        "evidence": evidence_items,
        "reviewed_by": actor,
        "created_at": now,
    }
    filename = f"{seq}-{now.replace(':', '').replace('+', '_')}-{uuid.uuid4().hex[:4]}.json"
    _write_json(directory / "reviews" / filename, review)
    if decision == "approve":
        project["approved_artifact_seq"] = seq
        project["status"] = "approved"
    elif decision == "return":
        project["approved_artifact_seq"] = None
        project["status"] = "needs_fix"
    else:
        project["approved_artifact_seq"] = None
        project["status"] = "rejected"
    if decision in {"return", "reject"}:
        # #713：结论回灌下一轮任务包；人工意见与机器校验结论分开存并保留出处。
        validation = _read_validation(directory, seq) or {}
        project["review_feedback"] = {
            "artifact_seq": seq,
            "decision": decision,
            "comment": review["comment"],
            "reviewed_by": actor,
            "reviewed_at": now,
            "errors": list(validation.get("errors") or []),
            "fixes": list(validation.get("fixes") or []),
            "validation": {
                "status": validation.get("status"),
                "ok": validation.get("ok"),
                "errors": list(validation.get("errors") or []),
                "fixes": list(validation.get("fixes") or []),
                "validated_by": validation.get("validated_by"),
                "validated_at": validation.get("validated_at"),
            },
        }
    _save_project(directory, project)
    _timeline_append(directory, f"review.{decision}", actor=actor, detail={
        "artifact_seq": seq, "comment": review["comment"], "evidence": len(evidence_items),
    })
    record_audit({
        "action": f"review.{decision}", "project_id": project_id, "actor": actor,
        "artifact_seq": seq, "package": project.get("package_name"), "result": "ok",
    })
    return review


# ---------------------------------------------------------------- #713：待审产物包内判断材料（只读）

_MANUAL_FILE_KINDS = (
    ("spec", "领域规格书"),
    ("cases", "题集"),
    ("checks", "checks.json"),
    ("structure", "结构对照表"),
)
_MANUAL_FILE_LABELS = dict(_MANUAL_FILE_KINDS)
_MANUAL_FILE_MAX_BYTES = 200_000


def _classify_manual_file(rel_path: str) -> str | None:
    """#713：白名单判定（只按包内相对路径的文件名，不读任意文件）。"""
    name = Path(rel_path).name.lower()
    suffix = Path(name).suffix.lower()
    stem = Path(name).stem.lower()
    if name == "checks.json":
        return "checks"
    if name in {"cq_tests.json", "cases.json"} or (suffix == ".json" and stem in {"题集"}):
        return "cases"
    if suffix in {".md", ".txt", ".markdown"}:
        if stem in {"spec", "domain_spec", "domain-spec", "领域规格书"} or "规格书" in name or "spec" in stem:
            return "spec"
        if (
            stem in {"structure", "structure_comparison", "structure-comparison", "structure_compare", "结构对照表"}
            or "对照表" in name or "结构对照" in name or "structure" in stem
        ):
            return "structure"
    return None


def read_artifact_files(
    project_id: str,
    *,
    artifact_seq: int | None = None,
    kind: str = "",
    name: str = "",
) -> dict:
    """#713：只读读取待审产物 zip 内白名单判断材料；不解包执行、不改运行态。"""
    directory, project = _load_project(project_id)
    seq = int(artifact_seq or project.get("current_artifact_seq") or 0)
    if seq <= 0:
        raise StoreError(404, "尚无待审产物，无法读取包内判断材料", code="ARTIFACT_NOT_FOUND")
    _, zip_path = _read_artifact(directory, seq)
    requested_kind = str(kind or "").strip().lower()
    if requested_kind and requested_kind not in _MANUAL_FILE_LABELS:
        raise StoreError(400, f"不支持的判断材料类型：{kind}")
    requested_name = str(name or "").strip().replace("\\", "/")
    if requested_name:
        if requested_name.startswith(("/", "~")) or ".." in requested_name.split("/"):
            raise StoreError(400, "只允许读取包内相对路径的白名单文件")
        if _classify_manual_file(requested_name) is None:
            raise StoreError(400, f"不在白名单内：{requested_name}")
    files: list[dict] = []
    with tempfile.TemporaryDirectory(prefix="oa-artifact-files-") as tmp:
        extracted = _safe_extract_zip(zip_path, Path(tmp) / "extract")
        candidates: list[tuple[Path, str, str, str]] = []
        for path in sorted(extracted.rglob("*")):
            if not path.is_file() or path.is_symlink():
                continue
            rel = path.relative_to(extracted).as_posix()
            if "__pycache__" in path.parts or ".git" in path.parts:
                continue
            file_kind = _classify_manual_file(rel)
            if not file_kind:
                continue
            if requested_kind and file_kind != requested_kind:
                continue
            if requested_name and rel.lower() != requested_name.lower() and path.name.lower() != requested_name.lower():
                continue
            candidates.append((path, rel, file_kind, _MANUAL_FILE_LABELS[file_kind]))
        if requested_name and not candidates:
            raise StoreError(404, f"包内没有该白名单文件：{requested_name}")
        order = {key: index for index, (key, _) in enumerate(_MANUAL_FILE_KINDS)}
        candidates.sort(key=lambda item: (order.get(item[2], 99), item[1]))
        for path, rel, file_kind, label in candidates:
            raw = path.read_bytes()
            truncated = len(raw) > _MANUAL_FILE_MAX_BYTES
            data = raw[:_MANUAL_FILE_MAX_BYTES] if truncated else raw
            content = data.decode("utf-8", errors="replace")
            files.append({
                "kind": file_kind,
                "label": label,
                "name": rel,
                "size": len(raw),
                "truncated": truncated,
                "content": content,
            })
    by_kind: dict[str, list[dict]] = {key: [] for key, _ in _MANUAL_FILE_KINDS}
    for item in files:
        by_kind[item["kind"]].append(item)
    return {
        "project_id": project_id,
        "artifact_seq": seq,
        "files": files,
        "by_kind": by_kind,
        "count": len(files),
    }


def _releases_manifest_path(directory: Path) -> Path:
    return directory / "releases" / "manifest.json"


def _load_releases_manifest(directory: Path, package: str = "") -> dict:
    raw = _read_json(_releases_manifest_path(directory), None)
    if isinstance(raw, dict) and isinstance(raw.get("releases"), list):
        return raw
    return {
        "manifest_version": 1,
        "scope": "domain",
        "domain": package,
        "releases": [],
    }


def _save_releases_manifest(directory: Path, manifest: dict) -> None:
    _write_json(_releases_manifest_path(directory), manifest)


def _get_release_file(directory: Path, version: str) -> tuple[Path, dict]:
    if not _VERSION_RE.fullmatch(str(version or "")):
        raise StoreError(404, f"发布版本不存在：{version}", code="RELEASE_NOT_FOUND")
    path = directory / "releases" / f"{version}.json"
    data = _read_json(path, None)
    if not isinstance(data, dict):
        raise StoreError(404, f"发布版本不存在：{version}", code="RELEASE_NOT_FOUND")
    return path, data


def _find_project_by_package(package: str) -> tuple[Path, dict] | None:
    entry = registry_entry(package)
    if entry and entry.get("owner_project_id"):
        pid = str(entry["owner_project_id"])
        try:
            directory, project = _load_project(pid)
            return directory, project
        except StoreError:
            pass
    for item in list_projects():
        if item.get("package_name") == package:
            directory, project = _load_project(str(item["id"]))
            return directory, project
    return None


def create_release(project_id: str, *, version: str, artifact_seq: int | None = None, actor: str) -> dict:
    directory, project = _load_project(project_id)
    version = str(version or "").strip()
    if not _VERSION_RE.fullmatch(version):
        raise StoreError(400, "版本号不合法（示例：1.0.0）")
    seq = int(artifact_seq or project.get("approved_artifact_seq") or 0)
    if seq <= 0 or int(project.get("approved_artifact_seq") or 0) != seq:
        raise StoreError(400, "只能引用已 approve 的 artifact 创建 release", code="RELEASE_REQUIRES_APPROVAL")
    manifest, _ = _read_artifact(directory, seq)
    content_origin = _artifact_content_origin(manifest)
    validation = _read_validation(directory, seq)
    if not validation or not validation.get("ok"):
        raise StoreError(400, "产物没有通过的契约校验，不能创建 release", code="VALIDATION_REQUIRED")
    package_name = str(validation.get("package_name") or "").strip()
    if not package_name:
        raise StoreError(400, "校验报告缺少包名，不能创建 release")
    try:
        check_domain_name(package_name)
    except Exception as exc:  # noqa: BLE001
        raise StoreError(400, f"包名不合法：{exc}") from exc
    # #686：资料快照绑定 —— release 的 materials_id 由包内 materials/ 重算；
    # brief 声明了资料时不允许为 null。
    from domain_center import materials as project_materials

    materials_id = validation.get("materials_id") or manifest.get("materials_id")
    brief = project.get("brief") or {}
    brief_refs: list[str] = []
    for ref in brief.get("materials") or []:
        mid = str(ref.get("material_id") if isinstance(ref, dict) else ref).strip()
        if mid:
            brief_refs.append(mid)
    project_manifest = project_materials.read_manifest(directory)
    existing_ids = {str(item.get("material_id")) for item in project_manifest.get("materials") or []}
    missing_refs = [mid for mid in brief_refs if mid not in existing_ids]
    if missing_refs:
        raise StoreError(400, f"brief 引用的项目资料不存在：{', '.join(missing_refs)}", code="MATERIAL_NOT_FOUND")
    if brief_refs and not materials_id:
        raise StoreError(
            400,
            "brief 声明了资料，release 的 materials_id 不能为空；请重新上传包含资料快照的 artifact 并校验通过",
            code="MATERIALS_REQUIRED",
        )
    if project_manifest.get("materials") and not materials_id:
        raise StoreError(
            400,
            "项目包含资料快照但校验报告缺少 materials_id；请重新校验 artifact",
            code="MATERIALS_REQUIRED",
        )
    manifest_data = _load_releases_manifest(directory, package_name)
    if any(str(item.get("version")) == version for item in manifest_data.get("releases") or []):
        raise StoreError(409, f"同项目同版本冲突：{package_name} {version} 已发布", code="VERSION_CONFLICT")
    registry = _load_registry()["packages"]
    existing_entry = registry.get(package_name)
    if existing_entry and existing_entry.get("owner_project_id") not in (None, project_id):
        raise StoreError(
            409,
            f"包名 {package_name!r} 已被项目 {existing_entry.get('owner_project_id')} 占用，同名冲突拒绝",
            code="PACKAGE_CONFLICT",
        )
    if existing_entry and version in (existing_entry.get("releases") or []):
        raise StoreError(409, f"同版本冲突：{package_name} {version} 已存在", code="VERSION_CONFLICT")
    previous = str((manifest_data.get("releases") or [{}])[-1].get("version") or "") if manifest_data.get("releases") else ""
    checksum = str(manifest.get("checksum") or validation.get("checksum") or "")
    entry = {
        "version": version,
        "previous": previous,
        "domain": package_name,
        "project_id": project_id,
        "artifact_seq": seq,
        "plugin_api": None,
        "generated_at": _now(),
        "created_at": _now(),
        "created_by": actor,
        "checksum": checksum,
        "content_id": f"sha256:{checksum}",
        "content_ids": {"domain": f"sha256:{checksum}"},
        "materials_id": materials_id,
        "content_origin": content_origin,
        "content_origin_label": CONTENT_ORIGIN_LABELS[content_origin],
        "package_zip": f"artifacts/{seq}/package.zip",
        "status": "active",
        "deprecated": False,
        "revoked": False,
        "deprecated_reason": None,
        "revoked_reason": None,
    }
    _write_json(directory / "releases" / f"{version}.json", entry)
    manifest_data.setdefault("domain", package_name)
    manifest_data.setdefault("releases", []).append({
        "version": version,
        "previous": previous,
        "generated_at": entry["generated_at"],
        "domain": package_name,
        "artifact_seq": seq,
        "checksum": checksum,
        "content_ids": entry["content_ids"],
        "materials_id": materials_id,
        "content_origin": content_origin,
        "content_origin_label": CONTENT_ORIGIN_LABELS[content_origin],
        "status": "active",
        "deprecated": False,
        "revoked": False,
    })
    _save_releases_manifest(directory, manifest_data)
    _registry_register_release(package_name, project_id, version, checksum)
    project["package_name"] = package_name
    _save_project(directory, project)
    _timeline_append(directory, "release.created", actor=actor, detail={
        "version": version, "artifact_seq": seq, "checksum": checksum,
        "materials_id": materials_id, "content_origin": content_origin,
    })
    record_audit({
        "action": "release.created", "project_id": project_id, "actor": actor,
        "package": package_name, "version": version, "artifact_seq": seq,
        "checksum": checksum, "content_origin": content_origin, "result": "ok",
    })
    return entry


def list_releases(project_id: str) -> list[dict]:
    directory, project = _load_project(project_id)
    manifest = _load_releases_manifest(directory, str(project.get("package_name") or ""))
    package = str(manifest.get("domain") or project.get("package_name") or "")
    entry = registry_entry(package) if package else None
    installed = str(entry.get("installed_release") or project.get("activated_version") or "") if entry else str(project.get("activated_version") or "")
    installed_recorded = {
        str(rec.get("version") or rec.get("release_version") or "")
        for rec in list_install_records(project_id)
        if str(rec.get("action") or "") == "install" and str(rec.get("result") or "") == "success"
    }
    out: list[dict] = []
    for item in manifest.get("releases") or []:
        version = str(item.get("version") or "")
        path = directory / "releases" / f"{version}.json"
        release = _read_json(path, None)
        if not isinstance(release, dict):
            release = dict(item)
        deprecated = bool(release.get("deprecated"))
        revoked = bool(release.get("revoked"))
        if revoked:
            status = "revoked"
        elif deprecated:
            status = "deprecated"
        elif installed and version == installed:
            status = "current"
        else:
            status = "available"
        recorded = version in installed_recorded
        active = bool(installed and version == installed)
        content_origin = _artifact_content_origin(release)
        out.append({
            **release,
            "content_origin": content_origin,
            "content_origin_label": CONTENT_ORIGIN_LABELS[content_origin],
            "status": status,
            "installed": active,
            "activated": active,
            "install_recorded": recorded,
            "pending_activation": bool(recorded and not active),
            "package_zip_exists": (directory / "artifacts" / str(release.get("artifact_seq") or 0) / "package.zip").is_file(),
        })
    return out


def get_release(project_id: str, version: str) -> dict:
    """#727：按 (project_id, version) 取单条 release（与 list_releases 单条一致）。"""
    version = str(version or "").strip()
    for item in list_releases(project_id):
        if str(item.get("version") or "") == version:
            return item
    raise StoreError(404, f"发布版本不存在：{version}", code="RELEASE_NOT_FOUND")


def set_release_blocked(project_id: str, version: str, *, action: str, reason: str, actor: str) -> dict:
    if action not in {"deprecate", "revoke"}:
        raise StoreError(400, "不支持的发布操作")
    directory, project = _load_project(project_id)
    path, release = _get_release_file(directory, version)
    release["deprecated" if action == "deprecate" else "revoked"] = True
    release[f"{action}d_reason" if action == "deprecate" else "revoked_reason"] = str(reason or "").strip() or None
    release[f"{action}d_at"] = _now()
    release[f"{action}d_by"] = actor
    _write_json(path, release)
    manifest = _load_releases_manifest(directory, str(release.get("domain") or ""))
    for item in manifest.get("releases") or []:
        if str(item.get("version")) == version:
            item["deprecated" if action == "deprecate" else "revoked"] = True
            item["status"] = "revoked" if action == "revoke" else "deprecated"
    _save_releases_manifest(directory, manifest)
    _timeline_append(directory, f"release.{action}", actor=actor, detail={"version": version, "reason": reason})
    record_audit({
        "action": f"release.{action}", "project_id": project_id, "actor": actor,
        "package": release.get("domain") or project.get("package_name"), "version": version,
        "result": "ok",
    })
    return release


def diff_release_versions(project_id: str, old: str, new: str) -> dict:
    from domains import release as release_mod

    directory, project = _load_project(project_id)
    manifest = _load_releases_manifest(directory, str(project.get("package_name") or ""))
    try:
        return release_mod.diff_releases(old, new, manifest)
    except ValueError as exc:
        raise StoreError(404, str(exc), code="RELEASE_NOT_FOUND") from exc


# ---------------------------------------------------------------- 安装 / 回滚 / 更新 / 卸载

def _artifact_actors(directory: Path, seq: int | None) -> dict:
    submission = None
    validation = None
    approved = None
    content_origin = None
    if seq:
        manifest = _read_json(_artifact_manifest_path(directory, int(seq)), None)
        if isinstance(manifest, dict):
            submission = manifest.get("submitted_by")
            content_origin = _artifact_content_origin(manifest)
        validation_data = _read_validation(directory, int(seq))
        if isinstance(validation_data, dict):
            validation = validation_data.get("validated_by")
        for path in sorted((directory / "reviews").glob(f"{int(seq)}-*.json")):
            review = _read_json(path, None)
            if isinstance(review, dict) and review.get("decision") == "approve":
                approved = review.get("reviewed_by")
    return {
        "submitted_by": submission,
        "validated_by": validation,
        "approved_by": approved,
        "content_origin": content_origin,
    }


def _write_record(directory: Path, subdir: str, record: dict, id_prefix: str) -> dict:
    records_dir = directory / subdir / "records"
    records_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    filename = f"{stamp}-{record.get('version') or 'unknown'}-{uuid.uuid4().hex[:6]}.json"
    record_id = f"{id_prefix}_{uuid.uuid4().hex[:10]}"
    stored = {**record, "record_id": record_id}
    if id_prefix == "inst":
        stored.setdefault("install_record_id", record_id)
    elif id_prefix == "act":
        stored.setdefault("activate_record_id", record_id)
    _write_json(records_dir / filename, stored)
    return stored


def _write_install_record(directory: Path, record: dict) -> dict:
    return _write_record(directory, "install", record, "inst")


def _write_activate_record(directory: Path, record: dict) -> dict:
    return _write_record(directory, "activate", record, "act")


def _list_records(project_id: str | None, subdir: str, time_key: str = "installed_at") -> list[dict]:
    out: list[dict] = []
    if project_id:
        dirs = [_project_dir(project_id)]
    else:
        dirs = [path for path in projects_root().iterdir() if path.is_dir() and (path / "project.json").is_file()]
    for directory in dirs:
        records_dir = directory / subdir / "records"
        if not records_dir.is_dir():
            continue
        for path in records_dir.glob("*.json"):
            item = _read_json(path, None)
            if isinstance(item, dict):
                out.append(item)
    out.sort(key=lambda item: str(item.get(time_key) or item.get("created_at") or ""), reverse=True)
    return out


def list_install_records(project_id: str | None = None) -> list[dict]:
    """安装记录（#689：只记录 release 安装态，不含 backup/health/mcp_sync）。"""
    return _list_records(project_id, "install", "installed_at")


def list_activate_records(project_id: str | None = None) -> list[dict]:
    """激活记录（#689：真正替换运行态；backup_id / health / mcp_sync 只挂在这里）。"""
    return _list_records(project_id, "activate", "activated_at")


def _domain_registry_entry(name: str) -> dict | None:
    return registry_entry(name)


def _mcp_sync_for(name: str) -> dict:
    try:
        import importlib

        main_mod = importlib.import_module("api.main")
        if main_mod.DOMAINS.current().name == name:
            follow = main_mod._mcp_follow(name, reload=True)
            return {"synced": bool(follow.get("mcp_synced")), "error": follow.get("mcp_error")}
        view = main_mod._mcp_sync_view()
        return {
            "synced": bool(view.get("synced")),
            "api_domain": view.get("api_domain"),
            "mcp_domain": view.get("mcp_domain"),
            "reason": view.get("reason"),
        }
    except Exception as exc:  # noqa: BLE001
        return {"synced": False, "error": str(exc)}


def _health_for(name: str, checksum: str | None = None) -> dict:
    try:
        import importlib

        main_mod = importlib.import_module("api.main")
        package_dir = main_mod.DOMAINS.settings.root / name
        drift = main_mod.DOMAINS.drift(name)
        current_obj = main_mod.DOMAINS.current()
        return {
            "ok": package_dir.is_dir() and drift.get("drift") is not True,
            "installed": package_dir.is_dir(),
            "drift": drift.get("drift"),
            "checksum": checksum or drift.get("actual_checksum"),
            "expected_checksum": drift.get("checksum"),
            "loaded": current_obj.name == name,
        }
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)}


def _find_successful_install_record(directory: Path, version: str) -> dict | None:
    records_dir = directory / "install" / "records"
    if not records_dir.is_dir():
        return None
    found: list[dict] = []
    for path in records_dir.glob("*.json"):
        item = _read_json(path, None)
        if not isinstance(item, dict):
            continue
        if (
            str(item.get("action") or "") == "install"
            and str(item.get("version") or item.get("release_version") or "") == str(version)
            and str(item.get("result") or "") == "success"
        ):
            found.append(item)
    found.sort(key=lambda item: str(item.get("installed_at") or "") or "", reverse=True)
    return found[0] if found else None


def _release_artifact_check(directory: Path, project: dict, release: dict, *, allow_blocked: bool = False) -> dict:
    """校验 release 可安装/可激活：存在、未撤回/弃用、package.zip 存在、checksum 一致。"""
    package = str(release.get("domain") or project.get("package_name") or "").strip()
    version = str(release.get("version") or "").strip()
    seq = int(release.get("artifact_seq") or 0)
    checksum = str(release.get("checksum") or "")
    if not allow_blocked and (release.get("revoked") or release.get("deprecated")):
        reason = release.get("revoked_reason") if release.get("revoked") else release.get("deprecated_reason")
        detail = f"release {version} 已{'撤回' if release.get('revoked') else '弃用'}，不能新安装" + (f"（{reason}）" if reason else "")
        raise StoreError(409, detail, code="RELEASE_BLOCKED")
    zip_path = directory / "artifacts" / str(seq) / "package.zip"
    if not zip_path.is_file():
        raise StoreError(400, f"release {version} 引用的 package.zip 不存在（artifact_seq={seq}）", code="ARTIFACT_MISSING")
    try:
        with tempfile.TemporaryDirectory(prefix="oa-release-check-") as tmp:
            extracted = _safe_extract_zip(zip_path, Path(tmp) / "extract")
            actual_checksum = _checksum_tree(extracted)
    except StoreError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise StoreError(400, f"release 包体读取失败：{exc}", code="ARTIFACT_INVALID") from exc
    if checksum and actual_checksum != checksum:
        raise StoreError(
            400,
            f"content_id 重算不一致：release 声明 {checksum}，实际 {actual_checksum}，拒绝处理",
            code="CHECKSUM_MISMATCH",
        )
    return {
        "package": package,
        "version": version,
        "seq": seq,
        "checksum": checksum,
        "actual_checksum": actual_checksum,
        "zip_path": zip_path,
    }


def _record_install_internal(
    directory: Path,
    project: dict,
    release: dict,
    *,
    actor: str,
) -> dict:
    """#689 install：只校验并写 install record，不碰 domains/、不产生 backup。"""
    project_id = project["id"]
    actors = _artifact_actors(directory, int(release.get("artifact_seq") or 0))
    package = str(release.get("domain") or project.get("package_name") or "").strip()
    version = str(release.get("version") or "").strip()
    seq = int(release.get("artifact_seq") or 0)
    checksum = str(release.get("checksum") or "")
    validation = _read_validation(directory, seq) or {}
    base = {
        "record_type": "install",
        "action": "install",
        "project_id": project_id,
        "name": package,
        "package": package,
        "version": version,
        "release_version": version,
        "target_version": version,
        "artifact_seq": seq,
        "checksum": checksum,
        "content_id": release.get("content_id") or (f"sha256:{checksum}" if checksum else None),
        "materials_id": release.get("materials_id") or validation.get("materials_id"),
        "materials_count": int(validation.get("materials_count") or 0),
        "content_origin": _normalize_content_origin(
            release.get("content_origin") or actors.get("content_origin"), strict=False,
        ),
        "submitted_by": actors.get("submitted_by"),
        "validated_by": actors.get("validated_by"),
        "approved_by": actors.get("approved_by"),
        "installed_by": actor,
        "actor": actor,
        "installed_at": _now(),
    }
    try:
        checked = _release_artifact_check(directory, project, release)
    except StoreError as exc:
        failed = {**base, "result": "failed", "error": exc.detail}
        _write_install_record(directory, failed)
        _timeline_append(directory, "install.failed", actor=actor, detail={"version": version, "error": exc.detail}, result="failed")
        record_audit({**failed, "error": exc.detail})
        raise
    checksum = str(checked.get("actual_checksum") or checksum)
    existing = _find_successful_install_record(directory, version)
    if existing is not None:
        return {
            "ok": True,
            "recorded": True,
            "activated": False,
            "idempotent": True,
            "install_record_id": existing.get("install_record_id") or existing.get("record_id"),
            "record_id": existing.get("record_id"),
            "project_id": project_id,
            "name": package,
            "package": package,
            "version": version,
            "release_version": version,
            "target_version": version,
            "artifact_seq": seq,
            "checksum": existing.get("checksum") or checksum,
            "content_id": existing.get("content_id") or f"sha256:{checksum}",
            "materials_id": existing.get("materials_id") or base.get("materials_id"),
            "materials_count": existing.get("materials_count", base.get("materials_count")),
            "content_origin": existing.get("content_origin") or base.get("content_origin"),
            "action": "install",
            "result": "success",
            "installed_by": existing.get("installed_by") or actor,
            "submitted_by": existing.get("submitted_by"),
            "validated_by": existing.get("validated_by"),
            "approved_by": existing.get("approved_by"),
            "installed_at": existing.get("installed_at"),
            "note": "同一 release 的 install 已记录，幂等返回原安装记录；尚未替换运行态。",
        }
    stored = _write_install_record(directory, {
        **base,
        "checksum": checksum,
        "content_id": f"sha256:{checksum}",
        "result": "success",
    })
    _registry_set_pending_install(package, version, project_id)
    project["package_name"] = package
    project["installed_version"] = version
    if project.get("status") != "archived":
        project["status"] = "active" if project.get("activated_version") == version else "installed"
    _save_project(directory, project)
    _timeline_append(directory, "install.recorded", actor=actor, detail={
        "version": version, "install_record_id": stored.get("install_record_id"),
        "checksum": checksum, "materials_id": base.get("materials_id"),
    })
    record_audit({
        "action": "install.recorded",
        "project_id": project_id, "actor": actor, "package": package,
        "version": version, "artifact_seq": seq, "checksum": checksum,
        "materials_id": base.get("materials_id"),
        "result": "success", "submitted_by": base.get("submitted_by"),
        "validated_by": base.get("validated_by"), "approved_by": base.get("approved_by"),
        "installed_by": actor,
    })
    return {
        "ok": True,
        "recorded": True,
        "activated": False,
        "idempotent": False,
        "install_record_id": stored.get("install_record_id"),
        "record_id": stored.get("record_id"),
        "project_id": project_id,
        "name": package,
        "package": package,
        "version": version,
        "release_version": version,
        "target_version": version,
        "artifact_seq": seq,
        "checksum": checksum,
        "content_id": f"sha256:{checksum}",
        "materials_id": base.get("materials_id"),
        "materials_count": base.get("materials_count"),
        "content_origin": base.get("content_origin"),
        "action": "install",
        "result": "success",
        "installed_by": actor,
        "submitted_by": base.get("submitted_by"),
        "validated_by": base.get("validated_by"),
        "approved_by": base.get("approved_by"),
        "installed_at": stored.get("installed_at"),
        "note": "安装记录已创建，尚未替换运行态 domains/；请调用 activate 才会备份并落盘。",
    }


def _restore_backup_dir(domains_root: Path, package: str, backup_path: str | None) -> None:
    if not backup_path:
        return
    backup = Path(str(backup_path))
    if not backup.is_dir():
        return
    target = domains_root / package
    try:
        if target.exists():
            shutil.rmtree(target)
        shutil.copytree(backup, target, symlinks=False)
    except OSError:
        pass


def _activate_release_internal(
    directory: Path,
    project: dict,
    release: dict,
    *,
    actor: str,
    action: str,
    from_version: str | None = None,
    allow_blocked: bool = False,
    switch_global: bool = False,
    require_install_record: bool = False,
    source_directory: Path | None = None,
) -> dict:
    """#689 activate：真正备份旧版 → installer.install 替换运行态 → L3/reload。"""
    from domains.installer import install

    source_dir = Path(source_directory) if source_directory is not None else directory
    project_id = project["id"]
    package = str(release.get("domain") or project.get("package_name") or "").strip()
    version = str(release.get("version") or "").strip()
    seq = int(release.get("artifact_seq") or 0)
    checksum = str(release.get("checksum") or "")
    actors = _artifact_actors(source_dir, seq)
    install_record = _find_successful_install_record(directory, version)
    entry = _domain_registry_entry(package) if package else None
    previous_installed = str((entry or {}).get("installed_release") or "") or None
    base_record = {
        "record_type": "activate",
        "action": action,
        "project_id": project_id,
        "name": package,
        "package": package,
        "version": version,
        "release_version": version,
        "target_version": version,
        "from_version": from_version or previous_installed,
        "artifact_seq": seq,
        "checksum": checksum,
        "content_id": release.get("content_id") or (f"sha256:{checksum}" if checksum else None),
        "materials_id": release.get("materials_id"),
        "content_origin": _normalize_content_origin(
            release.get("content_origin") or actors.get("content_origin"), strict=False,
        ),
        "install_record_id": (install_record or {}).get("install_record_id") or (install_record or {}).get("record_id"),
        "submitted_by": actors.get("submitted_by"),
        "validated_by": actors.get("validated_by"),
        "approved_by": actors.get("approved_by"),
        "installed_by": actor,
        "activated_by": actor,
        "actor": actor,
        "activated_at": _now(),
        "backup_id": None,
    }
    if require_install_record and install_record is None:
        raise StoreError(
            409,
            f"release {version} 尚未安装（缺少 install record）；请先 POST /api/domain-projects/{project_id}/releases/{version}/install",
            code="INSTALL_REQUIRED",
        )
    try:
        checked = _release_artifact_check(source_dir, project, release, allow_blocked=allow_blocked)
    except StoreError as exc:
        failed = {**base_record, "result": "failed", "error": exc.detail, "activated": False}
        _write_activate_record(directory, failed)
        _timeline_append(directory, f"{action}.failed", actor=actor, detail={"version": version, "error": exc.detail}, result="failed")
        record_audit({**failed, "error": exc.detail})
        raise
    checksum = str(checked.get("actual_checksum") or checksum)
    import importlib

    main_mod = importlib.import_module("api.main")
    domains_root = Path(main_mod.DOMAINS.settings.root).expanduser().resolve()
    backup_id = None
    backup = None
    installed_meta = domains_root / ".installed" / f"{package}.json"
    previous_installed_meta = installed_meta.read_bytes() if installed_meta.is_file() else None

    def _restore_installed_meta() -> None:
        try:
            if previous_installed_meta is None:
                if installed_meta.exists():
                    installed_meta.unlink()
            else:
                installed_meta.parent.mkdir(parents=True, exist_ok=True)
                installed_meta.write_bytes(previous_installed_meta)
        except OSError:
            pass

    try:
        with tempfile.TemporaryDirectory(prefix="oa-activate-") as tmp:
            extracted = _safe_extract_zip(Path(checked["zip_path"]), Path(tmp) / "extract")
            result = install(
                extracted,
                root=domains_root,
                name=package,
                force=True,
                migrate_materials=False,
            )
        checksum_after = str(result.get("checksum") or checksum)
        backup = result.get("backup")
        backup_id = Path(str(backup)).name if backup else None
        installed_materials_id = result.get("materials_id") or release.get("materials_id")
        installed_materials_count = int(result.get("materials_count") or 0)
        try:
            installed_record = _read_json(installed_meta, {})
            if isinstance(installed_record, dict):
                installed_record.update({
                    "owner_project_id": project_id,
                    "source": f"project:{project_id}",
                    "source_kind": str((project.get("source_ref") or {}).get("kind") or "managed"),
                    "release_version": version,
                    "materials_id": installed_materials_id,
                    "materials_count": installed_materials_count,
                    "release_materials_id": release.get("materials_id"),
                    "updated_at": _now(),
                    "last_validated_at": _now(),
                })
                _write_json(installed_meta, installed_record)
        except OSError:
            pass
        current_name = main_mod.DOMAINS.current().name
        activated = False
        reload_error = None
        try:
            if switch_global:
                if current_name == package:
                    main_mod.DOMAINS.reload()
                else:
                    main_mod.DOMAINS.activate(package)
                activated = True
            elif current_name == package:
                main_mod.DOMAINS.reload()
                activated = True
        except Exception as exc:  # noqa: BLE001
            reload_error = f"{type(exc).__name__}: {exc}"
        if reload_error:
            # 恢复旧运行副本并尽量重新加载旧版；旧领域继续服务。
            _restore_backup_dir(domains_root, package, str(backup) if backup else None)
            _restore_installed_meta()
            try:
                if main_mod.DOMAINS.current().name == package:
                    main_mod.DOMAINS.reload()
            except Exception:  # noqa: BLE001
                pass
            failed = {
                **base_record,
                "checksum": checksum_after,
                "backup_id": backup_id,
                "backup_path": backup,
                "result": "failed",
                "error": reload_error,
                "activated": False,
            }
            _write_activate_record(directory, failed)
            _timeline_append(directory, f"{action}.failed", actor=actor, detail={
                "version": version, "error": reload_error, "backup_id": backup_id,
            }, result="failed")
            record_audit({
                **failed,
                "action": f"{action}.failed",
                "result": "failed",
            })
            raise StoreError(400, f"激活失败（旧领域继续服务）：{reload_error}", code="ACTIVATE_FAILED") from None
        mcp_sync = _mcp_sync_for(package)
        health = _health_for(package, checksum_after)
        record = {
            **base_record,
            "checksum": checksum_after,
            "content_id": f"sha256:{checksum_after}",
            "backup_id": backup_id,
            "backup_path": backup,
            "materials_id": installed_materials_id,
            "materials_count": installed_materials_count,
            "result": "success",
            "activated": activated,
            "health": health,
            "mcp_sync": mcp_sync,
            "installed_version": version,
        }
        stored = _write_activate_record(directory, record)
        _registry_set_installed(package, version, project_id)
        project["package_name"] = package
        project["installed_version"] = version
        project["activated_version"] = version
        current_after = main_mod.DOMAINS.current().name
        if action == "rollback" and current_after != package:
            project["status"] = "rolled_back"
        else:
            project["status"] = "active" if current_after == package else "installed"
        _save_project(directory, project)
        _timeline_append(directory, f"{action}.succeeded", actor=actor, detail={
            "version": version, "checksum": checksum_after, "backup_id": backup_id,
            "materials_id": installed_materials_id, "materials_count": installed_materials_count,
            "activated": activated,
        })
        record_audit({
            "action": f"activate.success" if action == "activate" else f"{action}.succeeded",
            "project_id": project_id, "actor": actor, "package": package,
            "version": version, "artifact_seq": seq, "checksum": checksum_after,
            "backup_id": backup_id, "from_version": record.get("from_version"),
            "materials_id": installed_materials_id,
            "result": "success", "submitted_by": actors.get("submitted_by"),
            "validated_by": actors.get("validated_by"), "approved_by": actors.get("approved_by"),
            "installed_by": actor,
        })
        return {
            **stored,
            "ok": True,
            "installed": True,
            "activated": activated,
            "action": action,
            "release_version": version,
            "version": version,
            "target_version": version,
            "from_version": record.get("from_version"),
            "checksum": checksum_after,
            "content_id": f"sha256:{checksum_after}",
            "backup_id": backup_id,
            "backup_path": backup,
            "materials_id": installed_materials_id,
            "materials_count": installed_materials_count,
            "health": health,
            "mcp_sync": mcp_sync,
            "mcp_synced": bool(mcp_sync.get("synced")),
            "mcp_error": mcp_sync.get("error"),
            "project_id": project_id,
            "record_id": stored.get("record_id"),
            "activate_record_id": stored.get("activate_record_id"),
            "install_record_id": (install_record or {}).get("install_record_id") or (install_record or {}).get("record_id"),
        }
    except StoreError:
        raise
    except Exception as exc:  # noqa: BLE001
        _restore_backup_dir(domains_root, package, str(backup) if backup else None)
        _restore_installed_meta()
        detail = f"激活失败（旧领域继续服务）：{type(exc).__name__}: {exc}"
        failed = {**base_record, "result": "failed", "error": detail, "activated": False}
        _write_activate_record(directory, failed)
        _timeline_append(directory, f"{action}.failed", actor=actor, detail={"version": version, "error": detail}, result="failed")
        record_audit({**failed, "action": f"{action}.failed", "error": detail})
        raise StoreError(400, detail, code="ACTIVATE_FAILED") from exc


def install_release(project_id: str, version: str, *, actor: str) -> dict:
    directory, project = _load_project(project_id)
    _, release = _get_release_file(directory, version)
    return _record_install_internal(directory, project, release, actor=actor)


def activate_release(project_id: str, version: str, *, actor: str) -> dict:
    directory, project = _load_project(project_id)
    _, release = _get_release_file(directory, version)
    return _activate_release_internal(
        directory, project, release, actor=actor, action="activate",
        switch_global=True, require_install_record=True, allow_blocked=False,
    )


def _backup_rollback(
    name: str,
    directory: Path,
    project: dict,
    version: str,
    *,
    actor: str,
) -> dict:
    """release 包体不可用时的兜底回滚：从 activate 记录的 backup 恢复。"""
    records = list_activate_records(project["id"])
    candidate = None
    for item in records:
        backup = item.get("backup_path")
        if not backup or not Path(str(backup)).is_dir():
            continue
        if str(item.get("from_version") or "") == version:
            candidate = item
            break
    if candidate is None:
        for item in records:
            backup = item.get("backup_path")
            if backup and Path(str(backup)).is_dir():
                candidate = item
                break
    if candidate is None:
        raise StoreError(400, f"release {version} 的 package.zip 不可用，且没有可用 backup 可回滚", code="ARTIFACT_MISSING")
    from domains.installer import unique_backup_path
    import importlib

    main_mod = importlib.import_module("api.main")
    domains_root = Path(main_mod.DOMAINS.settings.root).expanduser().resolve()
    target = domains_root / name
    backup_root = domains_root.parent / "backups" / "domains"
    new_backup = None
    try:
        if target.exists():
            new_backup = unique_backup_path(backup_root, name)
            os.replace(target, new_backup)
        shutil.copytree(Path(str(candidate["backup_path"])), target, symlinks=False)
    except OSError as exc:
        # 恢复失败则尽量把当前目录放回
        if new_backup and Path(new_backup).is_dir() and not target.exists():
            try:
                os.replace(new_backup, target)
            except OSError:
                pass
        raise StoreError(400, f"使用 backup 回滚失败：{exc}", code="ROLLBACK_FAILED") from exc
    current_name = main_mod.DOMAINS.current().name
    activated = False
    reload_error = None
    try:
        if current_name == name:
            main_mod.DOMAINS.reload()
            activated = True
    except Exception as exc:  # noqa: BLE001
        reload_error = f"{type(exc).__name__}: {exc}"
    if reload_error:
        raise StoreError(400, f"backup 回滚后重载失败（旧领域继续服务）：{reload_error}", code="ACTIVATE_FAILED")
    backup_id = Path(str(new_backup)).name if new_backup else None
    record = {
        "record_type": "activate",
        "action": "rollback",
        "project_id": project["id"],
        "name": name,
        "package": name,
        "version": version,
        "release_version": version,
        "target_version": version,
        "from_version": candidate.get("version"),
        "backup_id": backup_id,
        "backup_path": str(new_backup) if new_backup else None,
        "restored_from_backup": candidate.get("backup_path"),
        "restored_from_backup_id": candidate.get("backup_id"),
        "activated": activated,
        "activated_by": actor,
        "actor": actor,
        "activated_at": _now(),
        "result": "success",
        "health": _health_for(name),
        "mcp_sync": _mcp_sync_for(name),
    }
    stored = _write_activate_record(directory, record)
    _registry_set_installed(name, version, project["id"])
    project["installed_version"] = version
    project["activated_version"] = version
    project["status"] = "active" if current_name == name else "rolled_back"
    _save_project(directory, project)
    _timeline_append(directory, "rollback.succeeded", actor=actor, detail={
        "version": version, "backup_id": backup_id, "restored_from_backup_id": candidate.get("backup_id"),
    })
    record_audit({
        "action": "rollback.succeeded", "project_id": project["id"], "actor": actor,
        "package": name, "version": version, "backup_id": backup_id,
        "restored_from_backup_id": candidate.get("backup_id"), "result": "success",
    })
    return {
        **stored,
        "ok": True,
        "installed": True,
        "activated": activated,
        "release_version": version,
        "version": version,
        "backup_id": backup_id,
        "restored_from_backup_id": candidate.get("backup_id"),
        "health": record["health"],
        "mcp_sync": record["mcp_sync"],
        "mcp_synced": bool((record["mcp_sync"] or {}).get("synced")),
        "mcp_error": (record["mcp_sync"] or {}).get("error"),
        "project_id": project["id"],
        "activate_record_id": stored.get("activate_record_id"),
    }


def _legacy_project_for(name: str) -> tuple[Path, dict] | None:
    """#690：认领后旧合成项目仍保留 legacy release，可继续读取 / 回滚。"""
    entry = registry_entry(name) or {}
    legacy_id = str(entry.get("legacy_owner_project_id") or _legacy_owner_id(name))
    if legacy_id == str(entry.get("owner_project_id") or ""):
        return None
    try:
        return _load_project(legacy_id)
    except StoreError:
        return None


def domain_rollback(name: str, *, target_version: str | None, actor: str) -> dict:
    found = _find_project_by_package(name)
    if found is None:
        raise StoreError(404, f"没有找到领域包 {name!r} 对应的项目/release，无法回滚", code="PROJECT_NOT_FOUND")
    directory, project = found
    manifest = _load_releases_manifest(directory, name)
    releases = list(manifest.get("releases") or [])
    legacy_releases: list[dict] = []
    legacy = _legacy_project_for(name)
    if legacy is not None:
        legacy_manifest = _load_releases_manifest(legacy[0], name)
        legacy_releases = [
            item for item in (legacy_manifest.get("releases") or [])
            if item.get("legacy") or str(item.get("version") or "").startswith("legacy-")
        ]
    if not releases and not legacy_releases:
        raise StoreError(400, f"领域包 {name!r} 没有可回滚的 release", code="NO_RELEASE")
    ordered_releases = list(legacy_releases) + [
        item for item in releases
        if not any(str(item.get("version")) == str(old.get("version")) for old in legacy_releases)
    ]
    entry = registry_entry(name) or {}
    current = str(entry.get("installed_release") or project.get("activated_version") or entry.get("current_release") or "")
    if target_version:
        version = str(target_version).strip()
    else:
        version = ""
        for idx, item in enumerate(ordered_releases):
            if str(item.get("version")) == current:
                if idx > 0:
                    version = str(ordered_releases[idx - 1].get("version"))
                break
        if not version and len(ordered_releases) >= 2:
            version = str(ordered_releases[-2].get("version"))
    if not version:
        raise StoreError(400, "没有上一版本可回滚（当前已是首个 release）", code="NO_PREVIOUS_RELEASE")
    if version == current:
        raise StoreError(400, f"当前已安装 release {version}，无需回滚", code="SAME_VERSION")
    release_dir = directory
    release_file: dict | None = None
    try:
        _, release_file = _get_release_file(directory, version)
    except StoreError:
        legacy = _legacy_project_for(name)
        if legacy is not None:
            legacy_dir, _ = legacy
            try:
                _, release_file = _get_release_file(legacy_dir, version)
                release_dir = legacy_dir
            except StoreError:
                release_file = None
        if release_file is None:
            raise
    zip_path = release_dir / "artifacts" / str(release_file.get("artifact_seq") or 0) / "package.zip"
    if not zip_path.is_file():
        return _backup_rollback(name, directory, project, version, actor=actor)
    # 回滚优先按 release 重新 activate；允许目标版本即使已被 deprecate/revoke
    return _activate_release_internal(
        directory, project, release_file, actor=actor, action="rollback",
        from_version=current or None, allow_blocked=True, switch_global=False,
        require_install_record=False, source_directory=release_dir if release_dir != directory else None,
    )


def domain_update(name: str, payload: dict, *, actor: str) -> dict:
    payload = payload if isinstance(payload, dict) else {}
    project_id = str(payload.get("project_id") or "").strip()
    version = str(payload.get("version") or payload.get("release_version") or "").strip()
    if not version:
        raise StoreError(
            400,
            "update 必须引用已存在的 release 或上传 artifact，不能只传版本号/空版本",
            code="RELEASE_REQUIRED",
        )
    if project_id:
        directory, project = _load_project(project_id)
    else:
        found = _find_project_by_package(name)
        if found is None:
            raise StoreError(404, f"没有找到领域包 {name!r} 对应的项目/release", code="PROJECT_NOT_FOUND")
        directory, project = found
    _, release = _get_release_file(directory, version)
    release_package = str(release.get("domain") or project.get("package_name") or "")
    if release_package and release_package != name:
        raise StoreError(400, f"release {version} 属于领域包 {release_package!r}，与目标 {name!r} 不一致")
    return _activate_release_internal(
        directory, project, release, actor=actor, action="update",
        allow_blocked=False, switch_global=False, require_install_record=False,
    )

def domain_uninstall(name: str, *, confirm: str, actor: str) -> dict:
    from domains.installer import uninstall

    confirm = str(confirm or "").strip()
    if confirm != name:
        raise StoreError(400, f"卸载必须显式确认包名：confirm={name}", code="CONFIRM_REQUIRED")
    try:
        import importlib

        main_mod = importlib.import_module("api.main")
        current_name = main_mod.DOMAINS.current().name
        if current_name == name:
            raise StoreError(409, f"{name!r} 是当前生效领域，请先切换到其他领域后再卸载", code="DOMAIN_ACTIVE")
        result = uninstall(name, root=main_mod.DOMAINS.settings.root)
    except StoreError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise StoreError(400, f"卸载失败：{exc}", code="UNINSTALL_FAILED") from exc
    backup_path = result.get("backup")
    backup_id = Path(str(backup_path)).name if backup_path else None
    found = _find_project_by_package(name)
    record = {
        "action": "uninstall",
        "name": name,
        "package": name,
        "version": result.get("uninstalled"),
        "installed_by": actor,
        "actor": actor,
        "installed_at": _now(),
        "backup_id": backup_id,
        "backup_path": backup_path,
        "result": "success",
        "materials_kept": result.get("materials_kept", 0),
    }
    if found:
        directory, project = found
        record["record_type"] = "activate"
        record["activated_at"] = record.get("installed_at")
        _write_activate_record(directory, record)
        if project.get("status") != "archived":
            project["status"] = "approved" if project.get("approved_artifact_seq") else project.get("status")
        project["installed_version"] = None
        project["activated_version"] = None
        _save_project(directory, project)
        _timeline_append(directory, "uninstall.succeeded", actor=actor, detail={"backup_id": backup_id})
    else:
        record["record_id"] = f"act_{uuid.uuid4().hex[:10]}"
    _registry_set_installed(name, None)
    record_audit({**record, "action": "uninstall.success"})
    return {
        "ok": True,
        "uninstalled": name,
        "backup_id": backup_id,
        "backup": backup_path,
        "materials_kept": result.get("materials_kept", 0),
        "installed_domains": result.get("installed_domains") or [],
    }


# ---------------------------------------------------------------- 外部目录 / Git 来源（#684）

def _validate_git_url(url: str) -> str:
    value = str(url or "").strip()
    if not value:
        raise StoreError(400, "git 来源必须提供 url")
    if value.startswith(("file://", "/", "~", ".")) or value.startswith("\\"):
        raise StoreError(400, "git 来源只接受远程只读 URL（http/https/ssh/git），不接受本机路径", code="SOURCE_UNSAFE_URL")
    if not re.match(r"^(?:https?|ssh|git)://", value) and not re.match(r"^[\w.-]+@[\w.-]+:", value):
        raise StoreError(400, "git 来源只接受远程只读 URL（http/https/ssh/git），不接受本机路径", code="SOURCE_UNSAFE_URL")
    return value



def _allowed_roots() -> list[Path]:
    raw = os.environ.get("ONTOLOGY_ALLOWED_SOURCE_ROOTS", "").strip()
    if not raw:
        return []
    return [Path(part).expanduser().resolve() for part in raw.split(os.pathsep) if part.strip()]


def _check_linked_path(raw_path: str) -> Path:
    roots = _allowed_roots()
    if not roots:
        raise StoreError(400, "未配置 ONTOLOGY_ALLOWED_SOURCE_ROOTS，拒绝登记外部目录来源", code="SOURCE_ROOT_NOT_CONFIGURED")
    if not str(raw_path or "").strip():
        raise StoreError(400, "linked 来源必须提供 path")
    candidate_raw = Path(raw_path).expanduser()
    if not candidate_raw.is_absolute():
        raise StoreError(400, "linked 来源必须是绝对路径")
    resolved = candidate_raw.resolve()
    allowed = False
    for root in roots:
        try:
            resolved.relative_to(root)
            allowed = True
            break
        except ValueError:
            continue
    if not allowed:
        raise StoreError(403, f"来源路径不在授权根目录内：{resolved}", code="SOURCE_OUTSIDE_ROOTS")
    if not resolved.is_dir():
        raise StoreError(400, f"来源目录不存在或不可读：{resolved}", code="SOURCE_UNREACHABLE")
    # 符号链接逃逸：路径解析后已在授权根内；但目录树里不能藏指向根外的符号链接。
    for path in resolved.rglob("*"):
        if path.is_symlink():
            target = path.resolve()
            in_allowed = False
            for root in roots:
                try:
                    target.relative_to(root)
                    in_allowed = True
                    break
                except ValueError:
                    continue
            if not in_allowed:
                raise StoreError(403, f"来源目录包含越界符号链接：{path}", code="SOURCE_SYMLINK_ESCAPE")
    return resolved


def _snapshot_checksum(dir_path: Path) -> str | None:
    if not dir_path.is_dir():
        return None
    try:
        return _checksum_tree(dir_path)
    except Exception:  # noqa: BLE001
        return None


def _copy_linked_snapshot(src: Path, dest: Path) -> None:
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(src, dest, ignore=_IGNORE_SNAPSHOT, symlinks=False)


def _git_snapshot(url: str, commit: str | None, dest: Path) -> str:
    url = str(url or "").strip()
    if not url:
        raise StoreError(400, "git 来源必须提供 url")
    if url.startswith(("file://", "/", "~")):
        raise StoreError(400, "git 来源只接受远程只读 URL（http/https/ssh/git），不接受本机路径", code="SOURCE_UNSAFE_URL")
    with tempfile.TemporaryDirectory(prefix="oa-git-") as tmp:
        clone_dir = Path(tmp) / "repo"
        env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
        try:
            proc = subprocess.run(
                ["git", "-c", "core.hooksPath=/dev/null", "clone", "--depth", "1", "--no-tags", url, str(clone_dir)],
                capture_output=True, text=True, timeout=60, env=env,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise StoreError(400, f"git 仓库不可达：{exc}", code="SOURCE_UNREACHABLE") from exc
        if proc.returncode != 0:
            raise StoreError(400, f"git clone 失败：{(proc.stderr or proc.stdout).strip()[:300]}", code="SOURCE_UNREACHABLE")
        if commit:
            try:
                checkout = subprocess.run(
                    ["git", "-C", str(clone_dir), "fetch", "--depth", "1", "origin", commit],
                    capture_output=True, text=True, timeout=60, env=env,
                )
                if checkout.returncode != 0:
                    raise StoreError(400, f"git 无法获取 commit {commit}：{checkout.stderr.strip()[:200]}", code="SOURCE_UNREACHABLE")
                co = subprocess.run(
                    ["git", "-C", str(clone_dir), "-c", "core.hooksPath=/dev/null", "checkout", "--detach", commit],
                    capture_output=True, text=True, timeout=60, env=env,
                )
                if co.returncode != 0:
                    raise StoreError(400, f"git checkout {commit} 失败：{co.stderr.strip()[:200]}", code="SOURCE_UNREACHABLE")
            except StoreError:
                raise
        head = subprocess.run(
            ["git", "-C", str(clone_dir), "rev-parse", "HEAD"],
            capture_output=True, text=True, timeout=30, env=env,
        )
        resolved_commit = head.stdout.strip() if head.returncode == 0 else (commit or "")
        git_dir = clone_dir / ".git"
        if git_dir.exists():
            shutil.rmtree(git_dir, ignore_errors=True)
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(clone_dir, dest, ignore=_IGNORE_SNAPSHOT, symlinks=False)
        return resolved_commit


def _source_view(directory: Path, project: dict) -> dict:
    source = dict(project.get("source") or {})
    kind = str((project.get("source_ref") or {}).get("kind") or source.get("kind") or "managed")
    snapshot_dir = directory / "snapshot"
    has_snapshot = snapshot_dir.is_dir() and any(snapshot_dir.iterdir())
    snapshot_files: list[str] = []
    if has_snapshot:
        try:
            snapshot_files = sorted(
                str(path.relative_to(snapshot_dir))
                for path in snapshot_dir.rglob("*")
                if path.is_file() and "__pycache__" not in path.parts
            )[:200]
        except OSError:
            snapshot_files = []
    if kind == "linked" and source.get("path"):
        current_checksum = _snapshot_checksum(Path(str(source["path"])).expanduser())
        reachable = Path(str(source["path"])).expanduser().is_dir()
        source["has_unsynced_changes"] = bool(
            reachable and current_checksum and current_checksum != source.get("checksum")
        )
    elif kind == "git":
        # 不联网探测远程；有快照即保留可用，未同步标记由上次同步状态决定。
        source["has_unsynced_changes"] = bool(source.get("has_unsynced_changes", False))
    else:
        source["has_unsynced_changes"] = False
    return {
        **source,
        "kind": kind,
        "has_snapshot": has_snapshot,
        "snapshot_dir": "snapshot" if has_snapshot else None,
        "snapshot_files": snapshot_files,
        "last_snapshot_at": source.get("last_sync_at"),
        "sync_state": (
            "error" if source.get("last_error")
            else "unsynced" if source.get("has_unsynced_changes")
            else "synced" if has_snapshot
            else "none"
        ),
        "checkout_commit": source.get("commit"),
        "uses_snapshot_for_install": True,
    }


def set_project_source(project_id: str, payload: dict, *, actor: str) -> dict:
    directory, project = _load_project(project_id)
    payload = payload if isinstance(payload, dict) else {}
    kind = str(payload.get("kind") or "").strip()
    if kind not in {"linked", "git"}:
        raise StoreError(400, "来源类型必须是 linked 或 git")
    if kind == "linked":
        resolved = _check_linked_path(str(payload.get("path") or ""))
        ref = {"kind": "linked", "path": str(resolved)}
    else:
        url = _validate_git_url(str(payload.get("url") or ""))
        ref = {"kind": "git", "url": url, "commit": str(payload.get("commit") or "").strip() or None}
    project["source_ref"] = ref
    project["source"] = {
        **ref,
        "checksum": (project.get("source") or {}).get("checksum") if (directory / "snapshot").is_dir() else None,
        "last_sync_at": (project.get("source") or {}).get("last_sync_at"),
        "last_error": None,
        "has_unsynced_changes": True,
    }
    _save_project(directory, project)
    _timeline_append(directory, "source.set", actor=actor, detail={"kind": kind})
    record_audit({"action": "source.set", "project_id": project_id, "actor": actor, "result": "ok"})
    # 立即做一次只读快照（失败保留旧快照并记录可读错误，但设置本身已保存）
    try:
        sync_source(project_id, actor=actor)
    except StoreError as exc:
        directory, project = _load_project(project_id)
        project["source"]["last_error"] = exc.detail
        _save_project(directory, project)
        return get_project(project_id)
    return get_project(project_id)


def sync_source(project_id: str, *, actor: str, initial: bool = False) -> dict:
    directory, project = _load_project(project_id)
    ref = project.get("source_ref") or {}
    kind = str(ref.get("kind") or "managed")
    snapshot_dir = directory / "snapshot"
    if kind not in {"linked", "git"}:
        raise StoreError(400, "当前项目不是外部目录 / Git 来源，无需同步", code="SOURCE_NOT_EXTERNAL")
    try:
        if kind == "linked":
            src_path = _check_linked_path(str(ref.get("path") or ""))
            _copy_linked_snapshot(src_path, snapshot_dir)
            checksum = _snapshot_checksum(snapshot_dir)
            resolved_commit = None
        else:
            checksum = None
            with tempfile.TemporaryDirectory(prefix="oa-source-") as tmp:
                staging_snapshot = Path(tmp) / "snapshot"
                commit = _git_snapshot(str(ref.get("url") or ""), ref.get("commit"), staging_snapshot)
                resolved_commit = commit
                if snapshot_dir.exists():
                    shutil.rmtree(snapshot_dir)
                shutil.copytree(staging_snapshot, snapshot_dir, ignore=_IGNORE_SNAPSHOT, symlinks=False)
                checksum = _snapshot_checksum(snapshot_dir)
        # 同步成功后把快照打包为 artifact，安装只读快照（不读外部活目录）
        artifact = None
        try:
            with tempfile.TemporaryDirectory(prefix="oa-snapzip-") as tmp:
                zip_path = Path(tmp) / "snapshot.zip"
                _zip_directory(snapshot_dir, zip_path)
                data = zip_path.read_bytes()
            key = f"snapshot:{kind}:{checksum}:{resolved_commit or ''}"
            artifact = submit_artifact(
                project_id,
                filename=f"{project.get('name') or project_id}-snapshot.zip",
                data=data,
                idempotency_key=key,
                actor=actor,
                source=f"snapshot:{kind}",
            )
        except StoreError as exc:
            # 快照已生成但打包失败时仍保留快照，错误如实记录。
            artifact_error = exc.detail
        else:
            artifact_error = None
        directory, project = _load_project(project_id)
        now = _now()
        project["source"] = {
            "kind": kind,
            "path": ref.get("path"),
            "url": ref.get("url"),
            "commit": resolved_commit or ref.get("commit"),
            "checksum": checksum,
            "last_sync_at": now,
            "last_error": artifact_error,
            "has_unsynced_changes": False,
        }
        _save_project(directory, project)
        if not initial:
            _timeline_append(directory, "source.synced", actor=actor, detail={
                "kind": kind, "checksum": checksum, "commit": resolved_commit,
                "artifact_seq": (artifact or {}).get("artifact_seq"),
            })
            record_audit({
                "action": "source.synced", "project_id": project_id, "actor": actor,
                "checksum": checksum, "result": "ok",
            })
        return {
            "ok": True,
            "source": _source_view(directory, project),
            "artifact": artifact,
            "artifact_error": artifact_error,
        }
    except StoreError as exc:
        directory, project = _load_project(project_id)
        source = dict(project.get("source") or {})
        source["kind"] = kind
        source["last_error"] = exc.detail
        source["last_sync_attempt_at"] = _now()
        # 源不可达保留最后快照，项目仍可用
        source["has_unsynced_changes"] = True
        project["source"] = source
        _save_project(directory, project)
        _timeline_append(directory, "source.sync_failed", actor=actor, detail={"error": exc.detail}, result="failed")
        record_audit({
            "action": "source.sync_failed", "project_id": project_id, "actor": actor,
            "result": "failed", "error": exc.detail,
        })
        raise


def convert_source(project_id: str, *, actor: str) -> dict:
    directory, project = _load_project(project_id)
    ref = project.get("source_ref") or {}
    kind = str(ref.get("kind") or "managed")
    if kind not in {"linked", "git"}:
        raise StoreError(400, "当前项目不是外部来源，无需转托管")
    snapshot_dir = directory / "snapshot"
    if not snapshot_dir.is_dir() or not any(snapshot_dir.iterdir()):
        raise StoreError(400, "尚无只读快照，无法转为系统托管", code="NO_SNAPSHOT")
    managed_dir = directory / "managed"
    if managed_dir.exists():
        shutil.rmtree(managed_dir)
    shutil.copytree(snapshot_dir, managed_dir, ignore=_IGNORE_SNAPSHOT, symlinks=False)
    checksum = _snapshot_checksum(managed_dir)
    project["source_ref"] = {"kind": "managed", "converted_from": kind}
    project["source"] = {
        "kind": "managed",
        "converted_from": kind,
        "path": None,
        "url": None,
        "commit": None,
        "checksum": checksum,
        "last_sync_at": _now(),
        "last_error": None,
        "has_unsynced_changes": False,
    }
    _save_project(directory, project)
    _timeline_append(directory, "source.converted", actor=actor, detail={"from": kind})
    record_audit({"action": "source.converted", "project_id": project_id, "actor": actor, "checksum": checksum, "result": "ok"})
    return get_project(project_id)


__all__ = [
    "project_development_snapshot",
    "StoreError",
    "activate_release",
    "archive_project",
    "claim_package",
    "claimable_projects",
    "convert_source",
    "create_project",
    "create_release",
    "delete_project",
    "diff_release_versions",
    "domain_rollback",
    "domain_uninstall",
    "domain_update",
    "from_imported",
    "get_project",
    "install_release",
    "is_legacy_owner",
    "legacy_claim_state",
    "list_activate_records",
    "list_artifacts",
    "list_audit",
    "list_install_records",
    "read_audit",
    "list_projects",
    "list_releases",
    "plan_project",
    "record_audit",
    "registry_entries",
    "registry_entry",
    "set_project_source",
    "set_release_blocked",
    "submit_artifact",
    "submit_review",
    "sync_source",
    "update_project",
    "validate_artifact",
]
