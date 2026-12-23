/**
 * 后端 REST 封装：本体推理 API（FastAPI :8000）
 * 开发期经 Vite proxy 转发（/api → http://127.0.0.1:8000）。
 */

import type { GraphLayoutConfig } from '../lib/graphLayout/types';

export interface GraphNode {
  id: string;
  label: string;
  type: 'class' | 'individual' | 'property' | string;
  /** 个体 → 所属类型（rdf:type）；类 → 父类（rdfs:subClassOf）的短名列表 */
  types?: string[];
}

export interface GraphEdge {
  id: string;
  source: string;
  target: string;
  label: string;
  provenance?: 'asserted' | 'inferred';
  /** structure：类层级 / 实例归类的结构边（前端画虚线单独上色）；缺省=业务边 */
  kind?: 'structure' | 'asserted' | 'inferred';
}

export interface GraphData {
  nodes: GraphNode[];
  edges: GraphEdge[];
  /** 领域图谱口径统计（#646）：连线与三元组分开报数，不混用单位。 */
  stats?: GraphStats;
}

export interface GraphStats {
  /** 源文件解析断言数（与物化 stats.triples_source 同源） */
  declared_file?: number;
  /** 断言图加载数（含运行时夹具） */
  loaded?: number;
  asserted_in_graph?: number;
  /** 去重推理边数（与三元组口径不同） */
  inferred_edges?: number;
  /** 推理三元组数 */
  inferred_triples?: number;
  total?: number;
  /** 画布连线数（去重边） */
  edges?: number;
}

/**
 * 领域声明的图谱分组（GET /api/domains/current/ontology/graph-groups）。
 *
 * 分组是**领域**的展示约定（`config.json` 的 `graph_groups`：组名 → 类键），
 * 不是框架概念——前端因此不猜任何类名，只按这份声明上色、出图例。
 * 未声明的领域拿到空数组，回落到按 类/个体 两色渲染。
 */
export interface GraphGroup {
  /** 组名（领域自定；前端只当标签与配色键） */
  name: string;
  /** 该组成员所属的类短名 */
  class: string;
  /** 类的 rdfs:label，图例显示用 */
  label: string;
  /** 成员个体短名（后端已按子类收全） */
  members: string[];
}

export interface MaterializedResponse {
  stats: MaterializedStats;
  asserted: GraphData;
  inferred: GraphData;
}

export interface MaterializedStats {
  triples_asserted: number;
  triples_materialized: number;
  inferred_added: number;
  /** #646 统一口径：源文件断言数 / 入图断言数 / 倍数说明 */
  triples_source?: number;
  asserted_in_graph?: number;
  triples_source_note?: string;
}

/** 单条三元组的结构化证明（GET /api/ontology/proof，形状见 reasoner/proof.py） */
export interface ProofResponse {
  mode: 'asserted' | 'derived' | 'unproven';
  rule: string | null;
  axioms: { iri: string; type: string; [k: string]: unknown }[];
  premises: {
    subject: string; predicate: string; object: string; source: string;
  }[];
  conclusion: { subject: string; predicate: string; object: string };
}

/** 节点 / 关系的原始三元组（#144）：describe 子图 + 结构化三元组 */
export interface DescribeTriple {
  subject: string;
  predicate: string;
  object: string;
  object_kind: 'iri' | 'literal';
  object_datatype?: string | null;
  object_language?: string | null;
}

export interface DescribeResponse {
  iri: string;
  local_name: string;
  count: number;
  triples: DescribeTriple[];
  ntriples: string;
  /** 子图 RDF/XML（与「OWL 源码」同格式；旧后端不发时回退 ntriples） */
  rdfxml?: string;
}

export interface InferStats {
  triples_before: number;
  triples_after: number;
  added: number;
  classes: number;
  individuals: number;
}

/** 在线编辑模型（与后端 EditModel 对齐） */
export interface EditModelPayload {
  ontologyName: string;
  namespace: string;
  classes: { id: string; label: string; labels?: { value: string; lang: string | null; datatype?: string | null }[] | null; parent: string | null; description: string }[];
  objectProps: { id: string; label: string; labels?: { value: string; lang: string | null; datatype?: string | null }[] | null; domain: string | null; range: string | null; characteristics: string[]; inverseOf?: string | null }[];
  dataProps: { id: string; label: string; labels?: { value: string; lang: string | null; datatype?: string | null }[] | null; domain: string | null; range: string | null }[];
  individuals: { id: string; label: string; labels?: { value: string; lang: string | null; datatype?: string | null }[] | null; types: string[]; assertions: { prop: string; value: string; isObject: boolean }[] }[];
  /** 具名互斥公理（#112）；省略表示不修改底图，[] 表示显式清空 */
  disjoints?: { a: string; b: string }[];
  /** 模板定义类（#117）；省略表示不修改底图，[] 表示显式清空 */
  definedClasses?: { name: string; baseClass: string; property: string; valueClass: string }[];
}

export interface SaveModelResponse {
  status: string;
  path: string;
  filename: string;
  mode: 'new' | 'overwrite';
  /** 写盘前的自动备份路径（backups/<timestamp>/<文件名>）；另存新文件时为 null */
  backup?: string | null;
  /** 因删除类而一并裁掉的具名互斥公理（#112）；无影响时为空数组 */
  dropped_axioms?: { predicate: string; a: string; b: string }[];
  /** 删除逆属性对影响的既有推理结论（#117）；未改逆属性时 inferred_triples=0 */
  inverse_impact?: {
    removed_pairs: { a: string; b: string }[];
    inferred_triples: number;
  };
  stats: { triples_before: number; triples_after: number; inferred_added: number; classes: number; individuals: number };
  materialized: MaterializedResponse;
}

/** #280：保留结构化 detail，便于前端按 code 做定向提示（如 review_pending）。 */
export class ApiError extends Error {
  status?: number;
  code?: string;
  detail?: unknown;

  constructor(message: string, options: { status?: number; code?: string; detail?: unknown } = {}) {
    super(message);
    this.name = 'ApiError';
    this.status = options.status;
    this.code = options.code;
    this.detail = options.detail;
  }
}

async function request<T>(url: string, options?: RequestInit): Promise<T> {
  const res = await fetch(url, options);
  if (!res.ok) {
    let message = `${res.status} ${res.statusText}`;
    let code: string | undefined;
    let detail: unknown;
    try {
      const body = await res.json();
      const raw = body?.detail;
      if (Array.isArray(raw)) {
        // #327：FastAPI 校验错误是数组；拼成「字段：原因」，避免 [object Object]。
        detail = raw;
        message = raw
          .map((item) => {
            const field = Array.isArray(item?.loc) ? item.loc.slice(1).join('.') : '';
            const reason = item?.msg || item?.message || '';
            return [field, reason].filter(Boolean).join('：');
          })
          .filter(Boolean)
          .join('；') || `${res.status} ${res.statusText}`;
      } else if (raw && typeof raw === 'object') {
        detail = raw;
        code = typeof raw.code === 'string' ? raw.code : undefined;
        message = String(raw.message || raw.error || JSON.stringify(raw));
      } else if (raw) {
        message = String(raw);
      }
    } catch {
      /* 非 JSON 响应 */
    }
    throw new ApiError(message, { status: res.status, code, detail });
  }
  return res.json() as Promise<T>;
}

/** #679：已安装领域详情（列表行 + 详情抽屉共用） */
export interface InstalledDomainDetail {
  name: string;
  display_name?: string;
  /** #736：与仓库 examples/ 同名的内置示例领域 */
  sample?: boolean;
  version?: string | null;
  guide_version?: string | number | null;
  source?: string | null;
  source_kind?: string;
  status?: string;
  health?: {
    ok?: boolean;
    drift?: boolean | null;
    checksum?: string | null;
    actual_checksum?: string | null;
    rules?: Record<string, unknown> | null;
  };
  capabilities?: string[];
  capabilities_count?: number;
  cq_coverage?: { cases?: number; suite?: string };
  last_validated_at?: string | null;
  updated_at?: string | null;
  checksum?: string | null;
  owner_project_id?: string | null;
  current_release?: string | null;
  onto_file?: string | null;
  installed_at?: string | null;
}

/** 领域包状态（GET /api/domains）：当前领域 + 已安装清单 */
export interface DomainInfo {
  current: string;
  /** 对外展示名；「导入的本体」用它替代内部标识 imported（#119） */
  display_name?: string;
  /** 当前领域是否框架内置的「导入的本体」 */
  imported?: boolean;
  /** #736：当前领域是否为内置示例领域 */
  sample?: boolean;
  root: string;
  installed: string[];
  /** #640 P1-1：已安装领域的展示名，下拉用中文名、原始 ID 放 title；#679 扩展读取面字段 */
  installed_details?: InstalledDomainDetail[];
  /** domain=引擎属于领域；generic=加载了自定义本体，领域推理由此不可用 */
  mode: 'domain' | 'generic';
  name: string;
  description?: string;
  onto_path?: string;
  loaded_at?: string;
  capabilities?: string[];
  triples?: number;
}

export interface DomainAuditEntry {
  id?: string;
  timestamp?: string | null;
  action: string;
  package?: string | null;
  version?: string | null;
  actor?: string | null;
  role?: string | null;
  project_id?: string | null;
  artifact_seq?: number | null;
  checksum?: string | null;
  backup_id?: string | null;
  result?: string | null;
  error?: string | null;
  submitted_by?: string | null;
  validated_by?: string | null;
  approved_by?: string | null;
  installed_by?: string | null;
  from_version?: string | null;
  [key: string]: unknown;
}

export interface DomainMaterialFile {
  material_id: string;
  filename: string;
  format?: string;
  sha256?: string;
  tags?: string[];
  convert_status?: string;
}

export interface DomainMaterialsSection {
  materials_id: string | null;
  runtime_materials_id?: string | null;
  release_materials_id?: string | null;
  release_version?: string | null;
  count: number;
  files: DomainMaterialFile[];
  source_project_id?: string | null;
  solidified: boolean;
  runtime_only: boolean;
  error?: string | null;
  note?: string;
}

export interface DomainDetailResponse {
  name: string;
  display_name: string;
  identity: {
    name: string;
    display_name: string;
    sample?: boolean;
    version?: string | null;
    source?: string | null;
    checksum?: string | null;
    owner_project_id?: string | null;
    current_release?: string | null;
    updated_at?: string | null;
    capabilities_count?: number;
    cq_coverage?: { cases?: number; suite?: string };
    last_validated_at?: string | null;
  };
  health: Record<string, unknown>;
  content: {
    files: string[];
    file_count: number;
    onto_file?: string | null;
    capabilities?: string[];
    cq_coverage?: { cases?: number; suite?: string };
  };
  releases: DomainRelease[];
  materials?: DomainMaterialsSection;
  guide: Record<string, unknown> | null;
  audit: DomainAuditEntry[];
  install_records?: DomainAuditEntry[];
  activate_records?: DomainAuditEntry[];
  installed_version?: string | null;
  current_release?: string | null;
  legacyClaim?: boolean;
  legacy_claim?: boolean;
  legacy_project_id?: string | null;
  claimable_projects?: Array<{ id: string; name: string; package_name?: string | null; status?: string }>;
}

export interface DomainRelease {
  version: string;
  previous?: string;
  domain?: string;
  project_id?: string;
  artifact_seq?: number;
  checksum?: string;
  content_id?: string;
  content_ids?: Record<string, string | null>;
  generated_at?: string;
  created_at?: string;
  created_by?: string;
  status?: 'current' | 'available' | 'deprecated' | 'revoked' | 'active' | string;
  installed?: boolean;
  activated?: boolean;
  install_recorded?: boolean;
  pending_activation?: boolean;
  legacy?: boolean;
  deprecated?: boolean;
  revoked?: boolean;
  deprecated_reason?: string | null;
  revoked_reason?: string | null;
  package_zip?: string;
  package_zip_exists?: boolean;
  /** #727：内容来源维度（agent_dev / training_export） */
  content_origin?: string;
  content_origin_label?: string;
}

export interface DomainArtifact {
  artifact_seq: number;
  filename: string;
  size: number;
  sha256: string;
  checksum: string;
  content_id: string;
  idempotency_key?: string | null;
  materials_id?: string | null;
  evidence?: ReviewEvidence[];
  submitted_by: string;
  submitted_at: string;
  source?: string;
  /** #727：内容来源维度（agent_dev / training_export） */
  content_origin?: string;
  content_origin_label?: string;
  idempotent_replay?: boolean;
}

/** #686：kind=material 证据（固定格式；审核跳转项目资料正文） */
export interface ReviewEvidence {
  kind: 'material' | string;
  material_id: string;
  sha256: string;
  locator: string;
  quote: string;
}

/** #686：项目资料快照条目（复用 materials 台账 + project_id / origin / snapshot_path） */
export interface ProjectMaterial extends MaterialItem {
  material_id: string;
  origin?: { kind?: string; domain?: string; source_material_id?: string; [key: string]: unknown };
  snapshot_path?: string | null;
}

export interface ProjectMaterialsResponse {
  project_id: string;
  count: number;
  total?: number;
  materials_id: string | null;
  materials: ProjectMaterial[];
}

export interface ProjectMaterialContentResponse extends MaterialReadResponse {
  project_id?: string;
  material_id?: string;
}

export interface DomainValidationCheck {
  name: string;
  ok: boolean;
  detail?: string;
  expected?: string;
  actual?: string;
  present?: boolean;
}

export interface DomainValidation {
  ok: boolean;
  status: 'installable' | 'fix' | string;
  artifact_seq: number;
  checksum?: string | null;
  content_id?: string;
  materials_id?: string | null;
  materials_count?: number;
  package_name?: string | null;
  declared_version?: string | null;
  checks: DomainValidationCheck[];
  errors: string[];
  fixes: string[];
  validated_by: string;
  validated_at: string;
  info?: Record<string, unknown> | null;
}

export interface DomainReview {
  review_id: string;
  project_id?: string;
  artifact_seq: number;
  decision: 'approve' | 'return' | 'reject' | string;
  comment: string;
  evidence?: ReviewEvidence[];
  reviewed_by: string;
  created_at: string;
}

export interface DomainToken {
  token_id: string;
  project_id: string;
  actor: string;
  /** #696：按智能体粒度记录的 token 归属；旧 token 为 null */
  agent_id?: string | null;
  role_group?: string | null;
  created_at: string;
  expires_at: string;
  last_used_at?: string | null;
  revoked: boolean;
  revoked_at?: string | null;
  expired: boolean;
  active: boolean;
}

export interface DomainSourceInfo {
  kind: string;
  path?: string | null;
  url?: string | null;
  commit?: string | null;
  checkout_commit?: string | null;
  checksum?: string | null;
  last_sync_at?: string | null;
  last_sync_attempt_at?: string | null;
  last_error?: string | null;
  has_snapshot?: boolean;
  has_unsynced_changes?: boolean;
  uses_snapshot_for_install?: boolean;
  converted_from?: string;
  snapshot_dir?: string | null;
  snapshot_files?: string[];
  last_snapshot_at?: string | null;
  sync_state?: string;
}

export interface DomainProjectSummary {
  id: string;
  name: string;
  status: string;
  archived: boolean;
  dev_agent?: string;
  package_name?: string | null;
  source_kind?: string;
  origin?: Record<string, unknown>;
  updated_at?: string | null;
  created_at?: string | null;
  pending_human?: boolean;
  artifact_seq?: number;
  current_artifact_seq?: number | null;
  approved_artifact_seq?: number | null;
  installed_version?: string | null;
  goal?: string;
  last_activity?: string | null;
}

