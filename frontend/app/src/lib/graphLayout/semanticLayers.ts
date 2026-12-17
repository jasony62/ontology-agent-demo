import type { Core, NodeSingular } from 'cytoscape';
import type { GraphLayoutProfile, GraphViewMode, LayerSpec } from './types';
import type { GraphSnapshot } from './infer';

export interface LayerMatchTarget {
  types?: string[];
  kind?: string;
  group?: string;
}

/** 按 profile 的 `layers[].match` 判定节点所属分栏；未命中返回 'other'。 */
export function matchLayerKey(
  profile: GraphLayoutProfile | null | undefined,
  target: string[] | LayerMatchTarget,
): string {
  if (!profile?.layers?.length) return 'other';
  const normalized: LayerMatchTarget = Array.isArray(target) ? { types: target } : target;
  const lowered = (normalized.types ?? []).map((type) => String(type).toLowerCase());
  const kind = normalized.kind ? String(normalized.kind).toLowerCase() : '';
  const group = normalized.group ? String(normalized.group) : '';
  for (const layer of profile.layers) {
    const { typesAny, typesAll, kind: matchKind, group: matchGroup } = layer.match;
    const hasTypes = Boolean(typesAny?.length || typesAll?.length);
    if (!hasTypes && !matchKind && !matchGroup) continue;
    if (typesAny?.length && !typesAny.some((type) => lowered.includes(String(type).toLowerCase()))) continue;
    if (typesAll?.length && !typesAll.every((type) => lowered.includes(String(type).toLowerCase()))) continue;
    if (matchKind && String(matchKind).toLowerCase() !== kind) continue;
    // 空 group 不匹配任何按组声明的层：避免把「没有分组」误当成单组命中。
    if (matchGroup && (!group || group !== matchGroup)) continue;
    return layer.key;
  }
  return 'other';
}

interface VisibleEdge {
  source: NodeSingular;
  target: NodeSingular;
  label: string;
}

/**
 * 语义分层布局骨架（P1 的「推理新增」三栏与 P2 的通用自动分栏共用）。
 *
 * 布局语义由 profile 驱动：
 * - `layers[].at` 决定每栏 / 每层在轴上的位置；
 * - `layers[].match` 在 elementsFromGraphData 里决定节点 `layer`；
 * - `layers[].orderBy` 决定栏内排序（度数 / 标签 / 拓扑深度）；
 * - 未匹配节点保持原有「居中按度数排序」行为。
 */
