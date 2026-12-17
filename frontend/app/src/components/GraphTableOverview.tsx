import { useMemo, useState } from 'react';
import type { GraphSnapshot } from '../lib/graphLayout/infer';
import { snapshotDegree } from '../lib/graphLayout/infer';

/**
 * #664 无结构图表格兜底（docs/GRAPH_LAYOUT.md §3.2）。
 *
 * 当自动判定认为「这张图没有可读结构」时，不强行画毛球：
 * 用可搜索、可排序的节点表 + 关系表替代画布，并保留「尝试画图」入口
 *（进入力导向，原路径不删除，可再返回表格总览）。
 */
export interface GraphTableOverviewProps {
  snapshot: GraphSnapshot;
  /** 命中表格兜底的原因（来自 resolver / tableOverview） */
  reason: string | null;
  /** 空图 / 表格标题说明 */
  title?: string;
  /** 点击节点行：交由上层决定是否进入聚焦或检视 */
  onSelect?: (id: string) => void;
  /** 「尝试画图」：临时进入力导向布局 */
  onTryDraw: () => void;
}

type NodeSortKey = 'label' | 'kind' | 'degree';
type EdgeSortKey = 'source' | 'label' | 'target';

export default function GraphTableOverview({
  snapshot,
  reason,
  title,
  onSelect,
  onTryDraw,
}: GraphTableOverviewProps) {
  const [query, setQuery] = useState('');
  const [nodeSort, setNodeSort] = useState<NodeSortKey>('degree');
  const [edgeSort, setEdgeSort] = useState<EdgeSortKey>('label');

  const degree = useMemo(() => snapshotDegree(snapshot), [snapshot]);
  const labelOf = useMemo(() => {
    const map = new Map<string, string>();
    for (const node of snapshot.nodes) map.set(node.id, node.label);
    return map;
  }, [snapshot]);

  const isClass = (type: string) => type === 'class';

  const filteredNodes = useMemo(() => {
    const q = query.trim().toLowerCase();
    const list = snapshot.nodes.filter((node) => (
      !q
      || node.label.toLowerCase().includes(q)
      || node.id.toLowerCase().includes(q)
      || (node.group && node.group.toLowerCase().includes(q))
    ));
    const kindLabel = (node: GraphSnapshot['nodes'][number]) => (
      node.type === 'class' ? '类' : node.type === 'property' ? '属性' : '个体'
    );
    return [...list].sort((a, b) => {
      if (nodeSort === 'label') {
        return a.label.localeCompare(b.label) || a.id.localeCompare(b.id);
      }
      if (nodeSort === 'kind') {
        return kindLabel(a).localeCompare(kindLabel(b))
          || (degree.get(b.id) ?? 0) - (degree.get(a.id) ?? 0)
          || a.label.localeCompare(b.label);
      }
      return (degree.get(b.id) ?? 0) - (degree.get(a.id) ?? 0)
        || a.label.localeCompare(b.label)
        || a.id.localeCompare(b.id);
    });
  }, [snapshot, query, nodeSort, degree]);

  const filteredEdges = useMemo(() => {
    const q = query.trim().toLowerCase();
    const list = snapshot.edges.filter((edge) => {
      if (!q) return true;
      const from = labelOf.get(edge.source) ?? edge.source;
      const to = labelOf.get(edge.target) ?? edge.target;
      return edge.label.toLowerCase().includes(q)
        || edge.id.toLowerCase().includes(q)
        || from.toLowerCase().includes(q)
        || to.toLowerCase().includes(q)
        || edge.source.toLowerCase().includes(q)
        || edge.target.toLowerCase().includes(q);
    });
    return [...list].sort((a, b) => {
      const fromA = labelOf.get(a.source) ?? a.source;
      const fromB = labelOf.get(b.source) ?? b.source;
      const toA = labelOf.get(a.target) ?? a.target;
      const toB = labelOf.get(b.target) ?? b.target;
      if (edgeSort === 'source') {
        return fromA.localeCompare(fromB) || a.label.localeCompare(b.label) || a.id.localeCompare(b.id);
      }
      if (edgeSort === 'target') {
        return toA.localeCompare(toB) || a.label.localeCompare(b.label) || a.id.localeCompare(b.id);
      }
      return a.label.localeCompare(b.label) || fromA.localeCompare(fromB) || a.id.localeCompare(b.id);
    });
  }, [snapshot, query, edgeSort, labelOf]);

  const empty = snapshot.nodeCount === 0;

  return (
    <div className="graph-table-overview" role="region" aria-label="表格总览">
      <div className="graph-table-head">
        <div className="graph-table-title">
          <b>{title ?? (empty ? '空图' : '表格总览')}</b>
          <span className="graph-table-count">
            共 {snapshot.nodeCount} 个节点 · {snapshot.edgeCount} 条关系
          </span>
        </div>
        {reason && <p className="graph-table-reason" role="status">{reason}</p>}
        {!empty && (
          <div className="graph-table-toolbar">
            <input
              type="search"
              className="graph-table-search"
              aria-label="搜索表格"
              placeholder="搜索节点 / 关系（名称或 id）…"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
            />
            <button
              type="button"
              className="btn secondary graph-table-try-draw"
              onClick={onTryDraw}
              title="按力导向尝试画图；可随时返回表格总览"
            >
              尝试画图
            </button>
          </div>
        )}
      </div>
      {empty ? (
        <p className="graph-table-empty">当前视图没有可显示的节点。</p>
      ) : (
        <>
          <section className="graph-table-section" aria-label="节点表">
            <div className="graph-table-section-head">
              <h4>节点 · {filteredNodes.length}</h4>
              <label className="graph-table-sort">
                <span>排序</span>
                <select
                  aria-label="节点排序"
                  value={nodeSort}
                  onChange={(event) => setNodeSort(event.target.value as NodeSortKey)}
                >
                  <option value="degree">按度数</option>
                  <option value="label">按名称</option>
                  <option value="kind">按类型</option>
                </select>
              </label>
            </div>
            <div className="graph-table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>名称</th>
                    <th>类型</th>
                    <th>分组 / 类型标注</th>
                    <th>度数</th>
                    <th>id</th>
                  </tr>
                </thead>
                <tbody>
                  {filteredNodes.map((node) => (
                    <tr key={node.id}>
                      <td>
                        {onSelect ? (
                          <button
                            type="button"
                            className="graph-table-link"
                            onClick={() => onSelect(node.id)}
                            title="选中该节点"
                          >
                            {node.label}
                          </button>
                        ) : node.label}
                      </td>
                      <td>{isClass(node.type) ? '类' : node.type === 'property' ? '属性' : '个体'}</td>
                      <td>{node.group || (node.types.length > 0 ? node.types.join('、') : '—')}</td>
                      <td className="graph-table-num">{degree.get(node.id) ?? 0}</td>
                      <td><code>{node.id}</code></td>
                    </tr>
                  ))}
                  {filteredNodes.length === 0 && (
                    <tr><td colSpan={5} className="graph-table-empty">没有匹配的节点</td></tr>
                  )}
                </tbody>
              </table>
            </div>
          </section>
          <section className="graph-table-section" aria-label="关系表">
            <div className="graph-table-section-head">
              <h4>关系 · {filteredEdges.length}</h4>
              <label className="graph-table-sort">
                <span>排序</span>
                <select
                  aria-label="关系排序"
                  value={edgeSort}
                  onChange={(event) => setEdgeSort(event.target.value as EdgeSortKey)}
                >
                  <option value="label">按谓词</option>
                  <option value="source">按来源</option>
                  <option value="target">按目标</option>
                </select>
              </label>
            </div>
            <div className="graph-table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>来源</th>
                    <th>关系</th>
                    <th>目标</th>
                    <th>来源类型</th>
                  </tr>
                </thead>
                <tbody>
                  {filteredEdges.map((edge) => (
                    <tr key={edge.id}>
                      <td>{labelOf.get(edge.source) ?? edge.source}</td>
                      <td><code>{edge.label}</code></td>
                      <td>{labelOf.get(edge.target) ?? edge.target}</td>
                      <td>
                        {edge.kind === 'inferred' ? '推理' : edge.structure ? '结构' : '业务'}
                      </td>
                    </tr>
                  ))}
                  {filteredEdges.length === 0 && (
                    <tr><td colSpan={4} className="graph-table-empty">没有匹配的关系</td></tr>
                  )}
                </tbody>
              </table>
            </div>
          </section>
        </>
      )}
    </div>
  );
}
