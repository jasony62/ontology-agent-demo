/**
 * 图谱布局 resolver（#661–#666，docs/GRAPH_LAYOUT.md §2/§3/§8）。
 *
 * 优先级（高 → 低）：
 *   1. 用户临时聚焦（选中 / 搜索 / focus= 深链）→ ego-focus
 *   2. 用户手动布局覆盖（按 domain + view + workspaceId 持久）
 *   3. 领域 config.json 的 graph_layout.profiles[viewMode]
 *   4. 前端内置 profile（迁移期兼容）
 *   5. 自动推导：graph_groups 分层 → hierarchy（≥0.6）→ 类/个体分层 → types 分层
 *   6. 安全降级：聚合总览 / 小图力导向 / 表格总览 / 空图
 *
 * 无结构图的强规则（空图 / 0 边 / 术语层 / 无分组无高覆盖谓词）在自动推导之前判定，
 * 但显式配置、内置 profile 与手动选择优先于自动兜底。
 */

import type { GraphData, GraphGroup } from '../../api/client';
import { buildClusterOverview } from './clusterOverview';
import type { ClusterOverview } from './clusterOverview';
import { buildEgoNeighborhood } from './ego';
import type { EgoHops, EgoNeighborhood } from './ego';
import { buildSnapshot, detectHierarchy, HIERARCHY_SCORE_THRESHOLD } from './infer';
import type { GraphSnapshot, HierarchyCandidate } from './infer';
import { isLayoutStrategy } from './preferences';
import { BUILT_IN_PROFILES } from './profiles';
import {
  deriveGroupProfile,
  deriveKindProfile,
  deriveSemanticProfile,
  deriveTypeProfile,
} from './semanticLayers';
import { decideTableFallback } from './tableOverview';
import type {
  ConfiguredLayoutProfile,
  GraphFallback,
  GraphLayoutConfig,
  GraphLayoutProfile,
  GraphPresentation,
  GraphViewMode,
  LayoutSource,
  LayoutStrategy,
  ManualLayoutStrategy,
} from './types';

function matchesViewMode(profile: GraphLayoutProfile, viewMode: GraphViewMode): boolean {
  const expected = profile.match.viewMode;
  if (!expected) return true;
  return Array.isArray(expected) ? expected.includes(viewMode) : expected === viewMode;
}

/**
 * P1 兼容入口：只按显式内置 profile 命中（agent_task + diff），其余返回 null。
 * 新的布局解析请用 resolveLayout。
 */
export function resolveProfile(
  viewMode: GraphViewMode,
  domain?: string | null,
): GraphLayoutProfile | null {
  const normalizedDomain = (domain ?? '').trim();
  if (!normalizedDomain) return null;
  return BUILT_IN_PROFILES.find((profile) => (
    (!profile.match.domain || profile.match.domain === normalizedDomain)
    && matchesViewMode(profile, viewMode)
  )) ?? null;
}

/** 选择器结果名（不暴露算法名，docs/GRAPH_LAYOUT.md §3.1）。 */
export const LAYOUT_STRATEGY_LABELS: Record<LayoutStrategy, string> = {
  'semantic-layers': '按角色分层',
  hierarchy: '按层级',
  'cluster-overview': '聚合总览',
  'force-fallback': '力导向（全量关系，节点多时慎用）',
  'ego-focus': '聚焦当前节点',
};

/** 页脚使用的短结果名。 */
const SHORT_STRATEGY_LABELS: Record<LayoutStrategy, string> = {
  'semantic-layers': '按角色分层',
  hierarchy: '按层级',
  'cluster-overview': '聚合总览',
  'force-fallback': '力导向',
  'ego-focus': '聚焦当前节点',
};

const FALLBACK_LABELS: Record<GraphFallback, string> = {
  'table-overview': '表格总览',
  empty: '空图',
};

