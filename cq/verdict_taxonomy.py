"""统一结论类型学（#601）：三套判据结论收成一层。

同一件「判定」在三处各有取值，语义并不一致：

============  ==========================================  ==================
来源          现有取值                                    落点
============  ==========================================  ==================
系统判据事件  pass / fail / deferred / unverified /       ``criterion_result``
              not_applicable / evidence / undecided       事件
工序诊断      pass / fail / manual / skipped              ``domains/diagnostics.py``
应用包 checks passed / violation / evidence_only /       领域包 ``judge.py``
              needs_decision / unknown
============  ==========================================  ==================

本模块是**唯一映射来源**：三处把自己的取值交给这里归一，禁止再各写一张表。
顶层统一态只有五个——

``pass``         判了，成立
``fail``         判了，不成立
``evidence``     只出示证据，不下对错
``undecided``    待人裁定
``unknown``      测不了 / 不适用 / 本轮不采集

``unknown`` 的三种子原因（``deferred`` / ``unverified`` / ``not_applicable``）不在
顶层分列：顶层回答「是什么」，子原因回答「为什么测不了」，读侧把它们写进
``result_detail``，可查、可分组，合并也不丢区分。

写侧仍然接受全部旧值（只补不删），存量事件不改写；旧值只在读侧投影到统一态。

``verifiable``（#602）不在这五态里：它是**分派态**——「有机器可执行的判据、
尚未跑」，跑完才落 ``pass`` / ``fail``。它和三个结论态（``evidence`` /
``undecided`` / ``unknown``）一起构成 T4 的四桶；放在本模块单列，避免
``domains/diagnostics.py`` 再硬编码一套词。应用包 ``evidence_only`` 的统计调整
随合同包 / skill 模板在 #602 兑现（不在本仓库），本模块仍只负责映射列。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Iterable, Mapping

from ontology_plugin_sdk.process import (
    CRITERION_RESULTS,
    CRITERION_UNKNOWN_DETAILS,
)

# 顶层统一态：只回答「结论是什么」。
UNIFIED_VERDICTS = ("pass", "fail", "evidence", "undecided", "unknown")
# `unknown` 的子原因：回答「为什么测不了」。与 SDK 写入侧枚举共用同一份定义。
UNKNOWN_DETAILS = CRITERION_UNKNOWN_DETAILS

# 系统判据事件（写入侧七值，全部可归一）。
CRITERION_RESULT_MAP = {
    "pass": "pass",
    "fail": "fail",
    "evidence": "evidence",
    "undecided": "undecided",
    "deferred": "unknown",
    "unverified": "unknown",
    "not_applicable": "unknown",
}
# 工序诊断（T1–T6）。`manual` 本步整体按「待人裁定」映射；第 4 步拆 T4 时再按
# 判断项区分 `undecided` / `unknown`，本步不改 `domains/diagnostics.py`。
DIAGNOSTIC_RESULT_MAP = {
    "pass": "pass",
    "fail": "fail",
    "evidence": "evidence",
    "manual": "undecided",
    "skipped": "unknown",
}
# 应用包 checks。`evidence_only` / `unknown` 的统计调整留到第 4 步。
APP_CHECK_MAP = {
    "passed": "pass",
    "violation": "fail",
    "evidence_only": "evidence",
    "needs_decision": "undecided",
    "unknown": "unknown",
}

#: 来源名 → 取值映射。`criterion_result` 是事件名，其余两个是逻辑来源名。
SOURCE_MAPS: dict[str, Mapping[str, str]] = {
    "criterion_result": CRITERION_RESULT_MAP,
    "diagnostics": DIAGNOSTIC_RESULT_MAP,
    "app_check": APP_CHECK_MAP,
}

# ---------------- T4 处置分派（#602） ----------------
#
# 四桶里只有 `verifiable` 是分派态，其余三个复用上面的统一态命名。
VERIFIABLE = "verifiable"
EVIDENCE = "evidence"
UNDECIDED = "undecided"
UNKNOWN = "unknown"
DISPATCH_BUCKETS = (VERIFIABLE, EVIDENCE, UNDECIDED, UNKNOWN)

# `cq/cq_runner.py::_judge_sparql` 支持的 `expect.type`；bool / int 两种裸值也在
# 判分之列。这里是 T4 判断「机器能不能判」的唯一依据，别在别处再抄一份。
JUDGEABLE_EXPECT_TYPES = (
    "boolean", "exists", "count", "values", "set_exact", "contains",
)


def expect_kind(expect: object) -> str | None:
    """把 ``expect`` 归一成可读的类型名（判据项层输出用）。"""
    if isinstance(expect, bool):
        return "bool"
    if isinstance(expect, int):
        return "int"
    if isinstance(expect, dict):
        kind = expect.get("type")
        return str(kind) if kind is not None else None
    return None


def expect_dispatch(expect: object) -> tuple[str, str]:
    """按 ``_judge_sparql`` 的算子覆盖把 ``expect`` 分派到四桶。

    返回 ``(桶, detail)``；``detail`` 只在测不了时给出原因：
    ``no_expect``（没写判据）/ ``unsupported_operator``（算子系统不支持）。
    """
    if isinstance(expect, bool) or isinstance(expect, int):
        return VERIFIABLE, ""
    if isinstance(expect, dict) and expect:
        if expect.get("type") in JUDGEABLE_EXPECT_TYPES:
            return VERIFIABLE, ""
        return UNKNOWN, "unsupported_operator"
    return UNKNOWN, "no_expect"


def _clean(value: object) -> str:
    return str(value or "").strip()


def normalize_result(source: str, value: object) -> tuple[str | None, str]:
    """把任一来源的结论归一成 ``(统一态, 子原因)``；未知取值返回 ``(None, "")``。"""
    mapping = SOURCE_MAPS.get(source)
    if mapping is None:
        raise ValueError(
            f"未知结论来源 {source!r}；允许：{' / '.join(SOURCE_MAPS)}"
        )
    text = _clean(value)
    unified = mapping.get(text)
    if unified is None:
        return None, ""
    detail = text if unified == "unknown" and source == "criterion_result" else ""
    return unified, detail


def normalize_criterion_result(value: object) -> tuple[str | None, str]:
    """系统判据事件读侧归一：旧值 ``unverified`` 等归 ``unknown`` 并带子原因。"""
    return normalize_result("criterion_result", value)


def normalize_diagnostic_result(value: object) -> tuple[str | None, str]:
    return normalize_result("diagnostics", value)


def normalize_app_check(value: object) -> tuple[str | None, str]:
    return normalize_result("app_check", value)


def unknown_values(values: Iterable[object]) -> list[str]:
    """列出映射表里没有的判据结论（去重、保持首次出现顺序）。"""
    seen: list[str] = []
    for value in values:
        text = _clean(value)
        if text and text not in CRITERION_RESULT_MAP and text not in seen:
            seen.append(text)
    return seen


def count_criterion_results(values: Iterable[object]) -> dict:
    """读侧统计：按统一态计数，并单列 ``unknown`` 的子原因分布。"""
    counts = {state: 0 for state in UNIFIED_VERDICTS}
    details = {detail: 0 for detail in UNKNOWN_DETAILS}
    unknown = 0
    for value in values:
        unified, detail = normalize_criterion_result(value)
        if unified is None:
            unknown += 1
            continue
        counts[unified] += 1
        if detail:
            details[detail] += 1
    return {"counts": counts, "unknown_details": details, "unmapped": unknown}


def scan_criterion_results(root: str | Path | None = None) -> dict:
    """只读扫描存量事件里的 ``criterion_result.result``（#601 对账）。

    默认扫工作区根（``ONTOLOGY_WORKSPACES_ROOT``，缺省 ``data/workspaces``）；
    目录不存在时返回空集，不报错。只读 JSONL 里 ``event == "criterion_result"``
    的行，坏行跳过——对账命令不能因为一行脏数据中断。
    """
    from api import workspaces

    base = Path(root).expanduser() if root is not None else workspaces.root()
    files = sorted(base.rglob("*.jsonl")) if base.is_dir() else []
    scanned = 0
    occurrences = 0
    offenders: list[dict] = []
    for path in files:
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        for lineno, line in enumerate(lines, start=1):
            try:
                data = json.loads(line)
            except ValueError:
                continue
            if not isinstance(data, dict) or data.get("event") != "criterion_result":
                continue
            content = data.get("content") or {}
            if not isinstance(content, dict):
                continue
            scanned += 1
            value = _clean(content.get("result"))
            if value in CRITERION_RESULT_MAP:
                continue
            occurrences += 1
            offenders.append({
                "workspace": path.parent.name,
                "file": str(path),
                "line": lineno,
                "criterion": str(content.get("criterion") or ""),
                "round_id": str(content.get("round_id") or ""),
                "result": value,
            })
    return {
        "root": str(base),
        "files": len(files),
        "events": scanned,
        "offender_count": occurrences,
        "offenders": offenders,
    }


__all__ = [
    "APP_CHECK_MAP",
    "CRITERION_RESULTS",
    "CRITERION_RESULT_MAP",
    "DIAGNOSTIC_RESULT_MAP",
    "DISPATCH_BUCKETS",
    "EVIDENCE",
    "JUDGEABLE_EXPECT_TYPES",
    "SOURCE_MAPS",
    "UNDECIDED",
    "UNIFIED_VERDICTS",
    "UNKNOWN",
    "UNKNOWN_DETAILS",
    "VERIFIABLE",
    "count_criterion_results",
    "expect_dispatch",
    "expect_kind",
    "normalize_app_check",
    "normalize_criterion_result",
    "normalize_diagnostic_result",
    "normalize_result",
    "scan_criterion_results",
    "unknown_values",
]
