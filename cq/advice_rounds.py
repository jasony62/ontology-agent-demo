"""图谱改进轮的开关与收口编排（#512 / #514）。

轮次边界复用已有 `round_opened` / `round_closed` / `criterion_result` 事件形状，
轮号单独用 `IR-YYYYMMDD-NN`，与 CQ 训练轮 `R13-...` 互不串号。

本模块只做编排：写事件统一走 `training_service.training_write`（保证 `seq` 连续、
审计一致），判据计算交给纯函数模块 `cq.improvement_criteria`。
"""

from __future__ import annotations

from advice import store as advice_store
from api import ontology_audit
from cq import cq_store, improvement_criteria, training_log, training_service

# 建议工具面（#392 / #512）：C2 静态扫描的基线。纯函数接受任意工具名，
# 这里给出当前实际注册面；出现采纳类名字会被判 fail。
DEFAULT_TOOL_NAMES = (
    "ontology_advice_context",
    "ontology_advice_shape",
    "ontology_advice_validate",
    "ontology_advice_submit",
    "ontology_advice_resume",
    "ontology_advice_list",
    "advice_round_open",
    "advice_round_close",
)


def open_round(
    ontology_id: str,
    *,
    round_id: str = "",
    note: str = "",
    baseline: str = "",
    snapshot_ref: str = "",
    actor_type: str = "human",
    actor: str = "web",
) -> dict:
    """开一轮图谱改进；不传轮号时按当日序号自动分配。

    #544：`actor_type` / `actor` 由调用方透传（REST 默认 human/web，MCP 传 agent）。
    """
    rid = str(round_id or "").strip() or training_service.next_advice_round_id(ontology_id)
    payload: dict = {"round_id": rid}
    for key, value in (
        ("snapshot_ref", snapshot_ref), ("baseline", baseline), ("note", note),
    ):
        text = str(value or "").strip()
        if text:
            payload[key] = text
    written = training_service.training_write(
        ontology_id, "round_opened", payload, actor_type=actor_type, actor=actor,
    )
    return {
        "round_id": rid,
        "event": written["event"],
        # #531：改进轮 endpoint 只回改进轮视图（缺省是 CQ 视图）。
        **training_service.list_rounds(ontology_id, kind="improvement"),
    }


def _has_write(
    round_id: str,
    proposals: list[dict],
    timeline_items: list[dict],
) -> bool:
    for item in timeline_items:
        if (
            item.get("source") == "advice"
            and str(item.get("round_id") or "") == round_id
            and item.get("kind") == "approve_apply"
        ):
            return True
    return any(
        str(proposal.get("round_id") or "") == round_id
        and str(proposal.get("status") or "") == "applied"
        for proposal in proposals
    )


def _round_inputs(
    ontology_id: str,
    rid: str,
    *,
    tool_names=DEFAULT_TOOL_NAMES,
) -> dict:
    """收轮 / 预览共用的一次取数与判据计算（纯读，不写事件）。"""
    proposals = advice_store.read(ontology_id).get("proposals") or []
    timeline = training_service.timeline(ontology_id, round_id=rid, limit=1000)
    items = timeline.get("items") or []
    audit_entries = ontology_audit.read(ontology_id, limit=10000)
    runs = cq_store.list_runs(ontology_id, limit=1000)
    round_runs = [run for run in runs if str(run.get("round_id") or "") == rid]
    history_runs = [run for run in runs if str(run.get("round_id") or "") != rid]
    has_write = _has_write(rid, proposals, items)
    has_advice = any(
        item.get("source") == "advice" and str(item.get("round_id") or "") == rid
        for item in items
    )
    has_proposal = any(
        str(proposal.get("round_id") or "") == rid for proposal in proposals
    )

    # #512 验收 6：零建议轮只留开 / 收两条，不硬凑判据。
    results = [] if not (has_advice or has_proposal) else improvement_criteria.evaluate(
        rid,
        timeline_items=items,
        proposals=proposals,
        audit_entries=audit_entries,
        round_runs=round_runs,
        history_runs=history_runs,
        has_write=has_write,
        tool_names=tool_names,
    )
    labels = dict(improvement_criteria.CRITERIA)
    criteria = [
        {**result, "label": labels.get(result["criterion"], "")}
        for result in results
    ]
    return {
        "results": results,
        "criteria": criteria,
        "recommended": improvement_criteria.recommend_outcome(results),
    }


def preview_round(
    ontology_id: str,
    round_id: str,
    *,
    tool_names=DEFAULT_TOOL_NAMES,
) -> dict:
    """只读预览收轮判据（#544）：复用收口的取数与纯函数，不写任何事件。"""
    rid = training_log.validate_round_id(str(round_id or ""))
    if not rid:
        raise ValueError("预览必须指定 round_id")
    data = _round_inputs(ontology_id, rid, tool_names=tool_names)
    return {
        "round_id": rid,
        "recommended_outcome": data["recommended"],
        "criteria": data["criteria"],
    }


def close_round(
    ontology_id: str,
    round_id: str,
    *,
    outcome: str = "",
    note: str = "",
    tool_names=DEFAULT_TOOL_NAMES,
    actor_type: str = "human",
    actor: str = "web",
) -> dict:
    """收口：先逐条落判据，再按结果推荐 / 写入收口结论。

    `outcome` 为空时采用推荐值（有 fail → carried，否则 closed）；显式传入
    可覆盖推荐值，覆盖理由写进 `round_closed.note`。
    #544：`actor_type` / `actor` 由调用方透传，判据事件与收口事件使用同一组值。
    """
    rid = training_log.validate_round_id(str(round_id or ""))
    if not rid:
        raise ValueError("收口必须指定 round_id")

    data = _round_inputs(ontology_id, rid, tool_names=tool_names)
    results = data["results"]
    recommended = data["recommended"]
    for result in results:
        payload: dict = {
            "round_id": rid,
            "criterion": result["criterion"],
            "result": result["result"],
        }
        if result.get("note"):
            payload["note"] = result["note"]
        if result.get("evidence_ref"):
            payload["evidence_ref"] = result["evidence_ref"]
        training_service.training_write(
            ontology_id, "criterion_result", payload,
            actor_type=actor_type, actor=actor,
        )

    final = str(outcome or "").strip() or recommended
    if final not in {"closed", "abandoned", "carried"}:
        raise ValueError(f"收口结论非法：{final!r}；只接受 closed / abandoned / carried")

    note_parts: list[str] = []
    if str(note or "").strip():
        note_parts.append(str(note).strip())
    failed = [item["criterion"] for item in results if item["result"] == "fail"]
    if failed:
        note_parts.append("未通过判据：" + "、".join(failed))
    if outcome and final != recommended:
        note_parts.append(f"人工覆盖推荐值 {recommended}")
    final_note = "；".join(note_parts)

    payload = {"round_id": rid, "outcome": final}
    if final_note:
        payload["note"] = final_note
    written = training_service.training_write(
        ontology_id, "round_closed", payload, actor_type=actor_type, actor=actor,
    )
    return {
        "round_id": rid,
        "recommended_outcome": recommended,
        "outcome": final,
        "criteria": results,
        "event": written["event"],
        # #531：改进轮 endpoint 只回改进轮视图（缺省是 CQ 视图）。
        **training_service.list_rounds(ontology_id, kind="improvement"),
    }


__all__ = ["DEFAULT_TOOL_NAMES", "close_round", "open_round", "preview_round"]
