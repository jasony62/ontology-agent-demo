/**
 * 图谱布局 profile 契约（docs/GRAPH_LAYOUT.md §4）。
 *
 * P1 落地类型与 agent_task/diff 内置 profile；P2–P5 在同一套类型上
 * 扩展自动推导、层级、聚合、聚焦、表格兜底与领域配置。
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

/** 策略来源（优先级：聚焦 > 手动 > 领域配置 > 内置 > 自动推导/兜底）。 */
export type LayoutSource = 'selection' | 'manual' | 'config' | 'built-in' | 'auto' | 'fallback';

/** 用户手动布局覆盖的取值：auto = 恢复自动。 */
export type ManualLayoutStrategy = 'auto' | LayoutStrategy;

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
  /** #668 自动推导 profile 使用绝对间距网格几何；显式 profile 缺省 false，保持原几何。 */
  autoGrid?: boolean;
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

/**
 * 领域 config.json 顶层 `graph_layout`（#666）。
 * 配置里的 profile 不必重复写 id / match / domain，前端按 viewMode 补齐。
 */
export interface ConfiguredLayoutProfile {
  id?: string;
  strategy?: LayoutStrategy;
  layers?: LayerSpec[];
  hierarchy?: GraphLayoutProfile['hierarchy'];
  clusters?: GraphLayoutProfile['clusters'];
  labels?: GraphLayoutProfile['labels'];
  edges?: GraphLayoutProfile['edges'];
  fit?: GraphLayoutProfile['fit'];
}

export interface GraphLayoutConfig {
  default_view?: string;
  profiles?: Record<string, ConfiguredLayoutProfile>;
}
