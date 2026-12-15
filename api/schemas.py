"""API 请求/响应模型。

所有字段都带 Chinese `description`：FastAPI 会把它写进 OpenAPI 的
`components.schemas`，`/docs` 与工作台 `/api-docs` 都由这份规范渲染，
不再需要前端另写一份参数说明。
"""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class CapabilityQueryRequest(BaseModel):
    """领域能力查询（纯读）。

    语义硬约束：本端点的处理器**不改图、不落盘**，因此可安全重试与缓存。
    处理器由 `QUERY_HANDLERS` 注册，读端点不会看到 `APPLY_HANDLERS` 里的写逻辑。
    框架请求模型只认识三件事：要办哪件事（`kind`）、参数容器（`params`）、
    是否落盘（`persist`，仅变更端点）。**参数里的键名属于能力，不属于框架**——
    框架不替任何领域声明它需要 `task` 或 `agent`。

    `kind` 刻意不用 Literal 枚举：能力名由「框架内置 ∪ 领域处理器」共同
    决定，而领域是运行时可换的，枚举会在进程启动那一刻就把能力名清单冻结成
    某个领域的形状。代价是 OpenAPI 文档里少一个下拉列表，用 description 补偿。
    """

    # 未知字段直接 422：旧字段 `type`、顶层 `task` / `agent` 曾被静默忽略而得到空能力名的 400，难排查。
    model_config = ConfigDict(extra="forbid")

    kind: str = Field(
        "",
        description=(
            "能力名：由当前领域通过 QUERY_HANDLERS 注册的只读能力，"
            "框架不再内置领域动作。"
            "当前可用值见 GET /api/health 的 contract.query_kinds。"
        ),
    )
    params: dict[str, Any] = Field(
        default_factory=dict,
        description=(
            "能力参数（自由字典）：键名与含义由当前能力定义。内置能力的填法见"
            "本端点说明，领域自有能力见该领域包文档。当前可用能力名见"
            " GET /api/health 的 contract.query_kinds。"
        ),
    )


class ApplyRequest(BaseModel):
    """领域能力变更（会改图）。

    语义硬约束：本端点的处理器**可以改图**；`persist=true` 时把增量写入
    `extensions/`，重启后仍在。不保证幂等——调用方请自行防重，不要盲目重试。
    处理器由 `APPLY_HANDLERS` 注册。
    框架请求模型只认识三件事：要办哪件事（`kind`）、参数容器（`params`）、
    是否落盘（`persist`）。**参数里的键名属于能力，不属于框架**——
    框架不替任何领域声明它需要 `task` 或 `agent`。
    """

    # 未知字段直接 422：旧字段 `type`、顶层 `task` / `agent` 曾被静默忽略而得到空能力名的 400，难排查。
    model_config = ConfigDict(extra="forbid")

    kind: str = Field(
        "",
        description=(
            "能力名：由当前领域通过 APPLY_HANDLERS 注册的变更能力，"
            "框架不再内置领域动作。"
            "当前可用值见 GET /api/health 的 contract.apply_kinds。"
        ),
    )
    persist: bool = Field(
        False,
        description="是否把变更增量写入 extensions/；默认 false，仅改内存，重启即丢。",
    )
    params: dict[str, Any] = Field(
        default_factory=dict,
        description=(
            "能力参数（自由字典）：键名与含义由当前能力定义。内置能力的填法见"
            "本端点说明，领域自有能力见该领域包文档。当前可用能力名见"
            " GET /api/health 的 contract.apply_kinds。"
        ),
    )


class EntityRequest(BaseModel):
    """通用实体创建：payload 的形状由领域的 `ENTITY_SCHEMA` 声明。

    这里刻意只有一个自由字典：上一版的 `ClassifyRequest` 把
    `capabilities / constraints / risk_level` 三个字段写进了框架，
    等于要求每个领域都长成「智能体任务编排」。字段形状属于领域，
    框架只负责按领域声明去校验——见 `GET /api/domains/current/entities/schema`。
    """

    payload: dict[str, Any] = Field(
        default_factory=dict,
        description=(
            "实体字段键值；字段名、类型与必填项由当前领域的 ENTITY_SCHEMA 决定，"
            "完整形状见 GET /api/domains/current/entities/schema。"
        ),
    )
    persist: bool = Field(
        False,
        description="是否把新建个体写入 extensions/ 增量；默认 false，仅改内存。",
    )


