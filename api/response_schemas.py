"""API 响应模型（只用于 OpenAPI 文档，不做运行时校验）。

为什么与请求模型分开：
    `schemas.py` 是请求模型，这里是响应模型。两份放在一起会让
    `tests/test_openapi.py` 的「所有组件字段都有说明」检查语义变模糊
    （分不清是漏写请求说明还是响应说明），也让维护者在改请求形状时
    误以为响应形状跟着变。

为什么用 `responses={"model": ...}` 而不是 `response_model=`：
    `response_model=` 会触发 Pydantic 序列化，把返回值里模型没声明的
    字段裁掉；本项目多数端点的返回形状由运行期领域决定（领域可热切换），
    用 `response_model` 等于静默改变接口行为。这里的模型只挂进规范，
    不改任何运行时返回值。

字段说明一律中文，与请求模型同一条约定：文档的单一事实源是 OpenAPI。
"""

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class OpenEnvelope(BaseModel):
    """开放对象：返回形状由当前领域决定，不在这里冻结字段。

    `extra="allow"` 让组件 schema 显示为「对象 + 允许额外字段」，并在
    Swagger UI / 工作台里保留一句中文说明——比 `dict[str, Any]` 只得到
    一个空白对象更可读。
    """

    model_config = ConfigDict(
        extra="allow",
        json_schema_extra={
            "description": (
                "开放对象：返回形状由当前领域决定，不在此冻结字段。"
                "当前形状可结合 GET /api/health 的 contract 与 "
                "GET /api/domains/current/entities/schema 判断。"
            )
        },
    )


class ErrorResponse(BaseModel):
    """统一错误体：所有业务错误码（400 / 404 / 408 / 501）复用。"""

    detail: str | dict[str, Any] = Field(
        ...,
        description=(
            "错误说明；多数端点直接给出中文文本，SPARQL 超时等场景为结构化对象"
            "（如 error / kind / limit_ms / hint）。"
        ),
    )
    status_code: int | None = Field(
        None,
        description="业务错误码；与 HTTP 状态码一致，便于客户端分支与日志检索。",
    )
    extra: dict[str, Any] | None = Field(
        None,
        description="附加上下文（如超时阈值、冲突项清单）；多数错误不带。",
    )


# ---------------- 系统 / 领域状态 ----------------

class EntitySchemaSummary(BaseModel):
    """领域实体 schema 的一句话摘要（health / contract 用）。"""

    class_name: str = Field(
        ...,
        alias="class",
        description="实体对应的类短名。",
    )
    fields: list[str] = Field(
        default_factory=list,
        description="实体字段名列表；完整字段类型与必填项见 GET /api/domains/current/entities/schema。",
    )


class HealthContract(BaseModel):
    """适配器契约探针：领域声明了什么、还缺什么、当前可查询 / 变更什么。"""

    missing: list[str] = Field(
        default_factory=list,
        description="领域未声明且未实现的契约方法名；空列表表示契约完整。",
    )
    declared: list[str] | None = Field(
        None,
        description="领域通过 CAPABILITIES 声明的能力名列表；未声明时为 null。",
    )
    dangling: list[str] = Field(
        default_factory=list,
        description="声明了却没有落点的能力名；加载器本应拒绝，此处用于排查运行期手动换上的适配器。",
    )
    query_kinds: list[str] = Field(
        default_factory=list,
        description=(
            "当前 POST /api/domains/current/capabilities/query 可用的只读能力"
            "（框架内置 ∪ 领域 QUERY_HANDLERS，按领域声明过滤）。"
        ),
    )
    apply_kinds: list[str] = Field(
        default_factory=list,
        description=(
            "当前 POST /api/domains/current/capabilities/apply 可用的变更能力"
            "（框架内置 ∪ 领域 APPLY_HANDLERS，按领域声明过滤）。"
        ),
    )
    entity_schema: EntitySchemaSummary | None = Field(
        None,
        description="实体 schema 摘要（类 + 字段名）；领域未声明 ENTITY_SCHEMA 时为 null。",
    )


