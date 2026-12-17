/**
 * #663 聚合总览（docs/GRAPH_LAYOUT.md §5.3）。
 *
 * 按 graph_groups / 顶层类 / types / class-individual 把同类节点折叠成簇：
 * - 每簇一个聚合节点，标签 `簇名 · N 个节点`；
 * - 簇间边按实际边数聚合，线宽表示数量；
 * - 每簇保留 Top K 代表节点（选中优先、度数优先）；
 * - 展开某簇：返回簇内节点 + 一跳外部邻居的节点 / 边集合。
 * community 社区发现本期不做。
 */

import { GROUP_PALETTE, groupColor } from '../graphGroups';
import { snapshotDegree } from './infer';
import type { GraphSnapshot, SnapshotNode } from './infer';

export type ClusterBy = 'group' | 'top-class' | 'type' | 'kind';

export interface ClusterAggregateNode {
  id: string;
  key: string;
  by: ClusterBy;
  label: string;
  /** `簇名 · N 个节点` */
  displayLabel: string;
  nodeIds: string[];
  representatives: string[];
  count: number;
  color: string;
}

export interface ClusterAggregateEdge {
  id: string;
  source: string;
  target: string;
  sourceKey: string;
  targetKey: string;
  count: number;
  width: number;
  label: string;
}

export interface ClusterOverview {
  by: ClusterBy;
  clusters: ClusterAggregateNode[];
  edges: ClusterAggregateEdge[];
  nodeToCluster: Map<string, string>;
  hiddenInternalEdges: number;
}

export interface ClusterOptions {
  by?: ClusterBy | 'community';
  representatives?: number;
  selectedId?: string | null;
  fixedIds?: string[];
  maxClusters?: number;
}

export interface ClusterExpansion {
  clusterId: string;
  clusterKey: string;
  memberIds: Set<string>;
  neighborIds: Set<string>;
  nodeIds: Set<string>;
  edgeIds: Set<string>;
}

function readableName(raw: string): string {
  const text = String(raw ?? '').trim();
  if (!text) return '其他';
  if (text.startsWith('http://') || text.startsWith('https://')) {
    const hash = text.lastIndexOf('#');
    const slash = text.lastIndexOf('/');
    return text.slice(Math.max(hash, slash) + 1) || text;
  }
  return text;
}

interface TopClassInfo {
  parentOf: Map<string, string>;
  classLabel: Map<string, string>;
}

function collectTopClasses(snapshot: GraphSnapshot): TopClassInfo {
  const parentOf = new Map<string, string>();
  const classLabel = new Map<string, string>();
  for (const node of snapshot.nodes) {
    if (node.type === 'class') {
      classLabel.set(node.id, readableName(node.label || node.id));
    }
  }
  // 结构边 subClassOf：source 子类 → target 父类
  for (const edge of snapshot.edges) {
    if (edge.label.toLowerCase() !== 'subclassof') continue;
    const source = snapshot.nodeById.get(edge.source);
    const target = snapshot.nodeById.get(edge.target);
    if (!source || !target) continue;
    if (source.type !== 'class' || target.type !== 'class') continue;
    if (/^(thing|nothing)$/i.test(target.id)) continue;
    if (!parentOf.has(source.id)) parentOf.set(source.id, target.id);
  }
  // 后端 GraphNode.types 对类也带父类短名：没有结构边时补一份
  for (const node of snapshot.nodes) {
    if (node.type !== 'class' || parentOf.has(node.id)) continue;
    for (const parent of node.types) {
      if (!parent || parent === node.id) continue;
      if (/^(thing|nothing|owl:thing|owl:nothing)$/i.test(parent)) continue;
      if (classLabel.has(parent) || snapshot.nodeById.has(parent)) {
        parentOf.set(node.id, parent);
        break;
      }
    }
  }
  return { parentOf, classLabel };
}

function topClassOf(name: string, info: TopClassInfo): string {
  let current = name;
  const seen = new Set<string>();
  while (info.parentOf.has(current) && !seen.has(current)) {
    seen.add(current);
    current = info.parentOf.get(current)!;
  }
  return current;
}

function topClassForNode(node: SnapshotNode, snapshot: GraphSnapshot, info: TopClassInfo): string {
  if (node.type === 'class') return topClassOf(node.id, info);
  // 个体：优先 rdf:type 结构边，其次 node.types
  const typeCandidates: string[] = [];
  for (const edge of snapshot.edges) {
    if (edge.source !== node.id) continue;
    if (edge.label.toLowerCase() !== 'rdf:type') continue;
    const target = snapshot.nodeById.get(edge.target);
    if (target?.type === 'class') typeCandidates.push(target.id);
  }
  for (const t of node.types) {
    if (t && !/^(thing|nothing|owl:thing|owl:nothing)$/i.test(t)) typeCandidates.push(t);
  }
  for (const candidate of typeCandidates) {
    if (/^(thing|nothing)$/i.test(candidate)) continue;
    const top = topClassOf(candidate, info);
    if (top) return top;
  }
  return '__other__';
}