# ---------------- 通用查询接口（L1：与本体定义无关） ----------------

class SparqlRequest(BaseModel):
    """SPARQL SELECT / ASK 查询。"""

    sparql: str = Field(
        examples=["SELECT ?s ?p ?o WHERE { ?s ?p ?o } LIMIT 10"],
        description=(
            "要执行的 SPARQL 查询文本（SELECT 返回 results，ASK 返回 askAnswer）；"
            "支持面见 README「SPARQL 支持边界」，建议带 LIMIT，超时返回 408。"
        ),
    )
    reasoning: Any = Field(
        "owlrl",
        description=(
            "选哪张图：owlrl（缺省）= 推理闭包；none = 断言图（源文件 + 会话断言）。"
            "「数据里缺什么类型」类检查用 none——闭包会补 range / owl:Thing 类型，"
            "在闭包上查缺类型永远假阴性。只接受 none / owlrl；传 true / false "
            "或其他值返回 400（#416）。"
        ),
    )


class QueryVisualRequest(SparqlRequest):
    """SPARQL 查询 + 图谱高亮（#374）：请求与 /api/query 相同。"""


class RulesPreviewRequest(BaseModel):
    """单条规则文件预览（#534）：只接受当前领域 rules/ 下的文件名。"""

    file: str = Field(
        ...,
        description=(
            "当前领域 rules/ 目录下的文件名（不含路径），如 R5_high_risk_manual.ttl；"
            "不接受路径片段或绝对路径。"
        ),
    )


class IndividualsRequest(BaseModel):
    """指定类（短名）的个体列表。"""

    class_name: str = Field(
        ...,
        description="类短名（含子类展开）；可用 POST /api/classes 或 GET /api/domains/current/ontology 查看现有类。",
    )


class TypesRequest(BaseModel):
    """个体的推理后类型列表。"""

    individual: str = Field(
        ...,
        description="个体短名（也可传完整 IRI）；返回推理后的全部类型，而不只是断言类型。",
    )


class PropertyRequest(BaseModel):
    """主体-属性 取值列表。"""

    subject: str = Field(..., description="主体个体短名（也可传完整 IRI）。")
    property: str = Field(..., description="属性短名，例如 has_capability；不存在时返回空列表。")


class DescribeRequest(BaseModel):
    """节点 / 关系的原始三元组（#144）：按 IRI 取子图，只读、不推理。"""

    iri: str = Field(..., min_length=1, description="完整 IRI 或本体里的短名（如 ruleVerifyDeadline）。")
    include_as_object: bool = Field(
        False,
        description="是否同时返回以该 IRI 作宾语的三元组（默认只看它作主语的断言）。",
    )


class CqLocateRequest(BaseModel):
    """CQ 依据定位（#124）：题干 → 本体里承载它的条目。"""

    cq: str = Field(
        ...,
        min_length=1,
        description="CQ 题干文本（不解析 CQ 文件、不落库；空白串返回 400）。",
    )
    conclusion_fields: list[str] | None = Field(
        None,
        description=(
            "可选：覆盖默认的结论性字段白名单（属性短名，按语义分类，"
            "与命名空间无关）。不传时用框架默认值。"
        ),
    )


class CqPromptsRequest(BaseModel):
    """出题配置保存（#319）：整份配置写回当前工作区。"""

    model_config = ConfigDict(extra="forbid")

    config: dict[str, Any] = Field(
        ...,
        description=(
            "出题配置对象，结构同框架默认模板：`cq_generation`（题型定义 / "
            "建议配比 / 措辞规则）、`description`、`declared_anchor_stopwords` 等。"
            "锚点术语不在此配置，仍由运行时本体提供。"
        ),
    )


class CqPromptsPreviewRequest(BaseModel):
    """出题指令预览（#320 补充）：只读，可带未保存的编辑值。"""

    model_config = ConfigDict(extra="forbid")

    config: dict[str, Any] | None = Field(
        None,
        description="可选的出题配置草稿；不传则用当前工作区生效值（含未保存编辑的预览）。",
    )
    items: list[dict[str, Any]] | None = Field(
        None,
        description="可选的出题要求草稿；不传则用当前工作区已保存的要求清单。",
    )


