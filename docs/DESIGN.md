# 本体推理服务 · 设计文档

> 目标读者：需要基于本仓库实现并部署**自己的本体推理服务**的开发者。
> 本文档总结本项目的完整设计（架构、模块、约定、部署、扩展），
> 并给出"如何新建一个领域 / 换一个本体 / 加一条推理规则"的实操指南。
>
> 配套文件：`README.md`（快速上手）、`docs/`（截图）、`tests/`（行为基线）。

---

## 1. 设计目标与理念

本服务演示并沉淀了一套 **「本体 × 智能体」协作** 的推理服务骨架，核心设计目标：

1. **确定性与可解释**：推理结论来自本体（OWL）+ 规则，而非大模型猜测；每次查询附带
   「事实 → 规则 → 结论」的中文推导链，可回答"为什么"。
2. **核心层零领域词汇**：引擎（加载 / 推理 / 通用查询）与任何本体解耦，不含
   `Agent`、`Task`、`can_execute` 等业务词汇——换本体、换领域不改核心代码。
3. **领域包自包含**：一个领域 = 本体（.owl）+ 数据（JSON）+ 查询逻辑（适配器），
   放在 `domains/<name>/` 独立目录，运行时动态注册、即插即用。
4. **数据外置、配置可编辑**：领域语义（类角色映射）、推导链文案与展开规则全部是
   独立 JSON 文件，改配置即可改行为，无需动 Python。
5. **多通道出口**：同一套引擎 + 适配器，同时暴露 REST API、MCP Server、命令行 CLI，
   供前端、智能体（豆包连接器）、脚本分别调用。

---

## 2. 总体架构

### 2.1 分层

```
┌─────────────────────────────────────────────────────────────┐
│  消费端：浏览器前端 / 智能体（豆包，经 MCP）/ 脚本（CLI）      │
└───────────────┬──────────────────────────┬──────────────────┘
                │ REST :8000               │ MCP :9000 (streamable-http)
                ▼                          ▼
┌─────────────────────────────────────────────────────────────┐
│  出口层                                                      │
│  api/main.py（FastAPI）       mcp/mcp_server.py（MCP Server）│
└───────────────┬─────────────────────────────────────────────┘
                │ load_domain(name, engine)
                ▼
┌─────────────────────────────────────────────────────────────┐
│  领域层（domains/）—— 唯一认识领域业务的地方                  │
│  registry.py 注册表（动态发现/加载）                          │
│  domains/<name>/：.owl 本体 + config.json 语义 +              │
│                   derivation.json 推导链 + adapter.py 查询逻辑│
└───────────────┬─────────────────────────────────────────────┘
                │ 注入引擎实例 + 语义配置
                ▼
┌─────────────────────────────────────────────────────────────┐
│  通用机制层（reasoner/）—— 零领域词汇                        │
│  engine.py      加载任意 .owl + OWL 2 RL 推理 + 通用查询原语   │
│  semantic.py    语义配置容器 + JSON 加载器                    │
│  derivation.py  推导链声明式规则解释器                        │
└─────────────────────────────────────────────────────────────┘
```

### 2.2 依赖方向

**单向依赖：`domains → reasoner`。** 领域适配器 import 引擎并消费其通用原语；
引擎、语义配置、推导链解释器**从不** import 任何领域包。这是"核心层零领域词汇"的结构保证。

### 2.3 一次查询的数据流（以 capability_match 为例）

1. `get_engine()` 按 `ONTO_PATH` 加载 `.owl`，owlrl 执行 OWL 2 RL 推理（展开属性链、传递闭包）；
2. `load_domain("agent_task", engine)`：注册表 import 领域包 → 模块级加载
   `config.json`（语义）与 `derivation.json`（推导链配置）→ `create_adapter_ctx(ctx)`；
3. `adapter.capability_match(task)`：用引擎原语（`individuals_of` / `objects_of` / 图上三元组判定）
   计算匹配，按业务规则判定 R1/R2；
4. 结果打包为上下文 → `expand(derivations[kind], ctx, templates)` 展开中文推导链；
5. 返回 `{task_label, matches, derivation}`，API / MCP / CLI 透传。

---

## 3. 核心模块

### 3.1 通用引擎 `reasoner/engine.py`

`OntologyEngine`（单例 `get_engine()`，默认加载 `ONTO_PATH` 指向的本体）：

| 能力 | 方法 | 说明 |
|---|---|---|
| 标签 | `label(iri)` | 读本体 `rdfs:label` 中文名；同时接受 **URIRef 与短名**，无 label 回退短名。多语言时按 `pick_label()` 优先级取值（zh 系 > en > 无语言标签，语言标签大小写不敏感），不依赖图插入序（#431）。编辑模型的 `labels` 给出全量语言变体，保存按语言逐条对齐，未改的语言不会被删（#434） |
| 个体 | `individuals_of(class)` / `individuals(class)` | 类（含子类）下全部个体，IRI→短名 |
| 属性取值 | `objects_of(subject, prop)` | 主体-属性 的取值列表（IRI 转短名） |
| 关系对 | `subject_objects(prop)` | 属性全部 (s, o) 对 |
| 类型 | `has_type` / `types_of` | 个体类型判定 / 推理后全部类型 |
| 修改 | `add_type` / `add_triple` / `add_literal` | 新增个体 / 三元组 / 字面值 |
| 重推理 | `reparse()` | 修改图后重新执行推理（新增个体触发分类） |
| 拓扑排序 | `topological_sort(nodes, edges)` | 依赖图排序（编排用） |
| SPARQL | `query_sparql(sparql)` | 任意 SELECT，IRI 自动转短名 |
| 类层次 | `classes()` | `[{name, label, parent}]`（图谱 / 实体枚举用） |
| 推理 | `infer()` | 重跑推理并返回统计 |

**设计要点**：引擎只回答"图里有什么、能推出什么"，不回答"含义是什么"。所有方法入参
都是短名/URIRef，不感知业务语义。

### 3.2 语义配置 `reasoner/semantic.py`

| 类型 | 作用 |
|---|---|
| `SemanticConfig` | 不可变键值容器：属性 / 下标 / `get` / `update()`（返回新实例）；`resolve(key)` 取配置值、未配置返回**键名本身**（"语义名即本体短名"约定） |
| `DomainConfig` | 领域语义配置包（`load_domain_config(config.json)` → `.config`） |
| `DerivationConfig` | 推导链配置包（`load_derivation_config(derivation.json)` → `.templates` / `.derivations`） |
| `load_domain_config` / `load_derivation_config` | JSON 加载器；文件缺失 / 格式错误**直接抛异常**（领域包数据缺失属错误状态，不做静默兜底） |

### 3.3 推导链解释器 `reasoner/derivation.py`

把"查询结果 → 解释步骤序列"的展开规则**声明式化**到 JSON，本模块只负责解释执行：

- **原语**：`step`（生成一条步骤）、`loop`（循环子步骤，var 注入子上下文）、`if`（条件分支）；
- **值引用**：`$a.b.c` 按上下文点路径解析，非 `$` 开头为字面量；
- **模板插值**：`templates[tpl].format(**params)`，`tpl` 也支持 `$path` 动态 key；
- **零领域词汇**：不认识任何查询结果结构，只按规则展开。

```json
{ "loop": "$matches", "var": "m", "steps": [
    {"step": {"kind": "section", "tpl": "candidate", "params": {"i": "$m.i", "agent": "$m.agent_label"}}},
    {"loop": "$m.shared_capability_labels", "var": "cap", "steps": [
      {"step": {"kind": "fact", "tpl": "fact_agent_has_cap", "params": {"agent": "$m.agent_label", "cap": "$cap"}}}
    ]}
]}
```

### 3.4 领域注册表 `domains/registry.py`

- `list_domains()`：扫描 `domains/` 下非 `_` 开头的目录，动态 import，收集 `NAME/DESCRIPTION`；
- `load_domain(name, engine, config=None)`：`importlib` 动态加载并调用 `create_adapter_ctx(ctx)`。

`domains/__init__.py` 只做导出，业务逻辑在 `registry.py`——两级 `__init__.py` 均为纯导出。

