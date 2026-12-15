"""原料草稿存储（#623 E5 / E3 / E11 与 #624 评分载体）。

落点：`data/workspaces/<ontology_id>/extraction_drafts.json`——按下游归类，
原料属「协同过程资产」，与建议资产共址；单文件混存，不建第二份评分存储。

文件形状::

    {
      "version": 1,
      "updated_at": "...",
      "extracts": [ {七字段骨架 + 可选 scoring 扩展位}, ... ]
    }

写操作一律「临时文件 + os.replace」原子落盘，并按工作区串行化（复用
`cq.cq_store.ontology_lock`）。事件通过 `cq.training_log` 写入领域事件流并
透传 actor；事件是旁路，失败不阻断已落盘资产。
"""

from __future__ import annotations

import copy
import json
import os
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from api import workspaces
from cq import cq_store, prompts_store as _cq_prompts_store
from extraction import schema as extraction_schema
from extraction.schema import (
    EXTRACT_ID_RE,
    SKELETON_FIELDS,
    ExtractionError,
    load_spec,
    locate_evidence,
    parse_source_doc,
    source_file_id,
    validate_extract,
)

FILE_NAME = "extraction_drafts.json"
VERSION = 1
STATUS_LABELS = {
    "raw": "待审",
    "reviewed": "已审核",
    "adopted": "已采纳",
    "discarded": "已丢弃",
    "stale": "源已变 / 待复核",
    "superseded": "已被重抽覆盖",
}
# 批量流转动作 → 新状态（宽松接受别名，避免人 / 智能体措辞差异导致 400）
_ACTION_STATUS = {
    "raw": "raw",
    "reset": "raw",
    "reset_raw": "raw",
    "reopen": "raw",
    "review": "reviewed",
    "reviewed": "reviewed",
    "mark_reviewed": "reviewed",
    "confirm": "reviewed",
    "confirm_valid": "reviewed",
    "keep": "reviewed",
    "still_valid": "reviewed",
    "adopt": "adopted",
    "adopted": "adopted",
    "approve": "adopted",
    "approved": "adopted",
    "pass": "adopted",
    "accept": "adopted",
    "discard": "discarded",
    "discarded": "discarded",
    "reject": "discarded",
    "rejected": "discarded",
    "not_applicable": "discarded",
    "不再适用": "discarded",
    "supersede": "superseded",
    "superseded": "superseded",
    "rescan": "superseded",
    "re_extract": "superseded",
    "reextract": "superseded",
    "overwrite": "superseded",
    "重新抽取": "superseded",
    "确认仍有效": "reviewed",
    "stale": "stale",
    "mark_stale": "stale",
}
# 表示“通过 / 拒绝”的处置词，用于与机器标签对比改判
_APPROVE_WORDS = {"通过", "采纳", "approve", "approved", "adopt", "adopted", "accept", "accept", "pass", "reviewed", "review", "confirm", "keep"}
_REJECT_WORDS = {"拒绝", "丢弃", "不采纳", "reject", "rejected", "discard", "discarded", "drop", "not_applicable"}
_LOCKS: dict[str, threading.RLock] = {}
_LOCKS_GUARD = threading.Lock()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def _workspace_lock(ontology_id: str):
    key = str(ontology_id or "")
    with _LOCKS_GUARD:
        lock = _LOCKS.setdefault(key, threading.RLock())
    with lock:
        yield


def identity(domain_name: str) -> str:
    """原料资产的本体标识（与 CQ / 建议同口径）。"""
    ontology_id, _seed = cq_store.identity_for(domain_name, None)
    return ontology_id


def path(ontology_id: str) -> Path:
    checked = _cq_prompts_store.validate_id(ontology_id)
    root = workspaces.root().resolve()
    target = (workspaces.workspace_dir(checked) / FILE_NAME).resolve()
    try:
        target.relative_to(root)
    except ValueError as exc:
        raise ValueError(f"原料草稿路径越界：{target} 不在 {root} 之内") from exc
    return target


def _empty(ontology_id: str = "") -> dict:
    return {
        "version": VERSION,
        "ontology_id": ontology_id,
        "updated_at": None,
        "extracts": [],
    }


