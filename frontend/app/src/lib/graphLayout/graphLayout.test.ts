import { describe, expect, it } from 'vitest';
import type { GraphData, GraphEdge, GraphGroup, GraphNode } from '../../api/client';
import { buildSnapshot, detectHierarchy, findBackEdges } from './infer';
import { applyHierarchyLayout, computeHierarchyLayout } from './hierarchy';
import {
  appendResidualLayers,
  applySemanticLayersLayout,
  deriveGroupProfile,
  deriveKindProfile,
  deriveSemanticProfile,
  deriveTypeProfile,
  matchLayerKey,
} from './semanticLayers';
import {
  buildClusterOverview,
  clusterExpandedPositions,
  clusterPositions,
  expandCluster,
} from './clusterOverview';
import {
  decideTableFallback,
  evaluateExperimentalSignals,
  graphModularity,
  labelCoverage,
} from './tableOverview';
import { buildEgoNeighborhood, egoPositions } from './ego';
import {
  getManualStrategy,
  manualStrategyKey,
  withManualStrategy,
} from './preferences';
import {
  LAYOUT_SELECTOR_OPTIONS,
  LAYOUT_STRATEGY_LABELS,
  resolveLayout,
} from './resolver';
import type { GraphLayoutConfig, GraphLayoutProfile } from './types';

function node(
  id: string,
  type: 'class' | 'individual' | 'property' = 'individual',
  types: string[] = [],
  label = id,
): GraphNode {
  return { id, label, type, types };
}

function edge(
  id: string,
  source: string,
  target: string,
  label: string,
  kind?: GraphEdge['kind'],
): GraphEdge {
  return kind ? { id, source, target, label, kind } : { id, source, target, label };
}

function graph(nodes: GraphNode[], edges: GraphEdge[] = []): GraphData {
  return { nodes, edges };
}

function group(name: string, members: string[], label = name): GraphGroup {
  return { name, class: name, label, members };
}

function snap(
  nodes: GraphNode[],
  edges: GraphEdge[] = [],
  groups: GraphGroup[] = [],
  viewMode: 'asserted' | 'materialized' | 'diff' = 'materialized',
) {
  return buildSnapshot({ asserted: graph(nodes, edges), viewMode, groups });
}

const PROFILE: GraphLayoutProfile = {
  id: 'test/layers',
  match: {},
  strategy: 'semantic-layers',
  layers: [
    { key: 'task', label: '任务', match: { typesAny: ['task'] }, axis: 'x', at: 0.3 },
    {
      key: 'both',
      label: '组合',
      match: { typesAny: ['agent'], typesAll: ['agent', 'executor'] },
      axis: 'x',
      at: 0.5,
    },
    { key: 'cls', label: '类', match: { kind: 'class' }, axis: 'x', at: 0.7 },
    { key: 'grp', label: '甲组', match: { group: 'Alpha' }, axis: 'x', at: 0.9 },
  ],
};

describe('#661 语义分层判定与自动推导', () => {
  it('matchLayerKey 支持 kind / typesAny / typesAll / group，且忽略大小写', () => {
    expect(matchLayerKey(PROFILE, { types: ['Task'], kind: 'individual' })).toBe('task');
    expect(matchLayerKey(PROFILE, { types: ['agent', 'executor'] })).toBe('both');
    expect(matchLayerKey(PROFILE, { types: ['Agent'] })).toBe('other');
    expect(matchLayerKey(PROFILE, { kind: 'CLASS' })).toBe('cls');
    expect(matchLayerKey(PROFILE, { group: 'Alpha' })).toBe('grp');
    // 空 group 不匹配任何按组声明的层
    expect(matchLayerKey(PROFILE, { group: '' })).toBe('other');
    expect(matchLayerKey(PROFILE, { group: 'Beta' })).toBe('other');
    expect(matchLayerKey(null, { kind: 'class' })).toBe('other');
  });

  it('按 graph_groups 推导 2–6 组，并按 A→B 显著方向排序', () => {
    const snapshot = snap(
      [
        node('a1'),
        node('a2'),
        node('b1'),
        node('b2'),
      ],
      [
        edge('e1', 'a1', 'b1', 'uses'),
        edge('e2', 'a2', 'b2', 'uses'),
      ],
      [group('Alpha', ['a1', 'a2'], '甲'), group('Beta', ['b1', 'b2'], '乙')],
    );
    const profile = deriveGroupProfile(snapshot, { viewMode: 'materialized', domain: 'agent_task' })!;
    expect(profile.strategy).toBe('semantic-layers');
    expect(profile.layers?.map((layer) => [layer.key, layer.label])).toEqual([
      ['alpha', '甲'],
      ['beta', '乙'],
    ]);
    expect(profile.layers?.[0].match.group).toBe('Alpha');
    expect(profile.layers?.map((layer) => [layer.axis, layer.at])).toEqual([
      ['x', 1 / 3],
      ['x', 2 / 3],
    ]);
    // 超过 4 组改纵排
    const many = Array.from({ length: 5 }, (_, i) => `g${i}`);
    const wide = snap(
      many.flatMap((g) => [node(`${g}_a`), node(`${g}_b`)]),
      [],
      many.map((g) => group(g, [`${g}_a`, `${g}_b`])),
    );
    const wideProfile = deriveGroupProfile(wide, { viewMode: 'materialized' })!;
    expect(wideProfile.layers).toHaveLength(5);
    expect(wideProfile.layers?.every((layer) => layer.axis === 'y')).toBe(true);
  });

  it('分组不足 2 / 超过 6 / 单组占比过高时不推导', () => {
    const oneGroup = snap([node('a'), node('b')], [], [group('Only', ['a', 'b'])]);
    expect(deriveGroupProfile(oneGroup, { viewMode: 'materialized' })).toBeNull();

    const skewed = snap(
      Array.from({ length: 10 }, (_, i) => node(`n${i}`)),
      [],
      [group('Big', Array.from({ length: 8 }, (_, i) => `n${i}`)), group('Small', ['n8', 'n9'])],
    );
    expect(deriveGroupProfile(skewed, { viewMode: 'materialized' })).toBeNull();

    const groups = Array.from({ length: 7 }, (_, i) => `g${i}`);
    const tooMany = snap(
      groups.flatMap((g) => [node(`${g}_a`), node(`${g}_b`)]),
      [],
      groups.map((g) => group(g, [`${g}_a`, `${g}_b`])),
    );
    expect(deriveGroupProfile(tooMany, { viewMode: 'materialized' })).toBeNull();
  });

  it('按节点 kind 推导 class / individual 两层（导入态默认）', () => {
    const snapshot = snap([
      node('C1', 'class'),
      node('C2', 'class'),
      node('i1', 'individual'),
      node('i2', 'individual'),
    ]);
    const profile = deriveKindProfile(snapshot, { viewMode: 'asserted' })!;
    expect(profile.layers?.map((layer) => [layer.key, layer.label, layer.match.kind])).toEqual([
      ['class', '类', 'class'],
      ['individual', '个体', 'individual'],
    ]);
    // 只有单一种类时不推导
    expect(deriveKindProfile(snap([node('a', 'class'), node('b', 'class')]), {
      viewMode: 'materialized',
    })).toBeNull();
  });

  it('按 types 首个业务类型推导，忽略 owl:Thing 并按边方向排序', () => {
    const snapshot = snap(
      [
        node('p1', 'individual', ['Person']),
        node('p2', 'individual', ['Person']),
        node('o1', 'individual', ['Org']),
        node('o2', 'individual', ['Org']),
      ],
      [edge('e1', 'p1', 'o1', 'uses')],
    );
    const profile = deriveTypeProfile(snapshot, { viewMode: 'materialized' })!;
    expect(profile.layers?.map((layer) => [layer.key, layer.label])).toEqual([
      ['person', 'Person'],
      ['org', 'Org'],
    ]);
    expect(profile.layers?.[0].match).toEqual({ typesAny: ['person'] });
    expect(profile.labels).toEqual({ mode: 'all', topN: 12 });

    const withThing = snap([
      node('p1', 'individual', ['owl:Thing', 'Person']),
      node('p2', 'individual', ['Person']),
      node('o1', 'individual', ['Org']),
      node('o2', 'individual', ['Org']),
    ]);
    // 同为 2 个节点时按显示名排序；owl:Thing 不单独成组
    expect(deriveTypeProfile(withThing, { viewMode: 'materialized' })?.layers?.map((l) => l.key))
      .toEqual(['org', 'person']);
  });

  it('deriveSemanticProfile 导入态优先 kind，其他领域回退 types；无类型返回 null', () => {
    const mixed = snap(
      [
        node('C1', 'class', ['Person']),
        node('i1', 'individual', ['Person']),
        node('i2', 'individual', ['Org']),
        node('i3', 'individual', ['Org']),
      ],
    );
    expect(deriveSemanticProfile(mixed, { viewMode: 'asserted', domain: 'imported' })?.layers
      ?.map((l) => l.key)).toEqual(['class', 'individual']);
    expect(deriveSemanticProfile(mixed, { viewMode: 'materialized', domain: 'agent_task' })?.layers
      ?.map((l) => l.key).sort()).toEqual(['org', 'person']);
    expect(deriveSemanticProfile(snap([node('a'), node('b')]), {
      viewMode: 'materialized', domain: 'agent_task',
    })).toBeNull();
  });
});

