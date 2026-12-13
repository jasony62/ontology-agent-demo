"""cq-test 的固定落点、CI 执行与结构化留痕（#562）。

导出不是目的：只有「落在领域包的固定文件 → CI 读取并逐条执行 → 结果写回
结构化留痕」这条链完整，纳入率指标才有数据源。

落点约定：

    <领域包>/cq_ci/cq_test.json     导出的题目（只含带 regression.query 的题）
    <工作区>/cq_ci/<run-id>.json     一次执行的逐题留痕（哪个工作区，不是包）

口径：

- 分母是**实际导出的题**（有 SPARQL 断言）；没有断言的题不导出，也不冒充通过；
- 使用领域工具而非 SPARQL 断言的题不在本指标覆盖内，文档写明；
- 执行结论沿用 `cq_runner` 的 `pass / fail / cannot_tell / not_tested`。
"""

from __future__ import annotations

import json
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path

from cq import cq_runner

__all__ = [
    "CI_DIR",
    "CI_FILE",
    "export_payload",
    "export_to_package",
    "latest_run",
    "rate_from_run",
    "read_seed",
    "run_payload",
    "write_run",
]

CI_DIR = "cq_ci"
CI_FILE = "cq_test.json"
RUN_DIR = "cq_ci"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _regression(case: dict) -> dict:
    regression = case.get("regression")
    return regression if isinstance(regression, dict) else {}


def _export_case(case: dict) -> dict | None:
    regression = _regression(case)
    query = regression.get("query")
    if not query:
        return None
    return {
        "id": str(case.get("id") or ""),
        "cq": str(case.get("cq") or ""),
        "regression": {
            "query": str(query),
            "expect": regression.get("expect"),
        },
    }


def export_payload(data: dict, *, suite: str = "") -> dict:
    """把当前 CQ 集压成 CI 可执行的固定 JSON；无断言题直接不导出。"""
    from cq.cq_store import versions_of

    schema_version, content_version = versions_of(data)
    cases = [
        exported
        for case in data.get("cases") or []
        if isinstance(case, dict)
        for exported in [_export_case(case)]
        if exported is not None
    ]
    return {
        "schema_version": schema_version,
        "content_version": content_version,
        "suite": str(suite or data.get("suite") or "cq_set"),
        "source_updated_at": data.get("updated_at"),
        "cases": cases,
        "note": "只导出带 regression.query 的题；使用领域工具的题不在本指标覆盖内。",
    }


def read_seed(path: str | os.PathLike | None) -> dict:
    """直接读领域包种子（`cq_tests.json`），不经运行态工作区副本。

    CI 导出的事实源是**受版本管理的种子**；读工作区会让同一份源码在
    有本地训练记录时导出不同内容。
    """
    if path is None:
        return {}
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    try:
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def export_to_package(package_dir: str | Path, data: dict, *, suite: str = "") -> dict:
    """写到领域包固定落点；返回 payload 与路径。"""
    payload = export_payload(data, suite=suite)
    target = Path(package_dir) / CI_DIR / CI_FILE
    _write_json(target, payload)
    return {"path": str(target), "payload": payload}


def run_payload(engine, payload: dict) -> dict:
    """逐条执行导出题；每条都保留断言与结论，形成可追溯留痕。"""
    cases = [case for case in payload.get("cases") or [] if isinstance(case, dict)]
    results = [cq_runner.run_case(engine, case) for case in cases]
    passed = sum(1 for item in results if item.get("state") == cq_runner.PASS)
    failed = sum(1 for item in results if item.get("state") == cq_runner.FAIL)
    cannot_tell = sum(1 for item in results if item.get("state") == cq_runner.CANNOT_TELL)
    not_tested = sum(1 for item in results if item.get("state") == cq_runner.NOT_TESTED)
    total = len(cases)
    run = {
        "run_id": f"cqci-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}-{uuid.uuid4().hex[:6]}",
        "generated_at": _now(),
        "suite": str(payload.get("suite") or "cq_set"),
        "total_exported": total,
        "passed": passed,
        "failed": failed,
        "cannot_tell": cannot_tell,
        "not_tested": not_tested,
        # 通过率分母只用实际导出的有断言题；not_tested 不冒充通过。
        "pass_rate": round(passed / total, 4) if total else None,
        "cases": results,
    }
    # #606：与 `run_suite` 同一口径——只有真的注入夹具才带记录，老包逐字不变。
    fixtures_applied = list(getattr(engine, "fixtures_applied", None) or [])
    if fixtures_applied:
        run["fixtures_applied"] = fixtures_applied
    return run


def write_run(workspace_dir: str | Path, run: dict) -> Path:
    target = Path(workspace_dir) / RUN_DIR / f"{run.get('run_id')}.json"
    _write_json(target, run)
    return target


def latest_run(workspace_dir: str | Path) -> dict | None:
    base = Path(workspace_dir) / RUN_DIR
    if not base.is_dir():
        return None
    files = sorted(
        (path for path in base.glob("*.json") if path.is_file()),
        key=lambda path: (path.stat().st_mtime_ns, path.name),
    )
    if not files:
        return None
    try:
        data = json.loads(files[-1].read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    data = dict(data)
    data["path"] = str(files[-1])
    return data


def rate_from_run(run: dict | None) -> dict:
    """纳入率：有执行留痕且分母 > 0 才有数值；否则如实不可用。"""
    if not run:
        return {
            "available": False,
            "rate": None,
            "reason": "尚无 CI 执行留痕（先运行 cq_ci 导出与执行）",
        }
    total = int(run.get("total_exported") or 0)
    passed = int(run.get("passed") or 0)
    if total <= 0:
        return {
            "available": False,
            "rate": None,
            "reason": "本次导出没有带断言的题目，分母为 0，不冒充通过",
            "run_id": run.get("run_id"),
        }
    return {
        "available": True,
        "rate": round(passed / total, 4),
        "counts": {
            "total_exported": total,
            "passed": passed,
            "failed": int(run.get("failed") or 0),
            "cannot_tell": int(run.get("cannot_tell") or 0),
            "not_tested": int(run.get("not_tested") or 0),
        },
        "run_id": run.get("run_id"),
        "generated_at": run.get("generated_at"),
        "reason": None,
    }