class HealthCounts(BaseModel):
    """领域可选统计；领域没有对应方法时统一为 0。"""

    agents: int = Field(0, description="当前领域的智能体个体数；领域未提供 agents() 时为 0。")
    tasks: int = Field(0, description="当前领域的任务个体数；领域未提供 tasks() 时为 0。")
    capabilities: int = Field(0, description="能力类个体数；领域未配置 capability_class 时为 0。")
    constraints: int = Field(0, description="约束类个体数；领域未配置 constraint_class 时为 0。")
    assignments: int = Field(0, description="分配缓存中的任务数；领域未提供 assignments 时为 0。")
    inferred_triples: int = Field(
        0,
        description=(
            "推理新增三元组数（集合差 set(g) - set(asserted)，与 /guide、/ontology "
            "同源）；BNode 重标识时不再用 len(g)-len(raw) 减法口径。"
        ),
    )


class RuntimeFlags(BaseModel):
    """运行开关状态（#733）：只报状态，不报令牌明文、路径白名单与绝对路径。"""

    team_p1_enabled: bool = Field(
        ...,
        description=(
            "团队设置 P1 是否启用（直接取 team_p1_enabled()，与团队视图同源）；"
            "未启用时团队设置只读。"
        ),
    )
    remote_mode: bool = Field(
        ...,
        description="是否以远程模式运行（ONTOLOGY_REMOTE_MODE）；开启时写操作需要 token。",
    )
    admin_token_configured: bool = Field(
        ...,
        description="是否已配置 ADMIN_TOKEN；只报是否配置，不返回令牌内容。",
    )
    auth_mode: str = Field(
        ...,
        description=(
            "鉴权方式：local（本机可信）/ token（双 token）/ "
            "remote-missing-token（远程模式缺令牌，理论异常态）。"
        ),
    )


class HealthResponse(BaseModel):
    """健康检查：服务状态、本体版本、脏标记与当前领域契约。"""

    model_config = ConfigDict(
        extra="allow",
        json_schema_extra={"description": "健康检查结果；领域可追加自己的统计字段。"},
    )

    status: str = Field(..., description="服务状态；正常时固定为 ok。")
    ontology: str = Field(..., description="当前本体文件名。")
    system_version: str = Field(
        ...,
        description=(
            "系统发版版本（与 git tag / pyproject.toml 一致）；回归记录的「版本」"
            "字段应当填这个，一轮一个值、可跨轮比较。"
        ),
    )
    ontology_version: str = Field(
        ...,
        description="本体版本：优先 owl:versionInfo，未配置时回退文件 mtime。与发版号无关。",
    )
    loaded_at: str | None = Field(None, description="当前领域/引擎的加载时刻（ISO 8601）。")
    reasoner: str = Field(..., description="推理器摘要，如 OWL 2 RL (owlrl)。")
    domain: str = Field(..., description="当前领域包名。")
    contract: HealthContract = Field(..., description="适配器契约探针与当前可用的查询 / 变更能力。")
    dirty: bool = Field(..., description="当前领域是否有尚未落盘的变更。")
    pending_changes: int = Field(..., description="尚未落盘的变更条数。")
    changelog: list[dict[str, Any]] = Field(
        default_factory=list,
        description="最近 5 条变更记录（操作类型、参数、落盘文件等）。",
    )
    agents: int = Field(0, description="智能体个体数（领域可选统计）。")
    tasks: int = Field(0, description="任务个体数（领域可选统计）。")
    assignments: int = Field(0, description="分配缓存中的任务数（领域可选统计）。")
    counts: HealthCounts = Field(..., description="按语义配置汇总的统计。领域可在此追加字段。")
    runtime_flags: RuntimeFlags = Field(
        ...,
        description="运行开关状态（团队 P1 / 远程模式 / 鉴权方式）；只报状态不报值。",
    )
    rules: dict[str, Any] | None = Field(
        None,
        description=(
            "激活时规则层（rules/*.ttl）的执行报告：哪个文件、什么错、是否触顶、"
            "物化/规则耗时与产出条数。领域无规则文件时为 null。"
            "规则失败不阻断激活——这里带诊断地降级，供 /api/health 直接暴露。"
        ),
    )


