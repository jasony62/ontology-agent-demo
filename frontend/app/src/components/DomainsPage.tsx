import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { FormEvent, KeyboardEvent as ReactKeyboardEvent } from 'react';
import { api, ApiError } from '../api/client';
import type {
  AuthoringCompat,
  AuthoringContract,
  DomainArtifact,
  DomainAuditEntry,
  DomainDetailResponse,
  DomainInfo,
  DomainProjectDetail,
  DomainProjectSummary,
  DomainRelease,
  DomainSourceInfo,
  DomainValidation,
  InstalledDomainDetail,
  MaterialItem,
  OntologyWorkspaceSummary,
  ProjectMaterial,
  ProjectMaterialContentResponse,
  ReviewEvidence,
  TeamView,
} from '../api/client';
import PageHeader from './PageHeader';
import ViewTabs from './ViewTabs';
import DomainInstallModal from './DomainInstallModal';
import ClearImportedModal from './ClearImportedModal';
import { BundleExportModal, BundleImportModal } from './MigrationModals';
import { DOMAINS_TABS, navigate, routeHash } from '../lib/routes';
import { formatTime } from '../lib/format';
import { PROJECT_STATUS_LABELS, projectNextAction } from '../lib/projectLabels';
import { useDialogA11y } from '../lib/useDialogA11y';

interface Props {
  active: string;
  domainName: string;
  projectId?: string;
  /** #695：旧深链 #/domains/contracts 规范化到已安装并自动打开「开发规范」 */
  initialDevSpecOpen?: boolean;
  /** #736：空态「新建领域包」深链直接打开新建项目弹窗 */
  initialNewProject?: boolean;
  onWorkspaceChanged?: () => void | Promise<void>;
  onOpenImport?: () => void;
}

const SOURCE_KIND_LABELS: Record<string, string> = {
  managed: '项目托管',
  upload: '上传 zip',
  imported: '导入本体',
  linked: '外部目录',
  git: 'Git 快照',
  unknown: '未记录',
};

const ACTION_LABELS: Record<string, string> = {
  'project.created': '创建项目',
  'project.updated': '更新项目',
  'project.planned': '生成任务包',
  'brief.lock_changed': '调整回填锁',
  'brief.backfilled': '智能体回填项目目标',
  'project.archived': '归档项目',
  'project.deleted': '删除项目',
  'project.from_imported': '从导入本体创建项目',
  'artifact.submitted': '提交产物',
  'artifact.validated': '契约校验',
  'artifact.training_export': '生成训练固化产物',
  'review.approve': '审核通过',
  'review.return': '退回修改',
  'review.reject': '拒绝',
  'release.created': '创建 release',
  'release.downloaded': '下载 release 包体',
  'release.deprecate': '弃用 release',
  'release.revoke': '撤回 release',
  'install.success': '安装成功',
  'install.recorded': '创建安装记录',
  'install.failed': '安装失败',
  'activate.success': '激活成功',
  'activate.failed': '激活失败',
  'claim': '认领历史包名',
  'package.claimed': '认领历史包名',
  'team_template.changed': '切换团队模板',
  'team.created': '新建团队记录',
  'role_run.recorded': '记录 RoleRun',
  'update.success': '更新成功',
  'update.failed': '更新失败',
  'rollback.success': '回滚成功',
  'rollback.failed': '回滚失败',
  'uninstall.success': '卸载成功',
  'domain.activate': '切换领域',
  'domain.reload': '重载领域',
  'domain.export': '导出领域包',
  'domain.export_bundle': '导出完整迁移包',
  'domain.import_bundle': '导入完整迁移包',
  'workspace.export_bundle': '导出完整迁移包',
  'workspace.import_bundle': '导入完整迁移包',
  'token.issued': '签发 AGENT_TOKEN',
  'token.revoked': '吊销 AGENT_TOKEN',
  'source.set': '登记来源',
  'source.synced': '同步快照',
  'source.sync_failed': '同步失败',
  'source.converted': '转系统托管',
  'auth.denied': '鉴权拒绝',
  'ontology.load': '导入本体',
  'workspace.delete': '删除工作区',
  'workspace.source.delete': '删除本体源文件',
  'workspace.activate': '切换导入本体',
};

function actionLabel(action: string): string {
  if (ACTION_LABELS[action]) return ACTION_LABELS[action];
  if (action.startsWith('token.')) return action;
  return action;
}

/** #770：鉴权模式（本机可信模式按 ADMIN 展示迁移入口；显隐只是 UX，后端仍以 ADMIN 为准）。 */
function useAuthMode(enabled = true): string {
  const [mode, setMode] = useState('');
  useEffect(() => {
    if (!enabled) return;
    let cancelled = false;
    api.authStatus()
      .then((data) => { if (!cancelled) setMode(data.mode || ''); })
      .catch(() => { if (!cancelled) setMode(''); });
    return () => { cancelled = true; };
  }, [enabled]);
  return mode;
}

function statusLabel(status: string): string {
  return PROJECT_STATUS_LABELS[status] ?? status;
}

// #706 / #708：项目详情七阶段信息分组（仅用于分组，不是权限门禁）
type ProjectStageKey = 'materials' | 'goal' | 'handoff' | 'develop' | 'accept' | 'release' | 'record';

const PROJECT_STAGES: Array<{ key: ProjectStageKey; index: string; label: string }> = [
  { key: 'materials', index: '01', label: '资料' },
  { key: 'goal', index: '02', label: '目标' },
  { key: 'handoff', index: '03', label: '交接' },
  { key: 'develop', index: '04', label: '开发' },
  { key: 'accept', index: '05', label: '验收' },
  { key: 'release', index: '06', label: '发布' },
  { key: 'record', index: '07', label: '记录' },
];

const PROJECT_STAGE_LABELS: Record<ProjectStageKey, string> = {
  materials: '资料',
  goal: '目标',
  handoff: '交接',
  develop: '开发',
  accept: '验收',
  release: '发布',
  record: '记录',
};

function labelForStage(stage: ProjectStageKey): string {
  return `去${PROJECT_STAGE_LABELS[stage]}`;
}

// #708：7 项可由智能体读资料后补全的说明字段（goal 由人填写，不在回填范围）。
type BriefBackfillKey = 'scope' | 'non_goals' | 'cqs' | 'terms' | 'examples' | 'rules_source' | 'acceptance';
const BRIEF_BACKFILL_KEYS: BriefBackfillKey[] = ['scope', 'non_goals', 'cqs', 'terms', 'examples', 'rules_source', 'acceptance'];
const BRIEF_BACKFILL_LABELS: Record<BriefBackfillKey, string> = {
  scope: '覆盖范围',
  non_goals: '不覆盖什么',
  cqs: '典型问题',
  terms: '业务术语',
  examples: '输入输出示例',
  rules_source: '规则依据',
  acceptance: '完成标准',
};
const DEFAULT_PROJECT_MCP_ENDPOINT = 'http://127.0.0.1:9000/mcp/project';
const PROJECT_MCP_TOOLS = [
  'domain_project_context',
  'domain_project_materials',
  'domain_project_material_read',
  'domain_project_brief_update',
];

// #721：包名与后端 #720 同规则（^[a-z_][a-z0-9_]*$ + 保留字 + 长度上限）
const PACKAGE_NAME_RE = /^[a-z_][a-z0-9_]*$/;
const RESERVED_PACKAGE_NAMES = new Set(['current', 'imported']);
const PACKAGE_NAME_MAX_LEN = 64;
const PACKAGE_NAME_HINT = '小写字母或下划线开头，只含小写字母、数字、下划线；不能含横线、点、空格、中文；不能用 current、imported。例：customer_ops 可，customer-ops、1crm、current 不可';

function packageNameIssue(value: string): string {
  const text = value.trim();
  if (!text) return '';
  if (text.length > PACKAGE_NAME_MAX_LEN) return `包名过长（最多 ${PACKAGE_NAME_MAX_LEN} 个字符）`;
  if (RESERVED_PACKAGE_NAMES.has(text) || !PACKAGE_NAME_RE.test(text)) {
    return '包名不合法：须小写字母或下划线开头，只含小写字母、数字、下划线；不能含横线、点、空格、中文；不能用 current / imported';
  }
  return '';
}