/** 布局选择器六项：自动 + 五种图布局。 */
export const LAYOUT_SELECTOR_OPTIONS: ReadonlyArray<{ value: ManualLayoutStrategy; label: string }> = [
  { value: 'auto', label: '自动（推荐）' },
  { value: 'semantic-layers', label: LAYOUT_STRATEGY_LABELS['semantic-layers'] },
  { value: 'hierarchy', label: LAYOUT_STRATEGY_LABELS.hierarchy },
  { value: 'cluster-overview', label: LAYOUT_STRATEGY_LABELS['cluster-overview'] },
  { value: 'force-fallback', label: LAYOUT_STRATEGY_LABELS['force-fallback'] },
  { value: 'ego-focus', label: LAYOUT_STRATEGY_LABELS['ego-focus'] },
];

export function presentationName(presentation: GraphPresentation | null | undefined): string {
  if (!presentation) return '';
  if (presentation === 'table-overview' || presentation === 'empty') return FALLBACK_LABELS[presentation];
  return SHORT_STRATEGY_LABELS[presentation];
}

function sourceLabel(
  source: LayoutSource,
  presentation: GraphPresentation,
  strategy: LayoutStrategy | null,
): string {
  if (source === 'selection') return '聚焦 · 当前节点';
  const prefix = source === 'manual'
    ? '手工'
    : source === 'config'
      ? '领域配置'
      : source === 'built-in'
        ? '内置'
        : '自动';
  const name = strategy ? SHORT_STRATEGY_LABELS[strategy] : FALLBACK_LABELS[presentation as GraphFallback] ?? presentationName(presentation);
  return `${prefix} · ${name}`;
}

export interface ResolvedLayout {
  presentation: GraphPresentation;
  /** 图布局策略；table-overview / empty 时为 null */
  strategy: LayoutStrategy | null;
  profile: GraphLayoutProfile | null;
  source: LayoutSource;
  sourceLabel: string;
  /** 手动不适用 / 表格原因等需要明确告知用户的说明 */
  notice: string | null;
  hierarchy: HierarchyCandidate | null;
  ego: EgoNeighborhood | null;
  clusters: ClusterOverview | null;
  tableReason: string | null;
}

export interface ResolveLayoutInput {
  viewMode: GraphViewMode;
  domain?: string | null;
  asserted?: GraphData | null;
  inferred?: GraphData | null;
  groups?: GraphGroup[] | null;
  /** 已构建的规范快照；缺省由 asserted / inferred / groups 现场构建 */
  snapshot?: GraphSnapshot;
  config?: GraphLayoutConfig | null;
  manualStrategy?: ManualLayoutStrategy | LayoutStrategy | null;
  /** 当前选中的节点 id（edge|... 不算） */
  selectionId?: string | null;
  egoHops?: EgoHops;
  /** 表格总览的「尝试画图」：临时进入力导向 */
  forceDraw?: boolean;
  experimental?: boolean;
}

function configuredProfile(
  config: GraphLayoutConfig | null | undefined,
  viewMode: GraphViewMode,
  domain: string,
): GraphLayoutProfile | null {
  const raw: ConfiguredLayoutProfile | undefined = config?.profiles?.[viewMode];
  if (!raw || typeof raw !== 'object') return null;
  const inferredStrategy: LayoutStrategy | null = isLayoutStrategy(raw.strategy)
    ? raw.strategy
    : raw.layers?.length
      ? 'semantic-layers'
      : raw.hierarchy
        ? 'hierarchy'
        : raw.clusters
          ? 'cluster-overview'
          : null;
  if (!inferredStrategy) return null;
  return {
    id: raw.id || `${domain || 'domain'}/${viewMode}`,
    match: { domain: domain || undefined, viewMode },
    strategy: inferredStrategy,
    layers: raw.layers,
    hierarchy: raw.hierarchy,
    clusters: raw.clusters,
    labels: raw.labels,
    edges: raw.edges,
    fit: raw.fit,
  };
}

function builtInProfile(viewMode: GraphViewMode, domain: string): GraphLayoutProfile | null {
  if (!domain) return null;
  return BUILT_IN_PROFILES.find((profile) => (
    (!profile.match.domain || profile.match.domain === domain)
    && matchesViewMode(profile, viewMode)
  )) ?? null;
}