describe('#662 规范化、hierarchyScore 与层级布局', () => {
  it('buildSnapshot 合并双链、去重并统计分组与边类别', () => {
    const snapshot = buildSnapshot({
      asserted: graph(
        [
          node('A', 'class'),
          node('a', 'individual', ['A']),
        ],
        [
          edge('s1', 'a', 'A', 'rdf:type', 'structure'),
          edge('b1', 'a', 'a', 'rel'),
        ],
      ),
      inferred: graph(
        [node('a', 'individual', ['A'])],
        [
          edge('i1', 'a', 'A', 'rdf:type'),
          // 与断言边同 id：去重
          edge('b1', 'a', 'a', 'rel'),
        ],
      ),
      viewMode: 'materialized',
      groups: [group('Agents', ['a'], '智能体')],
    });
    expect(snapshot.nodeCount).toBe(2);
    expect(snapshot.edgeCount).toBe(3);
    expect(snapshot.individualCount).toBe(1);
    expect(snapshot.structureEdgeCount).toBe(1);
    expect(snapshot.businessEdgeCount).toBe(1);
    expect(snapshot.inferredEdgeCount).toBe(1);
    expect(snapshot.groupCount).toBe(1);
    expect(snapshot.groupLabels.get('Agents')).toBe('智能体');
    expect(snapshot.nodeById.get('a')?.group).toBe('Agents');
    expect(snapshot.nodeById.get('A')?.group).toBe('');
  });

  it('hierarchyScore = 覆盖率 × 无环比例 × 方向一致性，低于 0.6 不判层级', () => {
    const tree = snap(
      [
        node('r', 'class'),
        node('a', 'class'),
        node('b', 'class'),
        node('c', 'class'),
      ],
      [
        edge('e1', 'a', 'r', 'subClassOf'),
        edge('e2', 'b', 'r', 'subClassOf'),
        edge('e3', 'c', 'a', 'subClassOf'),
      ],
    );
    const candidate = detectHierarchy(tree)!;
    expect(candidate.predicate).toBe('subClassOf');
    expect(candidate.coverage).toBe(1);
    expect(candidate.acyclicRatio).toBe(1);
    expect(candidate.directionConsistency).toBe(1);
    expect(candidate.score).toBeCloseTo(1);
    expect(candidate.backEdgeIds).toEqual([]);

    const cycle = snap(
      [node('a'), node('b'), node('c')],
      [
        edge('e1', 'a', 'b', 'part_of'),
        edge('e2', 'b', 'c', 'part_of'),
        edge('e3', 'c', 'a', 'part_of'),
      ],
    );
    const cyclic = detectHierarchy(cycle)!;
    expect(cyclic.coverage).toBe(1);
    expect(cyclic.acyclicRatio).toBeCloseTo(2 / 3);
    expect(cyclic.directionConsistency).toBe(1);
    expect(cyclic.score).toBeCloseTo(2 / 3);
    expect(cyclic.backEdgeIds).toEqual(['e3']);

    const conflict = snap(
      [node('a'), node('b')],
      [edge('e1', 'a', 'b', 'rel'), edge('e2', 'b', 'a', 'rel')],
    );
    const conflicted = detectHierarchy(conflict)!;
    expect(conflicted.directionConsistency).toBe(0);
    expect(conflicted.score).toBe(0);
    expect(conflicted.backEdgeIds).toHaveLength(1);

    const sparse = snap(
      Array.from({ length: 5 }, (_, i) => node(`n${i}`)),
      [edge('e1', 'n0', 'n1', 'uses')],
    );
    expect(detectHierarchy(sparse)!.score).toBeCloseTo(2 / 5);
    expect(detectHierarchy(sparse)!.score).toBeLessThan(0.6);

    // 空标签不参与候选
    const unlabeled = snap([node('a'), node('b')], [edge('e1', 'a', 'b', '')]);
    expect(detectHierarchy(unlabeled)).toBeNull();
    expect(findBackEdges([{ id: 'x', source: 'a', target: 'a' }]).has('x')).toBe(true);
  });

  it('computeHierarchyLayout 最长路径、被指向方在上、回边保留', () => {
    const snapshot = snap(
      [node('root', 'class'), node('child', 'class'), node('leaf', 'class')],
      [
        edge('e1', 'child', 'root', 'subClassOf'),
        edge('e2', 'leaf', 'child', 'subClassOf'),
      ],
    );
    const down = computeHierarchyLayout(snapshot, { predicate: 'subClassOf' });
    expect(down.depths.get('root')).toBe(0);
    expect(down.depths.get('child')).toBe(1);
    expect(down.depths.get('leaf')).toBe(2);
    expect(down.rows).toEqual([['root'], ['child'], ['leaf']]);
    expect(down.backEdgeIds).toEqual([]);
    expect(down.layerEdgeIds).toEqual(['e1', 'e2']);

    const up = computeHierarchyLayout(snapshot, {
      predicate: 'subClassOf',
      direction: 'up',
      sinkAtTop: false,
    });
    expect(up.rows).toEqual([['leaf'], ['child'], ['root']]);

    const cyclic = snap(
      [node('a'), node('b'), node('c')],
      [
        edge('e1', 'a', 'b', 'part_of'),
        edge('e2', 'b', 'c', 'part_of'),
        edge('e3', 'c', 'a', 'part_of'),
      ],
    );
    const cycleLayout = computeHierarchyLayout(cyclic, { predicate: 'part_of' });
    expect(cycleLayout.backEdgeIds).toHaveLength(1);
    expect(cycleLayout.rows.flat().sort()).toEqual(['a', 'b', 'c']);
    expect(cycleLayout.layerEdgeIds).toHaveLength(3);
  });

  it('类图双层：subClassOf 定类层，rdf:type 个体归到所有类之下', () => {
    const snapshot = snap(
      [
        node('Parent', 'class', [], '父类'),
        node('Child', 'class', ['Parent'], '子类'),
        node('x', 'individual', ['Child'], '实例'),
      ],
      [
        edge('s1', 'Child', 'Parent', 'subClassOf', 'structure'),
        edge('t1', 'x', 'Child', 'rdf:type', 'structure'),
      ],
    );
    const result = computeHierarchyLayout(snapshot, { predicate: 'subClassOf' });
    expect(result.depths.get('Parent')).toBe(0);
    expect(result.depths.get('Child')).toBe(1);
    expect(result.depths.get('x')).toBe(2);
    expect(result.rows).toEqual([['Parent'], ['Child'], ['x']]);
  });

  it('200 个类的 subClassOf 层级可计算（深度与最底层正确）', () => {
    const nodes = Array.from({ length: 200 }, (_, i) => node(`c${i}`, 'class', [], `类${i}`));
    const edges = Array.from({ length: 199 }, (_, i) => (
      edge(`e${i}`, `c${i + 1}`, `c${i}`, 'subClassOf', 'structure')
    ));
    // 补一个个体与一条业务边，避免被 #664 术语层规则拦成表格
    nodes.push(node('item', 'individual', ['c199'], '条目'));
    edges.push(edge('biz', 'item', 'item', 'mentions'));
    const snapshot = snap(nodes, edges);
    const result = computeHierarchyLayout(snapshot, { predicate: 'subClassOf' });
    expect(result.depths.get('c0')).toBe(0);
    expect(result.depths.get('c199')).toBe(199);
    expect(result.depths.get('item')).toBe(200);
    expect(result.rows).toHaveLength(201);
    expect(result.rows[0]).toEqual(['c0']);
    expect(result.rows[200]).toEqual(['item']);
  });

  it('applyHierarchyLayout 给回边打 hierarchy-back 类', () => {
    const toggled: Array<[string, boolean]> = [];
    const nodePositions: Array<{ id: string; pos: { x: number; y: number } }> = [];
    const makeNode = (id: string) => ({
      id: () => id,
      visible: () => true,
      position: (pos: { x: number; y: number }) => { nodePositions.push({ id, pos }); },
      data: () => undefined,
    });
    const makeEdge = (rawId: string, source: string, target: string) => ({
      id: () => `edge|${rawId}`,
      source: () => makeNode(source),
      target: () => makeNode(target),
      toggleClass: (cls: string, on: boolean) => { toggled.push([`${rawId}:${cls}`, on]); },
      data: () => undefined,
      visible: () => true,
    });
    const nodes = [makeNode('a'), makeNode('b')];
    const edges = [makeEdge('e1', 'a', 'b'), makeEdge('e2', 'b', 'a')];
    const cy = {
      width: () => 800,
      height: () => 600,
      nodes: () => ({
        filter: () => ({
          toArray: () => nodes,
        }),
      }),
      edges: () => ({
        forEach: (fn: (edge: unknown) => void) => edges.forEach(fn),
      }),
    } as unknown as Parameters<typeof applyHierarchyLayout>[0];
    const snapshot = snap(
      [node('a'), node('b')],
      [edge('e1', 'a', 'b', 'rel'), edge('e2', 'b', 'a', 'rel')],
    );
    const result = applyHierarchyLayout(cy, snapshot, { predicate: 'rel' });
    expect(result.backEdgeIds).toHaveLength(1);
    expect(nodePositions).toHaveLength(2);
    expect(toggled.some(([key, on]) => key.endsWith(':hierarchy-back') && on)).toBe(true);
    expect(toggled.some(([key, on]) => key.endsWith(':hierarchy-back') && !on)).toBe(true);
  });
});

