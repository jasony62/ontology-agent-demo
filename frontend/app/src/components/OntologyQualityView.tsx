import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { api, ApiError } from '../api/client';
import type {
  ConsistencyResult,
  CqCoverageResponse,
  DomainGuide,
  GuideRulesFile,
  OntologySaveAuditEntry,
} from '../api/client';
import PageHeader from './PageHeader';
import AsyncSection from './AsyncSection';
import ValueOrUnknown from './ValueOrUnknown';
import OverflowMenu from './OverflowMenu';
import TripleAccountingLine from './TripleAccountingLine';
import { RuleFileItem, ruleSlug } from './DomainGuidePage';
import { useDialogA11y } from '../lib/useDialogA11y';
import { formatLocalTime } from '../lib/time';
import { formatTime } from '../lib/format';
import { routeHash, type Breadcrumb } from '../lib/routes';
import { tripleAccounting } from '../lib/accounting';

interface Props {
  guide: DomainGuide | null;
  guideLoading?: boolean;
  guideError?: string | null;
  onRetryGuide?: () => void;
  domainName?: string;
  breadcrumbs?: Breadcrumb[];
  onFillSparql?: (query: string) => void;
  onOpenProof?: (subject?: string) => void;
  /** 嵌在「本体」对象壳（共享 PageHeader + ViewTabs）中时省略本视图页头，动作收成工具行。 */
  embedded?: boolean;
}

type IssueGroupKey = 'uncovered' | 'gate' | 'isolated' | 'unanchored';

interface IssueRow {
  type: string;
  group: IssueGroupKey;
  subject: string;
  summary: string;
  action: string;
  href: string;
}

/** #641 P1-9：问题清单按四类分组，组内保留原始类型与动作。 */
const ISSUE_GROUPS: Array<{ key: IssueGroupKey; label: string }> = [
  { key: 'uncovered', label: '未覆盖' },
  { key: 'gate', label: '闸门失败' },
  { key: 'isolated', label: '孤立个体' },
  { key: 'unanchored', label: '未锚定' },
];

/** P1-1：底部展开说明里的分组简称（未锚定在问题行类型里叫「CQ 锚点未对上」）。 */
const ISSUE_GROUP_BREAKDOWN: Record<IssueGroupKey, string> = {
  uncovered: '未覆盖',
  gate: '闸门失败',
  isolated: '孤立个体',
  unanchored: '锚点未对上',
};

const IGNORED_ISSUES_KEY = 'oa.quality.ignored.v1';

interface IgnoredIssue {
  reason: string;
  at: string;
}

function issueKey(issue: IssueRow, index: number): string {
  return `${issue.group}|${issue.type}|${issue.subject}|${index}`;
}

function loadIgnoredIssues(): Record<string, IgnoredIssue> {
  try {
    const raw = window.localStorage.getItem(IGNORED_ISSUES_KEY);
    if (!raw) return {};
    const parsed = JSON.parse(raw);
    return parsed && typeof parsed === 'object' ? parsed as Record<string, IgnoredIssue> : {};
  } catch {
    return {};
  }
}

function recordSummary(value: unknown): string {
  if (typeof value === 'string') return value;
  if (value && typeof value === 'object') {
    const obj = value as Record<string, unknown>;
    for (const key of ['message', 'reason', 'detail', 'summary', 'description']) {
      if (typeof obj[key] === 'string' && obj[key]) return obj[key] as string;
    }
    try {
      return JSON.stringify(value);
    } catch {
      return String(value);
    }
  }
  return String(value ?? '—');
}