export interface DomainProjectDetail extends DomainProjectSummary {
  goal?: string;
  brief: Record<string, unknown>;
  // #708：7 项可回填字段的锁定 / 来源与最近一次回填结果（均落在项目顶层）
  brief_locks?: string[];
  brief_sources?: Record<string, { kind?: string; material_ids?: string[]; actor?: string; at?: string }>;
  brief_backfill?: { applied?: string[]; skipped?: string[]; at?: string; actor?: string } | null;
  /** #712：运行态配置的 MCP 端点（主机由前端按当前访问地址替换） */
  mcp_endpoint?: string;
  /** #713：上一轮退回 / 拒绝的反馈，用于回灌任务包与交接提示 */
  review_feedback?: {
    artifact_seq?: number;
    decision?: string;
    comment?: string;
    reviewed_by?: string;
    reviewed_at?: string;
    errors?: string[];
    fixes?: string[];
    validation?: { status?: string | null; ok?: boolean | null; errors?: string[]; fixes?: string[] };
    [key: string]: unknown;
  } | null;
  task_packet: Record<string, unknown> | null;
  source_ref?: Record<string, unknown>;
  artifacts: DomainArtifact[];
  validation: DomainValidation | null;
  reviews: DomainReview[];
  releases: DomainRelease[];
  timeline: Array<{ ts: string; action: string; actor: string; result?: string; [key: string]: unknown }>;
  install_records: DomainAuditEntry[];
  tokens: DomainToken[];
  source: DomainSourceInfo;
  materials?: ProjectMaterialsResponse & { manifest?: Record<string, unknown> };
  activated_version?: string | null;
  activate_records?: DomainAuditEntry[];
  team_template?: string;
  team_template_source?: string;
  team_template_locked_at?: string | null;
  active_team_id?: string | null;
  claimed_from_project_id?: string | null;
}

// #691：团队设置（GET/PATCH /team、POST /teams）
export interface TeamRoleView {
  key: string;
  role?: string;
  label: string;
  agent: string;
  agent_id: string;
  agent_key?: string;
  session: string;
  session_id: string;
  token_id?: string | null;
  token_mask?: string | null;
  merged: boolean;
  self_review: boolean;
  last_role_run?: Record<string, unknown> | null;
}

export interface TeamView {
  project_id: string;
  team_id: string;
  team_template: 'light' | 'standard' | 'strict' | string;
  team_template_label?: string;
  team_template_source: 'recommended' | 'user_selected' | string;
  team_template_locked_at?: string | null;
  compliance_required?: boolean;
  template_options?: Array<{ key: string; label: string; p1_only?: boolean; active?: boolean }>;
  roles: TeamRoleView[];
  role_assignments?: TeamRoleView[];
  sessions?: Array<{ session_id: string; session: string; agent_id: string; agent: string; roles: string[] }>;
  tokens?: Array<{ agent_id?: string | null; role_group?: string; token_id: string; masked: string; actor?: string; expires_at?: string }>;
  tokens_masked?: string[];
  agent_count: number;
  session_count: number;
  token_count: number;
  has_self_review: boolean;
  isolation?: {
    agent_count?: number;
    session_count?: number;
    token_count?: number;
    token_granularity?: string;
    workspace?: string;
    concurrency?: number;
  };
  role_runs?: Array<Record<string, unknown>>;
  can_edit: boolean;
  can_edit_reason?: string;
  p1_can_edit?: boolean;
  p1_locked_reason?: string | null;
  p1_enabled?: boolean;
  can_manage_p1?: boolean;
  can_manage_reason?: string | null;
  generated_at?: string;
}

export interface AuthoringContract {
  contract_version: string;
  plugin_api: string;
  sdk_package?: string;
  allowed_imports?: string[];
  required_exports?: Array<{ name: string; kind?: string; description?: string }>;
  optional_exports?: string[];
  guide_required_slots?: string[];
  forbidden?: string[];
  validation_scope?: string;
  dev_prompt?: string;
  [key: string]: unknown;
}

export interface AuthoringCompat {
  p0_scope?: string;
  plugin_api?: string;
  guide_versions?: string[];
  sdk_package?: string;
  python?: string;
  matrix: Array<{ component: string; supported?: string; required?: string; notes?: string }>;
  [key: string]: unknown;
}

/** #277：MCP 领域同步状态 */
export interface McpSyncStatus {
  running: boolean;
  synced: boolean;
  api_domain: string;
  mcp_domain?: string | null;
  /** #640 P1-3：领域相同也会因内容版本不同而未同步，需分字段判断。 */
  api_epoch?: string | null;
  mcp_epoch?: string | null;
  tools?: number | null;
  domain_tools?: number | null;
  loaded_at?: string | null;
  generic_tools?: number | null;
  extra_tools?: number | null;
  reason?: string | null;
  /** #438：MCP 以 --domain imported 启动但无导入态本体，已降级到默认领域。 */
  degraded?: boolean;
  degraded_reason?: string | null;
  mcp_synced?: boolean;
  mcp_error?: string | null;
}

/** #424：领域切换 / 删除工作区后 MCP 是否跟随（不可达时删除仍成功，但带告警）。 */
export interface McpFollowResult {
  mcp_synced?: boolean;
  mcp_error?: string;
  mcp_sync?: McpSyncStatus;
  domain?: string;
}

/** #276：导入工作区摘要（附带 CQ 题集 / 跑分 / 日志计数） */
export interface OntologyWorkspaceSummary {
  id: string;
  display_name: string;
  original_filename?: string | null;
  imported_at?: string | null;
  updated_at?: string | null;
  current: boolean;
  /** #726：仅删源文件后工作区仍可见，重导入同内容回到原 id */
  source_deleted?: boolean;
  source_bytes: number;
  /** #743：内容身份与来源分类，用于去重、分组与标签 */
  source_type?: string | null;
  source_category?: 'example' | 'test' | 'business' | string;
  package_name?: string | null;
  content_hash?: string | null;
  current_content_hash?: string | null;
  cq_cases: number;
  runs: number;
  audit_lines: number;
  metrics_lines: number;
  training_log_lines: number;
}

/** #770：迁移包导出可选项（默认全选） */
export interface MigrationBundleOptions {
  include_metrics: boolean;
  include_runs: boolean;
}

/** #770：迁移包预检 / 导入报告（自动识别类型与包含项） */
export interface MigrationBundleReport {
  preflight?: boolean;
  kind: 'domain-bundle' | 'imported-workspace-bundle' | string;
  id?: string;
  name?: string;
  package_name?: string | null;
  workspace_id?: string | null;
  display_name?: string;
  original_filename?: string;
  exported_at?: string;
  options?: MigrationBundleOptions;
  not_included?: string[];
  assets?: Record<string, unknown>;
  workspace_files?: number;
  package_files?: number;
  restored_files?: number;
  conflict?: { exists: boolean; name?: string; message?: string; fix?: string } | null;
  will_overwrite?: boolean;
  restore?: { activates_domain?: boolean; switches_current_workspace?: boolean };
  activated?: boolean;
  current_domain?: string;
  current_workspace_changed?: boolean;
  overwritten?: boolean;
  backup?: { package?: string | null; workspace?: string | null } | null;
  content_id?: string;
  materials_id?: string | null;
  content_hash?: string;
}

/** 切换 / 重载领域的返回（activate 带 capabilities，reload 不带） */
export interface DomainSwitchResult {
  status: string;
  domain: string;
  loaded_at: string;
  capabilities?: string[];
  triples: number;
  /** #277：切换后 MCP 是否已跟随；未运行时为 false + 原因 */
  mcp_synced?: boolean;
  mcp_error?: string | null;
}

/** guide.json 里的示例题声明（不含框架判定的 safe / endpoint） */
export interface GuideExampleDeclaration {
  id: string;
  question: string;
  capability: string;
  /** 领域参数容器：原样透传给能力请求，前端不解释键名 */
  params: Record<string, unknown>;
  answer_hint: string;
  via: string;
  /** 可选的展示分组（#114）：出现时按组渲染，缺省归入「其余示例」 */
  group?: string;
  /** 可选的预测配对题（#111）：先猜后验，answer 在跑之前不展示 */
  predict?: GuidePredict;
  /** 可选的只读推演（#115）：在断言图副本上施加 edits，展示改动后的真实结果 */
  simulate?: GuideSimulate;
}

/** 预测配对题：用户先选一个预测，再跑查询并核对。 */
export interface GuidePredict {
  prompt: string;
  options: string[];
  answer: string;
  explain: string;
}

/** 只读推演的一条断言改动（#115）：只动断言图副本，不写活图。 */
export interface GuideSimulateEdit {
  op: 'set' | 'add' | 'remove';
  subject: string;
  predicate: string;
  value: unknown;
  kind?: 'literal' | 'iri';
}

export interface GuideSimulate {
  edits: GuideSimulateEdit[];
}

/** POST /api/domains/current/simulate 的返回：基线与改动后结果并排。 */
export interface SimulationResult {
  capability: string;
  params: Record<string, unknown>;
  edits: GuideSimulateEdit[];
  baseline: unknown;
  simulated: unknown;
  elapsed_ms?: number;
  readonly: boolean;
}

/** 范式要素对照行（可选槽位，不是所有领域都有）。 */
export interface GuideParadigmRow {
  element: string;
  in_ontology: string;
  where: string;
  yours: string;
  /** #538：作者点名要核对的本体短名（类与谓词混合）；缺省表示不声明可核对项 */
  ontology_refs?: string[];
  /** #538：ontology（缺省）/ implementation（实现层，不是本体类） */
  kind?: 'ontology' | 'implementation';
}

/** #538：范式对照行的本体名核对结果（后端判定，前端只渲染）。 */
export interface GuideParadigmCheck {
  element: string;
  kind: 'ontology' | 'implementation';
  refs: { name: string; exists: boolean; as: 'class' | 'predicate' | null }[];
  status: 'verified' | 'mismatch' | 'implementation' | 'unverifiable';
  /** mismatch 时未命中的本体短名 */
  missing?: string[];
}

/** 示例题视图：声明 + 框架按运行态判定的「能否页内试跑」 */
export interface GuideExample extends GuideExampleDeclaration {
  /** safe=true 时为 "POST <path>"（能力查询端点或通用只读端点）；false 时为 null */
  endpoint: string | null;
  safe: boolean;
  reason: string | null;
}

/** 槽位的下一步：框架给结构化动作，前端按 action 渲染，不硬编码端点路径 */
export interface GuideCapabilityNextStep {
  action: 'open_endpoint' | 'switch_domain' | 'reload_domain' | 'import_ontology' | 'open_write_flow' | 'open_declaration' | string;
  label: string;
  target?: string;
}

/** 能力槽位（#139）：来自领域声明，固定全显；题目挂在槽位下，可为空 */
export interface GuideCapabilitySlot {
  capability: string;
  /** #521：能力来源——framework=系统自带（换领域仍在），domain=当前包声明 */
  origin?: 'domain' | 'framework' | string;
  note: string | null;
  state: 'runnable' | 'no_example' | 'blocked_generic' | 'write_only' | 'not_wired' | string;
  reason: string | null;
  next_steps: GuideCapabilityNextStep[];
  examples: GuideExample[];
}

/** 框架自带的通用只读能力（#521）：全量给出，不依赖题库是否引用。 */
export interface GuideGenericCapability {
  capability: string;
  /** 端点写法与示例题一致，可为 "GET /path"；前端原样展示 */
  endpoint: string;
  state: string;
  /** 当前领域题库里引用该能力的示例题数量（可为 0） */
  example_count: number;
}

export interface GuideEntityField {
  name: string;
  property: string;
  kind: 'literal' | 'node' | string;
  type: string;
  many: boolean;
  required: boolean;
}

export interface GuideEntitySchema {
  /**
   * #539：是否可写；旧后端不发时按可写处理。
   * false 时没有 class / fields，改为 reason + available。
   */
  creatable?: boolean;
  class?: string;
  id_field?: string;
  label_field?: string | null;
  fields?: GuideEntityField[];
  /** #539：不可写时的原因（与 /entities/schema 同口径） */
  reason?: { code: string; message: string; why: string };
  /** #539：不可写时仍可用的能力 / 写入口 / 提示 */
  available?: { capabilities: string[]; write_paths: string[]; hints: string[] };
  /** #539：可写时的最小示例载荷与创建端点 */
  example_payload?: Record<string, unknown>;
  create_endpoint?: string;
}

/** 本体体检的一条「预期」（#129）：这项能力在这份本体上有得看 / 没得看。 */
export interface GuideHealthExpectation {
  feature: string;
  available: boolean;
  detail: string;
}

/**
 * 本体体检（#129）：后端按真实运行态算出的分型 / 预期 / 下一步。
 * 分型三选一：纯术语层 / 只有实例 / 可推理；前端不自己推断。
 */
export interface GuideHealth {
  profile: 'terminology_only' | 'instances_only' | 'reasoning_ready' | string;
  profile_label: string;
  facts: {
    individuals: number;
    axioms: number;
    inferred: number;
    business_inferred: number;
  };
  expectations: GuideHealthExpectation[];
  suggestion: string;
}

export interface GuideRulesFile {
  file: string;
  /** #534：文件内规则的 rdfs:label 聚合（无则回退文件名） */
  label?: string;
  /** #534：文件内规则的 rdfs:comment 聚合 */
  comment?: string;
  /** #534：文件内规则条数 */
  rule_count?: number;
  derived: number | null;
  /** #534：派生三元组样例（短名形式，引擎侧上限 50） */
  derived_triples?: { s: string; p: string; o: string }[];
  /** #534：派生样例是否被截断（超过引擎上限） */
  derived_truncated?: boolean;
  /** #534：可复制的完整 IRI 查询（无派生时为 null） */
  sample_query?: string | null;
  error: string | null;
}

export interface GuideRulesReport {
  ok: boolean | null;
  total_derived: number | null;
  exceeded_iterations: boolean | null;
  elapsed_ms: number | null;
  materialize_ms: number | null;
  files: GuideRulesFile[];
  note: string | null;
  /** #534：规则预览端点复用同一报告形状，用该标记区分「本次激活」与「预览」 */
  preview?: boolean;
}

/** #536 / #542：06 问「系统实测」的闸门行——按实际状态分组，展示层不推断 */
export interface GuideGateVerified {
  id: string;
  name: string;
  enabled: boolean;
}

export interface GuideGateSkipped {
  id: string;
  name: string;
  reason: string;
}

export interface GuideGateClosed {
  id: string;
  name: string;
  reason?: string;
}

export interface GuideGates {
  verified: GuideGateVerified[];
  skipped: GuideGateSkipped[];
  closed: GuideGateClosed[];
}

/** #536：语义白名单的实际名单与生效通道（无策略文件时 available=false） */
export interface GuidePolicy {
  available: boolean;
  classes: string[];
  predicates: string[];
  channels: string[];
  not_applied: string[];
  /** 策略文件损坏时的原因；正常 / 未配置时没有该键 */
  error?: string;
}

