"""独立产物仓（#501）：把运行态整理成受版本管理 / 可独立重放的派生副本。

判定口径（Q6/Q7/Q8/Q9）：

  - 运行态 `data/` 是唯一事实源；产物仓是**单向导出**的派生副本 + 审计副本，
    只读运行态，绝不写回。
  - 收轮（`round_closed`）后异步导出整轮；手动导出 / 全量重建作为兜底。
    导出不在写盘事务里，导出失败不影响收口。
  - 每轮一个切片目录；切片带该轮事件、本体快照、CQ 集快照、最新一次回归
    明细与 `timeline_id` / seq 区间。中间多次回归不进产物仓。
  - `manifest.json` 按 `timeline_id` / `subject_ref` 建全局索引，记录 sha256、
    `last_seq` 水位与缺号 / 乱序 / 运行态被清等显式标记。
  - 产物仓形态是「目录 + manifest」，不依赖 git；没有 git 也能导出与重放。

时间线身份随记录入库：复制运行态到新的 `ontology_id` 后，旧事件仍按原
`ontology_id` 留在日志里，但不会被新工作区读到；新事件重新铸造
`timeline_id` 并从 seq 1 开始，复制前后不混线（见 `cq.training_log`）。

目录示意：

    <根>/<ontology_id>/
      manifest.json
      rounds/<round_id>/
        slice.json            # 切片摘要、哈希、timeline_id / seq 区间
        events.jsonl          # 该轮训练事件（原样 JSON，一行一条）
        ontology.owl          # 本轮本体定义快照（首次导出时锁定）
        ontology.meta.json    # 快照来源、sha256、captured_at
        cq_set.json           # 本轮 CQ 集快照（首次导出时锁定）
        regression/<run>.json # 该轮最新一次回归明细（只保留一份）

默认根为 `data/artifact_repo`，可用 `ONTOLOGY_ARTIFACT_ROOT` 覆盖（测试隔离用）。
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping

from ontology_plugin_sdk import process

from api import workspaces
from cq import cq_store, training_log

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent.parent
ROOT_ENV = "ONTOLOGY_ARTIFACT_ROOT"
MANIFEST_FILE = "manifest.json"
ROUNDS_DIR = "rounds"
UNASSIGNED_KEY = "__unassigned__"
UNASSIGNED_DIR = "_unassigned"
VERSION = 1

# 事件 content 里可作为 subject 的字段。原始值与「字段:值」都会进索引，
# 这样既可直接用业务 id（如 d-xxx / Q1）查，也可显式限定类型。
SUBJECT_FIELDS = (
    "proposal_id",
    "decision_id",
    "action_id",
    "iteration_id",
    "case_id",
    "run_ref",
    "item_ref",
    "criterion",
    "evidence_ref",
    "gate",
)

_SAFE_FILE = re.compile(r"[^\w.-]+")
_LOCKS: dict[str, threading.RLock] = {}
_LOCKS_GUARD = threading.Lock()
_THREADS: set[threading.Thread] = set()
_THREADS_GUARD = threading.Lock()


# ---------------------------------------------------------------- 基础路径


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def root() -> Path:
    """产物仓根目录；每次调用读取 env，便于测试切换。"""
    custom = os.environ.get(ROOT_ENV)
    path = Path(custom) if custom else ROOT / "data" / "artifact_repo"
    path.mkdir(parents=True, exist_ok=True)
    return path


def repo_dir(ontology_id: str) -> Path:
    """单个本体身份的产物仓目录；id 只接受受限字符集，防路径穿越。"""
    from cq.prompts_store import validate_id

    checked = validate_id(ontology_id)
    target = (root() / checked).resolve()
    base = root().resolve()
    try:
        target.relative_to(base)
    except ValueError as exc:
        raise ValueError(f"产物仓路径越界：{target} 不在 {base} 之内") from exc
    target.mkdir(parents=True, exist_ok=True)
    return target


def manifest_path(ontology_id: str) -> Path:
    return repo_dir(ontology_id) / MANIFEST_FILE


def _lock_for(ontology_id: str) -> threading.RLock:
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(ontology_id, threading.RLock())


def _safe_file(value: str, fallback: str = "item") -> str:
    cleaned = _SAFE_FILE.sub("-", str(value or "")).strip("-.")
    return cleaned or fallback


def _sha256(data: bytes) -> str:
    return f"sha256:{hashlib.sha256(data).hexdigest()}"


def _json_bytes(data: Any) -> bytes:
    return json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")


def _write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def _write_json(path: Path, data: Any) -> None:
    _write_bytes(path, _json_bytes(data))


def _read_json(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def empty_manifest(ontology_id: str = "") -> dict:
    return {
        "version": VERSION,
        "ontology_id": ontology_id,
        "updated_at": None,
        "rounds": {},
        "timelines": {},
        "subjects": {},
        "artifacts": {},
    }


def read_manifest(ontology_id: str) -> dict:
    """纯读 manifest；不存在 / 损坏时返回空结构，读接口不因此 500。"""
    data = _read_json(manifest_path(ontology_id))
    if not data:
        return empty_manifest(ontology_id)
    base = empty_manifest(ontology_id)
    base.update(data if isinstance(data, dict) else {})
    base["ontology_id"] = ontology_id
    for key in ("rounds", "timelines", "subjects", "artifacts"):
        if not isinstance(base.get(key), dict):
            base[key] = {}
    return base


# ---------------------------------------------------------------- 事件与 subject


def _content(event: Mapping[str, Any]) -> dict:
    value = event.get("content")
    return dict(value) if isinstance(value, Mapping) else {}


def _round_id(event: Mapping[str, Any]) -> str:
    return str(_content(event).get("round_id") or "")


def _seq(event: Mapping[str, Any]) -> int | None:
    seq = event.get("seq")
    if isinstance(seq, int) and not isinstance(seq, bool):
        return seq
    return None


def event_subject_refs(event: Mapping[str, Any]) -> list[str]:
    """事件关联到的 subject：原始 id + `字段:id`，去重后返回。"""
    content = _content(event)
    refs: list[str] = []
    top = str(event.get("subject_ref") or "").strip()
    if top:
        refs.append(top)
    for field in SUBJECT_FIELDS:
        value = content.get(field)
        if isinstance(value, str) and value.strip():
            refs.append(value.strip())
            refs.append(f"{field}:{value.strip()}")
    seen: set[str] = set()
    return [ref for ref in refs if not (ref in seen or seen.add(ref))]


def _event_key(event: Mapping[str, Any]) -> str:
    event_id = str(event.get("event_id") or _content(event).get("event_id") or "")
    if event_id:
        return event_id
    return f"{event.get('timeline_id') or ''}:{event.get('seq') or ''}:{event.get('ts') or ''}"


def _sort_events(events: Iterable[Mapping[str, Any]]) -> list[dict]:
    """按 seq / 时间稳定排序；没有 seq 的旧行排在后面。"""
    items = [dict(event) for event in events if isinstance(event, Mapping)]
    return sorted(
        items,
        key=lambda event: (
            _seq(event) if _seq(event) is not None else 10**12,
            str(event.get("ts") or ""),
            _event_key(event),
        ),
    )


def _dedupe(events: Iterable[Mapping[str, Any]]) -> list[dict]:
    seen: set[str] = set()
    result: list[dict] = []
    for event in events:
        if not isinstance(event, Mapping):
            continue
        key = _event_key(event)
        if key in seen:
            continue
        seen.add(key)
        result.append(dict(event))
    return result


def _select_related(events: list[dict], subject_ref: str) -> list[dict]:
    """取一个 subject 的连通事件子序列。

    同一事件里出现的多个 id（如 `action_requested` 同时带 decision_id 与
    action_id）会并到同一组；因此按 decision_id 能顺带拿到 action_completed。
    只依赖事件自身，不读运行态。
    """
    subject = str(subject_ref or "").strip()
    if not subject:
        return []
    parent: dict[str, str] = {}

    def find(ref: str) -> str:
        parent.setdefault(ref, ref)
        while parent[ref] != ref:
            parent[ref] = parent[parent[ref]]
            ref = parent[ref]
        return ref

    def union(left: str, right: str) -> None:
        a, b = find(left), find(right)
        if a != b:
            parent[b] = a

    for event in events:
        refs = event_subject_refs(event)
        if not refs:
            continue
        for ref in refs[1:]:
            union(refs[0], ref)

    if subject not in parent:
        return []
    root = find(subject)
    return [
        event for event in events
        if any(ref in parent and find(ref) == root
               for ref in event_subject_refs(event))
    ]


def _load_repo_events(ontology_id: str) -> list[dict]:
    """读产物仓全部切片事件；按事件 id 去重，按 seq / 时间排序。"""
    directory = repo_dir(ontology_id) / ROUNDS_DIR
    if not directory.is_dir():
        return []
    events: list[dict] = []
    for path in sorted(directory.glob("*/events.jsonl")):
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        for line in lines:
            if not line.strip():
                continue
            try:
                item = json.loads(line)
            except ValueError:
                continue
            if isinstance(item, dict):
                events.append(item)
    return _sort_events(_dedupe(events))


# ---------------------------------------------------------------- 快照


def resolve_onto_path(ontology_id: str) -> Path | None:
    """当前本体源文件：导入态用工作区 `source.owl`，预置领域用包内核心本体。"""
    try:
        source = workspaces.source_path(ontology_id)
        if source.is_file():
            return source
    except Exception:  # noqa: BLE001 —— 工作区不存在时继续走领域包
        pass
    try:
        from domains.registry import package_onto_path

        path = package_onto_path(ontology_id)
        if path and Path(path).is_file():
            return Path(path)
    except Exception:  # noqa: BLE001 —— 拿不到本体时切片仍可导出事件
        pass
    return None


def _snapshot(path: Path, source: Path | None, *, meta: Path) -> str:
    """首次写快照后锁定；重复导出不覆盖已定稿的历史内容。"""
    if path.is_file():
        return _sha256(path.read_bytes())
    if source is not None and source.is_file():
        data = source.read_bytes()
        _write_bytes(path, data)
        _write_json(meta, {
            "source": str(source),
            "sha256": _sha256(data),
            "captured_at": _now(),
            "locked": True,
        })
        return _sha256(data)
    if not meta.is_file():
        _write_json(meta, {
            "source": None,
            "sha256": "",
            "captured_at": _now(),
            "available": False,
        })
    return ""


def _cq_snapshot(ontology_id: str, path: Path, meta: Path) -> str:
    if path.is_file():
        return _sha256(path.read_bytes())
    source = cq_store.set_path(ontology_id)
    if source.is_file():
        data = source.read_bytes()
    else:
        data = _json_bytes(cq_store.empty_set())
    _write_bytes(path, data)
    _write_json(meta, {
        "source": str(source) if source.is_file() else None,
        "sha256": _sha256(data),
        "captured_at": _now(),
        "locked": True,
    })
    return _sha256(data)


# ---------------------------------------------------------------- 切片导出


def _round_key(round_id: str) -> str:
    return round_id or UNASSIGNED_KEY


def _slice_name(round_id_or_key: str) -> str:
    if str(round_id_or_key or "") in {"", UNASSIGNED_KEY}:
        return UNASSIGNED_DIR
    return _safe_file(round_id_or_key, UNASSIGNED_DIR)


def _events_bytes(events: Iterable[Mapping[str, Any]]) -> bytes:
    return "".join(
        json.dumps(dict(event), ensure_ascii=False) + "\n" for event in events
    ).encode("utf-8")


def _matches_round(event: Mapping[str, Any], round_id: str) -> bool:
    if round_id:
        return _round_id(event) == round_id
    return not _round_id(event)


def _write_regression(repo: Path, ontology_id: str, round_id: str) -> dict:
    directory = repo / ROUNDS_DIR / _slice_name(round_id) / "regression"
    # 只保留最新一次：重导时先清空旧的回归明细，避免中间结果混进产物仓。
    if directory.is_dir():
        shutil.rmtree(directory)
    result: dict[str, str] = {}
    if not round_id:
        return result
    runs = cq_store.list_runs(ontology_id, limit=1, round_id=round_id)
    if not runs:
        return result
    run = runs[0]
    run_id = str(run.get("run_id") or run.get("ran_at") or "latest")
    name = f"{_safe_file(run_id, 'run')}.json"
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / name
    _write_json(target, run)
    result[run_id] = _sha256(target.read_bytes())
    return result


def _write_slice(
    ontology_id: str,
    round_id: str,
    events: list[dict],
    *,
    onto_path: Path | None,
    trigger: str,
) -> dict:
    repo = repo_dir(ontology_id)
    key = _round_key(round_id)
    slice_dir = repo / ROUNDS_DIR / _slice_name(key)
    slice_dir.mkdir(parents=True, exist_ok=True)

    events_file = slice_dir / "events.jsonl"
    _write_bytes(events_file, _events_bytes(events))

    onto = onto_path or resolve_onto_path(ontology_id)
    onto_hash = _snapshot(
        slice_dir / "ontology.owl",
        Path(onto) if onto else None,
        meta=slice_dir / "ontology.meta.json",
    )
    cq_hash = _cq_snapshot(
        ontology_id,
        slice_dir / "cq_set.json",
        slice_dir / "cq_set.meta.json",
    )
    regression_hashes = _write_regression(repo, ontology_id, round_id)

    seqs = [_seq(event) for event in events]
    known = [seq for seq in seqs if seq is not None]
    timeline_ids: list[str] = []
    for event in events:
        tid = str(event.get("timeline_id") or "")
        if tid and tid not in timeline_ids:
            timeline_ids.append(tid)
    regression = {
        "run_id": next(iter(regression_hashes), ""),
        "path": (
            f"{ROUNDS_DIR}/{_slice_name(key)}/regression/"
            f"{_safe_file(next(iter(regression_hashes), ''), 'run')}.json"
            if regression_hashes else ""
        ),
        "hashes": regression_hashes,
    }
    summary = {
        "version": VERSION,
        "ontology_id": ontology_id,
        "round_id": round_id,
        "unassigned": not bool(round_id),
        "trigger": trigger,
        "timeline_id": timeline_ids[0] if len(timeline_ids) == 1 else "",
        "timeline_ids": timeline_ids,
        "seq_start": min(known) if known else 0,
        "seq_end": max(known) if known else 0,
        "last_seq": max(known) if known else 0,
        "event_count": len(events),
        "event_ids": [_event_key(event) for event in events],
        "hashes": {
            "events": _sha256(events_file.read_bytes()),
            "ontology": onto_hash,
            "cq_set": cq_hash,
            **({"regression": regression_hashes} if regression_hashes else {}),
        },
        "artifacts": {
            "events": "events.jsonl",
            "ontology": "ontology.owl" if onto_hash else "",
            "cq_set": "cq_set.json",
            "regression": regression["path"],
        },
        "regression": regression,
    }
    # #563：版本锚——从本轮事件取基底 / 结果内容身份；再用本体内容身份
    # 匹配发布清单，给出这一轮对应的发布版本（匹配不到为 null，不猜）。
    anchors: dict[str, str] = {}
    for event in events:
        content = event.get("content") or {}
        for key in ("base_content_id", "result_content_id"):
            value = str(content.get(key) or "")
            if value:
                anchors[key] = value
    summary["round_anchors"] = anchors
    # #575：`onto_hash` 本身已带 `sha256:` 前缀，不能再拼一次（否则永远匹配
    # 不到账本）。失败时写明原因，不再把错误吞成静默的 null。
    try:
        from domains import release

        summary["release_version"] = release.version_for_content_id(
            "ontology", onto_hash or None, domain=ontology_id,
        )
        if summary["release_version"] is None:
            summary["release_version_reason"] = (
                "发布账本中没有匹配该本体内容身份的版本"
                if onto_hash else "本轮没有可用的本体快照，无法匹配发布版本"
            )
    except (ImportError, OSError, ValueError) as exc:
        summary["release_version"] = None
        summary["release_version_reason"] = (
            f"读取发布账本失败：{type(exc).__name__}: {exc}"
        )
    _write_json(slice_dir / "slice.json", summary)
    return summary


def _load_slices(repo: Path) -> dict[str, dict]:
    rounds: dict[str, dict] = {}
    directory = repo / ROUNDS_DIR
    if not directory.is_dir():
        return rounds
    for path in sorted(directory.glob("*/slice.json")):
        data = _read_json(path)
        if not data:
            continue
        round_id = str(data.get("round_id") or "")
        key = _round_key(round_id)
        data["slice"] = path.parent.relative_to(repo).as_posix()
        rounds[key] = data
    return rounds


def _artifact_hashes(repo: Path) -> dict[str, dict]:
    result: dict[str, dict] = {}
    for path in sorted(repo.rglob("*")):
        if not path.is_file() or path.name == MANIFEST_FILE:
            continue
        try:
            data = path.read_bytes()
        except OSError:
            continue
        result[path.relative_to(repo).as_posix()] = {
            "sha256": _sha256(data),
            "size": len(data),
        }
    return result


def _mark_key(mark: Mapping[str, Any]) -> str:
    return json.dumps(dict(mark), ensure_ascii=False, sort_keys=True)


def _merge_marks(old: list, new: Iterable[Mapping[str, Any]]) -> list[dict]:
    merged: list[dict] = []
    seen: set[str] = set()
    for item in list(old) + [dict(mark) for mark in new if isinstance(mark, Mapping)]:
        if not isinstance(item, Mapping):
            continue
        key = _mark_key(item)
        if key in seen:
            continue
        seen.add(key)
        merged.append(dict(item))
    return merged


def _gap_marks(gaps: Mapping[str, Any]) -> list[dict]:
    marks: list[dict] = []
    for item in gaps.get("missing") or []:
        marks.append({**item, "kind": "missing_seq"})
    for item in gaps.get("out_of_order") or []:
        marks.append({**item, "kind": "out_of_order_seq"})
    return marks


def _build_manifest(ontology_id: str) -> dict:
    repo = repo_dir(ontology_id)
    previous = _read_json(repo / MANIFEST_FILE) or {}
    previous_timelines = previous.get("timelines") if isinstance(
        previous.get("timelines"), dict
    ) else {}

    slices = _load_slices(repo)
    repo_events = _load_repo_events(ontology_id)
    runtime_events = training_log.read_events(ontology_id)

    # subject 全局索引：原始 id 与「字段:id」都记，值是事件定位信息。
    subjects: dict[str, list[dict]] = {}
    for event in repo_events:
        rid = _round_id(event) or UNASSIGNED_KEY
        locator = {
            "timeline_id": str(event.get("timeline_id") or ""),
            "seq": _seq(event),
            "event_id": _event_key(event),
            "kind": str(event.get("event") or ""),
            "round_id": rid,
            "artifact": f"{ROUNDS_DIR}/{_slice_name(rid)}/events.jsonl",
        }
        for ref in event_subject_refs(event):
            bucket = subjects.setdefault(ref, [])
            if locator not in bucket:
                bucket.append(locator)

    # 每个 timeline 分别比对产物仓与运行态。
    repo_by_timeline: dict[str, list[dict]] = {}
    for event in repo_events:
        tid = str(event.get("timeline_id") or "")
        repo_by_timeline.setdefault(tid, []).append(event)
    runtime_by_timeline: dict[str, list[dict]] = {}
    for event in runtime_events:
        tid = str(event.get("timeline_id") or "")
        runtime_by_timeline.setdefault(tid, []).append(event)

    exported_rounds_by_timeline: dict[str, set[str]] = {}
    unassigned_by_timeline: dict[str, bool] = {}
    for key, summary in slices.items():
        tids = summary.get("timeline_ids") or []
        if summary.get("timeline_id"):
            tids = list(tids) or [summary["timeline_id"]]
        for tid in tids:
            if not tid:
                continue
            bucket = exported_rounds_by_timeline.setdefault(tid, set())
            if key == UNASSIGNED_KEY:
                unassigned_by_timeline[tid] = True
            else:
                bucket.add(key)

    timelines: dict[str, dict] = {}
    for tid in sorted(set(repo_by_timeline) | set(runtime_by_timeline)):
        repo_timeline = repo_by_timeline.get(tid, [])
        runtime_timeline = runtime_by_timeline.get(tid, [])
        exported = exported_rounds_by_timeline.get(tid, set())
        include_unassigned = unassigned_by_timeline.get(tid, False)
        covered = [
            event for event in runtime_timeline
            if (
                (_round_id(event) in exported)
                or (not _round_id(event) and include_unassigned)
            )
        ]
        runtime_gaps = process.detect_timeline_gaps(covered)
        repo_gaps = process.detect_timeline_gaps(repo_timeline)
        old = previous_timelines.get(tid) if isinstance(
            previous_timelines.get(tid), dict
        ) else {}
        old_last = int(old.get("last_seq") or 0)
        repo_seqs = [_seq(event) for event in repo_timeline]
        known = [seq for seq in repo_seqs if seq is not None]
        last_seq = max([old_last, *known]) if known or old_last else 0

        marks = _merge_marks(old.get("marks") or [], _gap_marks(runtime_gaps))
        marks = _merge_marks(marks, _gap_marks(repo_gaps))
        if repo_timeline and not runtime_timeline:
            marks = _merge_marks(marks, [{
                "kind": "runtime_cleared",
                "repo_event_count": len(repo_timeline),
                "last_seq": last_seq,
            }])
        elif runtime_timeline and len(covered) > len(repo_timeline):
            marks = _merge_marks(marks, [{
                "kind": "repo_missing_events",
                "repo_event_count": len(repo_timeline),
                "runtime_covered_event_count": len(covered),
                "last_seq": last_seq,
            }])
        elif runtime_timeline and len(covered) < len(repo_timeline):
            marks = _merge_marks(marks, [{
                "kind": "runtime_missing_events",
                "repo_event_count": len(repo_timeline),
                "runtime_covered_event_count": len(covered),
                "last_seq": last_seq,
            }])

        timelines[tid] = {
            "timeline_id": tid,
            "first_seq": min(known) if known else 0,
            "last_seq": last_seq,
            "repo_event_count": len(repo_timeline),
            "runtime_event_count": len(runtime_timeline),
            "runtime_covered_event_count": len(covered),
            "unexported_event_count": max(0, len(runtime_timeline) - len(covered)),
            "rounds": sorted(exported),
            "gaps": runtime_gaps if runtime_timeline else repo_gaps,
            "marks": marks,
            "ok": not marks,
        }

    rounds: dict[str, dict] = {}
    for key, summary in slices.items():
        rounds[key] = {
            "round_id": str(summary.get("round_id") or ""),
            "unassigned": bool(summary.get("unassigned")),
            "slice": summary.get("slice"),
            "timeline_id": summary.get("timeline_id") or "",
            "timeline_ids": summary.get("timeline_ids") or [],
            "seq_start": int(summary.get("seq_start") or 0),
            "seq_end": int(summary.get("seq_end") or 0),
            "last_seq": int(summary.get("last_seq") or 0),
            "event_count": int(summary.get("event_count") or 0),
            "hashes": summary.get("hashes") or {},
            "regression": summary.get("regression") or {},
            "trigger": summary.get("trigger") or "",
        }

    return {
        "version": VERSION,
        "ontology_id": ontology_id,
        "updated_at": _now(),
        "rounds": rounds,
        "timelines": timelines,
        "subjects": subjects,
        "artifacts": _artifact_hashes(repo),
    }


def _write_manifest(ontology_id: str) -> dict:
    manifest = _build_manifest(ontology_id)
    _write_json(manifest_path(ontology_id), manifest)
    return manifest


def _export_one(
    ontology_id: str,
    round_id: str,
    *,
    onto_path: Path | None,
    trigger: str,
) -> dict:
    events = [
        event for event in training_log.read_events(ontology_id)
        if _matches_round(event, round_id)
    ]
    if not events:
        raise ValueError(
            f"产物仓导出失败：{'该轮' if round_id else '未归属事件'}没有可导出的训练事件"
            f"（round_id={round_id or '未归属'}）"
        )
    return _write_slice(
        ontology_id,
        round_id,
        events,
        onto_path=onto_path,
        trigger=trigger,
    )


def export_round(
    ontology_id: str,
    round_id: str,
    *,
    onto_path: str | Path | None = None,
    trigger: str = "manual",
) -> dict:
    """导出一轮切片（同步）；重复导出内容稳定、不会产生重复事件。"""
    round_id = training_log.validate_round_id(round_id)
    if not round_id:
        raise ValueError("导出整轮时 round_id 不能为空；未归属事件请用全量重建")
    with _lock_for(ontology_id):
        summary = _export_one(
            ontology_id, round_id,
            onto_path=Path(onto_path) if onto_path else None,
            trigger=trigger,
        )
        manifest = _write_manifest(ontology_id)
    return {
        "ontology_id": ontology_id,
        "round_id": round_id,
        "slice": summary,
        "manifest": manifest,
    }


def export_all(
    ontology_id: str,
    *,
    onto_path: str | Path | None = None,
    trigger: str = "rebuild",
) -> dict:
    """从运行态全量重导：每轮一个切片，另加未归属事件切片。"""
    with _lock_for(ontology_id):
        events = training_log.read_events(ontology_id)
        grouped: dict[str, list[dict]] = {}
        order: list[str] = []
        for event in events:
            rid = _round_id(event)
            if rid not in grouped:
                grouped[rid] = []
                order.append(rid)
            grouped[rid].append(event)
        exported: list[str] = []
        for rid in order:
            _write_slice(
                ontology_id, rid, grouped[rid],
                onto_path=Path(onto_path) if onto_path else None,
                trigger=trigger,
            )
            exported.append(rid or UNASSIGNED_KEY)
        manifest = _write_manifest(ontology_id)
    return {
        "ontology_id": ontology_id,
        "rounds": exported,
        "manifest": manifest,
    }


def refresh_manifest(ontology_id: str) -> dict:
    """只重建 manifest（不新增 / 不改写切片），保留既有水位与缺口标记。"""
    with _lock_for(ontology_id):
        return _write_manifest(ontology_id)


# ---------------------------------------------------------------- 独立重放


def replay_subject(ontology_id: str, subject_ref: str) -> dict:
    """仅从产物仓取 subject 事件子序列，用 SDK 内核重放。"""
    events = _load_repo_events(ontology_id)
    selected = _sort_events(_select_related(events, subject_ref))
    return {
        "ontology_id": ontology_id,
        "subject_ref": str(subject_ref or ""),
        "found": bool(selected),
        "event_count": len(selected),
        "event_ids": [_event_key(event) for event in selected],
        "projection": process.replay(selected),
    }


def verify_subject(ontology_id: str, subject_ref: str) -> dict:
    """对比产物仓重放与运行态投影；运行态不可用时如实标记。"""
    artifact_events = _sort_events(_select_related(
        _load_repo_events(ontology_id), subject_ref
    ))
    runtime_all = training_log.read_events(ontology_id)
    runtime_events = _sort_events(_select_related(runtime_all, subject_ref))
    artifact_projection = process.replay(artifact_events)
    runtime_available = bool(runtime_all)
    runtime_projection = process.replay(runtime_events) if runtime_available else None
    artifact_ids = {_event_key(event) for event in artifact_events}
    runtime_ids = {_event_key(event) for event in runtime_events}
    missing_in_artifact = sorted(runtime_ids - artifact_ids)
    extra_in_artifact = sorted(artifact_ids - runtime_ids)
    consistent: bool | None
    if not runtime_available:
        consistent = None
    else:
        consistent = (
            artifact_projection == runtime_projection
            and not missing_in_artifact
            and not extra_in_artifact
        )
    return {
        "ontology_id": ontology_id,
        "subject_ref": str(subject_ref or ""),
        "found": bool(artifact_events),
        "artifact": artifact_projection,
        "runtime": runtime_projection,
        "runtime_available": runtime_available,
        "consistent": consistent,
        "missing_in_artifact": missing_in_artifact,
        "extra_in_artifact": extra_in_artifact,
    }


# ---------------------------------------------------------------- 异步触发


def _run_export(ontology_id: str, round_id: str, trigger: str) -> None:
    try:
        export_round(ontology_id, round_id, trigger=trigger)
    except Exception:  # noqa: BLE001 —— 导出失败不影响收口，只记录
        logger.warning(
            "产物仓异步导出失败：ontology_id=%s round_id=%s",
            ontology_id, round_id, exc_info=True,
        )
    finally:
        _forget(threading.current_thread())


def export_round_async(
    ontology_id: str, round_id: str, *, trigger: str = "round_closed",
) -> threading.Thread:
    """后台导出整轮；调用方只负责启动，不等待、不传播异常。"""
    thread = threading.Thread(
        target=_run_export,
        args=(ontology_id, round_id, trigger),
        name=f"artifact-export-{ontology_id}-{round_id}",
        daemon=True,
    )
    with _THREADS_GUARD:
        _THREADS.add(thread)
    thread.start()
    return thread


def _forget(thread: threading.Thread) -> None:
    with _THREADS_GUARD:
        _THREADS.discard(thread)


def wait_for_exports(timeout: float = 10.0) -> None:
    """等待当前所有异步导出结束（测试与优雅退出用）。"""
    import time as _time

    deadline = _time.monotonic() + max(0.0, float(timeout))
    while True:
        with _THREADS_GUARD:
            pending = list(_THREADS)
        if not pending:
            return
        remaining = deadline - _time.monotonic()
        if remaining <= 0:
            return
        for thread in pending:
            thread.join(min(remaining, 0.5))
        # 线程结束后从登记表移除，避免等待集合无限增长。
        for thread in pending:
            if not thread.is_alive():
                _forget(thread)


__all__ = [
    "MANIFEST_FILE",
    "ROOT_ENV",
    "SUBJECT_FIELDS",
    "UNASSIGNED_KEY",
    "empty_manifest",
    "event_subject_refs",
    "export_all",
    "export_round",
    "export_round_async",
    "manifest_path",
    "read_manifest",
    "refresh_manifest",
    "replay_subject",
    "repo_dir",
    "resolve_onto_path",
    "root",
    "verify_subject",
    "wait_for_exports",
]
