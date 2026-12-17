/**
 * 图谱布局 profile 契约（docs/GRAPH_LAYOUT.md §4）。
 *
 * P1 只落地类型与 agent_task/diff 内置 profile；hierarchy / clusters /
 * table-overview 等字段的运行时逻辑留到 P2–P5，不在本模块实现。
 */

export type GraphViewMode = 'asserted' | 'materialized' | 'diff';

export type LayoutStrategy =
  | 'semantic-layers'
  | 'hierarchy'
  | 'cluster-overview'
  | 'ego-focus'
  | 'force-fallback';

/** 图布局不适用时的非图兜底，不是第五种布局。 */
export type GraphFallback = 'table-overview' | 'empty';

export type GraphPresentation = LayoutStrategy | GraphFallback;

export interface LayerSpec {
  key: string;
  label: string;
  match: {
    kind?: 'class' | 'individual' | 'property';
    typesAny?: string[];
    typesAll?: string[];
    group?: string;
  };
  /** 主轴：x=分栏，y=分层 */
  axis: 'x' | 'y';
  /** 0..1 的轴位置 */
  at: number;
  orderBy?: {
    by: 'degree' | 'label' | 'topo';
    predicate?: string;
    direction?: 'down' | 'up';
  };
  labelPlacement?: 'left' | 'right' | 'above' | 'below';
}

export interface GraphLayoutProfile {
  id: string;
  match: {
    domain?: string;
    viewMode?: GraphViewMode | GraphViewMode[];
    minNodes?: number;
    maxNodes?: number;
  };
  strategy: LayoutStrategy;
  layers?: LayerSpec[];
  hierarchy?: {
    predicate: string;
    direction: 'down' | 'up';
    /** 被依赖方在上，还是依赖方在上 */
    sinkAtTop?: boolean;
  };
  clusters?: {
    by: 'group' | 'type' | 'community';
    maxClusters?: number;
    representatives?: number;
  };
  labels?: {
    mode: 'all' | 'topN' | 'smart' | 'cluster-only';
    topN?: number;
    hideOnZoomBelow?: number;
  };
  edges?: {
    hideKinds?: Array<'structure' | 'asserted' | 'inferred'>;
    dimOpacity?: number;
    crossLayerOpacity?: number;
    labels?: 'hover' | 'always' | 'never';
  };
  fit?: {
    padding?: number;
    maxZoom?: number;
    includeLabels?: boolean;
  };
}
