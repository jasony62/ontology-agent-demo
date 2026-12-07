"""图谱改进轮的验收判据（#514）：四个纯函数 + 一次汇总。

输入都是已经读好的数据——本轮时间线条目、建议资产、写盘审计、回归 run 列表；
本模块**不做 IO**，也不改任何状态，只回答「这一轮改对了吗」。

四条判据都复用既有的 `criterion_result` 事件与五值结论
（`pass / fail / deferred / unverified / not_applicable`），slug 跨轮稳定，
不按当轮序号命名：

    advice_event_coverage     本轮建议事件全部可在时间线按轮查到
    human_adoption            采纳动作的操作者是人
    write_audit_complete      写盘有结构化审计，改前改后可查
    regression_not_degraded   写盘后回归通过数不低于写盘前
"""

from __future__ import annotations

from collections import Counter
from typing import Any, Iterable, Mapping, Sequence

CRITERIA = (
    ("advice_event_coverage", "本轮建议事件全部可在时间线按轮查到"),
    ("human_adoption", "采纳动作的操作者是人"),
    ("write_audit_complete", "写盘有结构化审计，改前改后可查"),
    ("regression_not_degraded", "写盘后回归通过数不低于写盘前"),
)
CRITERION_SLUGS = tuple(slug for slug, _label in CRITERIA)

# C2 的工具面静态扫描：出现「采纳类」工具名即判 fail。建议工具里只有提交 /
# 读取，不应存在任何能替人采纳的入口。
_ADOPTION_TERMS = ("apply", "adopt", "approve", "accept", "dispose")


def _result(
    criterion: str,
    result: str,
    *,
    note: str = "",
    evidence_ref: str = "",
) -> dict:
    return {
        "criterion": criterion,
        "result": result,
        "note": note,
        "evidence_ref": evidence_ref,
    }


def _effective_round(proposal: Mapping[str, Any], event: Mapping[str, Any]) -> str:
    return str(event.get("round_id") or proposal.get("round_id") or "")


def is_adoption_tool(name: str) -> bool:
    """工具名是否像「替人采纳」（C2 静态扫描用）。"""
    lowered = str(name or "").lower()
    return "advice" in lowered and any(term in lowered for term in _ADOPTION_TERMS)


def check_event_coverage(
    round_id: str,
    timeline_items: Sequence[Mapping[str, Any]],
    proposals: Sequence[Mapping[str, Any]],
) -> dict:
    """C1：本轮建议事件必须逐条出现在按轮时间线里。"""
    expected: list[tuple[str, str, str]] = []
    for proposal in proposals:
        pid = str(proposal.get("id") or "")
        for event in proposal.get("events") or []:
            if not isinstance(event, Mapping):
                continue
            if _effective_round(proposal, event) != round_id:
                continue
            expected.append((pid, str(event.get("action") or ""), str(event.get("at") or "")))

    actual: list[tuple[str, str, str]] = []
    for item in timeline_items:
        if item.get("source") != "advice" or str(item.get("round_id") or "") != round_id:
            continue
        content = item.get("content") or {}
        actual.append((
            str(item.get("ref") or ""),
            str(item.get("kind") or ""),
            str(content.get("at") or item.get("ts") or ""),
        ))

    # 同秒同动作可能重复，按多重集对拍，不用 set 抹掉重复。
    missing = Counter(expected) - Counter(actual)
    if not missing:
        return _result("advice_event_coverage", "pass", evidence_ref=f"timeline:{round_id}")
    details = "、".join(
        f"{pid}/{action}" for pid, action, _at in missing.elements()
    )
    return _result(
        "advice_event_coverage", "fail",
        note=f"时间线缺少 {sum(missing.values())} 条建议事件：{details}",
        evidence_ref=f"timeline:{round_id}",
    )


def check_human_adoption(
    round_id: str,
    timeline_items: Sequence[Mapping[str, Any]],
    tool_names: Iterable[str] = (),
) -> dict:
    """C2：采纳动作只能由人执行；工具面不得出现采纳类入口。"""
    bad_humans: list[str] = []
    for item in timeline_items:
        if (
            item.get("source") == "advice"
            and str(item.get("round_id") or "") == round_id
            and item.get("kind") == "approve_apply"
            and str(item.get("actor_type") or "") != "human"
        ):
            bad_humans.append(str(item.get("ref") or "?"))
    offending = sorted({str(name) for name in tool_names if is_adoption_tool(name)})

    notes: list[str] = []
    if bad_humans:
        notes.append(f"非人采纳：{'、'.join(bad_humans)}")
    if offending:
        notes.append(f"工具面存在采纳入口：{'、'.join(offending)}")
    if notes:
        return _result(
            "human_adoption", "fail", note="；".join(notes),
            evidence_ref=f"timeline:{round_id}",
        )
    return _result("human_adoption", "pass", evidence_ref=f"timeline:{round_id}")


