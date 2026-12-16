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
  if (raw === '通过') return '采纳';
  if (raw === '拒绝') return '丢弃';
  return raw;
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

export default function ExtractionWorkbench() {
  const [items, setItems] = useState<ExtractionItem[]>([]);
  const [epoch, setEpoch] = useState('');
  const [statusCounts, setStatusCounts] = useState<Record<string, number>>({});
  const [labelCounts, setLabelCounts] = useState<Record<string, number>>({});
  const [loading, setLoading] = useState(true);
  const [listError, setListError] = useState('');

  const [statusFilter, setStatusFilter] = useState('');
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
  } | null>(null);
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
      setItems(res.extracts ?? []);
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

  // 切条目时清空理由，避免把上一条的处置理由带到下一条。
  useEffect(() => {
    setReason('');
    setPendingAction(null);
  }, [selectedId]);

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
    options: { humanDisposition?: string; actionLabel: string; reason?: string },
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
      setReason('');
      setBatchReason('');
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
    options: { humanDisposition?: string; actionLabel: string; reason?: string },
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
  const scrollToHit = useCallback(() => {
    const pre = sourceRef.current;
    if (!pre || hitIndex < 0) return;
    const lineHeight = Number.parseFloat(window.getComputedStyle(pre).lineHeight) || 20;
    pre.scrollTop = Math.max(0, (hitIndex - 1) * lineHeight - 24);
  }, [hitIndex]);
  useEffect(() => {
    scrollToHit();
  }, [scrollToHit, selectedId]);

  return (
    <section className="materials-extracts" aria-label="原料审核工作台">
      <header className="materials-extracts-head">
        <p className="materials-meta">
          共 {items.length} 条
          {statusCounts.raw ? ` · 待审 ${statusCounts.raw}` : ''}
          {statusCounts.stale ? ` · 已过期 ${statusCounts.stale}` : ''}
          {' · '}
          标签仅预填排序，不是门禁；人工可改判并留痕（
          <code>disposition_changed</code>）。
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

      {pendingAction && (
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
          <button type="button" className="btn" disabled={busy !== ''} onClick={confirmPending}>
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
              onClick={() => setStatusFilter(filter.value)}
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
          disabled={busy !== '' || checkedIds.length === 0}
          onClick={() => requestBatch(checkedIds, 'reviewed', {
            actionLabel: '批量标记已审核', reason: batchReason,
          })}
        >
          {busy === '批量标记已审核' ? '处理中…' : '批量标记已审核'}
        </button>
        <button
          type="button"
          className="btn"
          disabled={busy !== '' || checkedIds.length === 0}
          onClick={() => requestBatch(checkedIds, 'adopted', {
            humanDisposition: '通过', actionLabel: '批量采纳', reason: batchReason,
          })}
        >
          {busy === '批量采纳' ? '处理中…' : '批量采纳'}
        </button>
        <button
          type="button"
          className="btn secondary"
          disabled={busy !== '' || checkedIds.length === 0}
          onClick={() => requestBatch(checkedIds, 'discarded', {
            humanDisposition: '拒绝', actionLabel: '批量丢弃', reason: batchReason,
          })}
        >
          {busy === '批量丢弃' ? '处理中…' : '批量丢弃'}
        </button>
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
          {!loading && !listError && items.length === 0 && (
            <p className="materials-empty">
              还没有原料。先到 <a href="#materials">资料页</a> 上传资料，再让智能体经{' '}
              <code>ontology_extract</code> 读取、用 <code>extraction_save</code> 保存抽取结果。
            </p>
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
                  role="button"
                  tabIndex={0}
                  onClick={() => setSelectedId(item.extract_id)}
                  onKeyDown={(event) => {
                    if (event.key === 'Enter' || event.key === ' ') {
                      event.preventDefault();
                      setSelectedId(item.extract_id);
                    }
                  }}
                >
                  <div className="materials-extracts-item-top">
                    <input
                      type="checkbox"
                      aria-label={`选择 ${item.extract_id}`}
                      checked={checked}
                      onClick={(event) => event.stopPropagation()}
                      onKeyDown={(event) => event.stopPropagation()}
                      onChange={() => toggleChecked(item.extract_id)}
                    />
                    <code>{item.extract_id}</code>
                    <span className="materials-badge">{categoryLabel(item.category)}</span>
                    <span className={`materials-badge status-${item.status}`}>
                      {statusLabel(item.status)}
                    </span>
                    <span className={`materials-extract-score${score === null ? ' empty' : ''}`}>
                      {score === null ? '未评分' : score.toFixed(1)}
                    </span>
                  </div>
                  <div className="materials-extracts-item-meta">
                    <span className={`materials-extract-label ${tone}`}>{label}</span>
                    {item.human_disposition && (
                      <span className="materials-meta">人工：{humanActionLabel(item.human_disposition)}</span>
                    )}
                    {item.scoring?.missing_companion && (
                      <span className="materials-extract-missing">缺 D4/D5</span>
                    )}
                    {item.evidence_located === false && (
                      <span className="materials-badge warn">未在原文定位</span>
                    )}
                    <span className="materials-meta">{sourceDocText(item)}</span>
                  </div>
                  <p className="materials-extracts-evidence">{item.evidence}</p>
                  {item.stale_notice && (
                    <p className="materials-extract-stale-notice">{item.stale_notice}</p>
                  )}
                </div>
              );
            })}
          </div>
        </aside>

        <section className="materials-detail panel" aria-label="原料详情">
          {!selectedId ? (
            <p className="materials-empty">
              {items.length === 0
                ? '还没有可审核的原料。'
                : '从左侧选择一条原料查看 evidence 原文与 payload 左右对照。'}
            </p>
          ) : detailLoading && !detailExtract ? (
            <p className="materials-muted">正在读取原料详情…</p>
          ) : detailError ? (
            <div className="materials-error" role="alert">{detailError}</div>
          ) : detailExtract ? (
            <>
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
                          actionLabel: '重抽覆盖', reason,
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
                        })}
                      >
                        {busy === '不再适用' ? '处理中…' : '不再适用'}
                      </button>
                    </div>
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

              {['raw', 'reviewed', 'adopted', 'discarded'].includes(detailExtract.status) && (
                <div className="materials-extracts-actions">
                  <label className="field">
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
                          humanDisposition: 'reviewed', actionLabel: '标记已审核', reason,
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
                          humanDisposition: '通过', actionLabel: '采纳', reason,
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
                          humanDisposition: '拒绝', actionLabel: '丢弃', reason,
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
                          humanDisposition: '拒绝', actionLabel: '改判丢弃', reason,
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
                          humanDisposition: '通过', actionLabel: '改判采纳', reason,
                        })}
                      >
                        {busy === '改判采纳' ? '处理中…' : '改判采纳'}
                      </button>
                    )}
                  </div>
                </div>
              )}
            </>
          ) : (
            <p className="materials-empty">未找到该原料。</p>
          )}
        </section>
      </div>
    </section>
  );
}