### 3.5 通用机制层：事务 / 证明 / 规则

`reasoner/` 除引擎与配置外还有一层「与领域无关的机制」：

| 文件 | 职责 |
|---|---|
| `abox.py` | ABox 事务仓库（实现已迁 `ontology_plugin_sdk.abox`，此处兼容导出）：删除 / 撤回 / 批量导入 / 增量落盘，变更计数交给适配器 |
| `proof.py` | 结构化证明导出：asserted / derived / unproven，供 `/api/ontology/proof` 与 `explain_proof` |
| `rules.py` | SHACL 业务规则层：执行 `rules/*.ttl`（pyshacl CONSTRUCT），激活时按序产出派生三元组 |
| `merge_check.py` | 合并冲突预检：同义异定义 / 名称冲突 / 公理矛盾三类扫描；签名基准是原始声明图（raw），不用推理物化图（#400） |
| `protocol.py` / `plugin.py` | 领域插件契约与门面的兼容导出（实现已在 SDK） |
| `cq_axioms.py` / `cq_locate.py` | CQ 依据定位：题干 → 命中条目 → 图内公理 / Turtle 原文 |

### 3.6 CQ 子系统 `cq/`

CQ 集（能力问题集）是「本体到底能不能回答业务问题」的可执行清单，与图表页、领域页平级。
`cq/` 是框架级实现，**不依赖任何领域包**（`--domain imported` 下同样可用）。

| 文件 | 职责 |
|---|---|
| `cq_store.py` | **题目定义的权威存储**：原子写 `cq_set.json` + 追加审计 `cq_set.audit.jsonl`；按 `ontology_id` 隔离 |
| `constants.py` / `assertion_namespace.py` | 题型 / 状态受控词表；建题期的断言命名空间预检（写入前拦住必然不可答的题） |
| `lifecycle.py` / `graduation.py` | 生命周期读时投影；毕业判定的单一事实源（运营态启用 + 五项质量条件全过） |
| `disposition.py` | 处置动作：人的业务动作 → 审核态 + 运营态的唯一写入路径 |
| `cq_runner.py` | LLM-free 回归执行器：只跑 `regression.query` 的 SPARQL ASK / SELECT，确定性、可复现 |
| `training_service.py` / `training_state.py` / `training_log.py` | 训练现场、决策入口、四源时间线；`training_log.jsonl` 只追加，状态全部读时投影 |
| `agenda.py` | 决策议程：把当前题集状态翻译成「现在要决什么」 |
| `metrics.py` / `coverage.py` / `guardrails.py` | 协同 / 质量指标、题干提及覆盖、护栏门禁（无数据源时如实标 `available=false`） |
| `prompts_store.py` / `requirements.py` | 出题配置与人沉淀的出题要求，与 `cq_set.json` 共址于工作区 |
| `__init__.py` | 纯导出 |

数据流：

```text
写入（REST / MCP）──► 审核门控（按写入 diff 判定，seed / import 显式豁免）
                              │
                              ▼
                    cq_store（原子写 + 审计 jsonl）
                              │
        ┌─────────────┬───────┴────────┬──────────────┐
        ▼             ▼                ▼              ▼
   lifecycle      metrics /         training_log   cq_runner
  （状态 / 毕业）  coverage        （事件流 / 时间线） （回归）
```

三条只有架构层才讲得清的边界：

1. **隔离粒度是 `ontology_id`**：预置领域用领域名，导入的本体用工作区 id，与 `data/workspaces/<id>/` 一一对应；
2. **共享同一份引擎图**：回归跑的是当前内存引擎（与 REST / MCP 同一个 `get_engine()`、同一份 `cq_store`），不吃过期图；
3. **不依赖领域包**：`/mcp/cq` 与 `/api/domains/current/cq/*` 在导入裸 OWL 时仍可用；写路径一律先过审核门控。

字段规格、页面用法与状态机不在这里重复，见 [09 CQ 集管理](manual/09-CQ集管理.md) 与 [10 CQ 状态与毕业](manual/10-CQ状态与毕业.md)。

### 3.7 本体改进建议 `advice/`

「本体改进建议」回答的是「这份本体下一步该改什么、这条改动能不能落地」：智能体读上下文后提交**一条具体 diff**，
人审核后决定采纳并写盘 / 退回重写 / 拒绝 / 暂缓。`advice/` 与 `cq/` 同层级，是**框架级、领域无关**的实现，
`--domain imported`（导入裸 OWL）下同样可用。

| 文件 | 职责 |
|---|---|
| `store.py` | **建议资产的权威存储**：原子写 `ontology_proposals.json` + 事件流；按 `ontology_id` 隔离，与本体共址 |
| `diff.py` | **补丁形状**：`SHAPE` / `_REQUIRED` 定义允许段与字段，16 个实测 / 状态键拒收，`source` 必填且 IRI 可核验，`merge()` 把 diff 合到编辑模型 |
| `preflight.py` | 落地前预检：复用 `reasoner.pipeline_gate` 的 G1–G4、`reasoner.merge_check` 的三类扫描，并在**图副本**上预演 owlrl；缺资产如实标 `skipped`，并只拦本次 diff 新增的失败 |
| `disposition.py` | 四动作封闭枚举（`approve_apply` / `revise` / `reject` / `defer`）+ 六种合法迁移 + 「非 applied 必有动作」的防死锁 |
| `requirements.py` | 改进要求：审核意见 / 处置反馈 / 手写三源沉淀，按 `(source, source_id)` 去重并支持删除抑制 |
| `prompts_store.py` | 建议生成提示词：框架默认 → 领域包 → 工作区三层深合并；写操作只碰工作区，`reset()` 回落 |
| `context.py` | 只读上下文（体检三数 / 要求 / 提示词 / 可引用 IRI / 待审）与 `resume()` 处置回执 |
| `default_prompts.json` | 出厂提示词配置 |
| `__init__.py` | 纯导出 |

数据流：

```text
智能体（MCP）                                   人（页面 / REST）
  context ─► shape ─► validate ─► submit ──► pending + draft
                                                  │
                                    preflight ◄───┤（G1–G4 + 冲突扫描 + 副本预演）
                                                  │
                              disposition ◄───────┘
                                   │
              ┌────────────────────┼────────────────────┬──────────┐
              ▼                    ▼                    ▼          ▼
        approve_apply          revise               reject      defer
      预检 → merge → save    revision+1         rejected    只记事件
      （备份 / 重建）         + 改进要求          + 改进要求   （状态不变）
```

五条只有架构层讲得清的边界：

1. **写路径单向**：创建建议只经 MCP（`ontology_advice_submit`），REST 没有 `POST /advice`——REST 只负责读、预检、处置。人不会在面板里手写 diff；要直接改本体请用「在线编辑」。
2. **资产按 `ontology_id` 隔离**：预置领域用领域名，导入本体用工作区 id，与 CQ 题库同根（`data/workspaces/<id>/`）；因此同样不在 `scripts/backup.sh` 的覆盖范围内。
3. **预检复用框架机制**：G1–G4 接 `reasoner/pipeline_gate.py`，冲突扫描接 `reasoner/merge_check.py`；预演必须在新 `Graph` 副本上跑，不能像 `infer()` 那样 `expand(self.g)` 改活图。
4. **「不冒充通过」是设计口径**：四道闸门都真跑；缺资产 / 导入态返回 `skipped`（不算通过），关掉的闸门标 `closed`。预检还拿当前断言图做基线，只拦本次 **新增** 的失败，存量问题列在 `baseline.already_failing`。
5. **补丁形状由 `advice/diff.py` 定义**：`_REQUIRED` 规定四类实体的必备字段，16 个禁用键把 `gates` / `preflight` / `business_inferred` 这类实测字段挡在提交之外——这是接口层约束，不是文档约定。

页面用法、资产上限、状态机与与 CQ 审核的区别见 [11 本体改进建议](manual/11-本体改进建议.md)。

### 3.8 资料管理 `materials/`（#622）

「资料管理」把制度文档 / 表格 / 导出文件变成智能体可检索、可引用、可写进建议依据的素材台账。
与 `advice/`、`cq/` 同层级，是**框架级、领域无关**的实现；数据落在当前领域包的 **`materials/` 运行态资产目录**：