class CqRequirementsRequest(BaseModel):
    """出题要求整份保存（#306）：人可见、可改、可删的约束清单。"""

    model_config = ConfigDict(extra="forbid")

    items: list[dict[str, Any]] = Field(
        ...,
        max_length=100,
        description=(
            "整份要求清单。条目字段：`text`（原文，必填）、`rule`（正面祈使句，"
            "缺省由服务端按原文机械转换）、`source`（review / feedback / manual）、"
            "`source_id`（来源题号或决策编号）、`scope`（domain 领域级 / common 通用级）、"
            "`check`（可选机检描述：禁用词 / 必需词 / 字数上限 / 结尾字符）。"
            "已有 `id` 保留创建时间。"
        ),
    )


class CqRequirementsMergeRequest(BaseModel):
    """把多条要求合并成一条（#510）：只由人确认触发，机器不自动合并。"""

    model_config = ConfigDict(extra="forbid")

    item_ids: list[str] = Field(..., min_length=2, description="要合并的条目 id，至少两条。")
    text: str = Field(..., min_length=1, description="合并后的原文。")
    rule: str | None = Field(None, description="合并后的规则；缺省按原文机械转换。")


class CqDispositionRequest(BaseModel):
    """题目处置（#332）：人对一道题的业务动作，封闭枚举。"""

    model_config = ConfigDict(extra="forbid")

    action: str = Field(
        ...,
        description=(
            "处置码：approve_activate（审核通过并启用）/ revise（修改）/ "
            "reject（拒绝出队）/ defer（暂缓）。枚举外返回 400。"
        ),
    )
    note: str = Field("", description="可选说明，写入处置事件与修改待办。")
    round_id: str = Field(
        "",
        description=(
            "轮次标识（可选，写入审计行与处置事件）：1–64 位字母 / 数字 / "
            "`.` `_` `-`；不传则不归轮（#455）。"
        ),
    )


class CqRoundOpenRequest(BaseModel):
    """开轮（#466）：写一条 `round_opened`，不引入轮次状态机。"""

    model_config = ConfigDict(extra="forbid")

    round_id: str = Field(
        ...,
        description=(
            "轮次号：1–64 位字母 / 数字 / `.` `_` `-`；系统保留值 "
            "`__unassigned__` 不可用（#468）。"
        ),
    )
    snapshot_ref: str = Field("", description="可选：本轮现场快照引用")
    baseline: str = Field("", description="可选：本轮基线（如上一版本体 / 题集）")
    note: str = Field("", description="可选：本轮目标与范围")


class CqRoundCloseRequest(BaseModel):
    """收轮（#466）：写一条 `round_closed`，收口后仍允许追加事件。"""

    model_config = ConfigDict(extra="forbid")

    outcome: Literal["closed", "abandoned", "carried"] = Field(
        ..., description="收口结论：closed 正常收口 / abandoned 放弃 / carried 顺延",
    )
    next_round: str = Field("", description="可选：carried 时顺延到的下一轮轮次号")
    note: str = Field("", description="可选：收口说明")


class CqArtifactExportRequest(BaseModel):
    """导出产物仓（#501）：指定轮次补导；空串表示从运行态全量重建。"""

    model_config = ConfigDict(extra="forbid")

    round_id: str = Field(
        "",
        description=(
            "要补导的轮次号；留空则从运行态全量重建（每轮一个切片）。"
            "轮次号与训练事件使用同一把尺子校验。"
        ),
    )


class AdviceDispositionRequest(BaseModel):
    """本体改进建议处置（#391）：四动作封闭枚举，枚举外返回 400。"""

    model_config = ConfigDict(extra="forbid")

    action: str = Field(
        ...,
        description=(
            "处置码：approve_apply（预检通过后采纳并写入本体）/ revise（退回修改）/ "
            "reject（拒绝）/ defer（暂缓）。动作码与可用动作由后端下发，前端不自造。"
        ),
    )
    note: str = Field("", description="审核意见 / 退回理由；会沉淀进改进要求资产。")
    round_id: str = Field(
        "",
        description=(
            "可选：把这条建议归入的改进轮号（如 IR-20261208-01）。非空时覆盖建议"
            "当前归属轮；空串表示不改归属。"
        ),
    )


