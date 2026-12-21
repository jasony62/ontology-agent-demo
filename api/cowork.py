"""人机协同入口层的只读投影（#632）：首页状态 + 智能体名册。

设计约束（第一原则：系统管理能力，不管理流程）：
  - 只读投影、可重算：不从事件流 / 会话登记之外引入任何新资产；
  - 纯读：不播种、不刷新 stale、不写盘（名册与状态页可安全重复调用）；
  - 流程面（任务实例 / 派发回执 / 状态机 / 优先级排序）一概不做；
  - 指标诚实缺省：数据面未接入一律 `—`（None），不编造。

名册的唯一数据源：
  1. `cq.training_log.read_events`（训练 / 资料 / 抽取事件，带 actor）；
  2. `advice/store.py` 的 proposal events / requests 的 created_by / created_at；
  3. `extraction/store.py` 的 `provenance.extractor`（手工指令留痕）；
  4. `mcp_sessions.py` 的 initialize 会话登记。
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from advice import store as advice_store
from cq import cq_store, training_log
from extraction import store as extraction_store
from materials import store as materials_store
from api import workspaces
from ontology_plugin_sdk import process as process_sdk
import mcp_sessions

# ---------------------------------------------------------------- 岗位映射（教学层，不设绑定）

ROLE_DEFS: list[dict] = [
    {
        "code": "guanjia",
        "name": "训练管家",
        "aliases": ["guanjia", "训练管家"],
        "has_agent_card": True,
        "capability_cards": ["cq-training", "service-open"],
        "responsibility": "跟踪轮次与回归结果、整理现状与时间线。",
    },
    {
        "code": "MD",
        "name": "知识获取",
        "aliases": ["zhishihuoqu", "zhishi", "md", "知识获取", "知识获取岗"],
        "has_agent_card": True,
        "capability_cards": ["materials-extracts", "extraction-scoring"],
        "responsibility": "上传 / 整理资料并抽取带证据定位的原料。",
    },
    {
        "code": "jianmoguan",
        "name": "建模官",
        # jianmuguan 是历史拼写错误，保留为别名以兼容既有 actor 与新老调用方。
        "aliases": ["jianmoguan", "jianmuguan", "建模", "建模官"],
        "has_agent_card": True,
        "capability_cards": ["modeling-advice", "quality-gates"],
        "responsibility": "按账本与指南提出本体改进建议，走预检与人工裁定。",
    },
    {
        "code": "chutiguan",
        "name": "出题官",
        "aliases": ["chutiguan", "出题", "出题官"],
        "has_agent_card": True,
        "capability_cards": ["cq-training"],
        "responsibility": "按出题配置与要求补充能力问题并做回归。",
    },
    {
        "code": "zhengjuguan",
        "name": "证据官",
        "aliases": ["zhengjuguan", "证据", "证据官"],
        "has_agent_card": True,
        "capability_cards": ["quality-gates"],
        "responsibility": "核对证据定位、题集覆盖与资料引用。",
    },
    {
        "code": "AD",
        "name": "断言质检",
        "aliases": ["duanyanguan", "断言质检", "断言官", "ad"],
        "has_agent_card": True,
        "capability_cards": ["extraction-scoring", "quality-gates"],
        "responsibility": "复核机器标签与人工改判，守住质量门禁。",
    },
    {
        "code": "AU",
        "name": "裁定放行岗",
        "aliases": ["au", "caiding", "caidingfangxing", "裁定放行", "裁定放行岗"],
        "has_agent_card": False,
        "capability_cards": [],
        "responsibility": "最终裁定不可委托：没有智能体卡，指标挂在 human 留痕上。",
        "non_delegable": True,
    },
]

_ACTOR_ROLE_MAP: dict[str, dict] = {}
for _role in ROLE_DEFS:
    for _alias in _role["aliases"]:
        _ACTOR_ROLE_MAP[str(_alias).lower()] = _role

_TEST_RESIDUE_RE = re.compile(
    r"^(verify[-_]|verify$|test$|test[-_]|pytest|unittest)|[-_](test|verify)$",
    re.IGNORECASE,
)

ANONYMOUS_ACTORS = frozenset({"", "mcp", "anonymous", "unknown"})


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _safe_str(value: Any) -> str:
    return str(value or "").strip()


def _role_for(actor: str) -> dict | None:
    return _ACTOR_ROLE_MAP.get(_safe_str(actor).lower())


def _role_view(role: dict | None) -> dict | None:
    if role is None:
        return None
    return {
        "code": role["code"],
        "name": role["name"],
        "has_agent_card": bool(role.get("has_agent_card", True)),
        "non_delegable": bool(role.get("non_delegable", False)),
    }


def is_test_residue(name: str) -> bool:
    return bool(_TEST_RESIDUE_RE.search(_safe_str(name)))


def classify_actor(actor_type: str, actor: str) -> tuple[str, bool, str, str]:
    """归一化 actor 归属：返回 (bucket_kind, default_hidden, hidden_reason, hidden_group)。

    bucket_kind: named / anonymous / human / system / cli / test / other。
    """
    at = _safe_str(actor_type).lower() or "unknown"
    ac = _safe_str(actor)
    ac_low = ac.lower()
    if at in {"agent", "ai", "bot", "assistant"}:
        if ac_low in ANONYMOUS_ACTORS:
            return "anonymous", False, "", ""
        if is_test_residue(ac):
            return "test", True, "测试残留（verify-* / test* 等）", "test"
        return "named", False, "", ""
    if at in {"human", "user", "operator"}:
        if ac_low in {"cli", "script", "ontologyctl"} or ac_low.startswith("cli"):
            return "cli", True, "CLI 脚本留痕（人类通道）", "cli"
        if is_test_residue(ac):
            return "test", True, "测试残留（verify-* / test* 等）", "test"
        return "human", True, "人类操作留痕（human）", "human"
    if at in {"system", "internal"}:
        return "system", True, "系统自动事件（system）", "system"
    if at in {"cli", "script", "shell"}:
        if is_test_residue(ac):
            return "test", True, "测试残留（verify-* / test* 等）", "test"
        return "cli", True, "CLI 脚本留痕", "cli"
    if at in {"test", "tester", "verify", "verifier"}:
        return "test", True, "测试残留（verify-* / test* 等）", "test"
    if is_test_residue(ac):
        return "test", True, "测试残留（verify-* / test* 等）", "test"
    return "other", True, "非智能体留痕", "other"


def _display_pct(value: float | None) -> str:
    if value is None:
        return "—"
    pct = round(float(value) * 100, 1)
    text = f"{pct:.1f}".rstrip("0").rstrip(".")
    return f"{text}%"


def _third_metric(
    key: str,
    label: str,
    value: Any = None,
    *,
    display: str | None = None,
    source: str = "",
    available: bool | None = None,
) -> dict:
    if available is None:
        available = value is not None
    if display is None:
        if value is None:
            display = "—"
        elif isinstance(value, float) and 0.0 <= value <= 1.0 and key.endswith("_rate"):
            display = _display_pct(value)
        else:
            display = str(value)
    return {
        "key": key or "third",
        "label": label,
        "value": value,
        "display": display,
        "available": bool(available),
        "source": source,
    }


def _collect_events(
    *,
    cq_identity: str,
    advice_identity: str,
) -> tuple[list[dict], dict]:
    """聚合账本事件（只读）：训练事件流 + 建议事件 / 请求。"""
    events: list[dict] = []
    stats = {"training": 0, "advice": 0, "requests": 0}
    for raw in training_log.read_events(cq_identity):
        content = raw.get("content") if isinstance(raw.get("content"), dict) else {}
        events.append({
            "ts": _safe_str(raw.get("ts")),
            "event": _safe_str(raw.get("event")),
            "actor_type": _safe_str(raw.get("actor_type")),
            "actor": _safe_str(raw.get("actor")),
            "source": "training_log",
            "content": content,
        })
        stats["training"] += 1
    data = advice_store.read(advice_identity)
    for proposal in data.get("proposals") or []:
        if not isinstance(proposal, dict):
            continue
        item_events = proposal.get("events")
        if isinstance(item_events, list) and item_events:
            for ev in item_events:
                if not isinstance(ev, dict):
                    continue
                events.append({
                    "ts": _safe_str(ev.get("at") or ev.get("ts")),
                    "event": f"advice:{_safe_str(ev.get('action')) or 'event'}",
                    "actor_type": _safe_str(ev.get("actor_type")),
                    "actor": _safe_str(ev.get("actor")),
                    "source": "advice",
                    "content": ev,
                })
                stats["advice"] += 1
        else:
            created_by = proposal.get("created_by")
            if isinstance(created_by, dict):
                events.append({
                    "ts": _safe_str(proposal.get("created_at")),
                    "event": "advice:submit",
                    "actor_type": _safe_str(created_by.get("type")),
                    "actor": _safe_str(created_by.get("name")),
                    "source": "advice",
                    "content": {},
                })
                stats["advice"] += 1
    for request in data.get("requests") or []:
        if not isinstance(request, dict):
            continue
        created_by = request.get("created_by")
        if isinstance(created_by, dict):
            events.append({
                "ts": _safe_str(request.get("created_at")),
                "event": "advice:request",
                "actor_type": _safe_str(created_by.get("type")),
                "actor": _safe_str(created_by.get("name")),
                "source": "advice_request",
                "content": {},
            })
            stats["requests"] += 1
    return events, stats


def _latest_ts(values: list[str]) -> str | None:
    cleaned = [value for value in values if value]
    if not cleaned:
        return None
    return max(cleaned)


def _cq_facts(engine, cq_identity: str, cq_seed: Path | None) -> dict:
    """CQ 现状：失败计数与通过率 / 可答率（与前端 blockerKeys 同口径的纯读）。"""
    facts: dict = {
        "failed": 0,
        "total": 0,
        "pass_rate": None,
        "coverage_real": None,
        "run_pass_rate": None,
    }
    view: dict = {}
    try:
        data = cq_store.read_set(cq_identity, cq_seed)
        view = cq_store.build_view(engine, data) if engine is not None else {}
    except Exception:  # noqa: BLE001 —— 只读投影失败如实缺省
        view = {}
    if isinstance(view, dict):
        summary = view.get("summary") if isinstance(view.get("summary"), dict) else {}
        facts["total"] = int(summary.get("total") or 0)
        if facts["total"]:
            coverage = summary.get("coverage_real")
            if isinstance(coverage, (int, float)):
                facts["coverage_real"] = float(coverage)
        failed = 0
        for item in view.get("cases") or []:
            if not isinstance(item, dict):
                continue
            keys = item.get("missing")
            if keys is None:
                keys = item.get("blockers")
            if not isinstance(keys, list):
                keys = []
            has_run = bool((item.get("coverage_cache") or {}).get("ran_at"))
            if has_run and "未通过" in {str(key) for key in keys}:
                failed += 1
        facts["failed"] = failed
    # 最近一次回归 run（只读）；没有 run 时回落到训练事件里的 regression_run。
    try:
        runs = cq_store.list_runs(cq_identity, limit=1)
        if runs and isinstance(runs[0], dict):
            run = runs[0]
            total = int(run.get("total") or 0)
            passed = int(run.get("pass") or 0)
            if total > 0:
                facts["pass_rate"] = round(passed / total, 4)
                facts["run_pass_rate"] = facts["pass_rate"]
    except Exception:  # noqa: BLE001
        pass
    if facts["pass_rate"] is None:
        try:
            latest = None
            for raw in training_log.read_events(cq_identity):
                if raw.get("event") != "regression_run":
                    continue
                content = raw.get("content") if isinstance(raw.get("content"), dict) else {}
                total = int(content.get("total") or 0)
                if total <= 0:
                    continue
                candidate = {
                    "ts": _safe_str(raw.get("ts")),
                    "rate": round(int(content.get("pass") or 0) / total, 4),
                }
                if latest is None or candidate["ts"] >= latest["ts"]:
                    latest = candidate
            if latest is not None:
                facts["pass_rate"] = latest["rate"]
        except Exception:  # noqa: BLE001
            pass
    return facts


def _cq_pending_questions(engine, cq_identity: str, cq_seed: Path | None) -> int | None:
    """待裁定 CQ 题数（与 CQ 概览同源：cq/lifecycle.py summary.pending_questions）。

    纯读、不播种：只读题集 + 事件流，经 lifecycle 投影计算；任何一步失败返回
    None（前端显示「—」，不编造 0）。
    """
    try:
        from cq import lifecycle, training_state
        from cq import agenda as agenda_mod

        data = cq_store.read_set(cq_identity, cq_seed)
        view = cq_store.build_view(engine, data) if engine is not None else {}
        raw_events = training_log.read_events(cq_identity)
        events = []
        for raw in raw_events:
            if not isinstance(raw, dict):
                continue
            content = raw.get("content") if isinstance(raw.get("content"), dict) else {}
            events.append({**raw, "content": content})
        state = training_state.project_training_state(events)
        runs = cq_store.list_runs(cq_identity, limit=1)
        last_regression = runs[0] if runs else None
        agenda_items = agenda_mod.build_agenda(
            engine, cq_identity, cq_seed, view=view, state=state,
        )
        board = lifecycle.build_lifecycle(
            view=view,
            state=state,
            last_regression=last_regression,
            events=events,
            agenda_items=agenda_items,
        )
        summary = board.get("summary") if isinstance(board, dict) else None
        if not isinstance(summary, dict):
            return None
        value = summary.get("pending_questions")
        return int(value) if isinstance(value, (int, float)) else None
    except Exception:  # noqa: BLE001 —— 只读投影失败如实缺省
        return None


def home_activity(
    *,
    domain_name: str,
    display_name: str,
    cq_identity: str,
    advice_identity: str,
    extraction_identity: str,
    limit: int = 8,
) -> dict:
    """`GET /api/home/activity`：最近活动（时间倒序，纯读）。

    统一经 `process.normalize_event` 适配为信封（training / advice / extraction），
    不另造事件模型；advice 的 `at/action` 映射为 `ts/kind`。第 1 期只按时间倒序，
    不按 actor 过滤。
    """
    from cq import training_service as cq_training_service

    collected: list[dict] = []

    # 1) 训练 / 资料 / 抽取事件流
    try:
        for raw in training_log.read_events(cq_identity):
            if not isinstance(raw, dict):
                continue
            content = raw.get("content") if isinstance(raw.get("content"), dict) else {}
            event_name = _safe_str(raw.get("event") or raw.get("kind"))
            raw_envelope = {
                "event": event_name,
                "ts": _safe_str(raw.get("ts")),
                "event_id": _safe_str(raw.get("event_id") or content.get("event_id")),
                "round_id": _safe_str(content.get("round_id") or raw.get("round_id")),
                "subject_ref": _safe_str(content.get("case_id") or raw.get("subject_ref")),
                "actor_type": _safe_str(raw.get("actor_type")),
                "actor": _safe_str(raw.get("actor")),
                "content": content,
            }
            envelope = process_sdk.normalize_event(raw_envelope)
            summary = ""
            try:
                summary = str(cq_training_service._event_summary(
                    {"event": event_name, "content": content}, {}
                ))
            except Exception:  # noqa: BLE001
                summary = event_name
            collected.append({
                "source": "training",
                "kind": envelope["kind"],
                "ts": envelope["ts"],
                "actor_type": envelope["actor_type"],
                "actor": envelope["actor"],
                "round_id": envelope["round_id"],
                "subject_ref": envelope["subject_ref"],
                "event_id": envelope["event_id"],
                "summary": summary or envelope["kind"],
                "content": envelope["content"],
            })
    except Exception:  # noqa: BLE001
        pass

    # 2) 改进建议事件 + 请求（at/action → ts/kind）
    try:
        advice_data = advice_store.read(advice_identity)
    except Exception:  # noqa: BLE001
        advice_data = {}
    for proposal in advice_data.get("proposals") or []:
        if not isinstance(proposal, dict):
            continue
        pid = _safe_str(proposal.get("id"))
        for ev in proposal.get("events") or []:
            if not isinstance(ev, dict):
                continue
            action = _safe_str(ev.get("action")) or "event"
            raw_envelope = {
                "kind": f"advice:{action}",
                "ts": _safe_str(ev.get("at") or ev.get("ts")),
                "round_id": _safe_str(ev.get("round_id") or proposal.get("round_id")),
                "subject_ref": pid,
                "actor_type": _safe_str(ev.get("actor_type")),
                "actor": _safe_str(ev.get("actor")),
                "content": {**ev, "proposal_id": pid, "action": action},
            }
            envelope = process_sdk.normalize_event(raw_envelope)
            summary = ""
            try:
                summary = str(cq_training_service._advice_summary(proposal, ev))
            except Exception:  # noqa: BLE001
                summary = f"改进建议：{action}"
            collected.append({
                "source": "advice",
                "kind": envelope["kind"],
                "ts": envelope["ts"],
                "actor_type": envelope["actor_type"],
                "actor": envelope["actor"],
                "round_id": envelope["round_id"],
                "subject_ref": envelope["subject_ref"],
                "event_id": envelope["event_id"],
                "summary": summary or f"改进建议：{action}",
                "content": envelope["content"],
            })
        if not proposal.get("events"):
            created_by = proposal.get("created_by") if isinstance(proposal.get("created_by"), dict) else {}
            raw_envelope = {
                "kind": "advice:submit",
                "ts": _safe_str(proposal.get("created_at")),
                "subject_ref": pid,
                "actor_type": _safe_str(created_by.get("type")),
                "actor": _safe_str(created_by.get("name")),
                "content": {"proposal_id": pid, "title": _safe_str(proposal.get("title"))},
            }
            envelope = process_sdk.normalize_event(raw_envelope)
            title = _safe_str(proposal.get("title"))
            collected.append({
                "source": "advice",
                "kind": envelope["kind"],
                "ts": envelope["ts"],
                "actor_type": envelope["actor_type"],
                "actor": envelope["actor"],
                "round_id": envelope["round_id"],
                "subject_ref": envelope["subject_ref"],
                "event_id": envelope["event_id"],
                "summary": f"提交改进建议：{title}" if title else "提交改进建议",
                "content": envelope["content"],
            })
    for request in advice_data.get("requests") or []:
        if not isinstance(request, dict):
            continue
        created_by = request.get("created_by") if isinstance(request.get("created_by"), dict) else {}
        raw_envelope = {
            "kind": "advice:request",
            "ts": _safe_str(request.get("created_at")),
            "subject_ref": _safe_str(request.get("id")),
            "actor_type": _safe_str(created_by.get("type")),
            "actor": _safe_str(created_by.get("name")),
            "content": {
                "request_id": _safe_str(request.get("id")),
                "title": _safe_str(request.get("title")),
            },
        }
        envelope = process_sdk.normalize_event(raw_envelope)
        title = _safe_str(request.get("title"))
        collected.append({
            "source": "advice_request",
            "kind": envelope["kind"],
            "ts": envelope["ts"],
            "actor_type": envelope["actor_type"],
            "actor": envelope["actor"],
            "round_id": envelope["round_id"],
            "subject_ref": envelope["subject_ref"],
            "event_id": envelope["event_id"],
            "summary": f"登记建议请求：{title}" if title else "登记建议请求",
            "content": envelope["content"],
        })

    # 3) 抽取 provenance（手工指令 / 脚本留痕）
    try:
        extract_data = extraction_store.read(extraction_identity)
    except Exception:  # noqa: BLE001
        extract_data = {}
    for item in extract_data.get("extracts") or []:
        if not isinstance(item, dict):
            continue
        provenance = item.get("provenance") if isinstance(item.get("provenance"), dict) else {}
        raw_envelope = {
            "kind": "extraction_recorded",
            "ts": _safe_str(provenance.get("time") or provenance.get("extracted_at")),
            "subject_ref": _safe_str(item.get("extract_id")),
            "actor_type": "manual",
            "actor": _safe_str(provenance.get("extractor")),
            "content": {
                "extract_id": _safe_str(item.get("extract_id")),
                "category": _safe_str(item.get("category")),
                "source_doc": _safe_str(item.get("source_doc")),
                "status": _safe_str(item.get("status")),
            },
        }
        envelope = process_sdk.normalize_event(raw_envelope)
        extract_id = _safe_str(item.get("extract_id"))
        category = _safe_str(item.get("category"))
        summary = f"抽取原料：{extract_id}" + (f"（{category}）" if category else "")
        collected.append({
            "source": "extraction",
            "kind": envelope["kind"],
            "ts": envelope["ts"],
            "actor_type": envelope["actor_type"],
            "actor": envelope["actor"],
            "round_id": envelope["round_id"],
            "subject_ref": envelope["subject_ref"],
            "event_id": envelope["event_id"],
            "summary": summary,
            "content": envelope["content"],
        })

    # 4) 本体重载 / 保存审计流
    try:
        from api import ontology_audit

        audit_entries = ontology_audit.read(cq_identity, limit=50)
    except Exception:  # noqa: BLE001
        audit_entries = []
    for entry in audit_entries:
        if not isinstance(entry, dict):
            continue
        action = _safe_str(entry.get("action")) or "save"
        raw_envelope = {
            "kind": f"ontology:{action}",
            "ts": _safe_str(entry.get("ts")),
            "subject_ref": _safe_str(entry.get("ontology_id")),
            "actor_type": _safe_str(entry.get("actor_type")),
            "actor": _safe_str(entry.get("actor")),
            "content": {
                "path": _safe_str(entry.get("path")),
                "mode": _safe_str(entry.get("mode")),
                "outcome": _safe_str(entry.get("outcome")),
            },
        }
        envelope = process_sdk.normalize_event(raw_envelope)
        outcome = _safe_str(entry.get("outcome"))
        mode = _safe_str(entry.get("mode"))
        path_name = _safe_str(entry.get("path"))
        summary = "本体保存" + (f"（{path_name}）" if path_name else "")
        if mode == "overwrite":
            summary = "覆盖保存本体" + (f"（{path_name}）" if path_name else "")
        if outcome == "blocked":
            summary += " · 已拦截"
        collected.append({
            "source": "audit",
            "kind": envelope["kind"],
            "ts": envelope["ts"],
            "actor_type": envelope["actor_type"],
            "actor": envelope["actor"],
            "round_id": envelope["round_id"],
            "subject_ref": envelope["subject_ref"],
            "event_id": envelope["event_id"],
            "summary": summary,
            "content": envelope["content"],
        })

    # 源无时间戳就不展示（不拿当前时间填充）；按时间倒序，第 1 期不按 actor 过滤。
    filtered = [item for item in collected if _safe_str(item.get("ts"))]
    filtered.sort(key=lambda item: str(item.get("ts") or ""), reverse=True)
    items = []
    for item in filtered:
        source = item["source"]
        if source == "training":
            action_label, href = "CQ 训练", "#/cq/training"
        elif source in ("advice", "advice_request"):
            action_label, href = "改进建议", "#/ontology/advice"
        elif source == "extraction":
            action_label, href = "原料抽取", "#/materials/extracts"
        elif source == "audit":
            action_label, href = "本体保存", "#/ontology/quality"
        else:
            action_label, href = source or "活动", "#/overview"
        actor = _safe_str(item.get("actor")) or _safe_str(item.get("actor_type")) or "—"
        items.append({
            **item,
            "actor": actor,
            "action": action_label,
            "href": href,
        })
    try:
        wanted = max(1, min(int(limit or 8), 50))
    except (TypeError, ValueError):
        wanted = 8
    total = len(items)
    items = items[:wanted]
    return {
        "domain": domain_name,
        "display_name": display_name,
        "generated_at": _now(),
        "total": total,
        "items": items,
    }


# ---------------------------------------------------------------- 首页状态聚合


def home_status(
    *,
    domain_name: str,
    display_name: str,
    imported: bool,
    package_dir: str | Path | None,
    engine,
    cq_identity: str,
    cq_seed: Path | None,
    advice_identity: str,
    extraction_identity: str,
    mcp_synced: bool | None = None,
    sample: bool = False,
) -> dict:
    """`GET /api/home/status`：五项计数徽标 + 空系统判定（纯读）。"""
    extraction_stats: dict = {}
    try:
        extraction_stats = extraction_store.stats(extraction_identity)
    except Exception:  # noqa: BLE001
        extraction_stats = {}
    extraction_counts = extraction_stats.get("status_counts") or {}
    pending_extracts = int(extraction_counts.get("raw") or 0)

    advice_counts: dict = {}
    try:
        advice_view = advice_store.view(advice_identity)
        advice_counts = advice_view.get("counts") or {}
    except Exception:  # noqa: BLE001
        advice_view = {}
        advice_counts = {}
    pending_advice = int(advice_counts.get("pending") or 0)

    cq_facts = _cq_facts(engine, cq_identity, cq_seed)
    cq_failed = int(cq_facts["failed"])
    cq_pending = _cq_pending_questions(engine, cq_identity, cq_seed)

    materials_failed = 0
    materials_total = 0
    materials: dict = {}
    if package_dir:
        try:
            materials = materials_store.list_materials(Path(package_dir))
            materials_total = int(materials.get("total") or 0)
            failed_list = materials_store.list_materials(Path(package_dir), status="failed")
            materials_failed = int(failed_list.get("count") or 0)
        except Exception:  # noqa: BLE001
            materials_failed = 0
            materials_total = 0

    # #637：概览待办 5 条——「CQ 回归失败」换成「待裁定 CQ」；cq_failed 退出待办
    # 但保留在 counts（兼容旧口径与对账），待裁定未知时 count 为 None。
    badges = [
        {
            "key": "extracts_pending",
            "label": "待审原料",
            "count": pending_extracts,
            "href": "#/materials/extracts?status=raw",
            "filter": {"page": "materials/extracts", "param": "status", "value": "raw"},
        },
        {
            "key": "advice_pending",
            "label": "待决建议",
            "count": pending_advice,
            "href": "#/ontology/advice?review=pending",
            "filter": {"page": "ontology/advice", "param": "review", "value": "pending"},
        },
        {
            "key": "cq_pending",
            "label": "待裁定 CQ",
            "count": cq_pending,
            # #642：计数是 `lifecycle.summary.pending_questions`（题级待裁定），
            # 落点必须与它同源——CQ 概览的「待裁定」数字取自同一字段，再点进
            # 训练现场逐题处理。旧落点 `#/cq/cases?gap=待裁定` 的 gap 闭集里
            # 没有「待裁定」键，点进去恒空。
            "href": "#/cq/overview",
            "filter": {"page": "cq/overview", "param": "", "value": ""},
        },
        {
            "key": "materials_failed",
            "label": "资料转换失败",
            "count": materials_failed,
            "href": "#/materials?status=failed",
            "filter": {"page": "materials", "param": "status", "value": "failed"},
        },
        {
            "key": "mcp_unsynced",
            "label": "MCP 未同步",
            "count": (None if mcp_synced is None else (0 if mcp_synced else 1)),
            "href": "#/access/mcp",
            "filter": {"page": "access/mcp", "param": "", "value": ""},
        },
    ]
    counts = {badge["key"]: badge["count"] for badge in badges}
    counts["cq_failed"] = cq_failed

    # 空态按「当前领域」判定（#736）：领域种子 / 静态能力卡不算内容；
    # 其它领域的导入工作区数量也不能把当前领域的起步引导压掉。
    try:
        all_sessions = mcp_sessions.list_sessions()
    except Exception:  # noqa: BLE001
        all_sessions = []
    domain_sessions = [
        session for session in all_sessions
        if _session_domain(session, domain_name) == domain_name
    ]
    sessions_count = len(domain_sessions)
    try:
        # #736：浏览事件（workbench_viewed 以及后续 *_viewed）不算领域内容，
        # 否则空领域被打开一次后就永远不再显示空态引导。
        content_events = [
            item for item in training_log.read_events(cq_identity)
            if not str(item.get("event") or "").endswith("_viewed")
        ]
        event_count = len(content_events)
    except Exception:  # noqa: BLE001
        event_count = 0
    try:
        cq_set_exists = cq_store.set_path(cq_identity).is_file()
    except Exception:  # noqa: BLE001
        cq_set_exists = False
    try:
        workspaces_count = len(workspaces.list_workspaces())
    except Exception:  # noqa: BLE001
        workspaces_count = 0
    signals = {
        "materials": materials_total > 0,
        "extracts": int(extraction_stats.get("total") or 0) > 0,
        "advice": (
            int(advice_counts.get("total") or 0) > 0
            or int((advice_counts.get("requests") or {}).get("total") or 0) > 0
        ),
        "cq_events": event_count > 0,
        "cq_set": cq_set_exists,
        "mcp_sessions": sessions_count > 0,
        # 全局信号保留用于兼容旧调用方，但不参与当前领域的空态判定。
        "imported_workspace": bool(imported) or workspaces_count > 0,
    }
    domain_empty = not any(
        signals[key]
        for key in ("materials", "extracts", "advice", "cq_events", "cq_set", "mcp_sessions")
    )
    signals["domain_empty"] = domain_empty
    empty = domain_empty

    # #739：质量能力线的真实状态。当前没有持久化的质量运行历史，
    # 因此诚实返回「未运行」（中性），而不是把未运行硬编码成「异常」。
    quality_state = "not_run"
    quality_label = {"not_run": "未运行", "pass": "通过", "fail": "未通过"}[quality_state]

    return {
        "domain": domain_name,
        "display_name": display_name,
        "imported": bool(imported),
        "sample": bool(sample),
        "generated_at": _now(),
        "empty": empty,
        "domain_empty": domain_empty,
        "signals": signals,
        "counts": counts,
        "badges": badges,
        "quality": {
            "state": quality_state,
            "label": quality_label,
            "ran_at": None,
        },
        "references": {
            "materials_total": materials_total,
            "extracts_total": int(extraction_stats.get("total") or 0),
            "advice_total": int(advice_counts.get("total") or 0),
            "cq_total": int(cq_facts.get("total") or 0),
            "sessions": sessions_count,
        },
    }


# ---------------------------------------------------------------- 智能体名册投影


def _agent_third_metric(
    role: dict | None,
    *,
    extraction_stats: dict,
    advice_counts: dict,
    cq_facts: dict,
    session_count: int,
) -> dict:
    code = role["code"] if role else ""
    if code == "guanjia" or code == "chutiguan":
        return _third_metric(
            "regression_pass_rate",
            "回归通过率",
            cq_facts.get("pass_rate"),
            source="cq.runs / training_log.regression_run",
        )
    if code == "MD":
        status_counts = extraction_stats.get("status_counts") or {}
        value = int(status_counts.get("raw") or 0)
        return _third_metric(
            "extracts_pending",
            "原料待审",
            value,
            display=str(value),
            source="extraction_store.stats.status_counts.raw",
            available=bool(extraction_stats),
        )
    if code == "jianmoguan":
        total = int(advice_counts.get("total") or 0)
        applied = int(advice_counts.get("applied") or 0)
        value = round(applied / total, 4) if total > 0 else None
        return _third_metric(
            "advice_adopted_rate",
            "建议采纳率",
            value,
            source="advice_store.view.counts.applied / total",
        )
    if code == "AD":
        total = int(extraction_stats.get("total") or 0)
        disposition = extraction_stats.get("disposition") or {}
        changed = int(disposition.get("disposition_changed") or 0)
        value = round(changed / total, 4) if total > 0 else None
        return _third_metric(
            "disposition_changed_rate",
            "改判率",
            value,
            source="extraction_store.stats.disposition.disposition_changed / total",
        )
    if code == "zhengjuguan":
        value = cq_facts.get("coverage_real")
        return _third_metric(
            "cq_coverage_real",
            "题集可答率",
            value,
            source="cq_store.build_view.summary.coverage_real",
        )
    if code == "lianluoguan":
        return _third_metric(
            "mcp_sessions",
            "MCP 会话数",
            int(session_count),
            display=str(int(session_count)),
            source="mcp_sessions.list_sessions",
            available=True,
        )
    if code == "AU":
        return _third_metric(
            "human_traces",
            "—",
            None,
            source="AU 无智能体卡：指标挂在 human 留痕",
        )
    return _third_metric("third", "第三指标", None, source="数据面未接入")


def _make_metrics(
    *,
    recent_at: str | None,
    trace_total: int,
    third: dict,
) -> tuple[list[dict], dict]:
    recent = {
        "key": "recent_at",
        "label": "最近落账",
        "value": recent_at,
        "display": recent_at or "—",
        "available": recent_at is not None,
        "source": "ledger",
    }
    total = {
        "key": "trace_total",
        "label": "留痕（事件）",
        "value": int(trace_total),
        "display": str(int(trace_total)),
        "available": True,
        "source": "ledger",
    }
    return [recent, total, third], third


def _reversed_key(value: Any) -> tuple[int, str]:
    text = str(value or "")
    return (0, "".join(chr(0x10FFFF - ord(ch)) for ch in text)) if text else (1, "")


def _session_domain(session: dict, domain_name: str) -> str:
    raw = _safe_str(session.get("domain"))
    if raw:
        return raw
    endpoint = _safe_str(session.get("endpoint"))
    if endpoint in {"/mcp/ontology", "/mcp/cq", "/mcp"} or endpoint.endswith(("/mcp/ontology", "/mcp/cq")):
        return domain_name
    if endpoint == "/mcp/project" or endpoint.endswith("/mcp/project"):
        return "project"
    if "/mcp/" in endpoint:
        tail = endpoint.split("/mcp/", 1)[1].strip("/")
        if tail:
            return tail.split("/", 1)[0]
    return "unknown"


def _aggregate_clients(current_sessions: list[dict]) -> list[dict]:
    """#725：把当前领域的连接按客户端名归并（空名一组，命中测试残留整组隐藏）。"""
    groups: dict[str, dict] = {}
    for session in current_sessions:
        client_name = _safe_str(session.get("client_name"))
        normalized = client_name.lower()
        if normalized:
            cid = f"client:{normalized}"
            unsigned = False
            display = client_name
        else:
            cid = "client:__unsigned__"
            unsigned = True
            display = "未署名客户端"
        item = groups.get(cid)
        if item is None:
            role = _role_for(client_name) if client_name else None
            item = {
                "id": cid,
                "name": display,
                "unsigned": unsigned,
                "raw_name": client_name,
                "role": _role_view(role),
                "role_label": role["name"] if role else "",
                "sessions": [],
            }
            groups[cid] = item
        s_init = _safe_str(session.get("initialized_at"))
        s_last = _safe_str(session.get("last_seen_at") or s_init)
        tool_calls = int(session.get("tool_calls") or 0)
        write_actions = int(session.get("write_actions") or 0)
        item["sessions"].append({
            "session_id": _safe_str(session.get("session_id")),
            "initialized_at": s_init,
            "last_seen_at": s_last,
            "tool_calls": tool_calls,
            "write_actions": write_actions,
            "last_tool": _safe_str(session.get("last_tool")),
            "endpoint": _safe_str(session.get("endpoint")),
            "domain": _safe_str(session.get("domain")),
            "transport": _safe_str(session.get("transport")),
            "client_version": _safe_str(session.get("client_version")),
            "protocol_version": _safe_str(session.get("protocol_version")),
        })
    clients: list[dict] = []
    for item in groups.values():
        sessions = sorted(
            item["sessions"],
            key=lambda s: (_reversed_key(s.get("last_seen_at") or s.get("initialized_at")), s.get("session_id") or ""),
        )
        raw_name = item.pop("raw_name")
        tool_calls = sum(int(s.get("tool_calls") or 0) for s in sessions)
        write_actions = sum(int(s.get("write_actions") or 0) for s in sessions)
        first_seen = min((s["initialized_at"] for s in sessions if s.get("initialized_at")), default="")
        last_seen = max((s.get("last_seen_at") or s.get("initialized_at") or "" for s in sessions), default="")
        endpoints = sorted({s["endpoint"] for s in sessions if s.get("endpoint")})
        last_tool = next((s["last_tool"] for s in sessions if s.get("last_tool")), "")
        hidden = is_test_residue(raw_name)
        clients.append({
            "id": item["id"],
            "name": item["name"],
            "unsigned": bool(item["unsigned"]),
            "role": item["role"],
            "role_label": item["role_label"],
            "connections": len(sessions),
            "tool_calls": tool_calls,
            "write_actions": write_actions,
            "production": write_actions > 0,
            "last_tool": last_tool,
            "first_seen_at": first_seen or None,
            "last_seen_at": last_seen or None,
            "endpoints": endpoints,
            "sessions": sessions,
            "hidden": bool(hidden),
            "hidden_reason": "测试残留（verify-* / test* 等）" if hidden else "",
            "hidden_group": "test" if hidden else "",
        })
    # 排序：production desc → write_actions desc → tool_calls desc → connections desc → last_seen_at desc → name
    for key_fn, reverse in (
        (lambda c: str(c.get("name") or ""), False),
        (lambda c: str(c.get("last_seen_at") or ""), True),
        (lambda c: int(c.get("connections") or 0), True),
        (lambda c: int(c.get("tool_calls") or 0), True),
        (lambda c: int(c.get("write_actions") or 0), True),
        (lambda c: bool(c.get("production")), True),
    ):
        clients.sort(key=key_fn, reverse=reverse)
    return clients


