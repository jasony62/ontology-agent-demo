import { canonicalizeHash, navigate, routeHash } from '../lib/routes';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { api, ApiError } from '../api/client';
import type {
  ExtractDetailResponse,
  ExtractionDimensionDetail,
  ExtractionItem,
} from '../api/client';

/**
 * 原料审核工作台（#623 E11 + #624）：`#materials/extracts` 二级视图。
 *
 * 三区：五态筛选 / 审核列表（合成分降序 + 三级色标）/ 详情左右对照
 * （evidence 原文 ⇄ payload）。批量流转与 stale 三处置（重抽覆盖 / 确认仍有效 /
 * 不再适用）走 `/api/domains/current/extracts/batch`；标签只做预填排序，不是门禁，
 * 人工可改判且留痕 disposition_changed。
 */

type Feedback = { kind: 'ok' | 'error'; text: string };

const STATUS_LABELS: Record<string, string> = {
  raw: '待审',
  reviewed: '已审核',
  adopted: '已采纳',
  discarded: '已丢弃',
  stale: '已过期',
  superseded: '已被覆盖',
};

const STATUS_FILTERS: Array<{ value: string; label: string }> = [
  { value: '', label: '全部' },
  { value: 'raw', label: '待审' },
  { value: 'reviewed', label: '已审核' },
  { value: 'adopted', label: '已采纳' },
  { value: 'discarded', label: '已丢弃' },
  { value: 'stale', label: '已过期' },
];

const CATEGORY_LABELS: Record<string, string> = {
  rule: '规则',
  process: '流程',
  terminology: '术语',
  caliber: '口径',
};

/** #632：首页徽标「待审原料」深链 `#/materials/extracts?status=raw`（兼容旧 `#materials/extracts...`）。 */
function parseExtractStatus(): string {
  const hash = canonicalizeHash(String(window.location.hash || ''));
  if (!hash.startsWith('#/materials/extracts')) return '';
  const queryIndex = hash.indexOf('?');
  if (queryIndex < 0) return '';
  const value = new URLSearchParams(hash.slice(queryIndex + 1)).get('status') || '';
  return STATUS_FILTERS.some((item) => item.value === value) ? value : '';
}

function extractsHash(status: string): string {
  return routeHash('/materials/extracts', { status });
}

function statusLabel(status: string): string {
  return STATUS_LABELS[status] ?? status;
}

function categoryLabel(category: string): string {
  const label = CATEGORY_LABELS[category];
  return label ? `${label} ${category}` : category;
}

function labelTone(label: string): string {
  if (label === '推荐入库') return 'recommend';
  if (label === '不建议入库') return 'discourage';
  if (label === '需人工判断') return 'manual';
  return 'none';
}

function machineLabel(item: ExtractionItem): string {
  return String(
    item.machine_label
    || item.label
    || item.scoring?.machine_label
    || item.scoring?.label
    || '未评',
  );
}

function compositeOf(item: ExtractionItem): number | null {
  if (typeof item.composite === 'number') return item.composite;
  if (typeof item.score === 'number') return item.score;
  if (typeof item.scoring?.composite === 'number') return item.scoring.composite;
  return null;
}

function sourceDocText(item: ExtractionItem): string {
  const source = item.source_doc;
  if (typeof source === 'string') return source;
  if (source && typeof source === 'object') {
    const start = source.line_start;
    const end = source.line_end;
    const lines = start ? `:${start}${end && end !== start ? `-${end}` : ''}` : '';
    return `${source.file_id || ''}${lines}`;
  }
  return '';
}

function sourceFileId(item: ExtractionItem): string {
  const source = item.source_doc;
  const raw = typeof source === 'string' ? source : String(source?.file_id || '');
  return raw.split(':')[0].split('#')[0].trim();
}

function humanActionLabel(value?: string | null): string {
  const raw = String(value || '').trim();
  const map: Record<string, string> = {
    通过: '采纳',
    拒绝: '丢弃',
    reviewed: '已审核',
    adopted: '已采纳',
    discarded: '已丢弃',
    stale: '已过期',
  };
  return map[raw] ?? raw;
}

function errorDetail(err: unknown): Record<string, unknown> {
  if (err instanceof ApiError && err.detail && typeof err.detail === 'object') {
    return err.detail as Record<string, unknown>;
  }
  return {};
}

function describeError(err: unknown): string {
  if (err instanceof ApiError) {
    const detail = errorDetail(err);
    if (err.code === 'EPOCH_MISMATCH' || detail.code === 'EPOCH_MISMATCH') {
      const current = String(detail.current_domain || detail.domain || '当前领域');
      return `领域已切换为 ${current}，旧领域的原料列表已失效；已刷新当前领域数据，请重试。`;
    }
    return err.message;
  }
  return err instanceof Error ? err.message : String(err);
}

function scoreNumber(value: unknown): number | null {
  return typeof value === 'number' && Number.isFinite(value) ? value : null;
}

