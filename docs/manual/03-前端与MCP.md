# 03 前端工作台与 MCP 接入

## 3.1 前端页面总览（工作台首页 / 智能体名册 / 图谱工作台 / 当前领域 / CQ 集 / 资料）

生产构建后由 FastAPI 托管，打开 `http://127.0.0.1:8000` 即可使用；开发模式见 [04 运维](04-运维与本体管理.md) 或 README。

> **没有 Node 环境怎么看图**：工作台只托管 `frontend/app/dist` 的构建产物，未构建时访问 `/` 返回构建提示（刻意不回退到旧静态页）。临时查看结构可调 `GET /api/domains/current/ontology`，或运行 `.venv/bin/python scripts/query.py ontology`；三档视图 / 检视器 / 编辑需先构建工作台。

| 功能 | 说明 |
|---|---|
| **工作台首页** | 默认落地页（`#home`；显式 `#graph` 仍进图谱工作台）：服务地图六条能力线卡片（建模与建议 / 资料与原料 / 抽取与评分 / 题库与训练 / 质量与门禁 / 服务与开放），每卡三栏——产物是什么、谁负责干（人 / 智能体双标）、入口在哪；状态聚合四计数徽标（待审原料 / 待决建议 / CQ 回归失败 / 资料转换失败）点数字直达对应筛选视图（`#materials/extracts?status=raw` / `#graph?advice=pending` / `#cq/cases?gap=未通过` / `#materials?status=failed`），只呈现现状、不排序不建议；空态指引仅在空系统时显示三条平级起步（传资料 / 导入 OWL / 接入智能体），任一内容生成后整体退场。数据来自 `GET /api/home/status` 与 `GET /api/domains/current/capability-cards`（只读投影，不管理流程） |
| **智能体名册** | 平级页（`#agents`）：只读投影、可重算，五类卡片穷举——具名智能体 / MCP 会话（未投产 / 已投产）/ 匿名通道桶 / 手工指令 / 空态引导（非身份卡）；human / system / CLI / 测试残留（`verify-*` 等）默认隐藏并按组归并展开（仅视图层，偏好存 `localStorage`，不写账本）。主指标统一两格（最近落账 + 留痕总数），第三格按岗位动态选、数据面未接入显示「—」；七席教学岗位视角（训练管家 / 知识获取 / 建模官 / 出题官 / 证据官 / 断言质检 / 裁定放行岗 AU），actor 对齐岗位代号时显示岗位徽标，AU 没有智能体卡、裁定不可委托，指标挂 human 留痕。接入向导三屏：复制 MCP 配置（双端点 + actor 命名约定）→ 连接验证（会话登记亮灯）→ 第一单（领取能力卡示例指令，教学演示不落账）。名册不是权限系统、不做配额，不托管智能体进程 |
| **能力卡** | 六张静态教学卡（定义 / 输入 / 产物 / 验收口径 / 责任分工 / 入口 / 示例指令 / 最小调用序列 / 岗位映射），同源四面暴露：REST `GET /api/domains/current/capability-cards`、MCP `capability_cards(category?)`、CLI `ontologyctl cards list/show`、Web 首页「打开能力卡」抽屉；维护形态为仓库根 `capability_cards.json`，不做工作区资产、不提供在线编辑 |
| **图谱三档视图** | Cytoscape 交互图谱：「原始的」/「推理全貌」（默认）/「推理新增」；推理新增边以虚线+独立色标注 |
| **图谱内 SPARQL 查询 / 命中高亮** | 画布工具栏「SPARQL 查询」进入，面板为左上浮层（不挤压图谱）；一次执行同时出结果表与命中集合，未命中节点 / 连线淡化；粘贴被转义的查询会提示「还原后再执行」。只点亮不连线的常见原因是谓词写成常量或 s/p/o 未全投影（查询语义决定，见 [02](02-推理与查询.md)） |
| **图谱画布设置** | 工具栏「画布设置」（窄屏或较窄画布列在「更多」菜单内）打开左上角浮层：节点间距三档（紧凑 40 / 标准 60 / 宽松 90，改后节点重新排布、手工位置不保留；窄屏按 0.6 折算并显示实际间距），标签字号三档（小 10 / 标准 11 / 大 13，只改字号不动节点位置）；偏好存浏览器本地 `localStorage`（`ontology:graph-prefs`），刷新后保留、不跨设备，「恢复默认值」复位为 60 / 11 并移除存储键。只影响画布显示，不改本体数据，也不影响标签开关、视图模式与选中项 |
| **工作区结构** | 左「图谱」⇄ 右「编辑区（在线编辑 / 改进建议）」，分栏可拖拽；两侧可收缩为 40px 图标条，窄屏（< 1280px）回退为标签页；编辑入口只在工作区，页头不重复 |
| **OWL 源码** | RDF/XML 源码语法高亮只读查看、可下载原始文件；编辑请用右侧「在线编辑本体定义」 |
| **导入 / 导出** | 拖拽上传 `.owl`/`.rdf`；导出当前模型（RDF/XML）或物化后本体（Turtle / RDF/XML） |
| **图谱右侧编辑框（草图预览）** | 点类 / 关系 / 个体，右侧同一块 panel 修改；结构边由父类 / 所属类型字段重算；「仅预览 · 不写入系统、不进查询与推理结果」常驻；画布工具栏可新建类 / 关系，或「添加事实」（先定短名与类型，属性值只进导出文件） |
| **图谱概览 / 检视器** | 未选中元素时右侧显示「图谱概览」（三元组统计 + 图例）；选中节点 / 边时切到检视器；推理边点开可看结构化依据（前提链每跳标注「断言 / 推理」、领域规则说明、`unproven` 降级） |
| **术语气泡** | 「当前领域」页的术语首次出现带虚下划线，点开给「一句人话 / 在本系统里指什么 / 易混词对比 / 例子」；同一术语只标首次、L1 全页最多 3 次；页内开关可关闭，偏好存 `localStorage`。它与检视器的「结构化依据」是两条线：后者是推理边的证明链，不是术语解释 |
| **在线编辑本体定义** | 左侧分类导航（类层次 / 对象属性 / 数据属性 / 实例，带计数）+ 单一工作区；每类有搜索框与「全部展开 / 折叠」，新增按钮吸底，删除收进「⋯」菜单；撤销/重做/脏标记/实时校验齐备；保存由后端序列化 OWL 并自动重推理，图谱视图联动刷新 |
| **改进建议** | 右栏第二个标签（`在线编辑` / `改进建议`），标签带待审条数角标；主路径是智能体经 MCP 提交建议，人在此审核（预检 → 采纳写盘 / 退回 / 拒绝 / 暂缓），也可「＋ 请求提议」登记待办（不代创作）；流程、资产与状态机见 [11 本体改进建议](11-本体改进建议.md) |
| **生成新文件 / 覆盖 / 下载** | 生成新本体文件（写入 `data/uploads/` 并进入「导入的本体」只读领域）或覆盖当前本体文件（默认本体覆盖后领域推理保留，弹结构化确认框逐条说明影响）；保存后可下载 OWL 文件 |
| **领域切换 / 重载** | 页头「领域」下拉切换已安装的领域包；「重载」执行 L2 重载（重读领域代码并重建引擎，改完 `adapter.py` 后用它） |
| **领域包完整迁移** | 领域包页头「导入完整迁移包」（仅管理员）：选择迁移包 → 预检与确认（自动识别已安装领域包 / 导入本体两类，列出包含项、未包含项与同名冲突）→ 还原并生效。已安装详情抽屉「操作」区「导出完整迁移包」（与同栏「导出」的对照说明：『导出』只给当前本体文件；『导出完整迁移包』连题目、资料、抽取条目、建议与训练记录一起打包）；导入本体行内「更多」→「导出完整迁移包」（含 CQ、训练记录；导入本体没有资料区，需要连资料迁移请先转为领域包项目）。导出弹窗可裁剪指标记录 / 回归记录并在导入报告如实标明「未包含」；导出与导入均仅管理员 |
| **页头版本 / 关于本系统** | 页头常驻短版本取自 `/api/health` 的 `system_version`（与 git tag 一致），取不到就不渲染（不编 `v0.0.0`）；窄屏从「更多 → 关于本系统」进入弹层，弹层同时给出 `ontology_version`（本体自身版本，`owl:versionInfo` 或文件时间）——两者不是同一个概念，不可混用。弹层底部还列出「运行开关」三项（团队设置 P1 / 远程模式 / 鉴权方式）的当前状态、各自管什么与用哪个环境变量怎么改，改完重启进程生效（见 [04 运维 · 4.6](04-运维与本体管理.md)） |
| **当前领域单页 / API 文档** | 页头「图谱工作台 / 当前领域」平级切换；六问查看定位、能力、约束、接入与运行状态，示例题按「看一次编排 / 预测一次变化 / 其余示例」分组（支持先猜后验；带 `simulate` 的题在断言图副本上只读推演，并排展示改动前后），可换参数并发一次只读请求（写盘类只给请求预览与原因）；内容全部来自 `GET /api/domains/current/guide`（导入自定义本体后整页换成「导入的本体」只读说明，示例题按「看结构 / 看推理 / 直接问 / 查依据」分组）。06 问的「口径说明」分「包作者口径」与「系统实测」两组：前者原样呈现领域包声明，后者给出闸门可执行 / 跳过（附理由）/ 关闭三组状态、语义白名单名单与生效通道（仅 MCP 工具；REST 查询与界面面板不受约束）、规则文件数 / 派生数与 R* 跳转。「API 文档」直达 `/api-docs`（在线 OpenAPI）。首次访问图谱页顶部有可关闭的指路条，直接指向「当前领域 → T2-15」 |
| **CQ 集页** | 页头平级页之一：题库总览（承诺 / 已定位 / 可答 / 缺口 + 两档覆盖率）、逐题增删改（题干 / 题型 / 状态 / SPARQL 断言）、变更审计、运行评估、导入导出（JSON / cq-test / JUnit）。字段规格与 REST / MCP 对照见 [09 CQ 集管理](09-CQ集管理.md) |
| **训练标签** | CQ 集页内的第二个标签：上区题看板（每题一张卡，阶段徽标 / 阶段条 / 待决内嵌决策卡；概览按题 roll-up，可点数字筛卡；「逐题处理」首题直达；每题可下钻事件流），下区「全局事件（历史）」（整轮跑分 / 审计 / 迭代归档，带涉及题下钻）；「迭代」是全局事件的筛选按钮，显示迭代档案的业务话 / 变更摘要 / 闸门快照，TTL 全文折叠为附件 |
| **资料页** | 页头第四个平级页签（`#materials`，深链 `#materials/{file_id}`；二级视图 `#materials/extracts` 是原料审核工作台）：左侧资料列表 + 关键词检索 + 上传（文件 + 标签），右侧正文预览 / 标签编辑 / 删除（二次确认）/ 重新转换。convert 轨（docx / html / xlsx / csv / pdf）默认用 marked 渲染 Markdown 预览并可切「源码」，inline 轨（txt / md / sql / json）等宽直读原文；上传 / 删除只允许人工操作，智能体经 MCP 三只读工具消费。页签按 `domainEpoch` 重建 key；写操作携带当前 epoch，领域切换后旧 epoch 返回 409 并提示当前领域名后刷新清单。建议详情里的素材引用渲染为 `#materials/mat_0001` 深链，点击直达被引资料。`#materials/extracts` 原料审核工作台提供五态筛选、合成分降序 + 三级色标、evidence 原文 ⇄ payload 左右对照、stale 三处置（重抽覆盖 / 确认仍有效 / 不再适用）、批量流转与人工改判（`disposition_changed` 留痕）；标签只做预填排序，不是门禁。页头「抽取提示词」按钮打开配置弹窗：编辑可编辑段（说明 / 分类要求 / 伴生评分指南 / 抽取规则并支持领域扩展分类）、只读查看 `schema` / `contract` / `output_format`、选资料预览拼装结果、按当前领域 `epoch` 保存或恢复默认 |
| **物化统计** | 右侧「图谱概览」面板显示三项：文件里声明的 / 推理后的全部 / 推出来的（原始断言 ∪ 推理新增） |

