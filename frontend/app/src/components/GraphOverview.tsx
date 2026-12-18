import { useAppStore } from '../store/appStore';
import TripleAccountingLine from './TripleAccountingLine';
import { tripleAccounting } from '../lib/accounting';

/**
 * 图谱概览：右侧栏在「未选中任何元素」时展示的整体信息。
 *
 * 图例已移入画布左下角浮层（#676），概览只保留可用性与下一步、规模与三元组统计；
 * 统计口径写成可对账的算式，避免 137 / 107 / 811 几个数字同屏互相打架。
 */
export default function GraphOverview() {
  const materialized = useAppStore((s) => s.materialized);
  const stats = materialized.stats;
  const graphData = useAppStore((s) => s.graphData);
  const sourceName = useAppStore((s) => s.sourceName);
  const ontologyMode = useAppStore((s) => s.ontologyMode);
  const health = useAppStore((s) => s.guideHealth);
  const viewMode = useAppStore((s) => s.viewMode);
  const setViewMode = useAppStore((s) => s.setViewMode);
  // #127：导入态与「是否同步过」无关——刷新页面后 syncedToBackend 会回到 false，
  // 但本体其实已经导入过了。判据用后端运行态（status.mode），不再让侧板
  // 反复叫用户去点一个已经点过的按钮。
  const imported = ontologyMode === 'imported' || ontologyMode === 'generic';

  const classes = graphData?.nodes.filter((n) => n.type === 'class').length ?? 0;
  const individuals = graphData?.nodes.filter((n) => n.type === 'individual').length ?? 0;
  const edges = graphData?.edges.length ?? 0;
  const inferredEdges = materialized.inferred?.edges.length ?? 0;
  // #646 P0-1：统一三元组口径。物化 stats 可能来自旧后端，缺字段时按
  // triples_source → triples_asserted 回落，保证页面仍能显示可对账的算式。
  const accountingCounts = stats ? {
    triples: stats.triples_materialized,
    asserted: stats.triples_source ?? stats.triples_asserted,
    asserted_loaded: stats.triples_asserted,
    asserted_in_graph: stats.asserted_in_graph,
    inferred: stats.inferred_added,
  } : null;
  const tripleStats = tripleAccounting(accountingCounts, inferredEdges);
  const modeLabel = ontologyMode === 'imported'
    ? '导入的本体（只读副本）'
    : ontologyMode === 'generic'
      ? '通用模式（自定义本体）'
      : ontologyMode === 'default'
        ? '预置领域包'
        : '读取中';
  const showModeRow = modeLabel !== '预置领域包' && modeLabel !== '读取中';

  return (
    <div className="graph-overview">
      <h2>图谱概览</h2>

      <section className="overview-section">
        <h3>可用性与下一步</h3>
        {imported ? (
          <div className="overview-hint" role="note">
            {health && <b className="overview-hint-title">{health.profile_label}</b>}
            {ontologyMode === 'imported' ? (
              <>
                {' '}导入的本体为只读副本：可查看、可推理，编辑请先导出本体。
                领域专属推理（能力匹配 / 编排 / 合规检测）需要领域包，导入的本体没有适配器。
              </>
            ) : (
              <> 通用模式：领域专属推理不可用；图谱 / 物化 / SPARQL 不受影响。</>
            )}
            {health && (
              <>
                {' '}
                {health.profile === 'reasoning_ready' ? (
                  viewMode === 'diff' ? (
                    <>正在看推理新增；切回「推理全貌」可看两者叠加。</>
                  ) : (
                    <>
                      想看推理给模型新增了什么？
                      <button
                        type="button"
                        className="overview-hint-action"
                        onClick={() => setViewMode('diff')}
                      >
                        切到「推理新增」
                      </button>
                    </>
                  )
                ) : (
                  <> 原因与下一步见「本体 › 说明」的说明，不必重复导入。</>
                )}
              </>
            )}
          </div>
        ) : (
          <div className="overview-hint overview-hint--neutral" role="note">
            {viewMode === 'diff'
              ? '当前只看推理新增（绿色虚线）；切回「推理全貌」可看声明与推理叠加。'
              : '想只看推理结论？切到「推理新增」视图，绿色虚线即新增连线。'}
            <button
              type="button"
              className="overview-hint-action"
              onClick={() => setViewMode(viewMode === 'diff' ? 'materialized' : 'diff')}
            >
              {viewMode === 'diff' ? '切回「推理全貌」' : '切到「推理新增」'}
            </button>
          </div>
        )}

        <p className="overview-next">
          <a href="#/ontology/guide">去「本体 › 说明」</a> 看这份本体能问什么、怎么接进去。
        </p>
      </section>

      <section className="overview-section">
        <h3>推理结果</h3>
        {stats ? (
          <div className="overview-stats" aria-label="三元组统计">
            <p className="overview-reconcile">
              <TripleAccountingLine counts={accountingCounts} inferredEdges={inferredEdges} />
            </p>
            <div className="overview-stat">
              <span className="label">源文件声明（含运行时夹具 {tripleStats.assertedLoaded ?? '—'}）</span>
              <span className="num">{tripleStats.declaredFile ?? '—'}</span>
            </div>
            <div className="overview-stat">
              <span className="label">入图断言</span>
              <span className="num">{tripleStats.assertedInGraph ?? '—'}</span>
            </div>
            <div className="overview-stat">
              <span className="label">推理新增三元组</span>
              <span className="num inferred">{tripleStats.inferred ?? '—'}</span>
            </div>
            <div className="overview-stat">
              <span className="label">三元组总数</span>
              <span className="num">{tripleStats.triples ?? '—'}</span>
            </div>
            <p className="overview-legend-note">
              三元组口径：{stats.triples_asserted} + {stats.inferred_added} = {stats.triples_materialized}；
              画布上的「推理新增边」是 {inferredEdges} 条连线（去重边，与三元组的 {stats.inferred_added} 不同口径；类型 / 父子类骨架折叠进节点）。
            </p>
          </div>
        ) : (
          <div className="overview-empty">暂无物化统计（图谱加载后自动计算）。</div>
        )}
      </section>

      <section className="overview-section">
        <h3>本体规模</h3>
        <div className="overview-stats overview-stats--compact" aria-label="本体规模（不随视图切换变化）">
          <div className="overview-stat">
            <span className="label">类</span>
            <span className="num">{classes}</span>
          </div>
          <div className="overview-stat">
            <span className="label">个体</span>
            <span className="num">{individuals}</span>
          </div>
          <div className="overview-stat">
            <span className="label" title="本体图断言连线（含结构边）；不随视图切换变化">连线</span>
            <span className="num">{edges}</span>
          </div>
        </div>
        <p className="overview-legend-note">
          「连线」是本体图断言连线（含结构边）；「推理全貌」会再叠加 {inferredEdges} 条推理新增边（画布连线数，与三元组不同单位）。
        </p>
      </section>

      <section className="overview-section">
        <h3>本体身份</h3>
        <div className="overview-kv">
          <div className="overview-kv-row">
            <span className="label">当前本体</span>
            <span className="value" title={sourceName || undefined}>{sourceName || '—'}</span>
          </div>
          <div className="overview-kv-row">
            <span className="label">来源</span>
            <span className="value">{imported ? '导入 / 自定义' : '预置领域包'}</span>
          </div>
          {showModeRow && (
            <div className="overview-kv-row">
              <span className="label">运行模式</span>
              <span className="value">{modeLabel}</span>
            </div>
          )}
        </div>
      </section>

      <p className="overview-footnote">
        点图上的元素在右侧查看；要修改或新建，用工具栏「编辑本体」进入在线编辑（唯一保存出口）。
      </p>
    </div>
  );
}
