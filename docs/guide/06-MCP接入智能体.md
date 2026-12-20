# 06 用 MCP 把本体服务接入智能体
> 本文是《本体上手指南》系列第 7 篇（共 9 篇），零基础入门「本体 × 智能体」。

> 阅读时长：约 12 分钟 · 配套动手：约 8 分钟
> **读完你能**：把本体推理服务接进豆包，让它在对话里直接调用推理工具——"智能体 × 本体"正式合体

---

## MCP 是什么

**MCP（Model Context Protocol，模型上下文协议）** 是智能体的"工具协议"。一个类比：

> 电脑想用打印机，不需要认识每一台打印机的电路，只要接上 USB 接口、装好驱动。**MCP 就是智能体的 USB 接口**：任何能力，只要按 MCP 标准封装成"工具"，智能体就能自动发现、按说明调用。

具体到本项目：推理服务把自己封成一个 **MCP Server**，向智能体（豆包）暴露一份**工具清单**——每个工具带名称、参数说明、返回值结构。智能体在对话中"看到"这些工具，就知道"哦，我可以调用 capability_match 来回答谁能做任务"。

## 第 1 步：启动 MCP Server（Docker）

```bash
cd <项目根目录>
docker compose up -d mcp    # 容器内启动 MCP Server（:9000）
```

启动日志（实测）：

```
[info] 本体推理 MCP Server（agent_task）已启动（streamable-http，单进程三端点）: http://127.0.0.1:9000/mcp/ontology、/mcp/cq 与 /mcp/project
```

> `docker compose up` 可同时起 API(:8000) 与 MCP(:9000)；单起 MCP 用 `docker compose up -d mcp`。compose 已配置容器内绑定 `0.0.0.0`，宿主机通过端口映射访问。

- **默认传输** `streamable-http`：供豆包连接器使用，本体推理地址 `http://127.0.0.1:9000/mcp/ontology`，CQ 集地址 `http://127.0.0.1:9000/mcp/cq`，建域项目管理地址 `http://127.0.0.1:9000/mcp/project`（需项目级 `AGENT_TOKEN`；旧地址 `/mcp` 仍指向本体推理）；
- **`--transport stdio`**：供本地 MCP 客户端（如 Claude Desktop）使用——stdio 需要标准输入输出通道，适合直接在宿主机运行 `python mcp/mcp_server.py --transport stdio`（需宿主机装有依赖）；单通道下 CQ 与项目管理工具一并与本体工具注册；
- **`--domain`** 指定领域，默认 `agent_task`，换领域换参数即可（篇 8）；
- 端口默认 **9000**——特意避开推理 API 的 8000，两者可同时运行；
- **内嵌引擎，零服务依赖**：MCP Server 自带引擎与本体，不需要先启动 REST API。

### 跨主机名访问（Host / Origin 白名单，#718）

HTTP 传输层显式启用 DNS rebinding 防护：默认只放行本机回环三项 `127.0.0.1:*` / `localhost:*` / `[::1]:*`（Origin 为 `http://127.0.0.1:*` / `http://localhost:*` / `http://[::1]:*`），**与 `--host` 绑定地址解耦**——即使 `--host 0.0.0.0` 也照样校验，不再静默关闭防护。需要从其他主机名访问时，用启动参数**追加**白名单（默认回环项始终保留、不替换）：

```bash
# 容器内智能体经 host.docker.internal 访问（客户端地址主机换成 host.docker.internal，服务端放行）
.venv/bin/python mcp/mcp_server.py --allowed-hosts "host.docker.internal:*"
# 局域网 IP 访问
.venv/bin/python mcp/mcp_server.py --allowed-hosts "192.168.1.10:*"
# 反向代理场景：让代理保留 Host，或把代理转发后的 Host 加入白名单（精确端口 example.com:9000 只放行该端口）
.venv/bin/python mcp/mcp_server.py --allowed-hosts "mcp.example.com:*"
# 浏览器类客户端会带 Origin：再把 Origin 加入白名单
.venv/bin/python mcp/mcp_server.py --allowed-origins "https://mcp.example.com:*"
```

- 两个参数都可重复传或逗号分隔，逐项去空白、保序去重并追加在默认值之后；非法值（host 含 `://` 或 `/`、origin 无 `http://` / `https://` scheme）启动即报错退出 2。
- 匹配语义沿用 SDK：精确匹配，或 `主机:*` 前缀匹配任意端口；裸主机只匹配不带端口的 Host 头，按实际 Host 头选择 `example.com` 或 `example.com:*`。
- 不提供 `*` 全放行或关闭开关；放行某主机是传输层门槛，不替代项目 `AGENT_TOKEN` 与工具级权限。
- 排查：启动日志的 `[info] MCP HTTP Host 白名单：...` 会打印实际生效列表。握手前返回 **421 Invalid Host header** = Host 不在白名单（追加 `--allowed-hosts`）；带 Origin 的请求返回 **403** = Origin 不在白名单（追加 `--allowed-origins`）；客户端伪造 `Host: localhost:9000` 只是绕过，不推荐。

