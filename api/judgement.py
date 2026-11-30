"""判定结论资源（#407 / #411 / #413）：复用 runs/ 的最小 run 形态。

与 CQ 回归的分工（不要混用）：
  - CQ 的 `expect` 是「这道题应有的答案」，fail = **答案不符**；
  - 判定的 fail = **检查没通过**（violation 模式发现违规 / ok 模式缺证据）。
方向相反，所以判定 run 单独放在 `runs/judgement/`，不改 CQ 回归语义。

检查形态：一条检查 = 一条 SPARQL SELECT，`mode` 决定行怎么读（#411 P1）：
  - `mode=violation`（缺省）：每一行 = 一条违规；0 行 pass、>0 行 fail；
  - `mode=ok`：每一行 = 一条应有证据；>0 行 pass、0 行 fail；
  - 查询报错 / 不是 SELECT → error，不判 pass（避免「跑挂了」读成「没问题」）。

`summary` 按 mode 分桶（#411 P1）：每个桶给 checks / pass / fail / error /
hits / violations / verdict；`violations` 只数 violation 桶，不再把 ok 的
命中行数算成违规。顶层 `verdict` 仍是整体是否通过（fail 优先于 error）。

`severity` 是自由字符串（#413 P7），内置 info / low / medium / high 只是
缺省建议值；可选 `severity_rank` 数字用于排序（越大越靠前，缺省不改顺序）。
明细里若变量名是 `record` / `slot` / `source`，正好对应「记录 id / 槽位 /
原文出处」；其它变量名原样保留，不丢列。
"""

from __future__ import annotations

import math
import re
import uuid

DETAIL_LIMIT = 50
SEVERITY_MAX = 32
_MODES = {"violation", "ok"}
_ALLOWED_CHECK_KEYS = {
    "id", "title", "query", "severity", "severity_rank", "mode",
}
_SELECT = re.compile(r"\bselect\b", re.IGNORECASE)


class JudgementError(ValueError):
    """判定请求 / 检查集不合法（REST 层转 400）。"""


def _severity_rank(raw, index: int):
    if raw is None:
        return None
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        raise JudgementError(f"checks[{index}].severity_rank 必须是数字")
    if not math.isfinite(float(raw)):
        raise JudgementError(f"checks[{index}].severity_rank 必须是有限数字")
    return float(raw)


def normalize_checks(payload) -> list[dict]:
    if not isinstance(payload, dict):
        raise JudgementError("请求体应为对象：{checks: [...], records?: [...]}")
    raw_checks = payload.get("checks")
    if not isinstance(raw_checks, list) or not raw_checks:
        raise JudgementError("checks 应为非空数组：一条检查 = 一条 SPARQL SELECT")

    checks: list[dict] = []
    seen: set[str] = set()
    for index, raw in enumerate(raw_checks):
        if not isinstance(raw, dict):
            raise JudgementError(f"checks[{index}] 应为对象")
        unknown = set(raw) - _ALLOWED_CHECK_KEYS
        if unknown:
            raise JudgementError(
                f"checks[{index}] 含未知字段：{'、'.join(sorted(unknown))}；"
                "只认 id / title / query / severity / severity_rank / mode"
            )
        check_id = str(raw.get("id") or "").strip()
        if not check_id:
            raise JudgementError(f"checks[{index}].id 不能为空")
        if check_id in seen:
            raise JudgementError(f"检查 id 重复：{check_id}")
        seen.add(check_id)
        query = raw.get("query")
        if not isinstance(query, str) or not query.strip():
            raise JudgementError(f"检查「{check_id}」缺少 query")
        if not _SELECT.search(query):
            raise JudgementError(
                f"检查「{check_id}」必须是 SELECT：判定用「返回的每一行 = 一条"
                "违规 / 一条应有证据」的口径，ASK 的 true/false 无法区分"
                "「通过」与「发现问题」"
            )
        mode = str(raw.get("mode") or "violation").strip()
        if mode not in _MODES:
            raise JudgementError(
                f"检查「{check_id}」的 mode 只能是 "
                f"{' / '.join(sorted(_MODES))}"
            )
        severity = str(raw.get("severity") or "medium").strip()
        if not severity:
            raise JudgementError(f"检查「{check_id}」的 severity 不能为空")
        if len(severity) > SEVERITY_MAX:
            raise JudgementError(
                f"检查「{check_id}」的 severity 最长 {SEVERITY_MAX} 个字符"
            )
        checks.append({
            "id": check_id,
            "title": str(raw.get("title") or check_id),
            "query": query,
            "severity": severity,
            "severity_rank": _severity_rank(raw.get("severity_rank"), index),
            "mode": mode,
        })
    return checks


