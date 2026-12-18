# 图谱通用可读布局方案

## 结论

不存在一种布局能适配所有图谱。可行方案是：

> **一套图谱规范化 + 布局选择器 + 四类可读布局 + 力导向/表格兜底 + 明确的降级规则。**

目标不是让所有图长得一样，而是让每张图在首屏都能回答一个明确问题；当图本身没有可讲的结构时，系统要主动聚合或聚焦，而不是把全部节点和边塞进力导向布局。

当前 `applyReadableDiffLayout` 只服务 `agent_task` 的「推理新增」：它把 `Agent / Task / Capability` 和 `depends_on` 写死在组件里。这个实现可以作为第一个 profile，但不能作为通用布局。

---

## 1. 现状与问题

| 视图 | 当前布局 | 问题 |
|---|---|---|
| 推理新增（diff） | Agent 左 / Task 中 / Capability 右 | 只适用于 `agent_task`，类型和 `depends_on` 硬编码 |
| 推理全貌（materialized） | fcose 力导向 + Top12 标签 | 55 节点 / 103 条边，首屏仍密；无法讲结构 |
| 原始的（asserted） | fcose 力导向 + Top12 标签 | 同上，且结构边、业务边混在一起 |
| 其他领域图谱 | 同一套 fcose | 没有领域 profile，节点类型和关系方向都不同 |
| SPARQL / 任意子图 | 同一套 fcose | 类型不完整、规模不确定，无法保证可读 |

根因不是布局参数不够细，而是**组件直接承担了领域语义**。通用方案必须把“怎么摆”从组件里抽出来，变成可声明、可推导、可回退的布局契约。

---

## 2. 总体架构

```text
GraphData
  │
  ├─ normalize：统一节点 kind / types / group / edge kind / predicate
  ├─ measure：节点数、边数、类型分布、谓词分布、DAG 覆盖率、连通分量
  │
  ▼
LayoutResolver
  ├─ 1. 用户临时聚焦（点选 / 搜索 → ego）
  ├─ 2. 用户手动布局覆盖（持久，可恢复自动）
  ├─ 3. 领域显式 profile（自动主路径）
  ├─ 4. 自动推导：hierarchy / semantic-layers
  ├─ 5. 规模降级：cluster-overview / force-fallback
  └─ 6. 无匹配：table-overview / empty
  │
  ▼
LayoutEngine
  ├─ semantic-layers
  ├─ hierarchy
  ├─ cluster-overview
  └─ ego-focus
  │
  ├─ LabelPolicy：all / topN / smart / cluster-only
  ├─ EdgePolicy：结构边、业务边、推理边分层与透明度
  └─ FitPolicy：节点 + 标签真实包围盒，缩放后居中
  │
  ▼
GraphView：渲染、图例、布局说明、筛选、聚焦、展开
```

关键原则：

1. **领域语义在 profile 或后端配置里，不在 `GraphView` 里。**
2. **任何图都必须能说出当前用的是什么策略**，不能悄悄回退到毛球。
3. **超过一屏信息量时，默认聚合，不默认全量展开。**
4. **布局可解释**：图例、页脚、布局说明要显示策略、可见节点/边数和聚合数量。
5. **默认自动，手动可选**：普通用户不选算法；手动覆盖按 domain + view 记忆，随时可恢复“自动”。

---

## 3. 四类可读布局 + 力导向兜底

| 策略 | 适用场景 | 首屏形态 | 默认标签 | 默认边 |
|---|---|---|---|---|
| `semantic-layers` | 领域有 2–5 个稳定语义角色 | 按角色分栏/分层，如 Agent–Task–Capability | 节点 ≤24 全标，否则 TopN | 结构边隐藏，业务/推理边分层 |
| `hierarchy` | 存在高覆盖的 DAG 谓词，如 `subClassOf`、`part_of`、`depends_on` | 上游在上、下游在下；类在上、个体在下 | 节点 ≤24 全标，否则 TopN | 骨架边保留，跨层边降透明 |
| `cluster-overview` | 类型/社区多、节点多、无语义主轴 | 聚合簇 + 簇间边 + 代表节点 | 只标簇名和代表节点 | 聚合边显示数量，不画全量 |
| `ego-focus` | 用户点选节点、搜索、深链聚焦 | 以选中节点为中心，1–2 跳邻域 | 全标邻域，其余隐藏 | 只显示邻域边 |
| `force-fallback` | 无 profile / 主轴的小图，或用户主动看全量关系 | 力导向自由布局 | TopN | 全部保留，用开关降噪 |