export interface GuideRuntime {
  /** 当前实际可调用的只读能力名（POST capabilities/query） */
  query_kinds: string[];
  /** 当前实际可调用的变更能力名（POST capabilities/apply） */
  apply_kinds: string[];
  /** 领域 CAPABILITIES 声明的全部能力（含专用端点 / 未接入调用通道） */
  declared_capabilities: string[];
  /** #521：框架自带通用只读能力全量清单（旧后端不发时前端不渲染框架组） */
  generic_capabilities?: GuideGenericCapability[];
  /** 声明了但没有注册进读表 / 写表的能力（未接入页内调用通道） */
  other_capabilities: string[];
  entity_schema: GuideEntitySchema | null;
  /** 当前对外服务的本体文件名（通用模式下是上传 / 保存的那一份） */
  ontology: string;
  /** 给用户看的原始文件名：去掉上传副本的 uuid 前缀（#131）；旧后端不发时回退 ontology */
  ontology_display?: string;
  /** MCP 接入参数（框架级约定；端口来自运行态配置，领域名随当前句柄变化） */
  mcp: {
    transport: string;
    /** 本体推理端点（#398：真端点，不再给 `/mcp` 兼容别名） */
    url: string;
    /** CQ 出题 / 训练 / 裁决端点（#398；stdio 不分端点） */
    cq_url: string;
    domain: string;
    port: number;
    start_command: string;
    stdio_command: string;
    /** 导入的本体没有领域适配器：说明为什么命令指向默认领域（#119） */
    note?: string;
  };
  counts: {
    triples: number;
    asserted: number;
    /** #646：断言图加载数（含运行时夹具）与入图断言数（集合交集） */
    asserted_loaded?: number;
    asserted_in_graph?: number;
    inferred: number;
    classes: number;
    /** 不含 owl:Thing 的业务类（#130）；旧后端不发时前端按总数显示 */
    business_classes?: number;
    individuals: number;
  };
  /**
   * #372：宽口径个体里在断言图上没有任何连线的那些（图上为孤立点）。
   * 与图谱节点数同源；旧后端不发时不渲染该说明。
   */
  isolated_individuals?: {
    count: number;
    individuals: { name: string; label: string; types: string[] }[];
  };
  /** 推理新增构成（#121）：三层互斥，相加等于 counts.inferred */
  inference?: {
    total: number;
    reflexive: number;
    meta: number;
    business: number;
  };
  rules: GuideRulesReport | null;
  /** #536：闸门接通 / 顺延与实时开关；旧后端不发时页面不渲染该行 */
  gates?: GuideGates;
  /** #536：语义白名单名单与生效通道；旧后端不发时页面不渲染该行 */
  policy?: GuidePolicy;
  /** #538：范式对照行的本体名核对；旧后端不发时不渲染核对列 */
  paradigm_check?: GuideParadigmCheck[];
  /** 本体体检（#129）：分型 / 预期 / 下一步；旧后端不发时前端不渲染该区块 */
  health?: GuideHealth;
  graph_groups: GraphGroup[];
  /** #666：领域 config.json 顶层 graph_layout（仅领域包链路；导入的本体 / 通用模式为空） */
  graph_layout?: GraphLayoutConfig;
  /** 当前图里的个体短名：示例题参数下拉的真实候选值 */
  individuals: string[];
}

export interface GuideReconcile {  notes_without_capability: { capability: string; note: string }[];
  capabilities_without_note: string[];
  unavailable_examples: { id: string; reason: string | null }[];
}

/** GET /api/domains/current/guide：当前领域「能替我做什么」的唯一真源 */
export interface DomainGuide {
  domain: string;
  /** 页头 / 说明页展示名；「导入的本体」固定用它（#119） */
  display_name?: string;
  /** 当前是否框架内置的「导入的本体」领域 */
  imported?: boolean;
  mode: 'domain' | 'generic';
  loaded_at: string;
  guide_version: string;
  contract_ok: boolean;
  profile: {
    display_name: string;
    summary: string;
    scenarios: string[];
    covers: string[];
    not_covers: string[];
    capability_notes: Record<string, string>;
    constraints: string[];
    /** 可选的范式要素对照表；缺失时页面不渲染该区块 */
    paradigm_map?: GuideParadigmRow[];
    examples: GuideExampleDeclaration[];
    integrations: string[];
  };
  runtime: GuideRuntime;
  reconcile: GuideReconcile;
  /** #139：02 区按槽位渲染；旧后端不发时前端显示空态（不自行猜测） */
  capability_slots?: GuideCapabilitySlot[];
  examples: GuideExample[];
}

// ---------------- CQ 集（#150 / #151） ----------------

export interface CqCaseLocation {
  coverage: string;
  evidence: number;
  anchors: number;
  anchor_terms?: string[];
}

export interface CqSetCase {
  id?: string;
  /** #289：稳定短号（Q01…），排序变化不改；哈希只作机器字段。 */
  short_id?: string;
  cq: string;
  /** #437：来源登记 id（顶层 sources[].id）；缺省归入 legacy。 */
  source_id?: string | null;
  /** #437：服务端解析后的来源卡片（未登记 / legacy 也有可读占位）。 */
  source?: CqSourceInfo | null;
  expected_type?: string;
  requirement?: string;
  status?: string;
  regression?: {
    query?: string;
    expect?: unknown;
  } | null;
  coverage_cache?: { conclusion?: number; ran_at?: string; [key: string]: unknown } | null;
  updated_at?: string;
  located?: boolean;
  answerable?: boolean;
  graduated?: boolean;
  blockers?: string[];
  /** #310：列表「缺：…」展示口径（质量 blocker + 未启用），不是 blocker 本体。 */
  missing?: string[];
  location?: CqCaseLocation;
  /** #210：机器断言的业务话摘要（读视图字段，不落盘）。 */
  assertion_summary?: string;
  /** #279/#280：审核门控字段（服务端尚未落地时不存在；存在即按契约展示）。 */
  review?: CqReview | null;
  /** #332：可执行的处置动作（后端已按当前状态算好可用性）。 */
  dispositions?: CqDispositionAction[];
}

export interface CqReview {
  required?: boolean;
  state?: 'none' | 'pending' | 'approved' | 'rejected' | string;
  by?: string | null;
  at?: string | null;
  /** #306：审核意见；同时沉淀为出题要求。 */
  comment?: string | null;
}

/** #332：处置动作（系统定义，前端只渲染与提交 action 码）。 */
export interface CqDispositionAction {
  action: 'approve_activate' | 'revise' | 'reject' | 'defer' | string;
  label: string;
  effect: string;
  available: boolean;
}

export interface CqDispositionResult {
  action: string;
  label: string;
  effect: string;
  note?: string;
  review?: CqReview | null;
  status?: string;
  next_action?: { action_id?: string; action?: string; case_id?: string; status?: string } | null;
}

export interface CqDispositionResponse extends CqSetResponse {
  disposition: CqDispositionResult;
}

/** #338：单题回归调试结果（不写评估历史）。 */
export interface CqCaseRunResult {
  id?: string;
  case_id: string;
  cq?: string;
  rule?: string;
  state: 'pass' | 'fail' | 'cannot_tell' | 'not_tested' | string;
  detail?: unknown;
  hint?: string;
  excluded_from_formal: boolean;
  excluded_reason?: string;
  actor_type?: string;
  actor?: string;
}

export interface CqSetSummary {
  total: number;
  by_type: Record<string, number>;
  by_status: Record<string, number>;
  located: number;
  answerable: number;
  gap: number;
  coverage_light: number;
  coverage_real: number;
  target_questions?: number;
  schema_terms?: number;
}

export interface CqProvenance {
  known: boolean;
  stale: boolean;
  seed_domain?: string | null;
  seed_ontology?: string | null;
  seed_base_iri?: string | null;
  seeded_at?: string | null;
  current_ontology?: string | null;
  current_base_iri?: string | null;
}

/** #437：CQ 集来源登记（顶层 sources[] 的一条）。 */
export interface CqSourceInfo {
  id: string;
  /** workspace / manual / review / legacy；未登记的 source_id 为 unknown。 */
  kind?: string;
  name?: string;
  ref?: string | null;
  registered_at?: string | null;
  actor?: string | null;
  note?: string | null;
}

/** #437：来源 + 按来源统计（覆盖率 / 回归通过率）。 */
export interface CqSourceStat extends CqSourceInfo {
  total: number;
  located: number;
  answerable: number;
  coverage_light: number;
  coverage_real: number;
}

export interface CqSetResponse {
  ontology_id: string;
  suite: string;
  version: number;
  updated_at?: string | null;
  /** #245：播种来源与当前本体的对照；stale 时页面告警且 CQM 不可用。 */
  provenance?: CqProvenance;
  /** #437：来源登记 + 按来源统计；缺失 = 旧题集（全部归 legacy）。 */
  sources?: CqSourceStat[];
  /** #437：题目引用了未登记的 source_id（只提示，不拒绝）。 */
  unknown_source_ids?: string[];
  summary: CqSetSummary;
  cases: CqSetCase[];
}

/** #319 / #320：出题配置（工作区级）。结构同框架 default_prompts.json。 */
export interface CqPromptsConfig {
  name?: string;
  description?: string;
  namespace_hint?: string;
  format_instruction?: string;
  axiom_patterns?: Record<string, string>;
  checklist?: string[];
  /** 只读：锚点仍来自运行时本体，界面不提供手写表编辑。 */
  schema_terms?: { classes?: string[]; properties?: string[] };
  declared_anchor_stopwords?: string[];
  cq_generation?: {
    type_taxonomy?: Record<string, string>;
    suggested_mix?: Record<string, number>;
    phrasing_rules?: string[];
    [key: string]: unknown;
  };
  [key: string]: unknown;
}

export interface CqPromptsResponse {
  ontology_id: string;
  /** workspace = 工作区自定义；default = 出厂种子 / 框架默认。 */
  source: 'workspace' | 'default' | string;
  config: CqPromptsConfig;
}

/** #509：一条要求的可机检描述；`null` 表示不可机检（纯语义）。 */
export interface RequirementCheck {
  kind: 'forbid_terms' | 'require_terms' | 'max_chars' | 'must_end_with' | string;
  terms?: string[];
  value?: number | string;
}

export interface RequirementMergedFrom {
  id?: string;
  text?: string;
  rule?: string;
  source?: string;
  source_id?: string | null;
}

/** #306：出题要求（人沉淀的评价 → 下一次出题加载的规则）。 */
export interface CqRequirement {
  id?: string;
  /** 人的原话；与 rule 并列展示，便于核对转换是否走样。 */
  text: string;
  /** 注入出题指引「措辞规则」段的正面祈使句。 */
  rule?: string;
  source?: 'review' | 'feedback' | 'manual' | string;
  source_id?: string | null;
  by?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
  /** 规则是否仍由原文自动转换（人改过后为 false）。 */
  rule_auto?: boolean;
  edited?: boolean;
  /** #510：domain 领域级 / common 通用级；存量条目按领域级读取。 */
  scope?: 'domain' | 'common' | string;
  /** #509：可机检描述；null / 缺省表示不可机检。 */
  check?: RequirementCheck | null;
  machine_checkable?: boolean;
  /** #510：合并条目保留的原始条目溯源。 */
  merged_from?: RequirementMergedFrom[];
}

export interface CqRequirementsResponse {
  ontology_id: string;
  count: number;
  common_count?: number;
  domain_count?: number;
  items: CqRequirement[];
}

/** #510：疑似同类要求的归纳候选（只读，未确认前资产不变）。 */
export interface RequirementCandidateGroup {
  scope?: string;
  count: number;
  items: CqRequirement[];
  suggested_text: string;
  suggested_rule: string;
}

export interface RequirementCandidatesResponse {
  ontology_id: string;
  threshold: number;
  groups: RequirementCandidateGroup[];
  total_candidates: number;
}

export interface RequirementMergeResponse {
  ontology_id: string;
  item: CqRequirement;
}

/** #320 补充：出题指令预览（与真实出题同一拼装函数）。 */
export interface CqPromptsPreviewResponse {
  ontology_id: string;
  /** 当前工作区已保存配置的来源；dirty 时面板另标「未保存的编辑」。 */
  source: 'workspace' | 'default' | string;
  dirty: boolean;
  prompt: string;
  mode?: string;
  requirements_count: number;
  requirements_total?: number;
  requirements_limit?: number | null;
  requirements_truncated?: boolean;
  requirements_notice?: string;
  requirements_loaded: CqRequirement[];
}

/** #391：建议审核态 × 运营态（两层状态机）。前端不自造状态，只渲染后端值。 */
export type AdviceReview = 'none' | 'pending' | 'approved' | 'rejected';
export type AdviceStatus = 'draft' | 'applied' | 'archived';

/** 后端下发的可用动作（四动作封闭枚举）；前端只按 action 码分发。 */
export interface AdviceAction {
  action: 'approve_apply' | 'revise' | 'reject' | 'defer' | string;
  label: string;
  effect: string;
  /** 采纳前需要跑预检（后端标记，前端据此先展开预检区）。 */
  requires_preflight?: boolean;
}

/** 提议依据：kind=iri 的引用必须在当前本体里存在。 */
export interface AdviceSourceItem {
  kind: 'iri' | 'text' | 'file' | 'material' | string;
  ref: string;
  note?: string;
  verified?: boolean;
}

export interface AdviceEvent {
  action: string;
  at: string;
  actor_type?: string;
  actor?: string;
  note?: string;
  before?: { review?: string; status?: string };
  after?: { review?: string; status?: string };
  write?: unknown;
  blocked_at?: string | null;
}

export interface AdviceGateResult {
  gate: string;
  /** pass / fail / skipped / closed / error（skipped 不算通过） */
  status: string;
  reason?: string;
  evidence?: Record<string, unknown>;
  remediation?: string | null;
}

/** 基线闸门结果：只用于判断本次失败是否为新增，不回传整份 trace */
export interface AdviceBaselineGate {
  status: string;
  unmet?: string[];
  violations?: (string | Record<string, unknown>)[];
  error?: string;
  reason?: string;
}

export interface AdviceSimulationCounts {
  total?: number;
  business?: number;
  meta?: number;
  reflexive?: number;
  error?: string;
}

export interface AdvicePreflight {
  ok: boolean;
  checked_at: string;
  failed_at: string | null;
  next: string;
  /** 本次实际启用的闸门（`pipeline/gates.json` 关掉的不在其中） */
  connected_gates: string[];
  /** 已跑通且通过的闸门 */
  verified_gates?: string[];
  /** 如实跳过（缺资产 / 导入态），不是通过；由 skipped 状态派生 */
  deferred_gates: { gate: string; reason: string }[];
  /** 与当前断言图对比的逐闸基线；already_failing 是存量问题，不拦本次建议 */
  baseline?: {
    gates: Record<string, AdviceBaselineGate>;
    already_failing: string[];
  };
  diff_check?: { ok: boolean; errors: { path: string; message: string }[]; warnings?: { path: string; message: string }[] };
  source_check?: { ok: boolean; errors: { path: string; message: string }[] } | null;
  gates: Record<string, AdviceGateResult>;
  conflict?: {
    error?: string;
    summary?: { conflicts?: number; warnings?: number; info_additions?: number; overlap_entities?: number };
    conflicts?: Record<string, unknown>[];
    warnings?: Record<string, unknown>[];
  } | null;
  simulation?: {
    basis?: string;
    current?: AdviceSimulationCounts;
    proposed?: AdviceSimulationCounts;
    delta?: { inferred?: number; business?: number };
    note?: string;
  } | null;
}

/** 列表卡片摘要（不含 diff 全文与事件流）。 */
export interface AdviceProposal {
  id: string;
  title: string;
  category: string;
  category_label?: string;
  review: AdviceReview;
  status: AdviceStatus;
  revision?: number;
  created_by?: { type: string; name: string };
  created_at?: string;
  updated_at?: string;
  round_id?: string;
  request_id?: string;
  why?: string;
  expected?: string;
  risk?: string;
  preflight_ok?: boolean | null;
  preflight_at?: string | null;
}

export interface AdviceProposalDetail extends AdviceProposal {
  diff: Record<string, unknown>;
  source: AdviceSourceItem[];
  preflight?: AdvicePreflight | null;
  events: AdviceEvent[];
  /** #544：提案由某条请求回答时，后端读时附上该请求任务单（不落资产）。 */
  request?: AdviceRequestCard | null;
}