def _detail(row) -> dict:
    if not isinstance(row, dict):
        return {"value": row}
    # 只去掉空值，不按固定列裁剪：变量名就是调用方给的口径
    return {key: value for key, value in row.items() if value not in (None, "")}


def _result(check: dict, *, verdict: str, hit_count: int, violations: int,
            rows: list, error: str | None = None) -> dict:
    return {
        **check,
        "verdict": verdict,
        "hit_count": hit_count,
        "violations": violations,
        "details": [_detail(row) for row in rows[:DETAIL_LIMIT]],
        "truncated": hit_count > DETAIL_LIMIT,
        "error": error,
    }


def run_checks(engine, checks: list[dict], *,
               reasoning: str = "none") -> tuple[list[dict], dict]:
    """逐条执行检查，返回 (结果, 汇总)。行按 mode 解释，汇总按 mode 分桶。

    `reasoning` 透传给 `query_sparql`（#416）：判定默认查断言图（none），
    「缺类型」类检查才不会在闭包上假阴性。
    """
    results: list[dict] = []
    for check in checks:
        try:
            rows = engine.query_sparql(check["query"], reasoning=reasoning)
        except Exception as exc:  # noqa: BLE001 - 单条检查失败不拖垮整批
            results.append(_result(
                check, verdict="error", hit_count=0, violations=0, rows=[],
                error=str(exc),
            ))
            continue
        if isinstance(rows, dict):
            results.append(_result(
                check, verdict="error", hit_count=0, violations=0, rows=[],
                error="检查返回了 ASK 结果；判定只接受 SELECT",
            ))
            continue
        hit_count = len(rows)
        if check["mode"] == "ok":
            # ok 模式：行是应有证据，命中才通过；缺证据不算「违规」
            verdict = "pass" if hit_count else "fail"
            violations = 0
        else:
            # violation 模式：行是违规，命中即不通过
            verdict = "fail" if hit_count else "pass"
            violations = hit_count
        results.append(_result(
            check, verdict=verdict, hit_count=hit_count,
            violations=violations, rows=rows,
        ))

    # #413 P7：有 rank 才排序；高 rank 在前，未给 rank 的保持原相对顺序排后
    if any(item.get("severity_rank") is not None for item in results):
        results.sort(key=lambda item: (
            item.get("severity_rank") is None,
            -float(item.get("severity_rank") or 0),
        ))

    modes: dict[str, dict] = {}
    for item in results:
        bucket = modes.setdefault(item["mode"], {
            "checks": 0, "pass": 0, "fail": 0, "error": 0,
            "hits": 0, "violations": 0, "verdict": "pass",
        })
        bucket["checks"] += 1
        bucket[item["verdict"]] += 1
        bucket["hits"] += item["hit_count"]
        bucket["violations"] += item["violations"]
    for bucket in modes.values():
        if bucket["fail"]:
            bucket["verdict"] = "fail"
        elif bucket["error"]:
            bucket["verdict"] = "error"
        else:
            bucket["verdict"] = "pass"

    summary = {
        "checks": len(results),
        "errors": sum(1 for item in results if item["verdict"] == "error"),
        "modes": modes,
    }
    # 顶层语义不变：有桶不通过 → fail；没有违规但有检查跑挂 → error
    overall = "fail" if any(
        bucket["verdict"] == "fail" for bucket in modes.values()
    ) else ("error" if summary["errors"] else "pass")
    return results, {"verdict": overall, "summary": summary}


def run_id(ran_at: str) -> str:
    stamp = ran_at.replace(":", "").replace("+", "_").replace(".", "-")
    return f"{stamp}-{uuid.uuid4().hex[:6]}"


def build_run(*, run_id: str, ran_at: str, actor_type: str, actor: str,
              batch_hash: str, last_batch_hash: str | None, hash_scope: str,
              reasoning: str, record_count: int, checks: list[dict],
              verdict: str, summary: dict) -> dict:
    return {
        "run_id": run_id,
        "kind": "judgement",
        "ran_at": ran_at,
        "actor_type": actor_type,
        "actor": actor,
        "batch_hash": batch_hash,
        "reasoning": reasoning,
        "last_batch_hash": last_batch_hash,
        "hash_scope": hash_scope,
        "record_count": record_count,
        "verdict": verdict,
        "summary": summary,
        "checks": checks,
    }