interface DimensionRow {
  key: string;
  name: string;
  score: number | null;
  basis: string;
  located?: boolean | null;
  confidence?: number | null;
  inherited?: boolean;
}

function buildDimensions(item: ExtractionItem): DimensionRow[] {
  const scoring = item.scoring ?? {};
  const det = scoring.deterministic ?? {};
  const companion = scoring.companion ?? {};
  const dims = scoring.dimensions ?? {};
  const pickScore = (key: string, fallback: unknown) => {
    const fromDims = scoreNumber(dims[key]);
    if (fromDims !== null) return fromDims;
    return scoreNumber(scoring[key as keyof typeof scoring]) ?? scoreNumber(fallback);
  };
  const detailBasis = (detail: ExtractionDimensionDetail | undefined) =>
    String(detail?.basis || '');
  return [
    {
      key: 'D1',
      name: '来源可靠性',
      score: pickScore('D1', det.D1?.score),
      basis: detailBasis(det.D1),
      inherited: Boolean(det.D1?.inherited),
    },
    {
      key: 'D2',
      name: '业务关联度',
      score: pickScore('D2', det.D2?.score),
      basis: detailBasis(det.D2),
    },
    {
      key: 'D3',
      name: '知识增量性',
      score: pickScore('D3', det.D3?.score),
      basis: detailBasis(det.D3),
      confidence: scoreNumber(det.D3?.confidence),
    },
    {
      key: 'D4',
      name: '通用性',
      score: pickScore('D4', companion.generality?.score),
      basis: String(companion.generality?.basis || ''),
      located: companion.generality?.basis_located,
    },
    {
      key: 'D5',
      name: '确定性模糊度',
      score: pickScore('D5', companion.determinacy?.score),
      basis: String(companion.determinacy?.basis || ''),
      located: companion.determinacy?.basis_located,
    },
  ];
}