**当前领域第 04 问（#534）**：只回答「凭什么可信」。右卡「推理层状态」只留规则执行是否成功与本次新增结论数，激活耗时收进默认折叠的「激活耗时（排查用）」；规则文件按业务 `rdfs:label` 展开，显示 `rdfs:comment`、本次激活实际派生（默认 5 条，可就地展开到上限）、可复制的完整 IRI 查询与「预览这条规则」（`dry_run`，不改动当前本体）。规则推出的结论在推理闭包里，查询面板可切「推理闭包 / 断言图」；写操作闸门归到第 03 问变更能力组末尾（「写入不可撤销」），不再与规则列表相邻。

**在线编辑边界**：编辑模型覆盖类 / 属性 / 个体子集，外加 `owl:disjointWith` 具名互斥对（#112）、对象属性逆属性（#117，成对生效、写回单方向）与 `X ≡ A ⊓ ∃p.C` 模板定义类（#117）；restriction 自由表达式、属性链等复杂公理不进入表单，但保存**不再重建整份文件**：后端以当前文件为底图，只覆盖表单建模到的部分，未建模的公理（含其他等价表达式 / BNode 匿名互斥）、属性注释与字面量 datatype 原样保留，不改直接保存是无损的（双写逆属性会规约成单写）。多语言 `rdfs:label` 也按语言逐条保留：只改界面显示的那一档，其余语言变体不会被删（#434）。写盘前自动备份到 `backups/<时间戳>/`（保留最近 10 份），重建失败从备份恢复原文件（「生成新本体文件」仍写到 `data/uploads/` 并进入「导入的本体」只读领域）。校验规则刻意宽松（开放世界假设）：id 仅要求非空且无 IRI 危险字符，中文/下划线短名合法，对象断言可指向未声明实体。**图谱右侧编辑框与在线编辑采用同一 id 判据**：都不检查派生的 `EntityType.id` 命名风格（camelCase / snake_case / 中文均可）。图谱编辑框是**草图**：刷新即丢，不写盘；要写入系统请用「在线编辑」，要留住草图请导出文件。