describe('#663 聚合总览与展开', () => {
  const groupedNodes = [
    node('a', 'individual', [], '甲一'),
    node('b', 'individual', [], '甲二'),
    node('c', 'individual', [], '乙一'),
    node('d', 'individual', [], '乙二'),
  ];
  const groupedEdges = [
    edge('e1', 'a', 'c', 'uses'),
    edge('e2', 'b', 'c', 'uses'),
    edge('e3', 'c', 'd', 'rel'),
  ];
  const groupedSnapshot = snap(
    groupedNodes,
    groupedEdges,
    [group('G1', ['a', 'b'], '第一组'), group('G2', ['c', 'd'], '第二组')],
  );

  it('按 group 聚合：簇节点 / 聚合边数量 / 隐藏内部边 / 代表节点', () => {
    const overview = buildClusterOverview(groupedSnapshot, { representatives: 1, selectedId: 'b' })!;
    expect(overview.by).toBe('group');
    expect(overview.clusters).toHaveLength(2);
    const g1 = overview.clusters.find((cluster) => cluster.key === 'G1')!;
    const g2 = overview.clusters.find((cluster) => cluster.key === 'G2')!;
    expect(g1.displayLabel).toBe('第一组 · 2 个节点');
    expect(g1.count).toBe(2);
    expect(g1.representatives).toEqual(['b']);
    expect(g2.label).toBe('第二组');
    expect(overview.edges).toHaveLength(1);
    expect(overview.edges[0]).toMatchObject({
      source: g1.id,
      target: g2.id,
      sourceKey: 'G1',
      targetKey: 'G2',
      count: 2,
      label: '2',
    });
    expect(overview.edges[0].width).toBeGreaterThan(1.5);
    expect(overview.hiddenInternalEdges).toBe(1);
    expect(overview.nodeToCluster.get('a')).toBe(g1.id);
  });

  it('导入态按顶层类聚合，簇名可读（短名 / label 非 IRI）', () => {
    const snapshot = snap(
      [
        node('Animal', 'class', [], '动物'),
        node('Dog', 'class', ['Animal'], '狗'),
        node('Plant', 'class', [], '植物'),
        node('Tree', 'class', ['Plant'], '树'),
        node('d1', 'individual', ['Dog'], '小汪'),
        node('p1', 'individual', ['Tree'], '小树'),
      ],
      [
        edge('s1', 'Dog', 'Animal', 'subClassOf', 'structure'),
        edge('s2', 'Tree', 'Plant', 'subClassOf', 'structure'),
        edge('t1', 'd1', 'Dog', 'rdf:type', 'structure'),
        edge('t2', 'p1', 'Tree', 'rdf:type', 'structure'),
        edge('b1', 'd1', 'p1', 'uses'),
      ],
    );
    const overview = buildClusterOverview(snapshot, { by: 'top-class', representatives: 1, selectedId: 'd1' })!;
    expect(overview.by).toBe('top-class');
    expect(overview.clusters.map((cluster) => cluster.label).sort()).toEqual(['动物', '植物']);
    const animals = overview.clusters.find((cluster) => cluster.key === 'Animal')!;
    const plants = overview.clusters.find((cluster) => cluster.key === 'Plant')!;
    expect(animals.count).toBe(3);
    expect(plants.count).toBe(3);
    expect(animals.representatives).toEqual(['d1']);
    expect(overview.edges).toHaveLength(1);
    expect(overview.edges[0].count).toBe(1);
    expect(overview.hiddenInternalEdges).toBe(4);
    expect(overview.clusters.every((cluster) => !cluster.label.includes('://'))).toBe(true);
  });

  it('无 group / 顶层类 / types 时按 class-individual 两簇；community 本期返回 null', () => {
    const snapshot = snap([node('C', 'class'), node('i', 'individual')], [edge('e1', 'i', 'C', 'rdf:type')]);
    const byKind = buildClusterOverview(snapshot)!;
    expect(byKind.by).toBe('kind');
    expect(byKind.clusters.map((cluster) => cluster.label).sort()).toEqual(['个体', '类']);
    expect(buildClusterOverview(snapshot, { by: 'community' })).toBeNull();
    expect(buildClusterOverview(snap([node('only')]))).toBeNull();
  });

  it('展开簇：簇内节点 + 一跳外部邻居与相关边，不含更远节点', () => {
    const overview = buildClusterOverview(groupedSnapshot)!;
    const expansion = expandCluster(groupedSnapshot, overview, 'cluster|G1')!;
    expect([...expansion.memberIds].sort()).toEqual(['a', 'b']);
    expect([...expansion.neighborIds]).toEqual(['c']);
    expect([...expansion.nodeIds].sort()).toEqual(['a', 'b', 'c']);
    expect([...expansion.edgeIds].sort()).toEqual(['e1', 'e2']);
    expect(expandCluster(groupedSnapshot, overview, 'cluster|Nope')).toBeNull();
  });

  it('聚合排布是确定性网格，坐标在画布内', () => {
    const overview = buildClusterOverview(groupedSnapshot)!;
    const positions = clusterPositions(overview, 800, 600);
    expect(positions.size).toBe(2);
    const values = [...positions.values()];
    expect(values.every((p) => p.x > 0 && p.x < 800 && p.y > 0 && p.y < 600)).toBe(true);
    expect(positions.get('cluster|G1')?.y).toBe(300);
    expect(clusterPositions({ ...overview, clusters: [] }, 800, 600).size).toBe(0);
  });
});

