---
name: capability-query
description: 领域能力查询与调用：能力匹配、任务编排、一致性检查、推导链解释、SPARQL 查询。用户要求"查谁能做某任务/检查冲突/解释为什么/跑 SPARQL"时使用。含三通道选择、SPARQL 边界与 generic 模式自救。
---

# capability-query · 调能力：三通道选择与边界

## 1. 何时用我

用户要查本体结论：谁能做这个任务、任务怎么编排、有没有冲突、为什么是这个结论、跑一条 SPARQL。「对话/理解归智能体，推理结论归本体（确定性、可解释）」。

## 2. 前置自检

- 服务在跑（quickstart 断言链）；
- 确认当前模式：`curl -s http://127.0.0.1:8000/api/domains`——**domain 模式**领域推理可用；**generic 模式**（此前加载过自定义本体）领域能力端点返回 400；
- 选通道：已接 MCP 连接器 → **MCP 工具**（首选，schema 即文档）；服务在跑 → REST curl；没服务 → CLI `--local`（内嵌引擎，零依赖兜底）。

## 3. 标准作业流

### 3.1 常用五连（domain 模式）

```bash
# 能力匹配（R1/R2，纯读）：谁能做 t_login_dev？
curl -s -X POST http://127.0.0.1:8000/api/domains/current/capabilities/query -H "Content-Type: application/json" \
  -d '{"kind":"capability_match","params":{"task":"t_login_dev"}}'

# 任务编排（R3 依赖传递 + 逐环节匹配，纯读）
curl -s -X POST http://127.0.0.1:8000/api/domains/current/capabilities/query -H "Content-Type: application/json" \
  -d '{"kind":"orchestrate","params":{"task":"t_feature"}}'

# 分配（R4 合规冲突检测；写操作，改图）
curl -s -X POST http://127.0.0.1:8000/api/domains/current/capabilities/apply -H "Content-Type: application/json" \
  -d '{"kind":"assign","params":{"task":"t_compliance_dev","agent":"junior_dev"}}'

# 一致性 / 合规冲突检查
curl -s -X POST http://127.0.0.1:8000/api/domains/current/consistency -H "Content-Type: application/json" -d '{}'

# 最近一次推理的推导链（事实 → 规则 → 结论）
curl -s -X POST http://127.0.0.1:8000/api/domains/current/explain -H "Content-Type: application/json" -d '{}'
```

MCP 侧对应 `capability_match` / `orchestrate` / `assign` / `consistency` / `explain` / `explain_proof`（机读证明：结论→规则→前提结构化导出）。**`/api/domains/current/explain` 只对最近一次查询有效**，先查询再 explain；查询响应本身已带 `derivation`，可直接取用。

### 3.2 SPARQL 查询（任意模式）

```bash
curl -s -X POST http://127.0.0.1:8000/api/query -H "Content-Type: application/json" \
  -d '{"sparql":"SELECT ?i WHERE { ?i a <http://ontology.localhost/agent-task#Agent> }"}'

# 属性路径传递闭包（依赖链；t_login_test 的全部传递依赖 = t_login_review / t_login_dev / t_req）
# SELECT ?down WHERE { <http://ontology.localhost/agent-task#t_login_test> <http://ontology.localhost/agent-task#depends_on>+ ?down }
```

**SPARQL 支持边界（判定 Bug 还是边界，先看这张表）**：

| 能力 | 支持 |
|---|---|
| SELECT 基本语法 / FILTER / OPTIONAL / UNION / ORDER BY / 聚合 / 子查询 / BIND / VALUES | ✅ |
| 属性路径（`+` `*` `/` `^`） | ✅ |
| UPDATE（INSERT / DELETE） | ❌ 解析即拒——**写路径必须「先校验后留痕」**，更新走 `/api/domains/current/entities`、领域自有能力（`APPLY_HANDLERS`）、MCP `assign` 等带事务与变更记录的任务接口 |
| SERVICE（联邦查询） | ❌ 不作为产品能力承诺 |
| ASK / CONSTRUCT / DESCRIBE | ❌ 仅 SELECT |

查询超时两段式（`first` 首批就绪时限 / `total` 整体上限，对齐 Jena ARQ 形态）：经环境变量 `ONTOLOGY_SPARQL_FIRST_RESULT_TIMEOUT_MS` / `ONTOLOGY_SPARQL_TOTAL_TIMEOUT_MS` 配置，**未设=不启用**；触发仅放弃该查询不挂后续，MCP 返回结构化错误 `{error: query_timeout, kind: first|total, limit_ms, hint}`（REST 侧 408）。

### 3.3 通用查询（与本体定义无关）

`/api/individuals`（类个体，含子类）· `/api/classes`（类层次）· `/api/types`（个体推理后类型）· `/api/property`（主体-属性取值）· `/api/infer`（重推理统计）。MCP 同名工具 + `predefined_queries` / `run_predefined_query`（内置查询）。

