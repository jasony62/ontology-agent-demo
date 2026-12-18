"""训练成果固化候选（#564）：只生成候选，批准是人的动作。

三条硬边界：

1. 回流落**源码**，不写运行态副本，也不把产物仓当事实源；
2. 智能体工具面没有「批准」入口；本模块的 `approve` 只由 CLI 人类命令调用；
3. 内容身份做锚：源码在训练期间变了，候选的 `base_content_id` 与目标文件
   当前内容身份不同，批准直接拒绝并提示先重播。

候选目录默认 `data/candidates/`（`ONTOLOGY_CANDIDATES_DIR` 可覆盖），
每个候选一个 JSON 文件。四类候选共用同一份待确认清单：

- `ontology_patch`：采纳本体改进后生成的候选补丁（目标源码 `.owl`）；
- `cq_graduation`：毕业题回写领域包 `cq_tests.json`；
- `cq_export`：导出题目作为候选（目标 `cq_ci/cq_test.json`）；
- `rule_patch`：规则类改动（目标 `rules/*.ttl` / `rules/manifest.json` /
  `adapter.py`），全文替换，锚点校验与本体补丁相同（#595）。
"""

from __future__ import annotations

import json
import os
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path

__all__ = [
    "FixationError",
    "KINDS",
    "approve",
    "candidate_dir",
    "create",
    "get",
    "graduation_candidate",
    "list_candidates",
    "reject",
    "summary",
]

ROOT = Path(__file__).resolve().parents[1]
CANDIDATE_ENV = "ONTOLOGY_CANDIDATES_DIR"
KINDS = ("ontology_patch", "cq_graduation", "cq_export", "rule_patch")
STATUSES = ("pending", "approved", "rejected")