class AdviceRequestCreate(BaseModel):
    """「＋ 请求提议」（#393 / #544）：结构化任务单，只登记待办，不代智能体创作。"""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(
        ...,
        min_length=1,
        max_length=80,
        description="任务标题（必填，不超过 80 字）：一句话说清要智能体改什么。",
    )
    detail: str = Field(
        "",
        max_length=500,
        description="补充说明（可选，不超过 500 字）：背景、范围或验收口径。",
    )
    note: str = Field(
        "",
        max_length=200,
        description="仅兼容旧客户端读入；新写入忽略，请改用 title + detail。",
    )


class AdviceRoundOpenRequest(BaseModel):
    """开一轮图谱改进（#512）：只写 `round_opened`，不引入轮次状态机。"""

    model_config = ConfigDict(extra="forbid")

    round_id: str = Field(
        "",
        description=(
            "轮次号 `IR-YYYYMMDD-NN`；留空则按当日序号自动分配（首次 `-01`）。"
            "与 CQ 训练轮共用同一形状校验。"
        ),
    )
    baseline: str = Field("", description="可选：本轮基线（如上一版本体）。")
    snapshot_ref: str = Field("", description="可选：本轮现场快照引用。")
    note: str = Field("", description="可选：本轮目标与范围。")


class AdviceRoundCloseRequest(BaseModel):
    """收一轮图谱改进（#512 / #514）：先落判据，再写 `round_closed`。"""

    model_config = ConfigDict(extra="forbid")

    round_id: str = Field(..., description="要收口的改进轮号，如 `IR-20261207-01`。")
    outcome: Literal["", "closed", "abandoned", "carried"] = Field(
        "",
        description=(
            "收口结论：closed / abandoned / carried。留空采用判据推荐值"
            "（有 fail 推荐 carried，否则 closed）；显式覆盖需在 note 写明理由。"
        ),
    )
    note: str = Field("", description="可选：收口说明。")


class AdvicePromptsRequest(BaseModel):
    """建议生成提示词保存（#392）：整份配置写回当前工作区。"""

    model_config = ConfigDict(extra="forbid")

    config: dict[str, Any] = Field(
        ...,
        description=(
            "提示词配置对象，结构同框架默认模板 `advice/default_prompts.json`："
            "`advice_generation`（建议分类 / 配比 / diff 形状 / 依据写法 / 实测字段禁令 / "
            "输出格式）、`description`。"
        ),
    )


class AdvicePromptsPreviewRequest(BaseModel):
    """建议提示词预览（#392）：只读，可带未保存的编辑值。"""

    model_config = ConfigDict(extra="forbid")

    config: dict[str, Any] | None = Field(
        None, description="可选的提示词配置草稿；不传则用当前工作区生效值。",
    )
    items: list[dict[str, Any]] | None = Field(
        None, description="可选的改进要求草稿；不传则用已保存的要求清单。",
    )


class AdviceRequirementsRequest(BaseModel):
    """改进要求整份保存（#391）：人可见、可改、可删的约束清单。"""

    model_config = ConfigDict(extra="forbid")

    items: list[dict[str, Any]] = Field(
        ...,
        max_length=100,
        description=(
            "整份要求清单。条目字段：`text`（原文，必填）、`rule`（正面祈使句，"
            "缺省由服务端机械转换）、`source`（review / feedback / manual）、"
            "`source_id`（来源建议编号）、`scope`（domain 领域级 / common 通用级）、"
            "`check`（可选机检描述）。已有 `id` 保留创建时间。"
        ),
    )


class AdviceRequirementsMergeRequest(BaseModel):
    """把多条改进要求合并成一条（#510）：只由人确认触发。"""

    model_config = ConfigDict(extra="forbid")

    item_ids: list[str] = Field(..., min_length=2, description="要合并的条目 id，至少两条。")
    text: str = Field(..., min_length=1, description="合并后的原文。")
    rule: str | None = Field(None, description="合并后的规则；缺省按原文机械转换。")


