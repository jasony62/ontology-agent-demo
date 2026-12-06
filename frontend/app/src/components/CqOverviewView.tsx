interface DeliveryView {
  verdict?: string;
  ready?: boolean;
  missing_questions?: number;
  unanchored_questions?: number;
  failed_questions?: number;
}

interface Props {
  /** 首次加载：先给骨架，不要把「未知」渲染成 0 */
  loading?: boolean;
  delivery: DeliveryView | null;
  /** null = 还没取到 / 取数失败，不是「0 件」 */
  pending: number | null;
  unanchored: number | null;
  failed: number | null;
  /** 部分数据没取到：给一个就地重试，而不是把失败显示成 0 */
  partial?: boolean;
  onRetry?: () => void;
  suite: string;
  domainLabel: string;
  evaluatedAt?: string;
  updatedAt?: string;
  loadedAt?: string;
  provenanceKnown?: boolean;
  onGoCases: () => void;
  onGoTraining: () => void;
  /** 点数字直接带着同一个缺口筛选进题目页，而不是只切 tab。 */
  onGapCases?: (gap: string) => void;
}

/**
 * CQ 概览（#389）：首屏只回答「现在到哪一步、下一步点哪」。
 * 漏斗、交付条件、题目列表、详情全部留在「题目」视图，这里不出现。
 */
export default function CqOverviewView({
  loading = false, delivery, pending, unanchored, failed, partial = false, onRetry,
  suite, domainLabel, evaluatedAt,
  updatedAt, loadedAt, provenanceKnown = true, onGoCases, onGoTraining, onGapCases,
}: Props) {
  if (loading) {
    return (
      <section className="cq-overview" aria-label="CQ 概览" aria-busy="true">
        <div className="cq-overview-loading" role="status">
          <div className="cq-skeleton-line" />
          <div className="cq-skeleton-line short" />
          <p className="guide-muted">正在读取 CQ 集…</p>
        </div>
      </section>
    );
  }
  const verdict = delivery?.verdict
    || '还没有评估结论：去「题目」跑一轮评估，或先处理下面的待办。';
  const primaryLabel = pending == null
    ? '去看训练现场'
    : pending > 0
      ? `处理待裁定（${pending}）`
      : delivery?.ready
        ? '去题目视图看题库'
        : '去题目视图处理未达线';
  const primary = pending != null && pending > 0 ? onGoTraining : onGoCases;
  const stat = (value: number | null) => (value == null ? '—' : value);

  return (
    <section className="cq-overview" aria-label="CQ 概览">
      <p className={`cq-overview-verdict${delivery?.ready ? ' is-ready' : ''}`}>{verdict}</p>
      {partial && (
        <p className="cq-overview-partial" role="status">
          部分数据未取到
          {onRetry && (
            <button type="button" className="btn link" onClick={onRetry}>重试</button>
          )}
        </p>
      )}
      <div className="cq-overview-actions">
        <button type="button" className="btn" onClick={primary}>{primaryLabel}</button>
      </div>
      <div className="cq-overview-stats">
        <button
          type="button"
          className="cq-overview-stat"
          onClick={onGoTraining}
          title={pending == null ? '待裁定状态未知：部分数据未取到' : undefined}
        >
          <b>{stat(pending)}</b><span>待裁定</span>
        </button>
        <button
          type="button"
          className="cq-overview-stat"
          onClick={() => (unanchored != null && unanchored > 0 && onGapCases
            ? onGapCases('未锚定')
            : onGoCases())}
          title={unanchored == null ? '题集数据未取到' : '只看没对上本体的题'}
        >
          <b>{stat(unanchored)}</b><span>未对上本体</span>
        </button>
        <button
          type="button"
          className="cq-overview-stat"
          onClick={() => (failed != null && failed > 0 && onGapCases
            ? onGapCases('未通过')
            : onGoCases())}
          title={failed == null ? '还没有可用的评估结论' : '只看回归未通过的题'}
        >
          <b>{stat(failed)}</b><span>回归未通过</span>
        </button>
      </div>
      <p className="guide-muted cq-overview-source cq-meta">
        当前题集：<code className="cq-id">{suite}</code>
        {!provenanceKnown && (
          <span className="cq-badge warn" title="这份题集没有播种来源记录（早于来源校验功能）">来源未记录</span>
        )}
        {updatedAt ? `（题集更新于 ${updatedAt}，含导入 / 编辑时间）` : ''}
        {' '}· 当前领域：<b>{domainLabel}</b>
        {loadedAt ? ` · 本体加载于 ${loadedAt}（服务启动时间）` : ''}
        {evaluatedAt ? ` · 上次评估 ${evaluatedAt}` : ' · 尚无评估记录'}
      </p>
    </section>
  );
}