function formatDownload(filename: string, content: string, type: string) {
  const blob = new Blob([content], { type });
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = filename;
  link.style.display = 'none';
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export default function OntologyQualityView({
  guide,
  guideLoading = false,
  guideError = null,
  onRetryGuide,
  domainName,
  breadcrumbs,
  onFillSparql,
  embedded = false,
}: Props) {
  const [consistency, setConsistency] = useState<ConsistencyResult | null>(null);
  const [consistencyLoading, setConsistencyLoading] = useState(true);
  const [consistencyError, setConsistencyError] = useState<string | null>(null);
  const [consistencyUnsupported, setConsistencyUnsupported] = useState(false);

  const [audit, setAudit] = useState<OntologySaveAuditEntry[] | null>(null);
  const [auditLoading, setAuditLoading] = useState(true);
  const [auditError, setAuditError] = useState<string | null>(null);

  const [coverage, setCoverage] = useState<CqCoverageResponse | null>(null);
  const [coverageLoading, setCoverageLoading] = useState(true);
  const [coverageError, setCoverageError] = useState<string | null>(null);

  const [criteriaOpen, setCriteriaOpen] = useState(false);
  const criteriaRef = useDialogA11y(() => setCriteriaOpen(false), criteriaOpen);
  const rulesRef = useRef<HTMLDivElement | null>(null);
  // #641 P1-9：运行结果只在真实跑过一次检查后出现；问题忽略原因持久化在本机。
  const [runBusy, setRunBusy] = useState(false);
  const [runResult, setRunResult] = useState<{ ok: boolean; ranAt: string; elapsedMs: number } | null>(null);
  const [issueSearch, setIssueSearch] = useState('');
  const [issueShowAll, setIssueShowAll] = useState(false);
  const [collapsedGroups, setCollapsedGroups] = useState<Record<string, boolean>>({});
  const [bulkConfirmOpen, setBulkConfirmOpen] = useState(false);
  const bulkDialogRef = useDialogA11y(() => setBulkConfirmOpen(false), bulkConfirmOpen);
  const [ignoredIssues, setIgnoredIssues] = useState<Record<string, IgnoredIssue>>(() => loadIgnoredIssues());
  const [ignoringKey, setIgnoringKey] = useState<string | null>(null);
  const [ignoreReason, setIgnoreReason] = useState('');
  const [bulkBusy, setBulkBusy] = useState(false);
  const [qualityNotice, setQualityNotice] = useState<string | null>(null);
  const [qualityError, setQualityError] = useState<string | null>(null);

  const loadConsistency = useCallback(async () => {
    setConsistencyLoading(true);
    setConsistencyError(null);
    setConsistencyUnsupported(false);
    try {
      setConsistency(await api.consistency());
    } catch (err) {
      setConsistency(null);
      if (err instanceof ApiError && (err.status === 400 || err.status === 501)) {
        // 领域未声明 / 未注册 consistency：如实说明未提供，不显示 0 冲突。
        setConsistencyUnsupported(true);
      } else if (err instanceof Error && /未提供|未声明|not.*support|501|400/i.test(err.message)) {
        setConsistencyUnsupported(true);
      } else {
        setConsistencyError(`一致性检查失败：${err instanceof Error ? err.message : String(err)}`);
      }
    } finally {
      setConsistencyLoading(false);
    }
  }, []);

  const loadAudit = useCallback(async () => {
    setAuditLoading(true);
    setAuditError(null);
    try {
      const res = await api.ontologyAudit({ limit: 20 });
      setAudit(res.entries ?? []);
    } catch (err) {
      setAudit(null);
      setAuditError(`无法读取最近审计：${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setAuditLoading(false);
    }
  }, []);

  const loadCoverage = useCallback(async () => {
    setCoverageLoading(true);
    setCoverageError(null);
    try {
      setCoverage(await api.cqCoverage());
    } catch (err) {
      setCoverage(null);
      setCoverageError(`无法读取 CQ 覆盖度：${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setCoverageLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadConsistency();
    void loadAudit();
    void loadCoverage();
  }, [loadConsistency, loadAudit, loadCoverage]);

  const persistIgnored = (next: Record<string, IgnoredIssue>) => {
    setIgnoredIssues(next);
    try {
      window.localStorage.setItem(IGNORED_ISSUES_KEY, JSON.stringify(next));
    } catch {
      /* localStorage 不可用时仅保留本次会话状态 */
    }
  };

  const runChecks = async () => {
    setRunBusy(true);
    setQualityError(null);
    const startedAt = Date.now();
    let ok = true;
    let conflictCount = 0;
    let uncoveredCount = 0;
    let isolatedCount = 0;
    try {
      const [consResult, covResult] = await Promise.allSettled([
        api.consistency(),
        api.cqCoverage(),
      ]);
      if (consResult.status === 'fulfilled') {
        setConsistency(consResult.value);
        setConsistencyUnsupported(false);
        conflictCount = Array.isArray(consResult.value.conflicts) ? consResult.value.conflicts.length : 0;
        if (consResult.value.consistent === false || conflictCount > 0) ok = false;
      } else {
        const err = consResult.reason;
        if (err instanceof ApiError && (err.status === 400 || err.status === 501)) {
          setConsistencyUnsupported(true);
        } else if (err instanceof Error && /未提供|未声明|not.*support|501|400/i.test(err.message)) {
          setConsistencyUnsupported(true);
        } else {
          ok = false;
          setConsistencyError(`一致性检查失败：${err instanceof Error ? err.message : String(err)}`);
        }
      }
      if (covResult.status === 'fulfilled') {
        setCoverage(covResult.value);
        uncoveredCount = covResult.value.summary?.uncovered ?? 0;
        const unmatched = covResult.value.summary?.unmatched_anchors ?? 0;
        const locateErrors = covResult.value.summary?.locate_errors ?? 0;
        if (uncoveredCount > 0 || unmatched > 0 || locateErrors > 0) ok = false;
      } else {
        ok = false;
        setCoverageError(`无法读取 CQ 覆盖度：${covResult.reason instanceof Error ? covResult.reason.message : String(covResult.reason)}`);
      }
      isolatedCount = guide?.runtime.isolated_individuals?.count ?? 0;
      if (isolatedCount > 0) ok = false;
      setRunResult({ ok, ranAt: new Date().toISOString(), elapsedMs: Date.now() - startedAt });
    } finally {
      setRunBusy(false);
    }
  };

  const bulkGenerateCq = async () => {
    setBulkBusy(true);
    setQualityError(null);
    setQualityNotice(null);
    try {
      await api.cqRequestCases({ note: '质量页问题清单：请根据未覆盖与未锚定项批量生成 CQ 题目' });
      setQualityNotice('已请求智能体批量生成 CQ 题目；结果会出现在「CQ › 题目」。');
    } catch (err) {
      setQualityError(`批量生成 CQ 题目失败：${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setBulkBusy(false);
    }
  };

  const ignoreIssue = (key: string) => {
    const reason = ignoreReason.trim();
    if (!reason) return;
    persistIgnored({ ...ignoredIssues, [key]: { reason, at: new Date().toISOString() } });
    setIgnoringKey(null);
    setIgnoreReason('');
  };

  const restoreIssue = (key: string) => {
    const next = { ...ignoredIssues };
    delete next[key];
    persistIgnored(next);
  };

  // #654 B-4：问题清单的数据源出错时只呈现错误态 + 重试，不把「检查失败」说成「没有问题」。
  const issueErrors: Array<{ key: string; message: string; onRetry: () => void }> = [];
  if (consistencyError) {
    issueErrors.push({ key: 'consistency', message: consistencyError, onRetry: () => void loadConsistency() });
  }
  if (coverageError) {
    issueErrors.push({ key: 'coverage', message: coverageError, onRetry: () => void loadCoverage() });
  }
  if (qualityError) {
    issueErrors.push({ key: 'quality', message: qualityError, onRetry: () => void bulkGenerateCq() });
  }

  const rules = guide?.runtime.rules ?? null;
  const ruleFiles = rules?.files ?? [];
  const gates = guide?.runtime.gates;
  const policy = guide?.runtime.policy;
  const counts = guide?.runtime.counts;
  const isolated = guide?.runtime.isolated_individuals;
  const displayName = domainName || guide?.display_name || guide?.domain || '—';

  const queryParams = useMemo(() => {
    try {
      const hash = window.location.hash || '';
      const idx = hash.indexOf('?');
      return new URLSearchParams(idx >= 0 ? hash.slice(idx + 1) : '');
    } catch {
      return new URLSearchParams();
    }
  }, [guide]);
  const requestedRule = queryParams.get('rule') || '';
  const openAllRules = queryParams.get('rules') === 'open';

  // R 编号锚点：跳转后展开目标 `<details>` 并滚到可见位置，不停在页顶。
  useEffect(() => {
    if (!guide || !rulesRef.current) return;
    const container = rulesRef.current;
    if (openAllRules) {
      container.querySelectorAll('details.guide-rule-file').forEach((item) => {
        if (item instanceof HTMLDetailsElement) item.open = true;
      });
      container.scrollIntoView?.({ behavior: 'smooth', block: 'start' });
      return;
    }
    if (!requestedRule) return;
    const decoded = decodeURIComponent(requestedRule);
    const detailsList = Array.from(container.querySelectorAll<HTMLDetailsElement>('details.guide-rule-file'));
    const target = detailsList.find((item) => item.id === `guide-rule-${ruleSlug(decoded)}`)
      ?? detailsList.find((item) => {
        const file = ruleFiles.find((f) => `guide-rule-${ruleSlug(f.file)}` === item.id);
        if (!file) return false;
        const text = `${file.file} ${file.label ?? ''}`;
        return text.includes(decoded);
      })
      ?? detailsList[0];
    if (target) {
      target.open = true;
      target.scrollIntoView?.({ behavior: 'smooth', block: 'start' });
    }
  }, [guide, ruleFiles, requestedRule, openAllRules]);

  const expandAllRules = () => {
    rulesRef.current?.querySelectorAll('details.guide-rule-file').forEach((item) => {
      if (item instanceof HTMLDetailsElement) item.open = true;
    });
  };

  const conflictRows = Array.isArray(consistency?.conflicts) ? consistency.conflicts : [];
  const notes = Array.isArray(consistency?.notes) ? consistency.notes : [];
  // #650 P0-2：一致性三态；绿色通过必须同时满足「本次真实运行过」+ 有分配记录。
  // #652：assignment_count 是已分配记录数，不是规则数；文案统一按「分配」口径。
  const assignmentCount = consistency?.assignment_count;
  const hasAssignments = typeof assignmentCount === 'number' && assignmentCount > 0;
  const consistencyHasConflict = consistency?.consistent === false;
  const consistencyPass = Boolean(runResult?.ranAt)
    && consistency?.consistent === true
    && hasAssignments;
  const consistencyExportText = consistencyUnsupported
    ? '当前领域未提供一致性检查'
    : consistencyError
      ? consistencyError
      : consistencyHasConflict
        ? `${conflictRows.length} 条冲突${hasAssignments ? ` · 检查 ${assignmentCount} 条分配` : ''}`
        : consistencyPass
          ? `已检查 ${assignmentCount} 条分配，未发现冲突`
          : assignmentCount === 0
            ? '未判定 / 当前无分配记录，未执行合规冲突检查 / 状态未知'
            : '未判定 / 尚未运行检查';
  const accounting = tripleAccounting(counts);

  const issues = useMemo<IssueRow[]>(() => {
    const rows: IssueRow[] = [];
    conflictRows.forEach((conflict, index) => {
      const subject = String(
        (conflict && typeof conflict === 'object'
          ? (conflict as Record<string, unknown>).task
            ?? (conflict as Record<string, unknown>).subject
            ?? (conflict as Record<string, unknown>).agent
          : '')
        ?? `冲突 ${index + 1}`,
      );
      rows.push({
        type: '一致性冲突',
        group: 'gate',
        subject,
        summary: recordSummary(conflict),
        action: '去图谱定位',
        href: subject && subject !== '—' ? routeHash('/ontology/graph', { focus: subject }) : '#/ontology/graph',
      });
    });
    if (coverage) {
      for (const element of coverage.uncovered ?? []) {
        // #647 P1-2：原「CQ 未覆盖 + 类名 + 未被 CQ 题目提及（class）」三级重复压成一行。
        const compressed = element.label
          ? `${element.label} · ${element.name} · 无 CQ 提及`
          : `${element.name} · 无 CQ 提及`;
        rows.push({
          type: '',
          group: 'uncovered',
          subject: compressed,
          summary: '',
          action: '去 CQ',
          href: '#/cq',
        });
      }
      for (const anchor of coverage.unmatched_anchors ?? []) {
        rows.push({
          type: 'CQ 锚点未对上',
          group: 'unanchored',
          subject: anchor.term,
          summary: `来源：${anchor.source || '—'}`,
          action: '去 CQ',
          href: '#/cq',
        });
      }
    }
    for (const item of isolated?.individuals ?? []) {
      rows.push({
        type: '孤立个体',
        group: 'isolated',
        subject: item.label ? `${item.label}（${item.name}）` : item.name,
        summary: `没有连线${item.types.length ? ` · ${item.types.join(' / ')}` : ''}`,
        action: '去图谱',
        href: routeHash('/ontology/graph', { focus: item.name }),
      });
    }
    return rows;
  }, [conflictRows, coverage, isolated]);

  const buildReport = () => ({
    domain: displayName,
    generated_at: new Date().toISOString(),
    counts: counts ?? null,
    gates: gates ?? null,
    consistency: consistencyUnsupported
      ? { available: false, message: '当前领域未提供一致性检查' }
      : consistencyError
        ? { error: consistencyError }
        : consistency,
    audit: auditError ? { error: auditError } : (audit ?? null),
    isolated_individuals: isolated ?? null,
    cq_coverage: coverageError ? { error: coverageError } : (coverage ?? null),
    rules: rules
      ? {
          ok: rules.ok,
          total_derived: rules.total_derived,
          files: rules.files.map((file) => ({
            file: file.file,
            label: file.label,
            derived: file.derived,
            error: file.error,
          })),
        }
      : null,
    issues,
    ignored_issues: ignoredIssues,
    last_run: runResult,
  });

  const exportMarkdown = () => {
    const report = buildReport();
    const lines = [
      `# 质量与门禁报告 · ${displayName}`,
      '',
      `生成时间：${report.generated_at}`,
      '',
      '## 口径',
      `- 推理新增：${counts?.inferred ?? '—'}`,
      `- 规则派生：${rules?.total_derived ?? '—'}`,
      '',
      '## 四闸接入状态',
      ...(gates
        ? [
            ...gates.verified.map((g) => `- ${g.id} ${g.name}：已接入`),
            ...gates.skipped.map((g) => `- ${g.id} ${g.name}：已跳过（${g.reason}）`),
            ...gates.closed.map((g) => `- ${g.id} ${g.name}：已关闭（${g.reason ?? '已关闭'}）`),
          ]
        : ['- 当前领域未提供闸门接入信息']),
      '',
      '## 一致性与覆盖',
      `- 一致性检查：${consistencyExportText}`,
      `- 游离个体：${isolated ? isolated.count : '—'}`,
      `- CQ 覆盖：${coverage ? `覆盖 ${coverage.summary.mentioned}/${coverage.summary.elements} · 未覆盖 ${coverage.summary.uncovered}` : coverageError || '—'}`,
      '',
      '## 可定位问题',
      ...(issueErrors.length
        ? issueErrors.map((item) => `- 读取问题清单失败：${item.message}`)
        : issues.length
          ? issues.map((issue) => `- [${issue.type}] ${issue.subject}：${issue.summary}（${issue.action} ${issue.href}）`)
          : ['- 当前没有可定位问题']),
      '',
      '## 最近审计',
      ...((audit ?? []).length
        ? (audit ?? []).map((entry) => `- ${entry.ts} · ${entry.path} · ${entry.mode} · ${entry.outcome} · ${entry.actor || '—'}`)
        : [auditError ? `- ${auditError}` : '- 还没有审计记录']),
      '',
    ];
    formatDownload(`quality-report-${guide?.domain || 'domain'}.md`, lines.join('\n'), 'text/markdown;charset=utf-8');
  };

  const exportJson = () => {
    formatDownload(
      `quality-report-${guide?.domain || 'domain'}.json`,
      JSON.stringify(buildReport(), null, 2),
      'application/json;charset=utf-8',
    );
  };

  const gateCount = gates
    ? gates.verified.length + gates.skipped.length + gates.closed.length
    : null;

  const enabledGateCount = gates
    ? gates.verified.filter((gate) => gate.enabled).length
    : null;
  const statusText = runResult ? (runResult.ok ? '通过' : '未通过') : '未运行';
  const bulkTargets = (coverage?.uncovered ?? []).filter((item) => item.kind === 'class');
  const bulkClasses = bulkTargets.length > 0 ? bulkTargets : (coverage?.uncovered ?? []);

  const refreshAll = () => {
    void loadConsistency();
    void loadAudit();
    void loadCoverage();
    onRetryGuide?.();
  };

  const actions = (
    <>
      <button
        type="button"
        className="btn primary quality-run"
        onClick={() => void runChecks()}
        disabled={runBusy}
        title="只重跑一致性与 CQ 覆盖检查，不执行四闸 G1–G4"
      >
        {runBusy ? '检查中…' : '重跑一致性与覆盖'}
      </button>
      <OverflowMenu id="quality-export" label="导出" title="导出质量报告" className="quality-export">
        <button type="button" className="quality-export-md" onClick={exportMarkdown}>导出 Markdown</button>
        <button type="button" className="quality-export-json" onClick={exportJson}>导出 JSON</button>
      </OverflowMenu>
      <OverflowMenu id="quality-more" label="更多" title="质量页更多动作" className="quality-more" closeOnAction={false}>
        <button type="button" className="quality-criteria-open" onClick={() => setCriteriaOpen(true)}>口径说明</button>
        <button type="button" className="quality-refresh" onClick={refreshAll}>刷新</button>
      </OverflowMenu>
    </>
  );

  return (
    <div className="ontology-quality-view">
      {embedded ? (
        <div className="quality-embedded-toolbar">
          <span className="quality-embedded-metrics">
            <TripleAccountingLine counts={counts} />
            {' '}· 规则派生 <ValueOrUnknown value={rules?.total_derived} />
          </span>
          <div className="quality-embedded-actions">{actions}</div>
        </div>
      ) : (
        <PageHeader
          title="质量"
          breadcrumbs={breadcrumbs}
          domainName={displayName}
          subtitle={(
            <span>
              {displayName} · <TripleAccountingLine counts={counts} />
              {' '}· 规则派生 <ValueOrUnknown value={rules?.total_derived} />
            </span>
          )}
          actions={actions}
        />
      )}

      <section className="quality-status-band" aria-label="质量状态" data-state={runResult ? (runResult.ok ? 'pass' : 'fail') : 'not-run'}>
        <span>质量状态：<b>{statusText}</b></span>
        <span>闸门已配置 {enabledGateCount ?? '—'}/{gateCount ?? '—'}</span>
        <span>最近一次运行：{runResult ? formatTime(runResult.ranAt) : '无'}</span>
        {accounting.declaredFile !== null && accounting.assertedInGraph !== null && (
          <span>
            声明 {accounting.declaredFile} · 入图 {accounting.assertedInGraph}
            （{accounting.bnodeGap ?? 0} 条 BNode 未入闭包）
          </span>
        )}
      </section>

      {guideLoading && !guide && <p className="guide-muted">正在读取质量与门禁信息…</p>}
      {guideError && !guide && (
        <div className="home-error" role="alert">
          <span>{guideError}</span>
          {onRetryGuide && <button type="button" className="btn link" onClick={onRetryGuide}>重试</button>}
        </div>
      )}

      <section className="quality-section" aria-label="四闸接入状态">
        <div className="home-section-head">
          <h3>四闸接入状态</h3>
          <span className="home-muted">
            {gates
              ? `已接入 ${gates.verified.length} · 已跳过 ${gates.skipped.length} · 已关闭 ${gates.closed.length}`
              : '当前领域未提供闸门接入信息'}
          </span>
          {runResult && (
            <span
              className={`quality-run-result ${runResult.ok ? 'is-pass' : 'is-fail'}`}
              title={`上次运行：${runResult.ranAt}`}
            >
              {runResult.ok ? '通过' : '失败'} · 上次运行 {formatTime(runResult.ranAt)}
            </span>
          )}
        </div>
        {!gates ? (
          <div className="panel quality-unknown">
            <ValueOrUnknown value={null} unknownText="—" tooltip="当前领域未提供闸门信息" />
            <span>当前领域未提供闸门信息（不显示 0）。</span>
          </div>
        ) : (
          <div className="quality-gates">
            {gates.verified.map((gate) => (
              <article key={`v-${gate.id}`} className="panel quality-gate-card" data-status="verified">
                <header><code>{gate.id}</code><span className="quality-gate-status is-verified">已接入</span></header>
                <h4>{gate.name}</h4>
                <p>{gate.enabled ? '写入预检会执行这道闸门' : '已在 pipeline/gates.json 关闭'}</p>
                <dl className="quality-gate-runs">
                  <div><dt>上次运行</dt><dd>—</dd></div>
                  <div><dt>上次结果</dt><dd>未运行</dd></div>
                  <div><dt>耗时</dt><dd>—</dd></div>
                </dl>
              </article>
            ))}
            {gates.skipped.map((gate) => (
              <article key={`s-${gate.id}`} className="panel quality-gate-card" data-status="skipped">
                <header><code>{gate.id}</code><span className="quality-gate-status is-skipped">已跳过</span></header>
                <h4>{gate.name}</h4>
                <p title={gate.reason}>{gate.reason || '缺少资产，已跳过'}</p>
                <dl className="quality-gate-runs">
                  <div><dt>上次运行</dt><dd>—</dd></div>
                  <div><dt>上次结果</dt><dd>未运行</dd></div>
                  <div><dt>耗时</dt><dd>—</dd></div>
                </dl>
              </article>
            ))}
            {gates.closed.map((gate) => (
              <article key={`c-${gate.id}`} className="panel quality-gate-card" data-status="closed" title={gate.reason || '已在 pipeline/gates.json 关闭'}>
                <header><code>{gate.id}</code><span className="quality-gate-status is-closed">已关闭</span></header>
                <h4>{gate.name}</h4>
                <p>{gate.reason || '已在 pipeline/gates.json 关闭'}</p>
                <dl className="quality-gate-runs">
                  <div><dt>上次运行</dt><dd>—</dd></div>
                  <div><dt>上次结果</dt><dd>未运行</dd></div>
                  <div><dt>耗时</dt><dd>—</dd></div>
                </dl>
              </article>
            ))}
          </div>
        )}
      </section>

      <div className="quality-grid">
        <section className="quality-card panel" aria-label="一致性检查">
          <div className="quality-card-head">
            <h3>一致性检查</h3>
            <span className="quality-muted quality-consistency-scope">独立检查，不等于 G2 闸门</span>
            <button type="button" className="btn link" onClick={() => void loadConsistency()} disabled={consistencyLoading}>重新检查</button>
          </div>
          <AsyncSection
            loading={consistencyLoading}
            error={consistencyError}
            onRetry={() => void loadConsistency()}
            loadingText="正在执行一致性检查…"
          >
            {consistencyUnsupported ? (
              <p className="quality-unknown" data-state="unsupported">当前领域未提供一致性检查</p>
            ) : consistency ? (
              <>
                {consistencyHasConflict ? (
                  <div className="quality-consistency-summary has-conflict">
                    <b>{conflictRows.length} 条冲突</b>
                    {hasAssignments && <span>{' · '}检查 {assignmentCount} 条分配</span>}
                  </div>
                ) : consistencyPass ? (
                  <div className="quality-consistency-summary is-pass">
                    <b>已检查 {assignmentCount} 条分配，未发现冲突</b>
                  </div>
                ) : (
                  <div className="quality-consistency-summary is-unjudged" data-state="unjudged">
                    <b>未判定</b>
                    <span>
                      {assignmentCount === 0
                        ? '当前无分配记录，未执行合规冲突检查 / 状态未知'
                        : consistency.consistent === undefined
                          ? '接口未返回可判定字段'
                          : !runResult?.ranAt
                            ? '尚未运行检查'
                            : '当前无分配记录，未执行合规冲突检查 / 状态未知'}
                    </span>
                  </div>
                )}
                {consistencyHasConflict && (
                  <p className="quality-unknown">冲突需处理；可到问题清单定位冲突对象。</p>
                )}
                {conflictRows.length > 0 && (
                  <ul className="quality-conflict-list">
                    {conflictRows.map((conflict, index) => (
                      <li key={index}>{recordSummary(conflict)}</li>
                    ))}
                  </ul>
                )}
                {notes.length > 0 && (
                  <ul className="quality-note-list">
                    {notes.map((note, index) => <li key={index}>{String(note)}</li>)}
                  </ul>
                )}
              </>
            ) : (
              <p className="quality-unknown">状态未知</p>
            )}
          </AsyncSection>
        </section>

        <section className="quality-card panel" aria-label="最近审计">
          <div className="quality-card-head">
            <h3>最近审计</h3>
            <button type="button" className="btn link" onClick={() => void loadAudit()} disabled={auditLoading}>刷新审计</button>
          </div>
          <AsyncSection
            loading={auditLoading}
            error={auditError}
            onRetry={() => void loadAudit()}
            loadingText="正在读取最近审计…"
          >
            {audit && audit.length === 0 ? (
              <p className="quality-unknown">还没有审计记录</p>
            ) : audit ? (
              <ul className="quality-audit-list">
                {audit.map((entry, index) => (
                  <li key={`${entry.ts}-${index}`} className="quality-audit-item">
                    <time dateTime={entry.ts} title={entry.ts}>{formatLocalTime(entry.ts) || entry.ts}</time>
                    <span className={`quality-audit-outcome ${entry.outcome === 'blocked' ? 'blocked' : ''}`}>
                      {entry.outcome === 'blocked' ? '已拦截' : '已记录'}
                    </span>
                    <code>{entry.path || entry.action || '—'}</code>
                    <span className="quality-muted">{entry.mode || ''} · {entry.actor || '—'}</span>
                    {entry.detail && <span className="quality-muted">{entry.detail}</span>}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="quality-unknown">状态未知</p>
            )}
          </AsyncSection>
        </section>

        <section className="quality-card panel" aria-label="孤立个体">
          <div className="quality-card-head"><h3>孤立个体</h3></div>
          {guideLoading && !guide ? (
            <p className="quality-muted">正在读取…</p>
          ) : isolated ? (
            isolated.count > 0 ? (
              <>
                <p className="quality-kpi"><b>{isolated.count}</b> 个游离个体</p>
                <ul className="quality-isolated-list">
                  {isolated.individuals.map((item) => (
                    <li key={item.name}>
                      <a href={routeHash('/ontology/graph', { focus: item.name })}><code>{item.name}</code></a>
                      {item.label && <span className="quality-muted">{item.label}</span>}
                      {item.types.length > 0 && <span className="quality-muted">{item.types.join(' / ')}</span>}
                    </li>
                  ))}
                </ul>
              </>
            ) : (
              <p className="quality-muted">没有游离个体</p>
            )
          ) : (
            <p className="quality-unknown">
              <ValueOrUnknown value={null} tooltip="接口未提供孤立个体字段" /> 状态未知
            </p>
          )}
        </section>

        <section className="quality-card panel" aria-label="CQ 覆盖">
          <div className="quality-card-head">
            <h3>CQ 覆盖</h3>
            <a className="btn link quality-go-cq" href="#/cq">去 CQ →</a>
          </div>
          <AsyncSection
            loading={coverageLoading}
            error={coverageError}
            onRetry={() => void loadCoverage()}
            loadingText="正在读取 CQ 覆盖度…"
          >
            {coverage ? (
              <>
                <p className="quality-kpi">
                  已提及 <b>{coverage.summary.mentioned}</b> / {coverage.summary.elements} 个本体要素
                  {' · '}未覆盖 <b>{coverage.summary.uncovered}</b>
                  {' · '}缺锚点题 <b>{coverage.summary.cases_without_anchor}</b>
                </p>
                <p className="quality-muted">
                  题目 {coverage.summary.cases} 道 · 锚点未对上 {coverage.summary.unmatched_anchors}
                </p>
              </>
            ) : (
              <p className="quality-unknown">状态未知</p>
            )}
          </AsyncSection>
        </section>
      </div>

      <section className="quality-card panel" aria-label="可定位问题">
        <div className="quality-card-head">
          <h3>问题清单</h3>
          <span className="quality-muted">按类型分组；默认显示前 5 条，可搜索、折叠分组或展开全部。</span>
          <label className="quality-issue-search">
            <span className="sr-only">搜索问题</span>
            <input
              type="search"
              value={issueSearch}
              onChange={(event) => setIssueSearch(event.target.value)}
              placeholder="搜索问题（类名 / 类型）"
              aria-label="搜索问题"
            />
          </label>
          <button
            type="button"
            className="btn secondary quality-bulk-cq"
            disabled={bulkBusy || issues.length === 0}
            onClick={() => setBulkConfirmOpen(true)}
            title="请求智能体针对未覆盖 / 未锚定问题批量生成 CQ 题目"
          >
            {bulkBusy ? '请求中…' : '批量生成 CQ 题目'}
          </button>
        </div>
        {qualityNotice && <p className="quality-notice" role="status">{qualityNotice}</p>}
        {issueErrors.length > 0 ? (
          <div className="quality-issue-errors" role="alert">
            {issueErrors.map((item) => (
              <p key={item.key} className="quality-error">
                <span>{item.message}</span>
                <button
                  type="button"
                  className="btn link quality-error-retry"
                  onClick={item.onRetry}
                >
                  重试
                </button>
              </p>
            ))}
          </div>
        ) : issues.length === 0 ? (
          <p className="quality-muted">
            {consistencyLoading || coverageLoading ? '正在汇总问题…' : '当前没有可定位问题。'}
          </p>
        ) : (() => {
          const query = issueSearch.trim().toLowerCase();
          const allFiltered = issues
            .map((issue, index) => ({ issue, key: issueKey(issue, index) }))
            .filter(({ key }) => !ignoredIssues[key])
            .filter(({ issue }) => !query
              || `${issue.type} ${issue.subject} ${issue.summary} ${issue.group}`.toLowerCase().includes(query));
          const limit = issueShowAll ? allFiltered.length : 5;
          const shown = allFiltered.slice(0, limit);
          if (allFiltered.length === 0) {
            return <p className="quality-muted">当前筛选无结果。</p>;
          }
          // #650 P1-1：组头按 allFiltered 汇总全量，不显示截断后的 shown 数量。
          const totalGroups = ISSUE_GROUPS.map((group) => ({
            group,
            total: allFiltered.filter(({ issue }) => issue.group === group.key).length,
          })).filter(({ total }) => total > 0);
          const groups = totalGroups.map(({ group, total }) => ({
            group,
            total,
            rows: shown.filter(({ issue }) => issue.group === group.key),
          })).filter(({ rows }) => rows.length > 0);
          const breakdown = totalGroups
            .map(({ group, total }) => `${ISSUE_GROUP_BREAKDOWN[group.key]} ${total}`)
            .join(' + ');
          return (
            <>
              {groups.map(({ group, total, rows }) => {
                const collapsed = collapsedGroups[group.key] === true;
                return (
                  <section key={group.key} className="quality-issue-group" aria-label={`${group.label}问题`}>
                    <h4>
                      <button
                        type="button"
                        className="quality-issue-group-toggle"
                        aria-expanded={!collapsed}
                        onClick={() => setCollapsedGroups((prev) => ({ ...prev, [group.key]: !collapsed }))}
                      >
                        {collapsed ? '▸' : '▾'} {group.label}{' '}
                        <span>{total} · {issueShowAll ? '已显示全部' : `当前显示 ${rows.length}`}</span>
                      </button>
                    </h4>
                    {!collapsed && (
                      <ul className="quality-issues">
                        {rows.map(({ issue, key }) => (
                          <li key={key} className="quality-issue-row">
                            {issue.type && <span className="quality-issue-type">{issue.type}</span>}
                            <code className="quality-issue-subject">{issue.subject}</code>
                            {issue.summary && <span className="quality-issue-summary">{issue.summary}</span>}
                            <span className="quality-issue-actions">
                              <a className="btn link quality-issue-go" href={issue.href}>{issue.action}</a>
                              <OverflowMenu
                                id={`quality-issue-${key}`}
                                label=""
                                title="更多操作"
                                className="quality-issue-menu"
                              >
                                <button
                                  type="button"
                                  className="btn link quality-issue-ignore"
                                  onClick={() => { setIgnoringKey(key); setIgnoreReason(''); }}
                                >
                                  忽略
                                </button>
                              </OverflowMenu>
                            </span>
                            {ignoringKey === key && (
                              <span className="quality-ignore-form">
                                <input
                                  aria-label="忽略理由"
                                  placeholder="填写忽略理由（必填）"
                                  value={ignoreReason}
                                  onChange={(event) => setIgnoreReason(event.target.value)}
                                />
                                <button
                                  type="button"
                                  className="btn secondary"
                                  disabled={!ignoreReason.trim()}
                                  onClick={() => ignoreIssue(key)}
                                >
                                  确认忽略
                                </button>
                                <button type="button" className="btn ghost" onClick={() => setIgnoringKey(null)}>取消</button>
                              </span>
                            )}
                          </li>
                        ))}
                      </ul>
                    )}
                  </section>
                );
              })}
              {allFiltered.length > 5 && (
                <div className="quality-issues-more">
                  <button
                    type="button"
                    className="btn link"
                    onClick={() => setIssueShowAll((value) => !value)}
                  >
                    {issueShowAll
                      ? '只显示前 5 条'
                      : `展开全部（${allFiltered.length} 条：${breakdown}）`}
                  </button>
                </div>
              )}
              {Object.keys(ignoredIssues).length > 0 && (
                <details className="quality-ignored">
                  <summary>已忽略 {Object.keys(ignoredIssues).length} 条</summary>
                  <ul>
                    {Object.entries(ignoredIssues).map(([key, item]) => {
                      const [group, type, subject] = key.split('|');
                      return (
                        <li key={key}>
                          <span>{ISSUE_GROUPS.find((g) => g.key === group)?.label || group} · {type} · {subject}</span>
                          <span className="quality-muted">理由：{item.reason} · {formatTime(item.at)}</span>
                          <button type="button" className="btn link" onClick={() => restoreIssue(key)}>恢复显示</button>
                        </li>
                      );
                    })}
                  </ul>
                </details>
              )}
            </>
          );
        })()}
      </section>

      <section className="quality-card panel quality-rules" aria-label="规则文件清单" ref={rulesRef}>
        <div className="quality-card-head">
          <h3>规则文件清单</h3>
          <button type="button" className="btn link quality-rules-expand" onClick={expandAllRules} disabled={ruleFiles.length === 0}>
            展开全部
          </button>
        </div>
        {!rules ? (
          guideError ? (
            <p className="quality-muted">
              规则清单未取到，无法判断。
              {onRetryGuide && (
                <button type="button" className="btn link" onClick={onRetryGuide}>重试</button>
              )}
            </p>
          ) : (
            <p className="quality-muted">当前领域没有加载规则层（rules/*.ttl），因此没有规则文件要展示。</p>
          )
        ) : ruleFiles.length === 0 ? (
          <p className="quality-muted">规则层已加载，但没有可列出的规则文件。</p>
        ) : (
          <>
            <p className="quality-muted">
              共 {ruleFiles.length} 个规则文件 · 规则派生 {rules.total_derived ?? '—'} 条
            </p>
            {counts && (
              <div className="quality-rule-anchors">
                {(guide?.profile.constraints ?? [])
                  .flatMap((line) => [...(line || '').matchAll(/\bR\d+[a-z]?\b/g)].map((m) => m[0]))
                  .filter((id, index, arr) => arr.indexOf(id) === index)
                  .map((id) => {
                    const file = ruleFiles.find((f) => new RegExp(`^${id}(?=[_.-]|$)`, 'i').test(f.file));
                    return (
                      <button
                        key={id}
                        type="button"
                        className="btn link quality-rule-anchor"
                        onClick={() => {
                          const target = file
                            ? document.getElementById(`guide-rule-${ruleSlug(file.file)}`)
                            : null;
                          if (target instanceof HTMLDetailsElement) target.open = true;
                          (target ?? rulesRef.current)?.scrollIntoView?.({ behavior: 'smooth', block: 'start' });
                        }}
                      >
                        {id}{file ? '' : '（代码校验）'}
                      </button>
                    );
                  })}
              </div>
            )}
            <ul className="guide-rule-files quality-rule-files">
              {ruleFiles.map((file: GuideRulesFile) => (
                <RuleFileItem key={file.file} file={file} onFillSparql={onFillSparql} />
              ))}
            </ul>
          </>
        )}
      </section>

      {bulkConfirmOpen && (
        <div className="modal-backdrop" onClick={() => setBulkConfirmOpen(false)}>
          <aside
            className="modal quality-bulk-dialog"
            role="dialog"
            aria-modal="true"
            aria-labelledby="quality-bulk-title"
            tabIndex={-1}
            ref={bulkDialogRef}
            onClick={(event) => event.stopPropagation()}
          >
            <header className="modal-head">
              <h3 id="quality-bulk-title">批量生成 CQ 题目</h3>
              <button type="button" className="modal-close" aria-label="关闭批量生成确认" onClick={() => setBulkConfirmOpen(false)}>×</button>
            </header>
            <div className="quality-bulk-body">
              <p>
                将针对 <b>{bulkClasses.length}</b> 个未覆盖类批量生成 CQ 题目，预计生成 <b>{bulkClasses.length}</b> 题（每类 1 题）。
              </p>
              {bulkClasses.length > 0 && (
                <>
                  <p className="quality-muted">预览前 {Math.min(5, bulkClasses.length)} 条：</p>
                  <ol className="quality-bulk-preview">
                    {bulkClasses.slice(0, 5).map((item) => (
                      <li key={item.name}>
                        {item.label ? `${item.label} · ${item.name}` : item.name}
                        <span className="quality-muted">（{item.kind}）</span>
                      </li>
                    ))}
                  </ol>
                </>
              )}
              <p className="quality-muted">提交后只生成候选题，不会直接改本体；结果会出现在「CQ › 题目」。</p>
            </div>
            <footer className="modal-actions">
              <button type="button" className="btn secondary" onClick={() => setBulkConfirmOpen(false)}>取消</button>
              <button
                type="button"
                className="btn primary"
                disabled={bulkBusy || bulkClasses.length === 0}
                onClick={() => { setBulkConfirmOpen(false); void bulkGenerateCq(); }}
              >
                {bulkBusy ? '请求中…' : `确认生成 ${bulkClasses.length} 题`}
              </button>
            </footer>
          </aside>
        </div>
      )}

      {criteriaOpen && (
        <div className="modal-backdrop" onClick={() => setCriteriaOpen(false)}>
          <aside
            className="modal quality-criteria-drawer"
            role="dialog"
            aria-modal="true"
            aria-labelledby="quality-criteria-title"
            tabIndex={-1}
            ref={criteriaRef}
            onClick={(event) => event.stopPropagation()}
          >
            <header className="modal-head">
              <h3 id="quality-criteria-title">口径说明</h3>
              <button type="button" className="modal-close" aria-label="关闭口径说明" onClick={() => setCriteriaOpen(false)}>×</button>
            </header>
            <div className="quality-criteria-body">
              <section>
                <h4>三元组口径（{counts?.triples ?? '—'} 条）</h4>
                <p><TripleAccountingLine counts={counts} /></p>
                <ul>
                  <li><b>入图断言</b>（{counts?.asserted_in_graph ?? '—'}）：断言图与物化图的交集。</li>
                  <li><b>推理</b>（{counts?.inferred ?? '—'}）：<code>guide.runtime.counts.inferred</code>，OWL RL 闭包相对断言图新增的三元组。</li>
                  <li><b>源文件断言</b>（{counts?.asserted ?? '—'}）：源文件 parsed 后的断言数；差额来自 BNode 重标识与运行时夹具。</li>
                  <li><b>图谱连线</b>为去重边，与三元组不是同一单位，只在图谱概览按连线口径显示。</li>
                  <li><b>规则派生</b>（{rules?.total_derived ?? '—'}）：<code>rules/*.ttl</code> 规则层本次新增，只由规则文件产出。</li>
                </ul>
              </section>
              <section>
                <h4>运行态与门禁口径</h4>
                <dl className="quality-criteria-dl">
                  <div><dt>领域</dt><dd>{displayName}</dd></div>
                  <div><dt>本体文件</dt><dd>{guide?.runtime.ontology_display || guide?.runtime.ontology || '—'}</dd></div>
                  <div><dt>推理模式</dt><dd>{guide?.mode || '—'} · guide_version {guide?.guide_version || '—'}</dd></div>
                  <div><dt>闸门数量</dt><dd><ValueOrUnknown value={gateCount} /></dd></div>
                  <div><dt>规则执行</dt><dd>{rules ? (rules.ok === true ? '成功' : rules.ok === false ? '有错误' : '—') : '未加载规则层'}</dd></div>
                </dl>
              </section>
              {gates && (
                <section>
                  <h4>闸门接入与开关</h4>
                  <ul>
                    {gates.verified.map((g) => <li key={`cv-${g.id}`}>{g.id} {g.name}：已接入</li>)}
                    {gates.skipped.map((g) => <li key={`cs-${g.id}`}>{g.id} {g.name}：已跳过（{g.reason}）</li>)}
                    {gates.closed.map((g) => <li key={`cc-${g.id}`}>{g.id} {g.name}：已关闭（{g.reason || '已关闭'}）</li>)}
                  </ul>
                </section>
              )}
              {(guide?.profile.constraints ?? []).length > 0 && (
                <section>
                  <h4>领域约束与口径</h4>
                  <ul>
                    {(guide?.profile.constraints ?? []).map((line, index) => (
                      <li key={`constraint-${index}`}>{line}</li>
                    ))}
                  </ul>
                </section>
              )}
              {policy && (
                <section>
                  <h4>语义白名单策略</h4>
                  {policy.available ? (
                    <ul>
                      <li>类：{policy.classes.join('、') || '无'}</li>
                      <li>谓词：{policy.predicates.join('、') || '无'}</li>
                      <li>生效通道：{policy.channels.join('、') || '无'}</li>
                    </ul>
                  ) : (
                    <p className="quality-muted">{policy.error || '当前领域未配置语义白名单策略。'}</p>
                  )}
                </section>
              )}
            </div>
          </aside>
        </div>
      )}
    </div>
  );
}