`force-fallback` 当然也是一种布局方式，`fcose` 就是力导向。它在方案里没有消失，只是不作为首屏主策略：它优化弹簧能量，不优化语义可读性。小图可以用；大图只用于主动查看全量关系，不承担讲解首屏。超过 30 节点 / 60 条边时，默认不再用全量力导向。

### 3.1 选择权：系统自动为主，用户手动为辅

默认不要求用户选择布局算法。用户只选“看哪份数据”和“聚焦哪个节点”，布局由系统根据领域、视图、规模自动决定。手动布局是覆盖能力，不是主路径。

优先级从高到低：

| 优先级 | 来源 | 行为 | 是否持久 |
|---|---|---|---|
| 1 | 用户点选 / 搜索 | 临时进入聚焦，可返回全图 | 否 |
| 2 | 用户手动布局 | 覆盖当前 domain + view 的自动策略 | 是 |
| 3 | 领域显式 profile | 系统自动，如 `agent_task/diff` 三栏 | 配置级 |
| 4 | 自动推导 | 层级或语义分组 | 运行时 |
| 5 | 安全降级 | 聚合总览 / 小图力导向 | 运行时 |

产品上不暴露算法名，暴露结果名：

- 自动（推荐）
- 按角色分层
- 按层级
- 聚合总览
- 力导向
- 聚焦当前节点

手动规则：

1. 手动选择按“领域 + 视图”记忆（导入态再拼 `workspaceId`，换本体不继承），存 `graphPrefs.manualStrategies`，不跨领域复用；无手动覆盖时整个字段省略，保持基础偏好对象形状。
2. 切换领域回到“自动”；切换同一领域的视图可保留手动，但策略不适用时提示并回退。
3. 手动策略不适用当前图时，显示“当前图不适合该布局，已回退到自动”，不能静默回退。
4. “自动”是显式选项，不是“没有选择”；选择后清除手动覆盖。
5. 手动选择位于工具条内的结果名选择器（窄容器允许折行）；页脚标注来源（`自动 · …` / `手工 · …` / `领域配置 · …` / `内置 · …` / `聚焦 · 当前节点`），当前可见节点 / 可见边 / 聚合簇计数常驻，去重边口径并入页脚唯一 `role="status"` 播报。
6. 工具条按视图模式 / 搜索 / 布局选择器 / 显示▾ / 页面动作 / 更多分组；显示开关（连线标签、全部节点标签、推理边、结构边、业务边、恢复结构优先预设、画布设置）统一收进「显示▾」，画布设置面板只留数值与谓词筛选；缩放 4 按钮常驻画布右上浮层；图例为画布左下可折叠卡片（节点 / 关系 / 分层三组各自可折叠，卡级折叠记入 `graphPrefs.legendCollapsed`；`layerLegend` 非空才渲染分层组）；元素清单入口为右栏 tab（堆叠窄屏在「更多」可达）。

### 选择规则

```ts
function resolveStrategy(input: ResolveInput): LayoutStrategy {
  const { explicitProfile, manualStrategy, selection, stats, hierarchyScore, groupCount } = input;

  if (selection) return 'ego-focus';
  if (manualStrategy && manualStrategy !== 'auto') return manualStrategy;
  if (explicitProfile) return explicitProfile.strategy;

  if (hierarchyScore >= 0.6) return 'hierarchy';

  if (groupCount >= 2 && groupCount <= 6 && stats.maxGroupRatio <= 0.6) {
    return 'semantic-layers';
  }

  if (stats.nodeCount > 40 || stats.edgeCount > 80) return 'cluster-overview';
  if (stats.nodeCount <= 30 && stats.edgeCount <= 60) return 'force-fallback';

  return 'cluster-overview';
}
```

`hierarchyScore` 的算法：

1. 统计每个谓词的覆盖率：`覆盖节点数 / 可见节点数`。
2. 对每个候选谓词构图，计算去除回边后的最大 DAG 覆盖率。
3. 取 `覆盖率 × 无环比例 × 方向一致性` 最高的谓词。
4. 低于 0.6 不判定为层级图，避免把普通网状关系硬拉成树。

