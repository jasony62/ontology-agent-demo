"""发布清单与内容身份（#560 / #561 / #563）。

这里只做一件事：把「发布版本」与「内容身份」分成两层，并让它们可被查询。

- **发布版本**（`version`）：人命名、可排序的发布序列，例如 `0.14.0`；
- **内容身份**（`content_id`）：由内容算出的指纹，统一写成 `sha256:<hex>`；
- **契约版本**（`PLUGIN_API`）：领域包按哪一版插件契约编写；
- **格式版本**（`schema_version`）：题库文件按哪套格式编写。

四个词各有唯一含义，互不兼任。发布清单只记录内容身份，不复制内容；序列通过
`previous` 指针形成。清单默认放在源码侧 `releases/manifest.json`（可由
`ONTOLOGY_RELEASE_MANIFEST` 覆盖），不写运行态目录——运行态是派生副本，
写回去会在重装时被覆盖。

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
    "UNKNOWN",
    "create_release",
    "current_content_ids",
    "cq_content_id",
    "diff_releases",
    "domain_content_id",
    "file_content_id",
    "latest_release",
    "load_manifest",
    "manifest_path",
    "ontology_content_id",
    "release_for_content_id",
    "release_sequence",
    "release_status",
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


def manifest_path(path: str | os.PathLike | None = None) -> Path:
    """发布清单位置：显式参数 > 环境变量 > 源码侧默认路径。"""
    if path is not None:
        return Path(path).expanduser()
    override = os.environ.get(MANIFEST_ENV, "").strip()
    if override:
        return Path(override).expanduser()
    return DEFAULT_MANIFEST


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


def tree_content_id(path: str | os.PathLike | None) -> str | None:
    """目录内容身份：复用领域包的 `tree_hash`（相对路径 + 内容）。"""
    if path is None:
        return None
    target = Path(path)
    if not target.is_dir():
        return None
    from domains.registry import tree_hash

    return f"{CONTENT_PREFIX}{tree_hash(target)}"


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
        return tree_content_id(candidate)
    package = _package_dir(text)
    if package is not None:
        return tree_content_id(package)
    # 工作区 id / 导入态等不是领域包：没有内容身份，不伪造。
    return None


def ontology_content_id(path: str | os.PathLike | None) -> str | None:
    return file_content_id(path)


def cq_content_id(path: str | os.PathLike | None) -> str | None:
    return file_content_id(path)


def current_content_ids(
    *,
    domain: str = "",
    onto_path: str | os.PathLike | None = None,
    cq_path: str | os.PathLike | None = None,
) -> dict:
    """当前三块内容身份。取不到就是 None，调用方如实报「未知」。"""
    return {
        "ontology": ontology_content_id(onto_path),
        "cq": cq_content_id(cq_path),
        "domain": domain_content_id(domain) if domain else None,
    }


def _empty_manifest(domain: str = "") -> dict:
    return {"manifest_version": MANIFEST_VERSION, "domain": domain, "releases": []}


def load_manifest(path: str | os.PathLike | None = None) -> dict:
    """读发布清单；缺失 / 损坏时返回空结构，读接口不因此 500。"""
    target = manifest_path(path)
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return _empty_manifest()
    if not isinstance(data, dict):
        return _empty_manifest()
    base = _empty_manifest(str(data.get("domain") or ""))
    releases = data.get("releases")
    if isinstance(releases, list):
        base["releases"] = [item for item in releases if isinstance(item, dict)]
    base["manifest_version"] = int(data.get("manifest_version") or MANIFEST_VERSION)
    return base


def save_manifest(data: dict, path: str | os.PathLike | None = None) -> Path:
    target = manifest_path(path)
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


def release_for_content_id(kind: str, content_id: str | None, manifest: dict | None = None) -> dict | None:
    """按某一类内容身份找发布版本；匹配不到返回 None（不是猜最近一版）。"""
    wanted = _with_prefix(content_id)
    if not wanted:
        return None
    for item in release_sequence(manifest):
        if _with_prefix((item.get("content_ids") or {}).get(kind)) == wanted:
            return item
    return None


def version_for_content_id(
    kind: str,
    content_id: str | None,
    manifest: dict | None = None,
) -> str | None:
    found = release_for_content_id(kind, content_id, manifest)
    return str(found.get("version")) if found else None


def create_release(
    version: str,
    *,
    domain: str = "",
    plugin_api: str = "",
    onto_path: str | os.PathLike | None = None,
    cq_path: str | os.PathLike | None = None,
    domain_path: str | os.PathLike | None = None,
    previous: str | None = None,
    generated_at: str | None = None,
    manifest_path_override: str | os.PathLike | None = None,
) -> dict:
    """生成一版发布清单条目并写盘。

    `previous` 缺省指向清单里的最新一版；显式传空串表示这是第一版。
    同一版本已存在时拒绝覆盖（发布序列不能原地改写）。
    """
    version = str(version or "").strip()
    if not version:
        raise ValueError("发布版本不能为空")
    target = manifest_path(manifest_path_override)
    data = load_manifest(target)
    if _entry_by_version(version, data) is not None:
        raise ValueError(f"发布版本已存在：{version}（发布序列不允许原地覆盖）")

    latest = latest_release(data)
    prev = str(latest.get("version") or "") if latest else ""
    if previous is not None:
        prev = str(previous or "")
        if prev and _entry_by_version(prev, data) is None:
            raise ValueError(f"上一版不存在：{prev}")

    content_ids = current_content_ids(
        domain=domain,
        onto_path=onto_path,
        cq_path=cq_path,
    )
    if domain_path is not None:
        content_ids["domain"] = tree_content_id(domain_path)

    entry = {
        "version": version,
        "previous": prev,
        "generated_at": str(generated_at or _now()),
        "domain": str(domain or data.get("domain") or ""),
        "plugin_api": str(plugin_api or ""),
        "content_ids": content_ids,
    }
    data.setdefault("releases", []).append(entry)
    if not data.get("domain"):
        data["domain"] = entry["domain"]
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
    before_ids = before.get("content_ids") or {}
    after_ids = after.get("content_ids") or {}
    changes = {}
    for kind in ("ontology", "cq", "domain"):
        left = _with_prefix(before_ids.get(kind))
        right = _with_prefix(after_ids.get(kind))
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
) -> dict:
    """当前发布状态：发布版本 + 三块内容身份；清单缺失如实报「未知」。"""
    data = load_manifest(path)
    latest = latest_release(data)
    content_ids = current_content_ids(domain=domain, onto_path=onto_path, cq_path=cq_path)
    matched = release_for_content_id("ontology", content_ids.get("ontology"), data)
    available = matched is not None
    return {
        "available": available,
        "version": str(matched.get("version")) if matched else UNKNOWN,
        "latest_version": str(latest.get("version")) if latest else UNKNOWN,
        "matches_latest": bool(
            latest and matched and str(latest.get("version")) == str(matched.get("version"))
        ),
        "content_ids": content_ids,
        "release": matched,
        "reason": None if available else (
            "当前本体内容身份不在发布清单中；发布清单缺失或尚未记录这一版"
        ),
    }