function autoHierarchyProfile(
  snapshot: GraphSnapshot,
  viewMode: GraphViewMode,
  domain: string,
  predicate: string,
): GraphLayoutProfile {
  return {
    id: `auto/hierarchy/${viewMode}`,
    match: { domain: domain || undefined, viewMode },
    strategy: 'hierarchy',
    hierarchy: { predicate, direction: 'down', sinkAtTop: true },
    labels: { mode: snapshot.nodeCount <= 24 ? 'all' : 'topN', topN: 12 },
    edges: { crossLayerOpacity: 0.55, labels: 'hover' },
    fit: { padding: 28, maxZoom: 1.1, includeLabels: true },
  };
}

function autoClusterProfile(
  viewMode: GraphViewMode,
  domain: string,
  overview: ClusterOverview,
): GraphLayoutProfile {
  const by: 'group' | 'type' = overview.by === 'group' ? 'group' : 'type';
  return {
    id: `auto/cluster-overview/${viewMode}`,
    match: { domain: domain || undefined, viewMode },
    strategy: 'cluster-overview',
    clusters: {
      by,
      representatives: 3,
    },
    labels: { mode: 'cluster-only' },
    fit: { padding: 28, maxZoom: 1.1, includeLabels: true },
  };
}

function forceResolution(
  source: LayoutSource,
  snapshot: GraphSnapshot,
  viewMode: GraphViewMode,
  domain: string,
): ResolvedLayout {
  const profile: GraphLayoutProfile = {
    id: `force/${source}/${viewMode}`,
    match: { domain: domain || undefined, viewMode },
    strategy: 'force-fallback',
    labels: { mode: snapshot.nodeCount <= 24 ? 'all' : 'topN', topN: 12 },
    fit: { padding: 28, maxZoom: 1.1, includeLabels: true },
  };
  return {
    presentation: 'force-fallback',
    strategy: 'force-fallback',
    profile,
    source,
    sourceLabel: sourceLabel(source, 'force-fallback', 'force-fallback'),
    notice: null,
    hierarchy: null,
    ego: null,
    clusters: null,
    tableReason: null,
  };
}

function emptyResolution(): ResolvedLayout {
  return {
    presentation: 'empty',
    strategy: null,
    profile: null,
    source: 'fallback',
    sourceLabel: sourceLabel('fallback', 'empty', null),
    notice: '当前视图没有可显示的节点',
    hierarchy: null,
    ego: null,
    clusters: null,
    tableReason: '当前视图没有可显示的节点',
  };
}

function tableResolution(reason: string | null, hierarchy: HierarchyCandidate | null): ResolvedLayout {
  return {
    presentation: 'table-overview',
    strategy: null,
    profile: null,
    source: 'fallback',
    sourceLabel: sourceLabel('fallback', 'table-overview', null),
    notice: reason,
    hierarchy,
    ego: null,
    clusters: null,
    tableReason: reason,
  };
}

function semanticResolution(
  profile: GraphLayoutProfile,
  source: LayoutSource,
  hierarchy: HierarchyCandidate | null = null,
): ResolvedLayout {
  return {
    presentation: 'semantic-layers',
    strategy: 'semantic-layers',
    profile,
    source,
    sourceLabel: sourceLabel(source, 'semantic-layers', 'semantic-layers'),
    notice: null,
    hierarchy,
    ego: null,
    clusters: null,
    tableReason: null,
  };
}