/** #544：请求提议的结构化任务单；`status` 三态中文词由后端 `status_label` 下发。 */
export interface AdviceRequestCard {
  id: string;
  title?: string;
  detail?: string;
  /** 仅旧资产读入时存在；新请求不再写 note。 */
  note?: string;
  status: string;
  status_label?: string;
  schema_version?: number;
  created_at?: string;
  created_by?: { type: string; name: string };
  answered_by?: string;
  answered_at?: string;
  migrated_from?: string;
}

export interface AdviceListResponse {
  ontology_id: string;
  counts: {
    none: number;
    pending: number;
    approved: number;
    rejected: number;
    total: number;
    applied: number;
    /** #544：请求三态计数；缺省时兼容旧后端。 */
    requests?: {
      pending: number;
      answered: number;
      withdrawn: number;
      total: number;
    };
  };
  preflight_capabilities?: {
    /** #542：四道闸门全部接通；运行时缺资产在预检结果里标 skipped */
    gates_connected: string[];
    /** 兼容旧后端字段；新后端恒为空数组（不再有静态未接入名单） */
    gates_deferred: string[];
    conflict_scan: boolean;
    simulation: boolean;
  };
  proposals: AdviceProposal[];
  requests: AdviceRequestCard[];
  updated_at?: string | null;
}

export interface AdviceDetailResponse {
  ontology_id: string;
  proposal: AdviceProposalDetail;
  actions: AdviceAction[];
}

export interface AdviceDispositionResponse {
  action: string;
  label: string;
  effect: string;
  note: string;
  review: AdviceReview;
  status: AdviceStatus;
  idempotent: boolean;
  actions: AdviceAction[];
  write?: { preflight?: AdvicePreflight; save?: SaveModelResponse } | null;
  proposal?: AdviceProposalDetail;
}

/** #544：收轮预览的一条判据结果（与落盘事件同一份口径）。 */
export interface AdviceCriterionResult {
  criterion: string;
  label?: string;
  result: string;
  note?: string;
  evidence_ref?: string;
}

export interface AdviceRoundPreview {
  round_id: string;
  recommended_outcome: 'closed' | 'carried' | string;
  criteria: AdviceCriterionResult[];
}

export interface AdviceRoundResponse extends CqRoundListResponse {
  round_id: string;
  event: unknown;
  recommended_outcome?: string;
  outcome?: string;
  criteria?: AdviceCriterionResult[];
}

export interface AdviceRequirement {
  id?: string;
  text: string;
  rule?: string;
  source?: 'review' | 'feedback' | 'manual' | string;
  source_id?: string | null;
  edited?: boolean;
  created_at?: string | null;
  updated_at?: string | null;
  scope?: 'domain' | 'common' | string;
  check?: RequirementCheck | null;
  machine_checkable?: boolean;
  merged_from?: RequirementMergedFrom[];
}

export interface AdviceRequirementsResponse {
  ontology_id: string;
  source: 'workspace' | 'empty' | string;
  count: number;
  common_count?: number;
  domain_count?: number;
  items: AdviceRequirement[];
}

export interface AdvicePromptsConfig {
  description?: string;
  advice_generation?: Record<string, unknown>;
}

export interface AdvicePromptsResponse {
  ontology_id: string;
  source: 'workspace' | 'domain' | 'default' | string;
  config: AdvicePromptsConfig;
}

export interface AdvicePromptsPreview {
  ontology_id: string;
  prompt: string;
  rule_count: number;
  source: string;
  keys: string[];
  shape_note?: string;
  diff_keys: string[];
}

export interface AdviceShape {
  keys: Record<string, string[]>;
  examples: Record<string, unknown>;
  required: Record<string, string[]>;
  notes: string[];
}

export interface AdviceContextResponse {
  ontology_id: string;
  domain: string;
  health: GuideHealth;
  requirements: { count: number; items: AdviceRequirement[]; rules: string[]; source: string };
  prompts_loaded: { source: string; keys: string[]; requirement_count: number; prompt_chars: number };
  prompt: string;
  shape: AdviceShape;
  referenceable: {
    counts: Record<string, number>;
    classes: string[];
    properties: string[];
    individuals: string[];
    truncated: boolean;
  };
  pending: { count: number; ids: string[] };
  requests: AdviceRequestCard[];
  /** #622：当前领域的素材区块（空资料区 summary 为「暂无素材」）。 */
  materials?: {
    count: number;
    summary: string;
    items: MaterialItem[];
    truncated?: boolean;
    hint?: string;
    error?: string;
  };
  /** #544：当前打开的改进轮；无开轮时为空串。 */
  current_round?: string;
  round_policy?: string;
  counts: AdviceListResponse['counts'];
  updated_at?: string | null;
}

/** #622：领域资料台账条目（domains/<name>/materials/registry.json）。 */
export interface MaterialItem {
  file_id: string;
  filename: string;
  format: string;
  ext: string;
  track: 'inline' | 'convert' | string;
  sha256: string;
  size?: number;
  convert_status: 'native' | 'converted' | 'failed' | string;
  convert_stage?: string | null;
  convert_error?: string | null;
  chars: number;
  tags: string[];
  referenced_by: string[];
  created_at?: string;
  updated_at?: string;
  note?: string;
}

export interface MaterialsListResponse {
  count: number;
  total: number;
  materials: MaterialItem[];
  domain: string;
  epoch: string;
}

export interface MaterialUploadResponse {
  material: MaterialItem;
  duplicate: boolean;
  domain: string;
  epoch: string;
}

export interface MaterialReadResponse {
  file_id: string;
  format: string;
  track: string;
  convert_status: string;
  chars: number;
  source: 'raw' | 'md' | string;
  content: string;
  encoding?: string;
  content_base64?: boolean;
  material: MaterialItem;
  domain: string;
  epoch: string;
}

export interface MaterialSearchHit {
  file_id: string;
  filename: string;
  format: string;
  track: string;
  chars: number;
  convert_status: string;
  tags: string[];
  referenced_by: string[];
  score: number;
  matched_in: string[];
  snippet: string;
}

export interface MaterialSearchResponse {
  query: string;
  count: number;
  total: number;
  materials: MaterialSearchHit[];
  truncated: boolean;
  domain: string;
  epoch: string;
}

export interface MaterialWriteResponse {
  material?: MaterialItem;
  removed?: boolean;
  converted?: boolean;
  unchanged?: boolean;
  domain: string;
  epoch: string;
}

export interface MaterialsUploadOptions {
  tags?: string;
  epoch?: string;
}

/** #623 / #624：原料评分五维明细（分数 + 依据）。 */
export interface ExtractionDimensionDetail {
  score?: number | null;
  basis?: string;
  basis_located?: boolean | null;
  display?: string;
  confidence?: number | null;
  factors?: Record<string, unknown>;
  inherited?: boolean;
  [key: string]: unknown;
}

export interface ExtractionCompanionEntry {
  score?: number | null;
  basis?: string;
  basis_located?: boolean | null;
  frozen?: boolean;
  display?: string;
}

export interface ExtractionScoring {
  D1?: number | null;
  D2?: number | null;
  D3?: number | null;
  D4?: number | null;
  D5?: number | null;
  dimensions?: Record<string, number | null>;
  deterministic?: { D1?: ExtractionDimensionDetail; D2?: ExtractionDimensionDetail; D3?: ExtractionDimensionDetail };
  companion?: { generality?: ExtractionCompanionEntry; determinacy?: ExtractionCompanionEntry };
  composite?: number | null;
  label?: string;
  label_key?: string;
  machine_label?: string;
  machine_label_key?: string;
  human_disposition?: string;
  human_reason?: string;
  human_updated_at?: string;
  disposition_changed?: boolean;
  missing_companion?: boolean;
  forced_manual?: boolean;
  effective_weights?: Record<string, number>;
  weights?: Record<string, number>;
  thresholds?: { recommend?: number; manual?: number };
  [key: string]: unknown;
}

/** #623：原料草稿条目（七字段骨架 + scoring 扩展位 + 视图投影）。 */
export interface ExtractionItem {
  extract_id: string;
  category: string;
  source_doc: string | { file_id: string; line_start?: number | null; line_end?: number | null };
  evidence: string;
  payload: Record<string, unknown>;
  provenance: Record<string, unknown>;
  status: string;
  scoring?: ExtractionScoring;
  status_label?: string;
  label?: string | null;
  label_key?: string;
  machine_label?: string | null;
  composite?: number | null;
  score?: number | null;
  human_disposition?: string;
  source_changed?: boolean;
  evidence_located?: boolean | null;
  stale_notice?: string;
  [key: string]: unknown;
}

export interface ExtractsListResponse {
  ontology_id: string;
  count: number;
  total: number;
  extracts: ExtractionItem[];
  status_counts: Record<string, number>;
  label_counts: Record<string, number>;
  updated_at?: string | null;
  domain: string;
  epoch: string;
}

export interface ExtractDetailResponse {
  ontology_id: string;
  extract: ExtractionItem;
  material: MaterialItem | null;
  source_content: string;
  domain: string;
  epoch: string;
}

export interface ExtractsBatchResponse {
  ontology_id: string;
  updated: ExtractionItem[];
  count: number;
  changed: number;
  disposition_changed: number;
  events: unknown[];
  updated_at?: string | null;
  domain: string;
  epoch: string;
}

export interface ExtractsBatchOptions {
  items?: Array<{
    extract_id: string;
    action?: string;
    human_disposition?: string;
    reason?: string;
  }>;
  extract_ids?: string[];
  action?: string;
  human_disposition?: string;
  reason?: string;
  epoch?: string;
}

export interface ExtractionPromptsResponse {
  ontology_id: string;
  domain: string;
  epoch: string;
  source: string;
  config: Record<string, unknown>;
  editable_fields: string[];
  readonly_fields: string[];
}

export interface ExtractionPromptsPreviewResponse {
  ontology_id: string;
  source: string;
  prompt: string;
  prompt_chars: number;
  config: Record<string, unknown>;
  materials: Array<Record<string, unknown>>;
  material_count: number;
  schema: Record<string, unknown>;
  domain: string;
  epoch: string;
}

export interface ExtractionScoringConfigResponse {
  ontology_id: string;
  domain: string;
  epoch: string;
  source: string;
  config: Record<string, unknown>;
  weights: Record<string, number>;
  thresholds: Record<string, number>;
  labels: Record<string, string>;
  default_config: Record<string, unknown>;
}

export interface ExtractionScoringPreviewResponse {
  ontology_id: string;
  count: number;
  items: Array<Record<string, unknown>>;
  domain: string;
  epoch: string;
}

export interface AdvicePreflightResponse {
  proposal_id: string;
  preflight: AdvicePreflight;
}

/** #492：本体保存审计（成功 / 拦截都留痕）。 */
export interface OntologySaveAuditEntry {
  ts: string;
  action: string;
  domain: string;
  ontology_id: string;
  path: string;
  mode: string;
  actor_type: string;
  actor: string;
  actor_self_reported: boolean;
  reason: string;
  proposal_id: string;
  outcome: 'ok' | 'blocked' | string;
  before_hash: string;
  after_hash: string;
  before_summary: Record<string, number>;
  after_summary: Record<string, number>;
  detail: string;
}

export interface CqEvidence {
  item: string;
  label: string;
  field: string;
  kind: string;
  text: string;
  matched: string;
}

export interface CqLocateResult {
  anchors: string[];
  anchor_sources?: Record<string, string>;
  coverage: string;
  evidence: CqEvidence[];
  counts: { total: number; conclusion: number; description: number };
  hint: string;
}

/** #347：条目公理（图内还原，只读）。 */
export interface CqAxiomItem {
  predicate: string;
  object: string;
  literal: boolean;
}

export interface CqAxiomsResult {
  item: string;
  label: string;
  count: number;
  axioms: CqAxiomItem[];
  turtle: string;
}

export interface CqAuditEntry {
  ts: string;
  ontology_id: string;
  actor_type: 'human' | 'agent' | string;
  actor: string;
  action: string;
  case_id?: string | null;
  before?: Record<string, unknown> | null;
  after?: Record<string, unknown> | null;
}

export interface CqRunCase {
  id?: string;
  cq?: string;
  rule?: string;
  /** #437：回归结果携带来源，便于按来源归集。 */
  source_id?: string | null;
  state: 'pass' | 'fail' | 'cannot_tell' | 'not_tested';
  detail?: Record<string, unknown>;
  hint?: string;
}

export interface CqDecision {
  decision_id: string;
  kind?: string;
  question?: string;
  options?: string[];
  recommended?: string;
  reason?: string;
  background?: string;
  context?: string;
  case_id?: string | null;
  /** #470：决策的轮次归属（来自 decision_asked 事件）。 */
  round_id?: string;
  asked_at?: string;
  since?: string;
  status?: 'pending' | 'resolved' | 'followup' | 'withdrawn' | string;
  latest_feedback?: Record<string, unknown> | null;
  follow_up_with?: string | null;
  conclusion?: 'adopt' | 'reject' | 'defer' | string | null;
  basis?: 'self' | 'expert' | string | null;
  authorized?: boolean | null;
}

export interface CqContextGap {
  gap_type: 'G1' | 'G2' | 'G3' | 'G4' | 'G5' | 'G6' | string;
  object?: string | null;
  suggestion: string;
}

export interface CqAction {
  action_id: string;
  action: string;
  decision_id?: string;
  case_id?: string;
  conclusion?: string;
  note?: string;
  status: string;
  requested_at?: string;
  completed_at?: string;
}

export interface CqLifecycleCase {
  case_id: string;
  short_id?: string;
  ordinal?: number;
  cq: string;
  status?: string | null;
  expected_type?: string | null;
  assertion_summary?: string | null;
  located: boolean;
  answerable: boolean;
  graduated?: boolean;
  blockers?: string[];
  missing?: string[];
  stage: string;
  stage_label: string;
  priority: number;
  failure_triggered: boolean;
  activity_at?: string;
  last_run?: { state: string; ran_at?: string } | null;
  intent_pending: boolean;
  decisions: CqDecision[];
  pending_decision: CqDecision | null;
  latest_decision: CqDecision | null;
  iterations: Array<{
    iteration_id?: string;
    status?: string;
    created_at?: string;
    business_translation?: string;
  }>;
  actions?: CqAction[];
  pending_actions?: CqAction[];
  review?: CqReview | null;
  /** #336：最近一次处置留痕（阶段条的「已处置」标记）。 */
  last_disposition?: {
    action?: string;
    note?: string;
    review_state?: string;
    status?: string;
    ts?: string;
  } | null;
}

export interface CqDelivery {
  /** 与评审包首行逐字一致的判定句（#298）。 */
  verdict?: string;
  ready: boolean;
  target_questions: number;
  graduated_questions: number;
  missing_questions: number;
  unanchored_questions: number;
  unanchored_cases: string[];
  failed_questions: number;
  failed_cases: string[];
  cqm: number;
  cqm_if_unanchored_fixed: number;
}

export interface CqLifecycle {
  summary: {
    questions: number;
    stages: Record<string, number>;
    pending_questions: number;
    resolved_questions: number;
    followup_questions: number;
    failed_questions: number;
    passed_questions: number;
    decision_counts: { pending: number; followup: number; resolved: number };
    circuit_breaker: { open: boolean; reason?: string | null; since?: string | null };
    coverage_real: number;
    graduated_questions?: number;
    target_questions?: number;
    cqm?: number;
    quality?: Record<string, number>;
    delivery?: CqDelivery;
  };
  cases: CqLifecycleCase[];
}

export interface CqEvaluationFreshness {
  state: 'fresh' | 'stale' | 'none' | string;
  ran_at: string;
  reason?: string;
}