```text
domains/<name>/materials/          # 运行态资产（PACKAGE_RUNTIME_ASSET_DIRS，独立于 PACKAGE_DERIVED_DIRS）
├── registry.json                  # 台账（file_id / sha256 / format / track / convert_status / tags / referenced_by）
├── raw/                           # 上传原件（按 file_id 保存）
├── md/                            # convert 轨 Markdown 产物
└── derived/                       # 转换中间产物
```

- **双轨**：convert 轨（docx / html / xlsx / csv / pdf）转 Markdown（mammoth / markdownify / BeautifulSoup / openpyxl / pypdfium2，可配置降级 pypdf），失败标 `failed` 并记录失败环节；inline 轨（txt / md / sql / json）原文直读、逐字一致。格式识别结合扩展名与 magic bytes；白名单外 `INVALID_ARGUMENT`；转换失败不拖垮其他资料。
- **幂等**：上传按 sha256 命中已有台账条目返回 `duplicate: true`，不重复入库。
- **只写人工**：上传 / 删除 / 改标签 / 重转只在工作台、CLI（`ontologyctl materials`，第 14 组）与 REST 人工路径；MCP 只读三工具 `materials_list` / `materials_read` / `materials_search`。
- **领域快照与 epoch**：所有响应带 `domain` / `epoch`；写操作必须携带当前 epoch（不一致返回 409 `EPOCH_MISMATCH`）。REST 通过请求级快照 ContextVar 解析当前领域包根目录。
- **生命周期协同**：`package_content_hash` 排除 `materials/`；`install --force` 在备份之前迁移旧 `materials/`（staging 已有则不迁移）并校验台账完整性，失败中止且旧 target 不动；`domain uninstall` 先整体备份并返回 `materials_kept` 说明保留份数与位置。发布账本新增 `materials_id` 内容指纹，旧账本读侧归一 `null` 并附 `note`。
- **建议与引用链**：`ontology_advice_submit` / `validate` 支持 `source_doc = mat_0001`（或 `mat_0001`）引用资料并回写 `referenced_by`；`ontology_advice_context` 带素材区块（空时「暂无素材」）；建议详情素材引用渲染 `#materials/mat_0001` 深链；建议页面第 05 问 MCP 工具清单带出资料工具。
- **事件流**：`material_added` / `material_converted` / `material_removed` / `material_adopted`，透传 actor（`human/web`、`human/cli`、`agent/{actor}`）。

---

## 4. 为什么只有本体（.owl）不够：必须补充的业务信息

> 这是本设计最核心的一条判断：**owl 是领域包的"知识内核"，但不是完整可用的业务交付物。**
> 领域包在 `.owl` 之外还必须补充三类信息（语义角色映射、解释叙事、查询与规则逻辑），
> 四者缺一不可。本节说明"缺了什么、为什么推断不出来、为什么不塞进 owl、缺了会怎样"。

### 4.1 一句话结论

本体回答"世界上有哪些**类、属性、个体**，它们如何组织、如何推理"；
但它**不回答**"做业务查询时用哪个词找哪个角色、结果如何解释给人听"。
这两类问题正是领域包在 `.owl` 之外补充的：
**语义角色映射（config.json）、解释叙事（derivation.json）、查询与规则逻辑（adapter.py）**。

### 4.2 owl 里有什么 vs 里没有什么

| owl 里有什么 | owl 里没有什么 | 为什么推断不出来 |
|---|---|---|
| 类 `Agent`、`Task`、`Capability` 存在 | 哪个类是"智能体类"（`agent_class`） | 类名是**人的约定**：换成 `Worker`、`Job` 语义不变，机器无法从名字保证角色 |
| 对象属性 `has_capability`、`requires_capability`、`can_execute` 存在 | 哪个属性是"能力关系" | 属性之间无内在区分度，只能靠显式约定指定 |
| 类 `CertifiedAgent` 是 `Agent` 的子类 | 图谱顶层展示哪些类、隐藏哪些派生类 | 纯**展示约定**，本体不表达 UI 语义 |
| 推理公理（属性链 / 传递 / 子类） | "为什么选它"的解释步骤与文案 | 推导链是**叙事层**，不是本体知识 |
| `rdfs:label` 中文名 | 领域查询的入口与口径 | label 只解决"叫什么"，不解决"怎么查" |

### 4.3 三层补充信息的本质

| 信息 | 载体 | 本质 | 缺失后果 |
|---|---|---|---|
| 知识结构 + 推理公理 + 中文名 | `.owl` | 形式化知识（TBox/ABox + rdfs:label） | 引擎无法加载 / 推理 |
| 语义角色映射 + 展示结构 | `config.json` | **查询入口约定**（语义名 → 本体名） | 适配器不知查哪个类/属性，装配失败 |
| 文案 + 展开规则 | `derivation.json` | **解释叙事**（结论如何讲成人话） | 查询无推导链，无法回答"为什么" |
| 业务规则 + 查询算法 | `rules/*.ttl` + `adapter.py` | **逻辑**（推导规则 / 遍历 / 判断，OWL 表达不了） | R2 委派等推导规则缺失；R4 冲突等校验失效 |

### 4.4 为什么不把这些塞进 owl

1. **角色是"查询视角"，不是"本体知识"**：owl 描述"它是什么"（本质结构），
   不描述"它被用来干什么"（查询角色）。同一个类在不同查询语义下可扮演不同角色，
   把视角混入知识模型会污染本体。
2. **叙事与展示是外层关注点**：文案、图谱分层属于人机交互层；
   塞入 owl 会把"解释给人听"的易变内容固化进知识模型。
3. **逻辑没有 OWL 对应物**：遍历全部子任务判定 R2、冲突检测 R4 这类聚合/状态判断
   无法用 OWL 公理表达。能推导出新事实的（R2）落在规则层 `rules/*.ttl`（SHACL），
   只做运行时校验的（R4）留在适配器代码；两者都不塞进本体。
4. 技术上可用 annotation 标注角色（如 `demo:semanticRole="agent_class"`），
   但需新建约定、改引擎读取，且混淆"查询视角"与"本体知识"——收益低于成本。

### 4.5 只给 owl 的实际后果（实测）

- 通用引擎可加载、推理、通用查询（individuals / SPARQL）——
  **但这是"图查询"，不是"业务查询"**（不知道哪个类是智能体、哪个属性是能力关系）；
- `load_domain("agent_task")` 因缺少 `config.json` 直接抛 `FileNotFoundError`
  （领域包是"坏包"，设计上快速失败，不做静默兜底）；
- 即使强制装配，`capability_match` 不知道查哪个属性，推导链没有一句人话；
- 图谱无法分层展示（`top_classes` / `hidden_label_classes` 缺失）。

**结论**：完整可用的业务能力 = 本体（知识内核）+ 语义映射（查询入口）+
解释叙事（推导链）+ 查询逻辑（规则算法），四者缺一不可。
这也是"领域包自包含、数据外置、引擎零领域词汇"整个设计的根因。

---

## 5. 领域包约定（如何新建自己的领域）

> **核心指导**：新增一个领域 = 在 `domains/` 下新建一个自包含目录，暴露约定符号，
> 引擎 / API / MCP / CLI 全部复用，零改动。

### 5.1 目录结构

```
domains/<name>/
├── __init__.py            # 纯导出：转发 adapter / mcp 的符号（领域包门面）
├── adapter.py             # 业务逻辑：create_adapter_ctx + 适配器类（必暴露 NAME/DESCRIPTION/ONTO_FILE）
├── config.json            # 领域语义配置（semantic 块）
├── guide.json             # 使用视角说明（契约必填：定位 / 覆盖 / 能力用途 / 示例题 / 接入；加载期校验）
├── derivation.json        # 推导链配置（templates + derivations 块）
├── mcp.py                 # 领域 MCP 工具注册（register_tools(server: ToolRegistrar, get_adapter)）
└── <name>_ontology.owl    # 本体定义（Protege 可编辑）
```