function hierarchyResolution(
  snapshot: GraphSnapshot,
  viewMode: GraphViewMode,
  domain: string,
  source: LayoutSource,
  baseProfile: GraphLayoutProfile | null,
  candidate: HierarchyCandidate | null,
  explicitPredicate?: string,
): ResolvedLayout | null {
  if (snapshot.nodeCount === 0) return null;
  const predicate = explicitPredicate || candidate?.predicate || '';
  if (!predicate) return null;
  let profile: GraphLayoutProfile;
  if (source === 'manual' || source === 'config' || source === 'built-in') {
    profile = {
      ...(baseProfile ?? {}),
      id: baseProfile?.id ?? `${source}/hierarchy/${viewMode}`,
      match: baseProfile?.match ?? { domain: domain || undefined, viewMode },
      strategy: 'hierarchy',
      hierarchy: {
        predicate,
        direction: baseProfile?.hierarchy?.direction ?? 'down',
        sinkAtTop: baseProfile?.hierarchy?.sinkAtTop ?? true,
      },
      labels: baseProfile?.labels ?? {
        mode: snapshot.nodeCount <= 24 ? 'all' : 'topN',
        topN: 12,
      },
      fit: baseProfile?.fit ?? { padding: 28, maxZoom: 1.1, includeLabels: true },
    } as GraphLayoutProfile;
  } else {
    profile = autoHierarchyProfile(snapshot, viewMode, domain, predicate);
  }
  return {
    presentation: 'hierarchy',
    strategy: 'hierarchy',
    profile,
    source,
    sourceLabel: sourceLabel(source, 'hierarchy', 'hierarchy'),
    notice: null,
    hierarchy: candidate,
    ego: null,
    clusters: null,
    tableReason: null,
  };
}

function clusterResolution(
  snapshot: GraphSnapshot,
  viewMode: GraphViewMode,
  domain: string,
  source: LayoutSource,
  baseProfile: GraphLayoutProfile | null,
  explicitOptions?: { by?: 'group' | 'type' | 'community'; representatives?: number; maxClusters?: number },
  selectionId?: string | null,
): ResolvedLayout | null {
  const overview = buildClusterOverview(snapshot, {
    by: explicitOptions?.by,
    representatives: explicitOptions?.representatives ?? 3,
    maxClusters: explicitOptions?.maxClusters,
    selectedId: selectionId,
  });
  if (!overview) return null;
  const profile = baseProfile
    ? {
      ...baseProfile,
      strategy: 'cluster-overview' as const,
      clusters: {
        by: (overview.by === 'group' ? 'group' : 'type') as 'group' | 'type' | 'community',
        representatives: explicitOptions?.representatives ?? baseProfile.clusters?.representatives ?? 3,
        maxClusters: baseProfile.clusters?.maxClusters,
      },
    }
    : autoClusterProfile(viewMode, domain, overview);
  return {
    presentation: 'cluster-overview',
    strategy: 'cluster-overview',
    profile,
    source,
    sourceLabel: sourceLabel(source, 'cluster-overview', 'cluster-overview'),
    notice: null,
    hierarchy: null,
    ego: null,
    clusters: overview,
    tableReason: null,
  };
}

function egoResolution(
  snapshot: GraphSnapshot,
  source: LayoutSource,
  selectionId: string,
  hops: EgoHops,
  baseProfile: GraphLayoutProfile | null,
): ResolvedLayout | null {
  const ego = buildEgoNeighborhood(snapshot, selectionId, hops);
  if (!ego) return null;
  return {
    presentation: 'ego-focus',
    strategy: 'ego-focus',
    profile: baseProfile,
    source,
    sourceLabel: sourceLabel(source, 'ego-focus', 'ego-focus'),
    notice: null,
    hierarchy: null,
    ego,
    clusters: null,
    tableReason: null,
  };
}

