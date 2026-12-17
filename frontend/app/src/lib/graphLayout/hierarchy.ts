/**
 * #662 DAG 层级布局（docs/GRAPH_LAYOUT.md §5.2）。
 *
 * - 以最长路径计算深度：被指向方（父类 / 上游）在上，指向方在下；
 * - 同层按度数降序，减少跨层交叉；
 * - 回边不删除：保留在图上并交还 backEdgeIds，由 GraphView 降透明 + 画弧线；
 * - 类图组合 `subClassOf` + `rdf:type`：类在上、个体在下。
 */

import type { Core, EdgeSingular, NodeSingular } from 'cytoscape';
import { findBackEdges, snapshotDegree } from './infer';
import type { GraphSnapshot, HierarchyCandidate } from './infer';

export interface HierarchyLayoutOptions {
  predicate: string;
  direction?: 'down' | 'up';
  /** 默认 true：被指向方（父类 / 上游）在上 */
  sinkAtTop?: boolean;
}

export interface HierarchyLayoutResult {
  predicate: string;
  depths: Map<string, number>;
  rows: string[][];
  backEdgeIds: string[];
  degree: Map<string, number>;
  layerEdgeIds: string[];
}

function longestPathDepths(
  nodeIds: string[],
  edges: Array<{ id: string; source: string; target: string }>,
  backEdgeIds: Set<string>,
): Map<string, number> {
  const forward = new Map<string, string[]>();
  for (const edge of edges) {
    if (backEdgeIds.has(edge.id)) continue;
    const list = forward.get(edge.source) ?? [];
    list.push(edge.target);
    forward.set(edge.source, list);
  }
  const memo = new Map<string, number>();
  const visiting = new Set<string>();
  const depthOf = (id: string): number => {
    if (memo.has(id)) return memo.get(id)!;
    if (visiting.has(id)) return 0;
    visiting.add(id);
    let value = 0;
    for (const target of forward.get(id) ?? []) {
      // 指向方在下：depth(source) = max(depth(target) + 1)
      value = Math.max(value, depthOf(target) + 1);
    }
    visiting.delete(id);
    memo.set(id, value);
    return value;
  };
  for (const id of nodeIds) depthOf(id);
  return memo;
}

function isClassIndividualStructure(predicate: string): boolean {
  return /^(rdf:type|subclassof)$/i.test(predicate);
}

/**
 * 纯计算层级布局：返回每个节点的深度、按层分组的行、回边 id 与度数。
 * 有环时先由 DFS 找出回边，再在去掉回边的 DAG 上算最长路径。
 */