### 3.4 实体写入（严格走任务接口）

```bash
curl -s http://127.0.0.1:8000/api/domains/current/entities/schema     # 先看领域声明的字段形状
curl -s -X POST http://127.0.0.1:8000/api/domains/current/entities \
  -H "Content-Type: application/json" -d '{"payload": {...按 schema...}}'
```

未知字段/缺必填/类型不符 → 400（不是 500）；`persist: true` 才落盘。多实体批量写入请在领域包里注册自己的 `APPLY_HANDLERS`（事务边界由领域掌握）。

### 3.5 CLI 兜底与能力发现

```bash
.venv/bin/python scripts/query.py capabilities --local      # 当前领域能做什么（本地 slots=null）
.venv/bin/python scripts/query.py schema --local            # 新建实体该填哪些字段
.venv/bin/python scripts/query.py call --kind capability_match --params '{"task":"t_login_dev"}' --local
.venv/bin/python scripts/query.py capability_match --task t_login_dev --local   # 旧子命令（薄封装）
.venv/bin/python scripts/query.py classes --local
.venv/bin/python scripts/query.py query-sparql --sparql "SELECT * WHERE { ?s ?p ?o }" --local
```

**换领域先看能力**：`capabilities` 返回 `query_kinds` / `apply_kinds` / 槽位状态，`schema`
返回实体字段（字段 / 类型 / 必填 / `creatable`）；`call --kind <k> --params '<json>'` 是通用入口，
变更能力加 `--apply`（会改图，`--persist` 才落盘）。`--domain` 需写在子命令之前。
本地模式拿不到槽位说明与状态，`slots` 为 `null`——**拿不到就明说，不假装等价**。

**失败可判定**：默认先走 HTTP，**只有连不上**才回退本地；服务端 4xx/5xx 不回退，
失败写 stdout 一个 JSON：`{"ok":false,"error_code":…,"error":…,"fix":…}`。成功结果恒带
`domain` 与 `channel`（`http` / `local`），调用方可自证这次答案属于谁、从哪条通道来。
常用错误码：`ENV_UNREACHABLE`（退 3，`fix` 是 `make run`）、`UNSUPPORTED_KIND`
（退 5，当前领域没这个能力）、`DOMAIN_NOT_FOUND`（退 5）、`HTTP_REJECTED`（服务端拒绝，
`error` 里是 detail 原文）。

退出码：0 成功 / 1 判定失败 / 2 不可判定 / 3 环境不可达 / 4 就绪不一致 / 5 调用方错误。
默认输出单行 JSON，人工阅读加 `--pretty`。

## 4. 常见坑与自救

| 症状 | 原因与自救 |
|---|---|
| 领域端点 400「通用模式」 | 之前 load 过自定义本体：`POST /api/ontology/reload` 回默认领域；或在通用模式下只用通用查询面 |
| `explain` 说没有可解释的推理 | explain 只对最近一次查询有效：先调 capabilities/query 再 explain |
| SPARQL 报 UPDATE 不支持 | 是边界不是 Bug：写数据走 §3.4 任务接口（带校验与留痕） |
| 个体的中文短名查不到 | SPARQL 里用 IRI 或完整 URIRef；短名↔IRI 的便利转换只发生在 REST/MCP 封装层 |
| 查询把服务拖住 | 两段式超时未设时不启用：先缩小查询范围/加 LIMIT（超时 hint 同口径）；确认服务仍活：`/api/health`；需长期防护则设上述环境变量后重启服务（工具本身不接受超时参数） |
| CLI 连不上服务 | `query.py` 本地双通道：加 `--local` 直接用内嵌引擎，不需要服务 |
| CLI 子命令不确定 | 先跑 `capabilities` 看当前领域能力；完整清单 `python scripts/query.py -h` |

## 5. 深入阅读

- 仓库 README「推理 API」端点表 + 「SPARQL 支持边界」兼容度声明（每条实测验证）
- `docs/manual/02-推理与查询.md`：查询手册与常用个体短名
- `docs/guide/06-MCP接入智能体.md` / `docs/guide/07-智能体协作实战.md`：MCP 调用与协作模式
- `docs/REASONING.md`：R1–R4 规则设计文档

## 6. 安全与边界

- `capabilities/apply` / `entities` / `import` 是写操作（改引擎状态、可能落盘、有事务与变更记录）：执行前告知用户，失败不重试写操作（先看 400 detail）；`capabilities/query` 是纯读，可安全重试；
- 写操作（`assign`/`classify` 的 `persist: true` 落盘、本体增量导入）带校验与变更记录：不传 persist 只改内存不落盘；persist 语义=重启不丢；执行前告知用户影响面；
- 永远不绕过任务接口直接改图（无 SPARQL UPDATE 是刻意设计：先校验、后留痕）。
