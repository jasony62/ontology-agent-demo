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
import { RuleFileItem, ruleSlug } from './DomainGuidePage';
import { useDialogA11y } from '../lib/useDialogA11y';
import { formatLocalTime } from '../lib/time';
import { routeHash, type Breadcrumb } from '../lib/routes';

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

interface IssueRow {
  type: string;
  subject: string;
  summary: string;
  action: string;
  href: string;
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
        subject,
        summary: recordSummary(conflict),
        action: '去图谱定位',
        href: subject && subject !== '—' ? routeHash('/ontology/graph', { focus: subject }) : '#/ontology/graph',
      });
    });
    if (coverage) {
      for (const element of coverage.uncovered ?? []) {
        rows.push({
          type: 'CQ 未覆盖',
          subject: element.label ? `${element.label}（${element.name}）` : element.name,
          summary: `未被 CQ 题目提及（${element.kind}）`,
          action: '去 CQ',
          href: '#/cq',
        });
      }
      for (const anchor of coverage.unmatched_anchors ?? []) {
        rows.push({
          type: 'CQ 锚点未对上',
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
      '## 四闸接通状态',
      ...(gates
        ? [
            ...gates.verified.map((g) => `- ${g.id} ${g.name}：已接通`),
            ...gates.skipped.map((g) => `- ${g.id} ${g.name}：已跳过（${g.reason}）`),
            ...gates.closed.map((g) => `- ${g.id} ${g.name}：已关闭（${g.reason ?? '已关闭'}）`),
          ]
        : ['- 当前领域未提供闸门接通信息']),
      '',
      '## 一致性与覆盖',
      `- 一致性检查：${consistencyUnsupported ? '当前领域未提供一致性检查' : consistencyError ? consistencyError : conflictRows.length === 0 ? '未发现冲突' : `${conflictRows.length} 条冲突`}`,
      `- 游离个体：${isolated ? isolated.count : '—'}`,
      `- CQ 覆盖：${coverage ? `覆盖 ${coverage.summary.mentioned}/${coverage.summary.elements} · 未覆盖 ${coverage.summary.uncovered}` : coverageError || '—'}`,
      '',
      '## 可定位问题',
      ...(issues.length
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

  const actions = (
    <>
      <button type="button" className="btn secondary quality-export-md" onClick={exportMarkdown}>导出 Markdown</button>
      <button type="button" className="btn secondary quality-export-json" onClick={exportJson}>导出 JSON</button>
      <button type="button" className="btn secondary" onClick={() => setCriteriaOpen(true)}>口径说明</button>
      <button
        type="button"
        className="btn secondary"
        onClick={() => { void loadConsistency(); void loadAudit(); void loadCoverage(); onRetryGuide?.(); }}
      >
        刷新
      </button>
    </>
  );

  return (
    <div className="ontology-quality-view">
      {embedded ? (
        <div className="quality-embedded-toolbar">
          <span className="quality-embedded-metrics">
            三元组 <ValueOrUnknown value={counts?.triples} /> · 推理新增 <ValueOrUnknown value={counts?.inferred} />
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
              {displayName} · 三元组 <ValueOrUnknown value={counts?.triples} /> · 推理新增 <ValueOrUnknown value={counts?.inferred} />
              {' '}· 规则派生 <ValueOrUnknown value={rules?.total_derived} />
            </span>
          )}
          actions={actions}
        />
      )}

      {guideLoading && !guide && <p className="guide-muted">正在读取质量与门禁信息…</p>}
      {guideError && !guide && (
        <div className="home-error" role="alert">
          <span>{guideError}</span>
          {onRetryGuide && <button type="button" className="btn link" onClick={onRetryGuide}>重试</button>}
        </div>
      )}

      <section className="quality-section" aria-label="四闸接通状态">
        <div className="home-section-head">
          <h3>四闸接通状态</h3>
          <span className="home-muted">
            {gates
              ? `第 1 期只展示接通状态与检查结果；已接通 ${gates.verified.length} · 已跳过 ${gates.skipped.length} · 已关闭 ${gates.closed.length}`
              : '当前领域未提供闸门接通信息'}
          </span>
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
                <header><code>{gate.id}</code><span className="quality-gate-status is-verified">已接通</span></header>
                <h4>{gate.name}</h4>
                <p>{gate.enabled ? '写入预检会执行这道闸门' : '已在 pipeline/gates.json 关闭'}</p>
              </article>
            ))}
            {gates.skipped.map((gate) => (
              <article key={`s-${gate.id}`} className="panel quality-gate-card" data-status="skipped">
                <header><code>{gate.id}</code><span className="quality-gate-status is-skipped">已跳过</span></header>
                <h4>{gate.name}</h4>
                <p title={gate.reason}>{gate.reason || '缺少资产，已跳过'}</p>
              </article>
            ))}
            {gates.closed.map((gate) => (
              <article key={`c-${gate.id}`} className="panel quality-gate-card" data-status="closed" title={gate.reason || '已在 pipeline/gates.json 关闭'}>
                <header><code>{gate.id}</code><span className="quality-gate-status is-closed">已关闭</span></header>
                <h4>{gate.name}</h4>
                <p>{gate.reason || '已在 pipeline/gates.json 关闭'}</p>
              </article>
            ))}
          </div>
        )}
      </section>

      <div className="quality-grid">
        <section className="quality-card panel" aria-label="一致性检查">
          <div className="quality-card-head">
            <h3>一致性检查</h3>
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
                <div className={`quality-consistency-summary ${consistency.consistent === false ? 'has-conflict' : ''}`}>
                  <b>{consistency.consistent === false ? `${conflictRows.length} 条冲突` : '未发现冲突'}</b>
                  <span>已检查分配 <ValueOrUnknown value={consistency.assignment_count} /></span>
                </div>
                {consistency.consistent === undefined && (
                  <p className="quality-unknown">接口未返回可判定字段，状态未知。</p>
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
          <span className="quality-muted">每行一个可定位问题；失败时给可执行动作。</span>
        </div>
        {issues.length === 0 ? (
          <p className="quality-muted">
            {consistencyLoading || coverageLoading ? '正在汇总问题…' : '当前没有可定位问题。'}
          </p>
        ) : (
          <ul className="quality-issues">
            {issues.map((issue, index) => (
              <li key={`${issue.type}-${issue.subject}-${index}`} className="quality-issue-row">
                <span className="quality-issue-type">{issue.type}</span>
                <code className="quality-issue-subject">{issue.subject}</code>
                <span className="quality-issue-summary">{issue.summary}</span>
                <a className="btn link" href={issue.href}>{issue.action}</a>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="quality-card panel quality-rules" aria-label="规则文件清单" ref={rulesRef}>
        <div className="quality-card-head">
          <h3>规则文件清单</h3>
          <button type="button" className="btn link quality-rules-expand" onClick={expandAllRules} disabled={ruleFiles.length === 0}>
            展开全部
          </button>
        </div>
        {!rules ? (
          <p className="quality-muted">当前领域没有加载规则层（rules/*.ttl），因此没有规则文件要展示。</p>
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
                <h4>三个数字不是同一个口径</h4>
                <ul>
                  <li><b>推理新增</b>（{counts?.inferred ?? '—'}）：<code>guide.runtime.counts.inferred</code>，OWL RL 闭包相对断言图新增的三元组。</li>
                  <li><b>物化新增</b>：图谱侧 <code>/api/ontology/materialized</code> 的物化统计，只在图谱概览显示，不在质量页混用。</li>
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
                  <h4>闸门接通与开关</h4>
                  <ul>
                    {gates.verified.map((g) => <li key={`cv-${g.id}`}>{g.id} {g.name}：已接通</li>)}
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