def _read_raw(ontology_id: str) -> dict:
    target = path(ontology_id)
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = None
    if not isinstance(data, dict):
        return _empty(ontology_id)
    items = data.get("extracts")
    extracts = [item for item in items if isinstance(item, dict)] if isinstance(items, list) else []
    return {
        "version": int(data.get("version") or VERSION),
        "ontology_id": ontology_id,
        "updated_at": data.get("updated_at"),
        "extracts": extracts,
    }


def read(ontology_id: str) -> dict:
    """纯读草稿；坏文件回落空草稿，不 500。"""
    return _read_raw(ontology_id)


def write(ontology_id: str, data: dict) -> dict:
    target = path(ontology_id)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "version": int(data.get("version") or VERSION),
        "ontology_id": ontology_id,
        "updated_at": _now(),
        "extracts": [item for item in data.get("extracts") or [] if isinstance(item, dict)],
    }
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    tmp = target.with_name(f".{target.name}.{os.getpid()}.tmp")
    try:
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, target)
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
    return payload


def _record_event(
    ontology_id: str,
    event: str,
    content: dict,
    *,
    actor_type: str = "human",
    actor: str = "web",
) -> dict | None:
    """把原料生命周期事件写入事件流；旁路失败只记日志。"""
    name = str(ontology_id or "").strip()
    if not name:
        return None
    try:
        from cq import training_log

        return training_log.append_event(
            name, event, content,
            actor_type=actor_type or "human", actor=actor or "web",
        )
    except Exception:  # noqa: BLE001 —— 事件是旁路
        import logging

        logging.getLogger(__name__).warning(
            "原料事件写入失败：ontology_id=%s event=%s", name, event, exc_info=True,
        )
        return None


# ---------------------------------------------------------------- 资料读取辅助


def _material_entry(package_dir: str | Path | None, file_id: str) -> dict | None:
    if package_dir is None:
        return None
    try:
        from materials import store as materials_store

        data = materials_store.load_registry(package_dir)
        _idx, item = materials_store.find_material(data, file_id)
        return dict(item)
    except Exception:  # noqa: BLE001
        return None


def _material_content(package_dir: str | Path | None, file_id: str) -> dict | None:
    """读资料正文与台账条目；缺失 / 损坏返回 None。"""
    if package_dir is None:
        return None
    try:
        from materials import store as materials_store

        content = materials_store.read_material(package_dir, file_id)
        material = dict(content.get("material") or {})
        return {
            "file_id": file_id,
            "content": str(content.get("content") or ""),
            "material": material,
        }
    except Exception:  # noqa: BLE001
        return None


def _next_id_number(extracts: list[dict]) -> int:
    highest = 0
    for item in extracts:
        value = str(item.get("extract_id") or "")
        match = EXTRACT_ID_RE.match(value)
        if match:
            highest = max(highest, int(value[4:]))
    return highest


def _fill_missing_skeleton(
    item: dict,
    *,
    extract_id: str,
    actor: str,
    now: str,
    material_sha: str,
) -> dict:
    """保存入口补齐可推导的骨架值（extract_id / status / provenance 缺项）。"""
    out = copy.deepcopy(item)
    if not str(out.get("extract_id") or "").strip():
        out["extract_id"] = extract_id
    if not str(out.get("status") or "").strip():
        out["status"] = "raw"
    provenance = out.get("provenance")
    if provenance is None:
        provenance = {}
    if isinstance(provenance, dict):
        provenance = dict(provenance)
        if not str(provenance.get("extractor") or "").strip():
            provenance["extractor"] = actor or "mcp"
        if not str(provenance.get("time") or provenance.get("extracted_at") or "").strip():
            provenance["time"] = now
        if not str(provenance.get("source_sha256") or provenance.get("sha256") or "").strip():
            provenance["source_sha256"] = material_sha
        out["provenance"] = provenance
    return out


def _extract_scoring(item: dict) -> dict:
    scoring = item.get(extraction_schema.SCORING_FIELD)
    return scoring if isinstance(scoring, dict) else {}


def _find_extract_index(extracts: list[dict], extract_id: str) -> int:
    eid = str(extract_id or "").strip()
    for idx, item in enumerate(extracts):
        if str(item.get("extract_id") or "") == eid:
            return idx
    raise ExtractionError(
        "NOT_FOUND", f"原料不存在：{eid or '（空）'}", stage="lookup", extract_id=eid,
    )