function clockTime(date = new Date()): string {
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`;
}

function shortTime(date = new Date()): string {
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

function artifactSortKey(art: { submitted_at?: string; artifact_seq?: number }): [number, number] {
  const ts = Date.parse(art.submitted_at || '');
  return [Number.isFinite(ts) ? ts : 0, Number(art.artifact_seq || 0)];
}

function defaultProjectStage(detail: DomainProjectDetail): ProjectStageKey {
  const status = detail.status || '';
  const briefGoal = String(((detail.brief || {}) as Record<string, unknown>).goal || '').trim();
  const hasPacket = Boolean(detail.task_packet);
  const hasArtifact = Boolean(detail.current_artifact_seq);
  const hasActiveToken = (detail.tokens || []).some((token) => token.active);
  if (status === 'archived' || detail.archived) return 'record';
  if (['approved', 'installed', 'active', 'rolled_back'].includes(status)) return 'release';
  if (['submitted', 'validating', 'needs_fix', 'ready_for_review', 'rejected'].includes(status)) return 'accept';
  if (status === 'draft') return 'materials';
  if (status === 'brief_ready') return 'goal';
  if (hasPacket && hasArtifact) return 'accept';
  if (status === 'building' || hasActiveToken) return 'develop';
  if (status === 'planned' || hasPacket) return 'handoff';
  if (briefGoal) return 'goal';
  return 'materials';
}

const STAGE_LEADS: Record<ProjectStageKey, { done: string; todo: string }> = {
  materials: {
    done: '已有项目资料。资料是事实源，可继续上传、引用或查看正文；接下来到「目标」确认项目目标。',
    todo: '先上传或从当前领域引用项目资料；资料正文默认折叠，点开即可核对。没有资料也可以先到「目标」填写。',
  },
  goal: {
    done: '目标已填写。7 项说明可以由智能体读资料后补全或手动填写；确认后到「交接」生成任务包。',
    todo: '先填写「这个包要解决什么问题」。其余 7 项可以自己填；若资料已引用且空项多，点「让智能体补全项目目标」看「要不要接 / 怎么接 / 接了做什么」三段判断后再决定。',
  },
  handoff: {
    done: '任务包已生成。复制 Markdown 或开发提示交给智能体，拿到 zip 后回「验收」提交。',
    todo: '先生成任务包并复制给智能体，拿到 zip 后回「验收」提交。',
  },
  develop: {
    done: '已收到产物，不需要在这里填写；到「验收」查看自动检查与校验报告。',
    todo: '智能体在外部开发。这里没有要填的，只需看有没有回音：产物到达后到「验收」查看校验并做决定；长时间没回音时，回「交接」查看交接材料，或到顶部「接入设置」检查访问凭证是否仍有效。',
  },
  accept: {
    done: '当前产物已批准。到「发布」生成版本并做发布前检查。',
    todo: '上传产物、看安装校验、做人工决定；发布检查在发布阶段。审核证据可以跳回资料正文核对。',
  },
  release: {
    done: '已激活发布版本。需要更新、回滚、弃用、撤回或对比版本时在这里处理。',
    todo: '从已批准的产物生成发布版本，先安装生成记录，再激活替换运行态。',
  },
  record: {
    done: '追溯项目做过的操作；归档和删除都在这里，删除仅对未安装的项目开放。',
    todo: '追溯项目做过的操作；归档和删除都在这里，删除仅对未安装的项目开放。',
  },
};

function timelineLabel(item: { action: string; fields?: unknown; label?: unknown }): string {
  if (typeof item.label === 'string' && item.label) {
    return item.label
      .replace(/保存 Brief/g, '保存项目目标')
      .replace(/Brief 就绪/g, '目标已填写')
      .replace(/Brief/g, '项目目标');
  }
  if (item.action === 'project.updated' && Array.isArray(item.fields)
    && (item.fields.includes('brief') || item.fields.includes('goal'))) {
    return '保存项目目标，项目进入目标已填写';
  }
  return actionLabel(item.action);
}

function sourceKindLabel(kind?: string): string {
  if (!kind) return '未记录';
  return SOURCE_KIND_LABELS[kind] || kind;
}

const TEAM_TEMPLATE_LABELS: Record<string, string> = {
  light: '轻量',
  standard: '标准',
  strict: '严格',
};

const TEAM_TEMPLATE_DESCRIPTIONS: Record<string, string> = {
  light: '1 个通用开发智能体承担 6 个角色，共享项目工作区；质检 / 出题标自审。',
  standard: '3 个智能体分组（知识 / 建模 / 质检训练），3 个 session 与 3 组 token；出题标自审。',
  strict: '6 个角色各自独立智能体、session 与角色级 token，无自审；每 session 独立工作区。',
};

function teamTemplateLabel(template?: string | null): string {
  if (!template) return '轻量';
  return TEAM_TEMPLATE_LABELS[template] || template;
}

function teamSourceLabel(source?: string | null): string {
  if (source === 'user_selected') return '用户选择';
  if (source === 'recommended') return '系统推荐';
  return source || '系统推荐';
}

function displaySource(source?: string | null): string {
  if (!source) return '未记录';
  if (source.startsWith('project:')) return `项目 ${source.slice(8)}`;
  return source;
}

async function copyText(text: string): Promise<boolean> {
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    /* 回落 execCommand */
  }
  try {
    const area = document.createElement('textarea');
    area.value = text;
    document.body.appendChild(area);
    area.select();
    const ok = document.execCommand?.('copy');
    area.remove();
    return Boolean(ok);
  } catch {
    return false;
  }
}

function withCurrentHost(raw: string): string {
  if (!raw) return raw;
  try {
    const url = new URL(raw);
    url.hostname = window.location.hostname;
    return url.toString().replace(/\/$/, '');
  } catch {
    return raw;
  }
}

function artifactSourceLabel(source?: string): string {
  if (source === 'mcp') return 'MCP 提交';
  if (source === 'upload') return '界面上传';
  if (source === 'admin_export') return '训练固化导出';
  return source || '未记录';
}

function waitedLabel(ts?: string): string {
  const value = ts ? new Date(ts).getTime() : NaN;
  if (!Number.isFinite(value)) return '约 1 小时';
  const hours = Math.max(0, Math.floor((Date.now() - value) / 3_600_000));
  if (hours >= 24) return `约 ${Math.floor(hours / 24)} 天`;
  return `约 ${Math.max(1, hours)} 小时`;
}

function t4HumanReviewRows(evidence: unknown): Array<{ id: string; rule: string; reason: string }> {
  if (!evidence || typeof evidence !== 'object') return [];
  const ev = evidence as Record<string, unknown>;
  const humanReview = Array.isArray(ev.human_review) ? ev.human_review.map((item) => String(item)) : [];
  const byCase = Array.isArray(ev.by_case) ? ev.by_case as Array<Record<string, unknown>> : [];
  const byRule = Array.isArray(ev.by_rule) ? ev.by_rule as Array<Record<string, unknown>> : [];
  const merged = [...byCase, ...byRule];
  const ids = [...humanReview];
  for (const entry of byCase) {
    const id = String(entry.id || '');
    if (id && !ids.includes(id) && (entry.verdict === 'undecided' || entry.detail === 'mode_decision')) ids.push(id);
  }
  for (const entry of byRule) {
    const id = String(entry.id || '');
    const gaps = Array.isArray(entry.gaps) ? (entry.gaps as unknown[]).map(String) : [];
    if (id && !ids.includes(id) && (gaps.includes('no_negative') || gaps.includes('no_boundary'))) ids.push(id);
  }
  return ids.map((id) => {
    const entry = merged.find((item) => String(item.id) === id);
    const gaps = Array.isArray(entry?.gaps) ? (entry!.gaps as unknown[]).map(String) : [];
    const detail = String(entry?.detail || '');
    const reasons: string[] = [];
    if (gaps.includes('no_negative')) reasons.push('缺反例');
    if (gaps.includes('no_boundary')) reasons.push('缺边界例');
    if (reasons.length === 0) {
      if (detail === 'mode_decision' || detail === 'no_expect' || detail === 'unsupported_operator' || (entry?.verdict === 'undecided' && !detail)) {
        reasons.push('预期不可判');
      } else if (entry?.reason) {
        reasons.push(String(entry.reason));
      } else {
        reasons.push('待人工裁定');
      }
    }
    const rule = entry?.rule ? String(entry.rule) : (entry && byRule.includes(entry) ? id : (entry?.source === 'cq_tests' ? '—' : (entry ? id : '—')));
    return { id, rule, reason: reasons.join('、') };
  });
}

function briefLines(value: unknown): string {
  if (Array.isArray(value)) return value.map((item) => String(item)).join('\n');
  return String(value ?? '');
}

function splitLines(value: string): string[] {
  return value.split(/\r?\n/).map((line) => line.trim()).filter(Boolean);
}

// #731 D2：保存项目目标的脏检查。多行字段先按 splitLines 归一，避免行尾空白造成假差异。
interface FormComparable {
  name: string;
  dev_agent: string;
  package_name: string;
  brief: {
    goal: string;
    scope: string[];
    non_goals: string[];
    cqs: string[];
    terms: string[];
    examples: string[];
    rules_source: string;
    acceptance: string[];
  };
}

function buildFormComparable(values: {
  name: string;
  devAgent: string;
  packageName: string;
  goal: string;
  scope: string;
  nonGoals: string;
  cqs: string;
  terms: string;
  examples: string;
  rulesSource: string;
  acceptance: string;
}): FormComparable {
  return {
    name: values.name.trim(),
    dev_agent: values.devAgent.trim(),
    package_name: values.packageName.trim(),
    brief: {
      goal: values.goal.trim(),
      scope: splitLines(values.scope),
      non_goals: splitLines(values.nonGoals),
      cqs: splitLines(values.cqs),
      terms: splitLines(values.terms),
      examples: splitLines(values.examples),
      rules_source: values.rulesSource.trim(),
      acceptance: splitLines(values.acceptance),
    },
  };
}

function countFormChanges(current: FormComparable, baseline: FormComparable): number {
  let count = 0;
  if (current.name !== baseline.name) count += 1;
  if (current.dev_agent !== baseline.dev_agent) count += 1;
  if (current.package_name !== baseline.package_name) count += 1;
  for (const key of ['goal', 'scope', 'non_goals', 'cqs', 'terms', 'examples', 'rules_source', 'acceptance'] as const) {
    if (JSON.stringify(current.brief[key]) !== JSON.stringify(baseline.brief[key])) count += 1;
  }
  return count;
}

function formatDate(value?: string | null): string {
  return value ? formatTime(value) : '—';
}

function useCopy(label: string): [string, (text: string, typeLabel?: string) => void] {
  const [copied, setCopied] = useState('');
  const onCopy = (text: string, typeLabel?: string) => {
    void copyText(text).then((ok) => {
      setCopied(ok ? `${typeLabel || label}已复制` : '复制失败，请手动选择文本');
      window.setTimeout(() => setCopied(''), 2200);
    });
  };
  return [copied, onCopy];
}

// ============================================================ 已安装

function InstalledTab({
  onWorkspaceChanged,
  onOpenInstall,
  onOpenImport,
  refreshKey,
}: {
  onWorkspaceChanged?: () => void | Promise<void>;
  onOpenInstall: () => void;
  onOpenImport: () => void;
  refreshKey?: number;
}) {
  const [info, setInfo] = useState<DomainInfo | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [search, setSearch] = useState('');
  const [sourceFilter, setSourceFilter] = useState('');
  const [statusFilter, setStatusFilter] = useState('');
  const [selected, setSelected] = useState<string | null>(null);
  // #700：详情抽屉接 Esc / 焦点循环；遮罩不再点击关闭。
  const detailDialogRef = useDialogA11y(() => setSelected(null), Boolean(selected));
  const [detail, setDetail] = useState<DomainDetailResponse | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState('');
  const [actionMsg, setActionMsg] = useState('');
  const [busy, setBusy] = useState('');
  const [confirmName, setConfirmName] = useState('');
  const [uninstallSwitchTarget, setUninstallSwitchTarget] = useState('');
  const [uninstallPending, setUninstallPending] = useState(false);
  const [rollbackTarget, setRollbackTarget] = useState('');
  const [updateTarget, setUpdateTarget] = useState('');
  // #690 / #689：legacy 认领与安装/激活态
  const [authMode, setAuthMode] = useState<string>('');
  const [bundleExportTarget, setBundleExportTarget] = useState<{ name: string; displayName?: string } | null>(null);
  const [claimOpen, setClaimOpen] = useState(false);
  const [claimTarget, setClaimTarget] = useState('');
  const [claimBusy, setClaimBusy] = useState(false);
  const [claimError, setClaimError] = useState('');

  const refresh = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      setInfo(await api.domains());
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { void refresh(); }, [refresh]);
  useEffect(() => {
    if (refreshKey && refreshKey > 0) void refresh();
  }, [refreshKey, refresh]);
  useEffect(() => {
    api.authStatus().then((data) => setAuthMode(data.mode || '')).catch(() => setAuthMode(''));
  }, []);

  const loadDetail = useCallback(async (name: string) => {
    setSelected(name);
    setDetailLoading(true);
    setDetailError('');
    setDetail(null);
    setConfirmName('');
    setUninstallSwitchTarget('');
    setUninstallPending(false);
    setRollbackTarget('');
    setUpdateTarget('');
    setClaimOpen(false);
    setClaimTarget('');
    setClaimError('');
    try {
      const data = await api.domainDetail(name);
      setDetail(data);
      const installed = data.releases.find((item) => item.status === 'current');
      const available = data.releases.find((item) => item.status === 'available');
      setRollbackTarget(available?.version || '');
      setUpdateTarget(available?.version || '');
      // 当前版本可能被 revoke/deprecate 标成其他 status；用 identity.current_release 再定位一次
      if (!installed && data.identity.current_release) {
        const currentRelease = data.releases.find((item) => item.version === data.identity.current_release);
        if (currentRelease) setRollbackTarget(available?.version || '');
      }
    } catch (e) {
      setDetailError(e instanceof Error ? e.message : String(e));
    } finally {
      setDetailLoading(false);
    }
  }, []);

  const rows = useMemo(() => {
    const list = info?.installed_details ?? [];
    return list.filter((item) => {
      const text = `${item.name} ${item.display_name ?? ''}`.toLowerCase();
      if (search.trim() && !text.includes(search.trim().toLowerCase())) return false;
      if (sourceFilter && (item.source_kind || 'unknown') !== sourceFilter) return false;
      if (statusFilter === 'ok' && item.health?.ok !== true) return false;
      if (statusFilter === 'drift' && item.health?.ok === true) return false;
      return true;
    });
  }, [info, search, sourceFilter, statusFilter]);

  const sourceOptions = useMemo(() => {
    const set = new Set<string>();
    for (const item of info?.installed_details ?? []) set.add(item.source_kind || 'unknown');
    return Array.from(set);
  }, [info]);

  const runAction = async (label: string, action: () => Promise<unknown>) => {
    setBusy(label);
    setActionMsg('');
    try {
      await action();
      setActionMsg(`${label}完成`);
      await refresh();
      if (selected) await loadDetail(selected);
      await onWorkspaceChanged?.();
    } catch (e) {
      setActionMsg(`${label}失败：${e instanceof Error ? e.message : String(e)}`);
    } finally {
      setBusy('');
    }
  };

  const canClaimLegacy = authMode === 'local';
  const openClaim = () => {
    const projects = detail?.claimable_projects || [];
    setClaimTarget(projects[0]?.id || '');
    setClaimError(projects.length === 0 ? '当前没有可认领的真实开发项目（项目包名需与包名一致）。' : '');
    setClaimOpen(true);
  };
  const submitClaim = async () => {
    if (!detail || !claimTarget) {
      setClaimError('请选择目标真实开发项目');
      return;
    }
    setClaimBusy(true);
    setClaimError('');
    try {
      const res = await api.claimPackage(detail.name, claimTarget);
      setClaimOpen(false);
      setActionMsg(`已认领历史包名：owner 从 ${res.from_project_id} 转为 ${res.to_project_id}（P0 不可撤销）`);
      await refresh();
      await loadDetail(detail.name);
      await onWorkspaceChanged?.();
    } catch (e) {
      setClaimError(e instanceof Error ? e.message : String(e));
    } finally {
      setClaimBusy(false);
    }
  };

  const detailReleases = detail?.releases ?? [];
  const installedVersions = detailReleases.filter((item) => item.status !== 'revoked' && item.status !== 'deprecated');
  const ownerProjectId = detail?.identity.owner_project_id || undefined;
  const isCurrentDomain = Boolean(detail && detail.name === info?.current);
  const hasActivateRecords = Boolean(detail && (detail.activate_records || []).length > 0);
  const hasInstallState = Boolean(detail && (
    (detail.install_records || []).length > 0
    || detail.installed_version
    || detail.current_release
    || detail.identity.current_release
  ));
  const currentStatusLabel = isCurrentDomain
    ? '当前生效'
    : hasActivateRecords
      ? '历史激活过'
      : hasInstallState
        ? '已安装，未生效'
        : '未激活';
  const otherInstalled = (info?.installed || []).filter((name) => name !== detail?.name);
  const uninstallErrorMessage = (e: unknown): string => {
    if (e instanceof ApiError && e.code === 'DOMAIN_ACTIVE') {
      return '这是当前运行领域。卸载会让系统没有领域可服务，需要先切换到其他领域再卸载。';
    }
    return e instanceof Error ? e.message : String(e);
  };
  const switchAndUninstall = async () => {
    if (!detail || !uninstallSwitchTarget) return;
    setBusy('切换并卸载');
    setActionMsg('');
    try {
      await api.activateDomain(uninstallSwitchTarget);
    } catch (e) {
      setActionMsg(`切换失败（当前领域保持不变）：${e instanceof Error ? e.message : String(e)}`);
      setBusy('');
      return;
    }
    try {
      await api.uninstallDomain(detail.name);
      setActionMsg('切换并卸载完成');
      setSelected(null);
      await refresh();
      await onWorkspaceChanged?.();
    } catch (e) {
      setActionMsg(`已切换到 ${uninstallSwitchTarget}，但卸载失败：${uninstallErrorMessage(e)}`);
      await refresh();
      await onWorkspaceChanged?.();
    } finally {
      setBusy('');
    }
  };
  const doUninstallNonCurrent = async () => {
    if (!detail) return;
    setUninstallPending(false);
    setBusy('卸载');
    setActionMsg('');
    try {
      await api.uninstallDomain(detail.name);
      setActionMsg('卸载完成');
      setSelected(null);
      await refresh();
      await onWorkspaceChanged?.();
    } catch (e) {
      setActionMsg(`卸载失败：${uninstallErrorMessage(e)}`);
    } finally {
      setBusy('');
    }
  };

  return (
    <div className="domains-tab domains-installed">
      <div className="domains-tab-toolbar">
        <div className="domains-filters">
          <label className="field domains-search">
            <span className="sr-only">搜索已安装领域</span>
            <input
              type="search"
              placeholder="搜索名称 / 显示名"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              aria-label="搜索已安装领域"
            />
          </label>
          <label className="field">
            <span>来源</span>
            <select value={sourceFilter} onChange={(e) => setSourceFilter(e.target.value)} aria-label="来源筛选">
              <option value="">全部来源</option>
              {sourceOptions.map((kind) => (
                <option key={kind} value={kind}>{sourceKindLabel(kind)}</option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>状态</span>
            <select value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)} aria-label="状态筛选">
              <option value="">全部状态</option>
              <option value="ok">健康</option>
              <option value="drift">存在漂移</option>
            </select>
          </label>
        </div>
        <div className="domains-actions">
          <button type="button" className="btn secondary" onClick={() => void refresh()} disabled={loading}>刷新</button>
        </div>
      </div>

      {error && (
        <div className="domains-state domains-state--error" role="alert">
          读取已安装领域失败：{error}
          <button type="button" className="btn link" onClick={() => void refresh()}>重试</button>
        </div>
      )}
      {loading && !info && <div className="domains-state">正在读取已安装领域…</div>}
      {!loading && !error && rows.length === 0 && (
        <div className="domains-state domains-empty">
          {info?.installed_details?.length ? '没有符合筛选条件的领域包。' : '尚未安装任何领域包。'}
        </div>
      )}

      {rows.length > 0 && (
        <div className="domains-table-wrap">
          <table className="domains-table">
            <thead>
              <tr>
                <th>名称 / 显示名</th>
                <th>版本</th>
                <th>来源</th>
                <th>状态</th>
                <th>能力数</th>
                <th>CQ 覆盖</th>
                <th>最近校验</th>
                <th>更新时间</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((item) => (
                <InstalledRow
                  key={item.name}
                  item={item}
                  onOpen={() => void loadDetail(item.name)}
                />
              ))}
            </tbody>
          </table>
        </div>
      )}

      {selected && (
        <div className="domain-drawer-backdrop" role="presentation">
          <aside
            className="domain-drawer"
            role="dialog"
            aria-modal="true"
            aria-label={`领域包详情 ${selected}`}
            tabIndex={-1}
            ref={detailDialogRef}
            onClick={(e) => e.stopPropagation()}
          >
            <div className="domain-drawer-head">
              <h3>
                {detail?.display_name || selected}
                {detail?.identity.sample && <span className="badge home-sample-badge">示例</span>}
              </h3>
              <button type="button" className="btn link" onClick={() => setSelected(null)} aria-label="关闭详情">×</button>
            </div>
            {detailLoading && <div className="domains-state">正在读取详情…</div>}
            {detailError && <div className="domains-state domains-state--error" role="alert">{detailError}</div>}
            {detail && (
              <div className="domain-drawer-body">
                {actionMsg && <div className="domains-banner" role="status">{actionMsg}</div>}
                <section className="domain-detail-section">
                  <h4>身份</h4>
                  <dl className="domain-kv">
                    <dt>包名</dt><dd><code>{detail.identity.name}</code></dd>
                    <dt>版本</dt><dd>{detail.identity.version || '未声明版本'}</dd>
                    <dt>当前 release</dt><dd>{detail.identity.current_release || '—'}</dd>
                    <dt>来源</dt><dd title={detail.identity.source || undefined}>{displaySource(detail.identity.source)}</dd>
                    <dt>checksum</dt><dd><code>{detail.identity.checksum || '—'}</code></dd>
                    <dt>所属项目</dt><dd>{detail.identity.owner_project_id || '—'}</dd>
                    <dt>更新时间</dt><dd>{formatDate(detail.identity.updated_at)}</dd>
                  </dl>
                </section>
                {(detail.legacyClaim || detail.legacy_claim) && (
                  <section className="domain-detail-section domain-legacy-claim">
                    <h4>历史包名待认领 <span className="badge domain-badge-fix">legacy</span></h4>
                    <p className="domain-muted">
                      当前 owner 是历史合成项目 <code>{detail.legacy_project_id || 'dp_legacy_' + detail.name}</code>；
                      认领后合成项目留史但不再占用 owner，P0 不可撤销。
                    </p>
                    {claimOpen ? (
                      <div className="domain-claim-panel">
                        {claimError && <div className="domain-error-text" role="alert">{claimError}</div>}
                        {(detail.claimable_projects?.length ?? 0) > 0 ? (
                          <label className="field">
                            <span>目标真实开发项目（仅列可认领）</span>
                            <select
                              aria-label="认领目标项目"
                              value={claimTarget}
                              onChange={(e) => setClaimTarget(e.target.value)}
                            >
                              {detail.claimable_projects!.map((project) => (
                                <option key={project.id} value={project.id}>
                                  {project.name}（{project.package_name || project.id}）
                                </option>
                              ))}
                            </select>
                          </label>
                        ) : (
                          <p className="domain-muted">没有可认领的真实开发项目；请先创建包名与 <code>{detail.name}</code> 一致的项目。</p>
                        )}
                        <p className="domain-warning-inline">确认后：合成项目留史但不再占用 owner，P0 不可撤销，不提供转交。</p>
                        <div className="domains-actions">
                          <button
                            type="button"
                            className="btn primary"
                            disabled={!canClaimLegacy || claimBusy || !claimTarget}
                            onClick={() => void submitClaim()}
                          >
                            {claimBusy ? '认领中…' : '确认认领'}
                          </button>
                          <button type="button" className="btn secondary" onClick={() => setClaimOpen(false)} disabled={claimBusy}>取消</button>
                        </div>
                      </div>
                    ) : (
                      <>
                        <div className="domains-actions">
                          <button
                            type="button"
                            className="btn"
                            disabled={!canClaimLegacy || busy !== ''}
                            title={!canClaimLegacy ? '非 ADMIN 或远程只读模式：认领需本机 ADMIN / ADMIN_TOKEN' : undefined}
                            onClick={openClaim}
                          >
                            认领历史包名
                          </button>
                        </div>
                        {!canClaimLegacy && (
                          <p className="domain-warning-inline">
                            非 ADMIN 或远程只读模式：认领仅本机 ADMIN / ADMIN_TOKEN 可用，当前按钮已禁用。
                          </p>
                        )}
                      </>
                    )}
                  </section>
                )}
                <section className="domain-detail-section">
                  <h4>健康</h4>
                  <dl className="domain-kv">
                    <dt>总体</dt>
                    <dd><span className={`badge ${detail.health.ok ? 'domain-badge-ok' : 'domain-badge-fix'}`}>{detail.health.ok ? '健康' : '需关注'}</span></dd>
                    <dt>漂移</dt><dd>{detail.health.drift === null || detail.health.drift === undefined ? '无安装记录，不判定' : detail.health.drift ? '存在漂移' : '一致'}</dd>
                    <dt>契约校验</dt><dd>{String((detail.health.checks as Record<string, unknown> | undefined)?.contract ? '通过' : '失败 / 未判定')}</dd>
                  </dl>
                  {Boolean(detail.health.contract && (detail.health.contract as Record<string, unknown>).error) && (
                    <p className="domain-error-text">{String((detail.health.contract as Record<string, unknown>).error)}</p>
                  )}
                </section>
                <section className="domain-detail-section">
                  <h4>内容（{detail.content.file_count} 个文件）</h4>
                  <p className="domain-muted">
                    能力 {detail.content.capabilities?.length ?? 0} 项 · CQ {detail.content.cq_coverage?.cases ?? 0} 题 · 本体 {detail.content.onto_file || '—'}
                  </p>
                  <details>
                    <summary>文件清单</summary>
                    <ul className="domain-file-list">
                      {detail.content.files.map((file) => <li key={file}><code>{file}</code></li>)}
                    </ul>
                  </details>
                </section>
                <section className="domain-detail-section">
                  <h4>版本历史</h4>
                  {detail.releases.length === 0 ? (
                    <p className="domain-muted">该领域包没有项目 release 记录（可能是 CLI / 存量安装）。</p>
                  ) : (
                    <ul className="domain-release-list">
                      {detail.releases.map((rel) => (
                        <li key={rel.version}>
                          <b>{rel.version}</b>
                          <span className={`badge domain-release-${rel.status || 'available'}`}>{rel.status || 'available'}</span>
                          <span className="domain-muted">{formatDate(rel.created_at || rel.generated_at)}</span>
                        </li>
                      ))}
                    </ul>
                  )}
                </section>
                <section className="domain-detail-section domain-install-state">
                  <h4>安装态 / 激活态</h4>
                  <dl className="domain-kv">
                    <dt>安装记录版本</dt>
                    <dd>{(detail.install_records && detail.install_records.length > 0 && detail.install_records[0].version) || detail.installed_version || '—'}</dd>
                    <dt>激活版本</dt>
                    <dd>{detail.current_release || detail.identity.current_release || '—'}</dd>
                    <dt>当前状态</dt>
                    <dd>
                      <span className={`badge ${isCurrentDomain ? 'domain-badge-ok' : hasActivateRecords ? 'domain-badge-fix' : ''}`}>
                        {currentStatusLabel}
                      </span>
                    </dd>
                  </dl>
                  <div className="domain-record-grid">
                    <div>
                      <h5>安装记录（{(detail.install_records || []).length}）</h5>
                      {(detail.install_records || []).length === 0 ? (
                        <p className="domain-muted">暂无安装记录</p>
                      ) : (
                        <ul className="domain-record-list">
                          {(detail.install_records || []).slice(0, 8).map((record, index) => (
                            <li key={record.id || index}>
                              <b>{record.version || '—'}</b>
                              <span>{formatDate(record.timestamp || record.installed_at as string | undefined)}</span>
                              <span>{record.actor || record.installed_by || '—'}</span>
                              <code title={record.checksum || undefined}>{record.checksum ? String(record.checksum).slice(0, 12) + '…' : '—'}</code>
                              <span className="domain-muted">不显示 backup（install 只记账）</span>
                            </li>
                          ))}
                        </ul>
                      )}
                    </div>
                    <div>
                      <h5>激活记录（{(detail.activate_records || []).length}）</h5>
                      {(detail.activate_records || []).length === 0 ? (
                        <p className="domain-muted">暂无激活记录</p>
                      ) : (
                        <ul className="domain-record-list">
                          {(detail.activate_records || []).slice(0, 8).map((record, index) => (
                            <li key={record.id || index}>
                              <b>{record.version || '—'}</b>
                              <span>{formatDate(record.timestamp || record.activated_at as string | undefined)}</span>
                              <span>{record.actor || '—'}</span>
                              <span>backup_id：{record.backup_id || '（首次无旧版）'}</span>
                              <span className={`badge ${record.result === 'failed' ? 'domain-badge-fix' : 'domain-badge-ok'}`}>{record.result || 'success'}</span>
                              {record.error && <span className="domain-error-text">{record.error}</span>}
                            </li>
                          ))}
                        </ul>
                      )}
                    </div>
                  </div>
                </section>
                <section className="domain-detail-section">
                  <h4>资料</h4>
                  {detail.materials ? (
                    <>
                      <dl className="domain-kv">
                        <dt>materials_id</dt><dd><code>{detail.materials.materials_id || '—'}</code></dd>
                        <dt>release 固化</dt>
                        <dd>
                          <span className={`badge ${detail.materials.solidified ? 'domain-badge-ok' : detail.materials.runtime_only ? 'domain-badge-fix' : ''}`}>
                            {detail.materials.solidified ? '已随 release 固化' : detail.materials.runtime_only ? 'runtime-only' : '无资料快照'}
                          </span>
                          {detail.materials.release_version ? ` · release ${detail.materials.release_version}` : ''}
                        </dd>
                        <dt>release materials_id</dt><dd><code>{detail.materials.release_materials_id || '—'}</code></dd>
                        <dt>文件数</dt><dd>{detail.materials.count}</dd>
                        <dt>来源项目</dt><dd>{detail.materials.source_project_id || '—'}</dd>
                      </dl>
                      {detail.materials.note && <p className="domain-muted">{detail.materials.note}</p>}
                      {detail.materials.files.length > 0 && (
                        <details>
                          <summary>资料文件清单</summary>
                          <ul className="domain-file-list">
                            {detail.materials.files.map((file) => (
                              <li key={file.material_id}>
                                <code>{file.material_id}</code> {file.filename} · {file.format} · {file.convert_status}
                                {file.sha256 ? ` · sha256 ${file.sha256.slice(0, 12)}…` : ''}
                              </li>
                            ))}
                          </ul>
                        </details>
                      )}
                    </>
                  ) : (
                    <p className="domain-muted">资料区未接入。</p>
                  )}
                </section>

                <section className="domain-detail-section">
                  <h4>Guide 预览</h4>
                  {detail.guide ? (
                    <pre className="domain-code">{JSON.stringify(detail.guide, null, 2)}</pre>
                  ) : (
                    <p className="domain-muted">暂无 guide.json 预览</p>
                  )}
                </section>
                <section className="domain-detail-section">
                  <h4>审计</h4>
                  {detail.audit.length === 0 ? (
                    <p className="domain-muted">暂无记录</p>
                  ) : (
                    <ul className="domain-audit-mini">
                      {detail.audit.slice(0, 12).map((entry, index) => (
                        <li key={entry.id || `${entry.timestamp}-${index}`}>
                          <span>{formatDate(entry.timestamp)}</span>
                          <b>{actionLabel(entry.action)}</b>
                          <span>{entry.actor || '—'}</span>
                          {entry.result && entry.result !== 'ok' && entry.result !== 'success' && (
                            <span className="domain-error-text">{entry.result}{entry.error ? `：${entry.error}` : ''}</span>
                          )}
                        </li>
                      ))}
                    </ul>
                  )}
                </section>
                <section className="domain-detail-section domain-p1-actions">
                  <h4>操作 <span className="badge">P1 生命周期已启用</span></h4>
                  <div className="domains-actions">
                    {info?.current !== detail.name && (
                      <button
                        type="button"
                        className="btn"
                        disabled={busy !== ''}
                        onClick={() => void runAction('切换', async () => {
                          await api.activateDomain(detail.name);
                          setSelected(null);
                        })}
                      >
                        切换
                      </button>
                    )}
                    <a className="btn secondary" href={api.domainExportUrl(detail.name)} download={`${detail.name}.zip`}>导出</a>
                    <button
                      type="button"
                      className="btn secondary"
                      disabled={!isCurrentDomain}
                      title={isCurrentDomain ? undefined : '非当前生效领域不可导出完整迁移包'}
                      onClick={() => setBundleExportTarget({ name: detail.name, displayName: detail.display_name })}
                    >
                      导出完整迁移包
                    </button>
                  </div>
                  <p className="domain-muted domain-bundle-compare">
                    『导出』只给当前本体文件；『导出完整迁移包』连题目、资料、抽取条目、建议与训练记录一起打包
                  </p>
                  {isCurrentDomain && (
                    <p className="domain-muted">当前生效领域可导出；卸载需要先切换到其他领域。</p>
                  )}
                  <div className="domain-lifecycle-grid">
                    <label className="field">
                      <span>更新到 release</span>
                      <select value={updateTarget} onChange={(e) => setUpdateTarget(e.target.value)} aria-label="更新目标版本">
                        <option value="">选择版本</option>
                        {installedVersions.map((rel) => (
                          <option key={rel.version} value={rel.version}>{rel.version}</option>
                        ))}
                      </select>
                    </label>
                    <button
                      type="button"
                      className="btn"
                      disabled={!updateTarget || busy !== ''}
                      onClick={() => void runAction('更新', () => api.updateDomainToRelease(detail.name, {
                        project_id: ownerProjectId,
                        version: updateTarget,
                      }))}
                    >
                      更新
                    </button>
                    <label className="field">
                      <span>回滚目标</span>
                      <select value={rollbackTarget} onChange={(e) => setRollbackTarget(e.target.value)} aria-label="回滚目标版本">
                        <option value="">上一 release</option>
                        {detail.releases.map((rel) => (
                          <option key={rel.version} value={rel.version}>{rel.version}</option>
                        ))}
                      </select>
                    </label>
                    <button
                      type="button"
                      className="btn"
                      disabled={busy !== ''}
                      onClick={() => void runAction('回滚', () => api.rollbackDomain(detail.name, rollbackTarget || undefined))}
                    >
                      回滚
                    </button>
                  </div>
                  {isCurrentDomain ? (
                    <div className="domain-uninstall domain-uninstall-current">
                      <p className="domain-warning-inline" role="status">
                        这是当前运行领域。卸载会让系统没有领域可服务，需要先切换。
                      </p>
                      {otherInstalled.length > 0 ? (
                        <div className="domains-actions">
                          <label className="field">
                            <span>切换到</span>
                            <select
                              value={uninstallSwitchTarget}
                              onChange={(e) => setUninstallSwitchTarget(e.target.value)}
                              aria-label="切换到其他已安装领域"
                            >
                              <option value="">选择其他已安装领域</option>
                              {otherInstalled.map((name) => {
                                const item = info?.installed_details?.find((d) => d.name === name);
                                return <option key={name} value={name}>{item?.display_name || name}</option>;
                              })}
                            </select>
                          </label>
                          <button
                            type="button"
                            className="btn danger"
                            disabled={!uninstallSwitchTarget || busy !== ''}
                            onClick={() => void switchAndUninstall()}
                          >
                            {busy === '切换并卸载' ? '切换并卸载中…' : '切换并卸载'}
                          </button>
                        </div>
                      ) : (
                        <>
                          <p className="domain-muted">唯一的已安装领域，不能卸载；请先安装/导入另一个领域。</p>
                          <div className="domains-actions">
                            <button type="button" className="btn secondary" onClick={onOpenInstall}>安装领域包</button>
                            <button type="button" className="btn secondary" onClick={onOpenImport}>导入本体</button>
                          </div>
                        </>
                      )}
                    </div>
                  ) : (
                    <div className="domain-uninstall">
                      <p className="domain-muted domain-uninstall-hint">输入完整包名后可卸载</p>
                      <label className="field">
                        <span>卸载确认：输入包名 <code>{detail.name}</code></span>
                        <input
                          type="text"
                          value={confirmName}
                          onChange={(e) => {
                            setConfirmName(e.target.value);
                            setUninstallPending(false);
                          }}
                          placeholder={detail.name}
                          aria-label="卸载确认包名"
                        />
                      </label>
                      <button
                        type="button"
                        className="btn danger"
                        disabled={confirmName !== detail.name || busy !== ''}
                        onClick={() => setUninstallPending(true)}
                      >
                        {confirmName === detail.name ? '卸载（会先备份）' : '输入包名后可卸载'}
                      </button>
                      {uninstallPending && confirmName === detail.name && (
                        <div className="domain-uninstall-confirm" role="alertdialog" aria-label="卸载确认摘要">
                          <b>确认卸载领域包？</b>
                          <ul>
                            <li>包名：<code>{detail.name}</code></li>
                            <li>版本：{detail.identity.version || detail.installed_version || detail.current_release || '未声明版本'}</li>
                            <li>备份位置：卸载前自动整体备份到 backups/（备份 id 写入安装记录）</li>
                            <li>资料会保留（materials_kept）</li>
                            <li>影响所有使用者；失败时旧领域继续服务</li>
                          </ul>
                          <div className="domains-actions">
                            <button type="button" className="btn danger" disabled={busy !== ''} onClick={() => void doUninstallNonCurrent()}>
                              {busy === '卸载' ? '卸载中…' : '确认卸载'}
                            </button>
                            <button type="button" className="btn secondary" disabled={busy !== ''} onClick={() => setUninstallPending(false)}>
                              取消
                            </button>
                          </div>
                        </div>
                      )}
                    </div>
                  )}
                  <p className="domain-warning-inline">全局动作，会影响所有使用者；失败时旧领域继续服务。</p>
                </section>
              </div>
            )}
          </aside>
        </div>
      )}
      {bundleExportTarget && (
        <BundleExportModal
          kind="domain-bundle"
          name={bundleExportTarget.name}
          displayName={bundleExportTarget.displayName}
          onClose={() => setBundleExportTarget(null)}
        />
      )}
    </div>
  );
}

function InstalledRow({ item, onOpen }: { item: InstalledDomainDetail; onOpen: () => void }) {
  const healthy = item.health?.ok === true;
  return (
    <tr
      onClick={onOpen}
      tabIndex={0}
      onKeyDown={(e) => {
        if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onOpen(); }
      }}
      aria-label={`查看领域包 ${item.name}`}
    >
      <td>
        <div className="domain-name-cell">
          <b>
            {item.display_name || item.name}
            {item.sample && <span className="badge home-sample-badge">示例</span>}
          </b>
          <code>{item.name}</code>
        </div>
      </td>
      <td>{item.version || item.current_release || '未声明版本'}</td>
      <td title={item.source || undefined}>{sourceKindLabel(item.source_kind)}</td>
      <td>
        <span className={`badge ${healthy ? 'domain-badge-ok' : 'domain-badge-fix'}`}>
          {healthy ? '健康' : item.health?.drift ? '漂移' : '需关注'}
        </span>
      </td>
      <td>{item.capabilities_count ?? item.capabilities?.length ?? 0}</td>
      <td>{item.cq_coverage?.cases ?? 0} 题</td>
      <td>{formatDate(item.last_validated_at)}</td>
      <td>{formatDate(item.updated_at)}</td>
      <td className="domain-cell-actions">
        <button type="button" className="btn link" onClick={(e) => { e.stopPropagation(); onOpen(); }}>
          详情
        </button>
      </td>
    </tr>
  );
}

// ============================================================ 开发中项目

// ============================================================ 新建项目弹窗（#700）

interface CreateProjectPayload {
  name: string;
  packageName: string;
  goal: string;
  materialMode: 'none' | 'upload' | 'domain';
  files: File[];
  tags: string;
  domainName: string;
  domainIds: string[];
}

/**
 * 新建领域包项目（#700 抽出）：标题行用 modal-header + ×，接 useDialogA11y，
 * 遮罩只作视觉，不再点击关闭；底部保留「取消」。
 */
function CreateProjectModal({
  defaults,
  onCreate,
  onClose,
}: {
  defaults: { name: string; packageName: string; goal: string };
  onCreate: (payload: CreateProjectPayload) => Promise<string | null>;
  onClose: () => void;
}) {
  const [name, setName] = useState(defaults.name);
  const [packageName, setPackageName] = useState(defaults.packageName);
  const [goal, setGoal] = useState(defaults.goal);
  // #686：新建项目向导允许选择「不上传 / 上传资料 / 从当前领域引用」
  const [materialMode, setMaterialMode] = useState<'none' | 'upload' | 'domain'>('none');
  const [files, setFiles] = useState<File[]>([]);
  const [tags, setTags] = useState('');
  const [domainName, setDomainName] = useState('');
  const [domainMaterials, setDomainMaterials] = useState<MaterialItem[]>([]);
  const [domainIds, setDomainIds] = useState<string[]>([]);
  const [materialsError, setMaterialsError] = useState('');
  const [loadingMaterials, setLoadingMaterials] = useState(false);
  const [error, setError] = useState('');
  const [creating, setCreating] = useState(false);
  const [specOpen, setSpecOpen] = useState(false);
  // 忙态保护：创建中 × / 取消 禁用，Esc 也不关闭。
  const dialogRef = useDialogA11y(() => { if (!creating) onClose(); });

  const chooseMaterialMode = async (mode: 'none' | 'upload' | 'domain') => {
    setMaterialMode(mode);
    setMaterialsError('');
    if (mode !== 'domain') return;
    setLoadingMaterials(true);
    try {
      const [domains, list] = await Promise.all([api.domains(), api.materialsList()]);
      setDomainName(domains.current || '');
      setDomainMaterials(list.materials || []);
    } catch (e) {
      setDomainMaterials([]);
      setMaterialsError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoadingMaterials(false);
    }
  };

  const submit = async () => {
    const trimmed = name.trim();
    if (!trimmed) {
      setError('项目名不能为空');
      return;
    }
    setCreating(true);
    setError('');
    try {
      const failure = await onCreate({
        name: trimmed,
        packageName: packageName.trim(),
        goal: goal.trim(),
        materialMode,
        files,
        tags,
        domainName,
        domainIds,
      });
      if (failure) setError(failure);
      else onClose();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setCreating(false);
    }
  };

  return (
    <>
      <div className="modal-backdrop" role="presentation">
        <div
          className="modal domain-create-modal"
          role="dialog"
          aria-modal="true"
          aria-label="新建领域包项目"
          tabIndex={-1}
          ref={dialogRef}
          onClick={(e) => e.stopPropagation()}
        >
          <div className="modal-header">
            <h3>新建领域包项目</h3>
            <button type="button" className="modal-close" aria-label="关闭新建项目" onClick={onClose} disabled={creating}>×</button>
          </div>
          <p className="domain-muted">
            开始前先想清楚这个领域包要回答什么业务问题；有业务资料就准备好（创建时可上传，或从已有领域引用）。也可以先看「开发规范」，了解最终要交什么。
          </p>
          {error && <div className="domain-install-error" role="alert">{error}</div>}
          <div className="domain-form-grid">
            <label className="field">
              <span>项目名</span>
              <input value={name} onChange={(e) => setName(e.target.value)} autoFocus />
            </label>
            <label className="field">
              <span>包名（可选，合法标识符）</span>
              <input value={packageName} onChange={(e) => setPackageName(e.target.value)} placeholder="如 customer_ops" />
            </label>
            <label className="field">
              <span>项目目标</span>
              <textarea rows={3} value={goal} onChange={(e) => setGoal(e.target.value)} />
            </label>
            <label className="field domain-field-wide">
              <span>资料快照（可选）</span>
              <select
                aria-label="项目资料方式"
                value={materialMode}
                onChange={(e) => void chooseMaterialMode(e.target.value as 'none' | 'upload' | 'domain')}
              >
                <option value="none">暂不添加资料</option>
                <option value="upload">上传资料（可多选）</option>
                <option value="domain">从当前领域引用只读快照</option>
              </select>
            </label>
            {materialMode === 'upload' && (
              <>
                <label className="field">
                  <span>选择资料文件（可多选）</span>
                  <input
                    type="file"
                    multiple
                    accept=".txt,.md,.sql,.json,.docx,.html,.xlsx,.csv,.pdf"
                    onChange={(e) => setFiles(Array.from(e.target.files || []))}
                  />
                </label>
                <label className="field">
                  <span>资料标签（逗号分隔）</span>
                  <input value={tags} onChange={(e) => setTags(e.target.value)} placeholder="制度,术语" />
                </label>
              </>
            )}
            {materialMode === 'domain' && (
              <div className="domain-field-wide domain-copy-domain">
                <b>当前领域：{domainName || '—'}</b>
                {loadingMaterials && <p className="domain-muted">正在读取当前领域资料…</p>}
                {materialsError && <div className="domain-error-text" role="alert">{materialsError}</div>}
                {!loadingMaterials && domainMaterials.length === 0 && !materialsError && (
                  <p className="domain-muted">当前领域没有资料（导入本体 / 通用模式没有资料区）。</p>
                )}
                {domainMaterials.length > 0 && (
                  <ul className="domain-domain-materials">
                    {domainMaterials.map((item) => (
                      <li key={item.file_id}>
                        <label>
                          <input
                            type="checkbox"
                            checked={domainIds.includes(item.file_id)}
                            onChange={(e) => setDomainIds((ids) => (
                              e.target.checked ? [...ids, item.file_id] : ids.filter((id) => id !== item.file_id)
                            ))}
                          />
                          {' '}
                          <code>{item.file_id}</code> {item.filename} · {item.format}
                        </label>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            )}
          </div>
          <div className="modal-actions">
            <button type="button" className="btn secondary" onClick={() => setSpecOpen(true)}>开发规范</button>
            <button type="button" className="btn primary" onClick={() => void submit()} disabled={creating}>{creating ? '创建中…' : '创建项目'}</button>
            <button type="button" className="btn secondary" onClick={onClose} disabled={creating}>取消</button>
          </div>
        </div>
      </div>
      {specOpen && <DevelopmentSpecModal onClose={() => setSpecOpen(false)} />}
    </>
  );
}

function ProjectsTab({
  initialProjectId,
  initialNewProject,
  onOpenInstall,
  onOpenImport,
  onWorkspaceChanged,
}: {
  initialProjectId?: string;
  initialNewProject?: boolean;
  onOpenInstall: () => void;
  onOpenImport?: () => void;
  onWorkspaceChanged?: () => void | Promise<void>;
}) {
  const [projects, setProjects] = useState<DomainProjectSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [selectedId, setSelectedId] = useState<string>(initialProjectId || '');
  const [createOpen, setCreateOpen] = useState(Boolean(initialNewProject));
  const [createDefaults, setCreateDefaults] = useState({ name: '', packageName: '', goal: '' });

  const refresh = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const data = await api.domainProjects(true);
      setProjects(data.projects);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { void refresh(); }, [refresh]);
  useEffect(() => {
    if (initialProjectId) setSelectedId(initialProjectId);
  }, [initialProjectId]);

  const openProject = (id: string) => {
    setSelectedId(id);
    navigate(routeHash('/domains/projects', { project: id }));
  };

  const closeProject = () => {
    setSelectedId('');
    navigate('/domains/projects');
    void refresh();
  };

  const openCreate = (defaults: { name: string; packageName: string; goal: string }) => {
    setCreateDefaults(defaults);
    setCreateOpen(true);
  };

  /** #700：新建项目弹窗抽成 CreateProjectModal；失败返回错误文案留在弹窗内。 */
  const createProject = async (payload: CreateProjectPayload): Promise<string | null> => {
    const created = await api.createDomainProject({
      name: payload.name,
      package_name: payload.packageName || undefined,
      brief: { goal: payload.goal },
    });
    try {
      if (payload.materialMode === 'upload') {
        for (const file of payload.files) {
          await api.uploadProjectMaterial(created.id, file, payload.tags);
        }
      } else if (payload.materialMode === 'domain' && payload.domainIds.length > 0) {
        if (!payload.domainName) throw new Error('无法确定当前领域，未复制资料快照');
        await api.copyProjectMaterialsFromDomain(created.id, payload.domainName, payload.domainIds);
      }
    } catch (materialErr) {
      // 项目已创建；资料附带失败不应丢失项目，提示留在弹窗内并刷新列表。
      await refresh();
      return `项目已创建，但资料添加失败：${materialErr instanceof Error ? materialErr.message : String(materialErr)}`;
    }
    await refresh();
    openProject(created.id);
    return null;
  };

  const empty = !loading && !error && projects.length === 0;

  return (
    <div className="domains-tab domains-projects">
      <div className="domains-tab-toolbar">
        <div>
          <b>建域项目协作</b>
        </div>
        <div className="domains-actions">
          <button type="button" className="btn primary" onClick={() => openCreate({ name: '', packageName: '', goal: '' })}>
            新建项目
          </button>
          <button type="button" className="btn secondary" onClick={() => void refresh()} disabled={loading}>刷新</button>
          <button type="button" className="btn secondary" onClick={onOpenInstall}>安装已有包</button>
        </div>
      </div>

      {error && (
        <div className="domains-state domains-state--error" role="alert">
          读取项目失败：{error}
          <button type="button" className="btn link" onClick={() => void refresh()}>重试</button>
        </div>
      )}
      {loading && projects.length === 0 && <div className="domains-state">正在读取项目…</div>}

      {empty && (
        <div className="domains-empty domains-project-empty">
          <h4>还没有领域包项目</h4>
          <p className="domain-muted">从下面四个入口开始。开始前先想清楚这个领域包要回答什么业务问题；有业务资料就准备好（创建时可上传，或从已有领域引用）。也可以先看「开发规范」，了解最终要交什么。</p>
          <div className="domains-empty-actions">
            <button type="button" className="btn" onClick={() => openCreate({ name: '交给开发智能体', packageName: '', goal: '由外部开发智能体完成领域包，请填写项目目标并生成任务包' })}>交给开发智能体</button>
            <button type="button" className="btn" onClick={() => openCreate({ name: '从领域包模板新建', packageName: '', goal: '基于 _minimal 模板从零创建领域包' })}>从领域包模板新建</button>
            <button type="button" className="btn" onClick={onOpenInstall}>安装已有包</button>
            <button type="button" className="btn" onClick={() => (onOpenImport ? onOpenImport() : navigate('/domains/imported'))}>导入 OWL</button>
          </div>
        </div>
      )}

      {projects.length > 0 && (
        <div className="domain-project-grid">
          {projects.map((project) => (
            <article key={project.id} className={`domain-project-card${project.archived ? ' is-archived' : ''}`}>
              <div className="domain-project-card-head">
                <h4>{project.name}</h4>
                <span className={`badge domain-status-${project.status}`}>{statusLabel(project.status)}</span>
              </div>
              <p className="domain-muted">
                包名 {project.package_name || '—'} · 来源 {sourceKindLabel(project.source_kind)}
              </p>
              <dl className="domain-kv domain-kv--compact">
                <dt>下一步</dt><dd>下一步：{projectNextAction(project)}</dd>
                <dt>开发智能体</dt><dd>{project.dev_agent || '尚未分配开发智能体'}</dd>
                <dt>最近活动</dt><dd>{formatDate(project.last_activity || project.updated_at)}</dd>
                <dt>待人工处理</dt><dd>{project.pending_human ? '是' : '否'}</dd>
                <dt>已装版本</dt><dd>{project.installed_version || '—'}</dd>
              </dl>
              <div className="domains-actions">
                <button type="button" className="btn" onClick={() => openProject(project.id)}>进入项目</button>
              </div>
            </article>
          ))}
        </div>
      )}

      {createOpen && (
        <CreateProjectModal
          defaults={createDefaults}
          onCreate={createProject}
          onClose={() => setCreateOpen(false)}
        />
      )}

      {selectedId && (
        <ProjectDrawer
          projectId={selectedId}
          onClose={closeProject}
          onDeleted={async (id) => {
            setSelectedId('');
            setProjects((items) => items.filter((item) => item.id !== id));
            navigate('/domains/projects');
            await refresh();
            await onWorkspaceChanged?.();
          }}
          onChanged={async () => {
            await refresh();
            await onWorkspaceChanged?.();
          }}
        />
      )}
    </div>
  );
}

function ProjectDrawer({
  projectId,
  onClose,
  onDeleted,
  onChanged,
}: {
  projectId: string;
  onClose: () => void;
  onDeleted?: (id: string) => void | Promise<void>;
  onChanged?: () => void | Promise<void>;
}) {
  const dialogRef = useDialogA11y(onClose);
  const [detail, setDetail] = useState<DomainProjectDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [busy, setBusy] = useState('');
  const [copied, onCopy] = useCopy('内容');

  const [name, setName] = useState('');
  const [devAgent, setDevAgent] = useState('');
  const [packageName, setPackageName] = useState('');
  const [goal, setGoal] = useState('');
  const [scope, setScope] = useState('');
  const [nonGoals, setNonGoals] = useState('');
  const [cqs, setCqs] = useState('');
  const [terms, setTerms] = useState('');
  const [examples, setExamples] = useState('');
  const [rulesSource, setRulesSource] = useState('');
  const [acceptance, setAcceptance] = useState('');

  const [artifactFile, setArtifactFile] = useState<File | null>(null);
  const [artifactKey, setArtifactKey] = useState('');
  const [version, setVersion] = useState('1.0.0');
  const [comment, setComment] = useState('');
  const [issuedToken, setIssuedToken] = useState('');
  const [tokenTtl, setTokenTtl] = useState('86400');
  const [diffOld, setDiffOld] = useState('');
  const [diffNew, setDiffNew] = useState('');
  const [diffResult, setDiffResult] = useState<{
    any_change: boolean;
    changes: Record<string, { before?: string | null; after?: string | null; changed: boolean }>;
  } | null>(null);
  const [sourceKind, setSourceKind] = useState('linked');
  const [sourcePath, setSourcePath] = useState('');
  const [sourceUrl, setSourceUrl] = useState('');
  const [sourceCommit, setSourceCommit] = useState('');
  const [releaseReason, setReleaseReason] = useState('');
  const [snapshotOpen, setSnapshotOpen] = useState(false);
  // #706 / #708：项目详情七阶段导航；默认落点只影响首次打开，用户切换后在本次打开期间保持
  const [stage, setStage] = useState<ProjectStageKey | ''>('');
  const stageInitializedRef = useRef(false);
  const stageContentRef = useRef<HTMLDivElement | null>(null);
  const materialBlockRef = useRef<HTMLElement | null>(null);
  const materialContentRef = useRef<HTMLElement | null>(null);
  const [materialJumpTick, setMaterialJumpTick] = useState(0);
  const [materialPreviewOpen, setMaterialPreviewOpen] = useState(false);
  const [backfillOpen, setBackfillOpen] = useState(false);
  const [selectedMaterialId, setSelectedMaterialId] = useState('');
  const [materialContent, setMaterialContent] = useState<ProjectMaterialContentResponse | null>(null);
  const [materialContentLoading, setMaterialContentLoading] = useState(false);
  const [materialContentError, setMaterialContentError] = useState('');
  const [materialRev, setMaterialRev] = useState(0);
  const [materialFile, setMaterialFile] = useState<File | null>(null);
  // #729：仅 admin 可见训练固化导出与 release 下载入口（显隐只是 UX，后端仍以权限矩阵为准）
  const [authMode, setAuthMode] = useState('');
  const [materialTags, setMaterialTags] = useState('');
  const [copyDomainOpen, setCopyDomainOpen] = useState(false);
  const [domainMaterials, setDomainMaterials] = useState<MaterialItem[]>([]);
  const [domainMaterialIds, setDomainMaterialIds] = useState<string[]>([]);
  const [domainMaterialsError, setDomainMaterialsError] = useState('');
  const [currentDomainName, setCurrentDomainName] = useState('');
  const [reviewEvidence, setReviewEvidence] = useState<ReviewEvidence[]>([]);
  const [evMaterialId, setEvMaterialId] = useState('');
  const [evLocator, setEvLocator] = useState('');
  const [evQuote, setEvQuote] = useState('');
  const [gatesResult, setGatesResult] = useState<Awaited<ReturnType<typeof api.projectGates>> | null>(null);
  const [manualFiles, setManualFiles] = useState<Array<{ kind: string; label: string; name: string; size: number; truncated?: boolean; content: string }>>([]);
  const [manualFilesError, setManualFilesError] = useState('');
  const [lastFeedback, setLastFeedback] = useState<{
    artifact_seq: number;
    decision: string;
    comment: string;
    errors: string[];
    fixes: string[];
  } | null>(null);
  // #689 / #691：安装激活拆分与团队设置抽屉
  const [activateTarget, setActivateTarget] = useState<DomainRelease | null>(null);
  // #700：激活确认弹窗接 Esc / 焦点循环（忙态不关）；遮罩不再点击关闭。
  const activateDialogRef = useDialogA11y(() => { if (busy === '') setActivateTarget(null); }, Boolean(activateTarget));
  const [team, setTeam] = useState<TeamView | null>(null);
  const [teamOpen, setTeamOpen] = useState(false);
  // #731 D1：删除开发中项目的二次确认弹窗
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [deleteName, setDeleteName] = useState('');
  const deleteDialogRef = useDialogA11y(() => {
    if (busy === '') {
      setDeleteOpen(false);
      setDeleteName('');
    }
  }, deleteOpen);
  // #695：项目页复用同一份「开发规范」
  const [specOpen, setSpecOpen] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [artifactListExpanded, setArtifactListExpanded] = useState(false);
  const initialisedRef = useRef('');
  const formBaselineRef = useRef('');
  const formSnapshotRef = useRef('');
  const [formBaseline, setFormBaseline] = useState<string>('');
  const detailRef = useRef<DomainProjectDetail | null>(null);
  detailRef.current = detail;

  const formComparable = buildFormComparable({
    name, devAgent, packageName, goal, scope, nonGoals, cqs, terms, examples, rulesSource, acceptance,
  });
  const formSnapshot = JSON.stringify(formComparable);
  formSnapshotRef.current = formSnapshot;
  const formDirty = formBaseline !== '' && formSnapshot !== formBaseline;
  const formChangedCount = formDirty && formBaseline !== ''
    ? countFormChanges(formComparable, JSON.parse(formBaseline) as FormComparable)
    : 0;

  const applyDetailForm = (data: DomainProjectDetail) => {
    const nextName = data.name || '';
    const nextDevAgent = data.dev_agent || '';
    const nextPackage = data.package_name || '';
    const brief = (data.brief || {}) as Record<string, unknown>;
    const next = {
      name: nextName,
      devAgent: nextDevAgent,
      packageName: nextPackage,
      goal: String(brief.goal || ''),
      scope: briefLines(brief.scope),
      nonGoals: briefLines(brief.non_goals),
      cqs: briefLines(brief.cqs),
      terms: briefLines(brief.terms),
      examples: briefLines(brief.examples),
      rulesSource: String(brief.rules_source || ''),
      acceptance: briefLines(brief.acceptance),
    };
    setName(next.name);
    setDevAgent(next.devAgent);
    setPackageName(next.packageName);
    setGoal(next.goal);
    setScope(next.scope);
    setNonGoals(next.nonGoals);
    setCqs(next.cqs);
    setTerms(next.terms);
    setExamples(next.examples);
    setRulesSource(next.rulesSource);
    setAcceptance(next.acceptance);
    formBaselineRef.current = JSON.stringify(buildFormComparable(next));
    setFormBaseline(formBaselineRef.current);
    setSourceKind(data.source?.kind === 'git' ? 'git' : 'linked');
    setSourcePath(String(data.source?.path || ''));
    setSourceUrl(String(data.source?.url || ''));
    setSourceCommit(String(data.source?.commit || ''));
    const versions = data.releases?.map((item) => item.version) || [];
    if (versions.length >= 2) {
      setDiffOld(versions[versions.length - 2]);
      setDiffNew(versions[versions.length - 1]);
    }
  };

  const refresh = useCallback(async () => {
    setError('');
    try {
      const data = await api.domainProject(projectId);
      setDetail(data);
      if (!stageInitializedRef.current) {
        stageInitializedRef.current = true;
        setStage(defaultProjectStage(data));
      }
      if (initialisedRef.current !== `${data.id}:${data.updated_at}`) {
        initialisedRef.current = `${data.id}:${data.updated_at}`;
        applyDetailForm(data);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, [projectId]);

  useEffect(() => { void refresh(); }, [refresh]);
  useEffect(() => {
    api.authStatus().then((data) => setAuthMode(data.mode || '')).catch(() => setAuthMode(''));
  }, []);

  const handleRefresh = async () => {
    if (refreshing) return;
    setRefreshing(true);
    setError('');
    setNotice('');
    const before = detailRef.current;
    const wasDirty = formBaselineRef.current !== '' && formSnapshotRef.current !== formBaselineRef.current;
    try {
      const [data, teamData] = await Promise.all([
        api.domainProject(projectId),
        api.projectTeam(projectId).catch(() => null),
      ]);
      setDetail(data);
      setTeam(teamData);
      setMaterialRev((value) => value + 1);
      if (wasDirty) {
        setNotice('项目状态已刷新；表单有未保存修改，未覆盖');
        return;
      }
      applyDetailForm(data);
      initialisedRef.current = `${data.id}:${data.updated_at}`;
      let agentCount = 0;
      if (before) {
        const oldSources = (before.brief_sources || {}) as Record<string, { kind?: string; [key: string]: unknown } | undefined>;
        const newSources = (data.brief_sources || {}) as Record<string, { kind?: string; [key: string]: unknown } | undefined>;
        const oldBrief = (before.brief || {}) as Record<string, unknown>;
        const newBrief = (data.brief || {}) as Record<string, unknown>;
        for (const key of BRIEF_BACKFILL_KEYS) {
          const sourceChanged = JSON.stringify(oldSources[key] || null) !== JSON.stringify(newSources[key] || null);
          const valueChanged = JSON.stringify(oldBrief[key] ?? null) !== JSON.stringify(newBrief[key] ?? null);
          if (newSources[key]?.kind === 'agent' && (sourceChanged || valueChanged)) agentCount += 1;
        }
      }
      setNotice(`已刷新 · 数据更新于 ${clockTime()}${agentCount > 0 ? ` · 智能体已回填 ${agentCount} 项` : ''}`);
    } catch (e) {
      setError(`刷新失败：${e instanceof Error ? e.message : String(e)}`);
    } finally {
      setRefreshing(false);
    }
  };

  useEffect(() => {
    // 切换项目时重新按状态计算默认落点；同一次打开内不因刷新回跳。
    stageInitializedRef.current = false;
    setStage('');
    formBaselineRef.current = '';
    setFormBaseline('');
  }, [projectId]);

  useEffect(() => {
    let alive = true;
    api.projectTeam(projectId)
      .then((data) => { if (alive) setTeam(data); })
      .catch(() => { if (alive) setTeam(null); });
    return () => { alive = false; };
  }, [projectId]);

  useEffect(() => {
    if (!selectedMaterialId) {
      setMaterialContent(null);
      setMaterialContentError('');
      return;
    }
    let alive = true;
    setMaterialContentLoading(true);
    setMaterialContentError('');
    api.projectMaterialContent(projectId, selectedMaterialId)
      .then((data) => { if (alive) setMaterialContent(data); })
      .catch((e) => {
        if (!alive) return;
        setMaterialContent(null);
        setMaterialContentError(e instanceof Error ? e.message : String(e));
      })
      .finally(() => { if (alive) setMaterialContentLoading(false); });
    return () => { alive = false; };
  }, [projectId, selectedMaterialId, materialRev]);

  const run = async (label: string, action: () => Promise<unknown>) => {
    setBusy(label);
    setNotice('');
    setError('');
    try {
      await action();
      setNotice(`${label}完成`);
      await refresh();
      await onChanged?.();
    } catch (e) {
      setError(`${label}失败：${e instanceof Error ? e.message : String(e)}`);
    } finally {
      setBusy('');
    }
  };

  const installRelease = async (rel: DomainRelease) => {
    setBusy('安装 release');
    setNotice('');
    setError('');
    try {
      const res = await api.installDomainRelease(projectId, rel.version);
      const replay = res.idempotent ? '（幂等返回原安装记录）' : '';
      setNotice(`安装记录已创建：${rel.version}${replay}；尚未替换运行态 domains/，请点「激活」才会备份并落盘。`);
      await refresh();
      await onChanged?.();
    } catch (e) {
      setError(`安装 release 失败：${e instanceof Error ? e.message : String(e)}`);
    } finally {
      setBusy('');
    }
  };

  const activateRelease = async () => {
    const target = activateTarget;
    if (!target) return;
    setBusy('激活 release');
    setNotice('');
    setError('');
    try {
      const res = await api.activateDomainRelease(projectId, target.version);
      setActivateTarget(null);
      setNotice(`已激活 release ${target.version}；backup_id：${String(res.backup_id || '（首次安装无旧版备份）')}；已备份旧版、替换 domains/ 并全局切换。`);
      await refresh();
      await onChanged?.();
    } catch (e) {
      setError(`激活 release 失败（旧领域继续服务，安装记录保留）：${e instanceof Error ? e.message : String(e)}`);
      setActivateTarget(null);
      await refresh();
    } finally {
      setBusy('');
    }
  };

  const saveBrief = async () => {
    const issue = packageNameIssue(packageName);
    if (issue) {
      setError(issue);
      return;
    }
    const locked = (detail?.releases || []).length > 0
      || Boolean(detail?.installed_version) || Boolean(detail?.activated_version);
    const oldPkg = String(detail?.package_name || '').trim();
    const newPkg = packageName.trim();
    setBusy('保存项目目标');
    setNotice('');
    setError('');
    try {
      await api.updateDomainProject(projectId, {
        name: name.trim(),
        dev_agent: devAgent.trim(),
        ...(locked ? {} : { package_name: newPkg || undefined }),
        brief: {
          goal: goal.trim(),
          scope: splitLines(scope),
          non_goals: splitLines(nonGoals),
          cqs: splitLines(cqs),
          terms: splitLines(terms),
          examples: splitLines(examples),
          rules_source: rulesSource.trim(),
          acceptance: splitLines(acceptance),
        },
      });
      setNotice(newPkg && newPkg !== oldPkg && !locked ? `已保存 · 包名 ${newPkg}` : '已保存');
      const savedBaseline = JSON.stringify(buildFormComparable({
        name: name.trim(), devAgent: devAgent.trim(), packageName: newPkg || '',
        goal, scope, nonGoals, cqs, terms, examples, rulesSource, acceptance,
      }));
      await refresh();
      // 保存成功后刷新 detail；即使 detail 的 updated_at 未变，脏状态也随保存清空。
      formBaselineRef.current = savedBaseline;
      setFormBaseline(savedBaseline);
      await onChanged?.();
    } catch (e) {
      setError(`保存项目目标失败：${e instanceof Error ? e.message : String(e)}`);
    } finally {
      setBusy('');
    }
  };

  const runTrainingExport = async () => {
    setBusy('生成训练固化产物');
    setNotice('');
    setError('');
    try {
      const res = await api.createTrainingExport(projectId);
      const parts = [`已生成训练固化产物 #${res.artifact_seq}`];
      if (res.fallback_runtime) parts.push('已回退使用运行副本源码');
      if (res.warnings && res.warnings.length > 0) parts.push(`提示：${res.warnings.join('；')}`);
      setNotice(`${parts.join(' · ')}；仍需人工审核通过后才能发布`);
      await refresh();
      await onChanged?.();
    } catch (e) {
      setError(`生成训练固化产物失败：${e instanceof Error ? e.message : String(e)}`);
    } finally {
      setBusy('');
    }
  };

  const deleteProject = async () => {
    if (deleteName !== (detail?.name || '')) return;
    setBusy('删除项目');
    setNotice('');
    setError('');
    try {
      await api.deleteDomainProject(projectId);
      setDeleteOpen(false);
      setDeleteName('');
      await onDeleted?.(projectId);
    } catch (e) {
      // 失败沿用抽屉内现有 error 区域，不叠加第二个弹窗；关掉确认框让错误可见。
      setDeleteOpen(false);
      setDeleteName('');
      setError(`删除项目失败：${e instanceof Error ? e.message : String(e)}`);
    } finally {
      setBusy('');
    }
  };

  const toggleBriefLock = async (key: BriefBackfillKey) => {
    const current = new Set(((detail?.brief_locks || []) as string[]));
    if (current.has(key)) current.delete(key);
    else current.add(key);
    const next = BRIEF_BACKFILL_KEYS.filter((item) => current.has(item));
    await run('调整回填锁', () => api.updateDomainProject(projectId, { brief_locks: next }));
  };

  const uploadMaterial = async () => {
    if (!materialFile) return;
    const file = materialFile;
    const tags = materialTags;
    setBusy('上传资料');
    setNotice('');
    setError('');
    try {
      const res = await api.uploadProjectMaterial(projectId, file, tags);
      setMaterialFile(null);
      setMaterialTags('');
      setStage('materials');
      setSelectedMaterialId(res.material.material_id);
      setMaterialRev((v) => v + 1);
      setNotice(`上传资料完成：${res.material.material_id}`);
      await refresh();
      await onChanged?.();
    } catch (e) {
      setError(`上传资料失败：${e instanceof Error ? e.message : String(e)}`);
    } finally {
      setBusy('');
    }
  };

  const deleteMaterial = async (materialId: string) => {
    setBusy('删除资料');
    setNotice('');
    setError('');
    try {
      await api.deleteProjectMaterial(projectId, materialId);
      if (selectedMaterialId === materialId) {
        setSelectedMaterialId('');
        setMaterialContent(null);
      }
      setMaterialRev((v) => v + 1);
      setNotice(`删除资料完成：${materialId}`);
      await refresh();
      await onChanged?.();
    } catch (e) {
      setError(`删除资料失败：${e instanceof Error ? e.message : String(e)}`);
    } finally {
      setBusy('');
    }
  };

  const openCopyDomainMaterials = async () => {
    setCopyDomainOpen(true);
    setDomainMaterialsError('');
    setDomainMaterials([]);
    setDomainMaterialIds([]);
    try {
      const [domains, list] = await Promise.all([api.domains(), api.materialsList()]);
      setCurrentDomainName(domains.current || '');
      setDomainMaterials(list.materials || []);
    } catch (e) {
      setDomainMaterialsError(e instanceof Error ? e.message : String(e));
    }
  };

  const copySelectedDomainMaterials = async () => {
    if (!currentDomainName) {
      setDomainMaterialsError('无法确定当前领域，不能复制资料快照。');
      return;
    }
    if (domainMaterialIds.length === 0) {
      setDomainMaterialsError('请选择至少一份资料。');
      return;
    }
    setBusy('从当前领域引用资料');
    setNotice('');
    setError('');
    try {
      const res = await api.copyProjectMaterialsFromDomain(projectId, currentDomainName, domainMaterialIds);
      setCopyDomainOpen(false);
      setDomainMaterialIds([]);
      setStage('materials');
      const firstCopied = res.copied?.[0]?.material_id;
      if (firstCopied) setSelectedMaterialId(firstCopied);
      setMaterialRev((v) => v + 1);
      setNotice(`从当前领域引用资料完成：${res.count ?? res.copied?.length ?? 0} 份`);
      await refresh();
      await onChanged?.();
    } catch (e) {
      setDomainMaterialsError(e instanceof Error ? e.message : String(e));
      setError(`从当前领域引用资料失败：${e instanceof Error ? e.message : String(e)}`);
    } finally {
      setBusy('');
    }
  };

  const toggleBriefMaterial = async (materialId: string) => {
    const currentRefs: string[] = [];
    const brief = (detail?.brief || {}) as Record<string, unknown>;
    for (const ref of (brief.materials as unknown[]) || []) {
      const mid = typeof ref === 'string' ? ref : String((ref as Record<string, unknown>)?.material_id || '');
      if (mid) currentRefs.push(mid);
    }
    const next = currentRefs.includes(materialId)
      ? currentRefs.filter((id) => id !== materialId)
      : [...currentRefs, materialId];
    await run('更新资料引用', () => api.updateDomainProject(projectId, {
      brief: { materials: next },
    }));
  };

  const jumpToMaterial = (materialId: string) => {
    setStage('materials');
    setSelectedMaterialId(materialId);
    setMaterialPreviewOpen(true);
    setMaterialRev((v) => v + 1);
    setMaterialJumpTick((v) => v + 1);
  };

  const addReviewEvidence = () => {
    const materials = (detail?.materials?.materials || []) as ProjectMaterial[];
    const mid = evMaterialId || materials[0]?.material_id || '';
    const material = materials.find((item) => item.material_id === mid);
    if (!material) {
      setError('请先选择项目资料');
      return;
    }
    if (!evLocator.trim() || !evQuote.trim()) {
      setError('证据格式要求 locator 与 quote 非空');
      return;
    }
    setReviewEvidence((items) => [
      ...items,
      {
        kind: 'material',
        material_id: mid,
        sha256: material.sha256 || '',
        locator: evLocator.trim(),
        quote: evQuote.trim(),
      },
    ]);
    setEvMatLocatorReset();
  };

  const setEvMatLocatorReset = () => {
    setEvLocator('');
    setEvQuote('');
  };

  const loadGates = async (label = '审核依据') => {
    setBusy(`运行${label}`);
    setNotice('');
    setError('');
    try {
      const res = await api.projectGates(projectId);
      setGatesResult(res);
      try {
        const filesRes = await api.projectArtifactFiles(projectId);
        setManualFiles(filesRes.files || []);
        setManualFilesError('');
      } catch (filesErr) {
        setManualFiles([]);
        setManualFilesError(`读取包内判断材料失败：${filesErr instanceof Error ? filesErr.message : String(filesErr)}`);
      }
      setNotice(`${label}完成（需要人判断的项会标为「待人工确认」）`);
    } catch (e) {
      setError(`运行${label}失败：${e instanceof Error ? e.message : String(e)}`);
    } finally {
      setBusy('');
    }
  };

  const currentSeq = detail?.current_artifact_seq;
  const validation: DomainValidation | null = detail?.validation || null;
  const artifactReady = Boolean(currentSeq && validation?.artifact_seq === currentSeq && validation.ok);
  const approved = Boolean(currentSeq && detail?.approved_artifact_seq === currentSeq);
  const releases = detail?.releases || [];
  const canAdmin = authMode === 'local';
  const packageNameError = packageNameIssue(packageName);
  const packageLocked = releases.length > 0 || Boolean(detail?.installed_version) || Boolean(detail?.activated_version);
  const source: DomainSourceInfo | undefined = detail?.source;
  const sourceExternal = source?.kind === 'linked' || source?.kind === 'git';
  const sourceSyncStateText = source?.has_unsynced_changes
    ? '有未同步改动（安装仍用旧快照）'
    : source?.has_snapshot ? '快照可用' : '尚无快照';
  const taskPacket = detail?.task_packet as Record<string, unknown> | null | undefined;
  const taskMarkdown = String(taskPacket?.markdown || '');
  const projectMaterials = (detail?.materials?.materials || []) as ProjectMaterial[];
  const projectMaterialsId = detail?.materials?.materials_id || null;
  const briefMaterialIds: string[] = [];
  {
    const brief = (detail?.brief || {}) as Record<string, unknown>;
    for (const ref of (brief.materials as unknown[]) || []) {
      const mid = typeof ref === 'string' ? ref : String((ref as Record<string, unknown>)?.material_id || '');
      if (mid) briefMaterialIds.push(mid);
    }
  }
  const selectedMaterial = projectMaterials.find((item) => item.material_id === selectedMaterialId) || null;
  const selectedMaterialForEvidence = evMaterialId || projectMaterials[0]?.material_id || '';
  const briefPolicy = ((detail?.brief || {}) as Record<string, unknown>).materials_policy;
  const policyObj = briefPolicy && typeof briefPolicy === 'object' ? briefPolicy as Record<string, unknown> : {};

  const briefGoal = detail ? String(((detail.brief || {}) as Record<string, unknown>).goal || '').trim() : '';
  const briefLocks = ((detail?.brief_locks || []) as string[]).filter((key): key is BriefBackfillKey => (BRIEF_BACKFILL_KEYS as string[]).includes(key));
  const briefSources = (detail?.brief_sources || {}) as Record<string, { kind?: string; material_ids?: string[]; actor?: string; at?: string }>;
  const briefBackfill = detail?.brief_backfill || null;
  const backfillApplied = Array.isArray(briefBackfill?.applied)
    ? briefBackfill!.applied as string[]
    : BRIEF_BACKFILL_KEYS.filter((key) => briefSources[key]?.kind === 'agent');
  const backfillSkipped = Array.isArray(briefBackfill?.skipped)
    ? briefBackfill!.skipped as string[]
    : briefLocks;
  const backfillInstruction = [
    `请先调用 MCP 工具 domain_project_context 读取完整项目目标、锁定状态、资料编号与证据格式；再读资料补全未锁定的 7 项：${BRIEF_BACKFILL_KEYS.map((key) => BRIEF_BACKFILL_LABELS[key]).join('、')}。`,
    briefLocks.length > 0
      ? `已锁定、不要修改：${briefLocks.map((key) => BRIEF_BACKFILL_LABELS[key]).join('、')}。`
      : '当前没有锁定项，7 项都可以补全。',
    '读资料要有出处（资料编号、位置、原文摘录）；写完后调用 domain_project_brief_update 回写，锁定项会被跳过。',
  ].join('\n');
  const backfillBundle = [
    backfillInstruction,
    '',
    `MCP 工具：${PROJECT_MCP_TOOLS.join('、')}`,
    '凭证与端点由用户提供；先调用 domain_project_context 读取项目上下文，再按以上指令执行。',
  ].join('\n');
  const backfillValues: Record<BriefBackfillKey, string> = {
    scope, non_goals: nonGoals, cqs, terms, examples, rules_source: rulesSource, acceptance,
  };
  const referencedMaterialCount = briefMaterialIds.length > 0
    ? projectMaterials.filter((item) => briefMaterialIds.includes(item.material_id)).length
    : projectMaterials.length;
  const emptyUnlockedCount = BRIEF_BACKFILL_KEYS.filter((key) => !briefLocks.includes(key) && !backfillValues[key].trim()).length;
  const recommendAgent = referencedMaterialCount >= 1 && emptyUnlockedCount >= 3;
  const mcpEndpoint = withCurrentHost(detail?.mcp_endpoint || DEFAULT_PROJECT_MCP_ENDPOINT);
  const mcpEndpointFallback = !detail?.mcp_endpoint;
  const projectMcpConfig = JSON.stringify({
    mcpServers: {
      'ontology-project': {
        type: 'http',
        url: mcpEndpoint,
      },
    },
  }, null, 2);
  const currentArtifact = (detail?.artifacts || []).find((art) => art.artifact_seq === currentSeq) || null;
  const acceptGuide = approved
    ? { lead: '到「发布」生成版本', chain: '发布前检查 → 生成 release' }
    : !currentSeq
      ? { lead: '把智能体交付的 zip 传上来', chain: '提交 → 自动检查 → 批准或退回' }
      : (validation && validation.artifact_seq === currentSeq && !validation.ok)
        ? { lead: '让智能体按修复清单改一版再交', chain: '复制修复清单 → 交给智能体 → 提交新包' }
        : { lead: '确认能否接受这一份产物', chain: '看校验报告 → 通过 / 退回' };
  const readyConditions = gatesResult?.ready_conditions || [];
  const preReleaseConditions = readyConditions.filter((cond) => cond.key !== 'release_created');
  const postReleaseConditions = readyConditions.filter((cond) => cond.key === 'release_created');
  const releasePreReady = preReleaseConditions.length > 0 && preReleaseConditions.every((cond) => cond.ok);
  const hasReviewFeedback = Boolean(detail?.review_feedback);
  const latestReview = (detail?.reviews || [])[0];
  const backendFeedback = detail?.review_feedback && ['return', 'reject'].includes(String(detail.review_feedback.decision || 'return'))
    && (!latestReview || (
      ['return', 'reject'].includes(latestReview.decision)
      && Number(detail.review_feedback.artifact_seq) === Number(latestReview.artifact_seq)
    ))
    ? detail.review_feedback
    : null;
  const feedbackCard = lastFeedback || (backendFeedback ? {
    artifact_seq: Number(backendFeedback.artifact_seq || latestReview?.artifact_seq || currentSeq || 0),
    decision: String(backendFeedback.decision || latestReview?.decision || 'return'),
    comment: String(backendFeedback.comment || latestReview?.comment || ''),
    errors: (backendFeedback.errors || backendFeedback.validation?.errors || []) as string[],
    fixes: (backendFeedback.fixes || backendFeedback.validation?.fixes || []) as string[],
  } : null);
  const feedbackCopyText = feedbackCard ? [
    `产物 #${feedbackCard.artifact_seq} · 人工审核 · ${feedbackCard.decision === 'return' ? '退回修改' : '拒绝（终止项目）'}`,
    `人工意见：${feedbackCard.comment || '（未填写意见）'}`,
    ...(feedbackCard.errors.length > 0 ? [`契约校验 · 不通过：${feedbackCard.errors.join('；')}`] : []),
    ...(feedbackCard.fixes.length > 0 ? [`修复建议：${feedbackCard.fixes.join('；')}`] : []),
    '下一步：智能体可用 domain_project_reviews 读取完整审核记录，修改后用 domain_project_artifact_submit 重新提交，并调用 domain_project_validate 查看校验结果。',
  ].join('\n') : '';
  const sortedArtifacts = [...(detail?.artifacts || [])].sort((a, b) => {
    const [ta, sa] = artifactSortKey(a);
    const [tb, sb] = artifactSortKey(b);
    return tb - ta || sb - sa;
  });
  const visibleArtifacts = artifactListExpanded ? sortedArtifacts : sortedArtifacts.slice(0, 5);
  const hasArtifact = Boolean(currentSeq);
  const completedStages: Record<ProjectStageKey, boolean> = {
    materials: projectMaterials.length > 0,
    goal: briefGoal !== '',
    handoff: Boolean(taskPacket),
    // #740：只要已有产物，开发阶段就是已完成（不能因没有交接任务包误判为未开发）。
    develop: hasArtifact,
    accept: Boolean(currentSeq && detail?.approved_artifact_seq === currentSeq),
    release: Boolean(detail?.activated_version),
    record: false,
  };
  const handoffSkipped = !taskPacket && hasArtifact;
  const defaultStage = detail ? defaultProjectStage(detail) : 'materials';
  const activeStage: ProjectStageKey = stage || defaultStage;
  const stageStates = PROJECT_STAGES.reduce((acc, item) => {
    if (item.key === 'record') acc[item.key] = 'na';
    else if (completedStages[item.key]) acc[item.key] = 'done';
    else if (item.key === 'handoff' && handoffSkipped) acc[item.key] = 'skipped';
    else acc[item.key] = item.key === defaultStage ? 'doing' : 'todo';
    return acc;
  }, {} as Record<ProjectStageKey, 'done' | 'doing' | 'todo' | 'na' | 'skipped'>);
  const stageLead = STAGE_LEADS[activeStage][completedStages[activeStage] ? 'done' : 'todo'];
  const taskPacketAt = (detail?.timeline || []).find((item) => item.action === 'project.planned')?.ts;
  const statusNow = String(detail?.status || '');
  const isActiveProject = statusNow === 'active';
  const canGeneratePacket = ['draft', 'brief_ready', 'planned'].includes(statusNow)
    || (['needs_fix', 'rejected'].includes(statusNow) && hasReviewFeedback);

  const generateTaskPacket = async (label = '生成任务包') => {
    if (!goal.trim()) {
      setError('先在『这个包要解决什么问题』填写目标，再生成任务包');
      return;
    }
    setBusy(label);
    setNotice('');
    setError('');
    try {
      const updated = await api.planDomainProject(projectId, {
        dev_agent: devAgent.trim(),
        package_name: packageName.trim() || undefined,
        reason: label,
      });
      const filledCount = BRIEF_BACKFILL_KEYS.filter((key) => {
        const value = {
          scope, non_goals: nonGoals, cqs, terms, examples, rules_source: rulesSource, acceptance,
        }[key];
        return value.trim() !== '';
      }).length;
      const materialCount = updated.materials?.count ?? updated.materials?.materials?.length ?? projectMaterials.length;
      setNotice(
        `任务包已生成（${shortTime()}）· 目标已填 · 说明项 ${filledCount}/7 · 资料 ${materialCount} 份；下一步到交接复制给智能体`,
      );
      await refresh();
      await onChanged?.();
    } catch (e) {
      if (e instanceof ApiError && e.code === 'TASK_PACKET_STATE_CONFLICT') {
        setError(`当前状态不能重生成任务包：${e.message}`);
        // 后端拒绝时不改项目状态；重新读取一次保证界面与磁盘一致。
        void refresh();
      } else {
        setError(`${label}失败：${e instanceof Error ? e.message : String(e)}`);
      }
    } finally {
      setBusy('');
    }
  };

  // #740：顶部固定「下一步」卡——只给一个 primary 动作 + 一句为什么现在做这个。
  const nextStep = (() => {
    if (!detail) return null;
    if (isActiveProject) {
      return {
        summary: '已激活 / 无待办',
        reason: '已激活版本正在运行；需要更新、回滚或查看版本历史时到「发布」。',
        label: '',
        stage: null as ProjectStageKey | null,
      };
    }
    if (statusNow === 'archived' || detail.archived) {
      return { summary: '项目已归档', reason: '归档项目只读留档，不再有下一步动作。', label: '', stage: null };
    }
    // #740 验收补充：退回/拒绝且有上一轮反馈时，下一步应回交接回灌任务包，
    // 不能仍指向验收；但重新提交后（submitted/ready_for_review）即使保留历史
    // 反馈也仍应正常进入验收，因此只对 needs_fix/rejected 提前判断。
    if (['needs_fix', 'rejected'].includes(statusNow) && hasReviewFeedback) {
      return {
        summary: '',
        reason: '上一轮有退回/拒绝反馈，下一步回灌到任务包再交给智能体。',
        label: '去交接',
        stage: 'handoff' as ProjectStageKey,
      };
    }
    if (['submitted', 'validating', 'needs_fix', 'ready_for_review', 'rejected'].includes(statusNow) || (hasArtifact && !approved)) {
      return { summary: '', reason: '产物已提交，下一步查看自动校验并做人工决定。', label: '去验收', stage: 'accept' as ProjectStageKey };
    }
    if (approved && !releases.length) {
      return { summary: '', reason: '当前产物已批准，下一步生成发布版本。', label: '去发布', stage: 'release' as ProjectStageKey };
    }
    if (statusNow === 'approved' || (completedStages.accept && !completedStages.release)) {
      return { summary: '', reason: '当前产物已批准，下一步生成发布版本并激活。', label: '去发布', stage: 'release' as ProjectStageKey };
    }
    if (!completedStages.goal) {
      return { summary: '', reason: '先确认这个领域包要解决什么问题，再进入交接。', label: '去填目标', stage: 'goal' as ProjectStageKey };
    }
    if (!taskPacket) {
      return { summary: '', reason: '目标已填写；到「交接」生成任务包并复制给开发智能体。', label: '去交接', stage: 'handoff' as ProjectStageKey };
    }
    if (hasReviewFeedback) {
      return { summary: '', reason: '上一轮有退回/拒绝反馈，下一步回灌到任务包再交给智能体。', label: '去交接', stage: 'handoff' as ProjectStageKey };
    }
    if (taskPacket && !hasArtifact) {
      return { summary: '', reason: '任务包已生成，下一步复制给开发智能体并等待产物交回。', label: '去交接', stage: 'handoff' as ProjectStageKey };
    }
    return { summary: '', reason: '继续推进当前阶段。', label: labelForStage(activeStage), stage: activeStage };
  })();

  const submitReview = async (decision: 'approve' | 'return' | 'reject') => {
    if (!currentSeq || busy !== '') return;
    const label = decision === 'approve' ? '审核通过' : decision === 'return' ? '退回修改' : '拒绝';
    const seenSeq = Number(currentSeq);
    setBusy(label);
    setNotice('');
    setError('');
    try {
      const latest = await api.domainProject(projectId);
      const latestSeq = latest.current_artifact_seq;
      if (Number(latestSeq) !== seenSeq) {
        setDetail(latest);
        setNotice(`智能体刚提交了第 ${latestSeq ?? '?'} 版产物（你看的是第 ${seenSeq} 版），已更新到最新版；请核对后再决定`);
        return;
      }
      const res = await api.reviewDomainProject(projectId, {
        artifact_seq: seenSeq,
        decision,
        comment,
        evidence: reviewEvidence.length > 0 ? reviewEvidence : undefined,
      });
      setReviewEvidence([]);
      if (decision === 'return' || decision === 'reject') {
        setLastFeedback({
          artifact_seq: Number(res.artifact_seq ?? seenSeq),
          decision,
          comment: res.comment ?? comment,
          errors: validation?.artifact_seq === seenSeq ? (validation.errors || []) : [],
          fixes: validation?.artifact_seq === seenSeq ? (validation.fixes || []) : [],
        });
      } else {
        setLastFeedback(null);
      }
      setNotice(`${label}完成`);
      await refresh();
      await onChanged?.();
    } catch (e) {
      if (e instanceof ApiError && e.code === 'STALE_ARTIFACT') {
        try {
          const latest = await api.domainProject(projectId);
          setDetail(latest);
          setNotice(`智能体刚提交了第 ${latest.current_artifact_seq ?? '?'} 版产物（你看的是第 ${seenSeq} 版），已更新到最新版；请核对后再决定`);
        } catch (refreshErr) {
          setError(`审核失败：${e.message}（刷新最新版失败：${refreshErr instanceof Error ? refreshErr.message : String(refreshErr)}）`);
        }
        return;
      }
      setError(`${label}失败：${e instanceof Error ? e.message : String(e)}`);
    } finally {
      setBusy('');
    }
  };

  const chooseStage = (next: ProjectStageKey) => {
    stageInitializedRef.current = true;
    setStage(next);
    stageContentRef.current?.scrollTo?.({ top: 0 });
  };

  const handleStageKeyDown = (event: ReactKeyboardEvent<HTMLButtonElement>, index: number) => {
    let nextIndex = index;
    if (event.key === 'ArrowDown' || event.key === 'ArrowRight') nextIndex = (index + 1) % PROJECT_STAGES.length;
    else if (event.key === 'ArrowUp' || event.key === 'ArrowLeft') nextIndex = (index - 1 + PROJECT_STAGES.length) % PROJECT_STAGES.length;
    else if (event.key === 'Home') nextIndex = 0;
    else if (event.key === 'End') nextIndex = PROJECT_STAGES.length - 1;
    else return;
    event.preventDefault();
    const next = PROJECT_STAGES[nextIndex].key;
    chooseStage(next);
    window.setTimeout(() => document.getElementById(`project-stage-tab-${next}`)?.focus(), 0);
  };

  useEffect(() => {
    if (!materialJumpTick || activeStage !== 'materials') return;
    const target = materialContentRef.current || materialBlockRef.current;
    target?.scrollIntoView?.({ behavior: 'smooth', block: 'center' });
  }, [activeStage, materialJumpTick, selectedMaterialId, materialPreviewOpen]);

  const backfillFieldRows: Array<{
    key: BriefBackfillKey;
    title: string;
    label: string;
    hint: string;
    value: string;
    onChange: (value: string) => void;
  }> = [
    { key: 'scope', title: 'scope', label: '覆盖范围（每行一条）', hint: '这个包管哪些业务问题，一行一条。', value: scope, onChange: setScope },
    { key: 'non_goals', title: 'non_goals', label: '不覆盖什么（每行一条）', hint: '明确不做什么，避免开发时越界。', value: nonGoals, onChange: setNonGoals },
    { key: 'cqs', title: 'cqs', label: '典型问题（每行一条）', hint: '用户会问这个包的代表性问题，是建模和验收的依据。', value: cqs, onChange: setCqs },
    { key: 'terms', title: 'terms', label: '业务术语（每行一条）', hint: '业务专有名词，统一建类、属性时的用词。', value: terms, onChange: setTerms },
    { key: 'examples', title: 'examples', label: '输入输出示例（每行一条）', hint: '典型的提问与期望回答，帮助智能体理解边界。', value: examples, onChange: setExamples },
    { key: 'rules_source', title: 'rules_source', label: '规则依据', hint: '业务规则出自哪份制度或文档，一行一条，可填文件名或链接。', value: rulesSource, onChange: setRulesSource },
    { key: 'acceptance', title: 'acceptance', label: '完成标准（每行一条）', hint: '怎样算做完，一行一条。', value: acceptance, onChange: setAcceptance },
  ];

  const manualFilesFor = (kind: string) => {
    const files = manualFiles.filter((file) => file.kind === kind);
    if (manualFilesError) return <p className="domain-error-text">{manualFilesError}</p>;
    if (files.length === 0) return <p className="domain-muted">包内未找到该类判断材料。</p>;
    return (
      <div className="domain-manual-files">
        {files.map((file) => (
          <details key={file.name}>
            <summary><code>{file.name}</code>{file.truncated ? '（已截断）' : ''}</summary>
            <pre className="domain-code">{file.content}</pre>
          </details>
        ))}
      </div>
    );
  };

  return (
    <div className="domain-drawer-backdrop" role="presentation">
      <aside
        className="domain-drawer domain-project-drawer"
        role="dialog"
        aria-modal="true"
        aria-label={`项目详情 ${detail?.name || projectId}`}
        ref={dialogRef}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="domain-drawer-head">
          <div>
            <h3>{detail?.name || '项目详情'}</h3>
            {detail && (
              <p className="domain-muted">
                <span className={`badge domain-status-${detail.status}`}>{statusLabel(detail.status)}</span>
                {' '}· 包名 {detail.package_name || '—'} · 来源 {sourceKindLabel(detail.source_ref?.kind as string || detail.source?.kind)}
              </p>
            )}
          </div>
          <div className="domain-drawer-head-actions">
            <button type="button" className="btn secondary" onClick={() => void handleRefresh()} disabled={refreshing}>
              {refreshing ? '刷新中…' : '刷新'}
            </button>
            <button type="button" className="btn link" onClick={onClose} aria-label="关闭项目详情">×</button>
          </div>
        </div>
        {loading && <div className="domains-state">正在读取项目…</div>}
        {error && <div className="domains-state domains-state--error" role="alert">{error}</div>}
        {notice && <div className="domains-banner" role="status">{notice}</div>}
        {copied && <div className="domains-banner" role="status">{copied}</div>}
        {detail && (
          <details className="domain-access-settings">
            <summary className="domain-access-summary">
              <b>接入设置</b>
              <span className="domain-muted">一次性设置，与阶段无关，做一次即可</span>
            </summary>
            <div className="domain-access-body">
              <div className="domain-access-block">
                <b>MCP 端点</b>
                <p className="domain-muted">
                  <code>{mcpEndpoint}</code>
                  {mcpEndpointFallback && <span>（默认本机地址）</span>}
                </p>
              </div>
              <div className="domain-access-block">
                <div className="domain-card-head">
                  <b>客户端配置 JSON</b>
                  <div className="domain-card-actions">
                    <button type="button" className="btn secondary" onClick={() => onCopy(projectMcpConfig)}>复制配置</button>
                  </div>
                </div>
                <p className="domain-muted">首次使用时把这段加入智能体客户端的 MCP 配置，之后只需发送复制的指令。</p>
                <p className="domain-muted">
                  客户端配置只含地址；调用工具时把签发的 AGENT_TOKEN 作为 <code>token</code> 参数传给工具（服务端同机也可用环境变量 <code>ONTOLOGY_AGENT_TOKEN</code>）。
                </p>
                <p className="domain-muted">
                  外部智能体运行在容器内时，把客户端地址的主机换成它能访问的地址（例如 <code>host.docker.internal</code>），同时服务端以 <code>--allowed-hosts host.docker.internal:*</code> 放行。
                </p>
                <pre className="domain-code domain-mcp-config">{projectMcpConfig}</pre>
              </div>
              <div className="domain-access-block">
                <b>访问凭证（AGENT_TOKEN）</b>
                <p className="domain-muted">令牌只对当前项目有效，明文只显示一次；不能安装、激活、审核或发布。</p>
                <div className="domains-actions">
                  <label className="field">
                    <span>有效期（秒）</span>
                    <input type="number" min={60} value={tokenTtl} onChange={(e) => setTokenTtl(e.target.value)} aria-label="AGENT_TOKEN 有效期" />
                  </label>
                  <button
                    type="button"
                    className="btn"
                    disabled={busy !== ''}
                    onClick={() => {
                      const seconds = Number(tokenTtl) || 86400;
                      void run('签发 AGENT_TOKEN', async () => {
                        const issued = await api.issueAgentToken(projectId, seconds);
                        setIssuedToken(issued.token);
                      });
                    }}
                  >
                    签发 AGENT_TOKEN
                  </button>
                </div>
                {issuedToken && (
                  <div className="domain-token-once" role="status">
                    <b>明文只显示一次，请立即保存：</b>
                    <code>{issuedToken}</code>
                    <button type="button" className="btn link" onClick={() => onCopy(issuedToken)}>复制</button>
                  </div>
                )}
                {detail.tokens.length === 0 ? (
                  <p className="domain-muted">尚未签发 token。</p>
                ) : (
                  <ul className="domain-token-list">
                    {detail.tokens.map((token) => (
                      <li key={token.token_id}>
                        <code>{token.token_id}</code>
                        <span>{token.agent_id || token.actor}</span>
                        <span>{token.active ? '有效' : token.revoked ? '已吊销' : '已过期'}</span>
                        <span className="domain-muted">
                          {token.agent_id ? `agent_id ${token.agent_id} · ` : ''}
                          {token.role_group ? `角色组 ${token.role_group} · ` : ''}
                          actor {token.actor} · 到期 {formatDate(token.expires_at)} · 最近使用 {formatDate(token.last_used_at)}
                        </span>
                        {token.active && (
                          <button
                            type="button"
                            className="btn link"
                            disabled={busy !== ''}
                            onClick={() => void run('吊销 token', () => api.revokeAgentToken(token.token_id))}
                          >
                            吊销
                          </button>
                        )}
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            </div>
          </details>
        )}
        {detail && nextStep && (
          <section className="domain-next-step panel" aria-label="下一步">
            {nextStep.summary ? (
              <>
                <div className="domain-next-step-body">
                  <b>{nextStep.summary}</b>
                  <span className="domain-muted">{nextStep.reason}</span>
                </div>
              </>
            ) : (
              <>
                <div className="domain-next-step-body">
                  <b>下一步</b>
                  <span className="domain-muted">{nextStep.reason}</span>
                </div>
                {nextStep.stage ? (
                  <button type="button" className="btn primary" onClick={() => chooseStage(nextStep.stage!)}>
                    {nextStep.label}
                  </button>
                ) : (
                  <span className="domain-next-step-current">当前阶段</span>
                )}
              </>
            )}
          </section>
        )}
        {detail && (
          <div className="domain-project-layout">
            <nav className="domain-stage-nav" role="tablist" aria-label="项目阶段" aria-orientation="vertical">
              <div className="domain-stage-nav-label">项目阶段</div>
              {PROJECT_STAGES.map((item, index) => {
                const state = stageStates[item.key];
                const stateText = state === 'done' ? '已完成'
                  : state === 'doing' ? '进行中'
                    : state === 'skipped' ? '已跳过（直接提交）'
                      : state === 'na' ? '—' : '未开始';
                return (
                  <button
                    key={item.key}
                    id={`project-stage-tab-${item.key}`}
                    type="button"
                    role="tab"
                    aria-selected={activeStage === item.key}
                    aria-controls={activeStage === item.key ? `project-stage-panel-${item.key}` : undefined}
                    tabIndex={activeStage === item.key ? 0 : -1}
                    className={`domain-stage-tab${activeStage === item.key ? ' is-active' : ''}`}
                    title={item.key === 'develop' && currentSeq && !taskPacket
                      ? '这份产物是直接提交的，没有经过交接任务包'
                      : item.key === 'handoff' && handoffSkipped
                        ? '这份产物是直接提交的，已跳过交接任务包'
                        : undefined}
                    onClick={() => chooseStage(item.key)}
                    onKeyDown={(event) => handleStageKeyDown(event, index)}
                  >
                    <span className="domain-stage-tab-row">
                      <span className="domain-stage-idx">{item.index}</span>
                      <span className="domain-stage-name">{item.label}</span>
                      <span className={`domain-stage-state is-${state}`}>{stateText}</span>
                    </span>
                    {/* #731 D3：「未经过交接」提示已从 tab 移除（开发阶段面板内有等价说明）；第二行仅在需要时承载补充说明。 */}
                  </button>
                );
              })}
              <p className="domain-stage-nav-note">阶段只用于分组信息，不是权限门禁。任何阶段都可以点开查看。</p>
            </nav>
            <div
              className="domain-stage-content domain-project-materials"
              id={`project-stage-panel-${activeStage}`}
              role="tabpanel"
              aria-labelledby={`project-stage-tab-${activeStage}`}
              ref={stageContentRef}
            >
              {activeStage !== 'develop' && (
                <div className="domain-stage-lead">
                  <b>你现在可以做什么</b>
                  <span>{stageLead}</span>
                </div>
              )}

              {activeStage === 'materials' && (
                <>
                  <section className="domain-detail-section" ref={materialBlockRef}>
                    <div className="domain-card-head">
                      <h4>资料快照（{projectMaterials.length}）</h4>
                      <span className="domain-audience domain-audience--you">你准备</span>
                    </div>
                    <p className="domain-muted">
                      项目资料是事实源（<code>input/materials/</code>）；提交 artifact 时会自动打入 <code>materials/</code> 与{' '}
                      <code>materials_manifest.json</code>。当前 materials_id：<code>{projectMaterialsId || '—'}</code>。
                    </p>
                    <div className="domains-actions">
                      <label className="field">
                        <span>上传资料 {materialFile ? `：${materialFile.name}` : ''}</span>
                        <input
                          type="file"
                          accept=".txt,.md,.sql,.json,.docx,.html,.xlsx,.csv,.pdf"
                          onChange={(e) => setMaterialFile(e.target.files?.[0] ?? null)}
                        />
                      </label>
                      <label className="field">
                        <span>标签（逗号分隔）</span>
                        <input value={materialTags} onChange={(e) => setMaterialTags(e.target.value)} placeholder="制度,术语" />
                      </label>
                      <button type="button" className="btn primary" disabled={!materialFile || busy !== ''} onClick={() => void uploadMaterial()}>
                        上传资料
                      </button>
                      <button type="button" className="btn secondary" disabled={busy !== ''} onClick={() => void openCopyDomainMaterials()}>
                        从当前领域引用
                      </button>
                    </div>
                    {copyDomainOpen && (
                      <div className="domain-copy-domain">
                        <b>从当前领域复制只读快照（domain: {currentDomainName || '—'}）</b>
                        {domainMaterialsError && <div className="domain-error-text" role="alert">{domainMaterialsError}</div>}
                        {domainMaterials.length === 0 ? (
                          <p className="domain-muted">当前领域没有资料（或导入本体 / 通用模式无资料区）。</p>
                        ) : (
                          <ul className="domain-domain-materials">
                            {domainMaterials.map((item) => (
                              <li key={item.file_id}>
                                <label>
                                  <input
                                    type="checkbox"
                                    checked={domainMaterialIds.includes(item.file_id)}
                                    onChange={(e) => setDomainMaterialIds((ids) => (
                                      e.target.checked ? [...ids, item.file_id] : ids.filter((id) => id !== item.file_id)
                                    ))}
                                  />
                                  {' '}
                                  <code>{item.file_id}</code> {item.filename} · {item.format}
                                </label>
                              </li>
                            ))}
                          </ul>
                        )}
                        <div className="domains-actions">
                          <button
                            type="button"
                            className="btn"
                            disabled={busy !== '' || domainMaterialIds.length === 0}
                            onClick={() => void copySelectedDomainMaterials()}
                          >
                            引用所选资料（{domainMaterialIds.length}）
                          </button>
                          <button type="button" className="btn secondary" onClick={() => setCopyDomainOpen(false)}>取消</button>
                        </div>
                      </div>
                    )}
                    {projectMaterials.length === 0 ? (
                      <p className="domain-muted">暂无项目资料。上传新资料，或从当前领域引用只读快照。</p>
                    ) : (
                      <ul className="domain-project-material-list">
                        {projectMaterials.map((item) => {
                          const referenced = briefMaterialIds.includes(item.material_id);
                          return (
                            <li key={item.material_id} className={selectedMaterialId === item.material_id ? 'is-active' : ''}>
                              <button
                                type="button"
                                className="btn link"
                                onClick={() => {
                                  setSelectedMaterialId(item.material_id);
                                  setMaterialPreviewOpen(true);
                                }}
                              >
                                <b>{item.material_id}</b> · {item.filename}
                              </button>
                              <span className="domain-muted">
                                {item.format} · {item.convert_status} · 来源{' '}
                                {item.origin?.kind === 'domain'
                                  ? `当前领域 ${item.origin.domain || ''} / ${item.origin.source_material_id || ''}`
                                  : '上传'}
                              </span>
                              <code title={item.sha256}>{String(item.sha256 || '').slice(0, 16)}…</code>
                              <span className="domain-muted">{item.snapshot_path}</span>
                              <div className="domains-actions domains-actions--compact">
                                <button
                                  type="button"
                                  className="btn link"
                                  disabled={busy !== ''}
                                  onClick={() => void toggleBriefMaterial(item.material_id)}
                                >
                                  {referenced ? '移出引用' : '加入引用'}
                                </button>
                                <button
                                  type="button"
                                  className="btn link domain-error-text"
                                  disabled={busy !== ''}
                                  onClick={() => void deleteMaterial(item.material_id)}
                                >
                                  删除
                                </button>
                              </div>
                            </li>
                          );
                        })}
                      </ul>
                    )}
                    <p className="domain-muted">
                      引用：{briefMaterialIds.length > 0 ? briefMaterialIds.join('、') : '未引用'} · 建模结论必须能追溯到资料。
                    </p>
                  </section>

                  <section className="domain-detail-section" ref={materialContentRef}>
                    <div className="domain-card-head">
                      <h4>资料正文{selectedMaterialId ? `：${selectedMaterialId}` : ''}</h4>
                      <span className="domain-audience domain-audience--you">你准备</span>
                    </div>
                    <details
                      className="domain-material-preview"
                      open={materialPreviewOpen}
                      onToggle={(e) => setMaterialPreviewOpen(e.currentTarget.open)}
                    >
                      <summary>
                        {materialPreviewOpen ? '收起资料正文预览' : '展开资料正文预览'}
                        {selectedMaterialId ? `（${selectedMaterialId}）` : ''}
                      </summary>
                      {!selectedMaterialId && <p className="domain-muted">从上方清单选择一份资料查看正文。</p>}
                      {selectedMaterial && (
                        <p className="domain-muted">
                          {selectedMaterial.filename} · {selectedMaterial.format} · sha256{' '}
                          <code title={selectedMaterial.sha256}>{String(selectedMaterial.sha256 || '').slice(0, 16)}…</code>
                          {selectedMaterial.snapshot_path ? ` · ${selectedMaterial.snapshot_path}` : ''}
                        </p>
                      )}
                      {materialContentLoading && <p className="domain-muted">正在读取资料正文…</p>}
                      {materialContentError && <div className="domain-error-text" role="alert">{materialContentError}</div>}
                      {materialContent && (
                        <pre className="domain-code domain-material-content">
                          {materialContent.content_base64
                            ? `（二进制原件 ${materialContent.format}，base64 内容 ${materialContent.content.slice(0, 120)}…）`
                            : materialContent.content}
                        </pre>
                      )}
                    </details>
                  </section>
                </>
              )}

              {activeStage === 'goal' && (
                <>
                  <div className="domain-stage-jump">
                    <span className="domain-muted">项目资料与证据在「资料」阶段，可随时跳回核对。</span>
                    <button
                      type="button"
                      className="btn link"
                      onClick={() => {
                        const targetId = selectedMaterialId || projectMaterials[0]?.material_id || '';
                        if (targetId) jumpToMaterial(targetId);
                        else chooseStage('materials');
                      }}
                    >
                      查看资料正文
                    </button>
                  </div>

                  <div className="domain-backfill-summary" role="status">
                    7 项中 {backfillApplied.length} 项已回填，{backfillSkipped.length} 项已锁定跳过
                  </div>
                  <p className="domain-muted">需要智能体补全时，请先在项目顶部「接入设置」签发或配置。</p>

                  <section className="domain-detail-section">
                    <div className="domain-card-head">
                      <h4>项目目标 · 这个包要做什么</h4>
                      <span className="domain-audience domain-audience--you">你准备</span>
                    </div>
                    <p className="domain-muted">只有「项目名」必填，其余都可以先留空、之后再补；填了「这个包要解决什么问题」才算目标已填写。</p>

                    <div className="domain-goal-group">
                      <div className="domain-goal-group-head">
                        <b>你决定</b>
                        <span className="domain-muted">项目名、包名、开发智能体与目标由你填写；智能体不会改这几项，目标填了才算目标已填写。</span>
                      </div>
                      <div className="domain-form-grid">
                        <label className="field">
                          <span title="name">项目名（必填）</span>
                          <input value={name} onChange={(e) => setName(e.target.value)} />
                          <span className="field-hint">给这个项目起个能认出来的名字。</span>
                        </label>
                        <label className={`field${packageLocked ? ' is-locked' : ''}`}>
                          <span title="package_name">包名</span>
                          <input value={packageName} onChange={(e) => setPackageName(e.target.value)} disabled={packageLocked} />
                          <span className="field-hint">{PACKAGE_NAME_HINT}</span>
                          {packageLocked && <span className="field-hint">已有发布或安装记录，包名已锁定</span>}
                          {!packageLocked && packageNameError && <span className="domain-error-text" role="alert">{packageNameError}</span>}
                        </label>
                        <label className="field">
                          <span title="dev_agent">开发智能体</span>
                          <input value={devAgent} onChange={(e) => setDevAgent(e.target.value)} />
                          <span className="field-hint">打算让哪个智能体来开发这个包，仅作记录写进任务包，不绑定账号或权限，可留空。</span>
                        </label>
                        <label className="field domain-field-wide">
                          <span title="goal">这个包要解决什么问题</span>
                          <textarea rows={2} value={goal} onChange={(e) => setGoal(e.target.value)} />
                          <span className="field-hint">一句话说清领域包要回答的业务问题。填了项目才算目标已填写。</span>
                        </label>
                      </div>
                    </div>

                    <div className="domain-goal-group">
                      <div className="domain-goal-group-head domain-goal-group-head--row">
                        <div>
                          <b>智能体补全 · 可回填</b>
                          <span className="domain-muted">以下 7 项由智能体读资料后补全；你可以逐项锁定，不让智能体改。</span>
                        </div>
                        <button
                          type="button"
                          className="btn secondary"
                          aria-expanded={backfillOpen}
                          aria-label="让智能体补全项目目标"
                          onClick={() => setBackfillOpen((open) => !open)}
                        >
                          让智能体补全项目目标
                        </button>
                      </div>
                    {backfillOpen && (
                      <div className="domain-backfill-panel" role="region" aria-label="让智能体补全项目目标">
                        <div className="domain-card-head">
                          <b>交给智能体的补全要求</b>
                          <div className="domain-card-actions">
                            <button type="button" className="btn secondary" onClick={() => onCopy(backfillBundle)}>复制给智能体的内容</button>
                          </div>
                        </div>
                        <div className="domain-backfill-guide">
                          <section className="domain-backfill-guide-section" data-guide="should">
                            <b>要不要接</b>
                            <p>
                              {recommendAgent
                                ? `已引用 ${referencedMaterialCount} 份资料，其中 ${emptyUnlockedCount} 项说明还没填。建议交给智能体逐条提炼并标出出处；你只需核对。`
                                : '说明项不多或资料较少，自己填更快。随时可以回来改用智能体。'}
                            </p>
                          </section>
                          <section className="domain-backfill-guide-section" data-guide="how">
                            <b>怎么接</b>
                            <ol>
                              <li>到抽屉顶部「接入设置」签发凭证并把 MCP 配置加入客户端，全项目一次；尚未配置时请先在项目顶部「接入设置」签发或配置。</li>
                              <li>回本面板点「复制给智能体的内容」整段发给智能体客户端，已配置过从这步开始。</li>
                              <li>写回后回本阶段核对来源。</li>
                            </ol>
                            <p className="domain-muted">没有可用的智能体，直接在下面 7 项里自己填，效果一样。</p>
                          </section>
                          <section className="domain-backfill-guide-section" data-guide="what">
                            <b>接了做什么</b>
                            <ul>
                              <li>只读标记为「用于提炼」的资料并逐条给出处；</li>
                              <li>只补未锁定 7 项，不改目标、包名与资料；</li>
                              <li>写完本阶段显示回填来源，人手改过的标「人工确认」。</li>
                            </ul>
                          </section>
                        </div>
                        <details className="domain-backfill-details">
                          <summary>展开短指令与工具名</summary>
                          <div className="domain-backfill-block">
                            <b>短指令</b>
                            <pre className="domain-code">{backfillInstruction}</pre>
                          </div>
                          <div className="domain-backfill-block">
                            <b>工具名</b>
                            <ul className="domain-tool-chip-list">
                              {PROJECT_MCP_TOOLS.map((toolName) => <li key={toolName}><code>{toolName}</code></li>)}
                            </ul>
                          </div>
                        </details>
                      </div>
                    )}
                      <div className="domain-form-grid">
                        {backfillFieldRows.map((row) => {
                          const locked = briefLocks.includes(row.key);
                          const source = briefSources[row.key];
                          const sourceText = source
                            ? (source.kind === 'agent'
                              ? (Array.isArray(source.material_ids) && source.material_ids.length > 0
                                ? `由智能体依据资料 ${source.material_ids.join('、')} 回填`
                                : '由智能体依据项目资料回填')
                              : '人工确认')
                            : '';
                          return (
                            <label
                              key={row.key}
                              className={`field${row.key === 'rules_source' || row.key === 'acceptance' ? ' domain-field-wide' : ''}${locked ? ' is-locked' : ''}`}
                              data-backfill-key={row.key}
                            >
                              <span title={row.title}>{row.label}</span>
                              <div className="domain-field-meta">
                                <span className="domain-backfill-badge">由智能体补全</span>
                                <span className={`domain-lock-state${locked ? ' is-locked' : ''}`}>
                                  {locked ? '已锁定 · 智能体不会改' : '可回填'}
                                </span>
                                <button
                                  type="button"
                                  className="btn link domain-lock-toggle"
                                  aria-pressed={locked}
                                  disabled={busy !== ''}
                                  onClick={() => void toggleBriefLock(row.key)}
                                >
                                  {locked ? '解除锁定' : '锁定'}
                                </button>
                              </div>
                              <textarea
                                rows={2}
                                value={row.value}
                                readOnly={locked}
                                aria-readonly={locked || undefined}
                                onChange={(e) => row.onChange(e.target.value)}
                              />
                              <span className="field-hint">{row.hint}</span>
                              {sourceText && (
                                <span className={`domain-field-source${source?.kind === 'agent' ? ' is-agent' : ''}`}>
                                  {sourceText}
                                </span>
                              )}
                            </label>
                          );
                        })}
                      </div>
                    </div>

                    <div className="domains-actions">
                      <button
                        type="button"
                        className={`btn ${formDirty ? 'primary' : 'secondary'}`}
                        onClick={() => void saveBrief()}
                        disabled={busy !== '' || Boolean(packageNameError) || !formDirty}
                        title={!formDirty ? '未做修改' : undefined}
                      >
                        保存项目目标
                      </button>
                      {!formDirty && (
                        <span className="domain-muted" role="status">未做任何修改，保存按钮保持灰</span>
                      )}
                      {formDirty && formChangedCount > 0 && (
                        <span className="domain-muted" role="status">已修改 {formChangedCount} 处</span>
                      )}
                      <button
                        type="button"
                        className="btn link"
                        onClick={() => chooseStage('handoff')}
                      >
                        到交接生成任务包 →
                      </button>
                    </div>
                    <p className="domain-muted domain-task-packet-explain">
                      确认项目目标后，到「交接」阶段生成任务包（唯一入口）。
                    </p>
                  </section>

                  <section className="domain-detail-section domain-team-card">
                    <div className="domain-team-card-head">
                      <div className="domain-card-head">
                        <h4>{team?.can_manage_p1 ? '团队模式' : '团队模式（当前只读）'}</h4>
                        <span className="domain-audience domain-audience--agent">交给智能体</span>
                      </div>
                      {team?.can_manage_p1 && (
                        <button type="button" className="btn link" onClick={() => setTeamOpen(true)}>
                          团队设置 → <span className="badge domain-badge-origin">P1</span>
                        </button>
                      )}
                    </div>
                    <p className="domain-muted">
                      团队模式决定这个项目由几个角色分工、是否自审、令牌如何隔离；它不影响外部智能体怎么接入（接入设置管这件事）。
                    </p>
                    <details className="domain-team-collapse">
                      <summary className="domain-team-summary">
                        当前模板 {teamTemplateLabel(team?.team_template || detail.team_template)}
                        <span className="domain-muted">（{teamSourceLabel(team?.team_template_source || detail.team_template_source)}）</span>
                        <span> · Agent 数 {team ? team.agent_count : '—'}</span>
                        <span> · session 数 {team ? team.session_count : '—'}</span>
                        <span> · 自审 {team ? (team.has_self_review ? '有（质检 / 出题）' : '无') : '—'}</span>
                        <span>
                          {' '}· 生效状态 {team?.team_template_locked_at || detail.team_template_locked_at
                            ? `已锁定（${formatDate(String(team?.team_template_locked_at || detail.team_template_locked_at))}）`
                            : '未锁定：首个 RoleRun 前可受控变更'}
                        </span>
                      </summary>
                      <dl className="domain-kv domain-kv--compact">
                        <dt>当前模板</dt>
                        <dd>
                          {teamTemplateLabel(team?.team_template || detail.team_template)}
                          <span className="domain-muted">（{teamSourceLabel(team?.team_template_source || detail.team_template_source)}）</span>
                        </dd>
                        <dt>Agent 数</dt><dd>{team ? team.agent_count : '—'}</dd>
                        <dt>session 数</dt><dd>{team ? team.session_count : '—'}</dd>
                        <dt>自审</dt><dd>{team ? (team.has_self_review ? '有（质检 / 出题）' : '无') : '—'}</dd>
                        <dt>生效状态</dt>
                        <dd>
                          {team?.team_template_locked_at || detail.team_template_locked_at
                            ? `已锁定（${formatDate(String(team?.team_template_locked_at || detail.team_template_locked_at))}）`
                            : '未锁定：首个 RoleRun 前可受控变更'}
                        </dd>
                      </dl>
                    </details>
                  </section>

                  <section className="domain-detail-section">
                    <div className="domain-card-head">
                      <h4>项目来源</h4>
                      <span className="domain-audience domain-audience--all">全程有效</span>
                    </div>
                    <p className="domain-muted">安装使用只读快照，不使用外部活目录；外部目录 / Git 仅 ADMIN 可登记与同步。</p>
                    {!sourceExternal && (
                      <p className="domain-source-summary-line">
                        项目来源：系统托管（无外部目录 / Git 来源）
                      </p>
                    )}
                    {source?.last_error && (
                      <p className="domain-error-text" role="alert">最近错误：{source.last_error}</p>
                    )}
                    {sourceExternal && source && (
                      <details className="domain-source-collapse" open={Boolean(source.has_unsynced_changes)}>
                        <summary className="domain-source-summary">
                          {sourceKindLabel(source.kind)} · 最后同步 {formatDate(source.last_sync_at)} · {sourceSyncStateText}
                        </summary>
                        {source.has_unsynced_changes && (
                          <p className="domain-warning-inline">有未同步改动（安装仍用旧快照），请点「同步快照」。</p>
                        )}
                        <dl className="domain-kv">
                          <dt>类型</dt><dd>{sourceKindLabel(source.kind)}</dd>
                          <dt>位置 / Commit</dt><dd>{source.kind === 'git' ? `${source.url || '—'} @ ${source.commit || source.checkout_commit || '—'}` : source.path || '—'}</dd>
                          <dt>最后同步</dt><dd>{formatDate(source.last_sync_at)}</dd>
                          <dt>checksum</dt><dd><code>{source.checksum || '—'}</code></dd>
                          <dt>同步状态</dt>
                          <dd>{sourceSyncStateText}</dd>
                        </dl>
                        <div className="domains-actions">
                          <button type="button" className="btn" disabled={busy !== ''} onClick={() => void run('同步快照', () => api.syncDomainProjectSource(projectId))}>同步快照</button>
                          <button type="button" className="btn secondary" disabled={busy !== '' || !source.has_snapshot} onClick={() => void run('转系统托管', () => api.convertDomainProjectSource(projectId))}>转为系统托管</button>
                          <button
                            type="button"
                            className="btn secondary"
                            onClick={() => {
                              setSnapshotOpen((open) => !open);
                              onCopy(JSON.stringify({
                                snapshot_dir: source.snapshot_dir,
                                checksum: source.checksum,
                                last_sync_at: source.last_sync_at,
                                files: source.snapshot_files || [],
                              }, null, 2));
                            }}
                          >
                            {snapshotOpen ? '收起快照' : '查看快照'}
                          </button>
                        </div>
                        {snapshotOpen && source.has_snapshot && (
                          <div className="domain-snapshot-box">
                            <b>只读快照（{source.snapshot_files?.length || 0} 个文件，安装只用它，不读外部活目录）</b>
                            <ul className="domain-file-list">
                              {(source.snapshot_files || []).map((file) => <li key={file}><code>{file}</code></li>)}
                            </ul>
                          </div>
                        )}
                      </details>
                    )}
                    <details className="domain-source-form">
                      <summary>登记外部来源（高级）</summary>
                      <div className="domains-actions">
                        <label className="field">
                          <span>来源类型</span>
                          <select value={sourceKind} onChange={(e) => setSourceKind(e.target.value)} aria-label="来源类型">
                            <option value="linked">外部目录 linked</option>
                            <option value="git">Git git</option>
                          </select>
                        </label>
                        {sourceKind === 'linked' ? (
                          <label className="field">
                            <span>目录路径（需在授权根内）</span>
                            <input value={sourcePath} onChange={(e) => setSourcePath(e.target.value)} placeholder="/allowed/root/pkg" />
                          </label>
                        ) : (
                          <>
                            <label className="field">
                              <span>Git URL（只读远程）</span>
                              <input value={sourceUrl} onChange={(e) => setSourceUrl(e.target.value)} placeholder="https://example.com/pkg.git" />
                            </label>
                            <label className="field">
                              <span>Commit（可选）</span>
                              <input value={sourceCommit} onChange={(e) => setSourceCommit(e.target.value)} />
                            </label>
                          </>
                        )}
                        <button
                          type="button"
                          className="btn"
                          disabled={busy !== ''}
                          onClick={() => void run('登记来源', () => api.setDomainProjectSource(projectId, sourceKind === 'linked'
                            ? { kind: 'linked', path: sourcePath.trim() }
                            : { kind: 'git', url: sourceUrl.trim(), commit: sourceCommit.trim() || undefined }))}
                        >
                          保存来源
                        </button>
                      </div>
                    </details>
                  </section>
                </>
              )}

              {activeStage === 'handoff' && (
                <>
                  <div className="domain-stage-jump">
                    <span className="domain-muted">客户端配置与访问凭证在抽屉顶部「接入设置」，已配过可跳过。</span>
                  </div>

                  <section className="domain-detail-section">
                    <div className="domain-card-head">
                      <h4>任务包与开发提示</h4>
                      <span className="domain-audience domain-audience--agent">交给智能体</span>
                      <div className="domain-card-actions">
                        <button type="button" className="btn secondary" onClick={() => setSpecOpen(true)}>开发规范</button>
                      </div>
                    </div>
                    <p className="domain-muted">
                      任务包是该项目交给智能体的完整材料（含目标、资料、契约与项目开发提示）；只复制某一段可能缺少项目上下文。
                    </p>
                    {hasReviewFeedback && (
                      <div className="domain-feedback-hint" role="status">
                        <b>有上一轮反馈，重新生成后智能体可以读到</b>
                        <span className="domain-muted">
                          上一轮意见与机器修复项会写入下一轮任务包的「上一轮反馈」段；回灌只把结论变成文字，不自动改代码或重新提交。
                        </span>
                      </div>
                    )}
                    {taskPacket ? (
                      <>
                        <details className="domain-task-packet-fold">
                          <summary>展开任务包 Markdown（给智能体看的完整文本）</summary>
                          <pre className="domain-code domain-task-packet">{taskMarkdown || JSON.stringify(taskPacket, null, 2)}</pre>
                        </details>
                        <div className="domains-actions">
                          <button
                            type="button"
                            className={`btn${hasReviewFeedback ? ' secondary' : ' primary'}`}
                            onClick={() => onCopy(taskMarkdown || JSON.stringify(taskPacket, null, 2), '任务包 Markdown')}
                          >
                            复制任务包
                          </button>
                          {canGeneratePacket && !hasReviewFeedback && (
                            <button
                              type="button"
                              className="btn secondary"
                              disabled={busy !== ''}
                              onClick={() => {
                                if (window.confirm('旧任务包会被覆盖，可在时间线查看历史。确认重新生成？')) {
                                  void generateTaskPacket('重新生成任务包');
                                }
                              }}
                            >
                              重新生成
                            </button>
                          )}
                        </div>
                        <details className="domain-copy-other-fold">
                          <summary>其他复制方式</summary>
                          <div className="domain-copy-other-row">
                            <div>
                              <button
                                type="button"
                                className="btn secondary"
                                onClick={() => onCopy(JSON.stringify(taskPacket, null, 2), '任务包 JSON')}
                              >
                                复制任务包 JSON
                              </button>
                              <p className="domain-muted">结构化原始数据，程序对接或排查时用，一般不手发；</p>
                            </div>
                            <div>
                              <button
                                type="button"
                                className="btn secondary"
                                onClick={() => onCopy(String(taskPacket.dev_prompt || ''), '项目开发提示')}
                              >
                                复制项目开发提示
                              </button>
                              <p className="domain-muted">只有提示词与项目编号，不含目标和资料，已有会话补发时用。</p>
                            </div>
                          </div>
                        </details>
                      </>
                    ) : (
                      <p className="domain-empty-inline">
                        {isActiveProject
                          ? '已激活，无待办。'
                          : canGeneratePacket
                            ? '尚未生成任务包：填写项目目标后点下方「生成任务包」。'
                            : '当前状态不能重生成任务包；如需下一轮请创建新项目或先退回。'}
                      </p>
                    )}
                    {canGeneratePacket && (
                      <>
                        <div className="domains-actions">
                          {!taskPacket && (
                            <button
                              type="button"
                              className="btn primary"
                              disabled={busy !== ''}
                              onClick={() => void generateTaskPacket(
                                hasReviewFeedback ? '按上一轮反馈重新生成任务包' : '生成任务包',
                              )}
                            >
                              {hasReviewFeedback ? '按上一轮反馈重新生成任务包' : '生成任务包'}
                            </button>
                          )}
                          {taskPacket && hasReviewFeedback && (
                            <button
                              type="button"
                              className="btn primary"
                              disabled={busy !== ''}
                              onClick={() => void generateTaskPacket('按上一轮反馈重新生成任务包')}
                            >
                              按上一轮反馈重新生成任务包
                            </button>
                          )}
                        </div>
                      </>
                    )}
                    {!canGeneratePacket && !isActiveProject && (
                      <p className="domain-muted">当前状态不能重生成任务包；如需下一轮请创建新项目或先退回。</p>
                    )}
                    {isActiveProject && (
                      <p className="domain-muted" role="status">已激活，无待办。</p>
                    )}
                    {canGeneratePacket && (
                      <p className="domain-muted domain-task-packet-explain">
                        会重新打包目标、7 项说明、资料与契约；不改变已提交产物和已批准结论。
                        {taskPacket ? ' 旧任务包会被覆盖，可在时间线查看历史。' : ''}
                      </p>
                    )}
                  </section>
                </>
              )}

              {activeStage === 'develop' && (
                <div className="domain-waiting-card domain-echo-card" role="status">
                  {approved ? (
                    <>
                      <b>当前产物已批准</b>
                      <span className="domain-echo-fact">
                        第 {currentSeq} 版于 {currentArtifact?.submitted_at ? formatDate(currentArtifact.submitted_at) : '—'} 提交
                      </span>
                      <p>开发与验收已完成，可到「发布」生成版本。</p>
                      <div className="domains-actions">
                        <button type="button" className="btn primary" onClick={() => chooseStage('release')}>去发布</button>
                      </div>
                    </>
                  ) : currentSeq && taskPacket ? (
                    <>
                      <b>已收到第 {currentSeq} 版产物</b>
                      <span className="domain-echo-fact">
                        第 {currentSeq} 版提交于 {currentArtifact?.submitted_at ? formatDate(currentArtifact.submitted_at) : '—'}
                        {' '}· {currentArtifact?.submitted_by || '—'} · 来源 {artifactSourceLabel(currentArtifact?.source)}
                      </span>
                      <p>产物已进入「验收」，下一步看自动校验并做人工决定。</p>
                      <div className="domains-actions">
                        <button type="button" className="btn primary" onClick={() => chooseStage('accept')}>去验收</button>
                      </div>
                    </>
                  ) : currentSeq && !taskPacket ? (
                    <>
                      <b>已收到第 {currentSeq} 版产物，但项目未生成任务包</b>
                      <span className="domain-echo-fact">
                        第 {currentSeq} 版提交于 {currentArtifact?.submitted_at ? formatDate(currentArtifact.submitted_at) : '—'}
                        {' '}· {currentArtifact?.submitted_by || '—'} · 来源 {artifactSourceLabel(currentArtifact?.source)}
                      </span>
                      <p>这份产物是直接提交的，没有经过交接任务包，验收时没有任务包可对照。</p>
                      <div className="domains-actions">
                        <button type="button" className="btn primary" onClick={() => chooseStage('accept')}>去验收查看</button>
                        <button type="button" className="btn secondary" onClick={() => chooseStage('handoff')}>去交接生成任务包</button>
                      </div>
                    </>
                  ) : taskPacket ? (
                    <>
                      <b>正在等智能体交回产物</b>
                      <span className="domain-echo-fact">
                        任务包生成于 {taskPacketAt ? formatDate(taskPacketAt) : '—'} · 已等{waitedLabel(taskPacketAt)}
                      </span>
                      <p>智能体在外部开发，这里没有要填的；产物到达后会出现在「验收」。长时间没回音时，回「交接」检查访问凭证是否仍有效（客户端配置与凭证入口在顶部「接入设置」）。</p>
                      <div className="domains-actions">
                        <button type="button" className="btn secondary" onClick={() => chooseStage('handoff')}>去交接查看</button>
                      </div>
                    </>
                  ) : (
                    <>
                      <b>还没生成任务包</b>
                      <span className="domain-echo-fact">—</span>
                      <p>智能体还没有拿到任务包和项目令牌，这里暂时没有可等的东西。</p>
                      <div className="domains-actions">
                        <button type="button" className="btn primary" onClick={() => chooseStage('handoff')}>去交接生成任务包</button>
                      </div>
                    </>
                  )}
                </div>
              )}

              {activeStage === 'accept' && (
                <>
                  <div className="domain-accept-guide" role="status">
                    <b>{acceptGuide.lead}</b>
                    <span>{acceptGuide.chain}</span>
                  </div>

                  <section className="domain-detail-section">
                    <div className="domain-card-head">
                      <h4>产物与自动检查</h4>
                      <span className="domain-audience domain-audience--result">你来处理结果</span>
                    </div>
                    <div className="domains-actions">
                      <label className="field domain-artifact-upload">
                        <span>上传开发智能体交付的领域包压缩包</span>
                        <input type="file" accept=".zip,application/zip" onChange={(e) => {
                          setArtifactFile(e.target.files?.[0] ?? null);
                          setArtifactKey(`ui-${Date.now()}-${Math.random().toString(16).slice(2)}`);
                        }} />
                        <span className="field-hint">
                          包根目录（含 <code>__init__.py</code>、<code>guide.json</code>、本体文件）打成 zip，顶层不要多套一层目录。
                          可先在「开发规范」下载 <code>_minimal</code> 模板对照。
                        </span>
                      </label>
                      <details className="domain-idempotency-note">
                        <summary>幂等键 {artifactKey ? '已生成' : '选文件后自动生成'}</summary>
                        <p className="domain-muted">重复提交同一批内容时用同一个编号，系统不会重复建记录。</p>
                      </details>
                      <button
                        type="button"
                        className="btn"
                        disabled={!artifactFile || busy !== ''}
                        onClick={() => artifactFile && void run('提交产物', () => api.submitDomainArtifact(projectId, artifactFile, artifactKey))}
                      >
                        提交产物
                      </button>
                      <button
                        type="button"
                        className="btn secondary"
                        disabled={!currentSeq || busy !== ''}
                        onClick={() => void run('契约校验', () => api.validateDomainArtifact(projectId, currentSeq))}
                      >
                        自动检查（能否安装）
                      </button>
                    </div>
                    <p className="domain-muted">每次提交生成新编号，只审最新一份；新提交会清掉上一份的批准，旧包只留档。</p>
                    {sortedArtifacts.length === 0 ? (
                      <p className="domain-muted">暂无产物。</p>
                    ) : (
                      <ul className="domain-artifact-list">
                        {visibleArtifacts.map((art: DomainArtifact) => {
                          const isCurrent = art.artifact_seq === currentSeq;
                          const statusText = isCurrent ? (approved ? '已批准' : '当前待审') : '历史留档';
                          return (
                            <li key={art.artifact_seq} className={isCurrent ? 'is-current' : 'is-history'}>
                              <b>#{art.artifact_seq}</b>
                              <span>{art.filename}</span>
                              <span className={`badge${isCurrent && approved ? ' domain-badge-ok' : ''}`}>{statusText}</span>
                              {art.content_origin === 'training_export' && (
                                <span className="badge domain-badge-training">训练固化产物</span>
                              )}
                              {isCurrent && <code>{(art.content_id || art.checksum).slice(0, 22)}…</code>}
                              <span className="domain-muted">
                                {art.submitted_by} · {formatDate(art.submitted_at)}
                                {isCurrent && art.source ? ` · 来源 ${artifactSourceLabel(art.source)}` : ''}
                              </span>
                            </li>
                          );
                        })}
                      </ul>
                    )}
                    {sortedArtifacts.length > 5 && (
                      <div className="domains-actions">
                        <button
                          type="button"
                          className="btn link"
                          onClick={() => setArtifactListExpanded((value) => !value)}
                        >
                          {artifactListExpanded
                            ? '收起'
                            : `展开其余 ${sortedArtifacts.length - 5} 条（共 ${sortedArtifacts.length} 条）`}
                        </button>
                      </div>
                    )}
                    {validation && (
                      <div className="domain-validation-card" aria-label="校验报告">
                        <p>
                          <b>校验报告 #{validation.artifact_seq}</b>{' '}
                          <span className={`badge ${validation.ok ? 'domain-badge-ok' : 'domain-badge-fix'}`}>{validation.status}</span>
                          <span className="domain-muted"> · {validation.validated_by} · {formatDate(validation.validated_at)}</span>
                        </p>
                        <ul className="domain-check-list">
                          {validation.checks.map((check) => (
                            <li key={check.name} className={check.ok ? 'is-ok' : 'is-bad'}>
                              <b>{check.ok ? '✓' : '✗'} {check.name}</b>
                              {check.detail ? <span>：{check.detail}</span> : null}
                            </li>
                          ))}
                        </ul>
                        {validation.errors.length > 0 && (
                          <div className="domain-fix-box">
                            <b>需要修复：</b>
                            <ul>
                              {validation.errors.map((item) => <li key={item}>{item}</li>)}
                              {validation.fixes.map((item) => <li key={`fix-${item}`}>fix：{item}</li>)}
                            </ul>
                          </div>
                        )}
                      </div>
                    )}
                  </section>

                  {currentSeq && (
                    <section className="domain-detail-section domain-gates-section">
                      <div className="domain-card-head">
                        <h4>审核依据</h4>
                        <span className="domain-audience domain-audience--result">你来处理结果</span>
                      </div>
                      <p className="domain-muted">
                        这几项供你决定通过、退回或拒绝；不是发布结论。领域选型、结构设计、本体构建、推理验证、安装接入、总结回流六件事；机器能判的自动判，需要人判断的标「待人工确认」。
                      </p>
                      <div className="domains-actions">
                        <button type="button" className="btn secondary" disabled={busy !== '' || !currentSeq} onClick={() => void loadGates('审核依据')}>
                          运行审核依据（只读）
                        </button>
                      </div>
                      {gatesResult && (
                        <>
                          <p>
                            {' '}自动通过 {gatesResult.summary.pass} · 不通过 {gatesResult.summary.fail} · 待人工确认 {gatesResult.summary.manual}
                          </p>
                          <ul className="domain-check-list">
                            {gatesResult.tasks.map((task) => {
                              const manual = ['T1', 'T4', 'T6'].includes(task.task);
                              const points = task.task === 'T1'
                                ? '概念边界、可推理规则密度、业务锚点，是否与示例领域同构'
                                : task.task === 'T4'
                                  ? '只对 human_review 条目裁定；可判项先看真实回归输出'
                                  : '与示例领域的结构对照、偏差记录是否完整';
                              const where = task.task === 'T1'
                                ? '包内《领域规格书》：类清单 / 关系清单 / 拟验证规则 / 明确不建范围'
                                : task.task === 'T4'
                                  ? '包内题集与 checks.json 的正例 / 反例 / 边界例，含规则 ID 与预期结果'
                                  : '包内结构对照表与偏差说明';
                              return (
                                <li key={task.task} className={task.result === 'pass' ? 'is-ok' : task.result === 'fail' ? 'is-bad' : ''}>
                                  <b>{task.task} · {task.result}</b>
                                  {task.gate ? <span>：{task.gate}</span> : null}
                                  {manual ? (
                                    <details className="domain-manual-detail">
                                      <summary>判断材料</summary>
                                      <div className="domain-manual-block">
                                        <b>判断要点</b>
                                        <p>{points}</p>
                                      </div>
                                      <div className="domain-manual-block">
                                        <b>去哪看</b>
                                        <p>{where}</p>
                                      </div>
                                      {task.task === 'T1' && manualFilesFor('spec')}
                                      {task.task === 'T4' && (
                                        <>
                                          {manualFilesFor('cases')}
                                          {manualFilesFor('checks')}
                                          <div className="domain-manual-block">
                                            <b>待裁定条目</b>
                                            {t4HumanReviewRows(task.evidence).length === 0 ? (
                                              <p className="domain-muted">当前没有待人工裁定条目。</p>
                                            ) : (
                                              <ul className="domain-t4-human">
                                                {t4HumanReviewRows(task.evidence).map((row) => (
                                                  <li key={row.id}><code>{row.id}</code> · 规则 {row.rule} · {row.reason}</li>
                                                ))}
                                              </ul>
                                            )}
                                          </div>
                                        </>
                                      )}
                                      {task.task === 'T6' && manualFilesFor('structure')}
                                    </details>
                                  ) : task.evidence ? (
                                    <details><summary>证据</summary><pre className="domain-code">{JSON.stringify(task.evidence, null, 2)}</pre></details>
                                  ) : null}
                                </li>
                              );
                            })}
                          </ul>
                        </>
                      )}
                    </section>
                  )}

                  <section className="domain-detail-section">
                    <div className="domain-card-head">
                      <h4>人工决定</h4>
                      <span className="domain-audience domain-audience--result">你来处理结果</span>
                    </div>
                    <p className="domain-muted">只审最新一版；智能体再交一版后需刷新再决定；人工审核通过要求校验 status=installable。</p>
                    <label className="field">
                      <span>审核意见</span>
                      <textarea rows={2} value={comment} onChange={(e) => setComment(e.target.value)} placeholder="退回时填写：告诉智能体要改什么。通过时填写只作记录。" />
                    </label>
                    <p className="domain-muted">退回/拒绝时写入下一轮任务包；通过时只留审计记录。</p>
                    <details className="domain-evidence-builder">
                      <summary>补充证据（可选，用于说明判断依据）</summary>
                      {projectMaterials.length === 0 ? (
                        <p className="domain-muted">项目尚无资料；先到「资料」阶段上传或从当前领域引用后再添加证据。</p>
                      ) : (
                        <div className="domains-actions">
                          <label className="field">
                            <span>证据资料</span>
                            <select
                              aria-label="证据资料"
                              value={selectedMaterialForEvidence}
                              onChange={(e) => setEvMaterialId(e.target.value)}
                            >
                              {projectMaterials.map((item) => (
                                <option key={item.material_id} value={item.material_id}>
                                  {item.material_id} · {item.filename}
                                </option>
                              ))}
                            </select>
                          </label>
                          <label className="field">
                            <span>定位 locator</span>
                            <input value={evLocator} onChange={(e) => setEvLocator(e.target.value)} placeholder="第 3 节 / 表 2 / 第 12 段" />
                          </label>
                          <label className="field">
                            <span>原文摘录 quote</span>
                            <input value={evQuote} onChange={(e) => setEvQuote(e.target.value)} placeholder="原文摘录" />
                          </label>
                          <button type="button" className="btn secondary" onClick={addReviewEvidence}>添加证据</button>
                        </div>
                      )}
                      {reviewEvidence.length > 0 && (
                        <ul className="domain-evidence-list">
                          {reviewEvidence.map((item, index) => (
                            <li key={`${item.material_id}-${index}`}>
                              <code>{item.material_id}</code>
                              <span>{item.locator}</span>
                              <span>“{item.quote}”</span>
                              <button
                                type="button"
                                className="btn link"
                                onClick={() => setReviewEvidence((items) => items.filter((_, idx) => idx !== index))}
                              >
                                移除
                              </button>
                            </li>
                          ))}
                        </ul>
                      )}
                      <p className="domain-muted">
                        策略：require_citations={String(Boolean(policyObj.require_citations))}
                        {' '}· allow_supplement={String(policyObj.allow_supplement !== false)}
                      </p>
                    </details>
                    <div className="domains-actions">
                      {(['approve', 'return', 'reject'] as const).map((decision) => (
                        <button
                          key={decision}
                          type="button"
                          className={`btn${decision === 'approve' ? ' primary' : ''}`}
                          disabled={!currentSeq || busy !== '' || (decision === 'approve' && !artifactReady)}
                          title={decision === 'approve' && !artifactReady ? '需先通过契约校验（installable）' : undefined}
                          onClick={() => void submitReview(decision)}
                        >
                          {decision === 'approve' ? '通过并进入发布' : decision === 'return' ? '退回修改' : '拒绝（终止项目）'}
                        </button>
                      ))}
                    </div>
                    {detail.reviews.length === 0 ? (
                      <p className="domain-muted">暂无人工审核记录。</p>
                    ) : (
                      <ul className="domain-review-list">
                        {detail.reviews.map((review) => (
                          <li key={review.review_id}>
                            <b>#{review.artifact_seq} {review.decision}</b>
                            <span className="domain-muted">{review.reviewed_by} · {formatDate(review.created_at)}</span>
                            {review.comment && <span>{review.comment}</span>}
                            {review.evidence && review.evidence.length > 0 && (
                              <ul className="domain-review-evidence">
                                {review.evidence.map((item, index) => (
                                  <li key={`${item.material_id}-${index}`}>
                                    <code>{item.material_id}</code>
                                    <span>{item.locator}</span>
                                    <span>“{item.quote}”</span>
                                    <button type="button" className="btn link" onClick={() => jumpToMaterial(item.material_id)}>
                                      查看资料正文
                                    </button>
                                  </li>
                                ))}
                              </ul>
                            )}
                          </li>
                        ))}
                      </ul>
                    )}
                  </section>

                  {feedbackCard && (
                    <div className="domain-feedback-card" role="status">
                      <b>反馈已生成</b>
                      <p className="domain-muted">
                        产物 #{feedbackCard.artifact_seq} · 人工决定：{feedbackCard.decision === 'return' ? '退回修改' : '拒绝（终止项目）'}。
                        这份反馈会进入下一轮任务包，也可以直接复制给智能体。
                      </p>
                      <div className="domains-actions">
                        <button type="button" className="btn secondary" onClick={() => onCopy(feedbackCopyText)}>复制反馈给智能体</button>
                      </div>
                    </div>
                  )}
                </>
              )}

              {activeStage === 'release' && (
                <>
                  {isActiveProject && (
                    <div className="domain-active-summary panel" role="status">
                      <b>已激活，无待办</b>
                      <span className="domain-muted">
                        当前版本 {detail.activated_version || '—'} 正在运行；需要更新、回滚、弃用或对比版本时在下方版本历史操作。
                      </span>
                    </div>
                  )}
                  <section className="domain-detail-section domain-release-precheck">
                    <div className="domain-card-head">
                      <h4>发布前检查</h4>
                      <span className="domain-audience domain-audience--result">你来处理结果</span>
                    </div>
                    <p className="domain-muted">生成版本前最后一次确认，只读。</p>
                    <div className="domains-actions">
                      <button
                        type="button"
                        className="btn secondary"
                        disabled={busy !== '' || !currentSeq}
                        onClick={() => void loadGates('发布前检查')}
                      >
                        运行发布前检查（只读）
                      </button>
                    </div>
                    {gatesResult && (
                      <>
                        <div className="domain-release-checks">
                          <div className="domain-release-check-group">
                            <b>发布前</b>
                            <p>
                              <span className={`badge ${releasePreReady ? 'domain-badge-ok' : 'domain-badge-fix'}`}>
                                发布前就绪：{releasePreReady ? '是' : '否'}
                              </span>
                            </p>
                            <ul className="domain-check-list">
                              {preReleaseConditions.map((cond, index) => {
                                const label = cond.key === 'contract_validation' ? '契约校验 installable'
                                  : cond.key === 'materials_snapshot' ? '资料快照一致'
                                    : cond.key === 'artifact_approved' ? '当前产物已批准'
                                      : cond.key === 'gates' ? '六任务无 fail'
                                        : cond.label;
                                const isLast = index === preReleaseConditions.length - 1;
                                return (
                                  <li key={cond.key} className={cond.ok ? 'is-ok' : 'is-bad'}>
                                    <b>{cond.ok ? '通过' : '不通过'} · {label}</b>
                                    {cond.key === 'gates' && (
                                      <span className="domain-muted">
                                        回指验收阶段「审核依据」；
                                        <button type="button" className="btn link" onClick={() => chooseStage('accept')}>查看审核依据</button>
                                      </span>
                                    )}
                                    {isLast && cond.key !== 'gates' && <span className="domain-muted">以上为发布前全部机器可判条件。</span>}
                                  </li>
                                );
                              })}
                            </ul>
                          </div>
                          {postReleaseConditions.length > 0 && (
                            <div className="domain-release-check-group">
                              <b>发布后</b>
                              <ul className="domain-check-list">
                                {postReleaseConditions.map((cond) => (
                                  <li key={cond.key} className="domain-muted">
                                    <b>{cond.key === 'release_created' ? '已创建 release' : cond.label}</b>
                                    <span>：{cond.ok ? '通过' : '生成版本后自动成立'}（不计入发布前结论）</span>
                                  </li>
                                ))}
                              </ul>
                            </div>
                          )}
                        </div>
                      </>
                    )}
                  </section>

                  <section className="domain-detail-section">
                    <div className="domain-card-head">
                      <h4>发布版本与版本生命周期</h4>
                      <span className="domain-audience domain-audience--result">你来处理结果</span>
                    </div>
                    {!isActiveProject && (
                      <>
                        <p className="domain-muted domain-generate-explain">
                          把当前已验收通过的产物冻结为一个发布版本。填版本号（如 1.0.0）后生成；之后在「已安装」里安装并激活，才会替换当前运行的领域包。
                        </p>
                        <div className="domains-actions">
                          <label className="field">
                            <span>release 版本号</span>
                            <input value={version} onChange={(e) => setVersion(e.target.value)} placeholder="1.0.0" />
                            <span className="field-hint">同项目内版本号不可重复</span>
                          </label>
                          <button
                            type="button"
                            className="btn primary"
                            disabled={!approved || !version.trim() || busy !== ''}
                            title={!approved ? '需先 approve 当前 artifact' : !version.trim() ? '请先填写版本号' : undefined}
                            onClick={() => void run('创建 release', () => api.createDomainRelease(projectId, version.trim(), Number(currentSeq)))}
                          >
                            生成 release
                          </button>
                        </div>
                        <p className={`domain-generate-state ${approved ? 'is-ok' : 'is-bad'}`} role="status">
                          {approved ? '当前产物已通过审核，可生成版本' : '需先在「验收」阶段通过当前产物'}
                        </p>
                        {approved && !version.trim() && (
                          <p className="domain-generate-reason domain-muted" role="status">版本号为空：请先填写版本号再生成 release。</p>
                        )}
                        {canAdmin && (
                          <>
                            <p className="domain-muted domain-generate-explain">
                              把项目当前源码导出为一份新产物（内容来源标记为训练固化导出），用于把训练成果固化留档。生成的产物仍需人工审核通过才能发布。
                            </p>
                            <div className="domains-actions">
                              <button
                                type="button"
                                className="btn secondary"
                                disabled={busy !== ''}
                                onClick={() => void runTrainingExport()}
                              >
                                生成训练固化产物
                              </button>
                              <span className="domain-muted">仅管理员可见</span>
                            </div>
                          </>
                        )}
                      </>
                    )}
                    {releases.length === 0 ? (
                      <p className="domain-muted">暂无 release。</p>
                    ) : (
                      <ul className="domain-release-list domain-release-list--actions">
                        {releases.map((rel: DomainRelease) => {
                          const recorded = Boolean(rel.install_recorded || rel.pending_activation);
                          const isActivated = Boolean(rel.activated || rel.status === 'current');
                          const pending = Boolean(rel.pending_activation || (recorded && !isActivated));
                          return (
                            <li key={rel.version}>
                              <div>
                                <b>{rel.version}</b>{' '}
                                <span className={`badge domain-release-${rel.status || 'available'}`}>{rel.status || 'available'}</span>{' '}
                                {rel.content_origin === 'training_export'
                                  ? <span className="badge domain-badge-training">训练固化</span>
                                  : <span className="badge domain-badge-origin">智能体交付</span>}{' '}
                                {pending && <span className="badge domain-badge-fix">已安装待激活</span>}{' '}
                                {isActivated && <span className="badge domain-badge-ok">已激活</span>}
                                <span className="domain-muted"> · {formatDate(rel.created_at || rel.generated_at)} · {rel.package_zip_exists ? '包体已保留' : '包体缺失'}</span>
                              </div>
                              <p className="domain-muted domain-release-hint">
                                安装只创建安装记录（不改 domains/）；激活才会备份旧版、替换 domains/ 并全局切换。
                              </p>
                              <div className="domains-actions domains-actions--compact">
                                {canAdmin && (
                                  <a
                                    className="btn link"
                                    href={api.releasePackageUrl(projectId, rel.version)}
                                    download={`${rel.domain || detail.package_name || 'release'}-${rel.version}.zip`}
                                    title="下载该 release 的包体"
                                  >
                                    下载
                                  </a>
                                )}
                                <button
                                  type="button"
                                  className="btn link"
                                  disabled={busy !== ''}
                                  title="只创建安装记录，不替换运行态 domains/"
                                  onClick={() => void installRelease(rel)}
                                >
                                  安装
                                </button>
                                <button
                                  type="button"
                                  className="btn link"
                                  disabled={busy !== '' || isActivated || !recorded}
                                  title={isActivated ? '该版本已激活' : !recorded ? '请先安装生成安装记录' : '备份旧版、替换 domains/ 并全局切换'}
                                  onClick={() => setActivateTarget(rel)}
                                >
                                  激活
                                </button>
                                {detail.package_name && (
                                  <>
                                    <button
                                      type="button"
                                      className="btn link"
                                      disabled={busy !== ''}
                                      onClick={() => void run('更新到该版本', () => api.updateDomainToRelease(String(detail.package_name), { project_id: projectId, version: rel.version }))}
                                    >
                                      更新到该版本
                                    </button>
                                    <button
                                      type="button"
                                      className="btn link"
                                      disabled={busy !== ''}
                                      onClick={() => void run('回滚到该版本', () => api.rollbackDomain(String(detail.package_name), rel.version))}
                                    >
                                      回滚到该版本
                                    </button>
                                  </>
                                )}
                                {rel.status !== 'revoked' && rel.status !== 'deprecated' && (
                                  <>
                                    <button
                                      type="button"
                                      className="btn link"
                                      disabled={busy !== ''}
                                      onClick={() => void run('弃用 release', () => api.deprecateDomainRelease(projectId, rel.version, releaseReason || '手动弃用'))}
                                    >
                                      弃用
                                    </button>
                                    <button
                                      type="button"
                                      className="btn link"
                                      disabled={busy !== ''}
                                      onClick={() => void run('撤回 release', () => api.revokeDomainRelease(projectId, rel.version, releaseReason || '手动撤回'))}
                                    >
                                      撤回
                                    </button>
                                  </>
                                )}
                              </div>
                            </li>
                          );
                        })}
                      </ul>
                    )}
                    {releases.length > 0 && (
                      <>
                        <div className="domains-actions">
                          <label className="field">
                            <span>弃用 / 撤回原因</span>
                            <input value={releaseReason} onChange={(e) => setReleaseReason(e.target.value)} placeholder="可留空" />
                          </label>
                        </div>
                        <div className="domain-diff-row">
                          <label className="field">
                            <span>对比旧版本</span>
                            <select value={diffOld} onChange={(e) => setDiffOld(e.target.value)} aria-label="对比旧版本">
                              <option value="">选择</option>
                              {releases.map((rel) => <option key={rel.version} value={rel.version}>{rel.version}</option>)}
                            </select>
                          </label>
                          <label className="field">
                            <span>对比新版本</span>
                            <select value={diffNew} onChange={(e) => setDiffNew(e.target.value)} aria-label="对比新版本">
                              <option value="">选择</option>
                              {releases.map((rel) => <option key={rel.version} value={rel.version}>{rel.version}</option>)}
                            </select>
                          </label>
                          <button
                            type="button"
                            className="btn secondary"
                            disabled={!diffOld || !diffNew || diffOld === diffNew || busy !== ''}
                            onClick={() => void run('版本对比', async () => {
                              setDiffResult(await api.diffDomainReleases(projectId, diffOld, diffNew));
                            })}
                          >
                            对比
                          </button>
                        </div>
                        {diffResult && (
                          <div className="domain-diff-result">
                            <b>{diffResult.any_change ? '内容身份有差异' : '内容身份一致'}</b>
                            <ul>
                              {Object.entries(diffResult.changes).map(([kind, item]) => (
                                <li key={kind}>
                                  <code>{kind}</code>：{item.changed ? '变化' : '一致'}{' '}
                                  <span className="domain-muted">{item.before || '—'} → {item.after || '—'}</span>
                                </li>
                              ))}
                            </ul>
                          </div>
                        )}
                        <p className="domain-warning-inline">全局动作，会影响所有使用者；失败时旧版本保留。</p>
                      </>
                    )}
                  </section>
                </>
              )}

              {activeStage === 'record' && (
                <>
                  <section className="domain-detail-section">
                    <div className="domain-card-head">
                      <h4>时间线</h4>
                      <span className="domain-audience domain-audience--all">全程有效</span>
                    </div>
                    {detail.timeline.length === 0 ? (
                      <p className="domain-muted">暂无记录</p>
                    ) : (
                      <ul className="domain-timeline">
                        {detail.timeline.map((item, index) => (
                          <li key={`${item.ts}-${index}`}>
                            <span>{formatDate(item.ts)}</span>
                            <b>{timelineLabel(item)}</b>
                            <span>{item.actor}</span>
                            {item.result && item.result !== 'ok' && item.result !== 'success' && (
                              <span className="domain-error-text">{item.result}</span>
                            )}
                          </li>
                        ))}
                      </ul>
                    )}
                  </section>

                  <section className="domain-detail-section domain-danger-zone">
                    <div className="domain-card-head">
                      <h4>项目操作</h4>
                      <span className="domain-audience domain-audience--all">全程有效</span>
                    </div>
                    <div className="domains-actions">
                      <button type="button" className="btn secondary" disabled={busy !== ''} onClick={() => void run('归档项目', () => api.archiveDomainProject(projectId))}>归档项目</button>
                      <button
                        type="button"
                        className="btn danger"
                        disabled={busy !== ''}
                        onClick={() => {
                          setDeleteName('');
                          setDeleteOpen(true);
                        }}
                      >
                        删除未安装项目
                      </button>
                    </div>
                  </section>
                </>
              )}
            </div>
          </div>
        )}
        {deleteOpen && (
          <div className="modal-backdrop" role="presentation">
            <div
              className="modal domain-activate-modal domain-delete-modal"
              role="dialog"
              aria-modal="true"
              aria-label={`确认删除项目：${detail?.name || ''}`}
              tabIndex={-1}
              ref={deleteDialogRef}
              onClick={(e) => e.stopPropagation()}
            >
              <h3>确认删除项目：{detail?.name || '—'}</h3>
              <p>删除将执行以下动作，请确认：</p>
              <ul className="domain-activate-points">
                <li>项目目录与其下产物、时间线、审核记录一并删除且不可恢复；</li>
                <li>该项目签发的全部 <code>AGENT_TOKEN</code> 立即吊销，正在连接的智能体会收到鉴权失败；</li>
                <li>仅删除这个开发中项目，已安装的同名领域包不受影响。</li>
              </ul>
              <label className="field">
                <span>键入项目名「{detail?.name || '—'}」以确认删除</span>
                <input
                  value={deleteName}
                  onChange={(e) => setDeleteName(e.target.value)}
                  autoComplete="off"
                  disabled={busy !== ''}
                />
              </label>
              <div className="modal-actions">
                <button
                  type="button"
                  className="btn danger"
                  disabled={busy !== '' || deleteName !== (detail?.name || '')}
                  onClick={() => void deleteProject()}
                >
                  {busy === '删除项目' ? '删除中…' : '确认删除'}
                </button>
                <button
                  type="button"
                  className="btn secondary"
                  disabled={busy !== ''}
                  onClick={() => {
                    setDeleteOpen(false);
                    setDeleteName('');
                  }}
                >
                  取消
                </button>
              </div>
            </div>
          </div>
        )}
        {activateTarget && (
          <div className="modal-backdrop" role="presentation">
            <div
              className="modal domain-activate-modal"
              role="dialog"
              aria-modal="true"
              aria-label="确认激活 release"
              tabIndex={-1}
              ref={activateDialogRef}
              onClick={(e) => e.stopPropagation()}
            >
              <h3>确认激活 release {activateTarget.version}</h3>
              <p>激活将执行以下动作，请确认：</p>
              <ul className="domain-activate-points">
                <li>备份当前运行的旧版本（首次安装没有旧版备份）；</li>
                <li>替换运行态 <code>domains/{detail?.package_name || '（包名）'}</code>；</li>
                <li>跑 L3 / reload 并全局切换，可能短暂中断；</li>
                <li>失败会恢复旧领域并保留安装记录，旧领域继续服务。</li>
              </ul>
              <div className="modal-actions">
                <button type="button" className="btn primary" disabled={busy !== ''} onClick={() => void activateRelease()}>
                  {busy === '激活 release' ? '激活中…' : '确认激活'}
                </button>
                <button type="button" className="btn secondary" disabled={busy !== ''} onClick={() => setActivateTarget(null)}>取消</button>
              </div>
            </div>
          </div>
        )}
        {teamOpen && (
          <TeamDrawer
            projectId={projectId}
            initialTeam={team}
            onClose={() => setTeamOpen(false)}
            onChanged={(next) => {
              if (next) setTeam(next);
              void onChanged?.();
            }}
          />
        )}
        {specOpen && <DevelopmentSpecModal onClose={() => setSpecOpen(false)} />}
      </aside>
    </div>
  );
}

// ============================================================ 团队设置抽屉（#691）

function TeamDrawer({
  projectId,
  initialTeam,
  onClose,
  onChanged,
}: {
  projectId: string;
  initialTeam?: TeamView | null;
  onClose: () => void;
  onChanged?: (team: TeamView) => void | Promise<void>;
}) {
  const dialogRef = useDialogA11y(onClose);
  const [team, setTeam] = useState<TeamView | null>(initialTeam ?? null);
  const [loading, setLoading] = useState(!initialTeam);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [busy, setBusy] = useState('');
  const [confirmMode, setConfirmMode] = useState<'change' | 'new' | null>(null);
  const [selectedTemplate, setSelectedTemplate] = useState('light');

  const refresh = useCallback(async () => {
    setError('');
    try {
      const data = await api.projectTeam(projectId);
      setTeam(data);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, [projectId]);

  useEffect(() => { void refresh(); }, [refresh]);

  const openChange = () => {
    setSelectedTemplate(team?.team_template || 'light');
    setConfirmMode('change');
    setNotice('');
  };

  const openNew = () => {
    setSelectedTemplate(team?.team_template === 'light' ? 'standard' : team?.team_template || 'light');
    setConfirmMode('new');
    setNotice('');
  };

  const submitChange = async () => {
    if (!confirmMode) return;
    setBusy(confirmMode === 'new' ? '新建团队记录' : '切换团队模板');
    setError('');
    try {
      const res = confirmMode === 'new'
        ? await api.createProjectTeam(projectId, { team_template: selectedTemplate, reason: 'P1 新建团队记录' })
        : await api.updateProjectTeam(projectId, {
          team_template: selectedTemplate,
          expected_locked_at: team?.team_template_locked_at ?? null,
          reason: 'P1 团队变更',
        });
      setTeam(res);
      setConfirmMode(null);
      setNotice(confirmMode === 'new'
        ? `已新建团队记录：${teamTemplateLabel(selectedTemplate)}（旧记录保留，不会重跑已完成角色）`
        : `已切换团队模板：${teamTemplateLabel(selectedTemplate)}（不会重跑已完成角色）`);
      await onChanged?.(res);
    } catch (e) {
      setError(`${confirmMode === 'new' ? '新建团队记录' : '切换团队模板'}失败：${e instanceof Error ? e.message : String(e)}`);
    } finally {
      setBusy('');
    }
  };

  const templateOptions = team?.template_options?.length
    ? team.template_options
    : [
      { key: 'light', label: '轻量', p1_only: false, active: (team?.team_template || 'light') === 'light' },
      { key: 'standard', label: '标准', p1_only: true, active: team?.team_template === 'standard' },
      { key: 'strict', label: '严格', p1_only: true, active: team?.team_template === 'strict' },
    ];
  const lockedAt = team?.team_template_locked_at ?? null;
  const roles = team?.roles || [];

  return (
    <div className="domain-drawer-backdrop domain-team-backdrop" role="presentation">
      <aside
        className="domain-drawer domain-team-drawer"
        role="dialog"
        aria-modal="true"
        aria-label="团队设置"
        ref={dialogRef}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="domain-drawer-head">
          <div>
            <h3>团队设置</h3>
            <p className="domain-muted">谁来开发、是否自审、几个 session、token 如何隔离；团队模板与领域包模板分开。</p>
          </div>
          <button type="button" className="btn link" onClick={onClose} aria-label="关闭团队设置">×</button>
        </div>
        {loading && <div className="domains-state">正在读取团队设置…</div>}
        {error && <div className="domains-state domains-state--error" role="alert">{error}</div>}
        {notice && <div className="domains-banner" role="status">{notice}</div>}
        {team && (
          <div className="domain-drawer-body">
            <section className="domain-detail-section">
              <h4>团队模板</h4>
              <div className="domain-team-templates" role="list" aria-label="团队模板（只读展示）">
                {templateOptions.map((opt) => {
                  const key = String(opt.key);
                  const active = key === (team.team_template || 'light');
                  return (
                    <div
                      key={key}
                      role="listitem"
                      className={`domain-team-template${active ? ' is-active' : ''}`}
                      aria-current={active ? 'true' : undefined}
                    >
                      <div className="domain-team-template-head">
                        <b>{teamTemplateLabel(key)}</b>
                        {active && <span className="badge domain-badge-ok">当前</span>}
                        {opt.p1_only && <span className="badge domain-release-available">P1</span>}
                      </div>
                      <p className="domain-muted">{TEAM_TEMPLATE_DESCRIPTIONS[key] || ''}</p>
                    </div>
                  );
                })}
              </div>
              <dl className="domain-kv domain-kv--compact">
                <dt>模板来源</dt><dd>{teamSourceLabel(team.team_template_source)}</dd>
                <dt>锁定时间</dt><dd>{lockedAt || '尚未锁定'}</dd>
                <dt>合规要求</dt><dd>{team.compliance_required ? '是' : '否'}</dd>
              </dl>
            </section>

            <section className="domain-detail-section">
              <h4>角色与 Agent</h4>
              <div className="domain-team-table-wrap">
                <table className="domain-team-roles">
                  <thead>
                    <tr>
                      <th>角色</th>
                      <th>承担 Agent</th>
                      <th>session</th>
                      <th>token</th>
                      <th>自审</th>
                      <th>最近 RoleRun</th>
                    </tr>
                  </thead>
                  <tbody>
                    {roles.map((role) => {
                      const last = role.last_role_run as Record<string, unknown> | null | undefined;
                      return (
                        <tr key={role.key}>
                          <td>
                            <b>{role.label}</b>{' '}
                            {role.merged && <span className="badge domain-release-available">合并</span>}
                          </td>
                          <td>{role.agent}</td>
                          <td><code>{role.session}</code></td>
                          <td>
                            {role.token_mask
                              ? <code title={role.token_id || undefined}>{role.token_mask}</code>
                              : <span className="domain-muted">项目级 / 无独立 token</span>}
                          </td>
                          <td>{role.self_review ? <span className="badge domain-badge-fix">自审</span> : '否'}</td>
                          <td>
                            {last
                              ? <span>{String(last.status || 'completed')} · {formatDate(String(last.recorded_at || ''))}</span>
                              : <span className="domain-muted">暂无</span>}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
              <p className="domain-muted">
                自审表示该角色在当前模板下由同一 Agent 承担质检 / 出题，不提供独立复核。
              </p>
            </section>

            <section className="domain-detail-section">
              <h4>隔离方式</h4>
              <dl className="domain-kv domain-kv--compact">
                <dt>Agent 数</dt><dd>{team.agent_count}</dd>
                <dt>session 数</dt><dd>{team.session_count}</dd>
                <dt>token 数</dt><dd>{team.token_count}</dd>
                <dt>token 粒度</dt><dd>{team.isolation?.token_granularity || '项目级'}</dd>
                <dt>工作区</dt><dd>{team.isolation?.workspace || '共享项目工作区'}</dd>
                <dt>并发</dt><dd>{team.isolation?.concurrency ?? team.agent_count}</dd>
              </dl>
              {team.tokens && team.tokens.length > 0 && (
                <ul className="domain-token-list">
                  {team.tokens.map((token) => (
                    <li key={token.token_id}>
                      <code>{token.masked}</code>
                      <span>{token.agent_id || token.actor || token.role_group || '—'}</span>
                      <span className="domain-muted">
                        {token.role_group ? `${token.role_group} · ` : ''}
                        {token.actor ? `actor ${token.actor} · ` : ''}
                        到期 {formatDate(token.expires_at)}
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </section>

            <section className="domain-detail-section">
              <h4>生效与切换</h4>
              <dl className="domain-kv domain-kv--compact">
                <dt>当前阶段</dt><dd>{lockedAt ? '已产生 RoleRun · 团队模板锁定' : '首个 RoleRun 前 · 可受控变更'}</dd>
                <dt>team_template_locked_at</dt><dd>{lockedAt || 'null'}</dd>
              </dl>
              {team.can_manage_p1 ? (
                <p className="domain-muted">
                  P1 已启用（ADMIN）：切换只影响后续 RoleRun，不重跑已完成角色；锁定后必须新建 team 记录。
                </p>
              ) : (
                <p className="domain-muted">
                  {team.can_manage_reason || '当前为 P0 只读；标准 / 严格属 P1，需显式开启 ONTOLOGY_ENABLE_TEAM_P1=1。'}
                </p>
              )}
              {lockedAt && (
                <p className="domain-warning-inline">
                  已锁定：{team.p1_locked_reason || '必须新建 team 记录，不迁移已完成 RoleRun。'}
                </p>
              )}
              {team.can_manage_p1 && (
                <div className="domains-actions">
                  {lockedAt ? (
                    <button type="button" className="btn secondary" onClick={openNew} disabled={busy !== ''}>
                      新建团队记录
                    </button>
                  ) : (
                    <button type="button" className="btn secondary" onClick={openChange} disabled={busy !== ''}>
                      发起团队变更
                    </button>
                  )}
                </div>
              )}
            </section>

            {confirmMode && (
              <section className="domain-detail-section domain-team-confirm" role="dialog" aria-label="确认团队变更">
                <h4>{confirmMode === 'new' ? '确认新建团队记录' : '确认切换团队模板'}</h4>
                <p>
                  {confirmMode === 'new'
                    ? '将新建一份 DeliveryTeam 记录并保留旧记录；不会重跑已完成角色，旧记录中的 RoleRun 不迁移。'
                    : `将把当前团队模板从「${teamTemplateLabel(team.team_template)}」切到所选模板；不会重跑已完成角色。`}
                </p>
                <p className="domain-warning-inline">
                  切换前请再次确认：此动作只影响后续角色协作，不重跑已完成角色；锁定后必须新建 team 记录。
                </p>
                <div className="domain-team-template-picks" role="radiogroup" aria-label="选择团队模板">
                  {templateOptions.map((opt) => {
                    const key = String(opt.key);
                    const picked = selectedTemplate === key;
                    return (
                      <button
                        key={key}
                        type="button"
                        role="radio"
                        aria-checked={picked}
                        className={`btn secondary${picked ? ' active' : ''}`}
                        onClick={() => setSelectedTemplate(key)}
                      >
                        {teamTemplateLabel(key)}{opt.p1_only ? '（P1）' : ''}
                      </button>
                    );
                  })}
                </div>
                <div className="domains-actions">
                  <button type="button" className="btn primary" disabled={busy !== ''} onClick={() => void submitChange()}>
                    {busy || '确认执行'}
                  </button>
                  <button type="button" className="btn secondary" disabled={busy !== ''} onClick={() => setConfirmMode(null)}>
                    取消
                  </button>
                </div>
              </section>
            )}
          </div>
        )}
      </aside>
    </div>
  );
}

// ============================================================ 导入本体

const WORKSPACE_CATEGORY_LABELS: Record<string, string> = {
  example: '示例',
  test: '测试',
  business: '业务',
};

function workspaceCategoryLabel(ws: OntologyWorkspaceSummary): string {
  return WORKSPACE_CATEGORY_LABELS[ws.source_category || 'business'] || ws.source_category || '业务';
}

function workspaceHash(ws: OntologyWorkspaceSummary): string {
  return String(ws.content_hash || ws.current_content_hash || ws.id);
}

function workspaceTime(ws: OntologyWorkspaceSummary): string {
  return String(ws.imported_at || ws.updated_at || '');
}

function ImportedTab({
  onOpenImport,
  onWorkspaceChanged,
  refreshKey,
}: {
  onOpenImport?: () => void;
  onWorkspaceChanged?: () => void | Promise<void>;
  refreshKey?: number;
}) {
  const [workspaces, setWorkspaces] = useState<OntologyWorkspaceSummary[]>([]);
  const [currentId, setCurrentId] = useState<string | null>(null);
  const [bundleExportTarget, setBundleExportTarget] = useState<OntologyWorkspaceSummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState('');
  const [message, setMessage] = useState('');
  const [search, setSearch] = useState('');
  const [categoryFilter, setCategoryFilter] = useState('');
  const [showAllGroups, setShowAllGroups] = useState(false);
  const [showTestResidues, setShowTestResidues] = useState(false);
  const [expandedGroups, setExpandedGroups] = useState<Record<string, boolean>>({});
  // #686：导入 OWL 创建项目时允许同时选择资料快照（可选）
  const [importTarget, setImportTarget] = useState<OntologyWorkspaceSummary | null>(null);
  // #723：行级删除目标工作区（确认弹窗复用 ClearImportedModal）
  const [deleteTarget, setDeleteTarget] = useState<OntologyWorkspaceSummary | null>(null);
  // #700：补齐取消 / Esc 主动关闭；遮罩不再点击关闭。
  const importDialogRef = useDialogA11y(() => { if (!importing) setImportTarget(null); }, Boolean(importTarget));
  const [importFiles, setImportFiles] = useState<File[]>([]);
  const [importError, setImportError] = useState('');
  const [importing, setImporting] = useState(false);

  const refresh = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const data = await api.listOntologyWorkspaces();
      setWorkspaces(data.workspaces || []);
      setCurrentId(data.current ?? null);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { void refresh(); }, [refresh]);
  useEffect(() => {
    if (refreshKey && refreshKey > 0) void refresh();
  }, [refreshKey, refresh]);

  const run = async (label: string, action: () => Promise<unknown>) => {
    setBusy(label);
    setMessage('');
    try {
      await action();
      setMessage(`${label}完成`);
      await refresh();
      await onWorkspaceChanged?.();
    } catch (e) {
      setMessage(`${label}失败：${e instanceof Error ? e.message : String(e)}`);
    } finally {
      setBusy('');
    }
  };

  const confirmFromImported = async () => {
    if (!importTarget) return;
    setImporting(true);
    setImportError('');
    try {
      const project = await api.fromImportedWorkspace(importTarget.id);
      for (const file of importFiles) {
        await api.uploadProjectMaterial(project.id, file, '');
      }
      setImportTarget(null);
      setImportFiles([]);
      navigate(routeHash('/domains/projects', { project: project.id }));
    } catch (e) {
      setImportError(e instanceof Error ? e.message : String(e));
    } finally {
      setImporting(false);
    }
  };

  const groups = useMemo(() => {
    const map = new Map<string, OntologyWorkspaceSummary[]>();
    for (const ws of workspaces) {
      const key = `${ws.display_name}::${workspaceHash(ws)}`;
      const list = map.get(key) || [];
      list.push(ws);
      map.set(key, list);
    }
    return Array.from(map.entries()).map(([key, items]) => {
      const sorted = [...items].sort((a, b) => workspaceTime(b).localeCompare(workspaceTime(a)));
      return {
        key,
        primary: sorted[0],
        duplicates: sorted.slice(1),
        category: sorted[0].source_category || 'business',
      };
    }).sort((a, b) => workspaceTime(b.primary).localeCompare(workspaceTime(a.primary)));
  }, [workspaces]);

  const searchedGroups = useMemo(() => {
    const needle = search.trim().toLowerCase();
    return groups.filter((group) => {
      const ws = group.primary;
      const haystack = `${ws.display_name} ${ws.original_filename || ''} ${ws.package_name || ''} ${ws.id}`.toLowerCase();
      if (needle && !haystack.includes(needle)) return false;
      if (categoryFilter && group.category !== categoryFilter) return false;
      return true;
    });
  }, [groups, search, categoryFilter]);

  const testResidueCount = searchedGroups.filter((group) => group.category === 'test').length;
  const filteredGroups = useMemo(() => {
    if (categoryFilter === 'test') return searchedGroups;
    if (categoryFilter) return searchedGroups;
    if (showTestResidues) return searchedGroups;
    return searchedGroups.filter((group) => group.category !== 'test');
  }, [searchedGroups, categoryFilter, showTestResidues]);
  const visibleGroups = showAllGroups ? filteredGroups : filteredGroups.slice(0, 5);

  const renderRow = (ws: OntologyWorkspaceSummary, duplicateOf?: OntologyWorkspaceSummary) => (
    <tr key={ws.id} data-workspace-id={ws.id}>
      <td>
        <div className="domain-name-cell">
          <b>
            {ws.display_name}
            <span className={`badge domain-source-tag is-${ws.source_category || 'business'}`}>
              {workspaceCategoryLabel(ws)}
            </span>
            {duplicateOf && <span className="badge">副本</span>}
          </b>
          <code>{ws.original_filename || ws.id}</code>
          {duplicateOf && (
            <span className="domain-muted domain-duplicate-note">同名同内容副本 · 主记录 {duplicateOf.id}</span>
          )}
        </div>
      </td>
      <td>
        <span className="badge">只读副本</span>
        {ws.source_deleted && <span className="badge domain-badge-fix" title="仅删源文件后工作区仍保留；重新导入同一份本体可恢复">源已删</span>}
      </td>
      <td>{formatDate(ws.imported_at)}</td>
      <td>{currentId === ws.id ? <span className="badge domain-badge-ok">当前</span> : '—'}</td>
      <td>{ws.cq_cases} 题 / {ws.runs} 次</td>
      <td className="domain-cell-actions">
        <div className="domains-actions domains-actions--compact">
          <button
            type="button"
            className="btn link"
            disabled={busy !== '' || currentId === ws.id || Boolean(ws.source_deleted)}
            title={ws.source_deleted ? '源文件已删除，重新导入同一份本体可恢复后再切换' : undefined}
            onClick={() => void run('切换导入本体', () => api.activateWorkspace(ws.id))}
          >
            查看 / 切换
          </button>
          <details className="domain-row-more">
            <summary>更多</summary>
            <div className="domain-row-more-menu">
              {!ws.source_deleted && <a className="btn link" href={api.workspaceSourceUrl(ws.id)} download>导出源文件</a>}
              <button
                type="button"
                className="btn link"
                disabled={busy !== '' || Boolean(ws.source_deleted)}
                title={ws.source_deleted ? '源文件已删除，无法导出完整迁移包' : undefined}
                onClick={() => setBundleExportTarget(ws)}
              >
                导出完整迁移包
              </button>
              <span className="domain-muted domain-row-more-note">
                导出源文件只给本体；导出完整迁移包连 CQ、训练记录一起带走。导入的本体没有资料区，需要连资料迁移请先转为领域包项目
              </span>
              <button
                type="button"
                className="btn link"
                disabled={busy !== ''}
                onClick={() => {
                  setImportTarget(ws);
                  setImportFiles([]);
                  setImportError('');
                }}
              >
                以此为起点创建领域包项目
              </button>
              <button
                type="button"
                className="btn link domain-danger-link"
                disabled={busy !== ''}
                onClick={() => setDeleteTarget({ ...ws, current: currentId === ws.id })}
              >
                删除
              </button>
            </div>
          </details>
        </div>
      </td>
    </tr>
  );

  return (
    <div className="domains-tab domains-imported">
      <div className="domains-tab-toolbar">
        <div>
          <b>导入本体</b>
        </div>
        <div className="domains-actions">
          <button type="button" className="btn secondary" onClick={() => void refresh()} disabled={loading}>刷新</button>
          {onOpenImport && <button type="button" className="btn primary" onClick={onOpenImport}>导入 OWL</button>}
        </div>
      </div>
      <div className="domains-filters domains-imported-filters">
        <label className="field domains-search">
          <span className="sr-only">搜索导入本体</span>
          <input
            type="search"
            placeholder="搜索名称 / 文件名"
            value={search}
            onChange={(e) => { setSearch(e.target.value); setShowAllGroups(false); }}
            aria-label="搜索导入本体"
          />
        </label>
        <label className="field">
          <span>来源</span>
          <select
            value={categoryFilter}
            onChange={(e) => { setCategoryFilter(e.target.value); setShowAllGroups(false); }}
            aria-label="来源筛选"
          >
            <option value="">全部来源</option>
            <option value="example">示例</option>
            <option value="test">测试</option>
            <option value="business">业务</option>
          </select>
        </label>
        {testResidueCount > 0 && !categoryFilter && (
          <button
            type="button"
            className="btn link"
            aria-expanded={showTestResidues}
            onClick={() => setShowTestResidues((value) => !value)}
          >
            {showTestResidues ? '收起测试残留' : `测试残留 ${testResidueCount} 条（默认折叠）`}
          </button>
        )}
      </div>
      {message && <div className="domains-banner" role="status">{message}</div>}
      {error && <div className="domains-state domains-state--error" role="alert">读取导入本体失败：{error}<button type="button" className="btn link" onClick={() => void refresh()}>重试</button></div>}
      {loading && workspaces.length === 0 && <div className="domains-state">正在读取导入本体…</div>}
      {!loading && !error && workspaces.length === 0 && (
        <div className="domains-state domains-empty">还没有导入本体。可从页头「导入」上传 OWL，或点右上角「导入 OWL」。</div>
      )}
      {workspaces.length > 0 && filteredGroups.length === 0 && (
        <div className="domains-state domains-empty">没有符合筛选条件的导入本体。</div>
      )}
      {workspaces.length > 0 && filteredGroups.length > 0 && (
        <>
          <div className="domains-table-wrap">
            <table className="domains-table">
              <thead>
                <tr>
                  <th>名称 / 原始文件名</th>
                  <th>只读标识</th>
                  <th>导入时间</th>
                  <th>当前</th>
                  <th>CQ 题数 / 跑分次数</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                {visibleGroups.map((group) => {
                  const expanded = Boolean(expandedGroups[group.key]);
                  return (
                    <Fragment key={group.key}>
                      <tr key={group.primary.id} data-workspace-id={group.primary.id} data-primary="true">
                        <td>
                          <div className="domain-name-cell">
                            <b>
                              {group.primary.display_name}
                              <span className={`badge domain-source-tag is-${group.category}`}>
                                {WORKSPACE_CATEGORY_LABELS[group.category] || group.category}
                              </span>
                            </b>
                            <code>{group.primary.original_filename || group.primary.id}</code>
                            {group.duplicates.length > 0 && (
                              <button
                                type="button"
                                className="btn link domain-duplicate-toggle"
                                aria-expanded={expanded}
                                onClick={() => setExpandedGroups((prev) => ({ ...prev, [group.key]: !expanded }))}
                              >
                                {expanded ? '收起副本' : `另有 ${group.duplicates.length} 个副本`}
                              </button>
                            )}
                          </div>
                        </td>
                        <td>
                          <span className="badge">只读副本</span>
                          {group.primary.source_deleted && <span className="badge domain-badge-fix" title="仅删源文件后工作区仍保留；重新导入同一份本体可恢复">源已删</span>}
                        </td>
                        <td>{formatDate(group.primary.imported_at)}</td>
                        <td>{currentId === group.primary.id ? <span className="badge domain-badge-ok">当前</span> : '—'}</td>
                        <td>{group.primary.cq_cases} 题 / {group.primary.runs} 次</td>
                        <td className="domain-cell-actions">
                          <div className="domains-actions domains-actions--compact">
                            <button
                              type="button"
                              className="btn link"
                              disabled={busy !== '' || currentId === group.primary.id || Boolean(group.primary.source_deleted)}
                              title={group.primary.source_deleted ? '源文件已删除，重新导入同一份本体可恢复后再切换' : undefined}
                              onClick={() => void run('切换导入本体', () => api.activateWorkspace(group.primary.id))}
                            >
                              查看 / 切换
                            </button>
                            <details className="domain-row-more">
                              <summary>更多</summary>
                              <div className="domain-row-more-menu">
                                {!group.primary.source_deleted && (
                                  <a className="btn link" href={api.workspaceSourceUrl(group.primary.id)} download>导出源文件</a>
                                )}
                                <button
                                  type="button"
                                  className="btn link"
                                  disabled={busy !== '' || Boolean(group.primary.source_deleted)}
                                  title={group.primary.source_deleted ? '源文件已删除，无法导出完整迁移包' : undefined}
                                  onClick={() => setBundleExportTarget(group.primary)}
                                >
                                  导出完整迁移包
                                </button>
                                <span className="domain-muted domain-row-more-note">
                                  导出源文件只给本体；导出完整迁移包连 CQ、训练记录一起带走。导入的本体没有资料区，需要连资料迁移请先转为领域包项目
                                </span>
                                <button
                                  type="button"
                                  className="btn link"
                                  disabled={busy !== ''}
                                  onClick={() => {
                                    setImportTarget(group.primary);
                                    setImportFiles([]);
                                    setImportError('');
                                  }}
                                >
                                  以此为起点创建领域包项目
                                </button>
                                <button
                                  type="button"
                                  className="btn link domain-danger-link"
                                  disabled={busy !== ''}
                                  onClick={() => setDeleteTarget({ ...group.primary, current: currentId === group.primary.id })}
                                >
                                  删除
                                </button>
                              </div>
                            </details>
                          </div>
                        </td>
                      </tr>
                      {expanded && group.duplicates.map((ws) => renderRow(ws, group.primary))}
                    </Fragment>
                  );
                })}
              </tbody>
            </table>
          </div>
          {filteredGroups.length > 5 && (
            <div className="domains-actions domains-imported-more">
              <button
                type="button"
                className="btn link"
                aria-expanded={showAllGroups}
                onClick={() => setShowAllGroups((value) => !value)}
              >
                {showAllGroups ? '收起' : `展开全部（${filteredGroups.length} 条）`}
              </button>
              <span className="domain-muted">默认显示最近 5 条</span>
            </div>
          )}
        </>
      )}
      {importTarget && (
        <div className="modal-backdrop" role="presentation">
          <div
            className="modal domain-create-modal"
            role="dialog"
            aria-modal="true"
            aria-label="从导入本体创建领域包项目"
            tabIndex={-1}
            ref={importDialogRef}
            onClick={(e) => e.stopPropagation()}
          >
            <h3>从导入本体创建领域包项目</h3>
            <p className="domain-muted">
              将复制 <code>{importTarget.original_filename || importTarget.display_name}</code> 为项目的
              <code> input/seed.owl</code>；可同时选择资料快照（可选，上传到项目 <code>input/materials/</code>）。
            </p>
            {importError && <div className="domain-install-error" role="alert">{importError}</div>}
            <label className="field">
              <span>资料快照文件（可选，可多选）</span>
              <input
                type="file"
                multiple
                accept=".txt,.md,.sql,.json,.docx,.html,.xlsx,.csv,.pdf"
                onChange={(e) => setImportFiles(Array.from(e.target.files || []))}
              />
            </label>
            {importFiles.length > 0 && (
              <p className="domain-muted">将同时上传 {importFiles.length} 份资料：{importFiles.map((f) => f.name).join('、')}</p>
            )}
            <div className="modal-actions">
              <button type="button" className="btn primary" onClick={() => void confirmFromImported()} disabled={importing}>
                {importing ? '创建中…' : '创建项目'}
              </button>
              <button type="button" className="btn secondary" onClick={() => setImportTarget(null)} disabled={importing}>取消</button>
            </div>
          </div>
        </div>
      )}
      {deleteTarget && (
        <ClearImportedModal
          workspace={deleteTarget}
          onClose={() => setDeleteTarget(null)}
          onResult={(msg) => setMessage(msg)}
          onSynced={async () => {
            await refresh();
            await onWorkspaceChanged?.();
          }}
        />
      )}
      {bundleExportTarget && (
        <BundleExportModal
          kind="imported-workspace-bundle"
          name={bundleExportTarget.id}
          displayName={bundleExportTarget.display_name}
          onClose={() => setBundleExportTarget(null)}
        />
      )}
    </div>
  );
}

// ============================================================ 开发规范（#695）

function DevelopmentSpecPanel() {
  const [contract, setContract] = useState<AuthoringContract | null>(null);
  const [templates, setTemplates] = useState<Record<string, string>>({});
  const [compat, setCompat] = useState<AuthoringCompat | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [copied, onCopy] = useCopy('内容');

  const refresh = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const [c, t, m] = await Promise.all([
        api.authoringContract(),
        api.authoringTemplates(),
        api.authoringCompat(),
      ]);
      setContract(c);
      setTemplates(t._minimal?.files || {});
      setCompat(m);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { void refresh(); }, [refresh]);

  return (
    <div className="domain-spec-panel">
      <div className="domains-tab-toolbar">
        <div>
          <b>领域包开发规范</b>
          <p className="domain-muted">开发交给外部智能体，你在项目页提交它产出的 zip。</p>
          <p className="domain-muted">
            这页给你通用契约：通用开发提示、最小模板、契约要求。它们不绑定项目，也不含凭证。
          </p>
          <p className="domain-muted">
            要交给某个项目的智能体：新建项目 → 填项目目标与资料 → 在「交接」阶段生成任务包；任务包内已包含同一份契约、项目目标与资料清单。
          </p>
        </div>
        <div className="domains-actions">
          <button type="button" className="btn secondary" onClick={() => void refresh()} disabled={loading}>刷新</button>
        </div>
      </div>
      {copied && <div className="domains-banner" role="status">{copied}</div>}
      {error && <div className="domains-state domains-state--error" role="alert">读取开发规范失败：{error}<button type="button" className="btn link" onClick={() => void refresh()}>重试</button></div>}
      {loading && !contract && <div className="domains-state">正在读取契约矩阵…</div>}
      {contract && (
        <>
          <section className="domain-detail-section">
            <h4>开发提示与契约</h4>
            <p className="domain-muted">
              提交后先做一次自动检查：结构是否符合契约、能不能被系统安装。有问题会列出需修复项。
            </p>
            <p className="domain-muted">必须有：包内本体文件与说明文件（guide.json），并在包入口导出领域标识、一句话说明、两个文件路径和一个适配工厂。</p>
            <p className="domain-muted">禁止：引用宿主内部模块；文件路径越出包根或指向符号链接；同一能力重复注册或只声明不实现；zip 含绝对路径或 ..。</p>
            <div className="domains-actions">
              <button type="button" className="btn primary" onClick={() => onCopy(String(contract.dev_prompt || ''))}>复制通用契约提示</button>
              <button type="button" className="btn secondary" onClick={() => onCopy(JSON.stringify(contract, null, 2))}>复制契约 JSON</button>
              <a className="btn secondary" href={api.authoringTemplateDownloadUrl('_minimal')} download="_minimal.zip">下载 _minimal 模板</a>
            </div>
            <details className="domain-dev-prompt-fold">
              <summary>展开通用契约提示（通用契约，不绑定项目，不用逐字读）</summary>
              <pre className="domain-code">{String(contract.dev_prompt || '')}</pre>
              {contract.validation_scope && (
                <p className="domain-muted">{String(contract.validation_scope)}</p>
              )}
            </details>
            <details>
              <summary>完整契约 JSON</summary>
              <pre className="domain-code">{JSON.stringify(contract, null, 2)}</pre>
            </details>
          </section>
          <section className="domain-detail-section">
            <h4>模板 <code>_minimal</code></h4>
            <p className="domain-muted">最小可安装包（{Object.keys(templates).length} 个文件）：{Object.keys(templates).join(' / ')}</p>
            {Object.keys(templates).length === 0 ? (
              <p className="domain-muted">模板内容为空。</p>
            ) : (
              <details>
                <summary>查看模板文件内容</summary>
                {Object.entries(templates).map(([file, content]) => (
                  <div key={file} className="domain-template-file">
                    <b>{file}</b>
                    <pre className="domain-code">{content}</pre>
                  </div>
                ))}
              </details>
            )}
          </section>
          {compat && (
            <section className="domain-detail-section">
              <h4>最小兼容矩阵</h4>
              <details>
                <summary>展开兼容矩阵（研发参考）</summary>
                <p className="domain-muted">
                  PLUGIN_API {compat.plugin_api || '2'} · guide { (compat.guide_versions || ['1']).join(' / ') } · Python {compat.python || '>=3.10'}
                </p>
                <div className="domains-table-wrap">
                  <table className="domains-table domains-compat-table">
                    <thead>
                      <tr><th>组件</th><th>支持</th><th>必需</th><th>说明</th></tr>
                    </thead>
                    <tbody>
                      {compat.matrix.map((row) => (
                        <tr key={row.component}>
                          <td><b>{row.component}</b></td>
                          <td>{row.supported || '—'}</td>
                          <td>{row.required || '—'}</td>
                          <td>{row.notes || '—'}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </details>
            </section>
          )}
        </>
      )}
    </div>
  );
}

function DevelopmentSpecModal({ onClose }: { onClose: () => void }) {
  const dialogRef = useDialogA11y(onClose);
  return (
    <div className="modal-backdrop domain-spec-backdrop" role="presentation">
      <div
        className="modal domain-spec-modal"
        role="dialog"
        aria-modal="true"
        aria-label="领域包开发规范"
        tabIndex={-1}
        ref={dialogRef}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="modal-header">
          <h3>领域包开发规范</h3>
          <button type="button" className="btn link" onClick={onClose} aria-label="关闭开发规范">×</button>
        </div>
        <DevelopmentSpecPanel />
      </div>
    </div>
  );
}

// ============================================================ 安装记录 / 审计

// #756 / #758：持续增长的审计表默认服务端分页，每页 20 条，翻页只发一次请求。
const AUDIT_PAGE_SIZE = 20;

function AuditTab({ refreshKey }: { refreshKey: number }) {
  const [entries, setEntries] = useState<DomainAuditEntry[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(0);
  const [packageDraft, setPackageDraft] = useState('');
  const [packageFilter, setPackageFilter] = useState('');
  const [reloadTick, setReloadTick] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const offset = page * AUDIT_PAGE_SIZE;

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError('');
    api.globalAudit({ limit: AUDIT_PAGE_SIZE, offset, package: packageFilter })
      .then((res) => {
        if (cancelled) return;
        const nextTotal = typeof res.total === 'number' ? res.total : (res.entries || []).length;
        // #756：过滤 / 删除后当前页越界时回到最后一页，不展示空页也不越界翻页。
        if (nextTotal > 0 && offset >= nextTotal) {
          setPage(Math.max(0, Math.ceil(nextTotal / AUDIT_PAGE_SIZE) - 1));
          return;
        }
        if (nextTotal === 0 && page !== 0) {
          setPage(0);
          return;
        }
        setEntries(res.entries || []);
        setTotal(nextTotal);
        setLoading(false);
      })
      .catch((e) => {
        if (cancelled) return;
        setEntries([]);
        setTotal(0);
        setError(e instanceof ApiError ? e.message : e instanceof Error ? e.message : String(e));
        setLoading(false);
      });
    return () => { cancelled = true; };
  }, [offset, page, packageFilter, refreshKey, reloadTick]);

  const applyFilter = (event: FormEvent) => {
    event.preventDefault();
    setPage(0);
    setPackageFilter(packageDraft.trim());
    setReloadTick((value) => value + 1);
  };
  const totalPages = Math.max(1, Math.ceil(total / AUDIT_PAGE_SIZE));

  return (
    <div className="domains-tab domains-audit">
      <div className="domains-tab-toolbar">
        <div>
          <b>安装记录 / 审计</b>
        </div>
        <div className="domains-actions">
          <form className="domains-filters domains-audit-filter" onSubmit={applyFilter}>
            <label className="field">
              <span>包名</span>
              <input
                type="search"
                placeholder="全部领域包"
                value={packageDraft}
                onChange={(e) => setPackageDraft(e.target.value)}
                aria-label="按包名筛选审计"
              />
            </label>
            <button type="submit" className="btn secondary">筛选</button>
          </form>
          <button
            type="button"
            className="btn secondary"
            onClick={() => setReloadTick((value) => value + 1)}
            disabled={loading}
          >
            刷新
          </button>
        </div>
      </div>
      {error && (
        <div className="domains-state domains-state--error" role="alert">
          读取审计失败：{error}
          <button type="button" className="btn link" onClick={() => setReloadTick((value) => value + 1)}>重试</button>
        </div>
      )}
      {loading && entries.length === 0 && !error && <div className="domains-state">正在读取审计记录…</div>}
      {!loading && !error && total === 0 && (
        <div className="domains-state domains-empty">暂无记录</div>
      )}
      {!error && entries.length > 0 && (
        <div className="domains-table-wrap">
          <table className="domains-table domains-audit-table">
            <thead>
              <tr>
                <th className="audit-col-time">时间</th>
                <th className="audit-col-action">动作</th>
                <th>包</th>
                <th className="audit-col-version">版本</th>
                <th>操作者</th>
                <th>checksum</th>
                <th className="audit-col-backup">备份</th>
                <th className="audit-col-result">结果</th>
                <th>失败原因</th>
              </tr>
            </thead>
            <tbody>
              {entries.map((entry, index) => {
                const operator = entry.installed_by || entry.actor || '';
                const checksum = entry.checksum ? String(entry.checksum) : '';
                return (
                  <tr key={entry.id || `${entry.timestamp}-${index}`}>
                    <td className="audit-cell-nowrap">{formatDate(entry.timestamp)}</td>
                    <td className="audit-cell-nowrap">{actionLabel(entry.action)}</td>
                    <td className="audit-cell-ellipsis-cell">
                      <span className="audit-cell-ellipsis" title={entry.package || undefined}>{entry.package || '—'}</span>
                    </td>
                    <td className="audit-cell-nowrap">{entry.version || '—'}</td>
                    <td className="audit-cell-ellipsis-cell">
                      <span className="audit-cell-ellipsis" title={operator || undefined}>{operator || '—'}</span>
                    </td>
                    <td className="audit-cell-nowrap">
                      {checksum ? <code title={checksum}>{checksum.slice(0, 12)}…</code> : '—'}
                    </td>
                    <td className="audit-cell-nowrap">{entry.backup_id || '—'}</td>
                    <td className="audit-cell-nowrap">
                      <span className={`badge ${entry.result === 'failed' || entry.result === 'denied' ? 'domain-badge-fix' : 'domain-badge-ok'}`}>
                        {entry.result || 'ok'}
                      </span>
                    </td>
                    <td className="domain-error-text audit-cell-error">{entry.error || '—'}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      {!error && total > 0 && (
        <div className="domains-pager" role="navigation" aria-label="审计分页">
          <span className="domains-pager-total">共 {total} 条</span>
          <button
            type="button"
            className="btn secondary"
            onClick={() => setPage((value) => Math.max(0, value - 1))}
            disabled={page <= 0 || loading}
          >
            上一页
          </button>
          <span className="domains-pager-current">第 {page + 1} / {totalPages} 页</span>
          <button
            type="button"
            className="btn secondary"
            onClick={() => setPage((value) => value + 1)}
            disabled={offset + AUDIT_PAGE_SIZE >= total || loading}
          >
            下一页
          </button>
          <span className="domains-pager-size">每页 {AUDIT_PAGE_SIZE} 条</span>
        </div>
      )}
    </div>
  );
}

// ============================================================ 页面壳

export default function DomainsPage({
  active,
  domainName,
  projectId,
  initialDevSpecOpen,
  initialNewProject,
  onWorkspaceChanged,
  onOpenImport,
}: Props) {
  const [installOpen, setInstallOpen] = useState(false);
  const [importBundleOpen, setImportBundleOpen] = useState(false);
  const [specOpen, setSpecOpen] = useState(Boolean(initialDevSpecOpen));
  const [refreshKey, setRefreshKey] = useState(0);
  const activeTab = DOMAINS_TABS.some((tab) => tab.key === active) ? active : 'domains-installed';
  const authMode = useAuthMode(activeTab !== 'domains-audit');
  const canAdmin = authMode === 'local';

  return (
    <>
      <PageHeader
        title="领域包"
        domainName={domainName}
        subtitle="已安装 / 开发中 / 导入本体 / 安装记录"
        actions={
          <div className="domains-header-actions">
            <button type="button" className="btn secondary" aria-label="开发规范" onClick={() => setSpecOpen(true)}>开发规范</button>
            {canAdmin && (
              <button
                type="button"
                className="btn secondary"
                onClick={() => setImportBundleOpen(true)}
              >
                导入完整迁移包
              </button>
            )}
            <button type="button" className="btn primary" onClick={() => setInstallOpen(true)}>安装领域包</button>
          </div>
        }
      />
      <ViewTabs
        className="domains-tabs"
        idPrefix="domains-view"
        ariaLabel="领域包视图切换"
        active={activeTab}
        items={DOMAINS_TABS}
      />
      <div className="domains-page" id="domains-view-panel" role="tabpanel">
        {activeTab === 'domains-installed' && (
          <InstalledTab
            refreshKey={refreshKey}
            onWorkspaceChanged={onWorkspaceChanged}
            onOpenInstall={() => setInstallOpen(true)}
            onOpenImport={onOpenImport ?? (() => navigate('/domains/imported'))}
          />
        )}
        {activeTab === 'domains-projects' && (
          <ProjectsTab
            initialProjectId={projectId}
            initialNewProject={initialNewProject}
            onOpenInstall={() => setInstallOpen(true)}
            onOpenImport={onOpenImport}
            onWorkspaceChanged={onWorkspaceChanged}
          />
        )}
        {activeTab === 'domains-imported' && (
          <ImportedTab
            refreshKey={refreshKey}
            onOpenImport={onOpenImport}
            onWorkspaceChanged={onWorkspaceChanged}
          />
        )}
        {activeTab === 'domains-audit' && <AuditTab refreshKey={refreshKey} />}
      </div>
      {installOpen && (
        <DomainInstallModal
          onClose={() => setInstallOpen(false)}
          onInstalled={async () => {
            setRefreshKey((value) => value + 1);
            await onWorkspaceChanged?.();
          }}
        />
      )}
      {specOpen && <DevelopmentSpecModal onClose={() => setSpecOpen(false)} />}
      {importBundleOpen && (
        <BundleImportModal
          onClose={() => setImportBundleOpen(false)}
          onImported={async () => {
            setRefreshKey((value) => value + 1);
            await onWorkspaceChanged?.();
          }}
        />
      )}
    </>
  );
}
