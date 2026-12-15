"""双盲抽检基准（#623 E7）：可重跑的质量底线报告。

四类要素分级验收（写死防止扯皮）：

  - 术语 / 口径：自动对拍可判，准确率 ≥ 90%；
  - 规则：双盲抽检，准确率 ≥ 85%；
  - 流程类：只走评审制，**禁设准确率指标**（报告里只有 review_only 与待审条目，
    不出现 accuracy 字段）；
  - 编造率（evidence 不可定位占比）≤ 5%，超过即一票否决（passed=false）。

基准集放在 `extraction/benchmarks/<name>.json`，可对任意候选原料数组重跑，
报告可写成 Markdown / JSON 留痕。
"""

from __future__ import annotations

import copy
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from extraction import schema as extraction_schema

BENCHMARK_DIR = Path(__file__).with_name("benchmarks")
DEFAULT_BENCHMARK = "agent_task"
AUTO_CATEGORIES = ("terminology", "caliber", "rule")
PROCESS_CATEGORY = "process"


class EvalError(ValueError):
    """基准 / 候选输入错误。"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def benchmark_path(name: str = DEFAULT_BENCHMARK) -> Path:
    safe = str(name or DEFAULT_BENCHMARK).strip()
    if not safe or "/" in safe or "\\" in safe or safe.startswith("."):
        raise EvalError(f"基准集名称非法：{name!r}")
    path = BENCHMARK_DIR / f"{safe}.json"
    if not path.is_file():
        raise EvalError(f"基准集不存在：{safe}（可用：{', '.join(list_benchmarks()) or '无'}）")
    return path


def list_benchmarks() -> list[str]:
    if not BENCHMARK_DIR.is_dir():
        return []
    return sorted(path.stem for path in BENCHMARK_DIR.glob("*.json"))


def load_benchmark(name: str = DEFAULT_BENCHMARK) -> dict:
    path = benchmark_path(name)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise EvalError(f"基准集无法解析：{path}（{exc}）") from exc
    if not isinstance(data, dict):
        raise EvalError(f"基准集必须是 JSON 对象：{path}")
    if not isinstance(data.get("sources"), dict) or not isinstance(data.get("gold"), list):
        raise EvalError(f"基准集缺 sources / gold：{path}")
    return data


def _norm_text(text: Any) -> str:
    return "".join(str(text or "").split()).lower()


def _source_content(benchmark: dict, file_id: str) -> str:
    entry = (benchmark.get("sources") or {}).get(file_id)
    if isinstance(entry, dict):
        return str(entry.get("content") or "")
    return str(entry or "")


def _candidate_content(benchmark: dict, extract: dict, package_dir: str | Path | None) -> str:
    file_id = extraction_schema.source_file_id(extract.get("source_doc"))
    inline = _source_content(benchmark, file_id)
    if inline:
        return inline
    if package_dir is not None:
        try:
            from materials import store as materials_store

            return str(materials_store.read_material(package_dir, file_id).get("content") or "")
        except Exception:  # noqa: BLE001
            return ""
    return ""


def _is_fabricated(benchmark: dict, extract: dict, package_dir: str | Path | None) -> bool:
    evidence = extract.get("evidence")
    if not isinstance(evidence, str) or not evidence.strip():
        return True
    if isinstance(evidence, dict):
        evidence = evidence.get("quote") or evidence.get("text") or ""
    content = _candidate_content(benchmark, extract, package_dir)
    if not content:
        return True
    located = extraction_schema.locate_evidence(content, str(evidence))
    return not bool(located.get("located"))


def _payload_matches(category: str, candidate: dict, gold: dict) -> bool:
    """自动对拍：核心字段匹配（术语名 / 口径字段 / 规则条件-动作）。"""
    c = candidate if isinstance(candidate, dict) else {}
    g = gold if isinstance(gold, dict) else {}
    if category == "terminology":
        c_term, g_term = _norm_text(c.get("term")), _norm_text(g.get("term"))
        if c_term and g_term and c_term == g_term:
            return True
        c_def, g_def = _norm_text(c.get("definition")), _norm_text(g.get("definition"))
        return bool(c_def and g_def and (c_def == g_def or c_def in g_def or g_def in c_def))
    if category == "caliber":
        c_field, g_field = _norm_text(c.get("field")), _norm_text(g.get("field"))
        if c_field and g_field and c_field == g_field:
            return True
        c_def, g_def = _norm_text(c.get("definition")), _norm_text(g.get("definition"))
        return bool(c_def and g_def and (c_def == g_def or c_def in g_def or g_def in c_def))
    if category == "rule":
        c_cond, g_cond = _norm_text(c.get("condition")), _norm_text(g.get("condition"))
        c_act, g_act = _norm_text(c.get("action")), _norm_text(g.get("action"))
        cond_ok = bool(c_cond and g_cond and (c_cond == g_cond or c_cond in g_cond or g_cond in c_cond))
        act_ok = bool(c_act and g_act and (c_act == g_act or c_act in g_act or g_act in c_act))
        return cond_ok and act_ok
    if category == "process":
        c_nodes = c.get("nodes") or []
        g_nodes = g.get("nodes") or []
        if isinstance(c_nodes, list) and isinstance(g_nodes, list):
            c_set = {_norm_text(node.get("name") if isinstance(node, dict) else node) for node in c_nodes}
            g_set = {_norm_text(node.get("name") if isinstance(node, dict) else node) for node in g_nodes}
            return bool(g_set) and g_set <= c_set
        return False
    return _norm_text(json.dumps(c, ensure_ascii=False, sort_keys=True)) == _norm_text(
        json.dumps(g, ensure_ascii=False, sort_keys=True)
    )


def _match_category(category: str, candidates: list[dict], gold: list[dict]) -> dict:
    """同类别候选与金标做一对一贪心匹配，算 precision / recall / accuracy。"""
    used: set[int] = set()
    matched_gold: list[str] = []
    for g_item in gold:
        g_payload = g_item.get("payload") if isinstance(g_item.get("payload"), dict) else {}
        found = False
        for idx, c_item in enumerate(candidates):
            if idx in used or str(c_item.get("category") or "") != category:
                continue
            c_payload = c_item.get("payload") if isinstance(c_item.get("payload"), dict) else {}
            if _payload_matches(category, c_payload, g_payload):
                used.add(idx)
                matched_gold.append(str(g_item.get("id") or ""))
                found = True
                break
        if not found:
            continue
    gold_total = len(gold)
    candidate_total = len([item for item in candidates if str(item.get("category") or "") == category])
    matched = len(matched_gold)
    recall = matched / gold_total if gold_total else 0.0
    precision = matched / candidate_total if candidate_total else 0.0
    # accuracy 取「正确命中 / max(金标数, 候选数)」：多抽错条与漏抽同样扣分
    denominator = max(gold_total, candidate_total)
    accuracy = matched / denominator if denominator else 0.0
    return {
        "gold": gold_total,
        "candidates": candidate_total,
        "matched": matched,
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "accuracy": round(accuracy, 4),
        "matched_gold_ids": matched_gold,
    }


def evaluate(
    benchmark: dict,
    candidates: list[dict],
    *,
    package_dir: str | Path | None = None,
    name: str = "",
) -> dict:
    """按基准对候选原料数组打分，返回可序列化的抽检报告。"""
    if not isinstance(benchmark, dict):
        raise EvalError("benchmark 必须是对象")
    if not isinstance(candidates, list):
        raise EvalError("candidates 必须是原料数组")
    items = [copy.deepcopy(item) for item in candidates if isinstance(item, dict)]
    thresholds = benchmark.get("thresholds") or {}
    fabrication_max = float(thresholds.get("fabrication_rate_max", 0.05))
    gold = [item for item in (benchmark.get("gold") or []) if isinstance(item, dict)]

    fabricated_ids: list[str] = []
    fabricated_count = 0
    for idx, item in enumerate(items):
        if _is_fabricated(benchmark, item, package_dir):
            fabricated_count += 1
            fabricated_ids.append(str(item.get("extract_id") or item.get("id") or f"#{idx + 1}"))
    total = len(items)
    fabrication_rate = (fabricated_count / total) if total else 0.0
    fabrication_ok = fabrication_rate <= fabrication_max

    categories: dict[str, Any] = {}
    failed: list[str] = []
    for category in AUTO_CATEGORIES:
        gold_items = [item for item in gold if str(item.get("category") or "") == category]
        if not gold_items:
            continue
        threshold = float(thresholds.get(category, 0.9 if category != "rule" else 0.85))
        metrics = _match_category(category, items, gold_items)
        metrics["threshold"] = threshold
        metrics["passed"] = metrics["accuracy"] >= threshold
        if not metrics["passed"]:
            failed.append(f"{category} accuracy={metrics['accuracy']:.2%} < {threshold:.0%}")
        categories[category] = metrics

    # 流程类：评审制，禁设准确率指标——只列待评审条目，不给 accuracy 字段。
    process_gold = [item for item in gold if str(item.get("category") or "") == PROCESS_CATEGORY]
    process_candidates = [
        item for item in items if str(item.get("category") or "") == PROCESS_CATEGORY
    ]
    if process_gold or process_candidates:
        categories[PROCESS_CATEGORY] = {
            "policy": "review_only",
            "gold": len(process_gold),
            "candidates": len(process_candidates),
            "review_items": [
                {
                    "extract_id": item.get("extract_id") or item.get("id"),
                    "evidence": item.get("evidence"),
                    "payload": item.get("payload"),
                }
                for item in process_candidates
            ],
            "note": "流程类只走人工评审，禁设准确率指标（无自动判据）。",
        }

    if fabricated_count:
        failed.append(f"编造率 {fabrication_rate:.2%} > {fabrication_max:.0%}（一票否决）")

    passed = bool(fabrication_ok and not failed)
    report = {
        "benchmark": name or str(benchmark.get("name") or DEFAULT_BENCHMARK),
        "generated_at": _now(),
        "total": total,
        "gold_total": len(gold),
        "fabrication": {
            "count": fabricated_count,
            "rate": round(fabrication_rate, 4),
            "max_rate": fabrication_max,
            "passed": fabrication_ok,
            "extract_ids": fabricated_ids,
            "veto": not fabrication_ok,
        },
        "categories": categories,
        "thresholds": thresholds,
        "process_policy": benchmark.get("process_policy") or "review_only",
        "failed": failed,
        "passed": passed,
    }
    return report


def run_benchmark(
    candidates: list[dict],
    *,
    name: str = DEFAULT_BENCHMARK,
    benchmark: dict | None = None,
    package_dir: str | Path | None = None,
) -> dict:
    """加载内置基准并跑一次抽检报告（可重跑）。"""
    active = benchmark if isinstance(benchmark, dict) else load_benchmark(name)
    return evaluate(active, candidates, package_dir=package_dir, name=name)


# 别名
run = run_benchmark
evaluate_extracts = evaluate


def report_to_markdown(report: dict) -> str:
    lines: list[str] = []
    lines.append(f"# 双盲抽检报告：{report.get('benchmark')}")
    lines.append("")
    lines.append(f"- 生成时间：{report.get('generated_at')}")
    lines.append(f"- 候选原料：{report.get('total')} 条；金标：{report.get('gold_total')} 条")
    verdict = "通过" if report.get("passed") else "不通过"
    lines.append(f"- 结论：**{verdict}**")
    fab = report.get("fabrication") or {}
    lines.append(
        f"- 编造率（evidence 不可定位占比）：{float(fab.get('rate') or 0):.2%} "
        f"（上限 {float(fab.get('max_rate') or 0.05):.0%}，"
        f"{'通过' if fab.get('passed') else '一票否决'}）"
    )
    lines.append("")
    lines.append("## 分类结果")
    for category, metrics in (report.get("categories") or {}).items():
        if metrics.get("policy") == "review_only":
            lines.append(
                f"- {category}：评审制（review_only），候选 {metrics.get('candidates', 0)} 条，"
                "不设准确率指标"
            )
            continue
        lines.append(
            f"- {category}：准确率 {float(metrics.get('accuracy') or 0):.2%} "
            f"（阈值 {float(metrics.get('threshold') or 0):.0%}，"
            f"{'通过' if metrics.get('passed') else '未过'}）；"
            f"金标 {metrics.get('gold')} / 候选 {metrics.get('candidates')} / 命中 {metrics.get('matched')}"
        )
    if report.get("failed"):
        lines.append("")
        lines.append("## 未过原因")
        for item in report["failed"]:
            lines.append(f"- {item}")
    lines.append("")
    return "\n".join(lines)


def write_report(report: dict, path: str | Path) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.suffix.lower() == ".md":
        target.write_text(report_to_markdown(report), encoding="utf-8")
    else:
        target.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
        )
    return target


__all__ = [
    "AUTO_CATEGORIES",
    "BENCHMARK_DIR",
    "DEFAULT_BENCHMARK",
    "EvalError",
    "PROCESS_CATEGORY",
    "benchmark_path",
    "evaluate",
    "evaluate_extracts",
    "list_benchmarks",
    "load_benchmark",
    "report_to_markdown",
    "run",
    "run_benchmark",
    "write_report",
]