### 3.2 无策略匹配时

会。必须把“没有合适的图布局”当成正常分支，而不是让 resolver 勉强选一个。

| 情况 | 判断 | 处理 |
|---|---|---|
| 无 profile、分组 <2、无高覆盖 DAG | 语义分层 / 层级 / 聚合都不匹配 | 表格总览 |
| 只有一个稠密连通块，模块度 <0.2 | 聚合没有语义意义 | 表格总览 + 搜索 |
| 边为 0，或标签覆盖率 <0.5 | 图无法表达关系 | 表格 / 列表 |
| 节点为 0 | 空图 | 空状态 |
| 用户已选中节点 | 聚焦总是可用 | `ego-focus` |

落地口径（#663 / #664）：

- 强表格规则（`empty` / 术语层 / 0 边 / 无分组且无高覆盖谓词）先于自动推导判定；`no-structure` 对 ≤30 节点且 ≤60 边的小图保留力导向（单稠密块除外）。模块度 <0.2 与标签覆盖率 <0.5 只作为显式开启的实验接口，不进默认路径。
- **术语层优先于层级**：`individualCount === 0 && businessEdgeCount === 0` 判为 `table-overview`，即使 `subClassOf` 层级分很高（如 200 个纯类）也先给表格总览；用户可在表格内「尝试画图」或手动选「按层级」。含个体 / 业务边的类图仍按 `subClassOf` + `rdf:type` 双层层级布局验收。
- 手动、领域配置、内置 profile 与「尝试画图」优先于自动表格判定；手动选择不适用时统一提示「当前图不适合该布局，已回退到自动」。
- 层级回边不删除：降低透明度并加 `hierarchy-back` 弧线样式；深度方向为“被指向的父类 / 类在上”。

原则：

- `semantic-layers`、`hierarchy`、`cluster-overview` 都不是“必须出图”。
- 无法形成可读结构时，输出 `table-overview`：可排序节点表、边表、搜索/筛选，以及“尝试画图”入口。
- `force-fallback` 在自动流程中只用于小图；用户可手动选择“力导向”看大图，但要有明确提示，不能作为自动默认。
- 模块度 0.2 是初始启发式阈值，需要用固定图谱集校准，不当作定理。

图不是唯一表达方式。没有结构时，一张表格比一张没有结构的图更诚实。

---

## 4. 布局 Profile 契约

```ts
export type GraphViewMode = 'asserted' | 'materialized' | 'diff';

export type LayoutStrategy =
  | 'semantic-layers'
  | 'hierarchy'
  | 'cluster-overview'
  | 'ego-focus'
  | 'force-fallback';

/** 图布局不适用时的非图兜底，不是第五种布局。 */
export type GraphFallback = 'table-overview' | 'empty';

export type GraphPresentation = LayoutStrategy | GraphFallback;

export interface LayerSpec {
  key: string;
  label: string;
  match: {
    kind?: 'class' | 'individual' | 'property';
    typesAny?: string[];
    typesAll?: string[];
    group?: string;
  };
  /** 主轴：x=分栏，y=分层 */
  axis: 'x' | 'y';
  /** 0..1 的轴位置 */
  at: number;
  orderBy?: {
    by: 'degree' | 'label' | 'topo';
    predicate?: string;
    direction?: 'down' | 'up';
  };
  labelPlacement?: 'left' | 'right' | 'above' | 'below';
  /** 自动推导 profile 使用绝对间距网格；显式 profile 缺省 false，保持原几何 */
  autoGrid?: boolean;
}

export interface GraphLayoutProfile {
  id: string;
  match: {
    domain?: string;
    viewMode?: GraphViewMode | GraphViewMode[];
    minNodes?: number;
    maxNodes?: number;
  };
  strategy: LayoutStrategy;
  layers?: LayerSpec[];
  hierarchy?: {
    predicate: string;
    direction: 'down' | 'up';
    /** 被依赖方在上，还是依赖方在上 */
    sinkAtTop?: boolean;
  };
  clusters?: {
    by: 'group' | 'type' | 'community';
    maxClusters?: number;
    representatives?: number;
  };
  labels?: {
    mode: 'all' | 'topN' | 'smart' | 'cluster-only';
    topN?: number;
    hideOnZoomBelow?: number;
  };
  edges?: {
    hideKinds?: Array<'structure' | 'asserted' | 'inferred'>;
    dimOpacity?: number;
    crossLayerOpacity?: number;
    labels?: 'hover' | 'always' | 'never';
  };
  fit?: {
    padding?: number;
    maxZoom?: number;
    includeLabels?: boolean;
  };
}
```

