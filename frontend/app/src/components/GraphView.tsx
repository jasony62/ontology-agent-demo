import { useEffect, useMemo, useRef, useState } from 'react';
import type { ReactNode } from 'react';
import cytoscape from 'cytoscape';
import fcose from 'cytoscape-fcose';
import type { Core, ElementDefinition, NodeSingular, StylesheetStyle, LayoutOptions } from 'cytoscape';
import type { GraphData, GraphGroup } from '../api/client';
import { CLASS_COLOR, INDIVIDUAL_COLOR, INFERRED_COLOR, STRUCTURE_EDGE_COLOR, buildGroupView } from '../lib/graphGroups';
import type { GroupView, LegendFocus } from '../lib/graphGroups';
import { applyGraphDim } from '../lib/graphSelection';
import { DEFAULT_GRAPH_PREFS, prefSeparation } from '../lib/graphPrefs';
import type { GraphPrefs } from '../lib/graphPrefs';
import { LAYOUT_SELECTOR_OPTIONS, resolveLayout } from '../lib/graphLayout/resolver';
import type { ResolvedLayout } from '../lib/graphLayout/resolver';
import { buildSnapshot } from '../lib/graphLayout/infer';
import type { GraphSnapshot } from '../lib/graphLayout/infer';
import { applySemanticLayersLayout, matchLayerKey } from '../lib/graphLayout/semanticLayers';
import { applyHierarchyLayout } from '../lib/graphLayout/hierarchy';
import { clusterExpandedPositions, clusterPositions, expandCluster } from '../lib/graphLayout/clusterOverview';
import { egoPositions } from '../lib/graphLayout/ego';
import type { EgoHops } from '../lib/graphLayout/ego';
import {
  getManualStrategy,
  manualStrategyKey,
  withManualStrategy,
} from '../lib/graphLayout/preferences';
import type {
  GraphLayoutConfig,
  GraphLayoutProfile,
  GraphViewMode,
  LayoutStrategy,
  ManualLayoutStrategy,
} from '../lib/graphLayout/types';
import { useAppStore } from '../store/appStore';
import GraphTableOverview from './GraphTableOverview';
import GraphCanvasLegend from './GraphCanvasLegend';
import OverflowMenu from './OverflowMenu';

cytoscape.use(fcose);

export type { GraphViewMode } from '../lib/graphLayout/types';

interface Props {
  viewMode: GraphViewMode;
  /** 当前领域标识；用于解析布局 profile（缺省不命中，走默认力导向） */
  domain?: string;
  /** #665：导入工作区 id；手动布局记忆键包含它，换本体不继承上次策略 */
  workspaceId?: string;
  /** #666：领域 config.json 的 graph_layout（仅领域包链路；导入本体为空） */
  graphLayout?: GraphLayoutConfig | null;
  asserted?: GraphData | null;
  inferred?: GraphData | null;
  /** 领域声明的分组（上色用）；缺省或空 = 按 类/个体 两色 */
  groups?: GraphGroup[];
  /** 图例点击后的聚焦目标：命中的节点保持原色，其余淡化；null = 不过滤 */
  focus?: LegendFocus | null;
  /** 当前选中项（节点 id 或 "edge|..."）；选中节点时高亮其直接邻域 */
  selectedId?: string | null;
  /** 需要就地表红的节点（blocker / required）；键为节点 id */
  issueLevels?: Record<string, 'blocker' | 'required'>;
  /** #374：SPARQL 查询命中集合；不为空时点亮对应节点 / 边（不影响搜索与淡化） */
  queryHighlight?: { nodes: string[]; edges: string[] } | null;
  /** 工具栏前置控件（视图模式切换等），与搜索 / 缩放同排以节省画布上方空间 */
  toolbarLeading?: ReactNode;
  /** #670：宽屏留在工具条右端的页面动作（SPARQL / 刷新 / 编辑本体）；≤ 容器阈值时收进「更多」 */
  toolbarActions?: ReactNode;
  /** 窄屏收进「更多」的操作（新建入口等）；宽度不足时由 CSS 显示菜单 */
  toolbarOverflow?: ReactNode;
  /** 工具栏下方、画布上方的面板（#384：SPARQL 查询浮层） */
  belowToolbar?: ReactNode;
  /** 另一个左上浮层（SPARQL）是否打开：打开时收起「元素」清单，二者不叠加 */
  overlayOpen?: boolean;
  /** 「元素」清单开合通知：打开时调用方应关闭自己的浮层 */
  onNodeIndexOpen?: (open: boolean) => void;
  /** #676：画布左下图例点击聚焦 / 再次点击恢复（由上层维护 focus 状态） */
  onToggleLegendFocus?: (next: LegendFocus) => void;
  onSelect?: (id: string | null) => void;
}

const EDGE_COLOR = '#9aa0a6';
/** 容器窄于此值（折叠成 40px 图标条）时不做 resize，避免把图挤坏 */
const MIN_RESIZE_WIDTH = 120;

/** 首次布局与「重新布局」共用同一组参数，保证两次排版观感一致 */
function fcoseOptions(separation = 60): LayoutOptions {
  return { name: 'fcose', animate: false, randomize: true, nodeSeparation: separation } as LayoutOptions;
}

/** 按「节点 + 标签」的真实包围盒 fit：cy.fit 默认只算节点，标签会被画布裁掉。 */
function fitGraphWithLabels(cy: Core, maxZoom: number, padding = 28, includeLabels = true): void {
  const bb = cy.elements().renderedBoundingBox({ includeLabels, includeOverlays: false });
  if (!bb || !Number.isFinite(bb.w) || !Number.isFinite(bb.h) || bb.w <= 0 || bb.h <= 0) return;
  const current = cy.zoom();
  const scale = Math.min(
    (cy.width() - padding * 2) / bb.w,
    (cy.height() - padding * 2) / bb.h,
  );
  const target = Math.max(0.1, Math.min(maxZoom, current * scale));
  cy.zoom(target);
  // 缩放锚点在不同 Cytoscape 版本下会带上标签偏移；缩放后再按真实包围盒居中一次。
  const after = cy.elements().renderedBoundingBox({ includeLabels, includeOverlays: false });
  cy.panBy({
    x: cy.width() / 2 - (after.x1 + after.w / 2),
    y: cy.height() / 2 - (after.y1 + after.h / 2),
  });
}

/** 按 profile.fit 执行带标签的 fit；P1 只有命中 profile 的布局调用这里。 */
function fitWithProfile(cy: Core, profile: GraphLayoutProfile): void {
  fitGraphWithLabels(
    cy,
    profile.fit?.maxZoom ?? 1.1,
    profile.fit?.padding ?? 28,
    profile.fit?.includeLabels ?? true,
  );
}

function applyNodePositions(cy: Core, positions: Map<string, { x: number; y: number }>): void {
  positions.forEach((pos, id) => {
    const node = cy.getElementById(id);
    if (!node || (typeof node.nonempty === 'function' && !node.nonempty())) return;
    node.position(pos);
  });
}

// 兼容从 GraphView 导入纯函数的调用方；实现位于 lib/graphPrefs
export { prefSeparation };

/**
 * #650 P1-2：「结构优先」预设（首次进入态）——保留 materialized 视图不变，只收窄画布上的边显示：
 * 折叠类型 / 父子类骨架边，显示业务边与推理边，节点标签保持 Top12，避免首屏被 137 条边糊满。
 * 三态视图与「全部标签」「结构边 / 业务边 / 推理边」开关全部保留，随时可改回。
 */
/** 节点标签在屏幕上的最小可读字号（px）；fit 缩小后按 1/zoom 补偿 model 字号 */
const MIN_NODE_LABEL_PX = 11;

const STRUCTURE_FIRST_PRESET = {
  showAllLabels: false,
  labelDensity: 12,
  showStructureEdges: false,
  showBusinessEdges: true,
  showInferredEdges: true,
  edgeLabels: false,
  predicate: '',
} as const;

const PRESET_GUIDE_SEEN_KEY = 'ontology:graph:structure-first-guide-seen';
const PRESET_GUIDE_MS = 10_000;

function isPresetGuideSeen(): boolean {
  try {
    return sessionStorage.getItem(PRESET_GUIDE_SEEN_KEY) === '1';
  } catch {
    return false;
  }
}

function markPresetGuideSeen(): void {
  try {
    sessionStorage.setItem(PRESET_GUIDE_SEEN_KEY, '1');
  } catch {
    /* 写不进去就只当本次内存态 */
  }
}

/** 画布设置面板的三档预设：不提供自由数值滑杆，档位足够覆盖真实需求且便于恢复默认 */
const SPACING_PRESETS = [
  { label: '紧凑', value: 40 },
  { label: '标准', value: 60 },
  { label: '宽松', value: 90 },
] as const;
const FONT_PRESETS = [
  { label: '小', value: 10 },
  { label: '标准', value: 11 },
  { label: '大', value: 13 },
] as const;

/** #656 G2：常驻标签的贪心避让候选（按度数降序传入）。 */
export interface LabelCandidate {
  id: string;
  label: string;
  /** 渲染坐标（cy.renderedPosition） */
  x: number;
  y: number;
  /** 标签相对节点的落点；默认在节点下方（与旧行为一致） */
  placement?: 'below' | 'right' | 'left';
}

/**
 * #656 G2：度数优先贪心避让——依次尝试放置标签，与已放置标签包围盒重叠则跳过。
 * 宽高按字号估算（中文/全角 1em、ASCII 0.62em），标签位于节点下方；
 * 被跳过的节点仍可在悬停 / 选中时显示。返回可见与跳过集合。
 */
export function greedyLabelPlacement(
  candidates: LabelCandidate[],
  fontSize: number,
  gap = 4,
): { visible: string[]; skipped: string[] } {
  const size = Math.max(6, fontSize);
  const placed: Array<{ x1: number; y1: number; x2: number; y2: number }> = [];
  const visible: string[] = [];
  const skipped: string[] = [];
  for (const candidate of candidates) {
    const label = candidate.label || candidate.id;
    let textWidth = 0;
    for (const ch of label) {
      const code = ch.codePointAt(0) ?? 0;
      textWidth += code > 0x2e80 ? size : size * 0.62;
    }
    const width = Math.max(size, textWidth);
    const height = size * 1.35;
    const placement = candidate.placement ?? 'below';
    // 三栏讲解视图里，Agent 的标签在节点右侧、Capability 在左侧、Task 在下方。
    // 估算框必须和 Cytoscape 的实际落点一致，否则避让算完仍会互压。
    const box = placement === 'right'
      ? {
        x1: candidate.x + size * 0.9,
        x2: candidate.x + size * 0.9 + width,
        y1: candidate.y - height / 2,
        y2: candidate.y + height / 2,
      }
      : placement === 'left'
        ? {
          x1: candidate.x - size * 0.9 - width,
          x2: candidate.x - size * 0.9,
          y1: candidate.y - height / 2,
          y2: candidate.y + height / 2,
        }
        : {
          x1: candidate.x - width / 2,
          x2: candidate.x + width / 2,
          y1: candidate.y + size * 0.7,
          y2: candidate.y + size * 0.7 + height,
        };
    const overlaps = placed.some((other) => !(
      box.x2 + gap <= other.x1
      || box.x1 >= other.x2 + gap
      || box.y2 + gap <= other.y1
      || box.y1 >= other.y2 + gap
    ));
    if (overlaps) {
      skipped.push(candidate.id);
      continue;
    }
    placed.push(box);
    visible.push(candidate.id);
  }
  return { visible, skipped };
}