class OntologyStatusResponse(BaseModel):
    """本体状态与两端一致性判据。"""

    model_config = ConfigDict(
        extra="allow",
        json_schema_extra={"description": "本体状态；领域可追加自己的状态字段。"},
    )

    ontology: str = Field(..., description="当前本体文件名。")
    mode: str = Field(
        ...,
        description=(
            "运行模式：default=预置领域；imported=当前服务的是导入的本体"
            "（框架内置只读领域）；generic=旧版通用模式（保留兼容）。"
        ),
    )
    extensions_dir: str | None = Field(None, description="extensions/ 增量目录；领域未配置时为 null。")
    baseline_file_hash: str = Field(
        ...,
        description="基线内容哈希（核心 .owl + extensions/ 全部文件），用于两端一致性比对。",
    )
    dirty: bool = Field(..., description="当前领域是否有尚未落盘的变更。")
    pending_changes: int = Field(..., description="尚未落盘的变更条数。")
    changelog: list[dict[str, Any]] = Field(
        default_factory=list,
        description="最近 5 条变更记录。",
    )
    last_commit: str | None = Field(None, description="最近一次落盘/提交的标识；无记录时为 null。")
    assignments: int = Field(0, description="分配缓存中的任务数（领域可选统计）。")
    loaded_at: str | None = Field(None, description="当前领域/引擎的加载时刻（ISO 8601）。")


# ---------------- 领域图 / 通用查询 ----------------

class GraphGroupsResponse(BaseModel):
    """领域声明的图谱分组。"""

    groups: dict[str, list[str]] = Field(
        default_factory=dict,
        description="分组名 → 该组（含子类）个体短名列表；领域未声明 graph_groups 时为空对象。",
    )


class SparqlResultsResponse(BaseModel):
    """SPARQL 结果：SELECT 行列表或 ASK 布尔。"""

    results: list[dict[str, Any]] = Field(
        default_factory=list,
        description="SELECT 结果行列表；键为 SPARQL 变量名，IRI 值已转成短名。",
    )
    askAnswer: bool | None = Field(
        None,
        description="ASK 查询的布尔结果；SELECT 查询时为空。",
    )


class QueryVisualResponse(BaseModel):
    """SPARQL 结果 + 图谱命中集合（#374）。"""

    results: list[dict[str, Any]] = Field(
        default_factory=list,
        description="SELECT 结果行列表；键为 SPARQL 变量名，IRI 值已转成短名。",
    )
    askAnswer: bool | None = Field(
        None,
        description="ASK 查询的布尔结果；SELECT 查询时为空。",
    )
    nodes: list[str] = Field(
        default_factory=list,
        description="命中且存在于当前图谱的节点 id（短名）；ASK 时为空。",
    )
    edges: list[str] = Field(
        default_factory=list,
        description=(
            "命中且存在于当前图谱的边 id（形如 `源--谓词--目标`）。"
            "SPARQL 只返回投影变量：谓词写成常量、或 s/p/o 未全投影时为空，属预期行为。"
        ),
    )
    row_count: int = Field(0, description="结果行数。")
    unmapped: list[dict[str, str]] = Field(
        default_factory=list,
        description="无法映射到图的值（字面量 / 空节点）：`{var, value, reason}`。",
    )