### `agent_task` 的 profile 示例

```ts
const AGENT_TASK_DIFF: GraphLayoutProfile = {
  id: 'agent_task/diff',
  match: { domain: 'agent_task', viewMode: 'diff' },
  strategy: 'semantic-layers',
  layers: [
    {
      key: 'agent',
      label: 'Agent 执行者',
      match: { typesAny: ['agent'] },
      axis: 'x',
      at: 0.17,
      orderBy: { by: 'degree' },
      labelPlacement: 'right',
    },
    {
      key: 'task',
      label: 'Task 任务',
      match: { typesAny: ['task'] },
      axis: 'x',
      at: 0.5,
      orderBy: { by: 'topo', predicate: 'depends_on', direction: 'down' },
      labelPlacement: 'below',
    },
    {
      key: 'capability',
      label: 'Capability 能力',
      match: { typesAny: ['capability'] },
      axis: 'x',
      at: 0.83,
      orderBy: { by: 'degree' },
      labelPlacement: 'left',
    },
  ],
  labels: { mode: 'all' },
  edges: { crossLayerOpacity: 0.55, labels: 'hover' },
  fit: { padding: 28, maxZoom: 1.1, includeLabels: true },
};
```

当前硬编码的 `applyReadableDiffLayout` 应收敛成 `semantic-layers` 策略 + 这一份 profile；行为不变，但领域知识从组件移到配置。

---

## 5. 自动推导规则

### 5.1 语义分栏

适用：没有显式 profile，但 `types` 或 `graph_groups` 能形成 2–6 个稳定组。

1. 按 `graph_groups` 优先分组（覆盖率 `已分组个体 / 个体总数 ≥ 0.6` 且个体数 > 0）；没有则按 `types` 的短名分组。
2. 计算组间边方向：如果 A 组指向 B 组的边显著多于反向，A 放左侧/上方。
3. 组数 ≤4 用横向分栏（x 轴）；>4 用纵向分层（y 轴）。声明层生成后由 `appendResidualLayers` 按 `individual → class → property` 补齐未命中节点（group 推导的个体标「未分组个体」、其余标「其他个体」，类标「类（结构定义）」，属性标「属性」）；key 用 `__residual_*` 并在冲突时递增 `_2`、`_3`，追加后按总层数重算 `at`。显式 profile 不补层。
4. 组内按度数排序；如果组内有 DAG 谓词，再按拓扑深度排序。
5. 自动推导 profile 标记 `autoGrid: true`，用绝对间距网格排版：列距 96、行距 72、块距 48；y 轴横带 `cols = floor((width-144)/96)`、row-major 填格并自上而下堆叠居中；x 轴竖栏 `slot = (width-144)/L`、`subCols = max(1, floor((slot-6)/96))`、column-major 填格，各栏中心对齐槽中心；溢出交给 `fitWithProfile`。
6. 不猜具体类名；所有匹配都来自数据或领域配置。

### 5.2 层级图

适用：类层级、`part_of`、`depends_on`、`precedes`、`causes` 等 DAG。

1. 选择候选谓词，计算覆盖率与无环比例。
2. 以最长路径计算深度；多个源点时按深度分组。
3. 同层按度数降序，减少跨层交叉。
4. 回边不删除，降透明并画成弧线；不可强行当树。
5. 类图可组合两条边：`subClassOf` 定类层，`rdf:type` 定个体层。

### 5.3 聚合总览

适用：节点 >40、边 >80，或类型/社区过多。

