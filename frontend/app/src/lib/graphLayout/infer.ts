/**
 * #661/#662 图谱规范化与自动推导（docs/GRAPH_LAYOUT.md §2/§3/§5）。
 *
 * 把后端返回的 asserted / inferred 两条链路按当前视图合并成一份只读快照，
 * 后续的语义分层、层级评分、聚合、表格兜底、聚焦都在同一份快照上工作，
 * 不依赖 cytoscape，便于纯函数单测。
 */

import type { GraphData, GraphGroup } from '../../api/client';
import { buildGroupView } from '../graphGroups';
import type { GraphViewMode } from './types';

export interface SnapshotNode {
  id: string;
  label: string;
  type: 'class' | 'individual' | 'property';
  types: string[];
  /** 领域声明的分组名；未声明 / 非个体为空串 */
  group: string;
  inferred: boolean;
}

export type SnapshotEdgeKind = 'structure' | 'business' | 'inferred';

export interface SnapshotEdge {
  id: string;
  source: string;
  target: string;
  label: string;
  kind: SnapshotEdgeKind;
  structure: boolean;
  inferred: boolean;
}

export interface GraphSnapshot {
  hasData: boolean;
  viewMode: GraphViewMode;
  nodes: SnapshotNode[];
  edges: SnapshotEdge[];
  nodeById: Map<string, SnapshotNode>;
  edgeById: Map<string, SnapshotEdge>;
  nodeCount: number;
  edgeCount: number;
  groupCount: number;
  individualCount: number;
  businessEdgeCount: number;
  structureEdgeCount: number;
  inferredEdgeCount: number;
  groupLabels: Map<string, string>;
  groupColors: Map<string, string>;
}

export interface SnapshotInput {
  asserted?: GraphData | null;
  inferred?: GraphData | null;
  viewMode: GraphViewMode;
  groups?: GraphGroup[] | null;
}

function edgeKey(edge: NonNullable<GraphData['edges']>[number]): string {
  return edge.id || `${edge.source}--${edge.label}--${edge.target}`;
}

/** 合并当前视图可见数据为规范化快照；口径与 GraphView 元素构建保持一致。 */
export function buildSnapshot(input: SnapshotInput): GraphSnapshot {
  const { asserted, inferred, viewMode } = input;
  const groupView = buildGroupView(input.groups ?? []);
  const hasData = asserted != null || inferred != null;
  const nodes: SnapshotNode[] = [];
  const edges: SnapshotEdge[] = [];
  const nodeById = new Map<string, SnapshotNode>();
  const edgeById = new Map<string, SnapshotEdge>();

  const canonicalId = new Map<string, string>();
  for (const n of asserted?.nodes ?? []) {
    const id = (n.id ?? '').trim();
    if (id) canonicalId.set(id.toLowerCase(), id);
  }
  const mapId = (id: string) => canonicalId.get(id.toLowerCase()) ?? id;

  const addGraph = (graph: GraphData | null | undefined, inferredFlag: boolean) => {
    if (!graph) return;
    for (const n of graph.nodes ?? []) {
      const rawId = (n.id ?? '').trim();
      const id = inferredFlag ? mapId(rawId) : rawId;
      if (!id || nodeById.has(id)) continue;
      const type = n.type === 'class' ? 'class' : n.type === 'property' ? 'property' : 'individual';
      const node: SnapshotNode = {
        id,
        label: (n.label ?? '').trim() || id,
        type,
        types: (n.types ?? []).map((t) => String(t)),
        group: groupView.groupOf.get(id) ?? '',
        inferred: inferredFlag,
      };
      nodes.push(node);
      nodeById.set(id, node);
    }
    for (const e of graph.edges ?? []) {
      const source = inferredFlag ? mapId(e.source) : e.source;
      const target = inferredFlag ? mapId(e.target) : e.target;
      if (!nodeById.has(source) || !nodeById.has(target)) continue;
      const id = edgeKey(e);
      if (!id || edgeById.has(id)) continue;
      const kind: SnapshotEdgeKind = inferredFlag
        ? 'inferred'
        : e.kind === 'structure'
          ? 'structure'
          : 'business';
      const edge: SnapshotEdge = {
        id,
        source,
        target,
        label: e.label ?? '',
        kind,
        structure: kind === 'structure',
        inferred: inferredFlag,
      };
      edges.push(edge);
      edgeById.set(id, edge);
    }
  };

  if (viewMode === 'diff') {
    addGraph(inferred, true);
  } else {
    addGraph(asserted, false);
    if (viewMode === 'materialized') addGraph(inferred, true);
  }

  const groupSet = new Set<string>();
  for (const node of nodes) {
    if (node.group) groupSet.add(node.group);
  }
  const groupLabels = new Map<string, string>();
  for (const group of input.groups ?? []) {
    groupLabels.set(group.name, ((group.label ?? '').trim()) || group.name);
  }

  return {
    hasData,
    viewMode,
    nodes,
    edges,
    nodeById,
    edgeById,
    nodeCount: nodes.length,
    edgeCount: edges.length,
    groupCount: groupSet.size,
    individualCount: nodes.filter((n) => n.type === 'individual').length,
    businessEdgeCount: edges.filter((e) => e.kind === 'business').length,
    structureEdgeCount: edges.filter((e) => e.structure).length,
    inferredEdgeCount: edges.filter((e) => e.inferred).length,
    groupLabels,
    groupColors: groupView.colorOf,
  };
}