> **P4 起**：领域包的 import 面收敛到 `packages/ontology-plugin-sdk/`（`ontology_plugin_sdk`）
> ——契约、语义配置加载、推导链展开、ABox 事务、`PluginContext`、引擎原语都在那里，
> 且该包不依赖宿主。宿主侧的 `reasoner/protocol.py` / `semantic.py` / `derivation.py` /
> `abox.py` / `plugin.py` 只剩 re-export，是兼容层而非事实源。领域包另需声明
> `PLUGIN_API = "2"`，加载器比对主版本后决定是否加载。
>
> `guide.json` 是**契约必填**（`GUIDE_FILE` 缺省即该文件）：加载期与安装期都校验，缺槽位 /
> 未知字段（含包自填 `safe`）/ `guide_version` 不认识都会整包拒绝。字段表与最小样例见
> [`docs/guide/08-扩展新领域.md`](guide/08-扩展新领域.md) 的「guide.json 字段表」。

### 5.2 适配器接口约定（`adapter.py` 必须暴露）

```python
NAME = "my_domain"                          # 领域标识（注册表发现用）
DESCRIPTION = "一句话说明"                    # 展示给智能体 / 用户
ONTO_FILE = ...                             # 本体文件绝对路径（领域包自声明，服务按此加载）
DEFAULT_CONFIG = ...                        # 默认语义配置

def create_adapter_ctx(ctx):                 # 领域包唯一工厂
    return MyAdapter(ctx.engine, ctx.config or DEFAULT_CONFIG, ctx=ctx)

class MyAdapter:
    def __init__(self, engine, config): ... # 包装引擎实例，持有语义配置
    # 领域查询方法（返回 dict，可附 "derivation" 推导链）
```

### 5.3 MCP 工具约定（`mcp.py`，可选但有则被自动加载）

```python
from ontology_plugin_sdk import ToolRegistrar   # 只暴露 .tool()；不 import 宿主 mcp 模块

def register_tools(server: ToolRegistrar, get_adapter) -> None:
    """把本领域的 MCP 工具注册到 server（@server.tool 在此装饰）。

    get_adapter 是无参工厂：热重载后闭包自动指向新适配器，不必重建 Server。
    """
    @server.tool(description="...")
    def my_query(task: str) -> dict:
        return get_adapter().my_query(get_adapter().NS[task])
```

- 领域工具 = 适配器查询方法的一层薄包装（参数短名 → URIRef → 调适配器）；
- **领域包只 import `ontology_plugin_sdk`**：`ToolRegistrar` 是注册面的全部，不会再透传
  `remove_tool` 之类的框架内部方法；加载期 / 安装期用 AST 扫描拒绝一切宿主 import
  （`reasoner` / `mcp` / `domains` / `api` / `config` / `cq` / `scripts`），文档字符串里的同名行不算；
- `mcp/mcp_server.py` 是**通用出口层**：启动时 `--domain` 加载领域包 → 取 `ONTO_FILE`
  建引擎 → `load_domain` 建适配器 → `importlib` 动态调用 `mcp.register_tools(server, get_adapter)`；
- 换领域 = 换 `--domain`，领域工具自动切换，MCP 出口零改动。

### 5.4 本体文件（.owl）

- 标准 OWL 2 文件，建议用 Protege 建模维护；
- 类 / 对象属性 / 个体 / 公理（子类、属性链、传递属性、等价类）；
- **中文名放 `rdfs:label`**（引擎 `label()` 直接读取，无需配置）；
- 推理型规则（属性链、传递闭包、类层次）放本体 → owlrl 自动推理。

### 5.5 语义配置 `config.json`

```json
{
  "semantic": {
    "agent_class": "Agent",
    "task_class": "Task",
    "compliance_constraint_class": "ComplianceRequirement",
    "top_classes": ["Agent", "Task", "Capability", "Tool", "Constraint"],
    "hidden_label_classes": ["CertifiedAgent", "ComplianceTask"]
  }
}
```

约定：
- **类角色映射**（`agent_class` 等）必须配置——"代码里的语义名 → 本体里的类名"；
- **属性名无需配置**：默认"语义名 == 本体短名"（`resolve()` 兜底），本体属性名不同时才覆盖；
- **中文名不进配置**：统一来自 owl `rdfs:label`；
- `top_classes` / `hidden_label_classes`：图谱展示结构数据。

### 5.6 推导链配置 `derivation.json`

```json
{
  "templates": {
    "candidate": "候选 {i}：{agent}",
    "fact_agent_has_cap": "Agent「{agent}」具备能力「{cap}」（has_capability）",
    "conclusion_can_execute": "结论：{agent} 可执行「{task}」"
  },
  "derivations": {
    "capability_match": [
      { "if": "$matches", "then": [
        { "loop": "$matches", "var": "m", "steps": [
          { "step": {"kind": "section", "tpl": "candidate", "params": {"i": "$m.i", "agent": "$m.agent_label"}}},
          { "loop": "$m.shared_capability_labels", "var": "cap", "steps": [
            { "step": {"kind": "fact", "tpl": "fact_agent_has_cap", "params": {"agent": "$m.agent_label", "cap": "$cap"}}}
          ]}
        ]}
      ], "else": [
        { "step": {"kind": "rule", "tpl": "no_match"}}
      ]}
    ]
  }
}
```

`templates`（文案）与 `derivations`（步骤规则）强耦合、同属推导链机制，因此放同一文件；
`derivations` 的每个 key 对应适配器一个查询方法（`expand(self.derivations[kind], ctx, self.templates)`）。

---

## 6. 推理规则归属（owl vs 代码）

| 规则 | 内容 | 实现层 |
|---|---|---|
| R1 能力匹配 | `has_capability ◦ required_by ⊑ can_execute`（属性链） | 本体 .owl → owlrl（OWL 2 RL） |
| R2 复合任务委派 | Agent 可执行复合任务的全部子任务 ⇒ 可执行复合任务 | 规则层 `rules/R2_complex_task_delegation.ttl`（SHACL，加载流水线执行） |
| R3 依赖传递 | `depends_on` 传递闭包 | 本体 .owl → owlrl（TransitiveProperty） |
| R4 合规冲突 | 任务要求合规认证、Agent 未认证 ⇒ 冲突报告 | 适配器代码 `_compliance_conflict()` |

**归属原则**：可用 OWL 表达的（属性链、传递、类层次、等价）进本体；需要遍历 / 业务判断的
（聚合、冲突检测、状态机）进适配器代码。领域查询只消费"推理后的图"，不重复实现 OWL 语义。

> 推理器说明：HermiT（owlready2 内置）依赖 Java Runtime。本服务为保证零依赖随处可跑，
> 使用纯 Python 的 **OWL 2 RL（owlrl）**；本体仍是标准 OWL 2 文件，可在 Protege（配 Java）中
> 打开并用 HermiT 校验。

---

## 7. 查询服务设计（领域适配器内）

适配器内查询方法遵循统一模式：**引擎原语取数 → 业务规则判定 → 结果打包 → 推导链展开**。

```python
def capability_match(self, task_iri, with_derivation=True) -> dict:
    # 1. 引擎原语取数
    for agent in self.agents():                       # individuals_of(c.agent_class)
        if (agent, self._p("can_execute"), task) in self.engine.g: ...
    # 2. 业务规则判定（R1/R2）
    # 3. 结果打包（matches 列表，附中文标签 / 规则编号 / 排序）
    # 4. 推导链展开
    self.last_derivation = expand(self.derivations["capability_match"],
                                  {"task_label": ..., "matches": ...}, self.templates)
    return {"task_label": ..., "matches": ..., "derivation": self.last_derivation}
```

当前 4 个业务查询：`capability_match`（R1/R2 能力匹配）、`orchestrate`（R3 编排）、
`assign`（分配 + R4 冲突）、`consistency`（全量一致性），外加三个框架能力
`explain`（最近推导链）、`graph_export`（图谱数据）、`create`（按领域 schema 建实体）。
`classify` 已从契约移出——它的四个参数是「智能体任务编排」的形状，现在是
agent_task 自己的方法（MCP 工具仍叫这个名字）。

---

## 8. API 设计（FastAPI，端口 8000）