class CqDecisionRequest(BaseModel):
    """CQ 决策入口（#195）：提问 / 反馈 / 自答撤问。"""

    model_config = ConfigDict(extra="forbid")

    action: str = Field(..., description="ask / feedback / withdraw")
    round_id: str = Field(
        "",
        description=(
            "轮次归属（ask / feedback / withdraw 通用，可选）：1–64 位字母 / 数字 / "
            "`.` `_` `-`；不传则不归轮（#451）。"
        ),
    )
    kind: str = Field("", description="ask 专用：semantic / expectation / priority / term / scope")
    question: str = Field("", description="ask 专用：问题")
    options: list[str] | None = Field(None, description="ask 专用：至少 2 个选项")
    recommended: str = Field("", description="ask 专用：推荐项，必须属于 options")
    reason: str = Field("", description="ask 专用：推荐理由")
    background: str = Field("", description="ask 专用：背景话术")
    context: str = Field("", description="ask 专用：现场上下文（#211，业务话，不写 SPARQL）")
    case_id: str = Field("", description="ask 专用：可选的关联题目 id")
    decision_id: str = Field("", description="feedback / withdraw 专用：决策编号")
    feedback_text: str = Field("", description="feedback 专用：反馈原文")
    option: str = Field("", description="feedback 专用：所选选项")
    follow_up_with: str = Field("", description="feedback 专用：需要谁确认")
    conclusion: str = Field("", description="feedback 专用：adopt / reject / defer（#212）")
    basis: str = Field("", description="feedback 专用：self（自判）/ expert（已问他人）")
    authorized: bool | None = Field(None, description="feedback 专用：是否已确认授权执行（#212）")
    method: str = Field("", description="withdraw 专用：自答方法")


# ---------------- 在线编辑（v1.4.0：编辑模型 / 保存写回） ----------------

class EditModelLabel(BaseModel):
    """`rdfs:label` 的一个语言变体（#434，只读补充）。"""

    value: str = Field(..., description="标签文本。")
    lang: str | None = Field(
        None,
        description="BCP 47 语言标签（如 zh / en / en-gb）；null 表示无语言标签。",
    )
    datatype: str | None = Field(
        None,
        description="显式 datatype IRI（如 xsd:string）；语言标签字面量为 null。",
    )


class EditModelClass(BaseModel):
    """类：id / label / labels / altLabels / parent（直接父类短名）/ description。"""

    id: str = Field(..., description="类短名（IRI 的 local name），在当前本体中唯一。")
    label: str = Field("", description="rdfs:label；留空时界面回落到显示 id。")
    labels: list[EditModelLabel] | None = Field(
        None,
        description=(
            "rdfs:label 全量语言变体（只读补充，#434）。edit-model 总是返回数组；"
            "保存时按语言逐条对齐，null / 省略表示按单值 label 的旧语义写回。"
        ),
    )
    altLabels: list[str] = Field(
        default_factory=list,
        description="skos:altLabel 文本（去重，不回落短名；#420）。无别名时为空数组。",
    )
    parent: str | None = Field(
        None,
        description="直接父类短名；null / 省略表示顶层类。",
    )
    description: str = Field("", description="rdfs:comment 文本，可留空。")


class EditModelObjectProp(BaseModel):
    """对象属性：id / label / labels / altLabels / domain / range / parent / characteristics / inverseOf。"""

    id: str = Field(..., description="对象属性短名（IRI 的 local name）。")
    label: str = Field("", description="rdfs:label；留空时显示 id。")
    labels: list[EditModelLabel] | None = Field(
        None,
        description="rdfs:label 全量语言变体（只读补充，#434）；保存时逐语言对齐。",
    )
    altLabels: list[str] = Field(
        default_factory=list,
        description="skos:altLabel 文本（去重，不回落短名；#420）。无别名时为空数组。",
    )
    domain: str | None = Field(None, description="定义域类短名；null 表示不限制。")
    range: str | None = Field(
        None,
        description="值域类短名；null 表示不限制。沿 rdfs:subPropertyOf 回填最近声明（#420 R3）。",
    )
    parent: str | None = Field(
        None,
        description=(
            "range 的来源属性短名（#420 R3）。直接声明 range 时为 null；"
            "range 继承自父属性时给出父属性，便于核对回填依据。"
        ),
    )
    characteristics: list[str] = Field(
        default_factory=list,
        description=(
            "OWL 属性特征短名列表，如 functional / inverse-functional / transitive / "
            "symmetric / asymmetric / reflexive / irreflexive。"
        ),
    )
    inverseOf: str | None = Field(
        None,
        description=(
            "逆属性短名（#117）。改前会删净两向声明，写回时一对属性只保留一个方向；"
            "null 表示不声明逆属性。目标必须是另一个已声明的对象属性。"
        ),
    )