function applyPositions(
  snapshot: ReturnType<typeof snap>,
  profile: GraphLayoutProfile,
  width = 1000,
  height = 520,
): Map<string, { x: number; y: number }> {
  const positions = new Map<string, { x: number; y: number }>();
  const fakeNodes = snapshot.nodes.map((n) => ({
    id: () => n.id,
    visible: () => true,
    data: (key: string) => {
      if (key === 'label') return n.label;
      if (key === 'layer') {
        return matchLayerKey(profile, { types: n.types, kind: n.type, group: n.group });
      }
      return undefined;
    },
    position: (pos: { x: number; y: number }) => {
      positions.set(n.id, { x: pos.x, y: pos.y });
    },
  }));
  const cy = {
    width: () => width,
    height: () => height,
    nodes: () => ({
      filter: (fn: (node: unknown) => boolean) => ({
        toArray: () => fakeNodes.filter((node) => fn(node)),
      }),
    }),
    edges: () => ({ forEach: () => {} }),
  } as unknown as Parameters<typeof applySemanticLayersLayout>[0];
  applySemanticLayersLayout(cy, profile);
  return positions;
}

function expectNoOverlap(
  positions: Map<string, { x: number; y: number }>,
  minX = 42,
  minY = 38,
): void {
  const list = Array.from(positions.entries());
  for (let i = 0; i < list.length; i += 1) {
    for (let j = i + 1; j < list.length; j += 1) {
      const dx = Math.abs(list[i][1].x - list[j][1].x);
      const dy = Math.abs(list[i][1].y - list[j][1].y);
      expect(
        dx >= minX || dy >= minY,
        `${list[i][0]} 与 ${list[j][0]} 重叠：dx=${dx}, dy=${dy}`,
      ).toBe(true);
    }
  }
}