class CqExplainResponse(BaseModel):
    """CQ 单题四步轨迹（#389）。只读，不写评估历史 / 审计 / 题目状态。"""

    id: str | None = Field(None, description="题目 id。")
    cq: str | None = Field(None, description="题干。")
    state: str = Field(..., description="结论：pass / fail / cannot_tell / not_tested。")
    query: str = Field("", description="本次执行的 SPARQL 断言。")
    expect_source: str = Field("case", description="期望来源：case（题面）/ override（试跑台覆盖）。")
    detail: dict[str, Any] = Field(default_factory=dict, description="判分明细（expect / actual / missing 等）。")
    steps: list[dict[str, Any]] = Field(
        default_factory=list,
        description=(
            "四步轨迹：assertion（按什么判定）/ query（命中什么）/ "
            "compare（期望与实际差异）/ conclusion（结论）。"
        ),
    )
    proofs: list[dict[str, Any]] = Field(
        default_factory=list,
        description=(
            "三元组形态结果的结构化证明（最多 5 条）：mode=asserted 表示本体直接声明；"
            "非三元组结果不生成，避免伪造依据。"
        ),
    )


class IndividualsResponse(BaseModel):
    """指定类的个体列表。"""

    class_name: str = Field(
        ...,
        alias="class",
        description="查询的类短名（原样回显）。",
    )
    individuals: list[str] = Field(
        default_factory=list,
        description=(
            "该类（含子类展开）的全部个体短名；类存在但没有个体时为空列表，"
            "名称解析不到 / 有歧义返回 400（#120）。"
        ),
    )


class ClassItem(BaseModel):
    """类层次中的一项。"""

    name: str = Field(..., description="类短名。")
    label: str = Field(..., description="rdfs:label；未配置时回落到短名。")
    parent: str | None = Field(
        None,
        description="直接父类短名；null 表示顶层类（或未声明父类）。",
    )


class ClassesResponse(BaseModel):
    """全部类层次。"""

    classes: list[ClassItem] = Field(
        default_factory=list,
        description="类列表；parent 字段可用于构造类树。",
    )


class TypesResponse(BaseModel):
    """个体推理后的类型列表。"""

    individual: str = Field(..., description="查询的个体短名（原样回显）。")
    types: list[str] = Field(
        default_factory=list,
        description="断言类型与推理结论的并集（短名，已排序）。",
    )


class PropertyValuesResponse(BaseModel):
    """主体-属性取值列表。"""

    subject: str = Field(..., description="主体个体短名（原样回显）。")
    property: str = Field(..., description="查询的属性短名（原样回显）。")
    values: list[str] = Field(
        default_factory=list,
        description="属性值列表；对象属性值转成个体短名，属性不存在时为空列表。",
    )


class CqEvidenceItem(BaseModel):
    """CQ 定位到的一条本体证据。"""

    item: str = Field(..., description="承载条目的短名。")
    label: str = Field(..., description="条目的 rdfs:label；没有时回落到短名。")
    field: str = Field(..., description="命中的属性短名（如 statement / comment）。")
    kind: str = Field(
        ...,
        description="字段语义分类：conclusion=结论性（白名单），description=描述性。",
    )
    text: str = Field(..., description="命中的字面量全文。")
    matched: str = Field(..., description="本条证据命中的最长锚点。")


class CqLocateCounts(BaseModel):
    """证据条数与语义分类计数。"""

    total: int = Field(..., description="证据总条数。")
    conclusion: int = Field(..., description="结论性字段命中条数。")
    description: int = Field(..., description="描述性字段命中条数。")


