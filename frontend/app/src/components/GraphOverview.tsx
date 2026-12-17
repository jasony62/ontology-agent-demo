import { useMemo } from 'react';
import { useAppStore } from '../store/appStore';
import { CLASS_COLOR, INDIVIDUAL_COLOR, INFERRED_COLOR, STRUCTURE_EDGE_COLOR, buildGroupView, sameLegendFocus } from '../lib/graphGroups';
import type { LegendFocus } from '../lib/graphGroups';

interface Props {
  /** 图例点击后的聚焦目标；null = 不过滤 */
  focus: LegendFocus | null;
  /** 点击图例项：同一项再点一次即取消聚焦（由上层维护状态） */
  onToggleFocus: (next: LegendFocus) => void;
}

/**
 * 图谱概览：右侧栏在「未选中任何元素」时展示的整体信息。
 *
 * 首屏先给读图规则（图例）与下一步，再给规模与三元组统计；原先图例被四组统计
 * 挤到滚动线以下，用户读图前必须先滚侧栏。统计口径写成可对账的算式，避免
 * 137 / 107 / 811 几个数字同屏互相打架。
 */
export default function GraphOverview({ focus, onToggleFocus }: Props) {
  const groups = useAppStore((s) => s.graphGroups);
  const materialized = useAppStore((s) => s.materialized);
  const stats = materialized.stats;
  const graphData = useAppStore((s) => s.graphData);
  const sourceName = useAppStore((s) => s.sourceName);
  const ontologyMode = useAppStore((s) => s.ontologyMode);
  const health = useAppStore((s) => s.guideHealth);
  const viewMode = useAppStore((s) => s.viewMode);
  const setViewMode = useAppStore((s) => s.setViewMode);
  const legend = useMemo(() => buildGroupView(groups).legend, [groups]);
  // #127：导入态与「是否同步过」无关——刷新页面后 syncedToBackend 会回到 false，
  // 但本体其实已经导入过了。判据用后端运行态（status.mode），不再让侧板
  // 反复叫用户去点一个已经点过的按钮。
  const imported = ontologyMode === 'imported' || ontologyMode === 'generic';

  const focused = (next: LegendFocus) => sameLegendFocus(focus, next);
  const classes = graphData?.nodes.filter((n) => n.type === 'class').length ?? 0;
  const individuals = graphData?.nodes.filter((n) => n.type === 'individual').length ?? 0;
  const edges = graphData?.edges.length ?? 0;
  const inferredEdges = materialized.inferred?.edges.length ?? 0;
  const structureEdges = graphData?.edges.filter((e) => e.kind === 'structure').length ?? 0;
  const businessEdges = edges - structureEdges;
  const groupedMembers = new Set(groups.flatMap((g) => g.members ?? []));
  const ungroupedCount = graphData?.nodes.filter(
    (n) => n.type === 'individual' && !groupedMembers.has(n.id),
  ).length ?? 0;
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

      <section className="overview-section overview-section--legend">
        <h3>图例</h3>
        <div className="legend overview-legend">
          <div className="overview-legend-group">
            <span className="overview-legend-title">节点</span>
            <button
              type="button"
              className={`item clickable${focused({ kind: 'class' }) ? ' active' : ''}`}
              aria-pressed={focused({ kind: 'class' })}
              onClick={() => onToggleFocus({ kind: 'class' })}
              title="点击聚焦：类保持原色，其余节点淡化；再次点击恢复"
            >
              <span className="dot dot-square" style={{ background: CLASS_COLOR }}></span> 类（Class）
            </button>
            {legend.length > 0 ? (
              legend.map((g) => (
                <button
                  type="button"
                  className={`item clickable${focused({ kind: 'group', name: g.name }) ? ' active' : ''}`}
                  aria-pressed={focused({ kind: 'group', name: g.name })}
                  key={g.name}
                  onClick={() => onToggleFocus({ kind: 'group', name: g.name })}
                  title={`点击聚焦：分组 ${g.name}（${g.count} 个个体）保持原色，其余节点淡化；再次点击恢复`}
                >
                  <span className="dot" style={{ background: g.color }}></span> {g.label}（{g.count}）
                </button>
              ))
            ) : (
              <button
                type="button"
                className={`item clickable${focused({ kind: 'individual' }) ? ' active' : ''}`}
                aria-pressed={focused({ kind: 'individual' })}
                onClick={() => onToggleFocus({ kind: 'individual' })}
                title="点击聚焦：个体保持原色，其余节点淡化；再次点击恢复"
              >
                <span className="dot" style={{ background: INDIVIDUAL_COLOR }}></span> 个体（Individual）
              </button>
            )}
            {legend.length > 0 && ungroupedCount > 0 && (
              <span
                className="item"
                title="未出现在 config.graph_groups 里的个体，画布上使用中性灰蓝以区别于各分组"
              >
                <span className="dot" style={{ background: INDIVIDUAL_COLOR }}></span> 未分组（{ungroupedCount}）
              </span>
            )}
          </div>

          <div className="overview-legend-group">
            <span className="overview-legend-title">关系</span>
            <span className="item"><span className="line dashed" style={{ borderColor: STRUCTURE_EDGE_COLOR }}></span> 结构边（类层级 / 实例归类）</span>
            <span className="item"><span className="line"></span> 原始断言边</span>
            <span className="item"><span className="line dashed" style={{ borderColor: INFERRED_COLOR }}></span> 推理新增边（物化）</span>
          </div>

          <p className="overview-legend-note">
            节点色 = 所属分组，形状 = 类（方）还是个体（圆）；线色 = 来源：紫虚线是结构边，灰实线是原始断言，绿虚线是推理新增。
            Thing（<code>owl:Thing</code>）= 兜底类：出现在这里说明有元素没归到具体类。
          </p>
        </div>
      </section>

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
                  <> 原因与下一步见「当前领域」页的说明，不必重复导入。</>
                )}
              </>
            )}
          </div>
        ) : null}

        <p className="overview-next">
          <a href="#guide">去「当前领域」页</a> 看这份本体能问什么、怎么接进去。
        </p>
      </section>

      <section className="overview-section">
        <h3>推理结果</h3>
        {stats ? (
          <div className="overview-stats" aria-label="三元组统计">
            <div className="overview-stat">
              <span className="label">文件里声明的</span>
              <span className="num">{stats.triples_asserted}</span>
            </div>
            <div className="overview-stat">
              <span className="label">推理后的全部</span>
              <span className="num">{stats.triples_materialized}</span>
            </div>
            <div className="overview-stat">
              <span className="label">推理新增</span>
              <span className="num inferred">{stats.inferred_added}</span>
            </div>
            <p className="overview-legend-note">
              三元组口径：{stats.triples_asserted} + {stats.inferred_added} = {stats.triples_materialized}；
              推理新增在画布上表现为 {inferredEdges} 条连线（类型 / 父子类骨架折叠进节点）。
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
            <span className="label" title="本体图声明连线（业务边 + 结构边）；不随视图切换变化">声明连线</span>
            <span className="num">{edges}</span>
          </div>
        </div>
        <p className="overview-legend-note">
          画布连线：声明 {edges}（业务 {businessEdges} + 结构边 {structureEdges}）+ 推理新增 {inferredEdges} = 推理全貌 {edges + inferredEdges} 条；
          当前视图「{viewMode === 'asserted' ? '原始的' : viewMode === 'diff' ? '推理新增' : '推理全貌'}」显示 {viewMode === 'asserted' ? edges : viewMode === 'diff' ? inferredEdges : edges + inferredEdges} 条。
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
        点图上的元素在右侧查看；要修改或新建，用工具栏「编辑本体」进入在线编辑（唯一保存出口）。点击图例项聚焦对应节点。
      </p>
    </div>
  );
}