class EditModelDefinedClass(BaseModel):
    """模板定义类：X ≡ baseClass ⊓ ∃property.valueClass（#117 阶段 3）。"""

    name: str = Field(..., description="定义类短名（必须出现在 classes 中）。")
    baseClass: str = Field(..., description="交集第一项的具名基类短名。")
    property: str = Field(..., description="存在量词的对象属性短名。")
    valueClass: str = Field(..., description="存在量词的值类短名。")


class EditModelDataProp(BaseModel):
    """数据属性：id / label / labels / altLabels / domain / range / parent。"""

    id: str = Field(..., description="数据属性短名（IRI 的 local name）。")
    label: str = Field("", description="rdfs:label；留空时显示 id。")
    labels: list[EditModelLabel] | None = Field(
        None,
        description="rdfs:label 全量语言变体（只读补充，#434）；保存时逐语言对齐。",
    )
    altLabels: list[str] = Field(
        default_factory=list,
        description="skos:altLabel 文本（去重，不回落短名；#420）。无别名时为空数组。",
    )
    domain: str | None = Field(None, description="定义域类短名；null 表示不限制。")
    range: str | None = Field(
        None,
        description=(
            "字面量类型短名，如 string / integer / decimal / boolean / dateTime。"
            "沿 rdfs:subPropertyOf 回填最近声明（#420 R3）。"
        ),
    )
    parent: str | None = Field(
        None,
        description=(
            "range 的来源属性短名（#420 R3）。直接声明 range 时为 null；"
            "range 继承自父属性时给出父属性，便于核对回填依据。"
        ),
    )


class EditModelAssertion(BaseModel):
    """个体断言：属性取值（对象属性 → IRI 短名；数据属性 → 字面量）。"""

    prop: str = Field(..., description="属性短名（对象属性或数据属性）。")
    value: str = Field(
        ...,
        description="属性值：isObject=true 时填个体短名，false 时填字面量文本。",
    )
    isObject: bool = Field(
        False,
        description="true=对象属性（value 按个体 IRI 解析）；false=数据属性（value 按字面量写入）。",
    )


class EditModelIndividual(BaseModel):
    """个体：id / label / labels / altLabels / types（类型断言）/ assertions（属性断言）。"""

    id: str = Field(..., description="个体短名（IRI 的 local name）。")
    label: str = Field("", description="rdfs:label；留空时显示 id。")
    labels: list[EditModelLabel] | None = Field(
        None,
        description="rdfs:label 全量语言变体（只读补充，#434）；保存时逐语言对齐。",
    )
    altLabels: list[str] = Field(
        default_factory=list,
        description="skos:altLabel 文本（去重，不回落短名；#420）。无别名时为空数组。",
    )
    types: list[str] = Field(
        default_factory=list,
        description="rdf:type 的类短名列表；至少应包含一个类。",
    )
    assertions: list[EditModelAssertion] = Field(
        default_factory=list,
        description="属性断言列表；保存时逐条写入 A-box。",
    )


class EditModelShapeProperty(BaseModel):
    """SHACL 形状的一条属性约束（#420 R1）。"""

    path: str = Field(..., description="sh:path 的简单 IRI 短名；路径表达式跳过。")
    minCount: int = Field(0, description="sh:minCount；缺省按 SHACL 语义为 0。")
    maxCount: int | None = Field(
        None,
        description="sh:maxCount；null 表示不限制。",
    )


class EditModelShape(BaseModel):
    """SHACL 具名 NodeShape（#420 R1，只读）。"""

    shape: str = Field(..., description="形状短名（sh:NodeShape 的主语）。")
    targetClass: str | None = Field(
        None,
        description="sh:targetClass 短名；多个时取排序后的第一个，未声明为 null。",
    )
    properties: list[EditModelShapeProperty] = Field(
        default_factory=list,
        description="sh:property 列表；简单 IRI 路径，按 path 排序。",
    )


class EditModelDisjoint(BaseModel):
    """具名互斥公理：a owl:disjointWith b（#112）。"""

    a: str = Field(..., description="互斥一端的类短名。")
    b: str = Field(..., description="互斥另一端的类短名；两端不能相同。")