### 8.1 领域端点（走适配器，绑定当前加载的领域）

统一前缀 `/api/domains/current/`：`current` 表示当前运行态领域，热切换后同一 URL 指向不同实现。旧的无前缀路径已直接 404，不保留兼容层。

| 方法 | 路径 | 请求 | 说明 |
|---|---|---|---|
| GET | `/api/domains/current/ontology` | — | 图谱数据（类/个体/边） |
| GET | `/api/domains/current/guide` | — | 使用视角说明：`profile`（`guide.json` 原样）+ `runtime`（能力 / 实体 / MCP / 计数 / 规则实测）+ `reconcile`（对账）+ `examples`（`safe` 由框架判定） |
| GET | `/api/domains/current/ontology/graph-groups` | — | 领域声明的图谱分组（`name` / `class` / `label` / `members`），前端据此上色与出图例 |
| POST | `/api/domains/current/capabilities/query` | `{kind: capability_match\|orchestrate, params: {task}}` | 领域查询（纯读，不改图） |
| POST | `/api/domains/current/simulate` | `{capability, params, edits: [{op, subject, predicate, value, kind?}]}` | 只读推演：断言图副本上改一处 → 重推理 → 返回 `baseline` / `simulated`；不改活图、不落盘、不接受变更能力（#115） |
| POST | `/api/domains/current/capabilities/apply` | `{kind: assign, params: {task, agent}, persist?}` | 领域变更（改图，`persist` 落盘） |
| POST | `/api/domains/current/entities` | `{payload, persist?}` | 按领域 `ENTITY_SCHEMA` 新建实体 |
| GET | `/api/domains/current/entities/schema` | — | 实体字段声明 + `creatable`：可写领域附 `example_payload` / `create_endpoint`；只读领域返回 `creatable:false` + `reason` / `available`（200 恒可回答，400 只留给 schema 声明不合法，#403） |
| POST | `/api/domains/current/explain` | — | 最近一次推导链 |
| POST | `/api/domains/current/consistency` | — | 一致性 / 合规冲突 |

> 能力端点的请求模型顶层只认 `kind` / `params` / `persist`：`task` / `agent` 属于 agent_task 示例本体的形状，已收进 `params`（内置能力同样如此：`capability_match` / `orchestrate` 填 `params.task`，`assign` 填 `params.task` + `params.agent`）。新增能力参数一律进 `params`，不再往框架请求模型加字段。

> `GET /api/domains/current/guide` 是「当前领域」页的唯一数据源，响应刻意分三段：`profile` 是领域包声明（`guide.json` 原样，人话），`runtime` 是框架按当前句柄实时算的事实（能力清单、实体字段、MCP 参数、计数、规则报告、图谱分组），`reconcile` 是声明与实测的偏差（说明多写 / 少写 / 示例题不可试跑）。`examples[].safe` 只能由框架判定，领域包不得自填。

### 8.2 通用端点（走引擎，与本体无关，任意 .owl 可用）

| 方法 | 路径 | 请求 | 说明 |
|---|---|---|---|
| POST | `/api/query` | `{sparql, reasoning?}` | SPARQL SELECT / ASK（SELECT 转短名，ASK 返回 askAnswer）。`reasoning=owlrl`（缺省）查推理闭包，`none` 查断言图（源文件 + 会话断言）；「数据里缺什么类型」类检查必须用 none（#416） |
| POST | `/api/individuals` | `{class_name}` | 类下个体列表 |
| POST | `/api/classes` | — | 类层次 |
| POST | `/api/types` | `{individual}` | 个体推理后类型 |
| POST | `/api/property` | `{subject, property}` | 属性取值 |
| POST | `/api/infer` | — | 重新推理 + 统计 |
| GET | `/api/ontology/proof` | `?s=&p=&o=` | 单条三元组的结构化推导依据（asserted / derived / unproven） |

示例：

```bash
curl -s -X POST http://127.0.0.1:8000/api/domains/current/capabilities/query \
  -H "Content-Type: application/json" \
  -d '{"kind":"capability_match","params":{"task":"t_login_dev"}}'

curl -s -X POST http://127.0.0.1:8000/api/individuals \
  -H "Content-Type: application/json" \
  -d '{"class_name":"Task"}'
```

### 8.2.1 演示判定入口：会话图与判定结论（#406 / #407 / #411–#417）

两类资源都服务「先装本体、再逐批提交记录、分别判定」的演示流程，**不是**通用图编辑能力：

| 方法 | 路径 | 请求 | 说明 |
|---|---|---|---|
| POST | `/api/ontology/session-graph` | `{records?, triples?, replace?, actor_type?, actor?}` | 把一批记录个体写进**内存图**并重推理：`records` 是结构化记录（`id` / `types` / `literals` / `links`），`triples` 是短名三元组。断言按主体保存，重建 = `raw + 全部会话断言 + expand`（连提 N 次图规模恒定）；`replace: true` 只替换本批记录名（只给 `id` 的空记录可用来清空旧记录）。仅「导入的本体」只读态可用；只写 ABox、不写 TBox；不落 `extensions/`、不改源文件。actor 只从 body 取（query 出现即 400 `actor_in_query`），响应回显实际采用的 `actor_type` / `actor`。返回 `batch_hash`（本批）/ `assertions` / `triples_added` / `triples_total`（#406 / #412 / #417） |
| DELETE | `/api/ontology/session-graph` | `?actor_type=&actor=`，可选 body | 清空 = 从源文件 **重载基线**，不是逐条删三元组（rdflib 无增量推理回滚，逐条删会留孤儿派生边）。query 与 body 同时给 actor 且不一致 → 400 `actor_conflict`（#414）；审计带 `actor_source`（query / body / default，#417） |
| GET | `/api/ontology/session-graph/audit` | `?limit=` | 会话图写入 / 清空审计（actor 不落空；每批带 `assertions` / `replace` / `actor_source`） |
| POST | `/api/ontology/judgements` | `{checks, records?, reasoning?, actor_type?, actor?}` | 一条检查 = 一条 SPARQL SELECT，`mode` 决定行怎么读：`violation`（缺省）每行 = 违规，0 行 pass、>0 行 fail；`ok` 每行 = 应有证据，>0 行 pass、0 行 fail；跑挂 error（不读成 pass）。`summary` 按 mode 分桶，`violations` 只数 violation 桶。`reasoning` 缺省 **none**（断言图；判定问「数据里有什么、缺什么」），可选 owlrl；`batch_hash` 按实际查询的图算，`last_batch_hash` 另记最后一批（#407 / #411 / #416）。actor 只从 body 取（#417） |
| GET | `/api/ontology/judgements` | `?batch_hash=&limit=` | 判定历史（新到旧）；同批重判可按 `batch_hash` 对照 |

边界与口径：
- 会话图是**输入缓冲**：导入的本体文件不变，会话内可提交待判定数据，重启即失；对外不可说「导入本体可写了」。
- 判定 fail = **检查没通过**（violation 命中 / ok 缺证据），CQ fail = **答案不符**，方向相反；判定 run 单独放 `runs/judgement/`，`cq_store.list_runs()` 默认仍只读 CQ 的 `runs/*.json`，JUnit 导出 / 议程 / 趋势不受影响。
- 字面量按 `rdfs:range` 定型（#413）：`xsd:decimal` 用 Decimal（`SUM` 精确、阈值比较可用），`xsd:integer` / `xsd:date` 等同样校验；`rdfs:label` / skos 标注可写，只进展示标注层，不算 TBox。
- `severity` 是自由字符串（最长 32 字符），内置 `info / low / medium / high` 只是缺省建议；可选 `severity_rank` 数字，高 rank 排前，未给则不改变原顺序。
- 明细变量名建议用 `record` / `slot` / `source`，正好对应「记录 id / 槽位 / 原文出处」；其它变量名原样保留。
- **两张图**（#416）：`reasoning=owlrl` 查推理闭包（`/api/query` 缺省，既有调用方不变），`reasoning=none` 查断言图（`self.asserted` = 源文件 + 全部会话断言）；判定缺省 none。闭包会给缺类型的节点补 range / `owl:Thing` 类型，在闭包上查「缺类型」永远假阴性。`batch_hash` 永远对应实际查询的那张图，run 回显 `reasoning`。
- `materialized` 的 `triples_asserted` / `asserted` / `inferred_added` 统一用「源文件 + 会话断言」口径；源文件-only 的数量另给 `triples_source`（#416 R6）。