# ---------------------------------------------------------------- 保存 / 重抽覆盖


def save_batch(
    ontology_id: str,
    extracts: list[dict] | dict,
    *,
    package_dir: str | Path | None = None,
    spec: dict | None = None,
    engine: Any = None,
    vocabulary: Any = None,
    scoring_config: dict | None = None,
    actor_type: str = "agent",
    actor: str = "mcp",
    material_ids: list[str] | str | None = None,
) -> dict:
    """保存一批原料（#623 E5）：校验 → 重抽覆盖语义 → 写草稿 → 尾部评分 → 事件。

    - 七字段骨架 + 证据定位 + payload 子 schema 全部校验，不可定位证据直接拒收；
    - 同一资料重抽：旧 raw / stale 批次标 `superseded`，reviewed / adopted 保留；
    - 尾部调用 `score_batch` 评分（确定性层 + 冻结伴生层），不建第二份存储；
    - 写 `extraction_saved` 与 `scored` 事件，透传 actor。
    """
    if isinstance(extracts, dict):
        raw_items = extracts.get("extracts")
        if raw_items is None and all(key in extracts for key in SKELETON_FIELDS if key not in {"extract_id", "status", "provenance"}):
            raw_items = [extracts]
        elif raw_items is None:
            raw_items = []
    elif isinstance(extracts, list):
        raw_items = extracts
    else:
        raise ExtractionError("INVALID_ARGUMENT", "extracts 必须是原料数组。", stage="save")
    if not isinstance(raw_items, list) or not raw_items:
        raise ExtractionError("INVALID_ARGUMENT", "extracts 不能为空：至少提供一条原料。", stage="save")
    if len(raw_items) > 500:
        raise ExtractionError("INVALID_ARGUMENT", "单次最多保存 500 条原料。", stage="save", count=len(raw_items))

    active_spec = spec or load_spec(package_dir)
    now = _now()
    with _workspace_lock(ontology_id):
        data = _read_raw(ontology_id)
        existing: list[dict] = data["extracts"]
        existing_ids = {str(item.get("extract_id") or "") for item in existing}
        next_num = _next_id_number(existing) + 1

        normalized: list[dict] = []
        seen_new_ids: set[str] = set()
        touched_files: list[str] = []
        for raw_item in raw_items:
            if not isinstance(raw_item, dict):
                raise ExtractionError("EXTRACT_INVALID", "每条原料必须是 JSON 对象。", stage="schema")
            candidate = copy.deepcopy(raw_item)
            # 兼容伴生层输入放在顶层 companion / companion_scores / confidence 等位置：
            # 保存前统一收进 scoring 扩展位，骨架顶层严格只留七字段 + scoring。
            companion_input = None
            for key in ("companion", "companion_scores"):
                if key in candidate:
                    companion_input = candidate.pop(key)
            extra_d5 = {}
            for key in ("generality", "determinacy", "D4", "D5"):
                if key in candidate:
                    extra_d5[key] = candidate.pop(key)
            if companion_input is not None or extra_d5:
                scoring_input = candidate.get(extraction_schema.SCORING_FIELD)
                scoring_input = dict(scoring_input) if isinstance(scoring_input, dict) else {}
                if companion_input is not None:
                    scoring_input["companion"] = companion_input
                if extra_d5:
                    merged = dict(scoring_input.get("companion") or {})
                    merged.update(extra_d5)
                    scoring_input["companion"] = merged
                candidate[extraction_schema.SCORING_FIELD] = scoring_input

            source_doc_raw = candidate.get("source_doc")
            parsed = parse_source_doc(source_doc_raw)
            file_id = parsed["file_id"]
            material_ctx = _material_content(package_dir, file_id)
            if material_ctx is None:
                raise ExtractionError(
                    "NOT_FOUND", f"来源资料不存在：{file_id}", stage="source", file_id=file_id,
                )
            material = material_ctx["material"]
            material_sha = str(material.get("sha256") or "")

            provided_id = str(candidate.get("extract_id") or "").strip()
            if not provided_id:
                while f"ext_{next_num:04d}" in existing_ids or f"ext_{next_num:04d}" in seen_new_ids:
                    next_num += 1
                provided_id = f"ext_{next_num:04d}"
                next_num += 1
            candidate = _fill_missing_skeleton(
                candidate, extract_id=provided_id, actor=actor, now=now, material_sha=material_sha,
            )
            validated = validate_extract(
                candidate, active_spec, content=material_ctx["content"], require_located=True,
            )
            # 行号缺失由 evidence 定位补齐；对象 / 字符串都回写为规范化对象
            validated["source_doc"] = {
                "file_id": validated["source_doc"].get("file_id") or file_id,
                "line_start": validated["source_doc"].get("line_start"),
                "line_end": validated["source_doc"].get("line_end"),
            }
            if validated["extract_id"] in existing_ids or validated["extract_id"] in seen_new_ids:
                raise ExtractionError(
                    "EXTRACT_ID_CONFLICT",
                    f"extract_id 重复：{validated['extract_id']}",
                    stage="save",
                    extract_id=validated["extract_id"],
                )
            seen_new_ids.add(validated["extract_id"])
            normalized.append(validated)
            if file_id and file_id not in touched_files:
                touched_files.append(file_id)

        # 重抽覆盖语义：同源旧 raw / stale 批次标 superseded，reviewed / adopted 保留。
        superseded_ids: list[str] = []
        for item in existing:
            fid = source_file_id(item.get("source_doc"))
            if fid not in touched_files:
                continue
            if str(item.get("status") or "") in ("raw", "stale"):
                item["status"] = "superseded"
                scoring = item.get(extraction_schema.SCORING_FIELD)
                if isinstance(scoring, dict):
                    scoring["status_before_superseded"] = scoring.get("status_before_superseded") or "raw"
                superseded_ids.append(str(item.get("extract_id") or ""))

        # 尾部确定性层 / 合成层评分（失败不吞：坏伴生输入应显式报错）
        from extraction import scoring as scoring_mod

        scored_items = scoring_mod.score_batch(
            ontology_id,
            normalized,
            package_dir=package_dir,
            spec=active_spec,
            engine=engine,
            vocabulary=vocabulary,
            config=scoring_config,
            actor_type=actor_type,
            actor=actor,
            emit_event=False,
        )
        extract_ids = [str(item.get("extract_id") or "") for item in scored_items]
        data["extracts"] = existing + scored_items
        saved = write(ontology_id, data)

        source_ref = ",".join(touched_files) or str(
            parse_source_doc(scored_items[0].get("source_doc")).get("file_id") or ""
        )
        event_content: dict[str, Any] = {
            "source_doc": source_ref,
            "count": len(scored_items),
            "extract_ids": extract_ids,
            "superseded": superseded_ids,
            "material_ids": touched_files,
        }
        saved_event = _record_event(
            ontology_id, "extraction_saved", event_content,
            actor_type=actor_type, actor=actor,
        )
        missing_companion = sum(
            1 for item in scored_items
            if _extract_scoring(item).get("missing_companion")
        )
        scored_event = _record_event(
            ontology_id, "scored", {
                "count": len(scored_items),
                "extract_ids": extract_ids,
                "material_ids": touched_files,
                "missing_companion": missing_companion,
            },
            actor_type=actor_type, actor=actor,
        )
        return {
            "saved": True,
            "count": len(scored_items),
            "extract_ids": extract_ids,
            "extracts": scored_items,
            "superseded": superseded_ids,
            "scored": {
                "count": len(scored_items),
                "missing_companion": missing_companion,
                "event_id": (scored_event or {}).get("content", {}).get("event_id"),
            },
            "event_id": (saved_event or {}).get("content", {}).get("event_id"),
            "updated_at": saved["updated_at"],
        }