describe('#668 图谱展示可读性整改', () => {
  it('G8① 4 组横栏补残差后仍 x 轴、不重叠、at 按总层数递增', () => {
    const groupNames = ['G1', 'G2', 'G3', 'G4'];
    const nodes = groupNames.flatMap((g) => [node(`${g}a`), node(`${g}b`)]);
    nodes.push(node('u1'), node('u2'), node('C1', 'class'), node('C2', 'class'));
    const snapshot = snap(
      nodes,
      [],
      groupNames.map((g) => group(g, [`${g}a`, `${g}b`], g)),
    );
    const profile = deriveGroupProfile(snapshot, { viewMode: 'materialized' })!;
    expect(profile.layers?.map((layer) => layer.key)).toEqual([
      'g1', 'g2', 'g3', 'g4', '__residual_individual', '__residual_class',
    ]);
    expect(profile.layers?.map((layer) => layer.label).slice(-2)).toEqual([
      '未分组个体', '类（结构定义）',
    ]);
    expect(profile.layers?.every((layer) => layer.axis === 'x' && layer.autoGrid === true)).toBe(true);
    expect(profile.layers?.map((layer) => layer.at)).toEqual([
      1 / 7, 2 / 7, 3 / 7, 4 / 7, 5 / 7, 6 / 7,
    ]);
    const positions = applyPositions(snapshot, profile, 1000, 600);
    expect(positions.size).toBe(12);
    expectNoOverlap(positions);
    for (const key of ['g1', '__residual_class']) {
      const ys = snapshot.nodes
        .filter((n) => matchLayerKey(profile, { types: n.types, kind: n.type, group: n.group }) === key)
        .map((n) => positions.get(n.id)!.y)
        .sort((a, b) => a - b);
      expect(ys.length).toBeGreaterThan(1);
      expect(ys[1] - ys[0]).toBeGreaterThanOrEqual(72);
    }
  });

  it('G8② 纯 type 推导 + 无类型节点：残差层带图例、无 other', () => {
    const snapshot = snap([
      node('p1', 'individual', ['Person']),
      node('p2', 'individual', ['Person']),
      node('o1', 'individual', ['Org']),
      node('o2', 'individual', ['Org']),
      node('u1', 'individual'),
      node('C1', 'class'),
    ]);
    const profile = deriveTypeProfile(snapshot, { viewMode: 'materialized' })!;
    expect(profile.layers?.map((layer) => layer.label)).toEqual([
      'Org', 'Person', '其他个体', '类（结构定义）',
    ]);
    expect(profile.layers?.slice(-2).map((layer) => layer.match)).toEqual([
      { kind: 'individual' }, { kind: 'class' },
    ]);
    for (const n of snapshot.nodes) {
      expect(matchLayerKey(profile, { types: n.types, kind: n.type, group: n.group })).not.toBe('other');
    }
  });

  it('G8③ 含 property 导入态 kind 推导：属性层可见、簇拆出 __other_property__ 且灰色', () => {
    const snapshot = snap(
      [
        node('C1', 'class'),
        node('i1', 'individual'),
        node('i2', 'individual'),
        node('u1', 'individual'),
        node('p1', 'property'),
      ],
      [],
      [group('G1', ['i1']), group('G2', ['i2'])],
    );
    const kindProfile = deriveKindProfile(snapshot, {
      viewMode: 'asserted', domain: 'imported',
    })!;
    expect(kindProfile.layers?.map((layer) => [layer.key, layer.label, layer.match.kind])).toEqual([
      ['class', '类', 'class'],
      ['individual', '个体', 'individual'],
      ['__residual_property', '属性', 'property'],
    ]);
    expect(kindProfile.layers?.every((layer) => layer.autoGrid === true)).toBe(true);

    const overview = buildClusterOverview(snapshot, { by: 'group' })!;
    const propertyCluster = overview.clusters.find((cluster) => cluster.key === '__other_property__')!;
    expect(propertyCluster.label).toBe('属性');
    expect(propertyCluster.displayLabel).toBe('属性 · 1 个节点');
    expect(propertyCluster.color).toBe('#9aa0a6');
    const classCluster = overview.clusters.find((cluster) => cluster.key === '__other_class__')!;
    expect(classCluster.label).toBe('类（结构定义）');
    expect(classCluster.color).toBe('#9aa0a6');
    const individualCluster = overview.clusters.find((cluster) => cluster.key === '__other_individual__')!;
    expect(individualCluster.label).toBe('未分组个体');
    expect(individualCluster.color).toBe('#9aa0a6');
  });

  it('G8④ 组名恰为 class / ungrouped：残差 key 避撞', () => {
    const snapshot = snap(
      [
        node('c1'), node('c2'),
        node('u1'), node('u2'),
        node('x1'),
        node('free'),
        node('C1', 'class'),
      ],
      [],
      [
        group('class', ['c1', 'c2']),
        group('ungrouped', ['u1', 'u2']),
        group('__residual_class', ['x1']),
      ],
    );
    const profile = deriveGroupProfile(snapshot, { viewMode: 'materialized' })!;
    const keys = profile.layers!.map((layer) => layer.key);
    expect(keys).toEqual([
      'class', 'ungrouped', 'residual-class', '__residual_individual', '__residual_class',
    ]);
    expect(new Set(keys).size).toBe(keys.length);
    expect(matchLayerKey(profile, { kind: 'individual', group: 'class' })).toBe('class');
    expect(matchLayerKey(profile, { kind: 'individual', group: 'ungrouped' })).toBe('ungrouped');
    expect(matchLayerKey(profile, { kind: 'individual', group: '' })).toBe('__residual_individual');
    expect(matchLayerKey(profile, { kind: 'class', group: '' })).toBe('__residual_class');

    const colliding: GraphLayoutProfile = {
      id: 'test/collision',
      match: {},
      strategy: 'semantic-layers',
      layers: [{
        key: '__residual_class', label: '占位', match: { group: 'none' }, axis: 'x', at: 0.5,
      }],
    };
    const appended = appendResidualLayers(snapshot, colliding);
    expect(appended.layers?.map((layer) => layer.key)).toContain('__residual_class_2');
    expect(appended.layers?.map((layer) => layer.key)).toContain('__residual_individual');
    expect(appended.layers?.every((layer) => layer.autoGrid === true)).toBe(true);
  });

  it('G8⑤ 120 节点单层 + 可用高 455：间距 ≥72/96 无重叠，fit 缩放可接受', () => {
    const nodes = Array.from({ length: 120 }, (_, i) => (
      node(`n${i}`, 'individual', [], `节点${String(i).padStart(3, '0')}`)
    ));
    const snapshot = snap(nodes);
    const profile: GraphLayoutProfile = {
      id: 'test/auto-grid',
      match: {},
      strategy: 'semantic-layers',
      layers: [{
        key: 'all',
        label: '全部',
        match: { kind: 'individual' },
        axis: 'y',
        at: 0.5,
        orderBy: { by: 'label' },
        autoGrid: true,
      }],
    };
    const positions = applyPositions(snapshot, profile, 1000, 455);
    expect(positions.size).toBe(120);
    const xs = [...new Set([...positions.values()].map((p) => p.x))].sort((a, b) => a - b);
    const ys = [...new Set([...positions.values()].map((p) => p.y))].sort((a, b) => a - b);
    expect(xs).toHaveLength(8);
    expect(ys).toHaveLength(15);
    for (let i = 1; i < xs.length; i += 1) expect(xs[i] - xs[i - 1]).toBeGreaterThanOrEqual(96);
    for (let i = 1; i < ys.length; i += 1) expect(ys[i] - ys[i - 1]).toBeGreaterThanOrEqual(72);
    expectNoOverlap(positions);
    const spanY = ys[ys.length - 1] - ys[0];
    expect(spanY).toBe(14 * 72);
    const fitZoom = Math.min((1000 - 56) / (7 * 96 + 34), (455 - 56) / (spanY + 30));
    expect(fitZoom).toBeGreaterThan(0.3);
  });

  it('G8⑥ 分组覆盖率 <0.6 或个体数为 0 时不推导 group，回落 kind/type 正常', () => {
    const lowCoverage = snap(
      [
        node('a1', 'individual', ['Person']),
        node('a2', 'individual', ['Person']),
        node('a3', 'individual', ['Person']),
        node('b1', 'individual', ['Org']),
        node('b2', 'individual', ['Org']),
        node('f1', 'individual', ['Person']),
        node('f2', 'individual', ['Person']),
        node('f3', 'individual', ['Org']),
        node('f4', 'individual', ['Org']),
        node('f5', 'individual', ['Org']),
      ],
      [],
      [group('G1', ['a1', 'a2', 'a3']), group('G2', ['b1', 'b2'])],
    );
    expect(deriveGroupProfile(lowCoverage, { viewMode: 'materialized' })).toBeNull();
    const fallback = deriveSemanticProfile(lowCoverage, {
      viewMode: 'materialized', domain: 'agent_task',
    })!;
    expect(fallback.layers?.map((layer) => layer.key)).toEqual(
      expect.arrayContaining(['org', 'person']),
    );

    const noIndividuals = snap(
      [node('C1', 'class'), node('C2', 'class')],
      [],
      [group('G1', ['C1']), group('G2', ['C2'])],
    );
    expect(deriveGroupProfile(noIndividuals, { viewMode: 'materialized' })).toBeNull();
  });

  it('G1 agent_task 5 组 + 残差：7 层 y 轴网格、类独立层无重叠、顺序与图例保持', () => {
    const groupDefs: Array<[string, number]> = [
      ['Agent', 5], ['Task', 5], ['Capability', 5], ['Tool', 5], ['Constraint', 4],
    ];
    const nodes = [];
    const groups: GraphGroup[] = [];
    for (const [name, count] of groupDefs) {
      const members = Array.from({ length: count }, (_, i) => `${name.toLowerCase()}_${i}`);
      members.forEach((id) => nodes.push(node(id, 'individual', [], id)));
      groups.push(group(name, members));
    }
    for (let i = 0; i < 5; i += 1) nodes.push(node(`free_${i}`, 'individual', [], `未分组${i}`));
    for (let i = 0; i < 26; i += 1) nodes.push(node(`C${i}`, 'class', [], `类${i}`));
    const snapshot = snap(nodes, [], groups);
    const profile = deriveGroupProfile(snapshot, {
      viewMode: 'materialized', domain: 'agent_task',
    })!;
    expect(profile.layers?.map((layer) => layer.key)).toEqual([
      'agent', 'task', 'capability', 'tool', 'constraint',
      '__residual_individual', '__residual_class',
    ]);
    expect(profile.layers?.slice(5).map((layer) => layer.label)).toEqual([
      '未分组个体', '类（结构定义）',
    ]);
    expect(profile.layers?.every((layer) => layer.axis === 'y' && layer.autoGrid === true)).toBe(true);
    expect(profile.layers?.map((layer) => layer.at)).toEqual([
      1 / 8, 2 / 8, 3 / 8, 4 / 8, 5 / 8, 6 / 8, 7 / 8,
    ]);
    for (const n of snapshot.nodes) {
      expect(matchLayerKey(profile, { types: n.types, kind: n.type, group: n.group })).not.toBe('other');
    }
    const positions = applyPositions(snapshot, profile, 1200, 720);
    expect(positions.size).toBe(55);
    expectNoOverlap(positions);
    const classPositions = snapshot.nodes
      .filter((n) => n.type === 'class')
      .map((n) => positions.get(n.id)!);
    expect(new Set(classPositions.map((p) => p.x)).size).toBe(11);
    expect(new Set(classPositions.map((p) => p.y)).size).toBe(3);
  });

  it('显式 profile 不设 autoGrid：保持原几何', () => {
    const snapshot = snap([node('a'), node('b')]);
    const profile: GraphLayoutProfile = {
      id: 'test/explicit',
      match: {},
      strategy: 'semantic-layers',
      layers: [{
        key: 'one', label: '一', match: { kind: 'individual' }, axis: 'x', at: 0.5,
      }],
    };
    expect(profile.layers?.[0].autoGrid).toBeUndefined();
    const positions = applyPositions(snapshot, profile, 800, 600);
    expect(positions.get('a')).toEqual({ x: 400, y: 216 });
    expect(positions.get('b')).toEqual({ x: 400, y: 360 });
  });

  it('G2/G3 聚合总览：其他按类型拆簇仅 group；展开双区网格不重叠且邻居不含结构边', () => {
    const groupDefs: Array<[string, number]> = [
      ['Agent', 5], ['Task', 5], ['Capability', 5], ['Tool', 5], ['Constraint', 4],
    ];
    const nodes = [];
    const groups: GraphGroup[] = [];
    for (const [name, count] of groupDefs) {
      const members = Array.from({ length: count }, (_, i) => `${name.toLowerCase()}_${i}`);
      members.forEach((id) => nodes.push(node(id, 'individual', [], id)));
      groups.push(group(name, members));
    }
    for (let i = 0; i < 5; i += 1) nodes.push(node(`free_${i}`, 'individual', [], `未分组${i}`));
    for (let i = 0; i < 26; i += 1) nodes.push(node(`C${i}`, 'class', [], `类${i}`));
    const edges = [
      edge('s1', 'free_0', 'C0', 'rdf:type', 'structure'),
      edge('b1', 'free_0', 'C1', 'rel'),
      edge('b2', 'C1', 'C2', 'rel'),
    ];
    const snapshot = snap(nodes, edges, groups);
    const overview = buildClusterOverview(snapshot, { by: 'group' })!;
    expect(overview.clusters).toHaveLength(7);
    expect(overview.clusters.map((cluster) => cluster.key)).toEqual(
      expect.arrayContaining([
        'Agent', 'Task', 'Capability', 'Tool', 'Constraint',
        '__other_individual__', '__other_class__',
      ]),
    );
    const ungrouped = overview.clusters.find((cluster) => cluster.key === '__other_individual__')!;
    expect(ungrouped.count).toBe(5);
    const expansion = expandCluster(snapshot, overview, ungrouped.id)!;
    expect(expansion.memberIds.size).toBe(5);
    expect(expansion.neighborIds.has('C0')).toBe(false);
    expect(expansion.neighborIds.has('C1')).toBe(true);
    expect(expansion.neighborIds.has('C2')).toBe(false);
    expect(Array.from(expansion.edgeIds).sort()).toEqual(['b1']);

    for (const cluster of overview.clusters) {
      const item = expandCluster(snapshot, overview, cluster.id)!;
      const positions = clusterExpandedPositions(snapshot, item, 1000, 500);
      expect(positions.size).toBe(item.nodeIds.size);
      expectNoOverlap(positions);
      if (item.memberIds.size > 0 && item.neighborIds.size > 0) {
        const memberMaxX = Math.max(...Array.from(item.memberIds).map((id) => positions.get(id)!.x));
        const neighborMinX = Math.min(...Array.from(item.neighborIds).map((id) => positions.get(id)!.x));
        expect(memberMaxX).toBeLessThan(neighborMinX);
      }
    }
    // 单侧为空（无邻居）时单区整体居中
    const constraint = overview.clusters.find((cluster) => cluster.key === 'Constraint')!;
    const constraintExpansion = expandCluster(snapshot, overview, constraint.id)!;
    expect(constraintExpansion.neighborIds.size).toBe(0);
    const centered = clusterExpandedPositions(snapshot, constraintExpansion, 1000, 500);
    const avgX = Array.from(constraintExpansion.memberIds)
      .reduce((sum, id) => sum + centered.get(id)!.x, 0) / constraintExpansion.memberIds.size;
    expect(Math.abs(avgX - 500)).toBeLessThanOrEqual(1);

    // 非 group 视角不拆「其他」：type 视角保留单一 __other__「其他」
    const typed = snap([
      node('p1', 'individual', ['Person']),
      node('p2', 'individual', ['Person']),
      node('o1', 'individual', ['Org']),
      node('o2', 'individual', ['Org']),
      node('u1', 'individual'),
    ]);
    const byType = buildClusterOverview(typed, { by: 'type' })!;
    const other = byType.clusters.find((cluster) => cluster.key === '__other__')!;
    expect(other.label).toBe('其他');
    expect(other.color).toBe('#9aa0a6');
    const typeKeys = byType.clusters.map((cluster) => cluster.key);
    expect(typeKeys).toContain('__other__');
    expect(typeKeys).not.toContain('__other_individual__');
  });

  it('展开簇：结构边不计入一跳邻居，edgeIds 仍按全边口径收集', () => {
    const snapshot = snap(
      [
        node('m1'), node('m2'), node('n1'), node('n2'),
      ],
      [
        edge('e1', 'm1', 'm2', 'rdf:type', 'structure'),
        edge('e2', 'm1', 'n1', 'rdf:type', 'structure'),
        edge('e3', 'm1', 'n2', 'uses'),
        edge('e4', 'm2', 'n2', 'rdf:type', 'structure'),
      ],
      [group('G1', ['m1', 'm2']), group('G2', ['n1', 'n2'])],
    );
    const overview = buildClusterOverview(snapshot, { by: 'group' })!;
    const expansion = expandCluster(snapshot, overview, 'cluster|G1')!;
    expect(Array.from(expansion.neighborIds)).toEqual(['n2']);
    expect(Array.from(expansion.nodeIds).sort()).toEqual(['m1', 'm2', 'n2']);
    expect(Array.from(expansion.edgeIds).sort()).toEqual(['e1', 'e3', 'e4']);
  });
});

