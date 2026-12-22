import { useCallback, useEffect, useRef, useState } from 'react';
import { api } from '../api/client';
import type { CqTimelineItem } from '../api/client';
import { conclusionLabel, actorChannelText, actorIcon, timelineSummaryText } from '../lib/cqLabels';
import { formatLocalTime } from '../lib/time';
import CqIterationPage from './CqIterationPage';

// #766：持续增长的事件流默认每页 20 条，服务端分页并显示总数。
const PAGE_SIZE = 20;

const CATEGORY_LABELS: Record<string, string> = {
  decisions: '决策',
  observations: '观测 / 证据',
  regression: '回归',
  iterations: '迭代',
  audit: '审计',
};

const SOURCE_LABELS: Record<string, string> = {
  training: '训练',
  audit: '审计',
  regression: '回归',
  iteration: '迭代',
};

const KINDS = [
  { value: '', label: '全部' },
  { value: 'decisions', label: '决策' },
  { value: 'observations', label: '观测 / 证据' },
  { value: 'regression', label: '回归' },
  { value: 'iterations', label: '迭代' },
  { value: 'audit', label: '审计' },
];

/**
 * 训练时间线（#197 / #203）：训练事件 + 变更审计 + 回归历史 + 迭代档案，四源聚合、只读。
 *
 * 挂在 CQ 集页「训练」标签的下方，是训练现场的同一份事件流在「过去」这一侧的读法。
 * 「迭代」只是一个筛选按钮，按下后显示迭代档案卡片（业务话 / 变更清单 / 闸门快照 / TTL 全文），
 * 不是第三个标签、也不是独立页面。
 */
export default function CqTimelinePage({
  onOpenCase, round = '',
}: {
  onOpenCase?: (caseId: string) => void;
  round?: string;
} = {}) {
  const [items, setItems] = useState<CqTimelineItem[]>([]);
  const [kinds, setKinds] = useState('');
  const [page, setPage] = useState(0);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  // 迭代筛选由 CqIterationPage 自己取数；刷新时用 key 让它重新读一次
  const [reloadKey, setReloadKey] = useState(0);
  const isIterations = kinds === 'iterations';
  const offset = page * PAGE_SIZE;
  const filterKey = `${kinds}|${round || ''}`;
  const [activeFilter, setActiveFilter] = useState(filterKey);
  // 切类别或轮次时同步回到第 1 页，避免先用旧页码发一次无效请求。
  if (activeFilter !== filterKey) {
    setActiveFilter(filterKey);
    setPage(0);
  }
  const requestSeq = useRef(0);

  const load = useCallback(async () => {
    if (isIterations) return;
    const seq = ++requestSeq.current;
    setLoading(true);
    setError(null);
    try {
      const data = await api.cqTimeline({
        kinds,
        limit: PAGE_SIZE,
        offset,
        ...(round ? { round } : {}),
      });
      if (seq !== requestSeq.current) return;
      const nextTotal = data.total ?? data.items.length;
      // 筛选 / 刷新后当前页越界时回退到最后一页，不展示空页也不越界翻页。
      if (nextTotal > 0 && offset >= nextTotal) {
        setPage(Math.max(0, Math.ceil(nextTotal / PAGE_SIZE) - 1));
        return;
      }
      if (nextTotal === 0 && page !== 0) {
        setPage(0);
        return;
      }
      setItems(data.items);
      setTotal(nextTotal);
    } catch (err) {
      if (seq !== requestSeq.current) return;
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      if (seq === requestSeq.current) setLoading(false);
    }
  }, [kinds, isIterations, offset, page, round]);

  useEffect(() => {
    void load();
  }, [load]);

  const refresh = () => {
    if (isIterations) {
      setReloadKey((key) => key + 1);
      return;
    }
    void load();
  };

  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));

  return (
    <div className="cq-timeline-page">
      <div className="cq-timeline-bar">
        <div>
          <h3>全部事件记录</h3>
          <p className="guide-muted">
            整轮跑分 / 整库保存 / 迭代归档等整体动作，新到旧；单题轨迹在题卡的「这道题的记录」。
            {round && ` 当前只看轮次「${round === '__unassigned__' ? '未归属' : round}」。`}
          </p>
        </div>
        <div className="cq-timeline-actions">
          <div className="cq-filters" role="group" aria-label="类别过滤">
            {KINDS.map((item) => (
              <button
                key={item.value}
                type="button"
                className={`cq-filter${kinds === item.value ? ' active' : ''}`}
                aria-pressed={kinds === item.value}
                onClick={() => {
                  if (item.value === kinds) return;
                  setPage(0);
                  setKinds(item.value);
                }}
              >
                {item.label}
              </button>
            ))}
          </div>
          <button className="btn secondary" type="button" onClick={refresh} disabled={loading && !isIterations}>
            刷新
          </button>
        </div>
      </div>

      {error && <div className="element-readonly-note">{error}</div>}

      {isIterations ? (
        <CqIterationPage key={reloadKey} />
      ) : (
        <>
          {loading && items.length === 0 && <div className="guide-muted">正在读取时间线…</div>}
          {!loading && items.length === 0 && <div className="guide-empty-inline">当前没有时间线条目。</div>}
          <ul className="cq-timeline-list">
            {items.map((item, index) => (
              <li key={`${item.source}-${item.ref || ''}-${index}`} className="cq-timeline-item">
                <div className="cq-timeline-head">
                  <code>{SOURCE_LABELS[item.source] ?? item.source}</code>
                  <span className="guide-badge muted">{CATEGORY_LABELS[item.category] ?? item.category}</span>
                  {item.round_id && (
                    <span className="guide-badge muted">轮次 {item.round_id}</span>
                  )}
                  <time>{formatLocalTime(item.ts)}</time>
                  {item.actor && (
                    <span className="guide-muted">
                      {actorIcon(item.actor_type)} {actorChannelText(item.actor_type, item.actor)}
                    </span>
                  )}
                  {item.case_id && onOpenCase && (
                    <button
                      type="button"
                      className="btn link"
                      onClick={() => onOpenCase(item.case_id as string)}
                    >
                      看涉题 #{item.short_id || item.case_id}
                    </button>
                  )}
                </div>
                <p>{timelineSummaryText(item)}</p>
                {item.content && Boolean(item.content.conclusion || item.content.basis) && (
                  <div className="cq-timeline-receipt">
                    {item.content.conclusion ? (
                      <span>结论：{conclusionLabel(String(item.content.conclusion))}</span>
                    ) : null}
                    {item.content.basis ? (
                      <span>
                        依据：
                        {item.content.basis === 'expert'
                          ? `已问${String(item.content.follow_up_with || '他人')}确认`
                          : '自己判断'}
                      </span>
                    ) : null}
                    {item.content.authorized === false
                      ? <span>未授权</span>
                      : <span>已授权</span>}
                  </div>
                )}
                {item.content && typeof item.content.feedback_text === 'string' && item.content.feedback_text && (
                  <blockquote className="cq-timeline-feedback">{item.content.feedback_text}</blockquote>
                )}
              </li>
            ))}
          </ul>
          {total > 0 && (
            <div className="domains-pager" role="navigation" aria-label="事件记录分页">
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
                disabled={offset + PAGE_SIZE >= total || loading}
              >
                下一页
              </button>
              <span className="domains-pager-size">每页 {PAGE_SIZE} 条</span>
            </div>
          )}
        </>
      )}
    </div>
  );
}
