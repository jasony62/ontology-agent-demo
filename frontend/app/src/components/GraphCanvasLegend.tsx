import { useId, useMemo, useState } from 'react';
import type { ReactNode } from 'react';
import type { GraphGroup } from '../api/client';
import {
  CLASS_COLOR,
  INDIVIDUAL_COLOR,
  INFERRED_COLOR,
  STRUCTURE_EDGE_COLOR,
  buildGroupView,
  sameLegendFocus,
} from '../lib/graphGroups';
import type { LegendFocus } from '../lib/graphGroups';

interface Props {
  /** 领域声明的图谱分组；无分组时节点组回退为「个体」一项 */
  groups: GraphGroup[];
  /** 图例点击后的聚焦目标；null = 不过滤 */
  focus: LegendFocus | null;
  /** 点击图例项：同一项再点一次即取消聚焦（由上层维护状态） */
  onToggleFocus: (next: LegendFocus) => void;
  /** 分层视图（推理新增三栏等）的层名图例；为空则整组不出现 */
  layerLegend?: Array<{ key: string; label: string }>;
  /** 节点组数量（类 / 个体），口径与图谱概览一致 */
  classCount?: number;
  individualCount?: number;
  /** 有分组时未出现在 graph_groups 里的个体数；> 0 时节点组补「未分组（n）」静态项 */
  ungroupedCount?: number;
  /** 卡片级折叠（受控，持久化到 graphPrefs.legendCollapsed） */
  collapsed: boolean;
  onToggleCollapsed: () => void;
}

type LegendGroupKey = 'nodes' | 'edges' | 'layers';

/**
 * 画布左下角图例浮层（#676）：可折叠卡片，三组（节点 / 关系 / 分层）各自可折叠。
 *
 * 数据来自 GraphView 已有输入（groups / focus / layerLegend / 节点计数），
 * 不新增后端请求；卡级折叠由调用方持久化，分组折叠只是本次会话的临时状态。
 */