1. 优先按 `graph_groups` / `types` 聚合；不足 2 簇时用社区发现。`by === 'group'` 时未分组节点按 `node.type` 拆成「类（结构定义）」「未分组个体」「属性」三簇（灰色 `#9aa0a6`），其余视角保留单一「其他」簇。
2. 每簇生成一个聚合节点（104×46），显示簇名和 `N 个节点`；簇标签用深字 `#33455f` 配白底。
3. 簇间边按实际边数聚合，线宽表示数量，默认不标谓词；连线数字为当前视图下全部关系条数（含默认折叠的边），簇条下方常驻说明行。
4. 每簇保留 Top K 代表节点（度数、选中、固定优先）。
5. 点击簇展开：成员区在左、一跳外部邻居在右，各块按 `ceil(sqrt(n))` 网格排布（格 96×64、块距 96、整体居中、块内按标签字典序），大簇溢出交 `fitWithProfile`；一跳邻居只沿非结构边计算，`edgeIds` 仍按全部边收集；保留“返回总览”。

### 5.4 聚焦视图

适用：用户点击节点、搜索、深链 `focus=`。

1. 以选中节点为中心，默认 1 跳；可切 2 跳。
2. 只渲染邻域节点和边，其余隐藏但不删除。
3. 面包屑显示“全图 / 聚焦：xxx”；提供“返回全图”。
4. 聚焦时标签全开，因为节点数已被限制。

---

## 6. 规模阈值

| 节点数 | 边数 | 默认策略 | 标签 | 说明 |
|---|---|---|---|---|
| ≤24 | ≤60 | semantic / hierarchy | 全标；碰撞则降级 TopN | 首屏可完整讲 |
| 25–60 | ≤120 | hierarchy / semantic | Top12；选中/悬停补标 | 保持结构，不追求全标 |
| 61–150 | 任意 | cluster-overview | 簇名 + 代表节点 | 默认聚合，点击展开 |
| >150 | 任意 | cluster-overview + 搜索 | 仅簇名 | 禁止全量 mesh 首屏 |

规则：

- 全标的前提是“碰撞检测通过”。连续 3 次放置仍碰撞，自动降级 TopN。
- TopN 的优先级：选中/固定 > 度数 > 类型枢纽 > 字母序。
- 任何视图都显示“可见节点 / 可见边 / 聚合簇”数量，避免用户误以为看到了全量。

---

## 7. 标签与边策略

### 标签

1. 标签位置由层决定：左侧层标右、右侧层标左、中间层标下；避免标签压在节点上。
2. 标签加白底/描边，允许压在跨层连线上，但不允许压在节点上。
3. `all` 仅用于小图；中图用 `topN`；大图用 `cluster-only`。
4. 选中、悬停、固定节点始终显示标签，不受 TopN 限制。
5. 缩放低于阈值时收标签，高于阈值时按策略恢复；不再用“缩放 ≥1.2 强制所有标签”这类全局规则。

### 边

1. 边按 `kind` 分层：`structure`、`asserted`、`inferred`；每类可独立开关。
2. `semantic-layers` 默认隐藏结构边；`hierarchy` 保留骨架边；`cluster-overview` 只画聚合边。
3. 跨层/跨簇边透明度 0.35–0.55，悬停/选中恢复 1.0。
4. 边标签默认 `hover`；只有 ≤10 条边且用户主动开启时才 `always`。
5. 页脚显示“当前显示 N 条（去重边）”，顶部显示“全量 X / 当前视图 Y”，两者不混用。

### Fit

1. 统一使用 `cy.elements().renderedBoundingBox({ includeLabels: true })`。
2. 缩放后再按真实包围盒 `panBy` 居中，修正标签锚点偏移。
3. 布局完成、标签同步、容器尺寸变化、引导条/图例开关后都要重新 fit。
4. `maxZoom` 默认 1.1，`padding` 默认 28；窄屏可降到 0.9，但不裁切。

---

## 8. 后端配置建议

为了让新领域不修改前端代码，布局 profile 应优先来自领域配置。`config.json` 顶层 `graph_layout` 与 `semantic` 平级（#666）：

```json
{
  "semantic": { "…": "…" },
  "graph_layout": {
    "default_view": "materialized",
    "profiles": {
      "diff": {
        "strategy": "semantic-layers",
        "layers": [
          { "key": "agent", "match": { "typesAny": ["agent"] }, "axis": "x", "at": 0.17 },
          { "key": "task", "match": { "typesAny": ["task"] }, "axis": "x", "at": 0.5 },
          { "key": "capability", "match": { "typesAny": ["capability"] }, "axis": "x", "at": 0.83 }
        ],
        "labels": { "mode": "all" }
      }
    }
  }
}
```