export function applySemanticLayersLayout(cy: Core, profile: GraphLayoutProfile): void {
  const width = Math.max(cy.width(), 320);
  const height = Math.max(cy.height(), 320);
  const nodes = cy.nodes().filter((node) => node.visible()).toArray() as unknown as NodeSingular[];
  if (nodes.length === 0) return;

  const visibleEdges: VisibleEdge[] = [];
  const degree = new Map<string, number>();
  cy.edges().forEach((edge) => {
    if (!edge.visible()) return;
    const source = edge.source() as NodeSingular;
    const target = edge.target() as NodeSingular;
    degree.set(source.id(), (degree.get(source.id()) ?? 0) + 1);
    degree.set(target.id(), (degree.get(target.id()) ?? 0) + 1);
    visibleEdges.push({ source, target, label: String(edge.data('label') ?? '') });
  });

  const labelOf = (node: NodeSingular) => String(node.data('label') ?? node.id());
  const byDegree = (a: NodeSingular, b: NodeSingular) => (
    (degree.get(b.id()) ?? 0) - (degree.get(a.id()) ?? 0)
    || labelOf(a).localeCompare(labelOf(b))
  );
  const byLabel = (a: NodeSingular, b: NodeSingular) => (
    labelOf(a).localeCompare(labelOf(b)) || a.id().localeCompare(b.id())
  );

  const orderNodes = (list: NodeSingular[], orderBy?: LayerSpec['orderBy']): NodeSingular[] => {
    if (!orderBy || orderBy.by === 'degree') return [...list].sort(byDegree);
    if (orderBy.by === 'label') return [...list].sort(byLabel);
    const ids = new Set(list.map((node) => node.id()));
    const deps = new Map<string, string[]>();
    if (orderBy.predicate) {
      for (const edge of visibleEdges) {
        if (edge.label !== orderBy.predicate) continue;
        const source = edge.source.id();
        const target = edge.target.id();
        if (!ids.has(source) || !ids.has(target)) continue;
        const depList = deps.get(source) ?? [];
        depList.push(target);
        deps.set(source, depList);
      }
    }
    const depth = new Map<string, number>();
    const depthOf = (id: string, stack: Set<string>): number => {
      if (depth.has(id)) return depth.get(id)!;
      if (stack.has(id)) return 0;
      stack.add(id);
      let value = 0;
      for (const dep of deps.get(id) ?? []) value = Math.max(value, depthOf(dep, stack) + 1);
      stack.delete(id);
      depth.set(id, value);
      return value;
    };
    const direction = orderBy.direction === 'up' ? -1 : 1;
    return [...list].sort((a, b) => (
      direction * (depthOf(a.id(), new Set()) - depthOf(b.id(), new Set()))
      || byDegree(a, b)
    ));
  };

  const layerSpecs = profile.layers ?? [];
  const layerKeys = new Set(layerSpecs.map((layer) => layer.key));
  const layerOf = (node: NodeSingular): string => {
    const key = String(node.data('layer') ?? 'other');
    return layerKeys.has(key) ? key : 'other';
  };

  const columns = layerSpecs.map((layer) => ({
    key: layer.key,
    axis: layer.axis,
    at: layer.at,
    nodes: orderNodes(nodes.filter((node) => layerOf(node) === layer.key), layer.orderBy),
  }));
  const otherNodes = nodes.filter((node) => layerOf(node) === 'other').sort(byDegree);
  const autoGrid = layerSpecs.some((layer) => layer.autoGrid === true);
  if (autoGrid) {
    // 自动推导会补齐残差层；这里只为极端未知类型保留附加列。
    const autoColumns = [...columns];
    if (otherNodes.length > 0) {
      const axis = layerSpecs.some((layer) => layer.axis === 'y') ? 'y' : 'x';
      autoColumns.push({ key: 'other', axis, at: 1, nodes: otherNodes });
    }
    applyAutoGridPositions(autoColumns, width, height);
    return;
  }
  // 未匹配节点保持现有行为：居中按度数排序。
  columns.push({
    key: 'other',
    axis: 'x',
    at: 0.5,
    nodes: otherNodes,
  });

  const top = 72;
  const usable = Math.max(120, height - top - 96);
  for (const column of columns) {
    column.nodes.forEach((node, index) => {
      const fraction = (index + 1) / (column.nodes.length + 1);
      if (column.axis === 'y') {
        node.position({
          x: 72 + (width - 144) * fraction,
          y: Math.round(height * column.at),
        });
      } else {
        node.position({
          x: Math.round(width * column.at),
          y: top + usable * fraction,
        });
      }
    });
  }
}

/** #668 自动推导 profile 的绝对间距网格（不读视口高度压缩间距，溢出交 fitWithProfile）。 */
export const AUTO_GRID_COL_PITCH = 96;
export const AUTO_GRID_ROW_PITCH = 72;
export const AUTO_GRID_BLOCK_GAP = 48;
export const AUTO_GRID_MARGIN = 72;

interface GridColumn {
  axis: 'x' | 'y';
  nodes: NodeSingular[];
}