describe('#664 无结构图表格兜底', () => {
  it('空图 → empty；0 边 → no-edges；纯术语层 → term-layer', () => {
    expect(decideTableFallback(snap([]))).toMatchObject({
      fallback: 'empty',
      rule: 'empty',
    });
    expect(decideTableFallback(snap([node('a')]))).toMatchObject({
      fallback: 'table-overview',
      rule: 'no-edges',
    });
    const termLayer = snap(
      [node('A', 'class'), node('B', 'class')],
      [edge('s1', 'B', 'A', 'subClassOf', 'structure')],
    );
    const term = decideTableFallback(termLayer);
    expect(term).toMatchObject({ fallback: 'table-overview', rule: 'term-layer' });
    expect(term.reason).toContain('纯术语层');
  });

  it('边 > 0 但无分组且无高覆盖谓词：大图入表格，小图保留力导向', () => {
    const largeNodes = Array.from({ length: 35 }, (_, i) => node(`n${i}`));
    const largeEdges = Array.from({ length: 35 }, (_, i) => (
      edge(`e${i}`, `n${i}`, `n${(i + 1) % 35}`, `p${i}`)
    ));
    expect(decideTableFallback(snap(largeNodes, largeEdges))).toMatchObject({
      fallback: 'table-overview',
      rule: 'no-structure',
    });

    const smallNodes = Array.from({ length: 5 }, (_, i) => node(`n${i}`));
    const smallEdges = [
      edge('e1', 'n0', 'n1', 'p1'),
      edge('e2', 'n1', 'n2', 'p2'),
      edge('e3', 'n2', 'n3', 'p3'),
      edge('e4', 'n3', 'n4', 'p4'),
    ];
    expect(decideTableFallback(snap(smallNodes, smallEdges))).toEqual({
      fallback: null,
      rule: null,
      reason: null,
    });
  });

  it('模块度 / 标签覆盖率是实验性接口，默认不参与判定', () => {
    const snapshot = snap(
      [node('a'), node('b'), node('c'), node('d')],
      [edge('e1', 'a', 'b', 'rel'), edge('e2', 'c', 'd', 'rel')],
      [group('G1', ['a', 'b']), group('G2', ['c', 'd'])],
    );
    expect(labelCoverage(snapshot)).toBe(0);
    expect(graphModularity(snapshot)).toBeCloseTo(0.5);
    const signals = evaluateExperimentalSignals(snapshot);
    expect(signals.lowLabelCoverage).toBe(true);
    expect(signals.shouldFallback).toBe(true);
    expect(decideTableFallback(snapshot)).toMatchObject({ fallback: null, rule: null });
    expect(decideTableFallback(snapshot, { experimental: true })).toMatchObject({
      fallback: 'table-overview',
      rule: 'experimental',
    });
  });

  it('表格可搜索、排序、点行选中与尝试画图（由组件集成用例覆盖交互）', () => {
    // 纯函数部分：四类判定理由可直接用于表格头部展示
    const term = decideTableFallback(snap([node('A', 'class')]));
    expect(term.reason).toBeTruthy();
  });
});

