import { useCallback, useEffect, useMemo, useState } from 'react';
import { api } from '../api/client';
import type {
  AdviceProposal,
  AdviceProposalDetail,
  CqRoundSummary,
  CqRun,
  OntologySaveAuditEntry,
} from '../api/client';
import { formatLocalTime } from '../lib/time';
import { useDialogA11y } from '../lib/useDialogA11y';

/**
 * 改进时间线（#491）：只读聚合一条建议的生命周期。
 *
 * 节点：提出 → 预检 → 人决策 → 写盘（本体审计）→ 回归运行。
 * 数据全部来自既有 GET 端点；不写、不重跑、不回填历史。
 * 某段数据缺失时保留节点并给明确占位，断链本身也是信息。
 */
export default function OntologyAdviceTimeline({ onClose }: { onClose: () => void }) {
  const dialogRef = useDialogA11y(onClose);
  const [proposals, setProposals] = useState<AdviceProposal[]>([]);
  const [selected, setSelected] = useState('');
  const [detail, setDetail] = useState<AdviceProposalDetail | null>(null);
  const [audit, setAudit] = useState<OntologySaveAuditEntry[]>([]);
  const [runs, setRuns] = useState<CqRun[]>([]);
  const [rounds, setRounds] = useState<CqRoundSummary[]>([]);
  const [round, setRound] = useState('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    // #531 评论：这条时间线对照的 run 不限于 CQ 轮——写盘后的回归挂在 IR- 轮上。
    // `cqRounds()` 的缺省已改成 cq 视图，这里显式取 all，避免「回归轮次」下拉
    // 丢掉 IR- 轮，也保留早期挂在 CQ 轮下的历史 run。
    void Promise.all([api.adviceList(), api.cqRounds('all')])
      .then(([list, roundList]) => {
        if (cancelled) return;
        setProposals(list.proposals ?? []);
        setRounds(roundList.rounds ?? []);
        setSelected((current) => current || list.proposals?.[0]?.id || '');
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof Error ? err.message : String(err));
      })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, []);

  const loadDetail = useCallback(async (proposalId: string) => {
    if (!proposalId) {
      setDetail(null);
      setAudit([]);
      return;
    }
    setError(null);
    try {
      const [next, audited] = await Promise.all([
        api.adviceDetail(proposalId),
        api.ontologyAudit({ proposal_id: proposalId, limit: 100 }),
      ]);
      setDetail(next.proposal);
      setAudit(audited.entries ?? []);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  }, []);

  useEffect(() => {
    void loadDetail(selected);
  }, [selected, loadDetail]);

  useEffect(() => {
    let cancelled = false;
    api.cqRuns(50, round)
      .then((history) => { if (!cancelled) setRuns(history.runs ?? []); })
      .catch(() => { if (!cancelled) setRuns([]); });
    return () => { cancelled = true; };
  }, [round]);

  const submitted = useMemo(() => {
    if (!detail) return null;
    return detail.events?.find((event) => event.action === 'submit') ?? null;
  }, [detail]);

  const decision = useMemo(() => {
    if (!detail) return null;
    const actions = new Set(['approve_apply', 'revise', 'reject', 'defer']);
    return [...(detail.events ?? [])].reverse().find((event) => actions.has(event.action)) ?? null;
  }, [detail]);

  const appliedAt = decision?.action === 'approve_apply' ? decision.at : '';
  const relatedRuns = useMemo(() => {
    if (!appliedAt) return [];
    return runs.filter((run) => String(run.ran_at || '') >= appliedAt);
  }, [runs, appliedAt]);

  const nodes = useMemo(() => {
    if (!detail) return [];
    const list: Array<{
      key: string;
      label: string;
      at: string;
      actor?: string;
      summary: string;
      raw?: unknown;
      placeholder?: boolean;
    }> = [];
    list.push({
      key: 'submit',
      label: '提出',
      at: submitted?.at || detail.created_at || '',
      actor: actorText(submitted?.actor_type, submitted?.actor),
      summary: detail.title + (detail.created_by?.name ? ` · 提交人 ${detail.created_by.name}` : ''),
      raw: submitted ?? detail,
    });
    const preflight = detail.preflight;
    list.push({
      key: 'preflight',
      label: '预检',
      at: preflight?.checked_at || '',
      summary: preflight
        ? `${preflight.ok ? '通过' : '未通过'} · ${preflight.next || ''}`
        : '尚无预检记录',
      raw: preflight ?? null,
      placeholder: !preflight,
    });
    list.push({
      key: 'decision',
      label: '人决策',
      at: decision?.at || '',
      actor: decision ? actorText(decision.actor_type, decision.actor) : '',
      summary: decision
        ? `${decision.action}${decision.note ? ` · ${decision.note}` : ''}`
        : '尚无人工决策',
      raw: decision ?? null,
      placeholder: !decision,
    });
    if (audit.length) {
      audit.forEach((entry, index) => {
        list.push({
          key: `save-${index}`,
          label: entry.outcome === 'blocked' ? '写盘（被拦截）' : '写盘',
          at: entry.ts,
          actor: actorText(entry.actor_type, entry.actor),
          summary: `${entry.mode || 'save'} · ${entry.path || '—'}`
            + (entry.reason ? ` · ${entry.reason}` : '')
            + (entry.detail && entry.outcome === 'blocked' ? ` · ${entry.detail}` : ''),
          raw: entry,
        });
      });
    } else {
      list.push({
        key: 'save-missing',
        label: '写盘',
        at: '',
        summary: '无审计记录（本次升级前的历史保存不会回填）',
        raw: null,
        placeholder: true,
      });
    }
    if (relatedRuns.length) {
      relatedRuns.forEach((run, index) => {
        list.push({
          key: `run-${index}`,
          label: '回归运行',
          at: run.ran_at,
          actor: actorText(run.actor_type, run.actor),
          summary: `${run.pass}/${run.total} 通过 · 覆盖 ${Math.round((run.coverage_real ?? 0) * 100)}%`
            + (run.round_id ? ` · 轮次 ${run.round_id}` : ' · 未归轮'),
          raw: run,
        });
      });
    } else {
      list.push({
        key: 'run-missing',
        label: '回归运行',
        at: '',
        summary: decision?.action === 'approve_apply'
          ? '该建议尚无回归记录'
          : '尚无人工采纳，暂无回归节点',
        raw: null,
        placeholder: true,
      });
    }
    return list;
  }, [detail, submitted, decision, audit, relatedRuns]);

  return (
    <div className="oa-modal-backdrop" role="presentation">
      <div
        className="oa-modal oa-timeline-modal"
        role="dialog"
        aria-modal="true"
        aria-label="改进时间线"
        tabIndex={-1}
        ref={dialogRef}
        onMouseDown={(event) => event.stopPropagation()}
      >
        <header className="oa-timeline-head">
          <div>
            <h2>改进时间线</h2>
            <p className="oa-proposal-muted">只读聚合：提出 → 预检 → 人决策 → 写盘 → 回归。断链会保留节点并说明缺失原因。</p>
          </div>
          <button type="button" className="btn secondary" onClick={onClose}>关闭</button>
        </header>

        <div className="oa-timeline-controls">
          <label className="field">
            <span className="field-label">建议</span>
            <select value={selected} onChange={(event) => setSelected(event.target.value)}>
              {proposals.length === 0 && <option value="">暂无建议</option>}
              {proposals.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.id} · {item.title}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            <span className="field-label">回归轮次</span>
            <select value={round} onChange={(event) => setRound(event.target.value)}>
              <option value="">全部轮次</option>
              {rounds.map((item) => (
                <option key={item.round_id} value={item.round_id}>
                  {item.round_id}{item.outcome ? ` · ${item.outcome}` : ''}
                </option>
              ))}
            </select>
          </label>
          <button type="button" className="btn secondary" onClick={() => void loadDetail(selected)}>
            刷新
          </button>
        </div>
        <p className="oa-proposal-muted oa-timeline-scope">
          建议与写盘事件不归属训练轮；轮次筛选只影响「回归运行」节点。
          操作者均为自报，用于追溯而非身份认证。
        </p>

        {error && <p className="oa-proposal-bad">{error}</p>}
        {loading && <p className="oa-proposal-muted">加载中…</p>}
        {!detail && !loading && (
          <p className="oa-proposal-muted">选择一条建议查看它的生命周期。</p>
        )}
        {detail && (
          <ol className="oa-timeline-list">
            {nodes.map((node) => (
              <li key={node.key} className={`oa-timeline-node${node.placeholder ? ' is-placeholder' : ''}`}>
                <span className="oa-timeline-dot" aria-hidden="true" />
                <div className="oa-timeline-body">
                  <div className="oa-timeline-node-head">
                    <strong>{node.label}</strong>
                    {node.at && <time>{formatLocalTime(node.at)}</time>}
                    {node.actor && <span className="oa-proposal-chip">{node.actor}</span>}
                  </div>
                  <p>{node.summary || '—'}</p>
                  <details>
                    <summary>查看原始事件</summary>
                    <pre className="oa-proposal-json">
                      {node.raw == null ? '（无原始记录）' : JSON.stringify(node.raw, null, 2)}
                    </pre>
                  </details>
                </div>
              </li>
            ))}
          </ol>
        )}
      </div>
    </div>
  );
}

function actorText(actorType?: string, actor?: string): string {
  return `${actorType || 'unknown'} · ${actor || '—'}（自报）`;
}
