"""能力卡只读 MCP 工具面（#632）：`capability_cards`。

能力卡是框架级静态教学文档（根目录 `capability_cards.json`）：定义 / 输入 /
产物 / 验收口径 / 示例指令 / 最小调用序列。四个出口（REST / MCP / CLI / Web）
都从同一模块读取同一份卡片对象，保证逐字一致。

约束：
  - 只读、无 actor 参数、不留痕（`mcp_sessions.NO_TRACE_TOOLS` 明确跳过）；
  - 描述写「取能力卡文档」，与本体能力匹配工具 `capability_match`
    （`/api/domains/current/capabilities/query` 的 MCP 面）明确区分；
  - 不随领域包变化，导入态同样可用。
"""

from __future__ import annotations

import capability_cards


def register_tools(server) -> None:
    """把 `capability_cards(category?)` 注册到 MCP Server（工具名精确为 capability_cards）。"""

    @server.tool(
        name="capability_cards",
        description=(
            "取能力卡文档（静态教学卡，只读）：返回六条能力线（建模与建议 / 资料与原料 / "
            "抽取与评分 / 题库与训练 / 质量与门禁 / 服务与开放）的定义、输入、产物、"
            "验收口径、责任分工、入口、示例指令与最小调用序列，可按 category 过滤。"
            "用途是获取工作指引文档；不是 capability_match（那是按智能体能力查询本体里"
            "谁可执行某个任务的匹配工具）。无 actor 参数、不留痕。"
        ),
    )
    def capability_cards_tool(category: str = "") -> dict:
        try:
            data = capability_cards.list_cards(category)
        except ValueError as exc:
            return {
                "ok": False,
                "error": {"code": "invalid_category", "message": str(exc)},
            }
        return {"ok": True, **data}


__all__ = ["register_tools"]