describe('#665 聚焦邻域与手动布局偏好', () => {
  const chain = snap(
    [node('a'), node('b'), node('c'), node('d')],
    [
      edge('e1', 'a', 'b', 'rel'),
      edge('e2', 'b', 'c', 'rel'),
      edge('e3', 'c', 'd', 'rel'),
    ],
  );

  it('1 跳 / 2 跳邻域只收邻域节点与边，缺失中心返回 null', () => {
    const one = buildEgoNeighborhood(chain, 'b', 1)!;
    expect([...one.nodeIds].sort()).toEqual(['a', 'b', 'c']);
    expect([...one.edgeIds].sort()).toEqual(['e1', 'e2']);
    expect(one.distance.get('b')).toBe(0);
    expect(one.distance.get('a')).toBe(1);
    expect(one.distance.has('d')).toBe(false);

    const two = buildEgoNeighborhood(chain, 'b', 2)!;
    expect([...two.nodeIds].sort()).toEqual(['a', 'b', 'c', 'd']);
    expect([...two.edgeIds].sort()).toEqual(['e1', 'e2', 'e3']);
    expect(two.distance.get('d')).toBe(2);
    expect(buildEgoNeighborhood(chain, 'missing', 1)).toBeNull();
  });

  it('同心圆排布：中心居中，1 跳内圈、2 跳外圈', () => {
    const ego = buildEgoNeighborhood(chain, 'b', 2)!;
    const positions = egoPositions(chain, ego, 800, 600);
    expect(positions.get('b')).toEqual({ x: 400, y: 300 });
    const base = Math.min(800, 600) * 0.24;
    const radius = (id: string) => {
      const pos = positions.get(id)!;
      return Math.hypot(pos.x - 400, pos.y - 300);
    };
    expect(radius('a')).toBeCloseTo(base, 0);
    expect(radius('d')).toBeCloseTo(base * 2, 0);
  });

  it('手动策略记忆键含 domain + view，导入态带 workspaceId', () => {
    expect(manualStrategyKey('agent_task', 'materialized')).toBe('agent_task::materialized');
    expect(manualStrategyKey('imported', 'asserted', 'ws-1')).toBe('imported::asserted::ws-1');
    expect(manualStrategyKey('', 'diff')).toBe('default::diff');
    expect(manualStrategyKey(' agent_task ', 'diff', ' ws ')).toBe('agent_task::diff::ws');
  });

  it('手动策略读写只认合法值，auto / 空映射返回 undefined', () => {
    const map = withManualStrategy(undefined, 'agent_task::diff', 'hierarchy')!;
    expect(map).toEqual({ 'agent_task::diff': 'hierarchy' });
    expect(getManualStrategy(map, 'agent_task::diff')).toBe('hierarchy');
    expect(getManualStrategy({ key: 'not-a-layout' }, 'key')).toBeNull();
    expect(getManualStrategy(null, 'key')).toBeNull();

    const withOther = withManualStrategy(map, 'other::diff', 'cluster-overview')!;
    expect(withOther).toEqual({
      'agent_task::diff': 'hierarchy',
      'other::diff': 'cluster-overview',
    });
    expect(withManualStrategy(withOther, 'agent_task::diff', 'auto')).toEqual({
      'other::diff': 'cluster-overview',
    });
    expect(withManualStrategy(map, 'agent_task::diff', 'auto')).toBeUndefined();
    expect(withManualStrategy({ bad: 'oops' }, 'k', 'hierarchy')).toEqual({ k: 'hierarchy' });
  });
});