- 配置里的 profile 按 `viewMode` 键取，`id` / `match` / `strategy` 可省；缺 `strategy` 时按 `layers` / `hierarchy` / `clusters` 推断。
- `examples/agent_task/config.json` 已迁移完整的 `diff` 三栏 profile（`default_view` 仍为 `materialized`，三档视图切换不变）。
- 后端经 `GET /api/domains/current/guide` 的 `runtime.graph_layout` 下发，SDK 提供 `graph_layout_config(adapter)` 统一取数；`graph_layout` 非对象时加载即报错。
- 导入的本体（`domains/imported.py`）没有领域包配置，`runtime.graph_layout` 返回 `{}`，前端也忽略误传配置；通用模式（上传本体）同样返回 `{}`。
- `domain scaffold` 生成的骨架自带 `materialized` 的类 / 个体两栏 profile，新领域开箱即可自动分层。

前端解析顺序（`resolveLayout`）：

1. 用户聚焦（选中 / 搜索 / `focus=`）
2. 用户手动布局（`manualStrategy !== 'auto'`）
3. 当前领域 `graph_layout.profiles[viewMode]`（导入态忽略）
4. 前端内置 profile（迁移期兼容）
5. 自动推导：`graph_groups` 语义分栏 → `hierarchyScore ≥ 0.6` 层级 → 导入态类 / 个体分层 → `types` 分栏
6. 安全降级：大图聚合总览 / 小图力导向 / 表格总览 / 空图

后端未声明时，前端不能猜类名，只能按 `types` / `graph_groups` 做通用分组。

---

## 9. 落地改造

### 文件拆分

```text
src/lib/graphLayout/
  types.ts                 # GraphLayoutProfile / LayerSpec / GraphLayoutConfig
  profiles.ts              # 内置 profile（agent_task/diff，迁移期回退）
  preferences.ts           # 手动布局覆盖：按 domain + view (+ workspaceId) 记忆，可恢复 auto
  infer.ts                 # 快照规范化、hierarchyScore（覆盖率 × 无环比例 × 方向一致性）
  resolver.ts              # resolveLayout：优先级、自动推导与安全降级
  semanticLayers.ts        # 通用分栏/分层推导（group / kind / types）与 Cytoscape 应用
  hierarchy.ts             # DAG 最长路径深度、双层层级、回边弧线样式
  clusterOverview.ts       # 聚合、代表节点、簇展开
  tableOverview.ts         # 无策略匹配时的判定与原因
  ego.ts                   # 1 / 2 跳邻域聚焦与同心圆排布
  graphLayout.test.ts      # 纯函数单测
```

`GraphView.tsx` 只负责：

- 读取 `GraphData` 和当前视图；
- 调 `resolveLayout(input)`（聚焦 > 手动 > 领域配置 > 内置 > 自动 > 安全降级）；
- 执行对应策略，表格总览渲染在 `GraphTableOverview.tsx`；
- 渲染工具条（视图模式 / 搜索 / 布局选择器 / 显示▾ / 页面动作 / 更多）、面包屑（聚焦 / 簇展开）、来源页脚与三计数，以及数值型画布设置 / SPARQL / 检查器交互；
- 在 `.graph-canvas-stage` 舞台内叠加画布右上缩放组与画面左下 `GraphCanvasLegend` 图例卡片（由 `onToggleLegendFocus` 回调聚焦，不再向 `GraphOverview` 上报分层图例）。

### 阶段计划与落地