class CqLocateResponse(BaseModel):
    """CQ 依据定位结果（只读，不落库）。"""

    anchors: list[str] = Field(
        default_factory=list,
        description="题干里命中的本体术语（最长匹配后，长的在前）。空列表表示未匹配到术语。",
    )
    anchor_sources: dict[str, str] = Field(
        default_factory=dict,
        description="每个锚点的词源：label / localname / token / enum（#161）。",
    )
    coverage: str = Field(
        ...,
        description=(
            "机器可判形态：no_anchors=未匹配到术语（不是缺口）；gap=有锚点但 0 条证据；"
            "scattered=命中 >5 条且无结论性字段（有实无名）；"
            "has_candidates=其余情况，证据由人判断。"
        ),
    )
    evidence: list[CqEvidenceItem] = Field(
        default_factory=list,
        description="命中的字面量证据；同一 (item, field, text) 只出现一次。",
    )
    counts: CqLocateCounts = Field(..., description="证据计数。")
    hint: str = Field(
        ...,
        description="只报事实（命中多少条 / 几条结论性字段），不判「可答 / 不可答」。",
    )


class CqAxiomItem(BaseModel):
    """条目的一条出边（公理）。"""

    predicate: str = Field(..., description="谓词的可读写法（有前缀绑定则用 qname，否则完整 IRI）。")
    object: str = Field(..., description="宾语的可读写法；字面量直接给文本，IRI 给 qname / 完整 IRI。")
    literal: bool = Field(..., description="宾语是否为字面量；true 时 object 是文本值。")


class CqAxiomsResponse(BaseModel):
    """按条目取公理（只读，不进审计、不落盘）。"""

    item: str = Field(..., description="解析后的完整 IRI。")
    label: str = Field(..., description="条目的 rdfs:label；没有时回落到短名。")
    count: int = Field(..., description="以该条目作主语的公理条数（不含匿名节点展开）。")
    axioms: list[CqAxiomItem] = Field(
        default_factory=list,
        description="条目作主语的全部出边；按谓词 / 宾语稳定排序。",
    )
    turtle: str = Field(
        ...,
        description="图内公理还原的 Turtle 片段（含匿名节点展开），与源文件排版可能有差异。",
    )


# ---------------- 本体加载 / 保存 / 导出 ----------------

class OntologyLoadResponse(BaseModel):
    """上传并加载本体的结果。"""

    status: str = Field(..., description="固定为 ok；失败时不会返回 200。")
    path: str = Field(..., description="上传文件在 data/uploads/ 下的保存路径。")
    domain: str | None = Field(None, description="导入后激活的领域标识；当前固定为 imported。")
    display_name: str | None = Field(None, description="导入后激活领域的展示名；当前为「导入的本体」。")
    format: str | None = Field(
        None,
        description=(
            "实际解析用的 RDF 格式（rdflib 口径）：xml / turtle / nt / n3 / json-ld。"
            "上传副本统一存成 source.owl，扩展名不代表内容（#405）。"
        ),
    )
    triples_before: int = Field(..., description="加载后原始断言图的三元组数（物化前）。")
    classes: int = Field(..., description="加载后识别到的类数量。")
    individuals: int = Field(
        ...,
        description=(
            "加载后识别到的业务个体数量：显式 NamedIndividual ∪ 以业务类为 "
            "rdf:type 的具名主语（与 /api/infer、说明页同一口径，#121）。"
        ),
    )


class OntologySourceResponse(BaseModel):
    """当前本体原始文本（格式可能是 RDF/XML / Turtle / JSON-LD 等）。"""

    filename: str = Field(..., description="当前本体文件名（导入态含上传副本的 uuid 前缀，用于排查对账）。")
    display_name: str = Field(
        ...,
        description="给用户看的文件名：去掉上传副本的 uuid 前缀（#132）；标题与下载名用它。",
    )
    format: str = Field(
        ...,
        description="实际格式（rdflib 口径）：xml / turtle / nt / n3 / json-ld；原样备份据此选 MIME。",
    )
    media_type: str = Field(..., description="该格式的 MIME，原样备份下载用。")
    extension: str = Field(..., description="该格式的默认扩展名（如 .ttl），文件名缺扩展名时兜底。")
    content: str = Field(..., description="原始文本（未物化，逐字回读，不重新序列化）。")


