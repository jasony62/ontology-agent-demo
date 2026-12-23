# 用户手册 · 本体 × 智能体协作 Demo

> 面向使用者：**系统有哪些功能、怎么用、边界在哪**。命令与端点以 `/api-docs` 与 [CHANGELOG](../../CHANGELOG.md) 为准。
> 配套阅读：《本体上手指南》，负责零基础教学；本手册负责查功能、查用法。

## 一、功能地图

| 能力 | 入口 | 章节 |
|---|---|---|
| OWL 2 RL 推理引擎 | REST API / CLI / MCP | [02 推理与查询](02-推理与查询.md) |
| 业务规则 R1–R4 + 可解释推导链 / 结构化证明 | `/api/domains/current/capabilities/query`、`/api/domains/current/capabilities/apply`、`explain`、MCP | [02 推理与查询](02-推理与查询.md) |
| REST API（191 个端点） | `http://127.0.0.1:8000/api-docs`（在线文档）/ `/docs`（Swagger UI） | [02 推理与查询](02-推理与查询.md) |
| CLI 双通道（query.py / ontologyctl） | `scripts/` | [02 推理与查询](02-推理与查询.md) / [04 运维](04-运维与本体管理.md) |
| 工作台首页（服务地图六条能力线 + 四状态徽标 + 空态起步） | `http://127.0.0.1:8000`（默认 `#home`）/ `GET /api/home/status` | [03 前端与 MCP](03-前端与MCP.md) |
| 智能体名册（只读投影：五类卡片 + 岗位视角 + 三屏接入向导） | `http://127.0.0.1:8000`（`#agents`）/ `GET /api/agents` | [03 前端与 MCP](03-前端与MCP.md) |
| 能力卡静态教学卡（REST / MCP / CLI / Web 同源） | `GET /api/domains/current/capability-cards` / MCP `capability_cards` / `ontologyctl cards *` | [03 前端与 MCP](03-前端与MCP.md) / [附录 C](附录-速查表.md) |
| 图谱工作台（三档视图 + 右侧编辑框 + 在线编辑） | `http://127.0.0.1:8000`（前端 `#graph`） | [03 前端与 MCP](03-前端与MCP.md) |
| 当前领域使用视角（六问 + 示例题试跑） | `http://127.0.0.1:8000`（页头「当前领域」） | [03 前端与 MCP](03-前端与MCP.md) |
| 语义抽取与原料评分（资料 → 待审原料 → 建议；五维评分与三级标签仅预填分流） | 页头「资料 → 原料审核」/ `ontologyctl extraction *` / MCP `ontology_extract` / `extraction_save` | [03 前端与 MCP](03-前端与MCP.md) / [附录 C](附录-速查表.md) |
| 资料管理（领域包 `materials/` 资产：双轨转换 / 检索 / 台账） | 页头「资料」/ `ontologyctl materials *` / MCP `materials_list` / `materials_read` / `materials_search` | [03 前端与 MCP](03-前端与MCP.md) / [附录 C](附录-速查表.md) |
| MCP Server（智能体接入） | `http://127.0.0.1:9000/mcp/ontology` / `/mcp/cq` / `/mcp/project` | [03 前端与 MCP](03-前端与MCP.md) |
| 管线质量门禁（G1–G4 过闸） | MCP `pipeline_gate` | [03 前端与 MCP](03-前端与MCP.md) / [06 二次开发](06-二次开发指南.md) |
| Agent 调用护栏（预算/循环/缓存/审计） | MCP `guard_status` + `guard_config.json` | [03 前端与 MCP](03-前端与MCP.md) / [04 运维](04-运维与本体管理.md) |
| CQ 集管理与出题质检（LLM 出题闭环） | 页头「CQ 集」/ MCP `/mcp/cq`：`cq_author` / `cq_to_schema` / `cq_regression` | [09 CQ 集管理](09-CQ集管理.md) / [03 前端与 MCP](03-前端与MCP.md) |
| 训练过程线上化（决策 / 现场 / 时间线 / 迭代） | CQ 集页 →「训练」标签（训练现场 + 只读时间线，迭代是时间线筛选项）/ MCP `cq_decision` / `cq_resume` / `cq_timeline` | [09 CQ 集管理](09-CQ集管理.md) |
| CQ 状态怎么流转、什么时候算毕业 | CQ 集页列表 / 详情「审核」组 / 交付线 | [10 CQ 状态与毕业](10-CQ状态与毕业.md) |
| 本体改进建议（智能体提、人审核后写盘） | 图谱页右栏「改进建议」/ MCP `/mcp/ontology`：`ontology_advice_*` | [11 本体改进建议](11-本体改进建议.md) |
| 本体管理（热重载 / 编辑 / 回滚 / 备份） | API / ontologyctl / backup.sh | [04 运维与本体管理](04-运维与本体管理.md) |
| 领域包生命周期（起步 / 诊断 / 闸门 / 回放 / 固化候选） | `ontologyctl domain *` | [06 二次开发指南](06-二次开发指南.md) / [扩展新领域](../guide/08-扩展新领域.md) |
| 完整迁移包（领域包 / 导入本体整体导出与跨环境导入） | 领域包页头「导入完整迁移包」/ 已安装详情「导出完整迁移包」/ 导入本体行内「更多 → 导出完整迁移包」；`GET .../export-bundle`、`POST /api/migration/import-bundle` | [04 运维与本体管理](04-运维与本体管理.md) |
| 发布账本（包内账本 + 系统索引） | `ontologyctl release *` | [06 二次开发指南](06-二次开发指南.md) |
| 二次开发（新增领域 / 扩展工具） | `domains/`、`reasoner/` | [06 二次开发指南](06-二次开发指南.md) |

