import type { Core, NodeSingular } from 'cytoscape';
import type { GraphLayoutProfile, LayerSpec } from './types';

/** 按 profile 的 `layers[].match` 判定节点所属分栏；未命中返回 'other'。 */
export function matchLayerKey(
  profile: GraphLayoutProfile | null | undefined,
  types: string[],
): string {
  if (!profile?.layers?.length) return 'other';
  const lowered = types.map((type) => String(type).toLowerCase());
  for (const layer of profile.layers) {
    const { typesAny, typesAll } = layer.match;
    if (typesAny?.length && !typesAny.some((type) => lowered.includes(String(type).toLowerCase()))) continue;
    if (typesAll?.length && !typesAll.every((type) => lowered.includes(String(type).toLowerCase()))) continue;
    // P1 只按范围声明的类型判定分栏；kind / group 匹配留到 P2 通用语义分层。
    if (!typesAny?.length && !typesAll?.length) continue;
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
 * 「推理新增」的三栏讲解布局骨架（P1 只服务 agent_task/diff profile）。
 *
 * 布局语义由 profile 驱动：
 * - `layers[].at` 决定每栏在 x 轴的位置；
 * - `layers[].match.typesAny` 在 elementsFromGraphData 里决定节点 `layer`；
 * - `layers[].orderBy` 决定栏内排序（度数 / 标签 / 拓扑深度）；
 * - 未匹配节点保持原有「居中按度数排序」行为。
 */
export function applyReadableDiffLayout(cy: Core, profile: GraphLayoutProfile): void {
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
  // 未匹配节点保持现有行为：居中按度数排序。
  columns.push({
    key: 'other',
    axis: 'x',
    at: 0.5,
    nodes: nodes.filter((node) => layerOf(node) === 'other').sort(byDegree),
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