### 8.3 CQ 端点（框架级，任意本体可用）

CQ 相关 REST 共 31 个路径 / 37 个方法，全部挂在 `/api/domains/current/cq/` 下，按功能六组：

| 分组 | 覆盖操作 | 端点前缀 |
|---|---|---|
| 集与题目 | 读 / 整集保存 / 增删改单题 / 导入导出 / 依据定位 / 公理回取 | `cq/set`、`cq/cases`、`cq/import`、`cq/export`、`cq/locate`、`cq/axioms` |
| 出题配置与要求 | 出题配比与措辞、指令预览、人沉淀的出题要求 | `cq/prompts*`、`cq/requirements` |
| 训练与决策 | 训练现场、题干覆盖、指标、工作台遥测、候选题请求、行动完成、单题事件、时间线、决策提交 | `cq/resume`、`cq/coverage`、`cq/metrics`、`cq/telemetry/view`、`cq/cases/request`、`cq/actions/{id}/complete`、`cq/cases/{id}/events`、`cq/timeline`、`cq/decision` |
| 审核与处置 | 处置动作（审核通过并启用 / 交回改写 / 拒绝出队 / 暂缓） | `cq/cases/{id}/disposition` |
| 回归与观测 | 整集 / 单题回归、历史、审计 | `cq/regression/run`、`cq/cases/{id}/regression/run`、`cq/runs`、`cq/audit` |
| 轮次 | 开轮 / 收轮、按轮反查题目 | `cq/rounds`、`cq/rounds/{round_id}/close`、`cq/rounds/{round_id}/cases` |
| 产物仓 | 手动导出 / manifest / 独立重放 | `cq/artifacts/export`、`cq/artifacts/manifest`、`cq/artifacts/replay` |

全集索引与逐条说明见 [09 CQ 集管理](manual/09-CQ集管理.md) §9.5；状态流转与毕业口径见 [10 CQ 状态与毕业](manual/10-CQ状态与毕业.md)。

### 8.4 建议端点（框架级，任意本体可用）

本体改进建议的 REST 共 15 个路径 / 18 个方法，全部挂在 `/api/domains/current/advice/` 下，按功能三组：

| 分组 | 覆盖操作 | 端点前缀 |
|---|---|---|
| 读与上下文 | 列表与计数（可按请求状态过滤）、智能体上下文（只读）、单条详情（含事件流、可用动作与请求回链） | `advice`、`advice/context`、`advice/{proposal_id}` |
| 提示词与要求 | 建议生成配置的读 / 存 / 恢复出厂 / 预览、改进要求读写与归纳合并 | `advice/prompts*`、`advice/requirements*` |
| 请求、轮次与处置 | 「＋ 请求提议」登记与撤销、预检、四动作处置（可归轮）、开轮 / 收轮、收轮判据只读预览 | `advice/requests*`、`advice/{proposal_id}/preflight`、`advice/{proposal_id}/disposition`、`advice/round/open`、`advice/round/close`、`advice/rounds/preview` |

请求提议是结构化任务单（`title` / `detail`），三态为待响应 / 已响应 / 已撤销；缺省列表返回待响应 + 已响应，已响应卡经 `answered_by` 回跳建议，建议详情经 `request_id` 回链请求标题。开 / 收轮事件的操作者由通道注入：REST 记 `human/web`，MCP 记 `agent/{actor}`。收轮预览复用与收口相同的取数与 `improvement_criteria` 纯函数，只读、不写事件。

**创建建议没有 REST 端点**：写路径只经 MCP（`ontology_advice_submit`），REST 只读、预检、处置。逐条说明见 [11 本体改进建议](manual/11-本体改进建议.md)。

### 8.4.1 资料端点（框架级，任意本体可用，`/api/domains/current/materials/*`）

资料管理共 8 条路由，全部带 `domain` / `epoch` 快照；写操作（上传 / 删除 / 改标签 / 重转）校验 epoch，旧 epoch 返回 409 `EPOCH_MISMATCH`（含 `current_domain` / `current_epoch`）：

| 分组 | 覆盖操作 | 端点 |
|---|---|---|
| 读 | 清单、详情、关键词检索、读正文（convert 轨 Markdown / inline 逐字 / `format=raw` 原件） | `GET materials`、`GET materials/{file_id}`、`GET materials/search`、`GET materials/{file_id}/content` |
| 人工写 | 上传（file + tags）、删除、改标签、重转 | `POST materials`、`DELETE materials/{file_id}`、`PUT materials/{file_id}/tags`、`POST materials/{file_id}/convert` |

可配置项：`ONTOLOGY_MATERIALS_MAX_BYTES`（单文件上限）、PDF 后端降级（pypdfium2 → pypdf）。MCP 仅有只读三工具，不暴露写工具。详见 §3.8 与 [附录 · 速查表](manual/附录-速查表.md)。

### 8.5 写盘事务边界与事件溯源程度（#502）

本体保存（`POST /api/ontology/save`）把「备份 → 写盘 → 重建引擎 → 审计追加」收进同一个请求边界：

- **审计追加失败** → 本体文件从备份恢复、运行态还原到保存前的领域句柄，请求返回 500；宁可保存失败，也不留「本体已改、审计缺失」。
- **引擎重建失败** → 从备份恢复文件，落一条 `outcome=blocked` 的审计；`before_hash` 是写盘前的真实哈希，`after_hash` 留空，不指向不存在的状态。
- **成功** → 目标文件真实 sha256 等于审计 `after_hash`，`before_hash` 等于写盘前哈希，`outcome=ok`。
- **持久化** → 审计追加后 `flush + fsync`；读侧按字节宽松解码，坏行 / 截断尾行（含残缺 UTF-8）只跳过，不让审计端点 500。

代价：审计目录不可写或磁盘满时，save 会失败并回滚。这是关闭不可追溯窗口的必要代价。

**事件溯源程度评估。** 本项目**不做全量事件溯源**：

| 类别 | 状态 | 依据 |
|---|---|---|
| 派生 | 决策三态、未关项台账、轮次 outcome 推荐值、时间线断档 | SDK `process` 纯函数从事件投影（Q1/Q3/Q5/Q6） |
| 快照 | 本体文件、CQ 集、回归明细 | 运行态 `data/` 是唯一事实源（Q7）；产物仓是单向导出的派生副本（#501） |

全量 ES 会把运行态降为缓存，反转 Q7 的「运行态唯一事实源」，并与热切换语义（切换即整体替换领域句柄）冲突。因此事件只承载过程轨迹，核心产物保持快照；两者通过产物仓的单向导出与 subject 独立重放连接，而不是让运行态从事件重放出来。

---

## 9. MCP 接入（智能体直接调用，端口 9000）

推理服务封装为标准 **MCP Server**（`mcp/mcp_server.py`，streamable-http），同进程三端点：
`/mcp/ontology`（领域业务 10 + 引擎通用 16 + 建议 8 + 资料 3 + 抽取 2 + 能力卡 1，合计 40）、`/mcp/cq`（CQ 18）与 `/mcp/project`（项目管理 14），共 72 个工具；`/mcp` 是 `/mcp/ontology`
的旧路径别名。三个端点共享同一 `get_engine()` 工厂与同一份 `cq_store`，不新起进程/引擎；`/mcp/project` 不设别名，项目管理工具全部按项目级 `AGENT_TOKEN` 鉴权并绑定 project_id（#702–#704）。

`mcp/mcp_server.py` 是**通用出口层**（不含领域词汇）：10 个领域业务工具随领域包走
（`domains/<name>/mcp.py` 的 `register_tools` 注册，见 5.3），16 个通用工具由引擎直接提供；
建议工具由框架 `mcp/advice_tools.py` 注册（8 个），资料只读工具由 `mcp/materials_tools.py` 注册（3 个）；
CQ 18 个工具由框架 `mcp/cq_tools.py` 独立注册，**不依赖领域包**（`--domain imported` 也可用）。