save = save_batch


# ---------------------------------------------------------------- 读取 / 视图 / stale


def _material_reliability_stub() -> dict:
    return {"source": "material", "inherited": True}


def _stale_projection(extract: dict, package_dir: str | Path | None) -> dict:
    """计算某条原料相对当前资料的 stale 投影（不改状态）。"""
    status = str(extract.get("status") or "")
    out: dict[str, Any] = {
        "source_changed": False,
        "evidence_located": None,
        "stale_notice": "",
    }
    if package_dir is None:
        return out
    source_doc = extract.get("source_doc")
    file_id = source_file_id(source_doc)
    if not file_id:
        return out
    material = _material_entry(package_dir, file_id)
    provenance = extract.get("provenance") if isinstance(extract.get("provenance"), dict) else {}
    recorded_sha = str(provenance.get("source_sha256") or "")
    if material is None:
        out["source_changed"] = True
        out["evidence_located"] = False
        if status not in ("adopted", "superseded", "discarded"):
            out["stale_notice"] = "来源资料已不存在，证据不可定位；请处置：重抽覆盖 / 确认仍有效 / 不再适用"
        return out
    current_sha = str(material.get("sha256") or "")
    if recorded_sha and current_sha and recorded_sha == current_sha:
        return out
    out["source_changed"] = True
    content_ctx = _material_content(package_dir, file_id)
    content = content_ctx["content"] if content_ctx else ""
    located = locate_evidence(content, str(extract.get("evidence") or ""))
    out["evidence_located"] = bool(located.get("located"))
    if status == "adopted":
        # 已 adopted 的原料不在草稿层失效
        return out
    if status == "stale":
        if located.get("located"):
            out["stale_notice"] = "源已变，但 evidence 仍可在新内容定位；请复核或重抽覆盖"
        else:
            out["stale_notice"] = "源已变且 evidence 不可定位；请处置：重抽覆盖 / 确认仍有效 / 不再适用"
    elif located.get("located"):
        out["stale_notice"] = "源已变请复核（evidence 仍可定位）"
    else:
        out["stale_notice"] = "源已变且 evidence 不可定位，将标记 stale；请处置：重抽覆盖 / 确认仍有效 / 不再适用"
    return out


