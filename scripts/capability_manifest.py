#!/usr/bin/env python3
"""从路由代码导出能力事实清单（#556）。

技能文档描述的「系统支持什么」必须与代码一致。手工维护第二份清单迟早分叉，
所以这里**只解析源码**：

    api/main.py        `@app.<method>("/api/domains/...")` 的领域端点
    mcp/mcp_server.py  `/control/*` 控制路由（`Route("/control/...", ...)`）

`build_manifest()` 返回 `{api_domain_endpoints, mcp_control_routes, facts}`；
`facts` 是布尔字符串（`yes` / `no`），供技能文档里的 `<!-- capability: ... -->`
标记比对。测试（`tests/test_skills.py`）直接 import 本模块，不额外维护清单。

用法（排查用）::

    .venv/bin/python scripts/capability_manifest.py --json
"""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
API_MAIN = ROOT / "api" / "main.py"
MCP_SERVER = ROOT / "mcp" / "mcp_server.py"

_API_ROUTE = re.compile(
    r'@app\.(?:get|post|put|patch|delete)\(\s*"([^"]+)"', re.MULTILINE
)
_MCP_ROUTE = re.compile(r'Route\(\s*"(/control/[^"]+)"')

FACT_SOURCES = {
    "api.domains.mcp_sync": "api/main.py 的 GET /api/domains/current/mcp-sync",
    "api.domains.reload": "api/main.py 的 POST /api/domains/reload（L2）",
    "api.domains.activate": "api/main.py 的 POST /api/domains/{name}/activate（L3）",
    "api.domains.capabilities_query": "api/main.py 的 POST /api/domains/current/capabilities/query",
    "api.domains.capabilities_apply": "api/main.py 的 POST /api/domains/current/capabilities/apply",
    "mcp.control.status": "mcp/mcp_server.py 的 GET /control/status",
    "mcp.control.switch_domain": "mcp/mcp_server.py 的 POST /control/switch-domain",
    "mcp.control.reload_domain": "mcp/mcp_server.py 的 POST /control/reload-domain",
}


def api_domain_endpoints() -> list[str]:
    text = API_MAIN.read_text(encoding="utf-8")
    return sorted({path for path in _API_ROUTE.findall(text) if path.startswith("/api/domains")})


def mcp_control_routes() -> list[str]:
    text = MCP_SERVER.read_text(encoding="utf-8")
    return sorted(set(_MCP_ROUTE.findall(text)))


def _fact(flag: bool) -> str:
    return "yes" if flag else "no"


def build_manifest() -> dict:
    endpoints = api_domain_endpoints()
    routes = mcp_control_routes()
    facts = {
        "api.domains.mcp_sync": _fact("/api/domains/current/mcp-sync" in endpoints),
        "api.domains.reload": _fact("/api/domains/reload" in endpoints),
        "api.domains.activate": _fact("/api/domains/{name}/activate" in endpoints),
        "api.domains.capabilities_query": _fact(
            "/api/domains/current/capabilities/query" in endpoints
        ),
        "api.domains.capabilities_apply": _fact(
            "/api/domains/current/capabilities/apply" in endpoints
        ),
        "mcp.control.status": _fact("/control/status" in routes),
        "mcp.control.switch_domain": _fact("/control/switch-domain" in routes),
        "mcp.control.reload_domain": _fact("/control/reload-domain" in routes),
    }
    return {
        "api_domain_endpoints": endpoints,
        "mcp_control_routes": routes,
        "facts": facts,
        "sources": FACT_SOURCES,
    }


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="从路由代码导出能力事实清单")
    parser.add_argument("--json", action="store_true", help="纯 JSON 输出（当前默认）")
    parser.parse_args(argv)
    print(json.dumps(build_manifest(), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
