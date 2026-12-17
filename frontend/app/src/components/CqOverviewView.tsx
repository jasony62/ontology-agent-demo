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
  /** #641 P1-5：题量与上次回归通过率（分母为 0 时传 null → 显示「—」） */
  total?: number | null;
  passRate?: number | null;
  lastRunAt?: string;
  /** 部分数据没取到：给一个就地重试，而不是把失败显示成 0 */
  partial?: boolean;
  onRetry?: () => void;
  suite: string;
  /** 原始题集 ID，仅放 title，不裸露在正文 */
  suiteRaw?: string;
  /** 题集来源（本体播种 / 来源未记录等） */
  suiteSource?: string;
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
 * CQ 概览（#389 / #641 P1-5）：整宽四段——四个 KPI 横条、本轮结论、题集清单、下一步。
 * 漏斗、交付条件、题目列表、详情全部留在「题目」视图，这里不出现。
 */
export default function CqOverviewView({
  loading = false, delivery, pending, unanchored, failed, total = null,
  passRate = null, lastRunAt, partial = false, onRetry,
  suite, suiteRaw, suiteSource, domainLabel, evaluatedAt,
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
    || '还没有评估结论：去「题目」发起评估，或先处理下面的待办。';
  const primaryLabel = pending == null
    ? '去看训练现场'
    : pending > 0
      ? `处理待裁定（${pending}）`
      : delivery?.ready
        ? '去题目视图看题库'
        : '去题目视图处理未达线';
  const primary = pending != null && pending > 0 ? onGoTraining : onGoCases;
  const stat = (value: number | null | undefined) => (value == null ? '—' : value);
  const passRateText = passRate == null ? '—' : `${Math.round(passRate * 100)}%`;

  return (
    <section className="cq-overview" aria-label="CQ 概览">
      {/* 1. 四个 KPI 横条（整宽，不嵌套卡片） */}
      <div className="cq-overview-stats" aria-label="CQ 关键数字">
        <button
          type="button"
          className="cq-overview-stat"
          onClick={onGoCases}
          title="当前题集总题量"
        >
          <b>{stat(total)}</b><span>题量</span>
        </button>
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
          onClick={onGoTraining}
          title={lastRunAt ? `上次回归 ${lastRunAt}` : '尚无回归记录'}
        >
          <b>{passRateText}</b>
          <span>上次回归通过率{lastRunAt ? ` · ${lastRunAt}` : ''}</span>
        </button>
      </div>

      {/* 2. 本轮结论 */}
      <section className="cq-overview-section cq-overview-conclusion" aria-label="本轮结论">
        <h3>本轮结论</h3>
        <p className={`cq-overview-verdict${delivery?.ready ? ' is-ready' : ''}`}>{verdict}</p>
        {failed != null && (
          <p className="guide-muted cq-overview-failed">
            {failed > 0 ? `回归未通过 ${failed} 题；` : '回归无未通过题；'}
            {delivery?.missing_questions != null
              ? `距交付线还差 ${delivery.missing_questions} 题。`
              : ''}
          </p>
        )}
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
      </section>

      {/* 3. 题集清单：名称 / 题数 / 更新时间 / 来源 */}
      <section className="cq-overview-section cq-overview-suites" aria-label="题集清单">
        <h3>题集清单</h3>
        <div className="cq-overview-table-wrap">
          <table className="cq-overview-table">
            <thead>
              <tr>
                <th>名称</th>
                <th>题数</th>
                <th>更新时间</th>
                <th>来源</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td>
                  <code className="cq-id" title={suiteRaw || suite}>{suite}</code>
                  {!provenanceKnown && (
                    <span className="cq-badge warn" title="这份题集没有播种来源记录（早于来源校验功能）">来源未记录</span>
                  )}
                </td>
                <td>{stat(total)}</td>
                <td>{updatedAt || '—'}</td>
                <td>{suiteSource || (provenanceKnown ? '本体播种' : '来源未记录')}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>

      {/* 4. 下一步（原卡片元信息移到这里，不丢） */}
      <section className="cq-overview-section cq-overview-next" aria-label="下一步">
        <h3>下一步</h3>
        <p className="cq-overview-next-hint">
          {pending != null && pending > 0
            ? `先到训练现场处理 ${pending} 题待裁定，再回题目视图评估。`
            : delivery?.ready
              ? '本轮达到交付线：可到题目视图导出评审包，或查看训练时间线。'
              : '到题目视图补断言并处理未达线题目，再发起评估。'}
        </p>
        <div className="cq-overview-next-actions">
          <button type="button" className="btn secondary" onClick={onGoCases}>去题目</button>
          <button type="button" className="btn secondary" onClick={onGoTraining}>去训练</button>
        </div>
        <p className="guide-muted cq-overview-source cq-meta">
          当前题集：<code className="cq-id" title={suiteRaw || suite}>{suite}</code>
          {!provenanceKnown && (
            <span className="cq-badge warn" title="这份题集没有播种来源记录（早于来源校验功能）">来源未记录</span>
          )}
          {updatedAt ? `（题集更新于 ${updatedAt}，含导入 / 编辑时间）` : ''}
          {' '}· 当前领域：<b>{domainLabel}</b>
          {loadedAt ? ` · 本体加载于 ${loadedAt}（服务启动时间）` : ''}
          {evaluatedAt ? ` · 上次评估 ${evaluatedAt}` : ' · 尚无评估记录'}
        </p>
      </section>
    </section>
  );
}