## 第 2 步：接入豆包（连接器）

豆包电脑版侧边栏操作：

1. 侧边栏「**技能 / 连接器**」→ 右上角「**添加**」→「**新建自定义连接器**」；
2. 传输类型选 **HTTP**，MCP 服务器 URL 填 `http://127.0.0.1:9000/mcp/ontology`（要管 CQ 集再加一个 `/mcp/cq` 连接器；要协作建域项目再加一个 `/mcp/project` 连接器，调用时传项目级 `AGENT_TOKEN`）；
3. 保存后即可在对话中直接调用本体推理工具。

> 连接器本质：把"对话中能看到哪些工具"告诉豆包。保存后豆包就"认识"了本体的 40 个工具（领域 10 + 通用 16 + 建议 8 + 资料 3 + 抽取 2 + 能力卡 1；CQ 连接器另加 18 个；项目管理连接器另加 14 个）。

**怎么确认接上了？** 保存后直接问一句最轻的话，例如「登录模块开发谁能做？」——如果豆包调用到了本体工具（比如追问"为什么是他"能触发 `explain`），就说明接通了；如果没反应，先看容器日志 `docker compose logs mcp`，确认 `:9000` 起来、URL 没填错。

## 第 3 步：认识核心工具（完整清单见速查表 §C）

服务在同一进程内暴露三个端点，共 **72 个工具**：`/mcp/ontology` 40 个（领域业务 10 + 引擎通用 16 + 建议 8 + 资料 3 + 抽取 2 + 能力卡 1）、`/mcp/cq` 18 个、`/mcp/project` 14 个（项目管理 14：项目协作 5 + 只读 7 + release 包体下载 1 + authoring 契约 1，需项目级 `AGENT_TOKEN`）。按来源分：

- **领域业务工具 10 个**——随领域包注册（`capability_match`/`orchestrate`/`assign`/`classify`/`consistency`/`explain`/`ontology`/`entities`/`status`/`validate_shapes`），换领域这组跟着换；
- **引擎通用工具 16 个**——任意 `.owl` 可用（SPARQL、个体、类、类型、属性、重推理、证明、守卫、闸门、规则执行、合并预检等）；
- **建议工具 8 个**——框架级（`ontology_advice_context` / `shape` / `validate` / `submit` / `resume` / `list` + `advice_round_open` / `advice_round_close`），支持 `source_doc = mat_0001` 引用资料；
- **资料工具 3 个**——框架级只读（`materials_list` / `materials_read` / `materials_search`），响应带当前领域与 epoch，便于智能体先搜素材再看全文；
- **抽取工具 2 个**——框架级（`ontology_extract` 只读组装提示词与资料输入包，`extraction_save` 写原料草稿并触发五维评分）；
- **能力卡工具 1 个**——框架级只读 `capability_cards(category?)`：取六条能力线的静态教学卡（定义 / 产物 / 验收口径 / 示例指令 / 最小调用序列），无 actor 参数、不留痕，与 `capability_match`（本体能力匹配）不是一回事；
- **CQ 工具 18 个**——框架级 `/mcp/cq`，不依赖领域包，导入裸 OWL 也可用（集读写 / 单题增删 / 依据定位 / 批量质检 / 出题 / TBox 校验 / 回归 / 审计 / 题干覆盖 / 决策议程）；
- **项目管理工具 14 个**——框架级 `/mcp/project`（#702–#704 / #708 / #728），全部需项目级 `AGENT_TOKEN` 并绑定项目：协作 5（`domain_project_context` / `domain_project_brief_update` / `artifact_submit` / `validate` / `status`）+ 只读 7（`materials` / `material_read` / `validation` / `reviews` / `timeline` / `releases` / `team`）+ release 包体下载 1（`domain_project_release_download`）+ 开发契约 1（`domain_authoring_contract`）；不提供 install / delete，`/mcp/ontology` 不再挂这些工具（旧客户端需改用 `/mcp/project`）。

> **握手即知用途（#716）**：三个 MCP server 的 `initialize` 响应都带 `instructions`。`/mcp/project` 的说明强调「只作用于 `AGENT_TOKEN` 绑定的单个项目、不是对话个人助手、不需要设定身份」，并写明凭证传法（工具参数 `token`，或服务端同机环境变量 `ONTOLOGY_AGENT_TOKEN`）与标准顺序：`domain_project_context` 读上下文 → 读资料后 `domain_project_brief_update` 补全（锁定项跳过）→ `domain_project_artifact_submit`（带 `idempotency_key`）提交 → `domain_project_validate` 看校验与 fixes → 只读工具查资料 / 校验 / 审核 / 时间线 / 发布 / 团队 / 契约；安装、激活、审核、发布仍由人在 Web 端决定。`/mcp/ontology` 与 `/mcp/cq` 也有各自简短说明；stdio 单通道会追加「同时注册 cq_ 与 domain_project_ 工具」。客户端不展示 `instructions` 时，以工具描述与 `domain_project_context` 返回为准。