**校验边界**：图谱编辑框只做**可写入性校验**（这份模型能否被本编辑器安全写回），不是语义校验。类不可满足、`disjoint` 冲突、`domain`/`range` 违反等本体质量问题由后端 SHACL / OWL RL / `cq_to_schema` 判定，前端不重复实现。建议层（缺描述 / 尚无属性等）已删除；只有 blocker / required，以节点 ⚠ 角标 + 表单内就地修复呈现，导出时统一汇总拦截。

### 标识属性与 `owl:hasKey`

实例主键用 OWL 2 标准公理 `owl:hasKey` 表达，写在类上：

```xml
<owl:Class rdf:about="http://example.org/ontology/fourth-coffee/Customer">
  <owl:hasKey rdf:parseType="Collection">
    <rdf:Description rdf:about="http://example.org/ontology/fourth-coffee/customer_customerId"/>
  </owl:hasKey>
</owl:Class>
```

- **双读、单写**：解析器同时识别 `owl:hasKey`、旧版私有注解 `<ont:isIdentifier>` 与 `rdfs:comment "Identifier property"`；序列化只写 `owl:hasKey`。旧文件打开不改不坏，在编辑器里保存一次即自动升级。同一类只要声明了 `hasKey`，就以 `hasKey` 为准。
- **复合键限制**：`owl:hasKey` 允许多个属性，但编辑器按单个 `isIdentifier` 处理，第一版只读取第一个键并在解析结果中给出 warning；把标识属性改为多值属于后续破坏性改动。
- **唯一性由谁保证**：不承诺「推理器会推出 `owl:sameAs`」（本项目未验证 `owlrl` 的 `eq-key` 规则）。主键唯一性目前由写入时重名检查（`protocol.py` 的 `create_entity`）保证；需要图级约束时用 SHACL（`sh:minCount` / 唯一性形状），不要用 `owl:InverseFunctionalProperty` 加在数据属性上——那会把本体拖入 OWL-Full（G1 闸门判为「主键陷阱」）。
- **两套主键的分工**：编辑器里的标识属性声明的是语义主键；`POST /api/domains/current/entities` 的个体 IRI 仍由领域包 `ENTITY_SCHEMA.id_field` 决定。两者是不同层级的契约，后端只在领域加载时做一致性检查（不一致给 warning，不阻断），不从 `hasKey` 反向生成 `id_field`。