export interface CqResumeResponse {
  ontology_id: string;
  depth: 'snapshot' | 'full' | string;
  /** #451：最近一轮的轮次号；无开轮记录时为空串，前端仅作决策归属标签。 */
  current_round?: string;
  /** #291：评估新鲜度；stale/none 时页面才出现「重新验证」。 */
  evaluation?: CqEvaluationFreshness;
  summary: CqSetSummary & { pending_decisions: number };
  last_regression: CqRun | null;
  pending_decisions: CqDecision[];
  resolved_decisions?: CqDecision[];
  pending_followups: CqDecision[];
  next_actions?: CqAction[];
  counts: Record<string, number>;
  circuit_breaker: { open: boolean; reason?: string | null; since?: string | null };
  iterations: Array<Record<string, unknown>>;
  recent_iteration: Record<string, unknown> | null;
  intent_pending: string[];
  agenda?: CqDecision[];
  lifecycle?: CqLifecycle;
  context_gaps: CqContextGap[];
  next_suggested: { action: string; count: number; text: string };
  history?: CqTimelineItem[];
}

export interface CqCoverageElement {
  name: string;
  label: string;
  kind: 'class' | 'property' | string;
  mentioned: boolean;
  case_ids: string[];
}

export interface CqCoverageResponse {
  ontology_id: string;
  summary: {
    cases: number;
    elements: number;
    mentioned: number;
    uncovered: number;
    mention_coverage: number;
    cases_without_anchor: number;
    locate_errors: number;
    unmatched_anchors: number;
    likely_mismatch?: boolean;
  };
  elements: CqCoverageElement[];
  uncovered: CqCoverageElement[];
  unmatched_anchors: Array<{ term: string; source: string }>;
}

export interface CqMetricsResponse {
  ontology_id: string;
  decision_fill_rate: number | null;
  adoption_rate: number | null;
  round_trips_median: number | null;
  decision_latency_median_seconds: number | null;
  cqm: number | null;
  quality: Record<string, number>;
  counts: Record<string, number>;
  guardrails: Record<string, {
    available: boolean;
    rate?: number | null;
    reason?: string | null;
    counts?: Record<string, number>;
  }>;
  sources?: Record<string, unknown>;
}

export interface CqTimelineItem {
  source: 'training' | 'audit' | 'regression' | 'iteration' | string;
  category: string;
  kind?: string;
  ts?: string;
  ref?: string | null;
  case_id?: string;
  short_id?: string;
  summary: string;
  actor_type?: string;
  actor?: string;
  round_id?: string;
  content?: Record<string, unknown>;
}

export interface CqRoundView {
  id: string;
  unassigned: boolean;
  event_count: number;
  opened: boolean;
  closed: boolean;
  outcome?: string;
  next_round?: string;
  note?: string;
  opened_count?: number;
  closed_count?: number;
  post_close_count?: number;
  warning?: string;
  warning_text?: string;
}

/** #466：轮次清单里的一项（从事件流派生）。 */
export interface CqRoundSummary {
  round_id: string;
  opened_at: string;
  closed_at: string;
  opened_count: number;
  closed_count: number;
  event_count: number;
  post_close_count?: number;
  outcome: string;
  next_round: string;
  note: string;
  is_current: boolean;
}

export interface CqRoundListResponse {
  ontology_id: string;
  current_round: string;
  rounds: CqRoundSummary[];
}

export interface CqTimelineResponse {
  ontology_id: string;
  items: CqTimelineItem[];
  limit: number;
  total?: number;
  offset?: number;
  unassigned_count?: number;
  unassigned_by_source?: Record<string, number>;
  /** #458：轮次无关的体验 / 埋点事件（如 workbench_viewed），不计入漏轮统计。 */
  round_agnostic_by_source?: Record<string, number>;
  round?: CqRoundView;
}

export interface CqDecisionResponse {
  ontology_id: string;
  action: string;
  decision_id?: string;
  status?: string;
  intent_pending_marked?: boolean;
  summary?: Record<string, unknown>;
}

export interface CqRunSourceStat {
  total: number;
  pass: number;
  fail: number;
  cannot_tell: number;
  not_tested: number;
  coverage_real: number;
}

export interface CqRun {
  suite: string;
  ran_at: string;
  total: number;
  pass: number;
  fail: number;
  cannot_tell: number;
  not_tested: number;
  coverage_real: number;
  /** #437：本轮按来源归集；来源筛选评估时只含被评估的来源。 */
  by_source?: Record<string, CqRunSourceStat>;
  /** #437：本轮只评估该来源时为来源 id，全量评估为 null。 */
  source_id?: string | null;
  /** #446 / #467：回归 run 的轮次归属。 */
  round_id?: string;
  cases: CqRunCase[];
  actor_type?: string;
  actor?: string;
}

/** #374：查询结果 + 图谱命中集合（`/api/query/visual`）。 */
export interface QueryVisualResult {
  results: Record<string, unknown>[];
  askAnswer?: boolean | null;
  nodes: string[];
  edges: string[];
  row_count: number;
  unmapped: { var: string; value: string; reason: string }[];
}

/** #389：CQ 单题四步轨迹（只读演示 / 训练试跑）。 */
export interface CqExplainStep {
  step: 'assertion' | 'query' | 'compare' | 'conclusion' | string;
  title: string;
  [key: string]: unknown;
}

export interface CqExplainProof {
  mode: 'asserted' | 'derived' | 'unproven' | string;
  rule?: string | null;
  axioms?: { iri?: string; type?: string; chain?: string[]; inverse?: string }[];
  premises?: { subject: string; predicate: string; object: string; source?: string }[];
  conclusion?: { subject: string; predicate: string; object: string };
}

export interface CqCaseExplain {
  id?: string | null;
  cq?: string | null;
  state: string;
  query: string;
  expect_source: 'case' | 'override' | string;
  detail: Record<string, unknown>;
  steps: CqExplainStep[];
  proofs?: CqExplainProof[];
}

/** #632：能力卡（静态教学卡，六条能力线，四面同源）。 */
export interface CapabilityCard {
  id: string;
  name: string;
  category: string;
  category_label: string;
  title: string;
  definition: string;
  inputs: string[];
  outputs: string[];
  acceptance: string[];
  responsibility: { human: string; agent: string };
  entrance: { human: string; agent: string };
  example_prompt: string;
  minimal_sequence: string[];
  roles: string[];
}

export interface CapabilityCategory {
  category: string;
  label: string;
  card_id: string;
}

export interface CapabilityCardsResponse {
  version: number;
  categories: CapabilityCategory[];
  count: number;
  cards: CapabilityCard[];
}

export interface CapabilityCardDetailResponse {
  version: number;
  card: CapabilityCard;
}

/** #632：工作台首页状态聚合（只读投影，不排序不建议）。 */
export interface HomeBadge {
  key: string;
  label: string;
  /** 未知计数（如 MCP 状态读取失败）为 null，页面显示「—」而不是编造 0。 */
  count: number | null;
  href: string;
  filter: { page: string; param: string; value: string };
}

/** #637：最近活动（统一事件信封的只读投影）。 */
export interface HomeActivityItem {
  source: 'training' | 'advice' | 'advice_request' | 'extraction' | 'audit' | string;
  kind?: string;
  ts: string;
  actor_type?: string;
  actor: string;
  round_id?: string | null;
  subject_ref?: string | null;
  event_id?: string | null;
  summary: string;
  action: string;
  href: string;
  content?: Record<string, unknown>;
}

export interface HomeActivityResponse {
  domain: string;
  display_name: string;
  generated_at: string;
  total: number;
  items: HomeActivityItem[];
}

/** 一致性检查（形状由领域实现决定，质量页只渲染通用字段）。 */
export interface ConsistencyResult {
  consistent?: boolean;
  assignment_count?: number;
  conflicts?: Array<Record<string, unknown> | string>;
  notes?: string[];
  reason?: string;
  [key: string]: unknown;
}

export interface HomeQualityStatus {
  state: 'not_run' | 'pass' | 'fail' | string;
  label: string;
  ran_at?: string | null;
}

export interface HomeStatusResponse {
  domain: string;
  display_name: string;
  imported: boolean;
  /** #736：当前领域是否内置示例领域 */
  sample?: boolean;
  generated_at: string;
  empty: boolean;
  /** #736：当前领域级空态（不被其它领域的导入工作区数量压掉） */
  domain_empty?: boolean;
  signals: Record<string, boolean>;
  counts: Record<string, number>;
  badges: HomeBadge[];
  /** #739：质量能力线的真实运行状态（无历史时为 not_run） */
  quality?: HomeQualityStatus;
  references: Record<string, number>;
}

/** #632：智能体名册（只读投影、可重算）。 */
export interface AgentMetric {
  key: string;
  label: string;
  value: unknown;
  display: string;
  available: boolean;
  source: string;
}

export interface AgentRoleBrief {
  code: string;
  name: string;
  has_agent_card: boolean;
  non_delegable: boolean;
}

export interface AgentRoleDef extends AgentRoleBrief {
  aliases: string[];
  capability_cards: string[];
  responsibility: string;
}

export interface AgentSessionInfo {
  session_id: string;
  client_name: string;
  client_version: string;
  protocol_version: string;
  endpoint: string;
  transport: string;
  domain: string;
  initialized_at: string;
  last_seen_at: string;
  tool_calls: number;
  write_actions: number;
  last_tool: string;
}

export interface AgentCard {
  kind: 'agent' | 'session' | 'manual' | 'anonymous' | 'empty' | 'hidden' | string;
  identity_kind: string;
  id: string;
  name: string;
  actor: string;
  actor_type: string;
  role: AgentRoleBrief | null;
  role_label: string;
  default_hidden: boolean;
  hidden_reason: string;
  hidden_group: string;
  metrics: AgentMetric[];
  recent_at: string | null;
  trace_total: number;
  third_metric: AgentMetric;
  sources: string[];
  event_counts?: Record<string, number>;
  capability_cards: string[];
  title?: string;
  hint?: string;
  message?: string;
  non_identity?: boolean;
  status?: string;
  production?: boolean;
  status_label?: string;
  session?: AgentSessionInfo;
  anonymous_events?: number;
  anonymous_ratio?: number | null;
  anonymous_ratio_display?: string;
}

/** #725：按客户端名归并后的 MCP 连接会话明细 */
export interface AgentClientSession {
  session_id: string;
  initialized_at: string;
  last_seen_at: string;
  tool_calls: number;
  write_actions: number;
  last_tool: string;
  endpoint: string;
  domain: string;
  transport: string;
  client_version: string;
  protocol_version: string;
}

export interface AgentClient {
  id: string;
  name: string;
  unsigned: boolean;
  role: AgentRoleBrief | null;
  role_label: string;
  connections: number;
  tool_calls: number;
  write_actions: number;
  production: boolean;
  last_tool: string;
  first_seen_at: string | null;
  last_seen_at: string | null;
  endpoints: string[];
  sessions: AgentClientSession[];
  hidden: boolean;
  hidden_reason: string;
  hidden_group: string;
}

export interface OtherChannelRow {
  domain: string;
  connections: number;
  tool_calls: number;
  write_actions: number;
}

export interface OtherChannels {
  connections: number;
  tool_calls: number;
  write_actions: number;
  by_domain: OtherChannelRow[];
}

export interface AgentProjectTeamAgent {
  agent_id: string;
  roles: string[];
}

export interface AgentProjectLastValidation {
  at: string | null;
  result: string | null;
  artifact_seq: number | null;
  message: string | null;
}

export interface AgentProjectDevelopmentItem {
  id: string;
  name: string;
  package_name: string | null;
  status: string;
  team_template: string;
  team_template_label: string;
  agents: number;
  roles: string[];
  roles_merged: boolean;
  team_agents: AgentProjectTeamAgent[];
  tokens_issued: number;
  submissions: number;
  last_submission_at: string | null;
  submitter: string | null;
  submitter_bound: boolean;
  last_validation: AgentProjectLastValidation | null;
  last_activity: string | null;
}

export interface AgentProjectDevelopment {
  unavailable: boolean;
  role_labels: Record<string, string>;
  projects: number;
  active: number;
  agents: number;
  submissions: number;
  recent_at: string | null;
  items: AgentProjectDevelopmentItem[];
}

export interface AgentEventsSummary {
  agent_total: number;
  named: number;
  anonymous: number;
  anonymous_ratio: number | null;
  anonymous_ratio_display: string;
  hidden_human: number;
  hidden_other: number;
  recent_at: string | null;
  recent_at_display: string;
}

export interface AgentConnectionsSummary {
  clients: number;
  production_clients: number;
  idle_clients: number;
  total: number;
  tool_calls: number;
  write_actions: number;
  hidden_clients: number;
  hidden_total: number;
  recent_at: string | null;
  recent_at_display: string;
}

export interface AgentsMcpConfig {
  transport: string;
  url: string;
  cq_url: string;
  domain: string;
  port: number;
  start_command: string;
  stdio_command: string;
  note?: string;
}

export interface AgentsWizardStep {
  id: string;
  order: number;
  title: string;
  description: string;
  mcp?: AgentsMcpConfig;
  actor_convention?: string;
  sessions?: AgentSessionInfo[];
  sessions_count?: number;
  /** #725：连接验证按客户端分组展示 */
  clients?: AgentClient[];
  example_prompt?: string;
  example_prompt_hint?: string;
}

export interface AgentsResponse {
  version: number;
  domain: string;
  display_name: string;
  imported: boolean;
  generated_at: string;
  replayable: boolean;
  empty: boolean;
  summary: {
    events: AgentEventsSummary;
    connections: AgentConnectionsSummary;
    other_channels: OtherChannels;
  };
  human: {
    events: number;
    recent_at: string | null;
    recent_at_display: string;
    note: string;
  };
  cards: AgentCard[];
  clients: AgentClient[];
  project_development: AgentProjectDevelopment;
  roles: AgentRoleDef[];
  actor_convention: string;
  mcp: AgentsMcpConfig;
  wizard: { steps: AgentsWizardStep[] };
}

