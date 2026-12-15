"""建议预检（#391 范围 4）：四闸门 + 冲突扫描 + 引擎副本预演。

预检回答的是「这条建议如果落地，会不会把本体改坏」，它自己**从不写盘、
也不改活图**：

    G1–G4   复用 `reasoner.pipeline_gate.run_gates`；四道都真跑，skipped
            如实保留（没有资产 / 导入态），绝不改写成 pass（#542）
    基线     同一组闸门先对当前断言图跑一遍，只把**本次新增**的失败计入
            `failed_at`；存量失败单列 `baseline.already_failing`，不拦本次建议
    冲突扫描 复用 `reasoner.merge_check.run_merge_check` 的三类扫描
    预演     在**新 Graph 副本**上跑 owlrl，绝不像 `Engine.infer()` 那样
             `expand(self.g)`——这是 #391 风险 2 明确点名的坑

全部通过后，调用方（REST / MCP 处置端点）才把合并后的编辑模型交给现有的
`POST /api/ontology/save` 路径写盘；本模块只提供 `content()` 生成待写内容。
"""

from __future__ import annotations

from datetime import datetime, timezone

import owlrl
from rdflib import Graph

from advice import diff as diff_mod
from reasoner import merge_check
from reasoner.pipeline_gate import GATE_NAMES, REMEDIATION, gate_switches, run_gates

# 预检接入的闸门：执行器四道都已实现，这里不再有「第二期接入」。
CONNECTED_GATES = ("G1", "G2", "G3", "G4")

# 基线比较时只看这三类证据；G1/G2 是布尔闸门，没有需要细化的证据。
_GATE_KEYS = ("G1", "G2", "G3", "G4")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _breakdown(g: Graph) -> dict:
    """在副本上物化并统计推理新增（只读，不改入参图）。"""
    from reasoner.engine import OntologyEngine

    copy = Graph()
    for triple in g:
        copy.add(triple)
    try:
        owlrl.DeductiveClosure(owlrl.OWLRL_Semantics).expand(copy)
    except Exception as exc:  # noqa: BLE001 —— 预演异常不阻断，如实回报
        return {"error": str(exc), "total": 0, "business": 0, "meta": 0, "reflexive": 0}
    # 复用引擎同一份分层口径，避免预演与真实推理各算一套。
    # `asserted` 是 `inference_breakdown()` 的输入（`added = 物化图 − 断言图`，
    # 见 reasoner/engine.py）。探针绕过了 `__init__`，必须显式补上；漏掉它
    # 会让分层统计抛异常、被下面的 except 吞成 0，预检却照常判通过（#530）。
    probe = OntologyEngine.__new__(OntologyEngine)
    probe.g, probe.raw, probe.asserted = copy, g, g
    try:
        return probe.inference_breakdown()
    except Exception as exc:  # noqa: BLE001
        return {"error": str(exc), "total": 0, "business": 0, "meta": 0, "reflexive": 0}


def content(engine, model: dict) -> str:
    """合并后的编辑模型 → RDF/XML 文本（与保存端点同一条转换）。"""
    return engine.model_to_rdf(model)


def _trace_by_gate(report: dict) -> dict[str, dict]:
    return {
        str(item.get("gate", ""))[:2]: item
        for item in report.get("gate_trace", [])
        if item.get("gate")
    }


def _skip_reason(key: str, item: dict, domain: str) -> str:
    """skipped 的对外理由；导入态统一成「无领域资产」。"""
    if not domain and key in {"G3", "G4"}:
        return "导入态无领域资产，G3/G4 如实跳过（非假通过）"
    evidence = item.get("evidence") or {}
    return str(evidence.get("reason") or item.get("reason") or "未执行")


def _short_skip_reason(reason: str) -> str:
    """结论行里的短理由（完整理由仍在 gates[Gx].reason 里）。"""
    if "导入态" in reason:
        return "导入态无领域资产"
    if "冒烟断言集为空" in reason:
        return "冒烟断言集为空"
    if "形状文件不存在" in reason:
        return "形状文件不存在"
    if "pyshacl" in reason:
        return "缺少依赖 pyshacl"
    return reason


def _gate_view(key: str, item: dict | None, domain: str, *, closed: bool = False) -> dict:
    """gate_trace 项 → 对外 gates[Gx]（status 不会被改写成 pass）。"""
    if closed:
        return {
            "gate": key,
            "status": "closed",
            "reason": "已在 pipeline/gates.json 关闭",
        }
    if not item:
        return {"gate": key, "status": "error", "reason": "闸门未返回结果"}
    status = str(item.get("status") or "error")
    view: dict = {"gate": key, "status": status}
    if status == "skipped":
        view["reason"] = _skip_reason(key, item, domain)
    elif item.get("reason"):
        view["reason"] = item["reason"]
    if item.get("evidence") is not None:
        view["evidence"] = item["evidence"]
    if item.get("remediation"):
        view["remediation"] = item["remediation"]
    return view


