"""判定结论资源（#407）：复用 runs/ 的最小 run 形态。

与 CQ 回归的分工（不要混用）：
  - CQ 的 `expect` 是「这道题应有的答案」，fail = **答案不符**；
  - 判定的 fail = **发现违规**（检查查询返回了行）。
方向相反，所以判定 run 单独放在 `runs/judgement/`，不改 CQ 回归语义。

检查形态：一条检查 = 一条 SPARQL SELECT；**每一行就是一条违规**。
  - 0 行 → pass；
  - >0 行 → fail，`hit_count` 是命中行数，`details` 是明细（默认取前 50 行）；
  - 查询报错 / 不是 SELECT → error，不判 pass（避免「跑挂了」被读成「没问题」）。
明细里若变量名是 `record` / `slot` / `source`，正好对应「记录 id / 槽位 / 原文出处」；
其它变量名原样保留，不丢列。
"""

from __future__ import annotations

import re
import uuid

DETAIL_LIMIT = 50
_ALLOWED_CHECK_KEYS = {"id", "title", "query", "severity"}
_SEVERITIES = {"info", "low", "medium", "high"}
_SELECT = re.compile(r"\bselect\b", re.IGNORECASE)


class JudgementError(ValueError):
    """判定请求 / 检查集不合法（REST 层转 400）。"""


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
                "只认 id / title / query / severity"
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
                f"检查「{check_id}」必须是 SELECT：判定用「返回的每一行 = 一条违规」"
                "的口径，ASK 的 true/false 无法区分「通过」与「发现问题」"
            )
        severity = str(raw.get("severity") or "medium")
        if severity not in _SEVERITIES:
            raise JudgementError(
                f"检查「{check_id}」的 severity 只能是 "
                f"{' / '.join(sorted(_SEVERITIES))}"
            )
        checks.append({
            "id": check_id,
            "title": str(raw.get("title") or check_id),
            "query": query,
            "severity": severity,
        })
    return checks


def _detail(row) -> dict:
    if not isinstance(row, dict):
        return {"value": row}
    # 只去掉空值，不按固定列裁剪：变量名就是调用方给的口径
    return {key: value for key, value in row.items() if value not in (None, "")}


def run_checks(engine, checks: list[dict]) -> tuple[list[dict], dict]:
    """逐条执行检查，返回 (结果, 汇总)。行 = 违规。"""
    results: list[dict] = []
    for check in checks:
        try:
            rows = engine.query_sparql(check["query"])
        except Exception as exc:  # noqa: BLE001 - 单条检查失败不拖垮整批
            results.append({
                **check,
                "verdict": "error",
                "hit_count": 0,
                "details": [],
                "truncated": False,
                "error": str(exc),
            })
            continue
        if isinstance(rows, dict):
            results.append({
                **check,
                "verdict": "error",
                "hit_count": 0,
                "details": [],
                "truncated": False,
                "error": "检查返回了 ASK 结果；判定只接受 SELECT",
            })
            continue
        hit_count = len(rows)
        results.append({
            **check,
            "verdict": "fail" if hit_count else "pass",
            "hit_count": hit_count,
            "details": [_detail(row) for row in rows[:DETAIL_LIMIT]],
            "truncated": hit_count > DETAIL_LIMIT,
            "error": None,
        })
    summary = {
        "checks": len(results),
        "pass": sum(1 for item in results if item["verdict"] == "pass"),
        "fail": sum(1 for item in results if item["verdict"] == "fail"),
        "error": sum(1 for item in results if item["verdict"] == "error"),
        "violations": sum(item["hit_count"] for item in results),
    }
    # 有违规 → fail；没有违规但有检查没跑通 → error（不能把跑挂读成通过）
    overall = "fail" if summary["fail"] else ("error" if summary["error"] else "pass")
    return results, {"verdict": overall, "summary": summary}


def run_id(ran_at: str) -> str:
    stamp = ran_at.replace(":", "").replace("+", "_").replace(".", "-")
    return f"{stamp}-{uuid.uuid4().hex[:6]}"


def build_run(*, run_id: str, ran_at: str, actor_type: str, actor: str,
              batch_hash: str, hash_scope: str, record_count: int,
              checks: list[dict], verdict: str, summary: dict) -> dict:
    return {
        "run_id": run_id,
        "kind": "judgement",
        "ran_at": ran_at,
        "actor_type": actor_type,
        "actor": actor,
        "batch_hash": batch_hash,
        "hash_scope": hash_scope,
        "record_count": record_count,
        "verdict": verdict,
        "summary": summary,
        "checks": checks,
    }