export function computeHierarchyLayout(
  snapshot: GraphSnapshot,
  options: HierarchyLayoutOptions,
): HierarchyLayoutResult {
  const degree = snapshotDegree(snapshot);
  const allNodeIds = snapshot.nodes.map((n) => n.id);
  const predicateLower = options.predicate.toLowerCase();
  const classIndividual = isClassIndividualStructure(options.predicate);
  const layers = snapshot.edges.filter((edge) => {
    if (classIndividual) {
      const label = edge.label.toLowerCase();
      return label === 'subclassof' || label === 'rdf:type';
    }
    return edge.label.toLowerCase() === predicateLower;
  });

  let depths = new Map<string, number>();
  let backEdgeIds: string[] = [];

  if (classIndividual) {
    const subclassEdges = layers.filter((e) => e.label.toLowerCase() === 'subclassof');
    const classIds = new Set(snapshot.nodes.filter((n) => n.type === 'class').map((n) => n.id));
    const classBack = findBackEdges(
      subclassEdges.filter((e) => classIds.has(e.source) && classIds.has(e.target)),
      classIds,
    );
    depths = longestPathDepths(
      Array.from(classIds),
      subclassEdges.filter((e) => classIds.has(e.source) && classIds.has(e.target)),
      classBack,
    );
    // 所有组合结构边上的回边都标出来（子类环 + 异常的 rdf:type 环）
    backEdgeIds = Array.from(findBackEdges(layers, allNodeIds));
    let maxClassDepth = 0;
    for (const id of classIds) {
      maxClassDepth = Math.max(maxClassDepth, depths.get(id) ?? 0);
    }
    for (const node of snapshot.nodes) {
      if (node.type === 'class') continue;
      if (node.type === 'individual') {
        // 类在上、个体在下：个体统一落在所有类层之下
        depths.set(node.id, maxClassDepth + 1);
      } else {
        depths.set(node.id, maxClassDepth + 2);
      }
    }
  } else {
    const back = findBackEdges(layers, allNodeIds);
    backEdgeIds = Array.from(back);
    depths = longestPathDepths(allNodeIds, layers, back);
    // 没有参与谓词的孤立节点放在最底下一层
    let max = 0;
    for (const value of depths.values()) max = Math.max(max, value);
    for (const id of allNodeIds) {
      if (!depths.has(id)) depths.set(id, max + 1);
    }
  }

  const flip = options.sinkAtTop === false || options.direction === 'up';
  let maxDepth = 0;
  for (const value of depths.values()) maxDepth = Math.max(maxDepth, value);
  const rowMap = new Map<number, string[]>();
  for (const node of snapshot.nodes) {
    const depth = depths.get(node.id) ?? 0;
    const rowIndex = flip ? maxDepth - depth : depth;
    const list = rowMap.get(rowIndex) ?? [];
    list.push(node.id);
    rowMap.set(rowIndex, list);
  }
  const labelOf = (id: string) => snapshot.nodeById.get(id)?.label ?? id;
  const rows = Array.from(rowMap.keys())
    .sort((a, b) => a - b)
    .map((index) => (rowMap.get(index) ?? []).slice().sort((a, b) => (
      (degree.get(b) ?? 0) - (degree.get(a) ?? 0)
      || labelOf(a).localeCompare(labelOf(b))
      || a.localeCompare(b)
    )));

  return {
    predicate: options.predicate,
    depths,
    rows,
    backEdgeIds,
    degree,
    layerEdgeIds: layers.map((e) => e.id),
  };
}

/** 供 resolver 复用：把检测到的候选包装成默认层级计算。 */
export function computeHierarchyResult(
  snapshot: GraphSnapshot,
  candidate: HierarchyCandidate,
): HierarchyLayoutResult {
  return computeHierarchyLayout(snapshot, {
    predicate: candidate.predicate,
    direction: 'down',
    sinkAtTop: true,
  });
}

/** 在 cytoscape 画布上应用层级布局，并给回边打 `hierarchy-back` 类。 */
export function applyHierarchyLayout(
  cy: Core,
  snapshot: GraphSnapshot,
  options: HierarchyLayoutOptions,
): HierarchyLayoutResult {
  const result = computeHierarchyLayout(snapshot, options);
  const width = Math.max(cy.width(), 320);
  const height = Math.max(cy.height(), 320);
  const nodes = cy.nodes().filter((node) => node.visible()).toArray() as unknown as NodeSingular[];
  const byId = new Map(nodes.map((node) => [node.id(), node]));
  const top = 72;
  const usable = Math.max(120, height - top - 96);
  const rowCount = Math.max(1, result.rows.length);
  result.rows.forEach((row, rowIndex) => {
    const y = result.rows.length === 1
      ? height / 2
      : top + (usable * rowIndex) / (rowCount - 1);
    row.forEach((id, index) => {
      const node = byId.get(id);
      if (!node) return;
      const x = width * ((index + 1) / (row.length + 1));
      node.position({ x: Math.round(x), y: Math.round(y) });
    });
  });
  cy.edges().forEach((edge) => {
    const rawId = String(edge.id()).replace(/^edge\|/, '');
    (edge as unknown as EdgeSingular).toggleClass('hierarchy-back', result.backEdgeIds.includes(rawId));
  });
  return result;
}