def check_write_audit(
    round_id: str,
    audit_entries: Sequence[Mapping[str, Any]],
    proposal_ids: Iterable[str],
) -> dict:
    """C3：本轮写盘必须有结构化审计，且改前 / 改后 / 原因 / 建议号齐全。

    #522 缺口 C：有写盘尝试但全被 G1/G2 拦截时，与「根本没改」分开说——
    审计里有 blocked 条目，不能让 note 写成「本轮无写盘」。
    """
    ids = {str(pid) for pid in proposal_ids}
    relevant = [
        entry for entry in audit_entries
        if str(entry.get("proposal_id") or "") in ids
        and str(entry.get("outcome") or "ok") == "ok"
    ]
    if not relevant:
        blocked = [
            entry for entry in audit_entries
            if str(entry.get("proposal_id") or "") in ids
            and str(entry.get("outcome") or "") == "blocked"
        ]
        if blocked:
            return _result(
                "write_audit_complete", "not_applicable",
                note=f"本轮写盘全部被拦截（{len(blocked)} 条），无成功写盘",
                evidence_ref=f"timeline:{round_id}",
            )
        return _result(
            "write_audit_complete", "not_applicable",
            note="本轮无写盘", evidence_ref=f"timeline:{round_id}",
        )
    required = ("before_hash", "after_hash", "reason", "proposal_id")
    broken = [
        str(entry.get("proposal_id") or "?")
        for entry in relevant
        if any(not str(entry.get(field) or "").strip() for field in required)
    ]
    if broken:
        return _result(
            "write_audit_complete", "fail",
            note=f"审计字段不全：{'、'.join(broken)}",
            evidence_ref=f"audit:{broken[0]}",
        )
    return _result(
        "write_audit_complete", "pass",
        evidence_ref=f"audit:{relevant[0].get('proposal_id')}",
    )


def _pass_count(run: Mapping[str, Any]) -> int:
    try:
        return int(run.get("pass") or 0)
    except (TypeError, ValueError):
        return 0


def _total(run: Mapping[str, Any]) -> int:
    try:
        return int(run.get("total") or 0)
    except (TypeError, ValueError):
        return 0


def _ran_at(run: Mapping[str, Any]) -> str:
    return str(run.get("ran_at") or "")


def _failed_ids(run: Mapping[str, Any], baseline_states: Mapping[str, str]) -> list[str]:
    failed = []
    for case in run.get("cases") or []:
        if not isinstance(case, Mapping):
            continue
        cid = str(case.get("id") or "")
        if not cid:
            continue
        # 只列「基线通过、本轮没通过」的题，避免把一直不过的题算成退化。
        if str(case.get("state") or "") != "pass" and baseline_states.get(cid) == "pass":
            failed.append(str(case.get("short_id") or cid))
    return failed


def _compare(
    current: Mapping[str, Any],
    baseline: Mapping[str, Any],
    *,
    suffix: str = "",
) -> dict:
    """两次 run 的通过数比较；题集规模不同时判「不可比」而不是退化（#522）。"""
    run_ref = f"runs:{current.get('run_id') or _ran_at(current)}"
    current_total = _total(current)
    baseline_total = _total(baseline)
    if current_total != baseline_total:
        return _result(
            "regression_not_degraded", "unverified",
            note=(
                f"题集规模不同（本轮 {current_total} / 基线 {baseline_total}），"
                f"通过数不可比{suffix}"
            ),
            evidence_ref=run_ref,
        )
    current_pass = _pass_count(current)
    baseline_pass = _pass_count(baseline)
    if current_pass >= baseline_pass:
        return _result(
            "regression_not_degraded", "pass",
            note=f"通过 {current_pass}（基线 {baseline_pass}）{suffix}",
            evidence_ref=run_ref,
        )
    baseline_states = {
        str(case.get("id")): str(case.get("state") or "")
        for case in baseline.get("cases") or []
        if isinstance(case, Mapping)
    }
    failed = _failed_ids(current, baseline_states)
    detail = f"：{'、'.join(failed)}" if failed else ""
    return _result(
        "regression_not_degraded", "fail",
        note=f"通过数 {current_pass} < 基线 {baseline_pass}{detail}{suffix}",
        evidence_ref=run_ref,
    )