def _view(item: dict, package_dir: str | Path | None = None) -> dict:
    out = copy.deepcopy(item)
    status = str(out.get("status") or "")
    out["status_label"] = STATUS_LABELS.get(status, status)
    out.update(_stale_projection(out, package_dir))
    scoring = out.get(extraction_schema.SCORING_FIELD)
    if not isinstance(scoring, dict):
        scoring = {}
    out["label"] = scoring.get("label")
    out["machine_label"] = scoring.get("machine_label") or scoring.get("label")
    out["composite"] = scoring.get("composite")
    out["score"] = scoring.get("composite")
    out["human_disposition"] = scoring.get("human_disposition") or ""
    return out


def refresh_stale(
    ontology_id: str,
    package_dir: str | Path | None,
    *,
    spec: dict | None = None,
    actor_type: str = "human",
    actor: str = "system",
) -> dict:
    """两档 stale 检测（#623 E3）：sha256 失配 → 可定位提示复核 / 不可定位标 stale。

    已 adopted 的原料不在草稿层失效（不改状态）；reviewed / raw 证据不可定位
    则标 stale。返回检测报告。状态变化时原子写回草稿。
    """
    if package_dir is None:
        return {
            "checked": 0, "stale_count": 0, "source_changed_count": 0,
            "changed_count": 0, "changed": [], "items": [],
        }
    with _workspace_lock(ontology_id):
        data = _read_raw(ontology_id)
        changed: list[dict] = []
        source_changed = 0
        items: list[dict] = []
        dirty = False
        for item in data["extracts"]:
            projection = _stale_projection(item, package_dir)
            status = str(item.get("status") or "")
            before = status
            if projection.get("source_changed"):
                source_changed += 1
            if (
                projection.get("source_changed")
                and projection.get("evidence_located") is False
                and status in ("raw", "reviewed")
            ):
                item["status"] = "stale"
                dirty = True
            elif (
                status == "stale"
                and projection.get("evidence_located") is True
            ):
                # 源已恢复可定位：退回 raw 待复核（仍需人工确认）
                item["status"] = "raw"
                dirty = True
            after = str(item.get("status") or "")
            if before != after:
                changed.append({
                    "extract_id": item.get("extract_id"),
                    "from": before,
                    "to": after,
                    "source_changed": bool(projection.get("source_changed")),
                    "evidence_located": projection.get("evidence_located"),
                    "notice": projection.get("stale_notice") or "",
                })
            items.append({
                "extract_id": item.get("extract_id"),
                "status": after,
                **projection,
            })
        if dirty:
            write(ontology_id, data)
        return {
            "checked": len(items),
            "stale_count": sum(1 for row in items if row.get("status") == "stale"),
            "source_changed_count": source_changed,
            "changed_count": len(changed),
            "changed": changed,
            "items": items,
        }