**安全边界**：`/api/ontology/load`（加载自定义本体）是单机演示功能，**无鉴权、无输入隔离——请勿将服务直接暴露公网**；如需公网部署请自行加鉴权与导入校验。

## 3.2 MCP Server（智能体接入）

把本体推理封装为标准 MCP Server，智能体（豆包等）一行配置接入。

### 启动

```bash
# 方式一：Docker（与 API 同栈）
docker compose up -d mcp

# 方式二：手动
.venv/bin/python mcp/mcp_server.py --domain agent_task --port 9000    # streamable-http
.venv/bin/python mcp/mcp_server.py --domain imported --port 9000      # 当前导入的本体
.venv/bin/python mcp/mcp_server.py --transport stdio                  # stdio（本地 Client / Claude Desktop）
# 跨主机名访问：追加 Host / Origin 白名单（默认只放行 127.0.0.1:* / localhost:* / [::1]:*）
.venv/bin/python mcp/mcp_server.py --allowed-hosts "host.docker.internal:*" --allowed-hosts "192.168.1.10:*"
.venv/bin/python mcp/mcp_server.py --allowed-origins "https://mcp.example.com:*"
# --watch 参数可开启文件监听热重载
```

> **HTTP 传输安全白名单（#718）**：三端点显式启用 DNS rebinding 防护，Host 白名单默认 `127.0.0.1:*` / `localhost:*` / `[::1]:*`、Origin 默认 `http://127.0.0.1:*` / `http://localhost:*` / `http://[::1]:*`，与 `--host` 解耦（`--host 0.0.0.0` 也校验，非回环绑定不再静默关闭防护）。`--allowed-hosts` / `--allowed-origins` 可重复或逗号分隔，追加在默认项之后（不替换默认值）；host 不得含协议头或路径，origin 必须以 `http://` / `https://` 开头，非法值退出码 2。精确匹配或 `主机:*` 任意端口；裸主机只匹配无端口 Host 头。启动日志打印实际生效的 Host 白名单。握手前 421 = Host 不在白名单（追加 `--allowed-hosts`，如容器内用 `host.docker.internal:*`）；带 Origin 的请求 403 = Origin 不在白名单（追加 `--allowed-origins`）；反向代理需保留 Host 或把代理后的 Host 加入白名单。不提供 `*` 全放行；stdio 不受影响。

> **删除导入工作区后的 MCP 跟随（#424）**：删除当前导入工作区时，API 会先切回默认领域并通知 MCP；响应带 `mcp_synced` / `mcp_error`，失败时删除仍成功，界面会在成功提示里补一行未同步告警。以 `--domain W` **固定启动**的 stdio / HTTP MCP 不会跟随自动切换，删除后需要重启 MCP，或改用不带 `--domain` 的动态加载方式。
>
> **重启时的降级（#438）**：`--domain imported` 启动时若没有可用的导入态本体（例如当前工作区已被删除），不再 `exit 2`，而是回退到配置的默认领域继续服务，并在 `/control/status` 标 `degraded=true` + `degraded_reason`；页面顶部显示「MCP 降级运行」。上传 / 激活新的导入本体后可用 `/control/switch-domain` 切回 `imported`，降级标记随成功切换清除。
>
> **换域不丢框架工具（#436）**：工具按「领域工具 / 框架通用工具 / 框架级扩展工具（建议 / 资料 / 抽取 / 能力卡工具）」三类生命周期管理。`/control/switch-domain` 只重挂对应注册器，8 个建议工具、3 个 `materials_*` 工具、2 个抽取工具与 1 个能力卡工具不会在换域后静默消失；`/control/status` 同时给出 `domain_tools` / `generic_tools` / `extra_tools` 计数。

### 接入豆包（连接器）

1. 豆包电脑版 → 侧边栏「技能 / 连接器」→ 右上角「添加」→「新建自定义连接器」；
2. 传输类型选 **HTTP**，MCP 服务器 URL 填 `http://127.0.0.1:9000/mcp/ontology`（本体推理）或 `http://127.0.0.1:9000/mcp/cq`（CQ 集管理）或 `http://127.0.0.1:9000/mcp/project`（建域项目管理，调用时传项目级 `AGENT_TOKEN`）；旧地址 `/mcp` 仍指向本体推理；
3. 保存后即可在对话中直接调用本体推理工具。