class GraphNode(BaseModel):
    """物化图中的一个节点。"""

    id: str = Field(..., description="节点短名（IRI 的 local name）。")
    label: str = Field(..., description="人类可读标签。")
    type: str = Field(..., description="节点类别：class / individual。")
    types: list[str] = Field(
        default_factory=list,
        description="节点关联的类短名（个体为 rdf:type，类为父类）。",
    )


class GraphEdge(BaseModel):
    """物化图中的一条边。"""

    id: str = Field(..., description="边标识（source--谓词--target），用于前端去重。")
    source: str = Field(..., description="起点节点短名。")
    target: str = Field(..., description="终点节点短名。")
    label: str = Field(..., description="边标签：业务谓词短名，或 subClassOf / rdf:type 等结构谓词。")
    kind: str | None = Field(None, description="边类别；structure 表示类层级/实例归类等结构边。")
    provenance: str | None = Field(
        None,
        description="来源：asserted=原始断言；inferred=推理新增。",
    )


class GraphData(BaseModel):
    """一张物化图的节点与边。"""

    nodes: list[GraphNode] = Field(default_factory=list, description="节点列表。")
    edges: list[GraphEdge] = Field(default_factory=list, description="边列表。")


class MaterializedStats(BaseModel):
    """物化统计。"""

    triples_source: int = Field(0, description="源文件解析后的断言三元组数（不含会话断言与运行时夹具）。")
    triples_asserted: int = Field(..., description="断言图三元组数（源文件 + 会话断言 + 运行时夹具）。")
    asserted_in_graph: int = Field(
        0,
        description="断言图与物化图的交集（入图断言）；asserted_in_graph + inferred_added = triples_materialized。",
    )
    triples_materialized: int = Field(..., description="物化后完整图三元组总数。")
    inferred_added: int = Field(
        ...,
        description=(
            "推理新增三元组数（集合差 set(g) - set(asserted)）；与 /health、/guide 同源。"
            "BNode 重标识时 raw 不是 g 的子集，不能用 len(g)-len(raw) 或 len(g)-len(asserted) 替代。"
        ),
    )


class MaterializedResponse(BaseModel):
    """物化 diff：原始断言图 + 推理新增图 + 统计。"""

    stats: MaterializedStats = Field(..., description="三元组数量统计。")
    asserted: GraphData = Field(..., description="原始断言图（含类层级与实例归类等结构边）。")
    inferred: GraphData = Field(..., description="推理新增图（不含结构边，避免淹没真实推理结论）。")


class SaveStats(BaseModel):
    """保存后的推理统计。"""

    triples_before: int = Field(..., description="保存后的原始断言三元组数（物化前）。")
    triples_after: int = Field(..., description="保存后物化三元组数。")
    inferred_added: int = Field(
        ...,
        description="推理新增三元组数（集合差 set(g) - set(asserted)，与 /health、/guide 同源）。",
    )
    classes: int = Field(..., description="保存后类数量。")
    individuals: int = Field(
        ..., description="保存后业务个体数量（口径同 /api/infer 与说明页）。"
    )


class DroppedAxiom(BaseModel):
    """保存时因实体被删除而一并裁掉的公理（#112）。"""

    predicate: str = Field(..., description="被裁掉的公理谓词，目前为 owl:disjointWith。")
    a: str = Field(..., description="公理主语类短名。")
    b: str = Field(..., description="公理宾语类短名。")


class InverseImpactPair(BaseModel):
    """被删除的逆属性对。"""

    a: str = Field(..., description="逆属性一端的对象属性短名。")
    b: str = Field(..., description="逆属性另一端的对象属性短名。")


class InverseImpact(BaseModel):
    """删除逆属性对后影响的既有推理结论（#117 阶段 2）。"""

    removed_pairs: list[InverseImpactPair] = Field(
        default_factory=list, description="本次删除的逆属性对；未改逆属性时为空。",
    )
    inferred_triples: int = Field(
        0, description="随这些公理消失的既有推理结论条数（物化图 − 断言图，实测）。",
    )