describe('#661–#666 resolver 优先级与选择器结果名', () => {
  const groupNodes = [
    node('a1'),
    node('a2'),
    node('b1'),
    node('b2'),
  ];
  const groupEdges = [
    edge('e1', 'a1', 'b1', 'uses'),
    edge('e2', 'a2', 'b2', 'uses'),
  ];
  const grouped = graph(groupNodes, groupEdges);
  const groups = [group('G1', ['a1', 'a2'], '甲组'), group('G2', ['b1', 'b2'], '乙组')];

  const hierarchyNodes = [
    node('c1', 'class'),
    node('c2', 'class'),
    node('c3', 'class'),
    node('i1', 'individual'),
    node('i2', 'individual'),
    node('i3', 'individual'),
  ];
  const hierarchyEdges = [
    edge('s1', 'c3', 'c2', 'subClassOf', 'structure'),
    edge('s2', 'c2', 'c1', 'subClassOf', 'structure'),
    edge('t1', 'i1', 'c3', 'rdf:type', 'structure'),
    edge('t2', 'i2', 'c2', 'rdf:type', 'structure'),
    edge('t3', 'i3', 'c1', 'rdf:type', 'structure'),
    edge('biz', 'i1', 'i2', 'uses'),
  ];
  const hierarchyGraph = graph(hierarchyNodes, hierarchyEdges);

  it('选择器六项结果名可读、不暴露算法名', () => {
    expect(LAYOUT_SELECTOR_OPTIONS.map((option) => option.value)).toEqual([
      'auto', 'semantic-layers', 'hierarchy', 'cluster-overview', 'force-fallback', 'ego-focus',
    ]);
    expect(LAYOUT_SELECTOR_OPTIONS.map((option) => option.label)).toEqual([
      '自动（推荐）',
      '按角色分层',
      '按层级',
      '聚合总览',
      '力导向（全量关系，节点多时慎用）',
      '聚焦当前节点',
    ]);
    expect(LAYOUT_STRATEGY_LABELS['semantic-layers']).toBe('按角色分层');
  });

  it('自动推导：graph_groups 优先于层级；高覆盖层级；导入态按类/个体；类型分层；小图力导向', () => {
    const groupedResolved = resolveLayout({
      viewMode: 'materialized',
      domain: 'agent_task',
      asserted: grouped,
      groups,
    });
    expect(groupedResolved.presentation).toBe('semantic-layers');
    expect(groupedResolved.source).toBe('auto');
    expect(groupedResolved.sourceLabel).toBe('自动 · 按角色分层');
    expect(groupedResolved.profile?.layers?.map((layer) => layer.key)).toEqual(['g1', 'g2']);

    const hier = resolveLayout({
      viewMode: 'materialized',
      domain: 'agent_task',
      asserted: hierarchyGraph,
    });
    expect(hier.presentation).toBe('hierarchy');
    expect(hier.source).toBe('auto');
    expect(hier.sourceLabel).toBe('自动 · 按层级');
    expect(hier.hierarchy?.predicate).toBe('rdf:type');
    expect(hier.profile?.hierarchy).toMatchObject({
      predicate: 'rdf:type',
      direction: 'down',
      sinkAtTop: true,
    });

    const importedGraph = graph(
      [node('C1', 'class'), node('C2', 'class'), node('i1'), node('i2')],
      [
        edge('s1', 'C1', 'C2', 'subClassOf', 'structure'),
        edge('b1', 'i1', 'i2', 'uses'),
      ],
    );
    const imported = resolveLayout({
      viewMode: 'asserted',
      domain: 'imported',
      asserted: importedGraph,
    });
    expect(imported.presentation).toBe('semantic-layers');
    expect(imported.sourceLabel).toBe('自动 · 按角色分层');
    expect(imported.profile?.layers?.map((layer) => [layer.key, layer.match.kind])).toEqual([
      ['class', 'class'],
      ['individual', 'individual'],
    ]);

    const typed = graph(
      [
        node('p1', 'individual', ['Person']),
        node('p2', 'individual', ['Person']),
        node('o1', 'individual', ['Org']),
        node('o2', 'individual', ['Org']),
      ],
      [edge('e1', 'p1', 'o1', 'uses')],
    );
    const byType = resolveLayout({
      viewMode: 'materialized',
      domain: 'agent_task',
      asserted: typed,
    });
    expect(byType.presentation).toBe('semantic-layers');
    expect(byType.source).toBe('auto');
    expect(byType.profile?.layers?.map((layer) => layer.key)).toEqual(['person', 'org']);

    const small = resolveLayout({
      viewMode: 'materialized',
      domain: 'agent_task',
      asserted: graph(
        Array.from({ length: 5 }, (_, i) => node(`n${i}`)),
        [edge('e1', 'n0', 'n1', 'uses')],
      ),
    });
    expect(small.presentation).toBe('force-fallback');
    expect(small.source).toBe('fallback');
    expect(small.sourceLabel).toBe('自动 · 力导向');
  });

  it('大图安全降级为聚合总览；空图 / 纯术语层落到表格 / 空态', () => {
    const bigNodes = Array.from({ length: 49 }, (_, i) => node(`n${i}`));
    const bigGroups = Array.from({ length: 7 }, (_, g) => (
      group(`G${g}`, Array.from({ length: 7 }, (_, i) => `n${g * 7 + i}`))
    ));
    const cluster = resolveLayout({
      viewMode: 'materialized',
      domain: 'agent_task',
      asserted: graph(bigNodes, [edge('e1', 'n0', 'n1', 'rel')]),
      groups: bigGroups,
    });
    expect(cluster.presentation).toBe('cluster-overview');
    expect(cluster.source).toBe('fallback');
    expect(cluster.sourceLabel).toBe('自动 · 聚合总览');
    expect(cluster.clusters?.clusters).toHaveLength(7);

    const empty = resolveLayout({
      viewMode: 'materialized',
      domain: 'agent_task',
      asserted: graph([]),
    });
    expect(empty.presentation).toBe('empty');
    expect(empty.sourceLabel).toBe('自动 · 空图');
    expect(empty.notice).toBe('当前视图没有可显示的节点');

    const term = resolveLayout({
      viewMode: 'asserted',
      domain: 'imported',
      asserted: graph(
        [node('A', 'class'), node('B', 'class')],
        [edge('s1', 'B', 'A', 'subClassOf', 'structure')],
      ),
    });
    expect(term.presentation).toBe('table-overview');
    expect(term.sourceLabel).toBe('自动 · 表格总览');
    expect(term.tableReason).toContain('纯术语层');
    expect(term.profile).toBeNull();
    expect(term.strategy).toBeNull();

    // 无数据（尚未传入）保留旧行为：首帧力导向
    const noData = resolveLayout({ viewMode: 'materialized' });
    expect(noData.presentation).toBe('force-fallback');
    expect(noData.sourceLabel).toBe('自动 · 力导向');
  });

  it('优先级：聚焦 > 手动 > 领域配置 > 内置 > 自动 > 安全降级', () => {
    // 聚焦最优先
    const focused = resolveLayout({
      viewMode: 'diff',
      domain: 'agent_task',
      inferred: grouped,
      groups,
      manualStrategy: 'force-fallback',
      selectionId: 'a1',
    });
    expect(focused.presentation).toBe('ego-focus');
    expect(focused.source).toBe('selection');
    expect(focused.sourceLabel).toBe('聚焦 · 当前节点');
    expect(focused.ego?.hops).toBe(1);

    const focused2 = resolveLayout({
      viewMode: 'diff',
      domain: 'agent_task',
      inferred: grouped,
      groups,
      selectionId: 'a1',
      egoHops: 2,
    });
    expect(focused2.ego?.hops).toBe(2);
    // 边 id 不算聚焦，未知节点忽略
    expect(resolveLayout({
      viewMode: 'diff', domain: 'agent_task', inferred: grouped, groups, selectionId: 'edge|e1',
    }).presentation).toBe('semantic-layers');

    // 配置 > 内置
    const config: GraphLayoutConfig = {
      default_view: 'materialized',
      profiles: {
        diff: {
          strategy: 'semantic-layers',
          layers: [
            { key: 'custom', label: '自定义', match: { kind: 'individual' }, axis: 'x', at: 0.5 },
          ],
        },
      },
    };
    const configured = resolveLayout({
      viewMode: 'diff',
      domain: 'agent_task',
      inferred: grouped,
      groups,
      config,
    });
    expect(configured.source).toBe('config');
    expect(configured.sourceLabel).toBe('领域配置 · 按角色分层');
    expect(configured.profile?.layers?.map((layer) => layer.key)).toEqual(['custom']);

    // 内置 > 自动
    const builtIn = resolveLayout({
      viewMode: 'diff',
      domain: 'agent_task',
      inferred: grouped,
      groups,
    });
    expect(builtIn.source).toBe('built-in');
    expect(builtIn.sourceLabel).toBe('内置 · 按角色分层');
    expect(builtIn.profile?.layers?.map((layer) => layer.key)).toEqual(['agent', 'task', 'capability']);

    // 手动 > 配置
    const manual = resolveLayout({
      viewMode: 'diff',
      domain: 'agent_task',
      inferred: grouped,
      groups,
      config,
      manualStrategy: 'semantic-layers',
    });
    expect(manual.source).toBe('manual');
    expect(manual.sourceLabel).toBe('手工 · 按角色分层');
    // 手动 semantic-layers 优先尝试配置 / 内置
    expect(manual.profile?.layers?.map((layer) => layer.key)).toEqual(['custom']);

    // 手动 hierarchy 覆盖配置 force-fallback
    const forceConfig: GraphLayoutConfig = {
      profiles: {
        materialized: { strategy: 'force-fallback' },
      },
    };
    const configForce = resolveLayout({
      viewMode: 'materialized',
      domain: 'agent_task',
      asserted: hierarchyGraph,
      config: forceConfig,
    });
    expect(configForce.presentation).toBe('force-fallback');
    expect(configForce.source).toBe('config');
    const manualHierarchy = resolveLayout({
      viewMode: 'materialized',
      domain: 'agent_task',
      asserted: hierarchyGraph,
      config: forceConfig,
      manualStrategy: 'hierarchy',
    });
    expect(manualHierarchy.presentation).toBe('hierarchy');
    expect(manualHierarchy.source).toBe('manual');
    expect(manualHierarchy.sourceLabel).toBe('手工 · 按层级');
    expect(manualHierarchy.profile?.hierarchy?.predicate).toBe('rdf:type');
  });

  it('导入态忽略领域配置；未声明配置的领域回退自动推导', () => {
    const parsed = resolveLayout({
      viewMode: 'asserted',
      domain: 'imported',
      asserted: hierarchyGraph,
    });
    expect(parsed.presentation).toBe('hierarchy');
    expect(parsed.source).toBe('auto');
    expect(parsed.sourceLabel).toBe('自动 · 按层级');
    // 即使调用方误传配置（或其他链路带过来），导入的本体也不读取领域配置
    const ignoredConfig: GraphLayoutConfig = {
      profiles: {
        asserted: {
          strategy: 'semantic-layers',
          layers: [{ key: 'x', label: '误配', match: { kind: 'class' }, axis: 'x', at: 0.5 }],
        },
      },
    };
    const withConfig = resolveLayout({
      viewMode: 'asserted',
      domain: 'imported',
      asserted: hierarchyGraph,
      config: ignoredConfig,
    });
    expect(withConfig.source).toBe('auto');
    expect(withConfig.presentation).toBe('hierarchy');
    expect(withConfig.sourceLabel).toBe('自动 · 按层级');

    const noGroup = resolveLayout({
      viewMode: 'asserted',
      domain: 'imported',
      asserted: graph(
        [node('C1', 'class'), node('C2', 'class'), node('i1'), node('i2')],
        [
          edge('s1', 'C1', 'C2', 'subClassOf', 'structure'),
          edge('b1', 'i1', 'i2', 'uses'),
        ],
      ),
    });
    expect(noGroup.presentation).toBe('semantic-layers');
    expect(noGroup.sourceLabel).toBe('自动 · 按角色分层');
  });

  it('手动策略不适用时明确提示并回退自动；尝试画图临时进力导向', () => {
    const plain = graph(
      [node('a'), node('b')],
      [edge('e1', 'a', 'b', '')],
    );
    const fallback = resolveLayout({
      viewMode: 'materialized',
      domain: 'agent_task',
      asserted: plain,
      manualStrategy: 'hierarchy',
    });
    expect(fallback.presentation).toBe('force-fallback');
    expect(fallback.source).toBe('fallback');
    expect(fallback.notice).toBe('当前图不适合该布局，已回退到自动');

    const noSelection = resolveLayout({
      viewMode: 'materialized',
      domain: 'agent_task',
      asserted: grouped,
      groups,
      manualStrategy: 'ego-focus',
    });
    expect(noSelection.presentation).toBe('semantic-layers');
    expect(noSelection.source).toBe('auto');
    expect(noSelection.notice).toBe('当前图不适合该布局，已回退到自动');

    const tableGraph = graph([node('a'), node('b')], []);
    const table = resolveLayout({
      viewMode: 'materialized',
      domain: 'agent_task',
      asserted: tableGraph,
    });
    expect(table.presentation).toBe('table-overview');
    const draw = resolveLayout({
      viewMode: 'materialized',
      domain: 'agent_task',
      asserted: tableGraph,
      forceDraw: true,
    });
    expect(draw.presentation).toBe('force-fallback');
    expect(draw.sourceLabel).toBe('自动 · 力导向');
  });
});