function resolveForProfileStrategy(
  profile: GraphLayoutProfile,
  snapshot: GraphSnapshot,
  input: ResolveLayoutInput,
  domain: string,
  source: LayoutSource,
  candidate: HierarchyCandidate | null,
): ResolvedLayout | null {
  const selectionId = input.selectionId && !input.selectionId.startsWith('edge|')
    ? input.selectionId.trim()
    : '';
  const hops: EgoHops = input.egoHops === 2 ? 2 : 1;
  switch (profile.strategy) {
    case 'semantic-layers':
      if (!profile.layers?.length) return null;
      return semanticResolution(profile, source, candidate);
    case 'hierarchy':
      return hierarchyResolution(
        snapshot,
        input.viewMode,
        domain,
        source,
        profile,
        candidate,
        profile.hierarchy?.predicate,
      );
    case 'cluster-overview':
      return clusterResolution(
        snapshot,
        input.viewMode,
        domain,
        source,
        profile,
        profile.clusters,
        selectionId,
      );
    case 'ego-focus':
      if (!selectionId) return null;
      return egoResolution(snapshot, source, selectionId, hops, profile);
    case 'force-fallback':
      if (snapshot.nodeCount === 0) return null;
      return forceResolution(source, snapshot, input.viewMode, domain);
    default:
      return null;
  }
}

function effectiveConfig(input: ResolveLayoutInput, domain: string): GraphLayoutConfig | null {
  // 导入的本体不是领域包，不读取 config.json 的 graph_layout（#666）。
  return domain === 'imported' ? null : input.config ?? null;
}

function manualSemanticProfile(
  snapshot: GraphSnapshot,
  input: ResolveLayoutInput,
  domain: string,
): GraphLayoutProfile | null {
  const viewMode = input.viewMode;
  const configured = configuredProfile(effectiveConfig(input, domain), viewMode, domain);
  if (configured?.strategy === 'semantic-layers' && configured.layers?.length) return configured;
  const builtIn = builtInProfile(viewMode, domain);
  if (builtIn?.strategy === 'semantic-layers' && builtIn.layers?.length) return builtIn;
  const options = { viewMode, domain };
  return deriveGroupProfile(snapshot, options)
    ?? deriveKindProfile(snapshot, options)
    ?? deriveTypeProfile(snapshot, options)
    ?? deriveSemanticProfile(snapshot, options);
}

function autoResolve(
  snapshot: GraphSnapshot,
  input: ResolveLayoutInput,
  domain: string,
): ResolvedLayout {
  const viewMode = input.viewMode;
  const candidate = detectHierarchy(snapshot);
  const decision = decideTableFallback(snapshot, {
    domain,
    hierarchyScore: candidate?.score ?? 0,
    experimental: Boolean(input.experimental),
  });
  if (decision.fallback === 'empty') return emptyResolution();
  if (decision.fallback === 'table-overview') {
    return tableResolution(decision.reason, candidate);
  }

  const options = { viewMode, domain };

  // 领域声明的 graph_groups 是显式语义分栏约定，优先于自动层级。
  const groupProfile = deriveGroupProfile(snapshot, options);
  if (groupProfile) return semanticResolution(groupProfile, 'auto', candidate);

  // 高覆盖无环谓词 → 层级布局（阈值 0.6，低于阈值不强行拉树）。
  if (candidate && candidate.score >= HIERARCHY_SCORE_THRESHOLD) {
    const resolved = hierarchyResolution(
      snapshot,
      viewMode,
      domain,
      'auto',
      null,
      candidate,
      candidate.predicate,
    );
    if (resolved) return resolved;
  }

  // 导入态按 class / individual 分层；其他领域按 types 分层。
  const kindProfile = domain === 'imported' ? deriveKindProfile(snapshot, options) : null;
  if (kindProfile) return semanticResolution(kindProfile, 'auto', candidate);
  const typeProfile = deriveTypeProfile(snapshot, options);
  if (typeProfile) return semanticResolution(typeProfile, 'auto', candidate);

  // 安全降级：大图聚合总览 / 小图力导向 / 中等图聚合或表格。
  if (snapshot.nodeCount > 40 || snapshot.edgeCount > 80) {
    const cluster = clusterResolution(snapshot, viewMode, domain, 'fallback', null, undefined, input.selectionId);
    if (cluster) return cluster;
    return tableResolution('当前图规模较大且缺少可读结构，以表格总览展示', candidate);
  }
  if (snapshot.nodeCount <= 30 && snapshot.edgeCount <= 60) {
    return forceResolution('fallback', snapshot, viewMode, domain);
  }
  const cluster = clusterResolution(snapshot, viewMode, domain, 'fallback', null, undefined, input.selectionId);
  if (cluster) return cluster;
  return tableResolution('当前图缺少可读结构，以表格总览展示', candidate);
}