class SimulationEdit(BaseModel):
    """只读推演的一条断言改动（#115）。

    推演只操作**断言图副本**：`set` 替换该 (subject, predicate) 的全部取值，
    `add` 追加一条，`remove` 删除匹配的取值；三者都不会触碰活图。
    """

    model_config = ConfigDict(extra="forbid")

    op: Literal["set", "add", "remove"] = Field(
        "set",
        description="set=替换该主体-谓词的全部取值；add=追加；remove=删除匹配取值。",
    )
    subject: str = Field(..., description="主体个体短名（必须已在断言图中存在）。")
    predicate: str = Field(..., description="断言谓词短名，必须指向真实断言（不是派生谓词）。")
    value: Any = Field(..., description="新取值：IRI 短名或字面量（数字 / 布尔 / 字符串）。")
    kind: Literal["literal", "iri"] | None = Field(
        None,
        description="取值类型；省略时按 Python 类型推断（数字 / 布尔为 literal，字符串为 iri）。",
    )


class SimulationRequest(BaseModel):
    """只读推演请求：在断言图副本上施加 edits，重推理后跑一次只读能力（#115）。"""

    model_config = ConfigDict(extra="forbid")

    capability: str = Field(
        ...,
        description="只读能力名：领域通过 QUERY_HANDLERS 注册的只读能力或 property_values。",
    )
    params: dict[str, Any] = Field(
        default_factory=dict,
        description="能力参数，与 POST /api/domains/current/capabilities/query 的 params 同形。",
    )
    edits: list[SimulationEdit] = Field(
        ...,
        min_length=1,
        description="至少一条断言改动；推演只读，不会写回活图或磁盘。",
    )


class EditModel(BaseModel):
    """结构化编辑模型（后端 rdflib 提取 / 重建）。"""

    ontologyName: str = Field("", description="本体显示名（rdfs:label / owl:Ontology label）。")
    namespace: str = Field("", description="本体命名空间 IRI（保存时作为实体 IRI 前缀）。")
    classes: list[EditModelClass] = Field(
        default_factory=list,
        description="类列表（TBox）；保存时整体替换当前本体的类声明。",
    )
    objectProps: list[EditModelObjectProp] = Field(
        default_factory=list,
        description="对象属性列表（TBox）；边连接两个个体或类。",
    )
    dataProps: list[EditModelDataProp] = Field(
        default_factory=list,
        description="数据属性列表（TBox）；值为字面量。",
    )
    individuals: list[EditModelIndividual] = Field(
        default_factory=list,
        description="个体列表（ABox）；包含类型断言与属性断言。",
    )
    shapes: list[EditModelShape] = Field(
        default_factory=list,
        description=(
            "SHACL 具名 NodeShape（只读，#420）。无 SHACL 时为空数组；"
            "形状不参与保存写回，底图里的匿名公理原样保留。"
        ),
    )
    disjoints: list[EditModelDisjoint] | None = Field(
        default=None,
        description=(
            "具名互斥公理 owl:disjointWith（#112）。null / 省略表示不修改底图里的"
            "互斥公理；空数组表示显式删除全部具名互斥对。BNode 匿名公理始终原样保留。"
        ),
    )
    definedClasses: list[EditModelDefinedClass] | None = Field(
        default=None,
        description=(
            "模板定义类 X ≡ A ⊓ ∃p.C（#117 阶段 3）。null / 省略表示不修改底图；"
            "空数组表示显式删除全部模板定义；非模板等价公理始终原样保留。"
        ),
    )


class SaveOntologyRequest(BaseModel):
    """保存编辑结果：mode=new 另存（data/uploads/ → 「导入的本体」只读领域）；mode=overwrite 覆盖当前本体。"""

    model: EditModel = Field(
        ...,
        description="结构化编辑模型；通常取自 GET /api/ontology/edit-model 后在前端修改。",
    )
    filename: str = Field(
        "",
        description=(
            "另存文件名（mode=new 时使用）；仅取 basename，扩展名限 .owl / .rdf / .xml，"
            "缺省补 .owl。mode=overwrite 时忽略。"
        ),
    )
    mode: Literal["new", "overwrite"] = Field(
        "new",
        description="new=另存到 data/uploads/ 并切换为「导入的本体」只读领域；overwrite=覆盖当前已加载本体。",
    )
    reason: str = Field(
        "",
        description="可选：本次保存的原因 / 变更说明，写进本体审计。",
    )
    proposal_id: str = Field(
        "",
        description="可选：触发本次保存的建议编号（建议采纳写盘时由系统填入）。",
    )
    actor_type: str = Field(
        "human",
        description="可选：操作者类型（human / agent），审计用；沿用自报口径，不做身份校验。",
    )
    actor: str = Field(
        "web",
        description="可选：操作者标识（审计用）；沿用自报口径，不做身份校验。",
    )