入门只需掌握 **3 个核心工具**（完整 71 个清单与参数见文末《附录-速查表》§C）：

| 工具 | 说明 |
|---|---|
| `capability_match` | **主线**：R1/R2 能力匹配——哪些智能体可执行该任务，附推导链 |
| `orchestrate` | **主线**：R3 任务编排——拆解依赖链、拓扑排序、逐环节匹配执行者 |
| `entities` | **选参助手**：返回全部任务/智能体/能力/约束的短名与中文标签，不确定参数时先查它，避免瞎猜短名 |

> 两点提前知道：
> - `query_sparql` 等部分通用工具**受领域语义白名单控制**：默认 `agent_task` 领域启用了白名单，此时裸 SPARQL 会被拦（返回 `denied`），应改用受控的 `run_predefined_query`（见速查附录）。
> - 完整工具清单始终以 MCP `tools/list` 返回为准。

## 第 4 步：对话演示完整链路

接入后，在豆包里直接问：

> **「登录模块开发谁能做？」**

完整链路（配图如下）：

![MCP 接入：把本体服务变成智能体的"工具"](assets/06-mcp-arch.png)

1. **豆包听懂问题**：识别出这是"找任务执行者"的意图；
2. **调用工具**：`capability_match(task="t_login_dev")`；
3. **本体推理**：R1 能力覆盖匹配（规则层），生成 `matches` 与推导链。

**在当前默认数据下，实际返回的是空态**：

```json
{
  "task": "t_login_dev",
  "task_label": "登录模块开发",
  "requires_capabilities": ["编码实现"],
  "matches": [],
  "derivation": [{ "kind": "rule", "content": "匹配完成：无可执行该任务的 Agent（可补充能力或人工介入）" }]
}
```

这正好演示了能力匹配的一个关键依赖：**任务要求的「编码实现」（中文标签）与 Agent 的 `has_capability=Coding`（英文短名）是同一能力、但两种写法没有对齐，所以匹配为空**。要让匹配成功，需要把能力标识统一（任务与智能体用同一种写法）——这就是"规范能力标识"的意义。

编排场景同理：

> **「新功能上线怎么安排？」**

豆包会调用 `orchestrate(task="t_feature")`，在当前数据下同样返回空步骤（`steps: []`），需要先把复合任务的子任务拆解与能力标识补齐。接入后第一件事，往往是**对照实际返回**调整能力/依赖数据，而不是照文档的示意结果来预期。

## 与 REST API 的关系

| | REST API（:8000） | MCP Server（:9000） |
|---|---|---|
| 面向 | 前端页面、脚本、任何 HTTP 客户端 | 智能体（豆包连接器等 MCP 客户端） |
| 协议 | HTTP + JSON | MCP（JSON-RPC / SSE） |
| 工具/端点 | 188 个端点 | 72 个工具（本体 40 + CQ 18 + 项目管理 14） |
| 依赖 | 独立进程 | 内嵌引擎，不依赖 REST |

两者共享**同一套引擎与领域包**——这就是篇 5（搭建本体推理服务）所讲的服务"多通道出口"：**同一种能力，按消费方选通道**。脚本和前端走 REST；智能体走 MCP。

## 小结

1. **MCP = 智能体的 USB 接口**：能力封装成标准工具，智能体自动发现、按说明调用。
2. **一行命令启动**：`docker compose up -d mcp`，内嵌引擎零依赖；豆包侧边栏加连接器即可接入。
3. **72 个工具**：10 个领域业务工具 + 16 个引擎通用工具（含 `mcp_status` 自省）+ 8 个建议工具 + 3 个资料工具 + 2 个抽取工具 + 1 个能力卡工具（`capability_cards`，取静态教学卡、无 actor 不留痕）（合计 `/mcp/ontology` 40 个）+ 18 个框架级 CQ 工具（`/mcp/cq`）+ 14 个项目管理工具（`/mcp/project`，项目管理 14：协作 5 + 只读 7 + release 包体下载 1 + authoring 契约 1，需项目级 `AGENT_TOKEN`）；入门先掌握 `capability_match` / `orchestrate` / `entities`，带资料建模时再加 `materials_search` / `materials_read`。
4. **智能体听懂人话，本体算得准讲得清**——MCP 是两者的"合体通道"。

**常见问题**

- **Q：MCP 和 REST 到底差在哪？**
  A：REST 是"人/程序按文档调用"；MCP 是"智能体自动发现并调用"——工具带机器可读的 schema 和描述，智能体自己决定何时调用哪个。对本项目而言，二者背后是同一个引擎。
- **Q：只能接豆包吗？**
  A：不是。任何 MCP 客户端都能接：`--transport stdio` 可接本地客户端 / Claude Desktop；streamable-http 可接其他支持 MCP 的智能体平台。

---
**下一篇**：篇 7《智能体 × 本体协作实战》——总结分工模型与最佳实践，并教你判断"什么时候该用本体"。
