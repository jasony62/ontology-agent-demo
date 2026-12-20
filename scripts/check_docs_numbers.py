#!/usr/bin/env python3
"""校验手册里的「运行快照」数字是否仍与当前本体一致。

这些数字是某一版本的实测快照，**不是契约**；本体 / 规则层一变就会过期。
本脚本把手册里的关键数字与 `/api/health`、`/api/infer`、
`/api/ontology/edit-model`、`/api/ontology/materialized` 的实测值比对，
不一致时列出来并以非 0 退出，提醒改文档（或确认是否本体回退）。

用法（仓库根目录）::

    .venv/bin/python scripts/check_docs_numbers.py

脚本内嵌引擎、不需要启动 API 服务，也不需要网络。
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402
from api.main import app  # noqa: E402


def read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


# (文件, 正则, [(分组序号, 说明, 期望值), ...])
CHECKS = [
    (
        "docs/manual/01-快速开始.md",
        r'"agents":(\d+),"tasks":(\d+)',
        lambda h, i, m, s: [(1, "health.agents", h["agents"]), (2, "health.tasks", h["tasks"])],
    ),
    (
        "docs/manual/01-快速开始.md",
        r'"counts":\{[^}]*"inferred_triples":(\d+)',
        lambda h, i, m, s: [(1, "health.counts.inferred_triples", h["counts"]["inferred_triples"])],
    ),
    (
        "docs/manual/01-快速开始.md",
        r'"total_derived":(\d+)',
        lambda h, i, m, s: [(1, "health.rules.total_derived", h["rules"]["total_derived"])],
    ),
    (
        "docs/manual/01-快速开始.md",
        r"入图断言 (\d+) \+ 推理 (\d+) = 物化图 (\d+)；源文件声明断言 (\d+)，其中 (\d+) 条",
        lambda h, i, m, s: [
            (1, "materialized.asserted_in_graph", s["asserted_in_graph"]),
            (2, "materialized.inferred_added", s["inferred_added"]),
            (3, "materialized.triples_materialized", s["triples_materialized"]),
            (4, "materialized.triples_source", s["triples_source"]),
            (5, "materialized.bnode_unmapped",
             s["triples_source"] - s["asserted_in_graph"]),
        ],
    ),
    (
        "docs/manual/02-推理与查询.md",
        r"triples_before/after=(\d+)/(\d+)（added=(\d+)），classes=(\d+)，individuals=(\d+)",
        lambda h, i, m, s: [
            (1, "infer.triples_before", i["triples_before"]),
            (2, "infer.triples_after", i["triples_after"]),
            (3, "infer.added", i["added"]),
            (4, "infer.classes", i["classes"]),
            (5, "infer.individuals", i["individuals"]),
        ],
    ),
    (
        "docs/manual/04-运维与本体管理.md",
        r"agents=(\d+)、tasks=(\d+)",
        lambda h, i, m, s: [(1, "health.agents", h["agents"]), (2, "health.tasks", h["tasks"])],
    ),
    (
        "docs/manual/04-运维与本体管理.md",
        r"classes=(\d+)、objectProps=(\d+)、dataProps=(\d+)、individuals=(\d+)",
        lambda h, i, m, s: [
            (1, "edit-model.classes", len(m["classes"])),
            (2, "edit-model.objectProps", len(m["objectProps"])),
            (3, "edit-model.dataProps", len(m["dataProps"])),
            (4, "edit-model.individuals", len(m["individuals"])),
        ],
    ),
    (
        "docs/manual/08-搭建本体推理服务.md",
        r'"agents":(\d+),"tasks":(\d+)',
        lambda h, i, m, s: [(1, "health.agents", h["agents"]), (2, "health.tasks", h["tasks"])],
    ),
    (
        "docs/guide/03-本体推理原理.md",
        r'"triples_before": (\d+), "triples_after": (\d+), "added": (\d+), "classes": (\d+), "individuals": (\d+)',
        lambda h, i, m, s: [
            (1, "infer.triples_before", i["triples_before"]),
            (2, "infer.triples_after", i["triples_after"]),
            (3, "infer.added", i["added"]),
            (4, "infer.classes", i["classes"]),
            (5, "infer.individuals", i["individuals"]),
        ],
    ),
]


def _mcp_tool_counts() -> dict[str, int]:
    """真建两个 MCPServer 读 `tools/list`（#357）。

    工具数会随注册表漂移，与端点数一样是「可从代码推导的数字」，不该靠人眼。
    返回：
      - `ontology`：`/mcp/ontology` 全部工具（领域 10 + 通用 16 + 建议 8 + 资料 3 + 抽取 2 + 能力卡 1 = 40）；
      - `generic`：引擎通用工具（不含领域包、建议 / 资料 / 抽取 / 能力卡工具，16）；
      - `cq`：`/mcp/cq`（18）；
      - `project`：`/mcp/project`（协作 5 + 只读 7 + release 下载 1 + authoring 1 = 14，#702/#703/#704/#708/#728）；
      - `imported`：导入态 `/mcp/ontology`（通用 16 + 建议 8 + 资料 3 + 抽取 2 + 能力卡 1 = 30）。
    """
    import asyncio
    import importlib.util

    from api.main import ADAPTER, DOMAINS, ENGINE

    path = ROOT / "mcp" / "mcp_server.py"
    spec = importlib.util.spec_from_file_location("_docs_mcp_server", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules["_docs_mcp_server"] = module
    spec.loader.exec_module(module)

    handle = DOMAINS.current()
    server = module.build_server(
        lambda: ENGINE, lambda: ADAPTER, handle.name, handle.description or ""
    )
    module.register_status_tool(server, lambda: {})
    # #392：建议工具由 main() 实际注册；这里必须同样注册，否则读到的
    # tools/list 与运行态不一致，文档数字会按错误的 26 校验。
    advice_spec = importlib.util.spec_from_file_location(
        "_docs_advice_tools", ROOT / "mcp" / "advice_tools.py")
    advice_module = importlib.util.module_from_spec(advice_spec)
    advice_spec.loader.exec_module(advice_module)
    advice_module.register_tools(
        module._ToolNameGuard(server), lambda: ENGINE,
        lambda: (handle.name, handle.name, []),
    )
    materials_spec = importlib.util.spec_from_file_location(
        "_docs_materials_tools", ROOT / "mcp" / "materials_tools.py")
    materials_module = importlib.util.module_from_spec(materials_spec)
    materials_spec.loader.exec_module(materials_module)
    materials_module.register_tools(
        module._ToolNameGuard(server),
        lambda: {"domain": handle.name, "epoch": handle.epoch, "package_dir": None},
    )
    extraction_spec = importlib.util.spec_from_file_location(
        "_docs_extraction_tools", ROOT / "mcp" / "extraction_tools.py")
    extraction_module = importlib.util.module_from_spec(extraction_spec)
    extraction_spec.loader.exec_module(extraction_module)
    extraction_module.register_tools(
        module._ToolNameGuard(server),
        lambda: {
            "domain": handle.name, "epoch": handle.epoch, "package_dir": None,
            "ontology_id": handle.name, "engine": ENGINE,
        },
    )
    cards_spec = importlib.util.spec_from_file_location(
        "_docs_capability_cards_tools", ROOT / "mcp" / "capability_cards_tools.py")
    cards_module = importlib.util.module_from_spec(cards_spec)
    cards_spec.loader.exec_module(cards_module)
    cards_module.register_tools(module._ToolNameGuard(server))
    ontology = len(asyncio.run(server.list_tools()))

    imported = module.build_server(
        lambda: ENGINE, lambda: ADAPTER, handle.name, handle.description or "",
        with_domain_tools=False,
    )
    module.register_status_tool(imported, lambda: {})
    generic = len(asyncio.run(imported.list_tools()))
    # 导入态实际可用的 `/mcp/ontology`：通用 16 + 建议 8 + 资料 3 + 抽取 2 + 能力卡 1 = 30。
    advice_module.register_tools(
        module._ToolNameGuard(imported), lambda: ENGINE,
        lambda: (handle.name, handle.name, []),
    )
    materials_module.register_tools(
        module._ToolNameGuard(imported),
        lambda: {"domain": handle.name, "epoch": handle.epoch, "package_dir": None},
    )
    extraction_module.register_tools(
        module._ToolNameGuard(imported),
        lambda: {
            "domain": handle.name, "epoch": handle.epoch, "package_dir": None,
            "ontology_id": handle.name, "engine": ENGINE,
        },
    )
    cards_module.register_tools(module._ToolNameGuard(imported))
    imported_count = len(asyncio.run(imported.list_tools()))

    cq = len(asyncio.run(
        module.build_cq_server(lambda: ENGINE, lambda: (handle.name, None)).list_tools()
    ))
    project = len(asyncio.run(module.build_project_server().list_tools()))
    return {
        "ontology": ontology, "generic": generic, "cq": cq,
        "project": project, "imported": imported_count,
    }


def _force_utf8_console() -> None:
    """固定控制台输出为 UTF-8（Windows 默认 cp1252，中文一 print 就炸）。

    测试 / CI 会再传 `PYTHONIOENCODING`，但脚本也可能被单独执行；这里兜底，
    让「导入的本体…」这类中文提示在 Windows 上也能正常打印而不是抛异常。
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8")


