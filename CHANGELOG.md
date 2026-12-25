# Changelog

本项目所有重要变更记录于此。格式遵循 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)，
版本号遵循[语义化版本](https://semver.org/lang/zh-CN/)（SemVer）。

## [Unreleased]

### Fixed

- **`explain_proof` 补齐规则层归因与字面量客体解析（#776）**：`apply_rules` 非 `dry_run` 时把完整派生三元组→规则文件归因挂到引擎（不受报告展示上限截断），`reasoner/proof.py` 对 SHACL `sh:SPARQLRule` 产物按 `rules/manifest.json` / 规则节点归因到规则 id（如 `R1` / `R2a`），返回 `rule`、`axioms`（`sh:SPARQLRule` + 规则文件）与非空 `premises`（回查 CONSTRUCT 顶层 WHERE 匹配边，`source` 仍按 raw/g 区分 asserted/derived）；客体支持布尔 / 数值 / 带类型 / 引号 / N-Triples 字面量解析（`true`、`true^^xsd:boolean`、`"true"^^xsd:boolean` 等价），`cert_valid(dev_agent, true)` 不再误判 unproven；图中不存在的三元组仍 `unproven`，OWL 四类分支输出与 `reasoner/` 领域无关边界不变；示例包规则层 43 条（含三个布尔谓词 10 条）逐条可证。
- **`rules check` 增加规则文件实际产出与 manifest 双向对账（#777）**：静态解析 `home=rules` 规则文件内生效 `sh:SPARQLRule` 的 `sh:construct` CONSTRUCT 模板谓词，与 `manifest.json` 的 `produces` 双向比对，新增 `undeclared_produces`（文件产出未登记谓词）与 `declared_not_produced`（声明谓词文件未产出）两类 diff，与既有 `bad_produces` 并存；`home=owl` / `home=adapter` 与 `status=planned` 不参与文件级对账；示例包保持 `ok: true` / `diffs: []` / counts 9/7/8，P1 / P2 型扰动退 1。

## [0.15.5] - 2026-12-23

### Added

- **已安装领域包与导入本体的整体导出及跨环境导入（#770）**：新增 `GET /api/domains/{name}/export-bundle`、`GET /api/ontology/workspaces/{workspace_id}/export-bundle`（均支持 `include_metrics` / `include_runs` 裁剪并写入 `manifest.options`）与 `POST /api/migration/import-bundle`（multipart `file`，`confirm_overwrite` 显式覆盖，`preflight=true` 只预检），全部仅 ADMIN；导出生成 `manifest.json` + `package/` + `workspace/`（导入本体仅 `manifest.json` + `workspace/`）的单 zip 迁移包，逐文件 sha256 与 `package_content_hash` / `materials_fingerprint` 校验一致，排除 `releases/`、`cq_ci/`、`__pycache__/` 等派生物；`domain-bundle` 导入严格按「校验包契约 → 先还原工作区 → 再安装激活包体」执行，首次 CQ 访问不会再从 `cq_tests.json` 播种覆盖并在报告中保留 `cq_set.json` / 业务资产，导入后成为当前生效领域；`imported-workspace-bundle` 按原 `workspace_id` 还原到导入本体列表、不触发同内容复用、不自动切换当前工作区；同名冲突 409 `BUNDLE_CONFLICT` 且 `confirm_overwrite=true` 覆盖前备份旧目录，篡改 / 路径穿越 / 符号链接 / 超限 / 契约失败 / `meta.json` 哈希不符分别返回结构化 `BUNDLE_*` 错误且运行态零变更；领域包页头新增「导入完整迁移包」（仅管理员）三步弹窗，已安装详情抽屉与导入本体行内「更多」新增「导出完整迁移包」与对照说明，导出弹窗列出资产清单、可裁剪指标 / 回归并写明不包含项与还原形态；既有「导出知识」、领域包 zip 导出、源文件导出与上传 zip 安装通道保持不变（端点数 188→191 / OpenAPI path 157→160）。

### Fixed

- **领域包中心「导入本体」「安装记录 / 审计」工具栏单行化并删重复标题（#771）**：「导入本体」删除工具栏左侧重复页签语义的标题，搜索 / 来源 / 测试残留筛选与「刷新 / 导入 OWL」移入同一 `.domains-tab-toolbar` 同行排列并移除 `.domains-imported-filters` 的底部外边距；「安装记录 / 审计」删除左侧重复标题，toolbar 改为右对齐使包名筛选 / 筛选 / 刷新保持原右侧位置；≤880px 沿用既有纵向堆叠规则；页签标签、页面标题、路由与列表 / 筛选 / 分页行为不变，无服务端改动（端点与 path 数量不变）。
- **本体编辑页右栏改「选中类概览」，属性可点击定位到中间清单（#773）**：右栏 `aria-label` 与标题由「属性面板」改为「选中类概览」，标题下新增「此处仅速览；点属性可定位到中间清单，编辑请在中间进行。」说明；对象属性 / 数据属性行改为可点击按钮，点击后中间工作区切到对应分类、搜索框预填属性 id、按需展开目标卡片（已展开不折叠、其他卡片折叠态不变）；未选中类空态、全局计数、只读副本保存禁用与中间清单编辑/保存/撤销重做行为不变，无服务端改动。
- **本体编辑页首行统一显示当前文件名（#774）**：`ontologyDisplayName` 统一文件名来源，编辑页首行副标题改为「文件名 · 类数量口径」（含 27 / 26 与 `owl:Thing` 说明），导入只读副本文案「导入的本体 · 只读副本，保存已关闭」并入首行；删除第二行「当前文件」整行及 `.ef-context-file` 死样式，仅保留默认收起的「这次保存会发生什么」。

## [0.15.4] - 2026-12-23

### Changed

- **训练现场「全部事件记录」服务端分页（#766）**：`GET /api/domains/current/cq/timeline` 新增 `offset` 参数（默认 0，负值 422）并返回 `total` / `offset`，`cq.training_service.timeline()` 在按时间倒序后按 `offset` / `limit` 切片（`limit` 仍默认 200、上限 1000），未归属业务事件与体验埋点统计仍在切片前按全量口径计算；训练页「全部事件记录」固定每页 20 条改为逐页请求，复用 `.domains-pager` 展示共 N 条 / 上一页 / 第 X / Y 页 / 下一页 / 每页 20 条，切换类别或轮次回到第 1 页、当前页越界自动回退最后一页、无记录时不渲染分页条；不新增 REST 路径（端点 188 / OpenAPI path 157 / MCP 工具 72 不变）。
- **CQ 集页复评修复（critique 23/40）**：① 不匹配与恢复——题集/当前本体不匹配时概览主按钮改为「按当前本体重新生成候选题」，「评估本轮」降为次按钮并在确认弹窗首行警示结果可能为 0 分；题目页合并为单条「题集健康」状态条并内嵌生成动作、隐藏重复的未评估判定徽标；定位失败改为中文独立错误块并支持「重试定位」；② 概览四个「定义」由裸 hash 链接改为按钮，展开并滚动到对应术语（新增题量 / 待裁定 / 未对上本体定义、链接带 `aria-label`），不再跳到 404；③ 概览第四格明确标题「本轮通过率」，本轮状态与上次批次拆到 meta 行，去除 0/2 乱码换行；移除「服务启动时间」文案与术语表 `fresh` 英文；④ 训练页收敛实心蓝（页头评估本轮改次按钮、看板逐题处理与推荐项改次按钮 + 强调边框），删除未触发时常驻的「熔断说明」，授权文案改为「跳过逐条确认但提交仍显示确认条」，依据来源折叠；390 隐藏 0 值 KPI；⑤ 统一评估动作名为「评估本轮」，清理「页头『发起评估』」与 `blocker` 英文；题目页列表/详情限高避免首屏列高失衡与页脚重叠，修复 390 页头品牌被导航裁切。
- **CQ 题目页首屏空间布局整改（#759）**：题目页页头收成单行（标题「CQ 集」，仅保留「CQ 集 › 题目」面包屑，不再渲染副标题与英文缩写），tabs 与主操作同一行，轮次条并入页头同行紧凑指示器；移除后置纵向覆盖样式，恢复工具栏 row 设计。列表与详情上移，状态压缩为一条紧凑带；质量明细与可交付漏斗合并为单个默认折叠的「质量与交付明细」（保留本轮未评估 / 上次可交付口径）；交付判定改为列表头内默认折叠的结论徽标，展开显示完整判定、差额与「请求智能体生成候选题」；来源统计收成列表头一行筛选 chip（保留「只评估该来源」）；题目提及盲区、质量明细与变更记录后置到题目主体之后，展开不挤动列表；异常提示（notice / error / mismatch / partialErrors）置顶常显，功能不减少。
- **审计表格服务端分页与包名过滤（#756）**：`GET /api/domain-projects/audit` 改为服务端合并全局审计、安装 / 激活记录并按既有 id 规则去重、时间倒序后分页，新增 `offset` / `package` 参数（`limit` 默认 50、范围 1–200），响应为 `{ entries, total, limit, offset }`；`domain_center.store.list_audit` 新增 `offset`。领域包「安装记录 / 审计」表格首屏单请求只取一页 50 条，移除 N+1 领域审计请求、客户端聚合与 400 条硬截断，新增上一页 / 下一页 / 当前页 / 共 N 条 / 每页 50 条分页控件与包名过滤，过滤重置页码且越界页自动回退；端点数 188 / OpenAPI path 157 / MCP 工具 72 不变。
- **领域包筛选控件与无效信息整改（#755）**：已安装与导入本体筛选条件的标签与下拉 / 输入控件改为同行居中排列（≤880px 仅允许筛选组之间换行、组内不拆行）；删除项目页「Web 不做 IDE：……」维护者视角说明句，保留「新建项目 / 刷新 / 安装已有包」与项目卡片；鉴权模式提示从领域包页移到接入页，名册 / 岗位 / MCP 配置三屏在页头之后、页签之前共享展示，文案改为使用者口径（本机可信模式提示 MCP 地址与项目级 AGENT_TOKEN；双 token 模式提示 ADMIN_TOKEN 与项目级 AGENT_TOKEN，不出现环境变量名）。

### Fixed

- **CQ 页「更多」浮层与三视图页签位置整改（#768）**：「更多 ▾」面板从 `<details>` 内绝对定位改为挂到 `document.body` 的固定定位浮层（portal），按触发按钮视口坐标定位（右边缘对齐、下方 4px、下方不足向上翻转、水平越界夹回视口内），`z-index: 65` 高于页内浮层与吸顶条，最大高度 `calc(100dvh - 120px)` 并内部滚动；打开后焦点进入首项，Esc 关闭并回到触发按钮，点击外部关闭；与「导出 ▾」互斥，三页签面板内容与回调原样保留；「概览 / 题目 / 训练」页签从 `.cq-tabs-row` 拆出为 `.cq-views-nav` 并置于 `.cq-toolbar-ia` 首个子元素，首行最左、不与动作按钮混排，1280 以下允许换行；删除页签之后重复页签语义的标题区（`CQ 集`、`能力问题 · Competency Question`、`› 概览/题目/训练` 与副标题「把业务问题写成可被本体验证的题集」），仅保留 `.cq-head` 动作容器；统一页签组到右侧首个按钮间距为 16px（`.cq-toolbar-ia` 列间距归零、`.cq-views-nav` 右边距 16px），动作按钮间距（含组间）统一 8px；不新增服务端端点（188 端点 / 157 path 不变）。
- **CQ 题目页双栏独立滚动（#764）**：`.cq-body` 改为按视口剩余高度定高（`calc(100dvh - var(--cq-chrome) - 16px)`）、两栏 `align-items: stretch`，`.cq-list` / `.cq-detail` 占满栏高并各自独立滚动（`overscroll-behavior: contain`、细滚动条），移除列表 `64vh` 与详情 `72vh` 硬上限；滚动列表到底不再带动整页与详情，反向亦然；点击列表行切题与上一题 / 下一题按钮切题后详情滚动同步复位顶部；整页仍可向下滚动访问后置「质量与交付明细」、题目提及盲区与变更记录；≤900px 保留单列流式布局，不套定高与滚动隔离。
- **CQ 题目行两行卡片布局（#765）**：题目行收敛为左侧圆点 + 右侧两行内容块：第一行短号与题干同行（题干超长省略并保留 `title` 全文），第二行预期答法类型、徽标（本轮有动作 / 本轮已回归 / 含本体标识符 / 可交付题）与毕业 / 缺失状态 chip 左对齐横排可换行；移除原右侧 meta 竖柱与右对齐状态行，选中行增加左侧主色标条，≤720px 题干两行截断与 #310 毕业 / 缺失语义保留。

## [0.15.3] - 2026-12-21

### Added

- **概览首次起步条与当前领域空态（#736）**：概览顶部（待办之前）新增「开始 / 继续」区块：无项目时给「新建领域包」primary /「导入已有 OWL」secondary /「查看示例领域」link，有项目时给「继续上次：项目名 · 下一步：动作」+「新建领域包」；按真实主线展示四步 `选择/新建领域包 → 资料入库并抽取 → 建 CQ 并训练 → 本体打磨与质量` 并各带 CTA；心智模型 `一个领域包 = 本体 + 资料 + CQ + 能力/工具` 全页出现一次。`GET /api/home/status` 新增当前领域级 `domain_empty` 与 `sample`：`empty` 按当前领域判定，浏览事件（`workbench_viewed` 及后续 `*_viewed`）不计入 `cq_events` 内容信号，MCP 会话按当前领域过滤，其它领域的导入工作区不再压掉当前领域起步引导；内置示例领域显示「示例」标签并提供「从空白开始 / 清空示例」出口。`领域包 > 开发中` 按钮层级改为「新建项目」primary、「安装已有包」secondary；空态与工具栏统一「从领域包模板新建」。
- **项目阶段与导入/卸载/任务包状态可视化（#740 / #743 / #746）**：项目阶段新增 `skipped`，直接提交产物时交接显示「已跳过（直接提交）」、开发显示「已完成」；项目详情顶部固定「下一步」卡（一句原因 + 唯一 primary 动作），退回/拒绝且有上一轮反馈时下一步指向交接、重新提交进入验收后仍指向验收，阶段条只做导航；已激活项目默认展示「已激活 / 无待办」摘要，不默认打开 06 发布生成表单。导入本体列表按「名称 + 内容 hash」去重并提供「另有 N 个副本」展开，新增 `source_category`（示例 / 测试 / 业务）标签与 `content_hash` / `current_content_hash` / `source_type` / `package_name` / `updated_at` 透出，默认按最近导入排序、显示 5 条、来源筛选、搜索、展开全部，测试残留默认折叠，行操作收成主操作「查看 / 切换」+「更多」。已安装详情按 `detail.name === info.current` 区分「当前生效 / 已安装，未生效 / 历史激活过」，当前领域卸载给出切换下拉 +「切换并卸载」或唯一领域不可卸载说明与安装/导入入口；非当前领域输入框上方显示「输入完整包名后可卸载」，未匹配按钮显示「输入包名后可卸载」、匹配后为「卸载（会先备份）」，点击后弹出含包名 / 版本 / 备份位置 / 资料保留 / 影响的摘要确认，`DOMAIN_ACTIVE` 409 映射为可读路径。
- **逐题处理向导（#744）**：CQ 训练「逐题处理」改为一次一题向导：有待裁定题时首屏自动进入向导（退出后不再自动拉回），顶部显示 `第 x / N 题` 与「处理完这题会发生什么」，只展示题干、为什么问你、推荐动作与一个 primary 按钮；其他回答方式 / 暂缓 / 依据说明 / 技术细节与阶段历史折叠，提交后仍留在向导并切到下一题，暂缓保留并说明不会跳过待裁定统计；题看板作为「查看全部题目」入口保留总览，卡片默认折叠、点击进入向导；上一题 / 下一题 / 退出向导不丢当前题。

### Changed

- **领域包命名、导航顺序与能力地图（#737 / #738）**：一级导航按生命周期重排为 `概览 / 领域包 / 资料 / CQ / 本体 / 接入`（6 入口与 URL 不变）；页面 h1 统一「领域包」，副标题「已安装 / 开发中 / 导入本体 / 安装记录」，页头保留「当前领域包」；`displayDomain` 修复显示名已含 ID 时重复追加「（id）」的问题（概览 / 资料 / CQ 全局生效）；当前领域以 `/api/domains` 为单一事实源，未加载时选择器禁用并显示「同步中」，`domainInfo` 与 `guide` 不一致时主动校正并提示。`capability_cards.json` 能力线与能力卡重排为 `资料与原料 → 抽取与评分 → 题库与训练 → 建模与建议 → 质量与门禁 → 服务与开放`，能力地图默认露前 3 条并标「主线」，展开后后 3 条标「进阶」。
- **接入页项目开发去重与文案收口（#742 / #745）**：`接入 > 名册` 不再渲染项目开发卡片，只保留「项目开发通道的令牌与连接见领域包项目」+ `#/domains/projects` 链接；项目卡片「开发智能体 —」改为「下一步：动作」，未分配显示「尚未分配开发智能体」；全站「从模板新建」统一为「从领域包模板新建」，清理重复 id 文案与「领域中心 / 领域包中心」混用。

### Fixed

- **CQ 题目页「质量与交付明细」与题目行重叠（#761）**：`.cq-page` 在视口锁定滚动容器中会压缩直接子项，导致 `.cq-body` 高度被压到视口内而其列表/详情内容溢出、覆盖后置的「质量与交付明细」折叠条并压住题目行；新增 `.cq-page > * { flex: 0 0 auto; min-height: 0 }` 让顺序占位恢复正常滚动，`.cq-quality-detail` 显式 `position: relative; z-index: auto; clear: both` 消除定位叠加歧义，1440×900 与 1280×800 下折叠条独占一行、展开/折叠不移动题目行，保留 #759 全部信息与操作。
- **领域包说明精简与审计默认每页 20 条（#758）**：删除领域包「安装记录 / 审计」的只读分页实现说明与「导入本体」标题括号及存储 / 排序 / 去重口径说明，仅保留状态与操作入口；审计默认每页 50 条改为 20 条（`GET /api/domain-projects/audit` `limit` 默认值同步为 20，范围仍为 1–200，前端翻页、筛选与总数口径不变），同步更新分页测试与页面断言。
- **状态词典区分待处理、未运行与真实故障（#739）**：拆分健康（正常 / 异常，只用于 MCP 未运行 / 未同步、资料转换失败等真实故障）与工作状态（未开始 / 进行中 / 待你处理 / 已完成 / 未运行 / 已通过 / 未通过 / 已跳过）；`GET /api/home/status` 新增 `quality` 状态，概览质量能力线无历史显示中性「未运行」、通过显示「已通过」、失败显示「未通过」；CQ 待裁定显示「待你处理 N」，待办标题改为「N 类待办 · M 个待处理项」。
- **≤900px 保留一级导航（#741）**：移除 `.app-nav { display: none }`，窄屏保留横向可滚动胶囊条且触控目标 ≥44px、当前页高亮与 `aria-current` 保留；「更多」菜单移除页面导航组，只保留本体文件与系统动作。
- **生成任务包单入口与状态守卫（#747）**：目标阶段删除「生成任务包」按钮只留说明与跳转；交接阶段按状态给唯一主动作（无任务包：生成任务包；有任务包无反馈：复制任务包 primary + 重新生成次要并二次确认；有上一轮反馈：按上一轮反馈重新生成任务包），按钮旁说明「会重新打包目标、7 项说明、资料与契约；不改变已提交产物和已批准结论」与旧包覆盖/时间线历史提示；后端 `plan_project` 增加状态守卫，仅允许 `draft` / `brief_ready` / `planned` 及有 `review_feedback` 的 `needs_fix` / `rejected`，拒绝状态返回 409 `TASK_PACKET_STATE_CONFLICT` 且不改项目字段 / 任务包，允许时时间线 `project.planned` 记录 `from_status` / `reason`。
- **CQ 运行时夹具与领域包种子同步（#750）**：`examples/agent_task/cq_tests.json` 与运行态 `domains/agent_task/cq_tests.json` 补齐 `fixtures`（`edge_today`：`valid_until_today`，`holder=edge_agent_today`，`issued_by=sec_team`），并把种子 `T2-11` 期望同步为含 `edge_agent_today`；引擎按种子在物化前注入 `edge_agent_today` / `cert_edge_today`，`agent_task` 25 题回归恢复 25/25（T2-11 / T2-21 / T2-24 actual 含 `edge_agent_today`，T2-23 为 `true`，`fixtures_applied` 带当天 UTC 日期）；时钟回拨一天时 T2-21 / T2-23 / T2-24 按预期失败。新增 `cq_fixtures.ensure_seed_consistent`：CQ 整集保存（PUT/MCP）与导入校验题集 `fixtures` 与领域包种子一致，旧题集缺少声明时保存按种子补齐；无 `fixtures` 的老包行为不变；同步更新 `cq_ci/cq_test.json` 导出快照与测试。

## [0.15.2] - 2026-12-21

### Added

- **「关于本系统」运行开关与手册环境变量全表（#733）**：`GET /api/health` 新增 `runtime_flags`（`team_p1_enabled` 直接取 `domain_team.team_p1_enabled()` 保持与团队读面同源、`remote_mode`、`admin_token_configured`、`auth_mode`），不新增端点、不改 MCP（188 端点 / 157 path / 72 工具不变）。关于本系统弹层新增「运行开关」区：团队设置（P1）`未启用 · 只读` / `已启用`、远程模式 `未启用` / `已启用`、鉴权方式 `本机可信模式` / `双 token 模式` / `异常态`（`remote-missing-token`），每条给「当前状态 → 它管什么 → 用哪个变量怎么改 / 重启后生效」；`runtime_flags` 缺失时三条一律「未知」不编造，不泄露令牌明文、白名单内容或绝对路径。手册 `04` 新增 4.6 运行开关与环境变量（A 访问与鉴权 / B 数据落点与路径 / C 开发与调试，原 4.6 安全边界顺延 4.7）、`07` FAQ 补「团队设置只读怎么改 / 远程部署要做什么」、附录新增 E 环境变量速查表、`03`「关于本系统」行同步。
- **接入区名册分维重构（#725）**：`GET /api/agents` 升级 `version: 2`，四个维度各算各的、不相加——账本事件（`summary.events`，未归属占比只按事件算）、当前领域 MCP 连接（按客户端名归并 `clients[]`，空名归「未署名客户端」、测试残留整组隐藏，隐藏连接不计入摘要）、其它通道（只给 `other_channels` 按域聚合计数，不列客户端）、项目开发（`project_development` 只读聚合 `domain_center.store.project_development_snapshot()`，不调用 `ensure_team`/`team_view`、不补建团队文件）。名册页改为「账本留痕 / MCP 连接」两组概览 + 范围说明（其它通道可展开按通道计数，`project` 映射「领域中心项目管理」）+ 项目开发只读区（行含团队角色、token 数、提交与校验、提交身份绑定状态，可展开团队角色）+ 事件身份卡（不再产出 session 卡）+ MCP 客户端区（已投产常显、仅连接默认折叠、会话明细限高 280px 可滚动）+ 未归属留痕按组折叠（测试残留 1 组 13 次连接、人类 web 12 条事件，不再出现 13 张卡）；向导连接验证按客户端渲染。`/access/roles` 重写为「智能体与岗位」页（三来源分组不合成总数：项目开发智能体含接入行与「角色只是团队文件里的分配，尚未经 token 校验」提示、七席 0/7 紧凑空态与未归岗位账本身份、仅连接客户端表与测试残留折叠）；MCP 配置页新增只读「项目开发通道（/mcp/project）」区块（只含地址的配置、鉴权与出处、在建项目列表与 token 0 提示、`unavailable` 仅降级该区块），通用完整配置仍只含 `/mcp/ontology` 与 `/mcp/cq`；副标题帮助语与路由页签 / 标题同步更新。
- **仅删源文件后重导入恢复同一工作区（#726）**：`api/workspaces.py` 的 `remove_source` 只删除 `source.owl`，保留 `meta.json` 内容哈希身份（与 CQ 题集 / 跑分 / 审计）；`create` 命中已有工作区且源文件缺失时把源文件放回原目录，重导入同一份字节回到原 `workspace_id` 且 CQ 题数不变；`GET /api/ontology/workspaces` 摘要新增 `source_deleted`，导入本体列表显示「源已删」徽标、CQ 题数仍可读、切换与导出入口禁用；`cascade_cq=true` 全删路径不变。修正 `DELETE .../source` 的 `deleted` / `kept` 文案。
- **训练固化产物与内容来源维度（#727 / #728）**：`domain_center/store.py` 的 `submit_artifact` 新增 `content_origin` 白名单（`agent_dev` 默认 / `training_export`，非法 400 `INVALID_CONTENT_ORIGIN`）与中文标签，新增提交通道 `admin_export`；release entry / manifest 摘要 / 时间线 / 审计 / 安装激活记录透传 `content_origin`（旧数据读侧默认 `agent_dev`）；新增公共 `get_release(project_id, version)`（与 `list_releases` 单条一致，不存在 404）；新增 `submit_training_export(project_id, actor)` 与 `POST /api/domain-projects/{id}/artifacts/training-export`（仅 ADMIN，AGENT_TOKEN 403）：linked 来源从 `source_ref.path` 取源、其余回退运行副本并标 `fallback_runtime`，存在同包名 pending fixation 候选返回 409 `PENDING_CANDIDATES`，资料指纹不一致进 `warnings[]` 不阻断，预校验契约 / 规则清单 / 资料快照失败 400 `VALIDATION_FAILED` 且不落 artifacts，成功写入 `artifact.training_export` 审计（失败也记，含 fallback_runtime / warnings），仍需人工审核才能发布。新增 `GET /api/domain-projects/{id}/releases/{version}/package` REST 流式下载（AGENT_TOKEN 绑定项目可用、跨项目 403、不存在 404、撤回 410、弃用放行、写 `release.downloaded` 审计含 agent_id / role_group）与 MCP 第 14 工具 `domain_project_release_download(version, token?, meta_only?)`（base64 与 REST 同字节、meta_only 只取元信息、超 16MB 返回 `PACKAGE_TOO_LARGE_FOR_MCP` 并提示 REST 端点、无坏 token 结构化错误且不泄宿主路径）；`auth.py` 只把 release 包体 GET 加入 AGENT 只读允许路径，不放宽写权限。
- **训练固化前端入口与文档数字同步（#729）**：项目抽屉版本行显示来源徽标（`training_export` →「训练固化」、`agent_dev` →「智能体交付」），产物行对训练固化产物标「训练固化产物」；admin（本机可信模式）在发布卡可见「下载」链接与「生成训练固化产物」按钮（成功回执含版次 / `fallback_runtime` / `warnings`，失败可见报错；非 admin 不渲染，后端仍 403）；`ACTION_LABELS` 新增 `artifact.training_export` / `release.downloaded`，`client.ts` 新增 `releasePackageUrl` / `createTrainingExport`；文档端点数 186→188、项目管理工具 13→14（合计 71→72），同步 `scripts/check_docs_numbers.py` 与 `tests/test_openapi.py` 路径数 155→157。

- **领域项目包名可保存与命名规则前置（#720）**：`check_domain_name` 收紧为 `^[a-z_][a-z0-9_]*$`（仅小写 ASCII 标识符，保留字 `current` / `imported`；此前的横线、大写、中文、点、空格不再接受）并统一规则文案；create / update / plan 三处写入口前置校验，非法包名统一返回 400 `INVALID_PACKAGE_NAME`；`PATCH /api/domain-projects/{id}` 支持保存 `package_name`（空值不清空、同值不写盘不追加时间线），项目有 release 或 `installed_version` / `activated_version` 时改包名返回 409 `PACKAGE_NAME_LOCKED` 且包名不变（同请求其他字段仍可更新），改名不重写历史任务包与产物；`STALE_ARTIFACT` 文案改为含当前最新版次与提交审核版次的可读句，`code` 与 409 不变。
- **领域中心项目抽屉交互整改（#721）**：包名字段补完整规则提示、本地预检（非法红字并禁用保存）、发布/安装后锁定置灰与「已保存 · 包名 X」回执；抽屉头新增「刷新」按钮（显示刷新中、完成后提示数据更新时间与智能体回填项数，脏表单不被覆盖）；删除未安装项目成功后清空选中、跳回 `#/domains/installed` 并刷新列表，不再出现 404 残留错误；「让智能体补全项目目标」按钮与面板前置到 7 项字段之前；两个「生成任务包」入口补「不改代码、不安装、不发布」说明、空目标拦截与含时间/说明项/资料数的成功回执；交接阶段主按钮收敛为「复制任务包 Markdown（推荐）」，JSON 与项目开发提示收进「其他复制方式」并各带用途与带类型名的复制提示；验收产物列表按提交时间倒序（同时间按编号倒序）、默认 5 条可展开/收起；审核提交前比对最新版次，不一致或 `STALE_ARTIFACT` 时自动更新详情并提示新旧版本、保留意见与证据。
- **安装记录/审计表显示修正（#722）**：删除 `.domains-table td:last-child` 通配 nowrap（操作列改用 `domain-cell-actions`，兼容表说明恢复正常换行）；审计表最小宽 1360px、短列不折行、徽标不断字、包名/操作者单行省略并通过 `title` 显示全文、checksum 单行截断（前 12 位 + `…` 且 `title` 保留全值）、失败原因列限宽 280–420px 自动换行；表头 9 列与排序/截取逻辑不变。
- **导入本体列表行内删除（#723）**：每行操作列末尾新增危险样式「删除」，复用并扩展 `ClearImportedModal` 接收目标工作区：弹窗标题「删除导入本体包」、展示工作区名称/原始文件名/导入时间/大小/CQ 题数/跑分/日志、当前激活行提示会切回默认领域并同步 MCP、默认「仅删本体源文件（推荐）」需勾选知晓、「全部删除」不可撤销、两段确认，行级模式不出现退出导入按钮；成功后刷新列表并触发工作区回调，顶部提示说明 CQ 题集与跑分去留（含 MCP 未同步告警），失败留在弹窗内报错；页头「管理导入数据」入口行为不变。
- **MCP HTTP Host / Origin 白名单可配置（#718）**：`mcp/mcp_server.py` 显式构造传输安全设置并让三端点（含 `/mcp` 别名）共用，新增启动参数 `--allowed-hosts` / `--allowed-origins`（可重复或逗号分隔，追加在默认回环白名单之后、不替换默认值；非法值启动报错退出 2）。**行为变化**：白名单策略与 `--host` 绑定地址解耦，`--host 0.0.0.0` 或局域网 IP 的既有部署升级后未追加 `--allowed-hosts` 会从「无校验」变为握手前 421，需追加实际访问的 IP / 主机名模式（如容器内 `host.docker.internal:*`）；带 Origin 的浏览器类请求未列入白名单返回 403，追加 `--allowed-origins` 即可。启动日志新增实际生效的 Host 白名单；接入设置容器提示同步补 `--allowed-hosts` 放行说明，compose 注释与指南 / 手册补齐容器 / 局域网 / 反向代理与 421/403 排查。
- **MCP 握手说明与开发提示词定位（#716）**：三个 MCP server 的 `initialize` 握手新增 `instructions`：`/mcp/project` 说明只作用于 `AGENT_TOKEN` 绑定的单个项目、不是对话个人助手/无需设定身份、凭证传法（`token` 参数或服务端同机 `ONTOLOGY_AGENT_TOKEN`）、标准调用顺序（先 `domain_project_context`，再读资料补全并在锁定项跳过，打包提交带 `idempotency_key` 并校验，只读工具查其余，安装/激活/审核/发布由人做）；`/mcp/ontology` 与 `/mcp/cq` 也补简短服务说明；stdio 单通道在本体说明后追加「同时注册 cq_ 与 domain_project_ 工具」。通用契约提示改为不依赖任务包的措辞，任务包 `dev_prompt` 与 Markdown「开发提示」段绑定项目编号、名称、建议包名并指示先调 `domain_project_context`；开发规范弹窗改称通用契约并说明必须经「新建项目 → 目标 → 交接生成任务包」绑定项目，按钮/折叠摘要改为「复制通用契约提示 / 展开通用契约提示」；交接面板按钮改为「复制项目开发提示」并说明任务包是完整材料；回填复制内容去掉面向人的接入步骤，改为提示凭证与端点由用户提供并先调 `domain_project_context`；接入设置补充 `token` 参数传法与容器内主机替换说明（客户端配置 JSON 形状不变）。
- **智能体接入引导补齐（#712）**：项目详情抽屉标题栏下方新增通栏「接入设置」常设区（默认折叠、不占七阶段编号、不参与默认落点），展开后含运行态 MCP 端点、按当前访问地址生成的客户端配置 JSON 与「复制配置」、AGENT_TOKEN 有效期 / 签发 / 明文只显示一次 / 列表 / 吊销；02 目标阶段与 03 交接阶段只回指、不再有独立签发入口，03 只保留任务包与开发规范。「让智能体补全项目目标」面板首屏改为「要不要接 → 怎么接 → 接了做什么」三段用户说明（按已引用资料数与未填未锁项数给出条件建议；附「没有可用的智能体，直接在下面 7 项里自己填，效果一样」出路），折叠区只留短指令原文与四个工具名；复制内容改为短指令 + 工具名 + 首次使用先到接入设置配一次，不再内嵌端点与凭证。后端项目详情新增 `mcp_endpoint`（端口与 `_cowork_mcp_config` 同源），前端按当前访问主机替换并支持缺失回落「默认本机地址」。
- **验收阶段可理解性整改（#713）**：验收首屏按无产物 / 校验未通过 / 待审核 / 已批准四态显示一句当前动作与动作链；产物列表说明「每次提交生成新编号，只审最新一份；新提交会清掉上一份的批准，旧包只留档」并标当前待审 / 已批准 / 历史留档；原「交付前检查」拆为验收「审核依据」（T1–T6 诊断与判断材料，不显示发布结论）与发布「发布前检查」（发布前条件逐条通过 / 不通过、六任务条件回指审核依据、已创建 release 标生成后自动成立且不计入发布前就绪）；T1 / T4 / T6 展开显示「判断要点 + 去哪看」，T4 逐条列出待裁定条目 ID / 规则 / 原因；新增只读端点 `GET /api/domain-projects/{id}/artifact-files` 从待审产物 zip 读取白名单文件（规格书 / 题集 / checks.json / 结构对照表），不解包执行、不改运行态。审核按钮改为通过并进入发布 / 退回修改 / 拒绝（终止项目），意见 placeholder 与用途说明对齐；证据区默认折叠；退回 / 拒绝成功后立即显示「反馈已生成」与「复制反馈给智能体」，通过时不显示。后端 `submit_review` 在退回 / 拒绝时把人工意见与机器校验失败项 / 修复建议分存进项目级 `review_feedback`，`build_task_packet` 支持可选反馈并在 Markdown 与 JSON 增加「上一轮反馈」段，交接阶段提示有上一轮反馈并可将按钮切为「按上一轮反馈重新生成任务包」。
- **开发阶段信息收敛（#714）**：开发阶段移除「交接清单」与「交给谁 / 何时交的 / 返回交接内容」等伪字段，改为五态回音卡（未交接 / 等待中 / 无任务包直接提交 / 已收到 / 已批准），按状态显示标题、系统事实（任务包生成时间与已等时长，或当前产物提交时间 / 提交人 / 来源 MCP 提交或界面上传）与去交接 / 去验收 / 去发布主按钮；`completedStages.develop` 改为同时要求任务包与产物，直接提交时开发导航附「未经过交接」提示；开发阶段不渲染通用引导条；交接阶段空任务包时补「生成任务包」按钮（复用既有 plan 接口）。
- **项目目标对话式补全与回填（#708）**：在 #706 六阶段基础上把「准备」拆为「资料」「目标」两个独立阶段（共七阶段：资料 / 目标 / 交接 / 开发 / 验收 / 发布 / 记录；资料正文默认折叠，目标阶段顶部可跳回资料正文，审核证据仍可定位资料）。目标阶段把 4 项「你决定」（项目名 / 包名 / 开发智能体 / 目标）与 7 项「智能体补全 · 可回填」说明字段分组展示：每项带「由智能体补全」徽标、可回填 / 已锁定状态与锁定开关（锁定后只读且保留原文）；回填来源区分「由智能体依据资料 X 回填」与「人工确认」，阶段顶部汇总「7 项中 N 项已回填，M 项已锁定跳过」。新增动作「让智能体补全项目目标」产出短指令、交接阶段签发的 AGENT_TOKEN 明文与 `/mcp/project` 端点及工具清单（不在动作内嵌 ADMIN 签发，无粘贴 JSON 降级通路）。后端：项目顶层新增 `brief_locks`（默认 `[]`，仅人能改，改锁写时间线 `brief.lock_changed` 记录前后值）、`brief_sources` 与 `brief_backfill`；`patch_domain_project` 的 AGENT 分支对 `brief` 字典与顶层散键两条路径按锁过滤并移除 `goal` 白名单（agent 改 `goal` / `brief_locks` 一律 403）；新增 MCP 工具 `domain_project_brief_update`（`/mcp/project` 13 工具）按锁过滤返回 `applied` / `skipped` 并记录回填时间线与来源，`domain_project_context` 增加返回 `brief_locks`。同步更新前端 `DomainsPage` / 测试、`tests/test_domain_goal_backfill_708.py`、MCP 工具清单测试与文档工具数（项目管理 13、合计 71）。

### Changed

- **全局命名与导航收口（#732）**：产品名「本体图谱工作台」改「本体工作台」，副标题改「本体推理 · OWL 2 RL 推理」（OWL 2 RL 术语写法不变）；主导航「领域」改「领域中心」（`href` / `match` 不变），页头下拉标签「领域」改「当前领域包」并补管理面 / 运行态选择器的 `title` 与 `aria-label` 说明；`routeTitle`、OpenAPI 文档页标题与 `frontend/app/index.html` 同步，README / 指南 / CHANGELOG 历史旧称本单不动。
- **开发规范弹窗用户可见文案收尾（#709）**：顶部三句说明合并为两句（「开发交给外部智能体，你在项目页提交它产出的 zip。」+「这页给你三样东西…」），保留交付 zip / 交给智能体 / 不用在线写代码 / 回项目页提交四个信息点，去掉重复的 zip 交付说明；首屏在自动检查说明与按钮之间补两行契约摘要——「必须有：包内本体文件与说明文件（guide.json），并在包入口导出领域标识、一句话说明、两个文件路径和一个适配工厂」与「禁止：引用宿主内部模块；文件路径越出包根或指向符号链接；同一能力重复注册或只声明不实现；zip 含绝对路径或 ..」，覆盖后端契约全部必备导出与禁止项。完整契约 JSON、开发提示与兼容矩阵仍在折叠区且默认关闭；不改后端契约字段、`dev_prompt` / `validation_scope` 原文、MCP 输出与按钮行为。同步更新 `DomainsPage.test.tsx` 首屏断言。
- **项目管理 MCP 工具迁出 `/mcp/ontology`，改挂独立端点 `/mcp/project`（#702，破坏性变更）**：`/mcp/ontology` 不再注册 `domain_project_context` / `domain_project_artifact_submit` / `domain_project_validate` / `domain_project_status`，旧客户端连 `/mcp/ontology` 调用这四个工具会失败，须改连 `http://127.0.0.1:9000/mcp/project`（`/mcp/project` 不设 `/mcp` 别名）；stdio 单通道下项目管理工具与 CQ 工具仍一并并入本体 server。权限矩阵不变（`auth.py` 零改动）：`AGENT_TOKEN` 越权写仍 403 并落 `auth.denied` 审计，不接受 ADMIN_TOKEN 代执行；MCP 会话登记按端点 `endpoint=/mcp/project` 分组。

### Fixed

- **领域中心项目抽屉交互与文案（#731）**：①删除未安装项目改为二次确认弹窗：需键入项目名一致才可确认，取消 / Esc 不发请求，成功后回 `#/domains/projects` 刷新并移除列表项，失败关闭弹窗并沿用抽屉 error 区域展示；②「保存项目目标」按表单归一化前后对比做脏检查：无改动时按钮灰禁并提示「未做任何修改，保存按钮保持灰」，有改动提示「已修改 N 处」，保存成功后清空脏状态；③阶段导航宽 180px、每项改两行结构（序号 + 名称 / 可选副行），tab 内不再塞「未经过交接」提示，提示保留在开发面板；④发布阶段两个生成按钮补说明文案，「生成 release」给前置条件状态行（是否已通过审核 / 是否填版本号），版本号默认预填 `1.0.0`、清空后禁用并在按钮下明文给原因；⑤项目来源无外部来源时降级为一行「项目来源：系统托管（无外部目录 / Git 来源）」+ `<details>`「登记外部来源（高级）」，linked / git 有未同步改动默认展开，`last_error` 始终可见；⑥`can_manage_p1=false` 时不渲染「团队设置 →」，P1 开启后恢复并带 `P1` 徽标；团队模式卡改可折叠块，标题在只读时为「团队模式（当前只读）」并补接入 / 团队语义说明。
- **领域中心首次用户可读性与弹窗交互（#700）**：①全站 28 处弹窗遮罩改主动关闭（× / 取消 / Esc），点外部区域不再关闭：删除所有遮罩上的点击 / mousedown 关闭回调（保留视觉与 `role="presentation"`；`CqGlossary` 保留 `aria-hidden`），缺失的弹窗补接 `useDialogA11y`（Esc、焦点进入与循环、关闭后焦点归还；`CreateProjectModal` / 激活 / 导入保留忙态守卫），`ImportModal` 补标题行与 ×、「新建领域包项目」抽为 `CreateProjectModal` 并补 ×。②开发规范弹窗标题行误用的 `modal-head` 统一改为 `modal-header`（`index.css` 补 `.modal-header h3`），× 回到标题同行右对齐；顶部三句说明改为用户视角动作（最终交付契约领域包 zip、这页给三样东西、不用在线写代码），`dev_prompt` / `validation_scope` / 契约 JSON / 兼容矩阵收进默认折叠区，首屏不出现未解释的 P0/P1/T1–T6/ready。③项目详情文案中文化：`契约校验（P0）`→「自动检查（能否安装）」、`P1 Gate 与 Ready`→「交付前检查」及六件事说明、`ready`→「是否满足进入人工审核的条件：是 / 否」、pass/fail/manual→自动通过 / 不通过 / 待人工确认、`package.zip` 上传给说明并把幂等键收进折叠、token 文案去掉 `project_id` 等研发术语；`loadGates` 忙态 / 报错改为「运行交付前检查」/「运行交付前检查失败」。④Brief 11 个字段去英文键名（保留在 `title`）并各加常驻中文说明，仅「项目名」标「（必填）」；「规则依据」由单行 `input` 改多行 `<textarea rows={2}>` 并提示一行一条，后端 `authoring.build_task_packet` 在该值含换行时按逐行列表输出（跳过空行），无换行保持单行，旧项目单行值回显与任务包输出不变。⑤任务包区补动作链「复制开发提示 → 交给智能体 → 拿到 zip → 回来提交」，Markdown 默认折叠，三个复制按钮留在折叠外。不改后端字段结构与契约内容、不改 MCP 工具名 / 参数、不改弹窗视觉层级与 `dev_prompt` 内代号。同步新增 `frontend/app/src/lib/dialogBackdrops.test.ts`、`DomainsPage.test.tsx` 与 `tests/test_domain_center.py` 回归。
- **artifact validate 反馈质量（#698）**：①`validate_package` 的契约错误改用真实包名上下文（`store.validate_artifact` 传入项目 `package_name` 作为 `expect_name`，无包名时用中性「领域包」），不再把解压暂存目录名 `extract` 当作包名拼进 `create_adapter_ctx` / 宿主 import / guide / CQ schema 等报错；②`_fixes_for_errors` 按具体错误拆细：缺 `guide.json` 时给出「在包根补 guide.json，槽位参照 examples/_minimal/guide.json（guide_version / display_name / summary / scenarios / covers / not_covers / capability_notes / constraints / examples / integrations 必填，空槽位写 [] / {}）」，并单列 `guide_version`、guide 槽位 / JSON、`ONTO_FILE`、宿主模块 import 分支；不再用笼统「按契约修正」同时兜住多类错误。新增 `tests/test_domain_center.py` 覆盖 R2 包名 / R4 guide fixes / 无包名中性回退 / 分支拆分。

### Added

- **项目管理只读七工具与 authoring 契约工具（#703 / #704）**：`/mcp/project` 增至 12 个工具（协作 4 + 只读 7 + authoring 契约 1）。①（#703）新增 `domain_project_materials` / `domain_project_material_read`（接通 REST 已标「智能体只读」的资料正文，`format=raw` 取原件）/ `domain_project_validation` / `domain_project_reviews` / `domain_project_timeline` / `domain_project_releases` / `domain_project_team`，均直调 `domain_center` 既有读取函数，与对应 REST 同项目同 `artifact_seq` 下对拍一致；全部落在 AGENT 已有 GET 权限内，不触碰 `auth.py`、不放开写权限、不提供 `domain_install` / `domain_delete`，沿用 `_ABS_PATH` / `_DROP_KEYS` 脱敏。②（#704）新增 `domain_authoring_contract`，把 `/api/authoring/contract`、`templates`、`compat` 三个只读面合并为一个工具（不绑定项目，只校验有效 `AGENT_TOKEN`；不提供 authoring 写工具）。③（#702）12 个工具的错误统一为结构化 `{ok: false, error: {code, message}}`（无 token / 坏 token / 吊销 token / 未知 material）且不泄露宿主路径；`/mcp/project` 端点 `serverInfo.name=domain-project`、`version` 与 `project_version()` 同源。同步 `tests/test_mcp_project_tools.py`、`tests/test_mcp_startup.py`、`scripts/check_docs_numbers.py` 与文档（README、CONTRIBUTING、指南 06、手册 03/附录/README、平台总览、DESIGN、架构图）。

- **方案 v0.9 验证整改（#694–#696）**：①（#694）团队设置 P1 增加显式 feature gate `ONTOLOGY_ENABLE_TEAM_P1`（默认关闭）：关闭时 `GET /team` 的 `can_manage_p1=false`、`p1_enabled=false` 并提示「当前为 P0 只读；标准/严格属 P1，需显式开启」，`PATCH /team`、`POST /teams`、`POST /team/role-runs` 统一返回 403 `FEATURE_DISABLED` 并写 `feature.denied` 审计；即使 gate 开启，仅 ADMIN 可变更，`AGENT_TOKEN` 仍只读且写端点 403；前端团队抽屉在 gate 关闭 / 非 ADMIN 时不渲染「发起团队变更」与标准 / 严格可点击项，P1 开启后显示「P1 已启用（ADMIN）」并保留二次确认，不再同时出现「P0 只读：是」。②（#695）领域页 IA 收敛为 4 Tab（已安装 / 开发中 / 导入本体 / 安装记录 / 审计），页头副标题改为「领域包中心：已安装 / 开发中 / 导入本体 / 安装记录与审计」；「契约与模板」不再占 Tab，新增页头「开发规范」按钮打开 `DevelopmentSpecModal`（契约下载 / 开发提示复制 / `_minimal` 模板下载 / 兼容矩阵 / P0 只做契约校验说明），新建项目弹窗与项目页复用同一弹窗；旧深链 `#/domains/contracts` 规范化到 `#/domains/installed?devdocs=1` 并自动打开开发规范；移除已安装页列表内重复的「安装领域包」主按钮，顶部只保留一个主入口。③（#696）`AGENT_TOKEN` 持久化 `agent_id` / `role_group`（`issue_agent_token` 可选参数；团队标准 3 组 / 严格 6 角色创建时传入并真实对应各自 Agent）；`GET /api/admin/agent-tokens` 与 `_public_token_view` 返回两字段，旧 token 缺失为 `null` 不报错，明文仍只在创建时返回一次；`Principal` / 鉴权保留旧 `actor` 字段用于审计兼容；前端项目页 token 列表与团队抽屉 token 行优先显示 `agent_id` / Agent 标识，同时保留 `actor` 兼容显示。同步 `tests/test_domain_center_v09.py`、`routes.test.ts`、`App.test.tsx`、`DomainsPage.test.tsx`。

- **方案 v0.9 增量：install / activate 收敛、legacy 包名认领与团队设置（#689–#692）**：①（#689）安装与激活拆成两个独立审计动作：`POST /api/domain-projects/{id}/releases/{version}/install` 只校验 release 并写 `install` record（返回 `install_record_id / release_version / checksum`，不调用 `installer.install`、不产生 backup、不改 `domains/`、不 reload；同一 release 幂等）；新增 `POST /api/domain-projects/{id}/releases/{version}/activate` 才备份旧版、解压替换 `domains/`、跑 L3 / reload 并全局切换，写 `activate` record（`backup_id / health / mcp_sync / from_version / activated`），失败恢复旧领域与 `.installed` 元数据并保留 install record；`POST /api/domains/install` 改为只创建安装记录不自动激活；回滚优先按 release 重装，包体缺失时回退 `activate` 记录中的 backup；`AGENT_TOKEN` 调 install / activate 一律 403 并写审计。UI 项目页把动作拆为「安装（只记账）」与「激活（二次确认：备份旧版、替换 `domains/`、可能短暂中断、失败保留旧版）」，包详情分别展示安装态 / 激活态（仅激活记录显示 `backup_id`），安装向导最后一步改为「创建安装记录 / 待激活」。②（#690）新增 `POST /api/packages/{name}/claim`（仅 ADMIN）：仅当 owner 为 `dp_legacy_<name>` 时允许一次性认领到包名一致的真实项目，更新 `data/packages/index.json` 的 owner 并写 `claim` 审计（`package / from_project_id / to_project_id / actor / result`）；重复认领 / 非 legacy / 目标项目不存在返回 409/400；合成项目保留历史 `legacy=true` release 且仍可读、可回滚，不参与最新版本排序；包详情返回 `legacyClaim / legacy_project_id / claimable_projects`，UI 显示「历史包名待认领」徽标、可认领项目选择框与不可撤销确认文案，非 ADMIN / 远程只读模式禁用按钮并说明原因。③（#691）新增 `GET /api/domain-projects/{id}/team`（P0 只读，返回模板 / 来源 / 锁定时间 / 6 个角色与 Agent / 是否合并 / 是否自审 / 最近 RoleRun / session 数 / token 掩码 / 工作区隔离 / `can_edit=false` 与原因）及 P1 受控端点 `PATCH /team`（首个 RoleRun 前由 ADMIN 切换模板，锁定后 409 并提示新建记录）、`POST /teams`（新建 `DeliveryTeam` 记录、保留旧记录、不迁移已完成 RoleRun）、`POST /team/role-runs`（记录 RoleRun，首次后锁定模板）；严格模板真实创建 6 个 Agent / 6 个 session / 6 个角色级 token，标准模板 3 组，轻量 1 个通用 Agent；所有变更写 `team_template.changed` / `team.created` / `role_run.recorded` 审计；`DomainProject` 只存 `team_template / team_template_source / team_template_locked_at / active_team_id` 与 `brief.compliance_required`，团队记录落在 `teams/<team_id>.json`；项目页新增「团队模式」卡与「团队设置 →」抽屉（模板只读展示、角色与自审表、隔离方式、生效与切换；P1 才出现「发起团队变更 / 新建团队记录」并在执行前二次确认不会重跑已完成角色）。④同步 `tests/test_domain_center.py`、`tests/test_project_materials.py`、新增 `tests/test_domain_center_v09.py`、前端 `DomainsPage.test.tsx`、文档端点总数 179→185 与 OpenAPI 路径数 149→154。

### Changed

- **领域中心项目信息页六阶段重构与文案去 Brief（#706）**：项目详情抽屉由「项目详情 / 资料」两 Tab 改为「顶部身份条 + 左侧 160px 六阶段导航（准备 / 交接 / 开发 / 验收 / 发布 / 记录，`role="tablist"` / `role="tab"` / `aria-selected`，方向键 / Home / End 可切换）+ 右侧约 700px 阶段内容」，只渲染当前阶段；阶段仅作信息分组、不是权限门禁，任何阶段均可点开。原 13 块信息按对象与阶段归属：准备（资料快照与正文、项目目标、团队模式、项目来源）、交接（访问凭证 AGENT_TOKEN、任务包与开发提示、开发规范入口）、开发（无新表单，显示交给谁 / 何时交的 / 等什么 + 返回交接与去验收）、验收（产物与自动检查合并卡片、交付前检查、人工审核，交付前检查顺序在产物之后、人工审核之前并改说明为「检查能否进入发布」、结果徽标「能否进入发布：是 / 否」）、发布（发布版本生成与安装 / 激活 / 更新 / 回滚 / 弃用 / 撤回 / 版本对比，位于版本列表下方）、记录（时间线、项目操作）；每块标注面向对象（你准备 / 交给智能体 / 你来处理结果 / 全程有效），阶段顶部给「你现在可以做什么」引导，任务包 Markdown、资料正文、gate 证据、diff 结果保持默认折叠。默认落点按状态计算（`draft` / `brief_ready` → 准备；`planned` 或任务包已生成但无产物 → 交接，已有活跃 token + 任务包 → 开发；`submitted` / `validating` / `needs_fix` / `ready_for_review` / `rejected` → 验收；`approved` / `installed` / `active` / `rolled_back` → 发布；`archived` → 记录），默认只影响首次打开，同一次打开内手动切换后保持，关闭再打开重新按状态计算；审核证据跳资料正文自动切到准备阶段并选中、滚动定位资料正文。界面文案去 Brief：`brief_ready` →「目标已填写」，区块「Brief」→「项目目标 · 这个包要做什么」，按钮「保存 Brief」→「保存项目目标」，引用按钮 / 摘要改为「加入引用 / 移出引用 / 引用：」，新建项目弹窗与空态提示同步改为项目目标，时间线历史 Brief 文案由前端兼容迁移为「保存项目目标，项目进入目标已填写」。所有信息块按钮原行为、接口调用与启用条件保持不变（approve 仍要求 installable，激活仍要求先安装，删除仍仅限未安装项目）；不改后端字段、状态机、API 与 MCP。同步迁移并新增 `frontend/app/src/components/DomainsPage.test.tsx` 六阶段回归。

## [0.15.1] - 2026-12-18

### Fixed

- **待裁定 CQ 徽标深链落空（#642）**：概览待办徽标「待裁定 CQ」计数来自 `lifecycle.summary.pending_questions`（题级待裁定），落点却是 `#/cq/cases?gap=待裁定`——题集页 gap 筛选键闭集 `MISSING_ORDER` 里没有「待裁定」，点进去恒空。现在徽标落 `#/cq/overview`（CQ 概览「待裁定」数字取自同一字段，再点进训练现场逐题处理），`filter` 元数据同步；`tests/test_cowork.py` 补同源同数回归。
- **训练成果固化落点不校验（#644）**：`domains/fixation.py` 的 `create` / `approve` 此前只校验内容锚点，不校验 `target_file` 位置，候选可指向运行副本 `domains/<name>/…`（批准后成果落进副本、不进源码种子，重装即丢）。现在 `source_dir` 存在时要求 `target_file` 必须在其内（越界抛 `FixationError` 并指明边界，相对 / 绝对路径按 `resolve()` 判定）；`source_dir` 缺省或不存在（老候选）只在 `approve` 结果里带 `warnings`、不阻断。`ontologyctl cq writeback` 同步改为从 `--source` 或安装记录解析源码包，候选落点为源码 `cq_tests.json`；找不到源码目录如实报错不猜。
- **G4 形状引用无校验静默假通过（#643）**：`reasoner/pipeline_gate.py` 的 `_gate_g4` 现在校验形状的 `sh:targetClass` / `sh:path` / `sh:inversePath` / `sh:class` 能否在本体里解析到（RDF / RDFS / OWL / XSD / SHACL 内建词表除外），悬空引用（类 / 属性改名或删除后形状没跟上）判 `fail` 并在 `missing_shape_references` 逐条点名；空形状文件或只有无目标属性形状时如实 `skipped`；同步 `docs/MODELING_GATES.md`。

## [0.15.0] - 2026-12-18

### Added

- **DomainProject 资料快照与发布链路（#686）**：把资料提升为建域项目的一等输入：①项目新增 `input/materials/`（复用 `materials/store.py` 台账与双轨转换，资产根为 `input/`）与 `input/materials/manifest.json`（`materials_id` 排除 manifest 自身、`material_id / filename / sha256 / format / tags / snapshot_path / origin`）；新增项目资料 API `GET/POST /api/domain-projects/{id}/materials`、`GET /materials/{material_id}`、`GET /materials/{material_id}/content`、`DELETE /materials/{material_id}`、`POST /materials/from-domain`（响应统一带 `project_id`；上传 / 从领域复制 / 删除仅 ADMIN / 人工，项目级 `AGENT_TOKEN` 只读，从当前领域复制只读快照后源资料删除不影响项目）。②`brief.json` 正式加入 `materials[]` 与 `materials_policy`（`require_citations` / `allow_supplement`），`task_packet.json` 带资料清单、阅读顺序、证据 schema（`kind=material / material_id / sha256 / locator / quote`）与「建模结论必须能追溯到资料」；提交 artifact 可带 evidence，人工审核校验证据（资料存在、sha256 一致、locator/quote 必填、brief 策略约束）并支持从证据跳转项目资料正文。③提交 artifact 时自动把项目资料快照打入 `package.zip` 的 `materials/` 与根目录 `materials_manifest.json`；契约校验新增 `materials_manifest` 检查（清单文件存在、sha256 一致、路径不穿越 / 绝对路径 / 符号链接、无重复 `material_id`、`materials/raw` 无孤立文件、与 registry 对应、`materials_id` 由包内 `materials/` 重算一致）；`domains/installer.py` 首装 / 覆盖均调用 `validate_integrity()` 并返回真实 `materials_count` 与 `materials_id`，release 安装 / 回滚不迁移当前运行态资料（按 release 恢复资料快照）。④release 记录与 manifest 写入 `materials_id`（brief 声明资料时禁止为 null；由校验通过的包内资料重算）；运行态后续上传资料只标记 `runtime-only`，旧 release `materials_id` 不变，需重新生成 release 固化。⑤UI：资料页新增「引用到建域项目」弹窗（选项目复制只读快照）、项目详情新增「资料」Tab（清单 / 正文 / 来源 / 上传 / 从当前领域引用 / Brief 引用 / 校验状态）、人工审核证据添加与跳转正文、领域包详情新增「资料」区（`materials_id` / 文件数 / 来源项目 / 是否随 release 固化 / runtime-only）、新建项目向导与导入 OWL 创建项目均可选上传资料快照；新增 P1 `GET /api/domain-projects/{id}/gates`（T1–T6 输出 pass/fail/manual，`ready_conditions` 每项带证据）并在项目详情提供只读运行入口。同步 `tests/test_project_materials.py`、`frontend` 组件测试与 `tests/test_openapi.py`（179 端点）。
- **领域包中心与外部智能体开发控制面（#679–#685）**：新增一级导航「领域」（`#/domains` 默认落 `#/domains/installed`，含已安装 / 开发中 / 导入本体 / 契约与模板 / 安装记录五视图，旧 hash 不受影响）。①（#679）已安装表展示名称 / 显示名 / 版本 / 来源 / 状态 / 能力数 / CQ 覆盖 / 最近校验 / 更新时间，点击行打开详情抽屉（身份 / 健康 / 内容 / 版本历史 / guide 预览 / 审计与 P1 生命周期操作）；`GET /api/domains` 扩展 `version/source/health/checksum/owner_project_id/current_release`，新增 `GET /api/domains/{name}`、`/{name}/health`、`/{name}/audit`、`/{name}/export`、`GET /api/packages`、`GET /api/packages/{name}` 与 `GET/POST /api/authoring/contract|templates|compat`（`_minimal` 可下载，P0 只做契约校验）；导入本体独立分组可切换 / 导出源文件 / 以此为起点创建项目，不混入已安装领域包；审计页聚合全局审计、各领域审计与安装记录。②（#680）新增 `domain_center/` 存储与薄路由：`DomainProject`（`data/domain-projects/<id>/` 目录布局、timeline、artifact / validation / review / release / install records）与 `data/packages/index.json` 全局注册表；`POST /api/domain-projects*`、artifact zip 安全解压（拒绝路径穿越 / 符号链接）、契约校验（`installable` / `fix` + fixes）、人工审核、发布、安装、`POST /api/domains/install` 便捷封装（拒绝无项目裸装）、`from-imported`；安装向导弹窗支持只校验不安装与失败下载报告；`domains/installer.py` 增加 `rollback` / `uninstall` / `prune_backup`，CLI 卸载改为复用安装器实现。③（#681）双 token：`ADMIN_TOKEN` / `ONTOLOGY_ADMIN_TOKEN` 与项目级 `AGENT_TOKEN`（存储 sha256、明文只返回一次、可吊销 / 过期失效），全局鉴权中间件按权限矩阵拦截 401 / 403 并写 `auth.denied` 审计；远程模式缺 ADMIN_TOKEN 拒绝启动，本机可信模式仅允许回环并给出明确启动提示；审计身份只从 token 推导，`submitted_by / validated_by / approved_by / installed_by` 分开。④（#682）项目协作面：brief / 任务包（含 Markdown 与开发提示）、项目级 token 签发 / 吊销界面、时间线与人工审核；MCP 新增四工具 `domain_project_context` / `domain_project_artifact_submit`（强制 `idempotency_key`）/ `domain_project_validate` / `domain_project_status`（按 AGENT_TOKEN 绑定项目，不提供 install / delete，返回脱敏路径）。⑤（#683）版本生命周期：`POST /api/domains/{name}/update`（必须引用已存在 release）、`POST /api/domains/{name}/rollback`（上一版或 `target_version` 任意已发布版本，按 release 包体重装且保留 `package.zip`）、`DELETE /api/domains/{name}?confirm=<name>`（当前生效领域拒绝，卸载前备份）、`deprecate` / `revoke`（撤回不删包体、禁止新安装但允许已安装版本回滚）与版本内容身份对比；UI 包详情启用更新 / 回滚 / 卸载 / 版本对比 / 弃用撤回并提示全局动作影响。⑥（#684）外部目录 / Git 来源：仅 ADMIN 登记（linked realpath 在 `ONTOLOGY_ALLOWED_SOURCE_ROOTS` 内、拒绝符号链接逃逸；git 仅只读远程 clone）、生成只读 `snapshot/` 并自动打包为 artifact，安装只读快照；源变化未同步时提示、源不可达保留最后快照、支持转系统托管。同步更新 `frontend/app/src/api/client.ts`、`routes.ts`、`App.tsx`、新增 `DomainsPage` / `DomainInstallModal` / 测试、`tests/test_domain_center.py` 与 `tests/test_openapi.py`（172 个端点）。
- **图谱画布缩放控件与图例浮层化（#676）**：画布外包一层 `.graph-canvas-stage` 舞台，缩放 4 按钮（放大 / 缩小 / 适应画布 / 重新布局）从工具条与「更多」移出，常驻画布右上竖排浮层（`role="region" aria-label="画布缩放"`，32px，窄容器 44px 触控），「更多」只保留页面动作与元素清单，原工具条断点与 DOM 顺序不变；新增 `GraphCanvasLegend.tsx`，将图例从右栏概览移到画布左下可折叠卡片：节点组（类 / 分组 / 无分组回落个体，带数量、可点击聚焦与 `aria-pressed`；#673 的「未分组（n）」项一并迁入）、关系组（结构 / 断言 / 推理线型）、分层组（`layerLegend` 非空才出现）；支持卡级折叠与三组各自折叠，卡级折叠持久化到 `graphPrefs.legendCollapsed`（仅 true 写入、展开 / 恢复默认清键、旧偏好字段级兼容展开），浮层浅色、宽 196–220px、`max-height: min(60%, 380px)` 内部滚动、拦截指针事件；`GraphOverview` 删除图例块与 `focus` / `onToggleFocus` / `layerLegend` props，页脚去掉图例聚焦指引，`GraphView` 以 `onToggleLegendFocus` 回调替代 `onLayerLegendChange` 上报，`OntologyGraphView` 删除 `layerLegend` state；表格总览 / 空图隐藏整个舞台与两个浮层；高度链迁到舞台（保留画布 520px 无 flex 兜底，≤900 容器舞台 / 画布均保底 360px）；浮层层级 5–10 低于左上既有浮层 29/30 与 overflow 菜单 60；不新增后端请求，不改 #668 几何 / 计数与图例聚焦淡化规则；同步 `GraphView.test.tsx` / `GraphOverview.test.tsx` / 新增 `GraphCanvasLegend.test.tsx` / `graphPrefs.test.ts` / `styles/layout.test.ts`。
- **图谱通用可读布局（#661–#666）**：图谱画布从单一 fcose 升级为「规范化快照 + 布局选择器 + 四类可读布局 + 表格 / 力导向兜底」。①（#661 P2）新增通用语义分栏，按领域 `graph_groups` 或节点 `types` 推导 2–6 栏并按组间边方向排序，无可用 profile 时不再只能力导向；②（#662 P2b）新增 `hierarchyScore = 覆盖率 × 无环比例 × 方向一致性`（阈值 0.6）与层级布局，按最长路径分层、被指向的父类 / 类在上，`subClassOf` + `rdf:type` 组成类上个体下双层，回边不删除而降透明并画 `hierarchy-back` 弧线；③（#663 P3）新增大图聚合总览（>40 节点或 >80 边，按分组 / 类型聚簇、显示簇名与 `N 个节点`、代表节点、簇间聚合边），点击簇展开簇内 + 一跳邻居并提供「返回总览」，页脚常驻「可见节点 / 可见边 / 聚合簇」计数；④（#664 P3b）无结构图不再画毛球：空图给空态，0 边 / 纯术语层（0 个体且 0 业务边）/ 无分组且无高覆盖谓词（小图除外）进入可搜索、可排序的表格总览（节点表 + 关系表），保留「尝试画图」进入力导向并可返回；⑤（#665 P4）新增结果名布局选择器（自动 / 按角色分层 / 按层级 / 聚合总览 / 力导向（全量关系，节点多时慎用）/ 聚焦当前节点，不暴露算法名），手动选择按领域 + 视图（导入态含工作区）存入 `graphPrefs.manualStrategies`，不覆盖间距 / 字号 / 密度三项基础偏好，选「自动」清除覆盖；手动策略不适用时明确提示「当前图不适合该布局，已回退到自动」；选中节点进入 1 / 2 跳聚焦并显示面包屑与返回全图；页脚标注来源（自动 / 手工 / 领域配置 / 内置 / 聚焦）；⑥（#666 P5）领域 `config.json` 顶层新增 `graph_layout`（`default_view` + `profiles[viewMode]`），经 `GET /api/domains/current/guide` 的 `runtime.graph_layout` 下发（SDK 导出 `graph_layout_config`，非对象加载即报错），`examples/agent_task` 迁移既有 `diff` 三栏 profile，`domain scaffold` 骨架自带 `materialized` 类 / 个体两栏配置；导入的本体与通用模式下发为空对象且前端不读取配置，新领域无需改前端即可配置布局。新增 `frontend/app/src/lib/graphLayout/{infer,hierarchy,clusterOverview,tableOverview,ego,preferences}.ts`、`GraphTableOverview.tsx`、`graphLayout.test.ts`，并扩展 `GraphView.test.tsx` / `graphPrefs.test.ts` 与后端 `test_sdk.py` / `test_contract.py` / `test_domain_guide.py` / `test_imported_domain.py` / `test_domain_diagnostics.py`。
- **图谱标签碰撞避让与密度入偏好（#656 G2）**：常驻标签按度数降序做贪心避让（按字号估算标签包围盒、留 4px 间距，重叠则跳过，被跳过节点仍可在悬停 / 选中时显示）；标签密度纳入 #635 画布偏好（键不变 `ontology:graph-prefs`，默认 12，范围 4–60），旧偏好缺 `labelDensity` 时按字段级补 12 并保留合法间距 / 字号，滑杆修改持久化，恢复默认与重置视图回 12；不改视图模式、全部标签开关与边折叠默认。
- **CQ 四术语口径与折叠术语表（#646 P0-2）**：CQ 四个数字定词并写死定义——「回归通过」（单题历史断言通过）、「可交付」（`answerable` 复合条件）、「本轮通过率」（本轮 `pass/total`，未评估显示「—」）、「上次批次通过率」（上次正式评估的 `pass/total` 与日期）；CQ 概览 KPI 改「上次批次 X/Y · 百分比」旁注「本轮尚未评估」，题集页改「可交付 X/Y · 历史回归通过 N · 现有 M 题」，训练页未评估 KPI 显示「— 本轮通过率（尚未评估）」、题卡改「本轮未评估（历史 MM-DD 通过，N 题待回归）」，概览新增四行折叠术语表并为每个数字提供定义锚点。
- **质量页状态带、上次运行与批量出题确认（#647 P1-2）**：质量页顶部新增「质量状态：未运行 · 闸门已配置 4/4 · 最近一次运行：无」诚实状态带（运行后显示通过 / 失败 / 跳过及原因，不伪造通过率）；四闸卡片补「上次运行 / 上次结果 / 耗时」；顶部动作收敛为主「重跑一致性与覆盖」+「导出」+「更多」（口径说明、刷新仍可达）；问题清单默认显示 5 条、分组可折叠并支持搜索；「批量生成 CQ 题目」先确认范围（类数、预计题数、前 5 条预览）；行文案压成「类名 · class · 无 CQ 提及」，「忽略」收进尾菜单。
- **概览首屏重排与能力地图折叠（#647 P1-1）**：概览顺序改为「待办条 → 最近 5 条活动 → 关键状态 3 张卡」，能力地图折叠为「能力地图（6 条）」默认露 3 条并提供「展开全部」，行高 128→72px、入口列只留「打开页面 / 复制工具名」、API 路径与 MCP 工具名收进「详情」弹层；能力地图 6 条入口不减。
- **图谱标签密度与边层次（#648 P1-8）**：图谱默认按度数取前 12 个节点标签（其余悬停或缩放 >1.2 显示），提供「标签密度」滑杆与「全部标签」开关；默认只画结构边，新增「推理边 / 业务边」开关与谓词筛选（一次高亮一种关系）；右侧「图谱概览」改可折叠抽屉默认收起（图例收进「?」），顶部工具按视图 / 搜索 / 显示 / 动作分组；画布「X 条连线（去重边）」与右侧三元组数分开表述；#635 画布间距与字号偏好继续可用。
- **质量页批量出题与忽略理由（#641 P1-9）**：质量视图问题清单支持「批量生成 CQ 题目」（走 `POST /api/domains/current/cq/cases/request` 并提示前往 CQ › 题目）与单条「忽略并记录理由」（理由必填，忽略项连同理由存浏览器本地 `oa.quality.ignored.v1`，刷新保留并可在「已忽略」区恢复显示）；现有「去 CQ」链接与全部动作不变。

- **五对象信息架构与统一导航（#637）**：一级导航收敛为「概览 / 本体 / 资料 / CQ / 接入」五项，共享三层页头（对象导航 / 状态与领域 / 动作）与统一页面标题「视图 · 领域 · 本体图谱工作台」；对象下二级视图统一为可键盘操作的 `ViewTabs`（`role=tablist` / `aria-selected` / 方向键与 Home/End）。新增规范地址与旧地址兼容层（`lib/routes.ts`：`#/overview`、`#/overview/capability/:id`、`#/ontology/{graph,edit,advice,quality,guide}`、`#/materials`（含 `?status=failed` 与 `#/materials/:id`）、`#/materials/extracts?status=raw`、`#/cq`（接受 `#/cq/overview` 别名）、`#/cq/cases`、`#/cq/training`、`#/access/{roster,roles,mcp}`；空 hash / `#home` / `#graph` / `#guide` / `#agents` / `#cq*` / `#materials*` 保留 query 映射到新地址并至少保留两个发布版本；未知地址显示 404 视图与返回概览入口，不静默回首页）。概览页五项待办徽标（待审原料 / 待决建议 / 待裁定 CQ / 资料转换失败 / MCP 未同步）、六行能力地图与最近 8 条按时间倒序活动（新增只读 `GET /api/home/activity`，事件统一经 `process.normalize_event`，无法取得的数据显示「—」不编造 0）；能力卡抽屉地址可分享并支持 Esc / 焦点归还。本体对象壳含图谱 / 编辑 / 改进建议 / 质量 / 说明五视图：图谱保留三态、分组、检视器四区、元素清单（右侧栏第二 Tab）与 SPARQL 九项行为、#635 画布偏好及 `?focus=` 定位；质量视图接通四闸三态（已接通 / 已跳过 / 已关闭，不写未支持的「通过」）、一致性 `POST /api/domains/current/consistency`、最近审计 `GET /api/ontology/audit`、孤立个体、CQ 覆盖度、Markdown / JSON 导出、口径说明抽屉、规则文件与 R 编号锚点。资料对象含资料 / 原料审核，上传收进页头弹窗并保留底部入口指针，失败行提供「重试转换」与「查看原因」；CQ 对象含概览 / 题目 / 训练，工具栏保留「跑一轮评估 / 新增题目 / 导出」与「更多」功能集合，概览保留可复制 `cq_url` 指针；接入对象含名册 / 岗位 / MCP 配置，全站唯一一份完整 MCP 配置落在「接入 › MCP 配置」（旧入口仅保留指针），并承接 #539 实体字段 schema 与内嵌接入向导（第一步不再重复配置）。新增 `AsyncSection` / `ValueOrUnknown` / `PageHeader` 等共享原语与统一动作词表 `lib/copy.ts`；所有既有功能、确认话术与读写语义保留。

- **人机协同入口层 · 工作台首页与状态聚合（#632）**：新增默认落地页 `#home`（空 hash / `/` / 未知 hash 落首页，显式 `#graph` 仍进图谱工作台；页头平级导航与「更多」菜单新增「首页」「智能体名册」）。首页六条能力线卡片（建模与建议 / 资料与原料 / 抽取与评分 / 题库与训练 / 质量与门禁 / 服务与开放），每卡三栏：产物是什么、谁负责干（人 / 智能体双标）、入口在哪；四项状态计数徽标（待审原料 / 待决建议 / CQ 回归失败 / 资料转换失败）点击直达对应筛选视图（`#materials/extracts?status=raw` / `#graph?advice=pending` / `#cq/cases?gap=未通过` / `#materials?status=failed`），只呈现现状、不排序不建议；空态指引仅在空系统出现（传资料 / 导入 OWL / 接入智能体三条平级起步），任一内容生成后整体退场。新增只读接口 `GET /api/home/status`（`api/cowork.py` 的 `home_status`，纯读，计数与各页筛选同口径同数）。CQ 集页、资料页、原料审核工作台与改进建议面板支持上述深链筛选（`#cq/cases?gap=…` / `#materials?status=…` / `#materials/extracts?status=…` / `#graph?advice=…`）。
- **智能体名册（#632）**：只读投影、可重算，`GET /api/agents`（`api/cowork.py` 的 `build_agents`，纯读）。五类卡片穷举：具名智能体 / MCP 会话（未投产 / 已投产）/ 匿名通道桶 / 手工指令 / 空态引导（非身份卡）；human / system / CLI 脚本 / 测试残留（`verify-*` 等）默认隐藏并按组归并展开（仅视图层，偏好存 `localStorage` `oa.agents.hidden.v1`，账本只读）；主指标统一两格（最近落账 + 留痕总数），第三格按岗位动态选、数据面未接入显示「—」；匿名通道桶显示未归因占比。新增 `mcp_sessions.py`：MCP `initialize` 登记会话、工具调用更新，供名册投影。教学层七席岗位视角（训练管家 / 知识获取 / 建模官 / 出题官 / 证据官 / 断言质检 / 裁定放行岗 AU），actor 对齐岗位代号时身份卡显示岗位徽标；裁定放行岗（AU）没有智能体卡、不可委托，指标挂 human 留痕。接入向导三屏：复制 MCP 配置（双端点 + actor 命名约定）→ 连接验证（会话登记亮灯）→ 第一单（领取能力卡示例指令，教学演示不落账）。名册不是权限系统、不做配额，不托管智能体进程。
- **能力卡静态教学卡（#632）**：新增框架级 `capability_cards.json` + `capability_cards.py`（`load` / `list_cards` / `get_card` / `card_names` / `validate`），六张静态卡（定义 / 输入 / 产物 / 验收口径 / 责任分工 / 入口 / 示例指令 / 最小调用序列 / 岗位映射），不做工作区资产、不提供在线编辑。四面暴露同源逐字一致：① REST `GET /api/domains/current/capability-cards`（列表 + `?id=` 详情，支持 `?category=` 过滤）；② MCP 只读工具 `capability_cards(category?)`（无 actor、不留痕，描述写「取能力卡文档」，与 `capability_match` 可区分）；③ CLI `ontologyctl cards list [--category]` / `cards show <name> [--prompt]`（`--prompt` 把示例指令纯文本输出到 stdout）；④ Web 能力卡抽屉（首页「打开能力卡」与名册链接复用）。新增前端组件 `HomePage` / `AgentsPage` / `CapabilityCardDrawer`。
- **文档与测试同步（#632）**：README、CONTRIBUTING、手册 02/03/附录、MCP 指南与架构图、`docs/DESIGN.md` 同步端点数（126）、MCP 工具数（58 = 本体 40 + CQ 18；导入态 30）与能力卡能力面；新增后端专项测试 `tests/test_cowork.py` 与前端 `CoworkEntry.test.tsx`，`App.test.tsx` / `MaterialsPage.test.tsx` / `CqPage.test.tsx` 补深链筛选用例。
- **图谱画布个人偏好（#635）**：图谱工具栏「画布设置」（宽屏直接入口，窄屏 / 较窄画布列收进「更多」菜单）打开左上角浮层，与 SPARQL 浮层同样式且与 SPARQL / 元素清单互斥。节点间距三档（紧凑 40 / 标准 60 / 宽松 90），字号三档（小 10 / 标准 11 / 大 13）；间距只跑一次 fcose 重排并 `cy.fit()`，说明「手工拖过的位置不保留」；字号走 `cy.style()` 增量更新、不重建 Cytoscape 实例也不改节点坐标；窄屏（<480px）沿用 0.6 比例并显示实际间距（如设 60 实际 36）。偏好存浏览器本地 `localStorage`（键 `ontology:graph-prefs`），默认 60 / 11，坏值与非法范围整体回落默认，写入失败静默忽略；「恢复默认值」一次复位两项并移除存储键，不影响「标签」开关、视图模式、选中项与本体数据。新增 `lib/graphPrefs.ts`、`graphPrefs.test.ts` 与 `GraphView.test.tsx`。

### Changed

- **本体 › 编辑页 768 宽可滚动与页头去重**：≤900px 时 `.ef-workspace` / `.editor-props-panel` 同时放开 `overflow: visible` 与 `overscroll-behavior: auto`（此前只覆盖 `overflow-y`，另一轴 `hidden` 把 `visible` 计算回 `auto`，加上 `overscroll-behavior: contain` 吞掉滚轮事件，导致编辑页无法纵向滚动）；页头统一移除面包屑导航（与页头领域选择器、标题、当前激活的对象 Tab 重复），`PageHeader` 保留 props 兼容调用点。
- **图谱布局下拉文案收敛**：布局选择器中的「力导向（全量关系，节点多时慎用）」简化为「力导向」，不再带括号说明；同步更新 `docs/GRAPH_LAYOUT.md` 与测试断言。
- **图谱页复评修复（critique 26/40，main@eb7a15e）**：① 标签可读性——Cytoscape 节点字号在 fit 缩小时按 `1/zoom` 补偿出 11px 屏幕下限，默认标签在语义分层下按每层至少 2 个关键节点分配（剩余按度数补齐），`showAllLabels` 与 TopN 规则不变；② 390 移动端——图谱面板窄屏纵向滚动（`overflow-y: auto`），右栏从 17px 可达（选中项 / 元素清单 / 概览），画廊工具条折行高度 198→148px；③ 图例与配色——页脚新增常驻图例速览（类 / 个体按分组着色 / 断言 / 结构 / 推理新增），推理新增视图节点保留分组色（推理由绿色虚线描边与虚线边表达），图例补「未分组（n）」并把未分组个体回落色改中性灰蓝 `#6b7785`，推理新增三栏在页脚标出 Agent / Task / Capability；④ 口径——横幅把 137→103 写成可见算式「全量 137（声明 93 + 推理 44）· 当前视图 103，折叠 34 条骨架边」，页脚无聚合簇时不再显示「聚合簇 0」；⑤ 检测器/文案——右栏空态与横幅帮助字号提升（`tiny-text` 清零）、`graph-inference-guide` 去嵌套卡、推理横幅改中性信息底、页头副标题 `text-wrap: balance` 消除 390 孤行（`nested-cards` / `straggler` 清零）。
- **图谱默认视图恢复推理全貌与布局 profile 收敛（#659 P1）**：画布默认视图恢复为「推理全貌」（`materialized`，回到 #640 裁定；三档切换与 `setViewMode` 全部保留，清理默认「推理新增」残留文案与测试）；`agent_task` 的「推理新增」三栏讲解布局抽为声明式布局 profile（`frontend/app/src/lib/graphLayout/{types,profiles,resolver,semanticLayers}`，内置 `agent_task/diff`：Agent 左 / Task 中 / Capability 右、任务按 `depends_on` 自上而下、全标签、跨栏推理边 0.55、带标签 fit 28 / maxZoom 1.1），`GraphView` 改由 profile 驱动分栏、标签朝向、样式、图例与重排/fit，异构领域与未命中视图仍走原 fcose 力导向；P1 为纯重构，除默认视图外用户可见行为不变（设计契约见 `docs/GRAPH_LAYOUT.md`）。
- **三元组统一口径与对账行（#646 P0-1）**：`OntologyEngine` 新增单一口径函数 `triple_accounting()`（返回 `declared_file` / `asserted_loaded` / `asserted_in_graph` / `inferred` / `triples`，严格集合恒等式 `asserted_in_graph + inferred == triples`），`/health`、`/guide`、`/diagnostics`、`/api/ontology/materialized` 与图谱 adapter 同源调用；`/health` 的 `inferred_triples` 由 `len(g)-len(raw)` 数字减法改为集合差 `set(g)-set(asserted)`（仓库干净基线 811→831，即入图断言 377 + 推理 831 = 物化 1208，源文件声明断言 397 中 20 条因 BNode 重标识未入闭包；评审环境含运行时夹具时为 382+846=1228）；`materialized.stats` 增加 `triples_source` / `asserted_in_graph`，`graph_export` 增加 `stats`（`declared_file` / `loaded` / `inferred_edges` / `inferred_triples` / `total` / `edges`），图谱连线与三元组分开报数；前端新增共享 `lib/accounting.ts` 与 `TripleAccountingLine`，质量页、说明页、图谱概览统一展示「入图断言 + 推理 = 三元组总数」及口径 tooltip，SDK `EngineProtocol` / `FakeEngine` 同步接口。
- **概览标签与状态列（#646 P0-3）**：`.home-tag` 加 `flex: 0 0 auto; white-space: nowrap` 修复「智能体」竖排；能力地图状态列拆为「状态」（正常 / 待处理 / 未验证三档 chip）与右对齐「数量」两列，「已接入 · 未验历史」改「闸门已接入，暂无历史结果」；待办文案改「待办 N 项」+「监控 5 项」，「第 1 期」移入 tooltip。
- **CQ 单一主动作与统一「更多」（#647 P1-3 / P1-11）**：每页只留一个蓝色主按钮（概览「处理 N 道未达线题」、题目「评估本轮」、训练「跑一轮回归」）；「发起新一轮」收进轮次选择器的「新建轮次…」并说明重置 / 保留范围；概览去掉重复的「去题目 / 去训练」与重复「来源未记录」徽标；三页「更多」统一到页头右侧；题目证据区改锚点 chip + 证据计数并折叠「看依据」，空字段隐藏。
- **编辑页右栏、删除与保存后果（#648 P1-4）**：页头改「27 类（业务 26，含 owl:Thing）」与左栏「类层次 26」同口径；右栏默认选中根类显示 label / IRI / 父类 / 对象属性 / 数据属性，未选中显示「从左侧选择一个类」+ 3 个建议入口，去掉「树限定 760px」实现细节；删除降级为行尾「⋯」菜单 + 二次确认；顶部保存后果收成默认收起的「这次保存会发生什么」。
- **资料页阅读宽度、相对时间与标签 / 删除（#648 P1-5）**：`.materials-markdown` 限宽 760px 居中，表格与代码块自身横向滚动；元信息压成「Markdown · 字数 · 大小 · 上传于 昨天 08:12」，其余进「详情」折叠；新增 `formatRelativeTime`；标签改回车加 chip + 单一「保存标签」；删除收进「更多」+ 二次确认；页头 H2 改「资料库」，副标题改「N 份资料 · M 条待审原料」，MCP 方法列表移入「?」；「提取提示词」仅在已有资料时显示。
- **原料审核空态与术语（#648 P1-7）**：总数为 0 时全宽空态三步（上传资料 → 智能体抽取 → 人工审核）+「去资料页上传」，隐藏筛选与右栏及「提取提示词」；有数据但筛选为 0 保留布局并显示「当前筛选无结果」+「清除筛选」；副标题改「左侧看原文，右侧看抽取结果；可批量采纳、退回或改判」，术语进「?」，总数显示「共 X 条」。
- **岗位 6+1、名册账目与来源中文化（#648 P1-6 / P1-9）**：岗位页按「可委托智能体（6）」3 列×2 行 +「人类保留（1）」整行分组；动作统一「动词 + 目标页」、原始 ID 收进 `title`；`jianmuguan` 规范化为 `jianmoguan` 并保留旧拼写为别名（后端 ROLE_DEFS / 指标 / 能力卡 / 文档 / 测试同步）；七席全空时给页级三步空态；名册账目改「合计 X 条留痕 = 可见身份卡 N 张（V 条） + 默认隐藏 M 张（H 条）」并加堆叠条，未归属留痕单列并分人类 / 系统，百分比标分母；`mcp` / `training_log` 等来源映射中文名，MD/AD/AU 加 tooltip；三个 Tab 副标题按「谁在用 / 七席怎么分工 / 怎么接」区分，设计说明与 actor 约定收进「?」。
- **训练页未评估与已通过措辞（#648 P1-10）**：未评估时 KPI 显示「— 本轮通过率（尚未评估）」，分母为 0 不显示 0%；题卡区分「本轮未评估（历史 MM-DD 通过，N 题待回归）」与「可交付」；已通过题卡写「上次 MM-DD 通过；本轮未评估，暂不可归档」；「待裁定题 X · 已有决策 Y 条」替代「0 决策条件 / N 条决策」；熔断说明收进「?」。
- **P2 打磨（#648）**：页头「生成于」改「数据截至」；404 去除重复 404 文案；CQ「来源未记录」与来源列只留一处；资料页面包屑 / H2 / Tab 去重；`OverflowMenu` 在模态对话框打开时忽略 Esc，质量页「更多」菜单保持触发器挂载以正确归还焦点。
- **五对象首屏与指标口径整改（#639）**：概览能力地图仅保留 `home-map-row` 行类名并启用固定列宽（200 / 210 / 250 / 240 / 100 / 72）与 `table-layout: fixed`，删除旧卡片死样式，单行 ≤120px、六行 ≤760px；修正滚动容器 `.app-main--scroll > *` 与 `.view-tabs` 的 `flex: none; min-height: 38px`，MCP 页 Tab 不再压成 6px 且可滚到底部最小 curl；图谱侧栏区分「推理新增边」（画布连线数）与「推理新增三元组」（`guide.runtime.counts` 唯一事实源），类数量统一为「业务类 26（含 owl:Thing 27）」，名册「留痕总数」补 `trace_total_visible` / `trace_total_hidden` 合计闭合口径（`GET /api/agents` 新增两个只读字段），MCP 工具数继续单源读取。
- **五对象页头、格式化与默认呈现整改（#640）**：页头任何宽度只留主按钮「导入」+「更多」，其余动作按「本体文件」（导入 / 管理导入数据 / 导出 / OWL 源码）与「系统」（重载 / API 文档 / 关于本系统）分组且 13 项动作全量保留；健康状态收成带悬浮说明的圆点；领域下拉选项使用后端 `display_name`（新增 `GET /api/domains` 的 `installed_details`，原始 ID 放 `title`）；新增 `lib/format.ts` 统一 `formatTime`（本地 `MM-DD HH:mm · 相对时间`）与 `displayDomain`（`名称（id）`），替换全站裸 `agent_task` / `+00:00`，CQ 题集显示业务名并保留原始 ID 提示；MCP 未同步原因按「领域不同」与「领域相同但 epoch 旧」分支；图谱默认画布改为 `materialized`（节点标签开、边标签关，三态切换保留），图谱概览常驻 Tab 上方、Tab 改为「选中项 / 元素清单」、未选中给「点节点查看详情」，说明链接改为 `#/ontology/guide`；资料页删除迁移上传指引卡片、页头「上传资料」成为唯一入口，`.md` 默认渲染并可切「原文」，标签改为标题下方 chip 编辑。
- **CQ / 建议 / 编辑 / 质量 / 接入呈现层整改（#641）**：CQ 三视图统一 `PageHeader` + `ViewTabs`，概览改整宽四段（题量 / 待裁定 / 未对上本体 / 上次回归通过率，分母 0 显示「—」；本轮结论；题集清单；下一步）并保留四格式导出、批量处置、轮次动作，评估入口统一为页头「发起评估」；改进建议页主筛选收成三个下拉 +「更多筛选」，空态居中提供「让智能体提交建议（复制 MCP 指令）」与「手动登记一条」，「开轮」改「发起新一轮」；编辑页补上下文与当前文件路径、「生成新文件」为主与「覆盖当前文件」二次确认、树限宽 760px 并加右侧属性面板；质量页「已接入 / 已启用」改灰（运行后才显示绿色通过 / 红色失败与上次运行时间）、问题按「未覆盖 / 闸门失败 / 孤立个体 / 未锚定」分组、保留「去 CQ」链接、「已检查分配 0」改「本次检查 0 条规则」；接入名册 / 岗位设计说明收进「?」气泡并保留一句定位，岗位能力卡改「去质量检查 / 去原料评分」并标目标页，补登记成员与最近操作；原料审核空态改单按钮「去资料页上传第一份资料」、页头只留「提取提示词」；训练页拆分「历史是否通过」与「本轮是否可交付」，等待条改日期 + 相对时间并提供「取消请求」；清理 404 重复入口、面包屑与「正在看」去重、术语提示默认关闭并记住选择、术语别名统一落入 `copy.ts`、待办压成 44px 状态条并标注「第 1 期 5 项」、辅助灰字加深至 4.5:1。
- **默认入口与旧地址统一到五对象路由（#637）**：空 hash / `/` / `#home` 统一落到 `#/overview`（概览），旧地址经兼容层一次性规范化并保留 query；领域展示名在页头与页面标题全站一致（缺失显示「—」），能力卡、资料与 CQ 等旧链接继续可达。
- **默认落地页改为工作台首页（#632）**：打开 `/` 落首页 `#home`，显式 `#graph` 仍进图谱工作台；页头平级导航与「更多」菜单新增「首页」「智能体名册」。

### Fixed

- **图谱工作区工具条防重叠与信息收敛（#670）**：工具条按「视图模式 / 搜索 / 布局选择器 / 显示▾ / 缩放 / 页面动作 / 更多」分组，搜索组改为有下限的填充项（基础 `min-width: 160px`，非搜索项不压缩），容器宽 ≤1120 收起页面动作、≤980 允许折行且不改变 DOM 顺序、≤820 收缩放、≤520 放大 44px 触控，任何宽度下控件不重叠、不越界、搜索框不消失；分辨率实测 1440×913 自动布局画布 533px（≥520）、聚合总览 493px（≥460）。①（D1=A）移除工具条「元素」按钮，右栏「元素清单」tab 承接，堆叠窄屏（容器 ≤900）在「更多」中可达；②（D2=A）分层图例移入右栏概览「图例」折叠区，「显示▾」复用 `OverflowMenu` 统一承载连线标签、全部节点标签、推理边、结构边、业务边、恢复结构优先预设与画布设置（✓ 与 `aria-pressed` 同步）；画布设置面板只留节点间距 / 标签字号 / 标签密度 / 谓词筛选与恢复默认值；③ 布局选择器并入工具条，`.graph-layout-bar` 仅在聚焦 / 簇展开面包屑、簇按钮条或表格返回时渲染，`.graph-cluster-hint` 改作簇条 `title`，删除 `.graph-edge-count` 行并把去重口径并入页脚唯一 `role="status"` 可见边计数（`可见边 N（去重边）`）；④ 菜单 `aria-controls` / Esc 关闭后焦点回触发按钮，「更多」只列当前真正收起的入口；同步 `GraphView.test.tsx` / `OverflowMenu.test.tsx` / `GraphOverview.test.tsx` / `App.sparql.test.tsx` / `styles/layout.test.ts`。
- **图谱展示可读性统一整改（#668）**：自动语义分层（group / kind / type）按 `class` / `individual` / `property` 补齐残差层（group 推导的未分组个体、其他个体、类（结构定义）、属性，key 避撞并按总层数重算 `at`，分组覆盖率 <0.6 或个体数为 0 不再推导 group），自动推导 profile 改用分轴绝对间距网格（列距 96 / 行距 72 / 块距 48，y 轴横带 row-major、x 轴竖栏 column-major，溢出交 `fitWithProfile`），消除画布中列堆叠；聚合总览簇标签改深字 `#33455f` 并新增视图无关的边数字口径与展开说明行；展开簇改成员区 + 邻居区双网格、一跳邻居只沿非结构边，`by === 'group'` 时把「其他」按类型拆成「类（结构定义） / 未分组个体 / 属性」三簇；显式 profile 几何、三档视图及既有功能保持不变。
- **第四轮演示阻塞三项（#656）**：CQ 概览次按钮在本轮未评估（stale / none）时改文案「查看 N 道题（本轮未评估）」，点击只进题集浏览、不再把历史题集全标未达线，题目页质量明细标明「本轮未评估 · 上次可交付 X/Y」，fresh 行为不变；≤900px 图谱画布高度链补下限（`.graph-wrap` 360px、`.graph-shell` 460px、`.graph-col` 560px），768 下画布不再塌陷且侧栏仍在下方，1024/1440 不变。
- **第四轮 P2 打磨五项（#657）**：图谱页脚改「当前显示 N 条（去重边）」与顶部同口径；说明页类计数改主次分离——主指标「类 27」+ 副标注「业务类 26（owl:Thing 不计）」；概览「CQ 与建议」卡主指标改为题量「N 题」，待裁定 / 改进建议保留在副标注（仍 3 卡不拆卡）；质量页规则清单在 `guideError` 时显示「规则清单未取到，无法判断」+ 重试按钮，真无规则层仍显示「当前领域没有加载规则层」；名册「留痕总数」补「实时累计」标注。
- **CQ 本轮 / 历史口径统一与质量三态（#650 P0）**：CQ 概览 / 题目 / 训练统一以 `evaluation.state === 'fresh'` 判本轮，`stale` 只作过期提示；历史批次只取 `resume.last_regression`，「可交付题」不再冒充历史回归；本轮未评估时 KPI 与题卡显示「—」与「本轮未评估，暂不可归档」单句，`0%` 只在 fresh 且分母 > 0 时出现（概览、训练与术语表同步）。质量页一致性检查改三态：仅运行且有规则（`consistent === true && assignment_count > 0`）显示绿色「未发现冲突 · 检查 N 条规则」，`consistent === false` 显示红色冲突，其余（未运行 / 0 条规则 / 接口无判定字段）显示灰色「未判定」并分别说明「没有可检查规则 / 尚未运行检查 / 接口未返回可判定字段」；未运行时全页无绿色通过，Markdown 导出口径一致，状态带补「声明 X · 入图 Y（Z 条 BNode 未入闭包）」差额说明。
- **信息架构打磨项（#650 P1 / P2）**：图谱横幅并列「全量 137（声明 + 推理）· 当前视图可见去重边数」，保留 `materialized` 默认并新增「结构优先」首次预设（折叠结构边、Top12 标签、10 秒三条推理结论引导，会话内记住）与「重置视图」，三态视图 / 全部标签 / 三类边开关与可见边数上报保留；概览关键状态 3 卡前移（资料库 / 原料抽取 / CQ 与建议），活动默认 5 条状态事件并把纯浏览合并为「查看了工作台 × N」，全部动态就地展开；未评估时 CQ 概览主 CTA 唯一为「评估本轮」，处理未达线题降为次按钮；质量问题组头按全量汇总（`未覆盖 N · 当前显示 M` / `已显示全部`），底部展开注明分项条数；岗位卡「查看能力卡」去重折叠为最多一个入口（多张列菜单），「去…」主入口不重复；MCP 副标题与 H3 去设计说明（收进 `?` 帮助）；名册 `mcp` 显示「MCP 通道（未署名）」并保留技术详情；资料列表与详情文件名主行、`mat_0001` 移入次行；指南 / 编辑类数统一「业务类 26（含 owl:Thing 共 27）」；404 文案去发布版本细节。
- **质量页一致性口径改为「分配」（#652）**：一致性检查摘要与 Markdown 导出的 `assignment_count` 口径由「检查 N 条规则」更正为「已检查 N 条分配，未发现冲突 / N 条冲突 · 检查 N 条分配」；0 条分配或无可判定字段时中性显示「当前无分配记录，未执行合规冲突检查 / 状态未知」，未运行保持「尚未运行检查」；三态判定逻辑、四闸配置与导出结构不变。
- **768 / 1024 视口功能阻断修复（#653）**：≤900px 页头「更多」菜单补入复用 `PRIMARY_NAV` 的五对象导航（概览 / 本体 / 资料 / CQ / 接入），保留 `aria-current` 当前页标记、44px 触控高度与键盘 Tab 可达，宽屏行为不变；≤900px 本体编辑三栏改纵向堆叠（`flex-wrap: nowrap`、面板不裁切、整页可滚动），三块可选类与编辑属性；≤1000px MCP 配置双栏改单列，代码块自动换行不截断，按钮不拆字。
- **全量检查呈现层打磨（#654）**：CQ 概览四张 KPI 在 ≤1200px 改 2×2（1440 保持四列）；质量页删除「第 1 期」路线图口径、四闸在 ≤1200px 改 2×2、「已接入」保持中性灰蓝且仅真实运行通过才绿色；启动失败错误提示改为「无法连接当前服务，请确认 8001 端口推理服务已启动」，完整启动命令收入 `?` 详情且不再出现 8000；质量问题清单在 `qualityError` / 一致性 / 覆盖度失败时只显示错误态与重试，不再误报「当前没有可定位问题」，Markdown 导出同步；能力卡抽屉与接入向导代码块可换行完整阅读；说明页指针文案去掉「04/05/06 问」「02/03 区」等内部编号与设计口吻。

## [0.14.0] - 2026-12-16

### Added

- **资料管理模块（#622）**：新增框架级 `materials/`（`store.py` 台账/幂等/检索/引用/事件流 + `transfer.py` 双轨识别与转换），资料落在当前领域包 `materials/`（`registry.json` + `raw/` + `md/` + `derived/`，属独立运行态资产目录，不计入 `package_content_hash`）。convert 轨把 docx / html / xlsx / csv / pdf 转成 Markdown（mammoth / markdownify / BeautifulSoup / openpyxl / pypdfium2，可配置降级 pypdf；失败标 `failed` 并记录失败环节，不拖垮其他资料），inline 轨 txt / md / sql / json 原文直读；格式识别结合扩展名与 magic bytes，白名单外 `INVALID_ARGUMENT`；上传按 sha256 幂等（`duplicate: true`）。四面入口：① REST 8 条 `/api/domains/current/materials*` 路由（清单 / 上传 / 详情 / 检索 / 正文 / 重转 / 标签 / 删除），响应带 `domain` / `epoch`，写操作旧 epoch 返回 409 `EPOCH_MISMATCH`（含 `current_domain` / `current_epoch`）；② MCP `/mcp/ontology` 新增只读三工具 `materials_list` / `materials_read` / `materials_search`（`mcp/materials_tools.py`）；③ CLI 第 14 组 `ontologyctl materials add/list/read/search/convert`；④ 前端第四页签「资料」`#materials` 与 `#materials/{file_id}` 深链，convert 轨以 marked 渲染并清理脚本并可切源码，inline 轨等宽直读，上传/删除二次确认，页签按 `domainEpoch` 重建 key。
- **资料生命周期与发布账本协同（#622）**：`PACKAGE_RUNTIME_ASSET_DIRS = ("materials",)` 独立于 `PACKAGE_DERIVED_DIRS`；`install --force` 在备份之前迁移旧 `materials/`（staging 已有则不迁移）并校验台账完整性，失败中止且旧 target 不动；`domain uninstall` 先整体备份并返回 `materials_kept` 与文案；发布账本条目新增 `materials_id` 内容指纹，旧账本缺该字段时读侧归一 `null` 并经 `note` 说明（不改写历史文件）；事件流新增 `material_added` / `material_converted` / `material_removed` / `material_adopted` 并透传 actor。
- **建议引用资料链（#622）**：`ontology_advice_submit` / `ontology_advice_validate` 支持 `source_doc = mat_0001`（或直接 `mat_0001` / `{kind: "material"}`）引用当前领域资料台账并做存在性核验，提交后回写 `referenced_by`；`ontology_advice_context` 带素材区块（空时「暂无素材」）；建议详情素材引用渲染为 `#materials/mat_0001` 深链；当前领域说明页 05 区 MCP 工具清单带出资料三工具并补全建议工具为 8 个（含 `advice_round_open` / `advice_round_close`）。
- **语义抽取工具链（#623）**：新增框架级 `extraction/`——`schema.py` 冻结七字段骨架（`extract_id` / `category` / `source_doc` / `evidence` / `payload` / `provenance` / `status`），四类 payload 子 schema 与 `domains/<name>/extraction_spec.json` 领域扩展位（只可新增 category 并自带 payload 子 schema，骨架不可增删改，坏 spec 安装期拒绝）；evidence 必填且不可定位即拒收。`store.py` 把原料草稿落在 `data/workspaces/<id>/extraction_drafts.json`（原子写 + 工作区锁），同源重抽旧 raw / stale 标 `superseded`、reviewed / adopted 保留；源 sha256 失配时 evidence 仍可定位提示「源已变请复核」、不可定位标 `stale`，三处置（重抽覆盖 / 确认仍有效 / 不再适用）与 adopted 不失效。`prompts_store.py` 三层合并可编辑（get/put/delete/preview 四 REST 操作，只读契约段不可改，preview 返回提示词 + 资料片段）；`eval.py` 提供可重跑双盲抽检基准（术语 / 口径 ≥90%、规则 ≥85%、流程类只评审制禁准确率指标、编造率 ≤5% 一票否决，首个基准集 `agent_task`）。MCP `/mcp/ontology` 新增 `ontology_extract`（只读返回 `{prompt, materials, schema}` 带 `domain` / `epoch`）与 `extraction_save` 两工具（`mcp/extraction_tools.py`）；`ontology_advice_context` 存在 reviewed 原料时附「可用原料清单」并指导带 `mat_` 引用构造建议，不改建议校验链。事件流新增 `extraction_saved` 透传 actor；REST 新增 7 条 `/api/domains/current/extraction/*` 与 `/extracts*` 路径；前端资料页新增 `#materials/extracts` 原料审核工作台（五态筛选、evidence 原文 ⇄ payload 左右对照、stale 三处置、批量流转、改判）；`advice/diff.py`、`reasoner/pipeline_gate.py`、`advice/disposition.py` 零改动。
- **原料评分与分流（#624）**：新增 `extraction/scoring.py` 双层评分——确定性层（D1 来源可靠性、D2 业务关联度词法重叠、D3 知识增量性近似比对并标置信度）纯函数可复算，资料级预计算按 `source_doc` 继承；伴生层（D4 通用性 / D5 确定性模糊度，分数 + 引用原文依据）由抽取时同步产出、`extraction_save` 尾部 `score_batch` 加权合并并冻结，缺伴生分记「未评」、按剩余维度归一、标签强制「需人工判断」。三级标签 `推荐入库` / `需人工判断` / `不建议入库`（阈值 75 / 45，默认权重 D1:0.2 D2:0.2 D3:0.15 D4:0.2 D5:0.25，配置三层合并：框架默认 → 领域包 → 工作区）；标签仅预填排序分流非门禁，人工可改判并留 `disposition_changed` 事件（机器标签 / 人工处置 / 可选理由）。评分结果住在原料草稿文件本体；REST 新增评分权重 get/put/delete/preview（preview 对样例条目重算），MCP 只读；CLI 第 15 组 `ontologyctl extraction rescore/stats/eval`（`rescore --reason` 写 `rescored` 事件，重算不覆盖人审状态与伴生分）；事件 `scored` / `rescored` / `disposition_changed` 入 training_log 透传 actor；前端审核列表合成分列 + 三级色标、详情五维明细（分数 + 依据）与改判按钮。
- **文档与测试同步（#623 / #624）**：README、CONTRIBUTING、手册 02/03/附录、MCP 指南与架构图、`docs/DESIGN.md` 同步端点数（123）、MCP 工具数（57 = 本体 39 + CQ 18；导入态 29）与抽取 CLI / REST / MCP 工具表；`pyproject.toml` 的 `packages.find` 加入 `extraction*`；新增专项测试 `tests/test_extraction.py` 与前端 `MaterialsPage.test.tsx` 原料工作台用例。
- **抽取提示词 Web 维护入口（#623）**：资料页页头新增「抽取提示词」按钮，弹窗内可查看三层合并来源（框架默认 / 领域包 / 工作区覆盖）与只读契约段（`schema` / `contract` / `output_format`），直接编辑 `description` / `category_prompts`（含领域扩展分类）/ `scoring_guide` / `rules`，按当前领域 `epoch` 保存或恢复默认；可勾选资料生成与 `ontology_extract` 同一拼装函数的提示词预览（提示词 + 资料片段统计）。
- **依赖与文档同步（#622）**：`requirements.txt` / `pyproject.toml` 新增 mammoth、markdownify、beautifulsoup4、openpyxl、pypdfium2、pypdf（`packages.find` 加 `advice*`、`materials*`）；前端新增 `marked ^18.4.2`。README、CONTRIBUTING、手册 02/03/06/11/附录、MCP 指南与架构图、`docs/DESIGN.md` 同步端点数（112）、MCP 工具数（55 = 本体 37 + CQ 18）、资料 CLI / REST / MCP 工具表与发布账本字段说明；新增专项测试 `tests/test_materials.py` 与前端 `MaterialsPage.test.tsx` / `OntologyProposalCard.test.tsx`，回归基线更新为后端 1557 / 前端 542。

### Changed

- **首页图谱工作台复评修复**：默认视图由「推理全貌」改为「推理新增」（首屏先给 44 条推理连线，横幅一键切回全貌并提供「看一条推理依据 →」直接选中推理边查前提链）；右侧概览重排为「图例 → 可用性与下一步 → 推理结果 → 本体规模 → 本体身份」，图例回到首屏可见区，统计改写为可对账算式（三元组 397 + 811 = 1208、画布 44 条推理连线；规模「连线」注明含结构边），默认态不再重复显示「来源 / 运行模式」，并去掉内层 `.panel` 嵌套卡片；页头仅保留「导入」为主色动作，导出 / 重载 / OWL 源码降为次按钮，MCP 未同步按钮补可点击态；工具栏按视图 / 本体动作分组、`更多` 改中性次按钮、概览数字不再用信号蓝；390 窄屏工具栏改两行换行（移除横向裁切，元素 / 标签常驻、触控 ≥44px、搜索 16px），工作区标签由左侧竖排改顶部横向三格 Tab；详情头部新增「← 返回概览」，子类 / 父类 / 实例 / 关系变为可点击跳转，元素清单加筛选、关系显示「起点 → 关系 → 终点」并可键盘选中，`未找到元素` 提供返回概览；搜索框补无障碍名与无匹配反馈，刷新加忙态，错误横幅加 `role=alert`，工作区条 `⌨/✧/◫` 换手写 SVG；首页与智能体名册页主区恢复纵向滚动（仅这两页放开 `app-main` 的 `overflow-y: auto`，图谱 / CQ / 资料页保持视口锁定内部滚动）。
- **抽取提示词弹窗表单排版统一**：所有可编辑 textarea 统一为 14px / 1.6 行高与正文色（窄屏 16px），消除说明、分类与评分指南之间的字号差异；分类要求与评分指南改两列网格（窄屏单列），评分 `summary` 通栏、其余双列对齐且加高输入框，评分字段补中文名（概述 / 通用性 / 确定性模糊度 / 依据要求 / 缺失处理）；抽取规则文本框铺满内容区高度。
- **抽取提示词弹窗高度稳定**：加载完成后弹窗固定高度（桌面 `min(720px, 86vh)`、窄屏 `92vh`），切换分区 tab 时只滚动内容区，头部、页脚与弹窗高度不再随内容跳动；合并「说明与分类」重复的 tabpanel id。
- **资料管理页复评第二轮**：审核详情改为内容区滚动 + 底部常驻动作条（理由 + 标记已审核/采纳/丢弃/改判；确认条就地替换动作条并自动聚焦「确认执行」）；批量动作按所选条目状态收敛并只清理被处理条目的理由；修正 `reviewed` 显示为「已审核」与分类标签「rule rule」重复问题；新增「下一条待审 →」、空态上传主按钮、文件大小 B/KB/MB 自适应与 sha256 悬浮完整值；提示词弹窗补 `aria-controls` 与左右方向键、分类中文名映射、移动端 tab 换行与 16px textarea/44px 触控；审核列表改为面板内分隔列表并拆出独立勾选框，移除嵌套卡片与 `side-tab` 误报，消除 `#materials/extracts` 检测器告警。
- **资料管理页复评收尾**：审核动作按状态显隐并统一为「采纳 / 丢弃」（去重改判按钮、stale 只留三处置）；`reason` 切条清空、批量独立理由、筛选后剔除隐藏勾选、执行前确认摘要、409 清空详情、删除显示引用影响、提示词弹窗接入 `useDialogA11y` 与脏检查；页头合并为单一标题并把二级切换移入标题行，默认选中首条、空态给上传引导；≤900px 改主从切换（返回列表、隐藏对侧、44px 触控、16px 输入）；evidence 自动定位/高亮行、来源行号可点回资料页、未定位徽标；补 `.field-label`、文件 `accept` 与空文件校验、危险删除样式、二进制中性提示、对比度修正与缺 D4/D5 列表提示。
- **抽取提示词弹窗优化**：改为「说明与分类 / 评分指南 / 抽取规则 / 只读契约 / 提示词预览」五个分区 tab；头部与「恢复默认 / 保存状态 / 保存」底部常驻不随内容滚动；顶部字段清单移入只读契约页、schema 默认折叠；恢复默认改内联确认；未保存时显示徽标与「有未保存的修改」并启用保存。

## [0.13.7] - 2026-12-15

### Added

- **SDK 推导链构建器 `step` / `each` / `when`（#618）**：`ontology_plugin_sdk.derivation` 新增三个纯函数构建器并从包根导出，作为 `derivation.json` 的作者形态——产物与手写 JSON 逐字节同构，`expand` / `validate` 链路与 JSON 持久化形态均不变，零新增依赖；`step` 的 kind 拼错只记 `logger.warning`（不抛错、`-W error` 下不改控制流），`each` 支持 `$` 取值表达式与字面列表，`when` 顶层键为 `if`、`else_` 缺省不生成 `else` 键。`PLUGIN_API` 主版本保持 `"2"`。
- **领域包质量门禁素材补齐（#619）**：① 起手模板 `examples/_minimal/` 新增最小 `gates_smoke.json`（`related_by` 逆属性物化断言，阈值调高可复现 fail；本体补一条 `relates_to ⇄ related_by` 逆属性公理）与可失败的 `shapes/minimal.ttl`（`Item` 必须带 `rdfs:label`），四闸不再因缺素材 skipped；② 指南 `docs/guide/08-扩展新领域.md` 包结构树补 `gates_smoke.json` / `shapes/<name>.ttl` 两行，十步流程新增「第 8 步：声明质量门禁素材（G3 / G4）」（原第 8、9 步顺延，手册与技能文档同步）；③ `examples/onto_playground/`（及运行态副本）补 `gates_smoke.json`（属性链 `reachableVia` / 逆属性 `declaredBy` / 传递 `dependsOn` 三条），G3 从 skipped 变为真实结论；其 G4 fail 属刻意保留的不合规样本，已在包内注释注明勿修成 pass；④ 安装与加载缺素材时给出非阻断提示（「本包未提供 G3 断言集 / G4 形状，相关闸门将跳过」）：`domains.registry.package_gate_assets` 统一判定，安装结果带 `gate_assets`（终端 JSON 可见），加载期走 `logger.warning`（不因 `-W error` 阻断），探索型包照装照载。

### Fixed

- **`domain check` 本体格式判定与引擎对齐（#616）**：`domains/diagnostics.py` 的 `_read_graph` 过去直接调 `Graph().parse`，按扩展名把 `.owl` 一律当 RDF/XML；Turtle 语法的本体存成 `.owl` 后缀时引擎可正常加载推理，T2/T3 却报裸 `SAXParseException`。现在统一走 `reasoner.rdf_format.parse_graph`（内容嗅探 + 多格式兜底 + OWL/XML 专门提示），T2/T3 与脚手架自检均与引擎一致；T3 修复提示不再默认只有 RDF/XML 一种答案。

## [0.13.6] - 2026-12-14

### Fixed

- **CLI 探活跨平台化（上游修改请求）**：`ontologyctl status / reload` 的 MCP 探活曾依赖 Unix 命令 `pgrep` / `lsof`，Windows 上 `subprocess` 抛 `FileNotFoundError`，整个 `status` 命令在探活开始前就以 `INTERNAL` 壳崩掉（`tests/test_cli_contract.py` 的 7 个 status 用例在 Windows 稳定失败）。现在进程探测按平台分流：Unix 保持 `pgrep -f`；Windows 用 PowerShell CIM 按命令行过滤、只输出 pid（`tasklist` 不含命令行、`wmic` 已被微软弃用，均不可用）。探测手段缺失时诚实降级：`mcp.running` 为 `null`（未知，不是「未运行」），新增 `probe_error` 字段带原因。端口探测改纯 socket 连接判断（零外部命令、两平台一致，语义上回答「客户端够不够得着」；MCP 默认绑 127.0.0.1，与旧 `lsof` 口径等价）。`--require mcp` 判定逻辑不变（`running or port_listening`），端口口径两平台可用后 Windows 恢复完整判定能力。`reload` 同步加平台守卫：Windows 上不再发 `os.kill(pid, 1)`——该调用在 Windows 上会走 `TerminateProcess` **直接杀掉 MCP 进程**——改报 `sighup: "unsupported"`，热重载请走 HTTP 控制面 `/control/reload-domain` 或重启进程。
- **夹具载体两处收尾（#608）**：① 静态领域「保存覆盖」重建引擎改走 `engine_for_domain`，与激活 / 重载同一入口，覆盖保存一次不再丢夹具（回归不再从 25 pass 掉到 22 pass）；② 夹具个体（`holder` / `certification`）不进入业务个体口径——`individual_names()` / `individual_count()` / `individuals_of()` / `health.agents` / 图谱分组都与编辑模型（断言图口径）一致；图谱与增量图的节点、边也一并排除夹具载体（不再被边遍历重新建出），不再多出改不掉的测试载体；夹具仍只进内存图、不写回本体。未声明 `fixtures` 的老包行为逐字不变。
- **固化通道写盘权限归位（#610）**：`domains/fixation.py` 的原子写入过去用 `mkstemp` 建临时文件后直接 `os.replace`，目标继承临时文件的 `0600`，导致经批准写入的本体 / 题集 / 规则只对属主可读，导出交付后他人读不了。现在写盘前显式归位权限：目标已存在则沿用其权限位（`600` 不会被放宽），新建文件用 `0644`。`domain export` 同时在交付副本上统一权限为文件 `0644` / 目录 `0755`，覆盖修复前已存在的 `600` 文件；权限不参与 `package_content_hash`，导出内容与回归结果逐字不变。

## [0.13.5] - 2026-12-14

### Added

- **CQ 运行时夹具 `fixtures`（#606）**：题集顶层新增可选字段 `fixtures`（缺省为空，老包逐字不变），目前唯一类型 `valid_until_today`——按执行当天 UTC 日期生成临时证书 + 持有者三元组，边界例不再依赖写死的 `valid_until`。新增 `cq/cq_fixtures.py` 负责校验与生成；引擎新增 `graph_hook`，在解析本体后、owlrl 物化前注入，夹具只进内存图（不写回本体、不参与 `domain export`），`reload` / 重建按当天重新生成。API / MCP / CLI / CI / 测试统一走 `domains.registry.engine_for_domain`；回归结果在真的注入时带 `fixtures_applied`（id + 注入日期），无夹具时不出现该字段。`rules coverage` 口径不变。

## [0.13.4] - 2026-12-13

### Added

- **规则登记与四查（#590）**：领域包新增 `rules/manifest.json`（`manifest_version: 1`），七字段登记规则全集——`id` / `title` / `home`（`rules` / `owl` / `adapter`）/ `ref` / `produces` / `depends_on` / `status`。新增只读命令 `ontologyctl rules check [--domain D]`：核验声明 vs 规则文件、`ref` 三形态落点（ttl 内的 `sh:SPARQLRule`、`.owl` 公理类型、`adapter.py` 的 AST 符号，**不导入领域模块**）、`produces` 谓词在本体有定义、`depends_on` 引用存在且无环且与文件名顺序一致；有差异退 **1**、`error_code=INCONSISTENT`（`scripts/cli_contract.py` 的 `ERROR_CODES` 新增该项），无 manifest 的旧包照常运行，只在该命令报「包内无 manifest」。示例包 `examples/agent_task/rules/manifest.json` 登记全部 9 条规则。
- **规则覆盖对账（#590）**：新增 `ontologyctl rules coverage [--domain D] [--min-coverage any_positive|all_three=N]`：把题集自由文本 `rule` 归一化成规则 id（`"R1 反例"` → `R1` + 反例提示，前缀命中多条取最长，不命中进 `unclassified`），按 `expected_type` / `expect` 推断正/反例，输出「规则 × 例类」矩阵、`any_positive` / `all_three` 两套口径并列与 `gaps`（`no_case` / `no_negative` / `no_boundary`）。边界例推断不出来，输出恒带 `boundary_inferrable: false`；缺文件的规则行标 `missing` 不当 0 覆盖；manifest 不一致时仍可跑并带 `manifest_inconsistent: true`。默认不判达标，传 `--min-coverage` 未达标才退 1；覆盖率只走 stdout，不回写 manifest（避免测量改变包内容身份）。
- **规则核心可复用与 `--from` 入口（#593）**：`check` / `coverage` 的核心迁到 `domains/rules_catalog.py`，新增无 CLI 依赖的 `check_rules(package)` / `coverage_rules(package)`（只接收路径、不读 `sys.argv`、不调用 `emit`、不导入领域模块），安装器与发布模块可直接 import 复用；`ontologyctl rules check|coverage` 改为薄封装，并新增 `--from DIR`（`dest=src`，复用 `domain check` 的包目录解析，可直接查源包而不必先安装）。无默认领域统一报 `DOMAIN_NOT_FOUND` 并提示 `domain list`（退出码仍按 #590 为 3），`--from` 路径不存在报具体路径。旧导入路径 `domains.rules_manifest` 保留兼容。
- **规则门禁接入 CI / 安装 / 发布（#594）**：CI 的 `test` job 在 CQ guardrails 后跑 `rules check --from ./examples/agent_task --json`（清单与规则文件不一致即红）和 `rules coverage --from ... --json`（只出数，默认不判达标）；`domain install` 在 staging 校验段复用 `check_rules`——清单存在且不合法（含缺规则文件）拒绝安装并报具体差异，无清单的老包照装并在结果里带 `rules_manifest.warning`；`release create` 在账本条目写 `rules_coverage`（`any_positive` / `all_three` / `zero_case_rules` / `collected_at`），只记录不拦发布，采集失败降级为 `available:false`。口径定稿：`any_positive` 作过程指标、`all_three` 作放行参考，**都不设硬门禁**（当前 `all_three` 为 0/9，阈值没有区分度）；零题规则单列；暂不立 `rules` content_id。
- **规则类固化通道与 `domain export`（#595）**：`fixation.KINDS` 新增 `rule_patch`，目标为 `rules/*.ttl` / `rules/manifest.json` / `adapter.py`，按全文替换写盘，锚点校验与本体补丁相同；采纳回调按保存路径分流（`.owl` → `ontology_patch`，规则路径 → `rule_patch`），一次多文件变更生成多个单文件候选，半状态由 `rules check` 兜住。新增 `ontologyctl domain export --name NAME --to DIR [--force]`：只读整包另存到 `<DIR>/<NAME>/`（排除 `__pycache__` / `*.pyc` / `.git` 等，导出包可直接 `domain install --from`），必须显式给 `--to`、已存在需 `--force`，不修改安装记录 / 默认领域 / 运行态副本；`backups/domains/` 仍是应急回滚通道，两者分工不同。
- **题集例类字段 `case_kind`（#597）**：CQ 题集新增可选字段 `case_kind`（`positive` / `negative` / `boundary`，正例 / 反例 / 边界例），非法值写入时 400 并列出合法值；缺省不注入默认值，存量题零影响。`rules coverage` 的推断改名为 `infer_case_kind`，优先级为显式 `case_kind` → `rule` 文本提示 → `expected_type` / `expect`；边界例进入「规则 × 例类」矩阵，`all_three` 与 `no_boundary` 随之变化。题集含 `case_kind` 时输出不再带 `boundary_inferrable`；老包（无该字段）输出逐字不变，仍带 `boundary_inferrable: false`。
- **统一结论类型学（#601）**：`CRITERION_RESULTS` 扩为七值，新增 `evidence`（只出示）/ `undecided`（待人裁定），旧五值全部保留；新增只读映射模块 `cq/verdict_taxonomy.py`，把系统判据事件 / 工序诊断 / 应用包 checks 三处取值统一归一到五态 `pass` / `fail` / `evidence` / `undecided` / `unknown`，`unknown` 的子原因（`deferred` / `unverified` / `not_applicable`）读侧记入 `result_detail`，事件原文不改写。`criterion_result` 的 schema 增加可选 `result_detail`（SDK 与 `cq/constants.py` 同步）；时间线条目新增 `verdict` / `result_detail` 投影字段。新增只读命令 `ontologyctl verdict check [--root DIR]`：扫描存量事件里映射表之外的判据结论，有则退 1（`INCONSISTENT`），空集安全退出。应用包 checks 的 `unknown` 落点与 `evidence_only` 统计调整留到第 4 步。
- **T4 逐规则判据分派（#602）**：`domain check --task T4` 的 `result` 仍是 `manual`（闸门口径与退出码不变），`evidence` 扩展为结构化四桶——`summary`（`verifiable` / `evidence` / `undecided` / `unknown`）、`by_rule`（逐条对齐 `rules coverage` 矩阵，零例规则标 `unknown + no_case`，缺反例 / 边界例进 `gaps`）、`by_case`（按 `cq_runner._judge_sparql` 的算子覆盖分派，`verifiable` 项带 `run_via: cq regression`）、`human_review`（待人裁定的判据项 id）、`old_shape_note`。可选包内 `checks.json` 参与分派：`mode=info` → `evidence`、`mode=decision` → `undecided`、`max_rows` 等系统无算子 → `unknown + unsupported_operator`；坏文件不中断诊断，标 `unknown + unreadable`。`fix` 末尾加「可判 N（未跑）」，N 取 `summary.verifiable`。`verifiable` 作为分派态单列在 `cq/verdict_taxonomy.py`，不进统一五态；老包（无 `rules/manifest.json` 且题集无 `case_kind`）退回原字符串 `evidence`，逐字兼容。T4 仍是静态诊断，不连引擎。

### Fixed

- **发布版本反查按内容身份联合匹配（#598）**：`release_status` / `ontologyctl release show` 不再只比本体内容身份——按当前**能取到**的内容身份块（本体 + 题库 + 领域包）联合匹配。同一份本体对应多版（题库或领域包不同）时如实报 `available: false`、`version: "未知"`、`ambiguous: true`、`candidates: [...]`，`reason` 说明无法唯一判定，不再静默报成最新一版；输出新增 `matched_by` 标明实际用哪几块匹配。领域包 / 题库身份取不到时只按已有块匹配，命中多版同样报歧义；三块齐全且只命中一版时行为不变。`/api/health` 的 `ontology_version`（本体语义）与 `system_version` 行为不变。

## [0.13.3] - 2026-12-13

### Added

- **CLI 能力发现与通用调用（#583）**：`query.py` 新增三个子命令——`capabilities`（当前领域的 `query_kinds` / `apply_kinds` / 槽位状态；HTTP 读 `GET /api/domains/current/guide`，本地读 `QUERY_HANDLERS` / `APPLY_HANDLERS`，本地拿不到槽位说明时 `slots=null` 而不是假装等价）、`schema`（实体字段 / 类型 / 必填 / `creatable`）、`call --kind <k> --params '<json>' [--apply] [--persist]`（通用能力入口，读走 `capabilities/query`、写走 `capabilities/apply`）。13 个旧子命令保留为薄封装，与 `call` 走同一套分发；`--domain` 与服务端当前领域不一致时自动走本地并说明，`--http` 下报 `DOMAIN_MISMATCH`（退 5），不再用另一个领域的结果冒充。`--domain` 写错位置时错误信息提示「需前置」。
- **`query.py` 异常按类型收敛（#583）**：未知 kind / 能力走错通道（读端点收到写能力）失败为 `UNSUPPORTED_KIND`（退 5），`error` 里列出可用能力；4xx 不回退、5xx 退 1；`--params` 非法 JSON 为 `INVALID_ARGUMENT`（退 5）；stderr 不再输出裸 traceback。
- **CQ 与改进建议只读命令（#585）**：`ontologyctl.py` 新增三组面向智能体的只读入口——`cq cases list` / `show`（HTTP 读 `GET /cq/set` 后过滤，`--local` 读本机 `cq_store.get_set`；默认 7 字段，`--limit` 缺省 20、`0` 不限，恒带 `total/returned/truncated`，未知 `--fields` 退 5）、`cq regression run --case <id>`（HTTP `POST /cq/cases/{id}/regression/run`，`--local` 复用 `cq_runner.run_case`；四态退出码 pass=0 / fail=1 / not_tested·cannot_tell=2 / 服务不可达=3，不写 `runs/`、不算覆盖率）、`advice list` / `show`（四个过滤参数原样透传，默认返回请求任务单，`--no-requests` 可关；未知建议 id 为 `NOT_FOUND`）。`--local` 显式标 `derived:false`，CQ 的 `located` / `answerable` 置 `null` 而非删键。建题、处置、审批、建议提交仍不进 CLI。
- **CLI 空集自证与未定位过滤（#585）**：`cq cases list/show`、`advice list/show` 的 `--local` 读到空集时输出带 `hint`，写明是哪个存储身份（`data/workspaces/_current.json` 的工作区 id 或领域名）下没有 `cq_set.json` / `ontology_proposals.json`，服务可能与本机不是同一副本；`show` 不再把「id 写错」当唯一解释，也不再建议用户回同一通道再查一遍。有数据时不加 `hint`，正常路径不多一行噪声。`cq cases list` 新增 `--unlocated`（`located=false`，即 `counts.gap` 那几题；`--local` 下与 `--answerable` 一样退 5 `INVALID_ARGUMENT`）；`--answerable` 的 help 改为「是否已有结论」（`coverage_cache.conclusion > 0`）并注明与 `counts.gap`（未定位题数）不是一个口径，全部题目尚无结论时输出 `hint` 指路 `--unlocated`。`advice show` 的成功输出补一句「处置动作走工作台或 MCP，CLI 只读」。

### Changed

- **CLI 输出与错误契约统一（#584）**：`ontologyctl.py`、`query.py`、`capability_manifest.py` 默认输出**紧凑单行 JSON**，`--pretty` / `-p` 才缩进；`--json` 降为兼容别名（与默认等价）。失败一律写 stdout 一个 JSON `{"ok":false,"error_code":…,"error":…,"fix":…,"hint":…,"http_status":…,"channel":…}`，`fix` 是可复制执行的一行命令；未捕获异常收敛为 `INTERNAL`（`--debug` 才打印栈），argparse 用法错误改退 **5** 并输出同一形状。`error_code` 采用 9 值闭集（`ENV_UNREACHABLE` / `HTTP_REJECTED` / `DOMAIN_NOT_FOUND` / `UNSUPPORTED_KIND` / `NOT_FOUND` / `INVALID_ARGUMENT` / `CONFLICT` / `UNDECIDABLE` / `INTERNAL`），退出码统一为 0 成功 / 1 判定失败 / 2 不可判定 / 3 环境不可达 / 4 就绪不一致 / 5 调用方错误。
- **`ontologyctl status` 探活可判（#584）**：默认判定 `api` + `ontology`，不可达退 **3**（`error_code=ENV_UNREACHABLE`、`fix=make run`），两端 `dirty` / `pending_changes` 不一致退 **4**；`--require api,ontology,mcp,consistency` 只判定点名的依赖，`--require none` 只出报告且恒退 0（保留旧「恒 0」用法）。`_http` 保留 4xx/5xx 状态码并读出响应体 `detail`，不再只剩 `HTTP Error 400: Bad Request`。
- **`query.py` 不再把服务端拒绝当环境不可用（#584）**：仅 `URLError` / `ConnectionError`（真连不上）才回退内嵌引擎，且 JSON 带 `channel:"local"`；`HTTPError` 4xx/5xx 不回退，`error` 透传服务端 detail 原文；`--domain` 与服务端当前领域不一致时默认走本地（`channel:"local"`），`--http` 下直接报 `DOMAIN_MISMATCH`（退 5），不再用另一个领域的结果冒充。成功结果恒带 `domain` 与 `channel`；未知能力 / 领域不存在 / argparse 错误都不再输出裸 traceback。

## [0.13.2] - 2026-12-13

### Added

- **发布清单与版本序列（#563）**：新增 `domains/release.py` 与 `ontologyctl release create|list|show|diff`，在源码侧 `releases/manifest.json`（`ONTOLOGY_RELEASE_MANIFEST` 可覆盖）登记每版的发布版本、`previous` 指针、生成时间、领域包 `PLUGIN_API` 与本体 / 题库 / 领域包三块内容身份（统一 `sha256:...`）。内容身份只记指纹不复制内容；`diff` 按内容身份对照两版，`show` 用当前内容身份反查发布版本（匹配不到如实报「未知」，不猜最近一版）。训练轮 `round_opened` / `round_closed` 新增可选 `base_content_id` / `result_content_id` 版本锚，`training_write` 自动填充、`list_rounds` 暴露；产物仓切片 `slice.json` 增 `round_anchors` 与 `release_version`。跨版本自动切换不做。
- **cq-test 固定落点与 CI 执行留痕（#562）**：新增 `cq/ci.py` 与 `scripts/run_cq_exports.py`（`ontologyctl cq export-ci`），把带 SPARQL 断言的题导出到 `<领域包>/cq_ci/cq_test.json`，用真实引擎逐条执行，逐题结论写 `<workspaces>/<domain>/cq_ci/<run-id>.json` 结构化留痕。CI 增加导出 / 执行 / 门禁步骤，`scripts/check_cq_guardrails.py` 读真实留痕算「cq-test 纳入 CI 率」。分母只用实际导出的带断言题，无断言题不导出也不计入通过，使用领域工具的题不在本指标覆盖内（文档写明）。
- **领域包业务版本声明位 `VERSION`（#561）**：包入口常量区新增可选 `VERSION`，与 `NAME` / `PLUGIN_API` 并列；未声明按「未纳入版本管理」处理，不报错、不猜。安装记录同时写声明的 `version` 与内容身份 `content_id`，`domain list` 对未声明版本如实显示「未纳入管理」，改一行源码后内容身份变化、声明版本可不变，二者分别可读。
- **训练成果固化候选（#564）**：新增 `domains/fixation.py` 与 `ontologyctl domain candidates list|approve|reject`，把本体补丁 / 毕业题 / 导出题三类成果汇总成待确认清单（默认 `data/candidates/`，`ONTOLOGY_CANDIDATES_DIR` 可覆盖），每项带 `base_content_id` / `result_content_id` 内容锚。智能体只能生成候选：采纳本体改进后自动生成源码补丁候选（`_advice_apply`），`ontologyctl cq writeback` 只把**已毕业**题并进种子生成候选。批准是 CLI 人类动作：校验内容身份 → 原子写源码 → 尝试重装；源码在训练期变动、目标种子 `content_version` 更高时直接拒绝并提示人工合并 / 重播，不静默覆盖。产物仓仍只读单向派生。
- **领域只读诊断 `domain doctor`（#554）**：新增 `ontologyctl domain doctor <pkg>`，只读聚合五项判据——安装记录（`.installed/<name>.json` 的来源与 checksum）、运行态漂移（`domain_drift`，无记录如实报 `unknown`）、契约与能力（宿主 import 扫描 / guide 契约 / FakeEngine 激活探针）、MCP 同步（`GET /api/domains/current/mcp-sync` 的 epoch）、生效版本（`GET /api/health` 的 `content_hash` / `epoch`）。每条输出 `{check, ok, evidence, fix, next_command}`，`ok` 三态 `pass` / `fail` / `unknown`；不写盘、不自动修复、前端零改动。退出码 0 全过 / 1 有失败 / 2 有不可判定项。
- **六任务闸门 `domain check`（#555）**：新增 `ontologyctl domain check --task T1..T6（可重复）| --all`，逐任务输出 `{task, gate, result, evidence, fix}`，`result` 为 `pass` / `fail` / `manual`；`--all` 不聚合成总分。T2（结构：类 ≥3、个体 ≥8 全可归类、至少一条 OWL 推理公理）与 T3（解析 0 错 + 推理有产物 + 公理抽查非空）机器判定，T5 复用 `validate_package` 并对运行态副本追加真实引擎激活冒烟；T1 / T4 / T6 如实标 `manual`，不伪装 pass。
- **领域骨架生成器 `domain scaffold`（#557）**：新增 `ontologyctl domain scaffold <name> [--dir 父目录]`，从零生成机制必需项（包入口 / 空本体 / `guide.json` 槽位骨架 / `config.json` / CQ 空集 / 最小 `mcp.py`），不复制 `_minimal` 或 `agent_task` 的任何业务文件。生成在暂存目录完成后依次跑契约、guide 格式、CQ schema 与本体解析自检，通过才原子改名落盘；失败不留半成品。默认落在当前工作区，成功后提示下一条 `domain check --all`。
- **领域工具调用留痕与回放（#558）**：设 `ONTOLOGY_DOMAIN_TRACE=1` 后，领域 MCP 工具与 REST 能力调用各记一条 `{tool, params, result, timestamp, content_hash}`，写入 `<workspaces root>/<domain>/tool_trace/<run-id>.jsonl`（兼容 `ONTOLOGY_WORKSPACES_ROOT`，`ONTOLOGY_DOMAIN_TRACE_RUN` 可固定 run-id），默认关闭且关闭时零写盘，不污染 `examples/` 与 `domains/`。新增 `ontologyctl domain replay --from <run-id> [--compare <run-id>] [--online]`：离线用 FakeEngine 校验入参 / 路由 / 结果形状并明确标注「未含推理结论」，在线用真实引擎逐字段 diff，`--compare` 只列 `changed_fields`。与产物仓按 subject 重放训练事件的对象不同。
- **领域运行态可自证「跑的是哪一版」（#549 / #552）**：`/api/domains` 与 `/api/health` 现在给出 `content_hash`（加载时包目录 `tree_hash`，导入本体为源文件哈希）、`epoch`（`<domain>:<content_hash>`）与 `drift` / `checksum` / `actual_checksum`。`drift` 三态：`true` 运行态副本与安装记录不一致、`false` 一致、`null` 没有安装记录（老部署不误报）。默认只观测；`config/domain.json` 设 `domains.require_pristine = true` 后，漂移副本会拒绝加载。MCP `/control/status` 同步返回 `content_hash` / `epoch`，`/api/domains/current/mcp-sync` 优先按 epoch 判定同步，旧 MCP 无 epoch 时退回领域名。
- **MCP L2 重载端点（#548）**：新增 `/control/reload-domain`，`POST /api/domains/reload` 成功后调用它，让 MCP 真正重执行领域代码并重挂工具；同名切换不再短路（包被 `install --force` 覆盖后，调同步接口也会重读）。

### Changed

- **重装覆盖更新副本时不再静默回退训练成果（#577）**：`domain install --force` 仍整体替换运行副本（不引入确认、不阻断、不自动合并），但覆盖前会采集运行副本的「成果信号」并与源包比较：题库 `content_version` 更高、或运行副本含源包没有的 `releases/` / `cq_ci/` 时，结果新增 `content_downgrade`（`seed_version` 对比、`dropped_dirs`、真实 `backup` 路径），CLI 在结果最前方输出一句可读提示，指引从 `backups/domains/<name>-<ts>` 恢复题库与派生物。正常升级、首次安装与「从运行副本自身重装」均返回 `content_downgrade: null`，不误报。`candidates approve` 的自动重装（回退到安装记录里的外部源包）也原样透传 `backup` / `replaced` / `content_downgrade`，不再裁字段。`--force` 语义与漂移判据（#575 排除派生物）保持不变。
- **使用者手册索引层补齐命令入口（#571）**：`docs/manual/附录-速查表.md` 的 CLI 段从 6 条运维命令扩到全部 10 个顶层命令 / 22 个子命令（`domain` / `artifact` / `release` / `cq` 各一张子命令表，`domain candidates` 展开为 `list` / `approve` / `reject` 三行以写清批准落点），每表新增「写入落点」「是否入库」两列并链接到 `06` / `09` / `10` / `guide/08` 正文；`docs/manual/README.md` 功能地图补领域包生命周期与发布账本两行，阅读路径补「从零做一个领域包并发布」，端点计数保持 `104 个端点` 以继续受 `check_docs_numbers.py` 校验。纯索引改动，不改任何命令行为或参数。
- **发布账本随领域包走（#567）**：`release create|list|show|diff` 的默认落点从仓库根 `releases/manifest.json` 改为当前领域包内 `<pkg>/releases/manifest.json`（`--domain` 按运行态 root 解析，`--package` 可直接指向仓库外私有包）；领域包账本随包导出，用户在 `domains/<name>/` 维护自己的发布历史，系统侧不再产生本不该进公共仓库的 diff。根 `releases/manifest.json` 降级为**系统自身发布索引**（新增 `release system --version <v> [--git-ref vX]`），只记框架版本序列，不再出现用户领域包的 `content_ids` 明细；领域发布误写根索引会被拒绝并提示改回包内账本。领域包内容身份排除包内 `releases/` 账本目录，写账本不再把自己写失配。原有两条 `agent_task` 历史记录随示例包下沉到 `examples/agent_task/releases/manifest.json`，不静默丢弃。
- **领域术语分层：四个「版本」不再混用（#560）**：明确四个中文主词——发布版本 `version`（发布者命名、可排序）、内容身份 `content_id`（系统自动算的内容指纹）、契约版本 `PLUGIN_API`（包作者声明、按哪版插件契约编写）、格式版本 `schema_version`（系统指定的文件格式）。四者互不兼任的判据写进 `docs/manual/06-二次开发指南.md`、`skills/domain-dev/SKILL.md`、`skills/domain-authoring/SKILL.md`。本体不再用文件修改时间冒充版本：`config/version.py::ontology_version` 改读发布清单 + 内容身份，`owl:versionInfo` 仅作读取兼容，清单缺失如实报「未知」，不回退 mtime。
- **CQ 集格式版本与内容版本分开（#561）**：CQ 集新增 `schema_version`（格式版本）与 `content_version`（内容版本），`version` 保留为格式版本兼容别名（旧读侧恒等于 `schema_version`）。旧文件按缺省迁移：只有 `version` 时按格式版本读、内容版本缺省为 1；格式升级只改 `schema_version`，不连带抬高 `content_version`。
- **本体版本读发布清单 + 内容身份（#561 / #563）**：`GET /api/health` 与 MCP `mcp_status` 的本体版本改由发布清单按内容身份匹配，只读清单与内容身份、不回退 mtime；清单缺失或这一份内容身份不在清单中时如实报「未知」。
- **技能语义防漂移（#556）**：新增 `scripts/capability_manifest.py`，从 `api/main.py` 的领域路由与 `mcp/mcp_server.py` 的 `/control/*` 路由生成能力事实清单（不手工维护第二份）。技能文档用 `<!-- capability: key=value -->` 声明能力边界，`tests/test_skills.py` 与 manifest 比对，并禁止「MCP 不热切换」「需重启 MCP Server」等已失效表述；失败时指出文件:行号与正确口径。`skills/domain-dev`、`skills/domain-authoring/references/domain-package.md`、`docs/manual/06-二次开发指南.md` 与 `_domain_use` 的提示统一改为「MCP 由 `/control/switch-domain` / `/control/reload-domain` 跟随热切换」。
- **加载缓存改为按内容判据（#548）**：`load_domain_module` 的缓存键从路径改为 `(path, tree_hash)`，内容变化即隐式重载并清字节码缓存，`domain install --force` 覆盖同一目录后不再跑旧模块；内容不变仍复用模块，避免类对象身份分裂。
- **请求级领域快照（#550）**：API 的 `ENGINE` / `ADAPTER` 改为 `ContextVar[_RuntimeSnapshot]`，经 `current_engine()` / `current_adapter()` / `current_domain_name()` 读取；慢请求进行中发生领域切换不再读到「新引擎 + 旧适配器」，模式判据与端点数据同源。`DomainManager` 新增 `snapshot()` 与写锁，提交在锁内完成、构造仍在锁外。
- **能力声明与安装校验对齐（#551）**：`list_domains()` 从适配器实例读能力（此前读模块、门禁读实例，`agent_task` 列表报错）；模块与适配器都声明 `CAPABILITIES` 时必须一致，否则加载 / 安装拒绝。安装期用 `FakeEngine` 构造探针适配器并跑完整契约校验，缺契约方法 / dangling 能力 / 读写表同名 / 非法 `ENTITY_SCHEMA` 在安装阶段失败，不再「能装不能换」。
- **领域包边界收口（#552）**：加载期与安装期用 AST 扫描包内 `.py`，拒绝 `reasoner` / `mcp` / `domains` / `api` / `config` / `cq` / `scripts` 等宿主模块 import（文档字符串不算，相对导入放行）；MCP 工具注册面只暴露 SDK 的 `ToolRegistrar.tool`，删除 `_ToolNameGuard` 的属性转发。
- **未声明 `PLUGIN_API` 改为显式兼容窗口（#551）**：SDK 新增 `PLUGIN_API_UNDECLARED_COMPAT` / `PLUGIN_API_UNDECLARED_WINDOW` / `undeclared_api_allowed()`；未声明在窗口内加载并告警，越窗后拒绝并给迁移提示；显式声明不匹配主版本仍拒绝。

### Fixed

- **同一秒内连续重装不再撞备份目录（#579）**：`domain install --force` 的备份名从秒级 `%Y%m%d-%H%M%S` 改为「微秒时间戳 + 冲突递增」（同名冲突时追加 `-2`、`-3`），`domain uninstall` 复用同一个 `unique_backup_path()`；同一秒 / 同一微秒内连续覆盖不再抛 `OSError: Directory not empty` 裸 traceback，两份备份各自保留，`backup` 与 `content_downgrade.backup` 仍指向真实备份目录。备份位置（`backups/domains/`）与 `--force` 覆盖语义不变。
- **训练串跑暴露的两处静默失效（#575）**：`slice.json` 的 `release_version` 此前恒为 `null`——`cq/artifact_repo.py` 把已带 `sha256:` 前缀的本体内容哈希又拼了一次前缀，永远匹配不到发布账本；现直接按内容身份匹配，匹配不到或读取失败时写明 `release_version_reason`，异常收窄到 `(ImportError, OSError, ValueError)`，不再宽泛吞掉。`domain doctor` 的漂移判据此前用全量 `tree_hash`，正常 `cq export-ci`（写 `cq_ci/`）与 `release create`（写 `releases/`）都会把它变红；现抽出共用的 `package_content_hash()` / `package_content_id()`（排除 `releases/` 与 `cq_ci/` 派生物），安装记录、加载缓存、`/api/health` 内容指纹、MCP 状态、`domain list` / `--scan`、发布内容身份与 `domain_drift` 全部改用这一份口径。旧安装记录按全量目录计算时，仅派生物差异不再报漂移（标 `legacy_full_checksum`）；真实内容变化仍报 `drift=true`。漂移失败文案区分「受管内容变化」与「派生物写入」，`fix` 提示重装前先备份并确认题库与未导出改动已固化。
- **文档端点计数恢复自动校验（#573）**：`docs/manual/README.md` 的端点计数恢复为 `104 个端点`（与 OpenAPI 实测一致），并给 `scripts/check_docs_numbers.py` 的端点段补上「匹配不到数字即失败」的保护——此前把计数改成模糊表述会让该文件的校验静默跳过，从此不再受端点漂移保护。同时把 #571 条目里的「9 组顶层命令」更正为「10 个顶层命令」。
- **毕业题回写不再把派生视图字段写进种子（#569）**：`cq writeback` 之前直接把 `build_view` 的富化题传给候选，`payload.seed.cases` 带上 `located / answerable / graduated / blockers / missing / dispositions / location / assertion_summary / source` 九个派生字段，人工批准后新工作区首次 `get_set` 播种被格式校验拒绝，训练成果无法随包带走。现由 `cq_store` 导出单一字段契约 `CASE_FIELDS` / `public_case()`，`fixation.graduation_candidate` **先做毕业判定、再按白名单投影**；批准写入前再用同一套校验兜底。存量污染种子可用新增的 `ontologyctl cq repair-seed --domain <name> [--dry-run]` 一次性迁移（只删已知派生字段，遇到其他未知字段拒绝并提示人工确认，不静默丢弃）；`get_set` 的 `SeedFormatError` 也提示该迁移命令。
- **cq-test 纳入 CI 率不再恒为不可用（#562）**：此前该护栏没有独立信号，`available` 恒为 `false`。现由 `<workspaces>/<domain>/cq_ci/<run-id>.json` 真实执行留痕驱动：分母是实际导出的带断言题，分子是 CI 逐条执行通过数；没有留痕或分母为 0 时仍如实不可用，绝不把「导出文件存在」当通过。`cq.metrics` / `training_service` 的护栏目板与 `scripts/check_cq_guardrails.py` 读同一份留痕。
- **导入 OWL/XML 不再被静默按 RDF/XML 解析（#546）**：Protégé 原生导出的 OWL/XML（根元素 `<Ontology xmlns="http://www.w3.org/2002/07/owl#">`）此前被格式嗅探当成 RDF/XML——声明-only 文件返回 200 但类 / 个体几乎全丢，含公理文件报难以理解的 `Repeat node-elements`。现在上传门禁与 `parse_graph`（reload / 重启路径）都会先做 OWL/XML 根元素探测并直接拒绝，返回 400 提示「检测到 OWL/XML……请用 Protégé 另存为 RDF/XML / Turtle 后再导入」；RDF/XML（含单根节点写法）、Turtle、N-Triples、N3、JSON-LD 的识别与导入行为不变，也不再为被拒文件创建导入工作区。

## [0.13.1] - 2026-12-08

### Added

- **改进建议面板任务单化与轮次界面（#544）**：请求提议从「一段备注」改为结构化任务单（`title` 必填 ≤80 字 + `detail` ≤500 字，`schema_version: 2`），旧资产（只有 `note`）在读取时投影成任务单、原文件不改，界面标「已从旧备注自动迁移」。请求三态为待响应 / 已响应 / 已撤销，已响应请求不再从列表消失：请求卡可回跳回答它的建议，建议详情显示 `request_id` 指向的请求标题，两处标题逐字一致。MCP 上下文新增 `current_round` 与 `round_policy`，`requests` 统一为任务单结构且仍只含待响应。建议面板新增当前改进轮常驻提示、开轮 / 收轮弹窗（复用 CQ 页交互）与收轮前只读判据预览（`GET /api/domains/current/advice/rounds/preview`，与真正收口同一份纯函数、不写事件）；轮次筛选支持「未归轮」，处置可勾选「归入当前轮」（`round_id` 与事件同批写回）。开 / 收轮事件的操作者由调用方透传：MCP 记 `agent/{actor}`，REST 仍记 `human/web`。建议对象新增 `request_id` 回链键，advice REST 增至 15 个路径 / 18 个方法。
- **建议预检接通 G3/G4，只拦本次新增失败（#542）**：预检不再把 G3/G4 恒标「未接入」，四道闸门都按 `reasoner/pipeline_gate.py` 真跑；缺领域资产（无 `gates_smoke.json` / `shapes/*.ttl`）或导入态如实 `skipped`，不算通过。预检同时以当前断言图为基线逐闸比较，只把本次 diff 新增的 G3 未满足项 / G4 违规计入 `failed_at`，存量问题列在 `baseline.already_failing` 并标「既有问题（非本次引入）」，不再挡住无关建议，也不会因既有失败掩盖新违规。`run_gates` 新增仅关键字参数 `fail_fast=False`（默认语义不变），供预检逐道跑完再比较；领域说明页 06 闸门行按 `verified` / `skipped`（附理由）/ `closed` 分组，删除「第二期接入」硬编码，建议面板结论统一读后端返回。

## [0.13.0] - 2026-12-08

### Added

- **图谱改进轮边界（#512）**：建议与处置事件新增 `round_id`，轮号 `IR-YYYYMMDD-NN` 与 CQ 训练轮 `R13-...` 各自隔离；新增 `POST /api/domains/current/advice/round/open|close` 与 MCP `advice_round_open` / `advice_round_close`，开 / 收轮复用 `round_opened` / `round_closed` 事件形状并走同一写入路径。建议创建时自动归属当前打开的改进轮，无开轮写空串；跨轮处置只给事件加轮号，不覆盖建议归属轮。零建议轮允许直接收口。
- **建议事件并入按轮时间线（#513）**：`cq_timeline` 新增第五源 `advice`，读时合并建议资产里的处置事件（不写 `training_log`、不双写）。条目与既有四源同构，补中文摘要（提交 / 采纳 / 退回 / 拒绝 / 暂缓 / 预检未过），按轮、动作、时间过滤与 `case_id` 排除语义与其余源一致。
- **图谱改进验收判据（#514）**：新增 `cq/improvement_criteria.py` 四条纯函数判据——建议事件覆盖、采纳操作者为人、写盘审计完整、回归不退化；收口时逐条写 `criterion_result`，有 `fail` 推荐 `carried` 并在 `round_closed.note` 带失败判据，否则推荐 `closed`（可显式覆盖）。零写盘 / 基线缺失分别记 `not_applicable` / `unverified`。
- **当前领域页区分能力来源（#521）**：`capability_slots[]` 每项新增 `origin`（`domain` / `framework`），按能力名归属判定，不由「包有没有写说明」决定；`runtime.generic_capabilities` 全量给出系统自带的 7 项通用只读能力（含当前题库零引用的 `classes` / `infer` / `proof`），不再从槽位反推。02 区与「能让它做什么」都改成「本包能力」/「系统自带能力」两层分组：来源由组标题表达，槽位与题条目只留状态徽标（不再只给框架侧打标，导致「无标 = 本包」被反读）。系统自带能力的说明改为「系统自带能力，不需要领域包声明用途」，对账框不再把系统能力算进「包没写说明」。
- **当前领域 06 问拆分作者声明与系统实测（#536）**：`runtime.gates` 给出接通 / 顺延闸门与 `pipeline/gates.json` 的实际开关（关闭后显示「已关闭」），`runtime.policy` 给出语义白名单的实际类 / 谓词、生效通道与不生效通道（无策略文件时 `available=false`，坏文件只降级该行、不让说明页 500）。06 区把原先混排的「口径说明」拆成「包作者口径」（`guide.json` 声明原样呈现，标明未经框架核验）与「系统实测」两组：闸门、白名单、规则与边界（规则文件数 / 本次派生数；R* 编号跳 04 规则项并展开，R4 标「代码校验」），末句移入实测组最后。术语表补「构件齐备闸门」「语义白名单」两条 L1，不收录包内 R 编号。
- **当前领域 01 问范式对照标注来源与本体名核对（#538）**：`paradigm_map` 新增可选 `ontology_refs`（作者点名要核对的本体短名）与 `kind`（`ontology` / `implementation`），加载期严格校验、老包不带也照样加载；`runtime.paradigm_check` 按当前引擎实测逐行给出 `verified` / `mismatch`（附 `missing`）/ `implementation` / `unverifiable` 四态，只回答「在不在图里」，不从自由文本猜名字。01 区提示语拆成两句：声明这是手写迁移层而非本体视图，第四列是对方系统的类比物、本体里没有这些类；对照表加「核对」列（全不可核对时不显示，保持四列），R 编号旁给出「打开 04 问规则清单」导航。两个示例包补齐 refs，第八行「规则」标为实现层。

### Fixed

- **当前领域 05 问实体字段与创建门禁同口径（#539）**：`GET /api/domains/current/guide` 的 `entity_schema` 以前绕过 `create` 门禁，声明了 `ENTITY_SCHEMA` 但没声明 `create` / 导入的本体也会显示可填字段；现与 `/api/domains/current/entities/schema` 共用 `_entity_schema_view` 判定，不可写时只给 `reason` + `available`（可用写路径 / 仍可用的只读能力），页面不显示字段表。05 区标题改为「用接口新建实体：字段怎么填」，可写时标「当前领域可写」，并在表格下给出照抄即用的示例 curl（默认不带 `persist`，注明这条会改图、默认不落盘）。

- **建议预检与提交归一化互斥，采纳写盘永久失败（#527）**：`ontology_advice_submit` 把 `check_source` 归一化后的依据原样落进提案（每项带系统写入的 `verified`），采纳前预检拿同一份 source 复检时按 `{kind, ref, note}` 白名单判非法，`failed_at=source`，`approve_apply` 恒被拒——MCP 是唯一提交入口，整条「智能体提议 → 人采纳」断在最后一跳，提交方却拿到 `ok=true`。现允许 `verified` 回灌，但其值一律不采信、以复算覆盖，其余多余字段照旧拒绝；新增 `submit → 回灌 → preflight` 端到端用例，并断言伪造 `verified: true` 的假 IRI 仍判否。
- **预检预演探针补 `asserted`，不再把异常吞成通过（#530）**：`_breakdown` 用 `OntologyEngine.__new__` 绕过构造、只补了 `g` / `raw`，`inference_breakdown()` 读 `self.asserted` 抛异常后被两层 `except` 吞成零值，界面显示「推理新增 0」，预检却仍判 `ok=true`。现补 `probe.asserted = g`（`added = 物化图 − 断言图`），并加护栏：`simulation.current` / `proposed` 任一侧带 `error` 时预检不出 `ok=true`，`failed_at` 标「预演未完成」、`next` 说明预演未跑完、建议保持待审；补「预演无 error 且 proposed ≥ current」与「预演异常阻断通过」两条用例。
- **CQ 轮列表不再混入改进轮（#531）**：`GET /api/domains/current/cq/rounds` 新增 `kind` 参数（`cq` 缺省 / `improvement` / `all`），缺省只回 CQ 训练轮；`IR-` 前缀已能无歧义区分改进轮，读侧过滤、不动事件契约。CQ 页的轮次下拉不再出现 `IR-20261207-01`，`suggestedRoundId` 的计数只按 CQ 轮；改进时间线的「回归轮次」下拉显式取 `all` 视图，仍能选到 `IR-` 轮与挂在改进轮下的回归 run（早期挂在 CQ 轮下的历史 run 也不丢）。`resume` 的 `current_round` 与 `list_rounds` 同口径（CQ 缺省）。改进轮的开 / 收端点显式取 `improvement` 视图，返回的清单仍包含刚开 / 刚收的 IR 轮。
- **当前领域 04 区信任信息归位（#534）**：04 标题由「凭什么可信、什么会被拦」改为「凭什么可信」——规则层实测只做派生、不做拦截，标题不再承诺不存在的动作；右卡改为「推理层状态」，只留规则执行是否成功与本次新增结论数，激活耗时收进默认折叠的「激活耗时（排查用）」。规则文件级报告新增 `label` / `comment` / `rule_count` / `derived_triples` / `sample_query`，界面按业务 label 展开，显示 comment、本次派生样例（默认 5 条、可就地展开到上限、超限标注未列全）与可复制的完整 IRI 查询；新增 `POST /api/domains/current/rules/preview`（只按 `rules/` 文件名匹配、拒绝路径片段与绝对路径，`dry_run` 不改图不写盘）供「预览这条规则」，结果与激活派生并排标注。写入闸门移入 03 变更能力组末尾，措辞改为「改本体要走确认，写入不可撤销」。SPARQL 面板新增「推理闭包 / 断言图」口径切换（`/api/query/visual` 现在透传 `reasoning`），界面用中文主词、不暴露参数值；规则派生与物化结论只在闭包里可见，高亮仍映射断言图（已知限制）。
- **「可能仅 MCP 暴露」改为如实的「未接入调用通道」（#526）**：能力槽位状态 `mcp_only` 改名 `not_wired`；`agent_task` 中 5 项已声明但未注册处理器的能力（`classify` / `consistency` / `explain` / `graph_export` / `create`）不再被猜成「仅 MCP」。原因改为「已声明，但没有注册只读 / 变更处理器：页内没有可调用的通用端点」，下一步从指向查不到答案的 05 问改为 03 问的声明清单；示例题的不可用原因与 03 区「其他已声明能力」的提示同步去掉猜测口径。
- **改进轮 C4 判据改按写盘时间窗取基线（#522）**：`check_regression_not_degraded` 新增可选 `write_ts`，`evaluate()` 从本轮成功写盘审计的 `ts` 派生 `(首次, 末次)`。基线取首次写盘前最近的回归 run、after 取末次写盘后最近的 run，不再依赖 `list_runs` 的返回顺序；写盘前 / 后缺 run 分别给可区分的说明。题集规模不同（`total` 不等）改判 `unverified`（原文误判退化），写盘与回归落在同一秒也判 `unverified` 而不猜先后；不传 `write_ts` 时保留「按上一轮对比」的旧语义并在 note 注明。C3 在「有写盘尝试但全被拦截」时改说「本轮写盘全部被拦截（N 条），无成功写盘」，不再与「本轮无写盘」混同。
- **时间线条目字段集守护（#522）**：新增用例逐条比对 `advice` 与训练条目的 key 集合，训练条目单独加键而建议源漏加时直接变红。

### Changed

- **当前领域页（guide）复评收尾**：02 只展开有示例的槽位，无题无通道的 5 项收成一条 details；04 加「声明 + 推出 → 去重后」脚注、常驻对账行与不可试跑示例；`27 类` 标注「业务类 26」；首屏新增「试一题」；03 三列不再等高留白；05 复制按钮移到代码块头部、MCP URL 随访问主机派生；四处 `h2→h4` 标题跳级改 h3，5 组 11px 说明提到 12.5/13px；390 schema 表加横向滚动容器并保留目录进度。
- **当前领域页（guide）二轮复评**：04 新增「查一条推断依据 →」跳到图谱推理视图并选中个体；02 的系统自带能力收进默认折叠的 details；复制按钮补上下文 `aria-label` 与 `role=status` 播报；表头补 `scope`；术语提示开关移到常驻状态卡。
- **当前领域页（guide）P3 收尾**：六段去掉外层卡片，改顶部细分隔线（`nested-cards` 7→2）；章节编号弱化为等宽灰字；状态卡常驻「正在看 0x/06」；类计数补「含 owl:Thing」说明；去掉对账行重复的不可试跑示例数；MCP 段落注明主机/协议按实际访问调整。
- **当前领域页（guide）可读性收尾**：槽位警告与统计瓦片去掉卡片几何（nested-cards 2→0）；正文加 `text-wrap: pretty`；新增「跳到正文」跳转链接与 TOC `aria-current`。检测器 `#guide` 只剩 6 条编号 advisory。

## [0.12.4] - 2026-12-07

### Added

- **出题 / 改进要求可机检与「疑似违反」提示（#509）**：出题要求与改进要求新增可选机检描述（禁用词 / 必需词 / 字数上限 / 结尾字符），可从引号否定句等确定性特征派生；`validate_cqs` 与 `ontology_advice_validate` 逐题 / 逐建议返回 `warnings`，命中时写「疑似违反第 N 条要求（请复核）」。告警不改变 `ok` / `usable` 判定，也不拦截入库；纯语义要求如实标「不可机检」，不静默、不误报。工作台要求面板与建议配置标注「可机检 / 不可机检」，并去掉「请抽查新题」这类把注入说成强制生效的兜底文案。
- **要求归纳候选与通用 / 领域两级（#510）**：新增只读归纳候选接口，把疑似同类要求聚成组，确认前资产零变化；人确认合并后保留 `merged_from` 溯源。出题 / 改进要求新增 `scope`（`domain` / `common`），通用要求落工作区根下 `_common/` 并跨领域生效；两级并列加载、领域级优先且同 id 覆盖通用级。注入指引设加载上限，超限时响应明示「本次加载 N / 共 M」，不再静默截断。新增 cq / advice 各两个要求的候选 / 合并端点。

### Changed

- **图谱三档视图去前缀（#517）**：按钮文案由「只看原始的 / 显示推理全貌 / 只看新推出的」改为「原始的 / 推理全貌 / 推理新增」，顺序与集合关系不变（原始 ⊂ 全貌，新增 = 全貌 − 原始）。检视器只读提示、概览「切回 / 切到」引导、推理横幅与后端体检建议（`reasoner/health.py`）同步改用新档位名，避免提示指向不存在的按钮。

### Fixed

- **1280 双栏下图谱工具栏越界（#516）**：工具栏容器查询从整块工作区改挂画布列（`graph-canvas`，断点 900 → 920），不再把侧栏宽度算进工具栏可用空间；工具栏与子项补 `max-width: 100%` / `min-width: 0` 兜底。侧栏滚动条常驻可见、概览标题吸顶，内容超长时不再像「没有滚动容器」。`docs/DESIGN.md` 写明最低支持宽度 1280、推荐 1440 与两种双栏形态，并新增浏览器自查脚本 `frontend/app/scripts/check-layout-1280.js`。
- **1280 页头中段叠字（#517）**：本体只读 / 通用模式徽章降级为状态点（完整说明在悬停提示），`重载` 移出领域区、并入宽屏动作组与「更多」，`MCP 未同步 · 立即同步` 缩短为 `MCP 未同步`（点击仍同步）；页头动作收纳阈值从 1200 提到 1366，1280 下腾出领域区空间，不再压住版本号与「导入」。
- **Windows 上保存审计哈希与产物仓路径键（#511）**：审计哈希改为内容口径——先归一 `\r\n` / `\r` 为 `\n` 再算 sha256，跨平台同一内容得到同一哈希；本体保存改 `write_bytes` 落盘，Windows 上写入统一 LF，源码视图与手工编辑不再产生整文件 diff；产物仓 manifest 的 `artifacts` 键与 `slice` 字段改用 `as_posix()`，不再持久化反斜杠。新增 `.gitattributes`（`rounds/** -text`）防止 `core.autocrlf` 改回 CRLF，并新增 Windows CI job。
- **Windows 历史审计记录会失配一次**：旧记录按 CRLF 原始字节算哈希，升级后同一文件按规范化口径算，哈希值会不同。这不是内容被篡改，是旧值本身跨平台不可比的必然结果；存量本体下次保存即归一，ubuntu 历史记录不受影响。

## [0.12.3] - 2026-12-06

### Added

- **未关项台账投影与查重归位（#504）**：SDK `process` 新增 `project_ledger(events)` 三视图（`open` / `closed` / `ever_registered`）与 `already_registered(events, item_ref)`；写路径在登记 `open_item_recorded` 前按「曾登记全量（含已关闭项）」查重，关闭后再登记同一 `item_ref` 会返回错误且不落盘。`cq_resume` 新增 `open_items` 与 `recommended_outcome`（推荐值只给 closed / carried，`abandoned` 仍由人显式填写）。
- **独立产物仓导出与独立重放（#501）**：收轮后异步导出本轮切片（事件 / 本体定义快照 / CQ 集快照 / 该轮最新一次回归明细），导出失败不影响收口；新增 `POST /cq/artifacts/export`（补导一轮或全量重建）、`GET /cq/artifacts/manifest` 与 `GET /cq/artifacts/replay`（按 `subject_ref` 仅从产物仓重放，并可对比运行态），CLI 另有 `artifact export / rebuild / manifest / replay`。`manifest.json` 按 `timeline_id` / `subject_ref` 建索引，记录内容 sha256、`last_seq` 水位与缺号 / 乱序 / 运行态被清等显式标记；产物仓只读导出、不写回运行态，无 git 环境同样可用。复制运行态到新工作区身份时铸造新 `timeline_id` 并从 seq 1 起算，旧事件不混入新时间线。REST 端点总数 93 → 96。
- **SDK 过程内核 `process`（#496）**：新增零领域词、零 IO 的纯函数模块，集中事件形状（17 类：决策 / 轮次 / 未关项 / 判据 / 证据 / 闸门 / 动作 / 迭代 / 熔断 / 零建议声明）、决策三态转移（`pending / followup / resolved`，撤回优先）、轮次结论派生（只给 `closed / carried`，`abandoned` 必须由人显式填写）、时间线断档检测与 `timeline_id` / `seq` 信封。训练线的读时投影与写路径改为共用 `process.decision_status`，删除两份独立转移实现；`training_log.jsonl` 追加两个信件封键，旧行仍可读。存量事件重放投影与改造前逐字节一致（`tests/fixtures/` 留档）。

### Changed

- **本体保存写盘事务边界收紧（#502）**：备份 / 写盘 / 引擎重建 / 审计追加收进同一事务边界。审计追加失败会把本体文件与领域运行态一并回滚并返回 500，不再出现「本体已改、审计缺失」；引擎重建失败从备份恢复并落 `outcome=blocked` 审计，`before_hash` 为写盘前真实哈希、`after_hash` 留空。审计追加后 `flush + fsync`，读侧容忍截断尾行。代价：审计目录不可写或磁盘满时 save 会失败并回滚。
- **框架契约去领域化，`PLUGIN_API` 升至 `"2"`（#497）**：`capability_match` / `orchestrate` / `assign` 三个「智能体任务编排」动作移出适配器契约，改由领域包经 `QUERY_HANDLERS` / `APPLY_HANDLERS` 注册；框架能力表默认清空，契约只保留 `consistency` 等通用方法。`AboxStore.revoke` 参数改为中性的 `subject` / `target`。删除 `/api/domains/current/ontology/revoke` 与 `/api/domains/current/ontology/import` 两个领域形状端点（批量导入 / 撤回能力由领域按自己的出口承载），REST 端点总数 95 → 93。SDK 版本升至 `2.0.0`；示例领域与内置「导入的本体」同步声明 `PLUGIN_API = "2"`。

## [0.12.2] - 2026-12-06

### Added

- **改进时间线（#491）**：建议面板右上新增「改进时间线」只读弹层，单页聚合一条建议的「提出 → 预检 → 人决策 → 写盘 → 回归运行」；每节点可展开原始事件，缺失数据保留占位（无预检 / 无决策 / 无审计 / 无回归），轮次筛选只影响回归节点。全部数据来自既有 GET 端点，不新增写路径。
- **本体保存结构化审计（#492）**：`POST /api/ontology/save` 每次成功或被拦截都写一条 JSONL 审计，含领域 / 工作区 / 文件路径、自报操作者、原因、`proposal_id`、`outcome`、before/after 内容哈希与编辑模型摘要；新增 `GET /api/ontology/audit` 支持按领域 / 工作区 / 路径 / 建议编号过滤。`SaveOntologyRequest` 新增 `reason` / `proposal_id` / `actor_type` / `actor` 可选字段，旧调用方行为与响应不变。
- **平台总览页与审核工位说明（#490）**：新增 `docs/guide/平台总览.md`，把平台拆成「本体定义 / CQ 集 / 过程产物 / 人决策」四块，每块给出职责、工作台入口、REST / MCP 路由与手册链接，并用一条建议的生命周期串起四块；mkdocs 导航首层加入「平台总览」，用户手册第 11 章标注「建议审核」。新增 `skills/advice-review/SKILL.md`，说明审核人看什么、四种处置如何授权、决策落在哪，并从技能入口与平台总览引用。

### Fixed

- **证据核验与预检门级别如实标注（#493）**：`advice/diff.check_source` 不再把 `kind=text` / `kind=file` 默认标成 `verified=true`——只有 IRI 存在性核验通过才为 true，文本 / 文件证据一律 `false`，前端区分「已核验 IRI」「未核验」「未能核验」。预检的已接入闸门改由 `pipeline/gates.json` 实际开关决定（`gate_switches()`），`deferred_gates` 区分「已启用但未接入」与「已关闭」；界面与提示显示「预检通过（G1/G2 已验）」这类门级别限定。G 门检查逻辑本身未改。

### Changed

- **门面定位改为「智能体执行产出、人做业务决策」平台（#490）**：README 首段不再自称 Demo / 开箱即用工具，改为平台定位并把平台总览链接置顶；PRODUCT 的 Users 覆盖领域包作者 / 建模师、审核工位的人、智能体接入方三类角色，新增 Collaboration 段写清人决策职责与「操作者自报」口径（可追溯但不做身份认证）。

## [0.12.1] - 2026-12-06

### Added

- **Web 决策卡支持「暂缓作答」（#488）**：选项旁新增 `暂缓作答`，提交 `conclusion=defer` + 可选说明，决策进入 `followup` 并出现在题级 / 轮级待跟进区，后续仍可继续表态。它不是第二个改结论控件——只挂起决策、不改变答案；defer 后授权语义与普通提交一致，真人不再需要脚本代发。
- **跨轮未关项可登记与关闭（#485）**：新增观测事件 `open_item_recorded`（`title` / `kind` / `item_ref` 必填，`detail` 可选；`kind` 限 `verification / issue / improvement`）与 `open_item_closed`（`item_ref` / `evidence_ref` 必填，`resolution` 可选）。同 `item_ref` 的两条事件构成跨轮关系，`round_id` 由全局横切注入；关闭必须附证据由服务端强制。时间线可回溯「登记 → 跨轮带 → 附证据关闭」，不新增未归属读数；「连续 2 轮未关转人工」仍是流程约定，不在服务端做判龄机检。
- **零建议轮可写 `advice_skipped` 声明（#481）**：新增观测事件 `advice_skipped`，由建模官在核对完证据包后亲自经 `cq_training_write` 写入；`round_id` 与 `reason` 必填，`evidence_ref` 可选。有建议时不写本事件，建议仍走既有通道，两者互斥供判定方交叉核对。事件必须归轮，按轮时间线可读，不计入未归属；「事件缺席」从此表示「未声明 / 待追问」，不再与「本轮无建议」混同。
- **轮次筛选覆盖概览、待决与题目标注（#470）**：切换轮次时，协同指标、题干提及覆盖、`cq_resume` 的待决 / 待跟进 / 轮级待确认与回归历史一起按轮重取，并标注「题集累计 / 本轮口径 / 未归属视图」；未归属视图下指标回落到全量并明示。决策投影补 `round_id`，`GET /cq/resume` 新增可选 `round`。题目列表保持全量，只给本轮有动作的题打标、标出最近回归所属轮次；反查不到当前题集 id 时给出说明。
- **CQ 轮次在界面可见、可选、可开收（#466）**：概览 / 题目 / 训练共用轮次条，显示当前轮次号、进行中 / 已收口、开轮时间与收口后追加条数，无开轮记录时明确写「当前未开轮」；下拉可按轮筛选，训练时间线与回归记录跟随。新增 `GET /cq/rounds`、`POST /cq/rounds`（开轮）、`POST /cq/rounds/{id}/close`（收轮）三个 HTTP 出口，人不必再绕道 MCP；题目详情与最近评估补轮次标记。
- **CQ 按轮消费口径（#467）**：回归 run 与 `coverage_cache` 补 `round_id`（缓存保留最新一次但标明来源轮）；`GET /cq/runs` / `/cq/coverage` / `/cq/metrics` 新增可选 `round`，不传保持全量口径；`coverage` 按轮时只算该轮涉及的题，`metrics` 按轮过滤事件 / 审计 / run / 已归轮度量；新增 `GET /cq/rounds/{id}/cases` 从事件流反查题目，不改题目结构。已知轮次的回归度量写入 `round_id`，系统级度量仍不带轮。
- **轮次边界规则（#468）**：`round_id` 校验拒绝系统保留值 `__unassigned__`，避免该轮事件既查不到也不进未归属桶；`timeline` 的 `round` 视图补 `opened_count` / `closed_count` / `post_close_count`，重复开收与收口后追加如实计数，不静默采用最后一条。
- **整集入库可写套件级作者留痕（#463）**：新增观测事件 `case_suite_authored`（`suite` 必填、`summary` 可选，可带 `round_id` 与 `actor`），经 `cq_training_write` 写入；整集覆盖入库不再只能靠审计 `save` 充当间接证据。既有逐题 `case_authored` / `case_released` 的 schema、文案与写入路径不变；时间线归入观测类，事件记录显示「整集入库」。
- **`cq_case_upsert` 标明「按新增处理」（#464）**：传入的 `id` 在当前题集中不存在时，返回新增的 `id_not_found` 字段说明「已按新增处理」，调用方不必再读 `action` 才能发现旧 id 没命中；id 存在时响应与当前一致，不改变 upsert 的「有则更新、无则新增」语义。
- **训练页补齐轮级决策入口（#460）**：不带 `case_id` 的决策（是否接受收口依据、放行、下一轮方向、熔断恢复等）原来只显示计数、没有可操作落点，人只能口述让智能体转述。训练页在「人机分工」条下方新增「轮级待确认」区，复用题级决策卡（授权 → 选项 / 说明 → 二次确认 → 提交）；角色条「N 件待决定」与「下一步 → 去处理」把轮级决策并入门槛，只有轮级待决时「去处理」也会定位到该区。概览的 `decision_counts` / `pending_questions` / `next_suggested` 口径不变，`feedback_received` 仍由通道注入来源（Web = `direct`）。

### Changed

- **CQ 复评修复（R4）**：`load()` 写操作后必须补一次刷新（单飞只丢重复挂载/探测）；训练页未评估时通过率显示「— / 未评估」并新增「18 待评估题」胶囊；决策卡把授权与选项提到说明框之前、嵌在题卡时隐藏重复题号，选项位置从 y≈874 提到 762。
- **CQ 来源面板渐进披露**：只在 ≥2 个来源或存在未登记 source_id 时出现；单来源题集不再占一整块。面板去掉「全部」大圆，改为与交付条件同形的胶囊（名称 · 题数 · 覆盖 · 通过），筛选后提供「显示全部」。
- **CQ 轮次闭环**：开轮成功后自动切到该轮并提示；收轮面板按本轮数据预填结论（已达交付线→正常结束，否则→带到下一轮），并展示本轮题数/通过数/最近评估摘要；面板文案改为「正常结束 / 带到下一轮 / 放弃本轮」，不再暴露 `__unassigned__`。
- **CQ 五步锚点**：`cq-step-create` 指向题目页「新增题目」按钮，点「建题」不再空跳。
- **训练页首屏（信息重排）**：试跑台移到训练现场之后；四张统计卡压成一行胶囊；有待裁定题时隐藏「从这里开始」「流程正常」与看板说明。1440 下第一张待裁定卡从 y≈615 提到 **y≈456**，问题本身进入首屏。
- **CQ 概览「未知 ≠ 0」**：待裁定 / 未对上本体 / 回归未通过改为 `number | null`，取数失败或未评估时显示「—」并给出状态说明；未评估时不再显示「回归未通过 0」；部分数据缺失时概览就地提供「重试」。统一「待拍板」为「待裁定」。
- **CQ 首屏加载（性能）**：`cqSet` 与其余元数据并行、轮次相关接口只由轮次 effect 取数；`load()` 改为单飞并稳定回调身份；CQ 页不再因 `domainInfo` 首次加载而整页重挂；内容探测在首屏数据到达后才启动。概览增加骨架屏，加载中不再渲染成 0。实测首屏稳定时间从此前 25–30s 降到约 4s，检测器 URL 扫描不再超时。
- **CQ 复评收尾**：概览三个数字可直接带着缺口筛选进题目页（未对上本体 → 未锚定、回归未通过 → 未通过）；详情里的来源卡只在真正登记过时出现，未登记来源改为一行可行动提示；未开轮跑评估在确认框里提示「会归入未归属」；轮次文案统一为「收轮 / 正常结束 / 已收轮」，决策词统一为「待裁定」；合并 `.cq-overview` / `.cq-training-stats` / `.cq-skeleton-line` 的重复 CSS 定义。
- **CQ 回答后直达处置**：训练页决策卡提交回答后，结果条给出「去处置这道题 →」，点击选中该题、切到题目页并滚到处置区，省掉「切页 → 找题 → 滚到底」；轮级决策不显示该入口。术语说明补「轮次 / 来源」；题集标识在概览与题目页改用等宽 `code` 呈现，不再把 snake_case 混进正文。
- **CQ 复评 Top 3**：① 阶段词按 `failure_triggered` 拆分——没跑过叫「未评估 / 待评估题」，跑过没通过叫「回归未通过」，0/20 不再冒充未评估；② 题卡内不再重复 `#Qxx` 锚点，授权提示 `id` 按 decision 唯一，修复 `aria-describedby` 指错卡；③ 带缺口筛选进题目页时，列表头下方新增可见的「× 清除筛选」，并给从训练页「去处置」过来的用户一个「← 回到训练队列」出口；决策回执补 `role=status`。
- **CQ 复评收尾（第二轮）**：决策卡授权改为「每轮一次」——训练现场顶部一个「本轮授权」勾选，勾一次本轮所有决策卡可提交，换轮自动取消；术语统一：`待裁决 → 待裁定`、`件待裁定 → 题待裁定`、`件轮级待确认 → 条轮级待确认`、`修改 → 交回改写`、屏上 `未锚定 → 未对上本体`；合并 `.cq-tab` 与 `.cq-training-stat` 的重复定义，恢复与检视器一致的分段药丸标签。
- **CQ 复评收尾（第三轮）**：授权条补可见状态（已授权常驻、未开轮写明「本次授权」、选项不再置灰读不清，未授权点回答把焦点送到授权勾选）；不可逆处置（启用 / 拒绝）加就地确认，暂缓免确认；术语收尾到后端 verdict、成熟度句、训练提示、动作清单与处置回执（统一「交回改写 / 未对上本体」）；`待裁定` 计数拆成「N 题 · M 条」；KPI 数字回到 18px，与筛选行区分。
- **CQ P2 连通性**：`只提交说明` 提交后也出现「去处置这道题 →」，同时降级为说明框旁、有文字时才出现的小入口；未授权提示收口到顶部授权条一处，卡内不再每张重复一条（8 张卡 8 条 → 1 处），所有可提交控件 `aria-describedby` 指向同一条；决策卡支持 `1-4` 选答案、`Enter` 确认。
- **CQ P3 polish**：破坏性操作确认统一为「标题 + 后果清单 + 继续？」（批量 / 导入 / 删除 / 评估）；题集标识去掉边框只留等宽浅底，不再像可点徽标；390 阶段条改单行横向滚动，不再把「回归通过」挤到第二行。
- **CQ 复评收尾（第四轮）**：授权改为使用中就地确认——点回答时卡内出现「这一条将记为『你已确认』+ ☐ 本轮剩下不再逐题确认」，顶部授权条只作加速器与状态显示；训练卡「还差」改用显示名（未对上本体 / 回归未通过）；收轮前按当前轮取未决数并需勾选「我知道还有未决项」才能收；批量/导入/删除/评估改用页内确认对话框，清单写真实后果；题目页未评估时只保留一个「跑一轮评估」并删掉指错的指路句。

### Fixed

- **同题多条待决决策不再被遮蔽（#475）**：题卡原来只渲染排序后的第一条 pending 决策，另一条在 Web 没有提交入口。现在题卡渲染该题全部 pending（及 followup）决策，先提交哪条不影响其余决策的可见性；按轮筛选时也按「任意一条属于本轮」判定待裁定，不再只看第一条。
- **轮级 followup 决策回到可见区（#476）**：无 `case_id` 的决策被 defer / 未授权进入 `followup` 后，原来在轮级区、题卡与页面级待决列表里都消失。训练页「轮级待确认」区现在并入同轮的轮级 `pending_followups`，可继续授权 / 选择 / 提交，不再永久悬置。
- **界面发起的回归归入当前轮次（#471）**：`cqRun` 请求补可选 `round_id`；发起回归时优先用轮次筛选值，选「全部轮次」时回落到 `cq_resume.current_round`，选「未归属」时显式按未归属写入。新 run 与 `coverage_cache` 不再落进「未归属」桶，按轮回归查询能立即看到刚跑的结果。
- **并发写题集不再静默丢写（#462）**：`cq_store` 按工作区加进程内可重入锁，把 `save_set` / 单题增删改 / 导入 / 覆盖缓存写回的「读-改-写」整段串行化；MCP `cq_case_upsert` 的 exists 判断与写入也纳入同一把锁。临时文件名改为 `uuid` 唯一，避免并发写同一个 `.json.tmp` 互相截断；`requirements` 的落盘同步处理。单进程部署下并行 upsert 不再出现「返回 ok 但断言被覆盖」，串行行为与返回结构不变；多进程部署仍需文件锁或单写队列。

## [0.12.0] - 2026-12-05

### Added

- **单题增删改与处置支持轮次归属（#455）**：`cq_store.add_case` / `update_case` / `delete_case` 与 REST 三个单题端点、MCP `cq_case_upsert` / `cq_case_remove` 新增可选 `round_id`；处置端点（`POST /cq/cases/{id}/disposition` 的 `round_id` body 字段）同步支持。同一值写进题集审计行、`case_authored` / `case_released`、`case_disposed` 与 revise 派生的 `action_requested`，`timeline(round_id=…)` 能召回本轮改过 / 处置过哪几道题。Web 题目页的增删改与处置自动从 `cq_resume.current_round` 取值；`round_id` 只做事件归属标签，不写进题目对象，不传时旧调用方行为与落盘结构不变。
- **决策事件支持轮次归属（#451）**：`cq_decision` 的 `ask` / `feedback` / `withdraw` 新增可选 `round_id`（REST `POST /cq/decision` 同步支持）；同一值写进 `decision_asked` / `feedback_received` / `intent_pending_marked` / `action_requested` / `decision_resolved_by_self` 的事件 `content`，按轮时间线可召回人裁定与派生动作。`cq_resume` 新增 `current_round`（最近一条开轮的轮次号，无开轮时为空串），Web 决策卡自动带上它，拿不到时仍按原行为提交。字段可选、非法格式不落盘，来源（`direct` / `agent_relay`）与决策状态语义不变。
- **`mcp_status` 补系统 / 本体版本字段（#450）**：MCP 自省工具新增 `system_version`（发版号，取 `config.version.project_version()`）与 `ontology_version`（优先 `owl:versionInfo`，否则本体文件 mtime），与 `GET /api/health` 同名同义、同一解析函数；只按工具查询的调用方也能拿到版本号。字段每次调用现读当前运行时，换域 / 热重载后跟随当前本体，`system_version` 不变。握手层 `serverInfo.version` 与既有工具数量不变。
- **`cq_regression` 接入 actor 自报（#448）**：MCP 回归写侧补齐 #440 漏掉的最后一个写工具，新增可选 `actor`（格式与其余工具同尺子，不传回落 `mcp`，非法返回 `invalid_actor`）。传入后同一值同时落进回归 run、`regression_run` 事件与 `cq_evaluated_real` 指标，`actor_type` 保持 `agent`；断言官（`duanyanguan`）在 MCP 通道不再固定记为 `mcp`。`actor` 仍是自报，不构成调用者身份验证。
- **CQ 轮次从训练事件扩到四源（#446）**：`cq_set_write` / REST `PUT /cq/set`、整集导入、`cq_regression` / REST 全量回归、`cq_iteration_write` 新增可选 `round_id`；题集审计行、回归 run、迭代档案都带出同一字段，`cq_regression` 的 run 与 `regression_run` 事件同值。`timeline(round_id=…)` 对训练事件 / 审计 / 回归 / 迭代四源统一过滤，`unassigned_count` 改为四源总和并新增按源拆分的 `unassigned_by_source`；非法格式与事件流用同一把尺子拒绝（空格 / 中文 / 超长都不落盘）。字段全部可选，不传时旧写入结构与读路径不变；单题调试回归仍不写 runs/，不产生轮次落点。
- **MCP 写动作可自报 `actor` 角色（#440）**：`cq_set_write` / `cq_case_upsert` / `cq_case_remove` / `cq_decision` / `cq_action_complete` / `cq_training_write` / `cq_iteration_write` / `ontology_advice_submit` 新增可选 `actor`，事件行、审计行、建议对象的 `created_by` 与提交事件都记录该值，小队六个角色（`guanjia` / `chutiguan` / `zhengjuguan` / `duanyanguan` / `jianmuguan` / `lianluoguan`）不再共用 `agent/mcp` 一个身份。只校验格式（小写字母开头、最长 32 位的 `[a-z0-9_-]`），不做白名单；不传回落 `mcp`，旧客户端行为不变；非法格式返回结构化 `invalid_actor`。`cq_decision` 的 `source=agent_relay` 与 MCP 的 `actor_type=agent` 保持不变（不开放人话代交伪装路径），`cq_case_upsert` 的题对象与 `case_authored` / `case_released` 事件改由同一 `actor` 写入。`actor` 仍是自报，只解决「能区分谁调的」，不构成调用者身份验证。
- **CQ 验收判据核对落成训练事件（#443）**：新增观测事件 `criterion_result`，把 `05-判据核对` 的逐条结论写进服务端：`round_id` 必填，`criterion` 为跨轮稳定 slug（`^[a-z][a-z0-9_-]{0,31}$`，不接受 `C1` 这类当轮序号），`result` 五值封闭（`pass` / `fail` / `deferred` / `unverified` / `not_applicable`，后两者分开表示「本轮不采集」与「做了但证不了」），`evidence_ref` / `note` 可选。同 slug 跨轮可聚合，为「连续两轮未关」规则提供数据前提；时间线用 `kinds=criterion_result` 读回，摘要形如「判据 judge-separation — 未验」。框架只校验形状，不校验判据该判什么、也不检查本轮条数是否齐全；不写本事件的轮次行为不变。
- **CQ 训练事件新增轮次边界与 `round_id` 过滤（#442）**：新增观测事件 `round_opened`（轮次标识 / 现场快照 / 基线 / 说明）与 `round_closed`（`closed` / `abandoned` / `carried` 收口状态），经 MCP `cq_training_write` 写入；`round_id` 限 1–64 位字母 / 数字 / `.` `_` `-`，轮次相关可选字段不接受空串。其余 18 类事件均可选携带 `round_id`，不传时旧客户端行为逐字节不变。`timeline()` / `GET /api/domains/current/cq/timeline`（`round`）/ MCP `cq_timeline`（`round_id`）支持按轮过滤：只返回同轮训练事件，回读 `round.opened` / `closed` / `outcome`，同轮缺开轮记录时标 `no_round_opened`；传保留值 `__unassigned__` 可查未归属训练事件，响应另带 `unassigned_count`。事件摘要与中文标签补齐「开轮 / 收轮」。
- **CQ 集新增来源登记与按来源统计（#437）**：题集顶层新增 `sources[]`（`id` / `kind` / `name` / `ref` / `registered_at` / `actor` / `note`，`kind` 复用 `workspace` / `manual` / `review`），题目用 `source_id` 指向来源；缺失来源归入隐式 `legacy`，未知 `source_id` 只进 `unknown_source_ids` 软提示、不拒绝。三处消费方同时落地：CQ 页新增「来源」面板（逐来源题数 / 覆盖率 / 最近一次回归通过率，点击筛题并可「只评估该来源」）、题目详情新增来源卡片、回归 run 新增 `by_source` 归集且 `POST /api/domains/current/cq/regression/run` 支持可选 `source_id`。`sources` 缺省保持旧行为，单题增删改沿用磁盘登记，整集导入不传则重置；`cq_set_write` 支持可选 `sources`。未知字段 / 空 id / 重复 id / 非法 kind 写盘前 400。
- **编辑模型新增 `labels` 全量语言变体，保存按语言逐条对齐（#434）**：`GET /api/ontology/edit-model` 在单值 `label`（显示用，按 zh > en > 无语言 > 其他语言选）之外，为类 / 对象属性 / 数据属性 / 个体补充只读 `labels: [{value, lang, datatype?}]`。`POST /api/ontology/save` 不再用单值覆盖 `rdfs:label`：无改动另存逐条保留双语 / 三语 / 无语言 / 显式 datatype 标签；只改显示语言那一档时，其余语言原样保留。`labels` 缺省（null / 省略）仍按旧单值语义写回，旧调用方不感知。

### Fixed

- **未归属统计不再混算体验埋点（#458）**：`timeline` 的 `unassigned_count` / `unassigned_by_source` 原来把所有无 `round_id` 的事件都算作漏轮，导致真人一打开训练页（`workbench_viewed`）`training` 未归属必然非零，判据 2 出现假阳性。现在按 `ROUND_AGNOSTIC_EVENTS` 分层：轮次无关的体验 / 埋点事件单列到 `round_agnostic_by_source`，`unassigned_count` 只统计真正漏轮的业务事件；`timeline(round_id=…)` 的 `items` 过滤不变，`__unassigned__` 仍可回读这些事件。
- **回归写回覆盖率的审计行补轮次号（#454）**：`cq_store.record_run_cache()` 写回每题 `coverage_cache` 时，`save_set()` 调用漏传 `round_id`，导致带本轮时间戳的 `system/system` 审计行在 `timeline(round_id=R)` 里查不到，`unassigned_by_source.audit` 多计一条。现在随 `run["round_id"]` 透传（MCP 与 REST 两条路径同时覆盖），不传轮次的回归仍写旧结构、行为不变；actor 保持 `system/system`，不改单题增删改的轮次归属。
- **切换领域后 MCP 不再丢失框架级建议工具（#436）**：`/control/switch-domain` 的 `_reregister_tools()` 把 6 个 `ontology_advice_*` 混进「通用工具」集合，换域时按并集删除、却只重挂引擎通用工具，导致工具数从 22 掉到 16 且无法自愈。工具改为按生命周期分三类：领域工具 / 框架通用工具 / 框架级扩展工具（建议工具等，登记为可重放的注册器），换域时各走各的注册器。`/control/status` 新增 `extra_tools` 计数，API 的 `mcp_sync` 同步透传 `generic_tools` / `extra_tools`。
- **`--domain imported` 无导入态本体时降级启动，不再 `exit 2`（#438）**：当前导入工作区被删除后重启 MCP，`load_imported_runtime()` 抛错被 `main()` 转成 argparse 错误直接退出。现在启动期回退到配置的默认领域继续服务，stderr 打警告，`/control/status` 标 `degraded=true` + `degraded_reason`；页面顶部显示「MCP 降级运行」。成功换域后降级标记清除。没有任何可回退的默认领域时仍诚实报错，不随便猜一个领域。
- **导入含 SHACL / SKOS 的本体不再把默认命名空间判成 `sh:#` / `skos:#`（#433）**：`resolve_ns()` 在 xml:base 之后新增「TBox 声明主语所在前缀」优先级——`owl:Class` / `owl:ObjectProperty` / `owl:DatatypeProperty` / `owl:AnnotationProperty` / `owl:NamedIndividual` 的主语命名空间优先于全图术语频率，且业务词表优先于 SHACL / SKOS / DC 等元词表；频率兜底也扩展排除了这些元词表。SHACL 形状带来 9 个 `sh:` 术语、业务只有 8 个 `ex:` 术语时，`edit-model.namespace` 仍为业务前缀，保存不再把类 / 属性写进 `sh:` 并删除原实体；原 `skos:altLabel` / SHACL 声明原样保留。默认 `agent_task` 与带 `xml:base` 的 RDF/XML 行为不变。

## [0.11.1] - 2026-12-03

### Added

- **本体改进建议首次有用户文档（#427）**：新增手册第 11 章《本体改进建议》——讲清「智能体读上下文 → 提交 diff → 人审核（预检 → 采纳写盘 / 退回 / 拒绝 / 暂缓）→ 被退回的重写」主路径、三份资产与枚举上限、四个处置动作与六种合法迁移、G1/G2 已接通而 G3/G4 如实标 `deferred` 的口径，以及与 CQ 审核门控的区别。附录速查表补齐 10 个路径 / 13 个方法与 6 个 `ontology_advice_*` 工具；手册功能地图与站点导航同步，不再只有「建议 6」这个数字。
- **DESIGN 补 `advice/` 子系统（#428）**：设计文档新增 §3.7（九个模块职责 + 数据流 + 五条架构边界）、§8.4（10 路径 / 13 方法按读与上下文 / 提示词与要求 / 请求与处置三组）、§13 目录树 `advice/` 逐文件注释；§9 补一句说明这 6 个工具是智能体的唯一提交通道。
- **手册界面速览补四处能力（#429）**：图谱内 SPARQL 查询与命中高亮、右栏「改进建议」标签（含待审角标与审核路径）、页头版本与「关于本系统」（区分 `system_version` 与 `ontology_version`）、领域页术语气泡；「工作区结构」一行同步改为「编辑区（在线编辑 / 改进建议）」。
- **编辑模型补三项声明：SHACL `shapes` / SKOS `altLabels` / 继承 range 回填（#420）**：`GET /api/ontology/edit-model` 新增 `shapes` 段（具名 `sh:NodeShape` → `shape` / `targetClass` / `properties`，含 `sh:minCount` / `sh:maxCount`；`sh:property` 的 BNode 在只读提取路径放开，`sh:path` 仅处理简单 IRI，inverse / sequence 路径跳过）；classes / objectProps / dataProps / individuals 每条目新增 `altLabels`（`skos:altLabel` 去重、不回落短名）；objectProps / dataProps 的 `range` 沿 `rdfs:subPropertyOf` BFS 回填最近声明，新增 `parent` 给出 range 来源（环终止、同层多父取排序第一个），domain 不扩。`edit_model()` 局部跳过 `rdf:type sh:NodeShape` 的主语，SHACL 形状不再混进编辑器个体；`_meta_namespaces()` 的全局个体口径不动。三项字段恒在（`shapes: []` / `altLabels: []` / `parent: null`）；保存写回不把继承来的 range 物化到子属性，显式改成不同值时才写回，SHACL / SKOS 声明原样保留。

### Fixed

- **多语言 `rdfs:label` 按语言优先级取值，不再由文件行序决定（#431）**：`Graph.value()` 返回迭代序首个宾语，同一 IRI 先写 `@en` 就取英文、先写 `@zh` 就取中文；raw 与物化图插入序不同、`rebuild_graph()` 重建后同一调用还会翻转，导致约 40% 的类在编辑模型 / 图谱里显示英文 id。新增 `ontology_plugin_sdk.engine.pick_label()`（`reasoner.engine` 同名再导出，`FakeEngine.label()` 与真引擎共用一份实现）：zh 系（大小写不敏感，`zh-cn` / `zh-Hans-CN` 都算）> `en` > 无语言标签 > 其他语言，同档多值按字面量排序确定化；`label()`、`edit_model()` 的 `label` 与规则清单（`reasoner/rules.py`）统一走它。缺 label 时仍回落短名 / 留空，`#108` 的无损往返语义不变；`merge_check` 按 label 集合对齐，保持原样。
- **SERVICE 联邦查询改为解析层拒绝，不再外呼（#422）**：`query_sparql` / `query_visual` 入口用 rdflib 解析树检测 `ServiceGraphPattern`（不文本匹配，`FILTER(CONTAINS(?x, "SERVICE"))` 这类字面量不误伤），命中即 400「联邦查询不支持：SERVICE 缺隔离与超时控制，与单机定位冲突」；普通 SELECT / ASK / UPDATE 拦截行为不变，MCP `query_sparql` 用具名 `error` 字段回传。响应毫秒级返回，不再等待远端网络。
- **G1 闸门删除死码 owlready2 增强路径（#423）**：owlready2 0.51 的 `is_owl_full` 属性存在但为 `None`，调用必抛 `TypeError`，导致每轮过闸都带一行「G1 owlready2 判定失败」的永久降级噪音。G1 收敛为结构断言版（主键陷阱检测），`evidence.owl_full_check` 恒为 `structural`，G1 不再出现在 `degraded`；主键陷阱反例仍正常拦截且 remediation 不变。
- **删除当前导入工作区后 MCP 跟随切回默认领域（#424）**：`_exit_imported_if_current()` 此前只做 `DOMAINS.activate(default)` + 清指针，未通知 MCP；删除后 API 已回默认领域、MCP 仍停在已删除的导入领域。现在切回后调用 `_mcp_follow()`，MCP 可达时再用 `_mcp_sync_view()` 复核实际领域；两个删除端点（仅删源文件 / 全删）的响应都带 `domain` / `mcp_synced` / `mcp_error` / `mcp_sync`。MCP 不可达时删除仍成功，但响应带未同步告警；前端「管理导入数据」在成功提示里补一行告警。`--domain W` 固定启动的 MCP 仍需重启或改动态加载（手册已注明）。

## [0.11.0] - 2026-11-30

### Added

- **本体导入接受 Turtle / N-Triples / JSON-LD，源码视图与备份跟随实际格式（#405）**：`POST /api/ontology/load` 不再只认 `.owl/.rdf/.xml`——扩展名只作提示，核心文件按**内容嗅探**（`reasoner/rdf_format.py`），`.ttl` / `.nt` / `.n3` / `.jsonld` 与 RDF/XML 同等对待；落盘统一叫 `source.owl`，里面装 Turtle 也能加载，`reload` 与重启后的新引擎走同一条格式判定，不会「传得进去、加载 500」。`GET /api/ontology/source` 新增 `format` / `media_type` / `extension`，`content` 仍是逐字原样回读；前端源码弹窗按格式选高亮器（Turtle 专用词法高亮，JSON-LD 明确降级为纯文本，不再整段错位），「原样备份」的 MIME 与扩展名反映真实格式。同一本体以 Turtle 与 RDF/XML 上传，查询结果逐条相同。
- **会话级临时图：一份本体 + 多批记录可分别判定、互不覆盖（#406）**：新增 `POST /api/ontology/session-graph`（结构化记录或短名三元组）与 `DELETE`（清空 = 从源文件重载基线），把「先装本体、再逐条提记录」接进只读态：只在「导入的本体」可用，只写个体（类型 / 对象属性 / 字面量，不写 TBox），只在进程内，不落 `extensions/`、不覆盖源文件、重启即失；写入后立即重推理，临时个体参与推理链。`GET /api/ontology/session-graph/audit` 回查写入 / 清空审计（actor 不落空）。对外措辞是「输入缓冲」，不是「导入本体可写了」。
- **判定结论落成资源：逐条裁决 + 明细 + 内容哈希 + actor（#407）**：新增 `POST /api/ontology/judgements` / `GET`，一条检查 = 一条 SPARQL SELECT，返回的每一行就是一条违规（0 行 pass、>0 行 fail、跑挂 error 不读成 pass）；返回逐条 `hit_count` / `details`（`record` / `slot` / `source` 变量名直接对应记录 id / 槽位 / 原文出处）与 `batch_hash`（RDFC-1.0 规范化图哈希）、actor。复用 `cq_store` 的 `runs/` 存储与 `list_runs`，但判定 run 放 `runs/judgement/` 子目录：CQ 的 `expect` 是「答案不符」、判定 fail 是「发现违规」，方向相反，不混语义、不污染 CQ 回归 / JUnit / 议程。
- **会话图断言清单 + 全量重建，支持按记录替换（#412）**：会话断言按主体保存，每次重建都是 `raw + 全部会话断言 + expand`，同一批断言连提 N 次 `triples_total` 恒定，派生边不再跨批累积；`replace: true` 只替换本批涉及的记录名，其他记录与派生不受影响；审计新增每批 `assertions` 条数与 `replace` 标记。清空语义不变（仍是从源文件重载基线）。
- **字面量按 `rdfs:range` 定型，标注属性可写（#413 P4）**：声明 `xsd:decimal` / `xsd:integer` / `xsd:date` 等的属性按声明类型写图（`xsd:decimal` 用 Decimal，SPARQL `SUM` 精确、阈值比较可用）；`rdfs:label` / `rdfs:comment` / skos 标注短名可写，只进展示标注层、不算 TBox；TBox 谓词继续拒绝；类型不合法返回 400 并定位到 `records[i].literals.<字段>`。
- **判定 severity 放开自由字符串，可选 `severity_rank`（#413 P7）**：领域自有分级（如「致命 / 重大 / 一般」）不再被 400 拒绝，内置 `info / low / medium / high` 只作缺省建议；`severity_rank` 数字用于排序（越大越靠前，未给则不改变原顺序）；超长 severity / 非法 rank 返回 400 并定位到 `checks[i]`。
- **查询与判定支持 `reasoning` 选图（#416）**：`POST /api/query` 新增 `reasoning=owlrl`（缺省，推理闭包）/ `none`（断言图 = 源文件 + 全部会话断言），`POST /api/ontology/judgements` 新增 `reasoning`（缺省 **none**，判定问「数据里有什么、缺什么」）；闭包会给缺类型节点补 `rdfs:range` / `owl:Thing` 类型，在闭包上查「缺类型」永远假阴性。引擎新增 `self.asserted`（expand 前中间态），`batch_hash` 按实际查询的图算、run 回显 `reasoning`；`materialized` 的 `triples_asserted` / `asserted` / `inferred_added` 统一含会话断言，源文件-only 另给 `triples_source`。`reasoning` 传 true / false / 其他值返回 400。

### Fixed

- **判定 summary 按 mode 分桶，违规计数不再混入 ok 命中（#411 P1）**：`mode=violation`（缺省）的行是违规，`mode=ok` 的行是应有证据；`summary` 改为 `{checks, errors, modes}`，每个 mode 给 `checks / pass / fail / error / hits / violations / verdict`，`violations` 只数 violation 桶。顶层 `verdict` 语义不变（有桶不通过即 fail，跑挂为 error）。
- **判定 run 的哈希覆盖判定范围（#411 P2）**：`batch_hash` 改为整图（基线 + 全部会话断言）的 RDFC-1.0 哈希，`last_batch_hash` 另行记录最后一批；同一会话两次判定（中间无写入）哈希相同，提交第二批后变化且可用 `canonical_hash(ENGINE.g)` 复算。
- **actor 取值统一，DELETE 冲突不再静默落缺省（#414）**：两处 POST（session-graph / judgements）只从 body 取 actor，显式空值报 400；DELETE 保持 query 为主、也接受 body，query 与 body 不一致时返回 400 `detail.error = actor_conflict`，不再静默落 `human/web`。
- **actor 传错位置不再静默：POST 的 query 出现 actor 即 400（#417）**：`POST /api/ontology/session-graph` 与 `POST /api/ontology/judgements` 检查 `query_params`，含 `actor` / `actor_type` 时返回 400 `detail.error = actor_in_query`（不再静默落 `human/web`，也不搞 query / body 优先级）；session-graph 响应回显实际采用的 `actor_type` / `actor`；三处入口的审计新增 `actor_source`（`body` / `default`，DELETE 为 `query`）。
- **编辑模型与计数 / 图谱统一个体口径，`rdf:Description` 形态个体不再漏掉（#409）**：`GET /api/ontology/edit-model` 此前只遍历显式 `owl:NamedIndividual`，导入常见 RDF/XML（个体只写 `<rdf:Description>` + 业务类 `rdf:type`）时会出现「领域页 2 个、图谱 2 个、编辑器 0 个」。现在个体循环复用 `_business_individuals()` 宽口径（显式 `owl:NamedIndividual` ∪ 以业务类为 `rdf:type` 的具名主语），并仍读**物化前的断言图**，不把 OWL RL 推理新增的具名个体当成用户实体。自带本体（29 个个体）行为不变；导入 → 另存新本体的无损往返有回归用例。
- **`merge_check` 改用原始声明图作签名基准，逐字一致不再误报 45 条冲突（#400）**：MCP 工具 `merge_check` 此前拿推理物化图（`engine.g`）做 current 侧签名，owlrl 给每个类补的自反 / 传递 `subClassOf` 会把逐字一致的入侧整批误报成 `same_uri_diff_definition`（agent_task 本体实测 45 条）。现改用 `engine.raw`（与 `advice/preflight.py` 同口径），同内容 0 冲突；手工注入一处 `rdfs:subClassOf` 差异仍正常检出。推理视角不是这个工具的职责——它只体检声明层的合并冲突。

## [0.10.3] - 2026-11-24

### Added

- **本体图谱改进建议：建议资产、两层状态机与写盘闸门（#391）**：新增 `advice/` 模块与 `ontology_proposals.json`（与本体共址、按本体标识隔离）：每条建议含编号、结构化 `diff`、可核验的提议依据 `source`、为什么 / 预期 / 风险与审计事件流。审核态 `none / pending / approved / rejected` × 运营态 `draft / applied / archived`，四动作封闭枚举（`approve_apply` / `revise` / `reject` / `defer`），非已落地建议至少下发一个可点动作。采纳是唯一写盘路径：先跑预检（G1/G2 + 冲突扫描 + 引擎副本预演，G3/G4 如实标「第二期接入」），通过后复用保存端点写盘（自动备份、失败回滚）；导入的只读本体只允许另存，后端硬挡覆盖。退回 / 拒绝意见沉淀进新增的 `ontology_improvement_requirements.json`（三类来源、按来源去重、人改过不覆盖、删除记抑制键）。新增 10 个 REST 路径（`/api/domains/current/advice*`）。
- **改进建议 MCP 契约：体检上下文、形状自检、三段式提交与生成提示词（#392）**：`/mcp/ontology` 新增 6 个工具——`ontology_advice_context`（体检三数与领域页同源、要求、可引用 IRI、待审编号、组装好的 prompt）、`ontology_advice_shape`、`ontology_advice_validate`、`ontology_advice_submit`、`ontology_advice_resume`、`ontology_advice_list`。接口层拒收自由 JSON、实测 / 状态字段（`gates` / `preflight` / `business_inferred` / `approved` / `applied` 等）、空 `source` 与不存在的 IRI 引用；只读工具不调 `infer()`，调用前后主引擎不变化。新增 `advice/default_prompts.json` 与工作区 / 领域包 / 框架默认三层合并，配置端点支持读取、保存、恢复默认与指令预览。
- **改进建议页面：右侧建议 tab、审核四动作、预检与建议配置（#393）**：图谱页右侧新增「✧ 改进建议 N」tab（不新增一级导航），含状态与类别筛选、建议卡片（结构化 diff + 三段依据 + 审核意见 + 四动作）、卡片内预检区（第一期接通 G1/G2，未接入闸门如实标注）、「＋ 请求提议」待办占位卡与「⚙ 建议配置」弹窗（配比 / 写法 / 要求可改，契约段只读，支持恢复默认）。领域页体检卡新增「让智能体提具体方案 →」，带着分型与缺口跳到建议面板；待审角标在 tab 与图标条同源。
- **页面自动发现智能体新提交，只提示不覆盖编辑（#395）**：新增通用探测 `hooks/useContentProbe` 与共用 `NewContentBanner`：图谱页比对建议资产与本体状态，CQ 页同时比对题集与事件流（`cases/request` / `cq_decision` 只写日志、不改题集时间，单看 `updated_at` 会漏），12 秒一次且仅页面可见时探测；发现变化只挂「智能体提交了新内容 · 查看最新内容」提示条，点一下才重读。图谱工具栏、建议面板与 CQ 页三处都有手动刷新；刷新后提示消失并重置基线。探测只读、失败静默、在途去重、卸载清理，编辑中的本体与题目草稿不会被自动替换。
- **界面展示系统版本：页头常驻短版本 + 关于弹层（#401）**：页头健康状态旁常驻 `v{system_version}`，取自后端 `/api/health`（与 git tag / `pyproject.toml` 一致），取不到就不渲染，不编造版本号；后端未连接时只显示「后端未连接」。「更多」菜单新增「关于本系统」，展示系统版本（发版号）、本体版本（注明与发版号不同）、当前领域、推理器与后端地址；窄屏 `.health` 隐藏时仍可从「关于」查到。前端 `package.json` 的脚手架版本不参与展示，后端零改动。

### Fixed

- **`GET /entities/schema` 门禁解耦：只读元数据不再被 create 拦截（#403）**：schema 回答「实体长什么样」，create 回答「能不能写」，两者不再绑在一起。可写领域返回 `creatable:true` + 原有 `class` / `id_field` / `fields`（向后兼容），并新增 `example_payload`（只含必填字段的最小示例）与 `create_endpoint`；导入的本体或未声明 `ENTITY_SCHEMA` 的领域返回 `200 + creatable:false`，附 `reason.code`（`no_entity_schema` / `create_not_declared`）、人话说明与 `available`（声明的只读能力、真实存在的写入口——导入态为空数组、可用端点提示）。`POST /entities` 的只读承诺不变，拒绝文案补上「可改用哪些只读端点」的出路。400 只留给「声明了 schema 但声明不合法」。
- **SPARQL 查询粘贴转义文本时给出可操作提示（#382）**：从 JSON / 代码字符串复制的查询常把换行与引号写成字面的 `\n` / `\"`，rdflib 会在 `{` 后报 `Expected SelectQuery, found '\'`，位置看着像是系统不支持 FILTER。现在执行失败后会检测「字符串字面量之外的字面转义」，在原始错误后明确说明这是复制来的转义文本、需还原成真实换行和引号，并提供「还原转义后重试」（回填输入框后重新执行）。不拦截、不自动改写；字符串字面量内合法的 `\n` / `\"`（如 `FILTER(CONTAINS(?x, "\n"))`）不会触发提示，正常报错与成功提示不变。

### Changed

- **MCP 接入配置按场景分流（#398）**：领域页「MCP 接入」的 Streamable HTTP 配置改为真端点 `/mcp/ontology`（不再给兼容别名 `/mcp`），并说明 CQ 工具在 `/mcp/cq`；CQ 概览页底部新增可折叠的 `/mcp/cq` 可复制配置（端口与领域来自运行态，不前端写死）。stdio 保持一份命令，界面明确说明它是单通道、同时含本体与 CQ 全部工具，不需要分别配置。概览首屏仍只有待办与引导，配置块默认收起；复制块抽成领域页与 CQ 页共用的组件，两处行为一致。

## [0.10.2] - 2026-11-21

### Added

- **CQ 集三视图与单题四步演示（#389）**：新增「概览 / 题目 / 训练」三视图，`#cq` 与 `#cq/overview` 默认进概览——首屏只有一句交付结论、一个主动作、三个可点待办（待拍板 / 未对上本体 / 回归未通过）与一行来源说明；漏斗与题库列表收进「题目」，旧深链 `#cq/cases`、`#cq/training` 继续有效。新增 `POST /api/domains/current/cq/cases/{case_id}/regression/explain`：返回「按什么判定 → 本体命中什么 → 期望与实际差在哪 → 结论」四步真实轨迹（只读，不写评估历史 / 审计 / 题目状态），三元组形态结果附结构化证明（直接断言标「本体直接声明」）。训练页顶部新增结构化试跑台：选题目与口径（布尔 / 数量 / 名单一致 / 名单包含）后跑一次，并排给出期望、实际与差异（是 / 否选项在 radio 右侧）。「怎么管这批题？」与「术语说明」只在概览出现，并保持五步引导可跳转到题目视图对应区块；`cq-intro` 定义性说明从页头移入概览页内，页头不再保留说明句；题集身份（更新 / 领域 / 加载时间 / 来源）在概览完整出现一次，题目视图只保留极简题集名供写操作前确认（名称为空时整行不渲染）。

## [0.10.1] - 2026-11-21

### Added

- **术语气泡支持「完整说明」（#373）**：词条新增可选的「为什么要有它 / 举个例子 / 别和它混」三段细说，默认只显示一句话，点「完整说明」展开，展开后重新测高不跑出视口。补「业务派生」词条并给 13 个核心词条补细说；现状卡里的「业务派生」不再只藏在鼠标悬停里。术语标记从 1px 点线改为可见下划线 + 淡底（现状卡再强一档）。
- **图谱页 SPARQL 查询与命中高亮（#374）**：图谱页新增「SPARQL 查询」入口，执行后结果表与图谱同屏，命中的节点 / 边点亮（独立 `query-hit` 类，不与搜索 / 聚焦互相覆盖）。新增 `POST /api/query/visual`：一次执行返回结果表、命中 `nodes` / `edges` 与无法映射的字面量 `unmapped`；谓词写成常量或 s/p/o 未全投影时只亮节点，并在界面上说明这是预期行为。查询文本由用户输入，不预置示例；支持「清除高亮」。

### Fixed

- **术语气泡「完整说明」点不到、现状卡「业务派生」没有条数（#378）**：鼠标从词条移进气泡时取消待执行的关闭，气泡与词条的间距从 8px 收到 4px，「完整说明」现在点得到；现状卡「推理新增」下方改为显示「业务派生 N 条」，为 0 时直说「推不出新的业务结论」，与 04 区口径一致。
- **图谱个体数与领域页对齐，并区分「游离个体」（#372）**：图谱导出预建节点改用 `individual_iris()` 宽口径，只有字面量、没有对象关系的个体不再从图上消失（不再出现图谱 44 / 领域页 55 两个数）。这些个体如实显示为孤立点，不虚构连线；领域说明页现状卡下方标出「其中 N 个游离个体」，可展开查看短名与类型。推理增量图不变。
- **系统版本收敛到单一事实源（#364）**：`GET /api/health` 不再用含混的 `version` 报本体版本，改为同时给出 `system_version`（发版号，读 `pyproject.toml`，与 git tag 一致）与 `ontology_version`（本体自身版本）。OpenAPI `info.version` 与 MCP Server 版本也改为同一来源，不再手写 `1.4.0` / `1.3.0` / `1.0.0`。回归记录的「版本」字段现在一轮一个值、可跨轮比较。
- **SPARQL 结果短名不再返回空串（#365）**：本体自身 IRI 常以命名空间分隔符结尾（如 `http://example.org/onto#`），此前短名解析会切成空串，让「查询成功」看起来像「值缺失」。现在依次回退到去掉尾部分隔符后的本地名、最后是完整 IRI，始终返回非空标识。

### Changed

- **SPARQL 查询面板改为左上浮层（#384）**：面板绝对定位覆盖画布，打开 / 执行查询不再压缩图谱高度；头部带「关闭」，结果表用原生 `<details>` 折叠（折叠只收起表格，命中高亮与统计保留）；与「元素」清单互斥，两个左上浮层不叠加；精简重复的命中统计与常显说明；头部按钮改「收起」，清除高亮提为独立的次按钮（不再藏在命中文案里）。
- **示例题的 SPARQL 参数按原文显示并可复制**：不再被 JSON 双引号包住、不转义换行，右侧补「复制」按钮（复制的是原文，可直达「图谱工作台 → SPARQL 查询」粘贴执行）；其他静态参数同样可复制。
- **现状卡把「业务派生」提为独立指标**：数字与业务类 / 个体 / 推理新增并排，不再把「0 条（推不出…）」的长句塞在指标区；解释统一走术语气泡（含「长期为 0 说明推不出新业务结论」）；四个指标格的数字与标签居中显示。
- **SPARQL 命中改为「淡化未命中」（#379）**：沿用图谱既有的 `dim` 机制，命中节点 / 边（及边两端）保持原色、其余变浅灰半透明，密集图里一眼可辨；优先级为「选中节点 > 查询命中 > 图例聚焦」，`dim` 只在一个出口写。按钮文案改为「执行」，「SPARQL 查询」入口并入工具栏行，命中提示收进面板，不再独占画布上方一整行。命中 id 与图谱 id 统一按小写匹配，避免类节点（大写短名 vs 小写 id）被误淡化。
- **`POST /api/ontology/exit-imported` 改名为 `switch-to-default-domain`（#366）**：旧名字容易被读成「回到上一个导入工作区」，实际目标始终是配置里的默认领域。新路径、摘要与响应说明都直说「切回默认领域，不恢复导入工作区指针」，响应新增 `switched` 与 `note`。旧路径不保留别名；前端调用同步改名。

## [0.10.0] - 2026-11-20

### Fixed

- **CQ 状态口径统一（P0）**：没跑过评估的题不再被判成「回归未通过」——后端 `delivery_verdict.failed` 只统计真正跑过且失败的题，前端 `isRegressionFailed` 与列表共用同一判据。从未评估时横幅首句改为「尚未评估：先跑一轮评估再判断交付线」，并统一用短号 `#Q16`。解除同屏三结论（横幅 / 列表 / 处置区）互相矛盾。
- **CQ 交付条与处置主色**：横幅合并重复的未锚定提示与建议，后端 verdict 不再出现「毕业」；处置区把实心主按钮从「审核通过并启用」改为「修改」（0 可交付时的正解）。
- **CQ 窄屏工具栏**：≤720px 六组工具收成一行横向滚动（列表首行 1006 → 717），不再各占一行。
- **CQ 小项清理**：`cq-abbr` 11→12px；移动端壳层内距 10→12px；删除 `.cq-tabs` 重复的下划线定义（统一药丸）；错误横幅补 `role="alert"`；空态方向文案修正；训练引导条去边框。
- **CQ 详情重排**：「定位证据」提到审核/处置之前（A 评审指出的第一优先级信息），审核口径收进折叠；≥1200px 时列表与详情不再各自滚动，页面只保留一层滚动。
- **训练页首屏**：「从这里开始」改为折叠，决策卡与它的问题进入首屏。
- **CQ 批量处置**：列表行加复选框、表头全选；选中后出现批量条，只列出「所有已选题都支持」的动作（交回改写需填意见），确认后逐题写入审计并汇总成功/失败；批量条与逐题处置共用同一接口。
- **CQ 逐题流转**：详情头新增「上一题 / 下一题」，按当前筛选后的列表顺序切换并回到详情顶部；支持 ↑/↓ 与 j/k（输入框与弹窗内不抢键）。
- **CQ 五步链路可点**：泳道条的「建题 → 修题 → 处置 → 单题验证 → 整集评估」每一环都可点击，滚动并聚焦到对应区块；详情头新增「定位证据 ↓」快捷入口；详情头 sticky。
- **CQ 收尾**：`--warning` 提到 5.5:1；训练证据块与「单题验证」说明去掉卡片外观；移动端壳层内距 8 → 12px、桌面 14 → 16px；题集身份信息移出「质量明细」折叠；术语浮层支持 Esc、遮罩点击关闭；训练页去掉重复 CTA；空态文字对比度 3.5:1 → 5.9:1。检测器 `#cq` 5 → 1、`#cq/training` 5 → 1（剩余均为 11px 标签档误报）。

### Changed

- **CQ 集页评审后的五项修复**：① 窄屏（≤900px）列表不再与详情重叠，.cq-body 恢复自然高度、列表限高 45vh；② 没跑过评估的题显示「未评估」，只有真失败才显示「回归未通过」，缺口 chip / 行内「缺：」/ 筛选口径一致；③ 质量漏斗与交付条件折进「质量明细」，合并重复告警，1440 下列表首行从 750px 提到 580px；④ 编号统一为 #Qxx，搜索支持 T2-16 与状态词，空态区分无匹配 / 筛选为空；⑤ 训练题看板首屏 8 题并支持加载更多（页高 6253 → 4437）。「毕业 / 毕业条件」统一改为「可交付 / 交付条件」；0 通过率的评估结果改用警告色播报。

- **图谱左栏窄宽度适配**：打开在线编辑或拖宽右栏后，左栏（<900px）改为画布在上、详情在下（详情上限 46% 高度），工具栏把 元素 / 标签 / 缩放 / 编辑本体 收进「更多」；分栏变窄后选中节点若滑出视口会自动居中。
- **标签按需显示**：类名常显，个体名在悬停 / 选中 / 放大到 1.1 以上才出现；默认视图保持「显示推理全貌」。
- **证据可列举**：只读详情新增「关系」段（出边 / 入边与对端）；「元素」清单新增「关系」分组（断言 / 推理），选中后焦点归还触发按钮，Esc 关闭；Esc 现在也能清除画布选中。
- **窄屏与导航**：≤900px 才收起页面导航（1024 恢复三页入口），极窄容器下工具栏可横向滚动；图例的「类」改为方块色标，与画布形状一致。
- **数字口径说明**：横幅改为「声明 N 条 + 推理新增 M 条」，并说明右栏「连线」是领域图口径；概览标注三元组口径与「当前领域」明细口径的差异；「结构规模」更名为「本体规模（不随视图切换变化）」。
- **去重与文案**：删除概览里重复的三档视图控件；移除预置领域下错误的「导入自定义本体后…」提示；「在在线编辑器中修改」改为「去在线编辑修改」。
- **收尾**：清理两处 3px 左侧色条与 `.clear-import-note` 的 11.5px；10.5px 全部归位 `--fs-xs`； `.ef-class-id`、`.guide-health-label`、概览数字的对比度提到 ≥4.5:1；DESIGN.md 的页头 52px 契约写明 ≤720px 折行。

- **画布改为只读（P0）**：图谱右侧不再渲染第二套「和在线编辑长得一样、改动却不落盘」的表单。选中类 / 关系 / 个体后展示只读详情（名称、id、父类、属性、断言等），唯一入口是「在在线编辑器中修改 →」，打开右侧在线编辑器并自动切到对应分类、预填搜索。画布新建入口（新建类 / 关系 / 添加事实）一并收进在线编辑；有未保存修改时刷新页面会触发浏览器确认。
- **图谱可读性**：连线标签默认隐藏，悬停单条边或打开工具栏「标签」开关才显示；缩放到 0.75 以下只保留选中节点的标签。节点改用形状区分（类＝圆角方块、个体＝圆），分组调色板与推理青 / 结构紫等语义色彻底分离，图例标明「节点色 = 分类，线色 = 来源」。
- **可访问性与窄屏**：导入 / 导出 / OWL 源码 / 清除导入四个弹窗补 `role="dialog"`、Esc 关闭、焦点陷阱与焦点归还；新增「元素」清单作为画布的键盘 / 读屏替代路径；补齐若干低于 4.5:1 的文本对比度；≤720px 页头允许折行、导航与运维动作按优先级收进「更多」，guide 目录在窄屏改为横向 chips，guide 小节标题由 h3 提升为 h2 修正跳级。
- **文案与 token**：导出弹窗的三个出口改为并列表述（不再是 ①→②→③ 的流程暗示）；「本体只读」标签从阻断红改为中性描边胶囊；散落的 11.5px 字号归位到 `--fs-sm`；移除全部「圆角盒左侧色条」写法，改用整圈描边 + 底色分层。

## [0.9.9] - 2026-11-20

### Changed

- **「清除导入的本体」更名为「管理导入数据」并写明题集去留（#354）**：入口与弹窗标题不再用「清除」单独承载两种语义；退出档当场写明 CQ 题数与跑分次数仍保留、重新导入同一份本体会再次看到；保留题的删除档在确认框列出具体题数 / 跑分数并要求勾选知晓才能确认；全删档写明「重新导入不会恢复」。删除机制与默认档不变。

## [0.9.8] - 2026-11-19

### Added

- **按条目取公理（#347）**：新增只读端点 `GET /api/domains/current/cq/axioms?item=…`，返回条目作主语的全部出边、条数与图内还原的 Turtle（含匿名节点展开）。短名与完整 IRI 均可；条目不存在 404，图外 IRI / 非法参数 400。只读，不写盘、不进审计、不产生事件；命中标注由前端比对 evidence 完成。
- **CQ 集管理五步引导（#351）**：页面顶部新增可折叠泳道图（建题 → 修题 → 处置 → 单题验证 → 整集评估，分人 / 智能体 / 系统三泳道），节点标真实按钮名与背后的 MCP 工具 / 接口；展开状态记忆在本地。术语表改「回归（总称）」并新增「单题验证」「评估」，「术语说明」按钮移出「技术」组。
- **启用 ≠ 可交付提示（#343）**：处置区对回归未通过的题显示警示——「可以启用，但启用后仍不满足毕业条件」，并解释「已启用」只代表进入运营队列；回归通过的题不显示该提示。按钮不禁用，后端写入语义与审计不变，保留人工处置权。

### Changed

- **定位证据四层呈现（#346）**：题目详情按「结论 → 解释 → 数据 → 原文」排列。结论带数字与性质；`scattered` 等四态各配一句解释；证据按 `entry.item` 归组，同一条目的 label / comment 合成一张卡，默认显示前 8 个条目、可展开其余，`matched` 命中词高亮；技术模式按需读取公理并标注命中行；页面常驻「证据只覆盖文字描述、定位不判可答」的边界说明。
- **回归信息收成一段（#348）**：题目详情把「回归断言 → 单题验证 → 上次评估」并入「回归验证」组，「定位证据」下移；「单题回归」更名为「单题验证」，并常驻解释「验证通过不改题目状态，状态来自跑一轮评估」。
- **过程态迁训练页（#349）**：等待条（含催一下 / 取消请求）与角色条迁到训练页，保留 loading / unknown / ready 三态；题库页只留一条只报数的窄入口，没有待办时不显示。
- **导入态能力边界（#352）**：导入弹窗把「通用只读能力可用」具体化为「通用 OWL 2 RL 推理可用（结构、物化、查询、依据）」，并给出「领域专属推理需要领域包与适配器」的解决路径。

### Fixed

- **MCP 建题命名空间不匹配（#350）**：`cq_case_upsert` / `cq_set_write` 在写入前比对断言 IRI 与当前本体命名空间，对不上返回 `namespace_mismatch` 并给出本体真实前缀，不写盘；只差一个 `#` 或 `/` 也算不匹配，标准词表放行。回归失败的 `hint` 同样先指出命名空间问题，不再泛泛提示检查断言与公理。
- **CQ 冷启动深链落到图谱页（#344）**：`App` 首屏的 hash 判断与 `hashchange` 监听对齐，`#cq/training`、`#cq/cases`（含 `?q=…` 筛选词）冷启动直接进 CQ 页并选中对应 tab；旧 `#cq-timeline` 等深链改为落到 CQ 默认题目 tab。

## [0.9.7] - 2026-11-19

### Changed

- **通过用词统一（#340）**：界面结论词一律带限定——机器回归写「回归通过 / 回归未通过」（`RUN_STATE_LABELS`、`lastRunLabel` 兜底、评估回执、最近评估、时间线摘要），审核写「审核已通过」，规则层写「规则校验通过」；阶段词表、术语说明与详情提示同步，不再出现孤立的「通过 / 未通过」。

### Fixed

- **缺口 chip「未通过」歧义（#341）**：毕业条件 chip 显示为「回归未通过」，`缺：…` 行与空结果提示同步；内部协议值 `未通过` 保持不变（后端 `blockers`、前端计数键与筛选键均不改），计数与筛选结果与改前一致。

## [0.9.6] - 2026-11-19

### Added

- **单题回归调试（#338）**：新增 `POST /api/domains/current/cq/cases/{case_id}/regression/run`，复用 `cq_runner.run_case`；题目详情「测这一题」就地显示 pass / fail、判分细节与补救提示。结果不写 `runs/`、不算覆盖率、不产生回归事件、不更新最近回归；被审核驳回的题可测但标注「正式回归会排除它」。

## [0.9.5] - 2026-11-18

### Added

- **处置动作闭环（#332）**：题目详情新增常驻处置区，封闭四动作——`审核通过并启用`（review approved + status active）、`修改`（pending + draft + 派 revise_case 待办）、`拒绝出队`（rejected + draft，保留可恢复）、`暂缓`（不改状态）。新增 `POST /api/domains/current/cq/cases/{case_id}/disposition`，动作与效果由后端定义、枚举外 400；所有改题处置走 `cq_store.save_set`，保留 #285 门控与 #312 退回机制。
- **每一步都有反馈（#335）**：第一步回答后明确提示「请到题目详情 → 处置区」；处置后显示审核态 / 运营态 / 下一步四轨回执；审核列 pending 时给出可点路径，不再只写「待审核」。

### Fixed

- **训练场裁决提交被 422 拒绝（#327）**：智能体提问未带 `context` 时，投影层现在归一成空串，前端提交再兜一层 `?? ''`，选择「A 通过 / 暂缓 / 驳回 / 补充文字」都能正常写入 `feedback_received`。提交失败时前端把 FastAPI 校验错误数组拼成「字段：原因」，不再显示 `[object Object]` 或静默。
- **存量题死锁（#333）**：新增 `scripts/backfill_cq_dispositions.py`，识别「已裁定 + 审核 pending + 草稿」的题并按正规处置路径回填为审核通过并启用（默认 dry-run，`--apply` 才写入）；「跑一轮评估」不再因待审核题禁用，前端与后端口径对齐。

### Changed

- **决策选项可选、第一步只回答（#334）**：`options` / `recommended` 改为可选；选项文字不再承诺处置结果；新增「其他 / 自定义回答」出口；第一步提交只写裁决事件、不改题目状态，纯文字说明保持待裁定，不再由 `option === recommended` 推定采纳 / 驳回。
- **阶段显示与留痕（#336）**：阶段 `passed` 的展示名由「通过」改为「回归通过」，与「审核已通过」区分；阶段条在裁定 / 处置后叠加「已裁定 / 已处置」标记，不恢复进度条语义。
- **决策卡「依据来源」改为选填说明（#330）**：去掉「自己判断 / 已问他人确认」下拉与「已问谁确认」输入框，改为一个「依据来源与说明（选填）」文本框；文字随选项 / 暂缓 / 只提交说明写入 `feedback_text`，留空照常提交。授权勾选仍是唯一必填闸门。后端 `basis` / `follow_up_with` 值域与历史数据显示保留，新请求不再传这两个字段。
- **CQ 阶段名去个人化（#326）**：`pending` / `resolved` 的展示名由「待我决 / 已决」改为「待裁定 / 已裁定」，后端 `stage_label`、阶段条、统计格、筛选下拉、术语表与文档统一；内部 key 与判定逻辑不变。focus 模式文案同步改为「逐题处理 / 退出逐题处理 / 开始裁定」。
- **阶段条不再假装进度（#325）**：阶段条只高亮当前阶段，去掉把前序格子涂深的 `visited` 样式；阶段仍是按优先级重算的当前状态，不是走过的时间线。

## [0.9.4] - 2026-11-18

### Added

- **CQ 出题配置工作区化（#316–#321）**：出题提示词的题型配比、措辞规则与领域描述改存 `data/workspaces/<id>/cq_prompts.json`，按「框架默认 → 领域包 → 工作区」逐字段深合并读取，安装领域与导入本体一视同仁。新增 `GET/PUT/DELETE /api/domains/current/cq/prompts`（写操作只接受回环来源，非回环 403），CQ 页工具栏新增「出题配置」面板，只改当前工作区、不提供锚点手写表与全局套用。启动恢复、导入、另存新本体、切换领域与领域重载都会播种出厂配置，已有文件不覆盖；「恢复默认」只删该文件。MCP `cq_author` 读同一份配置，锚点仍来自运行时本体，`next_step` 仍指向 `cq_validate`。
- **审核意见与裁决反馈回流出题要求（#306 第 1 期）**：`review` 新增可选 `comment`（整对象强校验不变，显式 null 仍拒绝）；审核意见与训练场驳回 / 反馈文本沉淀为独立资产 `data/workspaces/<id>/cq_requirements.json`，按来源题号 / 决策编号去重，人可改可删且改后不被自动覆盖。大白话意见机械转成正面祈使句（原文与规则并列），MCP `cq_author` 把规则注入出题指引「措辞规则」段并返回 `requirements_loaded` / `requirements_count`；新增 `GET/PUT /api/domains/current/cq/requirements`（写仅回环），CQ 页「出题配置」面板可管理清单并显示下次出题加载条数。第 1 期只保证加载、不保证智能体遵守，不做违反检测。
- **出题指令预览（#320 补充）**：出题配置面板新增默认折叠的「指令预览」，服务端复用 `guide_cq_generation` 把未保存的配比 / 措辞 / 描述 / 出题要求实时拼成完整 prompt（新增只读 `POST /api/domains/current/cq/prompts/preview`，不落盘）；面板标注来源与加载条数，支持复制，改动后提示重新生成。

### Changed

- **CQ 毕业口径收敛为单一事实源（#308 / #309 / #313）**：毕业只按 `status == active` 且五项质量条件（未锚定 / 未分型 / 缺断言 / 未通过 / 已归档）全过计算，摘要、CQM、交付线、评审包与列表读同一个数；「待审核」不再作为 blocker，也不再进「缺：…」。无断言时只挂「缺断言」，不再同时挂「未通过」，避免同一道题重复计数。
- **CQ 启用态可信度（#312）**：题干或断言发生实质变更时，审核退回待审核，运营态在同一写入路径从启用退回草稿；只改需求 / 题型等元数据不触发。20 道从未回归的种子题已改为草稿，需补齐回归证据后由人翻回启用。
- **CQ 状态命名与列表展示（#310 / #311）**：题目行移除重复的「题库状态：」，毕业 / 缺什么独占一行右对齐，编辑弹窗下拉保留；可答性判据主名字统一为「回归通过」（质量区注明「即可答」），题目级判据组标题改为「毕业条件」，审核信息单独成组、标题「审核」。
- **CQ 工具栏压缩（#307）**：标题与工具分层、工具组左对齐且标签行内、预检折叠为徽标，待审核数仍直接可见。
- **CQ 状态文档（#314）**：新增 [10 CQ 状态与毕业](docs/manual/10-CQ状态与毕业.md)，用一张状态图与不变量清单说明运营态、治理态与毕业的关系。

## [0.9.3] - 2026-11-17

### Changed

- **CQ 题目页按钮语义与状态命名（#302）**：编辑弹窗合并为单一「保存」，题库状态由下拉显式表达（想翻批就把下拉选到「启用」再保存）；「驳回，退回智能体调整」改名「退回草稿」，不再暗示已通知智能体。题库管理状态在列表、详情、弹窗与搜索占位统一叫「题库状态」，训练页状态机命名不动。弹窗内保存失败改为就地显示在按钮旁，顶部提示条只留给非弹窗操作。「导入 JSON」增加二次确认，明确写出会替换当前全部题目且不可撤销。
- **CQ 题目页重复表达收口（#303）**：删除首次访问欢迎横幅，页面说明只留一处；「目标题量怎么算」并入口径说明的「技术展开」；变更记录标题与条数合成一行；详情里的英文标识符说明改为可点开；编辑弹窗内重复的「改断言会重新审核」提示删除；「生成候选题」只留判定条，「跑评估」只留工具栏，「导出评审包」只留导出下拉，其余位置改为去向提示；人机分工条不再复述等待条的动作清单。

## [0.9.2] - 2026-11-17

### Added

- **CQ 审核门控服务端落地（#285）**：`review` 进入 CQ 字段白名单并整对象强校验（非对象 / `required` 非 bool / 非法 state / `required=true` 缺 state / 未知字段一律 400）；`active + 必审未过` 写入即拒，REST 返回结构化 `{code:"review_pending", message, blocking, total_pending}`，MCP 返回 `error.code=review_pending`。门按写入 diff 判定，覆盖 PUT set / PATCH case / 新增 / MCP `cq_set_write` / `cq_case_upsert` / 导入直写分支；`seed` 豁免。`regression.query/expect` 变化时审核自动回 `pending` 并把 `active` 退回 `draft`；`rejected` 不进回归分母；`build_view.blockers` 增加「待审核」；审计 `_summary` 带 `review` 且整集写入逐题记 `after`；评审包补审核列。
- **CQ 标识与导航收口（#288 / #289 / #290 / #292）**：页面显示真实套件名（不再兜底「默认题集」），「来源未记录」改为独立徽章；引入落盘稳定短号 `Q01…`（删除不复用、排序不改），界面列表 / 详情 / 训练题卡 / 决策卡 / 事件流 / 评审包统一使用，32 位哈希只留技术视图；视图 tab 进 URL（`#cq/cases`、`#cq/training`，支持刷新 / 分享 / 前进后退）并加位置指示；题目列表新增搜索框（短号 / 状态词 / 关键词，与筛选叠加且入 URL）。
- **CQ 评估状态驱动与渐进披露（#291 / #293）**：`cq_resume.evaluation` 给出 `fresh / stale / none`（上次回归 vs 题集更新 / 本体 mtime）；评估有效时不再出现「跑一轮评估」，判定条只保留「请求生成候选题 / 导出评审包」，过期才出现「评估可能过期 + 重新验证」，训练页「下一步」同源；移除领导 / 专家模式开关，技术细节改为页头「显示技术细节」开关（localStorage 记忆），编辑 / 新增入口常驻，编辑器技术区折叠并提示重审风险。
- **CQ 四槽位信息架构与降噪（#294–#298）**：题目页收敛为「判定 → 质量漏斗 → 内容 → 折叠元信息」，列表回到首屏；删除「从这里开始」静态剧本，首次访问改为一次性引导；`provenance.known=false` 时判定条与 CQM 带可信度标注；词表统一（没对上 / 未达毕业的原因 / 覆盖），0 值筛选 chip 与通过态阶段条不再占位；无待决时默认按题号排序，列表与题看板超过 20 条分页；评审包新增「差距分析」，判定句由 `delivery.verdict` 单一来源，页面与 Markdown 逐字一致。

## [0.9.1] - 2026-11-16

### Added

- **CQ 页面显示「待审核」并拦截未审核回归（#280）**：题目列表徽章、详情「审核」栏、「还差什么」统计（`待审核` 加入 blocker 序）与筛选、回归预检都会显示待审核题；预检发现待审题时「跑一轮评估」置灰并说明会被拦住；训练页新增独立「待审核题」统计与「有 M 题在等审核结论」提示，与「待决题」分开命名。前端 `request()` 新增 `ApiError` 保留结构化 `detail`，服务端返回 `review_pending` 时显示「有 N 道题还没有审核结论：#…」，不再是一句「保存失败」。
- **审核门控需求评估定稿（#279）**：新增 `docs/CQ_REVIEW_GATE_EVALUATION.md`，明确门按写入 diff 判定、`review` 整对象强校验且禁止单键 patch、翻批覆盖五条写路径、`active + pending` 视为非法、`seed/import` 豁免、`rejected` 不参与回归、审计补 `review` 等口径。
- **页面切换领域后 MCP 同步跟随（#277）**：MCP 侧新增 `POST /control/switch-domain`（运行中重建引擎 / 适配器并重挂领域工具，不重建 server、不断会话，失败回滚旧状态）与 `GET /control/status`，并新增通用自省工具 `mcp_status`；换域后 `/mcp/cq` 的 CQ 身份自动跟随。API 侧新增 `GET/POST /api/domains/current/mcp-sync`，领域切换、导入本体、退出导入都会通知 MCP，响应新增 `mcp_synced` / `mcp_error`（MCP 不可达不影响领域切换）。页面页头显示「MCP 已同步 / 未同步 · 立即同步」，说明页显示 MCP 实际领域与工具数。
- **前端可退出 / 清理导入的本体（#276）**：新增 `GET /api/ontology/workspaces`、`GET /api/ontology/workspaces/{id}`、`POST /api/ontology/exit-imported`、`DELETE /api/ontology/workspaces/{id}/source`、`DELETE /api/ontology/workspaces/{id}?cascade_cq=true`。页头导入态显示「清除导入的本体」：默认只退出导入态（可逆、不删文件），也可按粒度清理——默认只删 `source.owl` + `meta.json`，CQ 题集 / 跑分 / 审计 / 训练日志保留；全删必须显式 `cascade_cq=true` 并二次确认。删除 / 退出写 CQ 审计，路径穿越返回 404。`ImportModal` 不再提示「重启服务可回到默认领域」。

### Fixed

- **旧格式题集种子不再把 CQ 页打成 500（#275）**：领域包 `cq_tests.json` 还是 #179 之前的 `tool` + `params` 时，`get_set()` 抛 `SeedFormatError`，`/cq/set` 与 `/cq/resume` 返回 **422** 并给出具体字段定位（如 `cases[0].tool`）与修复方式（覆盖 `domains/<domain>/cq_tests.json` 或重装领域包）；失败路径不写半截 `cq_set.json`。`domain install` 在安装期就校验包内种子，坏种子直接拒绝安装。
- **CQ 题目「编辑 → 保存」不再必然 400（#278）**：前端新增落盘白名单 `CASE_WRITE_FIELDS`，PATCH/POST 只回传 `id / cq / expected_type / status / requirement / regression`，不再把 `located / answerable / graduated / blockers / location / assertion_summary / intent_pending / coverage_cache` 等读视图字段写回；领导模式「确认题目与断言」恢复可用，也避免未来 `review` 落地后被前端旧值覆盖。

## [0.9.0] - 2026-11-16

### Added

- **CQ 等待智能体的可见状态（#264）**：存在 pending 的 `action_requested` 时概览常驻「等待智能体 · 已等待 N 小时 · 未响应」，可催一下或取消；取消走新增的 `POST /api/domains/current/cq/actions/{action_id}/complete`（`status` 扩展为 `done/failed/cancelled`，人可取消自己发起的请求）。训练页顶部同步「智能体待办 N 项」。
- **CQ 可交付判定与评审包（#258 / #259 / #260 / #261 / #265 / #266）**：`lifecycle.summary.delivery` 统一给出「能不能交」——交付线（全部毕业）、差多少题、未锚定清单、差距换算（补齐未锚定题后的 CQM 上限）；页面新增可交付判定条与「导出评审包（Markdown）」（`/cq/export?format=markdown`，含概览 / 逐题 / 风险 / 待决，供线下评审）。「可答」格标注「含 N 题未锚定」，CQM 旁给出交付线与差距换算，目标题量公式收进技术细节并改用「按本体规模估算（可调）」的人话。概览智能体格兜底改为「上一次动作 / 上一版更新时间」；`provenance.known=false` 标「来源未记录」，未锚定占比 > 10% 或 ≥ 2 题时出部分错配黄条并列出题号。导出菜单每项标注「给谁用」。
- **CQ 题集播种来源校验（#245）**：题集首次从领域包播种时写入 `seeded_from`（领域 / 本体名 / 本体身份指纹 / 版本 / 时间），人工保存不清除、整集导入重置；`GET /cq/set` 顶层返回 `provenance`，当前本体与播种来源不一致时 `stale=true`，页面沿用错配告警位提示「不能作为成熟度依据」且 CQM 不可用。导入态不再静默播种领域包题集；空集时 `cq_resume.context_gaps` 新增 G7 并直接建议 `generate_cases`。
- **CQ 护栏接入数据源并成为发布门禁（#247）**：CQ 接口统一埋点 `cq_api_call` / `cq_api_error`（报错率分母只数调用），毕业留存率读删除时刻的毕业快照，`/cq/metrics` 三项护栏不再恒为不可用；cq-test 纳入 CI 率仍要求「导出 + 消费方声明 + 执行结果」证据。新增 `pipeline/guardrails.json` 与 `scripts/check_cq_guardrails.py`（超阈非零退出），CI 增加护栏门禁步骤（数据成熟前允许 `continue-on-error`）。
- **北极星达标补齐（#235–#243）**：`cq_resume.lifecycle` 增加 CQM / 毕业态 / 五条件分解与题卡序号；首页显示 CQM 仪表盘、协同指标与「还差哪条毕业」。决策回写生成机器行动 `action_requested`（系统归属），`cq_resume.next_actions` 供智能体拉取，新增 `cq_action_complete`（工具数 17 → 18）闭合「决策→行动→新状态」。新增 `GET /cq/metrics`（填充率 / 采纳率 / 往返轮次 / 决策时延 / CQM）与 telemetry/request 端点（端点 50 → 53）；`metrics.jsonl` 新增多种事件。`cq/coverage` 增加 `likely_mismatch`，错配时告警且 CQM 不可用。议程物化事件改为 `system/cq`，采纳率只统计真实 agent 建议；题卡用序号主标识、题集名显示默认题集、`cq/set` 与 `resume` 的待决数同源；领导模式改为「请求智能体生成候选题」。#242 的外部北极星基准文档不在仓库，仓库侧口径见手册 9.11 / 9.16。

- **训练界面按题生命周期组织（#219）**：训练标签改为「题看板 + 全局事件」两层。`cq_resume` 新增 `resolved_decisions` 与按题聚合的 `lifecycle`（阶段 / 行动优先级 / 最近回归 / 决策与迭代线索）；前端每题一张卡，概览按题 roll-up（待决 / 已决按题数、决策条数另列），支持「待我处理」快速通道与题卡内「这道题的卷」（三入口、主体 / 阶段双筛、时间正序）。新增只读 `GET /api/domains/current/cq/cases/{case_id}/events`（端点 49 → 50）；网页建题 / 发题补写 `case_authored` / `case_released`，操作者为 `human/web`，MCP 路径仍为 `agent/mcp`。
- **题干提及覆盖只读视图（#215 / #159-A）**：新增 `GET /api/domains/current/cq/coverage` 与 MCP `cq_coverage`（工具数 16 → 17）。用 `tbox.schema_map` 的元素全集 + `cq_locate` 锚点，返回类/属性的题干提及覆盖、未覆盖列表与未匹配锚点；明确标注「题干提及（字面）」，不代表解答依赖。不改 CQ schema、不落盘；前端只在专家模式提供「质量盲区（题干提及）」按需检查。#159 同时拆成 A/B/C：B（语义 provenance）与 C（多集）标记 deferred。
- **题目页领导模式与结构化决策回收（#210 / #211 / #212）**：
  - **#210 零 SPARQL**：CQ 题目页默认「领导模式」，隐藏 SPARQL `query` / `expect` 与 `expected_type` / `status` 下拉，只展示业务语义与 `assertion_summary`；确认后有断言自动启用、无断言保持草稿，驳回退回智能体；「专家模式」显式切换后才出现原始查询。
  - **#211 决策卡自包含**：议程生成的决策卡新增 `context` 现场上下文（定位证据 + 回归结论的业务话）；智能体经 `cq_decision ask` 也可传 `context`，读卡即可决策，不必跳题目页。
  - **#212 结构化回收**：`feedback_received` 新增 `conclusion`（adopt / reject / defer）、`basis`（self / expert）、`authorized`；决策卡按「结论 → 依据来源 → 授权确认」回收，未授权不可提交；回归失败 / 覆盖缺口自动框成三选一决策卡，失败题 100% 出卡且不被议程名额截断；时间线展示结构化回执，`withdraw` / 自答方法不再出现在 leader 文案；`cq_resume.counts.structured_feedback` 直接给出结构化填充口径。
- **决策议程与业务化文案（#207 / #208）**：`/mcp/cq` 新增 `cq_agenda`（工具数 15 → 16），从 CQ 集现场推导未锚定题 / 质检问题 / 回归失败 / 覆盖缺口 / 冗余，每条给业务话背景、问题、选项、推荐与理由；`cq_resume` 将其合并进 `pending_decisions`（新增 `agenda` 字段，`counts.pending` 计入议程），有未决状态时不再返回空的决策面。议程编号按「类别 + 题号」稳定生成，人第一次回答时才惰性物化为 `decision_asked` 事件，读接口仍是纯读。缺口与「下一步」文案去掉 `context_gaps` / `attribution_conclusion` / `iterations/<id>.json` 等实现术语；前端 `plainCopy` 扩到决策背景、问题、选项、推荐理由、缺口与下一步，决策编号 / 类别 / 原始字段默认收进「展开看技术细节」。
- **CQ 工作台角色模型与护栏指标（#206）**：手册新增 9.11，明确「人 = 决策责任者、智能体扛专业活」与闭环五步，并定义两条护栏：决策面填充率 ≥90%、主动决策议程覆盖率 → 100%。
- **CQ 训练过程线上化（#194–#200）**：新增只追加事件流 `training_log.jsonl` 与读时投影 `training_state`；`/mcp/cq` 增加 `cq_decision` / `cq_resume` / `cq_timeline` / `cq_training_write` / `cq_iteration_write`（工具数 10 → 15）；REST 增加 `GET .../cq/resume`、`GET .../cq/timeline`、`POST .../cq/decision`（端点 45 → 48）。训练现场与时间线收在「CQ 集 → 训练」标签内（#203 把原先的三处入口合成一页）。
- **用户代价（升级前请读）**：
  - **三处会拒绝旧脚本的硬校验**：① 自定义决策类别被拒（只允许 semantic / expectation / priority / term / scope）；② 通用写工具不能写决策生命周期事件；③ 推荐项必须属于选项（选项 ≥2）。
  - **两处能力放宽**：「挂起必填跟进对象」「代传单列备注」改为 G6 缺口提示（只提示、不阻断提交）。
  - **四处命名 / 调用方式变更**：`intent` → `expectation`；`decide` → `feedback`；`cq_ask` / `cq_decide` / `cq_withdraw_question` 合并为 `cq_decision(action=ask|feedback|withdraw)`；「挂起」不再是用户动作，反馈与状态解耦。
  - 未知事件 / 漏必填 / 额外字段一律拒绝；提问侧强制非开放题，回答侧开放（选项 / 自由文本 / 跟进对象 / 全空都可提交）。
  - 每次读现场都从事件流重放；服务端不做智能推荐 / 自动归因 / 业务话生成 / 反馈语义判断。
  - P0 训练面板只做「状态 + 待决 + 反馈」，时间线与迭代档案是 P1 内容。
  - **训练入口收进 CQ 集（#203）**：页头导航由 5 项收为 3 项，「训练时间线」「迭代终审」两个按钮消失；收藏过 `#cq-timeline` / `#cq-iterations` 深链的会落到默认页，**不做兼容跳转**。「迭代终审」不再是独立页面（也没有通过 / 驳回按钮），改为训练页时间线里的「迭代」筛选；「当前领域」页不再包含训练现场，习惯在那里找卡片的用户需改走「CQ 集 → 训练」。
- **手册新增《09 CQ 集管理》（#185 / #186）**：补 CQ 集页在三个平级页中的位置、REST 端点、MCP 工具、题目 8 字段 / 题型与状态枚举 / 六种 `expect.type` 判分语义，以及旧 `tool`+`params` 等 7 个字段的迁移对照；README、手册首页、速查表与 FLOW 同步补入口。

### Fixed

- **CQ 概览不再把「未取到」说成「没有」（#255）**：人机分工条按三态渲染——读取中 / 待决状态未知（带重试）/ 明确返回 0 才显示「当前没有待决」；`resume` 等辅助接口失败不再静默，汇总成可关闭、可重试的「部分数据未取到」警告条。
- **决策提交改为「先确认、再落库」（#256 / #262 / #263）**：任意选项（含推荐项）、暂缓、补充反馈都先弹确认条并写明「提交后不可撤销」；删掉与选项语义重叠的「结论」下拉，结论由选项推定。决策卡首行显示 `#题号 · 题干片段`，提交回执改为「已记录决策 #题号 · 结论」；未勾选授权时提示上移到按钮上方并补 `aria-describedby`。
- **CQ 事件文案中文化（#252）**：全局事件不再出现空「记录：」与裸英文码——`_EVENT_LABELS` 补齐 13 种观测事件（新增动作请求 / 动作完成 / 查看工作台），每类事件按语义给默认中文摘要；审计摘要改「保存题集 / 新增题目 …」+ 题号，回归改「20/20 通过」（逐题摘要的 `cannot_tell` 也不再裸显）。时间线执行主体改为「人 · 网页」「智能体 · MCP 工具」「系统」，时间改用 `formatLocalTime()` 本地化（补 #250 R5 残留）。渠道 / 审计动作 / 事件 / 行动 / 回归结论映射统一收敛到 `frontend/app/src/lib/cqLabels.ts`，`CqPage` 与 `CqTrainingPanel` 删除私有重复实现；`kind` / `event` / `action` 落盘取值不变，历史英文摘要仅在展示层兜底翻译。
- **回归事件主体跟随真实操作者（#248）**：`auto_regression_event` 不再硬编码 `agent/mcp`，改为读取本次 run 的 `actor_type` / `actor`（网页 `human/web`、MCP `agent/mcp`）；拿不到身份时显式标 `unknown`，避免「人在网页点评估被记成智能体干的」。
- **决策卡题干不再双重书名号（#249）**：题干自带「」时不再包外层，`background` 等模板统一走 `_quote`，消除「「…」」嵌套。
- **训练页交互与样式修正（#219 反馈）**：`.btn link` 统一为白底描边、文字居中，`展开看技术细节` / `补充反馈` 不再左偏；题看板排序下拉改用与表单一致的外观；「看这道题的事件流」改为在题卡下方内联展开，并把当前未物化的议程项作为「待决议程」纳入题卷，避免点了看似无反应或空卷。
- **CQ 只读详情补全回归断言（#192）**：`#cq` 单题详情新增「回归断言」区块，用代码块原样展示 `regression.query`（SPARQL）与 `regression.expect`（JSON）；无断言时给出引导文案，不再只显示一个 `SPARQL` / `—` 标签。
- **`check_docs_numbers.py` 在导入态不再 TypeError（#190）**：当前领域没有领域规则层时返回退出码 2，并提示先 `POST /api/domains/agent_task/activate` 切回默认领域；新增导入态测试。

### Changed

- **CQ 命名、文案与可达性收口（#267–#271）**：统称「全部事件记录 / 这道题的记录」（界面与 aria-label 不再出现「卷」「训练时间线」「全局历史」）；领导模式隐藏「质量盲区（题干提及）」并只给一句定位结论；「承诺」改「总题数」、三处时间戳注明语义（题集更新 / 服务启动）、领域显示中文名、CQM 给全称提示、页头副标题改「本体推理 · OWL 2 RL」；熔断未触发不再占统计格（改为「流程正常」一行），0 值统计弱化；成熟度区块加等高骨架屏，确认条自动聚焦「确认提交」，训练取数失败可重试，术语说明改为右侧抽屉浮层。
- **CQ 集页工具栏与提示收口（#250）**：顶部按视图 / 视角 / 只读工具 / 写操作四组排列，三个导出收进「导出 ▾」下拉；「审计」改名「变更记录」并写明只读用途；「跑一轮评估」显示预检与后果，点击前二次确认；`HelpTip` 改为 hover / focus 都显示的自带浮层；新增 `formatLocalTime()` 统一本地时间（不带时区后缀）；整体状态新增与题卡 `blockers` 对应的五项缺口统计，可点击筛题。
- **CQ 页首次用户可用性修复（#222–#233，37 条）**：概览计数与进度条同源、缺口/可答口径分开说明、趋势带方向；题目详情去重定位提示、显示上次评估结论；列表用序号+题干、ID 降级、英文标识符注记；训练页新增「从这里开始」与可点击「下一步」、阶段条标注为筛选；决策卡背景/依据分工、非推荐项联动需显式确认；熔断/事件术语中文化并加说明；领导模式不再要求写题干或选专业分类；新增术语说明、人机分工条、题集/本体元信息与错配告警。
- **训练三页合一为 CQ 集内的「训练」标签（#203）**：CQ 集页顶部新增「题目 / 训练」两个标签——「题目」保留原有题库能力，「训练」上区是训练现场（全页唯一写入口，打开标签首屏即见待决卡片）、下区是同一份事件流的只读时间线，「迭代」改为时间线的筛选按钮。训练现场移出「当前领域」页的第二段，提交反馈后时间线自动重读（滚下去即见刚追加的那条）；「下一步」与缺口文案不再显示 `context_gaps` / `attribution_conclusion` 等实现术语。后端接口、事件流结构与 `cq_set.json` 字段均无变化，前端只调 `resume` / `decision` / `timeline`。
- **运维备份章节补全 `data/` 盲区（#188）**：明确 `backup.sh` 只覆盖默认领域核心本体，题库 / 审计 / 回归历史 / 导入本体在 `data/workspaces/`，给出补齐命令、保留与清理策略；脚本注释与输出同步提示。
- **速查表补 ASK 与 `describe`（#189）**：`/api/query`、`query.py`、MCP `query_sparql` 三处改为 SELECT / ASK；新增 `POST /api/ontology/describe` 条目。

## [0.8.3] - 2026-11-14

### Added

- **CQ 单一断言格式与 schema fail-fast（#179 / #181）**：`cq_store` 写入只接受 `regression{query, expect}`，旧平铺 `tool`+`params`（以及平铺 `query`/`expect`）一律 400；`expect.type` 收敛为 `boolean / exists / count / values / set_exact / contains` 并在写入时校验配套字段。`cq_runner` 删除 `_generic_tool` 旧分支，只跑 SPARQL；预置 `agent_task` 的 20 道 CQ 全部重写为针对本体图的可答 SPARQL 断言（能力覆盖 / 依赖闭包 / 合规约束 / R5-R6 正反例），不再测智能体能力；领域包内旧的 `cq_regression.py` 一并删除，回归统一走框架 `cq/cq_runner.py`。
- **CQ 死字段移除（#180）**：`anchor_terms` / `priority` / `note` 不再进入 CQ 存储契约与前端编辑器；`anchor_terms` 仅保留在 `cq_author(draft=...)` 的临时质检输入里（不落库）。写入这些字段会得到定向 400 提示。
- **SPARQL ASK 支持（#177）**：`OntologyEngine.query_sparql` 现在同时支持 SELECT（`[{变量: 值}, ...]`）与 ASK（`{askAnswer: true|false}`），两段式超时路径同样适用；MCP `query_sparql`、REST `/api/query`、`scripts/query.py` 统一透传 `askAnswer`，不再把布尔结果当 SELECT 行消费（此前 `AttributeError: 'bool' object has no attribute 'asdict'`）。README「SPARQL 支持边界」同步更新。
- **CQ MCP 定位工具 `cq_locate`（#174）**：`/mcp/cq` 新增单题定位工具，复用 `reasoner/cq_locate.py`，返回与 REST `POST /cq/locate` 同构的 `anchors / anchor_sources / coverage / evidence / counts / hint`，并附 `evidence_count`；只读、不落库，智能体可纯 MCP 完成「出题 → 定位 → 质检 → 入题」。
- **CQ MCP 质检工具 `cq_validate`（#175）**：`/mcp/cq` 新增批量质检，逐条检查题型是否 CQ4OE 四类、锚点是否命中当前本体词表（零证据仅 warn）、是否与现有集或本批内重复；返回每条 `{ok, reasons, warnings, anchors, coverage, evidence}` 与汇总，不落库。
- **CQ 集独立为同进程 `/mcp/cq` 端点（#171）**：`mcp/mcp_server.py` 现在同一进程内构建两个 MCPServer——`/mcp/ontology`（领域工具 + 通用工具）与 `/mcp/cq`（CQ 集管理），共享同一个 `get_engine()` 工厂与同一份 `cq_store`；CQ 回归查当前内存引擎图，身份沿用 `identity_for`（导入态与 REST 同一工作区 uuid）。`/mcp` 保留为 `/mcp/ontology` 的旧路径别名。新增 `--domain imported`：直接绑定 `workspaces/_current.json` 指向的导入本体，无领域包也可用 CQ 工具。stdio 单通道下 CQ 工具与本体工具注册在同一 server。
- **CQ MCP 工具面收敛（#172，后由 #174/#175 扩到 10 个）**：`/mcp/cq` 以 `cq_` 前缀统一工具，合并 save/import 与 guide/validate 冗余 pair——`cq_set_read` / `cq_set_write` / `cq_case_upsert` / `cq_case_remove` / `cq_author`（出题 + 质检合一）/ `cq_to_schema`（TBox 指引 + 校验合一）/ `cq_regression` / `cq_audit`，再加 #174 的 `cq_locate` 与 #175 的 `cq_validate`；错误统一为 `{ok: false, error: {code, message}}`，不再裸抛 `str(exc)`。所有工具接受可选 `ontology_id`（仅当前身份或已存在工作区）。

### Changed

- **CQ 编辑器只保留 SPARQL 断言（#179）**：`#cq` 新增/编辑表单移除 `tool` + `params` 输入，只留 `query` + `expect`；详情页「回归工具」改为「回归断言」。
- **`cq_author` 引导断链修复（#175）**：出题指引的 `next_step` 不再引用已随 #172 收敛掉的 `validate_cqs`，改为指向 `/mcp/cq` 真实存在的 `cq_validate`，形成「出题 → 质检 → `cq_case_upsert` 入题」纯 MCP 闭环。
- **CQ 工具移出 agent_task 领域包**：`examples/agent_task/mcp.py` 删除 `guide_cq_generation` / `validate_cqs` / `validate_cqs_declared` / `guide_tbox_draft` / `validate_tbox_draft` / `cq_regression` 与 #155 的 7 个集管理工具，只保留 `validate_shapes`（依赖领域 `shapes/*.ttl`）；领域包工具数 16 → 10。

## [0.8.2] - 2026-11-14

### Added

- **CQ 审计可读化（#165）**：新增 `GET /api/domains/current/cq/audit?limit&offset&case_id` 与 MCP `get_cq_audit`；`#cq` 页面工具栏「审计」展开时间线，按 human/agent 图标区分操作者，空审计有正式占位。
- **CQ 单题 CRUD 与页面编辑器（#154）**：`cq_store` 为缺 `id` 的题自动补稳定 `uuid`，新增 `POST/PATCH/DELETE /cq/cases`；`#cq` 页面支持新增 / 编辑 / 删除单题，编辑题干、题型、状态、来源需求与回归断言（`tool+params+expect` 或 SPARQL `query+expect`），保存后即时重算概览。
- **CQ 变更审计（#157）**：所有写路径（REST 的 PUT/import/CRUD 与 MCP 写工具）统一在 `workspaces/<id>/cq_set.audit.jsonl` 追加一行 `ts / ontology_id / actor_type / actor / action / case_id / before / after`；先写集、再追加审计，重启后仍在，可直接 grep。
- **MCP 对称写工具（#155）**：`examples/agent_task/mcp.py` 新增 `get_cq_set / add_cq / update_cq / delete_cq / save_cq_set / import_cq_set / export_cq_set`，与 REST 共用同一个 `cq_store`（含审计），智能体可闭环「读集 → 出题 → 写回 → 质检 → 回归」。
- **框架级回归执行器与历史（#156）**：新增 `cq/cq_runner.py`（LLM-free、确定性），用引擎原语 / SPARQL 执行 CQ 集，结果采用 EARL 枚举 `pass / fail / cannot_tell / not_tested`；`POST /cq/regression/run` 写入 `workspaces/<id>/runs/<ts>.json`、回写每题 `coverage_cache.conclusion`、追加 `metrics.jsonl` 的 `cq_evaluated_real` 事件（空集不计），`GET /cq/runs` 返回历史；`#cq` 页面新增「运行评估」与最近一次通过数 / 趋势。
- **CQ 套件行业互操作与 JUnit（#158）**：`regression` 支持 SPARQL `query` + `expect`（boolean / exists / count / values）并与旧 `tool/params` 并存；`GET /cq/export?format=cq-test` 导出 rdf-construct 兼容 YAML，`format=junit` 输出最近一次回归 JUnit XML。
- **导入本体的持久工作区（#149）**：导入 / 另存的本体从 `data/uploads/<uuid>-<原名>.owl` 迁到 `data/workspaces/<id>/source.owl`，`meta.json` 记录一次性分配、永不重算的 `id`（`uuid4().hex[:12]`）、原始文件名、展示名、`content_hash` 与历史；同一内容重复导入复用同一工作区，保存后保持 id 不变。`_current.json` 记录导入态，服务启动自动恢复；切回预置领域 / 重载默认本体时清除。工作区根可用 `ONTOLOGY_WORKSPACES_ROOT` 覆盖（测试隔离）。`runtime.ontology_display` 与 OWL 源码标题改为从 `meta.json` 读取原始文件名。
- **CQ 集受管存储与 REST（#150）**：新增 `cq/cq_store.py`，在 `workspaces/<id>/cq_set.json` 上读写 CQ 集（导入态按工作区 id，预置领域按领域名并首次从包内 `cq_tests.json` 播种）。新增 `GET/PUT /api/domains/current/cq/set`、`POST /api/domains/current/cq/import`、`GET /api/domains/current/cq/export`：无集返回空骨架、整集导入按原字节保存（导出可逐字还原）、PUT 覆盖并重算概览。概览分两档：`coverage_light`（定位到证据）/ `coverage_real`（有回归且上次结论 > 0），逐题附带 `located / answerable / location`。
- **`#cq` 页面（#151，P0）**：新增 `#cq` 页面——承诺 / 已定位 / 可答 / 缺口看板与两档覆盖率条；列表带题型、状态与定位/可答标记；右栏单题卡调用已有 `POST /cq/locate` 展示锚点与证据，并展示 `coverage_cache` 上次结论与来源需求；工具栏支持刷新、导入 JSON、导出。无集显示正式空态；不引入 LLM 调用与 CQ 写接口。

### Changed

- **CQ 题型 / 状态枚举定稿与中文显示（#169）**：题型收敛为 CQ4OE 四类 `retrieval / derived / counting / negative`（`unknown` 兜底），状态定为 `draft / active / archived`（`unset` 兜底）；常量集中在 `cq/constants.py`，写入路径把遗留 `set` 与非法值归一到 unknown/unset。`#cq` 列表 / 详情显示中文（检索类 / 推导类 / 草稿 / 启用…），编辑表单改为受控下拉，落盘仍是英文码；未知码原样显示便于发现新值。
- **CQ 定位支持 local name / 分词降级词源（#161）**：无 `rdfs:label` 的导入本体不再一律 `no_anchors`——IRI 的 local name 与 camelCase/snake_case 分词进入词表（label 仍优先），`locate` 返回 `anchor_sources`（label / localname / token / enum）；仅由 local name 命中的条目也会作为「本体里有这个条目」的证据，`coverage_light` 不再恒为 0。
- **源码视角的原始文本改为 RDF/XML（#147 收尾）**：`POST /api/ontology/describe` 额外返回 `rdfxml`（子图按原命名空间前缀与缩进序列化），检视器 / 只读编辑表单的「原始文本」默认展示与「OWL 源码」同格式的 RDF/XML，N-Triples 收进下一级折叠，仍可复制；结构化「谓词 + 取值」列表保持不变。
- **源码视角结构化与错误分流（#147）**：`SourceBlock` 改用 `describe.triples[]` 渲染「谓词 + 取值」列表——字面量带引号与语言 / 数据类型标签，资源显示可点击局部名；原始 N-Triples 降级为可折叠、可复制的兜底文本。失败分两类：端点 404 / 网络错提示「源码接口暂不可用」，400「本体中无该元素」不再混为一谈。类节点请求 `include_as_object`，能看到实例 / 子类入边。导入态只读编辑表单复用同一套渲染。
- **前端 API origin 可配置（#148）**：`vite.config.ts` 的 `/api`、`/openapi.json`、`/docs` 代理与「复制为 curl」默认前缀统一读 `VITE_API_ORIGIN`（缺省 `http://127.0.0.1:8000`）；新增 `frontend/app/.env.example`。REST 请求本身仍用相对路径，生产同 origin 形态不变。
- **检视器可看原始 RDF 与源码片段（#144）**：新增只读 `POST /api/ontology/describe {iri, include_as_object?}`，按 IRI 取子图并同时返回 N-Triples 与结构化三元组（含 `object_kind: iri | literal`、数据类型 / 语言标签），短名解析失败仍是 400。检视器与只读编辑表单新增「源码视角」：节点列出以它作主语的全部三元组（对象属性与字面量都在），关系定位到当前那一条 `<主语> <谓词> <宾语> .`；身份区补完整 IRI 与局部名，解决「界面标签和 OWL 里的 ID 对不上」。字面量不塞回图谱边，布局与既有「属性 / 关联」列表不受影响。端点总数 34 → 35，文档同步。
- **「当前领域」页术语就地解释（#138）**：新增框架级词表 `frontend/app/src/data/glossary.json`（30 条 L1/L2 术语，含中文主词、别名、一句人话、「在这套系统里」、分级与负向上下文）与 `TermText` 注解层。最长优先匹配 + 负向上下文避免把「类型」拆成「类」；同一术语每个区只标首次、L1 全页最多 3 次；标记是极轻点状下划线、气泡固定定位不占布局，悬停 150ms 出 / 移开 200ms 收，Tab 聚焦、点击固定、Esc 关闭，同一时刻只开一个。06 问底部「显示术语提示」开关本地记忆，关闭后整页不渲染任何标记。词表校验（主词唯一、别名不冲突、解释 ≤30 字、不套用未收录行话）进单测。
- **能力槽位固定全显（#139）**：`GET /api/domains/current/guide` 新增 `capability_slots[]`——全集 = `capability_notes` 键 ∪ 声明能力 ∪ 题目引用到的框架通用能力，与示例题解耦；每格给 `state`（`runnable / no_example / blocked_generic / write_only / mcp_only`）、`reason` 与结构化 `next_steps`（`open_endpoint / switch_domain / reload_domain / import_ontology / open_write_flow`），由框架按运行态判定、包不自填。02 区改为按槽位渲染：能力名与用途、状态徽标、未展开即见的「为什么 / 怎么才能用」、题目按题数折叠；导入态稳定 7 格，缺题槽位显示正式空态而不是消失。新增前后端契约测试（槽位唯一、题目只挂一处、状态与原因自洽）。
- **导入态 `property_values` 不再漏掉字面量（#145）**：示例生成原先要求「宾语是 IRI + 谓词落在默认命名空间」，`statement` / `threshold` 这类字面量和 `vocab:` 子命名空间属性被整批排除，槽位因此显示「当前不可试跑」；`POST /api/property` 其实一直能查。现改为通用候选：排除 RDF/RDFS/OWL 元谓词后，字面量优先、对象属性次之，并遍历个体找第一个真正有属性的主体生成 IMP-06，答案提示直接给出文字值。`property_values` 槽位无题时，原因改为「示例没有覆盖到这条个体的属性值（字面量属性也可以直接查）」并给出可复制的 `POST /api/property` 请求入口，不再写成「焦点个体没有业务属性边」。
- **「当前领域」页信息架构收敛（#137）**：页头只保留领域下拉这一个名字显示，红色徽标改为「只读」状态标签；页内概览从「标题 + 摘要 + 状态 pill」改成「文件名 + 业务类 / 个体 / 推理新增」现状卡，`profile.summary` 全页只在 01 区渲染一次；01 区的 scenario 标签改为真可点入口（按关键词跳到对应示例题或区）；删除常驻「第一次用 · 三步」，收敛成 02 区一个只出现一次的「带我试一题」——展开首道可试跑题、复用 `revealExample` 定位并真的发一次只读请求；`guide_version` / 契约 / 模式只在 06 问出现；`generic` / `imported` 横幅合并为按优先级取一条，只写后果。信息归属表写入组件文件头。
- **04 区「凭什么可信 / 什么会被拦」去虚向实（#142）**：删除用作者声明冒充闸门的「约束摘要」，左卡保留五个计数 + 推理三层构成并补 `GET /api/ontology/proof` 核验入口；右卡在 `runtime.rules` 为空时不再渲染「该包没有规则执行报告」死卡片，改为诚实解释「没有加载规则层、带规则层时显示什么」，并点明真实闸门在能力层（导入态没有注册写能力，只能调只读查询）。作者声明的口径统一移到 06 问「口径说明」。

### Fixed

- **CQ 导出 / 身份 / 读写语义修正（#163 #164 #166 #167）**：`cq-test` 导出兼容布尔 ASK / 整数 count / 列表 expect（不再 500）；MCP 写工具与 REST 共用 `cq_store.identity_for`，导入态落到同一工作区 id；`GET /cq/set` 改回纯读，id 只在写入路径补；JUnit 把 `not_tested` 记为 `<skipped>`（不再让未写断言的题把 CI 标红），`cannot_tell` 仍是 `<error>`。
- **dict 形态题库的查重不再静默失效（#140）**：`dedup_against_items` 只认裸数组题库，仓库内 `cq_tests.json` 的真实形态 `{suite, version, description, cases}` 走不到索引构建，`norm_bank` 恒为空——题库正常解析（`skipped: False`）、与既有题逐字相同的提交却查不出撞题，`validate_cqs` 的 dedup 形同虚设。现在先按形态归一（`_bank_case_items`：裸数组 / `{cases: [...]}` 两种法定形态），再建索引，`against_id` 仍指向条目 `id` / `case_id`；缺 `cases` 或 `cases` 非列表时返回 `skipped: True` 并说明原因，不报错也不伪造撞题。裸数组题库行为不变。

## [0.8.1] - 2026-11-13

### Changed

- **图谱工作台垂直空间优化（#134）**：页头改三段式并恒定单行——左品牌 + 页面入口 / 中领域上下文（可压缩）/ 右动作 + 状态；删掉两处互相冲突的「推到最右」，导入态红色徽标并进领域胶囊，长领域摘要只留领域名、完整内容进悬停提示。首次引导从常驻整条改为页头中段的一次性内联提示（看过即消失，≤1200px 隐藏）。图谱工具栏不再换行：缩放收敛成 `＋ / － / ⛶ / ⟳` 四个图标并保留 `title`，橙色只读说明移到右侧概览；≤1200px 时页头动作、首次引导、缩放组与新建入口收进「更多」，≤1024px 页面入口再收一层，「当前领域」始终能在菜单里找到；多个「更多」同一时刻只开一个，点击外部 / Esc 关闭。图谱面板去掉只有「图谱」二字的标题行，收起按钮改为面板右上角浮层图标。右侧概览从三项统计扩成四组：本体身份（文件名 / 来源 / 运行模式）、结构规模（类 / 个体 / 连线）、推理结果（声明 / 全部 / 推出）、可用性与下一步（只读原因、领域专属推理缺什么、视图切换、去「当前领域」入口）。实测 1440×900 画布净高 476 → 668px、1280×800 371 → 568px，页头与工具栏各恒定一行。

### Fixed

- **导入本体图谱个体不再全孤立（#133）**：后端断言图的类短名是 PascalCase（`WorkhourRecord`），草图模型 id 是 camelCase（`workhourRecord`），`mergeOntologyIntoGraph` 保留 `base` 边时只做精确 id 匹配，100 条「个体 → 类」实例事实边被整批丢弃，44 个个体全成孤立点。新增统一端点解析层：精确匹配 → 大小写不敏感回退，解析成功即把边的 `source` / `target` 改写为画布实际节点 id；同一大小写键命中多个节点时返回空、不猜（宁可少画一条也不连错）。`extraStructureEdges` 与 `keptEdges` 共用该解析，模型关系去重与「已删关系」判断同时按归一化键比较。实测样本画布边数 35 → 135、孤立个体 44 → 0；默认 `agent_task` 合并边数 107 不变、无丢边。
- **「当前领域」页切题后滚动错位（#135）**：点第 2 题及以后的【照着做】时，旧卡收起 + 新卡展开会让 `.guide-content` 高度骤变，而定位只在「第一次用·三步」里有且滚的是 02 区 section 顶部，后续切题完全不动滚动位置——新卡片只露出百来像素、位置逐次下移。现在【照着做】、三步入口与试跑返回统一走一个定位函数：目标改为 `#guide-example-<id>` 卡片本身（复用已有 `scroll-margin-top: 8px`），并在 `useLayoutEffect` 里等 DOM 提交后执行；试跑结果只向卡片内部追加，不再二次 `scrollIntoView` 把看结果的用户拽回题头；换包时清空展开项与滚动位置。展开面板高于可视区，发送入口从第 3 步上移到参数之后，首屏即可看到「用示例问一次」。实测连续切三题卡片顶部偏移恒为 7.8px、目录高亮保持 02、`scrollTop` 不再恒定不动。

## [0.8.0] - 2026-11-13

### Added

- **导入后的本体体检报告（#129）**：`GET /api/domains/current/guide` 的 `runtime` 新增 `health` 段，按真实运行态回答「这份本体在这个系统里能看到什么」——`profile` 三型（`terminology_only` 纯术语层 / `instances_only` 只有实例 / `reasoning_ready` 有推理素材），`facts` 给出个体数、TBox 公理数与业务派生数，`expectations` 逐项列出「推理新增业务结论 / 查依据 / 示例题」有得看或没得看及原因，`suggestion` 给一句下一步。个体 / 公理 / 业务派生分别复用 `individual_count()`、`tbox_axiom_count()`（只看断言图，物化补出的自反结论不算）与 `inference_breakdown()`；判定顺序固定，同一份本体每次得到同一结论。导入成功提示会带上这三行结论，「当前领域」页 01 问渲染成体检卡，图谱侧板导入态直接指向「只看推理新增」或说明页，不再让用户从「图上没新增 → 数字对不上 → CQ 查不到」一路撞墙。

- **导入任意 OWL 即得到一致的「导入的本体」只读领域（#119）**：导入 / 生成新本体后不再停在旧包的「通用模式」——框架内置 `imported` 领域接管运行态，页头与说明页固定显示「导入的本体」（`display_name`，不拿文件名当领域名），说明、能力清单、示例题与页头一起换，上一个包的题干 / 能力名 / 计数不再残留。说明的第二类来源由 `domains/imported.build_guide()` 按运行态生成，与包内静态 `guide.json` 走同一份 `validate_domain_guide`：生成失败即整包拒绝，切换失败旧领域继续服务、运行态不被触碰。示例题按「看结构 / 看推理 / 直接问 / 查依据」分组，全部从真实类 / 个体 / 边生成（答案提示现算），点开返回真实数据；`GUIDE_GENERIC_ENDPOINTS` 补上此前漏登记的「类层次」`/api/classes` 与「重新推理」`/api/infer`，并新增带方法的 `proof` → `GET /api/ontology/proof`，前端按 endpoint 方法派发、GET 题生成 `curl -s <url>?<query>` 预览。V1 只读：不提供新建 / 修改 / 删除 / 覆盖本体，领域专属推理明确不可用且端点不提供（未声明能力返回 400 而非 500）。`GET /api/domains` 与 `GET /api/domains/current/guide` 新增 `display_name` / `imported`，`/api/ontology/status` 的 `mode` 新增 `imported`，前端据此显示只读徽标与横幅；`imported` 进入 `RESERVED_DOMAIN_NAMES` 且不出现在 `installed()`。导入文件保留原始 basename 并加 8 位 uuid 前缀，说明页可显示真实文件名；MCP 接入说明在导入态退回默认领域的启动命令并注明原因。重启服务仍回配置里的默认领域。

- **CQ 依据定位端点（#124）**：新增只读 `POST /api/domains/current/cq/locate`，把「翻文件找依据」变成一次检索。词表来自当前图的 `rdfs:label` 与枚举值（按 `,，、;；` 切分、不切 `/`），锚点做最长匹配（短词被更长命中覆盖时丢弃），再作为字符串常量填进固定 SPARQL 模板——不生成查询、不调模型、不落库 CQ 文件。结果按 `no_anchors`（未匹配到术语，不是缺口）/ `gap`（0 条）/ `scattered`（>5 条且无结论性字段，有实无名）/ `has_candidates` 归类，`hint` 只报事实，不判「可答 / 不可答」。结论性字段按属性短名的语义白名单（`statement` / `enumValues` 等，可被请求的 `conclusion_fields` 覆盖），不按命名空间硬编码；过滤 `owl:sameAs` 与空短名条目，避免自反物化与本体自身 label 虚增证据。导入自定义本体后同样可用，不需要领域适配器。

### Fixed

- **导入成功的提示不再走红色错误横幅（#126）**：`ImportModal` 的同步成功分支改走全局 `notice` 通道，由 `App` 以绿色 `notice-banner` 渲染（可手动关闭，12 秒后自动收起），红条只留给真正的失败；成功文案同时给出原始文件名与断言数，不再显示上传副本的 uuid 文件名。
- **导入完成后图谱侧板不再提示「点导入并开始推理」（#127）**：侧板引导改为跟随后端运行态（`status.mode`），导入态下按体检结论给下一步（有业务派生直接提供「切到只看推理新增」按钮，否则指向说明页的原因与建议）；刷新页面丢失会话标记也不会让旧引导复活。
- **「导入的本体」只读承诺在界面上有对应收敛（#128）**：导入态下画布「新建类 / 新建关系 / 添加事实」三个入口置灰并标注「导入的本体为只读副本，编辑请先导出」；在线编辑器的两个保存按钮一并置灰并显示只读横幅；后端 `POST /api/ontology/save` 在导入态拒绝 `mode=overwrite`（400，提示改用另存），直接调 API 也不能改掉上传副本。另存新文件不受影响。
- **导入态展示原始文件名、图例解释兜底类（#131）**：说明页摘要与 `runtime.ontology_display` 去掉上传副本的 8 位 uuid 前缀，完整落盘名留在 `runtime.ontology` 供排查；图例补一行「Thing（`owl:Thing`）= 兜底类」；推理提示横幅拆成「结论 + 动作」两行，三元组与连线的口径差收进悬浮提示；本体的类计数统一表述为「业务类（另有 owl:Thing 兜底）」。
- **CQ 定位器说清「为什么查不到」（#131）**：`no_anchors` 的 `hint` 区分三种原因——词表为空（本体没有任何 `rdfs:label`）、词表没有中文术语（纯英文本体，提示改用原始英文叫法或补标签）、题干用词与本体叫法不同，不再只给一句「未匹配到本体术语」。
- **类计数与示例题答案对齐（#130）**：说明页统计卡此前显示含 `owl:Thing` 的类总数（导入纯 TBox 时为 4），而 IMP-01 答案写「共 3 个类」，同屏两个都对却互相矛盾。`runtime.counts` 新增 `business_classes`（不含 `owl:Thing`），导入的本体上两者不同时统计卡标注为「类（业务类 N）」，与示例题、摘要统一口径。
- **Docker 镜像补回框架自带的 `domains/imported.py`**：`.dockerignore` 用 `domains/*` 排除运行态领域包、再逐个放回框架文件，新增的 `imported.py` 没进白名单——镜像里 `import api.main` 与导入任意 OWL 都会 `ModuleNotFoundError`，表现为容器健康检查连不上。补白名单，并新增 `tests/test_packaging.py` 断言 `domains/*.py` 全部在构建上下文内、运行态目录仍被排除。
- **CQ 未命中时给出词表样本（#132）**：`no_anchors` 的 `hint` 此前只写「可尝试使用本体中的原始叫法」，用户仍不知道该换成什么词。现在给出这份本体的中文术语总数与 3 个真实样本（按词长、字典序取最短的三个，稳定且不猜语义）：`这份本体有 194 个中文术语（例如「员工」「姓名」「岗位」）；定位器只认字面、不认同义或简称……`。刻意不做「按题干挑相关词」——单字 / 双字重合挑出来的都是噪声，那是假装理解语义。词表为空、纯英文本体两支提示不变。
- **OWL 源码标题与下载名去掉上传副本的 uuid 前缀（#132）**：`GET /api/ontology/source` 新增 `display_name`（复用 `display_filename()`），`filename` 保留完整落盘名供排查对账；前端 3 处 `setSource` 统一取 `display_name ?? filename`，「OWL 源码」标题、原样备份与导出原始文件的下载名都是 `任务工时绩效管理本体-v0.2.rdf`，覆盖确认文案与编辑器 key 同时收敛，不再一半原名一半哈希。

- **短名解析不再丢失 IRI 子路径（#120）**：引擎新增三级解析「完整 IRI → 主命名空间 → 全图唯一后缀」，`/dept/deptA`、`/capability/x` 这类带语义目录的 IRI 用短名也能查对；`types_of` / `objects_of` / `individuals_of` / `proof` 主体解析与说明页示例题统一走这一层。`/api/types`、`/api/property`、`/api/individuals` 在名称解析不到或短名命中多个 IRI 时返回 **400**（歧义时列出候选完整 IRI），不再静默返回空集；名称存在但确实没有类型/取值时仍是空列表，两者可区分。完整 IRI 原样使用，不因图里缺席被误判为解析失败。

- **导入态的个体口径与推理呈现统一（#121）**：个体数此前说明页按「业务类为 rdf:type」数、`/api/infer` 只数 `owl:NamedIndividual`，同一张图会同时报 55 和 0。现口径收敛到 `OntologyEngine.individual_iris()`（显式 NamedIndividual ∪ 以业务类为 rdf:type 的具名主语），`/api/infer`、加载 / 保存 / 重载回执、说明页计数与示例题共用一份；说明页 `runtime.inference` 与 `/api/infer.breakdown` 把推理新增拆成自反 / 元层 / 业务三层，业务为 0 时明确写「推不出新的业务结论」。`runtime.counts.inferred` 与拆分总数改为同源（BNode 被重新标识时不再相差几十条），类计数复用 `/api/classes` 口径（排除 `owl:Nothing`）；IMP-01 的答案提示不再把 `owl:Thing` 算成用户写的类。SPARQL 示例题不再把类声明 / `owl:Class` 自身当成个体；0 个体或 0 TBox 公理的本体不再静默少题——说明页在 `not_covers` 与能力说明里写清「看推理 / 查依据」为何不可用，补个体或公理后可验证，并注明正文统计是导入时刻快照。

## [0.7.3] - 2026-11-12

### Added

- **公理可干预阶段 2/3：`inverseOf` 可编辑 + 模板定义类（#117）**：阶段 2 在对象属性表单新增「逆属性」下拉，提取时把存量双向声明合并成一条逻辑公理，写回时删净两向、每对只保留一个方向（存量双写随之规约成单写）；逆属性校验目标必须是另一个对象属性且不能指向自身。保存前对比物化图与断言图，回执新增 `inverse_impact`，明确报出「本次改动影响 N 条既有推理结论」（删 `requires_capability`/`required_by` 时为 8，撤回后恢复）。阶段 3 新增只读 `definedClasses` 段与 `X ≡ A ⊓ ∃p.C` 模板：类编辑区以人话列出定义类，三选表单可新建/删除（自动补类声明、按 `intersectionOf` + `Restriction` 生成/回收 BNode 子树）；新建 `SeniorAgent` 后持证个体自动归入，删除定义后个体回归且无 BNode 残留。未做自由表达式、`subPropertyChainOf` 或通用 OWL 编辑器。

- **`onto_playground` 的 guide 从「合法但空」补齐为可跑内容（#116）**：第二个随仓库分发的异构领域此前 `contract_ok: true`，但 `scenarios` / `examples` / `capability_notes` / `constraints` / `not_covers` / `integrations` 全空，装完只能看到一句「该包未提供示例题」。现补 6 道可页内试跑示例题（`reachability` × 2、`activation_check` × 2、`compliance_check` × 1，答案均由当前数据现算）、一道预测题 `OP-P1`（补 `provides` 后仍 `not_ready`，只少 `declaresCapability`，并用只读推演验证）、3 条场景、3 条边界、3 条约束、6 条能力说明与 4 行范式对照表（能力 / 落点 / 闸门 / 通道）。`reconcile.capabilities_without_note` 从 6 项降为 0；未新增槽位、未改 `GUIDE_VERSION`、未动框架代码。

- **预测题从「告知答案」升级为「只读推演」（#115）**：`guide.json` 示例题新增可选 `simulate.edits`，显式声明断言改动（`op: set / add / remove`、`subject / predicate / value / kind`）。新增 `POST /api/domains/current/simulate`：从**断言图**复制一份 → 施加改动 → 重新物化 + 跑领域规则 → 跑一次只读能力 → 返回 `baseline` / `simulated` 对比后丢弃副本。不调用 `apply`、不改活图、不落盘、不接受变更能力；并发请求各自独立，失败不留脏状态。P1/P2/P3 的 `explain` 改为「页面会给出改动后的真实返回」，并补 P4-01/P4-02：`t_compliance_dev` 去掉合规约束后候选仍 2、担责 1→2，说明让候选与担责分叉的是约束而不是能力。方案卡/结果区在推演响应下并排展示「改动前（当前模型）」与「改动后（只读推演，不写入系统）」。

- **R6 双人复核给出候选复核人（#113）**：此前 `orchestrate` 只说「需双人复核」，说不出「谁来复核」。新增 `can_review` 派生谓词与规则 `rules/R6a_can_review.ttl`：高风险任务（`needs_second_review`）中，持有有效认证（`cert_valid`）且未被指派为执行者的 Agent 获得复核资格；`orchestrate` 每步新增 `reviewers[]`，输出时再排除本步选中的执行者，方案卡展开列出候选人。复核资格明确区别于执行能力（`can_execute` / `can_own`）与代码审查技能（`cap_code_review`）；风险 2 的任务不产生候选。无候选时方案卡如实提示「需人工指定复核人」，不写死名单。

- **当前领域示例题分组 + 首次使用指路 + README 叙事对齐（#114）**：`guide.json` 示例题新增可选 `group`（出现时校验、不写归入「其余示例」，一个 group 都没有时保持原平铺，旧领域包不受影响）。`agent_task` 将 `T2-15` 提到「看一次编排」、`P1/P2/P3` 归入「预测一次变化」，其余 19 题进「其余示例」，第 02 问按组渲染、前两组置顶。`scripts/start.sh` 打开 `/#guide`；图谱页新增可关闭的首次使用提示条（`localStorage` 记忆），直接指到「当前领域 → T2-15」。README 首屏补「第一次用」路径、说清示例题（契约预置、页内只读试跑）与自然语言（智能体经 MCP）两条路径，并把过期的「R1–R4」口径改为 `R1 / R2 / R2a / R2b / R5 / R6`（R4 在适配器）、补上「当前领域」单页入口。

## [0.7.2] - 2026-11-11

### Added

- **公理可干预阶段 1：`owl:disjointWith` 可见、可改、冲突具名（#112）**：在线编辑模型新增 `disjoints: [{a, b}]`，只收「两端都是具名类」的互斥三元组并按方向逐条保留（双向声明不去重，保证无损往返）；BNode 参与的匿名公理不建模。类的编辑框新增「与谁互斥」：以无向标签列出现有对端，可增删，空态明确写「未声明互斥（红线）」。保存时 `model_to_rdf` **只覆盖 `owl:disjointWith` 的具名对**（模型带 `disjoints` 时替换，省略则不动底图，`[]` 为显式清空），`inverseOf`、定义类、属性注释、本体头与 BNode 表达式继续走 #108 的底图保留；删除类会一并裁掉以它为端点的互斥公理，保存回执新增 `dropped_axioms` 并提示「一并裁掉 N 条」。一致性闸门 G2 的类级检查改用物化图判定，报错改为具名形式「类 A 与 B 声明互斥（owl:disjointWith），但 A ⊑ B」，能识别经子类链间接成立的冲突；个体级冲突继续点名违规个体与两个互斥类。

- **范式要素对照表 + 方案层预测配对题（#111）**：`guide.json` 新增两个**可选**槽位（不写不报错、不升 `GUIDE_VERSION`，写了则整段校验，避免拼错键名后静默空白）。`paradigm_map` 为 8 行 × 4 列（要素 / 本体里叫什么 / 在系统哪一步起作用 / 你的系统里通常对应什么），补齐 `SecurityTeam` 与「规则文件 + 适配器判定」两处口径，当前领域页第 01 问渲染为表格，缺失时整块不显示。示例题可选 `predict`（`prompt` / `options` / `answer` / `explain`，`answer` 必须落在 `options` 内且至少 2 个选项）：页面改为「先猜 → 再跑 → 对错」，未选预测时运行按钮禁用，答案在运行前不展示；运行返回的是**当前模型（改动前）**的基线，对错按预测与 `predict.answer` 比较，并附解释。新增 P1/P2/P3 三组预测题（风险阈值、能力扩张、多能力要求），`agent_task` 示例题共 23 道。无埋点、无上报、不在页内改模型。

- **执行方案补约束维度 + 「执行方案卡」结构化呈现（#110）**：`orchestrate` 的 `steps[]` 此前只有执行者与理由，R4 合规 / R5 人工介入 / R6 双人复核一条都不出现，方案读起来像日志。现每步新增 `constraints`（`{rule, label, satisfied, detail}`，R4 复用 `_compliance_conflict`、R5/R6 读规则层派生标记，只汇总不重算）、`requires_confirmation`、`requires_dual_review`；方案级新增 `warnings[]`（触发的约束、同一 Agent 多步执行、父任务自身的 R5/R6）与顶层两项布尔摘要。前端示例结果区在响应含 `steps[]` 时渲染竖向「执行方案卡」：方案摘要（步数 / 执行者数 / 需人工确认与双人复核处数）、约束徽标、点击步骤展开 `reason`、逐条约束判定与该步依据链；推导链仍保留。方案卡只呈现推理结论，不提供「开始执行」按钮、不做状态流转或调度，`guide.json` 的 `not_covers` 口径不变。

- **当前领域「能替我做什么」正式单页 + `guide.json` 契约 + 标准出口（#103）**：页头新增「图谱工作台 / 当前领域」平级切换，静态「服务能力」弹窗与硬编码 MCP 工具表整体移除。领域包新增契约必填的 `guide.json`（`GUIDE_FILE` 与 `ONTO_FILE` / `SHAPES_FILE` 同构，缺省 `guide.json`）：定位 / 场景 / 覆盖 / 不覆盖 / 能力用途 / 约束摘要 / 示例题 / 接入说明，所有槽位必须显式出现（`[]` / `{}` 是合法空态，漏写即违约）。SDK 新增 `validate_domain_guide` / `read_domain_guide`，加载期与安装期都校验；`guide_version` 单独管格式演化（`PLUGIN_API` 保持 `"1"`），格式号不认识或槽位不合规都**整包拒绝加载**，报错分别指向「升级 / 退回说明文件」与「补齐槽位」，且与 `PLUGIN_API` 兼容性失败明确区分。切换期校验失败沿用「先装好再换」——原领域继续服务、说明区不清空；启动期默认包不合格则服务起不来。新增唯一只读端点 `GET /api/domains/current/guide`：一次返回声明（`profile`）、运行态实测（`query_kinds` / `apply_kinds` / `declared_capabilities` / `entity_schema` / `counts` / `rules` / `graph_groups` / `individuals`）、对账（`reconcile`）与示例题（`examples[].safe / reason`，`safe` 只由框架按运行态判定）。单页按「六问」组织：目录与正文双向联动、顶部三步引导、示例题可换参数并发一次只读请求、结果附依据链；写盘类只给请求预览和后果说明，不提供试跑。第 05 问补 MCP 接入配置示例：运行时返回 `runtime.mcp`（端口取 `servers.mcp_port`、领域取当前句柄），页面给出启动命令、Streamable HTTP 与 stdio 两种客户端 JSON 配置。`agent_task` 迁入 20 道示例题，`onto_playground` 与 `_minimal` 补齐最小合规说明（空槽位显式表达）。**迁移提示**：任何通过 `ontologyctl domain install --from <path>` 安装的外部领域包源也必须自带合规 `guide.json` 并重新安装覆盖——只改运行态副本不保证升级后仍生效。

- **图谱「添加事实」+ 在线编辑实例入口分工（#102）**：画布工具栏新增「＋ 添加事实」，先填短名、选所属类型才落图；节点带默认显示名（「新事实 N」）与归类边，新建后自动选中右侧同一张表单并支持一次撤销。它只改浏览器内存，状态条常驻「仅预览 · 不写入系统、不进查询与推理结果」；要写入文件请走在线编辑「＋ 新增实例」，卡片补「随写入进文件」说明。两条路共用一套校验：草图侧新增个体校验（id 重复 / IRI 非法字符、类型必填且类存在、断言属性必须已声明、取值非空），导出前与 blocker / required 一起拦截；属性名改为从模型已声明的对象 / 数据属性中选，文件里原有的自定义短名保留并标「未在模型中声明」。删除个体时同批清理其它个体指向它的对象断言，删类时连带清理被删类 / 孤立个体的悬空断言。在线编辑侧新 id 改为就近探测空闲数字（删中间再新增不撞 id），新增实例默认带第一个类作为类型且校验要求有类型。导出与覆盖确认框补「包含 / 会丢弃新建的事实」，`WorkspaceSplit` 的指路文案改为「要写入本体定义，请用在线编辑」。
- **解析保留数据属性 IRI 短名，导出断言与属性声明对齐命名空间（#102 P3）**：`Property` 新增 `iriName`（从 OWL 解析时保留 `valid_until` 这类原短名，不再只能用中文 label 反推）；`rdfs:domain` 为 `owl:Thing` / 缺省 / 悬空的数据属性收进 `Ontology.globalProperties`，断言下拉与导出都能识别。序列化 NamedIndividual 的断言改用 `ont:` 前缀写出，与同文件里的属性声明落在同一个 IRI；新增往返测试覆盖「声明与断言同名」「全局属性」。

- **图谱右侧编辑框取代「可视化编辑」页（#91）**：点图谱上的类 / 业务关系 / 个体，右侧同一块 panel 直接改，改动即时反映到画布；panel 顶部常驻「仅预览 · 改动不写入系统」，要写盘仍走右侧「在线编辑」。结构边（`subClassOf` / `rdf:type`）不再保留旧边，统一按 `parent` / `types` 字段重算——改完个体所属类型，图上只连新类，不会残留幽灵边；推理边保持只读，点击仍显示依据链并指路「改产生它的公理」。画布工具栏常驻「新建类 / 新建关系」，新建后自动选中、聚焦同一张表单并可撤销一次，新 id 探测空闲值、关系起止未填不落图。个体在草图中获得 `instances` 容器（显示名 / 所属类型 / 属性值），导出 OWL 时写回 `owl:NamedIndividual` 与 `rdf:type`；在线编辑保存后草图快照失效重拉，切领域时关闭旧编辑模型。

- **新增 `GET /api/ontology/proof`：单条三元组的结构化推导依据（REST 出口）**：`reasoner/proof.py` 的 `build_proof` 一直只有 MCP 的 `explain_proof` 在用，REST 侧没有出口——前端点开推理边只能看到「由 OWL 2 RL 推理推导」这句结论复述，回答不了「凭什么」。现按短名 `s` / `p` / `o` 返回 `{mode, rule, axioms, premises, conclusion}`（asserted / derived / unproven，诚实降级，绝不伪造前提），与 `materialized` 同属「本体管理」且不挂领域守卫（generic 模式推理照常可用，导入自定义本体同样可查）；不存在的三元组返回 `mode=unproven` 而非报错，短名为空走既有 400。
- **新增 `examples/onto_playground/` 异构领域示例，随仓库一同分发**：把本仓库自身的构件世界（领域包 / 软件模块 / 适配器 / 能力 / 落点 / 闸门 / 通道 / 规则 / 违规）建成可推理本体。含四条 OWL 公理（属性链 `declaredBy ◦ servedOn ⊑ reachableVia`、传递依赖、等价类 `NonCompliantPackage`、对逆属性）、三个领域自有只读能力 `reachability` / `activation_check` / `compliance_check`（`QUERY_HANDLERS` 注册）、领域自声明的 `ENTITY_SCHEMA` 与 `shapes/onto_playground.ttl` SHACL 形状。安装后可直接热切换到该领域，框架代码无需改动；`examples/README.md` 补上"异构样本"的分工说明，`tests/test_examples.py` 守住三个示例都可安装、只暴露唯一工厂、且能真正加载推理。
- **API 文档补齐成功响应、业务错误码与真实 media type**：`GET /openapi.json` 的 29 个操作不再统一是 `Successful Response` + 空 schema——形状稳定的端点（健康检查、SPARQL、个体 / 类 / 类型 / 属性、本体加载 / 保存 / 重载 / 状态、领域重载 / 切换等）给出字段级中文说明，形状随领域变化的端点用带中文说明的开放对象占位；新增统一 `ErrorResponse`，并在实际会抛出的端点上声明 `400` / `404` / `408` / `501`；`GET /api/ontology/export` 与 `/download` 按实际返回声明 `text/turtle` / `application/rdf+xml` / `text/n3`，不再误标为 `application/json`。全部通过 `responses={"model": ...}` 做纯文档声明，**不使用 `response_model=`**，运行时返回值不变。新增 `api/response_schemas.py`，`tests/test_openapi.py` 增四条契约断言（成功响应说明、业务错误码、非 JSON media type、端点说明）守护。
- **「服务能力」接口文档新增「响应」区**：展开任一端点即可看到每个状态码的中文说明与响应字段表（复用请求字段的 `BodyHints`，标题区分「请求字段说明 / 响应字段说明」），并显示响应 media type；不再需要切到 Swagger UI 才能知道接口返回什么。新增 `ApiDocsPanel` 渲染测试。
- **图谱选中节点高亮直连邻域**：在图上点选一个节点后，该节点及其直接相连的节点、连线保持原色，其余节点与连线统一压成浅灰半透明；点空白处取消选中即恢复。选区优先于图例聚焦（图例把某组压灰后，点开组内节点仍能看到它连向哪里），选中边或选中项已不在图中时退回图例规则；搜索高亮不受影响。淡化计算抽到 `lib/graphSelection.ts`，并用无头 Cytoscape 覆盖邻域、聚焦叠加与回退场景。

### Changed

- **保存回执与文件名提示改用新按钮同款措辞（#100）**：写盘成功回执由「已保存（另存）」改为「已保存（生成新本体文件）」（覆盖模式为「覆盖当前本体文件」），文件名输入框的 `title` 由「另存文件名」改为「生成的文件名」；测试补一条「回执不含『另存』」的断言，防止只改按钮、漏掉回执的术语漂移。

- **在线编辑按钮改名与覆盖确认框（#92）**：「另存为新本体 / 覆盖当前本体」改为「生成新本体文件 / 覆盖当前本体文件」，加载态统一为「写入中…」；覆盖入口不再用一句 `window.confirm`，改为结构化确认框，逐条列明「整份替换、复杂规则可能不保留、草图改动会丢、图谱与源码立即重算、影响所有使用者、模式不变」，并显示真实目标文件名与「生成新本体文件」的对比指引。仅在覆盖且校验通过时弹出；取消不发请求、不改状态，生成新文件不弹框。

- **校验只剩 blocker / required，改为节点角标 + 就地修复（#91 D7）**：删除 suggestion 整层（缺描述、尚无属性、复合键降级等不再提示），图谱节点以 ⚠ 角标标出 blocker / required，编辑框内就地修复；导出对话框统一汇总并拦截未修复的模型，底部常驻校验清单随之移除。

- **词汇表卫生：死类删除、全量中文 label/comment、装饰边接上消费方（#70）**：① 删除 0 引用 0 实例的死类 `SecurityRequirement`（读者会以为它在起作用）；② 6 个无中文 label 的类补齐（IDE/GitRepo/CICD/KnowledgeBase/CertifiedAgent/ComplianceTask），26 个业务类全部有一句 `rdfs:comment`（什么情况下属于这个类、与相邻类的边界——如 can_execute 与 can_own 的分工、CertifiedAgent 与 cert_valid 的分层）；③ 19 个属性全部补 `rdfs:label` + `rdfs:comment`，`can_execute` 的注释明确「只承诺能力够，担责看 can_own」，`valid_until` 注明「过期由此可推理（#65 前只能人工改布尔值）」；④ `uses_tool`（有断言、无消费的纯装饰边）决定保留并接上消费方——`graph_export` 补 uses_tool 连线，工具个体在工作台不再是无边孤儿节点。词汇表从此没有任何「只存在于图数据里、词汇表却看不到」或「只声明不消费」的成员。`build_ontology.py` 文档头补显式警告：本体自 #59 起以 examples 下的 .owl 为权威源手工维护，脚本已与权威源脱节，运行会覆盖运行态副本（保留仅作历史参考）。

- **四道闸门首次拥有坏 fixture——每个闸门都证明过自己会失败（#69）**：G1–G4 此前在 agent_task 上只跑过「好数据」，一个从没失败过的检查和一个被 `return True` 掉的检查在 CI 输出上没有区别。现新增 4 份自足的坏 fixture（`tests/fixtures/gates/`）：`bad_owlfull.ttl`（数据属性挂 InverseFunctionalProperty → G1 主键陷阱）、`bad_inconsistent.ttl`（个体同时属于互斥类 → G2 一致性，依赖 #66）、`bad_smoke.ttl`（闭包退化：依赖只有 1 条、逆属性缺公理 → G3 冒烟两项不达标）、`bad_shacl.ttl`（Agent 无能力 + 风险 99 → G4 形状，依赖 #67；自带 G3 冒烟最小饱料，fail-fast 才能走到 G4 精确归因）。失败断言全部校验**错误信息关键词**（主键陷阱 / disjointWith / required_by+depends_on / minCount+MaxInclusive），并做反向验证：monkeypatch 把 G2 改成恒 pass 后，坏 fixture 不再被拦——闸门与测试互相咬合。`docs/MODELING_GATES.md` 登记 fixture 位置。

- **CQ 题库 12 → 20 题：编排顺序 / R5 / R6 / 多能力否定 / 担责标注从「没考过」到「有锚点」（#68）**：`cq_tests.json` 此前对四类核心能力零覆盖——`orchestrate` 存在却从未被断言（且 CQ 工具分发表里根本没有它）、R5/R6 在工作但没考题、多能力任务一条用例都没有（这正是 #59 的 OR 误判长期不可见的原因）。现补 7 题：**T2-14** 多能力否定（新增 `t_full_stack` 全栈改造任务到本体——要求「编码 + 部署」双能力，dev 缺部署、deploy 缺编码，无人可执行；修复前属性链 OR 会误判三个 Agent 可执行）、**T2-15** 编排顺序 `exact_struct` 精确断言（depends_on 拓扑序 + 逐环节执行者，非「非空」）、**T2-16/17** R5 正反例（t_feature 产出 / t_double_dev 不产出）、**T2-18/19** R6 正反例（t_compliance_dev 风险 5 产出 / t_login_dev 风险 2 不产出）、**T2-20** 担责标注（候选按 can_execute 返回、`can_own` 字段逐项断言、排序可担责优先）。`cq_regression` 工具分发表补 `orchestrate`（与 mcp.py 注册闭包对齐）。

- **SHACL 形状从「保证通过」改为「保证正确」：2 → 6 个 NodeShape，每条都能失败（#67）**：`shapes/agent_task.ttl` 此前全文 15 行、两条 minCount，文件头自陈「只声明当前数据满足的约束」——G4 的目标从「保证正确」变成了「保证通过」，复合任务没有子任务、风险等级写成 99 都不会被拦下。现补齐建模规范：`ComplexTaskShape`（composed_of minCount 2，「复合」名不副实即拦）、`SimpleTaskShape`（composed_of maxCount 0，与 #66 互斥声明呼应）、`RiskLevelShape`（has_risk_level 1-5，挡 99 手误——R5/R6 以 ≥4 为触发条件，越界值让高风险判定失真）、`CertificationShape`（认证个体必须声明 certified_for 与 valid_until——两者分别是 R2b 担责判定与 R2a 有效期判定的依据，缺失即静默失真）。适配器 `_plan_import` 的风险校验同步对齐 1-5。R6 的 WHERE 显式声明 `?this rdf:type demo:SimpleTask`（不再依赖 sh:targetClass 兜底，规则文件被复制走也不会误伤）。未加「can_execute domain/range 一致性」装饰性形状：该谓词在本领域为派生产物，断言图不该出现它，形状只校验断言图的口径已写进文件头。

- **新增 `can_own` 能担责判定——R2/R5 不再把「能力够」当「能负责」（#60）**：`can_execute` 只回答「能力够」（R1 全覆盖 / R2 子任务委派），R2/R5 把它当担责前提用造成自相矛盾：系统一边断言（R4）合规任务不能派未认证 Agent，一边推出未认证的 junior_dev 可以整体执行包含合规子任务的双模块开发；高风险任务明明只有未认证 Agent「能做」，R5 还以为有人接得住（漏报）。现 `.owl` 新增 `can_own`（Agent → Task），规则层新增 `rules/R2b_can_own.ttl`：`can_own ⇔ can_execute ∧ 全部约束满足（合规 ⇒ 未过期认证覆盖每项所需能力）∧ 全部子任务可担责`（迭代到不动点，复合担责由子任务担责合成）；R5「无人可接手」改判 `can_own`。为满足规则执行链 `can_execute（R1/R2）→ cert_valid → can_own → R5/R6`，认证有效期规则由 `R7_` 改名 `R2a_certificate_validity.ttl`（文件名排序即执行顺序）。`capability_match` 候选仍按 `can_execute` 返回（呈现所有候选并标注资格是正确行为），每项新增 `can_own` 字段并按可担责优先排序。验收实测：`can_own(t_compliance_dev)/can_own(t_double_dev)` 不含 junior_dev、`can_execute(t_compliance_dev)` 仍含 junior_dev（能写这段代码只是不能担责）、`can_own(t_login_dev)` 仍含 junior_dev（无约束任务不被认证卡掉）；R4 冲突结论不变；R5 命中集合经复核不变（{t_feature}），并新增「只有未认证 Agent 能做」的差异场景用例证明新判据拦截漏报。

- **认证从布尔值升级为独立个体：范围、签发方、有效期可推理（#65）**：`has_certified` 只是一个 `true/false` 字面量——「只认证了编码没认证部署」「谁签发的」「下月到期」全都没地方放，过期这件事不可推理（只能等过期后人工把 true 改成 false）。现新增 `Certification` 与 `SecurityTeam` 类、`holds_certification` / `certified_for` / `issued_by` 对象属性与 `valid_until` 日期属性，4 个已认证 Agent 各挂一张认证个体（范围指向能力实例、签发方 `sec_team`、有效期 2027-06-30）。`CertifiedAgent` 等价类改为「持有至少一张认证」（`someValuesFrom`）；「当前有效」涉及日期不等式，OWL 表达不了，由新增规则层 `rules/R7_certificate_validity.ttl` 派生 `cert_valid`（比对当前日期；rdflib 对 date/dateTime 混比不可靠、`xsd:date` 字面量转换不受支持，采用 ISO-8601 字符串字典序比较的可移植写法）。R4 合规判定与 `capability_match.certified` 改读 `cert_valid`（有证但过期 → 如实判不合格）；`has_certified` 谓词删除，不保留双源。

- **能力/工具/约束以「类」被当值引用 → 全部实例化，10 个标签获得承载属性的位置（#64）**：此前任务与 Agent 把类当值写（`t_login_dev requires_capability #Coding`），10 个名字（5 能力 + 4 工具 + 1 约束）既在类树里又出现在值位置——标签无法承载认证等级、有效期等属性，也是 #61 ComplianceTask `someValuesFrom` 推不出的根因。现类保留为类型，新增 10 个个体（`cap_coding` / `cap_code_review` / `cap_testing` / `cap_deployment` / `cap_requirement_analysis`、`tool_ide` / `tool_git_repo` / `tool_cicd` / `tool_knowledge_base`、`creq_default`，全部带中文 label），全部引用改写为实例，`infer()` 个体 13 → 23。配套：`classify` / `import` 的 payload 仍收类名（`"Coding"`）也收实例名，`_value_instance` 归一为实例写图（解析不到唯一实例报 400）；R4 合规判定与 ComplianceTask 分类改按「约束实例 ∈ 合规约束类的实例集」判定；`graph_groups` 新增 Capability / Tool / Constraint 三组，工作台图例与节点配色随配置自动生效；`build_ontology.py` 的构建期自检改为「requires_capability 指向能力类**或**能力实例」，类当值引用（`t → #Coding`）会被拦下——防回退。

- **首屏默认视图改为「显示推理全貌」，三档视图与概览统计术语口语化**：工作台打开即见推理结论（绿色虚线），不再藏在「物化后（并集）」标签后——本项目不可替代的能力是推理，首屏就该看到它；两视图同源一次 `/api/ontology/materialized` 请求，切换无加载时序差异，generic 模式（推理为空）下两种视图视觉一致。三档按钮改为「只看原始的 / 显示推理全貌 / 只看新推出的」，顺序不变（原始 ⊂ 全貌，新增 = 全貌 − 原始），原术语保留在悬停提示里；图谱概览的统计标签同步为「文件里声明的 / 推理后的全部 / 推出来的」，消除同屏两套词。新增 `ViewModeToggle.test.tsx`。（#54）

- **docs 目录健康检查整改（2026-11-08 报告 P0–P3）**：① 一致性同步——R2 归属全面改为规则层 `rules/*.ttl`（SHACL）口径、R4 留适配器校验（`guide/03/05/07/08`、`guide/README`、`manual/02/06/08`、`KNOWLEDGE_BEYOND_OWL`，`REASONING.md` 压缩旧实现对比），实测数字统一为当前值（装配 778 / 推理后 829 / `inferred_triples` 545 / MCP 工具 31 = 9+7+15）并把写死数字改「以实测为准」软口径，`/api/health` 示例补 `rules` 字段并写明「推理新增 ≠ 单次 `infer` 新增」；修不可运行示例（`DESIGN.md` 扩展示例与 `guide/08` 路径 A 改走 `PluginContext.for_engine` + `create_adapter_ctx` 唯一工厂，本机实测通过；删已不存在的顶层 `req.task`、旧端点 `/api/assign`）；`validate_shapes` 补「只校验断言图」口径；`FLOW.md` 残留 `type` 文字改 `kind`；`manual/02` 补 `classify`=`create` 别名注。② 过程性内容出清——`DESIGN-visual-editor-redesign.md`、`DOMAIN_PACKAGE_GENERATION.md` 整篇移出 docs（连同 `MODELING_PIPELINE.md` 原文归档到工作区 `docs归档-2026-11-08/`），`MODELING_PIPELINE.md` 分拆：§5 抽成稳定规格 `docs/MODELING_GATES.md`（G1–G4 权威规格，含执行语义与诚实降级约定），同步 `AGENTS.md`、`reasoner/pipeline_gate.py`、`mcp/mcp_server.py` 与 skills（cq-modeling / domain-dev / domain-authoring）的引用路径；`STYLE-SPEC.md`「本次应用」章并入 §3 组件原语，`DESIGN.md` 删「关键技术决策与踩坑记录」（MCP 同名遮蔽等结论并入对应章节），`manual/README.md` 删「版本与验证说明」，`manual/03` 与 `guide/07/08` 清理版本沿革句。③ 三篇移出的文档均不在 mkdocs 导航，发布站点结构不变。
- **`validate_shapes` 工具描述补校验口径**：此前只说「对当前 ABox 数据做 SHACL 形状校验」，没写**只校验断言图（`engine.raw`）、不含推理闭包**——给派生谓词（如 `can_execute`）写形状的人会对着永远全绿的报告无从排查（同一份形状：断言图 0 违规、物化图 6 违规）。工具描述与 `run_shacl_validation` 文档补上该口径及「对推理产物做形状校验需显式对物化图执行」；顺带把 `graph_export` 的 `inferred` 判定、`_rule_for` 与 `reasoner/proof.py` 的前提来源判据写明同一边界（断言图 = `engine.raw`，推理产物在 `engine.g`）。逻辑未动。
- **R2 复合任务委派归位规则层，加载流水线补上规则步骤**：`examples/agent_task/adapter.py` 删除 `_apply_r2()` 与 `r2_asserted`，委派规则改由新增的 `rules/R2_complex_task_delegation.ttl`（SHACL SPARQLRule）表达；`DomainManager._build()` / `rebind()` 与 MCP 内嵌引擎在 owlrl 物化之后、适配器构造之前按文件名排序执行本领域 `rules/*.ttl`（`R2 → R5 → R6`，前序产出进入后续规则前提）。修复两处此前取决于"适配器是否已构造"的行为：单遍 Python 双循环在父任务按字典序排在子任务之前时漏推（三层嵌套实测 8 条降 6 条）、R5 因求值器分裂产生的 `t_double_dev` 误报。规则失败不阻断激活（带诊断地降级），执行报告挂在领域快照上，`GET /api/health` 新增 `rules` 字段（哪个文件、什么错、是否触顶、物化 / 规则耗时与产出条数）。规则归属判据（R1 属性链 vs R2）与 `reasoner/proof.py` 共用 SDK 新增的 `chain_properties` / `find_chain_path`，不再各写一份。`reasoner/rules.py` 仅把迭代上限的注释口径改为「标准语义 + 实现缺陷 + workaround」，逻辑未动。
- **能力请求参数归入 `params`：删除 `CapabilityQueryRequest` / `ApplyRequest` 顶层 `task` / `agent` 字段（破坏性）**：这两个字段是 `agent_task` 示例本体的形状（需要图里存在 `Task` / `Agent` 个体），不属于框架契约——切到 `onto_playground` 这类没有任务与智能体的领域时，`/api-docs` 还在宣讲「智能体个体短名（assign 必填）」。现在统一为一种参数形状：`{"kind":"<能力名>","params":{...}}`，内置能力同样如此（`capability_match` / `orchestrate` 填 `params.task`，`assign` 填 `params.task` + `params.agent`），`persist` 是唯一保留的顶层开关（读写分离契约）。`params` 改为中性描述「能力参数（自由字典）」，端点说明补上内置能力参数表。缺必填参数报 400 且文案带能力名与准确键名（如「能力 assign 缺少必填参数：params.agent」）。**旧请求带顶层 `task` / `agent` 直接 422**（`extra="forbid"` 已就位），不留别名、不做兼容。`RevokeRequest` / `ImportItem` 的同名字段属 A-box 端点（另案收编），本次未动；CLI 的 `--task` / `--agent` 开关保留，只改其发出的请求体；领域能力与 SDK / MCP 均不受影响。
- **能力分派字段 `type` 改名为 `kind`（破坏性）**：`POST /api/domains/current/capabilities/query` 与 `.../apply` 的请求体字段 `type` → `kind`。该字段取值是能力名（见 `GET /api/health` 的 `contract.query_kinds` / `apply_kinds`），项目内部命名早已全用 kind（`QUERY_KINDS` / `_resolve_capability(kind, …)` / `last_query_kind`），而 `type` 在同一份契约里还指数据类型（`ENTITY_SCHEMA.fields[].type`），同词异义。**旧请求 `{"type": ...}` 直接 422**：两个请求模型加 `extra="forbid"`，不留别名、不双写、不重定向、无 deprecated——Pydantic 默认的静默忽略会把旧字段丢弃、`kind` 取空而报「不支持的能力名: 」这种空名字 400，比显式 422 难排查。`query_kinds` / `apply_kinds`、端点路径与总数（30）、读写分离、三态门禁与跨端点指路均不变；错误措辞同步「能力类型→能力名」。MCP、SDK 与领域包不受影响。
- **领域模式专属端点统一挂到 `/api/domains/current/` 前缀（破坏性）**：11 个依赖当前领域适配器的端点（`GET /api/ontology`、`GET /api/ontology/graph-groups`、`POST /api/capabilities/query`、`POST /api/capabilities/apply`、`GET /api/entities/schema`、`POST /api/entities`、`POST /api/explain`、`POST /api/consistency`、`DELETE /api/ontology/individual/{name}`、`POST /api/ontology/revoke`、`POST /api/ontology/import`）改名为 `/api/domains/current/<原路径剩余部分>`；旧路径直接 404，不提供别名、`deprecated`、重定向或双写。其余 19 个通用 / 探针 / 领域管理端点路径一个不动，`/openapi.json` 路径总数仍为 30。`current` 设为保留领域名（安装与加载均拒绝），避免与 `/api/domains/{name}/...` 参数路由争义。三个 A-box 端点补方法存在性门禁：领域未实现时返 **501** + 中文原因，不再 500（刻意不复用 `_require_capability()`，那三个名字不属于契约能力）。前端、测试、文档、技能与脚本同步更新。
- **领域包工厂收敛为唯一签名 `create_adapter_ctx(ctx)`（破坏性）**：加载器与安装器不再探测、也不再回退 `create_adapter(engine, config)`，只认带 `PluginContext` 的工厂。ctx 一次性交付引擎、包目录、配置与原语，包内资源统一用 `ctx.path()` 读取；过去「导出漏一个就静默降级到无包目录上下文」的失效模式随之消失。三个示例包、全部测试夹具与 SDK / 设计 / 指南 / 技能文档同步改为单工厂；缺工厂的包在加载期与安装期都会明确报 `create_adapter_ctx`，不静默兼容。已有只暴露旧工厂的领域包需改写工厂签名——本项目仍处初期，不为旧契约保留兼容分支。
- **领域能力出口按读写分离：删除 `POST /api/reason`，拆为 `POST /api/capabilities/query`（纯读）与 `POST /api/capabilities/apply`（变更）**：旧端点直接 404，不提供别名、`deprecated`、重定向或双写。`query` 只读、不改图、不落盘，可安全重试与缓存；`apply` 会改图，`persist=true` 写 `extensions/`，不保证幂等。请求模型拆为 `CapabilityQueryRequest` / `ApplyRequest`（`type` 仍不用 `Literal` 枚举，领域运行时可换）；`GET /api/health` 的 `contract.reason_kinds` 拆为 `contract.query_kinds` + `contract.apply_kinds`。SDK 侧 `CAPABILITY_HANDLERS` 拆为 `QUERY_HANDLERS` / `APPLY_HANDLERS`，`capability_handlers()` 拆为 `query_handlers()` / `apply_handlers()`；加载期新增硬校验：同一能力名不得同时出现在两张表（否则读端点可能执行写逻辑）。三态门禁不变（未知类型 400 附清单 / 声明未实现 501 / 实现未声明 400），新增跨端点指路：`assign` 传给 `query` 返回「请改用 `POST /api/capabilities/apply`」，反之亦然。`/api/explain` 路径与行为不变（会话态缓存不属于读写分离意义上的写），仅更新说明：推导链来自模板填槽、非公理反查，查询响应本身已带 `derivation`。`GET /openapi.json` 路径数 29 → 30，同步更新 skills（`reason-query` → `capability-query`）、CLI/演示脚本与全部文档。
- **`/api-docs` 响应区重做：说明卡片与响应体不再共用类名**：`index.css` 里 `.apidoc-response` 被定义两次（浅色说明卡片 + 深色实际响应体），后定义覆盖前者，于是 200 / 400 / 422 / 501 四块说明卡片全被套上深黑代码块皮肤，还继承了 `max-height: 320px` 与内部滚动条。现按语义拆成 `.apidoc-response-item`（浅底卡片 + 左侧 2xx 绿 / 4xx 琥珀 / 5xx 红色条）与 `.apidoc-response-body`（深色 `<pre>`，只用于「发送请求」后的真实结果），说明卡片不再有等宽字体、高度上限与内滚动。响应字段改用定义列表两列网格（字段名与说明各自成列，窄屏 <520px 回落单列）；400 / 501 等共用同一错误体的状态码只在响应区顶部渲染一次「通用错误响应字段」，卡片内改为指向它；2xx 默认展开、4xx / 5xx 默认折叠并显示字段数，标题右侧提供「展开全部 / 收起全部」。状态码改为带底色 pill（ok / warn / bad 三态），状态描述升到 12.5px 主文本色，media type 做成 chip，「重置」「复制 curl」退成描边按钮，蓝色实心只留给「发送请求」。`ApiDocsPanel.test.tsx` 补 5 条断言：类名不混用、`pre.apidoc-response-body` 只在实际调用后出现、共用错误体只渲染一次（422 独立）、4xx/5xx 默认折叠且可一键展开、`index.css` 不再存在裸 `.apidoc-response` 定义。
- **图谱整体信息移到右侧栏，未选中时显示「图谱概览」**：三元组统计（原始 / 物化后 / 推理新增）、图例与同步提示不再横铺在画布上方，改为占用原「检视器」所在的右列；选中节点或边时同一列切换为检视器，取消选中即回到概览。图谱上方原先的统计条与图例行整体移除，画布净增约 100px 高度；画布工具栏同时收进「原始断言 / 物化后（并集）/ 仅差异」模式切换，搜索与缩放仍在同一行，面板内边距 14→10px、右栏基准宽度 300→280px，进一步把空间让给图谱。新增 `GraphOverview` / `GraphSidePanel` / `ViewModeToggle`，删除已被拆分的 `MaterializedPanel`。
- **图谱面板去掉重复标题、新增「重新布局」**：顶部「本体图谱 · 文件名」与工作区面板自带的「图谱」标题重复，直接移除，把纵向空间让给画布（本体文件名仍可在「OWL 源码」中查看）。画布工具栏在放大 / 缩小 / 适应画布之外增加「重新布局」，按首次布局同一组 fCoSE 参数重排整图并自适应视口；自动布局仍只在首帧执行，不会因数据变化打断阅读。
- **`build_proof` 补 `owl:inverseOf`（prp-inv）分支**：此前只实现 R1 属性链 / R3 传递 / R4 类归属，`required_by` 这类由逆属性推出的边（基线 6 条）点开无依据。现两个方向都查（`objects(p, inverseOf) ∪ subjects(inverseOf, p)`）——只查一个方向在双向声明的本体（agent_task 默认核心恰好双向声明）上能跑通，换单向声明就静默失效；前提判定用原始断言图 `engine.raw`，保证「前提是断言」。基线 22 条推理边的依据覆盖率 14/22 → 20/22，剩下 2 条领域自定义规则边如实标注、不伪造。单向声明的回归用例在 `tests/test_proof_inverse_of.py`（只查 objects 的实现会直接红）。MCP 的 `explain_proof` 同步受益。（#55）
- **工作台推理边点开可查依据，并新增状态化推理提示横幅**：检视器对推理新增边（materialized / diff 视图）异步请求 `/api/ontology/proof`，四态渲染——有前提时给前提链（每跳标「断言 / 推理」+ 公理类型）；领域自定义规则如实说明「无法给出公理级依据」；`unproven` 时暴露「图中不存在该结论」；查询失败保留原有推理提示。竞态用 effect cleanup 防护，快速点两条边不会串结果。横幅按视图出三档口语化文案：数字全部从数据计算（换领域自动变，不写常量）、解释「545 条新增三元组 vs 图上 22 条连线」的口径差、generic 模式不出现领域能力字样；关闭标记入 `sessionStorage`（本次会话不再打扰、新开会话重新给出，不用 localStorage 永久关闭），关闭后图谱工具栏的视图切换器旁出现「?」恢复按钮——一个全局开关，关了也能回得来。（#55）
- **在线编辑标签页改为「分类导航 + 单一工作区」（#89）**：四栏平铺在常见宽度下每栏不足 300px，中文名、英文短名与 `domain → range` 三项同时被裁；折行后固定高度又被按行数均分（2×2 时每栏只剩一半），49 条实例挤在窄栏里且没有查找手段。现改为左侧 180px 分类导航（带计数、`role="tablist"`）+ 单一工作区：卡片主行只放中文名（14px、不截断、最多两行、`title` 全量），次行放短名与 `domain → range`；每类都有搜索与「全部展开/折叠」，新增按钮吸底；65 个常驻红字「删」收进「⋯」菜单（`summary` 可聚焦，删除按钮带 `aria-label`）；工具条按「编辑 / 保存 / 关闭」分组换行。高度改由面板纵向 flex 分配，工作区是唯一滚动容器；断点用 `@container` 挂在编辑面板自身宽度（≥720px 竖排导航 / 480–720px 顶部横向 tab / <480px 表单单列），不再用视口媒体查询误判编辑区宽度。切换分类不会重置撤销栈、dirty 标记与展开状态。同时移除编辑器内部重复且绕过未保存确认的「关闭」按钮（关闭职责归面板头的 `✕`），并移除工具条标题（当前领域已在页面顶部显示）。类层次节点标题字号统一为 13px，不再继承 body 的 16px 而显得放大。

### Removed

- **删除孤儿静态页 `frontend/index.html`（#101）**：该文件 0 引用、API 不托管（`/` 只返回 `frontend/app/dist` 的构建产物），且把图谱布局写死成 Agent/Task/Capability 三列，新增的 Tool / Constraint 个体与相关边会被静默丢弃；留着只会安静过期。`docs/manual/03` 补「没有 Node 环境怎么看图」的替代路径（`GET /api/domains/current/ontology` 或 `scripts/query.py ontology`）。

- **删除「可视化编辑」独立页与其组件（#91）**：`Designer.tsx` / `DesignerList.tsx` / `DesignerDetail.tsx` / `designerConstants.ts` 及 `.designer-*` 样式移除，右侧工作区收敛为单一「在线编辑」Tab；编辑能力以 `ElementEditor` 的形式融入图谱右侧 panel。

- **工作台移除误导性的「源码编辑」通道，OWL 源码弹窗收敛为只读（#87）**：页头「OWL 源码」「源码编辑」原本只是同一个 `SourceView` 弹窗的两种 mode，而编辑态的「保存并回读校验」只在前端 `parseRDF(draft)` 后更新 store，从不调用写盘 API——保存后图谱与「导出①」变了，推理引擎 / 物化三视图 / SPARQL / MCP 仍是旧本体，刷新即丢失。现页头只留「OWL 源码」，弹窗只读（语法高亮 + 下载原始文件），工作台唯一的本体写入通道收敛为右侧「在线编辑本体定义」（`POST /api/ontology/save` 写盘 + 重建引擎 + 重推理）；「下载原始文件」因此也不再可能下到草稿。同时把 `SourceView` / `ImportModal` / `ExportDialog` 的按钮对齐到既有 `.btn` 体系（此前 `className="secondary"` 是没有对应 CSS 的幽灵类名），主次可辨并具备 hover / focus / disabled 态；README、用户手册与工作台内说明统一为只读口径。后端端点、`parseRDF` 与 store action 均未改动。

### Fixed

- **`guide.json` 十道约束类示例题恢复页内可跑（#109）**：题库里 `query_sparql` / `property_values` / `types_of` / `individuals` 四个名字既不在领域 `CAPABILITIES`、也没有端点，T2-05/06/07/11/12/13/16/17/18/19 全部显示「不提供页内试跑」——而它们恰好覆盖 R3 传递依赖、R4 合规约束、R5 人工介入、R6 双人复核。现由框架登记 `GUIDE_GENERIC_ENDPOINTS`（能力名 → 通用只读端点），`_guide_examples` 据此把题判为可试跑并补上 `endpoint`：`query_sparql → POST /api/query`、`individuals → POST /api/individuals`、`types_of → POST /api/types`、`property_values → POST /api/property`（字段形状与 `api/schemas.py` 对齐，`property_name` 改为 `property`）。前端按 `example.endpoint` 派发请求、curl 预览显示真实路径与请求体；只有参数值确实是本体个体时才给下拉，SPARQL / 类名这类参数按原值静态透传。写操作（T2-08/09 的 `assign`）保持不可试跑。新增契约测试：题库能力名必须属于 `CAPABILITIES` 或通用端点集合，且每道 safe 题按自己的 endpoint + params 实发一次必须 200。

- **在线编辑保存不再损坏本体：无损往返 + 写盘前备份 + 失败从备份恢复（#108）**：`model_to_rdf` 原先是「空图重建」——只按编辑模型模具往里灌，模具装不下的东西全部消失。实测对 `examples/agent_task/agent_task_ontology.owl` 什么都不改直接保存：断言 393 → 332、物化 1156 → 896、`owl:disjointWith` 8 → 0、`owl:inverseOf` 2 → 0（`required_by` 的 8 条推理边随之全灭）、定义类与本体头消失、19 条属性注释归零、133 条显式 `xsd:string` 字面量被降级成裸字面量。现改为**以当前断言图为底图，只覆盖编辑模型建模到的部分**（类 / 对象属性 / 数据属性 / 个体自身的声明与断言）：未建模的公理、属性注释、本体头、字面量 datatype、匿名限制表达式与 `owl:Thing` 约束原样保留；同值字面量连同 datatype 一起保留，只有值确实变了的才替换；表单里删掉的实体会从底图移除（删除不会在保存后复活）。另修两处连带问题：`save(overwrite)` 写盘前把目标文件复制到 `backups/<timestamp>/`（保留最近 10 份，不碰 `backups/domains`），重建失败时从备份恢复原文件，不再 `unlink()` 删掉唯一副本；落盘改为同目录临时文件 + `os.replace`，写一半崩了不会留下半个本体。覆盖确认框文案同步：不再声称「整份替换 / 复杂规则可能不保留 / 没有自动备份」。新增往返测试（agent_task 逐条断言 + 一个非 `agent_task` 的最小本体）与备份 / 恢复 / 保留份数测试。

- **示例与文档字面量卫生收尾**：`examples/onto_playground/` 的命名空间由 `http://example.org/onto_playground#` 统一为 `http://ontology.localhost/onto_playground#`（本体、适配器 `NS_BASE`、SHACL 形状与前端测试夹具同步），说明文字不再引用历史项目名；README / `examples/README.md` 与 `tests/test_sdk.py` 的 `FakeEngine(ns=...)` 示例改为与 `DEFAULT_NS` 一致的 `http://ontology.localhost/agent-task#`；README 首屏截图重拍，页头只显示「本体图谱工作台 / OWL 2 RL 推理 API」。

- **SDK 顶层补转发 `query_handlers`，`__all__` 不再自相矛盾（#74）**：`packages/ontology-plugin-sdk/src/ontology_plugin_sdk/__init__.py` 的 `__all__` 承诺了 `query_handlers`，但 `from .protocol import (...)` 块漏转发（只导了兄弟 `apply_handlers` / `conflicting_handlers`）——按承诺写 `from ontology_plugin_sdk import query_handlers` 或 `import *` 直接 ImportError（`protocol.query_handlers` 本身存在）。一行补转发 + 防回归测试（`__all__` 里每个名字都能顶层 getattr）。项目内代码全走 `ontology_plugin_sdk.protocol` 直导，服务与测试不受影响——这是公共 API 自洽性修复。

- **`ComplianceTask` 可推导（#61）**：defined class `ComplianceTask ≡ Task ⊓ ∃requires_constraint.ComplianceRequirement` 用 `someValuesFrom`，要求存在「属于该类的个体」，而 `ComplianceRequirement` 此前在整个图里没有任何实例（`t_compliance_dev` 指向的是类本身）——`types_of('t_compliance_dev')` 只有 `SimpleTask/Task`，等价类永远是死分支。#64 实例化约束后（`creq_default a ComplianceRequirement`，任务指向它），owlrl 按等价类规则正常推出 `ComplianceTask`，与同一文件里靠 `hasValue` 存活的 `CertifiedAgent` 对称。未采用放宽 `someValuesFrom #ComplianceRequirement` 为 `#Constraint` 的替代方案（那会把「合规任务」退化成「任何带约束的任务」，是改弱断言迁就数据）。CQ 题库补 T2-13 锚定该结论（修复前必红，12 → 13 题）；`test_reasoning` 的旧口径注释（「owlrl 不做 existential 等价类分类」）一并修正。

- **复合任务风险判定改看「自身或任一子孙」，高风险链不再因父任务漏填而静默消失（#63）**：R5/R6 都以 `risk_level ≥ 4` 为触发条件，而复合任务的风险语义上就是「子任务的最大值」——靠人工把父任务填对是迟早出事的约定，父任务填成 3（或漏填），整条高风险链静默消失且无任何提示。采用方案 B（改判定口径、不写图）：R5 的风险判定改为「自身 ∨ `composed_of+` 子孙 ≥ 4」，方案 A（合成规则写 `has_risk_level`）因该属性是 FunctionalProperty 会推出不一致而否决；判定口径分工不变——R5 管复合链（含风险来自子任务的父任务）无人能整体接，R6 管单片自身风险，同一任务不会两头都抓。顺带在 R5 的 WHERE 里显式声明 `?this rdf:type demo:Task`，不再依赖 `sh:targetClass` 兜底（规则文件被复制走也不会误伤）。现有数据产出集合不变，12 道 CQ 全过。

- **业务类之间补 `owl:disjointWith`，G2 一致性闸对本包真正有东西可拦（#66）**：断言图里 `owl:disjointWith` 此前为 0 条（物化图里的 3 条全是 owlrl 给 XSD 内建类型补的，与业务无关），把智能体误标成任务、让 SimpleTask 与 ComplexTask 同时成立，G2 一句不报。现补 5 对互斥：`Task ⊥ Agent`、`Task ⊥ Capability`、`Agent ⊥ Capability`、`SimpleTask ⊥ ComplexTask`、`DevAgent ⊥ TestAgent`；现有数据零冲突，好数据照常过闸。配套增强 `pipeline_gate` G2：OWL 2 RL 规则集没有个体级 disjoint 推理（owlrl 不会为此推出 `rdf:type owl:Nothing`），只查类级的话 ABox 互斥冲突永远全绿——新增结构直查「同一主体同时落在互斥对两边」（类型经物化含子类展开），违规个体在错误信息中被点名；`docs/MODELING_GATES.md` 同步规格。

- **R5/R6 派生谓词补进词汇表声明（#62）**：`needs_manual_review`（需人工介入）与 `needs_second_review`（需双人复核）此前只存在于规则产出与图数据里——`.owl` 里 0 次出现，没有 `rdfs:domain` / `rdfs:range` / label / comment，图谱导出、实体详情、OpenAPI、SHACL 形状与前端状态展示全都无可依赖的定义，消费方只能硬编码字符串去猜。现声明为 `owl:DatatypeProperty`（domain=Task，range=xsd:boolean，中文 label + 生成规则注释）；值仍由规则产出（`true` 字面量），不改动任何规则行为。CQ 锚点表运行时属性 12 → 14。

- **`can_execute` 对多能力任务改按 AND 全覆盖判定（#59）**：R1 曾由 `.owl` 的 `owl:propertyChainAxiom`（`has_capability ◦ required_by ⊑ can_execute`）推出，属性链是逐条独立蕴含——任务要求「编码 + 部署」时，只具备其中一项的 Agent 同样被判可执行。现有 8 个任务每个只挂 1 条能力，错误在旧数据上不可见，任何人照模板加多能力任务就会中招。现属性链公理从 `.owl` 移除（单一来源），R1 落规则层 `rules/R1_capability_coverage.ttl`（要求的集合 ⊆ 具备的集合，与 R2 同一机制），按文件名排序先于 R2 执行（R2 读它的 `can_execute` 产出）；`_rule_for` 归属改为按判定语义反推（断言边/能力全覆盖 → R1，其余 → R2）。配套两件框架事：① 引擎支持规则重放——宿主向 `engine.set_rule_paths()` 登记清单后 `reparse()` 在物化后按同一清单重放（领域适配器构造时登记本包 `rules/*.ttl`），否则实时 `classify` 新建任务推不出 `can_execute`、删除个体后规则派生边也回不来；② G3 冒烟断言集把 `can_execute ≥ 1` 换成 `required_by ≥ 1`（G3 只跑 owlrl 物化不含规则，规则层产出由 CQ 回归守护）。`derivation.json` 的 rule_r1 模板、docs/guide 0/2/3/5/6/7/8 与 README 的 R1 描述同步新口径。探针回归：编码+部署无人可执行（修复前 dev/junior/deploy 三个全 true）、编码+审查仅 dev_agent、单能力任务与 12 道 CQ 不变。

- **`classes()` 不再把 OWL 内建类混进业务类树（#71）**：owlrl 物化会推出「owl:Nothing ⊑ 每个类」（空集语义成立）与「owl:Thing ⊑ owl:Thing」（自指），`classes()` 取「第一个具名父类」时前者让 `Nothing.parent` 变成图里碰巧第一个被迭代到的类——rdflib 内存图迭代顺序受进程哈希种子影响，同一文件连跑三次 parent 各不相同（DevAgent / CICD / DeployAgent），后者让 Thing 自指、自环过滤后从树里消失。现在 `Nothing` 整体排除，`Thing` 保留为类树根节点且 `parent=None`（Agent/Task 等的 asserted 父类都是它，前端树根照常成立）；`/api/classes` 返回 27 → 26（25 业务类 + Thing）。新增跨 10 个 PYTHONHASHSEED 子进程的一致性断言（此类漂移同进程内复现不了，必须换哈希种子才抓得住）。
- **`direct_*` 快照改读断言图，图谱不再把推理闭包标成断言边**：`examples/agent_task/adapter.py` 的 `direct_depends` / `direct_composed` / `direct_has_cap` / `direct_req_cap` 此前读 `engine.g`（owlrl 物化后已含传递闭包，"排除推理闭包"从未发生），于是 `graph_export` 把 10 条 `depends_on` 全部标成 `inferred: false`（其中 6 条是推出来的）。现统一改读 `engine.raw`：`depends_on` 恰 4 条断言边且全部 `inferred: false`；`can_execute` 的 `inferred` 改为 `(s, p, o) not in raw`（不再依赖已删除的 `r2_asserted`）。
- **发布包补齐示例的 `.owl` 与 SHACL 形状**：`pyproject.toml` 的 `[tool.setuptools.package-data]` 此前只为 `examples` 登记了 `*.json` / `*.md`，构建出的 wheel / sdist 里没有 `*.owl`、`shapes/*.ttl`、`rules/*.ttl`——照 README 装出来的示例领域会缺本体。现补 `*/*.owl` 与 `*/*/*.ttl`，新增的 `examples/onto_playground/` 也能随版本完整发布。
- **`/api/ontology/export?format=n3` 返回 `text/n3`**：此前 N3 被归到 `application/rdf+xml`，文件后缀也写成 `.rdf`，按规范生成客户端的调用方会拿 XML 解析器去读 N3。现按格式如实映射 media type 与文件后缀（turtle → `.ttl` / rdfxml → `.rdf` / n3 → `.n3`），响应正文不变；OpenAPI 同步声明三种 media type。

## [0.7.1] - 2026-11-06

### Added

- **MCP 新增 `validate_cqs_declared` 工具（CQ `focus` 模式声明锚点）**：与旧 `validate_cqs` 并存，接受 `guide_cq_generation(focus=...)` 产出的 `{cq, expected_type, anchor_terms}` 数组，采信题内显式声明的锚点术语；不传声明时按普通质检处理。声明项受四重约束（必须真实出现在本题题干、长度 2–40、非 OWL 元词、不在领域停用词表 `declared_anchor_stopwords`），且本卷声明词表须有 6–8 个不同术语方整批生效——`系统里有什么？` + `anchor_terms: ["系统"]` 仍判 `revise`，不会变成「任意词自报即合法」。**协议只增不改**：`tools/list` 多一个工具，旧 `validate_cqs` 的签名与输入 schema 不变，旧客户端无需重新协商即可继续调用。
- **页头领域包切换器**：工作台页头新增「领域」下拉 + 「重载」按钮，可直接在页面上切换已安装的业务包（`GET /api/domains` 列清单、`POST /api/domains/{name}/activate` 做 L3 原子切换），无需改命令行走 CLI。切换后自动重拉物化数据 / 图谱分组 / 本体源码，图谱标题里的本体文件名同步变更；失败时后端保证旧领域继续服务，前端只提示不回滚。顺带暴露 L2 重载（`POST /api/domains/reload`），改了领域 `adapter.py` 后可在页面上直接生效。切换是**内存态**的（重启服务回默认领域），当前领域不在安装清单时下拉仍显式显示，避免空白。
- **图谱图例点击聚焦**：点击图例「节点」组（类 / 各分组 / 个体）后，命中节点保持原色、其余节点压成浅灰半透明（`node.dim`），再次点击恢复、点其他项即切换；边仅在两端都被淡化时一同淡化（一端在焦点内则保留，仍说明焦点连向何处）。分组筛选按**组名**而非颜色，避免分组数超过调色板长度循环取色时串组。

### Changed

- **工作区改为可折叠双栏，图谱 / 可视化编辑 / 在线编辑不再需要整页下滚**：左侧图谱与右侧编辑区左右并排，各自占满「视口 − 页头」的高度，滚动只发生在面板内部（图谱面板、编辑器的四列、可视化编辑器的列表与校验面板各自独立滚动）。中间的 6px 分隔条可拖拽调宽（夹紧 25%–75%，双击复位 50/50，聚焦后方向键微调），两侧都能一键收成 40px 图标条；**不允许两侧同时收起**——收起一侧会自动展开另一侧，至少保留一个工作区。右侧编辑区改用「可视化编辑 / 在线编辑」两个 Tab 切换，不再纵向堆叠。宽度与折叠状态存在 `localStorage`（`oa.workspace.layout.v1`），刷新后还原；视口 < 1280px 自动回退为标签页布局（同一时刻只显示一个工作区）。折叠与切 Tab 只 `display:none` 不卸载，Cytoscape 实例、编辑器 dirty 状态、撤销/重做与展开卡片都保活；`GraphView` 补 `ResizeObserver` → `cy.resize()`（折叠成 40px 期间跳过，展开后补齐），拖拽 / 折叠 / 切 Tab 后画布尺寸始终与 DOM 容器一致。同时移除页头编辑入口的 `scrollIntoView` 强制滚动，以及 `.graph-wrap` 的 `520px`、`.editor-grid` 的 `calc(100vh - 250px)` 两处硬编码高度。页头不再保留「可视化编辑 / 在线编辑」两个按钮：编辑入口收敛到右侧面板的 Tab 条、40px 图标条与窄屏标签页，避免同一动作出现「开关 vs 切换」两套语义。新增 `components/WorkspaceSplit.tsx`、`styles/workspace-layout.css` 与 `WorkspaceSplit.test.tsx`（折叠互斥、宽度夹紧、持久化读写、拖拽夹紧与双击复位、窄屏回退、关闭回调）。
- **标识属性改用标准 `owl:hasKey`**：可视化编辑器的实例主键从私有注解 `<ont:isIdentifier>` 升级为 OWL 2 标准公理（写在类上、`rdf:parseType="Collection"` 引用数据属性 IRI），保存时单写新格式；解析层**双读**（`owl:hasKey` / 旧 `<ont:isIdentifier>` / `"Identifier property"` 注释），存量文件不改不坏、打开后保存一次即自动升级。多属性 `hasKey`（复合键）是合法构造，编辑器按单键处理只取第一个并返回 warning。不改 `ENTITY_SCHEMA.id_field`（API 契约）；领域加载时只做两者一致性检查，不一致给 warning 不阻断。
- **可视化编辑校验收缩为「可写入性校验」**：取消对派生量 `EntityType.id` / `Relationship.id` 的命名风格强制（camelCase、snake_case 不再报必改），只校验空 id 与 IRI 非法字符；标识属性从「恰一个（0 和 >1 都必改）」改为「0 个不报、>1 个只给复合键建议」。默认本体的校验提示从 57 项（43 项必改）降为 0 必改，面板文案按最严重级别分档，全为建议时显示「校验通过；另有 N 项可优化建议」。文档补齐标识属性与 `owl:hasKey` 的写法、双读单写策略、复合键与唯一性边界。

- **「服务能力」的 REST API 改为 OpenAPI 在线接口文档，并提供独立页面 `/api-docs`**：接口文档不再塞在弹窗里，而是有可收藏、可分享的真实 URL（也支持 `/#/api-docs` 与 `?view=api-docs`），页头新增「API 文档」直达链接；「服务能力」弹窗只保留入口与 MCP 说明。文档读取后端 `GET /openapi.json`（OpenAPI 3.1），按 `openapi_tags` 分组，路由与参数字段随 FastAPI 自动同步。每个端点展开后可填写路径 / 查询 / Header 参数与 JSON 请求体、**在线发送请求**并查看状态码、耗时和响应体，也可一键复制 curl；文件上传端点（`/api/ontology/load`）提供文件选择器。后端 29 个路由补齐 tag 与中文 summary，所有请求模型字段与路径 / 查询 / 文件参数补齐 `description`（文档里的字段说明全部来自 OpenAPI 本身，不再靠前端另写）。针对 Swagger UI 默认停在「Example Value」、字段说明藏在「Schema」标签页的问题，`/openapi.json` 额外为每个请求体生成 `requestBody.description`（字段名 + 类型 + 说明），并把 Swagger UI 的 `defaultModelRendering` 设为 `model`，展开 `/docs` 端点即可直接看到说明；文档类响应统一 `Cache-Control: no-store`，后端补说明后刷新即可生效。`/docs`、`/openapi.json`、`/redoc` 同时加入 Vite 开发代理，直接 `npm run dev` 也能用。新增 `tests/test_openapi.py`（规范可生成、每个操作都有 tag/summary、请求体字段说明可直读、`/api-docs` 可直开、文档响应不缓存）与前端 `src/lib/openapi.test.ts`（分组 / 示例生成 / URL 与 curl 拼装 / 文档页路由识别）守护。

### Removed

- **关闭默认文档端点 `/redoc`**：它是 FastAPI 自动注册的第三个文档入口，项目从未认领——无文档入口、无测试、无前端引用，页面依赖 jsdelivr / Google Fonts 因而在离线环境白屏，且 `redoc@2` 对 OpenAPI 3.1 仅基础支持，本规范含 7 处 `anyOf` / 6 处 `null`，可选字段渲染不可信。三个入口同源 `/openapi.json`，关闭零信息损失，29 个路由与全部字段说明不变。对外文档入口收敛为 `/api-docs`（主推，支持在线调用）与 `/docs`（Swagger UI，保留）。同步移除 no-cache 白名单与 Vite 开发代理中的残留项，并补回归测试防止再次开启。
- **`examples/fault_diag/`（设备故障诊断示例）与其测试**：随仓库分发的异构示例包和 `tests/test_fault_diag.py`（488 行 / 29 个用例）一并移除，`examples/` 只留 `agent_task`（完整业务）与 `_minimal`（零复制验收物）。它当初的职责是**证伪框架抽象**——用一个"不是任务-执行者形状"的领域照出默认实现的缺陷；但这份职责放在 `examples/` 里并不合适：用户会把它当成可抄的模板（它的 `diagnose` 入参还在 `params.asset` 与 `component` 之间摇摆），而回归断言一旦依赖示例包的本体，改断言就得动本体。三处真实缺陷（匿名等价类被当作类、多级类层次被压平、只展开两代）的回归用例**仍然在**，位于 `tests/test_contract.py`，且全部使用合成夹具（`Widget` / `Gadget` / `SubGadget` 加一个匿名 `BNode`），与任何示例包的存亡无关；真实引擎上「创建 → 推理定级」的闭环由 `tests/test_api.py::test_create_entity` 守着（`risk_level=5` 推出 `HighRiskTask`）。`tests/test_sdk.py` 的「领域包拷到仓库外仍可运行」用例改用 `agent_task` 作样本，断言从 `diagnose` 改为 `graph_export` 出类且含 `Agent`。

### Fixed

- **CQ 出题与质检统一锚点事实源，并净化 OWL 元词**：`validate_cqs` 现在接受领域传入的运行时术语集（`schema_map(engine)`），与 `guide_cq_generation` 同源——此前出题看运行时图（27 类 / 15 属性）、质检只看 `cq_prompts.json` 手写表（16 类 / 9 属性），严格遵守出题指令的题会被质检打回（`哪些 IDE 被 GitRepo 使用？` → `revise / 过宽题`），现为 `usable`。同时 `tbox.schema_map` 先排除 OWL/RDF/RDFS/XSD 元命名空间与 `owl:Thing` / `owl:Nothing`（27/15 → 25/12），`Thing` / `Nothing` / `inverseOf` / `propertyChainAxiom` / `sameAs` 不再是合法锚点，过宽题拦截不放宽；最终质检锚点集 = 净化运行时表 ∪ 手写表（38 个短名，`HighRiskTask` 保留）。`guide_tbox_draft` / `validate_tbox_draft` 复用同一过滤口径，L1–L5 判定不变。
- **中文题面在 `schema_anchored` 模式下仍需英文短名锚点**：本次锚点集只含 schema 类/属性的英文短名（不含 `label`），`哪些智能体可以执行「登录模块开发」？` 这类纯中文题仍判 `revise`。支持中文题面需出题 prompt 与质检锚点双侧同时纳入 `label`，并处理「能力 / 任务」这类泛词对过宽拦截的削弱——属独立需求，不在本次范围。
- **图谱不显示类（Class）节点**：`_graph_data` 原先只在实体作为业务对象属性边的端点时才建节点，而类通常只挂 `rdf:type owl:Class` / `rdfs:subClassOf` 这类元谓词边（被过滤），导致类永远无法成为节点，图例承诺的类配色永远落空。改为导出完整断言图时**预建全部类 + 全部具名个体为节点**，并把 `subClassOf`（类层级）与 `rdf:type→类`（实例归类）画成 `kind="structure"` 的结构边；推理增量图（diff）保持原语义不注入结构边，避免整图染绿、淹没「推理新增了什么」。
- 前端：结构边渲染为紫色虚线单独上色（`edge.structure`），图例拆「节点 / 关系」两组，类与个体改用**圆点**节点标记（原先误用横线，看起来像边）——修正「类（Class）对应的是边吗」的误导。

## [0.7.0] - 2026-11-03

### Added

- **智能体开箱技能集 `skills/`（Agent Skills 标准格式，4 技能 + 1 入口索引）**：把「给智能体一个仓库地址，它就能拉取/部署/启动/开发领域包/生成 CQ/调用推理」做成随仓库分发的工作流资产——MCP 工具面已兑现接口层的智能体友好，这批技能补上工作流层（「有接口」≠「知道从 clone 到推理怎么一路走完」）
  - `quickstart`（三通道部署 + 健康断言链 + MCP 握手 curl 配方）/ `domain-dev`（模板选择 + 契约最小集 + L1-L3 热切换语义 + FakeEngine 脱离宿主单测）/ `cq-modeling`（出题指令→起草→质检→TBox→回归五工位，`guide_cq_generation` 给出题指令、题目由宿主智能体起草）/ `reason-query`（MCP/REST/CLI 三通道路由 + SPARQL 边界 + generic 模式自救）；纯 Markdown 零依赖：有技能装载机制的智能体可直接接入，没有的可当文档照做
  - **防漂移三纪律 + CI 四断言**（`tests/test_skills.py`）：单一事实源引用（命令权威在 Makefile/scripts/docs）、「写获取方法不写现值」（工具数以 `tools/list` 实测为准）、坑位互链；CI 断言 frontmatter 完整 / 相对链接无死链 / **引用命令子命令级静态比对**（SKILL.md 中的 make 目标与 CLI 子命令 vs 源码注册表，抓「脚本还在但命令改名了」的真漂移）/ 行数上限
  - 触达接线：README 徽章区下种子行（第一用户 = 通用 shell 智能体）；AGENTS.md 标题后新增「Agent 使用索引」节做使用/贡献视角分流（该节设计为可独立 revert，不影响 skills/ 与技能内容）；CONTRIBUTING 自查清单新增公约——改命令/坑位的 PR 须 grep `skills/` 确认无引用漂移
  - **第五技能 `domain-authoring`（创作侧，与前四个使用侧技能配套）**：从零新建领域包全流程——T1 选域（三判据）→T2 TBox/ABox 设计（量化标准+预写断言）→T3 构建冒烟→T4 推理验证（物化 diff）→T5 接入（三轨验证）→T6 总结回流；核心方法论：四类推理原型 × 三种执行层（.owl 公理 / adapter.py 代码 / rules/*.ttl SHACL 规则）正交选型矩阵、逐规则正/反/边界三例法、「推不出新结论不算建模成功」门禁；四卷宗：领域包契约与测试结构、MCP 出口层六类扩展模式、explain_proof 证明导出实现要点、上游贡献礼仪（token 选型/撞车三查/CHANGELOG 硬要求/PR 跟进）；与 domain-dev 显式分工（装已有包 vs 造新领域）

- 新增 CQ 回归测试集（agent_task 领域包，`cq_tests.json` + `cq_regression` 工具）：把软件工程的「回归测试」纪律搬进本体——CQ + 工具调用 + 期望答案固化成数据文件，改动公理/规则后一键跑出「通过 X/Y + 失败清单（含退化定位 hint）」
  - 三层测试网的运行期回归层：SDK CQ 工位（建模期 `validate_tbox_draft` L1-L5）→ 本工具（改动后即时回归，「牵一发动全身」的恐慌变「带安全带换轮胎」）→ 扰动式评估（破坏期，候补）
  - 判分三档（LLM-free 确定性、可复现）：`set_exact`（集合精确相等，含「空集期望」反例题——无人可执行也是有效期望，防幻觉列举）/ `contains`（业务类别必须齐；推理机内建类型随实现浮动不作硬断言）/ `exact_struct`（已知键精确匹配，值可为 null）
  - 失败项附期望 vs 实际对照 + 按 `rule` 生成的退化定位 hint（R1 属性链 / R2 委派 / R3 传递闭包 / R4 合规冲突）；失效检测精准不误伤（删一条推理边 → 仅依赖该边的 CQ 变红、其余保持绿）——回归工具的核心质量指标
  - 首批 12 题平移自评测 Harness T2 隐含关系档（四类推理全覆盖 + 反例/边界），gold 全部由引擎/适配器确定性输出核验（无人工标注）；`cq_tests.json` 同时是 CQ 出题器 `validate_cqs` 的查重对拍对象（**待接入**：当前题库为 dict，`dedup_against_items` 只认 list）
  - 边界：题库为空/缺失 → 「先建题库」诚实提示（不返回 0/0 假成功）；case 工具名非法逐条 error 不拖垮全跑；`cq` 字段与 `guide_tbox_draft` 输入同型（同一问题文本可直喂建模工位）

- 新增模块合并冲突预检 `merge_check`（通用 MCP 工具，`reasoner/merge_check.py`）：两个本体（团队词表 / 领域包）合并前的「冲突扫描仪」，**只体检、不合并**（处置决策是人的语义判断）
  - 三类扫描：①同 URI 异定义（`subClassOf`/`domain`/`range` 签名差异，conflict 级——最危险的静默串数据）；②名称冲突（同 `rdfs:label` 或同短名但 IRI 不同——同名不同义，warning 级需人工确认）；③公理矛盾（incoming `X ⊑ B`、current `X ⊑ A` 且 `A disjointWith B`，含对称）
  - 每条冲突附 current vs incoming 双侧事实对照 + 处置建议（`rename`/`align`/`skip`）——「两个团队当面对齐一次就够」的会议材料直接可打
  - 与 owlrl 物化的分工（互补层）：物化只暴露逻辑不相容，暴露不了「同名不同义」（语义错位非逻辑矛盾）——三类扫描是物化覆盖不了的合并方向检查
  - 边界：纯新增实体归 info 不算冲突；同绝对 IRI 不同前缀写法归一化为同一实体；零交集 `overlap=0` 零冲突诚实报告；RDF 语法错 fail-fast 返回 error（含解析位置）；只读扫描（不写图、不改任何状态）

- **SHACL 业务规则执行 `reasoner/rules.py` + MCP `run_rules` / `list_rules` 工具**：业务规则用 SHACL 规则书写（W3C 标准规则语言，`rules/*.ttl` 随领域包分发、与 shapes/ 同栈），薄包装 pyshacl `shacl_rules()` 执行，不自造规则格式——SHACL 1.2 家族十月密集推进标准化（Inference Rules 工作草案 2026-10-28），自造格式等于逆着标准另起炉灶；规则与校验同语言、改文件即改业务口径无需发版。执行按文件独立跑 + 前后图差集**按文件归因**（文件间按名排序执行，如实文档化）；规则连锁迭代上限可配（默认 10，pyshacl 内置 100 轮硬编码且超限抛异常不可用，故本层自带轮次循环），触上限 `exceeded_iterations=true` 停止并说明（不静默截断）；`dry_run` 在图副本上预览产出、引擎原图不动；坏规则文件快速失败指明文件、其余文件照常执行。第一版仅支持 sh:SPARQLRule（三元组规则为后续工作）。示例规则两则（`examples/agent_task/rules/`）：R5 高风险复合任务无人可整体执行 → 需人工介入；R6 高风险单片任务 → 强制双人复核（两规则命中集不相交，演示按文件归因）。与 `validate_shapes` 分工：校验管「数据合不合格」，规则管「推出新结论」

- 新增查询两段式超时（`reasoner/engine.py` + MCP / API 接线，~100 行内）：坏查询「限时一条明确报错、不挂死整机」——此前一条算不完的查询会拖住与 API / MCP / AI 助手同进程的整机
  - 两段式语义（对齐 Jena ARQ `queryTimeout` 官方形态，如 `"500,10000"`：首批结果 500ms 内就绪、整体 10s 封顶）：`kind=first`（首批结果就绪时限，非流式近似——观测整批物化是否就绪）/ `kind=total`（整体完成时限，**硬上限**：即使 `first` 配得更宽也绝不越过 `total`）
  - 默认关闭（环境变量 `ONTOLOGY_SPARQL_FIRST_RESULT_TIMEOUT_MS` / `ONTOLOGY_SPARQL_TOTAL_TIMEOUT_MS`，未设/非正数 = 不启用）：两段均未启用时直通原执行路径，零线程开销、逐字节兼容；`query_sparql` 亦可显式传 `first_ms` / `total_ms`
  - 结构化错误而非挂住：MCP `query_sparql` / `run_predefined_query` 返回 `{error: query_timeout, kind, limit_ms, hint}`；API `/api/query` 返回 408 与结构化详情；单次超时仅放弃该查询，后续查询与服务不受影响
  - 局限如实声明：Python 线程不可强杀（超时后后台线程跑完自然结束，单机规模无害）；彻底隔离的子进程方案为后续独立改造——不塞本 PR
  - 实现方式：rdflib 无超时参数——起后台线程跑查询、主线程按两段时限放弃结果

### Changed

- **示例本体默认 IRI 域名中性化**：`http://demo.example.org/agent-task-ontology#` → `http://ontology.localhost/agent-task#`（`.localhost` 为 RFC 6761 保留域，全仓库 30 文件 / 114 行一次替换）。`resolve_ns` 推导链与行为不变；示例本体实体 IRI 随之变化——已安装的运行态领域需 `ontologyctl domain install --from ./examples/agent_task --force` 重装跟进；历史保存的本体文件（`data/uploads/`）按各自文件内 `xml:base` 推导，功能不受影响
- **依赖分级**：运行时依赖收敛——`pytest` 移出 `requirements.txt` 与 pyproject `dependencies`（容器镜像/全量安装不再把测试链带进运行环境），开发环境按 `pip install -r requirements.txt "pytest>=8.0"` 或 `pip install -e ".[test]"` 安装；pyproject 补齐此前遗漏的 `pyshacl`，新增 `[test]` / `[docs]` 可选档

### Fixed

- **启动可用性（#34/#35）**：`make setup/run/mcp`、`scripts/start.sh`、Dockerfile 统一通过 `ontologyctl domain ensure` 准备运行态领域；新增 CI `smoke`（装领域 → import → 起服务 → `/api/health`）与 `docker`（构建 + 容器健康检查）两个 job，避免“单测全绿但服务起不来”
- **Docker 构建**：`packages/ontology-plugin-sdk` 必须先于 `pip install -r requirements.txt` 拷入镜像（editable 依赖），并在镜像内安装默认领域；`.dockerignore` 排除构建机运行态领域与本地 `config/domain.json`
- **默认领域（#36）**：首次 `domain install` 自动写入 `config/domain.json`；`domain ensure` 在“多领域无默认 / 默认领域已被删”时给出明确修复命令，不再由服务进程抛出误导性的“请安装领域包”
- **MCP 启动（#37 及未登记问题）**：移除 `agent_task/mcp.py` 的重复 `@server.tool`；注册期对重复工具名直接失败；`mcp.py` 按文档恢复为可选文件，缺失时仅注册通用工具；MCP 本体路径统一按领域包解析（修复 `fault_diag` 相对 `ONTO_FILE` 按 CWD 查找）
- **文档与日志（#38）**：README/CONTRIBUTING/指南测试数同步为 411；README 增加 `docs/manual/` 入口；配置回退提示从 `warning` 降为只提示一次的 `info`；`diagnose` 公开参数统一为 `component` 并保留 `asset` / `task` 别名

## [0.6.0] - 2026-10-30

本轮为「领域包插件化」批次：领域包从"随仓库入库的运行态"改为"可安装的插件"，加载位置与默认领域由配置决定，为后续热加载与多领域铺路。

### Added

- **运行态配置层 `config/`**：`domain.example.json` 随仓库分发（模板），本地 `domain.json` 入 `.gitignore`；优先级 CLI > 环境变量（`ONTOLOGY_DOMAINS_ROOT` / `ONTOLOGY_DOMAIN`）> 配置文件 > 模板回退 > 内置默认，字段级合并，逐字段记录来源便于排查
- **`ontologyctl domain install --from <路径>`**：把任意路径的领域包装进运行态 root；先复制到 `.staging` 校验（契约符号、`ONTO_FILE` 必须解析在包内）再落盘，`--force` 覆盖前备份到 `backups/`，并写 `root/.installed/<name>.json`（来源 / 时间 / 内容哈希）
- **领域适配器契约 `reasoner/protocol.py`**：把出口层长期鸭子调用的 7 个方法显式声明为 `AdapterProtocol`，`/api/health` 返回 `contract` 字段，缺少方法时对应端点返回 501 并附缺失清单（原为运行期 500）
- **契约强制校验（P1-1）**：`load_domain` 加载即校验，缺方法直接 `DomainContractError`；豁免只有一条——用 `CAPABILITIES` 显式声明"我提供哪些"。三态语义：未声明 = 要求全量；声明 = 清单内必须实现；`()` = 合法的零能力领域。`AdapterBase` 提供 `explain` / `graph_export` 默认实现
- **`reasoner/abox.py`（P1-2）**：ABox 事务（删除 / 撤回 / 批量导入 / 增量落盘 / 变更记录）从领域适配器上移到框架；业务判断（哪些谓词算引用）由领域以 `reference_predicates` 注入
- **`reasoner/cq/`（P1-3）**：CQ 出题、质检与 TBox 草稿 L1-L5 校验上移为通用工位；框架自带领域中立 `default_prompts.json`，领域 `cq_prompts.json` 与其深合并（只写差异即可）
- **`reasoner/plugin.py`（P1-4）**：`PluginContext` 门面——引擎 / 包目录 / 配置 / 原语 / ABox 工厂 / 日志一次性交付。加载器优先 `create_adapter_ctx(ctx)`，退回旧的 `create_adapter(engine, config)`
- **`examples/_minimal/`（P1-5）**：零复制验收物——1 个 owl + 4 行 config + 一个只继承不实现的适配器，证明新领域不必复制 `agent_task` 任何一行
- **`examples/fault_diag/`（第二个异构领域）**：设备故障诊断——类层次 `Asset → Equipment/Component`、主要边是 `impliesFault` 因果链、业务操作是 `diagnose`（现象 → 故障 → 处置）、故障等级由 `owl:hasValue` 推出的 `CriticalFault` 类型决定。它与 `agent_task` 在四个维度上刻意异构，用来**证伪框架的通用性假设**：不实现任务编排四件套（`capability_match` / `orchestrate` / `assign` / `classify`），并声明一个框架 `REQUIRED_METHODS` 里没有的自定义能力 `diagnose`
- **领域热切换（P2）：`domains/manager.py` + 三个端点**——`GET /api/domains`（已安装领域 + 当前）、`POST /api/domains/reload`（L2 同包重载：重读领域代码）、`POST /api/domains/{name}/activate`（L3 跨包切换）。切换一律**先构造后替换**：构造失败旧领域继续服务并返回 400，不会停在半个领域上；成功后同步 `reasoner.engine` 单例，避免"领域换了但通用查询还查旧图"
- **`scripts/query.py --domain <name>`**：CLI 不再硬编码 `agent_task`，领域与本体路径由运行态配置解析（与 API / MCP 同一套判据）
- **`ontologyctl domain list / uninstall / use`（P3-3）**：`list [--scan DIR]` 列出已安装领域并标注候选目录里哪些未装/已过期（内容哈希比对，只读）；`uninstall` 先整体移入 `backups/domains/` 再移除记录，默认拒绝卸载当前默认领域；`use` 把默认领域写进 `config/domain.json`（配置文件而非内存——API / MCP / CLI 三个进程都要读它）
- **`domains` 加载器支持任意路径**：`spec_from_file_location` + `submodule_search_locations` 构造合法包，包内相对导入保持有效；同路径复用避免类身份分裂，`reload=True` 整包重建且失败回滚
- **`packages/ontology-plugin-sdk/`（P4，workspace 包，不发布 PyPI）**：把领域包需要的一切从宿主搬出来——`protocol`（`AdapterProtocol` / `AdapterBase` / 契约三态判据）、`semantic`（`config.json` / `derivation.json` 加载）、`derivation`（`expand` / `render_step` / `resolve`）、`abox`（`AboxStore` 事务仓库）、`context`（`PluginContext`）、`engine`（`local` / `resolve_ns` / `EngineProtocol`）、`fakes`（`FakeEngine`，让领域包能脱离宿主单测）、`cq`（CQ 出题 / 质检 / TBox 草稿校验，见下方 Added）。硬依赖只有 `rdflib` 与 `owlrl` 两个本体基础设施：框架关心的东西（引擎实例、FastAPI、MCP、被分析的仓库路径）一件都没进去
- **`PLUGIN_API` 版本声明与加载期校验**：领域包用 `PLUGIN_API = "1"` 声明按哪一版插件 API 编写，`load_domain` 比对主版本，不匹配直接 `DomainContractError`。意义不是"证明我兼容"，而是让版本冲突在**加载时**暴露，而不是在某个请求进来时变成 `AttributeError`
- **领域自有能力的 HTTP 出口 `CAPABILITY_HANDLERS`**：适配器可声明 `{"能力名": 处理器}`，处理器签名 `(adapter, request) -> dict`，运行时并入 `/api/reason` 的路由表——框架没预见的业务操作（如 `diagnose`）终于能从 REST 触达，而不必为每个新领域改框架代码。领域处理器不得覆盖框架内置键（同名以内置为准：内置键的语义属于契约，被悄悄换掉会让按契约调用的集成方拿到形状不符的返回）；处理器抛 `ValueError` 转 400，领域包不必为状态码 import FastAPI。`/api/health` 的 `contract` 增加 `reason_kinds`（当前可触达类型）与 `dangling`（声明了却没有落点）
- **"声明即承诺"覆盖自定义能力**：`dangling_capabilities()` + 加载期校验——`CAPABILITIES` 里每个名字必须有落点（契约方法 / `CAPABILITY_HANDLERS` 处理器 / 适配器同名方法）；只经 MCP 暴露的能力属于最后一种，照常放行。此前笔误型声明（`diagnoze`）会被静默接受：能力表里多一个谁都不认识的名字，端点既不报错也不开门
- **`ReasonRequest.params`**：领域自定义参数的自由字典；`type` 由 `Literal` 枚举改为字符串——枚举会在进程启动那一刻把类型列表冻结成某个领域的形状，而领域是运行时可换的
- **实体形状由领域自声明（`ENTITY_SCHEMA`）+ 通用创建端点**：领域声明字段清单（`class` / `id_field` / `label_field` / 每项的 `kind`（`literal`/`node`）、`type`（str/int/float/bool）、`many`、`required`），框架据此校验 payload、建个体、写断言、触发推理。`GET /api/entities/schema` 暴露形状，`POST /api/entities` 创建；`/api/health` 的 `contract` 附一句摘要。校验分两层：**加载期**拒掉写错的 schema（字段无名 / 重名 / kind 拼错 / `id_field` 指向不存在的字段），**请求期**拒掉未知字段（拼错字段名能被当成"生效了"是最难查的一类问题）、缺必填、类型不符、悬空引用（指向不存在的个体），一律 400
- **`fault_diag` 借通用创建验证推理闭环**：补录 `severity=4` 的故障模式时，`CriticalFault` 由本体里的 `owl:hasValue` 定义推出——框架只按 schema 写三元组，定级全程没有领域代码参与
- **图谱分组由领域声明（`graph_groups`）+ `GET /api/ontology/graph-groups`**：分组（组名 → 类键）从"只在导出里拼字符串"变成一份可被查询的声明，成员按 `rdfs:subClassOf` 收全子类个体，顺序即声明顺序。SDK 新增 `graph_group_members()` 作为**唯一来源**：默认 `graph_export` 与端点都读它，前端据此给节点上色并渲染图例。未声明分组时返回空数组（前端回落到按 类/个体 两色），不是 400——分组是可选的展示约定，没有它的领域照样画图
- **`ontology_plugin_sdk/cq/`（P4 收尾）**：CQ 工位从宿主 `reasoner/cq/` 搬进 SDK，领域包的 import 面至此**不含任何** `reasoner.*`。这个例外当初被容忍的理由（"CQ 是建模期工具，塞进 SDK 会把最小契约稀释成工具箱"）本身成立，但结论下错了地方——它假设 CQ 只能塞进 `protocol.py`；给它一个独立子包即可，契约仍是 7 个方法加实体 schema。搬迁顺带照出两件事：① 依赖方向本来就是反的——`reasoner.engine` 里的 `local` 是 `_sdk_local` 的别名、`_resolve_ns` 只是给 SDK 版本补了宿主兜底值，`reasoner.cq` 绕一圈去取本就在 SDK 里的东西；② L2 命名空间推导此前在草稿为空时会返回 `agent_task` 的命名空间（兜底值 `DEFAULT_NS`），对一份空文件报告某个应用的命名空间纯属误导，搬入后 `default_ns=""`，推导不出就是空串。`owlrl` 随之成为 SDK 硬依赖：也可以做成可选依赖 + 缺库时把 L3 降级为 skipped，但那会让 `validate_tbox_draft` 返回一个没跑完校验的 `pass`——会说谎的校验器比没有校验器更糟。与前面五个模块不同，`reasoner/cq/` 这次是**整个删掉**而非留 shim：那五个在宿主代码里仍有 import 点，而 CQ 的消费者只有领域包自己，留一层转发只会让人以为它还在那里
- **工具接线层的宿主白名单清空**：`tests/test_plugin.py` 的 `ALLOWED_TOOL_LAYER_IMPORTS` 从 `{"reasoner.cq"}` 变为 `set()`，保留空变量而非常量删除，是为了让下一个人看到"这里曾经有个口子、现在空了"。它必须一直为空——一旦又能往里加名字，就等于承认还有领域包需要宿主才能跑

### Changed

- **示例领域迁至 `examples/agent_task/`，`domains/` 成为运行态 root 并入 `.gitignore`**（部署需先执行 `domain install`）
- **默认领域不再写死**：`api/main.py` 与 `mcp/mcp_server.py` 均按配置解析默认领域（`--domain` / `--domains-root` 可覆盖），REST API 换领域无需改源码；`reasoner.engine.ONTO_PATH` 改为 import 时按配置解析（包内 `config.json` 的 `onto_file` → 包内唯一 `*.owl` → 历史路径兜底）
- **`mcp/policy.py`、`mcp/tool_guard.py`、`reasoner/pipeline_gate.py` 的领域目录改为按配置解析**，不再硬编码仓库下的 `domains/`
- **SHACL 形状文件定位**：`examples/agent_task/mcp.py` 改为 环境变量 `ONTOLOGY_SHAPES_FILE` → 包内 `SHAPES_FILE` 声明 → 包内 `shapes/*.ttl`（P3 起删除"上溯三级到仓库根"的兜底）
- **`default_graph_export` 三处修复（由 `fault_diag` 照出）**：① 匿名类（`owl:Restriction` 等）不再作为类出现——`owl:equivalentClass` 在 RL 推理后拆成两条 `subClassOf`，匿名端点会变成 `N<hex>` 这样的"类名"；判据用 `isinstance(x, URIRef)` 而非 `isinstance(x, BNode)`（**rdflib 的 `BNode` 继承自 `str`**，任何"按 str 兜底"的转换都会把它变成 `Literal`，使 BNode 判断恒为假）；② 多级类层次不再被压平——推理闭包里 `subjects(subClassOf, C)` 拿到的是全部后代，直接当子类用会让 `Pump ⊑ Equipment ⊑ Asset` 的 `Pump` 挂到 `Asset` 下；③ 类层次改为递归展开，第三级不再消失（此前只展开"顶层 + 直接子类"两代）。`agent_task` 只有一级类层次且无匿名类，三个洞都没被照出来
- **`/api/health` 的 `reasoner` 描述改由领域声明**：`REASONER_SUMMARY`（`AdapterBase` 默认 `"OWL 2 RL (owlrl)"`）。此前写死 `"OWL 2 RL (owlrl) + 业务规则 R2/R4"`——R2/R4 是 `agent_task` 的规则编号，异构领域的运维探针会报告两条它根本没有的规则
- 后端测试 178 → 236 → 290 → 308 → 322 → 342 → 362 → 370 → 393 → 402 项；`tests/_helpers.py` 统一提供 `domain_module()` / `submodule()`，conftest 不再往 `sys.modules` 塞别名；`isolated_api` 夹具把会写盘的用例（reload / save-overwrite）挪到 tmp 副本，全量跑完运行态 `domains/<name>/` 的内容哈希与本体哈希均不变；未安装领域时（CI 干净检出）自动以临时副本运行，干净检出可直接跑且不写脏 `examples/`
- **能力门禁与契约同源（P2-4）**：`/api/reason` 由 `if/elif` 枚举改为 `REASON_KINDS` 表驱动，支持清单 = 表键 ∩ 领域 `CAPABILITIES`；门禁判据改用 `undeclared_missing`——只声明部分能力的领域调未声明能力返 **400（未声明）** 而非 501（契约破损），501 只留给"声明了却没实现"
- **形状文件随领域包走（P3-1/2）**：`pipeline/shapes/agent_task.ttl` → `examples/agent_task/shapes/agent_task.ttl`；`gates.json` 的 `shapes_file` 改为 `"@domain"` 哨兵，由 G4 按运行态配置从当前领域包解析（包内 `config.json` 的 `shapes_file` → 包内 `shapes/*.ttl`）。删掉 `mcp.py` 里"上溯三级到仓库根"的兜底——那个路径只在领域包恰好位于仓库里时成立，装到别处就静默变成"SHACL 跳过"
- **`/api/health` 不再假设领域形状**：`agents` / `tasks` / `capabilities` 等统计在领域没有对应方法/配置时给 0，而不是 500。此前它写死了 `agent_task` 的字段，切到最小领域即崩
- **领域包的导入面收敛**：只 import `ontology_plugin_sdk`（外加 `rdflib`），不再 import `reasoner.*`；由 `tests/test_plugin.py` 的 ast 扫描断言守住。P4 收尾时把最后一个例外 `reasoner.cq` 也搬进了 SDK，工具接线层的宿主白名单随之清空（见下方 Added），断言从"容忍一个例外"变成"不容忍任何例外"
- **宿主侧五个模块转为 re-export shim（P4）**：`reasoner/protocol.py` / `semantic.py` / `derivation.py` / `abox.py` / `plugin.py` 只剩转发，实现全在 SDK。转发用的是同一对象而非同名副本，因此 isinstance / issubclass 不会因两个模块名而分裂。宿主代码的 import 一行未改
- **缺 SDK 时给可执行的提示**：`reasoner/engine.py` 捕获 `ModuleNotFoundError` 并改写为安装命令（仅当 `exc.name == "ontology_plugin_sdk"`，SDK 自己缺依赖时原样抛出，不替它背锅）。此前拉下分支却没重装依赖的人只会看到一句 `No module named 'ontology_plugin_sdk'`，看不懂该做什么
- `agent_task` 适配器从 1391 行降到 591 行（ABox 205 行、CQ 502 行上移框架后）
- **`classify` 移出契约，`create` 补位**（契约仍是 7 个方法，但少了一个领域的形状）：`classify(name, capabilities, constraints, risk_level)` 把「智能体任务编排」的四个字段写进了框架，异构领域只能落个"声明不提供"。现在契约只要求 `create(payload)`，字段形状来自领域自己的 `ENTITY_SCHEMA`；`classify` 作为 `agent_task` 的领域方法保留（MCP 工具仍叫这个名字，新领域的 schema 可以完全不同）
- **`agent_task` 的图谱列名不再硬编码**：`graph_export` 原先在自己的代码里拼 `"group": "Agent"` / `"Task"`，与 `config.json` 各存一份——配置里加一组个体会被导出静默丢掉，而前端图例读的是配置。现在改为遍历 `graph_group_members(self)`，组集合只有一个来源，附带的展示字段仍由领域按组登记（`_group_row`）；未登记的分组照常出现，只是没有额外字段

### BREAKING CHANGE

- 领域包不再随仓库放在 `domains/` 下直接生效；`git clone` 后需执行
  `python scripts/ontologyctl.py domain install --from ./examples/agent_task`。
- `domains/*/` 已进 `.gitignore`，`persist=true` 产生的 `extensions/*.ttl` 不再随 git 版本化。
- 领域包的 import 路径变了：`from reasoner.plugin import ...` → `from ontology_plugin_sdk import ...`
  （`reasoner.plugin` 等仍是 shim，但已标记为兼容层，新代码不要再写）。已有领域包建议同步
  加一行 `PLUGIN_API = "1"`——不写不会报错，但也就失去了版本冲突的早期预警。
- **`POST /api/classify` 已移除**，改用 `POST /api/entities`：
  `{"payload": {...}, "persist": false}`，payload 的字段由当前领域的 `ENTITY_SCHEMA` 决定，
  先 `GET /api/entities/schema` 看清楚再发。`scripts/query.py` 的 `classify` 子命令保留为
  `create` 的别名，行为等价。

## [0.5.0] - 2026-10-28

本轮为「编辑器工程化」里程碑：可视化编辑器完成列表-详情式重设计，在线编辑器接入统一样式规范并对齐体验，二者共享同一套设计 token。

### Added

- **可视化编辑器重设计（S1–S4）**：从旧三栏布局重构为「工具栏 + 左实体列表(1/3) + 右详情(2/3) + 底部校验面板」的工作区
  - 实体列表：搜索过滤、行点击选中/取消、删除二次确认、`scrollIntoView` 定位
  - 详情面板：按实体类型动态渲染字段表单；标识属性 UI 层互斥并移除多选报错校验
  - 校验面板：错误按严重度（阻断 / 必改 / 建议）分组，点击条目定位到对应实体
  - 提交模型：每次编辑合并进当前断言图，`baselineRef` 快照 + dirty 判定驱动「重置」（放弃未保存改动）
- **项目级样式规范 `docs/STYLE-SPEC.md`**：设计 token（色彩 / 间距 / 圆角 / 字号 / 控件尺寸 / 焦点环 / 动效）作为单一事实源；`.btn`（主/次/危险/文字/危险文字/图标）、`.field`、`.panel`/卡片/分组/徽标/校验分组等组件原语；强制流程「新组件先查 token、优先复用原语、禁止内联写死样式」
- **在线编辑器接入样式规范**：工具栏按钮接入 `.btn` 体系（另存=主色、覆盖=危险红、撤销/重做/重置/关闭=次按钮），类层次树与属性/实例卡片统一为白卡片 + 圆角 + 一致间距
- **在线编辑器卡片默认折叠**：对象属性 / 数据属性 / 实例卡片默认折叠为摘要行（含常驻「删」按钮），列头提供一键「全部展开/折叠」；折叠态以数组下标为键，避免改 id 时卡片意外收起（顺带修复三栏 `key=p.id` 导致输入失焦的既有 bug）

### Fixed

- **可视化编辑器 P0 白屏**：清空实体 ID → `Error: Can not create element with invalid string ID ''` 使整页崩溃；新增空 ID 过滤 + `GraphErrorBoundary`，图渲染失败只降级为面板而非整页白屏
- **可视化编辑器图谱混乱**：根源① `ontologyToGraphData` 整体替换丢失个体与实例级边；根源② 每次 commit 全量 remove + `fcose(randomize:true)` + `fit` 导致重排。改为 `mergeOntologyIntoGraph` 增量合并（类节点以模型为准、保留个体与实例边、仅移除本版删除的关系边）+ 首帧才 `randomize:true` + 新节点落在视口内最空位置
- **在线编辑器布局**：三栏无法垂直滚动、下方内容被裁 → `.editor-grid` 改为确定高度（`height: calc(100vh - 250px)` + `grid-auto-rows: minmax(0,1fr)`），`.col` 才拿到确定高度使 `overflow-y:auto` 生效；「删」按钮需横向滚动才可见 → `input/select` 加 `flex:1 1 0; min-width:0` 允许收缩、删按钮 `flex:0 0 auto` 永不收缩；滚动条不可见 → 移除 `scrollbar-width/color`（Chrome 下会忽略 `::-webkit-scrollbar`），仅保留 webkit 伪元素方案（2px → 12px 常驻可见）。实例列内容 4162px → 789px，对象属性 1843px → 573px

### Changed

- 设计 token 正式沉淀进 `src/styles/index.css` 的 `:root`，`.btn` / `.field` 改为消费 token（值不变、来源集中），可视化编辑与在线编辑共享同一套底层

## [0.4.0] - 2026-10-27

### Fixed

- **#19** `GET /api/ontology/source` 在本体文件缺失时返回 404 + 结构化中文提示（原为裸 500）；前端按失败端点区分文案（health 失败=服务未启动 / materialized、source 失败=本体文件问题），不再误报"后端连接失败"
- **#20** `GET /api/ontology/status` 新增 `mode` 字段（default=默认本体 / generic=通用模式）；导入自定义本体并同步到推理引擎后，首页即时显示「通用模式」徽标与常驻横幅（领域推理不可用、图谱/物化/SPARQL 不受影响、重启服务恢复默认本体）
- **#21** 点击「在线编辑 / 可视化编辑」后视口锚点滚动到编辑区并短暂高亮（1.8s），不再"点完无反应"
- **#22** 可视化编辑器校验错误按严重度分组折叠（阻断 / 必改 / 建议），带引导文案，点击条目可定位到对应实体
- **#23** 图谱画布新增缩放按钮（＋／－／适应画布）、显式启用滚轮缩放与拖拽平移、节点名称搜索（匹配高亮 + 居中聚焦）
- **#24** 服务能力弹窗改为弹窗内滚动容器 + 表格固定表头（sticky），「常用调用示例」折叠为可展开块
- **#25** 导入弹窗提示"导入自定义本体后将进入通用模式"副作用说明
- **#26** 在线编辑类层次改为可折叠列表（默认收起，点击展开编辑表单）+ 类名搜索过滤，避免 25 类全展开的超长表单
- **#27** 明确「在线编辑」（结构化表单）与「源码编辑」（RDF/XML 文本）为同一本体的两种视图、保存以后保存者为准；服务能力弹窗能力边界同步补充

### Added

- 新增 CQ 自动出题器（agent_task 领域包，`cq_prompts.json` 增补 `cq_generation` 段 + `cq_gen.py` 双工具）：补齐「自动出题 → CQ 建模（`guide_tbox_draft`）→ 判卷」三步链的最前端
  - `guide_cq_generation(focus?)`：生成宿主 LLM 出题指令（现有 schema 术语对照、四类题型定义 retrieval/derived/counting/negative 与建议配比 10:10:5:5、措辞规则、输出 JSON 格式）；`focus` 提供全新领域描述时降级 `from_description` 模式（无 schema 对照仍可用）
  - `validate_cqs(cqs)`：服务端确定性质检（零 LLM 依赖）——问题句式 / schema 术语锚点（过宽题拦截；术语对照来自运行时 `schema_map(engine)`，非 `cq_prompts.json`）/ 本次输入内查重 + 对 `cq_tests.json` 既有题库查重（文件不存在时如实 `skipped`）/ 规则式题型预标（`predicted_type` 为建议标注，终审是挑题人）/ 四类题型覆盖度报告（分布 + 缺口提醒）
  - 动机：CQ 已从「建模前界定范围」升级为「生成→验收集成的判卷标尺」（CQ4OE 基准，arXiv 2609.26029）；LLM 出题覆盖度弱于领域专家、出题质量成为新瓶颈（arXiv 2604.16258）——出完必须过质检，不是出完就用
- 新增 Agent 调用护栏（`mcp/tool_guard.py` + 领域包 `guard_config.json` + `guard_status` 查询工具）：为全部 10 个通用工具在注册管道统一加装「预算熔断 + 循环拦截 + 缓存复用 + 审计留痕」四道防线（读侧运行时防护，Agentic RAG 防失控共识的工程化落地）
  - 会话预算熔断：单会话工具执行次数超限返回结构化提示（`budget_exceeded`，含 `calls_used`/`budget`/调整指引），不崩、不静默；缓存命中不消耗预算
  - 循环检测拦截：同工具同参数连续调用达 `loop_threshold` → 判定打转，拦截并提示换路（`loop_detected`）
  - 结果缓存复用：同工具同参数 TTL-Call 内直接返回（`_guard.cached=true`），以调用次数计 TTL（MCP 无挂钟语义）；时敏查询可在配置中关闭 cache 段
  - 调用审计：环形缓冲只留最近 `audit_tail` 条（内存有界），`guard_status` 在线可查预算用量/缓存命中/审计尾部——「每次调用有账可查」
  - **默认关闭**：无配置 / `enabled=false` 时注册器原样注册不包装（逐字节兼容，对齐受控语义接口的向后兼容硬标准）；`_guard` 元数据仅在启用时附加（`_` 前缀非契约字段）；`guard_status` 自身不被 wrap（自省不熔断）；非法配置（budget≤0 等）启动 fail-fast
- 新增管线质量门禁 `pipeline_gate`（通用 MCP 工具，`reasoner/pipeline_gate.py` + `pipeline/gates.json` + 领域包 `domains/<name>/gates_smoke.json`）：落地上游 `docs/MODELING_PIPELINE.md` §5 已约定但未实现的四道闸门——S1-S4 管线代码未动工不影响闸门作为独立工具先服务人工/Agent 建模，上游落地 s1-s4 时复用同一检查器
  - **G1 DL 格式**：防 OWL-Full（owlready2 `is_owl_full()` + 结构断言；数据属性 inverse functional 主键陷阱拦截；缺依赖时诚实降级结构断言版）
  - **G2 一致性**：owlrl 物化 + `Nothing`/disjointWith 矛盾检查 + 空类信息性提示（HermiT 为可选增强，未启用时 `mode=degraded` 显式标注，不冒充完整 DL 闸）
  - **G3 物化冒烟**：领域 `gates_smoke.json` 断言集（预期谓词 min_count，如属性链产出 can_execute ≥1）；断言集为空如实 skipped
  - **G4 SHACL**：复用 pyshacl + `领域包内 shapes/<domain>.ttl`，violations 短名化透传；行为基线（cq_regression）为挂钩位
  - **fail-fast 过闸**：依次执行、遇 fail 即停（后续闸门标 `not_run`），`failed_at` 一眼定位卡闸位置；每闸输出 `{status, evidence, remediation}`（打回目标对齐上游文档矩阵：G1/G2 回 S2、G3 检查骨架、G4 修数据字典或 SHACL）；`gates` 参数支持单闸调试（如 `['G3']`），空列表全部 skipped（非假通过）；只读（拷贝图物化，不写回主图）
  - **映射修正声明**：G1-G4 语义以上游文档为权威（DL格式→一致性→物化冒烟→SHACL+测试）；术语/结构层面的校验对应 `validate_tbox_draft` 的 L1-L5，不是闸门本身

## [0.3.0] - 2026-10-25

### Added

- 在线编辑本体定义（前端四栏编辑器 `OntologyEditor` + 后端 v1.4.0 编辑通道）：
  - **任意 OWL 本体可在线编辑**：编辑模型由后端 rdflib 全量提取（类层次 / 对象属性 / 数据属性 / 实例断言），不受前端 RDF parser 子集限制——默认本体（含 restriction、属性链等复杂公理）同样可编辑
  - 四栏编辑：类层次树（增删/父类下拉/标签/描述）、对象属性（domain/range/7 类特性复选框）、数据属性（domain/标量类型下拉）、实例（类型断言 + 对象/数据断言行增删改）
  - 编辑体验：撤销 / 重做（栈上限 20）、脏标记、重置、实时校验（开放世界假设——id 允许中文/下划线短名，对象断言可指向未声明实体）
  - **保存写回后端**：`POST /api/ontology/save` 支持「另存为新本体」（写入 `data/uploads/` 并进入通用模式）与「覆盖当前本体」（重建引擎保留领域推理，前端二次确认）；保存后自动重建引擎重推理，物化三视图、图谱、统计联动刷新
  - **下载已保存的 OWL 文件**：`GET /api/ontology/download?name=`（basename 白名单 + `data/uploads/` 目录限定，防路径穿越），保存成功后前端出现下载入口
  - 新增接口：`GET /api/ontology/edit-model`、`POST /api/ontology/save`、`GET /api/ontology/download`

### 边界说明

- 编辑模型 = 类 / 属性 / 个体子集：restriction 等复杂公理不进入编辑模型；「覆盖当前本体」重建该 OWL 文件后此类公理不保留（另存可保留原文件）
- 实测：默认本体 233 断言 round-trip 为 217（差值即 restriction 等复杂公理），保存后重推理 217 → 676（推理新增 459）

## [0.2.3] - 2026-10-23

### Added

- 新增 MCP 受控语义接口（`mcp/policy.py` + 领域包 `access_policy.json`）：语义白名单 + 预定义查询，配置后生效
  - 语义白名单：只暴露允许的类/谓词（含子类继承），白名单外查询被拒并返回诚实提示；策略激活时 `query_sparql` 禁用
  - 预定义查询：`predefined_queries()` / `run_predefined_query(name, params)` 受控调用，渲染后复核谓词白名单
  - **默认关闭**：未配置策略时通用工具行为与旧版逐字节一致（向后兼容硬标准）
- 新增 SHACL 数据体检工具 `validate_shapes`（agent_task 领域包）：按 `domains/agent_task/shapes/agent_task.ttl` 对 ABox 做 SHACL 形状校验，返回结构化报告（conforms/summary/violations，violations 逐条给出焦点个体、属性路径、约束与中文说明）。落地上游 `docs/MODELING_PIPELINE.md` §5.4 G4 已约定但未实现的 SHACL 闸门（pipeline/ 目录此前为空）；新增 `pyshacl` 依赖
- 新增时序 ABox 支持（主体级 `validFrom`/`validTo`）：`engine.facts_at(property, at)` 按时间过滤活跃事实，MCP 通用工具 `active_facts`——半开区间（at==from 活跃、at==to 失效）、无时间戳事实永远活跃（零回归）、失效事实进 `inactive`（失效而非删除，原始三元组仍在图中）、非法时间戳进 `warnings`。参考 Graphiti「事实失效而非删除」机制

### Fixed

- MCP 热重载失效（issue #6，v1.3.0 复测重新打开）：SIGHUP 回调签名与 asyncio 调用约定不匹配——`loop.add_signal_handler(SIGHUP, cb)` 以**无参**调用回调，而原 `_on_sighup(signum, frame)` 需要 2 个位置参数，每次 `kill -HUP` 触发 TypeError 被事件循环吞掉，`_reload` 从未执行。修复：回调改为 `*args` 兼容签名（`_make_sighup_handler` 工厂，同时兼容 `signal.signal` 带参与 `add_signal_handler` 无参两种注册路径），新增回归测试 `test_sighup_handler_signature_compat`

## [0.2.2] - 2026-10-22

### Added

- 新增 CQ 驱动 TBox 建模入口（`domains/agent_task` 领域包扩展，白名单纪律内、零 LLM 依赖）：
  - `guide_tbox_draft`：能力问题（CQ）→ 宿主 LLM 生成指令（prompt）+ 现有 schema 对照 + 自查清单
  - `validate_tbox_draft`：服务端校验工位（L1 语法 → L2 命名空间/结构 → L3 一致性 → L4 公理表达力 → L5 术语覆盖），返回 verdict（pass/fixable/reject）与修复建议，供 LLM 建模迭代
- 新增 MCP 通用工具 `explain_proof` 与引擎模块 `reasoner/proof.py`：给定一个结论三元组，返回机器可读的结构化证明 JSON `{mode, rule, axioms, premises, conclusion}`——支持属性链（R1）/传递闭包（R3）/subClassOf 类型判定（R4）三类推理规则；`mode` 区分 `asserted`（直接断言）/ `derived`（推理产生，含公理依据与前提事实链）/ `unproven`（图中不存在），诚实降级不伪造证明。用于评测证据锚、可溯源审计与程序化问答（与中文叙事 `explain()` 互补）

### Fixed

- `POST /api/ontology/import` 空数组 `{"individuals": []}` 被记为一次变更（issue #7）：
  `import_individuals` 在事务入口对空列表短路，直接返回 `{imported: 0, individuals: [], persisted: None}`，
  不 reparse、不写 changelog、不置 dirty（adapter 层兜底，覆盖 API / CLI / MCP 全部调用路径）
- MCP 热重载后新建的 `extensions/` 目录未生效、`persist=true` 仍失败（issue #6）：
  `_reload` 改为显式传 None 让 `OntologyEngine.__init__` 总是重新检测 extensions/ 目录
  （与 API 端 reload 行为一致，新建目录无需重启进程）；`status` 工具新增 `extensions_dir`
  字段暴露目录启用状态；重载日志补充 `extensions_dir`

### Tests

- 新增 `test_import_empty_list_is_noop_no_dirty`（空导入不置 dirty）与
  `test_engine_detects_newly_created_ext_dir`（extensions/ 目录新建后重建引擎即启用）
- 全量 103 passed

## [0.2.1] - 2026-10-21

### Fixed

- API 先于前端构建启动时工作台白屏（issue #4）：`/assets` 静态资源改为始终挂载，
  新增 `LazyStaticFiles`（覆盖 Starlette lifespan 目录检查——`check_dir=False` 仅跳过
  构造期检查，lifespan 仍会 `os.stat` 导致启动即崩）；前端构建完成后无需重启即可服务。
  `index()` 在未构建时返回含构建命令的明确提示，不再静默回退旧单页

### Changed

- `_resolve_ns` 初始化优化（issue #2）：默认命名空间推导由三次全图遍历（subjects /
  objects / predicates）改为单次 `for s, p, o in g` 遍历（seen 去重保持「每术语计 1 次」
  原语义）；xml:base 读取改用 `iterparse` 取根元素即停，避免与 rdflib 重复全量解析

### Tests

- 新增适配器真实查询用例（自定义本体 + 自动推导 NS 下执行 R1 属性链
  capability_match / consistency 查询）与 `/assets` 挂载延迟生效回归测试

## [0.2.0] - 2026-10-21

### Added

- **运维闭环（003 批次）**：
  - CRUD 能力：`AgentTaskAdapter.delete_individual`（引用保护 / cascade 连带清理 /
    persist 写 `-del-` 删除增量，reload 可恢复；删除同时清理全部入边——含推理入边
    required_by/can_execute，否则 reparse 会借推理边重新生成已删断言，实测修复）、
    `revoke`（撤销分配，不存在分配报错）、`import_individuals`（事务：先全量校验
    名称冲突/能力与约束类存在/risk 0-10，全部通过才应用并一次 reparse 一次落盘，
    任一失败整体拒绝无半套数据）
  - API 三端点：`DELETE /api/ontology/individual/{name}?persist&cascade`、
    `POST /api/ontology/revoke`、`POST /api/ontology/import`（`_require_default_ontology`
    保护，ValueError→400）
  - `scripts/build_ontology.py` REQ-08 结构自检四项：短名唯一 / 引用完整 /
    依赖无环（Kahn + 环路径定位）/ 标签完整（排除类/属性/本体 IRI 误报）；
    任一项失败构建退出码非 0 并输出逐项报告（真实本体全绿 + 负例注入验证）
  - `scripts/ontologyctl.py` 运维 CLI（REQ-04/07）：`status`（服务+本体+MCP
    探测+两端一致性）/ `reload`（API reload + MCP kill -HUP）/ `commit -m`
    （本体变更 git add + commit + 打 `v0.1.x-本体-YYYYMMDD-HHMMSS` tag）/
    `diff` / `rollback [tag]`（checkout 本体文件 + reload）/ `log`；
    支持 `DOUBAO_API_BASE` / `ONTOLOGY_GIT_ROOT` 环境变量
  - `scripts/backup.sh`：核心 `.owl` + `extensions/` 快照备份到 `backups/<时间戳>/`
    （已被 .gitignore 忽略）
  - `tests/test_crud.py` 12 项：delete 后查询同步 / 引用保护 / cascade 清理 /
    delete+revoke+import 的 persist 与 reload 恢复 / 事务原子 / 未知能力拒绝 /
    engine `-del-` 扩展加载 / build 自检真实本体通过 + 负例注入失败定位
- **服务可管理（002 批次）**：
  - `POST /api/ontology/reload` 热重载端点：构造新引擎（核心 + extensions/）全部成功
    才原子替换，失败返回 400 且旧状态继续可用（REQ-01.1）
  - `GET /api/ontology/status` 本体状态端点：基线文件哈希（sha256）/dirty/
    pending_changes/changelog/last_commit/assignments/loaded_at（REQ-02 两端一致性判据）
  - `/api/health` 扩展：version（本体 versionInfo，缺省回退文件 mtime）/loaded_at/
    dirty/pending_changes/changelog（最近 5 条）/counts；顶层 agents/tasks 兼容字段保留
  - API `reason/classify` 透传 `persist` 参数（正式变更走 API 的写入者约定落地）
  - MCP 新增只读 `status` 工具（dirty/变更留痕/assignments）；领域工具闭包工厂化
    （热重载后工具作用于新实例，修复闭包绑定旧 adapter 的 MUST-1）
  - MCP 热重载双通道：`loop.add_signal_handler(SIGHUP)`（kill -HUP <pid>）+
    `--watch` 文件监听（本体文件变化自动重载，环境无关）
  - `tests/test_reload.py` 7 项：reload 新扩展生效 / 损坏回退 400 / health 与
    status 字段 / dirty 增量 / MCP 工厂切换 / mcp_server 导入冒烟
- **本体定义可维护（001 批次）**：
  - `OntologyEngine` 支持 `extensions_dir` 多文件加载：核心 `.owl` + `extensions/`
    增量块按文件名排序解析（turtle / rdf-xml），新增、回滚本体定义不再触碰核心文件；
    未配置 `extensions_dir` 时自动按"核心文件同目录 `extensions/`"推导
  - `OntologyEngine.reload()` 原子热重载：新图完成全部加载与推理后才整体替换
    内存状态，失败时旧状态保持不变（为批次二热重载端点打基础）
  - `AgentTaskAdapter.classify/assign` 支持 `persist=true` 增量持久化：断言级 RDF
    写 `extensions/YYYYMMDD-HHMMSS-<op>-<name>.ttl`（临时文件 + 原子替换），
    重启后可恢复；`change_count` / `changelog` 变更留痕就绪（供批次二 health dirty 使用）
  - `scripts/build_ontology.py` 新增 `--clean`：显式声明仅重建核心定义，
    `extensions/` 增量文件不触碰
  - MCP 领域工具 `assign` / `classify` 新增 `persist` 参数（默认 false，行为与 v0.1.0 一致）

### Changed

- MCP Server `build_server` 签名改为工厂注入 `build_server(get_engine, get_adapter, domain_name, description)`，
  版本 1.2.0 → 1.3.0；不再直接 `server.run()`，改自行 `asyncio.run` + `add_signal_handler`
  （PEP 475 使同步阻塞场景下 signal.signal handler 不执行，实测证实）
- `AgentTaskAdapter.assign` 由"仅内存 dict"改为**图断言 + 兼容缓存**：分配写入
  `assigned_to` 边（覆盖式重新分配，保持 v0.1.0 语义），`consistency` / `graph_export`
  以图断言为权威读取——分配成为可持久化、可 reload 恢复的本体状态
- 多文件模式下默认命名空间推导不再依赖核心文件头 `xml:base`（改走 IRI 高频前缀分支）；
  单文件模式行为不变

### Fixed

- `engine.classes()` 不再输出 owlrl 物化混入的 BNode 匿名空节点（「幽灵类」），
  类层次 / `/api/classes` / MCP `entities()` 结果更干净

## [0.1.0] - 2026-10-20

首个公开发布版本：本体推理能力打包为开箱即用的工具（推理引擎 + REST API + MCP + 图谱工作台 + 学习指南）。

### Added

- **OWL 2 RL 推理引擎**（`reasoner/`）：基于 owlready2，加载 OWL 本体并执行物化推理；
  支持 SPARQL 查询、类层次/个体/属性取值等通用查询
- **领域适配器**（`domains/`）：内置「智能体任务编排」示例本体与业务规则
  - R1 能力匹配（属性链 `has_capability ◦ required_by ⊑ can_execute`）
  - R2 任务聚合（成员聚合 → 复合任务）
  - R3 依赖传递（任务链逐环节匹配）
  - R4 合规冲突检测（未认证 Agent 拒绝分配）
  - 推理推导链（事实 → 规则 → 结论）结构化输出
- **REST API**（`api/`，FastAPI）：`/api/health`、`/api/reason`、`/api/explain`、`/api/consistency`、
  `/api/classify`、`/api/query`（SPARQL）、`/api/ontology`、`/api/individuals`、`/api/classes`、
  `/api/types`、`/api/property`、`/api/infer`、`/api/upload`（OWL 上传进入通用模式）
- **MCP Server**（`mcp/`，Model Context Protocol）：14 个工具（8 领域 + 6 通用），
  智能体（豆包等）经 MCP 接入即可调用本体推理
- **本体图谱工作台**（`frontend/app/`，React 19 + Vite + Cytoscape）：
  - 三种图谱视图：原始断言 / 物化后（并集）/ 仅差异，推理新增边虚线+独立色标注
  - OWL 源码查看与编辑（保存时解析校验回读）
  - 拖拽导入 `.owl`/`.rdf`；导出当前模型或物化后本体（Turtle / RDF/XML）
  - 可视化编辑：实体 / 属性 / 关系 CRUD + 实时校验
  - 物化 diff 统计卡片（原始三元组 / 物化后 / 推理新增）
  - 服务能力说明面板（REST API + MCP 接入引导）
  - 基于 Microsoft [Ontology-Playground](https://github.com/microsoft/Ontology-Playground)（MIT）改造，
    上游许可证见 `frontend/app/LICENSE`
- **命令行工具**（`scripts/query.py`）：与 API 对应的 CLI，自动双通道
  （HTTP 优先，失败回退内嵌引擎，`--local` 可强制零依赖运行）
- **一键体验**：`make run` 起服务、`make demo` 跑核心接口演示、`make mcp` 起 MCP；
  `scripts/start.sh` / `scripts/demo.sh` 等价脚本
- **Docker 支持**：多阶段构建（Node 编译前端 → Python 运行时），
  `docker compose up` 一键起推理 API + MCP；默认国内镜像源（npm/pip）可覆盖
- **工程化**：GitHub Actions CI（后端 pytest 3.10–3.12 + 前端 typecheck/vitest/build）、
  Pages 工作流部署在线指南
- **学习指南**：《本体上手指南》9 篇系列（`docs/guide/`），从概念到实战逐步上手，
  章节与代码一一对应；在线站点由 CI 工作流自动构建部署
- **文档**：`docs/DESIGN.md`、`docs/FLOW.md`、`docs/REASONING.md`、
  `docs/KNOWLEDGE_BEYOND_OWL.md`、`docs/DOMAIN_PACKAGE_GENERATION.md`（领域包自动生成路线图）
- **许可证**：MIT（根 LICENSE；前端另附上游 MIT 许可证）