class FixationError(ValueError):
    """候选不可批准 / 已处理 / 内容身份冲突。"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def candidate_dir(path: str | os.PathLike | None = None) -> Path:
    if path is not None:
        return Path(path).expanduser()
    override = os.environ.get(CANDIDATE_ENV, "").strip()
    if override:
        return Path(override).expanduser()
    return ROOT / "data" / "candidates"


def _path(candidate_id: str, directory: str | os.PathLike | None = None) -> Path:
    return candidate_dir(directory) / f"{candidate_id}.json"


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _read(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def get(candidate_id: str, *, directory: str | os.PathLike | None = None) -> dict | None:
    return _read(_path(str(candidate_id), directory))


def list_candidates(
    *,
    kind: str | None = None,
    status: str | None = None,
    directory: str | os.PathLike | None = None,
) -> list[dict]:
    base = candidate_dir(directory)
    if not base.is_dir():
        return []
    items: list[dict] = []
    for path in sorted(base.glob("*.json")):
        data = _read(path)
        if not data:
            continue
        if kind and str(data.get("kind") or "") != kind:
            continue
        if status and str(data.get("status") or "") != status:
            continue
        items.append(data)
    return items


def summary(*, directory: str | os.PathLike | None = None) -> dict:
    """待确认清单：四类候选各自计数；批准 / 拒绝过的也保留可追溯。"""
    items = list_candidates(directory=directory)
    by_kind = {kind: 0 for kind in KINDS}
    by_status = {status: 0 for status in STATUSES}
    for item in items:
        kind = str(item.get("kind") or "")
        status = str(item.get("status") or "pending")
        if kind in by_kind:
            by_kind[kind] += 1
        if status in by_status:
            by_status[status] += 1
    return {
        "total": len(items),
        "pending": by_status.get("pending", 0),
        "by_kind": by_kind,
        "by_status": by_status,
        "items": items,
    }


def create(
    kind: str,
    *,
    source_domain: str,
    target_file: str | os.PathLike,
    base_content_id: str | None,
    summary: str,
    payload: dict,
    round_id: str = "",
    proposal_id: str = "",
    target_content_id: str | None = None,
    result_content_id: str | None = None,
    conflict: str = "",
    base_content_version=None,
    source_dir: str | os.PathLike | None = None,
    directory: str | os.PathLike | None = None,
) -> dict:
    """落一个待确认候选；不写目标源码。"""
    if kind not in KINDS:
        raise ValueError(f"未知候选类型：{kind!r}；允许：{' / '.join(KINDS)}")
    if not isinstance(payload, dict):
        raise ValueError("候选项 payload 必须是对象")
    # #644：落点必须在源码包内（source_dir 缺省时不阻断）。
    _check_target_location(source_dir, Path(target_file))
    candidate_id = f"c-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}-{uuid.uuid4().hex[:8]}"
    item = {
        "id": candidate_id,
        "kind": kind,
        "status": "pending",
        "created_at": _now(),
        "source_domain": str(source_domain or ""),
        "source_dir": str(source_dir) if source_dir else "",
        "round_id": str(round_id or ""),
        "proposal_id": str(proposal_id or ""),
        "target_file": str(target_file),
        "base_content_id": base_content_id,
        "target_content_id": target_content_id or base_content_id,
        "base_content_version": base_content_version,
        "result_content_id": result_content_id,
        "summary": str(summary or ""),
        "conflict": str(conflict or ""),
        "payload": payload,
        "approved_at": None,
        "approved_by": None,
    }
    _write_json(_path(candidate_id, directory), item)
    return item


def reject(
    candidate_id: str,
    *,
    actor: str = "human",
    note: str = "",
    directory: str | os.PathLike | None = None,
) -> dict:
    item = get(candidate_id, directory=directory)
    if item is None:
        raise FixationError(f"候选不存在：{candidate_id}")
    if item.get("status") != "pending":
        raise FixationError(f"候选已处理：{item.get('status')}")
    item.update({"status": "rejected", "approved_at": _now(), "approved_by": str(actor or "human")})
    if note:
        item["note"] = str(note)
    _write_json(_path(candidate_id, directory), item)
    return item


def _atomic_write_text(target: Path, text: str) -> None:
    """原子写文本：临时文件 + `os.replace`，并让目标权限与既有文件一致。

    `mkstemp` 建出来的临时文件固定是 `600`（只有属主可读写），`os.replace`
    之后目标文件会继承这个权限（#610）。于是凡经固化通道落盘的文件
    （本体 / 题集 / 规则）都变成 `600`，导出交付给他人后读不了。

    因此写盘前显式归位权限：目标已存在则沿用其权限位（不放大、也不收紧），
    不存在则用 `0o644`。权限在 `os.replace` 之前设好，失败不会留下半状态。
    """
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        mode = target.stat().st_mode & 0o777
    except OSError:
        mode = 0o644
    fd, tmp_name = tempfile.mkstemp(prefix=target.name + ".", suffix=".tmp", dir=target.parent)
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.chmod(tmp, mode)
        os.replace(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)


def _target_content_id(path: Path) -> str | None:
    from domains.release import file_content_id

    return file_content_id(path)


def _check_anchor(item: dict, target: Path) -> None:
    if item.get("conflict"):
        raise FixationError(str(item["conflict"]))
    expected = item.get("base_content_id")
    actual = _target_content_id(target)
    if expected and actual and expected != actual:
        raise FixationError(
            "源码在训练期间已变动（候选基于 "
            f"{expected}，目标现在是 {actual}）。请先重播训练轮，再生成新候选；"
            "不要用旧候选覆盖新源码。"
        )
    if expected and not actual:
        raise FixationError(f"目标源码不存在：{target}；请先恢复源码再批准")


def _check_target_location(source_dir, target: Path) -> str:
    """#644：固化落点必须在源码包内，不能写运行态副本。

    模块声明的硬边界是「回流落源码，不写运行态副本」，但此前 `create` /
    `approve` 都只校验内容锚点，`target_file` 可以指向 `domains/<name>/…`，
    批准后成果落进运行副本、不进源码种子（重装即丢，`domain doctor` 报
    `drift=true`）。这里在生成与批准两处都执行同一条边界：

    - `source_dir` 非空且存在时，`target` 必须在它之下，否则抛
      `FixationError`（相对路径与绝对路径都按 `resolve()` 后判定）；
    - `source_dir` 缺省或已不存在（老候选 / 安装记录丢失）时返回 warning
      文案、不阻断——历史候选仍可批准，但结果里要如实带上这条提醒。
    """
    source_text = str(source_dir or "").strip()
    if not source_text:
        return "候选未记录 source_dir（老候选），无法校验落点是否在源码包内"
    source = Path(source_text)
    if not source.is_dir():
        return f"候选记录的 source_dir 不存在（{source}），无法校验落点是否在源码包内"
    try:
        target.resolve().relative_to(source.resolve())
    except (OSError, ValueError):
        raise FixationError(
            f"固化落点越界：{target} 不在源码包 {source} 之内。"
            "训练成果必须回流源码（examples/<name>/…），不能写运行态副本"
            "（domains/<name>/…）；请把 target_file 指向源码包后重建候选再批准。"
        ) from None
    return ""


def _apply_ontology(item: dict, target: Path) -> dict:
    payload = item.get("payload") or {}
    content = payload.get("content")
    if not isinstance(content, str) or not content.strip():
        raise FixationError("本体候选缺少 payload.content（完整本体文本）")
    _atomic_write_text(target, content)
    return {"written": str(target), "kind": "ontology_patch"}


def _apply_rule_patch(item: dict, target: Path) -> dict:
    """规则类改动：``rules/*.ttl`` / ``rules/manifest.json`` / ``adapter.py``。

    与本体补丁同一形状（``{"content": ..., "mode": "replace"}``），锚点校验
    由 ``_check_anchor`` 统一处理；一次变更涉及多文件时生成多个单文件候选，
    半状态交给 ``rules check`` 兜住（#595）。
    """
    payload = item.get("payload") or {}
    content = payload.get("content")
    if not isinstance(content, str) or not content.strip():
        raise FixationError(
            "规则候选缺少 payload.content（完整规则文件 / adapter.py 文本）"
        )
    _atomic_write_text(target, content)
    return {"written": str(target), "kind": "rule_patch"}


def _apply_cq_graduation(item: dict, target: Path) -> dict:
    payload = item.get("payload") or {}
    seed = payload.get("seed")
    if not isinstance(seed, dict):
        raise FixationError("毕业题候选缺少 payload.seed（完整 cq_tests.json）")
    try:
        current = json.loads(target.read_text(encoding="utf-8")) if target.is_file() else {}
    except ValueError as exc:
        raise FixationError(f"目标 cq_tests.json 不是合法 JSON：{exc}") from exc
    base_version = int(item.get("base_content_version") or 0)
    current_version = int(
        (current.get("content_version") if isinstance(current, dict) else 0)
        or (current.get("version") if isinstance(current, dict) else 0)
        or 0
    )
    if current_version > base_version:
        raise FixationError(
            f"目标种子内容版本更高（{current_version} > {base_version}）；"
            "请人工合并，不静默覆盖。"
        )
    merged = dict(seed)
    merged["schema_version"] = int(
        merged.get("schema_version", merged.get("version", 1)) or 1
    )
    merged["content_version"] = max(current_version, base_version) + 1
    merged["version"] = merged["schema_version"]  # 兼容旧读侧
    # #569：批准是最后一道闸门——旧候选若仍带派生视图字段，在这里拒绝写盘，
    # 不把污染种子交给下一次播种。
    from cq import cq_store

    try:
        cq_store.validate_set_payload(merged)
    except ValueError as exc:
        raise FixationError(
            f"候选种子不符合当前 CQ 格式，已拒绝写入（{exc}）；"
            "请重新生成候选，或运行 ontologyctl cq repair-seed 迁移存量种子"
        ) from exc
    _atomic_write_text(target, json.dumps(merged, ensure_ascii=False, indent=2) + "\n")
    return {
        "written": str(target),
        "kind": "cq_graduation",
        "content_version": merged["content_version"],
        "case_ids": [str(case.get("id") or "") for case in merged.get("cases") or []],
    }


def _apply_cq_export(item: dict, target: Path) -> dict:
    payload = item.get("payload") or {}
    content = payload.get("content")
    if not isinstance(content, str) or not content.strip():
        raise FixationError("导出题候选缺少 payload.content")
    _atomic_write_text(target, content)
    return {"written": str(target), "kind": "cq_export"}


def _install_source(item: dict) -> dict | None:
    """批准后把源码重新装进运行态，让源码与副本对齐。"""
    source = str(item.get("source_domain") or "")
    if not source:
        return None
    from config import load_config
    from domains.installer import install

    source_dir = Path(item.get("source_dir") or "")
    if not source_dir.is_dir():
        record = None
        try:
            from domains.registry import installed_record

            record = installed_record(source)
        except Exception:  # noqa: BLE001
            record = None
        if record and record.get("source"):
            source_dir = Path(str(record["source"]))
    if not source_dir.is_dir():
        return {"installed": False, "reason": "找不到领域包源码目录，未自动重装"}
    cfg = load_config()
    result = install(source_dir, root=cfg.root, name=source, force=True)
    # #577：自动重装同样可能把更新的运行副本换成旧版；backup 与降级信号
    # 原样带回 approve 的返回，不再裁字段。
    return {
        "installed": True,
        "name": source,
        "target": result.get("target"),
        "backup": result.get("backup"),
        "replaced": result.get("replaced"),
        "content_downgrade": result.get("content_downgrade"),
    }


def approve(
    candidate_id: str,
    *,
    actor: str = "human",
    directory: str | os.PathLike | None = None,
    install: bool = True,
    verify_seed: bool = False,
) -> dict:
    """**人类批准**：校验内容身份 → 原子写源码 → 尝试重装。

    智能体不应调用本函数；没有对应的 MCP 工具，REST 也没有批准端点。
    """
    item = get(candidate_id, directory=directory)
    if item is None:
        raise FixationError(f"候选不存在：{candidate_id}")
    if item.get("status") != "pending":
        raise FixationError(f"候选已处理（{item.get('status')}），不能重复批准")
    target_text = str(item.get("target_file") or "").strip()
    if not target_text:
        raise FixationError("候选缺少目标文件")
    target = Path(target_text)
    # #644：批准前再次校验落点（创建后 item 可能被手工改道）；老候选只 warning。
    location_warning = _check_target_location(item.get("source_dir"), target)
    _check_anchor(item, target)

    kind = str(item.get("kind") or "")
    if kind == "ontology_patch":
        applied = _apply_ontology(item, target)
    elif kind == "cq_graduation":
        applied = _apply_cq_graduation(item, target)
    elif kind == "cq_export":
        applied = _apply_cq_export(item, target)
    elif kind == "rule_patch":
        applied = _apply_rule_patch(item, target)
    else:
        raise FixationError(f"未知候选类型：{kind!r}")

    item.update({
        "status": "approved",
        "approved_at": _now(),
        "approved_by": str(actor or "human"),
        "result_content_id": _target_content_id(target),
        "apply_result": applied,
    })
    _write_json(_path(candidate_id, directory), item)
    installed = _install_source(item) if install else None
    verified = None
    if verify_seed and kind == "cq_graduation" and target.is_file():
        try:
            data = json.loads(target.read_text(encoding="utf-8"))
            verified = [str(case.get("id") or "") for case in data.get("cases") or []]
        except (OSError, ValueError):
            verified = None
    return {
        "candidate": item,
        "applied": applied,
        "installed": installed,
        "seed_case_ids": verified,
        "warnings": [location_warning] if location_warning else [],
    }


def graduation_candidate(
    *,
    domain: str,
    source_dir: str | os.PathLike,
    seed_path: str | os.PathLike,
    seed: dict,
    graduated_cases: list[dict],
    round_id: str = "",
    directory: str | os.PathLike | None = None,
) -> dict:
    """把毕业题合并进包内种子，生成待确认候选（不写种子）。

    #569：候选种子只收 `CASE_FIELDS` 事实字段。毕业判定用视图里的
    `graduated`，但**必须先判定、再投影**——投影会把该字段删掉。
    存量种子若已带派生视图字段，这里明确报错并指向 `cq repair-seed`，
    不静默丢字段。
    """
    target = Path(seed_path)
    from cq.cq_store import DERIVED_CASE_FIELDS, public_case, unknown_case_fields
    from domains.release import file_content_id

    current = dict(seed or {})
    existing_cases = [
        dict(case) for case in current.get("cases") or [] if isinstance(case, dict)
    ]
    polluted: dict[str, list[str]] = {}
    for index, case in enumerate(existing_cases):
        extra = unknown_case_fields(case)
        if extra:
            polluted[str(case.get("id") or f"cases[{index}]")] = extra
    if polluted:
        detail = "；".join(
            f"{case_id}: {', '.join(fields)}" for case_id, fields in polluted.items()
        )
        hint = (
            "运行 ontologyctl cq repair-seed --domain <name> 迁移"
            if all(
                field in DERIVED_CASE_FIELDS
                for fields in polluted.values() for field in fields
            )
            else "含非派生未知字段，请人工确认"
        )
        raise FixationError(f"目标种子已含非 CQ 字段（不会静默丢弃）：{detail}；{hint}")

    by_id = {
        str(case.get("id") or ""): public_case(case)
        for case in existing_cases
        if case.get("id")
    }
    added: list[str] = []
    for case in graduated_cases:
        case_id = str(case.get("id") or "")
        if not case_id:
            continue
        # 只回写毕业题；草稿 / 归档由调用方过滤，这里再挡一道。
        # 注意顺序：先看 `graduated` 判定，再投影，否则会把所有题当成非毕业。
        if not case.get("graduated"):
            continue
        by_id[case_id] = public_case(case)
        added.append(case_id)
    merged_cases = [by_id[key] for key in sorted(by_id)]
    base_version = int(
        current.get("content_version", current.get("version", 1)) or 1
    )
    seed_payload = {
        **current,
        "schema_version": int(current.get("schema_version", current.get("version", 1)) or 1),
        "content_version": base_version + 1,
        "version": int(current.get("schema_version", current.get("version", 1)) or 1),
        "cases": merged_cases,
    }
    conflict = "" if added else "没有可回写的毕业题"
    return create(
        "cq_graduation",
        source_domain=domain,
        target_file=target,
        base_content_id=file_content_id(target),
        base_content_version=base_version,
        summary=f"回写 {len(added)} 道毕业题：{'、'.join(added) or '（无）'}",
        payload={"seed": seed_payload, "case_ids": added},
        round_id=round_id,
        conflict=conflict,
        source_dir=source_dir,
        directory=directory,
    )