def check_regression_not_degraded(
    round_id: str,
    round_runs: Sequence[Mapping[str, Any]],
    history_runs: Sequence[Mapping[str, Any]],
    *,
    has_write: bool,
    write_ts: tuple[str, str] | None = None,
) -> dict:
    """C4：写盘后回归通过数不低于写盘前（#514 / #522）。

    `write_ts` 是本轮成功写盘的时间窗 `(首次, 末次)`。给了就按时间取基线
    （首次写盘前最近一条）与 after（末次写盘后最近一条），不再依赖
    `list_runs` 的返回位置；没给则保持原行为：按上一轮历史 run 对比。

    零写盘 → not_applicable；写盘前 / 后缺 run、题集规模不可比、写盘与
    回归落在同一秒无法分辨先后 → unverified；通过数下降 → fail。
    """
    if not has_write:
        return _result(
            "regression_not_degraded", "not_applicable",
            note="本轮无写盘", evidence_ref=f"timeline:{round_id}",
        )

    if write_ts is None:
        # 退化路径：老调用方没有写盘时间，按「上一轮」对比（#514 原语义）。
        if not round_runs:
            return _result(
                "regression_not_degraded", "unverified",
                note="本轮写盘后没有回归 run", evidence_ref=f"timeline:{round_id}",
            )
        baseline = next(
            (run for run in history_runs if str(run.get("round_id") or "") != round_id),
            None,
        )
        if baseline is None:
            return _result(
                "regression_not_degraded", "unverified",
                note="基线缺失：没有历史回归 run", evidence_ref=f"timeline:{round_id}",
            )
        return _compare(
            round_runs[0], baseline,
            suffix="；未提供写盘时间，按上一轮对比",
        )

    first_ts, last_ts = (str(write_ts[0]), str(write_ts[1]))

    # 时间窗内的 run 必须带 ran_at；没有时间戳的 run 无法参与前后判定。
    timed = [run for run in list(round_runs) + list(history_runs) if _ran_at(run)]

    baseline_pool = [run for run in timed if _ran_at(run) < first_ts]
    baseline = max(baseline_pool, key=_ran_at) if baseline_pool else None

    after_pool = [
        run for run in round_runs if _ran_at(run) and _ran_at(run) > last_ts
    ]
    if not after_pool:
        # 本轮没跑：写盘后别的轮次跑过的回归也能当 after（时间上确实在写盘后）。
        after_pool = [
            run for run in history_runs if _ran_at(run) and _ran_at(run) > last_ts
        ]
    current = min(after_pool, key=_ran_at) if after_pool else None

    same_second = any(
        _ran_at(run) in {first_ts, last_ts} for run in timed
    )
    ambiguous = (
        "写盘与回归记录在同一秒（时间精度到秒），无法判断先后"
        if same_second else ""
    )

    if current is None and baseline is None:
        return _result(
            "regression_not_degraded", "unverified",
            note=ambiguous or "写盘前后都没有回归 run",
            evidence_ref=f"timeline:{round_id}",
        )
    if current is None:
        return _result(
            "regression_not_degraded", "unverified",
            note=ambiguous or "本轮写盘后没有回归 run（末次写盘后无 run）",
            evidence_ref=f"timeline:{round_id}",
        )
    if baseline is None:
        return _result(
            "regression_not_degraded", "unverified",
            note=ambiguous or "基线缺失：写盘前没有回归 run",
            evidence_ref=f"timeline:{round_id}",
        )
    return _compare(current, baseline)


def _write_window(
    round_ids: Iterable[str],
    audit_entries: Sequence[Mapping[str, Any]],
) -> tuple[str, str] | None:
    """本轮成功写盘的时间窗 `(首次, 末次)`（#522）；没有成功写盘时 None。

    只取 `outcome == "ok"` 的条目：被拦截的写盘没有改变本体，不能当分界。
    """
    ids = {str(pid) for pid in round_ids}
    stamps = sorted({
        str(entry.get("ts") or "")
        for entry in audit_entries
        if str(entry.get("proposal_id") or "") in ids
        and str(entry.get("outcome") or "ok") == "ok"
        and str(entry.get("ts") or "")
    })
    if not stamps:
        return None
    return stamps[0], stamps[-1]


def evaluate(
    round_id: str,
    *,
    timeline_items: Sequence[Mapping[str, Any]],
    proposals: Sequence[Mapping[str, Any]],
    audit_entries: Sequence[Mapping[str, Any]],
    round_runs: Sequence[Mapping[str, Any]],
    history_runs: Sequence[Mapping[str, Any]],
    has_write: bool,
    tool_names: Iterable[str] = (),
) -> list[dict]:
    """按固定顺序给出本轮四条判据结果。"""
    round_ids = {
        str(proposal.get("id") or "")
        for proposal in proposals
        if str(proposal.get("round_id") or "") == round_id and proposal.get("id")
    }
    # 跨轮处置：第 1 轮提交、第 2 轮采纳时，审计挂在建议号上，按事件补进来。
    round_ids.update(
        str(item.get("ref") or "")
        for item in timeline_items
        if item.get("source") == "advice"
        and str(item.get("round_id") or "") == round_id
        and item.get("kind") in {"approve_apply", "approve_blocked"}
        and item.get("ref")
    )
    return [
        check_event_coverage(round_id, timeline_items, proposals),
        check_human_adoption(round_id, timeline_items, tool_names),
        check_write_audit(round_id, audit_entries, round_ids),
        check_regression_not_degraded(
            round_id, round_runs, history_runs,
            has_write=has_write,
            write_ts=_write_window(round_ids, audit_entries),
        ),
    ]


def recommend_outcome(results: Sequence[Mapping[str, Any]]) -> str:
    """有 fail 建议 carried（带差异进下轮），否则 closed。"""
    return "carried" if any(item.get("result") == "fail" for item in results) else "closed"


__all__ = [
    "CRITERIA",
    "CRITERION_SLUGS",
    "check_event_coverage",
    "check_human_adoption",
    "check_regression_not_degraded",
    "check_write_audit",
    "evaluate",
    "is_adoption_tool",
    "recommend_outcome",
]
