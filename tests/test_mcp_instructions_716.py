"""#716：三个 MCP server 握手 instructions、stdio 合并说明与项目绑定 dev_prompt。"""

from __future__ import annotations

import importlib.util
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_SERVER_PATH = ROOT / "mcp" / "mcp_server.py"
_spec = importlib.util.spec_from_file_location("_mcp_server_716_test", _SERVER_PATH)
mcp_server = importlib.util.module_from_spec(_spec)
assert _spec.loader is not None
_spec.loader.exec_module(mcp_server)

FORBIDDEN_STATIC = ("http://", "https://", "127.0.0.1", ":9000", "oa_agent_", "proj_")


def test_three_servers_have_distinct_static_instructions():
    adapter = types.SimpleNamespace(NAME="minimal")
    ontology = mcp_server.build_server(
        lambda: None, lambda: adapter, "minimal", "最小领域", with_domain_tools=False,
    )
    cq = mcp_server.build_cq_server(lambda: None, lambda: ("minimal", None))
    project = mcp_server.build_project_server()

    texts = [ontology.instructions, cq.instructions, project.instructions]
    assert all(isinstance(text, str) and text.strip() for text in texts)
    assert len(set(texts)) == 3
    # /mcp/project：绑定单项目、不接受身份设定、凭证传法、标准顺序、人做安装审核发布
    for needle in (
        "AGENT_TOKEN", "只作用于", "不需要设置身份", "token 参数", "ONTOLOGY_AGENT_TOKEN",
        "domain_project_context", "domain_project_brief_update", "锁定项",
        "domain_project_artifact_submit", "idempotency_key", "domain_project_validate",
        "fixes", "不能安装", "审核", "发布",
    ):
        assert needle in project.instructions, needle
    for text in texts:
        for bad in FORBIDDEN_STATIC:
            assert bad not in text, (bad, text)


def test_build_server_appends_stdio_merge_instructions():
    adapter = types.SimpleNamespace(NAME="minimal")
    server = mcp_server.build_server(
        lambda: None, lambda: adapter, "minimal", "最小领域", with_domain_tools=False,
        instructions_extra=mcp_server.STDIO_MERGE_INSTRUCTIONS,
    )
    assert server.instructions.startswith(mcp_server.ONTOLOGY_SERVER_INSTRUCTIONS)
    assert "当前为 stdio 单通道，同时注册 cq_ 与 domain_project_ 工具" in server.instructions
    # 不传额外说明时保持本体说明原文（HTTP /mcp/ontology 不受影响）
    plain = mcp_server.build_server(
        lambda: None, lambda: adapter, "minimal", "最小领域", with_domain_tools=False,
    )
    assert plain.instructions == mcp_server.ONTOLOGY_SERVER_INSTRUCTIONS


def test_http_initialize_results_carry_instructions():
    from fastapi.testclient import TestClient

    adapter = types.SimpleNamespace(NAME="minimal")
    ontology = mcp_server.build_server(
        lambda: None, lambda: adapter, "minimal", "最小领域", with_domain_tools=False,
    )
    cq = mcp_server.build_cq_server(lambda: None, lambda: ("minimal", None))
    project = mcp_server.build_project_server()
    app = mcp_server.combined_http_app(
        {
            "/mcp/ontology": ontology,
            "/mcp/cq": cq,
            "/mcp/project": project,
        },
        aliases={"/mcp": "/mcp/ontology"},
    )
    headers = {
        "Accept": "application/json, text/event-stream",
        "Content-Type": "application/json",
    }
    initialize = {
        "jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {
            "protocolVersion": "2025-03-26", "capabilities": {},
            "clientInfo": {"name": "pytest-instructions-716", "version": "1"},
        },
    }

    def sse_payload(response) -> dict:
        for line in response.text.splitlines():
            if line.startswith("data: "):
                return __import__("json").loads(line[len("data: "):])
        raise AssertionError(f"响应不是 SSE data 帧：{response.text[:200]}")

    expected = {
        "/mcp/ontology": mcp_server.ONTOLOGY_SERVER_INSTRUCTIONS,
        "/mcp/cq": mcp_server.CQ_SERVER_INSTRUCTIONS,
        "/mcp/project": mcp_server.PROJECT_SERVER_INSTRUCTIONS,
    }
    with TestClient(app, base_url="http://127.0.0.1:9000") as client:
        for path, instructions in expected.items():
            response = client.post(path, headers=headers, json=initialize)
            assert response.status_code == 200, (path, response.text)
            result = sse_payload(response)["result"]
            assert result.get("instructions") == instructions, path


def test_task_packet_dev_prompt_is_project_bound(isolated_api):
    from domain_center import authoring

    client = isolated_api.client
    # 通用契约提示不绑定项目，首句不再依赖任务包上下文
    generic = authoring.CONTRACT["dev_prompt"]
    assert generic.startswith("你正在开发一个外部领域包。若已收到某个项目的任务包")
    assert "domain_project_context" not in generic
    for bad in FORBIDDEN_STATIC:
        assert bad not in generic, bad

    p1 = client.post("/api/domain-projects", json={"name": "项目甲", "brief": {"goal": "目标甲"}}).json()
    p2 = client.post("/api/domain-projects", json={"name": "项目乙", "brief": {"goal": "目标乙"}}).json()
    packet1 = client.post(f"/api/domain-projects/{p1['id']}/plan", json={"package_name": "pkg_a"}).json()["task_packet"]
    packet2 = client.post(f"/api/domain-projects/{p2['id']}/plan", json={"package_name": "pkg_b"}).json()["task_packet"]
    assert packet1["dev_prompt"].startswith(f"你正在为项目 {p1['id']}（项目甲，建议包名 pkg_a）开发领域包。")
    assert "先调用 domain_project_context 读取本项目" in packet1["dev_prompt"]
    assert p1["id"] in packet1["markdown"]
    assert "## 开发提示" in packet1["markdown"]
    dev_section = packet1["markdown"].split("## 开发提示", 1)[1]
    assert p1["id"] in dev_section and "先调用 domain_project_context" in dev_section
    assert packet2["dev_prompt"].startswith(f"你正在为项目 {p2['id']}（项目乙，建议包名 pkg_b）开发领域包。")
    assert packet1["dev_prompt"] != packet2["dev_prompt"]
    # 任务包键集合未新增/删减（feedback 仅在退回 / 拒绝后出现）
    expected_keys = {
        "project_id", "name", "package_name", "dev_agent", "brief", "materials",
        "materials_policy", "evidence_schema", "source_kind", "template", "contract",
        "dev_prompt", "deliverable", "generated_at", "markdown",
    }
    assert set(packet1) == expected_keys