def _baseline_gate(item: dict | None) -> dict:
    """基线闸门结果只留比较需要的证据，不回传整份 trace。"""
    if not item:
        return {"status": "not_run"}
    evidence = item.get("evidence") or {}
    view: dict = {"status": str(item.get("status") or "error")}
    if "unmet" in evidence:
        view["unmet"] = list(evidence.get("unmet") or [])
    if "violations" in evidence:
        view["violations"] = list(evidence.get("violations") or [])
    if evidence.get("error"):
        view["error"] = evidence["error"]
    if evidence.get("reason"):
        view["reason"] = evidence["reason"]
    return view


def _unmet(item: dict) -> set[str]:
    return {str(value) for value in (item.get("evidence") or {}).get("unmet") or []}


def _violation_fingerprints(violations) -> set[tuple[str, str, str]]:
    """G4 违规指纹：(约束组件 / 形状, focusNode, path)，不看 value 等易变字段。"""
    out: set[tuple[str, str, str]] = set()
    for violation in violations or []:
        if isinstance(violation, dict):
            out.add((
                str(violation.get("constraint") or "?"),
                str(violation.get("focus_node") or "?"),
                str(violation.get("path") or "?"),
            ))
        elif isinstance(violation, (list, tuple)) and len(violation) == 3:
            out.add(tuple(str(part) for part in violation))  # type: ignore[arg-type]
        else:
            out.add(("?", str(violation), "?"))
    return out


def _violation_keys(item: dict) -> set[tuple[str, str, str]]:
    return _violation_fingerprints((item.get("evidence") or {}).get("violations"))


def _is_new_failure(key: str, baseline: dict, proposed: dict) -> bool:
    """这条闸门的失败是不是本次 diff 引入的（#542 基线对比）。

    - G1/G2：布尔；基线也失败 → 存量问题，本次不拦；基线通过而本次失败 → 新失败。
    - G3：比对 `evidence.unmet` 集合，只拦新增未满足项。
    - G4：比对违规指纹（约束 / focusNode / path），只拦新增违规。
    - 执行期 error 在基线没有同类 error 时一律算新失败，不能因为不可比就放行。
    """
    if proposed.get("status") != "fail":
        return False
    if baseline.get("status") != "fail":
        return True
    proposed_error = (proposed.get("evidence") or {}).get("error")
    baseline_error = baseline.get("error")
    if proposed_error and not baseline_error:
        return True
    if proposed_error and baseline_error:
        return False
    if key == "G3":
        return bool(_unmet(proposed) - set(baseline.get("unmet") or []))
    if key == "G4":
        return bool(
            _violation_keys(proposed)
            - _violation_fingerprints(baseline.get("violations"))
        )
    return False


def _scope_text(verified: list[str], skipped: list[dict], closed: list[str]) -> str:
    """结论行只写实际结论：verified / skipped / closed 分开说。"""
    parts: list[str] = []
    parts.append("/".join(verified) + " 已验" if verified else "无已验闸门")
    for item in skipped:
        parts.append(f"{item['gate']} 未验（{_short_skip_reason(item['reason'])}）")
    for key in closed:
        parts.append(f"{key} 已关闭")
    return "，".join(parts)


def _baseline_turtle(engine) -> str | None:
    try:
        return engine.raw.serialize(format="turtle")
    except Exception:  # noqa: BLE001 —— 基线不可用时不冒充「无既有失败」
        return None


