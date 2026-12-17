/**
 * #665 邻域聚焦（docs/GRAPH_LAYOUT.md §5.4）。
 *
 * 以选中节点为中心取 1 / 2 跳邻域：只渲染邻域节点与边，其余隐藏但不删除。
 */

import type { GraphSnapshot } from './infer';

export type EgoHops = 1 | 2;

export interface EgoNeighborhood {
  centerId: string;
  centerLabel: string;
  hops: EgoHops;
  nodeIds: Set<string>;
  edgeIds: Set<string>;
  /** 节点到中心的跳数，供同心圆排布 */
  distance: Map<string, number>;
}

export function buildEgoNeighborhood(
  snapshot: GraphSnapshot,
  centerId: string,
  hops: EgoHops = 1,
): EgoNeighborhood | null {
  const center = snapshot.nodeById.get(centerId);
  if (!center) return null;
  const adjacency = new Map<string, string[]>();
  for (const edge of snapshot.edges) {
    const a = adjacency.get(edge.source) ?? [];
    a.push(edge.target);
    adjacency.set(edge.source, a);
    const b = adjacency.get(edge.target) ?? [];
    b.push(edge.source);
    adjacency.set(edge.target, b);
  }
  const distance = new Map<string, number>([[centerId, 0]]);
  const queue: string[] = [centerId];
  while (queue.length > 0) {
    const current = queue.shift()!;
    const currentDistance = distance.get(current)!;
    if (currentDistance >= hops) continue;
    for (const neighbor of adjacency.get(current) ?? []) {
      if (distance.has(neighbor)) continue;
      distance.set(neighbor, currentDistance + 1);
      queue.push(neighbor);
    }
  }
  const nodeIds = new Set(distance.keys());
  const edgeIds = new Set<string>();
  for (const edge of snapshot.edges) {
    if (nodeIds.has(edge.source) && nodeIds.has(edge.target)) edgeIds.add(edge.id);
  }
  return {
    centerId,
    centerLabel: center.label,
    hops,
    nodeIds,
    edgeIds,
    distance,
  };
}

/** 同心圆排布：中心居中，1 跳 / 2 跳分别落在内圈 / 外圈。 */
export function egoPositions(
  snapshot: GraphSnapshot,
  ego: EgoNeighborhood,
  width: number,
  height: number,
): Map<string, { x: number; y: number }> {
  const positions = new Map<string, { x: number; y: number }>();
  const cx = width / 2;
  const cy = height / 2;
  positions.set(ego.centerId, { x: Math.round(cx), y: Math.round(cy) });
  const rings = new Map<number, string[]>();
  for (const [id, dist] of ego.distance) {
    if (dist === 0) continue;
    const list = rings.get(dist) ?? [];
    list.push(id);
    rings.set(dist, list);
  }
  const baseRadius = Math.min(width, height) * 0.24;
  for (const [dist, ids] of rings) {
    const sorted = ids.slice().sort((a, b) => (
      (snapshot.nodeById.get(a)?.label ?? a).localeCompare(snapshot.nodeById.get(b)?.label ?? b)
      || a.localeCompare(b)
    ));
    const radius = baseRadius * dist;
    sorted.forEach((id, index) => {
      const angle = (2 * Math.PI * index) / Math.max(1, sorted.length) - Math.PI / 2;
      positions.set(id, {
        x: Math.round(cx + Math.cos(angle) * radius),
        y: Math.round(cy + Math.sin(angle) * radius),
      });
    });
  }
  return positions;
}
