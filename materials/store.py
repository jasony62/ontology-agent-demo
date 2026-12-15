"""资料台账与生命周期存储（#622）：`domains/<name>/materials/`。

资产模型：
    materials/
      registry.json             台账（file_id / format / track / sha256 / convert_status / chars / tags / referenced_by）
      raw/mat_0001.<ext>        原始件（inline 轨的 read 直接读它）
      md/mat_0002.md            convert 轨产物
      derived/...               衍生视图（保留目录约定，一期不生成）

写操作一律「临时文件 + os.replace」原子落盘；registry 损坏或资料缺失会被
`validate_integrity` 拦下（安装器迁移后校验，失败中止安装）。
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from materials import transfer
from materials.transfer import (
    CONVERT_FORMATS,
    INLINE_FORMATS,
    SUPPORTED_FORMATS,
    TransferError,
    max_upload_bytes,
    sniff_format,
)

MATERIALS_DIR = "materials"
REGISTRY_FILE = "registry.json"
REGISTRY_VERSION = 1
FILE_ID_RE = re.compile(r"^mat_(\d+)$")
REQUIRED_ENTRY_KEYS = (
    "file_id", "format", "track", "sha256", "convert_status", "chars",
    "tags", "referenced_by",
)
TRACK_INLINE = "inline"
TRACK_CONVERT = "convert"


class MaterialError(ValueError):
    """资料业务错误（结构化：code / stage / extra）。"""

    def __init__(self, code: str, message: str, *, stage: str = "", **extra):
        super().__init__(message)
        self.code = code
        self.stage = stage
        self.extra = extra

    def payload(self) -> dict:
        detail: dict[str, Any] = {"code": self.code, "message": str(self)}
        if self.stage:
            detail["stage"] = self.stage
        detail.update(self.extra)
        return detail


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def materials_root(package_dir: str | os.PathLike) -> Path:
    return Path(package_dir) / MATERIALS_DIR


def registry_path(package_dir: str | os.PathLike) -> Path:
    return materials_root(package_dir) / REGISTRY_FILE


def empty_registry() -> dict:
    return {"version": REGISTRY_VERSION, "materials": []}


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        with open(tmp, "wb") as fh:
            fh.write(data)
        os.replace(tmp, path)
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass


def _atomic_write_text(path: Path, text: str) -> None:
    _atomic_write_bytes(path, text.encode("utf-8"))


def load_registry(package_dir: str | os.PathLike) -> dict:
    """读台账；缺失时返回空台账。损坏时抛 MaterialError（不静默清空）。"""
    path = registry_path(package_dir)
    if not path.is_file():
        return empty_registry()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise MaterialError("REGISTRY_CORRUPTED", f"资料台账无法解析：{exc}", stage="registry") from exc
    if not isinstance(data, dict):
        raise MaterialError("REGISTRY_CORRUPTED", "资料台账不是 JSON 对象。", stage="registry")
    items = data.get("materials")
    if not isinstance(items, list):
        raise MaterialError("REGISTRY_CORRUPTED", "资料台账缺少 materials 数组。", stage="registry")
    return {
        "version": int(data.get("version") or REGISTRY_VERSION),
        "materials": [item for item in items if isinstance(item, dict)],
    }


def save_registry(package_dir: str | os.PathLike, data: dict) -> None:
    root = materials_root(package_dir)
    root.mkdir(parents=True, exist_ok=True)
    payload = {
        "version": int(data.get("version") or REGISTRY_VERSION),
        "materials": list(data.get("materials") or []),
    }
    _atomic_write_text(
        registry_path(package_dir),
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
    )


def validate_integrity(package_dir: str | os.PathLike) -> dict:
    """安装器迁移资料后校验 registry 完整性；失败抛 MaterialError。

    校验项：registry 可解析；每条具备必填字段且 file_id 唯一合法；raw 原始件
    存在；convert 轨非 failed 的 md 产物存在；tags / referenced_by 是字符串数组。
    """
    root = materials_root(package_dir)
    if not root.exists():
        return {"ok": True, "materials": 0}
    if not registry_path(package_dir).is_file():
        raise MaterialError(
            "REGISTRY_INVALID",
            f"资料目录存在但缺少 {REGISTRY_FILE}，拒绝继续迁移/安装。",
            stage="integrity",
        )
    data = load_registry(package_dir)
    seen: set[str] = set()
    for index, item in enumerate(data["materials"]):
        missing = [key for key in REQUIRED_ENTRY_KEYS if key not in item]
        if missing:
            raise MaterialError(
                "REGISTRY_INVALID",
                f"资料台账第 {index + 1} 条缺少字段：{', '.join(missing)}",
                stage="integrity",
            )
        file_id = str(item.get("file_id") or "")
        if not FILE_ID_RE.match(file_id):
            raise MaterialError(
                "REGISTRY_INVALID", f"资料编号非法：{file_id!r}", stage="integrity",
            )
        if file_id in seen:
            raise MaterialError(
                "REGISTRY_INVALID", f"资料编号重复：{file_id}", stage="integrity",
            )
        seen.add(file_id)
        fmt = str(item.get("format") or "")
        if fmt not in SUPPORTED_FORMATS:
            raise MaterialError(
                "REGISTRY_INVALID", f"资料 {file_id} 格式非法：{fmt!r}", stage="integrity",
            )
        track = str(item.get("track") or "")
        if track not in (TRACK_INLINE, TRACK_CONVERT):
            raise MaterialError(
                "REGISTRY_INVALID", f"资料 {file_id} 处理轨非法：{track!r}", stage="integrity",
            )
        for key in ("tags", "referenced_by"):
            value = item.get(key)
            if not isinstance(value, list) or any(not isinstance(v, str) for v in value):
                raise MaterialError(
                    "REGISTRY_INVALID", f"资料 {file_id} 的 {key} 必须是字符串数组。",
                    stage="integrity",
                )
        ext = str(item.get("ext") or item.get("filename") or "")
        raw_candidates = list((root / "raw").glob(f"{file_id}.*")) if (root / "raw").is_dir() else []
        if not raw_candidates and not (root / "raw").joinpath(f"{file_id}.{fmt}").is_file():
            raise MaterialError(
                "REGISTRY_INVALID",
                f"资料 {file_id} 的原始件缺失（raw/{file_id}.*）。",
                stage="integrity",
            )
        if track == TRACK_CONVERT and str(item.get("convert_status")) not in ("failed",):
            md_file = root / "md" / f"{file_id}.md"
            if not md_file.is_file():
                raise MaterialError(
                    "REGISTRY_INVALID",
                    f"资料 {file_id} 的转换产物缺失（md/{file_id}.md）。",
                    stage="integrity",
                )
    return {"ok": True, "materials": len(seen)}


def materials_fingerprint(package_dir: str | os.PathLike | None) -> str | None:
    """资料目录内容指纹（`sha256:<hex>`）；没有 materials 目录时返回 None。

    与 `package_content_hash` 独立：资料是不可重建的运行态资产，包指纹排除它，
    发布账本用顶层 `materials_id` 单列。
    """
    if package_dir is None:
        return None
    root = materials_root(package_dir)
    if not root.is_dir():
        return None
    from domains.registry import tree_hash

    return f"sha256:{tree_hash(root)}"


def _next_id(items: list[dict]) -> str:
    highest = 0
    for item in items:
        match = FILE_ID_RE.match(str(item.get("file_id") or ""))
        if match:
            highest = max(highest, int(match.group(1)))
    return f"mat_{highest + 1:04d}"


def _normalize_tags(tags: Any) -> list[str]:
    if tags is None:
        return []
    if isinstance(tags, str):
        raw = [part.strip() for part in re.split(r"[,，]", tags)]
    elif isinstance(tags, (list, tuple, set)):
        raw = [str(part).strip() for part in tags]
    else:
        raise MaterialError("INVALID_ARGUMENT", "tags 必须是字符串数组或逗号分隔字符串。")
    out: list[str] = []
    for tag in raw:
        if not tag or tag in out:
            continue
        if len(tag) > 32:
            raise MaterialError("INVALID_ARGUMENT", f"标签过长（最多 32 字符）：{tag[:16]}…")
        out.append(tag)
    if len(out) > 20:
        raise MaterialError("INVALID_ARGUMENT", "单个资料最多 20 个标签。")
    return out


def _record_event(
    domain_name: str,
    event: str,
    content: dict,
    *,
    actor_type: str = "human",
    actor: str = "web",
) -> dict | None:
    """把资料生命周期事件写入领域训练事件流；透传 actor。"""
    name = str(domain_name or "").strip()
    if not name:
        return None
    try:
        from cq import cq_store, training_log

        ontology_id, _seed = cq_store.identity_for(name, None)
        return training_log.append_event(
            ontology_id, event, content, actor_type=actor_type or "human", actor=actor or "web",
        )
    except Exception:  # noqa: BLE001 —— 事件是旁路，不因事件失败回滚已落盘资产
        import logging

        logging.getLogger(__name__).warning(
            "资料事件写入失败：domain=%s event=%s", name, event, exc_info=True,
        )
        return None


def _ext_of(filename: str, fmt: str) -> str:
    suffix = Path(str(filename or "")).suffix.lower().lstrip(".")
    if suffix in {"markdown"}:
        suffix = "md"
    if suffix in {"htm"}:
        suffix = "html"
    return suffix or fmt


def _raw_path(package_dir: str | os.PathLike, item: dict) -> Path:
    root = materials_root(package_dir)
    file_id = str(item["file_id"])
    candidates = sorted((root / "raw").glob(f"{file_id}.*"))
    if candidates:
        return candidates[0]
    ext = str(item.get("ext") or item.get("format") or "dat")
    return root / "raw" / f"{file_id}.{ext}"


def find_material(data: dict, file_id: str) -> tuple[int, dict]:
    fid = str(file_id or "").strip()
    for index, item in enumerate(data.get("materials") or []):
        if str(item.get("file_id") or "") == fid:
            return index, item
    raise MaterialError(
        "NOT_FOUND", f"资料不存在：{fid or '（空）'}", status=404,
    )


def get_material(package_dir: str | os.PathLike, file_id: str) -> dict:
    data = load_registry(package_dir)
    _index, item = find_material(data, file_id)
    return dict(item)


def _entry_summary(item: dict) -> dict:
    return dict(item)


def list_materials(
    package_dir: str | os.PathLike,
    *,
    format: str = "",
    track: str = "",
    tag: str = "",
    status: str = "",
) -> dict:
    """资料清单（可按格式 / 轨 / 标签 / 状态过滤）。只读。"""
    data = load_registry(package_dir)
    items = [dict(item) for item in data["materials"]]
    fmt = str(format or "").strip().lower()
    trk = str(track or "").strip().lower()
    tg = str(tag or "").strip()
    st = str(status or "").strip().lower()
    if fmt:
        items = [item for item in items if item.get("format") == fmt]
    if trk:
        items = [item for item in items if item.get("track") == trk]
    if tg:
        items = [item for item in items if tg in (item.get("tags") or [])]
    if st:
        items = [item for item in items if str(item.get("convert_status")) == st]
    items.sort(key=lambda item: str(item.get("file_id") or ""))
    return {
        "count": len(items),
        "materials": items,
        "total": len(data["materials"]),
    }


def add_material(
    package_dir: str | os.PathLike,
    filename: str,
    data: bytes,
    *,
    tags: Any = None,
    domain_name: str = "",
    actor_type: str = "human",
    actor: str = "web",
) -> dict:
    """上传资料：大小上限 → 嗅探 → sha256 幂等 → 落 raw → 双轨处理 → 台账。

    返回 `{"material": item, "duplicate": bool}`。转换失败会保留 failed 台账条目
    并抛 `MaterialError(CONVERSION_FAILED, *, stage, file_id)`；不影响其他资料。
    """
    raw_name = Path(str(filename or "").strip()).name
    if not raw_name or raw_name in {".", ".."}:
        raise MaterialError("INVALID_ARGUMENT", "文件名不能为空。", stage="sniff")
    if not isinstance(data, (bytes, bytearray)):
        raise MaterialError("INVALID_ARGUMENT", "上传内容必须是字节。", stage="sniff")
    payload = bytes(data)
    limit = max_upload_bytes()
    if len(payload) > limit:
        raise MaterialError(
            "INVALID_ARGUMENT",
            f"文件超过大小上限（{len(payload)} > {limit} 字节）；"
            "可通过 ONTOLOGY_MATERIALS_MAX_BYTES 调整。",
            stage="size",
            max_bytes=limit,
            size=len(payload),
        )
    try:
        fmt = sniff_format(raw_name, payload)
    except TransferError as exc:
        raise MaterialError("INVALID_ARGUMENT", str(exc), stage=exc.stage or "sniff") from exc

    norm_tags = _normalize_tags(tags)
    digest = hashlib.sha256(payload).hexdigest()
    data_obj = load_registry(package_dir)
    for item in data_obj["materials"]:
        if str(item.get("sha256") or "") == digest:
            return {"material": dict(item), "duplicate": True}

    file_id = _next_id(data_obj["materials"])
    root = materials_root(package_dir)
    ext = _ext_of(raw_name, fmt)
    track = TRACK_CONVERT if fmt in CONVERT_FORMATS else TRACK_INLINE
    raw_path = root / "raw" / f"{file_id}.{ext}"
    _atomic_write_bytes(raw_path, payload)

    now = _now()
    entry: dict[str, Any] = {
        "file_id": file_id,
        "filename": raw_name,
        "format": fmt,
        "ext": ext,
        "track": track,
        "sha256": digest,
        "size": len(payload),
        "convert_status": "native" if track == TRACK_INLINE else "converted",
        "convert_stage": None,
        "convert_error": None,
        "chars": 0,
        "tags": norm_tags,
        "referenced_by": [],
        "created_at": now,
        "updated_at": now,
    }
    if fmt == "pdf":
        entry["note"] = "PDF 保真度有限：仅保证文字完整，不保证版式。"

    if track == TRACK_INLINE:
        try:
            content = transfer.decode_inline(fmt, payload)
        except TransferError as exc:
            # inline 解码失败在第一道 sniff 已由 decode_text 挡住，这里兜底。
            raw_path.unlink(missing_ok=True)
            raise MaterialError("INVALID_ARGUMENT", str(exc), stage=exc.stage or "decode") from exc
        entry["chars"] = len(content)
        entry["convert_status"] = "native"
        entry["convert_stage"] = "native"
    else:
        try:
            markdown = transfer.convert_to_markdown(fmt, payload, raw_name)
        except TransferError as exc:
            stage = exc.stage or fmt
            entry["convert_status"] = "failed"
            entry["convert_stage"] = stage
            entry["convert_error"] = str(exc)
            entry["chars"] = 0
            data_obj["materials"].append(entry)
            save_registry(package_dir, data_obj)
            _record_event(
                domain_name, "material_added",
                {
                    "file_id": file_id, "format": fmt, "track": track,
                    "filename": raw_name, "sha256": digest,
                },
                actor_type=actor_type, actor=actor,
            )
            raise MaterialError(
                "CONVERSION_FAILED",
                f"资料转换失败（环节：{stage}）：{exc}",
                stage=stage,
                file_id=file_id,
            ) from exc
        md_path = root / "md" / f"{file_id}.md"
        _atomic_write_text(md_path, markdown)
        entry["convert_status"] = "converted"
        entry["convert_stage"] = "converted"
        entry["chars"] = len(markdown)

    data_obj["materials"].append(entry)
    save_registry(package_dir, data_obj)
    _record_event(
        domain_name, "material_added",
        {
            "file_id": file_id, "format": fmt, "track": track,
            "filename": raw_name, "sha256": digest,
        },
        actor_type=actor_type, actor=actor,
    )
    if track == TRACK_CONVERT:
        _record_event(
            domain_name, "material_converted",
            {
                "file_id": file_id, "format": fmt,
                "status": entry["convert_status"], "stage": entry["convert_stage"] or fmt,
            },
            actor_type=actor_type, actor=actor,
        )
    return {"material": dict(entry), "duplicate": False}


def read_material(
    package_dir: str | os.PathLike,
    file_id: str,
    *,
    format: str = "",
) -> dict:
    """读资料正文：convert 轨默认读 md 产物；`format=raw` 读原始件。

    inline 轨无论是否 raw 都返回与原件逐字一致的文本（只做解码，不改写）。
    """
    data = load_registry(package_dir)
    _index, found = find_material(data, file_id)
    item = dict(found)
    root = materials_root(package_dir)
    variant = str(format or "").strip().lower()
    if variant not in {"", "raw", "md"}:
        raise MaterialError(
            "INVALID_ARGUMENT", "format 只接受 raw / md（缺省读产物）。",
        )
    track = str(item.get("track") or TRACK_INLINE)
    raw_file = _raw_path(package_dir, item)
    if not raw_file.is_file():
        raise MaterialError(
            "NOT_FOUND", f"资料 {file_id} 的原始件缺失：{raw_file.name}",
            file_id=file_id,
        )

    if track == TRACK_INLINE:
        text = transfer.decode_inline(str(item.get("format")), raw_file.read_bytes())
        return {
            "file_id": file_id,
            "format": item.get("format"),
            "track": track,
            "convert_status": item.get("convert_status"),
            "chars": len(text),
            "source": "raw",
            "content": text,
            "material": item,
        }

    md_file = root / "md" / f"{file_id}.md"
    use_raw = variant == "raw" or (variant == "" and not md_file.is_file())
    if use_raw:
        raw_bytes = raw_file.read_bytes()
        try:
            text = raw_bytes.decode("utf-8")
            encoded = "utf-8"
            base64_text = None
        except UnicodeDecodeError:
            import base64

            text = base64.b64encode(raw_bytes).decode("ascii")
            encoded = "base64"
            base64_text = True
        return {
            "file_id": file_id,
            "format": item.get("format"),
            "track": track,
            "convert_status": item.get("convert_status"),
            "chars": int(item.get("chars") or 0),
            "source": "raw",
            "encoding": encoded,
            "content": text,
            "content_base64": bool(base64_text),
            "material": item,
        }
    if variant == "md" and not md_file.is_file():
        raise MaterialError(
            "CONVERSION_FAILED",
            f"资料 {file_id} 尚无转换产物（状态：{item.get('convert_status')}）。",
            stage=str(item.get("convert_stage") or "convert"),
            file_id=file_id,
        )
    text = md_file.read_text(encoding="utf-8")
    return {
        "file_id": file_id,
        "format": item.get("format"),
        "track": track,
        "convert_status": item.get("convert_status"),
        "chars": len(text),
        "source": "md",
        "content": text,
        "material": item,
    }


def _searchable_text(package_dir: str | os.PathLike, item: dict) -> str:
    root = materials_root(package_dir)
    if str(item.get("track")) == TRACK_INLINE:
        raw_file = _raw_path(package_dir, item)
        try:
            return transfer.decode_inline(str(item.get("format")), raw_file.read_bytes())
        except Exception:  # noqa: BLE001
            return ""
    md_file = root / "md" / f"{item.get('file_id')}.md"
    try:
        return md_file.read_text(encoding="utf-8")
    except OSError:
        return ""


def search_materials(
    package_dir: str | os.PathLike,
    query: str,
    *,
    limit: int = 20,
    format: str = "",
    track: str = "",
) -> dict:
    """关键词级检索：命中文件名 / 编号 / 标签 / 正文，返回片段与命中位置。"""
    q = str(query or "").strip()
    q_lower = q.lower()
    try:
        limit_int = max(1, min(int(limit or 20), 200))
    except (TypeError, ValueError):
        limit_int = 20
    data = load_registry(package_dir)
    results: list[dict] = []
    for item in data["materials"]:
        if format and item.get("format") != str(format).strip().lower():
            continue
        if track and item.get("track") != str(track).strip().lower():
            continue
        meta = " ".join([
            str(item.get("file_id") or ""),
            str(item.get("filename") or ""),
            " ".join(item.get("tags") or []),
        ])
        body = _searchable_text(package_dir, item)
        matched_in: list[str] = []
        score = 0
        snippet = ""
        if not q_lower:
            matched_in.append("all")
            snippet = body[:120]
            score = 1
        else:
            if q_lower in meta.lower():
                matched_in.append("meta")
                score += 2
            haystack = body.lower()
            pos = haystack.find(q_lower)
            if pos >= 0:
                matched_in.append("content")
                score += 1 + min(haystack.count(q_lower), 5)
                start = max(0, pos - 40)
                end = min(len(body), pos + len(q) + 80)
                snippet = ("…" if start else "") + body[start:end] + ("…" if end < len(body) else "")
            elif not matched_in:
                continue
        results.append({
            "file_id": item.get("file_id"),
            "filename": item.get("filename"),
            "format": item.get("format"),
            "track": item.get("track"),
            "chars": item.get("chars"),
            "convert_status": item.get("convert_status"),
            "tags": item.get("tags") or [],
            "referenced_by": item.get("referenced_by") or [],
            "score": score,
            "matched_in": matched_in,
            "snippet": snippet,
        })
    results.sort(key=lambda row: (-int(row.get("score") or 0), str(row.get("file_id") or "")))
    return {
        "query": q,
        "count": len(results),
        "total": len(results),
        "materials": results[:limit_int],
        "truncated": len(results) > limit_int,
    }


def delete_material(
    package_dir: str | os.PathLike,
    file_id: str,
    *,
    domain_name: str = "",
    actor_type: str = "human",
    actor: str = "web",
) -> dict:
    """删除资料：台账 + raw + md + derived 一并移除；写 material_removed 事件。"""
    data = load_registry(package_dir)
    index, found = find_material(data, file_id)
    item = dict(found)
    root = materials_root(package_dir)
    raw_targets = sorted((root / "raw").glob(f"{file_id}.*")) if (root / "raw").is_dir() else []
    derived_targets = sorted((root / "derived").glob(f"{file_id}.*")) if (root / "derived").is_dir() else []
    for target in (
        *raw_targets,
        root / "md" / f"{file_id}.md",
        *derived_targets,
    ):
        try:
            target.unlink(missing_ok=True)
        except OSError:
            pass
    data["materials"].pop(index)
    save_registry(package_dir, data)
    _record_event(
        domain_name, "material_removed",
        {"file_id": file_id, "format": item.get("format") or ""},
        actor_type=actor_type, actor=actor,
    )
    return {"removed": True, "material": item}


def convert_material(
    package_dir: str | os.PathLike,
    file_id: str,
    *,
    domain_name: str = "",
    actor_type: str = "human",
    actor: str = "web",
    force: bool = False,
) -> dict:
    """重新执行 convert 轨转换；inline 轨明确拒绝。失败更新 failed 台账。"""
    data = load_registry(package_dir)
    index, found = find_material(data, file_id)
    item = dict(found)
    fmt = str(item.get("format") or "")
    if str(item.get("track")) != TRACK_CONVERT:
        raise MaterialError(
            "INVALID_ARGUMENT",
            f"资料 {file_id} 属于 inline 轨（{fmt}），raw 即产物，不转码。",
            stage="convert",
        )
    if item.get("convert_status") == "converted" and not force:
        return {"material": item, "converted": False, "unchanged": True}
    raw_file = _raw_path(package_dir, item)
    if not raw_file.is_file():
        raise MaterialError("NOT_FOUND", f"资料 {file_id} 的原始件缺失。", file_id=file_id)
    payload = raw_file.read_bytes()
    root = materials_root(package_dir)
    try:
        markdown = transfer.convert_to_markdown(fmt, payload, str(item.get("filename") or ""))
    except TransferError as exc:
        stage = exc.stage or fmt
        item["convert_status"] = "failed"
        item["convert_stage"] = stage
        item["convert_error"] = str(exc)
        item["updated_at"] = _now()
        data["materials"][index] = item
        save_registry(package_dir, data)
        _record_event(
            domain_name, "material_converted",
            {"file_id": file_id, "format": fmt, "status": "failed", "stage": stage},
            actor_type=actor_type, actor=actor,
        )
        raise MaterialError(
            "CONVERSION_FAILED",
            f"资料转换失败（环节：{stage}）：{exc}",
            stage=stage, file_id=file_id,
        ) from exc
    _atomic_write_text(root / "md" / f"{file_id}.md", markdown)
    item["convert_status"] = "converted"
    item["convert_stage"] = "converted"
    item["convert_error"] = None
    item["chars"] = len(markdown)
    item["updated_at"] = _now()
    data["materials"][index] = item
    save_registry(package_dir, data)
    _record_event(
        domain_name, "material_converted",
        {"file_id": file_id, "format": fmt, "status": "converted", "stage": fmt},
        actor_type=actor_type, actor=actor,
    )
    return {"material": item, "converted": True, "unchanged": False}


def update_tags(package_dir: str | os.PathLike, file_id: str, tags: Any) -> dict:
    data = load_registry(package_dir)
    index, found = find_material(data, file_id)
    item = dict(found)
    item["tags"] = _normalize_tags(tags)
    item["updated_at"] = _now()
    data["materials"][index] = item
    save_registry(package_dir, data)
    return {"material": item}


def add_reference(
    package_dir: str | os.PathLike,
    file_id: str,
    proposal_id: str,
    *,
    domain_name: str = "",
    actor_type: str = "agent",
    actor: str = "mcp",
) -> dict | None:
    """记录建议对资料的引用：更新 referenced_by 并写 material_adopted 事件。"""
    try:
        data = load_registry(package_dir)
        index, found = find_material(data, file_id)
    except MaterialError:
        return None
    item = dict(found)
    refs = list(item.get("referenced_by") or [])
    pid = str(proposal_id or "").strip()
    if pid and pid not in refs:
        refs.append(pid)
        item["referenced_by"] = refs
        item["updated_at"] = _now()
        data["materials"][index] = item
        save_registry(package_dir, data)
        _record_event(
            domain_name, "material_adopted",
            {"file_id": str(file_id), "proposal_id": pid},
            actor_type=actor_type, actor=actor,
        )
    return item


__all__ = [
    "FILE_ID_RE",
    "MATERIALS_DIR",
    "MaterialError",
    "REGISTRY_FILE",
    "TRACK_CONVERT",
    "TRACK_INLINE",
    "add_material",
    "add_reference",
    "convert_material",
    "delete_material",
    "empty_registry",
    "find_material",
    "get_material",
    "list_materials",
    "load_registry",
    "materials_fingerprint",
    "materials_root",
    "read_material",
    "registry_path",
    "save_registry",
    "search_materials",
    "update_tags",
    "validate_integrity",
]