function applyAutoGridPositions(columns: GridColumn[], width: number, height: number): void {
  const active = columns.filter((column) => column.nodes.length > 0);
  if (active.length === 0) return;
  const horizontal = active.every((column) => column.axis === 'y');
  if (horizontal) {
    // y 轴横带：按可用宽度定列数，orderBy 顺序 row-major 填格，块自上而下堆叠并整体垂直居中。
    const cols = Math.max(1, Math.floor((width - AUTO_GRID_MARGIN * 2) / AUTO_GRID_COL_PITCH));
    const blocks = active.map((column) => ({
      nodes: column.nodes,
      rows: Math.max(1, Math.ceil(column.nodes.length / cols)),
    }));
    const totalHeight = blocks.reduce((sum, block) => sum + block.rows * AUTO_GRID_ROW_PITCH, 0)
      + Math.max(0, blocks.length - 1) * AUTO_GRID_BLOCK_GAP;
    const startX = width / 2 - ((cols - 1) * AUTO_GRID_COL_PITCH) / 2;
    let top = height / 2 - totalHeight / 2;
    for (const block of blocks) {
      block.nodes.forEach((node, index) => {
        const col = index % cols;
        const row = Math.floor(index / cols);
        node.position({
          x: Math.round(startX + col * AUTO_GRID_COL_PITCH),
          y: Math.round(top + row * AUTO_GRID_ROW_PITCH + AUTO_GRID_ROW_PITCH / 2),
        });
      });
      top += block.rows * AUTO_GRID_ROW_PITCH + AUTO_GRID_BLOCK_GAP;
    }
    return;
  }
  // x 轴竖栏：按层数均分槽宽，栏内子列数量随槽宽变化，节点 column-major 填格。
  const slotCount = Math.max(1, columns.length);
  const slotWidth = (width - AUTO_GRID_MARGIN * 2) / slotCount;
  const subCols = Math.max(1, Math.floor((slotWidth - 6) / AUTO_GRID_COL_PITCH));
  columns.forEach((column, index) => {
    const nodesInColumn = column.nodes;
    if (nodesInColumn.length === 0) return;
    const rows = Math.max(1, Math.ceil(nodesInColumn.length / subCols));
    const usedCols = Math.max(1, Math.ceil(nodesInColumn.length / rows));
    const centerX = AUTO_GRID_MARGIN + (index + 0.5) * slotWidth;
    const startX = centerX - ((usedCols - 1) * AUTO_GRID_COL_PITCH) / 2;
    const blockHeight = rows * AUTO_GRID_ROW_PITCH;
    const startY = height / 2 - blockHeight / 2 + AUTO_GRID_ROW_PITCH / 2;
    nodesInColumn.forEach((node, nodeIndex) => {
      const subCol = Math.floor(nodeIndex / rows);
      const row = nodeIndex % rows;
      node.position({
        x: Math.round(startX + subCol * AUTO_GRID_COL_PITCH),
        y: Math.round(startY + row * AUTO_GRID_ROW_PITCH),
      });
    });
  });
}

/** P1 兼容别名：行为与通用 semantic-layers 布局一致。 */
export const applyReadableDiffLayout = applySemanticLayersLayout;

export interface DeriveLayersOptions {
  viewMode: GraphViewMode;
  domain?: string | null;
}

function safeKey(raw: string, fallback: string): string {
  const key = raw
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9\u4e00-\u9fff]+/g, '-')
    .replace(/^-+|-+$/g, '');
  return key || fallback;
}

function displayType(raw: string): string {
  const text = raw.trim();
  if (!text) return '';
  return text.charAt(0).toUpperCase() + text.slice(1);
}

/** 主类型：跳过 owl:Thing / owl:Nothing 这类通用元类型，取第一个业务类型。 */
function primaryType(types: string[]): string {
  const cleaned = types.map((t) => String(t).trim()).filter(Boolean);
  const specific = cleaned.find((t) => !/^(thing|nothing|owl:thing|owl:nothing)$/i.test(t));
  return specific ?? cleaned[0] ?? '';
}

function orderKeysByDirection(
  keys: string[],
  assignOf: (node: GraphSnapshot['nodes'][number]) => string,
  snapshot: GraphSnapshot,
): string[] {
  const flows = new Map<string, number>();
  const countsByKey = new Map<string, Map<string, number>>();
  for (const edge of snapshot.edges) {
    const source = snapshot.nodeById.get(edge.source);
    const target = snapshot.nodeById.get(edge.target);
    if (!source || !target) continue;
    const a = assignOf(source);
    const b = assignOf(target);
    if (!a || !b || a === b) continue;
    const inner = countsByKey.get(a) ?? new Map<string, number>();
    inner.set(b, (inner.get(b) ?? 0) + 1);
    countsByKey.set(a, inner);
  }
  for (const key of keys) flows.set(key, 0);
  for (const [a, inner] of countsByKey) {
    for (const [b, ab] of inner) {
      const ba = countsByKey.get(b)?.get(a) ?? 0;
      const net = ab - ba;
      if (net <= 0) continue;
      // 显著方向：A→B 多于反向则 A 排在前面（左 / 上）
      flows.set(a, (flows.get(a) ?? 0) + net);
      flows.set(b, (flows.get(b) ?? 0) - net);
    }
  }
  const index = new Map(keys.map((key, i) => [key, i]));
  return [...keys].sort((a, b) => (
    (flows.get(b) ?? 0) - (flows.get(a) ?? 0)
    || (index.get(a) ?? 0) - (index.get(b) ?? 0)
  ));
}