# 别名：便于 REST / MCP / CLI / 测试使用不同措辞
detect_stale = refresh_stale
scan_stale = refresh_stale
check_stale = refresh_stale


def list_extracts(
    ontology_id: str,
    *,
    package_dir: str | Path | None = None,
    status: str = "",
    category: str = "",
    label: str = "",
    source_doc: str = "",
    file_id: str = "",
    q: str = "",
    sort: str = "composite",
    refresh: bool = True,
) -> dict:
    """原料清单（过滤 + 默认按合成分降序）；带 stale 实时投影。"""
    if refresh and package_dir is not None:
        refresh_stale(ontology_id, package_dir)
    data = read(ontology_id)
    rows = [_view(item, package_dir) for item in data["extracts"]]
    total = len(rows)
    if status:
        wanted = {part.strip() for part in str(status).split(",") if part.strip()}
        rows = [row for row in rows if str(row.get("status") or "") in wanted]
    if category:
        rows = [row for row in rows if str(row.get("category") or "") == str(category).strip()]
    if label:
        rows = [
            row for row in rows
            if str(row.get("label") or "") == label
            or str(row.get("machine_label") or "") == label
            or str(row.get("label_key") or _label_key_of(row)) == label
        ]
    fid = str(file_id or source_doc or "").strip()
    if fid:
        rows = [row for row in rows if source_file_id(row.get("source_doc")) == fid]
    keyword = str(q or "").strip().lower()
    if keyword:
        def _hay(row: dict) -> str:
            return " ".join([
                str(row.get("extract_id") or ""),
                str(row.get("category") or ""),
                str(row.get("evidence") or ""),
                json.dumps(row.get("payload"), ensure_ascii=False),
                source_file_id(row.get("source_doc")),
            ]).lower()
        rows = [row for row in rows if keyword in _hay(row)]

    sort_key = str(sort or "composite").strip().lower()
    if sort_key in ("composite", "score", "default", ""):
        rows.sort(key=lambda row: (
            -(float(row.get("composite")) if isinstance(row.get("composite"), (int, float)) else -1.0),
            str(row.get("extract_id") or ""),
        ))
    elif sort_key in ("id", "extract_id"):
        rows.sort(key=lambda row: str(row.get("extract_id") or ""))
    elif sort_key in ("status",):
        rows.sort(key=lambda row: (str(row.get("status") or ""), str(row.get("extract_id") or "")))
    else:
        rows.sort(key=lambda row: (-(1 if row.get("source_changed") else 0), str(row.get("extract_id") or "")))

    all_rows = [_view(item, package_dir) for item in data["extracts"]]
    status_counts: dict[str, int] = {}
    for row in all_rows:
        key = str(row.get("status") or "")
        status_counts[key] = status_counts.get(key, 0) + 1
    label_counts: dict[str, int] = {}
    for row in all_rows:
        key = str(row.get("label") or machine_label_fallback(row))
        label_counts[key] = label_counts.get(key, 0) + 1
    return {
        "ontology_id": ontology_id,
        "count": len(rows),
        "total": total,
        "extracts": rows,
        "status_counts": status_counts,
        "label_counts": label_counts,
        "updated_at": data.get("updated_at"),
    }


def _label_key_of(row: dict) -> str:
    scoring = row.get("scoring") if isinstance(row.get("scoring"), dict) else {}
    return str(scoring.get("label_key") or scoring.get("machine_label_key") or "")


def machine_label_fallback(row: dict) -> str:
    return str(row.get("machine_label") or row.get("label") or "")


def get_extract(
    ontology_id: str,
    extract_id: str,
    *,
    package_dir: str | Path | None = None,
    refresh: bool = True,
) -> dict:
    if refresh and package_dir is not None:
        refresh_stale(ontology_id, package_dir)
    data = read(ontology_id)
    idx = _find_extract_index(data["extracts"], extract_id)
    view = _view(data["extracts"][idx], package_dir)
    file_id = source_file_id(view.get("source_doc"))
    material = _material_entry(package_dir, file_id) if package_dir is not None else None
    content_ctx = _material_content(package_dir, file_id) if package_dir is not None else None
    return {
        "ontology_id": ontology_id,
        "extract": view,
        "material": material,
        "source_content": (content_ctx or {}).get("content", ""),
    }