def _degraded_project_development() -> dict:
    return {
        "unavailable": True,
        "role_labels": {},
        "projects": 0,
        "active": 0,
        "agents": 0,
        "submissions": 0,
        "recent_at": None,
        "items": [],
    }


def build_agents(
    *,
    domain_name: str,
    display_name: str,
    imported: bool,
    engine,
    cq_identity: str,
    cq_seed: Path | None,
    advice_identity: str,
    extraction_identity: str,
    mcp_config: dict,
    sessions: list[dict] | None = None,
) -> dict:
    """`GET /api/agents`（#725 version 2）：当前领域名册 + 客户端归并 + 项目开发维度。

    四个维度各算各的，不相加：
      - 账本事件（谁在写，summary.events）
      - MCP 连接（当前领域通道，按客户端名归并，summary.connections）
      - 其它通道（跨领域 / 项目通道，只给聚合计数，summary.other_channels）
      - 项目开发（只读领域中心项目，不按当前领域过滤，project_development）
    """
    events, _stats = _collect_events(cq_identity=cq_identity, advice_identity=advice_identity)
    session_items = list(sessions) if sessions is not None else mcp_sessions.list_sessions()

    # ---------------------------------------------------------------- 连接：当前领域 / 其它通道
    current_sessions: list[dict] = []
    other_map: dict[str, dict] = {}
    for session in session_items:
        if not isinstance(session, dict):
            continue
        channel = _session_domain(session, domain_name)
        if channel == domain_name:
            current_sessions.append(session)
            continue
        agg = other_map.setdefault(channel, {"connections": 0, "tool_calls": 0, "write_actions": 0})
        agg["connections"] += 1
        agg["tool_calls"] += int(session.get("tool_calls") or 0)
        agg["write_actions"] += int(session.get("write_actions") or 0)
    clients = _aggregate_clients(current_sessions)
    visible_clients = [c for c in clients if not c["hidden"]]
    hidden_clients = [c for c in clients if c["hidden"]]
    other_by_domain = [
        {"domain": key, **counts}
        for key, counts in sorted(
            other_map.items(), key=lambda kv: (-int(kv[1]["connections"]), kv[0]),
        )
    ]
    other_channels = {
        "connections": sum(int(item["connections"]) for item in other_by_domain),
        "tool_calls": sum(int(item["tool_calls"]) for item in other_by_domain),
        "write_actions": sum(int(item["write_actions"]) for item in other_by_domain),
        "by_domain": other_by_domain,
    }
    visible_connections = sum(int(c["connections"]) for c in visible_clients)
    visible_tool_calls = sum(int(c["tool_calls"]) for c in visible_clients)
    visible_write_actions = sum(int(c["write_actions"]) for c in visible_clients)
    visible_recent_conn = _latest_ts([str(c.get("last_seen_at") or "") for c in visible_clients])
    summary_connections = {
        "clients": len(visible_clients),
        "production_clients": sum(1 for c in visible_clients if c["production"]),
        "idle_clients": sum(1 for c in visible_clients if not c["production"]),
        "total": visible_connections,
        "tool_calls": visible_tool_calls,
        "write_actions": visible_write_actions,
        "hidden_clients": len(hidden_clients),
        "hidden_total": sum(int(c["connections"]) for c in hidden_clients),
        "recent_at": visible_recent_conn,
        "recent_at_display": visible_recent_conn or "—",
    }

    # ---------------------------------------------------------------- 事件身份（账本事件）
    buckets: dict[str, dict] = {}
    for event in events:
        bucket_kind, hidden, reason, hidden_group = classify_actor(
            event["actor_type"], event["actor"]
        )
        actor_type = event["actor_type"]
        actor = event["actor"]
        if bucket_kind == "anonymous":
            key = "anonymous"
            display = "匿名通道（mcp）"
            actor_key = ""
        else:
            actor_key = actor.lower() if actor else actor_type.lower()
            key = f"{bucket_kind}:{actor_key}"
            display = actor or actor_type or "未命名"
        bucket = buckets.get(key)
        if bucket is None:
            bucket = {
                "kind": bucket_kind,
                "key": key,
                "actor": actor if bucket_kind != "anonymous" else "",
                "actor_type": actor_type or ("agent" if bucket_kind == "anonymous" else ""),
                "name": display,
                "default_hidden": hidden,
                "hidden_reason": reason,
                "hidden_group": hidden_group,
                "ts": [],
                "events": [],
                "sources": set(),
                "actors": set(),
                "actor_types": set(),
            }
            buckets[key] = bucket
        if bucket_kind == "anonymous":
            bucket["actors"].add(actor)
            bucket["actor_types"].add(actor_type or "agent")
            bucket["kind"] = "anonymous"
        bucket["ts"].append(event["ts"])
        bucket["events"].append(event["event"])
        bucket["sources"].add(event["source"])
        if not bucket["actor_type"] and actor_type:
            bucket["actor_type"] = actor_type

    named_actors = {
        actor.lower()
        for item in buckets.values()
        if item["kind"] == "named" for actor in item.get("actors") or {item["actor"]}
    }
    for item in buckets.values():
        if item["kind"] == "named":
            actors = item.get("actors") or set()
            if item.get("actor"):
                actors.add(item["actor"])
            item["actors"] = actors
            named_actors.add(str(item.get("actor") or "").lower())
    try:
        extract_data = extraction_store.read(extraction_identity)
    except Exception:  # noqa: BLE001
        extract_data = {"extracts": [], "updated_at": None}
    manifest_map: dict[str, dict] = {}
    anonymous_provenance = {"count": 0, "ts": []}
    for raw_item in extract_data.get("extracts") or []:
        if not isinstance(raw_item, dict):
            continue
        provenance = raw_item.get("provenance") if isinstance(raw_item.get("provenance"), dict) else {}
        extractor = _safe_str(provenance.get("extractor"))
        ts = _safe_str(
            provenance.get("time")
            or provenance.get("extracted_at")
            or extract_data.get("updated_at")
        )
        if extractor.lower() in ANONYMOUS_ACTORS:
            anonymous_provenance["count"] += 1
            if ts:
                anonymous_provenance["ts"].append(ts)
            continue
        if extractor.lower() in named_actors:
            continue
        entry = manifest_map.get(extractor) or {"count": 0, "ts": []}
        entry["count"] += 1
        if ts:
            entry["ts"].append(ts)
        manifest_map[extractor] = entry

    anonymous_item = buckets.get("anonymous")
    if anonymous_item is None and anonymous_provenance["count"] > 0:
        anonymous_item = {
            "kind": "anonymous",
            "key": "anonymous",
            "actor": "",
            "actor_type": "agent",
            "name": "匿名通道（mcp）",
            "default_hidden": False,
            "hidden_reason": "",
            "hidden_group": "",
            "ts": list(anonymous_provenance["ts"]),
            "events": ["extraction_provenance"] * anonymous_provenance["count"],
            "sources": {"extraction_provenance"},
            "actors": {""},
            "actor_types": {"agent"},
        }
        buckets["anonymous"] = anonymous_item
    elif anonymous_item is not None and anonymous_provenance["count"] > 0:
        if anonymous_provenance["ts"]:
            anonymous_item["ts"].extend(anonymous_provenance["ts"])

    # 共享事实（只读）
    try:
        extraction_stats = extraction_store.stats(extraction_identity)
    except Exception:  # noqa: BLE001
        extraction_stats = {}
    try:
        advice_counts = advice_store.view(advice_identity).get("counts") or {}
    except Exception:  # noqa: BLE001
        advice_counts = {}
    cq_facts = _cq_facts(engine, cq_identity, cq_seed)
    connection_count_for_third = visible_connections

    cards: list[dict] = []
    named_events = 0
    for bucket in buckets.values():
        kind = bucket["kind"]
        if kind == "anonymous":
            continue
        recent = _latest_ts(bucket["ts"])
        trace_total = len(bucket["events"])
        role = _role_for(bucket["actor"])
        third = _agent_third_metric(
            role,
            extraction_stats=extraction_stats,
            advice_counts=advice_counts,
            cq_facts=cq_facts,
            session_count=connection_count_for_third,
        )
        default_hidden = bool(bucket["default_hidden"])
        hidden_reason = bucket["hidden_reason"]
        hidden_group = bucket["hidden_group"]
        if kind == "named" and role and not role.get("has_agent_card", True):
            default_hidden = True
            hidden_reason = "裁定放行岗（AU）不可委托：无智能体卡，指标挂 human 留痕"
            hidden_group = "non_delegable"
        metrics, _ = _make_metrics(recent_at=recent, trace_total=trace_total, third=third)
        card = {
            "kind": "agent" if kind == "named" else "hidden",
            "identity_kind": kind,
            "id": f"{kind}:{bucket['key']}",
            "name": bucket["name"],
            "actor": bucket["actor"],
            "actor_type": bucket["actor_type"],
            "role": _role_view(role),
            "role_label": role["name"] if role else "",
            "default_hidden": default_hidden,
            "hidden_reason": hidden_reason,
            "hidden_group": hidden_group,
            "metrics": metrics,
            "recent_at": recent,
            "trace_total": trace_total,
            "third_metric": third,
            "sources": sorted(bucket["sources"]),
            "event_counts": _count_events(bucket["events"]),
            "capability_cards": list(role.get("capability_cards") or []) if role else [],
        }
        if kind == "named":
            named_events += trace_total
            if card["kind"] == "agent":
                card["title"] = bucket["name"]
        cards.append(card)

    # 手工指令（extraction provenance 留痕）
    for extractor, info in sorted(manifest_map.items()):
        hidden = is_test_residue(extractor)
        role = _role_for(extractor)
        recent = _latest_ts(info["ts"])
        count = int(info["count"])
        third = _third_metric(
            "extract_count",
            "抽取原料数",
            count,
            display=str(count),
            source="extraction.provenance.extractor",
            available=True,
        )
        metrics, _ = _make_metrics(recent_at=recent, trace_total=count, third=third)
        cards.append({
            "kind": "manual",
            "identity_kind": "manual",
            "id": f"manual:{extractor.lower()}",
            "name": extractor,
            "actor": extractor,
            "actor_type": "manual",
            "role": _role_view(role),
            "role_label": role["name"] if role else "",
            "default_hidden": bool(hidden),
            "hidden_reason": "测试残留（verify-* / test* 等）" if hidden else "",
            "hidden_group": "test" if hidden else "",
            "metrics": metrics,
            "recent_at": recent,
            "trace_total": count,
            "third_metric": third,
            "sources": ["extraction_provenance"],
            "capability_cards": list(role.get("capability_cards") or []) if role else [],
            "hint": "手工指令 / 脚本在抽取 provenance.extractor 留痕。",
        })

    # 匿名通道桶（存在即列出）
    anonymous_events = 0
    anonymous_ratio = None
    if anonymous_item is not None:
        recent = _latest_ts(anonymous_item["ts"])
        trace_total = len(anonymous_item["events"])
        anonymous_events = trace_total
        agent_total = named_events + anonymous_events
        anonymous_ratio = round(anonymous_events / agent_total, 4) if agent_total else None
        third = _third_metric(
            "anonymous_ratio",
            "未归因占比",
            anonymous_ratio,
            display=_display_pct(anonymous_ratio),
            source="anonymous_events / agent_events",
            available=anonymous_ratio is not None,
        )
        metrics, _ = _make_metrics(recent_at=recent, trace_total=trace_total, third=third)
        cards.append({
            "kind": "anonymous",
            "identity_kind": "anonymous",
            "id": "anonymous",
            "name": "匿名通道（mcp）",
            "actor": "",
            "actor_type": "agent",
            "role": None,
            "role_label": "",
            "default_hidden": False,
            "hidden_reason": "",
            "hidden_group": "",
            "metrics": metrics,
            "recent_at": recent,
            "trace_total": trace_total,
            "third_metric": third,
            "anonymous_events": anonymous_events,
            "anonymous_ratio": anonymous_ratio,
            "anonymous_ratio_display": _display_pct(anonymous_ratio),
            "sources": sorted(anonymous_item["sources"]),
            "capability_cards": [],
            "hint": (
                "写操作未自报 actor，回落到默认通道 mcp。补齐方式：调用写工具时带上 "
                "actor（如 guanjia / chutiguan / zhishihuoqu）；后续留痕会自动归因到具名智能体卡，"
                "历史匿名事件仅做占比呈现，不迁移、不改写账本。"
            ),
        })

    visible_event_cards = [
        card for card in cards
        if not card.get("default_hidden") and card.get("kind") != "hidden"
    ]
    empty = not visible_event_cards and not visible_clients
    if empty:
        third = _third_metric("third", "第三指标", None, source="尚未接入")
        metrics, _ = _make_metrics(recent_at=None, trace_total=0, third=third)
        cards.append({
            "kind": "empty",
            "identity_kind": "empty",
            "id": "empty",
            "name": "尚未接入智能体",
            "actor": "",
            "actor_type": "",
            "role": None,
            "role_label": "",
            "default_hidden": False,
            "hidden_reason": "",
            "hidden_group": "",
            "metrics": metrics,
            "recent_at": None,
            "trace_total": 0,
            "third_metric": third,
            "sources": [],
            "capability_cards": [],
            "non_identity": True,
            "message": "尚无智能体连接或留痕：在接入向导复制 MCP 配置，或先把能力卡示例指令交给外部智能体。",
        })

    order = {"agent": 0, "manual": 1, "anonymous": 2, "empty": 3, "hidden": 4}
    cards.sort(key=lambda item: (
        order.get(item.get("kind"), 9),
        -int(item.get("trace_total") or 0),
        str(item.get("id") or ""),
    ))

    # 事件摘要（四个维度各算各的，不相加）
    hidden_human_events = sum(len(item["events"]) for item in buckets.values() if item["kind"] == "human")
    hidden_other_events = sum(
        len(item["events"]) for item in buckets.values()
        if item["kind"] in {"system", "cli", "test", "other"}
    )
    agent_total = named_events + anonymous_events
    events_recent = _latest_ts([
        ts for item in buckets.values() for ts in item["ts"]
    ])
    summary_events = {
        "agent_total": agent_total,
        "named": named_events,
        "anonymous": anonymous_events,
        "anonymous_ratio": (
            round(anonymous_events / agent_total, 4) if agent_total else None
        ),
        "anonymous_ratio_display": _display_pct(
            anonymous_events / agent_total if agent_total else None
        ),
        "hidden_human": hidden_human_events,
        "hidden_other": hidden_other_events,
        "recent_at": events_recent,
        "recent_at_display": events_recent or "—",
    }

    human_buckets = [item for item in buckets.values() if item["kind"] == "human"]
    human_recent = _latest_ts([ts for item in human_buckets for ts in item["ts"]])
    human_total = sum(len(item["events"]) for item in human_buckets)

    roles_view = []
    for role in ROLE_DEFS:
        roles_view.append({
            "code": role["code"],
            "name": role["name"],
            "aliases": list(role["aliases"]),
            "has_agent_card": bool(role.get("has_agent_card", True)),
            "non_delegable": bool(role.get("non_delegable", False)),
            "capability_cards": list(role.get("capability_cards") or []),
            "responsibility": role["responsibility"],
        })

    # 向导「连接验证」：当前领域、排除测试残留后的可见连接
    visible_sessions = [
        dict(session)
        for client in visible_clients
        for session in client.get("sessions") or []
    ]
    visible_sessions.sort(key=lambda s: (
        _reversed_key(s.get("last_seen_at") or s.get("initialized_at")),
        s.get("session_id") or "",
    ))

    actor_convention = (
        "写工具 actor 用小写字母开头、最长 32 位 [a-z0-9_-]，例如 guanjia / chutiguan / "
        "zhishihuoqu；留空回落 mcp（匿名通道桶）。"
    )
    wizard = {
        "steps": [
            {
                "id": "connect",
                "order": 1,
                "title": "复制 MCP 配置",
                "description": "把双端点配置写入外部智能体的 MCP 客户端；actor 按岗位代号命名。",
                "mcp": mcp_config,
                "actor_convention": actor_convention,
            },
            {
                "id": "verify",
                "order": 2,
                "title": "连接验证",
                "description": "启用 MCP 后客户端会发 initialize；会话登记亮灯即连接成功（不落任务台账）。",
                "sessions": visible_sessions,
                "sessions_count": len(visible_sessions),
                "clients": visible_clients,
            },
            {
                "id": "first_task",
                "order": 3,
                "title": "第一单",
                "description": "复制一段能力卡示例指令给外部智能体试跑；教学演示不落账、不生成任务实例。",
                "example_prompt": "",
                "example_prompt_hint": "打开能力卡复制示例指令；产物经既有通道回流，裁定留痕在账本。",
            },
        ],
    }

    try:
        from domain_center import store as domain_store

        project_development = domain_store.project_development_snapshot()
    except Exception:  # noqa: BLE001 —— 项目读取异常只降级该维度
        project_development = _degraded_project_development()

    return {
        "version": 2,
        "domain": domain_name,
        "display_name": display_name,
        "imported": bool(imported),
        "generated_at": _now(),
        "replayable": True,
        "empty": bool(empty),
        "summary": {
            "events": summary_events,
            "connections": summary_connections,
            "other_channels": other_channels,
        },
        "human": {
            "events": human_total,
            "recent_at": human_recent,
            "recent_at_display": human_recent or "—",
            "note": "裁定放行岗（AU）没有智能体卡；裁定与放行指标挂在 human 留痕上。",
        },
        "cards": cards,
        "clients": clients,
        "project_development": project_development,
        "roles": roles_view,
        "actor_convention": actor_convention,
        "mcp": mcp_config,
        "wizard": wizard,
    }


def _count_events(events: list[str]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for event in events:
        key = str(event or "")
        counts[key] = counts.get(key, 0) + 1
    return dict(sorted(counts.items()))


__all__ = [
    "ANONYMOUS_ACTORS",
    "ROLE_DEFS",
    "build_agents",
    "classify_actor",
    "home_status",
    "is_test_residue",
]