- **10 个领域业务工具**（走适配器，默认 `domains/agent_task/mcp.py`）：capability_match /
  orchestrate / assign / classify / consistency / explain / ontology（图谱）/ status（状态自检）/
  entities（实体清单）/ validate_shapes；
- **16 个引擎通用工具**（走引擎，任意 `.owl` 可用）：query_sparql / individuals / classes / types_of /
  property_values / infer / explain_proof / predefined_queries / run_predefined_query / active_facts /
  guard_status / pipeline_gate / run_rules / list_rules / merge_check / mcp_status（MCP 自省）；
- **18 个 CQ 工具**（`/mcp/cq`）：cq_set_read / cq_set_write / cq_case_upsert / cq_case_remove /
  cq_locate / cq_validate / cq_author / cq_to_schema / cq_regression / cq_audit /
  cq_action_complete / cq_coverage / cq_decision / cq_agenda / cq_resume / cq_timeline / cq_training_write / cq_iteration_write。错误统一 `{ok: false, error: {code, message}}`。
- **8 个建议工具**（`/mcp/ontology`，框架级）：ontology_advice_context / shape / validate / submit / resume / list，
  外加 advice_round_open / advice_round_close。这是智能体提交改进建议的唯一通道——人不用它，人只用页面与 REST 做预检和处置。字段形状、16 个禁用键与四动作状态机见 §3.7。
- **3 个资料工具**（`/mcp/ontology`，框架级只读）：materials_list / materials_read / materials_search。
  响应带 `domain` / `epoch`；上传 / 删除 / 改标签 / 重转仅在人工工作台或 CLI 操作，MCP 不提供写工具。详见 §3.8。
- **14 个项目管理工具**（`/mcp/project`，框架级，需项目级 `AGENT_TOKEN`，不提供 `domain_install` / `domain_delete`、不接受 ADMIN_TOKEN 代执行）：
  协作 5（`domain_project_context` / `domain_project_brief_update` / `domain_project_artifact_submit` / `domain_project_validate` / `domain_project_status`）+
  只读 7（`domain_project_materials` / `domain_project_material_read` / `domain_project_validation` / `domain_project_reviews` /
  `domain_project_timeline` / `domain_project_releases` / `domain_project_team`）+
  release 包体下载 1（`domain_project_release_download`，#728）+
  authoring 契约 1（`domain_authoring_contract`，合并 contract / templates / compat 三读面）。错误统一
  `{ok: false, error: {code, message}}`，返回脱敏宿主路径；#702 起不再挂 `/mcp/ontology`，`/mcp/ontology` 上只剩前三类（40 个）。

调用护栏在同目录 `policy.py`（语义白名单门禁）与 `tool_guard.py`（预算熔断 / 循环拦截 /
缓存复用 / 审计留痕），均随领域包配置，未启用时逐字节向后兼容。

启动（`--domain` 指定领域，默认 agent_task；owl 路径由领域包 `ONTO_FILE` 自声明）：

```bash
.venv/bin/python mcp/mcp_server.py --domain agent_task --transport streamable-http --port 9000
```

接入豆包连接器：
URL 填 `http://127.0.0.1:9000/mcp` → 保存后即可在对话中直接调用（如"登录模块开发谁能做？"）。

> 技术要点：MCP SDK 2.x，入口为 `from mcp.server.mcpserver import MCPServer`；
> 默认端口 8000 与 API 冲突，故用 9000。仓库的 `mcp/` 目录与 pip 的 `mcp` SDK 包同名
> （目录遮蔽 SDK 包），`mcp/` 内的兄弟模块（`policy.py` / `tool_guard.py`）因此按文件路径
> importlib 加载，不能写 `from mcp import policy`。

---

## 10. 部署指南

### 10.1 环境与依赖

```bash
cd <项目根>
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt   # rdflib / owlrl / fastapi / uvicorn / mcp 等
```

### 10.2 启动服务

```bash
# 推理 API + Demo 页面（:8000）
.venv/bin/uvicorn api.main:app --host 127.0.0.1 --port 8000 --log-level warning

# MCP Server（:9000，供豆包连接器）
.venv/bin/python mcp/mcp_server.py --transport streamable-http --port 9000
```

后台运行：`nohup ... > /tmp/api.log 2>&1 &`；重启前先 `lsof -ti tcp:8000|9000 | xargs kill -9`
（旧进程可能残留）。

### 10.3 验证

```bash
curl -s http://127.0.0.1:8000/api/health                      # 健康检查
curl -s -X POST http://127.0.0.1:8000/api/domains/current/capabilities/query \
  -H "Content-Type: application/json" -d '{"kind":"capability_match","params":{"task":"t_login_dev"}}'
.venv/bin/python -m pytest tests/ -q                          # 自动化测试套件全绿（项数以 pytest 实测为准）
```

### 10.4 Skill 封装（可选）

同源封装了 `ontology-reasoning` Skill（`scripts/query.py` 双通道 CLI）：
默认走 HTTP API，连接失败自动回退**内嵌引擎**（`--local` 强制内嵌，不依赖服务）：

```bash
python scripts/query.py capability_match --task t_login_dev          # HTTP
python scripts/query.py capability_match --task t_login_dev --local  # 内嵌引擎
```

### 10.5 前端布局基线（#516 / #517）

工作台是桌面端工具，不是响应式营销页，支持范围写死在这里：

- **最低支持逻辑宽度 1280px**；视口窄于 1280 时 `WorkspaceSplit` 回退为左侧竖直标签页，
  不再强行并排。
- **推荐 ≥ 1440px**；1280×672（1920×1080 @150%）是企业最常见的下限档位，必须可用。
- **1280 是「双栏最窄态」**：编辑器折叠时画布 / 侧栏左右排（row），打开编辑器时上下堆叠
  （column）。这是有意设计，不是缺陷；两种形态都要满足「工具栏不溢出、页头不叠字」。

两处关键断点各自依据真实可用宽度，不要互相挪用：

| 断点 | 依据 | 行为 |
|---|---|---|
| `@container graph-canvas (max-width: 920px)` | **画布列**宽度（不含侧栏与 gap） | 工具栏次要控件收进「更多」 |
| `@container graph-pane (max-width: 900px)` | 整块工作区宽度 | 画布与侧栏上下堆叠 |
| `@media (max-width: 1366px)` | 视口宽度 | 页头动作组收进「更多」 |

几何验收不能只看截图。仓库没有引入 Playwright，量测口径固化在
`frontend/app/scripts/check-layout-1280.js`：`npm run dev` 后在 1280×672 的
DevTools Console 粘贴执行，按 PASS / FAIL 逐项核对；1440×900 与三种领域模式各跑一次。

---

## 11. 测试

后端 `tests/` 按「守护对象」分组（项数以 `pytest --collect-only -q` 末行为准，不在文档里写死）：

| 组 | 守什么 |
|---|---|
| 推理与规则 | R1–R6 规则、OWL 2 RL 物化、推导链结构、SHACL 规则层、管线闸门 G1–G4 |
| API 与 OpenAPI 契约 | 端点行为、参数说明、路径前缀、错误码、health / 版本字段 |
| 领域包与 SDK | 插件契约、适配器 7 方法、领域包脱离主仓库可运行、guide 契约校验 |
| 热切换与运行时 | 领域激活 / reload / 导入态、引擎与 MCP 同步、workspaces 分级清理 |
| CQ | 存储与审计、审核门控、回归执行器、生命周期 / 毕业、训练事件与决策 |
| 文档护栏 | 端点总数、MCP 工具数、手册运行快照（`scripts/check_docs_numbers.py`） |

前端单独一套（`frontend/app`，vitest）：组件行为、状态口径与可访问性。

新增领域 / 改规则后跑全量：

```bash
.venv/bin/python -m pytest tests/ -q
```

---

## 12. 扩展指南

### 13.1 换一个本体（同构：类/属性名不同）