### 工具清单（同进程三端点）

| 端点 | 工具数 | 组成 |
|---|---|---|
| `/mcp/ontology` | 40（agent_task） | 领域业务 10 + 引擎通用 16 + 建议 8 + 资料 3 + 抽取 2 + 能力卡 1；导入本体时为 30（无领域包，保留通用 + 建议 + 资料 + 抽取 + 能力卡） |
| `/mcp/cq` | 18 | CQ 集管理 / 训练决策 / 现场 / 时间线 / 定位 / 质检 / 出题 / TBox 校验 / 回归 / 审计（不依赖领域包） |
| `/mcp/project` | 14（项目管理 14） | 项目协作 5 + 只读 7 + release 包体下载 1 + authoring 契约 1；全部按项目级 `AGENT_TOKEN` 鉴权，不提供 install / delete；`/mcp/ontology` 不再挂这些工具（#702） |
| `/mcp` | 同 `/mcp/ontology` | 旧路径别名，兼容既有客户端 |

**通用工具**（`mcp/mcp_server.py`，与本体无关，任意 `.owl` 可用）：

| 工具 | 说明 |
|---|---|
| `query_sparql(sparql)` | SPARQL 查询：SELECT 返回 `results`，ASK 返回 `askAnswer`；IRI 自动转短名 |
| `individuals(class_name)` | 指定类（含子类）的个体列表 |
| `classes()` | 全部类层次（name/label/parent） |
| `types_of(individual)` | 个体推理后的全部类型 |
| `property_values(subject, property_name)` | 主体-属性取值列表 |
| `infer()` | 重新推理，返回三元组/个体统计 |
| `explain_proof(subject, predicate, object)` | 结构化证明导出：`{mode, rule, axioms, premises, conclusion}`（asserted/derived/unproven），支持属性链/传递/子类/逆属性四类 OWL 规则与 SHACL 规则层产物归因，客体可为短名、IRI 或字面量（如 `true` / `4`） |
| `predefined_queries()` / `run_predefined_query(name, params)` | 受控预定义查询（需语义白名单） |
| `active_facts(property, at?)` | 时序事实查询：validFrom/validTo 半开区间 `[from,to)`，失效进 inactive、非法时间戳进 warnings |
| `guard_status()` | **调用护栏状态**：预算用量/循环阈值/缓存命中/审计尾部；未启用时如实返回 enabled=false（不报错） |
| `pipeline_gate(ttl, abox?, gates?)` | **管线质量门禁**：建模草稿按 G1–G4 fail-fast 过闸，返回逐闸 `{status, evidence, remediation}` 与 `{overall, failed_at, next}` |
| `run_rules(max_iterations?, dry_run?, rules?)` | **SHACL 规则执行**：执行领域包 rules/*.ttl 规则（W3C 标准、pyshacl 原生），CONSTRUCT 产出派生三元组 |
| `list_rules(rules?)` | **SHACL 规则清单**：列出规则 id/类型/语义标注（只解析不执行） |
| `merge_check(rdf_content, format?)` | **合并冲突预检**：外部本体与当前领域**原始声明图**（raw，不含推理物化）做同义异定义/名称冲突/公理矛盾三类扫描，分级返回处置建议 |
| `mcp_status()` | **MCP 自省**：当前领域 / 来源（installed / imported）/ 系统版本与本体版本（与 `/api/health` 同源）/ 已注册领域与通用工具数 / 载入时间 / 可切换领域 |

**领域工具**（`domains/agent_task/mcp.py`，绑定默认领域包，语义配置化）：

| 工具 | 说明 |
|---|---|
| `capability_match(task)` | 能力匹配（R1/R2），附推导链 |
| `orchestrate(task)` | 任务编排（R3）：拆解依赖链 + 拓扑排序 + 逐环节匹配 |
| `assign(task, agent, persist?)` | 任务分配 + R4 合规冲突检测 |
| `classify(name, capabilities, constraints, risk_level, persist?)` | 新增任务个体并自动分类 |
| `consistency()` | 全量一致性 / 合规冲突检查 |
| `explain()` | 最近一次查询的推导链（"为什么"） |
| `ontology()` | 本体结构（类/个体/边，图谱渲染） |
| `status()` | 本体状态（基线哈希/脏标记，与 API 一致性校验） |
| `entities()` | 实体短名清单（辅助选参） |
| `validate_shapes()` | SHACL 数据体检：按领域包 `shapes/*.ttl` 返回 {conforms, summary, violations}；**只校验断言图（`engine.raw`）、不含推理闭包**——属性链/规则层推导的 `can_execute` 不参与，要审推理产物须显式对物化图执行 |

> CQ 出题 / 质检 / TBox 建模工具已从领域包移到框架级 `/mcp/cq`（#171/#172）；`validate_shapes` 因依赖领域 `shapes/*.ttl` 仍留在本端点。

**建议工具**（`/mcp/ontology`，框架级，任意本体可用；`ontology_advice_submit` 是创建建议的唯一入口）：

| 工具 | 说明 |
|---|---|
| `ontology_advice_context()` | 建议上下文：体检三数 + 分型 / 改进要求 / 提示词 / 可引用 IRI / 素材区块（空时为「暂无素材」）/ 待审编号与待办请求；纯只读 |
| `ontology_advice_shape()` | 编辑模型字段形状：每段允许的键、必填、示例 |
| `ontology_advice_validate(diff, source?, source_doc?)` | 只校验不落库，返回 diff / source 逐条错误；`source_doc = mat_0001` 可引用资料 |
| `ontology_advice_submit(title, category, diff, source?, source_doc?, why?, expected?, risk?, note?, request_id?, actor?)` | 提交待审草稿（pending + draft），不碰活图；引用资料后把建议编号回写到资料 `referenced_by` |
| `ontology_advice_resume(since?)` | 处置回执：处置事件 + 新增改进要求（只读） |
| `ontology_advice_list(review?, status?, category?, request_status?)` | 建议列表与计数（只读） |
| `advice_round_open(note?, baseline?, snapshot_ref?, round_id?)` | 开一轮图谱改进（`round_opened`） |
| `advice_round_close(round_id, outcome?, note?, actor?)` | 收一轮图谱改进（先落判据，再写 `round_closed`） |

**资料工具**（`/mcp/ontology`，框架级只读；响应一律带 `domain` 与 `epoch`）：

| 工具 | 说明 |
|---|---|
| `materials_list(format?, track?, tag?, status?)` | 列出当前领域资料台账；可按格式 / 处理轨 / 标签 / 转换状态过滤 |
| `materials_read(file_id, format?)` | 读资料正文：convert 轨默认返回 Markdown 产物（`format=raw` 读原件），inline 轨逐字返回原始文本 |
| `materials_search(q?, limit?, format?, track?)` | 关键词级检索编号 / 文件名 / 标签 / 正文，返回命中片段与命中位置 |

> 上传 / 删除 / 改标签 / 重转只在人工工作台或 CLI（`ontologyctl materials`）操作，MCP 不提供写工具；领域切换后旧 `epoch` 的写请求返回 409 与当前领域名。

**抽取工具**（`/mcp/ontology`，框架级；提示词 / 评分只读组装，草稿写在工作区）：

| 工具 | 说明 |
|---|---|
| `ontology_extract(material_ids?, category?, actor?)` | 只读组装包：返回 `{prompt, materials, schema}` 与 `domain` / `epoch`，附带只读评分配置；不调模型、不落盘 |
| `extraction_save(extracts, actor?)` | 校验七字段骨架、evidence 原文定位与 payload 子 schema 后写 `extraction_drafts.json`；同源重抽将旧 raw 标 `superseded`、保留 reviewed / adopted；尾部调 `score_batch` 写入五维评分与三级标签，并记 `extraction_saved` / `scored` 事件（透传 actor） |

**能力卡工具**（`/mcp/ontology`，框架级只读，导入态同样可用）：

| 工具 | 说明 |
|---|---|
| `capability_cards(category?)` | 取能力卡文档（静态教学卡）：返回六条能力线的定义 / 输入 / 产物 / 验收口径 / 责任分工 / 入口 / 示例指令 / 最小调用序列，可按 category 过滤（未知能力线返回 `invalid_category`）。无 actor 参数、不留会话调用痕；与 `capability_match`（按智能体能力查询本体里谁可执行任务的匹配工具）不是一回事；与 REST / CLI / Web 同源逐字一致 |

**CQ 工具**（`/mcp/cq`，框架级，任意本体可用；错误统一 `{ok: false, error: {code, message}}`）：

| 工具 | 说明 |
|---|---|
| `cq_set_read(format?, ontology_id?)` | 读当前 CQ 集 + 概览（承诺 / 已定位 / 可答 / 缺口、两档覆盖率）；`format=cq-test` 返回 rdf-construct 兼容 YAML |
| `cq_set_write(suite?, cases?, content?, sources?, actor?, round_id?, ontology_id?)` | 整集覆盖：直接传 suite+cases，或传 `content`（cq_set.json 文本）走校验导入；原子写 + 审计；`round_id` 写进审计行（#446） |
| `cq_case_upsert(case, actor?, round_id?, ontology_id?)` | 单条增改：带 id 且存在则更新，否则自动分配 id 新增；`round_id` 写进审计与 `case_authored` / `case_released` 事件（#455）；传入的 id 不存在时返回 `id_not_found` 提示「已按新增处理」（#464） |
| `cq_case_remove(case_id, actor?, round_id?, ontology_id?)` | 按稳定 id 删除单题；`round_id` 写进审计（#455） |
| `cq_locate(cq, ontology_id?)` | 单题依据定位（只读、不落库）：anchors / coverage / evidence / counts / hint，与 REST `/cq/locate` 一致 |
| `cq_validate(cases, ontology_id?)` | 批量质检（只读、不落库）：题型是否 CQ4OE 四类、锚点是否命中当前本体、是否与现有集/本批重复；返回每条 `{ok, reasons, warnings}` |
| `cq_author(focus?, draft?, ontology_id?)` | 出题 + 质检合一：`draft` 为空返回出题指引（next_step 指向 `cq_validate`）；非空对草稿做确定性质检 |
| `cq_to_schema(cqs, ttl?, ontology_id?)` | TBox 指引 + 校验合一：`ttl` 为空返回生成指令；非空做 L1–L5 校验 |
| `cq_regression(want?, actor?, round_id?, ontology_id?)` | 当前内存引擎跑回归；`want=json / junit / cq-test`；`actor` 同值写进 run / `regression_run` 事件 / `cq_evaluated_real` 指标（#448），`round_id` 同时写进 run 与事件（#446） |
| `cq_audit(limit?, offset?, case_id?, ontology_id?)` | CQ 变更审计（时间倒序） |
| `cq_coverage(ontology_id?)` | 题干提及覆盖（只读）：哪些类/属性被 CQ 题干提到、哪些从未提到；字面口径，不代表解答依赖 |
| `cq_action_complete(action_id, status?, note?, actor?, ontology_id?)` | 标记决策回写的机器行动完成；完成后从 `cq_resume.next_actions` 消失 |
| `cq_decision(action, ..., actor?, round_id?)` | **唯一决策入口**：`ask` 提问 / `feedback` 反馈 / `withdraw` 自答撤问；`round_id` 给决策族事件贴轮次（#451）；反馈可带选项（可选）、选填说明（写入 `feedback_text`）与授权确认；第一步只记录回答，不改题目状态，处置走 REST 处置端点。结论字段（adopt / reject / defer）仅保留历史兼容 |
| `cq_agenda(limit?, ontology_id?)` | 决策议程：从 CQ 集现场推导未锚定 / 质检 / 回归失败 / 覆盖缺口 / 冗余，业务话给背景、选项、推荐与理由；只读，前端经 `cq_resume` 消费 |
| `cq_resume(depth?, since?, kinds?, limit?)` | 训练现场：摘要 / 上次回归 / 待决（含议程）/ 待跟进 / 机器行动 `next_actions` / 熔断 / 迭代 / 意图标记 + `context_gaps`（G1–G7）+ `next_suggested` |
| `cq_timeline(since?, kinds?, limit?, round_id?)` | 训练事件 + 审计 + 回归历史 + 迭代档案四源聚合，只读；`round_id` 对四源按轮过滤（`__unassigned__` 查未归属条目） |
| `cq_training_write(event, content?, evidence?, actor?)` | 观测 / 证据族留痕；大体积证据落 `evidence/<id>.json`，事件只存引用；整集入库可用 `case_suite_authored(suite, summary?, round_id?)` 做套件级留痕（#463）；决策事件请走 `cq_decision` |
| `cq_iteration_write(business_translation, ..., actor?, round_id?)` | 迭代档案 + 业务话翻译 / 闸门快照 / TTL，连带记 `iteration_*` 事件；`round_id` 同时写进档案与事件（#446） |

`ontology_id` 缺省取当前本体身份（预置领域名 / 导入工作区 uuid，与 REST 一致）；显式覆盖只接受当前身份或已存在工作区。`actor` 是调用方自报的角色（如 `guanjia` / `chutiguan` / `lianluoguan`），只校验格式、不做白名单，不传回落 `mcp`；MCP 语义类固定为 `agent`，不开放 `actor_type`。CQ 字段规格、题型 / 状态 / 判分枚举与旧格式迁移见 [09 CQ 集管理](09-CQ集管理.md)。

**项目管理工具**（`/mcp/project`，全部需项目级 `AGENT_TOKEN`；`token` 参数或环境变量 `ONTOLOGY_AGENT_TOKEN` / `AGENT_TOKEN`，不能跨项目，不接受 ADMIN_TOKEN 代执行；错误统一 `{ok: false, error: {code, message}}`，返回脱敏宿主路径；stdio 单通道下与 CQ 工具一并注册进本体 server）：

| 工具 | 说明 |
|---|---|
| `domain_project_context(token?)` | 取绑定项目上下文（brief / brief_locks / 任务包 / 契约摘要）；只读 |
| `domain_project_brief_update(updates_json 或字段参数, material_ids?, token?)` | 回填 7 项说明字段（goal 不参与）；按 `brief_locks` 过滤锁定项，返回 `applied` / `skipped`（#708） |
| `domain_project_artifact_submit(package_base64, idempotency_key, filename?, token?, evidence_json?)` | 提交领域包产物 zip（必须带幂等键；重复键返回同一 artifact）；不安装 / 发布 |
| `domain_project_validate(artifact_seq?, token?)` | 对绑定项目当前 / 指定产物跑契约校验，返回 installable / fix 与 fixes |
| `domain_project_status(token?)` | 查看绑定项目当前阶段、产物、校验、审核、release 与最近时间线；只读 |
| `domain_project_materials(token?)` | 列出绑定项目资料快照清单（与 `GET /api/domain-projects/{id}/materials` 同源，返回 `material_id`） |
| `domain_project_material_read(material_id, format?, token?)` | 读取绑定项目资料正文（与 `GET .../materials/{id}/content` 同源；`format=raw` 取原件） |
| `domain_project_validation(artifact_seq?, token?)` | 读取当前 / 指定 artifact_seq 的校验报告（与 `GET .../validation` 同源，不重新触发校验） |
| `domain_project_reviews(token?)` | 读取人工审核意见（与 `GET .../reviews` 同源） |
| `domain_project_timeline(token?)` | 读取完整项目时间线（与 `GET .../timeline` 同源；不受 context 前 20 条限制） |
| `domain_project_releases(token?)` | 读取 release 列表与内容身份（与 `GET .../releases` 同源） |
| `domain_project_release_download(version, token?, meta_only?)` | 下载绑定项目指定 release 的包体（base64；`meta_only=true` 只取元信息；超 16MB 提示改用 REST 流式端点）；只读，仅下载本 token 绑定项目的 release（#728） |
| `domain_project_team(token?)` | 读取团队视图与角色绑定（与 `GET .../team` 同源，AGENT 只读口径） |
| `domain_authoring_contract(token?)` | 合并返回开发契约 / 最小模板 / 兼容矩阵（与 `/api/authoring/contract`、`templates`、`compat` 三读面同源；不绑定项目、需有效 AGENT_TOKEN；无写工具） |

> 创建项目、签发 token、人工审核、发布 / 安装 / 激活 / 删除等领域包中心写动作仍由人在界面完成，`AGENT_TOKEN` 一律 403 并写 `auth.denied` 审计；`/mcp/project` 不提供 `domain_install` / `domain_delete`。

**训练固化与 release 下载（#727 / #728）**：`POST /api/domain-projects/{id}/artifacts/training-export` 仅 ADMIN 可用，从训练后的源码（linked 来源；其余回退运行副本并标 `fallback_runtime`）生成 `content_origin=training_export` 的产物（存在同包名 pending fixation 候选返回 409 `PENDING_CANDIDATES`，契约校验失败 400 `VALIDATION_FAILED` 且不落 artifacts），仍需人工审核通过后才能创建 release；`GET /api/domain-projects/{id}/releases/{version}/package` 供绑定的 `AGENT_TOKEN` / ADMIN 只读流式下载（跨项目 403、不存在 404、撤回 410、弃用放行，写 `release.downloaded` 审计）；`content_origin` 区分 `agent_dev`（默认，旧数据读侧视为 `agent_dev`）与 `training_export`，版本行与产物行显示对应徽标；前端下载与生成入口仅本机 ADMIN 可见，后端权限矩阵仍为准。

**握手说明 `instructions` 与标准调用顺序（#716）**：三个 MCP server 在 `initialize` 握手中通过 `instructions` 返回服务级静态说明（不含项目名、项目 id、凭证明文与写死的主机端口）。`/mcp/project` 明确「只作用于 `AGENT_TOKEN` 绑定的那一个领域包项目，不是对话个人助手，不需要设置身份或记忆」，给出凭证传法（调用工具时把用户提供的项目 `AGENT_TOKEN` 传入 `token` 参数；服务端同机已设置 `ONTOLOGY_AGENT_TOKEN` 时可省略），以及标准顺序：① 先调 `domain_project_context` 读取项目目标、资料、任务包、锁定项与已有反馈；② 补全目标时先读资料再调 `domain_project_brief_update`（锁定项会被跳过）；③ 把包根打成 zip，用 `domain_project_artifact_submit`（必须带 `idempotency_key`）提交，再用 `domain_project_validate` 查看校验结果与 `fixes`；④ 用只读工具查资料、校验报告、审核意见、时间线、发布记录、团队与开发契约。安装、激活、审核、发布仍由人在 Web 端决定。`/mcp/ontology` 与 `/mcp/cq` 也各有简短服务说明；stdio 单通道会在本体说明后追加「当前为 stdio 单通道，同时注册 cq_ 与 domain_project_ 工具」。客户端不展示 `instructions` 时，以工具描述、`domain_project_context` 与任务包内容为准。

**受控语义接口**：配置领域包 `access_policy.json` 语义白名单后，MCP 只暴露允许的类/谓词（含子类继承），白名单外查询被拒并返回诚实提示；策略激活时 `query_sparql` 禁用。

**Agent 调用护栏（tool_guard）**：为通用工具注册管道统一加装四道防线（默认关闭，`guard_config.json` 置 `enabled: true` 启用）：

| 防线 | 行为 |
|---|---|
| 预算熔断 | 单会话工具调用超 `session_budget` 返回结构化提示（不崩、不静默），缓存命中不消耗预算 |
| 循环拦截 | 同工具同参数连续达 `loop_threshold` 次 → `loop_detected` 拦截并提示换路 |
| 缓存复用 | 同参数 TTL-Call 内直接返回（`_guard.cached=true`），时敏查询可关 cache |
| 审计留痕 | 环形缓冲保留最近 `audit_tail` 条，`guard_status` 在线可查——"每次调用有账可查" |

**管线质量门禁（pipeline_gate）**：把建模草稿（Turtle）按四道闸门 fail-fast 过闸——**G1 DL 格式**（防 OWL-Full/数据属性主键陷阱）→ **G2 一致性**（owlrl 物化+矛盾检查，HermiT 可选增强）→ **G3 物化冒烟**（领域 `gates_smoke.json` 断言集）→ **G4 SHACL**（`包内 shapes/<domain>.ttl`）。遇 fail 即停（后续闸门标 `not_run`），`failed_at` 定位卡闸位置，每闸输出 `{status, evidence, remediation}`；`gates` 参数支持单闸调试。实测默认本体：四闸全过（`overall=pass, next=S4`）；加违规个体 `demo:t_bad_task a demo:SimpleTask` 后 G4 fail（violations 定位 `t_bad_task`、`path=requires_capability`）。