/** 点到线段的距离（渲染坐标）：用于把「点在边附近」也算作命中 */
function distToSegment(
  p: { x: number; y: number },
  a: { x: number; y: number },
  b: { x: number; y: number },
): number {
  const dx = b.x - a.x;
  const dy = b.y - a.y;
  const len2 = dx * dx + dy * dy;
  if (len2 === 0) return Math.hypot(p.x - a.x, p.y - a.y);
  let t = ((p.x - a.x) * dx + (p.y - a.y) * dy) / len2;
  t = Math.max(0, Math.min(1, t));
  return Math.hypot(p.x - (a.x + t * dx), p.y - (a.y + t * dy));
}

/** 工具栏图标：手写 SVG，统一 16px / 1.8 描边，避免 Unicode 字形在不同字体下忽大忽小 */
function Icon({ children }: { children: React.ReactNode }) {
  return (
    <svg className="graph-icon" width="16" height="16" viewBox="0 0 16 16" fill="none"
      stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      {children}
    </svg>
  );
}
const IconZoomIn = () => <Icon><circle cx="7" cy="7" r="4.2" /><path d="M10.2 10.2 14 14M7 5.2v3.6M5.2 7h3.6" /></Icon>;
const IconZoomOut = () => <Icon><circle cx="7" cy="7" r="4.2" /><path d="M10.2 10.2 14 14M5.2 7h3.6" /></Icon>;
const IconFit = () => <Icon><path d="M3 6V3h3M13 6V3h-3M3 10v3h3M13 10v3h-3" /></Icon>;
const IconRelayout = () => <Icon><path d="M13 8a5 5 0 1 1-1.6-3.7" /><path d="M13 2.5V6h-3.5" /></Icon>;

/** 初始样式表按偏好字号与当前布局 profile 生成；之后字号/profile 变化走 cy.style() 更新 */
export function buildStylesheet(
  fontSize: number,
  profile?: GraphLayoutProfile | null,
): StylesheetStyle[] {
  const layerStyles: StylesheetStyle[] = (profile?.layers ?? []).map((layer) => {
    const placement = layer.labelPlacement ?? 'below';
    const style = placement === 'right'
      ? { 'text-halign': 'right', 'text-valign': 'center', 'text-margin-x': 8 }
      : placement === 'left'
        ? { 'text-halign': 'left', 'text-valign': 'center', 'text-margin-x': -8 }
        : placement === 'above'
          ? { 'text-halign': 'center', 'text-valign': 'top', 'text-margin-y': -8 }
          : { 'text-halign': 'center', 'text-valign': 'bottom' };
    return {
      selector: `node[layer = "${layer.key}"]`,
      style: style as StylesheetStyle['style'],
    };
  });
  const crossLayerOpacity = profile?.edges?.crossLayerOpacity;
  return [
  {
    selector: 'node',
    style: {
      'background-color': 'data(color)',
      // #648 P1-8：节点标签默认只显示度数 Top12（.show-label 类控制）；
      // 其余悬停或缩放 >1.2 才出现，避免默认全标签挤成毛球。
      label: '',
      'text-valign': 'bottom',
      'text-halign': 'center',
      color: '#33455f',
      'font-size': fontSize,
      'text-wrap': 'wrap',
      'text-max-width': '90px',
      // 语义分层视图里标签会压到跨栏连线上：加白底，保证名字仍能读。
      ...(profile ? {
        'text-background-color': '#ffffff',
        'text-background-opacity': 0.88,
        'text-background-padding': '2px',
      } : {}),
    },
  },
  {
    // 形状承载"类 / 个体"这一维，颜色只承载分组：两套编码不抢同一个通道
    selector: 'node.kind-class',
    style: { shape: 'round-rectangle', width: 34, height: 24 },
  },
  {
    selector: 'node.show-label',
    style: { label: 'data(label)' },
  },
  {
    selector: 'node.hover-label',
    style: { label: 'data(label)' },
  },
  ...layerStyles,
  {
    // 缩得很远（窄屏或整图 fit）时连类名也会糊成一团：全部收起，只留选中节点
    selector: 'node.zoom-far',
    style: { 'text-opacity': 0 },
  },
  {
    // 窄容器：节点缩小，给布局多留一点呼吸空间
    selector: 'node.compact',
    style: { width: 24, height: 16 },
  },
  {
    selector: 'node.inferred',
    style: {
      'border-style': 'dashed',
      'border-width': 2,
      'border-color': INFERRED_COLOR,
    },
  },
  {
    selector: 'node.issue-required',
    style: { 'border-width': 3, 'border-style': 'dashed', 'border-color': '#d83b01' },
  },
  {
    selector: 'node.issue-blocker',
    style: { 'border-width': 3, 'border-style': 'solid', 'border-color': '#c62828' },
  },
  {
    selector: 'node:selected',
    style: { 'border-width': 3, 'border-color': '#0078d4', 'text-opacity': 1, label: 'data(label)' },
  },
  {
    selector: 'node.highlight',
    style: {
      'border-width': 4,
      'border-color': '#ff9800',
      'border-opacity': 0.95,
      'z-index': 999,
    },
  },
  {
    // 图例聚焦时「不在焦点上」的节点：统一压成浅灰半透明。
    // 刻意覆盖 background-color 而不只调 opacity——只降透明度会得到一堆脏兮兮的彩色块，
    // 而读者要的是「这些不是我要看的」，灰色比淡色更能表达"退到背景里"。
    selector: 'node.dim',
    style: {
      'background-color': '#c4c9d0',
      'border-color': '#c4c9d0',
      'color': '#aab0b8',
      'opacity': 0.38,
    },
  },
  {
    selector: 'edge',
    style: {
      width: 2,
      'line-color': EDGE_COLOR,
      'target-arrow-color': EDGE_COLOR,
      'target-arrow-shape': 'triangle',
      'curve-style': 'bezier',
      // 边标签默认不显示：137 条边全挂标签会互相压字，读者连线的走向都看不清。
      // 悬停、选中或在「标签」开关打开时才出现。
      label: '',
      'font-size': fontSize,
      color: '#5a6b7f',
      'text-background-color': '#ffffff',
      'text-background-opacity': 0.9,
      'text-background-padding': '2px',
    },
  },
  {
    selector: 'edge.show-label',
    style: { label: 'data(label)' },
  },
  {
    selector: 'edge.inferred',
    style: {
      'line-style': 'dashed',
      'line-color': INFERRED_COLOR,
      'target-arrow-color': INFERRED_COLOR,
      ...(profile ? { width: 1.5 } : {}),
      // 推理边叠在一起时按 profile 的 crossLayerOpacity 退到背景；悬停/选中会恢复不透明。
      ...(typeof crossLayerOpacity === 'number' ? { opacity: crossLayerOpacity } : {}),
    },
  },
  {
    selector: 'edge.inferred.show-label',
    style: { opacity: 1 },
  },
  {
    // 结构边：类层级（subClassOf）/ 实例归类（rdf:type），虚线紫色，与业务边 / 推理边区分
    selector: 'edge.structure',
    style: {
      'line-style': 'dashed',
      'line-color': STRUCTURE_EDGE_COLOR,
      'target-arrow-color': STRUCTURE_EDGE_COLOR,
      'width': 1.5,
      'curve-style': 'bezier',
    },
  },
  {
    selector: 'edge.edge-hidden',
    style: { display: 'none' },
  },
  {
    selector: 'edge.predicate-hit',
    style: { 'line-color': '#ff9800', 'target-arrow-color': '#ff9800', width: 3.5, 'z-index': 10, opacity: 1 },
  },
  {
    selector: 'edge.predicate-mute',
    style: { opacity: 0.15 },
  },
  {
    selector: 'edge:selected',
    style: { 'line-color': '#0078d4', 'target-arrow-color': '#0078d4', label: 'data(label)', opacity: 1 },
  },
  {
    // 两端都被淡化的边跟着淡化：只灰节点不灰边，画面上会留下一堆"悬空乱线"，
    // 反而比不聚焦更乱。只要有一端在焦点内，这条边就仍有信息量，保持原样。
    selector: 'edge.dim',
    style: {
      'line-color': '#d8dce1',
      'target-arrow-color': '#d8dce1',
      'color': '#c9ced6',
      'opacity': 0.3,
    },
  },
  // #663/#664/#665：布局态隐藏元素、聚合簇节点与聚合边、层级回边弧线
  {
    selector: 'node.layout-hidden',
    style: { display: 'none' },
  },
  {
    selector: 'edge.layout-hidden',
    style: { display: 'none' },
  },
  {
    selector: 'node.cluster-node',
    style: {
      shape: 'round-rectangle',
      width: 104,
      height: 46,
      label: 'data(label)',
      'text-valign': 'center',
      'text-halign': 'center',
      // #668 簇标签改深字，避免与继承的白底叠成白字白底。
      color: '#33455f',
      'font-size': fontSize,
      'font-weight': 'bold',
      'text-wrap': 'wrap',
      'text-max-width': '92px',
      'border-width': 2,
      'border-color': '#ffffff',
      'border-opacity': 0.9,
    },
  },
  {
    selector: 'edge.cluster-edge',
    style: {
      width: 'data(weight)',
      label: 'data(label)',
      'font-size': fontSize,
      'line-color': '#7a8ea3',
      'target-arrow-color': '#7a8ea3',
      'text-background-color': '#ffffff',
      'text-background-opacity': 0.9,
      'text-background-padding': '2px',
      color: '#5a6b7f',
    },
  },
  {
    selector: 'edge.hierarchy-back',
    style: {
      'curve-style': 'unbundled-bezier',
      'control-point-distances': '56',
      'control-point-weights': '0.5',
      opacity: 0.35,
    },
  },
  ];
}

function baseElements(
  snapshot: GraphSnapshot,
  groupView: GroupView,
  issueLevels: Record<string, 'blocker' | 'required'> | undefined,
  profile: GraphLayoutProfile | null,
): ElementDefinition[] {
  const elements: ElementDefinition[] = [];
  for (const node of snapshot.nodes) {
    const issue = !node.inferred
      ? issueLevels?.[node.id] ?? issueLevels?.[node.id.toLowerCase()]
      : undefined;
    const layer = matchLayerKey(profile, { types: node.types, kind: node.type, group: node.group });
    const classes = [
      node.inferred ? 'inferred' : '',
      issue ? `issue-${issue}` : '',
      node.type === 'class' ? 'kind-class' : 'kind-individual',
      layer !== 'other' ? `layer-${layer}` : '',
    ].filter(Boolean).join(' ');
    elements.push({
      data: {
        id: node.id,
        kind: node.type === 'class' ? 'class' : 'individual',
        layer,
        group: node.group,
        label: `${node.label}${issue ? ' ⚠' : ''}`,
        // 节点色始终只表示所属分组（图例契约）：推理新增由绿色虚线描边（node.inferred）
        // 与绿色虚线边表达，不再在 diff 视图里覆盖成统一推理绿。
        color: node.type === 'class'
          ? CLASS_COLOR
          : groupView.colorOf.get(node.id) ?? INDIVIDUAL_COLOR,
      },
      classes: classes || undefined,
    });
  }
  for (const edge of snapshot.edges) {
    const cls = edge.inferred
      ? 'inferred'
      : edge.kind === 'structure'
        ? 'structure'
        : undefined;
    elements.push({
      data: { id: `edge|${edge.id}`, source: edge.source, target: edge.target, label: edge.label },
      classes: cls,
    });
  }
  return elements;
}

