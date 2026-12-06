"""训练状态读时投影（#194）：事件流 → 现场，纯函数，不读写缓存。

#496 起，决策三态转移与决策 / 动作 / 迭代 / 熔断投影由 SDK 过程内核
（`ontology_plugin_sdk.process`）提供；本模块只保留训练线自己的补充维度：
「待确认意图」与「题目处置」。这样读路径与写路径（`training_service`）
调的是同一个转移函数，不会再出现两份规则靠 review 对齐。

答案冲突：同一 decision 的多条 feedback 按事件顺序取最后一条；每条 feedback
可带 `superseded_by` 指向被替代的事件 id，历史仍保留在 `decisions[...]`。
"""

from __future__ import annotations

from datetime import datetime, timezone

from ontology_plugin_sdk import process


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def project_training_state(events: list[dict], *, now: str | None = None) -> dict:
    """把事件列表投影成训练现场。

    返回：
      pending_decisions / pending_followups / counts / circuit_breaker /
      iterations / intent_pending / decisions（完整轨迹，供时间线 / 调试）。
    """
    now = now or _now()
    base = process.replay(events)
    decisions: dict[str, dict] = base["decisions"]
    actions: dict[str, dict] = base["actions"]
    iterations: dict[str, dict] = base["iterations"]

    # 训练线补充维度：题目级意图与处置。过程内核不认题目，这两类留在宿主。
    intent_pending: set[str] = set()
    dispositions: dict[str, dict] = {}
    for item in events:
        if not isinstance(item, dict):
            continue
        content = item.get("content")
        if not isinstance(content, dict):
            continue
        event = process.event_kind(item)
        ts = str(item.get("ts") or "")
        if event == "intent_pending_marked":
            case_id = str(content.get("case_id") or "")
            if case_id:
                intent_pending.add(case_id)
        elif event == "case_released":
            intent_pending.discard(str(content.get("case_id") or ""))
        elif event == "case_disposed":
            case_id = str(content.get("case_id") or "")
            if case_id:
                dispositions[case_id] = {**content, "ts": ts}

    pending_decisions = [
        _decision_view(item) for item in decisions.values() if item["status"] == "pending"
    ]
    pending_followups = [
        _decision_view(item) for item in decisions.values() if item["status"] == "followup"
    ]
    pending_actions = sorted(
        [item for item in actions.values() if item["status"] == "pending"],
        key=lambda item: str(item.get("requested_at") or ""),
    )

    breaker = base["circuit_breaker"]
    counts = {
        "asked": len(decisions),
        "feedback": base["feedback_count"],
        "structured_feedback": base["structured_feedback_count"],
        "pending": len(pending_decisions),
        "followup": len(pending_followups),
        "resolved": sum(1 for item in decisions.values() if item["status"] == "resolved"),
        "withdrawn": sum(1 for item in decisions.values() if item["status"] == "withdrawn"),
        "iterations": len(iterations),
        "intent_pending": len(intent_pending),
        "pending_actions": len(pending_actions),
    }
    return {
        "pending_decisions": pending_decisions,
        "pending_followups": pending_followups,
        "pending_actions": pending_actions,
        "counts": counts,
        "circuit_breaker": {
            "open": breaker is not None and not base["breaker_answered"],
            "reason": (breaker or {}).get("reason"),
            "since": (breaker or {}).get("ts"),
            "decision_id": (breaker or {}).get("decision_id"),
        },
        "iterations": list(iterations.values()),
        "intent_pending": sorted(intent_pending),
        "decisions": decisions,
        "dispositions": dispositions,
        "actions": actions,
        "now": now,
    }


def _decision_view(decision: dict) -> dict:
    latest = decision.get("latest_feedback") or {}
    return {
        "decision_id": decision.get("decision_id"),
        "kind": decision.get("kind"),
        "question": decision.get("question"),
        "options": decision.get("options") or [],
        "recommended": decision.get("recommended"),
        "reason": decision.get("reason"),
        "background": decision.get("background"),
        # #327：缺 context 统一投影成空串，避免前端拿到 null 回传时被 Pydantic 422 拒收。
        "context": decision.get("context") or "",
        "case_id": decision.get("case_id"),
        # #470：决策的轮次归属要投影出来，前端才能按轮筛选待决。
        "round_id": decision.get("round_id") or "",
        "asked_at": decision.get("asked_at"),
        "since": decision.get("since"),
        "status": decision.get("status"),
        "latest_feedback": decision.get("latest_feedback"),
        "follow_up_with": latest.get("follow_up_with"),
        "conclusion": latest.get("conclusion"),
        "basis": latest.get("basis"),
        "authorized": latest.get("authorized"),
    }


__all__ = ["project_training_state"]