```python
from reasoner.engine import OntologyEngine
from ontology_plugin_sdk import PluginContext
from domains.agent_task import create_adapter_ctx, DEFAULT_CONFIG

eng = OntologyEngine("your_ontology.owl", ns="http://ontology.localhost/worker-job#")
ctx = PluginContext.for_engine(eng, config=DEFAULT_CONFIG.update(
    agent_class="Worker", task_class="Job", complex_task_class="Pipeline",
    has_capability="owns_skill", requires_capability="needs_skill"))
adapter = create_adapter_ctx(ctx)   # 领域包唯一工厂：create_adapter_ctx(ctx)
```

### 13.2 新建一个领域（异构：不同的业务）

1. 建目录 `domains/<name>/`，拷贝 `agent_task` 作模板；
2. 替换本体 `.owl`（Protege 建模，中文名放 `rdfs:label`）；
3. 改 `config.json` 的类角色映射与结构数据；
4. 改 `derivation.json` 的文案与展开规则；
5. 重写 `adapter.py` 的查询方法（引擎原语 + 你的业务规则），暴露 `NAME/DESCRIPTION/ONTO_FILE`；
6. （可选）写 `mcp.py` 注册该领域的 MCP 工具（供智能体调用，见 5.3）；
7. 验证：`list_domains()` 出现新领域 → `load_domain("name", engine)` →
   `mcp/mcp_server.py --domain name` 自动切换领域工具（API/MCP 均零改动）。

### 13.3 新增一条推理规则

- **能在 OWL 表达**（属性链 / 传递 / 子类）→ 加进本体公理，owlrl 自动推理；
- **需要遍历 / 业务判断** → 在适配器加方法，并在 `derivation.json` 的 `derivations`
  增加对应 key（否则推导链缺文案）。

### 13.4 新增一个查询类型

在适配器加方法 → `derivations` 加对应 key（`expand` 按 key 查找）→ API 层加端点或
在领域 `mcp.py` 的 `register_tools` 里加 `@server.tool`。

---

## 13. 目录结构总览

```
<项目根目录>/
├── reasoner/                       # 通用机制层（零领域词汇，13 个文件）
│   ├── engine.py                   #   通用引擎（加载/推理/通用查询原语）
│   ├── semantic.py                 #   语义配置容器 + JSON 加载器
│   ├── derivation.py               #   推导链声明式规则解释器
│   ├── pipeline_gate.py            #   G1–G4 建模闸门（规格见 docs/MODELING_GATES.md）
│   ├── abox.py                     #   ABox 事务仓库（实现已迁 SDK，此处兼容导出）
│   ├── proof.py                    #   结构化证明导出（asserted / derived / unproven）
│   ├── rules.py                    #   SHACL 业务规则层（rules/*.ttl）
│   ├── merge_check.py              #   合并冲突预检（三类扫描）
│   ├── protocol.py / plugin.py     #   领域插件契约 / 门面的兼容导出（实现已在 SDK）
│   ├── cq_axioms.py / cq_locate.py #   CQ 依据定位与公理回取
│   └── __init__.py                 #   导出
├── packages/ontology-plugin-sdk/   # 领域插件 SDK（领域包唯一可依赖的宿主无关包）
├── advice/                         # 本体改进建议（框架级、领域无关，9 个文件，见 §3.7）
│   ├── store.py                    #   建议资产（原子写 + 两层状态 + 事件流）
│   ├── diff.py                     #   补丁形状（SHAPE / 16 禁用键 / source 核验 / merge）
│   ├── preflight.py                #   G1–G2 预检 + 冲突扫描 + 副本预演（G3/G4 deferred）
│   ├── disposition.py              #   四动作封闭枚举 + 六种合法迁移
│   ├── requirements.py             #   改进要求（审核意见沉淀 / 去重抑制）
│   ├── prompts_store.py            #   建议提示词（框架 → 领域包 → 工作区三层合并）
│   ├── context.py                  #   只读上下文 / 处置回执
│   ├── default_prompts.json        #   出厂提示词
│   └── __init__.py                 #   纯导出
├── materials/                      # 资料管理（框架级、领域无关，见 §3.8）
│   ├── store.py                    #   台账 / sha256 幂等 / 检索 / 引用记录 / 事件流
│   └── transfer.py                 #   双轨识别 + 转换（mammoth / markdownify / openpyxl / pypdfium2）
├── cq/                             # CQ 子系统（框架级、领域无关，17 个文件，见 §3.6）
│   ├── cq_store.py                 #   题目定义权威存储（原子写 + 审计 jsonl）
│   ├── cq_runner.py                #   LLM-free 回归执行器
│   ├── lifecycle.py / graduation.py#   生命周期投影 / 毕业判定
│   ├── training_*.py               #   训练现场、事件流、读时状态
│   ├── disposition.py / agenda.py  #   处置动作 / 决策议程
│   ├── metrics.py / coverage.py / guardrails.py  # 指标 / 覆盖 / 护栏
│   ├── prompts_store.py / requirements.py        # 出题配置 / 出题要求
│   └── __init__.py                 #   纯导出
├── domains/                        # 领域层（运行时动态加载；源码模板在 examples/）
│   ├── __init__.py                 #   纯导出
│   ├── registry.py                 #   注册表（list_domains / load_domain）
│   └── agent_task/                 # 「智能体任务编排」领域（自包含）
│       ├── __init__.py             #   纯导出（门面：NAME/DESCRIPTION/ONTO_FILE/适配器符号）
│       ├── adapter.py              #   适配器（R4 校验 + 5 查询 + 图谱；R2 在规则层）
│       ├── config.json             #   语义配置（类角色映射）
│       ├── guide.json              #   使用视角说明（契约必填，加载期校验）
│       ├── derivation.json         #   推导链配置（文案 + 规则）
│       ├── mcp.py                  #   领域 MCP 工具注册（10 个；CQ 工具已上移框架 /mcp/cq）
│       ├── rules/                  #   SHACL 规则层（R2 委派 / R5 / R6 / R6a 复核候选，加载流水线执行）
│       ├── shapes/                 #   SHACL 形状（G4 与 validate_shapes 用）
│       ├── materials/              #   运行态资料资产（台账 + raw/md/derived，gitignore，重装保留）
│       └── agent_task_ontology.owl #   本体定义
├── api/                            # REST API（FastAPI，:8000）
│   ├── main.py                     #   路由、运行时快照、health / CQ / workspaces 端点
│   ├── schemas.py / response_schemas.py  # 请求 / 响应模型（OpenAPI 数据源）
│   └── workspaces.py               #   导入工作区身份（内容哈希复用）与分级清理
├── mcp/                            # MCP Server（:9000）
│   ├── mcp_server.py               #   通用出口（--domain 动态加载领域工具）
│   ├── advice_tools.py             #   /mcp/ontology 的建议工具（8 个，框架级）
│   ├── materials_tools.py          #   /mcp/ontology 的资料只读工具（3 个，框架级）
│   ├── cq_tools.py                 #   /mcp/cq 的 18 个 CQ 工具
│   ├── domain_project_tools.py     #   /mcp/project 的 14 个项目管理工具（协作 5 + 只读 7 + release 下载 1 + authoring 契约 1）
│   ├── policy.py                   #   语义白名单门禁
│   └── tool_guard.py               #   调用护栏（预算 / 循环 / 缓存 / 审计）
├── config/                         # 运行态配置
│   ├── domain.json                 #   领域根与默认领域（模板 domain.example.json）
│   └── version.py                  #   系统版本单一事实源（读 pyproject.toml）
├── data/                           # 运行态数据（gitignore）
│   ├── uploads/                    #   保存的本体文件
│   └── workspaces/<id>/            #   导入本体、CQ 题集 / 审计 / 回归 / 训练日志
├── pipeline/gates.json             # G1–G4 闸门配置
├── frontend/app/                   # 图谱工作台（React/Vite，构建产物由 API 托管）
├── scripts/build_ontology.py       # 一键重建本体（含结构自检）
├── tests/                          # 自动化测试套件（按包分组，项数以 pytest 实测为准）
├── backups/                        # backup.sh 快照（gitignore）
└── requirements.txt
```

---

*本文档与代码同步维护；行为基线以 `tests/` 与 `README.md` 为准。*