def main() -> int:
    _force_utf8_console()
    client = TestClient(app)
    health = client.get("/api/health").json()
    # 导入态（data/workspaces/_current.json）没有领域规则层，health.rules 为 None；
    # 此时手册快照数字本来就对不上，继续跑只会抛 TypeError / 误报（#190）。
    if not health.get("rules"):
        dom = client.get("/api/domains").json()
        name = dom.get("display_name") or dom.get("name") or "当前领域"
        print(
            f"当前领域是「{name}」（{dom.get('name') or 'unknown'}），没有领域规则层，"
            "手册运行快照无法校验。"
        )
        print("请先切回默认领域：POST /api/domains/agent_task/activate")
        return 2
    # 先取启动态物化统计，再调用 /api/infer：后者会重跑规则层并追加派生三元组，
    # 手册里的「物化图 − 原始断言 = 推理新增」描述的是启动态（health）口径。
    stats = client.get("/api/ontology/materialized").json()["stats"]
    model = client.get("/api/ontology/edit-model").json()
    infer = client.post("/api/infer").json()

    failures: list[str] = []
    checked = 0

    for rel, pattern, fields in CHECKS:
        text = read(rel)
        matches = list(re.finditer(pattern, text))
        if not matches:
            failures.append(f"{rel}: 未找到待校验的数字（文档措辞可能已改，请同步更新本脚本）")
            continue
        for match in matches:
            for group, label, expected in fields(health, infer, model, stats):
                got = int(match.group(group))
                checked += 1
                if got != expected:
                    failures.append(f"{rel}: {label} 写 {got}，实际 {expected}")

    # 端点总数：从 OpenAPI 直接算。新增端点后若文档仍写旧数字，
    # 这里会像本体快照一样红——它同样是可从代码推导的漂移，不该靠人眼。
    _METHODS = {"get", "post", "put", "patch", "delete", "head", "options"}
    spec = client.get("/openapi.json").json()
    endpoint_count = sum(
        1 for item in spec["paths"].values()
        for method in item if method in _METHODS
    )
    for rel in (
        "README.md",
        "CONTRIBUTING.md",
        "docs/guide/06-MCP接入智能体.md",
        "docs/manual/README.md",
        "docs/manual/02-推理与查询.md",
    ):
        matches = list(re.finditer(r"(\d+) 个端点", read(rel)))
        if not matches:
            failures.append(
                f"{rel}: 未找到待校验的端点数字（措辞可能已改，请同步更新本脚本）"
            )
            continue
        for match in matches:
            checked += 1
            got = int(match.group(1))
            if got != endpoint_count:
                failures.append(
                    f"{rel}: 端点总数写 {got}，实际 {endpoint_count}"
                )

    # MCP 工具数（#357/#392）：通用 16 / CQ 18 / 本体 32（导入态 22）。与端点数同构，
    # 真建 server 读 tools/list，不维护第二份常量。
    counts = _mcp_tool_counts()
    for rel in (
        "README.md",
        "docs/DESIGN.md",
        "docs/manual/README.md",
        "docs/manual/03-前端与MCP.md",
        "docs/manual/06-二次开发指南.md",
        "docs/manual/附录-速查表.md",
        "docs/guide/06-MCP接入智能体.md",
        "docs/guide/assets/06-mcp-arch.html",
    ):
        text = read(rel)
        rules = (
            (r"通用 (\d+)", "generic", "引擎通用工具数"),
            (r"CQ (\d+)", "cq", "CQ 工具数"),
            (r"项目管理 (\d+)", "project", "项目管理工具数"),
            (r"导入本体时为 (\d+)", "imported", "导入态工具数"),
        )
        for pattern, key, label in rules:
            for match in re.finditer(pattern, text):
                checked += 1
                got = int(match.group(1))
                if got != counts[key]:
                    failures.append(
                        f"{rel}: {label}写 {got}，实际 {counts[key]}"
                    )

    if failures:
        print(f"发现 {len(failures)} 处过期数字（共校验 {checked} 处）：")
        for item in failures:
            print(f"  - {item}")
        print("\n这些数字是运行快照，不是契约：本体演进后请同步文档。")
        return 1

    print(f"OK：{checked} 处手册数字与当前本体一致。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