export const api = {
  health: () => request<Record<string, unknown>>('/api/health'),

  /** 本体状态（mode: default | imported | generic，供前端判断领域推理可用性） */
  status: () => request<{ mode: 'default' | 'imported' | 'generic'; ontology: string; dirty: boolean; pending_changes: number }>('/api/ontology/status'),

  /** 领域图数据（图谱渲染） */
  ontology: () => request<GraphData>('/api/domains/current/ontology'),

  /** 领域声明的图谱分组（只读展示约定；未声明时 groups 为空数组） */
  graphGroups: () => request<{ groups: GraphGroup[] }>('/api/domains/current/ontology/graph-groups'),

  /** 物化 diff：原始断言 / 推理新增 */
  materialized: () => request<MaterializedResponse>('/api/ontology/materialized'),

  /** 单条三元组的结构化证明（GET /api/ontology/proof，#55） */
  proof: (s: string, p: string, o: string) =>
    request<ProofResponse>(
      `/api/ontology/proof?${new URLSearchParams({ s, p, o })}`,
    ),

  /** 节点 / 关系的原始三元组（#144）：只读，含字面量 */
  describe: (iri: string, includeAsObject = false) =>
    request<DescribeResponse>('/api/ontology/describe', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ iri, include_as_object: includeAsObject }),
    }),

  /** #374：SPARQL 查询并在图谱上高亮命中（与 /api/query 同契约）。 */
  queryVisual: (sparql: string, reasoning: 'owlrl' | 'none' = 'owlrl') =>
    request<QueryVisualResult>('/api/query/visual', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ sparql, reasoning }),
    }),

  /** #534：只读预览单条规则文件的派生结果（dry_run，不改当前本体）。 */
  rulesPreview: (file: string) =>
    request<GuideRulesReport>('/api/domains/current/rules/preview', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ file }),
    }),

  /** CQ 集（#150）：读当前集 + 概览 summary */
  cqSet: () => request<CqSetResponse>('/api/domains/current/cq/set'),

  /** #319 / #320：出题配置（只作用当前工作区） */
  cqPrompts: () => request<CqPromptsResponse>('/api/domains/current/cq/prompts'),

  cqSavePrompts: (config: CqPromptsConfig) =>
    request<CqPromptsResponse>('/api/domains/current/cq/prompts', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ config }),
    }),

  cqResetPrompts: () =>
    request<CqPromptsResponse>('/api/domains/current/cq/prompts', { method: 'DELETE' }),

  /** #389：单题四步轨迹；传 expect 即「结构化试跑」，只读不落盘。 */
  cqExplain: (caseId: string, expect?: Record<string, unknown> | boolean | number) =>
    request<CqCaseExplain>(
      `/api/domains/current/cq/cases/${encodeURIComponent(caseId)}/regression/explain`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(expect === undefined ? {} : { expect }),
      },
    ),

  /** #306：出题要求（人可见、可改、可删，下一次出题生效） */
  cqRequirements: () =>
    request<CqRequirementsResponse>('/api/domains/current/cq/requirements'),

  cqSaveRequirements: (items: CqRequirement[]) =>
    request<CqRequirementsResponse>('/api/domains/current/cq/requirements', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ items }),
    }),

  /** #510：疑似同类要求的归纳候选；只读，确认前资产不变。 */
  cqRequirementCandidates: () =>
    request<RequirementCandidatesResponse>('/api/domains/current/cq/requirements/candidates'),

  /** #510：人确认后合并多条要求；合并条目保留 merged_from。 */
  cqMergeRequirements: (itemIds: string[], text: string, rule?: string) =>
    request<RequirementMergeResponse>('/api/domains/current/cq/requirements/merge', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ item_ids: itemIds, text, rule: rule || null }),
    }),

  /** #320 补充：预览出题指令；传草稿配置 / 要求可看未保存的编辑结果 */
  cqPromptsPreview: (config: CqPromptsConfig, items: CqRequirement[]) =>
    request<CqPromptsPreviewResponse>('/api/domains/current/cq/prompts/preview', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ config, items }),
    }),

  /** 训练现场自举（#196）：状态 / 待决 / 待跟进 / 缺口 / 下一步 */
  cqResume: (depth: 'snapshot' | 'full' = 'snapshot', round = '') => {
    const params = new URLSearchParams({ depth });
    if (round) params.set('round', round);
    return request<CqResumeResponse>(`/api/domains/current/cq/resume?${params}`);
  },

  /** 训练时间线（#197）：四源聚合，只读；#766 支持服务端分页（offset / total） */
  cqTimeline: (params: { since?: string; kinds?: string; limit?: number; offset?: number; round?: string } = {}) => {
    const query = new URLSearchParams();
    if (params.since) query.set('since', params.since);
    if (params.kinds) query.set('kinds', params.kinds);
    if (params.limit) query.set('limit', String(params.limit));
    if (params.offset) query.set('offset', String(params.offset));
    if (params.round) query.set('round', params.round);
    return request<CqTimelineResponse>(`/api/domains/current/cq/timeline?${query}`);
  },

  /** 决策反馈（#198）：来源与操作者由服务端注入，不接受状态参数 */
  cqDecision: (payload: {
    action: 'ask' | 'feedback' | 'withdraw';
    /** #451：轮次归属；前端从 cq_resume.current_round 取，不手工输入。 */
    round_id?: string;
    kind?: string;
    question?: string;
    options?: string[];
    recommended?: string;
    reason?: string;
    background?: string;
    case_id?: string;
    decision_id?: string;
    feedback_text?: string;
    option?: string;
    follow_up_with?: string;
    conclusion?: 'adopt' | 'reject' | 'defer';
    basis?: 'self' | 'expert';
    authorized?: boolean;
    context?: string;
    method?: string;
  }) =>
    request<CqDecisionResponse>('/api/domains/current/cq/decision', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),

  /** 题干提及覆盖（#215）：只读，字面口径；#467 可按轮只看该轮涉及的题 */
  cqCoverage: (round = '') => {
    const query = round ? `?round=${encodeURIComponent(round)}` : '';
    return request<CqCoverageResponse>(`/api/domains/current/cq/coverage${query}`);
  },

  /** 协同/质量指标（#239）；#467 可按轮 */
  cqMetrics: (round = '') => {
    const query = round ? `?round=${encodeURIComponent(round)}` : '';
    return request<CqMetricsResponse>(`/api/domains/current/cq/metrics${query}`);
  },

  /** 轮次清单（#466）：当前轮 + 全部轮次。#531 缺省只回 CQ 轮，改进轮走 improvement */
  cqRounds: (kind: 'cq' | 'improvement' | 'all' = 'cq') =>
    request<CqRoundListResponse>(`/api/domains/current/cq/rounds?kind=${kind}`),

  /** 开轮（#466）：写 round_opened */
  cqOpenRound: (payload: { round_id: string; snapshot_ref?: string; baseline?: string; note?: string }) =>
    request<CqRoundListResponse & { event: unknown }>('/api/domains/current/cq/rounds', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),

  /** 收轮（#466）：写 round_closed */
  cqCloseRound: (roundId: string, payload: {
    outcome: 'closed' | 'abandoned' | 'carried'; next_round?: string; note?: string;
  }) =>
    request<CqRoundListResponse & { event: unknown }>(
      `/api/domains/current/cq/rounds/${encodeURIComponent(roundId)}/close`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      },
    ),

  /** 按轮反查题目（#467）：只读，从事件流推导 */
  cqRoundCases: (roundId: string) =>
    request<{ ontology_id: string; round_id: string; case_ids: string[]; count: number }>(
      `/api/domains/current/cq/rounds/${encodeURIComponent(roundId)}/cases`,
    ),

  /** 记录一次工作台打开（#239 填充率底座） */
  cqTelemetryView: (payload: { pending: boolean }) =>
    request<{ ok: boolean; event: unknown }>('/api/domains/current/cq/telemetry/view', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),

  /** 请求智能体生成候选题（#243 / G11） */
  cqRequestCases: (payload: { note?: string } = {}) =>
    request<{ ok: boolean; action: CqAction }>('/api/domains/current/cq/cases/request', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),

  /** 标记机器行动完成 / 失败 / 取消（#264：人可取消自己发起的请求） */
  cqActionComplete: (actionId: string, status: 'done' | 'failed' | 'cancelled', note = '') =>
    request<{ ok: boolean; event: unknown }>(
      `/api/domains/current/cq/actions/${encodeURIComponent(actionId)}/complete`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ status, note }),
      },
    ),

  /** 单题事件流（#219）：时间正序的题卷 */
  cqCaseEvents: (caseId: string, limit = 500) =>
    request<{ ontology_id: string; case_id: string; items: CqTimelineItem[] }>(
      `/api/domains/current/cq/cases/${encodeURIComponent(caseId)}/events?limit=${limit}`,
    ),

  /** CQ 集整集覆盖（PUT） */
  cqPut: (payload: { suite: string; version?: number; cases: CqSetCase[] }) =>
    request<CqSetResponse>('/api/domains/current/cq/set', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),

  /** CQ 集整集导入（multipart JSON） */
  cqImport: (file: File) => {
    const form = new FormData();
    form.append('file', file);
    return request<{ status: string; ontology_id: string; suite: string; cases: number }>(
      '/api/domains/current/cq/import',
      { method: 'POST', body: form },
    );
  },

  /** CQ 集导出地址（附件下载；format: json / cq-test / junit） */
  cqExportUrl: (format: 'json' | 'cq-test' | 'junit' | 'markdown' = 'json') =>
    `/api/domains/current/cq/export?format=${format}`,

  /** 单题 CRUD（#154）；#455：roundId 取自 cq_resume.current_round，写入审计与训练事件 */
  cqAddCase: (payload: Partial<CqSetCase>, roundId = '') => {
    const query = roundId ? `?round_id=${encodeURIComponent(roundId)}` : '';
    return request<CqSetResponse & { case: CqSetCase }>(
      `/api/domains/current/cq/cases${query}`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      },
    );
  },

  cqUpdateCase: (caseId: string, patch: Partial<CqSetCase>, roundId = '') => {
    const query = roundId ? `?round_id=${encodeURIComponent(roundId)}` : '';
    return request<CqSetResponse & { case: CqSetCase }>(
      `/api/domains/current/cq/cases/${encodeURIComponent(caseId)}${query}`,
      {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(patch),
      },
    );
  },

  cqDeleteCase: (caseId: string, roundId = '') => {
    const query = roundId ? `?round_id=${encodeURIComponent(roundId)}` : '';
    return request<CqSetResponse & { deleted: CqSetCase }>(
      `/api/domains/current/cq/cases/${encodeURIComponent(caseId)}${query}`,
      { method: 'DELETE' },
    );
  },

  /** #332：处置一道题（审核通过并启用 / 修改 / 拒绝出队 / 暂缓）；#455 带轮次 */
  cqDispose: (caseId: string, action: string, note = '', roundId = '') =>
    request<CqDispositionResponse>(
      `/api/domains/current/cq/cases/${encodeURIComponent(caseId)}/disposition`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          action,
          note,
          ...(roundId ? { round_id: roundId } : {}),
        }),
      },
    ),

  /** #338：单题回归（调试；不写 runs/、不算覆盖率） */
  cqRunCase: (caseId: string) =>
    request<CqCaseRunResult>(
      `/api/domains/current/cq/cases/${encodeURIComponent(caseId)}/regression/run`,
      { method: 'POST' },
    ),

  /** 回归执行与历史（#156） */
  cqRun: (actorType: 'human' | 'agent' = 'human', sourceId?: string, roundId = '') =>
    request<CqRun & { trend_delta: number | null }>('/api/domains/current/cq/regression/run', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        actor_type: actorType,
        ...(sourceId ? { source_id: sourceId } : {}),
        ...(roundId ? { round_id: roundId } : {}),
      }),
    }),

  cqRuns: (limit = 20, round = '') => {
    const params = new URLSearchParams({ limit: String(limit) });
    if (round) params.set('round', round);
    return request<{ ontology_id: string; round_id?: string; runs: CqRun[] }>(
      `/api/domains/current/cq/runs?${params}`,
    );
  },

  /** CQ 变更审计（#165） */
  cqAudit: (limit = 50, offset = 0, caseId = '') => {
    const params = new URLSearchParams({ limit: String(limit), offset: String(offset) });
    if (caseId) params.set('case_id', caseId);
    return request<{ ontology_id: string; entries: CqAuditEntry[] }>(
      `/api/domains/current/cq/audit?${params}`,
    );
  },

  /** CQ 依据定位（#124） */
  cqLocate: (cq: string, conclusionFields?: string[]) =>
    request<CqLocateResult>('/api/domains/current/cq/locate', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        cq,
        ...(conclusionFields ? { conclusion_fields: conclusionFields } : {}),
      }),
    }),

  /** #347：按条目取图内公理（只读，不进审计、不落盘） */
  cqAxioms: (item: string) =>
    request<CqAxiomsResult>(
      `/api/domains/current/cq/axioms?item=${encodeURIComponent(item)}`,
    ),

  /**
   * 当前本体原始文本（格式可能是 RDF/XML / Turtle / JSON-LD 等，#405）。
   * `filename` 是完整落盘名（导入态含 uuid 前缀，供排查对账）；
   * `display_name` 去掉了 uuid 前缀，标题与下载名用它（#132）；
   * `format` / `media_type` / `extension` 反映实际格式，源码高亮与下载据此选择。
   */
  source: () =>
    request<{
      filename: string; display_name?: string; content: string;
      format?: string; media_type?: string; extension?: string;
    }>('/api/ontology/source'),

  /** 上传并加载本体到推理引擎（进入通用模式） */
  loadOntology: (file: File) => {
    const form = new FormData();
    form.append('file', file);
    return request<{
      status: string; path: string; domain?: string; display_name?: string;
      format?: string;
      triples_before: number; classes: number; individuals: number;
    }>(
      '/api/ontology/load',
      { method: 'POST', body: form },
    );
  },

  /** 重新推理统计 */
  infer: () => request<InferStats>('/api/infer'),

  /** #277：MCP 领域同步状态 / 立即同步 */
  mcpSyncStatus: () => request<McpSyncStatus>('/api/domains/current/mcp-sync'),
  syncMcpDomain: () =>
    request<McpSyncStatus>('/api/domains/current/mcp-sync', { method: 'POST' }),

  /** #276：导入工作区清单 / 详情 / 退出导入 / 分级清理 */
  listOntologyWorkspaces: () =>
    request<{ current: string | null; workspaces: OntologyWorkspaceSummary[] }>(
      '/api/ontology/workspaces',
    ),
  ontologyWorkspace: (workspaceId: string) =>
    request<OntologyWorkspaceSummary>(
      `/api/ontology/workspaces/${encodeURIComponent(workspaceId)}`,
    ),
  // #366：名字直说目标——切回**默认领域**，不会回到上一个导入工作区。
  switchToDefaultDomain: () =>
    request<{
      status: string;
      exited: boolean;
      switched?: boolean;
      domain: string;
      workspace?: string;
      note?: string;
    } & McpFollowResult>(
      '/api/ontology/switch-to-default-domain',
      { method: 'POST' },
    ),
  deleteWorkspaceSource: (workspaceId: string) =>
    request<{ status: string; exited: boolean; workspace: string } & McpFollowResult>(
      `/api/ontology/workspaces/${encodeURIComponent(workspaceId)}/source`,
      { method: 'DELETE' },
    ),
  deleteWorkspace: (workspaceId: string, cascadeCq = true) =>
    request<{
      status: string; exited: boolean; workspace: string; audit?: string;
    } & McpFollowResult>(
      `/api/ontology/workspaces/${encodeURIComponent(workspaceId)}?cascade_cq=${cascadeCq}`,
      { method: 'DELETE' },
    ),

  /** 导出物化本体（Turtle 或 RDF/XML），返回 Blob */
  async exportMaterialized(format: 'turtle' | 'rdfxml'): Promise<Blob> {
    const res = await fetch(`/api/ontology/export?format=${format}`);
    if (!res.ok) throw new Error(`导出失败: ${res.status} ${res.statusText}`);
    return res.blob();
  },

  /** #391 / #544：建议列表（按审核态 / 运营态 / 类别 / 请求状态过滤；只读） */
  adviceList: (params: {
    review?: string;
    status?: string;
    category?: string;
    request_status?: string;
  } = {}) => {
    const query = new URLSearchParams();
    if (params.review) query.set('review', params.review);
    if (params.status) query.set('status', params.status);
    if (params.category) query.set('category', params.category);
    if (params.request_status) query.set('request_status', params.request_status);
    const suffix = query.toString() ? `?${query.toString()}` : '';
    return request<AdviceListResponse>(`/api/domains/current/advice${suffix}`);
  },

  adviceDetail: (proposalId: string) =>
    request<AdviceDetailResponse>(`/api/domains/current/advice/${encodeURIComponent(proposalId)}`),

  /** 预检：G1/G2 + 冲突扫描 + 引擎副本预演；不改审核态、不写本体 */
  advicePreflight: (proposalId: string) =>
    request<AdvicePreflightResponse>(
      `/api/domains/current/advice/${encodeURIComponent(proposalId)}/preflight`,
      { method: 'POST' },
    ),

  /** 四动作处置；采纳时后端预检通过才写盘，失败返回 ApiError.detail.preflight */
  adviceDispose: (proposalId: string, action: string, note = '', roundId = '') =>
    request<AdviceDispositionResponse>(
      `/api/domains/current/advice/${encodeURIComponent(proposalId)}/disposition`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action, note, round_id: roundId }),
      },
    ),

  /** 建议上下文（与 MCP ontology_advice_context 同一份装配；只读） */
  adviceContext: () => request<AdviceContextResponse>('/api/domains/current/advice/context'),

  adviceRequirements: () =>
    request<AdviceRequirementsResponse>('/api/domains/current/advice/requirements'),

  adviceSaveRequirements: (items: AdviceRequirement[]) =>
    request<AdviceRequirementsResponse>('/api/domains/current/advice/requirements', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ items }),
    }),

  adviceRequirementCandidates: () =>
    request<RequirementCandidatesResponse>('/api/domains/current/advice/requirements/candidates'),

  adviceMergeRequirements: (itemIds: string[], text: string, rule?: string) =>
    request<RequirementMergeResponse>('/api/domains/current/advice/requirements/merge', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ item_ids: itemIds, text, rule: rule || null }),
    }),

  advicePrompts: () =>
    request<AdvicePromptsResponse>('/api/domains/current/advice/prompts'),

  adviceSavePrompts: (config: AdvicePromptsConfig) =>
    request<AdvicePromptsResponse>('/api/domains/current/advice/prompts', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ config }),
    }),

  adviceResetPrompts: () =>
    request<AdvicePromptsResponse>('/api/domains/current/advice/prompts', { method: 'DELETE' }),

  advicePromptsPreview: (config: AdvicePromptsConfig, items: AdviceRequirement[]) =>
    request<AdvicePromptsPreview>('/api/domains/current/advice/prompts/preview', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ config, items }),
    }),

  adviceCreateRequest: (title: string, detail = '') =>
    request<{ request: AdviceRequestCard }>('/api/domains/current/advice/requests', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ title, detail }),
    }),

  adviceWithdrawRequest: (requestId: string) =>
    request<{ request: AdviceRequestCard }>(
      `/api/domains/current/advice/requests/${encodeURIComponent(requestId)}`,
      { method: 'DELETE' },
    ),

  /** #544：开一轮改进（轮号留空自动分配） */
  adviceRoundOpen: (payload: {
    round_id?: string; note?: string; baseline?: string; snapshot_ref?: string;
  } = {}) =>
    request<AdviceRoundResponse>('/api/domains/current/advice/round/open', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),

  /** #544：收轮前只读预览四條判据，不写事件 */
  adviceRoundPreview: (roundId: string) =>
    request<AdviceRoundPreview>(
      `/api/domains/current/advice/rounds/preview?round_id=${encodeURIComponent(roundId)}`,
    ),

  /** #544：收一轮改进（先落判据再收口） */
  adviceRoundClose: (roundId: string, payload: {
    outcome?: 'closed' | 'abandoned' | 'carried'; note?: string;
  } = {}) =>
    request<AdviceRoundResponse>('/api/domains/current/advice/round/close', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ round_id: roundId, ...payload }),
    }),

  /** #622：领域资料清单 / 检索 / 正文 / 上传 / 删除 / 标签 / 转换 */
  materialsList: (params: {
    format?: string; track?: string; tag?: string; status?: string;
  } = {}) => {
    const query = new URLSearchParams();
    if (params.format) query.set('format', params.format);
    if (params.track) query.set('track', params.track);
    if (params.tag) query.set('tag', params.tag);
    if (params.status) query.set('status', params.status);
    const suffix = query.toString() ? `?${query.toString()}` : '';
    return request<MaterialsListResponse>(`/api/domains/current/materials${suffix}`);
  },

  materialsSearch: (q: string, params: {
    limit?: number; format?: string; track?: string;
  } = {}) => {
    const query = new URLSearchParams();
    if (q) query.set('q', q);
    if (params.limit) query.set('limit', String(params.limit));
    if (params.format) query.set('format', params.format);
    if (params.track) query.set('track', params.track);
    return request<MaterialSearchResponse>(
      `/api/domains/current/materials/search?${query.toString()}`,
    );
  },

  materialsContent: (fileId: string, format = '') => {
    const suffix = format ? `?format=${encodeURIComponent(format)}` : '';
    return request<MaterialReadResponse>(
      `/api/domains/current/materials/${encodeURIComponent(fileId)}/content${suffix}`,
    );
  },

  materialsUpload: (file: File, options: MaterialsUploadOptions = {}) => {
    const form = new FormData();
    form.append('file', file);
    if (options.tags) form.append('tags', options.tags);
    if (options.epoch) form.append('epoch', options.epoch);
    return request<MaterialUploadResponse>('/api/domains/current/materials', {
      method: 'POST',
      body: form,
    });
  },

  materialsDelete: (fileId: string, epoch = '') => {
    const query = epoch ? `?epoch=${encodeURIComponent(epoch)}` : '';
    return request<MaterialWriteResponse>(
      `/api/domains/current/materials/${encodeURIComponent(fileId)}${query}`,
      { method: 'DELETE' },
    );
  },

  materialsUpdateTags: (fileId: string, tags: string[], epoch = '') =>
    request<MaterialWriteResponse>(
      `/api/domains/current/materials/${encodeURIComponent(fileId)}/tags`,
      {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(epoch ? { tags, epoch } : { tags }),
      },
    ),

  materialsConvert: (fileId: string, epoch = '', force = true) => {
    const query = new URLSearchParams();
    if (force) query.set('force', 'true');
    if (epoch) query.set('epoch', epoch);
    const suffix = query.toString() ? `?${query.toString()}` : '';
    return request<MaterialWriteResponse>(
      `/api/domains/current/materials/${encodeURIComponent(fileId)}/convert${suffix}`,
      { method: 'POST' },
    );
  },

  /** #623：原料审核列表（默认按合成分降序，带 stale 投影与五态 / 标签计数） */
  extractsList: (params: {
    status?: string;
    category?: string;
    label?: string;
    source_doc?: string;
    file_id?: string;
    q?: string;
    sort?: string;
    refresh?: boolean;
  } = {}) => {
    const query = new URLSearchParams();
    if (params.status) query.set('status', params.status);
    if (params.category) query.set('category', params.category);
    if (params.label) query.set('label', params.label);
    if (params.source_doc) query.set('source_doc', params.source_doc);
    if (params.file_id) query.set('file_id', params.file_id);
    if (params.q) query.set('q', params.q);
    if (params.sort) query.set('sort', params.sort);
    if (params.refresh !== undefined) query.set('refresh', String(params.refresh));
    const suffix = query.toString() ? `?${query.toString()}` : '';
    return request<ExtractsListResponse>(`/api/domains/current/extracts${suffix}`);
  },

  /** #623：单条原料详情（含五维明细 / 来源资料与正文对照） */
  extractDetail: (extractId: string) =>
    request<ExtractDetailResponse>(
      `/api/domains/current/extracts/${encodeURIComponent(extractId)}`,
    ),

  /** #623 / #624：批量流转 / stale 三处置 / 改判 */
  extractsBatch: (options: ExtractsBatchOptions) =>
    request<ExtractsBatchResponse>('/api/domains/current/extracts/batch', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(options),
    }),

  /** #623 E2：抽取提示词（可编辑段 / 只读契约段，三层合并） */
  extractionPrompts: () =>
    request<ExtractionPromptsResponse>('/api/domains/current/extraction/prompts'),

  extractionPromptsSave: (config: Record<string, unknown>, epoch = '') =>
    request<ExtractionPromptsResponse>('/api/domains/current/extraction/prompts', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(epoch ? { config, epoch } : { config }),
    }),

  extractionPromptsReset: (epoch = '') => {
    const suffix = epoch ? `?epoch=${encodeURIComponent(epoch)}` : '';
    return request<ExtractionPromptsResponse>(
      `/api/domains/current/extraction/prompts${suffix}`,
      { method: 'DELETE' },
    );
  },

  extractionPromptsPreview: (payload: {
    config?: Record<string, unknown>;
    material_ids?: string[];
  } = {}) =>
    request<ExtractionPromptsPreviewResponse>(
      '/api/domains/current/extraction/prompts/preview',
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      },
    ),

  /** #624：原料评分配置（权重 / 阈值 / 标签，三层合并） */
  extractionScoring: () =>
    request<ExtractionScoringConfigResponse>('/api/domains/current/extraction/scoring'),

  extractionScoringSave: (config: Record<string, unknown>, epoch = '') =>
    request<ExtractionScoringConfigResponse>('/api/domains/current/extraction/scoring', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(epoch ? { config, epoch } : { config }),
    }),

  extractionScoringReset: (epoch = '') => {
    const suffix = epoch ? `?epoch=${encodeURIComponent(epoch)}` : '';
    return request<ExtractionScoringConfigResponse>(
      `/api/domains/current/extraction/scoring${suffix}`,
      { method: 'DELETE' },
    );
  },

  extractionScoringPreview: (payload: {
    config?: Record<string, unknown>;
    items?: Array<Record<string, unknown>>;
  } = {}) =>
    request<ExtractionScoringPreviewResponse>(
      '/api/domains/current/extraction/scoring/preview',
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      },
    ),

  /** 当前本体 → 结构化编辑模型（在线编辑） */
  editModel: () => request<EditModelPayload>('/api/ontology/edit-model'),

  /** 保存编辑结果（另存 / 覆盖），返回落盘路径与重推理 stats */
  saveModel: (model: unknown, filename: string, mode: 'new' | 'overwrite') =>
    request<SaveModelResponse>('/api/ontology/save', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ model, filename, mode }),
    }),

  /** 本体保存审计（#492）：成功 / 被拦截都返回；可按建议编号过滤 */
  ontologyAudit: (params: {
    domain?: string; ontology_id?: string; path?: string; proposal_id?: string; limit?: number;
  } = {}) => {
    const query = new URLSearchParams();
    if (params.domain) query.set('domain', params.domain);
    if (params.ontology_id) query.set('ontology_id', params.ontology_id);
    if (params.path) query.set('path', params.path);
    if (params.proposal_id) query.set('proposal_id', params.proposal_id);
    if (params.limit) query.set('limit', String(params.limit));
    return request<{ ontology_id: string; entries: OntologySaveAuditEntry[] }>(
      `/api/ontology/audit?${query}`,
    );
  },

  /** 下载保存的本体文件 */
  downloadUrl: (name: string) => `/api/ontology/download?name=${encodeURIComponent(name)}`,

  /** 已安装领域 + 当前领域（页头领域切换器） */
  domains: () => request<DomainInfo>('/api/domains'),

  /**
   * L3 跨包切换。后端语义是「装好了再换」：失败（不存在/契约不满足/本体加载失败）
   * 一律 400 且旧领域继续服务，所以前端失败时只需提示，不必回滚任何状态。
   */
  activateDomain: (name: string) =>
    request<DomainSwitchResult>(`/api/domains/${encodeURIComponent(name)}/activate`, { method: 'POST' }),

  /** L2 同包重载：重读领域代码（adapter.py）+ 重建引擎，改领域代码后用它 */
  reloadDomain: () => request<DomainSwitchResult>('/api/domains/reload', { method: 'POST' }),

  /** #681：鉴权模式状态（本机可信 / 双 token） */
  authStatus: () =>
    request<{ mode: string; token_required: boolean; admin_token_configured: boolean; remote_mode: boolean; warning?: string | null }>(
      '/api/auth/status',
    ),

  /** #679：领域包中心读取面 */
  domainDetail: (name: string) =>
    request<DomainDetailResponse>(`/api/domains/${encodeURIComponent(name)}`),
  domainHealth: (name: string) =>
    request<Record<string, unknown>>(`/api/domains/${encodeURIComponent(name)}/health`),
  domainAudit: (name: string) =>
    request<{ package: string; entries: DomainAuditEntry[] }>(
      `/api/domains/${encodeURIComponent(name)}/audit`,
    ),
  domainExportUrl: (name: string) => `/api/domains/${encodeURIComponent(name)}/export`,
  packages: () =>
    request<{ packages: Array<Record<string, unknown>>; count: number }>('/api/packages'),
  packageDetail: (name: string) =>
    request<{
      package: Record<string, unknown>;
      project: DomainProjectDetail | null;
      legacyClaim?: boolean;
      legacy_claim?: boolean;
      legacy_project_id?: string | null;
      claimable_projects?: Array<{ id: string; name: string; package_name?: string | null; status?: string }>;
    }>(
      `/api/packages/${encodeURIComponent(name)}`,
    ),
  /** #690：ADMIN 一次性认领 legacy 合成项目占用的包名 */
  claimPackage: (name: string, targetProjectId: string) =>
    request<{
      ok: boolean;
      package: string;
      from_project_id: string;
      to_project_id: string;
      owner_project_id: string;
      legacy_project_id?: string | null;
      legacy_claim: boolean;
      claimed_at?: string;
    }>(`/api/packages/${encodeURIComponent(name)}/claim`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ target_project_id: targetProjectId }),
    }),

  /** #679：authoring 契约 / 模板 / 兼容矩阵 */
  authoringContract: () => request<AuthoringContract>('/api/authoring/contract'),
  authoringTemplates: () =>
    request<{
      templates: Array<{ id: string; name: string; description?: string; files?: string[]; download_url?: string }>;
      _minimal: { id: string; name?: string; files: Record<string, string> };
    }>('/api/authoring/templates'),
  authoringCompat: () => request<AuthoringCompat>('/api/authoring/compat'),
  authoringTemplateDownloadUrl: (id = '_minimal') =>
    `/api/authoring/templates/${encodeURIComponent(id)}`,

  /** #679–#684：DomainProject 协作面 */
  domainProjects: (includeArchived = true) =>
    request<{ projects: DomainProjectSummary[]; count: number }>(
      `/api/domain-projects?include_archived=${includeArchived}`,
    ),
  domainProject: (id: string) =>
    request<DomainProjectDetail>(`/api/domain-projects/${encodeURIComponent(id)}`),
  createDomainProject: (payload: Record<string, unknown>) =>
    request<DomainProjectDetail>('/api/domain-projects', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
  updateDomainProject: (id: string, patch: Record<string, unknown>) =>
    request<DomainProjectDetail>(`/api/domain-projects/${encodeURIComponent(id)}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(patch),
    }),
  planDomainProject: (id: string, payload: Record<string, unknown>) =>
    request<DomainProjectDetail>(`/api/domain-projects/${encodeURIComponent(id)}/plan`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
  archiveDomainProject: (id: string) =>
    request<DomainProjectDetail>(`/api/domain-projects/${encodeURIComponent(id)}/archive`, { method: 'POST' }),
  deleteDomainProject: (id: string) =>
    request<{ ok: boolean; deleted: string }>(`/api/domain-projects/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  submitDomainArtifact: (id: string, file: File, idempotencyKey: string, evidence?: ReviewEvidence[]) => {
    const form = new FormData();
    form.append('file', file);
    form.append('idempotency_key', idempotencyKey);
    if (evidence && evidence.length > 0) form.append('evidence', JSON.stringify(evidence));
    return request<DomainArtifact>(`/api/domain-projects/${encodeURIComponent(id)}/artifacts`, {
      method: 'POST',
      body: form,
    });
  },
  validateDomainArtifact: (id: string, artifactSeq?: number | null) =>
    request<DomainValidation>(`/api/domain-projects/${encodeURIComponent(id)}/validate`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(artifactSeq != null ? { artifact_seq: artifactSeq } : {}),
    }),
  reviewDomainProject: (
    id: string,
    payload: { artifact_seq: number; decision: 'approve' | 'return' | 'reject'; comment?: string; evidence?: ReviewEvidence[] },
  ) =>
    request<DomainReview>(`/api/domain-projects/${encodeURIComponent(id)}/reviews`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
  createDomainRelease: (id: string, version: string, artifactSeq: number) =>
    request<DomainRelease>(`/api/domain-projects/${encodeURIComponent(id)}/releases`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ version, artifact_seq: artifactSeq }),
    }),
  /** #728：release 包体下载地址（admin 按钮用；后端仍以权限矩阵为准） */
  releasePackageUrl: (id: string, version: string) =>
    `/api/domain-projects/${encodeURIComponent(id)}/releases/${encodeURIComponent(version)}/package`,
  /** #727：从训练后的源码生成训练固化产物（仅 ADMIN；仍需人工审核后才可发布） */
  createTrainingExport: (id: string) =>
    request<DomainArtifact & { fallback_runtime?: boolean; warnings?: string[]; project_id?: string }>(
      `/api/domain-projects/${encodeURIComponent(id)}/artifacts/training-export`,
      { method: 'POST' },
    ),
  /** #685：P1 六任务 gate（T1–T6 输出 pass/fail/manual）与 ready 条件证据 */
  projectGates: (id: string) =>
    request<{
      project_id: string;
      artifact_seq: number;
      tasks: Array<{ task: string; gate?: string; result: string; evidence?: unknown; fix?: string }>;
      summary: { ok: boolean; pass: number; fail: number; manual: number; exit_code: number };
      ready: boolean;
      ready_conditions: Array<{ key: string; label: string; ok: boolean; evidence: unknown }>;
      note?: string;
    }>(`/api/domain-projects/${encodeURIComponent(id)}/gates`),
  /** #713：待审产物包内白名单判断材料（只读；不解包执行、不改运行态） */
  projectArtifactFiles: (id: string, params?: { artifact_seq?: number; kind?: string; name?: string }) => {
    const query = new URLSearchParams();
    if (params?.artifact_seq != null) query.set('artifact_seq', String(params.artifact_seq));
    if (params?.kind) query.set('kind', params.kind);
    if (params?.name) query.set('name', params.name);
    const suffix = query.toString() ? `?${query.toString()}` : '';
    return request<{
      project_id: string;
      artifact_seq: number;
      files: Array<{ kind: string; label: string; name: string; size: number; truncated?: boolean; content: string }>;
      by_kind?: Record<string, Array<{ kind: string; label: string; name: string; size: number; truncated?: boolean; content: string }>>;
      count: number;
    }>(`/api/domain-projects/${encodeURIComponent(id)}/artifact-files${suffix}`);
  },
  /** #691：团队设置（GET 只读；PATCH/POST 受控变更，仅 ADMIN_TOKEN） */
  projectTeam: (id: string) =>
    request<TeamView>(`/api/domain-projects/${encodeURIComponent(id)}/team`),
  updateProjectTeam: (id: string, payload: { team_template: string; expected_locked_at?: string | null; reason?: string }) =>
    request<TeamView>(`/api/domain-projects/${encodeURIComponent(id)}/team`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
  createProjectTeam: (id: string, payload: { team_template: string; reason?: string }) =>
    request<TeamView>(`/api/domain-projects/${encodeURIComponent(id)}/teams`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
  recordProjectRoleRun: (id: string, payload: { role: string; status?: string; summary?: string }) =>
    request<TeamView & { ok: boolean; role_run: Record<string, unknown> }>(
      `/api/domain-projects/${encodeURIComponent(id)}/team/role-runs`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      },
    ),

  listDomainReleases: (id: string) =>
    request<{ releases: DomainRelease[] }>(`/api/domain-projects/${encodeURIComponent(id)}/releases`),
  diffDomainReleases: (id: string, oldVersion: string, newVersion: string) =>
    request<{
      any_change: boolean;
      changes: Record<string, { before?: string | null; after?: string | null; changed: boolean }>;
      from?: Record<string, unknown>;
      to?: Record<string, unknown>;
    }>(`/api/domain-projects/${encodeURIComponent(id)}/releases/diff?old=${encodeURIComponent(oldVersion)}&new=${encodeURIComponent(newVersion)}`),
  /** #689：install 只记账（不替换 domains/，响应无 backup_id） */
  installDomainRelease: (id: string, version: string) =>
    request<Record<string, unknown> & {
      recorded: boolean;
      activated: boolean;
      install_record_id: string;
      release_version: string;
      checksum?: string;
      idempotent?: boolean;
    }>(
      `/api/domain-projects/${encodeURIComponent(id)}/releases/${encodeURIComponent(version)}/install`,
      { method: 'POST' },
    ),
  /** #689：activate 才备份旧版、替换 domains/、L3 全局切换 */
  activateDomainRelease: (id: string, version: string) =>
    request<Record<string, unknown> & {
      activated: boolean;
      activated_at?: string;
      activate_record_id?: string;
      release_version: string;
      checksum?: string;
      backup_id?: string | null;
      health?: Record<string, unknown>;
      mcp_sync?: Record<string, unknown>;
    }>(
      `/api/domain-projects/${encodeURIComponent(id)}/releases/${encodeURIComponent(version)}/activate`,
      { method: 'POST' },
    ),
  deprecateDomainRelease: (id: string, version: string, reason: string) =>
    request<DomainRelease>(`/api/domain-projects/${encodeURIComponent(id)}/releases/${encodeURIComponent(version)}/deprecate`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ reason }),
    }),
  revokeDomainRelease: (id: string, version: string, reason: string) =>
    request<DomainRelease>(`/api/domain-projects/${encodeURIComponent(id)}/releases/${encodeURIComponent(version)}/revoke`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ reason }),
    }),
  setDomainProjectSource: (id: string, payload: Record<string, unknown>) =>
    request<DomainProjectDetail>(`/api/domain-projects/${encodeURIComponent(id)}/source`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
  syncDomainProjectSource: (id: string) =>
    request<{ ok: boolean; source: DomainSourceInfo; artifact?: DomainArtifact | null; artifact_error?: string | null }>(
      `/api/domain-projects/${encodeURIComponent(id)}/source/sync`,
      { method: 'POST' },
    ),
  convertDomainProjectSource: (id: string) =>
    request<DomainProjectDetail>(`/api/domain-projects/${encodeURIComponent(id)}/source/convert`, { method: 'POST' }),
  /** #686：项目资料快照 API（上传 / 删除仅 ADMIN；智能体只读） */
  projectMaterials: (id: string) =>
    request<ProjectMaterialsResponse>(`/api/domain-projects/${encodeURIComponent(id)}/materials`),
  projectMaterial: (id: string, materialId: string) =>
    request<{ project_id: string; material: ProjectMaterial }>(
      `/api/domain-projects/${encodeURIComponent(id)}/materials/${encodeURIComponent(materialId)}`,
    ),
  projectMaterialContent: (id: string, materialId: string, format = '') => {
    const suffix = format ? `?format=${encodeURIComponent(format)}` : '';
    return request<ProjectMaterialContentResponse>(
      `/api/domain-projects/${encodeURIComponent(id)}/materials/${encodeURIComponent(materialId)}/content${suffix}`,
    );
  },
  uploadProjectMaterial: (id: string, file: File, tags = '') => {
    const form = new FormData();
    form.append('file', file);
    form.append('tags', tags);
    return request<{ project_id: string; material: ProjectMaterial; duplicate?: boolean; materials_id?: string | null }>(
      `/api/domain-projects/${encodeURIComponent(id)}/materials`,
      { method: 'POST', body: form },
    );
  },
  deleteProjectMaterial: (id: string, materialId: string) =>
    request<{ project_id: string; removed: boolean; material: ProjectMaterial; materials_id?: string | null }>(
      `/api/domain-projects/${encodeURIComponent(id)}/materials/${encodeURIComponent(materialId)}`,
      { method: 'DELETE' },
    ),
  copyProjectMaterialsFromDomain: (id: string, domain: string, materialIds: string[]) =>
    request<{ project_id: string; domain: string; copied: ProjectMaterial[]; count: number; materials_id?: string | null }>(
      `/api/domain-projects/${encodeURIComponent(id)}/materials/from-domain`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ domain, material_ids: materialIds }),
      },
    ),

  fromImportedWorkspace: (workspaceId: string) =>
    request<DomainProjectDetail>(`/api/domain-projects/from-imported/${encodeURIComponent(workspaceId)}`, { method: 'POST' }),

  /** #680 / #683：已安装领域生命周期 */
  installDomainPackage: (file: File, version: string, idempotencyKey: string, name = '') => {
    const form = new FormData();
    form.append('file', file);
    form.append('version', version);
    form.append('idempotency_key', idempotencyKey);
    if (name) form.append('name', name);
    return request<Record<string, unknown>>('/api/domains/install', { method: 'POST', body: form });
  },
  rollbackDomain: (name: string, targetVersion?: string) =>
    request<Record<string, unknown>>(`/api/domains/${encodeURIComponent(name)}/rollback`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(targetVersion ? { target_version: targetVersion } : {}),
    }),
  updateDomainToRelease: (name: string, payload: { project_id?: string; version: string }) =>
    request<Record<string, unknown>>(`/api/domains/${encodeURIComponent(name)}/update`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
  uninstallDomain: (name: string) =>
    request<Record<string, unknown>>(`/api/domains/${encodeURIComponent(name)}?confirm=${encodeURIComponent(name)}`, {
      method: 'DELETE',
    }),

  /** #681：项目级 AGENT_TOKEN 管理 */
  issueAgentToken: (projectId: string, expiresInSeconds = 86400, extra?: { actor?: string; agent_id?: string; role_group?: string }) =>
    request<{ token: string; token_id: string; project_id: string; expires_at: string; actor: string; agent_id?: string | null; role_group?: string | null; warning?: string }>(
      '/api/admin/agent-tokens',
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ project_id: projectId, expires_in_seconds: expiresInSeconds, ...(extra || {}) }),
      },
    ),
  listAgentTokens: (projectId?: string) =>
    request<{ tokens: DomainToken[] }>(
      `/api/admin/agent-tokens${projectId ? `?project_id=${encodeURIComponent(projectId)}` : ''}`,
    ),
  revokeAgentToken: (tokenId: string) =>
    request<{ ok: boolean; token: DomainToken }>(`/api/admin/agent-tokens/${encodeURIComponent(tokenId)}`, {
      method: 'DELETE',
    }),

  /** #679：导入工作区切换 / 源文件导出 */
  activateWorkspace: (workspaceId: string) =>
    request<{ status: string; workspace_id: string; domain: string; display_name?: string; loaded_at?: string; triples?: number } & McpFollowResult>(
      `/api/ontology/workspaces/${encodeURIComponent(workspaceId)}/activate`,
      { method: 'POST' },
    ),
  workspaceSourceUrl: (workspaceId: string) =>
    `/api/ontology/workspaces/${encodeURIComponent(workspaceId)}/source`,

  /** #770：完整迁移包导出（仅 ADMIN；含包体 / 工作区业务资产） */
  domainBundleExportUrl: (name: string, options: MigrationBundleOptions = { include_metrics: true, include_runs: true }) =>
    `/api/domains/${encodeURIComponent(name)}/export-bundle?include_metrics=${options.include_metrics ? 'true' : 'false'}&include_runs=${options.include_runs ? 'true' : 'false'}`,
  workspaceBundleExportUrl: (workspaceId: string, options: MigrationBundleOptions = { include_metrics: true, include_runs: true }) =>
    `/api/ontology/workspaces/${encodeURIComponent(workspaceId)}/export-bundle?include_metrics=${options.include_metrics ? 'true' : 'false'}&include_runs=${options.include_runs ? 'true' : 'false'}`,
  /** #770：导入完整迁移包（preflight=true 只预检，不修改运行态） */
  preflightImportBundle: (file: File) => {
    const form = new FormData();
    form.append('file', file);
    form.append('preflight', 'true');
    return request<MigrationBundleReport>('/api/migration/import-bundle', { method: 'POST', body: form });
  },
  importBundle: (file: File, confirmOverwrite = false) => {
    const form = new FormData();
    form.append('file', file);
    form.append('confirm_overwrite', confirmOverwrite ? 'true' : 'false');
    return request<MigrationBundleReport>('/api/migration/import-bundle', { method: 'POST', body: form });
  },

  /** #679 / #756：全局审计与安装记录（服务端分页 + 可选包名过滤） */
  globalAudit: (params: { limit?: number; offset?: number; package?: string } = {}) => {
    const query = new URLSearchParams();
    if (params.limit != null) query.set('limit', String(params.limit));
    if (params.offset != null) query.set('offset', String(params.offset));
    const pkg = (params.package || '').trim();
    if (pkg) query.set('package', pkg);
    const suffix = query.toString() ? `?${query.toString()}` : '';
    return request<{ entries: DomainAuditEntry[]; total: number; limit: number; offset: number }>(
      `/api/domain-projects/audit${suffix}`,
    );
  },

  /**
   * 当前领域使用说明（唯一出口）：声明 + 运行态实测 + 对账 + 示例题。
   * 只读；换包成功后重拉一次即可整体替换，不缓存跨包数据。
   */
  guide: () => request<DomainGuide>('/api/domains/current/guide'),

  /** #632：能力卡文档列表（只读、与 MCP capability_cards / CLI cards / Web 抽屉同源）。 */
  capabilityCards: (params: { category?: string } = {}) => {
    const query = new URLSearchParams();
    if (params.category) query.set('category', params.category);
    const suffix = query.toString() ? `?${query.toString()}` : '';
    return request<CapabilityCardsResponse>(`/api/domains/current/capability-cards${suffix}`);
  },

  /** #632：单张能力卡详情（按 id / 中文名 / category）。 */
  capabilityCard: (id: string) =>
    request<CapabilityCardDetailResponse>(
      `/api/domains/current/capability-cards?id=${encodeURIComponent(id)}`,
    ),

  /** #632：工作台首页状态聚合（五计数徽标 + 空系统判定；只读）。 */
  homeStatus: () => request<HomeStatusResponse>('/api/home/status'),

  /** #637：最近活动（时间倒序，只读）。 */
  homeActivity: (limit = 8) =>
    request<HomeActivityResponse>(`/api/home/activity?limit=${limit}`),

  /** 一致性检查（仅当领域声明 consistency 能力时可用）。 */
  consistency: () =>
    request<ConsistencyResult>('/api/domains/current/consistency', { method: 'POST' }),

  /** #632：智能体名册（只读投影、可重算）。 */
  agents: () => request<AgentsResponse>('/api/agents'),

  /** 发一次只读能力查询（示例题「用示例问一次」）。永不改图、不落盘。 */
  queryCapability: (kind: string, params: Record<string, unknown>) =>
    request<Record<string, unknown>>('/api/domains/current/capabilities/query', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ kind, params }),
    }),

  /** 只读推演（#115）：断言图副本上施加改动，返回 baseline / simulated 对比 */
  simulate: (payload: {
    capability: string;
    params: Record<string, unknown>;
    edits: GuideSimulateEdit[];
  }) =>
    request<SimulationResult>('/api/domains/current/simulate', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),

  /**
   * 向任意只读端点 POST 一个 JSON 体（示例题的通用端点分支）。
   * 路径与请求体都由 guide 的 `endpoint` + `params` 决定，前端不解释字段名。
   */
  postJson: (path: string, body: Record<string, unknown>) =>
    request<Record<string, unknown>>(path, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }),

  /** 只读 GET 端点：题目 params 原样变成查询串（如推导依据 /api/ontology/proof）。 */
  getJson: (path: string, params: Record<string, unknown>) => {
    const query = new URLSearchParams();
    for (const [key, value] of Object.entries(params)) {
      if (value === undefined || value === null) continue;
      query.set(key, String(value));
    }
    const suffix = query.toString();
    return request<Record<string, unknown>>(`${path}${suffix ? `?${suffix}` : ''}`);
  },
};