function topTypeClassCandidates(snapshot: GraphSnapshot, info: TopClassInfo): string[] {
  const keys = new Set<string>();
  for (const node of snapshot.nodes) {
    const key = topClassForNode(node, snapshot, info);
    if (key && key !== '__other__') keys.add(key);
  }
  return Array.from(keys);
}

function makeRepresentatives(
  nodeIds: string[],
  snapshot: GraphSnapshot,
  degree: Map<string, number>,
  k: number,
  selectedId?: string | null,
  fixedIds?: string[],
): string[] {
  if (k <= 0) return [];
  const fixed = new Set(fixedIds ?? []);
  if (selectedId && !selectedId.startsWith('edge|')) fixed.add(selectedId);
  return [...nodeIds].sort((a, b) => {
    const fixedDiff = Number(fixed.has(b)) - Number(fixed.has(a));
    if (fixedDiff !== 0) return fixedDiff;
    return (
      (degree.get(b) ?? 0) - (degree.get(a) ?? 0)
      || (snapshot.nodeById.get(a)?.label ?? a).localeCompare(snapshot.nodeById.get(b)?.label ?? b)
      || a.localeCompare(b)
    );
  }).slice(0, k);
}

/**
 * 构造聚合总览。没有语义分组（切不出 2 簇）时返回 null，
 * 由 resolver 继续走表格 / 力导向兜底。
 */
export function buildClusterOverview(
  snapshot: GraphSnapshot,
  options: ClusterOptions = {},
): ClusterOverview | null {
  if (!snapshot || snapshot.nodes.length < 2) return null;
  const k = Math.max(1, options.representatives ?? 3);
  const degree = snapshotDegree(snapshot);
  const info = collectTopClasses(snapshot);

  const requested = options.by;
  const candidates: ClusterBy[] = [];
  if (requested === 'community') return null;
  if (requested === 'group') candidates.push('group');
  else if (requested === 'top-class') candidates.push('top-class');
  else if (requested === 'type') candidates.push('type');
  else if (requested === 'kind') candidates.push('kind');
  else candidates.push('group', 'top-class', 'type', 'kind');

  for (const by of candidates) {
    if (by === 'group') {
      const groups = new Set<string>();
      for (const node of snapshot.nodes) {
        if (node.group) groups.add(node.group);
      }
      if (groups.size < 2) continue;
      if (options.maxClusters && groups.size > options.maxClusters) continue;
      return assembleClusters(snapshot, 'group', (node) => node.group || '', degree, k, options, info);
    }
    if (by === 'top-class') {
      const keys = topTypeClassCandidates(snapshot, info);
      if (keys.length < 2) continue;
      if (options.maxClusters && keys.length > options.maxClusters) continue;
      return assembleClusters(
        snapshot,
        'top-class',
        (node) => {
          const key = topClassForNode(node, snapshot, info);
          return key === '__other__' ? '' : key;
        },
        degree,
        k,
        options,
        info,
      );
    }
    if (by === 'type') {
      const types = new Set<string>();
      for (const node of snapshot.nodes) {
        const type = node.types.find((t) => t && !/^(thing|nothing|owl:thing|owl:nothing)$/i.test(t));
        if (type) types.add(type);
      }
      if (types.size < 2) continue;
      if (options.maxClusters && types.size > options.maxClusters) continue;
      return assembleClusters(
        snapshot,
        'type',
        (node) => node.types.find((t) => t && !/^(thing|nothing|owl:thing|owl:nothing)$/i.test(t)) ?? '',
        degree,
        k,
        options,
        info,
      );
    }
    if (by === 'kind') {
      const hasClass = snapshot.nodes.some((n) => n.type === 'class');
      const hasIndividual = snapshot.nodes.some((n) => n.type === 'individual');
      if (!(hasClass && hasIndividual)) continue;
      return assembleClusters(
        snapshot,
        'kind',
        (node) => node.type,
        degree,
        k,
        options,
        info,
      );
    }
  }
  return null;
}