def check(engine, diff: dict, *, domain: str = "", source=None) -> dict:
    """对一条建议的 diff 跑完整预检；返回可写回建议的实测结果。"""
    switches = gate_switches()
    selected = [key for key in CONNECTED_GATES if switches.get(key, True)]
    closed = [key for key in CONNECTED_GATES if not switches.get(key, True)]
    result: dict = {
        "ok": False,
        "checked_at": _now(),
        "failed_at": None,
        "next": "",
        "connected_gates": selected,
        "verified_gates": [],
        "deferred_gates": [],
        "baseline": {"gates": {}, "already_failing": []},
        "diff_check": None,
        "source_check": None,
        "gates": {},
        "conflict": None,
        "simulation": None,
    }

    check_result = diff_mod.check_diff(engine, diff)
    result["diff_check"] = check_result
    if not check_result.get("ok"):
        result["failed_at"] = "diff"
        result["next"] = "按逐字段提示修正 diff 形状后重新预检；未写盘。"
        return result
    if source is not None:
        source_result = diff_mod.check_source(engine, source)
        result["source_check"] = source_result
        if not source_result.get("ok"):
            result["failed_at"] = "source"
            result["next"] = "补一条可核验的提议依据（kind=iri 引用真实实体，kind=text 引用原话，或 kind=material 引用当前领域的资料编号如 mat_0001）；未写盘。"
            return result

    try:
        model = diff_mod.merge(engine, diff)
        rdf = content(engine, model)
    except ValueError as exc:
        result["failed_at"] = "diff"
        result["next"] = f"diff 无法转成编辑模型：{exc}；未写盘。"
        return result

    incoming = Graph()
    try:
        incoming.parse(data=rdf, format="xml")
    except Exception as exc:  # noqa: BLE001
        result["failed_at"] = "parse"
        result["next"] = f"合并后的本体无法解析：{exc}；未写盘。"
        return result
    turtle = incoming.serialize(format="turtle")

    # #542：四道全跑，而且不 fail-fast——既有 G3 失败不能挡住 G4 的新违规。
    gate_report = run_gates(
        turtle, gates=list(selected), domain=domain or "", fail_fast=False,
    )
    trace = _trace_by_gate(gate_report)

    # 基线：同一组闸门对当前断言图跑一遍，用于区分「本次引入」与「存量问题」。
    raw_turtle = _baseline_turtle(engine)
    baseline_trace: dict[str, dict] = {}
    if raw_turtle is not None:
        baseline_report = run_gates(
            raw_turtle, gates=list(selected), domain=domain or "", fail_fast=False,
        )
        baseline_trace = _trace_by_gate(baseline_report)

    for key in CONNECTED_GATES:
        if key in closed:
            result["gates"][key] = _gate_view(key, None, domain, closed=True)
        else:
            result["gates"][key] = _gate_view(key, trace.get(key), domain)

    result["verified_gates"] = [
        key for key in selected if result["gates"][key].get("status") == "pass"
    ]
    result["deferred_gates"] = [
        {"gate": key, "reason": result["gates"][key]["reason"]}
        for key in selected if result["gates"][key].get("status") == "skipped"
    ]
    result["baseline"]["gates"] = {
        key: _baseline_gate(baseline_trace.get(key)) for key in selected
    }

    new_failures: list[str] = []
    already_failing: list[str] = []
    for key in selected:
        if result["gates"][key].get("status") != "fail":
            continue
        baseline_gate = result["baseline"]["gates"].get(key) or {"status": "not_run"}
        if _is_new_failure(key, baseline_gate, result["gates"][key]):
            new_failures.append(key)
        else:
            already_failing.append(key)
    result["baseline"]["already_failing"] = already_failing

    conflict = merge_check.run_merge_check(engine.raw, turtle, format="turtle")
    result["conflict"] = conflict

    current = _breakdown(engine.raw)
    proposed = _breakdown(incoming)
    result["simulation"] = {
        "basis": "duplicate",
        "current": current,
        "proposed": proposed,
        "delta": {
            "inferred": int(proposed.get("total", 0)) - int(current.get("total", 0)),
            "business": int(proposed.get("business", 0)) - int(current.get("business", 0)),
        },
        "note": "预演在引擎副本上物化，主引擎的三元组 / 个体 / 物化图均未被改动。",
    }

    # #530：预演内部异常不能被吞成「0 增量」再放行。G3/G4 的立场是「没跑就
    # 如实标 skipped，不冒充通过」，预演同理：任一侧带 error 就算预检未完成。
    simulation_errors = [
        side for side in ("current", "proposed")
        if isinstance(result["simulation"].get(side), dict)
        and result["simulation"][side].get("error")
    ]

    failures: list[str] = list(new_failures)
    conflicts = (conflict.get("summary") or {}).get("conflicts", 0)
    if conflicts:
        failures.append(f"冲突扫描 {conflicts} 条")
    if simulation_errors:
        failures.append(f"预演未完成（{' / '.join(simulation_errors)}）")
    if failures:
        result["failed_at"] = ",".join(failures)
        if simulation_errors:
            result["next"] = (
                f"预检未通过（{result['failed_at']}）：预演在引擎副本上物化失败，"
                "不能据此宣布通过；修复预演异常后重跑，建议保持待审，未写盘。"
            )
        else:
            reasons = [
                str(result["gates"].get(key, {}).get("remediation")
                    or REMEDIATION.get(GATE_NAMES.get(key, ""), ""))
                for key in new_failures
                if result["gates"].get(key, {}).get("remediation")
                or REMEDIATION.get(GATE_NAMES.get(key, ""))
            ]
            detail = "；".join(reason for reason in reasons if reason)
            if not detail:
                detail = "见冲突清单"
            if already_failing:
                detail += f"（既有问题非本次引入：{'/'.join(already_failing)}，不拦本次）"
            result["next"] = (
                f"预检未通过（{result['failed_at']}）：{detail}；"
                "建议保持待审，未写盘。"
            )
        return result

    result["ok"] = True
    scope = _scope_text(
        result["verified_gates"], result["deferred_gates"], closed,
    )
    extra = (
        f"；既有问题非本次引入：{'/'.join(already_failing)}，不拦本次"
        if already_failing else ""
    )
    result["next"] = (
        f"预检通过（{scope} + 冲突扫描 + 预演{extra}）；可确认写盘。"
    )
    return result


__all__ = ["CONNECTED_GATES", "check", "content"]
