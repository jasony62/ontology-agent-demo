"""迁移包导出 / 导入服务（#770）。

契约要点（详见 issue #770 §4）：
  - 单个 zip，顶层 ``manifest.json`` 按 ``kind`` 分流；
  - 导出先按白名单快照到临时目录，再按快照字节计算 sha256 / 内容指纹，
    清单与实际打包字节一致；
  - 导入先做完整预检（安全解压、schema、逐文件 sha、指纹、包体契约 /
    ``meta.json`` 与本体哈希），再检查冲突，最后按 kind 还原；
  - ``domain-bundle`` 必须**先还原工作区、再安装激活包体**，避免首次 CQ
    访问从 ``cq_tests.json`` 播种覆盖导入的 ``cq_set.json``；
  - 还原阶段任何失败都回滚旧目录或清掉 staging，不留半迁移态。
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import shutil
import tempfile
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1
KIND_DOMAIN = "domain-bundle"
KIND_WORKSPACE = "imported-workspace-bundle"
BUNDLE_MAX_BYTES = 150 * 1024 * 1024

# 与 domains/registry.py 的排除口径一致：不把派生物目录与字节码打进包体。
_PACKAGE_EXCLUDED_DIRS = {"releases", "cq_ci", "__pycache__", ".git"}
_PACKAGE_EXCLUDED_NAMES = {".DS_Store"}
_PACKAGE_EXCLUDED_SUFFIXES = {".pyc", ".pyo"}

# 工作区业务资产白名单（按存在收集，不凭空生成空文件）。
_COMMON_WS_FILES = (
    "cq_set.json",
    "cq_prompts.json",
    "cq_requirements.json",
    "ontology_improvement_requirements.json",
    "cq_set.audit.jsonl",
    "extraction_drafts.json",
    "ontology_proposals.json",
    "ontology_advice_prompts.json",
    "training_log.jsonl",
    "metrics.jsonl",
    "ontology.audit.jsonl",
    "session_graph.audit.jsonl",
)
_DOMAIN_WS_FILES = frozenset(_COMMON_WS_FILES)
_IMPORTED_WS_FILES = frozenset(_COMMON_WS_FILES + ("source.owl", "meta.json"))
_WS_DIRS = ("runs", "cq_ci")
_METRICS_FILE = "metrics.jsonl"
_RUNS_DIR = "runs"

_WORKSPACE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")

_ERROR_FIX = {
    "BUNDLE_SCHEMA_INVALID": "请在兼容版本环境重新导出迁移包；不要手工修改 manifest.json。",
    "BUNDLE_CHECKSUM_MISMATCH": "迁移包可能已损坏，请在源环境重新导出后重试。",
    "BUNDLE_CONFLICT": "请先卸载 / 删除目标环境中的同名对象，或显式确认覆盖（confirm_overwrite=true）。",
    "BUNDLE_PACKAGE_CONTRACT_FAILED": "请按契约错误明细修复迁移包内的领域包后重新导出。",
    "BUNDLE_META_INVALID": "源工作区身份或本体哈希不一致，请在源环境重新导出迁移包。",
}


class BundleError(Exception):
    """迁移包业务错误：携带 code / message / fix 与 HTTP 状态码。"""

    def __init__(
        self,
        code: str,
        message: str,
        fix: str | None = None,
        *,
        status_code: int = 400,
        extra: dict[str, Any] | None = None,
    ):
        super().__init__(message)
        self.code = code
        self.message = message
        self.fix = fix if fix is not None else _ERROR_FIX.get(code)
        self.status_code = status_code
        self.extra = dict(extra or {})

    def payload(self) -> dict[str, Any]:
        detail: dict[str, Any] = {
            "code": self.code,
            "message": self.message,
            "fix": self.fix,
        }
        detail.update(self.extra)
        return detail


# ---------------------------------------------------------------- 基础工具


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _date_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d")


def _runtime():
    import importlib

    return importlib.import_module("api.main")


def _domains_root(domains_root: str | os.PathLike | None = None) -> Path:
    if domains_root is not None:
        return Path(domains_root).expanduser().resolve()
    main_mod = _runtime()
    return Path(main_mod.DOMAINS.settings.root).expanduser().resolve()


def _workspaces_root(workspaces_root: str | os.PathLike | None = None) -> Path:
    if workspaces_root is not None:
        return Path(workspaces_root).expanduser().resolve()
    from api import workspaces

    return workspaces.root().resolve()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _read_bytes(path: Path) -> bytes | None:
    try:
        return path.read_bytes() if path.is_file() else None
    except OSError:
        return None


def _not_included(options: dict[str, bool]) -> list[str]:
    """按 options 如实列出未包含的可选项（前端映射成中文展示）。"""
    out: list[str] = []
    if not options.get("include_metrics", True):
        out.append(_METRICS_FILE)
    if not options.get("include_runs", True):
        out.append(f"{_RUNS_DIR}/")
    return out


def _safe_filename_part(value: str, fallback: str = "bundle") -> str:
    text = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "_", str(value or "")).strip().strip(".")
    return text[:120] or fallback


def _check_rel_path(rel: Any, label: str = "path") -> str:
    if not isinstance(rel, str) or not rel:
        raise BundleError("BUNDLE_UNSAFE", f"{label} 必须是非空相对路径")
    if "\\" in rel:
        raise BundleError("BUNDLE_UNSAFE", f"{label} 必须使用 POSIX 分隔符：{rel!r}")
    if rel.startswith("/") or rel.startswith("~") or ":" in rel.split("/")[0]:
        raise BundleError("BUNDLE_UNSAFE", f"{label} 不允许绝对路径：{rel!r}")
    parts = rel.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise BundleError("BUNDLE_UNSAFE", f"{label} 不允许路径穿越或空路径段：{rel!r}")
    return rel


def _workspace_path_allowed(kind: str, rel: str) -> bool:
    allowed = _DOMAIN_WS_FILES if kind == KIND_DOMAIN else _IMPORTED_WS_FILES
    if rel in allowed:
        return True
    return any(rel.startswith(f"{folder}/") and len(rel) > len(folder) + 1 for folder in _WS_DIRS)


def _package_path_allowed(rel: str) -> bool:
    parts = rel.split("/")
    if parts[0] in {"releases", "cq_ci"}:
        return False
    if any(part in {"__pycache__", ".git"} for part in parts):
        return False
    if parts[-1] in _PACKAGE_EXCLUDED_NAMES or Path(parts[-1]).suffix in _PACKAGE_EXCLUDED_SUFFIXES:
        return False
    return True


# ---------------------------------------------------------------- 导出收集


def _collect_package_rels(package_dir: Path) -> list[str]:
    if not package_dir.is_dir():
        return []
    out: list[str] = []
    for path in sorted(package_dir.rglob("*")):
        if not path.is_file() or path.is_symlink():
            continue
        rel = path.relative_to(package_dir).as_posix()
        if _package_path_allowed(rel):
            out.append(rel)
    return out


def _collect_workspace_rels(
    kind: str,
    workspace_dir: Path,
    *,
    include_metrics: bool,
    include_runs: bool,
) -> list[str]:
    if not workspace_dir.is_dir():
        return []
    files = _DOMAIN_WS_FILES if kind == KIND_DOMAIN else _IMPORTED_WS_FILES
    out: list[str] = []
    for name in sorted(files):
        if name == _METRICS_FILE and not include_metrics:
            continue
        path = workspace_dir / name
        if path.is_file() and not path.is_symlink():
            out.append(name)
    for folder in _WS_DIRS:
        if folder == _RUNS_DIR and not include_runs:
            continue
        base = workspace_dir / folder
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*")):
            if not path.is_file() or path.is_symlink():
                continue
            rel = path.relative_to(workspace_dir).as_posix()
            parts = rel.split("/")
            if any(part in {"__pycache__", ".DS_Store"} for part in parts):
                continue
            if path.suffix in _PACKAGE_EXCLUDED_SUFFIXES:
                continue
            out.append(rel)
    return sorted(dict.fromkeys(out))


def _copy_rel_files(src_root: Path, rels: list[str], dst_root: Path) -> None:
    for rel in rels:
        src = src_root / Path(*rel.split("/"))
        dst = dst_root / Path(*rel.split("/"))
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)


def _manifest_files(snapshot_root: Path, rels: list[str]) -> list[dict[str, str]]:
    return [
        {"path": rel, "sha256": _sha256_file(snapshot_root / Path(*rel.split("/")))}
        for rel in sorted(rels)
    ]


def _active_release(name: str, domains_root: Path) -> str | None:
    try:
        from domains.registry import installed_record

        record = installed_record(name, root=domains_root) or {}
    except Exception:  # noqa: BLE001
        record = {}
    active = record.get("release_version") or record.get("version")
    try:
        from domain_center import store as dc_store

        entry = dc_store.registry_entry(name) or {}
        active = entry.get("installed_release") or entry.get("current_release") or active
    except Exception:  # noqa: BLE001
        pass
    return str(active) if active else None


def _line_count(path: Path) -> int:
    if not path.is_file():
        return 0
    try:
        return sum(1 for line in path.read_text(encoding="utf-8", errors="replace").splitlines() if line.strip())
    except OSError:
        return 0


def _json_list_count(path: Path, key: str) -> int:
    if not path.is_file():
        return 0
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0
    if not isinstance(data, dict):
        return 0
    value = data.get(key)
    return len(value) if isinstance(value, list) else 0


def _analyze_workspace(workspace_dir: Path) -> dict[str, Any]:
    """汇总工作区资产条目数（只读；坏文件按 0 计，不抛异常）。"""
    extraction_statuses: dict[str, int] = {}
    drafts_path = workspace_dir / "extraction_drafts.json"
    if drafts_path.is_file():
        try:
            drafts = json.loads(drafts_path.read_text(encoding="utf-8"))
            items = drafts.get("extracts") if isinstance(drafts, dict) else None
            if isinstance(items, list):
                for item in items:
                    if isinstance(item, dict):
                        key = str(item.get("status") or "unknown")
                        extraction_statuses[key] = extraction_statuses.get(key, 0) + 1
        except (OSError, ValueError):
            pass
    proposal_statuses: dict[str, int] = {}
    proposals_path = workspace_dir / "ontology_proposals.json"
    if proposals_path.is_file():
        try:
            data = json.loads(proposals_path.read_text(encoding="utf-8"))
            items = data.get("proposals") if isinstance(data, dict) else None
            if isinstance(items, list):
                for item in items:
                    if isinstance(item, dict):
                        key = str(item.get("status") or "unknown")
                        proposal_statuses[key] = proposal_statuses.get(key, 0) + 1
        except (OSError, ValueError):
            pass
    runs_dir = workspace_dir / _RUNS_DIR
    runs = sum(1 for path in runs_dir.rglob("*") if path.is_file()) if runs_dir.is_dir() else 0
    cq_ci_dir = workspace_dir / "cq_ci"
    cq_ci_files = sum(1 for path in cq_ci_dir.rglob("*") if path.is_file()) if cq_ci_dir.is_dir() else 0
    return {
        "cq_cases": _json_list_count(workspace_dir / "cq_set.json", "cases"),
        "cq_audit_lines": _line_count(workspace_dir / "cq_set.audit.jsonl"),
        "cq_requirements": _json_list_count(workspace_dir / "cq_requirements.json", "items"),
        "advice_requirements": _json_list_count(
            workspace_dir / "ontology_improvement_requirements.json", "items",
        ),
        "extraction_drafts": _json_list_count(workspace_dir / "extraction_drafts.json", "extracts"),
        "extraction_draft_statuses": extraction_statuses,
        "proposals": _json_list_count(workspace_dir / "ontology_proposals.json", "proposals"),
        "proposal_statuses": proposal_statuses,
        "training_log_lines": _line_count(workspace_dir / "training_log.jsonl"),
        "metrics_lines": _line_count(workspace_dir / _METRICS_FILE),
        "ontology_audit_lines": _line_count(workspace_dir / "ontology.audit.jsonl"),
        "session_graph_audit_lines": _line_count(workspace_dir / "session_graph.audit.jsonl"),
        "runs": runs,
        "cq_ci_files": cq_ci_files,
        "has_cq_set": (workspace_dir / "cq_set.json").is_file(),
        "has_cq_prompts": (workspace_dir / "cq_prompts.json").is_file(),
        "has_advice_prompts": (workspace_dir / "ontology_advice_prompts.json").is_file(),
    }


def _export_result(
    *,
    kind: str,
    filename: str,
    manifest: dict[str, Any],
    package_rels: list[str],
    workspace_rels: list[str],
    snap_package: Path,
    snap_workspace: Path,
) -> dict[str, Any]:
    manifest_bytes = json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8")
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json", manifest_bytes)
        if kind == KIND_DOMAIN:
            zf.writestr("package/", b"")
        zf.writestr("workspace/", b"")
        for rel in package_rels:
            zf.write(snap_package / Path(*rel.split("/")), f"package/{rel}")
        for rel in workspace_rels:
            zf.write(snap_workspace / Path(*rel.split("/")), f"workspace/{rel}")
    options = manifest["options"]
    return {
        "kind": kind,
        "filename": filename,
        "content": buffer.getvalue(),
        "manifest": manifest,
        "file_count": len(package_rels) + len(workspace_rels) + 1,
        "package_files": len(package_rels),
        "workspace_files": len(workspace_rels),
        "options": options,
        "not_included": _not_included(options),
        "assets": _analyze_workspace(snap_workspace),
    }


def export_bundle(
    kind: str,
    target: str,
    *,
    include_metrics: bool = True,
    include_runs: bool = True,
    domains_root: str | os.PathLike | None = None,
    workspaces_root: str | os.PathLike | None = None,
) -> dict[str, Any]:
    """按来源导出迁移包；kind 为 ``domain-bundle`` / ``imported-workspace-bundle``。"""
    if kind not in {KIND_DOMAIN, KIND_WORKSPACE}:
        raise BundleError("BUNDLE_SCHEMA_INVALID", f"未知迁移包类型：{kind!r}")
    options = {
        "include_metrics": bool(include_metrics),
        "include_runs": bool(include_runs),
    }
    if kind == KIND_DOMAIN:
        return _export_domain(
            str(target or ""), options, domains_root=domains_root, workspaces_root=workspaces_root,
        )
    return _export_workspace(
        str(target or ""), options, domains_root=domains_root, workspaces_root=workspaces_root,
    )


def export_domain_bundle(
    name: str,
    *,
    include_metrics: bool = True,
    include_runs: bool = True,
    domains_root: str | os.PathLike | None = None,
    workspaces_root: str | os.PathLike | None = None,
) -> dict[str, Any]:
    return export_bundle(
        KIND_DOMAIN, name,
        include_metrics=include_metrics, include_runs=include_runs,
        domains_root=domains_root, workspaces_root=workspaces_root,
    )


def export_workspace_bundle(
    workspace_id: str,
    *,
    include_metrics: bool = True,
    include_runs: bool = True,
    domains_root: str | os.PathLike | None = None,
    workspaces_root: str | os.PathLike | None = None,
) -> dict[str, Any]:
    return export_bundle(
        KIND_WORKSPACE, workspace_id,
        include_metrics=include_metrics, include_runs=include_runs,
        domains_root=domains_root, workspaces_root=workspaces_root,
    )


def _export_domain(
    name: str,
    options: dict[str, bool],
    *,
    domains_root: str | os.PathLike | None,
    workspaces_root: str | os.PathLike | None,
) -> dict[str, Any]:
    from config import ConfigError, check_domain_name

    try:
        name = check_domain_name(name)
    except ConfigError as exc:
        raise BundleError(
            "BUNDLE_SCHEMA_INVALID", f"领域包名不合法：{exc}",
            "请传入已安装领域包名（列表见 GET /api/domains）。",
            status_code=404,
        ) from exc
    d_root = _domains_root(domains_root)
    w_root = _workspaces_root(workspaces_root)
    package_dir = d_root / name
    workspace_dir = w_root / name
    if name.startswith((".", "_")) or not (package_dir / "__init__.py").is_file():
        raise BundleError(
            "DOMAIN_NOT_FOUND", f"未安装领域：{name}",
            "请确认领域包已安装。", status_code=404,
        )

    from domains.registry import package_content_hash
    from materials.store import materials_fingerprint

    pkg_rels = _collect_package_rels(package_dir)
    ws_rels = _collect_workspace_rels(
        KIND_DOMAIN, workspace_dir,
        include_metrics=options["include_metrics"], include_runs=options["include_runs"],
    )
    with tempfile.TemporaryDirectory(prefix="oa-bundle-export-") as tmp:
        tmp_path = Path(tmp)
        snap_package = tmp_path / "package"
        snap_workspace = tmp_path / "workspace"
        snap_package.mkdir()
        snap_workspace.mkdir()
        _copy_rel_files(package_dir, pkg_rels, snap_package)
        _copy_rel_files(workspace_dir, ws_rels, snap_workspace)

        content_id = f"sha256:{package_content_hash(snap_package)}"
        materials_id = materials_fingerprint(snap_package)
        manifest = {
            "schema_version": SCHEMA_VERSION,
            "kind": KIND_DOMAIN,
            "exported_at": _now(),
            "package_name": name,
            "source": {
                "content_id": content_id,
                "materials_id": materials_id,
                "active_release": _active_release(name, d_root),
            },
            "package": {
                "content_id": content_id,
                "files": _manifest_files(snap_package, pkg_rels),
            },
            "workspace": {
                "ontology_id": name,
                "files": _manifest_files(snap_workspace, ws_rels),
            },
            "options": options,
        }
        filename = f"{name}-bundle-{_date_stamp()}.zip"
        return _export_result(
            kind=KIND_DOMAIN,
            filename=filename,
            manifest=manifest,
            package_rels=pkg_rels,
            workspace_rels=ws_rels,
            snap_package=snap_package,
            snap_workspace=snap_workspace,
        )


def _export_workspace(
    workspace_id: str,
    options: dict[str, bool],
    *,
    domains_root: str | os.PathLike | None,
    workspaces_root: str | os.PathLike | None,
) -> dict[str, Any]:
    from api import workspaces

    ws_id = str(workspace_id or "")
    if (not _WORKSPACE_ID_RE.fullmatch(ws_id) or ws_id.startswith("_")):
        raise BundleError("WORKSPACE_NOT_FOUND", "工作区不存在", status_code=404)
    w_root = _workspaces_root(workspaces_root)
    workspace_dir = w_root / ws_id
    meta_path = workspace_dir / "meta.json"
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        meta = None
    if not isinstance(meta, dict):
        raise BundleError("WORKSPACE_NOT_FOUND", "工作区不存在", status_code=404)
    source = workspace_dir / "source.owl"
    if not source.is_file() or source.is_symlink():
        raise BundleError(
            "BUNDLE_META_INVALID",
            "源工作区缺少 source.owl，无法导出完整迁移包",
            "请先重新导入同一份本体恢复源文件，再导出完整迁移包。",
        )
    if str(meta.get("id") or ws_id) != ws_id:
        raise BundleError(
            "BUNDLE_META_INVALID", "meta.json 中的 id 与工作区目录不一致",
            "请在源环境重新导出迁移包。",
        )
    source_bytes = source.read_bytes()
    source_hash = workspaces.content_hash(source_bytes)
    current_hash = meta.get("current_content_hash")
    if current_hash and current_hash != source_hash:
        raise BundleError(
            "BUNDLE_META_INVALID",
            "meta.json 的 current_content_hash 与 source.owl 字节哈希不一致",
            "请在源环境核对后重新导出迁移包。",
        )
    content_hash = meta.get("content_hash") or current_hash or source_hash
    display_name = str(meta.get("display_name") or ws_id)
    original_filename = str(meta.get("original_filename") or "source.owl")
    ws_rels = _collect_workspace_rels(
        KIND_WORKSPACE, workspace_dir,
        include_metrics=options["include_metrics"], include_runs=options["include_runs"],
    )
    with tempfile.TemporaryDirectory(prefix="oa-bundle-export-") as tmp:
        tmp_path = Path(tmp)
        snap_package = tmp_path / "package"
        snap_workspace = tmp_path / "workspace"
        snap_package.mkdir()
        snap_workspace.mkdir()
        _copy_rel_files(workspace_dir, ws_rels, snap_workspace)
        manifest = {
            "schema_version": SCHEMA_VERSION,
            "kind": KIND_WORKSPACE,
            "exported_at": _now(),
            "workspace_id": ws_id,
            "display_name": display_name,
            "original_filename": original_filename,
            "content_hash": content_hash,
            "workspace": {
                "ontology_id": ws_id,
                "files": _manifest_files(snap_workspace, ws_rels),
            },
            "options": options,
        }
        filename = f"{_safe_filename_part(display_name, ws_id)}-bundle-{_date_stamp()}.zip"
        return _export_result(
            kind=KIND_WORKSPACE,
            filename=filename,
            manifest=manifest,
            package_rels=[],
            workspace_rels=ws_rels,
            snap_package=snap_package,
            snap_workspace=snap_workspace,
        )


# ---------------------------------------------------------------- 导入预检


def _safe_extract_bundle(zip_path: Path, dest: Path) -> Path:
    """安全解压迁移包并定位顶层根目录。"""
    from domain_center.store import StoreError, _safe_extract_zip

    try:
        with zipfile.ZipFile(zip_path) as zf:
            names = [info.filename for info in zf.infolist()]
    except (OSError, zipfile.BadZipFile) as exc:
        raise BundleError(
            "BUNDLE_SCHEMA_INVALID", f"不是合法 zip：{exc}",
            "迁移包可能损坏，请在源环境重新导出后重试。",
        ) from exc
    if any("\\" in name for name in names):
        raise BundleError("BUNDLE_UNSAFE", "zip 中包含非 POSIX 路径分隔符", None)
    if "manifest.json" not in names:
        raise BundleError(
            "BUNDLE_SCHEMA_INVALID", "迁移包缺少顶层 manifest.json",
            "请在兼容版本环境重新导出迁移包。",
        )
    try:
        root = _safe_extract_zip(zip_path, dest)
    except StoreError as exc:
        if exc.code in {"UNSAFE_ARTIFACT", "ARTIFACT_TOO_LARGE"}:
            raise BundleError("BUNDLE_UNSAFE", exc.detail, None) from exc
        raise BundleError(
            "BUNDLE_SCHEMA_INVALID", f"迁移包不是合法 zip：{exc.detail}",
            "迁移包可能损坏，请在源环境重新导出后重试。",
        ) from exc
    except (zipfile.BadZipFile, OSError, RuntimeError, ValueError) as exc:
        raise BundleError(
            "BUNDLE_SCHEMA_INVALID", f"迁移包读取失败：{exc}",
            "迁移包可能损坏，请在源环境重新导出后重试。",
        ) from exc
    for path in root.rglob("*"):
        if path.is_symlink():
            raise BundleError("BUNDLE_UNSAFE", f"迁移包中包含符号链接：{path.name}", None)
    return root


def _load_manifest(root: Path) -> dict[str, Any]:
    manifest_path = root / "manifest.json"
    if not manifest_path.is_file():
        raise BundleError("BUNDLE_SCHEMA_INVALID", "迁移包缺少 manifest.json", "请在兼容版本环境重新导出迁移包。")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise BundleError(
            "BUNDLE_SCHEMA_INVALID", f"manifest.json 不是合法 JSON：{exc}",
            "请在兼容版本环境重新导出迁移包。",
        ) from exc
    if not isinstance(manifest, dict):
        raise BundleError("BUNDLE_SCHEMA_INVALID", "manifest.json 顶层必须是对象", "请在兼容版本环境重新导出迁移包。")
    version = manifest.get("schema_version")
    if isinstance(version, bool) or version != SCHEMA_VERSION:
        raise BundleError(
            "BUNDLE_SCHEMA_INVALID",
            f"迁移包版本不兼容：仅支持 schema_version={SCHEMA_VERSION}，实际为 {version!r}",
            "请在兼容版本环境重新导出迁移包。",
            extra={"schema_version": version},
        )
    kind = manifest.get("kind")
    if kind not in {KIND_DOMAIN, KIND_WORKSPACE}:
        raise BundleError(
            "BUNDLE_SCHEMA_INVALID", f"未知迁移包类型：{kind!r}",
            "请在兼容版本环境重新导出迁移包。",
            extra={"kind": kind},
        )
    entries = {path.name for path in root.iterdir()}
    allowed = {"manifest.json", "workspace"} | ({"package"} if kind == KIND_DOMAIN else set())
    extra = sorted(entries - allowed)
    if extra:
        raise BundleError(
            "BUNDLE_SCHEMA_INVALID", f"迁移包包含未约定的顶层条目：{', '.join(extra)}",
            "请在兼容版本环境重新导出迁移包。",
        )
    if "workspace" not in entries or not (root / "workspace").is_dir():
        raise BundleError("BUNDLE_SCHEMA_INVALID", "迁移包缺少 workspace/ 目录", "请在兼容版本环境重新导出迁移包。")
    if kind == KIND_DOMAIN and (not (root / "package").is_dir()):
        raise BundleError("BUNDLE_SCHEMA_INVALID", "domain-bundle 缺少 package/ 目录", "请在兼容版本环境重新导出迁移包。")
    if kind == KIND_WORKSPACE and "package" in entries:
        raise BundleError("BUNDLE_SCHEMA_INVALID", "imported-workspace-bundle 不应包含 package/ 目录", "请在兼容版本环境重新导出迁移包。")
    if not isinstance(manifest.get("exported_at"), str) or not str(manifest.get("exported_at")).strip():
        raise BundleError("BUNDLE_SCHEMA_INVALID", "manifest.json 缺少 exported_at", "请在兼容版本环境重新导出迁移包。")
    options = manifest.get("options")
    if not isinstance(options, dict) or not isinstance(options.get("include_metrics"), bool) or not isinstance(options.get("include_runs"), bool):
        raise BundleError(
            "BUNDLE_SCHEMA_INVALID", "manifest.json 的 options 必须含布尔值 include_metrics / include_runs",
            "请在兼容版本环境重新导出迁移包。",
        )
    return manifest


def _parse_file_map(value: Any, label: str) -> dict[str, str]:
    if not isinstance(value, list):
        raise BundleError("BUNDLE_SCHEMA_INVALID", f"manifest.{label} 必须是文件数组", "请在兼容版本环境重新导出迁移包。")
    out: dict[str, str] = {}
    for item in value:
        if not isinstance(item, dict):
            raise BundleError("BUNDLE_SCHEMA_INVALID", f"manifest.{label} 条目必须是对象", "请在兼容版本环境重新导出迁移包。")
        rel = _check_rel_path(item.get("path"), f"{label}[].path")
        digest = item.get("sha256")
        if not isinstance(digest, str) or not _SHA256_RE.fullmatch(digest):
            raise BundleError("BUNDLE_SCHEMA_INVALID", f"manifest.{label} 中 {rel} 的 sha256 不合法", "请在兼容版本环境重新导出迁移包。")
        if rel in out:
            raise BundleError("BUNDLE_SCHEMA_INVALID", f"manifest.{label} 中路径重复：{rel}", "请在兼容版本环境重新导出迁移包。")
        out[rel] = digest.lower()
    return out


def _actual_files(base: Path) -> set[str]:
    out: set[str] = set()
    if not base.is_dir():
        return out
    for path in base.rglob("*"):
        if path.is_symlink():
            raise BundleError("BUNDLE_UNSAFE", f"迁移包中包含符号链接：{path.name}", None)
        if path.is_file():
            out.add(path.relative_to(base).as_posix())
    return out


def _verify_tree(base: Path, declared: dict[str, str], label: str) -> None:
    actual = _actual_files(base)
    listed = set(declared)
    missing = sorted(listed - actual)
    if missing:
        raise BundleError(
            "BUNDLE_CHECKSUM_MISMATCH",
            f"{label}/ 缺少 manifest 列出的文件：{missing[0]}",
            "迁移包可能已损坏，请重新导出。",
            extra={"path": missing[0]},
        )
    extra = sorted(actual - listed)
    if extra:
        raise BundleError(
            "BUNDLE_SCHEMA_INVALID",
            f"{label}/ 包含 manifest 未列出的文件：{extra[0]}",
            "请在兼容版本环境重新导出迁移包。",
            extra={"path": extra[0]},
        )
    for rel in sorted(listed):
        actual_hash = _sha256_file(base / Path(*rel.split("/")))
        if actual_hash != declared[rel]:
            raise BundleError(
                "BUNDLE_CHECKSUM_MISMATCH",
                f"文件校验和不一致：{label}/{rel}",
                "迁移包可能已损坏，请在源环境重新导出后重试。",
                extra={"path": f"{label}/{rel}", "expected": declared[rel], "actual": actual_hash},
            )


def _validate_bundle(root: Path, manifest: dict[str, Any]) -> dict[str, Any]:
    kind = manifest["kind"]
    workspace = manifest.get("workspace")
    if not isinstance(workspace, dict):
        raise BundleError("BUNDLE_SCHEMA_INVALID", "manifest.json 缺少 workspace 对象", "请在兼容版本环境重新导出迁移包。")
    ontology_id = workspace.get("ontology_id")
    if not isinstance(ontology_id, str) or not ontology_id.strip():
        raise BundleError("BUNDLE_SCHEMA_INVALID", "manifest.workspace.ontology_id 缺失", "请在兼容版本环境重新导出迁移包。")
    ws_map = _parse_file_map(workspace.get("files"), "workspace.files")
    for rel in ws_map:
        if not _workspace_path_allowed(kind, rel):
            raise BundleError(
                "BUNDLE_SCHEMA_INVALID", f"workspace/ 包含不允许迁移的路径：{rel}",
                "请在兼容版本环境重新导出迁移包。",
            )
    ws_dir = root / "workspace"

    if kind == KIND_DOMAIN:
        from config import ConfigError, check_domain_name
        from domains.installer import InstallError, check_rules_manifest, validate_package
        from domains.registry import package_content_hash
        from materials.store import MaterialError, materials_fingerprint, validate_integrity

        package_name = manifest.get("package_name")
        try:
            package_name = check_domain_name(package_name)
        except ConfigError as exc:
            raise BundleError(
                "BUNDLE_SCHEMA_INVALID", f"manifest.package_name 不合法：{exc}",
                "请在兼容版本环境重新导出迁移包。",
            ) from exc
        if ontology_id != package_name:
            raise BundleError(
                "BUNDLE_SCHEMA_INVALID",
                f"manifest.workspace.ontology_id（{ontology_id}）必须等于 package_name（{package_name}）",
                "请在兼容版本环境重新导出迁移包。",
            )
        package = manifest.get("package")
        if not isinstance(package, dict):
            raise BundleError("BUNDLE_SCHEMA_INVALID", "domain-bundle 缺少 package 对象", "请在兼容版本环境重新导出迁移包。")
        pkg_map = _parse_file_map(package.get("files"), "package.files")
        for rel in pkg_map:
            if not _package_path_allowed(rel):
                raise BundleError(
                    "BUNDLE_SCHEMA_INVALID", f"package/ 包含不应导出的路径：{rel}",
                    "请在兼容版本环境重新导出迁移包。",
                )
        declared_content = package.get("content_id")
        if not isinstance(declared_content, str) or not declared_content.strip():
            raise BundleError("BUNDLE_SCHEMA_INVALID", "manifest.package.content_id 缺失", "请在兼容版本环境重新导出迁移包。")
        source = manifest.get("source")
        if not isinstance(source, dict):
            raise BundleError("BUNDLE_SCHEMA_INVALID", "domain-bundle 缺少 source 对象", "请在兼容版本环境重新导出迁移包。")
        if "materials_id" not in source:
            raise BundleError("BUNDLE_SCHEMA_INVALID", "manifest.source 缺少 materials_id", "请在兼容版本环境重新导出迁移包。")
        if "active_release" not in source:
            raise BundleError("BUNDLE_SCHEMA_INVALID", "manifest.source 缺少 active_release", "请在兼容版本环境重新导出迁移包。")

        _verify_tree(ws_dir, ws_map, "workspace")
        pkg_dir = root / "package"
        _verify_tree(pkg_dir, pkg_map, "package")

        actual_content = f"sha256:{package_content_hash(pkg_dir)}"
        if declared_content != actual_content:
            raise BundleError(
                "BUNDLE_CHECKSUM_MISMATCH",
                "package.content_id 与重算内容指纹不一致",
                "迁移包可能已损坏，请在源环境重新导出后重试。",
                extra={"expected": declared_content, "actual": actual_content},
            )
        if str(source.get("content_id") or "") != declared_content:
            raise BundleError(
                "BUNDLE_CHECKSUM_MISMATCH",
                "source.content_id 与 package.content_id 不一致",
                "迁移包可能已损坏，请在源环境重新导出后重试。",
            )
        actual_materials = materials_fingerprint(pkg_dir)
        if source.get("materials_id") != actual_materials:
            raise BundleError(
                "BUNDLE_CHECKSUM_MISMATCH",
                "source.materials_id 与包内 materials/ 重算指纹不一致",
                "迁移包可能已损坏，请在源环境重新导出后重试。",
                extra={"expected": source.get("materials_id"), "actual": actual_materials},
            )

        contract_error: str | None = None
        try:
            validate_package(pkg_dir, expect_name=package_name)
        except InstallError as exc:
            contract_error = str(exc)
        if contract_error is None:
            rules = check_rules_manifest(pkg_dir)
            if not rules.get("ok"):
                detail = rules.get("error") or "；".join(
                    f"{item.get('rule') or '-'}: {item.get('detail')}"
                    for item in (rules.get("diffs") or [])
                ) or "规则清单与规则文件不一致"
                contract_error = f"规则清单与规则文件不一致：{detail}"
        if contract_error is None:
            try:
                validate_integrity(pkg_dir)
            except MaterialError as exc:
                contract_error = f"资料台账完整性校验失败：{exc}"
        if contract_error is not None:
            fixes: list[str] = []
            try:
                from domain_center import store as dc_store

                fixes = dc_store._fixes_for_errors([contract_error])
            except Exception:  # noqa: BLE001
                fixes = []
            raise BundleError(
                "BUNDLE_PACKAGE_CONTRACT_FAILED",
                f"迁移包内的领域包契约校验未通过：{contract_error}",
                "；".join(fixes) if fixes else "按契约错误明细修复迁移包内的领域包后重新导出。",
                extra={"errors": [contract_error], "fixes": fixes},
            )
        return {
            "kind": kind,
            "id": package_name,
            "package_name": package_name,
            "workspace_id": None,
            "display_name": package_name,
            "original_filename": f"{package_name}.zip",
            "content_hash": declared_content,
            "content_id": declared_content,
            "materials_id": actual_materials,
            "package_dir": pkg_dir,
            "workspace_dir": ws_dir,
            "package_files": pkg_map,
            "workspace_files": ws_map,
        }

    # imported-workspace-bundle
    from api import workspaces

    workspace_id = manifest.get("workspace_id")
    if not isinstance(workspace_id, str) or not _WORKSPACE_ID_RE.fullmatch(workspace_id):
        raise BundleError(
            "BUNDLE_SCHEMA_INVALID", "manifest.workspace_id 不合法",
            "请在兼容版本环境重新导出迁移包。",
        )
    if ontology_id != workspace_id:
        raise BundleError(
            "BUNDLE_SCHEMA_INVALID",
            f"manifest.workspace.ontology_id（{ontology_id}）必须等于 workspace_id（{workspace_id}）",
            "请在兼容版本环境重新导出迁移包。",
        )
    for field in ("display_name", "original_filename", "content_hash"):
        value = manifest.get(field)
        if not isinstance(value, str) or not value.strip():
            raise BundleError("BUNDLE_SCHEMA_INVALID", f"manifest.{field} 缺失", "请在兼容版本环境重新导出迁移包。")
    if "source.owl" not in ws_map or not (ws_dir / "source.owl").is_file():
        raise BundleError("BUNDLE_META_INVALID", "导入本体迁移包缺少 source.owl", "请在源环境重新导出迁移包。")
    if "meta.json" not in ws_map or not (ws_dir / "meta.json").is_file():
        raise BundleError("BUNDLE_META_INVALID", "导入本体迁移包缺少 meta.json", "请在源环境重新导出迁移包。")
    _verify_tree(ws_dir, ws_map, "workspace")
    try:
        meta = json.loads((ws_dir / "meta.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise BundleError("BUNDLE_META_INVALID", f"meta.json 无法解析：{exc}", "请在源环境重新核对后重新导出。") from exc
    if not isinstance(meta, dict) or str(meta.get("id") or "") != workspace_id:
        raise BundleError(
            "BUNDLE_META_INVALID",
            f"meta.json 的 id 与 workspace_id（{workspace_id}）不一致",
            "源工作区身份可能已损坏，请在源环境重新导出迁移包。",
        )
    source_bytes = (ws_dir / "source.owl").read_bytes()
    source_hash = workspaces.content_hash(source_bytes)
    if meta.get("current_content_hash") != source_hash:
        raise BundleError(
            "BUNDLE_META_INVALID",
            "meta.json 的 current_content_hash 与 source.owl 字节哈希不一致",
            "源工作区身份可能已损坏，请在源环境重新导出迁移包。",
            extra={"expected": meta.get("current_content_hash"), "actual": source_hash},
        )
    meta_content_hash = meta.get("content_hash")
    if meta_content_hash and manifest.get("content_hash") != meta_content_hash:
        raise BundleError(
            "BUNDLE_META_INVALID",
            "manifest.content_hash 与 meta.json 的 content_hash 不一致",
            "源工作区身份可能已损坏，请在源环境重新导出迁移包。",
        )
    return {
        "kind": kind,
        "id": workspace_id,
        "package_name": None,
        "workspace_id": workspace_id,
        "display_name": str(manifest.get("display_name") or workspace_id),
        "original_filename": str(manifest.get("original_filename") or "source.owl"),
        "content_hash": source_hash,
        "content_id": None,
        "materials_id": None,
        "package_dir": None,
        "workspace_dir": ws_dir,
        "package_files": {},
        "workspace_files": ws_map,
        "source_hash": source_hash,
    }


def _conflict_info(kind: str, parsed: dict[str, Any], d_root: Path, w_root: Path) -> dict[str, Any] | None:
    if kind == KIND_DOMAIN:
        name = parsed["package_name"]
        pkg_exists = (d_root / name).exists()
        ws_exists = (w_root / name).exists()
        if not pkg_exists and not ws_exists:
            return None
        what = []
        if pkg_exists:
            what.append("同名领域包")
        if ws_exists:
            what.append("同名工作区")
        return {
            "exists": True,
            "kind": kind,
            "name": name,
            "message": f"目标环境已存在{'与'.join(what)}：{name}",
            "fix": _ERROR_FIX["BUNDLE_CONFLICT"],
        }
    ws_id = parsed["workspace_id"]
    target = w_root / ws_id
    if not target.exists():
        return None
    return {
        "exists": True,
        "kind": kind,
        "name": ws_id,
        "message": f"目标环境已存在相同标识的导入本体：{ws_id}",
        "fix": _ERROR_FIX["BUNDLE_CONFLICT"],
    }


def _base_report(manifest: dict[str, Any], parsed: dict[str, Any]) -> dict[str, Any]:
    options = manifest["options"]
    ws_count = len(parsed["workspace_files"])
    pkg_count = len(parsed["package_files"])
    report: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "kind": parsed["kind"],
        "id": parsed["id"],
        "name": parsed["id"],
        "package_name": parsed["package_name"],
        "workspace_id": parsed["workspace_id"],
        "display_name": parsed["display_name"],
        "original_filename": parsed["original_filename"],
        "exported_at": manifest.get("exported_at"),
        "options": dict(options),
        "not_included": _not_included(options),
        "workspace_files": ws_count,
        "package_files": pkg_count,
        "file_count": ws_count + pkg_count,
        "assets": _analyze_workspace(parsed["workspace_dir"]),
    }
    if parsed["kind"] == KIND_DOMAIN:
        report["content_id"] = parsed["content_id"]
        report["materials_id"] = parsed["materials_id"]
        report["active_release"] = (manifest.get("source") or {}).get("active_release")
    else:
        report["content_hash"] = parsed["source_hash"]
    return report


def _stage_workspace(ws_dir: Path, rels: set[str], w_root: Path) -> Path:
    w_root.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".bundle-stage-", dir=str(w_root)))
    try:
        os.chmod(staging, 0o755)
        for rel in sorted(rels):
            src = ws_dir / Path(*rel.split("/"))
            dst = staging / Path(*rel.split("/"))
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return staging


def _verify_staged_workspace(staging: Path, declared: dict[str, str]) -> None:
    _verify_tree(staging, declared, "workspace")


def _backup_dir(root: Path) -> Path:
    return root.parent / "backups"


def _move_to_backup(target: Path, backup_root: Path, name: str) -> Path:
    from domains.installer import unique_backup_path

    backup = unique_backup_path(backup_root, name)
    os.replace(target, backup)
    return backup


def _restore_backup(target: Path, backup: Path | None, *, had_old: bool) -> None:
    try:
        if target.exists():
            shutil.rmtree(target)
    except OSError:
        pass
    if had_old and backup is not None and backup.exists():
        try:
            os.replace(backup, target)
        except OSError:
            pass


def _restore_imported_workspace(
    parsed: dict[str, Any],
    *,
    confirm_overwrite: bool,
    w_root: Path,
    preflight: bool,
    conflict: dict[str, Any] | None,
    manifest: dict[str, Any],
) -> dict[str, Any]:
    from api import workspaces

    ws_id = parsed["workspace_id"]
    ws_dir = parsed["workspace_dir"]
    ws_files: dict[str, str] = parsed["workspace_files"]
    target = w_root / ws_id
    old_existed = target.exists()

    staging = _stage_workspace(ws_dir, set(ws_files), w_root)
    try:
        _verify_staged_workspace(staging, ws_files)
        backup_path: Path | None = None
        moved_old = False
        installed_new = False
        try:
            if target.exists():
                backup_path = _move_to_backup(target, _backup_dir(w_root) / "workspaces", ws_id)
                moved_old = True
            os.replace(staging, target)
            staging = None
            installed_new = True
            # 复检：按原 id 恢复、meta.id 与 source_hash 一致、无额外文件。
            try:
                meta = json.loads((target / "meta.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                meta = None
            source = target / "source.owl"
            if not isinstance(meta, dict) or str(meta.get("id") or "") != ws_id:
                raise BundleError(
                    "BUNDLE_META_INVALID", "还原后 meta.json 与工作区身份不一致",
                    "请重新导出迁移包后重试。",
                )
            if not source.is_file():
                raise BundleError("BUNDLE_META_INVALID", "还原后缺少 source.owl", "请重新导出迁移包后重试。")
            actual_hash = workspaces.content_hash(source.read_bytes())
            if actual_hash != parsed["source_hash"] or meta.get("current_content_hash") != actual_hash:
                raise BundleError(
                    "BUNDLE_META_INVALID", "还原后 source.owl 哈希与 meta.json 不一致",
                    "请重新导出迁移包后重试。",
                )
            _verify_tree(target, ws_files, "workspace")
            options = manifest["options"]
            report = _base_report(manifest, parsed)
            report.update({
                "status": "ok",
                "preflight": False,
                "restored_files": len(ws_files),
                "overwritten": bool(old_existed),
                "backup": {"workspace": str(backup_path)} if backup_path else None,
                "activated": False,
                "current_workspace_changed": False,
                "source_hash": actual_hash,
                "content_hash": actual_hash,
                "options": dict(options),
                "not_included": _not_included(options),
            })
            return report
        except Exception:
            if installed_new and target.exists():
                shutil.rmtree(target, ignore_errors=True)
            if moved_old and backup_path is not None and backup_path.exists():
                try:
                    os.replace(backup_path, target)
                except OSError:
                    pass
            raise
    finally:
        if staging is not None and staging.exists():
            shutil.rmtree(staging, ignore_errors=True)


def _restore_domain(
    parsed: dict[str, Any],
    *,
    confirm_overwrite: bool,
    d_root: Path,
    w_root: Path,
    manifest: dict[str, Any],
) -> dict[str, Any]:
    from api import workspaces
    from cq import cq_store
    from domains.installer import InstallError, install
    from domains.registry import package_content_hash
    from materials.store import materials_fingerprint

    main_mod = _runtime()
    name = parsed["package_name"]
    ws_dir = parsed["workspace_dir"]
    pkg_dir = parsed["package_dir"]
    ws_files: dict[str, str] = parsed["workspace_files"]
    target_ws = w_root / name
    target_pkg = d_root / name
    old_ws_existed = target_ws.exists()
    old_pkg_existed = target_pkg.exists()
    installed_meta = d_root / ".installed" / f"{name}.json"
    old_installed_meta = installed_meta.read_bytes() if installed_meta.is_file() else None
    current_ptr = w_root / "_current.json"
    previous_ptr = current_ptr.read_bytes() if current_ptr.is_file() else None
    try:
        prev_handle = main_mod.DOMAINS.current()
        prev_name = prev_handle.name
    except Exception:  # noqa: BLE001
        prev_name = ""
    prev_domain_mode = bool(getattr(main_mod.DOMAINS, "in_domain_mode", lambda: True)())

    staging = _stage_workspace(ws_dir, set(ws_files), w_root)
    ws_backup: Path | None = None
    pkg_backup: Path | None = None
    moved_ws = False
    installed_ws = False
    installed_pkg = False
    activated = False
    try:
        _verify_staged_workspace(staging, ws_files)
        # 顺序：validate_package 已在预检完成 → 先还原工作区 → 再安装激活包体。
        if target_ws.exists():
            ws_backup = _move_to_backup(target_ws, _backup_dir(w_root) / "workspaces", name)
            moved_ws = True
        os.replace(staging, target_ws)
        staging = None
        installed_ws = True
        if target_pkg.exists():
            from domains.installer import unique_backup_path

            pkg_backup = unique_backup_path(_backup_dir(d_root) / "domains", name)
            os.replace(target_pkg, pkg_backup)
        audit_before = _read_bytes(target_ws / "cq_set.audit.jsonl")
        cq_set_before = _read_bytes(target_ws / "cq_set.json")

        try:
            install(pkg_dir, root=d_root, name=name, force=True, migrate_materials=False)
            installed_pkg = True
        except InstallError as exc:
            raise BundleError(
                "BUNDLE_PACKAGE_CONTRACT_FAILED",
                f"安装迁移包内的领域包失败：{exc}",
                "按契约错误明细修复迁移包内的领域包后重新导出。",
                extra={"errors": [str(exc)]},
            ) from exc

        try:
            if prev_name == name:
                handle = main_mod.DOMAINS.reload()
            else:
                handle = main_mod.DOMAINS.activate(name)
            activated = True
        except Exception as exc:  # noqa: BLE001
            raise BundleError(
                "BUNDLE_PACKAGE_CONTRACT_FAILED",
                f"迁移包内的领域包无法激活：{type(exc).__name__}: {exc}",
                "请检查迁移包内领域包的契约与运行依赖后重新导出。",
                extra={"errors": [f"{type(exc).__name__}: {exc}"]},
            ) from exc

        # 切到已安装领域后清掉导入工作区恢复指针（与 activate 端点一致）。
        workspaces.clear_current()

        # 复检：指纹一致、身份绑定到包名、CQ 未从种子重播种。
        actual_content = f"sha256:{package_content_hash(target_pkg)}"
        if actual_content != parsed["content_id"]:
            raise BundleError(
                "BUNDLE_CHECKSUM_MISMATCH",
                "还原后领域包内容指纹与 manifest 不一致",
                "迁移包可能已损坏，请重新导出后重试。",
                extra={"expected": parsed["content_id"], "actual": actual_content},
            )
        actual_materials = materials_fingerprint(target_pkg)
        if actual_materials != parsed["materials_id"]:
            raise BundleError(
                "BUNDLE_CHECKSUM_MISMATCH",
                "还原后领域包 materials_id 与 manifest 不一致",
                "迁移包可能已损坏，请重新导出后重试。",
                extra={"expected": parsed["materials_id"], "actual": actual_materials},
            )
        try:
            identity, _seed = cq_store.identity_for(name)
        except Exception:  # noqa: BLE001
            identity = name
        if identity != name:
            raise BundleError(
                "BUNDLE_META_INVALID",
                f"还原后 CQ 工作区身份未绑定到领域包：{identity}",
                "请检查目标环境是否仍有导入工作区指针后重试。",
            )
        if _read_bytes(target_ws / "cq_set.json") != cq_set_before:
            raise BundleError(
                "BUNDLE_CHECKSUM_MISMATCH",
                "还原后 cq_set.json 内容发生变化（可能被种子覆盖）",
                "请重新导出迁移包后重试。",
            )
        audit_after = _read_bytes(target_ws / "cq_set.audit.jsonl")
        if _seed_audit_lines(audit_after) > _seed_audit_lines(audit_before):
            raise BundleError(
                "BUNDLE_CHECKSUM_MISMATCH",
                "还原后出现新的 seed 审计行，cq_set.json 可能被种子覆盖",
                "请重新导出迁移包后重试。",
            )

        options = manifest["options"]
        report = _base_report(manifest, parsed)
        report.update({
            "status": "ok",
            "preflight": False,
            "restored_files": len(ws_files) + len(parsed["package_files"]),
            "overwritten": bool(old_pkg_existed or old_ws_existed),
            "backup": (
                {
                    "package": str(pkg_backup) if pkg_backup else None,
                    "workspace": str(ws_backup) if ws_backup else None,
                }
                if (pkg_backup or ws_backup) else None
            ),
            "activated": True,
            "current_domain": handle.name,
            "current_workspace_changed": True,
            "content_id": actual_content,
            "materials_id": actual_materials,
            "options": dict(options),
            "not_included": _not_included(options),
        })
        return report
    except Exception:
        # 回滚：先恢复包体与安装记录，再恢复工作区与当前指针，最后尽量还原运行态。
        if activated and previous_ptr is not None:
            try:
                current_ptr.write_bytes(previous_ptr)
            except OSError:
                pass
        if installed_pkg or target_pkg.exists():
            try:
                if target_pkg.exists():
                    shutil.rmtree(target_pkg)
            except OSError:
                pass
        if pkg_backup is not None and pkg_backup.exists():
            try:
                os.replace(pkg_backup, target_pkg)
            except OSError:
                pass
        try:
            if old_installed_meta is None:
                installed_meta.unlink(missing_ok=True)
            else:
                installed_meta.parent.mkdir(parents=True, exist_ok=True)
                installed_meta.write_bytes(old_installed_meta)
        except OSError:
            pass
        if activated:
            try:
                if previous_ptr is None:
                    current_ptr.unlink(missing_ok=True)
                else:
                    current_ptr.write_bytes(previous_ptr)
            except OSError:
                pass
            try:
                if prev_name and prev_name == name:
                    if target_pkg.exists():
                        main_mod.DOMAINS.reload()
                elif prev_name and prev_name in main_mod.DOMAINS.installed():
                    main_mod.DOMAINS.activate(prev_name)
                elif previous_ptr is not None:
                    restore = getattr(main_mod, "_restore_imported_workspace", None)
                    if callable(restore):
                        restore()
            except Exception:  # noqa: BLE001
                pass
            try:
                sync = getattr(main_mod, "_sync_runtime", None)
                if callable(sync):
                    sync(force=True)
            except Exception:  # noqa: BLE001
                pass
        if installed_ws and target_ws.exists():
            try:
                shutil.rmtree(target_ws)
            except OSError:
                pass
        if moved_ws and ws_backup is not None and ws_backup.exists():
            try:
                os.replace(ws_backup, target_ws)
            except OSError:
                pass
        if previous_ptr is not None and not current_ptr.is_file():
            try:
                current_ptr.write_bytes(previous_ptr)
            except OSError:
                pass
        raise
    finally:
        if staging is not None and staging.exists():
            shutil.rmtree(staging, ignore_errors=True)


def _seed_audit_lines(data: bytes | None) -> int:
    if not data:
        return 0
    count = 0
    for line in data.decode("utf-8", errors="replace").splitlines():
        if not line.strip():
            continue
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if isinstance(item, dict) and item.get("action") == "seed":
            count += 1
    return count


def import_bundle(
    data: bytes,
    *,
    confirm_overwrite: bool = False,
    preflight: bool = False,
    actor: str = "local-admin",
    role: str = "admin",
    domains_root: str | os.PathLike | None = None,
    workspaces_root: str | os.PathLike | None = None,
) -> dict[str, Any]:
    """导入迁移包；``preflight=True`` 只预检并返回报告，不改运行态。"""
    if not isinstance(data, (bytes, bytearray)):
        raise BundleError("BUNDLE_SCHEMA_INVALID", "上传的迁移包必须是二进制 zip", "请重新选择文件。")
    raw = bytes(data)
    if not raw:
        raise BundleError("BUNDLE_SCHEMA_INVALID", "上传的迁移包为空", "请重新选择迁移包 zip 文件。")
    if len(raw) > BUNDLE_MAX_BYTES:
        raise BundleError("BUNDLE_UNSAFE", "迁移包超过 150MB 上限，拒绝处理", None)
    d_root = _domains_root(domains_root)
    w_root = _workspaces_root(workspaces_root)
    with tempfile.TemporaryDirectory(prefix="oa-bundle-import-") as tmp:
        tmp_path = Path(tmp)
        zip_path = tmp_path / "bundle.zip"
        zip_path.write_bytes(raw)
        root = _safe_extract_bundle(zip_path, tmp_path / "extract")
        manifest = _load_manifest(root)
        parsed = _validate_bundle(root, manifest)
        conflict = _conflict_info(parsed["kind"], parsed, d_root, w_root)
        if preflight:
            report = _base_report(manifest, parsed)
            report.update({
                "preflight": True,
                "conflict": conflict,
                "will_overwrite": bool(conflict and confirm_overwrite),
                "restore": {
                    "kind": parsed["kind"],
                    "activates_domain": parsed["kind"] == KIND_DOMAIN,
                    "switches_current_workspace": parsed["kind"] == KIND_DOMAIN,
                    "current_workspace_changed": False,
                },
            })
            report["restored_files"] = 0
            return report
        if conflict and not confirm_overwrite:
            raise BundleError(
                "BUNDLE_CONFLICT",
                conflict["message"],
                conflict["fix"],
                status_code=409,
                extra={"kind": parsed["kind"], "name": parsed["id"], "conflict": True},
            )
        if parsed["kind"] == KIND_DOMAIN:
            return _restore_domain(
                parsed,
                confirm_overwrite=confirm_overwrite,
                d_root=d_root,
                w_root=w_root,
                manifest=manifest,
            )
        return _restore_imported_workspace(
            parsed,
            confirm_overwrite=confirm_overwrite,
            w_root=w_root,
            preflight=False,
            conflict=conflict,
            manifest=manifest,
        )


__all__ = [
    "BUNDLE_MAX_BYTES",
    "BundleError",
    "KIND_DOMAIN",
    "KIND_WORKSPACE",
    "SCHEMA_VERSION",
    "export_bundle",
    "export_domain_bundle",
    "export_workspace_bundle",
    "import_bundle",
]