function withExtraClass(el: ElementDefinition, cls: string): ElementDefinition {
  const existing = typeof el.classes === 'string' ? el.classes : '';
  return { ...el, classes: existing ? `${existing} ${cls}` : cls };
}

function layoutSignatureOf(
  layout: ResolvedLayout,
  viewMode: GraphViewMode,
  expandedClusterId: string | null,
): string {
  if (layout.presentation === 'force-fallback') return `force:${viewMode}`;
  if (layout.presentation === 'semantic-layers') {
    const layers = layout.profile?.layers?.map((layer) => `${layer.key}@${layer.axis}@${layer.at}`).join(',') ?? '';
    return `semantic:${viewMode}:${layout.source}:${layout.profile?.id ?? ''}:${layers}`;
  }
  if (layout.presentation === 'hierarchy') {
    const predicate = layout.profile?.hierarchy?.predicate ?? layout.hierarchy?.predicate ?? '';
    return `hierarchy:${viewMode}:${layout.source}:${predicate}`;
  }
  if (layout.presentation === 'ego-focus') {
    const ego = layout.ego;
    return `ego:${viewMode}:${layout.source}:${ego?.centerId ?? ''}:${ego?.hops ?? 1}:${ego?.nodeIds.size ?? 0}`;
  }
  if (layout.presentation === 'cluster-overview') {
    if (expandedClusterId) return `cluster-expanded:${viewMode}:${expandedClusterId}`;
    const keys = layout.clusters?.clusters.map((club) => club.id).join(',') ?? '';
    return `cluster:${viewMode}:${layout.source}:${keys}`;
  }
  return `${layout.presentation}:${viewMode}`;
}