class MaterialTagsRequest(BaseModel):
    """资料标签更新请求（#622）。"""

    model_config = ConfigDict(extra="forbid")

    tags: list[str] = Field(
        default_factory=list,
        description="资料标签列表；单个标签最多 32 字符，单份资料最多 20 个。",
    )
    epoch: str = Field(
        "",
        description="可选：前端持有的领域 epoch；与当前领域不一致时返回 409，避免把写操作落到切换后的领域。",
    )


# ---------------- 语义抽取与原料评分（#623 / #624） ----------------


class ExtractionPromptsRequest(BaseModel):
    """抽取提示词保存（#623 E2）：整份配置写回当前工作区。"""

    model_config = ConfigDict(extra="forbid")

    config: dict[str, Any] = Field(
        ...,
        description=(
            "提示词配置对象：可编辑段为 `version` / `description` / `category_prompts` / "
            "`scoring_guide` / `rules`（「怎么抽」）；只读段为 `schema` / `contract` / "
            "`output_format`（由框架 schema 与领域 extraction_spec.json 派生，提交不一致会 400）。"
        ),
    )
    epoch: str = Field(
        "",
        description="可选：前端持有的领域 epoch；与当前领域不一致时返回 409。",
    )


class ExtractionPromptsPreviewRequest(BaseModel):
    """抽取提示词预览（#623 E2）：只读，可带未保存的编辑值与资料选择。"""

    model_config = ConfigDict(extra="forbid")

    config: dict[str, Any] | None = Field(
        None, description="可选的提示词配置草稿；不传则用当前工作区生效值。",
    )
    material_ids: list[str] = Field(
        default_factory=list,
        description="可选：要拼进提示词资料片段的资料编号列表；空数组表示全部资料。",
    )


class ExtractionScoringRequest(BaseModel):
    """原料评分配置保存（#624）：权重 / 阈值 / 标签的全量或局部覆盖。"""

    model_config = ConfigDict(extra="forbid")

    config: dict[str, Any] = Field(
        ...,
        description=(
            "评分配置对象：`weights`（D1–D5，默认 0.2/0.2/0.15/0.2/0.25）、"
            "`thresholds`（recommend=75 / manual=45）、`labels`，以及来源可靠性 / "
            "业务关联度 / 知识增量性映射表；三层合并：框架默认 → 领域包 → 工作区。"
        ),
    )
    epoch: str = Field(
        "",
        description="可选：前端持有的领域 epoch；与当前领域不一致时返回 409。",
    )


class ExtractionScoringPreviewRequest(BaseModel):
    """原料评分预览（#624）：按草稿或生效配置对样例条目重算，不落盘。"""

    model_config = ConfigDict(extra="forbid")

    config: dict[str, Any] | None = Field(
        None, description="可选的评分配置草稿；不传则用当前工作区生效值。",
    )
    items: list[dict[str, Any]] = Field(
        default_factory=list,
        description="可选：样例原料条目数组；不传则取草稿中的前 20 条。",
    )


class ExtractionBatchRequest(BaseModel):
    """原料批量流转 / 改判（#623 E11 / #624）：人工处置入口。"""

    model_config = ConfigDict(extra="forbid")

    items: list[dict[str, Any]] = Field(
        default_factory=list,
        description=(
            "按条指定操作：每项含 `extract_id`、`action`（或目标状态 raw / reviewed / "
            "adopted / discarded / stale / superseded）、可选 `human_disposition` 与 `reason`。"
        ),
    )
    extract_ids: list[str] = Field(
        default_factory=list,
        description="批量动作作用的原料编号列表（与 items 二选一）。",
    )
    action: str = Field(
        "",
        description="统一动作 / 目标状态；stale 三处置：重抽覆盖（supersede）/ 确认仍有效（confirm_valid）/ 不再适用（discard）。",
    )
    human_disposition: str = Field(
        "",
        description="可选：人工处置词（如 通过 / 拒绝）；与机器标签相左时写 disposition_changed 事件。",
    )
    reason: str = Field("", description="可选：处置 / 改判理由。")
    epoch: str = Field(
        "",
        description="可选：前端持有的领域 epoch；与当前领域不一致时返回 409。",
    )