export function resolveLayout(input: ResolveLayoutInput): ResolvedLayout {
  const domain = (input.domain ?? '').trim();
  const snapshot = input.snapshot ?? buildSnapshot({
    asserted: input.asserted,
    inferred: input.inferred,
    viewMode: input.viewMode,
    groups: input.groups,
  });

  // 旧行为：#635 GraphView 在无数据（props 都未传）时仍走一次 fcose，
  // 不能把「尚未提供数据」与「已提供空图」混为一谈。
  if (!snapshot.hasData) {
    return forceResolution('fallback', snapshot, input.viewMode, domain);
  }
  if (snapshot.nodeCount === 0) return emptyResolution();

  const selectionId = input.selectionId && !input.selectionId.startsWith('edge|')
    ? input.selectionId.trim()
    : '';
  const config = effectiveConfig(input, domain);
  if (selectionId && snapshot.nodeById.has(selectionId)) {
    const autoBase = configuredProfile(config, input.viewMode, domain)
      ?? builtInProfile(input.viewMode, domain);
    const ego = egoResolution(
      snapshot,
      'selection',
      selectionId,
      input.egoHops === 2 ? 2 : 1,
      autoBase?.strategy === 'semantic-layers' ? autoBase : null,
    );
    if (ego) return ego;
  }

  const manual = input.manualStrategy && input.manualStrategy !== 'auto'
    && isLayoutStrategy(input.manualStrategy)
    ? input.manualStrategy
    : null;
  if (manual) {
    const candidate = detectHierarchy(snapshot);
    let resolved: ResolvedLayout | null = null;
    if (manual === 'semantic-layers') {
      const profile = manualSemanticProfile(snapshot, input, domain);
      resolved = profile ? semanticResolution(profile, 'manual', candidate) : null;
    } else if (manual === 'hierarchy') {
      resolved = hierarchyResolution(
        snapshot,
        input.viewMode,
        domain,
        'manual',
        null,
        candidate,
        candidate?.predicate,
      );
    } else if (manual === 'cluster-overview') {
      resolved = clusterResolution(
        snapshot,
        input.viewMode,
        domain,
        'manual',
        null,
        undefined,
        selectionId,
      );
    } else if (manual === 'force-fallback') {
      resolved = snapshot.nodeCount > 0
        ? forceResolution('manual', snapshot, input.viewMode, domain)
        : null;
    } else if (manual === 'ego-focus') {
      resolved = selectionId
        ? egoResolution(snapshot, 'manual', selectionId, input.egoHops === 2 ? 2 : 1, null)
        : null;
    }
    if (resolved) return resolved;
    const fallback = resolveWithoutManual(input, snapshot);
    return {
      ...fallback,
      notice: '当前图不适合该布局，已回退到自动',
    };
  }

  if (input.forceDraw && snapshot.nodeCount > 0) {
    return forceResolution('fallback', snapshot, input.viewMode, domain);
  }

  const configured = configuredProfile(config, input.viewMode, domain);
  if (configured) {
    const candidate = detectHierarchy(snapshot);
    const resolved = resolveForProfileStrategy(
      configured,
      snapshot,
      input,
      domain,
      'config',
      candidate,
    );
    if (resolved) return resolved;
  }

  const builtIn = builtInProfile(input.viewMode, domain);
  if (builtIn) {
    const candidate = detectHierarchy(snapshot);
    const resolved = resolveForProfileStrategy(
      builtIn,
      snapshot,
      input,
      domain,
      'built-in',
      candidate,
    );
    if (resolved) return resolved;
  }

  return autoResolve(snapshot, input, domain);
}

function resolveWithoutManual(
  input: ResolveLayoutInput,
  snapshot: GraphSnapshot,
): ResolvedLayout {
  return resolveLayout({ ...input, snapshot, manualStrategy: 'auto' });
}