# ---------------------------------------------------------------- 人审批量流转 / 改判


def _normalize_action(action: str, human_disposition: str = "") -> tuple[str, str]:
    raw = str(action or human_disposition or "").strip()
    key = raw.lower()
    if key in _ACTION_STATUS:
        return _ACTION_STATUS[key], raw
    if raw in _ACTION_STATUS:
        return _ACTION_STATUS[raw], raw
    if not raw:
        raise ExtractionError("INVALID_ARGUMENT", "缺少 action（流转动作或目标状态）。", stage="batch")
    raise ExtractionError(
        "INVALID_ARGUMENT",
        f"不支持的流转动作：{raw!r}；可用：raw / reviewed / adopted / discarded / stale / superseded "
        "（别名 review / adopt / discard / confirm_valid / supersede 等）",
        stage="batch",
    )


def _is_contradiction(machine_label_key: str, machine_label: str, new_status: str, human_disposition: str) -> bool:
    """判断人工处置是否与机器标签相左（改判）。

    只有「推荐入库 → 拒绝 / 不建议入库 → 通过」算改判；
    「需人工判断」本就要人做决定，任何流转都不算改判。
    """
    disposition = str(human_disposition or "").strip()
    d_lower = disposition.lower()
    approve_word = d_lower in _APPROVE_WORDS or disposition in _APPROVE_WORDS
    reject_word = d_lower in _REJECT_WORDS or disposition in _REJECT_WORDS
    if machine_label_key == "discourage" or machine_label == "不建议入库":
        return bool(approve_word or new_status in ("adopted", "reviewed"))
    if machine_label_key == "recommend" or machine_label == "推荐入库":
        return bool(reject_word or new_status == "discarded")
    return False


def apply_batch(
    ontology_id: str,
    *,
    items: list[dict] | None = None,
    extract_ids: list[str] | None = None,
    action: str = "",
    reason: str = "",
    human_disposition: str = "",
    package_dir: str | Path | None = None,
    spec: dict | None = None,
    actor_type: str = "human",
    actor: str = "web",
) -> dict:
    """批量流转原料（人审 / stale 处置 / 改判）；改判写 `disposition_changed` 事件。"""
    operations: list[dict] = []
    if items:
        for op in items:
            if not isinstance(op, dict):
                raise ExtractionError("INVALID_ARGUMENT", "批量条目必须是对象。", stage="batch")
            eid = str(op.get("extract_id") or op.get("id") or "").strip()
            if not eid:
                raise ExtractionError("INVALID_ARGUMENT", "批量条目缺少 extract_id。", stage="batch")
            operations.append({
                "extract_id": eid,
                "action": str(op.get("action") or op.get("status") or action or ""),
                "human_disposition": str(op.get("human_disposition") or op.get("disposition") or human_disposition or ""),
                "reason": str(op.get("reason") or reason or ""),
            })
    else:
        ids = [str(eid).strip() for eid in (extract_ids or []) if str(eid).strip()]
        if not ids:
            raise ExtractionError("INVALID_ARGUMENT", "缺少要流转的 extract_ids。", stage="batch")
        for eid in ids:
            operations.append({
                "extract_id": eid,
                "action": action,
                "human_disposition": human_disposition,
                "reason": reason,
            })
    if not operations:
        raise ExtractionError("INVALID_ARGUMENT", "批量流转至少需要一条原料。", stage="batch")

    with _workspace_lock(ontology_id):
        data = _read_raw(ontology_id)
        updates: list[dict] = []
        event_lines: list[dict] = []
        changed_count = 0
        disposition_events = 0
        for op in operations:
            idx = _find_extract_index(data["extracts"], op["extract_id"])
            item = data["extracts"][idx]
            new_status, disposition_word = _normalize_action(op["action"], op["human_disposition"])
            human_disp = str(op.get("human_disposition") or "").strip() or new_status
            reason_text = str(op.get("reason") or "").strip()
            scoring = item.get(extraction_schema.SCORING_FIELD)
            if not isinstance(scoring, dict):
                scoring = {}
                item[extraction_schema.SCORING_FIELD] = scoring
            machine_label = str(scoring.get("machine_label") or scoring.get("label") or "")
            machine_label_key = str(
                scoring.get("machine_label_key") or scoring.get("label_key") or ""
            )
            previous_status = str(item.get("status") or "")
            item["status"] = new_status
            scoring["human_disposition"] = human_disp
            scoring["human_reason"] = reason_text
            scoring["human_updated_at"] = _now()
            if new_status != previous_status:
                changed_count += 1
            if _is_contradiction(machine_label_key, machine_label, new_status, human_disp):
                scoring["disposition_changed_at"] = _now()
                scoring["disposition_changed"] = True
                content = {
                    "extract_id": str(item.get("extract_id") or ""),
                    "machine_label": machine_label or "未评",
                    "human_disposition": human_disp,
                    "action": new_status,
                    "reason": reason_text,
                    "file_id": source_file_id(item.get("source_doc")),
                    "previous_status": previous_status,
                    "new_status": new_status,
                }
                if not content["machine_label"].strip():
                    content["machine_label"] = "未评"
                event = _record_event(
                    ontology_id, "disposition_changed", content,
                    actor_type=actor_type, actor=actor,
                )
                if event is not None:
                    event_lines.append(event)
                disposition_events += 1
            updates.append(_view(item, package_dir))
        saved = write(ontology_id, data)
        return {
            "ontology_id": ontology_id,
            "updated": updates,
            "count": len(updates),
            "changed": changed_count,
            "disposition_changed": disposition_events,
            "events": event_lines,
            "updated_at": saved["updated_at"],
        }