## 二、双服务架构

```text
┌─────────────────────────────────────────────────────────┐
│  api  :8000   FastAPI 本体推理服务                        │
│   领域推理 R1–R4 · 通用查询 · 本体管理 · 托管前端图谱工作台    │
├─────────────────────────────────────────────────────────┤
│  mcp  :9000   MCP Server（streamable-http / stdio）       │
│   面向智能体：/mcp/ontology（领域 10 + 通用 16 + 建议 8 + 资料 3 + 抽取 2 + 能力卡 1）+ /mcp/cq（CQ 18）+ /mcp/project（项目管理 14） │
│   调用护栏、CQ 出题质检；可经豆包连接器一行配置接入             │
└─────────────────────────────────────────────────────────┘
```

- 核心对象：**本体**（默认 `agent_task_ontology.owl`，智能体任务编排）→ 加载 → OWL 2 RL 推理（物化）→ 查询 / 编辑 / 接入。
- 通用引擎与领域语义分离：领域词汇外置在 `domains/` 领域包，换本体不改代码。
- 建模质量闭环：出题（`cq_author`）→ 建模（`cq_to_schema`）→ **质量门禁过闸**（`pipeline_gate` G1–G4）→ 判卷（`cq_regression`）。

## 三、阅读路径

| 你的目标 | 读哪几章 |
|---|---|
| 快速体验 | [01 快速开始](01-快速开始.md) → [05 场景演练](05-场景演练.md) |
| 用 API / CLI 查询与推理 | [01 快速开始](01-快速开始.md) → [02 推理与查询](02-推理与查询.md) |
| 用前端编辑本体 / 接入智能体 | [03 前端与 MCP](03-前端与MCP.md) |
| 管理 CQ 题库 / 回归 / 审计 | [09 CQ 集管理](09-CQ集管理.md) |
| 审核智能体提的本体改进建议 | [11 本体改进建议](11-本体改进建议.md) |
| 部署维护 / 本体版本管理 | [04 运维与本体管理](04-运维与本体管理.md) |
| 扩展新领域 | [06 二次开发指南](06-二次开发指南.md) |
| 从零做一个领域包并发布 | [06 二次开发指南](06-二次开发指南.md) → [09 CQ 集管理](09-CQ集管理.md) → [10 CQ 状态与毕业](10-CQ状态与毕业.md) |
| 遇到问题 | [07 常见问题](07-常见问题.md) |
| 查全部端点 / 命令 | [附录 速查表](附录-速查表.md) |