export default function GraphCanvasLegend({
  groups,
  focus,
  onToggleFocus,
  layerLegend = [],
  classCount = 0,
  individualCount = 0,
  ungroupedCount = 0,
  collapsed,
  onToggleCollapsed,
}: Props) {
  const bodyId = useId();
  const groupIds: Record<LegendGroupKey, string> = {
    nodes: useId(),
    edges: useId(),
    layers: useId(),
  };
  const [closedGroups, setClosedGroups] = useState<Record<LegendGroupKey, boolean>>({
    nodes: false,
    edges: false,
    layers: false,
  });
  const legend = useMemo(() => buildGroupView(groups).legend, [groups]);
  const focused = (next: LegendFocus) => sameLegendFocus(focus, next);
  const toggleGroup = (key: LegendGroupKey) => {
    setClosedGroups((prev) => ({ ...prev, [key]: !prev[key] }));
  };

  const renderGroup = (
    key: LegendGroupKey,
    title: string,
    content: ReactNode,
  ) => {
    const closed = closedGroups[key];
    return (
      <div className="graph-legend-group" key={key}>
        <button
          type="button"
          className="graph-legend-group-toggle"
          aria-expanded={!closed}
          aria-controls={groupIds[key]}
          onClick={() => toggleGroup(key)}
        >
          <span>{title}</span>
          <span aria-hidden="true">{closed ? '▸' : '▾'}</span>
        </button>
        <div
          id={groupIds[key]}
          className="graph-legend-group-body"
          hidden={closed}
        >
          {content}
        </div>
      </div>
    );
  };

  return (
    <section
      className={`legend graph-canvas-legend${collapsed ? ' is-collapsed' : ''}`}
      role="region"
      aria-label="图谱图例"
    >
      <button
        type="button"
        className="graph-legend-toggle"
        aria-expanded={!collapsed}
        aria-controls={bodyId}
        title={collapsed ? '展开图例' : '收起图例'}
        onClick={onToggleCollapsed}
      >
        <span>图例</span>
        <span aria-hidden="true">{collapsed ? '▸' : '▾'}</span>
      </button>
      <div id={bodyId} className="graph-legend-body" hidden={collapsed}>
        {renderGroup(
          'nodes',
          '节点',
          (
            <>
              <button
                type="button"
                className={`item clickable graph-legend-item${focused({ kind: 'class' }) ? ' active' : ''}`}
                aria-pressed={focused({ kind: 'class' })}
                onClick={() => onToggleFocus({ kind: 'class' })}
                title="点击聚焦：类保持原色，其余节点淡化；再次点击恢复"
              >
                <span className="dot dot-square" style={{ background: CLASS_COLOR }}></span>
                <span className="graph-legend-label">类（Class）</span>
                <span className="graph-legend-count">{classCount}</span>
              </button>
              {legend.length > 0 ? (
                legend.map((g) => (
                  <button
                    type="button"
                    className={`item clickable graph-legend-item${focused({ kind: 'group', name: g.name }) ? ' active' : ''}`}
                    aria-pressed={focused({ kind: 'group', name: g.name })}
                    key={g.name}
                    onClick={() => onToggleFocus({ kind: 'group', name: g.name })}
                    title={`点击聚焦：分组 ${g.name}（${g.count} 个个体）保持原色，其余节点淡化；再次点击恢复`}
                  >
                    <span className="dot" style={{ background: g.color }}></span>
                    <span className="graph-legend-label">{g.label}</span>
                    <span className="graph-legend-count">{g.count}</span>
                  </button>
                ))
              ) : (
                <button
                  type="button"
                  className={`item clickable graph-legend-item${focused({ kind: 'individual' }) ? ' active' : ''}`}
                  aria-pressed={focused({ kind: 'individual' })}
                  onClick={() => onToggleFocus({ kind: 'individual' })}
                  title="点击聚焦：个体保持原色，其余节点淡化；再次点击恢复"
                >
                  <span className="dot" style={{ background: INDIVIDUAL_COLOR }}></span>
                  <span className="graph-legend-label">个体（Individual）</span>
                  <span className="graph-legend-count">{individualCount}</span>
                </button>
              )}
              {legend.length > 0 && ungroupedCount > 0 && (
                <span
                  className="item graph-legend-item graph-legend-item--static graph-legend-ungrouped"
                  title="未出现在 graph_groups 里的个体，使用中性灰蓝以区别于各分组"
                >
                  <span className="dot" style={{ background: INDIVIDUAL_COLOR }}></span>
                  <span className="graph-legend-label">未分组（{ungroupedCount}）</span>
                </span>
              )}
            </>
          ),
        )}
        {renderGroup(
          'edges',
          '关系',
          (
            <>
              <span className="item graph-legend-item graph-legend-item--static">
                <span className="line dashed" style={{ borderColor: STRUCTURE_EDGE_COLOR }}></span>
                <span className="graph-legend-label">结构边（类层级 / 实例归类）</span>
              </span>
              <span className="item graph-legend-item graph-legend-item--static">
                <span className="line"></span>
                <span className="graph-legend-label">原始断言边</span>
              </span>
              <span className="item graph-legend-item graph-legend-item--static">
                <span className="line dashed" style={{ borderColor: INFERRED_COLOR }}></span>
                <span className="graph-legend-label">推理新增边（物化）</span>
              </span>
            </>
          ),
        )}
        {layerLegend.length > 0 && renderGroup(
          'layers',
          '分层',
          (
            <div className="graph-layer-legend" aria-label="推理新增三栏说明">
              {layerLegend.map((layer) => {
                const [first, ...rest] = layer.label.split(' ');
                return (
                  <span key={layer.key} className="graph-legend-layer-item">
                    <b>{first}</b>{rest.length > 0 ? ` ${rest.join(' ')}` : ''}
                  </span>
                );
              })}
            </div>
          ),
        )}
        <p className="graph-legend-note">
          节点色 = 所属分组，形状 = 类（方）还是个体（圆）；线色 = 来源。Thing（<code>owl:Thing</code>）= 兜底类：出现在这里说明有元素没归到具体类。
        </p>
      </div>
    </section>
  );
}