function buildProfileFromLayers(
  snapshot: GraphSnapshot,
  options: DeriveLayersOptions,
  entries: Array<{ key: string; label: string; match: LayerSpec['match'] }>,
  residualIndividualLabel = '其他个体',
): GraphLayoutProfile {
  const count = entries.length;
  const horizontal = count <= 4;
  const layers: LayerSpec[] = entries.map((entry, index) => ({
    key: entry.key,
    label: entry.label,
    match: entry.match,
    axis: horizontal ? 'x' : 'y',
    at: (index + 1) / (count + 1),
    orderBy: { by: 'degree' },
    autoGrid: true,
  }));
  return appendResidualLayers(
    snapshot,
    makeProfile(snapshot, options, layers),
    { individualLabel: residualIndividualLabel },
  );
}

/**
 * #668 残差层共用：为自动推导 profile 补齐未命中任何声明层的节点，
 * 按 class / individual / property 分桶（仅非空桶追加，顺序 individual → class → property）。
 * 追加后按总层数重算 at，并沿用声明层的轴向；显式 profile 不调用本函数。
 */
export function appendResidualLayers(
  snapshot: GraphSnapshot,
  profile: GraphLayoutProfile,
  options: { individualLabel?: string } = {},
): GraphLayoutProfile {
  const declared = profile.layers ?? [];
  const declaredKeys = new Set(declared.map((layer) => layer.key));
  const missing = new Set<'individual' | 'class' | 'property'>();
  for (const node of snapshot.nodes) {
    if (matchLayerKey(profile, { types: node.types, kind: node.type, group: node.group }) !== 'other') continue;
    missing.add(node.type);
  }
  const axis: 'x' | 'y' = declared.length > 4 ? 'y' : 'x';
  const labels: Record<'individual' | 'class' | 'property', string> = {
    individual: options.individualLabel ?? '其他个体',
    class: '类（结构定义）',
    property: '属性',
  };
  const used = new Set(declaredKeys);
  const residual: LayerSpec[] = [];
  for (const bucket of ['individual', 'class', 'property'] as const) {
    if (!missing.has(bucket)) continue;
    const base = `__residual_${bucket}`;
    let key = base;
    let suffix = 2;
    while (used.has(key)) {
      key = `${base}_${suffix}`;
      suffix += 1;
    }
    used.add(key);
    residual.push({
      key,
      label: labels[bucket],
      match: { kind: bucket },
      axis,
      at: 0,
      orderBy: { by: 'degree' },
      autoGrid: true,
    });
  }
  const layers = [...declared, ...residual].map((layer, index, all) => ({
    ...layer,
    // 自动推导 profile 一律使用新网格几何，包括没有残差层时。
    autoGrid: true,
    at: (index + 1) / (all.length + 1),
  }));
  return { ...profile, layers };
}

/** 按领域声明的 graph_groups 自动分层（2–6 个非空稳定组）。 */
export function deriveGroupProfile(
  snapshot: GraphSnapshot,
  options: DeriveLayersOptions,
): GraphLayoutProfile | null {
  if (!snapshot || snapshot.nodes.length < 2) return null;
  const total = snapshot.nodes.length;
  const groupMembers = new Map<string, number>();
  for (const node of snapshot.nodes) {
    if (!node.group) continue;
    groupMembers.set(node.group, (groupMembers.get(node.group) ?? 0) + 1);
  }
  if (groupMembers.size < 2 || groupMembers.size > 6) return null;
  // #668 覆盖率门限：已分组个体 / 个体总数 < 0.6（分母为 0 直接不通过）。
  const individuals = snapshot.nodes.filter((node) => node.type === 'individual');
  if (individuals.length === 0) return null;
  const groupedIndividuals = individuals.filter((node) => Boolean(node.group)).length;
  if (groupedIndividuals / individuals.length < 0.6) return null;
  const maxRatio = Math.max(...Array.from(groupMembers.values())) / total;
  if (maxRatio > 0.7) return null;
  const ordered = orderKeysByDirection(
    Array.from(groupMembers.keys()),
    (node) => node.group,
    snapshot,
  );
  return buildProfileFromLayers(snapshot, options, ordered.map((group, index) => ({
    key: safeKey(group, `group-${index}`),
    label: snapshot.groupLabels.get(group) ?? group,
    match: { group },
  })), '未分组个体');
}

