"""DomainProject 资料快照与发布链路（#686）。

原则：项目资料（`input/materials/`）是事实源；运行态 `domains/<name>/materials/`
只是安装副本。项目资产根传给 `materials.store` 的是 `input/`，因此复用同一套
台账与双轨转换能力，不需要第二套资料实现。

本模块负责：
    - 项目资料上传 / 从当前领域复制只读快照 / 读取 / 删除；
    - `input/materials/manifest.json` 生成与 `materials_id` 计算（排除 manifest 自身）；
    - `package.zip` 注入 `materials/` + `materials_manifest.json`；
    - 契约校验期的 materials 清单核验（存在性 / sha256 / 路径 / 孤立文件 / 指纹）；
    - `kind=material` 证据格式校验（人工审核 / artifact evidence）。
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

from materials import store as material_store
from materials.store import MaterialError

MANIFEST_FILE = "manifest.json"
PACKAGE_MANIFEST_FILE = "materials_manifest.json"
EVIDENCE_KIND = "material"
DEFAULT_POLICY = {"require_citations": False, "allow_supplement": True}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _read_json(path: Path, default: Any = None) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def input_root(project_dir: str | os.PathLike) -> Path:
    return Path(project_dir) / "input"


def materials_root(project_dir: str | os.PathLike) -> Path:
    return input_root(project_dir) / material_store.MATERIALS_DIR


def manifest_path(project_dir: str | os.PathLike) -> Path:
    return materials_root(project_dir) / MANIFEST_FILE


def _raw_snapshot_path(project_dir: Path, item: dict) -> str | None:
    try:
        raw = material_store._raw_path(input_root(project_dir), item)
    except Exception:  # noqa: BLE001
        return None
    try:
        raw.resolve().relative_to(Path(project_dir).resolve())
    except ValueError:
        return None
    return raw.relative_to(Path(project_dir)).as_posix()


def _materials_id(project_dir: Path) -> str | None:
    root = materials_root(project_dir)
    if not root.is_dir():
        return None
    try:
        registry = material_store.load_registry(input_root(project_dir))
    except MaterialError:
        return None
    if not registry.get("materials"):
        return None
    from domains.registry import tree_hash

    digest = tree_hash(root, exclude=(MANIFEST_FILE,))
    return f"sha256:{digest}"


def _material_view(project_dir: Path, item: dict) -> dict:
    origin = item.get("origin") if isinstance(item.get("origin"), dict) else {"kind": "upload"}
    return {
        **item,
        "material_id": item.get("file_id"),
        "origin": origin,
        "snapshot_path": _raw_snapshot_path(project_dir, item),
    }


def _build_manifest(project_dir: Path) -> dict:
    root = input_root(project_dir)
    try:
        registry = material_store.load_registry(root)
    except MaterialError:
        raise
    entries: list[dict] = []
    for item in sorted(registry.get("materials") or [], key=lambda row: str(row.get("file_id") or "")):
        view = _material_view(project_dir, item)
        entries.append({
            "material_id": view["material_id"],
            "filename": view.get("filename") or view["material_id"],
            "sha256": view.get("sha256"),
            "format": view.get("format"),
            "tags": list(view.get("tags") or []),
            "snapshot_path": view.get("snapshot_path"),
            "origin": view.get("origin") or {"kind": "upload"},
            "track": view.get("track"),
            "convert_status": view.get("convert_status"),
            "size": view.get("size"),
            "chars": view.get("chars"),
            "created_at": view.get("created_at"),
        })
    return {
        "project_id": project_dir.name,
        "materials_id": _materials_id(project_dir),
        "generated_at": _now(),
        "materials": entries,
    }


def sync_manifest(project_dir: str | os.PathLike, *, write: bool = True) -> dict:
    directory = Path(project_dir)
    manifest = _build_manifest(directory)
    path = manifest_path(directory)
    if write:
        _write_json(path, manifest)
    else:
        existing = _read_json(path, None)
        if existing != manifest and path.parent.is_dir():
            _write_json(path, manifest)
    return manifest


def read_manifest(project_dir: str | os.PathLike) -> dict:
    return sync_manifest(project_dir, write=False)


def project_materials_summary(project_dir: str | os.PathLike) -> dict:
    directory = Path(project_dir)
    manifest = sync_manifest(directory, write=False)
    materials = manifest.get("materials") or []
    return {
        "project_id": directory.name,
        "materials_id": manifest.get("materials_id"),
        "count": len(materials),
        "materials": materials,
    }


def list_project_materials(project_dir: str | os.PathLike) -> dict:
    directory = Path(project_dir)
    manifest = sync_manifest(directory, write=False)
    try:
        data = material_store.list_materials(input_root(directory))
    except MaterialError:
        data = {"count": 0, "total": 0, "materials": []}
    materials = [_material_view(directory, item) for item in data.get("materials") or []]
    return {
        "project_id": directory.name,
        "count": len(materials),
        "total": int(data.get("total") or len(materials)),
        "materials_id": manifest.get("materials_id"),
        "materials": materials,
    }


def get_project_material(project_dir: str | os.PathLike, material_id: str) -> dict:
    directory = Path(project_dir)
    item = material_store.get_material(input_root(directory), material_id)
    return _material_view(directory, item)


def read_project_material(project_dir: str | os.PathLike, material_id: str, *, format: str = "") -> dict:
    directory = Path(project_dir)
    result = material_store.read_material(input_root(directory), material_id, format=format)
    result = dict(result)
    result["material_id"] = material_id
    if isinstance(result.get("material"), dict):
        result["material"] = _material_view(directory, result["material"])
    return result


def _set_origin(project_dir: Path, material_id: str, origin: dict) -> None:
    data = material_store.load_registry(input_root(project_dir))
    changed = False
    for item in data.get("materials") or []:
        if str(item.get("file_id") or "") == material_id:
            item["origin"] = dict(origin)
            changed = True
            break
    if changed:
        material_store.save_registry(input_root(project_dir), data)


def add_project_material(
    project_dir: str | os.PathLike,
    filename: str,
    data: bytes,
    *,
    tags: Any = None,
    actor: str = "web",
) -> dict:
    directory = Path(project_dir)
    root = input_root(directory)
    materials_root(directory).mkdir(parents=True, exist_ok=True)
    try:
        result = material_store.add_material(
            root, filename, data, tags=tags, domain_name="", actor_type="human", actor=actor,
        )
    except MaterialError:
        # 转换失败也会留下 failed 台账条目；同步 manifest 后把错误抛给调用方。
        try:
            sync_manifest(directory)
        except Exception:  # noqa: BLE001
            pass
        raise
    item = result.get("material") or {}
    material_id = str(item.get("file_id") or "")
    if material_id:
        existing_origin = item.get("origin")
        if not isinstance(existing_origin, dict) or not existing_origin.get("kind"):
            _set_origin(directory, material_id, {"kind": "upload"})
        item = material_store.get_material(root, material_id)
    manifest = sync_manifest(directory)
    return {
        "project_id": directory.name,
        "material": _material_view(directory, item),
        "duplicate": bool(result.get("duplicate")),
        "materials_id": manifest.get("materials_id"),
    }


def copy_materials_from_domain(
    project_dir: str | os.PathLike,
    source_package_dir: str | os.PathLike,
    *,
    domain: str,
    material_ids: list[str],
    actor: str = "web",
) -> dict:
    directory = Path(project_dir)
    source_root = Path(source_package_dir)
    ids = [str(mid).strip() for mid in (material_ids or []) if str(mid).strip()]
    if not ids:
        raise MaterialError("INVALID_ARGUMENT", "material_ids 不能为空。")
    # 先完整读取所有源资料，避免中途失败留下半套快照。
    sources: list[dict] = []
    for material_id in ids:
        item = material_store.get_material(source_root, material_id)
        raw = material_store._raw_path(source_root, item)
        if not raw.is_file():
            raise MaterialError("NOT_FOUND", f"源资料原件缺失：{material_id}", file_id=material_id)
        sources.append({"material_id": material_id, "item": dict(item), "data": raw.read_bytes()})
    materials_root(directory).mkdir(parents=True, exist_ok=True)
    root = input_root(directory)
    copied: list[dict] = []
    for source in sources:
        item = source["item"]
        added = material_store.add_material(
            root,
            str(item.get("filename") or f"{source['material_id']}.{item.get('format') or 'dat'}" ),
            source["data"],
            tags=item.get("tags") or [],
            domain_name="",
            actor_type="human",
            actor=actor,
        )
        new_id = str((added.get("material") or {}).get("file_id") or "")
        if new_id:
            _set_origin(directory, new_id, {
                "kind": "domain",
                "domain": domain,
                "source_material_id": source["material_id"],
            })
            copied.append(get_project_material(directory, new_id))
    manifest = sync_manifest(directory)
    return {
        "project_id": directory.name,
        "domain": domain,
        "copied": copied,
        "count": len(copied),
        "materials_id": manifest.get("materials_id"),
    }


def delete_project_material(project_dir: str | os.PathLike, material_id: str, *, actor: str = "web") -> dict:
    directory = Path(project_dir)
    result = material_store.delete_material(
        input_root(directory), material_id, domain_name="", actor_type="human", actor=actor,
    )
    manifest = sync_manifest(directory)
    removed = result.get("material") or {}
    return {
        "project_id": directory.name,
        "removed": True,
        "material": _material_view(directory, removed) if removed else {"material_id": material_id},
        "materials_id": manifest.get("materials_id"),
    }


# ---------------------------------------------------------------- package / 校验

def package_manifest_from_project(project_manifest: dict) -> dict:
    """项目 manifest（路径 input/materials/...）→ 包内 materials_manifest.json 路径。"""
    entries = []
    for item in project_manifest.get("materials") or []:
        snapshot = str(item.get("snapshot_path") or "")
        if snapshot.startswith("input/"):
            snapshot = snapshot[len("input/"):]
        entries.append({
            "material_id": item.get("material_id"),
            "filename": item.get("filename"),
            "sha256": item.get("sha256"),
            "format": item.get("format"),
            "tags": list(item.get("tags") or []),
            "snapshot_path": snapshot,
            "origin": item.get("origin") or {"kind": "upload"},
        })
    return {
        "materials_id": project_manifest.get("materials_id"),
        "materials": entries,
    }


def inject_project_materials(project_dir: str | os.PathLike, extracted_root: Path) -> dict:
    """把项目 `input/materials/` 快照打入 package 根：`materials/` + `materials_manifest.json`。

    项目有资料时以项目快照为准（覆盖包内同名目录），保证 artifact/release 可复现。
    """
    directory = Path(project_dir)
    project_manifest = read_manifest(directory)
    entries = project_manifest.get("materials") or []
    if not entries:
        return {"injected": False, "materials_id": None, "manifest": None}
    src = materials_root(directory)
    dest = extracted_root / "materials"
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(src, dest, ignore=shutil.ignore_patterns(MANIFEST_FILE, "__pycache__"))
    package_manifest = package_manifest_from_project(project_manifest)
    _write_json(extracted_root / PACKAGE_MANIFEST_FILE, package_manifest)
    return {
        "injected": True,
        "materials_id": package_manifest.get("materials_id"),
        "manifest": package_manifest,
    }


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def validate_package_materials(package_root: Path) -> dict:
    """核验 package 根内的 `materials/` 与 `materials_manifest.json`。

    返回 `{ok, errors, materials_id, materials_count, manifest}`。
    没有资料快照（无目录无清单）合法，materials_id=None。
    """
    root = Path(package_root).resolve()
    manifest_file = root / PACKAGE_MANIFEST_FILE
    materials_dir = root / material_store.MATERIALS_DIR
    errors: list[str] = []
    manifest: dict | None = None
    computed_id: str | None = None
    count = 0

    has_dir = materials_dir.exists()
    has_manifest = manifest_file.is_file()
    if not has_dir and not has_manifest:
        return {"ok": True, "errors": [], "materials_id": None, "materials_count": 0, "manifest": None}
    if has_dir and not has_manifest:
        errors.append("包内存在 materials/ 但缺少 materials_manifest.json")
    if has_manifest and not has_dir:
        errors.append("包内存在 materials_manifest.json 但缺少 materials/ 目录")
    if has_manifest:
        manifest = _read_json(manifest_file, None)
        if not isinstance(manifest, dict):
            errors.append("materials_manifest.json 不是合法 JSON 对象")
            manifest = None
    material_entries = []
    if isinstance(manifest, dict):
        material_entries = manifest.get("materials")
        if not isinstance(material_entries, list):
            errors.append("materials_manifest.json 缺少 materials 数组")
            material_entries = []
        declared_id = manifest.get("materials_id")
        if declared_id is not None and not isinstance(declared_id, str):
            errors.append("materials_manifest.json 的 materials_id 必须是字符串或 null")
    if has_dir:
        # 1) 结构 / 路径 / sha256 / 重复 / 孤立文件
        seen_ids: set[str] = set()
        referenced_paths: set[Path] = set()
        for index, entry in enumerate(material_entries):
            if not isinstance(entry, dict):
                errors.append(f"materials_manifest 第 {index + 1} 条不是对象")
                continue
            material_id = str(entry.get("material_id") or "")
            if not material_store.FILE_ID_RE.match(material_id):
                errors.append(f"materials_manifest 第 {index + 1} 条 material_id 非法：{material_id!r}")
            elif material_id in seen_ids:
                errors.append(f"materials_manifest 中 material_id 重复：{material_id}")
            else:
                seen_ids.add(material_id)
            snapshot = str(entry.get("snapshot_path") or "").strip()
            if not snapshot:
                errors.append(f"资料 {material_id or index + 1} 缺少 snapshot_path")
                continue
            posix = PurePosixPath(snapshot.replace("\\", "/"))
            if posix.is_absolute() or ".." in posix.parts:
                errors.append(f"资料 {material_id} 的 snapshot_path 越界或为绝对路径：{snapshot}")
                continue
            target = (root / Path(*posix.parts)).resolve()
            try:
                target.relative_to(root)
            except ValueError:
                errors.append(f"资料 {material_id} 的 snapshot_path 越界：{snapshot}")
                continue
            # 路径中不允许符号链接
            probe = root
            symlink_bad = False
            for part in posix.parts:
                probe = probe / part
                if probe.is_symlink():
                    symlink_bad = True
                    break
            if symlink_bad:
                errors.append(f"资料 {material_id} 的 snapshot_path 包含符号链接：{snapshot}")
                continue
            if not target.is_file():
                errors.append(f"资料 {material_id} 的清单文件不存在：{snapshot}")
                continue
            referenced_paths.add(target)
            expected_sha = str(entry.get("sha256") or "").strip().lower()
            actual_sha = _sha256_file(target)
            if not expected_sha or expected_sha != actual_sha:
                errors.append(f"资料 {material_id} 的 sha256 与文件不一致（声明 {expected_sha or '空'}，实际 {actual_sha}）")
        # 2) materials/raw 下不允许有清单未列出的孤立文件
        raw_dir = materials_dir / "raw"
        if raw_dir.is_dir():
            for file in sorted(raw_dir.rglob("*")):
                if file.is_file() and file.resolve() not in referenced_paths:
                    errors.append(f"materials/raw 存在清单未列出的孤立文件：{file.relative_to(root).as_posix()}")
        # 3) 复用材料台账完整性（registry/raw/md/必填字段）
        try:
            integrity = material_store.validate_integrity(root)
            count = int(integrity.get("materials") or 0)
        except MaterialError as exc:
            errors.append(f"资料台账完整性校验失败：{exc}")
        # 4) manifest 与 registry 对应（无遗漏 / 无重复）
        try:
            registry = material_store.load_registry(root)
            reg_by_id = {str(item.get("file_id")): item for item in registry.get("materials") or []}
            for material_id in seen_ids:
                if material_id not in reg_by_id:
                    errors.append(f"materials_manifest 的资料 {material_id} 未登记在 materials/registry.json")
                    continue
                entry = next((e for e in material_entries if isinstance(e, dict) and e.get("material_id") == material_id), {})
                if str(entry.get("sha256") or "") != str(reg_by_id[material_id].get("sha256") or ""):
                    errors.append(f"资料 {material_id} 的 sha256 与 registry.json 不一致")
            for reg_id in reg_by_id:
                if reg_id not in seen_ids:
                    errors.append(f"materials/registry.json 中的资料 {reg_id} 未列入 materials_manifest.json")
        except MaterialError as exc:
            errors.append(f"资料台账无法读取：{exc}")
        # 5) materials_id 由包内 materials/ 重算（排除 manifest 自身；包内 manifest 在根目录）
        if materials_dir.is_dir():
            computed_id = material_store.materials_fingerprint(root)
        if isinstance(manifest, dict):
            declared_id = manifest.get("materials_id")
            if material_entries and not computed_id:
                errors.append("包内资料缺少可重算的 materials_id")
            elif declared_id != computed_id:
                errors.append(f"materials_id 重算不一致：清单 {declared_id or 'null'}，实际 {computed_id or 'null'}")
        elif material_entries:
            errors.append("缺少 materials_manifest.json，无法核对 materials_id")
    return {
        "ok": not errors,
        "errors": errors,
        "materials_id": computed_id,
        "materials_count": count,
        "manifest": manifest,
    }


# ---------------------------------------------------------------- 证据

def normalize_policy(raw: Any) -> dict:
    incoming = raw if isinstance(raw, dict) else {}
    policy = dict(DEFAULT_POLICY)
    for key in ("require_citations", "allow_supplement"):
        if key in incoming:
            value = incoming.get(key)
            policy[key] = value if isinstance(value, bool) else str(value).strip().lower() in {"1", "true", "yes", "on"}
    return policy


def validate_evidence(
    project_dir: str | os.PathLike,
    evidence: Any,
    *,
    brief: dict | None = None,
    require_for_approve: bool = False,
) -> list[dict]:
    """校验 `kind=material` 证据：资料存在、sha256 一致、locator/quote 非空。"""
    directory = Path(project_dir)
    if evidence is None:
        items: list = []
    elif isinstance(evidence, list):
        items = evidence
    else:
        raise MaterialError("INVALID_ARGUMENT", "evidence 必须是数组。", stage="evidence")
    policy = normalize_policy((brief or {}).get("materials_policy"))
    brief_refs = []
    for ref in (brief or {}).get("materials") or []:
        if isinstance(ref, dict):
            mid = str(ref.get("material_id") or "").strip()
        else:
            mid = str(ref).strip()
        if mid:
            brief_refs.append(mid)
    normalized: list[dict] = []
    for index, raw in enumerate(items):
        if not isinstance(raw, dict):
            raise MaterialError("INVALID_ARGUMENT", f"证据第 {index + 1} 条必须是对象。", stage="evidence")
        kind = str(raw.get("kind") or "").strip()
        if kind != EVIDENCE_KIND:
            raise MaterialError(
                "INVALID_ARGUMENT",
                f"证据第 {index + 1} 条 kind 必须是 material，实际为 {kind!r}。",
                stage="evidence",
            )
        material_id = str(raw.get("material_id") or "").strip()
        if not material_id:
            raise MaterialError("INVALID_ARGUMENT", f"证据第 {index + 1} 条缺少 material_id。", stage="evidence")
        try:
            material = get_project_material(directory, material_id)
        except MaterialError as exc:
            raise MaterialError(
                "INVALID_ARGUMENT",
                f"证据引用的项目资料不存在：{material_id}",
                stage="evidence",
                material_id=material_id,
            ) from exc
        sha = str(raw.get("sha256") or "").strip().lower()
        if not sha or sha != str(material.get("sha256") or "").strip().lower():
            raise MaterialError(
                "INVALID_ARGUMENT",
                f"证据 {material_id} 的 sha256 与项目资料不一致。",
                stage="evidence",
                material_id=material_id,
            )
        locator = str(raw.get("locator") or "").strip()
        quote = str(raw.get("quote") or "").strip()
        if not locator:
            raise MaterialError("INVALID_ARGUMENT", f"证据 {material_id} 缺少 locator。", stage="evidence")
        if not quote:
            raise MaterialError("INVALID_ARGUMENT", f"证据 {material_id} 缺少 quote。", stage="evidence")
        if policy.get("allow_supplement") is False and brief_refs and material_id not in brief_refs:
            raise MaterialError(
                "INVALID_ARGUMENT",
                f"brief 的 materials_policy 不允许补充资料，证据 {material_id} 未列入 brief.materials。",
                stage="evidence",
            )
        normalized.append({
            "kind": EVIDENCE_KIND,
            "material_id": material_id,
            "sha256": sha,
            "locator": locator,
            "quote": quote,
        })
    if require_for_approve and policy.get("require_citations") and not normalized:
        raise MaterialError(
            "INVALID_ARGUMENT",
            "brief 的 materials_policy.require_citations=true，批准需要至少一条 kind=material 证据。",
            stage="evidence",
        )
    return normalized


__all__ = [
    "DEFAULT_POLICY",
    "EVIDENCE_KIND",
    "MANIFEST_FILE",
    "PACKAGE_MANIFEST_FILE",
    "add_project_material",
    "copy_materials_from_domain",
    "delete_project_material",
    "get_project_material",
    "inject_project_materials",
    "input_root",
    "list_project_materials",
    "manifest_path",
    "materials_root",
    "normalize_policy",
    "package_manifest_from_project",
    "project_materials_summary",
    "read_manifest",
    "read_project_material",
    "sync_manifest",
    "validate_evidence",
    "validate_package_materials",
]