export default function GraphView({
  viewMode, domain, workspaceId, graphLayout, asserted, inferred, groups, focus, selectedId, issueLevels,
  queryHighlight, toolbarLeading, toolbarActions, toolbarOverflow, belowToolbar,
  overlayOpen, onNodeIndexOpen, onToggleLegendFocus, onSelect,
}: Props) {
  const groupView = useMemo(() => buildGroupView(groups ?? []), [groups]);
  // #635：画布偏好直接从 store 读，不新增 props（App 调用点保持不变）
  const prefs = useAppStore((s) => s.graphPrefs);
  const setGraphPrefs = useAppStore((s) => s.setGraphPrefs);
  const resetGraphPrefs = useAppStore((s) => s.resetGraphPrefs);
  const setOpenOverflow = useAppStore((s) => s.setOpenOverflow);
  const setGraphVisibleEdges = useAppStore((s) => s.setGraphVisibleEdges);
  const prefsRef = useRef(prefs);
  prefsRef.current = prefs;
  const snapshot = useMemo(
    () => buildSnapshot({ asserted, inferred, viewMode, groups }),
    [asserted, inferred, viewMode, groups],
  );
  const [egoHops, setEgoHops] = useState<EgoHops>(1);
  const [expandedClusterId, setExpandedClusterId] = useState<string | null>(null);
  const [tableForceDraw, setTableForceDraw] = useState(false);
  const manualKey = manualStrategyKey(domain, viewMode, workspaceId);
  const manualStrategy = getManualStrategy(prefs.manualStrategies, manualKey);
  const resolved = useMemo(() => resolveLayout({
    viewMode,
    domain,
    asserted,
    inferred,
    groups,
    snapshot,
    config: graphLayout ?? null,
    manualStrategy,
    selectionId: selectedId,
    egoHops,
    forceDraw: tableForceDraw,
  }), [
    viewMode, domain, asserted, inferred, groups, snapshot, graphLayout,
    manualStrategy, selectedId, egoHops, tableForceDraw,
  ]);
  const styleProfile = resolved.strategy === 'force-fallback' ? null : resolved.profile;
  const profileRef = useRef<GraphLayoutProfile | null>(styleProfile);
  profileRef.current = styleProfile;
  const profileId = styleProfile?.id ?? null;
  const layerLegend = useMemo(
    () => (styleProfile?.layers ?? []).map((layer) => ({ key: layer.key, label: layer.label })),
    [styleProfile],
  );
  // #665：聚焦时邻域标签全开；手动 profile 的 labels.mode=all 同样全开。
  const labelsAllByProfile = styleProfile?.labels?.mode === 'all' || resolved.presentation === 'ego-focus';
  const layoutKey = `${domain ?? ''}|${viewMode}|${workspaceId ?? ''}`;
  useEffect(() => {
    // 换领域 / 视图 / 导入工作区：退出局部展开与尝试画图，回到当前键对应的策略
    setExpandedClusterId(null);
    setTableForceDraw(false);
    setEgoHops(1);
  }, [layoutKey]);
  useEffect(() => {
    // 离开聚合总览（选中聚焦 / 手动切换策略等）后不再保留旧的展开态
    if (!expandedClusterId) return;
    if (resolved.presentation !== 'cluster-overview'
      || !resolved.clusters?.clusters.some((cluster) => cluster.id === expandedClusterId)) {
      setExpandedClusterId(null);
    }
  }, [resolved, expandedClusterId]);
  const containerRef = useRef<HTMLDivElement>(null);
  const cyRef = useRef<Core | null>(null);
  // 记录上一次用的是哪套布局策略：由 resolver.presentation 决定
  const layoutModeRef = useRef<LayoutStrategy | 'cluster-expanded' | null>(null);
  const layoutSignatureRef = useRef<string | null>(null);
  const laidOutRef = useRef(false);
  const prevLayerKeysRef = useRef<string[]>([]);
  // 视图模式首次生效时重置「已布局」标记（切换 asserted/materialized/diff 需要重新排版一次）
  const viewModeRef = useRef(viewMode);
  if (viewModeRef.current !== viewMode) {
    viewModeRef.current = viewMode;
    laidOutRef.current = false;
  }
  const selectRef = useRef(onSelect);
  selectRef.current = onSelect;
  const selectedIdRef = useRef(selectedId);
  selectedIdRef.current = selectedId;
  const [search, setSearch] = useState('');
  // #648 P1-8：默认节点标签按度数取 Top12，可调标签密度、全部标签开关；
  // 默认只画结构边，推理边 / 业务边开关按需叠加；谓词筛选一次高亮一种关系。
  // #650 P1-2：初始化即「结构优先」预设；视图模式仍由外部 store 的 materialized 掌管。
  // #656 G2：标签密度纳入 #635 偏好，初值从 store 读取（默认 12）。
  const [showAllLabels, setShowAllLabels] = useState<boolean>(STRUCTURE_FIRST_PRESET.showAllLabels);
  // 命中 labels.mode = 'all' 的 profile 时全标；切回其他视图恢复 TopN。用户仍可手动取消「全部标签」。
  const prevLabelsAllRef = useRef(labelsAllByProfile);
  useEffect(() => {
    if (labelsAllByProfile) setShowAllLabels(true);
    else if (prevLabelsAllRef.current) setShowAllLabels(false);
    prevLabelsAllRef.current = labelsAllByProfile;
  }, [labelsAllByProfile, profileId]);
  const [labelDensity, setLabelDensity] = useState<number>(() => prefs.labelDensity);
  useEffect(() => {
    // 恢复默认值等操作会整体替换 prefs，保持滑杆与持久化值一致。
    setLabelDensity(prefs.labelDensity);
  }, [prefs.labelDensity]);
  const [showStructureEdges, setShowStructureEdges] = useState<boolean>(STRUCTURE_FIRST_PRESET.showStructureEdges);
  const [showInferredEdges, setShowInferredEdges] = useState<boolean>(STRUCTURE_FIRST_PRESET.showInferredEdges);
  const [showBusinessEdges, setShowBusinessEdges] = useState<boolean>(STRUCTURE_FIRST_PRESET.showBusinessEdges);
  const [predicate, setPredicate] = useState<string>(STRUCTURE_FIRST_PRESET.predicate);
  // 10 秒「先看三条推理结论」引导：每个会话首次进入出现一次，可点选定位或手动关闭。
  const [guideOpen, setGuideOpen] = useState(() => !isPresetGuideSeen());

  const [nodeIndexOpen, setNodeIndexOpen] = useState(false);
  const [indexFilter, setIndexFilter] = useState('');
  // #635：画布设置浮层（与 SPARQL / 元素清单互斥，同一时刻只开一个）
  const [settingsOpen, setSettingsOpen] = useState(false);
  // 窄屏实际间距提示需要当前画布宽度；容器尺寸变化时同步
  const [canvasWidth, setCanvasWidth] = useState(0);
  const shellRef = useRef<HTMLDivElement>(null);
  const indexPanelRef = useRef<HTMLDivElement>(null);
  // #670 D1=A：工具栏「元素」按钮移除，元素清单入口在右栏 tab / 窄屏「更多」；关闭浮层时把焦点还给「更多」触发按钮
  const focusIndexTrigger = () => {
    shellRef.current?.querySelector<HTMLButtonElement>('.graph-more .overflow-toggle')?.focus();
  };
  const nodeIndex = useMemo(() => {
    const map = new Map<string, { id: string; label: string; kind: 'class' | 'individual' }>();
    for (const g of [asserted, inferred]) {
      for (const n of g?.nodes ?? []) {
        const id = (n.id ?? '').trim();
        if (!id || map.has(id)) continue;
        map.set(id, {
          id,
          label: (n.label ?? '').trim() || id,
          kind: n.type === 'class' ? 'class' : 'individual',
        });
      }
    }
    return Array.from(map.values());
  }, [asserted, inferred]);
  // #676：图例节点组数量沿用图谱概览口径（类 / 个体节点数）；有分组时补未分组个体数（#673）
  const { classCount, individualCount, ungroupedCount } = useMemo(() => {
    const groupedMembers = new Set((groups ?? []).flatMap((g) => g.members ?? []));
    let classes = 0;
    let individuals = 0;
    let ungrouped = 0;
    for (const n of nodeIndex) {
      if (n.kind === 'class') {
        classes += 1;
      } else {
        individuals += 1;
        if (!groupedMembers.has(n.id)) ungrouped += 1;
      }
    }
    return { classCount: classes, individualCount: individuals, ungroupedCount: ungrouped };
  }, [nodeIndex, groups]);
  // #676：卡级折叠状态持久化到 graphPrefs（仅折叠写入 true，展开清键回默认）
  const legendCollapsed = prefs.legendCollapsed === true;
  const toggleLegendCollapsed = () => {
    if (legendCollapsed) {
      const rest = { ...prefs };
      delete rest.legendCollapsed;
      setGraphPrefs(rest);
    } else {
      setGraphPrefs({ ...prefs, legendCollapsed: true });
    }
  };

  const guideConclusions = useMemo(() => {
    const labelOf = new Map<string, string>();
    for (const g of [asserted, inferred]) {
      for (const n of g?.nodes ?? []) {
        const id = (n.id ?? '').trim();
        if (!id) continue;
        const label = (n.label ?? '').trim() || id;
        labelOf.set(id, label);
        labelOf.set(id.toLowerCase(), label);
      }
    }
    const priority = new Map<string, number>([
      ['can_execute', 0], ['can_review', 1], ['can_own', 2],
      ['required_by', 3], ['depends_on', 4],
    ]);
    const skip = new Set(['rdf:type', 'subClassOf']);
    const seen = new Set<string>();
    const out: Array<{ id: string; text: string }> = [];
    const edges = [...(inferred?.edges ?? [])]
      .filter((e) => e.label && !skip.has(e.label))
      .sort((a, b) => (priority.get(a.label) ?? 9) - (priority.get(b.label) ?? 9));
    for (const e of edges) {
      const rawId = e.id || `${e.source}--${e.label}--${e.target}`;
      if (seen.has(rawId)) continue;
      seen.add(rawId);
      const from = labelOf.get(e.source) ?? labelOf.get(e.source.toLowerCase()) ?? e.source;
      const to = labelOf.get(e.target) ?? labelOf.get(e.target.toLowerCase()) ?? e.target;
      out.push({ id: `edge|${rawId}`, text: `${from} —${e.label}→ ${to}` });
      if (out.length >= 3) break;
    }
    return out;
  }, [asserted, inferred]);

  const edgeIndex = useMemo(() => {
    const labels = new Map<string, string>();
    for (const g of [asserted, inferred]) {
      for (const n of g?.nodes ?? []) {
        const id = (n.id ?? '').trim();
        if (id) labels.set(id.toLowerCase(), (n.label ?? '').trim() || id);
      }
    }
    const labelFor = (id: string) => labels.get(id.toLowerCase()) ?? id;
    const map = new Map<string, { id: string; label: string; kind: 'asserted' | 'inferred'; from: string; to: string }>();
    const collect = (g: typeof asserted, inferredFlag: boolean) => {
      for (const e of g?.edges ?? []) {
        const eid = e.id || `${e.source}--${e.label}--${e.target}`;
        if (!eid || map.has(eid)) continue;
        map.set(eid, {
          id: `edge|${eid}`,
          label: e.label || eid,
          kind: inferredFlag ? 'inferred' : 'asserted',
          from: labelFor(e.source),
          to: labelFor(e.target),
        });
      }
    };
    collect(asserted, false);
    collect(inferred, true);
    return Array.from(map.values());
  }, [asserted, inferred]);

  // 度数 Top N 标签（与画布同一套 canonical id 映射；按度数降序保留顺序供避让）
  const topLabelOrder = useMemo(() => {
    const degree = new Map<string, number>();
    const canonical = new Map<string, string>();
    for (const n of asserted?.nodes ?? []) {
      const id = (n.id ?? '').trim();
      if (id) canonical.set(id.toLowerCase(), id);
    }
    const norm = (id: string) => canonical.get(id.toLowerCase()) ?? id;
    const inc = (id: string) => {
      const key = norm((id ?? '').trim());
      if (key) degree.set(key, (degree.get(key) ?? 0) + 1);
    };
    for (const g of [asserted, inferred]) {
      for (const e of g?.edges ?? []) {
        inc(e.source);
        inc(e.target);
      }
    }
    const allIds = new Set<string>();
    for (const n of [...(asserted?.nodes ?? []), ...(inferred?.nodes ?? [])]) {
      const id = (n.id ?? '').trim();
      if (id) allIds.add(norm(id));
    }
    const sorted = Array.from(allIds).sort((a, b) => (
      (degree.get(b) ?? 0) - (degree.get(a) ?? 0)
      || a.localeCompare(b)
    ));
    const limit = Math.max(0, Math.min(showAllLabels ? sorted.length : labelDensity, sorted.length));
    // 语义分层 / 分栏布局：默认标签不只取全局度数 TopN，先保证每一层 / 每一列有
    // 至少 2 个关键节点带名（避免某一整栏全是无名点），剩余名额再按全局度数补齐。
    if (styleProfile?.layers?.length && !showAllLabels) {
      const layerOf = new Map<string, string>();
      for (const node of snapshot.nodes) {
        const id = norm((node.id ?? '').trim());
        if (!id) continue;
        layerOf.set(id, matchLayerKey(styleProfile, { types: node.types, kind: node.type, group: node.group }));
      }
      const perLayer = Math.max(2, Math.ceil(limit / Math.max(1, styleProfile.layers.length)));
      const picked: string[] = [];
      const pickedSet = new Set<string>();
      for (const layer of styleProfile.layers) {
        const inLayer = sorted.filter((id) => layerOf.get(id) === layer.key);
        for (const id of inLayer.slice(0, perLayer)) {
          if (picked.length >= limit) break;
          if (pickedSet.has(id)) continue;
          picked.push(id);
          pickedSet.add(id);
        }
      }
      for (const id of sorted) {
        if (picked.length >= limit) break;
        if (pickedSet.has(id)) continue;
        picked.push(id);
        pickedSet.add(id);
      }
      return picked;
    }
    return sorted.slice(0, limit);
  }, [asserted, inferred, labelDensity, showAllLabels, styleProfile, snapshot]);

  const predicateOptions = useMemo(() => {
    const labels = new Set<string>();
    for (const e of edgeIndex) {
      if (e.label && e.label !== e.id) labels.add(e.label);
    }
    return Array.from(labels).sort((a, b) => a.localeCompare(b));
  }, [edgeIndex]);

  const showAllLabelsRef = useRef(false);
  showAllLabelsRef.current = showAllLabels;
  const topLabelOrderRef = useRef<string[]>([]);
  topLabelOrderRef.current = topLabelOrder;
  const showInferredEdgesRef = useRef(showInferredEdges);
  showInferredEdgesRef.current = showInferredEdges;
  const showBusinessEdgesRef = useRef(showBusinessEdges);
  showBusinessEdgesRef.current = showBusinessEdges;
  const showStructureEdgesRef = useRef(showStructureEdges);
  showStructureEdgesRef.current = showStructureEdges;
  const predicateRef = useRef('');
  predicateRef.current = predicate;

  // 标签字号下限：Cytoscape 的 font-size 随 zoom 缩放，整图 fit 后 11px 只剩数像素。
  // 低于 MIN_NODE_LABEL_PX 时按 1/zoom 补偿 model 字号，保证屏幕渲染字号不低于 11px。
  const labelFontModelRef = useRef(prefs.fontSize);
  const syncLabelFontSize = (cy: Core, zoomValue?: number) => {
    const zoom = zoomValue ?? (typeof cy.zoom === 'function' ? cy.zoom() : 1);
    const base = prefsRef.current.fontSize;
    const safeZoom = Number.isFinite(zoom) && zoom > 0 ? zoom : 1;
    const modelSize = Math.max(base, MIN_NODE_LABEL_PX / Math.max(safeZoom, 0.2));
    if (Math.abs(labelFontModelRef.current - modelSize) < 0.05) return;
    labelFontModelRef.current = modelSize;
    cy.style().selector('node').style({ 'font-size': modelSize }).update();
  };

  const syncNodeLabels = () => {
    const cy = cyRef.current;
    if (!cy) return;
    const currentZoom = typeof cy.zoom === 'function' ? cy.zoom() : 1;
    syncLabelFontSize(cy, currentZoom);
    if (showAllLabelsRef.current) {
      cy.nodes().forEach((node) => { node.toggleClass('show-label', true); });
      return;
    }
    // #656 G2：按度数降序遍历 Top N，贪心避让已放置标签包围盒；被跳过的节点靠
    // 既有 hover-label / :selected 样式在悬停或选中时显示。
    const zoom = typeof cy.zoom() === 'function' ? cy.zoom() : 1;
    const fontSize = prefsRef.current.fontSize * (Number.isFinite(zoom) && zoom > 0 ? zoom : 1);
    // 标签落点方向由 profile 的 layers[].labelPlacement 决定，缺省仍在节点下方。
    const placementByLayer = new Map<string, NonNullable<LabelCandidate['placement']>>();
    for (const layer of profileRef.current?.layers ?? []) {
      const placement = layer.labelPlacement;
      placementByLayer.set(
        layer.key,
        placement === 'right' || placement === 'left' ? placement : 'below',
      );
    }
    const candidates: LabelCandidate[] = [];
    for (const id of topLabelOrderRef.current) {
      const node = cy.getElementById(id);
      if (!node || (typeof node.nonempty === 'function' && !node.nonempty())) continue;
      if (typeof node.length === 'number' && node.length === 0) continue;
      const pos = node.renderedPosition();
      if (!pos) continue;
      const layer = String(node.data('layer') ?? 'other');
      candidates.push({
        id,
        label: String(node.data('label') ?? id),
        x: pos.x,
        y: pos.y,
        placement: placementByLayer.get(layer) ?? 'below',
      });
    }
    const allow = new Set(greedyLabelPlacement(candidates, fontSize).visible);
    cy.nodes().forEach((node) => {
      node.toggleClass('show-label', allow.has(node.id()));
    });
  };

  const syncEdgeVisibility = () => {
    const cy = cyRef.current;
    if (!cy) return;
    const currentView = viewMode;
    const activePredicate = predicateRef.current;
    cy.edges().forEach((edge) => {
      // 聚合总览的簇间边是合成边，不参与业务 / 结构 / 推理开关的隐藏筛选
      if (edge.hasClass('cluster-edge')) {
        edge.toggleClass('edge-hidden', false);
        edge.toggleClass('predicate-hit', false);
        edge.toggleClass('predicate-mute', false);
        return;
      }
      const inferredEdge = edge.hasClass('inferred');
      const structureEdge = edge.hasClass('structure');
      const hidden = inferredEdge
        ? (currentView !== 'diff' && !showInferredEdgesRef.current)
        : (currentView === 'materialized' && (
          structureEdge
            ? !showStructureEdgesRef.current
            : !showBusinessEdgesRef.current
        ));
      edge.toggleClass('edge-hidden', hidden);
      const matched = Boolean(activePredicate) && edge.data('label') === activePredicate;
      edge.toggleClass('predicate-hit', matched);
      edge.toggleClass('predicate-mute', Boolean(activePredicate) && !matched);
    });
  };

  // #661–#665：按 resolver 的呈现分派布局；力导向路径保留在调用方单独处理 fit padding。
  const applyLayoutFor = (
    cy: Core,
    layout: ResolvedLayout,
    options: { fitPadding?: number; expandedId?: string | null } = {},
  ) => {
    const fitPadding = options.fitPadding ?? 28;
    const fitProfile: GraphLayoutProfile = layout.profile ?? {
      id: 'fit-fallback',
      match: {},
      strategy: layout.strategy ?? 'force-fallback',
      fit: { padding: fitPadding, maxZoom: 1.1, includeLabels: true },
    };
    if (layout.presentation === 'semantic-layers' && layout.profile) {
      applySemanticLayersLayout(cy, layout.profile);
      fitWithProfile(cy, layout.profile);
      syncNodeLabels();
      return;
    }
    if (layout.presentation === 'hierarchy') {
      applyHierarchyLayout(cy, snapshot, {
        predicate: layout.profile?.hierarchy?.predicate ?? layout.hierarchy?.predicate ?? '',
        direction: layout.profile?.hierarchy?.direction ?? 'down',
        sinkAtTop: layout.profile?.hierarchy?.sinkAtTop ?? true,
      });
      fitWithProfile(cy, fitProfile);
      syncNodeLabels();
      return;
    }
    if (layout.presentation === 'ego-focus' && layout.ego) {
      const width = Math.max(cy.width(), 320);
      const height = Math.max(cy.height(), 320);
      applyNodePositions(cy, egoPositions(snapshot, layout.ego, width, height));
      fitWithProfile(cy, fitProfile);
      syncNodeLabels();
      return;
    }
    if (layout.presentation === 'cluster-overview' && layout.clusters) {
      if (options.expandedId) {
        const expansion = expandCluster(snapshot, layout.clusters, options.expandedId);
        if (expansion) {
          const width = Math.max(cy.width(), 320);
          const height = Math.max(cy.height(), 320);
          applyNodePositions(cy, clusterExpandedPositions(snapshot, expansion, width, height));
          fitWithProfile(cy, fitProfile);
          syncNodeLabels();
          return;
        }
      }
      const width = Math.max(cy.width(), 320);
      const height = Math.max(cy.height(), 320);
      applyNodePositions(cy, clusterPositions(layout.clusters, width, height));
      fitWithProfile(cy, fitProfile);
      syncNodeLabels();
    }
  };

  const filteredNodes = useMemo(() => {
    const q = indexFilter.trim().toLowerCase();
    if (!q) return nodeIndex;
    return nodeIndex.filter((n) => n.label.toLowerCase().includes(q) || n.id.toLowerCase().includes(q));
  }, [indexFilter, nodeIndex]);
  const filteredEdges = useMemo(() => {
    const q = indexFilter.trim().toLowerCase();
    if (!q) return edgeIndex;
    return edgeIndex.filter((e) => (
      e.label.toLowerCase().includes(q)
      || e.id.toLowerCase().includes(q)
      || e.from.toLowerCase().includes(q)
      || e.to.toLowerCase().includes(q)
    ));
  }, [edgeIndex, indexFilter]);

  const pick = (id: string) => {
    selectRef.current?.(id);
    setNodeIndexOpen(false);
    focusIndexTrigger();
  };

  // 清单打开后：焦点进入第一项，Esc 关闭并把焦点还给触发按钮
  useEffect(() => {
    if (!nodeIndexOpen) return;
    indexPanelRef.current?.querySelector<HTMLElement>('.graph-node-item')?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return;
      setNodeIndexOpen(false);
      focusIndexTrigger();
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [nodeIndexOpen]);
  const [highlightId, setHighlightId] = useState<string | null>(null);
  // 边标签默认关闭：需要时再打开，或悬停/选中单条边查看
  const [edgeLabels, setEdgeLabels] = useState<boolean>(STRUCTURE_FIRST_PRESET.edgeLabels);
  const edgeLabelsRef = useRef(false);
  edgeLabelsRef.current = edgeLabels;

  useEffect(() => {
    if (!containerRef.current) return;
    const cy = cytoscape({
      container: containerRef.current,
      style: buildStylesheet(prefsRef.current.fontSize, profileRef.current),
      wheelSensitivity: 0.25,
      panningEnabled: true,
      userPanningEnabled: true,
      userZoomingEnabled: true,
    });
    cy.on('tap', 'node', (evt) => {
      const targetId = String(evt.target.id());
      if (targetId.startsWith('cluster|')) {
        setExpandedClusterId(targetId);
        return;
      }
      selectRef.current?.(targetId);
    });
    cy.on('tap', 'edge', (evt) => {
      const targetId = String(evt.target.id());
      if (targetId.startsWith('cluster-edge|')) return;
      selectRef.current?.(targetId);
    });
    cy.on('tap', (evt) => {
      if (evt.target !== cy) return;
      // 2px 的线很难点中：点在线附近 12px 内也算选中这条边
      const point = evt.renderedPosition ?? evt.position;
      let bestId: string | null = null;
      let best = 12;
      cy.edges().forEach((edge) => {
        const d = distToSegment(point, edge.source().renderedPosition(), edge.target().renderedPosition());
        if (d < best) { best = d; bestId = edge.id(); }
      });
      selectRef.current?.(bestId);
    });
    // 边标签按需出现：悬停即显示，移开后跟随全局开关
    cy.on('mouseover', 'edge', (evt) => evt.target.addClass('show-label'));
    cy.on('mouseout', 'edge', (evt) => {
      if (!edgeLabelsRef.current) evt.target.removeClass('show-label');
    });
    // 其余节点的名字按需出现：指针经过即显示，移开就收（不影响 Top12 常驻标签）
    cy.on('mouseover', 'node', (evt) => evt.target.addClass('hover-label'));
    cy.on('mouseout', 'node', (evt) => evt.target.removeClass('hover-label'));
    cyRef.current = cy;
    setCanvasWidth(cy.width());
    return () => {
      cy.destroy();
      cyRef.current = null;
    };
  }, []);

  // #635：字号变化只更新样式表，不动节点坐标（不能重建 cy，否则手工拖过的位置全丢）
  useEffect(() => {
    const cy = cyRef.current;
    if (!cy) return;
    const v = prefs.fontSize;
    labelFontModelRef.current = v;
    cy.style().selector('node').style({ 'font-size': v }).update();
    cy.style().selector('edge').style({ 'font-size': v }).update();
    syncLabelFontSize(cy);
  }, [prefs.fontSize]);

  // 切换视图 / 领域后 profile 可能变化：重建样式表以切换分栏标签朝向与跨栏边透明度。
  useEffect(() => {
    const cy = cyRef.current;
    if (!cy) return;
    cy.style(buildStylesheet(prefsRef.current.fontSize, styleProfile));
  }, [styleProfile]);

  // 语义缩放：只在小画布 / 缩得很远时收标签；节点标签由 TopN 与悬停 / 选中控制。
  useEffect(() => {
    const cy = cyRef.current;
    if (!cy) return;
    // 窄容器（手机 / 分栏被挤）比「缩放得很远」更该收标签：此时 fit 后缩放未必很小，
    // 但可用面积已经不足以放下 17 个类名。
    const apply = () => {
      const zoom = cy.zoom();
      const narrow = cy.width() < 480;
      cy.nodes().toggleClass('zoom-far', zoom < 0.45 || narrow);
      syncLabelFontSize(cy, zoom);
    };
    cy.on('zoom', apply);
    apply();
    return () => { cy.off('zoom', apply); };
  }, []);

  // 全局「标签」开关：新增/切换视图后重新同步一次，不能只依赖初始状态
  useEffect(() => {
    cyRef.current?.edges().toggleClass('show-label', edgeLabels);
  }, [edgeLabels]);

  // 节点标签密度 / 全部标签：命中 profile 后要按「节点 + 标签」重新 fit，避免底部任务名被裁。
  useEffect(() => {
    syncNodeLabels();
    const cy = cyRef.current;
    if (styleProfile && cy
      && resolved.presentation !== 'table-overview'
      && resolved.presentation !== 'empty') {
      fitWithProfile(cy, styleProfile);
    }
  }, [showAllLabels, topLabelOrder, viewMode, asserted, inferred, styleProfile, resolved.presentation]);

  // 边可见性（结构优先预设折叠骨架边，业务边 / 推理边默认显示；三组开关均可调）与谓词高亮
  useEffect(() => {
    syncEdgeVisibility();
  }, [viewMode, showStructureEdges, showInferredEdges, showBusinessEdges, predicate, asserted, inferred, groupView]);

  // 分栏拖拽 / 折叠 / 窄屏切 Tab 都会改变容器尺寸：让画布跟随 DOM 容器，
  // 否则出现白边、节点错位与命中区域偏移。
  useEffect(() => {
    const el = containerRef.current;
    if (!el || typeof ResizeObserver === 'undefined') return;
    const ro = new ResizeObserver((entries) => {
      const cy = cyRef.current;
      if (!cy) return;
      // 收起成 40px 图标条时容器被压扁，此时 resize 只会把整张图挤坏；
      // 展开后容器尺寸会再次变化，那一轮再补 resize。
      const box = entries[0]?.contentRect;
      const width = box?.width ?? el.clientWidth;
      const height = box?.height ?? el.clientHeight;
      if (width < MIN_RESIZE_WIDTH || height <= 0) return;
      cy.resize();
      setCanvasWidth(cy.width());
      // 引导条 / 图例 / 分栏变化都会改变 canvas 高度；命中 profile 时要按新尺寸重新 fit，否则底部任务名会被裁。
      // ResizeObserver 回调可能早于 flex 高度落定，延后一帧再量。
      if (profileRef.current) {
        window.setTimeout(() => {
          if (cyRef.current === cy && profileRef.current) fitWithProfile(cy, profileRef.current);
        }, 32);
      }
      const narrow = cy.width() < 480;
      cy.nodes().toggleClass('zoom-far', cy.zoom() < 0.45 || narrow);
      cy.nodes().toggleClass('compact', narrow);
      // 分栏变窄后选中节点可能已经滑出视口：只把「看不见的」拉回中央，
      // 不打断用户正在看的位置
      const id = selectedIdRef.current;
      const id2 = id?.startsWith('edge|') ? null : id;
      if (id2) {
        const node = cy.getElementById(id2);
        if (node.nonempty()) {
          const bb = node.renderedBoundingBox();
          if (bb.x2 < 0 || bb.x1 > cy.width() || bb.y2 < 0 || bb.y1 > cy.height()) cy.center(node);
        }
      }
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  useEffect(() => {
    const cy = cyRef.current;
    if (!cy) return;
    const presentation = resolved.presentation;
    const expanded = presentation === 'cluster-overview' && expandedClusterId && resolved.clusters
      ? expandCluster(snapshot, resolved.clusters, expandedClusterId)
      : null;
    const expandedId = expanded ? expanded.clusterId : null;

    const base = baseElements(snapshot, groupView, issueLevels, styleProfile);
    const elements: ElementDefinition[] = [];
    for (const el of base) {
      const isEdge = 'source' in (el.data as Record<string, unknown>);
      const rawId = String(el.data.id);
      let hidden = false;
      if (!isEdge) {
        if (presentation === 'ego-focus' && resolved.ego) {
          hidden = !resolved.ego.nodeIds.has(rawId);
        } else if (presentation === 'cluster-overview') {
          hidden = expanded ? !expanded.nodeIds.has(rawId) : true;
        }
      } else {
        const edgeId = rawId.startsWith('edge|') ? rawId.slice(5) : rawId;
        if (presentation === 'ego-focus' && resolved.ego) {
          hidden = !resolved.ego.edgeIds.has(edgeId);
        } else if (presentation === 'cluster-overview') {
          hidden = expanded ? !expanded.edgeIds.has(edgeId) : true;
        }
      }
      elements.push(hidden ? withExtraClass(el, 'layout-hidden') : el);
    }

    // #663 聚合总览：隐藏原始节点 / 边，用合成簇节点与聚合边替代（展开时恢复原始元素）。
    if (presentation === 'cluster-overview' && !expanded && resolved.clusters) {
      for (const cluster of resolved.clusters.clusters) {
        elements.push({
          data: {
            id: cluster.id,
            kind: 'cluster',
            label: cluster.displayLabel,
            color: cluster.color,
            weight: cluster.count,
          },
          classes: 'cluster-node',
        });
      }
      for (const edge of resolved.clusters.edges) {
        elements.push({
          data: {
            id: edge.id,
            source: edge.source,
            target: edge.target,
            label: edge.label,
            weight: edge.width,
          },
          classes: 'cluster-edge',
        });
      }
    }

    const targetIds = new Set<string>(elements.map((el) => String(el.data.id)));

    // 1) 删除已不存在的元素（含离开聚合总览后的合成簇节点 / 边）
    cy.elements()
      .filter((el) => !targetIds.has(el.id()))
      .remove();

    // 2) 增量新增 / 更新：不再整图重建，保留选中、缩放、平移与既有坐标
    const addedNodes: string[] = [];
    const currentLayerKeys = styleProfile?.layers?.map((layer) => layer.key) ?? [];
    const layerKeys = Array.from(new Set([...currentLayerKeys, ...prevLayerKeysRef.current]));
    prevLayerKeysRef.current = currentLayerKeys;
    const trackedNodeClasses = [
      'inferred', 'issue-blocker', 'issue-required',
      'kind-class', 'kind-individual', 'layout-hidden', 'cluster-node',
    ];
    const trackedEdgeClasses = ['inferred', 'structure', 'layout-hidden', 'cluster-edge'];
    cy.batch(() => {
      for (const el of elements) {
        const id = String(el.data.id);
        const isNode = !('source' in el.data);
        const existing = cy.getElementById(id);
        if (existing.nonempty() && existing.isNode() === isNode) {
          existing.data(el.data);
          const classText = typeof el.classes === 'string' ? el.classes : '';
          const classSet = new Set(classText.split(/\s+/).filter(Boolean));
          const tracked = isNode ? trackedNodeClasses : trackedEdgeClasses;
          for (const cls of tracked) existing.toggleClass(cls, classSet.has(cls));
          if (isNode) {
            for (const key of layerKeys) existing.toggleClass(`layer-${key}`, classSet.has(`layer-${key}`));
          }
        } else {
          cy.add(el);
          if (isNode) addedNodes.push(id);
        }
      }
    });

    // 3) 新增节点：在当前视口内挑「离已有节点最远」的空位（渲染坐标取样），
    //    保证新节点一定看得见、不压住既有节点、也不会因为外扩而把整张图缩掉。
    if (addedNodes.length > 0) {
      const w = cy.width();
      const h = cy.height();
      const zoom = cy.zoom();
      const pan = cy.pan();
      const ref: { x: number; y: number }[] = [];
      cy.nodes()
        .filter((n) => !addedNodes.includes(n.id()))
        .forEach((n) => {
          ref.push((n as NodeSingular).renderedPosition());
        });

      addedNodes.forEach((id) => {
        let best = { x: w / 2, y: h / 2, score: -1 };
        if (ref.length > 0) {
          for (let gx = 56; gx <= w - 56; gx += 32) {
            for (let gy = 48; gy <= h - 48; gy += 32) {
              let minDist = Infinity;
              for (const p of ref) {
                const d = Math.hypot(p.x - gx, p.y - gy);
                if (d < minDist) minDist = d;
              }
              if (!Number.isFinite(minDist)) minDist = Number.MAX_SAFE_INTEGER;
              if (minDist > best.score) best = { x: gx, y: gy, score: minDist };
            }
          }
        }
        const node = cy.getElementById(id);
        node.position({ x: (best.x - pan.x) / zoom, y: (best.y - pan.y) / zoom });
        // 本次已放置的节点也纳入参考，保证同一批新增互不重叠
        ref.push({ x: best.x, y: best.y });
      });
    }

    // 4) 布局策略由 resolver.presentation 决定；表格总览 / 空图不自动画毛球。
    //    同一视图内新增节点用手工落点（见上），改名/改色/增删关系只做增量更新，
    //    不因数据刷新把读者正在看的位置打乱。
    const layoutMode: LayoutStrategy | 'cluster-expanded' | null =
      presentation === 'cluster-overview'
        ? (expanded ? 'cluster-expanded' : 'cluster-overview')
        : (presentation === 'semantic-layers'
          || presentation === 'hierarchy'
          || presentation === 'ego-focus'
          || presentation === 'force-fallback')
          ? presentation
          : null;
    const signature = layoutSignatureOf(resolved, viewMode, expandedId);
    const signatureChanged = layoutSignatureRef.current !== signature;
    const modeChanged = layoutModeRef.current !== layoutMode;
    const hasNodes = cy.nodes().length > 0;
    if (layoutMode !== 'hierarchy') {
      cy.edges().forEach((edge) => { edge.toggleClass('hierarchy-back', false); });
    }
    if (layoutMode === null) {
      layoutModeRef.current = null;
      layoutSignatureRef.current = signature;
    } else if (layoutMode === 'force-fallback') {
      if (!laidOutRef.current || layoutModeRef.current !== 'force-fallback') {
        laidOutRef.current = true;
        layoutModeRef.current = 'force-fallback';
        cy.layout(fcoseOptions(prefSeparation(cy.width(), prefsRef.current))).run();
        cy.fit(undefined, 48);
      }
      layoutSignatureRef.current = signature;
    } else if (hasNodes && (modeChanged || signatureChanged)) {
      laidOutRef.current = true;
      layoutModeRef.current = layoutMode;
      layoutSignatureRef.current = signature;
      applyLayoutFor(cy, resolved, { expandedId });
    } else if (!hasNodes) {
      // 数据还没到（或空集合）：记录模式，等节点出现后再补排。
      layoutModeRef.current = layoutMode;
      layoutSignatureRef.current = signature;
    }

    // 新增元素不继承旧元素上的状态类：视图切换 / 增删后按当前开关重新同步
    cy.edges().toggleClass('show-label', edgeLabelsRef.current);
    const narrow = cy.width() < 480;
    cy.nodes().toggleClass('zoom-far', cy.zoom() < 0.45 || narrow);
    // 布局完成后再做标签碰撞避让，否则节点位置尚未落定。
    syncNodeLabels();
  }, [viewMode, asserted, inferred, groupView, issueLevels, styleProfile, snapshot, resolved, expandedClusterId]);

  // 淡化只有一个出口：#379 起 SPARQL 命中与选中 / 图例聚焦共用 applyGraphDim，
  // 优先级 选中 > 查询命中 > 图例聚焦；分两处写 dim 会互相覆盖。
  // 依赖里带上数据源：节点是增量增删的，新加的节点不会自动继承上一轮的 dim。
  useEffect(() => {
    const cy = cyRef.current;
    if (!cy) return;
    applyGraphDim(cy, selectedId ?? null, focus ?? null, queryHighlight ?? null);
  }, [focus, selectedId, queryHighlight, viewMode, asserted, inferred, groupView]);

  // #384：两个左上浮层互斥——SPARQL 打开时收起「元素」清单
  // #635：画布设置同样是左上浮层，一并互斥
  useEffect(() => {
    if (overlayOpen) {
      setNodeIndexOpen(false);
      setSettingsOpen(false);
    }
  }, [overlayOpen]);

  useEffect(() => {
    if (nodeIndexOpen) {
      setSettingsOpen(false);
      onNodeIndexOpen?.(true);
    }
  }, [nodeIndexOpen, onNodeIndexOpen]);

  useEffect(() => {
    if (settingsOpen) {
      setNodeIndexOpen(false);
      onNodeIndexOpen?.(true);
    }
  }, [settingsOpen, onNodeIndexOpen]);

  // #23：节点搜索/聚焦——输入实体名，匹配节点高亮并居中
  useEffect(() => {
    const cy = cyRef.current;
    if (!cy) return;
    cy.elements().removeClass('highlight');
    if (!search.trim()) {
      setHighlightId(null);
      return;
    }
    const q = search.trim().toLowerCase();
    const matches = cy.nodes().filter((n) => (n.data('label') as string).toLowerCase().includes(q) || (n.id() as string).toLowerCase().includes(q));
    if (matches.length > 0) {
      matches.addClass('highlight');
      setHighlightId(matches[0].id());
      cy.center(matches[0]);
      cy.zoom({ level: Math.max(cy.zoom(), 0.9), renderedPosition: { x: cy.width() / 2, y: cy.height() / 2 } });
    } else {
      setHighlightId(null);
    }
  }, [search]);

  const zoomBy = (factor: number) => {
    const cy = cyRef.current;
    if (!cy) return;
    cy.zoom({ level: cy.zoom() * factor, renderedPosition: { x: cy.width() / 2, y: cy.height() / 2 } });
  };

  // 手动重排：整图重新计算节点位置并适应画布。自动布局只在首帧跑一次（见上），
  // 读者觉得节点挤在一起时靠这个按钮主动触发，而不是每次数据变化都乱跳。
  // #635：设置面板改间距也走这里；overrides 用于事件里新值尚未回写到 ref 时显式传入。
  const applySpacing = (overrides?: GraphPrefs) => {
    const cy = cyRef.current;
    if (!cy) return;
    laidOutRef.current = true;
    if (resolved.presentation === 'table-overview' || resolved.presentation === 'empty') return;
    // 命中语义分层 / 层级 / 聚合 / 聚焦时按当前策略重排，不能悄悄退回 fcose 毛球。
    if (resolved.presentation !== 'force-fallback') {
      applyLayoutFor(cy, resolved, { expandedId: expandedClusterId });
      return;
    }
    cy.layout(fcoseOptions(prefSeparation(cy.width(), overrides ?? prefsRef.current))).run();
    cy.fit(undefined, 28);
    syncNodeLabels();
  };
  const relayout = () => applySpacing();

  // #665 手动布局选择：按 domain + view (+ workspaceId) 记忆；auto 清除覆盖。
  const changeManualStrategy = (value: ManualLayoutStrategy) => {
    const next = withManualStrategy(prefs.manualStrategies, manualKey, value);
    if (next) {
      setGraphPrefs({ ...prefs, manualStrategies: next });
    } else {
      const rest = { ...prefs };
      delete rest.manualStrategies;
      setGraphPrefs(rest);
    }
    setExpandedClusterId(null);
    setTableForceDraw(false);
  };

  const changeSpacing = (value: number) => {
    if (prefs.nodeSeparation === value) return;
    const next = { ...prefs, nodeSeparation: value };
    setGraphPrefs(next);
    // setGraphPrefs 后 React 尚未重渲染，显式把新偏好交给本次布局
    applySpacing(next);
  };

  const changeFontSize = (value: number) => {
    if (prefs.fontSize === value) return;
    setGraphPrefs({ ...prefs, fontSize: value });
  };

  const restoreDefaults = () => {
    const spacingChanged = prefs.nodeSeparation !== DEFAULT_GRAPH_PREFS.nodeSeparation;
    resetGraphPrefs();
    setExpandedClusterId(null);
    setTableForceDraw(false);
    setLabelDensity(DEFAULT_GRAPH_PREFS.labelDensity);
    setShowAllLabels(labelsAllByProfile);
    if (spacingChanged) applySpacing({ ...DEFAULT_GRAPH_PREFS });
  };

  const changeLabelDensity = (value: number) => {
    setLabelDensity(value);
    if (prefs.labelDensity !== value) setGraphPrefs({ ...prefs, labelDensity: value });
  };

  const closeSettings = () => setSettingsOpen(false);

  const closeGuide = () => {
    setGuideOpen(false);
    markPresetGuideSeen();
  };

  // #650 P1-2：10 秒引导自动收起；手动关闭 / 超时后本会话不再重复弹出。
  useEffect(() => {
    if (!guideOpen) return;
    const timer = window.setTimeout(() => {
      setGuideOpen(false);
      markPresetGuideSeen();
    }, PRESET_GUIDE_MS);
    return () => window.clearTimeout(timer);
  }, [guideOpen]);

  // #650 P1-2：「重置视图」回到结构优先预设并重新布局适应画布（不改本体数据）。
  const resetView = () => {
    setShowAllLabels(labelsAllByProfile);
    setLabelDensity(STRUCTURE_FIRST_PRESET.labelDensity);
    if (prefs.labelDensity !== STRUCTURE_FIRST_PRESET.labelDensity) {
      setGraphPrefs({ ...prefs, labelDensity: STRUCTURE_FIRST_PRESET.labelDensity });
    }
    setShowStructureEdges(STRUCTURE_FIRST_PRESET.showStructureEdges);
    setShowBusinessEdges(STRUCTURE_FIRST_PRESET.showBusinessEdges);
    setShowInferredEdges(STRUCTURE_FIRST_PRESET.showInferredEdges);
    setEdgeLabels(STRUCTURE_FIRST_PRESET.edgeLabels);
    setPredicate(STRUCTURE_FIRST_PRESET.predicate);
    setSearch('');
    setExpandedClusterId(null);
    setTableForceDraw(false);
    selectRef.current?.(null);
    setGuideOpen(true);
    applySpacing();
  };

  const effectiveWidth = canvasWidth || containerRef.current?.clientWidth || window.innerWidth;
  const narrowCanvas = effectiveWidth < 480;
  const actualSeparation = prefSeparation(effectiveWidth, prefs);
  const visibleEdgeCount = useMemo(() => {
    const edgeKey = (e: NonNullable<GraphData['edges']>[number]) => e.id || `${e.source}--${e.label}--${e.target}`;
    if (viewMode === 'diff') {
      return new Set((inferred?.edges ?? []).map(edgeKey)).size;
    }
    if (viewMode === 'asserted') {
      return new Set((asserted?.edges ?? []).map(edgeKey)).size;
    }
    // materialized：与 syncEdgeVisibility 同一口径，按 id 去重。
    const seen = new Set<string>();
    let count = 0;
    const add = (g: GraphData | null | undefined, keep: (edge: NonNullable<GraphData['edges']>[number]) => boolean) => {
      for (const e of g?.edges ?? []) {
        if (!keep(e)) continue;
        const key = edgeKey(e);
        if (seen.has(key)) continue;
        seen.add(key);
        count += 1;
      }
    };
    add(asserted, (e) => (e.kind === 'structure' ? showStructureEdges : showBusinessEdges));
    add(inferred, () => showInferredEdges);
    return count;
  }, [viewMode, asserted, inferred, showStructureEdges, showBusinessEdges, showInferredEdges]);

  // #650 P1-2：把当前视图实际显示的连线数上报给 store，推理横幅与「全量」并列展示。
  useEffect(() => {
    setGraphVisibleEdges(visibleEdgeCount);
    return () => setGraphVisibleEdges(null);
  }, [visibleEdgeCount, setGraphVisibleEdges]);

  const isTableOverview = resolved.presentation === 'table-overview' || resolved.presentation === 'empty';
  const expandedCluster = resolved.presentation === 'cluster-overview' && expandedClusterId && resolved.clusters
    ? resolved.clusters.clusters.find((cluster) => cluster.id === expandedClusterId) ?? null
    : null;
  const footerCounts = useMemo(() => {
    if (resolved.presentation === 'ego-focus' && resolved.ego) {
      return { nodes: resolved.ego.nodeIds.size, edges: resolved.ego.edgeIds.size, clusters: 0 };
    }
    if (resolved.presentation === 'cluster-overview' && resolved.clusters) {
      if (expandedClusterId) {
        const expansion = expandCluster(snapshot, resolved.clusters, expandedClusterId);
        if (expansion) {
          return { nodes: expansion.nodeIds.size, edges: expansion.edgeIds.size, clusters: 0 };
        }
      }
      return {
        nodes: resolved.clusters.clusters.length,
        edges: resolved.clusters.edges.length,
        clusters: resolved.clusters.clusters.length,
      };
    }
    return { nodes: snapshot.nodeCount, edges: visibleEdgeCount, clusters: 0 };
  }, [resolved, expandedClusterId, snapshot, visibleEdgeCount]);

  const showEgoBar = resolved.presentation === 'ego-focus' && Boolean(resolved.ego);
  const showClusterExpanded = resolved.presentation === 'cluster-overview' && Boolean(expandedClusterId);
  const showClusterBar = resolved.presentation === 'cluster-overview' && !expandedClusterId && Boolean(resolved.clusters);
  const showTableReturn = tableForceDraw && resolved.presentation === 'force-fallback';
  const showLayoutBar = showEgoBar || showClusterExpanded || showClusterBar || showTableReturn;
  const clusterBarHint = '连线数字 = 两簇间全部关系的条数（按当前视图，含默认折叠的边）；点簇块或簇名展开';

  return (
    <div className="graph-shell" ref={shellRef}>
      <div className="graph-toolbar">
        {toolbarLeading}
        <span className="graph-tool-group graph-tool-group-search">
          <input
            type="search"
            className="graph-search"
            aria-label="搜索节点"
            placeholder="搜索节点（名称或 id）…"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            title="输入类/个体名称或 id，自动高亮并聚焦"
          />
          {highlightId && <span className="graph-hit" role="status" aria-live="polite">已定位：{highlightId}</span>}
          {search.trim() && !highlightId && (
            <span className="graph-hit graph-hit-empty" role="status" aria-live="polite">无匹配节点</span>
          )}
        </span>
        <span className="graph-tool-group graph-tool-group-layout">
          <label className="graph-layout-selector-label">
            <select
              className="graph-layout-selector"
              aria-label="布局选择器"
              title="选择图谱布局策略"
              value={manualStrategy ?? 'auto'}
              onChange={(event) => changeManualStrategy(event.target.value as ManualLayoutStrategy)}
            >
              {LAYOUT_SELECTOR_OPTIONS.map((option) => (
                <option key={option.value} value={option.value}>{option.label}</option>
              ))}
            </select>
          </label>
        </span>
        {/* #670：显示类开关与画布设置收敛到「显示▾」，项前 ✓ 与 aria-pressed 同步当前状态 */}
        <OverflowMenu
          id="graph-display"
          className="graph-display-menu"
          label="显示 ▾"
          showEllipsis={false}
          title="画布显示开关、结构优先预设与画布设置"
          closeOnAction={false}
        >
          <button
            type="button"
            className="graph-label-toggle"
            aria-pressed={edgeLabels}
            title="显示或隐藏连线标签（悬停单条边也会显示）"
            onClick={() => setEdgeLabels((v) => !v)}
          >
            {edgeLabels ? '✓ ' : ''}连线标签
          </button>
          <button
            type="button"
            className="graph-all-label-toggle"
            aria-pressed={showAllLabels}
            title="显示全部节点标签；关闭时只显示度数最高的 Top12，其余悬停或放大查看"
            onClick={() => setShowAllLabels((v) => !v)}
          >
            {showAllLabels ? '✓ ' : ''}全部节点标签（否则仅重点 Top12）
          </button>
          <button
            type="button"
            className="graph-inferred-edge-toggle"
            aria-pressed={showInferredEdges}
            title="显示或隐藏推理新增边；结构优先预设默认显示"
            onClick={() => setShowInferredEdges((v) => !v)}
          >
            {showInferredEdges ? '✓ ' : ''}推理边
          </button>
          <button
            type="button"
            className="graph-structure-edge-toggle"
            aria-pressed={showStructureEdges}
            title="类型 / 父子类骨架边；结构优先预设默认折叠进节点"
            onClick={() => setShowStructureEdges((v) => !v)}
          >
            {showStructureEdges ? '✓ ' : ''}结构边
          </button>
          <button
            type="button"
            className="graph-business-edge-toggle"
            aria-pressed={showBusinessEdges}
            title="业务断言边；结构优先预设默认显示"
            onClick={() => setShowBusinessEdges((v) => !v)}
          >
            {showBusinessEdges ? '✓ ' : ''}业务边
          </button>
          <div className="graph-display-divider" role="separator" />
          <button
            type="button"
            className="graph-reset-view"
            title="恢复「结构优先」预设：折叠骨架边、显示业务边与推理边、Top12 标签，并重新布局"
            onClick={() => { resetView(); setOpenOverflow(null); }}
          >
            恢复结构优先预设
          </button>
          <button
            type="button"
            className="graph-settings-item"
            aria-expanded={settingsOpen}
            aria-controls="graph-canvas-settings"
            onClick={() => { setOpenOverflow(null); setNodeIndexOpen(false); setSettingsOpen(true); }}
          >
            {settingsOpen ? '✓ ' : ''}画布设置
          </button>
        </OverflowMenu>
        {toolbarActions && (
          <span className="graph-tool-group graph-tool-group-actions graph-tool-group-page-actions">
            {toolbarActions}
          </span>
        )}
        {/* #134 R3/R6 + #670 + #676：页面动作 / 元素清单在窄画布列收进「更多」，缩放常驻画布右上 */}
        <OverflowMenu id="graph-toolbar" className="graph-more" label="更多" title="收起的页面动作与元素清单">
          {toolbarOverflow && <div className="graph-more-create">{toolbarOverflow}</div>}
          <button
            type="button"
            className="graph-more-index"
            aria-expanded={nodeIndexOpen}
            aria-controls="graph-node-index"
            onClick={() => { setSettingsOpen(false); setNodeIndexOpen((v) => !v); }}
          >
            {nodeIndexOpen ? '✓ 元素清单' : '元素清单'}
          </button>
        </OverflowMenu>
      </div>
      {belowToolbar}
      {showLayoutBar && (
        <div className="graph-layout-bar" role="region" aria-label="图谱布局">
          {showEgoBar && resolved.ego && (
            <nav className="graph-ego-breadcrumb" aria-label="聚焦导航">
              <button
                type="button"
                className="btn link graph-ego-full"
                onClick={() => selectRef.current?.(null)}
              >
                全图
              </button>
              <span aria-hidden="true">/</span>
              <span className="graph-ego-current">聚焦：{resolved.ego.centerLabel}</span>
              <span className="graph-ego-hops" role="group" aria-label="聚焦跳数">
                <button
                  type="button"
                  className={`secondary${egoHops === 1 ? ' active' : ''}`}
                  aria-pressed={egoHops === 1}
                  onClick={() => setEgoHops(1)}
                >
                  1 跳
                </button>
                <button
                  type="button"
                  className={`secondary${egoHops === 2 ? ' active' : ''}`}
                  aria-pressed={egoHops === 2}
                  onClick={() => setEgoHops(2)}
                >
                  2 跳
                </button>
              </span>
              <button
                type="button"
                className="btn secondary graph-ego-return"
                onClick={() => selectRef.current?.(null)}
              >
                返回全图
              </button>
            </nav>
          )}
          {showClusterExpanded && (
            <nav className="graph-cluster-breadcrumb" aria-label="聚合导航">
              <button
                type="button"
                className="btn link graph-cluster-return"
                onClick={() => setExpandedClusterId(null)}
              >
                返回总览
              </button>
              <span aria-hidden="true">/</span>
              <span>展开：{expandedCluster?.label ?? expandedClusterId!.replace(/^cluster\|/, '')}</span>
            </nav>
          )}
          {showClusterBar && resolved.clusters && (
            <div
              className="graph-cluster-bar"
              aria-label="聚合簇列表"
              title={clusterBarHint}
            >
              {resolved.clusters.clusters.map((cluster) => (
                <button
                  key={cluster.id}
                  type="button"
                  className="btn secondary graph-cluster-btn"
                  aria-label={`展开簇 ${cluster.label}`}
                  title={`点击展开「${cluster.label}」及其一跳邻居`}
                  onClick={() => setExpandedClusterId(cluster.id)}
                >
                  {cluster.label} · {cluster.count}
                </button>
              ))}
            </div>
          )}
          {showTableReturn && (
            <button
              type="button"
              className="btn secondary graph-table-return"
              onClick={() => setTableForceDraw(false)}
            >
              返回表格总览
            </button>
          )}
        </div>
      )}
      {guideOpen && guideConclusions.length > 0 && (
        <div className="graph-inference-guide" role="region" aria-label="先看三条推理结论">
          <div className="graph-inference-guide-head">
            <b>先看三条推理结论</b>
            <span className="guide-muted">10 秒引导 · 点一条定位</span>
            <button
              type="button"
              className="btn ghost graph-inference-guide-close"
              aria-label="关闭推理引导"
              onClick={closeGuide}
            >
              ×
            </button>
          </div>
          <ol>
            {guideConclusions.map((item) => (
              <li key={item.id}>
                <button type="button" className="btn link" onClick={() => selectRef.current?.(item.id)}>
                  {item.text}
                </button>
              </li>
            ))}
          </ol>
        </div>
      )}
      {settingsOpen && (
        <div id="graph-canvas-settings" className="graph-settings-panel" role="region" aria-label="画布设置">
          <div className="graph-settings-head">
            <b>画布设置</b>
            <button type="button" className="btn ghost" title="收起画布设置" onClick={closeSettings}>收起</button>
          </div>
          <div className="graph-settings-group">
            <div className="graph-settings-label" id="graph-settings-spacing-label">节点间距</div>
            <div className="graph-settings-options" role="group" aria-labelledby="graph-settings-spacing-label">
              {SPACING_PRESETS.map((p) => (
                <button
                  key={p.value}
                  type="button"
                  className={`secondary${prefs.nodeSeparation === p.value ? ' active' : ''}`}
                  aria-pressed={prefs.nodeSeparation === p.value}
                  onClick={() => changeSpacing(p.value)}
                >
                  {p.label} {p.value}
                </button>
              ))}
            </div>
            <p className="graph-settings-hint">调大后节点会重新排布，手工拖过的位置不保留。</p>
            {narrowCanvas && (
              <p className="graph-settings-actual">
                窄屏实际间距：{actualSeparation}（当前档位 {prefs.nodeSeparation} × 0.6）
              </p>
            )}
          </div>
          <div className="graph-settings-group">
            <div className="graph-settings-label" id="graph-settings-font-label">标签字号</div>
            <div className="graph-settings-options" role="group" aria-labelledby="graph-settings-font-label">
              {FONT_PRESETS.map((p) => (
                <button
                  key={p.value}
                  type="button"
                  className={`secondary${prefs.fontSize === p.value ? ' active' : ''}`}
                  aria-pressed={prefs.fontSize === p.value}
                  onClick={() => changeFontSize(p.value)}
                >
                  {p.label} {p.value}
                </button>
              ))}
            </div>
            <p className="graph-settings-hint">只改字号，不改节点位置。</p>
          </div>
          <div className="graph-settings-group">
            <label className="graph-settings-label" htmlFor="graph-label-density">标签密度（默认 Top 12）</label>
            <input
              id="graph-label-density"
              type="range"
              min={4}
              max={Math.max(12, nodeIndex.length)}
              step={1}
              value={labelDensity}
              onChange={(event) => changeLabelDensity(Number(event.target.value))}
              aria-label="标签密度"
            />
            <span className="graph-settings-hint">推理新增按三栏显示全部 18 个节点标签；其他视图显示 Top {labelDensity}，其余悬停或选中时显示。</span>
          </div>
          <div className="graph-settings-group">
            {/* #670：显示开关统一收进工具条「显示▾」，面板只保留数值与谓词筛选项 */}
            <label className="graph-settings-label" htmlFor="graph-predicate-filter">谓词筛选</label>
            <select
              id="graph-predicate-filter"
              className="graph-predicate-filter"
              value={predicate}
              onChange={(event) => setPredicate(event.target.value)}
              aria-label="谓词筛选"
            >
              <option value="">全部关系</option>
              {predicateOptions.map((label) => (
                <option key={label} value={label}>{label}</option>
              ))}
            </select>
            <span className="graph-settings-hint">选择一种关系后仅高亮该谓词连线。</span>
          </div>
          <div className="graph-settings-foot">
            <button type="button" className="btn secondary" onClick={restoreDefaults}>恢复默认值</button>
            <span className="graph-settings-hint">只影响画布显示，不改本体数据。</span>
          </div>
        </div>
      )}
      {nodeIndexOpen && (
        <div id="graph-node-index" className="graph-node-index" role="region" aria-label="图谱元素列表" ref={indexPanelRef}>
          <div className="graph-node-index-head">
            <span>共 {nodeIndex.length} 个节点 · {edgeIndex.length} 条关系</span>
            <button type="button" className="btn ghost" onClick={() => { setNodeIndexOpen(false); focusIndexTrigger(); }}>关闭</button>
          </div>
          <div className="graph-node-index-filter">
            <input
              type="search"
              aria-label="筛选元素列表"
              placeholder="筛选节点 / 关系（名称或 id）…"
              value={indexFilter}
              onChange={(event) => setIndexFilter(event.target.value)}
            />
          </div>
          <ul>
            {filteredNodes.map((n) => (
              <li key={n.id}>
                <button
                  type="button"
                  className="graph-node-item"
                  aria-current={selectedId === n.id ? 'true' : undefined}
                  onClick={() => pick(n.id)}
                >
                  <span className="graph-node-kind">{n.kind === 'class' ? '类' : '个体'}</span>
                  <span className="graph-node-label">{n.label}</span>
                  <code>{n.id}</code>
                </button>
              </li>
            ))}
            {filteredNodes.length === 0 && <li className="graph-node-index-empty">没有匹配的节点</li>}
          </ul>
          <div className="graph-node-index-sub">关系</div>
          <ul>
            {filteredEdges.map((e) => (
              <li key={e.id}>
                <button
                  type="button"
                  className="graph-node-item graph-node-item--edge"
                  aria-current={selectedId === e.id ? 'true' : undefined}
                  onClick={() => pick(e.id)}
                >
                  <span className="graph-node-kind">{e.kind === 'inferred' ? '推理' : '断言'}</span>
                  <span className="graph-node-label">{e.from} → {e.label} → {e.to}</span>
                  <code>{e.id.replace(/^edge\|/, '')}</code>
                </button>
              </li>
            ))}
            {filteredEdges.length === 0 && <li className="graph-node-index-empty">没有匹配的关系</li>}
          </ul>
        </div>
      )}
      {isTableOverview && (
        <GraphTableOverview
          snapshot={snapshot}
          reason={resolved.tableReason}
          title={resolved.presentation === 'empty' ? '空图' : '表格总览'}
          onSelect={(id) => selectRef.current?.(id)}
          onTryDraw={() => setTableForceDraw(true)}
        />
      )}
      {/* #676：画布舞台——Cytoscape 仍挂 .graph-wrap，缩放 / 图例浮层作为兄弟叠在画布上 */}
      <div className={`graph-canvas-stage${isTableOverview ? ' graph-canvas-stage--hidden' : ''}`}>
        <div
          ref={containerRef}
          id="graph"
          className={`graph-wrap${isTableOverview ? ' graph-wrap--hidden' : ''}`}
          aria-label={`知识图谱画布，共 ${nodeIndex.length} 个节点；可用「元素清单」逐一浏览`}
        />
        {!isTableOverview && (
          <>
            <div className="graph-canvas-zoom" role="region" aria-label="画布缩放">
              <button
                type="button"
                className="graph-zoom-btn"
                onClick={() => zoomBy(1.25)}
                title="放大"
                aria-label="放大"
              >
                <IconZoomIn />
              </button>
              <button
                type="button"
                className="graph-zoom-btn"
                onClick={() => zoomBy(0.8)}
                title="缩小"
                aria-label="缩小"
              >
                <IconZoomOut />
              </button>
              <button
                type="button"
                className="graph-zoom-btn"
                onClick={() => cyRef.current?.fit(undefined, 28)}
                title="适应画布"
                aria-label="适应画布"
              >
                <IconFit />
              </button>
              <button
                type="button"
                className="graph-zoom-btn"
                onClick={relayout}
                title="重新计算节点位置并适应画布"
                aria-label="重新布局"
              >
                <IconRelayout />
              </button>
            </div>
            <GraphCanvasLegend
              groups={groups ?? []}
              focus={focus ?? null}
              onToggleFocus={(next) => onToggleLegendFocus?.(next)}
              layerLegend={layerLegend}
              classCount={classCount}
              individualCount={individualCount}
              ungroupedCount={ungroupedCount}
              collapsed={legendCollapsed}
              onToggleCollapsed={toggleLegendCollapsed}
            />
          </>
        )}
      </div>
      {/* #670：去重口径并入页脚，只保留这一处 role="status" 播报可见边计数 */}
      <div className="graph-layout-footer-row">
        <span className="graph-layout-legend" aria-label="图例速览">
          <span className="legend-key"><i className="legend-shape legend-shape--class" aria-hidden="true" /> 类</span>
          <span className="legend-key"><i className="legend-shape legend-shape--individual" aria-hidden="true" /> 个体（按分组着色）</span>
          <span className="legend-key"><i className="legend-line legend-line--asserted" aria-hidden="true" /> 断言</span>
          <span className="legend-key"><i className="legend-line legend-line--structure" aria-hidden="true" /> 结构</span>
          <span className="legend-key"><i className="legend-line legend-line--inferred" aria-hidden="true" /> 推理新增</span>
          {styleProfile?.layers?.length && styleProfile.layers.length <= 4 && (
            <span className="legend-key legend-key--layers">
              分层：{styleProfile.layers.map((layer) => layer.label).join(' / ')}
            </span>
          )}
        </span>
        <div className="graph-layout-footer" role="status">
          <span className="graph-layout-source">{resolved.sourceLabel}</span>
          <span
            className="graph-layout-counts"
            title={`当前显示 ${footerCounts.edges} 条（去重边）`}
          >
            可见节点 {footerCounts.nodes} · 可见边 {footerCounts.edges}（去重边）
            {footerCounts.clusters > 0 ? ` · 聚合簇 ${footerCounts.clusters}` : ''}
          </span>
          {resolved.notice && (
            <span className="graph-layout-notice">{resolved.notice}</span>
          )}
        </div>
      </div>
    </div>
  );
}