/** 按节点 kind 分 class / individual 两层（导入态默认；手动布局也可强制启用）。 */
export function deriveKindProfile(
  snapshot: GraphSnapshot,
  options: DeriveLayersOptions,
): GraphLayoutProfile | null {
  if (!snapshot || snapshot.nodes.length < 2) return null;
  const classCount = snapshot.nodes.filter((n) => n.type === 'class').length;
  const individualCount = snapshot.nodes.filter((n) => n.type === 'individual').length;
  if (classCount === 0 || individualCount === 0) return null;
  return buildProfileFromLayers(snapshot, options, [
    { key: 'class', label: '类', match: { kind: 'class' } },
    { key: 'individual', label: '个体', match: { kind: 'individual' } },
  ]);
}

/** 按节点 types 的第一个业务类型自动分层（2–6 组，单组占比 ≤ 0.65）。 */
export function deriveTypeProfile(
  snapshot: GraphSnapshot,
  options: DeriveLayersOptions,
): GraphLayoutProfile | null {
  if (!snapshot || snapshot.nodes.length < 2) return null;
  const typeCounts = new Map<string, { display: string; count: number }>();
  for (const node of snapshot.nodes) {
    const type = primaryType(node.types);
    if (!type) continue;
    const lower = type.toLowerCase();
    const entry = typeCounts.get(lower) ?? { display: displayType(type), count: 0 };
    entry.count += 1;
    typeCounts.set(lower, entry);
  }
  let groups = Array.from(typeCounts.entries())
    .filter(([, value]) => value.count > 0)
    .sort((a, b) => b[1].count - a[1].count || a[1].display.localeCompare(b[1].display));
  if (groups.length < 2) return null;
  if (groups.length > 6) groups = groups.slice(0, 6);
  const typeCount = snapshot.nodes.filter((n) => primaryType(n.types)).length;
  const maxRatio = groups.length > 0 ? groups[0][1].count / Math.max(1, typeCount) : 1;
  if (groups.length < 2 || maxRatio > 0.65) return null;
  const ordered = orderKeysByDirection(
    groups.map(([lower]) => lower),
    (node) => primaryType(node.types).toLowerCase(),
    snapshot,
  );
  const displayOf = new Map(groups.map(([lower, value]) => [lower, value.display]));
  return buildProfileFromLayers(snapshot, options, ordered.map((lower, index) => ({
    key: safeKey(lower, `type-${index}`),
    label: displayOf.get(lower) ?? displayType(lower),
    match: { typesAny: [lower] },
  })));
}

/**
 * #661 自动语义分层：导入态 class/individual 优先，其次 graph_groups，再次 types。
 * 返回 null 表示当前图没有 2–6 个稳定分组，调用方继续走后续推导。
 */
export function deriveSemanticProfile(
  snapshot: GraphSnapshot,
  options: DeriveLayersOptions,
): GraphLayoutProfile | null {
  if (!snapshot || snapshot.nodes.length < 2) return null;
  const isImported = (options.domain ?? '').trim() === 'imported';
  if (isImported) {
    const kind = deriveKindProfile(snapshot, options);
    if (kind) return kind;
  }
  const grouped = deriveGroupProfile(snapshot, options);
  if (grouped) return grouped;
  return deriveTypeProfile(snapshot, options);
}

function makeProfile(
  snapshot: GraphSnapshot,
  options: DeriveLayersOptions,
  layers: LayerSpec[],
): GraphLayoutProfile {
  const small = snapshot.nodeCount <= 24;
  return {
    id: `auto/semantic-layers/${options.viewMode}`,
    match: {
      domain: (options.domain ?? '').trim() || undefined,
      viewMode: options.viewMode,
    },
    strategy: 'semantic-layers',
    layers,
    labels: { mode: small ? 'all' : 'topN', topN: 12 },
    edges: { hideKinds: ['structure'], crossLayerOpacity: 0.55, labels: 'hover' },
    fit: { padding: 28, maxZoom: 1.1, includeLabels: true },
  };
}