function assembleClusters(
  snapshot: GraphSnapshot,
  by: ClusterBy,
  assignOf: (node: SnapshotNode) => string,
  degree: Map<string, number>,
  k: number,
  options: ClusterOptions,
  info: TopClassInfo,
): ClusterOverview {
  const groups = new Map<string, string[]>();
  for (const node of snapshot.nodes) {
    const rawKey = assignOf(node);
    // #668：「其他」按节点类型拆簇仅适用于 group 视角；其余视角保留单一「其他」簇。
    const key = rawKey || (by === 'group' ? `__other_${node.type}__` : '__other__');
    const list = groups.get(key) ?? [];
    list.push(node.id);
    groups.set(key, list);
  }
  // 按组大小降序、名称升序稳定排序（其余小组归入其他）
  const entries = Array.from(groups.entries()).sort((a, b) => (
    b[1].length - a[1].length || a[0].localeCompare(b[0])
  ));
  const clusters: ClusterAggregateNode[] = [];
  const nodeToCluster = new Map<string, string>();
  entries.forEach(([key, nodeIds], index) => {
    let label: string;
    if (key === '__other__') {
      label = '其他';
    } else if (by === 'group' && key.startsWith('__other_')) {
      label = key === '__other_class__'
        ? '类（结构定义）'
        : key === '__other_individual__'
          ? '未分组个体'
          : key === '__other_property__'
            ? '属性'
            : '其他';
    } else if (by === 'group') {
      label = snapshot.groupLabels.get(key) ?? readableName(key);
    } else if (by === 'top-class') {
      label = info.classLabel.get(key) ?? readableName(key);
    } else if (by === 'kind') {
      label = key === 'class' ? '类' : '个体';
    } else {
      label = readableName(key);
    }
    const id = `cluster|${key}`;
    const color = by === 'group' && !key.startsWith('__other_') && snapshot.groupColors.has(nodeIds[0])
      ? snapshot.groupColors.get(nodeIds[0])!
      : key === '__other__' || key.startsWith('__other_')
        ? '#9aa0a6'
        : groupColor(index + (GROUP_PALETTE.length - 3));
    const cluster: ClusterAggregateNode = {
      id,
      key,
      by,
      label,
      displayLabel: `${label} · ${nodeIds.length} 个节点`,
      nodeIds,
      representatives: makeRepresentatives(nodeIds, snapshot, degree, k, options.selectedId, options.fixedIds),
      count: nodeIds.length,
      color,
    };
    clusters.push(cluster);
    for (const id2 of nodeIds) nodeToCluster.set(id2, cluster.id);
  });

  const edgeCounts = new Map<string, { sourceKey: string; targetKey: string; count: number }>();
  let hiddenInternalEdges = 0;
  for (const edge of snapshot.edges) {
    const sourceCluster = nodeToCluster.get(edge.source);
    const targetCluster = nodeToCluster.get(edge.target);
    if (!sourceCluster || !targetCluster) continue;
    if (sourceCluster === targetCluster) {
      hiddenInternalEdges += 1;
      continue;
    }
    const sourceKey = sourceCluster.replace(/^cluster\|/, '');
    const targetKey = targetCluster.replace(/^cluster\|/, '');
    const key = `${sourceCluster}\u0000${targetCluster}`;
    const entry = edgeCounts.get(key) ?? { sourceKey, targetKey, count: 0 };
    entry.count += 1;
    edgeCounts.set(key, entry);
  }
  const edges: ClusterAggregateEdge[] = Array.from(edgeCounts.entries())
    .map(([key, value]) => {
      const [sourceCluster, targetCluster] = key.split('\u0000');
      return {
        id: `cluster-edge|${value.sourceKey}--${value.targetKey}`,
        source: sourceCluster,
        target: targetCluster,
        sourceKey: value.sourceKey,
        targetKey: value.targetKey,
        count: value.count,
        width: Math.round((1.5 + Math.min(6, Math.log2(value.count + 1) * 1.8)) * 10) / 10,
        label: String(value.count),
      };
    })
    .sort((a, b) => b.count - a.count || a.id.localeCompare(b.id));

  return { by, clusters, edges, nodeToCluster, hiddenInternalEdges };
}