export interface HierarchyCandidate {
  predicate: string;
  /** 覆盖节点数 / 可见节点数 */
  coverage: number;
  /** 去掉回边后的最大 DAG 比例 */
  acyclicRatio: number;
  /** 方向一致性：没有正反双向冲突的比例 */
  directionConsistency: number;
  /** coverage × acyclicRatio × directionConsistency */
  score: number;
  edgeIds: string[];
  backEdgeIds: string[];
}

export const HIERARCHY_SCORE_THRESHOLD = 0.6;

/** DFS 找回边（指向当前递归栈上的边）：有环时保留这些边但布局降透明。 */
export function findBackEdges(
  edges: Array<{ id: string; source: string; target: string }>,
  nodeIds?: Iterable<string>,
): Set<string> {
  const adjacency = new Map<string, Array<{ id: string; target: string }>>();
  const allNodes = new Set<string>(nodeIds ?? []);
  for (const edge of edges) {
    allNodes.add(edge.source);
    allNodes.add(edge.target);
    const list = adjacency.get(edge.source) ?? [];
    list.push({ id: edge.id, target: edge.target });
    adjacency.set(edge.source, list);
  }
  const state = new Map<string, 0 | 1 | 2>();
  const back = new Set<string>();
  const visit = (node: string) => {
    state.set(node, 1);
    for (const next of adjacency.get(node) ?? []) {
      const mark = state.get(next.target) ?? 0;
      if (mark === 1) {
        back.add(next.id);
      } else if (mark === 0) {
        visit(next.target);
      }
    }
    state.set(node, 2);
  };
  for (const node of Array.from(allNodes).sort()) {
    if ((state.get(node) ?? 0) === 0) visit(node);
  }
  return back;
}

/**
 * #662 hierarchyScore：对每条候选谓词（GraphEdge.label）构图，
 * 计算覆盖率 × 无环比例 × 方向一致性，返回得分最高的谓词。
 * 低于 0.6 不判定为层级图（由调用方用 HIERARCHY_SCORE_THRESHOLD 判断）。
 */
export function detectHierarchy(snapshot: GraphSnapshot): HierarchyCandidate | null {
  if (snapshot.nodeCount === 0 || snapshot.edgeCount === 0) return null;
  const byPredicate = new Map<string, SnapshotEdge[]>();
  for (const edge of snapshot.edges) {
    const label = edge.label || '';
    if (!label) continue;
    const list = byPredicate.get(label) ?? [];
    list.push(edge);
    byPredicate.set(label, list);
  }
  let best: HierarchyCandidate | null = null;
  for (const [predicate, edges] of byPredicate) {
    const incident = new Set<string>();
    const pairs = new Map<string, Set<string>>();
    for (const edge of edges) {
      incident.add(edge.source);
      incident.add(edge.target);
      const key = edge.source < edge.target
        ? `${edge.source}\u0000${edge.target}`
        : `${edge.target}\u0000${edge.source}`;
      const dirs = pairs.get(key) ?? new Set<string>();
      dirs.add(`${edge.source}\u0000${edge.target}`);
      pairs.set(key, dirs);
    }
    const coverage = snapshot.nodeCount > 0 ? incident.size / snapshot.nodeCount : 0;
    const back = findBackEdges(edges, snapshot.nodes.map((n) => n.id));
    const acyclicRatio = edges.length > 0 ? (edges.length - back.size) / edges.length : 0;
    let conflictPairs = 0;
    for (const dirs of pairs.values()) {
      if (dirs.size > 1) conflictPairs += 1;
    }
    const directionConsistency = pairs.size > 0 ? 1 - conflictPairs / pairs.size : 0;
    const score = coverage * acyclicRatio * directionConsistency;
    const candidate: HierarchyCandidate = {
      predicate,
      coverage,
      acyclicRatio,
      directionConsistency,
      score,
      edgeIds: edges.map((e) => e.id),
      backEdgeIds: Array.from(back),
    };
    if (
      !best
      || candidate.score > best.score + 1e-12
      || (Math.abs(candidate.score - best.score) <= 1e-12 && (
        candidate.coverage > best.coverage
        || (candidate.coverage === best.coverage && candidate.predicate.localeCompare(best.predicate) < 0)
      ))
    ) {
      best = candidate;
    }
  }
  return best;
}

/** 节点度数（按快照内去重边计，供排序 / 选代表共用）。 */
export function snapshotDegree(snapshot: GraphSnapshot): Map<string, number> {
  const degree = new Map<string, number>();
  for (const edge of snapshot.edges) {
    degree.set(edge.source, (degree.get(edge.source) ?? 0) + 1);
    degree.set(edge.target, (degree.get(edge.target) ?? 0) + 1);
  }
  return degree;
}