export default function ExtractionWorkbench({
  onTotalChange,
}: {
  onTotalChange?: (total: number) => void;
} = {}) {
  const [items, setItems] = useState<ExtractionItem[]>([]);
  const [total, setTotal] = useState(0);
  const [epoch, setEpoch] = useState('');
  const [statusCounts, setStatusCounts] = useState<Record<string, number>>({});
  const [labelCounts, setLabelCounts] = useState<Record<string, number>>({});
  const [loading, setLoading] = useState(true);
  const [listError, setListError] = useState('');

  const [statusFilter, setStatusFilter] = useState<string>(() => parseExtractStatus());
  const [categoryFilter, setCategoryFilter] = useState('');
  const [queryInput, setQueryInput] = useState('');
  const [query, setQuery] = useState('');
  const [refreshRev, setRefreshRev] = useState(0);

  const [selectedId, setSelectedId] = useState('');
  const [detail, setDetail] = useState<ExtractDetailResponse | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState('');
  const [detailRev, setDetailRev] = useState(0);

  const [checkedIds, setCheckedIds] = useState<string[]>([]);
  const [reason, setReason] = useState('');
  const [batchReason, setBatchReason] = useState('');
  const [pendingAction, setPendingAction] = useState<{
    label: string;
    ids: string[];
    action: string;
    humanDisposition?: string;
    reason: string;
    scope: 'detail' | 'batch' | 'stale';
  } | null>(null);
  const confirmRef = useRef<HTMLButtonElement | null>(null);
  const [busy, setBusy] = useState('');
  const [feedback, setFeedback] = useState<Feedback | null>(null);
  const sourceRef = useRef<HTMLPreElement | null>(null);

  const loadList = useCallback(async () => {
    setLoading(true);
    setListError('');
    try {
      const res = await api.extractsList({
        status: statusFilter,
        category: categoryFilter,
        q: query,
        refresh: true,
      });
      const rows = res.extracts ?? [];
      setItems(rows);
      setTotal(typeof res.total === 'number' ? res.total : rows.length);
      setEpoch(res.epoch || '');
      setStatusCounts(res.status_counts ?? {});
      setLabelCounts(res.label_counts ?? {});
    } catch (err) {
      setListError(describeError(err));
    } finally {
      setLoading(false);
    }
  }, [statusFilter, categoryFilter, query, refreshRev]);

  useEffect(() => {
    void loadList();
  }, [loadList]);

  useEffect(() => {
    if (!loading) onTotalChange?.(total);
  }, [total, loading, onTotalChange]);

  // #632：hashchange 深链（首页徽标 `#materials/extracts?status=raw`）同步状态筛选
  useEffect(() => {
    const onHashChange = () => {
      const hash = canonicalizeHash(String(window.location.hash || ''));
      if (!hash.startsWith('#/materials/extracts')) return;
      setStatusFilter(parseExtractStatus());
    };
    window.addEventListener('hashchange', onHashChange);
    return () => window.removeEventListener('hashchange', onHashChange);
  }, []);

  const changeStatusFilter = useCallback((next: string) => {
    setStatusFilter(next);
    const nextHash = extractsHash(next);
    if (window.location.hash !== nextHash) {
      navigate(nextHash, { replace: true });
    }
  }, []);

  const clearFilters = () => {
    setStatusFilter('');
    setCategoryFilter('');
    setQueryInput('');
    setQuery('');
    const nextHash = extractsHash('');
    if (window.location.hash !== nextHash) {
      navigate(nextHash, { replace: true });
    }
  };

  // 切条目时清空理由，避免把上一条的处置理由带到下一条。
  useEffect(() => {
    setReason('');
    setPendingAction(null);
  }, [selectedId]);

  // 确认条出现时把焦点送到「确认执行」，键盘用户不用反向找。
  useEffect(() => {
    if (pendingAction) confirmRef.current?.focus();
  }, [pendingAction]);

  // 筛选/搜索变化后剔除不可见勾选，避免批量动作作用于看不见的条目。
  useEffect(() => {
    setCheckedIds((current) => {
      const visible = new Set(items.map((item) => item.extract_id));
      const next = current.filter((id) => visible.has(id));
      return next.length === current.length ? current : next;
    });
  }, [items]);

  // 桌面端默认选中第一条，避免右栏大片空白；窄屏保留列表优先。
  useEffect(() => {
    if (selectedId || items.length === 0) return;
    if (typeof window !== 'undefined' && window.innerWidth <= 900) return;
    setSelectedId(items[0].extract_id);
  }, [items, selectedId]);

  useEffect(() => {
    setDetailError('');
    if (!selectedId) {
      setDetail(null);
      setDetailLoading(false);
      return;
    }
    let alive = true;
    setDetailLoading(true);
    api.extractDetail(selectedId)
      .then((data) => {
        if (!alive) return;
        setDetail(data);
        if (data.epoch) setEpoch(data.epoch);
      })
      .catch((err) => {
        if (!alive) return;
        setDetail(null);
        const detailInfo = errorDetail(err);
        if (err instanceof ApiError && detailInfo.code === 'NOT_FOUND') {
          setDetailError(`原料不存在：${selectedId}（可能已被覆盖或重抽）。`);
        } else {
          setDetailError(describeError(err));
        }
      })
      .finally(() => {
        if (alive) setDetailLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [selectedId, detailRev]);

  const selected = useMemo(
    () => items.find((item) => item.extract_id === selectedId) ?? detail?.extract ?? null,
    [items, selectedId, detail],
  );

  const runBatch = useCallback(async (
    ids: string[],
    action: string,
    options: { humanDisposition?: string; actionLabel: string; reason?: string; scope?: 'detail' | 'batch' | 'stale' },
  ) => {
    if (ids.length === 0) {
      setFeedback({ kind: 'error', text: '请先勾选或选中一条原料。' });
      return;
    }
    setBusy(options.actionLabel);
    setFeedback(null);
    try {
      const res = await api.extractsBatch({
        extract_ids: ids,
        action,
        human_disposition: options.humanDisposition ?? '',
        reason: (options.reason ?? '').trim(),
        epoch,
      });
      const dispositionNote = res.disposition_changed > 0
        ? `；改判留痕 ${res.disposition_changed} 条（disposition_changed）`
        : '';
      setFeedback({
        kind: 'ok',
        text: `${options.actionLabel}：已处理 ${res.count} 条${dispositionNote}。`,
      });
      if (!ids.includes(selectedId)) {
        // 无选中项时保留当前详情
      } else {
        setDetailRev((value) => value + 1);
      }
      setCheckedIds([]);
      if (selectedId && ids.includes(selectedId)) setReason('');
      if (options.scope === 'batch') setBatchReason('');
      setRefreshRev((value) => value + 1);
    } catch (err) {
      setFeedback({ kind: 'error', text: describeError(err) });
      if (err instanceof ApiError && err.code === 'EPOCH_MISMATCH') {
        setSelectedId('');
        setDetail(null);
        setCheckedIds([]);
        setRefreshRev((value) => value + 1);
      }
    } finally {
      setBusy('');
    }
  }, [epoch, selectedId]);

  const requestBatch = (
    ids: string[],
    action: string,
    options: { humanDisposition?: string; actionLabel: string; reason?: string; scope?: 'detail' | 'batch' | 'stale' },
  ) => {
    if (ids.length === 0) {
      setFeedback({ kind: 'error', text: '请先勾选或选中一条原料。' });
      return;
    }
    setPendingAction({
      label: options.actionLabel,
      ids,
      action,
      humanDisposition: options.humanDisposition,
      reason: options.reason ?? '',
      scope: options.scope ?? 'detail',
    });
  };

  const confirmPending = () => {
    if (!pendingAction) return;
    const current = pendingAction;
    setPendingAction(null);
    void runBatch(current.ids, current.action, {
      humanDisposition: current.humanDisposition,
      actionLabel: current.label,
      reason: current.reason,
      scope: current.scope,
    });
  };

  const runSearch = (event: FormEvent) => {
    event.preventDefault();
    setQuery(queryInput.trim());
  };

  const toggleChecked = (extractId: string) => {
    setCheckedIds((current) => (
      current.includes(extractId)
        ? current.filter((id) => id !== extractId)
        : [...current, extractId]
    ));
  };

  const allChecked = items.length > 0 && items.every((item) => checkedIds.includes(item.extract_id));
  const toggleAll = () => {
    setCheckedIds(allChecked ? [] : items.map((item) => item.extract_id));
  };

  const detailExtract = detail?.extract ?? selected;
  const dimensions = detailExtract ? buildDimensions(detailExtract) : [];
  const detailScoring = detailExtract?.scoring ?? {};
  const detailLabel = detailExtract ? machineLabel(detailExtract) : '';
  const staleNotice = String(detailExtract?.stale_notice || '');
  const sourceContent = detail?.source_content || '';
  const sourceLines = sourceContent ? sourceContent.split('\n') : [];
  const evidence = String(detailExtract?.evidence || '');
  const evidenceFirstLine = evidence.split('\n')[0]?.trim() || '';
  const payloadText = detailExtract
    ? JSON.stringify(detailExtract.payload ?? {}, null, 2)
    : '';
  const provText = detailExtract?.provenance
    ? JSON.stringify(detailExtract.provenance, null, 2)
    : '';
  const hitIndex = evidenceFirstLine
    ? sourceLines.findIndex((line) => line.includes(evidenceFirstLine))
    : -1;
  const idsFor = (allowed: string[]) => checkedIds.filter((id) => {
    const item = items.find((entry) => entry.extract_id === id);
    return item ? allowed.includes(item.status) : false;
  });
  const reviewIds = idsFor(['raw']);
  const adoptIds = idsFor(['raw', 'reviewed', 'discarded']);
  const discardIds = idsFor(['raw', 'reviewed', 'adopted']);
  const nextRawId = items.find((item) => item.extract_id !== selectedId && item.status === 'raw')?.extract_id;
  const scrollToHit = useCallback(() => {
    const pre = sourceRef.current;
    if (!pre || hitIndex < 0) return;
    const lineHeight = Number.parseFloat(window.getComputedStyle(pre).lineHeight) || 20;
    pre.scrollTop = Math.max(0, (hitIndex - 1) * lineHeight - 24);
  }, [hitIndex]);
  useEffect(() => {
    scrollToHit();
  }, [scrollToHit, selectedId]);

  const totalZero = !loading && !listError && total === 0;
  const filteredZero = !loading && !listError && total > 0 && items.length === 0;

  return (
    <section className="materials-extracts" aria-label="原料审核工作台">
      {totalZero ? (
        <div className="materials-extracts-empty materials-extracts-empty-full" role="status">
          <h3>还没有原料</h3>
          <p className="materials-empty">三步开始：上传资料 → 智能体抽取 → 人工审核。</p>
          <ol className="materials-extracts-steps">
            <li>
              <b>上传资料</b>
              <span>把业务文档放进资料库。</span>
            </li>
            <li>
              <b>智能体抽取</b>
              <span>智能体读取资料，抽取规则、流程、术语与口径。</span>
            </li>
            <li>
              <b>人工审核</b>
              <span>在这里采纳、退回或改判抽取结果。</span>
            </li>
          </ol>
          <a className="btn" href="#/materials">去资料页上传</a>
        </div>
      ) : (
      <>
      <header className="materials-extracts-head">
        <p className="materials-meta">
          共 {total} 条
          {statusCounts.raw ? ` · 待审 ${statusCounts.raw}` : ''}
          {statusCounts.stale ? ` · 已过期 ${statusCounts.stale}` : ''}
          {' '}
          <details className="materials-help">
            <summary aria-label="原料审核术语说明" title="术语说明">?</summary>
            <div className="materials-help-pop">
              <p><b>evidence</b>：原文证据摘录；<b>payload</b>：结构化的抽取字段。</p>
              <p><b>门禁</b>：必须通过的硬性检查；标签仅预填排序，不是门禁。</p>
              <p><b>留痕</b>：人工处置写入事件；<b>disposition_changed</b> 表示人工改判了机器建议。</p>
            </div>
          </details>
        </p>
        <button
          type="button"
          className="btn secondary"
          onClick={() => setRefreshRev((value) => value + 1)}
          disabled={loading}
        >
          刷新
        </button>
      </header>

      {feedback && (
        <div
          className={`materials-feedback${feedback.kind === 'error' ? ' error' : ''}`}
          role={feedback.kind === 'error' ? 'alert' : 'status'}
        >
          <span>{feedback.text}</span>
          <button
            type="button"
            aria-label="关闭提示"
            title="关闭提示"
            onClick={() => setFeedback(null)}
          >
            ×
          </button>
        </div>
      )}

      {pendingAction?.scope === 'batch' && (
        <div className="materials-confirm" role="alert">
          <span>
            确认「{pendingAction.label}」
            {pendingAction.ids.length > 1 ? ` ${pendingAction.ids.length} 条` : ` ${pendingAction.ids[0]}`}
            ？{pendingAction.reason.trim()
              ? `理由：${pendingAction.reason.trim()}`
              : '未填理由'}
            {pendingAction.label.includes('改判') || pendingAction.label.includes('丢弃')
              ? '；改判会留痕。'
              : ''}
          </span>
          <button
            type="button"
            className="btn"
            ref={confirmRef}
            disabled={busy !== ''}
            onClick={confirmPending}
          >
            {busy ? '处理中…' : '确认执行'}
          </button>
          <button type="button" className="btn secondary" onClick={() => setPendingAction(null)}>
            取消
          </button>
        </div>
      )}

      <div className="materials-extracts-toolbar">
        <div className="materials-extracts-filters" role="group" aria-label="五态筛选">
          {STATUS_FILTERS.map((filter) => (
            <button
              key={filter.value || 'all'}
              type="button"
              data-status={filter.value || 'all'}
              aria-label={`筛选状态 ${filter.label}`}
              aria-pressed={statusFilter === filter.value}
              className={`materials-extract-filter${statusFilter === filter.value ? ' active' : ''}`}
              onClick={() => changeStatusFilter(filter.value)}
            >
              {filter.label}
              {filter.value && statusCounts[filter.value] ? ` ${statusCounts[filter.value]}` : ''}
            </button>
          ))}
        </div>
        <form className="materials-search" onSubmit={runSearch}>
          <input
            aria-label="搜索原料"
            placeholder="搜编号 / 分类 / 证据 / 字段"
            value={queryInput}
            onChange={(event) => setQueryInput(event.target.value)}
          />
          <button className="btn" type="submit" disabled={loading}>搜索</button>
        </form>
        <label className="materials-extracts-category">
          <span>分类</span>
          <select
            aria-label="分类筛选"
            value={categoryFilter}
            onChange={(event) => setCategoryFilter(event.target.value)}
          >
            <option value="">全部</option>
            <option value="rule">规则 rule</option>
            <option value="process">流程 process</option>
            <option value="terminology">术语 terminology</option>
            <option value="caliber">口径 caliber</option>
          </select>
        </label>
        <span className="materials-meta">
          推荐 {labelCounts['推荐入库'] ?? 0} · 需审 {labelCounts['需人工判断'] ?? 0} · 不建议{' '}
          {labelCounts['不建议入库'] ?? 0}
        </span>
      </div>

      {items.length > 0 && (
      <div className="materials-extracts-batch" role="group" aria-label="批量流转">
        <label className="materials-extracts-checkall">
          <input
            type="checkbox"
            aria-label="全选原料"
            checked={allChecked}
            onChange={toggleAll}
          />
          全选
        </label>
        <span className="materials-meta">已选 {checkedIds.length} 条</span>
        {checkedIds.length > 0 && (
          <>
        <input
          className="materials-batch-reason"
          aria-label="批量处置理由"
          placeholder="批量理由（选填）"
          value={batchReason}
          onChange={(event) => setBatchReason(event.target.value)}
        />
        <button
          type="button"
          className="btn secondary"
          disabled={busy !== '' || loading || reviewIds.length === 0}
          title={reviewIds.length === 0 ? '所选条目没有待审项' : ''}
          onClick={() => requestBatch(reviewIds, 'reviewed', {
            actionLabel: '批量标记已审核', reason: batchReason, scope: 'batch',
          })}
        >
          {busy === '批量标记已审核' ? '处理中…' : '批量标记已审核'}
        </button>
        <button
          type="button"
          className="btn"
          disabled={busy !== '' || loading || adoptIds.length === 0}
          title={adoptIds.length === 0 ? '所选条目都已采纳' : ''}
          onClick={() => requestBatch(adoptIds, 'adopted', {
            humanDisposition: '通过', actionLabel: '批量采纳', reason: batchReason, scope: 'batch',
          })}
        >
          {busy === '批量采纳' ? '处理中…' : '批量采纳'}
        </button>
        <button
          type="button"
          className="btn secondary"
          disabled={busy !== '' || loading || discardIds.length === 0}
          title={discardIds.length === 0 ? '所选条目都已丢弃' : ''}
          onClick={() => requestBatch(discardIds, 'discarded', {
            humanDisposition: '拒绝', actionLabel: '批量丢弃', reason: batchReason, scope: 'batch',
          })}
        >
          {busy === '批量丢弃' ? '处理中…' : '批量丢弃'}
        </button>
          </>
        )}
        {checkedIds.length > 0 && (
          <button type="button" className="btn link" onClick={() => setCheckedIds([])}>
            清空选择
          </button>
        )}
      </div>
      )}

      <div className={`materials-extracts-layout${selectedId ? ' has-selection' : ''}`}>
        <aside className="materials-side panel" aria-label="原料审核列表">
          {loading && items.length === 0 && (
            <p className="materials-muted">正在读取原料草稿…</p>
          )}
          {listError && (
            <div className="materials-error" role="alert">
              {listError}
              <button
                type="button"
                className="btn link"
                onClick={() => setRefreshRev((value) => value + 1)}
              >
                重试
              </button>
            </div>
          )}
          {filteredZero && (
            <div className="materials-extracts-empty materials-extracts-filtered-empty">
              <p className="materials-empty">当前筛选无结果</p>
              <button type="button" className="btn secondary" onClick={clearFilters}>
                清除筛选
              </button>
            </div>
          )}
          <div className="materials-extracts-list">
            {items.map((item) => {
              const label = machineLabel(item);
              const tone = labelTone(label);
              const score = compositeOf(item);
              const checked = checkedIds.includes(item.extract_id);
              return (
                <div
                  key={item.extract_id}
                  className={`materials-extracts-item${selectedId === item.extract_id ? ' active' : ''}`}
                  data-extract-id={item.extract_id}
                  onClick={() => setSelectedId(item.extract_id)}
                >
                  <input
                    type="checkbox"
                    className="materials-extracts-check"
                    aria-label={`选择 ${item.extract_id}`}
                    checked={checked}
                    onClick={(event) => event.stopPropagation()}
                    onChange={() => toggleChecked(item.extract_id)}
                  />
                  <button
                    type="button"
                    className="materials-extracts-item-main"
                    aria-pressed={selectedId === item.extract_id}
                    onClick={(event) => { event.stopPropagation(); setSelectedId(item.extract_id); }}
                  >
                    <span className="materials-extracts-item-top">
                      <code>{item.extract_id}</code>
                      <span className="materials-badge">{categoryLabel(item.category)}</span>
                      <span className={`materials-badge status-${item.status}`}>
                        {statusLabel(item.status)}
                      </span>
                      <span className={`materials-extract-score${score === null ? ' empty' : ''}`}>
                        {score === null ? '未评分' : score.toFixed(1)}
                      </span>
                    </span>
                    <span className="materials-extracts-item-meta">
                      <span className={`materials-extract-label ${tone}`}>{label}</span>
                      {item.human_disposition && (
                        <span className="materials-meta">人工：{humanActionLabel(item.human_disposition)}</span>
                      )}
                      {item.scoring?.missing_companion && (
                        <span
                          className="materials-extract-missing"
                          title="D4/D5 未评，合成分只由 D1–D3 归一，强制需人工判断"
                        >
                          缺 D4/D5
                        </span>
                      )}
                      {item.evidence_located === false && (
                        <span className="materials-badge warn">未在原文定位</span>
                      )}
                      <span className="materials-meta">{sourceDocText(item)}</span>
                    </span>
                    <span className="materials-extracts-evidence">{item.evidence}</span>
                    {item.stale_notice && (
                      <span className="materials-extract-stale-notice">{item.stale_notice}</span>
                    )}
                  </button>
                </div>
              );
            })}
          </div>
        </aside>

        <section className="materials-detail materials-extracts-detail panel" aria-label="原料详情">
          {!selectedId ? (
            <p className="materials-empty">
              {items.length === 0
                ? '当前筛选无结果，可清除筛选查看全部原料。'
                : '从列表选择一条原料，左侧看原文，右侧看抽取结果。'}
            </p>
          ) : detailLoading && !detailExtract ? (
            <p className="materials-muted">正在读取原料详情…</p>
          ) : detailError ? (
            <div className="materials-error" role="alert">{detailError}</div>
          ) : detailExtract ? (
            <>
              <div className="materials-detail-scroll">
              <header className="materials-detail-head">
                <div>
                  <button
                    type="button"
                    className="btn link materials-back"
                    onClick={() => setSelectedId('')}
                  >
                    ← 返回列表
                  </button>
                  <h3>
                    <code>{detailExtract.extract_id}</code>{' '}
                    {categoryLabel(detailExtract.category)}
                  </h3>
                  <p className="materials-meta">
                    状态：{statusLabel(detailExtract.status)} · 来源{' '}
                    <a
                      className="materials-source-link"
                      href={`#materials/${sourceFileId(detailExtract)}`}
                    >
                      <code>{sourceDocText(detailExtract)}</code>
                    </a>
                    {detail?.material ? ` · ${detail.material.filename}` : ''}
                  </p>
                </div>
                <div className="materials-detail-head-badges">
                  <span className={`materials-extract-label ${labelTone(detailLabel)}`}>
                    {detailLabel}
                    {typeof detailScoring.composite === 'number'
                      ? ` · ${detailScoring.composite.toFixed(1)} 分`
                      : ''}
                  </span>
                  {detailExtract.evidence_located === false && (
                    <span className="materials-badge warn">未在原文定位</span>
                  )}
                  {nextRawId && (
                    <button
                      type="button"
                      className="btn link materials-next-pending"
                      onClick={() => setSelectedId(nextRawId)}
                    >
                      下一条待审 →
                    </button>
                  )}
                </div>
              </header>

              {staleNotice && (
                <div className="materials-extract-stale" role="alert">
                  <span>{staleNotice}</span>
                  {(detailExtract.status === 'stale' || detailExtract.source_changed) && (
                    <>
                    <label className="field">
                      <span className="field-label">处置理由（选填）</span>
                      <input
                        aria-label="处置理由"
                        placeholder="例如：源文已修订，原抽取仍适用"
                        value={reason}
                        onChange={(event) => setReason(event.target.value)}
                      />
                    </label>
                    <div className="materials-extract-stale-actions">
                      <button
                        type="button"
                        className="btn secondary"
                        disabled={busy !== ''}
                        onClick={() => requestBatch([detailExtract.extract_id], '重新抽取', {
                          actionLabel: '重抽覆盖', reason, scope: 'stale',
                        })}
                      >
                        {busy === '重抽覆盖' ? '处理中…' : '重抽覆盖'}
                      </button>
                      <button
                        type="button"
                        className="btn secondary"
                        disabled={busy !== ''}
                        onClick={() => requestBatch([detailExtract.extract_id], '确认仍有效', {
                          humanDisposition: '确认仍有效',
                          actionLabel: '确认仍有效',
                          reason,
                          scope: 'stale',
                        })}
                      >
                        {busy === '确认仍有效' ? '处理中…' : '确认仍有效'}
                      </button>
                      <button
                        type="button"
                        className="btn secondary"
                        disabled={busy !== ''}
                        onClick={() => requestBatch([detailExtract.extract_id], '不再适用', {
                          humanDisposition: '拒绝',
                          actionLabel: '不再适用',
                          reason,
                          scope: 'stale',
                        })}
                      >
                        {busy === '不再适用' ? '处理中…' : '不再适用'}
                      </button>
                    </div>
                    {pendingAction?.scope === 'stale' && (
                      <div className="materials-confirm" role="alert">
                        <span>
                          确认「{pendingAction.label}」{pendingAction.ids[0]}？
                          {pendingAction.reason.trim() ? `理由：${pendingAction.reason.trim()}` : '未填理由'}
                        </span>
                        <button
                          type="button"
                          className="btn"
                          ref={confirmRef}
                          disabled={busy !== ''}
                          onClick={confirmPending}
                        >
                          {busy ? '处理中…' : '确认执行'}
                        </button>
                        <button type="button" className="btn secondary" onClick={() => setPendingAction(null)}>
                          取消
                        </button>
                      </div>
                    )}
                    </>
                  )}
                </div>
              )}

              <section className="materials-extract-dims" aria-label="五维评分明细">
                <h4>五维评分明细（分数 + 依据）</h4>
                <p className="materials-meta">
                  合成分{' '}
                  {typeof detailScoring.composite === 'number'
                    ? detailScoring.composite.toFixed(1)
                    : '—'}
                  {detailScoring.missing_companion
                    ? ' · 缺少伴生分（D4/D5 未评），按剩余维度归一并强制「需人工判断」'
                    : ''}
                </p>
                <div className="materials-extract-dim-grid">
                  {dimensions.map((dim) => (
                    <div key={dim.key} className="materials-extract-dim" data-dim={dim.key}>
                      <div className="materials-extract-dim-head">
                        <b>{dim.key} {dim.name}</b>
                        <span>{dim.score === null ? '未评' : dim.score.toFixed(1)}</span>
                      </div>
                      <p className="materials-meta">
                        依据：{dim.basis || (dim.score === null ? '未评（缺少伴生分）' : '纯规则计算')}
                        {dim.located === true ? ' · 依据可定位' : ''}
                        {dim.located === false ? ' · 依据未在原文定位' : ''}
                        {typeof dim.confidence === 'number'
                          ? ` · 置信度 ${dim.confidence.toFixed(2)}`
                          : ''}
                        {dim.inherited ? ' · 资料级预计算继承' : ''}
                      </p>
                    </div>
                  ))}
                </div>
              </section>

              <div className="materials-extract-compare">
                <article className="materials-extract-pane">
                  <div className="materials-pane-head">
                    <h4>evidence 原文 ⇄ 来源资料</h4>
                    {hitIndex >= 0 && (
                      <button type="button" className="btn link" onClick={scrollToHit}>
                        定位到第 {hitIndex + 1} 行
                      </button>
                    )}
                  </div>
                  <blockquote className="materials-extract-quote">{evidence}</blockquote>
                  {sourceLines.length > 0 ? (
                    <pre className="materials-source materials-extract-source" ref={sourceRef}>
                      {sourceLines.map((line, index) => {
                        const hit = evidenceFirstLine && line.includes(evidenceFirstLine);
                        return (
                          <span key={index} className={hit ? 'evidence-hit' : undefined}>
                            {String(index + 1).padStart(3, ' ')} | {line}
                            {'\n'}
                          </span>
                        );
                      })}
                    </pre>
                  ) : (
                    <p className="materials-muted">来源资料正文不可用。</p>
                  )}
                </article>
                <article className="materials-extract-pane">
                  <h4>payload（结构化字段）</h4>
                  <pre className="materials-source">{payloadText}</pre>
                  {provText && (
                    <details className="materials-extract-provenance">
                      <summary>provenance（抽取溯源）</summary>
                      <pre className="materials-source">{provText}</pre>
                    </details>
                  )}
                </article>
              </div>

              </div>

              {['raw', 'reviewed', 'adopted', 'discarded'].includes(detailExtract.status) && (
                <div className="materials-detail-actionbar">
                  {pendingAction?.scope === 'detail' ? (
                    <div className="materials-confirm" role="alert">
                      <span>
                        确认「{pendingAction.label}」{pendingAction.ids[0]}？
                        {pendingAction.reason.trim() ? `理由：${pendingAction.reason.trim()}` : '未填理由'}
                        {pendingAction.label.includes('改判') || pendingAction.label.includes('丢弃')
                          ? '；改判会留痕。'
                          : ''}
                      </span>
                      <button
                        type="button"
                        className="btn"
                        ref={confirmRef}
                        disabled={busy !== ''}
                        onClick={confirmPending}
                      >
                        {busy ? '处理中…' : '确认执行'}
                      </button>
                      <button type="button" className="btn secondary" onClick={() => setPendingAction(null)}>
                        取消
                      </button>
                    </div>
                  ) : (
                    <>
                      <div className="materials-actionbar-row">
                        <label className="field materials-action-reason">
                          <span className="field-label">处置理由（选填，改判时写入事件）</span>
                          <input
                            aria-label="处置理由"
                            placeholder="例如：人工判断价值高 / 与现行制度冲突"
                            value={reason}
                            onChange={(event) => setReason(event.target.value)}
                          />
                        </label>
                        <div className="materials-detail-actions">
                          {detailExtract.status === 'raw' && (
                            <button
                              type="button"
                              className="btn secondary"
                              disabled={busy !== ''}
                              onClick={() => requestBatch([detailExtract.extract_id], 'reviewed', {
                                humanDisposition: 'reviewed', actionLabel: '标记已审核', reason, scope: 'detail',
                              })}
                            >
                              {busy === '标记已审核' ? '处理中…' : '标记已审核'}
                            </button>
                          )}
                          {(detailExtract.status === 'raw' || detailExtract.status === 'reviewed') && (
                            <button
                              type="button"
                              className="btn"
                              disabled={busy !== ''}
                              onClick={() => requestBatch([detailExtract.extract_id], 'adopted', {
                                humanDisposition: '通过', actionLabel: '采纳', reason, scope: 'detail',
                              })}
                            >
                              {busy === '采纳' ? '处理中…' : '采纳'}
                            </button>
                          )}
                          {(detailExtract.status === 'raw' || detailExtract.status === 'reviewed') && (
                            <button
                              type="button"
                              className="btn secondary"
                              disabled={busy !== ''}
                              onClick={() => requestBatch([detailExtract.extract_id], 'discarded', {
                                humanDisposition: '拒绝', actionLabel: '丢弃', reason, scope: 'detail',
                              })}
                            >
                              {busy === '丢弃' ? '处理中…' : '丢弃'}
                            </button>
                          )}
                          {detailExtract.status === 'adopted' && (
                            <button
                              type="button"
                              className="btn secondary"
                              disabled={busy !== '' || !reason.trim()}
                              title={reason.trim() ? '' : '改判丢弃需填写理由'}
                              onClick={() => requestBatch([detailExtract.extract_id], 'discarded', {
                                humanDisposition: '拒绝', actionLabel: '改判丢弃', reason, scope: 'detail',
                              })}
                            >
                              {busy === '改判丢弃' ? '处理中…' : '改判丢弃（需理由）'}
                            </button>
                          )}
                          {detailExtract.status === 'discarded' && (
                            <button
                              type="button"
                              className="btn secondary"
                              disabled={busy !== ''}
                              onClick={() => requestBatch([detailExtract.extract_id], 'adopted', {
                                humanDisposition: '通过', actionLabel: '改判采纳', reason, scope: 'detail',
                              })}
                            >
                              {busy === '改判采纳' ? '处理中…' : '改判采纳'}
                            </button>
                          )}
                        </div>
                      </div>
                      <p className="materials-action-hint">
                        标记已审核只记「已读」；采纳 / 丢弃决定是否入库；改判会留痕。
                      </p>
                    </>
                  )}
                </div>
              )}
            </>
          ) : (
            <p className="materials-empty">未找到该原料。</p>
          )}
        </section>
      </div>
      </>
      )}
    </section>
  );
}
