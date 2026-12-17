/**
 * #664 无结构图表格兜底（docs/GRAPH_LAYOUT.md §3.2）。
 *
 * 四类稳定判定（命中任一出 table-overview / empty）：
 * 1. 节点数 = 0 → empty；
 * 2. 边数 = 0 → 表格；
 * 3. 边 > 0 但分组 < 2 且无高覆盖谓词 → 表格；
 * 4. 术语层本体：个体为 0 且业务边为 0 → 表格。
 *
 * 模块度 < 0.2、标签覆盖率 < 0.5 为实验性阈值：只留接口，不进默认路径。
 */

import { detectHierarchy, HIERARCHY_SCORE_THRESHOLD } from './infer';
import type { GraphSnapshot } from './infer';
import type { GraphFallback } from './types';

export const MODULARITY_THRESHOLD = 0.2;
export const LABEL_COVERAGE_THRESHOLD = 0.5;

export type TableRule = 'empty' | 'term-layer' | 'no-edges' | 'no-structure' | 'experimental';

export interface TableFallbackDecision {
  fallback: GraphFallback | null;
  rule: TableRule | null;
  reason: string | null;
}

export interface TableDecisionOptions {
  domain?: string | null;
  /** resolver 已算好的最高层级分；缺省由本函数自行检测 */
  hierarchyScore?: number | null;
  /** 实验性信号（模块度 / 标签覆盖率），默认 false 不影响判定 */
  experimental?: boolean;
  modularityThreshold?: number;
  labelCoverageThreshold?: number;
}

export interface ExperimentalSignals {
  modularity: number;
  labelCoverage: number;
  lowModularity: boolean;
  lowLabelCoverage: boolean;
  shouldFallback: boolean;
}

/** 标签覆盖率：节点有可读标签（非空且不是回落的 id）的比例。 */
export function labelCoverage(snapshot: GraphSnapshot): number {
  if (snapshot.nodeCount === 0) return 0;
  const labeled = snapshot.nodes.filter((n) => n.label.trim() && n.label.trim() !== n.id).length;
  return labeled / snapshot.nodeCount;
}

/**
 * 近似模块度：按当前分组（group / class-individual / type）作社区划分。
 * 每个节点归属一个社区；无分组时视为单社区（模块度 0）。
 */
export function graphModularity(snapshot: GraphSnapshot): number {
  if (snapshot.nodeCount === 0 || snapshot.edgeCount === 0) return 0;
  const communityOf = new Map<string, string>();
  for (const node of snapshot.nodes) {
    const community = node.group
      || node.types.find((t) => t && !/^(thing|nothing|owl:thing|owl:nothing)$/i.test(t))
      || node.type;
    communityOf.set(node.id, community);
  }
  const degree = new Map<string, number>();
  let m2 = 0;
  const internal = new Map<string, number>();
  const totalDegree = new Map<string, number>();
  for (const edge of snapshot.edges) {
    const a = communityOf.get(edge.source);
    const b = communityOf.get(edge.target);
    if (!a || !b) continue;
    degree.set(edge.source, (degree.get(edge.source) ?? 0) + 1);
    degree.set(edge.target, (degree.get(edge.target) ?? 0) + 1);
    totalDegree.set(a, (totalDegree.get(a) ?? 0) + 1);
    totalDegree.set(b, (totalDegree.get(b) ?? 0) + 1);
    if (a === b) internal.set(a, (internal.get(a) ?? 0) + 1);
    m2 += 2;
  }
  if (m2 === 0) return 0;
  let modularity = 0;
  const communities = new Set(communityOf.values());
  for (const community of communities) {
    const eIn = (internal.get(community) ?? 0) * 2;
    // 近似：用社区内节点度数之和作为该社区的度数总和近似值
    let dSum = 0;
    for (const node of snapshot.nodes) {
      if (communityOf.get(node.id) !== community) continue;
      dSum += degree.get(node.id) ?? 0;
    }
    modularity += eIn / m2 - (dSum / m2) ** 2;
  }
  return modularity;
}

/** 实验性接口：只在调用方显式开启 experimental 时参与判定。 */
export function evaluateExperimentalSignals(
  snapshot: GraphSnapshot,
  options: { modularityThreshold?: number; labelCoverageThreshold?: number } = {},
): ExperimentalSignals {
  const modularityThreshold = options.modularityThreshold ?? MODULARITY_THRESHOLD;
  const labelThreshold = options.labelCoverageThreshold ?? LABEL_COVERAGE_THRESHOLD;
  const modularity = graphModularity(snapshot);
  const coverage = labelCoverage(snapshot);
  const lowModularity = modularity < modularityThreshold;
  const lowLabelCoverage = coverage < labelThreshold;
  return {
    modularity,
    labelCoverage: coverage,
    lowModularity,
    lowLabelCoverage,
    shouldFallback: lowModularity || lowLabelCoverage,
  };
}

function isDenseBlock(snapshot: GraphSnapshot): boolean {
  if (snapshot.nodeCount <= 1) return false;
  return snapshot.edgeCount >= snapshot.nodeCount * 2.5;
}

/** 四类稳定判定 + 可选实验性判定。 */
export function decideTableFallback(
  snapshot: GraphSnapshot,
  options: TableDecisionOptions = {},
): TableFallbackDecision {
  if (snapshot.nodeCount === 0) {
    return { fallback: 'empty', rule: 'empty', reason: '当前视图没有可显示的节点' };
  }
  // 4. 术语层本体：没有个体，也没有业务边（只剩结构骨架）
  if (snapshot.individualCount === 0 && snapshot.businessEdgeCount === 0) {
    return {
      fallback: 'table-overview',
      rule: 'term-layer',
      reason: '当前本体是纯术语层（0 个业务个体、0 条业务边），先以表格总览展示',
    };
  }
  // 2. 边为 0：无法表达关系
  if (snapshot.edgeCount === 0) {
    return {
      fallback: 'table-overview',
      rule: 'no-edges',
      reason: '当前视图没有连线，先以表格总览展示节点',
    };
  }
  const hierarchyScore = options.hierarchyScore
    ?? (detectHierarchy(snapshot)?.score ?? 0);
  const hasHighCoveragePredicate = hierarchyScore >= HIERARCHY_SCORE_THRESHOLD;
  // 3. 边 > 0 但分组 < 2 且无高覆盖谓词
  if (snapshot.groupCount < 2 && !hasHighCoveragePredicate) {
    // 小图（≤30 节点 / ≤60 边）且不是单稠密块时保留力导向路径，
    // 避免把普通小图误判成“无结构”；大图 / 稠密块才进表格。
    const small = snapshot.nodeCount <= 30 && snapshot.edgeCount <= 60;
    const allowTable = !small || isDenseBlock(snapshot);
    if (allowTable) {
      return {
        fallback: 'table-overview',
        rule: 'no-structure',
        reason: '当前图缺少分组与高覆盖层级关系，先以表格总览展示',
      };
    }
  }
  if (options.experimental) {
    const signals = evaluateExperimentalSignals(snapshot, options);
    if (signals.shouldFallback) {
      return {
        fallback: 'table-overview',
        rule: 'experimental',
        reason: '当前图模块度或标签覆盖率偏低，以表格总览展示',
      };
    }
  }
  return { fallback: null, rule: null, reason: null };
}
