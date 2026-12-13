#!/usr/bin/env python3
"""CQ 导出题在 CI 中的执行入口（#562）。

流程与固定落点：

1. 从领域包当前 CQ 集导出带 SPARQL 断言的题到 `<包>/cq_ci/cq_test.json`；
2. 用真实引擎逐条执行；
3. 把逐题结论写到 `<workspaces>/<domain>/cq_ci/<run-id>.json`，
   供 `scripts/check_cq_guardrails.py` 计算「cq-test 纳入 CI 率」。

没有断言的题不会进入导出文件，也不会被算进通过率；使用领域工具的题不在
本指标覆盖内，文档已写明。

用法：
    python scripts/run_cq_exports.py --domain agent_task
    python scripts/run_cq_exports.py --domain agent_task --export-only
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _workspace(name: str) -> Path:
    base = os.environ.get("ONTOLOGY_WORKSPACES_ROOT", "").strip()
    return Path(base) if base else ROOT / "data" / "workspaces"


def main(argv: list[str] | None = None) -> int:
    from config import load_config
    from cq import ci
    from domains import package_onto_path
    from reasoner.engine import OntologyEngine

    parser = argparse.ArgumentParser(description="导出 CQ 断言题并在 CI 中执行（#562）")
    parser.add_argument("--domain", default="", help="领域名（缺省当前默认领域）")
    parser.add_argument("--package", default="", help="领域包目录（缺省运行态包目录）")
    parser.add_argument("--workspace-root", default="", help="工作区根目录（缺省 ONTOLOGY_WORKSPACES_ROOT 或 data/workspaces）")
    parser.add_argument("--export-only", action="store_true", help="只导出，不执行")
    parser.add_argument("--json", action="store_true", help="输出机器可读结果")
    args = parser.parse_args(argv)

    cfg = load_config()
    package = Path(args.package) if args.package else None
    # 缺省领域名：显式 --domain > 配置默认 > 包目录名（CI 直接指向示例包，
    # 不必在 workflow 里硬编码领域名）。
    name = args.domain or cfg.effective_default() or (package.name if package else "")
    if not name:
        print("没有默认领域；请传 --domain <name> 或 --package <dir>", file=sys.stderr)
        return 2
    if package is None:
        package = Path(cfg.domain_dir(name))
    seed = package / "cq_tests.json"
    data = ci.read_seed(seed if seed.is_file() else None)
    exported = ci.export_to_package(package, data, suite=data.get("suite") or name)
    result = {"domain": name, "export": exported, "run": None}
    if not args.export_only:
        if args.package:
            # 源码目录不一定已安装进运行态；直接按包声明解析本体文件。
            from domains.installer import validate_package

            info = validate_package(package)
            onto = package / str(info.get("onto_file") or "")
        else:
            onto = package_onto_path(name, settings=cfg)
        # #606：CI 执行与激活态同口径——题集 fixtures 在物化前注入。
        from domains.registry import engine_for_domain

        engine = engine_for_domain(
            onto_path=str(onto), package_dir=package,
        )
        # 领域规则层（rules/*.ttl）是部分断言的前提；CI 执行必须与激活态同口径。
        rule_paths = sorted(str(path) for path in (package / "rules").glob("*.ttl"))
        if rule_paths:
            engine.set_rule_paths(rule_paths)
            engine.reparse()
        run = ci.run_payload(engine, exported["payload"])
        base = Path(args.workspace_root) if args.workspace_root else _workspace(name)
        path = ci.write_run(base / name, run)
        run["path"] = str(path)
        result["run"] = run
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"导出：{exported['path']}（{len(exported['payload']['cases'])} 道带断言题）")
        if result["run"]:
            run = result["run"]
            print(
                f"执行：pass {run['passed']} / fail {run['failed']} / "
                f"cannot_tell {run['cannot_tell']} / total {run['total_exported']}"
                f"（通过率 {run['pass_rate']}）"
            )
            print(f"留痕：{run['path']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