/** 展开某簇：簇内节点 + 一跳外部邻居 + 相关边（供 GraphView 局部渲染）。 */
export function expandCluster(
  snapshot: GraphSnapshot,
  overview: ClusterOverview,
  clusterId: string,
): ClusterExpansion | null {
  const cluster = overview.clusters.find((item) => item.id === clusterId);
  if (!cluster) return null;
  const memberIds = new Set(cluster.nodeIds);
  const neighborIds = new Set<string>();
  const adjacency = new Map<string, string[]>();
  for (const edge of snapshot.edges) {
    // #668：结构边是类定义骨架（默认折叠不画），不计入展开的一跳邻居；
    // edgeIds 仍按全部边收集，显示继续受结构边开关控制。
    if (edge.kind === 'structure') continue;
    const listA = adjacency.get(edge.source) ?? [];
    listA.push(edge.target);
    adjacency.set(edge.source, listA);
    const listB = adjacency.get(edge.target) ?? [];
    listB.push(edge.source);
    adjacency.set(edge.target, listB);
  }
  for (const id of memberIds) {
    for (const neighbor of adjacency.get(id) ?? []) {
      if (!memberIds.has(neighbor)) neighborIds.add(neighbor);
    }
  }
  const nodeIds = new Set<string>([...memberIds, ...neighborIds]);
  const edgeIds = new Set<string>();
  for (const edge of snapshot.edges) {
    if (!nodeIds.has(edge.source) || !nodeIds.has(edge.target)) continue;
    if (memberIds.has(edge.source) || memberIds.has(edge.target)) edgeIds.add(edge.id);
  }
  return {
    clusterId,
    clusterKey: cluster.key,
    memberIds,
    neighborIds,
    nodeIds,
    edgeIds,
  };
}

/** #668 展开簇双区网格的格距与块距：不压缩格距，溢出交 fitWithProfile 收口。 */
export const EXPAND_CELL_WIDTH = 96;
export const EXPAND_CELL_HEIGHT = 64;
export const EXPAND_BLOCK_GAP = 96;

/**
 * #668 展开簇位置：成员区在左、邻居区在右，各块按 ceil(sqrt(n)) 网格排布，
 * 格 96×64、块距 96、整体居中（单侧为空时单区居中）；块内按标签字典序。
 */
export function clusterExpandedPositions(
  snapshot: GraphSnapshot,
  expansion: Pick<ClusterExpansion, 'memberIds' | 'neighborIds'>,
  width: number,
  height: number,
): Map<string, { x: number; y: number }> {
  const positions = new Map<string, { x: number; y: number }>();
  const sorted = (ids: Iterable<string>) => Array.from(ids).sort((a, b) => (
    (snapshot.nodeById.get(a)?.label ?? a).localeCompare(snapshot.nodeById.get(b)?.label ?? b)
    || a.localeCompare(b)
  ));
  const zones = [sorted(expansion.memberIds), sorted(expansion.neighborIds)]
    .filter((ids) => ids.length > 0);
  if (zones.length === 0) return positions;
  const blocks = zones.map((ids) => {
    const cols = Math.max(1, Math.ceil(Math.sqrt(ids.length)));
    const rows = Math.max(1, Math.ceil(ids.length / cols));
    return {
      ids,
      cols,
      width: cols * EXPAND_CELL_WIDTH,
      height: rows * EXPAND_CELL_HEIGHT,
    };
  });
  const totalWidth = blocks.reduce((sum, block) => sum + block.width, 0)
    + (blocks.length - 1) * EXPAND_BLOCK_GAP;
  let cursorX = (width - totalWidth) / 2;
  for (const block of blocks) {
    const top = (height - block.height) / 2;
    block.ids.forEach((id, index) => {
      const col = index % block.cols;
      const row = Math.floor(index / block.cols);
      positions.set(id, {
        x: Math.round(cursorX + col * EXPAND_CELL_WIDTH + EXPAND_CELL_WIDTH / 2),
        y: Math.round(top + row * EXPAND_CELL_HEIGHT + EXPAND_CELL_HEIGHT / 2),
      });
    });
    cursorX += block.width + EXPAND_BLOCK_GAP;
  }
  return positions;
}

/** 聚合总览的确定性网格排布（供 GraphView 应用位置；避免再跑一次力导向）。 */
export function clusterPositions(
  overview: ClusterOverview,
  width: number,
  height: number,
): Map<string, { x: number; y: number }> {
  const count = overview.clusters.length;
  const positions = new Map<string, { x: number; y: number }>();
  if (count === 0) return positions;
  const cols = Math.max(1, Math.ceil(Math.sqrt(count)));
  const rows = Math.max(1, Math.ceil(count / cols));
  const top = 72;
  const usableH = Math.max(160, height - top - 96);
  overview.clusters.forEach((cluster, index) => {
    const col = index % cols;
    const row = Math.floor(index / cols);
    const x = width * ((col + 1) / (cols + 1));
    const y = rows === 1
      ? height / 2
      : top + usableH * (row / Math.max(1, rows - 1));
    positions.set(cluster.id, { x: Math.round(x), y: Math.round(y) });
  });
  return positions;
}