batch = apply_batch


def stats(ontology_id: str) -> dict:
    """原料统计：状态分布、标签分布、改判统计（推荐被拒率 / 不建议被通过率）。"""
    data = read(ontology_id)
    rows = data["extracts"]
    status_counts: dict[str, int] = {}
    label_counts: dict[str, int] = {}
    for item in rows:
        status = str(item.get("status") or "")
        status_counts[status] = status_counts.get(status, 0) + 1
        scoring = _extract_scoring(item)
        label = str(scoring.get("label") or scoring.get("machine_label") or "未评")
        label_counts[label] = label_counts.get(label, 0) + 1

    recommend_total = 0
    recommend_rejected = 0
    discourage_total = 0
    discourage_passed = 0
    changed_total = 0
    for item in rows:
        scoring = _extract_scoring(item)
        label = str(scoring.get("machine_label") or scoring.get("label") or "")
        label_key = str(scoring.get("machine_label_key") or scoring.get("label_key") or "")
        human = str(scoring.get("human_disposition") or "")
        status = str(item.get("status") or "")
        if scoring.get("disposition_changed"):
            changed_total += 1
        if label == "推荐入库" or label_key == "recommend":
            recommend_total += 1
            if status == "discarded" or human.lower() in _REJECT_WORDS or human in _REJECT_WORDS:
                recommend_rejected += 1
        if label == "不建议入库" or label_key == "discourage":
            discourage_total += 1
            if status in ("adopted", "reviewed") or human.lower() in _APPROVE_WORDS or human in _APPROVE_WORDS:
                discourage_passed += 1
    return {
        "ontology_id": ontology_id,
        "total": len(rows),
        "status_counts": status_counts,
        "label_counts": label_counts,
        "disposition": {
            "recommend_total": recommend_total,
            "recommend_rejected": recommend_rejected,
            "recommend_rejected_rate": (
                round(recommend_rejected / recommend_total, 4) if recommend_total else 0.0
            ),
            "discourage_total": discourage_total,
            "discourage_passed": discourage_passed,
            "discourage_passed_rate": (
                round(discourage_passed / discourage_total, 4) if discourage_total else 0.0
            ),
            "disposition_changed": changed_total,
        },
    }


__all__ = [
    "FILE_NAME",
    "STATUS_LABELS",
    "VERSION",
    "apply_batch",
    "batch",
    "check_stale",
    "detect_stale",
    "get_extract",
    "identity",
    "list_extracts",
    "path",
    "read",
    "refresh_stale",
    "save",
    "save_batch",
    "scan_stale",
    "stats",
    "write",
]