| 阶段 | 内容 | 产出 | 状态 |
|---|---|---|---|
| P1 | 抽 `types/profiles/resolver`，把当前 diff 迁成 profile | 行为不变，`agent_task/diff` 走配置 | #659 已落地 |
| P2 / P2b | 通用 `semantic-layers` + `hierarchy`（#661 / #662） | 覆盖 materialized / asserted / 类图 | #661–#662 已落地 |
| P3 / P3b | `cluster-overview` + `table-overview` + 展开/返回（#663 / #664） | 覆盖 60+ 节点、未知领域和无结构图 | #663–#664 已落地 |
| P4 | `ego-focus`、搜索、布局选择器、偏好持久化（#665） | 任意图可聚焦，可手动覆盖并恢复自动 | #665 已落地 |
| P5 | 后端 `graph_layout` 配置（#666） | 新领域不改前端 | #666 已落地 |
| 可读性整改 | 残差层 + 分轴绝对网格、簇深字白底与说明行、展开双区网格与「其他」拆簇（#668） | 自动分层与聚合展开无堆叠、标签可读 | #668 已落地 |
| 工具条收敛 | 工具条分组防重叠、显示▾ / 更多收口、分层图例入右栏、单一点击计数（#670） | 多宽度无重叠，画布高度达标，功能守恒 | #670 已落地 |
| 画布浮层化 | 缩放组移画布右上、图例移画布左下可折叠卡片、右栏概览去重、高度链迁舞台（#676） | 多宽度不越界 / 不重叠，折叠可记忆，功能守恒 | #676 已落地 |

后端测试落点：`tests/test_sdk.py` / `tests/test_contract.py`（配置加载与 `graph_layout_config`）、`tests/test_domain_guide.py`（guide runtime 下发、通用模式为空）、`tests/test_imported_domain.py`（导入态为空）、`tests/test_domain_diagnostics.py`（scaffold 骨架配置）。前端：`graphLayout.test.ts` 覆盖纯函数与优先级，`GraphView.test.tsx` 覆盖选择器 / 聚焦 / 聚合 / 表格 / 配置来源，`graphPrefs.test.ts` 覆盖手动映射兼容。

### 验收用例

1. `agent_task/diff`：18 节点 / 44 边，全标、无互压、底部不裁。
2. `agent_task/materialized`：55 节点 / 103 边，层级或聚合，TopN 可读，不出现全量毛球。
3. 纯类图：200 个类，`subClassOf` 层级，默认聚合/分层，展开可回到局部。
4. 任意无类型子图：20 节点，回退力导向 + TopN，不崩溃。
5. 有环图：30 节点，回边降透明，不丢边、不误判为树。
6. 无结构图：单稠密块、0 边、标签缺失三种 fixture，输出表格总览，不自动出毛球。
7. 1440 / 1024 / 768 三档：无标签互压、无底部裁切、页脚口径一致。
8. 视图切换、重置、引导条展开：布局和 fit 不退回毛球。

### 验收标准

- 首屏没有任何两个标签重叠；底部节点和标签完整可见。
- 节点 >60 时，首屏可见节点数不超过阈值，且明确显示聚合数量。
- 无结构图不自动出全量图，明确进入表格总览，并保留“尝试画图”入口。
- 每次布局都能在页脚/图例看到策略名，例如“分层：Agent / Task / Capability”，并标明“自动”或“手动”。
- 手动选择布局后按 domain + view 记忆；选择“自动”能恢复系统策略；策略不适用时有明确提示。
- 用户从全图进入聚焦再返回，布局和筛选状态可恢复。
- 新增领域只需加 profile 或后端配置，不改 `GraphView.tsx`。

---

## 10. 风险与边界

1. **自动推导会误判。** 没有类型或谓词语义时，层级分数可能把网状图当树。对策：阈值 0.6、回边保留、布局说明可切换。
2. **聚合可能“假匹配”。** 单稠密块或低模块度图即使能聚类，也没有可读结构；此时必须回退表格总览，不能为了出图而聚合。
3. **聚合会隐藏细节。** 必须显示聚合边数量和“展开”入口，不能把聚合图当全量图。
4. **性能。** 200+ 节点不要每次标签切换都重跑布局；布局结果缓存，标签和样式独立更新。
5. **配置漂移。** 领域本体改了类型名，profile 会失配；需要配置校验和回退测试。
6. **手动覆盖可能选出不可读的布局。** 必须提供预览、适用性提示和“恢复自动”，不能把手动选择当成永久正确。
7. **“所有图谱”不等于“所有图都同一种布局”。** 方案保证的是覆盖和降级，不是统一形态。

---

## 一句话

**把“三栏”降级为 `agent_task` 的一个 profile；把通用能力做成“自动策略选择器 + 语义分层/层级/聚合/聚焦四类可读布局 + 力导向与表格兜底”，手动布局只作为可恢复的覆盖。**