class OntologySaveResponse(BaseModel):
    """保存编辑模型的结果。"""

    status: str = Field(..., description="固定为 ok；失败时不会返回 200。")
    path: str = Field(..., description="写入的本体文件路径。")
    filename: str = Field(..., description="写入的文件名（mode=new 时带随机后缀）。")
    mode: str = Field(..., description="保存模式：new=另存到 data/uploads/；overwrite=覆盖当前本体。")
    stats: SaveStats = Field(..., description="保存后按引擎统计的三元组与类/个体数量。")
    dropped_axioms: list[DroppedAxiom] = Field(
        default_factory=list,
        description="因删除类而一并裁掉的具名互斥公理；为空表示没有公理受影响。",
    )
    inverse_impact: InverseImpact = Field(
        default_factory=InverseImpact,
        description="删除逆属性对影响的既有推理结论；未改逆属性时 inferred_triples=0。",
    )
    materialized: MaterializedResponse = Field(..., description="保存后重新物化的完整 diff。")


class OntologyReloadResponse(BaseModel):
    """热重载本体的结果。"""

    status: str = Field(..., description="固定为 ok；失败时不会返回 200。")
    loaded: str = Field(..., description="重新加载的本体文件名。")
    triples: int = Field(..., description="重载后完整图三元组数（含推理结论）。")
    individuals: int = Field(
        ..., description="重载后业务个体数量（口径同 /api/infer 与说明页）。"
    )
    elapsed_ms: float = Field(..., description="本次重载 + 推理耗时（毫秒）。")


# ---------------- 领域管理 ----------------

class DomainReloadResponse(BaseModel):
    """L2 领域重载结果。"""

    status: str = Field(..., description="固定为 ok；失败时保留旧领域并返回 400。")
    domain: str = Field(..., description="重载后的当前领域包名。")
    loaded_at: str = Field(..., description="领域加载时刻（ISO 8601）。")
    triples: int = Field(..., description="重载后完整图三元组数。")


class DomainActivateResponse(BaseModel):
    """L3 领域切换结果。"""

    status: str = Field(..., description="固定为 ok；失败时保留旧领域并返回 400。")
    domain: str = Field(..., description="切换后的当前领域包名。")
    loaded_at: str = Field(..., description="领域加载时刻（ISO 8601）。")
    capabilities: list[str] = Field(
        default_factory=list,
        description="新领域声明的能力清单；未声明时为空列表。",
    )
    triples: int = Field(..., description="切换后完整图三元组数。")


class DescribeTriple(BaseModel):
    """describe 子图中的一条三元组（#144）。"""

    subject: str = Field(..., description="主语完整 IRI。")
    predicate: str = Field(..., description="谓词完整 IRI。")
    object: str = Field(..., description="宾语：IRI 全文，或字面量的字面值。")
    object_kind: str = Field(..., description="宾语类型：iri / literal。")
    object_datatype: str | None = Field(None, description="字面量的数据类型 IRI；非字面量为空。")
    object_language: str | None = Field(None, description="字面量的语言标签；无则为空。")


class OntologyDescribeResponse(BaseModel):
    """节点 / 关系的原始三元组（#144）：只读 describe 子图。"""

    iri: str = Field(..., description="解析后的主语完整 IRI（短名会在此展开）。")
    local_name: str = Field(..., description="主语的局部名，方便与 OWL 文件里的 ID 对应。")
    count: int = Field(..., description="子图三元组条数（= triples 长度）。")
    triples: list[DescribeTriple] = Field(..., description="结构化三元组列表，供关系精确定位。")
    ntriples: str = Field(..., description="子图的 N-Triples 文本（含对象属性与字面量）。")
    rdfxml: str = Field(
        ...,
        description="子图的 RDF/XML 文本（与「OWL 源码」同格式，保留命名空间前缀与缩进）。",
    )
