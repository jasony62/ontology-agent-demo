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
  /** #650 P0-1：上次批次日期（MM-DD），只用于历史口径展示 */
  lastRunDate?: string;
  /** #646 P0-2：上次批次的通过题数 / 总题数；本轮是否已评估 */
  lastRunPass?: number | null;
  lastRunTotal?: number | null;
  roundEvaluated?: boolean;
  /** 可交付 / 目标 / 可交付题（用于术语表锚点与当前值） */
  graduated?: number;
  target?: number;
  answerable?: number;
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
 * CQ 概览（#389 / #641 P1-5 / #646 P0-2 / #647 P1-3）：整宽四段——
 * 四个 KPI 横条、本轮结论、题集清单、下一步，加四行折叠术语表。
 * 漏斗、交付条件、题目列表、详情全部留在「题目」视图，这里不出现。
 */
export default function CqOverviewView({
  loading = false, delivery, pending, unanchored, failed, total = null,
  passRate = null, lastRunAt, lastRunDate, lastRunPass = null, lastRunTotal = null,
  roundEvaluated = false,
  graduated = 0, target = 0, answerable = 0,
  partial = false, onRetry,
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
  const stat = (value: number | null | undefined) => (value == null ? '—' : value);
  const passRateText = passRate == null ? '—' : `${Math.round(passRate * 100)}%`;
  // #650 P0-1：0% 只在 fresh 且分母 > 0 时出现；未评估本轮主数字显示「—」。
  const roundRateText = roundEvaluated && passRate != null ? passRateText : '—';
  const roundNote = roundEvaluated
    ? (lastRunPass != null && lastRunTotal != null
      ? `本轮 ${lastRunPass}/${lastRunTotal}`
      : '本轮已评估')
    : '本轮未评估';
  // #650 验收硬门槛：0% 只在 fresh 且分母 > 0 时出现；无数据显示「—」，未评估的历史 0% 不显示。
  const historyRateText = passRate == null
    ? '—'
    : (roundEvaluated || passRate > 0 ? passRateText : null);
  const lastBatchText = `上次批次 ${stat(lastRunPass)}/${stat(lastRunTotal)}`
    + (historyRateText ? ` · ${historyRateText}` : '')
    + (lastRunDate ? ` · ${lastRunDate}` : '');

  return (
    <section className="cq-overview" aria-label="CQ 概览">
      {/* 1. 四个 KPI 横条（整宽，不嵌套卡片）；每个数字旁有定义锚点 */}
      <div className="cq-overview-stats" aria-label="CQ 关键数字">
        <div className="cq-overview-stat-cell">
          <button
            type="button"
            className="cq-overview-stat"
            onClick={onGoCases}
            title="当前题集总题量"
          >
            <b>{stat(total)}</b><span>题量</span>
          </button>
          <a className="cq-overview-stat-def" href="#cq-term-deliverable" title="题量 / 可交付的定义">定义</a>
        </div>
        <div className="cq-overview-stat-cell">
          <button
            type="button"
            className="cq-overview-stat"
            onClick={onGoTraining}
            title={pending == null ? '待裁定状态未知：部分数据未取到' : undefined}
          >
            <b>{stat(pending)}</b><span>待裁定</span>
          </button>
          <a className="cq-overview-stat-def" href="#cq-term-deliverable" title="可交付与待裁定的关系">定义</a>
        </div>
        <div className="cq-overview-stat-cell">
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
          <a className="cq-overview-stat-def" href="#cq-term-deliverable" title="可交付的前置条件">定义</a>
        </div>
        <div className="cq-overview-stat-cell">
          <button
            type="button"
            className="cq-overview-stat"
            onClick={onGoTraining}
            title={lastRunAt ? `上次批次 ${lastRunAt}` : '尚无回归记录'}
          >
            <b>{roundRateText}</b>
            <span>{lastBatchText}</span>
            <small className="cq-overview-stat-note">{roundNote}</small>
          </button>
          <a className="cq-overview-stat-def" href="#cq-term-last-batch" title="上次批次通过率的定义">定义</a>
        </div>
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
                </td>
                <td>{stat(total)}</td>
                <td>{updatedAt || '—'}</td>
                <td>{suiteSource || (provenanceKnown ? '本体播种' : '来源未记录')}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>

      {/* 4. 下一步（只写一句话，不再放两个平级按钮；入口统一在页头主动作） */}
      <section className="cq-overview-section cq-overview-next" aria-label="下一步">
        <h3>下一步</h3>
        <p className="cq-overview-next-hint">
          {pending != null && pending > 0
            ? `先到训练现场处理 ${pending} 题待裁定，再回题目视图评估。`
            : delivery?.ready
              ? '本轮达到交付线：可到题目视图导出评审包，或查看训练时间线。'
              : !roundEvaluated
                ? '本轮尚未评估：先点页头「评估本轮」，再按结果处理未达线题目。'
                : '本轮未达交付线：处理未达线题目（补断言或改问法）后再重新评估。'}
        </p>
        <p className="guide-muted cq-overview-source cq-meta">
          当前题集：<code className="cq-id" title={suiteRaw || suite}>{suite}</code>
          {updatedAt ? `（题集更新于 ${updatedAt}，含导入 / 编辑时间）` : ''}
          {' '}· 当前领域：<b>{domainLabel}</b>
          {loadedAt ? ` · 本体加载于 ${loadedAt}（服务启动时间）` : ''}
          {evaluatedAt ? ` · 上次评估 ${evaluatedAt}` : ' · 尚无评估记录'}
        </p>
      </section>

      {/* 5. #646 P0-2：四行折叠术语表，每个数字锚定到对应定义 */}
      <details className="cq-overview-terms">
        <summary>四个数字怎么读（术语表）</summary>
        <dl className="cq-overview-terms-list">
          <div id="cq-term-regression">
            <dt>回归通过</dt>
            <dd>
              上次批次评估通过的题数（{stat(lastRunPass)}/{stat(lastRunTotal)}）；
              只说明那次断言跑通，不等于可交付。
            </dd>
          </div>
          <div id="cq-term-deliverable">
            <dt>可交付</dt>
            <dd>
              可交付题（有断言且上次断言通过）当前 {stat(answerable)} 题；
              完整可交付需已锚定 + 已分型 + 有断言 + 回归通过 + 未归档；当前 {graduated}/{stat(target || null)}。
            </dd>
          </div>
          <div id="cq-term-round-rate">
            <dt>本轮通过率</dt>
            <dd>本轮 fresh 评估的 pass/total；本轮未评估时显示「—」，不用上一批结果冒充本轮。</dd>
          </div>
          <div id="cq-term-last-batch">
            <dt>上次批次通过率</dt>
            <dd>
              上一次正式评估 {stat(lastRunPass)}/{stat(lastRunTotal)} = {historyRateText ?? '—'}
              {lastRunAt ? `（${lastRunAt}）` : ''}；分母是上次批次题数，不是本轮。
            </dd>
          </div>
        </dl>
      </details>
    </section>
  );
}
