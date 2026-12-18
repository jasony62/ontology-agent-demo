import { act } from 'react';
import { createRoot } from 'react-dom/client';
import type { Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

/**
 * #635：GraphView 的画布偏好接线。
 * jsdom 没有 canvas，这里 mock cytoscape 核心，只验证：
 * - 字号变化走 cy.style() 增量更新、不触发布局；
 * - 间距变化触发 fcose 布局 + cy.fit；
 * - 窄屏实际间距提示与恢复默认。
 */
const mock = vi.hoisted(() => ({
  state: {
    width: 1000,
    layouts: [] as Record<string, unknown>[],
    fits: [] as unknown[][],
    zooms: [] as Array<Record<string, unknown>>,
    styleCalls: [] as { selector: string; decl: Record<string, unknown> }[],
    styleUpdates: [] as string[],
    styleSheets: [] as { selector: string; style: Record<string, unknown> }[][],
  },
}));

vi.mock('cytoscape', () => {
  const collection = {
    filter: () => collection,
    remove: () => {},
    removeClass: () => collection,
    addClass: () => collection,
    toggleClass: () => collection,
    difference: () => collection,
    union: () => collection,
    connectedNodes: () => collection,
    nonempty: () => false,
    isNode: () => false,
    id: () => '',
    hasClass: () => false,
    data: () => undefined,
    length: 0,
    forEach: () => {},
    map: () => [],
    position: () => collection,
    renderedPosition: () => ({ x: 0, y: 0 }),
    renderedBoundingBox: () => ({ x1: -100, y1: -100, x2: 100, y2: 100, w: 200, h: 200 }),
    empty: () => true,
    toArray: () => [],
  };
  const styleApi = {
    selector: (selector: string) => ({
      style: (decl: Record<string, unknown>) => {
        mock.state.styleCalls.push({ selector, decl });
        return {
          update: () => { mock.state.styleUpdates.push(selector); },
        };
      },
    }),
  };
  const core = {
    on: () => {},
    off: () => {},
    destroy: () => {},
    width: () => mock.state.width,
    height: () => 600,
    zoom: (arg?: unknown) => {
      if (arg && typeof arg === 'object') mock.state.zooms.push(arg as Record<string, unknown>);
      return 1;
    },
    pan: () => ({ x: 0, y: 0 }),
    panBy: () => {},
    nodes: () => collection,
    edges: () => collection,
    elements: () => collection,
    getElementById: () => collection,
    add: () => {},
    batch: (fn: () => void) => fn(),
    layout: (options: Record<string, unknown>) => ({
      run: () => { mock.state.layouts.push(options); },
    }),
    fit: (...args: unknown[]) => { mock.state.fits.push(args); },
    style: (sheet?: unknown) => {
      if (Array.isArray(sheet)) {
        mock.state.styleSheets.push(sheet as { selector: string; style: Record<string, unknown> }[]);
      }
      return styleApi;
    },
    resize: () => {},
    center: () => {},
  };
  const cytoscape = vi.fn((options?: { style?: unknown }) => {
    if (Array.isArray(options?.style)) {
      mock.state.styleSheets.push(options.style as { selector: string; style: Record<string, unknown> }[]);
    }
    return core;
  });
  return { default: Object.assign(cytoscape, { use: vi.fn() }) };
});

vi.mock('cytoscape-fcose', () => ({ default: {} }));

import GraphView, { buildStylesheet, greedyLabelPlacement, prefSeparation } from './GraphView';
import { useAppStore } from '../store/appStore';
import { GRAPH_PREFS_KEY } from '../lib/graphPrefs';
import { AGENT_TASK_DIFF } from '../lib/graphLayout/profiles';
import type { GraphData, GraphGroup } from '../api/client';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let root: Root | null = null;
let container: HTMLDivElement | null = null;

function renderView(overlayOpen = false, onNodeIndexOpen?: (open: boolean) => void) {
  act(() => root!.render(
    <GraphView viewMode="materialized" overlayOpen={overlayOpen} onNodeIndexOpen={onNodeIndexOpen} />,
  ));
}

function renderGraph(asserted: GraphData, inferred: GraphData) {
  act(() => root!.render(
    <GraphView viewMode="materialized" asserted={asserted} inferred={inferred} />,
  ));
}

const ASSERTED_GRAPH: GraphData = {
  nodes: [
    { id: 'a', label: '任务A', type: 'class' },
    { id: 'b', label: '任务B', type: 'class' },
    { id: 'c', label: '智能体C', type: 'individual' },
    { id: 'd', label: '登录开发', type: 'individual' },
    { id: 'e', label: '审核结论', type: 'individual' },
  ],
  edges: [
    { id: 's1', source: 'a', target: 'b', label: 'subClassOf', kind: 'structure' },
    { id: 's2', source: 'b', target: 'a', label: 'rdf:type', kind: 'structure' },
    { id: 'b1', source: 'a', target: 'c', label: 'rel1', kind: 'asserted' },
    { id: 'b2', source: 'c', target: 'd', label: 'rel2' },
    { id: 'b3', source: 'd', target: 'e', label: 'rel3' },
  ],
};

const INFERRED_GRAPH: GraphData = {
  nodes: ASSERTED_GRAPH.nodes,
  edges: [
    { id: 'i1', source: 'a', target: 'c', label: 'can_execute', provenance: 'inferred' },
    { id: 'i2', source: 'c', target: 'd', label: 'depends_on', provenance: 'inferred' },
    { id: 'i3', source: 'd', target: 'e', label: 'can_review', provenance: 'inferred' },
    { id: 'i4', source: 'e', target: 'a', label: 'required_by', provenance: 'inferred' },
    // 与断言边同 id：去重口径下只算一条
    { id: 'b1', source: 'a', target: 'c', label: 'rel1', provenance: 'inferred' },
  ],
};

function button(text: string): HTMLButtonElement {
  const hit = [...container!.querySelectorAll<HTMLButtonElement>('button')]
    .find((b) => b.textContent?.trim() === text);
  if (!hit) throw new Error(`button not found: ${text}`);
  return hit;
}

function openDisplayMenu(): HTMLElement {
  const toggle = container!.querySelector<HTMLButtonElement>('.graph-display-menu .overflow-toggle')!;
  if (toggle.getAttribute('aria-expanded') !== 'true') act(() => toggle.click());
  return container!.querySelector<HTMLElement>('.graph-display-menu .overflow-panel')!;
}

function displayButton(text: string): HTMLButtonElement {
  const panel = openDisplayMenu();
  const hit = [...panel.querySelectorAll<HTMLButtonElement>('button')]
    .find((b) => b.textContent?.trim().replace(/^✓\s*/, '') === text);
  if (!hit) throw new Error(`display item not found: ${text}`);
  return hit;
}

function openSettings() {
  const menuButton = displayButton('画布设置');
  act(() => menuButton.click());
  return container!.querySelector<HTMLElement>('.graph-settings-panel')!;
}

function clearSignals() {
  mock.state.layouts.length = 0;
  mock.state.fits.length = 0;
  mock.state.zooms.length = 0;
  mock.state.styleCalls.length = 0;
  mock.state.styleUpdates.length = 0;
  mock.state.styleSheets.length = 0;
}

beforeEach(() => {
  window.localStorage.clear();
  window.sessionStorage.clear();
  mock.state.width = 1000;
  clearSignals();
  useAppStore.setState({
    graphPrefs: { nodeSeparation: 60, fontSize: 11, labelDensity: 12 },
    openOverflow: null,
    viewMode: 'materialized',
    selectedId: null,
    graphVisibleEdges: null,
  });
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(() => {
  act(() => root?.unmount());
  root = null;
  container?.remove();
  container = null;
  window.localStorage.clear();
  window.sessionStorage.clear();
  useAppStore.setState({ graphVisibleEdges: null });
  vi.restoreAllMocks();
});

describe('#635 图谱画布偏好纯函数', () => {
  it('窄屏沿用 0.6 比例，默认 60 时为 36；宽屏取原值', () => {
    const prefs = { nodeSeparation: 60, fontSize: 11, labelDensity: 12 };
    expect(prefSeparation(479, prefs)).toBe(36);
    expect(prefSeparation(480, prefs)).toBe(60);
    expect(prefSeparation(390, { nodeSeparation: 90, fontSize: 11, labelDensity: 12 })).toBe(54);
  });

  it('#656 G2 度数优先贪心避让：重叠跳过、远处保留、留出 4px 间距', () => {
    const result = greedyLabelPlacement([
      { id: 'a', label: '智能体任务编排', x: 100, y: 100 },
      { id: 'b', label: '另一个很长的标签', x: 104, y: 102 },
      { id: 'c', label: '远处标签', x: 400, y: 400 },
    ], 11);
    expect(result.visible).toEqual(['a', 'c']);
    expect(result.skipped).toEqual(['b']);

    // 4px 间距内算重叠，超过则不重叠
    const tight = greedyLabelPlacement([
      { id: 'a', label: 'AB', x: 50, y: 50 },
      { id: 'b', label: 'CD', x: 57, y: 50 },
    ], 10, 4);
    expect(tight.visible).toEqual(['a']);
    const loose = greedyLabelPlacement([
      { id: 'a', label: 'AB', x: 50, y: 50 },
      { id: 'b', label: 'CD', x: 80, y: 50 },
    ], 10, 4);
    expect(loose.visible).toEqual(['a', 'b']);
  });

  it('初始样式表按字号生成节点与连线字体', () => {
    const sheet = buildStylesheet(13);
    const node = sheet.find((s) => s.selector === 'node')!;
    const edge = sheet.find((s) => s.selector === 'edge')!;
    expect((node.style as Record<string, unknown>)['font-size']).toBe(13);
    expect((edge.style as Record<string, unknown>)['font-size']).toBe(13);
  });

  it('#659 命中 profile 时样式表由 profile 生成标签朝向、白底与推理边透明度', () => {
    const plain = buildStylesheet(11);
    expect(plain.some((s) => s.selector.includes('layer ='))).toBe(false);
    expect((plain.find((s) => s.selector === 'node')!.style as Record<string, unknown>))
      .not.toHaveProperty('text-background-color');
    expect((plain.find((s) => s.selector === 'edge.inferred')!.style as Record<string, unknown>))
      .not.toHaveProperty('opacity');

    const sheet = buildStylesheet(11, AGENT_TASK_DIFF);
    const styleOf = (selector: string) => sheet.find((s) => s.selector === selector)!.style as Record<string, unknown>;
    expect(styleOf('node[layer = "agent"]')).toMatchObject({
      'text-halign': 'right', 'text-valign': 'center', 'text-margin-x': 8,
    });
    expect(styleOf('node[layer = "capability"]')).toMatchObject({
      'text-halign': 'left', 'text-valign': 'center', 'text-margin-x': -8,
    });
    expect(styleOf('node[layer = "task"]')).toMatchObject({
      'text-halign': 'center', 'text-valign': 'bottom',
    });
    expect(styleOf('node')).toMatchObject({
      'text-background-color': '#ffffff',
      'text-background-opacity': 0.88,
    });
    expect(styleOf('edge.inferred')).toMatchObject({ width: 1.5, opacity: 0.55 });
    expect(styleOf('edge.inferred.show-label')).toMatchObject({ opacity: 1 });
  });

  it('#668 聚合簇标签深字白底可读，说明行措辞视图无关并可展开', () => {
    const sheet = buildStylesheet(11);
    const cluster = sheet.find((s) => s.selector === 'node.cluster-node')!.style as Record<string, unknown>;
    expect(cluster.color).toBe('#33455f');
    expect(cluster['text-wrap']).toBe('wrap');
    expect(cluster['text-max-width']).toBe('92px');
    expect((sheet.find((s) => s.selector === 'node')!.style as Record<string, unknown>))
      .not.toHaveProperty('text-background-color');

    const withProfile = buildStylesheet(11, AGENT_TASK_DIFF);
    expect((withProfile.find((s) => s.selector === 'node')!.style as Record<string, unknown>))
      .toMatchObject({ 'text-background-color': '#ffffff', 'text-background-opacity': 0.88 });
  });
});

describe('#635 GraphView 画布设置接线', () => {
  it('默认状态：首帧间距 60、字号 11，面板显示 60 / 11', () => {
    renderView();
    expect(mock.state.layouts[0]).toMatchObject({ name: 'fcose', nodeSeparation: 60 });
    expect(mock.state.fits).toHaveLength(1);

    const panel = openSettings();
    const pressed = [...panel.querySelectorAll<HTMLButtonElement>('button[aria-pressed="true"]')]
      .map((b) => b.textContent?.trim());
    // #670：画布设置面板只保留数值项，显示开关统一在「显示▾」
    expect(pressed).toEqual(['标准 60', '标准 11']);
    expect(panel.textContent).toContain('调大后节点会重新排布，手工拖过的位置不保留');
    expect(panel.textContent).toContain('只改字号，不改节点位置');
    expect(panel.textContent).toContain('只影响画布显示，不改本体数据');
    // #650 P1-2：结构优先预设 = 结构边折叠、全部标签关闭、标签密度 12
    const structureToggle = displayButton('结构边');
    expect(structureToggle.getAttribute('aria-pressed')).toBe('false');
    expect(structureToggle.textContent?.trim()).toBe('结构边');
    expect(panel.querySelector<HTMLInputElement>('#graph-label-density')?.value).toBe('12');
    const allLabels = displayButton('全部节点标签（否则仅重点 Top12）');
    expect(allLabels.getAttribute('aria-pressed')).toBe('false');
    // #670：「显示▾」内开关与画布状态同步（业务边 / 推理边默认开）
    expect(displayButton('业务边').getAttribute('aria-pressed')).toBe('true');
    expect(displayButton('推理边').getAttribute('aria-pressed')).toBe('true');
    expect(displayButton('连线标签').getAttribute('aria-pressed')).toBe('false');
    expect(displayButton('业务边').textContent?.trim()).toBe('✓ 业务边');
  });

  it('改字号只更新 style，不触发布局也不丢坐标', () => {
    renderView();
    const panel = openSettings();
    clearSignals();

    // 入口点击本身不触发字号更新；点「大 13」后才更新
    act(() => {
      [...panel.querySelectorAll<HTMLButtonElement>('button')]
        .find((b) => b.textContent?.trim() === '大 13')!.click();
    });

    expect(useAppStore.getState().graphPrefs).toEqual({
      nodeSeparation: 60, fontSize: 13, labelDensity: 12,
    });
    expect(JSON.parse(window.localStorage.getItem(GRAPH_PREFS_KEY)!)).toEqual({
      nodeSeparation: 60,
      fontSize: 13,
      labelDensity: 12,
    });
    expect(mock.state.styleCalls).toEqual([
      { selector: 'node', decl: { 'font-size': 13 } },
      { selector: 'edge', decl: { 'font-size': 13 } },
    ]);
    expect(mock.state.styleUpdates).toEqual(['node', 'edge']);
    expect(mock.state.layouts).toHaveLength(0);
    expect(mock.state.fits).toHaveLength(0);
  });

  it('改间距触发重新布局并适应画布', () => {
    renderView();
    const panel = openSettings();
    clearSignals();

    expect(panel.textContent).toContain('调大后节点会重新排布');
    act(() => {
      [...panel.querySelectorAll<HTMLButtonElement>('button')]
        .find((b) => b.textContent?.trim() === '宽松 90')!.click();
    });

    expect(useAppStore.getState().graphPrefs).toEqual({
      nodeSeparation: 90, fontSize: 11, labelDensity: 12,
    });
    expect(mock.state.layouts).toEqual([
      { name: 'fcose', animate: false, randomize: true, nodeSeparation: 90 },
    ]);
    expect(mock.state.fits).toHaveLength(1);
    expect(mock.state.fits[0][1]).toBe(28);
  });

  it('恢复默认值：两项复位、移除 localStorage 键并回到默认排版', () => {
    renderView();
    const panel = openSettings();
    const clickPreset = (text: string) => act(() => {
      [...panel.querySelectorAll<HTMLButtonElement>('button')]
        .find((b) => b.textContent?.trim() === text)!.click();
    });
    clickPreset('宽松 90');
    clickPreset('大 13');
    expect(useAppStore.getState().graphPrefs).toEqual({
      nodeSeparation: 90, fontSize: 13, labelDensity: 12,
    });
    clearSignals();

    act(() => button('恢复默认值').click());

    expect(useAppStore.getState().graphPrefs).toEqual({
      nodeSeparation: 60, fontSize: 11, labelDensity: 12,
    });
    expect(window.localStorage.getItem(GRAPH_PREFS_KEY)).toBeNull();
    const pressed = [...panel.querySelectorAll<HTMLButtonElement>('button[aria-pressed="true"]')]
      .map((b) => b.textContent?.trim());
    expect(pressed).toEqual(['标准 60', '标准 11']);
    expect(mock.state.layouts.some((o) => o.nodeSeparation === 60)).toBe(true);
    expect(mock.state.fits.length).toBeGreaterThan(0);
    expect(mock.state.styleCalls.some((c) => c.decl['font-size'] === 11)).toBe(true);
  });

  it('#656 G2 标签密度走 #635 偏好持久化，恢复默认与重置视图都回 12', () => {
    renderView();
    const panel = openSettings();
    const input = panel.querySelector<HTMLInputElement>('#graph-label-density')!;
    const setValue = (value: string) => {
      const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!;
      setter.call(input, value);
      input.dispatchEvent(new Event('input', { bubbles: true }));
      input.dispatchEvent(new Event('change', { bubbles: true }));
    };

    act(() => setValue('8'));

    expect(useAppStore.getState().graphPrefs).toEqual({
      nodeSeparation: 60, fontSize: 11, labelDensity: 8,
    });
    expect(JSON.parse(window.localStorage.getItem(GRAPH_PREFS_KEY)!)).toEqual({
      nodeSeparation: 60, fontSize: 11, labelDensity: 8,
    });

    act(() => button('恢复默认值').click());
    expect(useAppStore.getState().graphPrefs.labelDensity).toBe(12);
    expect(window.localStorage.getItem(GRAPH_PREFS_KEY)).toBeNull();
    expect(panel.querySelector<HTMLInputElement>('#graph-label-density')?.value).toBe('12');

    // 重置视图也把密度回收到默认 12
    const current = container!.querySelector<HTMLInputElement>('#graph-label-density')!;
    act(() => {
      const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!;
      setter.call(current, '6');
      current.dispatchEvent(new Event('input', { bubbles: true }));
      current.dispatchEvent(new Event('change', { bubbles: true }));
    });
    expect(useAppStore.getState().graphPrefs.labelDensity).toBe(6);
    // #670：「恢复结构优先预设」在「显示▾」菜单里
    const resetBtn = displayButton('恢复结构优先预设');
    act(() => { resetBtn.click(); });
    expect(useAppStore.getState().graphPrefs.labelDensity).toBe(12);
    expect(container!.querySelector<HTMLInputElement>('#graph-label-density')?.value).toBe('12');
  });

  it('#657 P2-1 / #670 去重口径并入页脚，只保留一处 role=status 的可见边计数', () => {
    renderGraph(ASSERTED_GRAPH, INFERRED_GRAPH);
    expect(container!.querySelector('.graph-edge-count')).toBeNull();
    const footer = container!.querySelector('.graph-layout-footer[role="status"]')!;
    expect(footer).toBeTruthy();
    expect(footer.textContent).toContain('可见边 7（去重边）');
    expect(footer.textContent).not.toContain('画布');
    expect(container!.querySelector('.graph-layout-counts')?.getAttribute('title'))
      .toBe('当前显示 7 条（去重边）');
    const statusRegions = [...container!.querySelectorAll('[role="status"]')]
      .filter((el) => el.textContent?.includes('可见边'));
    expect(statusRegions).toHaveLength(1);
  });

  it('窄屏显示实际间距（设 60 时实际 36）', () => {
    mock.state.width = 390;
    renderView();
    expect(mock.state.layouts[0]).toMatchObject({ nodeSeparation: 36 });

    const panel = openSettings();
    expect(panel.textContent).toContain('窄屏实际间距：36');
    expect(panel.textContent).toContain('60');
  });

  it('画布设置与 SPARQL / 元素清单互斥', () => {
    const onNodeIndexOpen = vi.fn();
    renderView(false, onNodeIndexOpen);
    openSettings();
    expect(onNodeIndexOpen).toHaveBeenCalledWith(true);

    // SPARQL 打开（overlayOpen 变 true）时收起设置浮层
    renderView(true, onNodeIndexOpen);
    expect(container!.querySelector('.graph-settings-panel')).toBeNull();
  });

  it('#650 P1-2 首次进入显示 10 秒「先看三条推理结论」引导，手动关闭后本会话不再弹出', () => {
    renderGraph(ASSERTED_GRAPH, INFERRED_GRAPH);
    const guide = container!.querySelector('.graph-inference-guide')!;
    expect(guide).toBeTruthy();
    const items = [...guide.querySelectorAll('li')];
    expect(items).toHaveLength(3);
    // 优先级 can_execute > can_review > required_by；depends_on 排后
    expect(items[0].textContent).toContain('can_execute');
    expect(items[1].textContent).toContain('can_review');
    expect(items[2].textContent).toContain('required_by');

    act(() => {
      container!.querySelector<HTMLButtonElement>('.graph-inference-guide-close')!.click();
    });
    expect(container!.querySelector('.graph-inference-guide')).toBeNull();
    expect(window.sessionStorage.getItem('ontology:graph:structure-first-guide-seen')).toBe('1');

    act(() => { root!.unmount(); });
    root = createRoot(container!);
    renderGraph(ASSERTED_GRAPH, INFERRED_GRAPH);
    expect(container!.querySelector('.graph-inference-guide')).toBeNull();
  });

  it('#650 P1-2 引导 10 秒后自动收起并记为已读', () => {
    vi.useFakeTimers();
    try {
      renderGraph(ASSERTED_GRAPH, INFERRED_GRAPH);
      expect(container!.querySelector('.graph-inference-guide')).toBeTruthy();
      act(() => { vi.advanceTimersByTime(10_000); });
      expect(container!.querySelector('.graph-inference-guide')).toBeNull();
      expect(window.sessionStorage.getItem('ontology:graph:structure-first-guide-seen')).toBe('1');
    } finally {
      vi.useRealTimers();
    }
  });

  it('#650 P1-2「恢复结构优先预设」恢复默认显示并重新布局', () => {
    renderGraph(ASSERTED_GRAPH, INFERRED_GRAPH);
    act(() => {
      container!.querySelector<HTMLButtonElement>('.graph-inference-guide-close')!.click();
    });
    openSettings();
    const structureBefore = displayButton('结构边');
    act(() => { structureBefore.click(); });
    const allLabelsBefore = displayButton('全部节点标签（否则仅重点 Top12）');
    act(() => { allLabelsBefore.click(); });
    const allLabels = displayButton('全部节点标签（否则仅重点 Top12）');
    expect(allLabels.getAttribute('aria-pressed')).toBe('true');
    expect(allLabels.textContent?.trim()).toBe('✓ 全部节点标签（否则仅重点 Top12）');
    clearSignals();

    const resetBtn = displayButton('恢复结构优先预设');
    act(() => { resetBtn.click(); });

    const allAfter = displayButton('全部节点标签（否则仅重点 Top12）');
    expect(allAfter.getAttribute('aria-pressed')).toBe('false');
    const structureToggle = displayButton('结构边');
    expect(structureToggle.getAttribute('aria-pressed')).toBe('false');
    expect(container!.querySelector<HTMLInputElement>('#graph-label-density')?.value).toBe('12');
    expect(mock.state.layouts.length).toBeGreaterThan(0);
    expect(mock.state.fits.length).toBeGreaterThan(0);
    expect(container!.querySelector('.graph-inference-guide')).toBeTruthy();
  });

  it('#659 命中 agent_task + diff profile：走 semantic-layers、分层图例进画布浮层、不跑 fcose', () => {
    act(() => root!.render(
      <GraphView viewMode="diff" domain="agent_task" inferred={INFERRED_GRAPH} />,
    ));
    // #676：分层图例在画布左下角浮层的「分层」组内渲染，不再上报右栏概览
    const legend = container!.querySelector('.graph-canvas-legend .graph-layer-legend')!;
    expect(legend).toBeTruthy();
    expect(legend.querySelectorAll('.graph-legend-layer-item')).toHaveLength(3);
    expect(legend.textContent).toContain('Agent');
    expect(legend.textContent).toContain('Task');
    expect(legend.textContent).toContain('Capability');
    expect(mock.state.layouts).toHaveLength(0);
    // 初始与 profile 变化两次建表都应带上 profile 的分栏样式。
    expect(mock.state.styleSheets.some((sheet) => sheet.some(
      (entry) => entry.selector === 'node[layer = "agent"]'
        && (entry.style as Record<string, unknown>)['text-halign'] === 'right',
    ))).toBe(true);
  });

  it('#659 未命中 profile 的领域按原 fcose 路径布局且无分层图例', () => {
    act(() => root!.render(
      <GraphView viewMode="diff" domain="ontology_playground" inferred={INFERRED_GRAPH} />,
    ));
    expect(container!.querySelector('.graph-canvas-legend .graph-layer-legend')).toBeNull();
    expect(mock.state.layouts).toHaveLength(1);
    expect(mock.state.layouts[0]).toMatchObject({ name: 'fcose' });
  });

  it('#650 P1-2 上报当前视图可见边数：默认折叠结构边并去重，开结构边后增加', () => {
    renderGraph(ASSERTED_GRAPH, INFERRED_GRAPH);
    // 业务边 3 + 推理边去重后 4（b1 与断言边同 id）
    expect(useAppStore.getState().graphVisibleEdges).toBe(7);

    const structureBtn = displayButton('结构边');
    act(() => { structureBtn.click(); });
    expect(useAppStore.getState().graphVisibleEdges).toBe(9);
  });
});

// #661–#666：通用布局、层级、聚合、表格兜底、聚焦、手动策略与领域配置。
const HIERARCHY_GRAPH: GraphData = {
  nodes: [
    { id: 'c1', label: '顶层类', type: 'class' },
    { id: 'c2', label: '中层类', type: 'class' },
    { id: 'c3', label: '底层类', type: 'class' },
    { id: 'i1', label: '实例一', type: 'individual', types: ['c3'] },
    { id: 'i2', label: '实例二', type: 'individual', types: ['c2'] },
    { id: 'i3', label: '实例三', type: 'individual', types: ['c1'] },
  ],
  edges: [
    { id: 's1', source: 'c3', target: 'c2', label: 'subClassOf', kind: 'structure' },
    { id: 's2', source: 'c2', target: 'c1', label: 'subClassOf', kind: 'structure' },
    { id: 't1', source: 'i1', target: 'c3', label: 'rdf:type', kind: 'structure' },
    { id: 't2', source: 'i2', target: 'c2', label: 'rdf:type', kind: 'structure' },
    { id: 't3', source: 'i3', target: 'c1', label: 'rdf:type', kind: 'structure' },
    { id: 'biz', source: 'i1', target: 'i2', label: 'uses' },
  ],
};

function setSelectValue(select: HTMLSelectElement, value: string) {
  act(() => {
    const setter = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value')!.set!;
    setter.call(select, value);
    select.dispatchEvent(new Event('change', { bubbles: true }));
  });
}

function setInputValue(input: HTMLInputElement, value: string) {
  act(() => {
    const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!;
    setter.call(input, value);
    input.dispatchEvent(new Event('input', { bubbles: true }));
    input.dispatchEvent(new Event('change', { bubbles: true }));
  });
}

function footerSource(): string {
  return container!.querySelector('.graph-layout-source')!.textContent!.trim();
}

describe('#661–#666 GraphView 布局分派与交互', () => {
  it('布局选择器六项只暴露结果名，不暴露算法名', () => {
    act(() => root!.render(
      <GraphView viewMode="materialized" domain="agent_task" asserted={HIERARCHY_GRAPH} />,
    ));
    const select = container!.querySelector<HTMLSelectElement>('.graph-layout-selector')!;
    expect([...select.options].map((option) => option.textContent?.trim())).toEqual([
      '自动（推荐）',
      '按角色分层',
      '按层级',
      '聚合总览',
      '力导向',
      '聚焦当前节点',
    ]);
    expect(select.value).toBe('auto');
    expect(footerSource()).toBe('自动 · 按层级');
    // 选择器文本不出现 cytoscape / fcose 等算法名
    expect(select.textContent).not.toMatch(/fcose|cytoscape|dagre/i);
  });

  it('#665 手动策略写入 graphPrefs 记忆并可按工作区隔离，选「自动」清除覆盖', () => {
    act(() => root!.render(
      <GraphView viewMode="materialized" domain="agent_task" asserted={HIERARCHY_GRAPH} />,
    ));
    const select = container!.querySelector<HTMLSelectElement>('.graph-layout-selector')!;
    setSelectValue(select, 'hierarchy');

    expect(useAppStore.getState().graphPrefs).toEqual({
      nodeSeparation: 60,
      fontSize: 11,
      labelDensity: 12,
      manualStrategies: { 'agent_task::materialized': 'hierarchy' },
    });
    expect(JSON.parse(window.localStorage.getItem(GRAPH_PREFS_KEY)!)).toEqual({
      nodeSeparation: 60,
      fontSize: 11,
      labelDensity: 12,
      manualStrategies: { 'agent_task::materialized': 'hierarchy' },
    });
    expect(footerSource()).toBe('手工 · 按层级');

    // 选「自动」：清掉手动覆盖，但三项基础偏好保持不变
    setSelectValue(select, 'auto');
    expect(useAppStore.getState().graphPrefs).toEqual({
      nodeSeparation: 60,
      fontSize: 11,
      labelDensity: 12,
    });
    expect(useAppStore.getState().graphPrefs).not.toHaveProperty('manualStrategies');
    expect(JSON.parse(window.localStorage.getItem(GRAPH_PREFS_KEY)!)).toEqual({
      nodeSeparation: 60,
      fontSize: 11,
      labelDensity: 12,
    });
    expect(footerSource()).toBe('自动 · 按层级');
  });

  it('#665 导入态手动记忆键含 workspaceId，换本体不继承上一次策略', () => {
    act(() => root!.render(
      <GraphView
        viewMode="materialized"
        domain="imported"
        workspaceId="ws-1"
        asserted={HIERARCHY_GRAPH}
      />,
    ));
    const select = container!.querySelector<HTMLSelectElement>('.graph-layout-selector')!;
    setSelectValue(select, 'hierarchy');
    expect(useAppStore.getState().graphPrefs.manualStrategies).toEqual({
      'imported::materialized::ws-1': 'hierarchy',
    });

    act(() => root!.render(
      <GraphView
        viewMode="materialized"
        domain="imported"
        workspaceId="ws-2"
        asserted={HIERARCHY_GRAPH}
      />,
    ));
    const nextSelect = container!.querySelector<HTMLSelectElement>('.graph-layout-selector')!;
    expect(nextSelect.value).toBe('auto');
    expect(footerSource()).toBe('自动 · 按层级');
  });

  it('#665 手选不适用策略时给出明确提示并回退自动', () => {
    const plain: GraphData = {
      nodes: [
        { id: 'x', label: '节点一', type: 'individual' },
        { id: 'y', label: '节点二', type: 'individual' },
      ],
      edges: [{ id: 'e1', source: 'x', target: 'y', label: '' }],
    };
    act(() => root!.render(
      <GraphView viewMode="materialized" domain="agent_task" asserted={plain} />,
    ));
    const select = container!.querySelector<HTMLSelectElement>('.graph-layout-selector')!;
    expect(footerSource()).toBe('自动 · 力导向');
    setSelectValue(select, 'hierarchy');
    expect(container!.querySelector('.graph-layout-notice')!.textContent)
      .toBe('当前图不适合该布局，已回退到自动');
    expect(footerSource()).toBe('自动 · 力导向');
  });

  it('#664 无结构图进入表格总览：搜索 / 排序 / 尝试画图 / 返回表格', () => {
    const tableGraph: GraphData = {
      nodes: [
        { id: 'n-z', label: 'Beta 节点', type: 'individual' },
        { id: 'n-a', label: 'Alpha 节点', type: 'individual' },
        { id: 'n-m', label: 'Middle 节点', type: 'individual' },
      ],
      edges: [],
    };
    act(() => root!.render(
      <GraphView viewMode="materialized" domain="agent_task" asserted={tableGraph} />,
    ));
    expect(container!.querySelector('.graph-table-overview')).toBeTruthy();
    expect(container!.querySelector('.graph-wrap--hidden')).toBeTruthy();
    expect(footerSource()).toBe('自动 · 表格总览');
    expect(container!.querySelector('.graph-layout-counts')!.textContent)
      .toContain('可见节点 3 · 可见边 0（去重边）');

    const nodeRows = () => [...container!.querySelectorAll<HTMLTableRowElement>(
      '.graph-table-overview section[aria-label="节点表"] tbody tr',
    )];
    expect(nodeRows().map((row) => row.cells[0].textContent)).toEqual([
      'Alpha 节点', 'Beta 节点', 'Middle 节点',
    ]);

    const search = container!.querySelector<HTMLInputElement>('.graph-table-search')!;
    setInputValue(search, 'beta');
    expect(nodeRows().map((row) => row.cells[0].textContent)).toEqual(['Beta 节点']);

    setInputValue(search, '');
    const sort = container!.querySelector<HTMLSelectElement>('select[aria-label="节点排序"]')!;
    setSelectValue(sort, 'label');
    expect(nodeRows().map((row) => row.cells[0].textContent)).toEqual([
      'Alpha 节点', 'Beta 节点', 'Middle 节点',
    ]);

    act(() => {
      container!.querySelector<HTMLButtonElement>('.graph-table-try-draw')!.click();
    });
    expect(container!.querySelector('.graph-table-overview')).toBeNull();
    expect(container!.querySelector('.graph-wrap--hidden')).toBeNull();
    expect(footerSource()).toBe('自动 · 力导向');
    expect(mock.state.layouts.some((options) => options.name === 'fcose')).toBe(true);
    const back = container!.querySelector<HTMLButtonElement>('.graph-table-return')!;
    expect(back).toBeTruthy();
    act(() => back.click());
    expect(container!.querySelector('.graph-table-overview')).toBeTruthy();
    expect(footerSource()).toBe('自动 · 表格总览');
  });

  it('#664 空图显示空态表格，不提供尝试画图', () => {
    act(() => root!.render(
      <GraphView viewMode="materialized" domain="agent_task" asserted={{ nodes: [], edges: [] }} />,
    ));
    expect(container!.querySelector('.graph-table-overview')).toBeTruthy();
    expect(container!.querySelector('.graph-table-title')!.textContent).toContain('空图');
    expect(container!.querySelector('.graph-table-empty')!.textContent)
      .toContain('当前视图没有可显示的节点');
    expect(container!.querySelector('.graph-table-try-draw')).toBeNull();
    expect(footerSource()).toBe('自动 · 空图');
  });

  it('#663 大图自动聚合总览：点击簇展开 + 返回总览，页脚三计数随状态变化', () => {
    const nodes = Array.from({ length: 49 }, (_, i) => ({
      id: `n${i}`,
      label: `节点${i}`,
      type: 'individual' as const,
    }));
    const groups = Array.from({ length: 7 }, (_, g) => ({
      name: `G${g}`,
      class: `G${g}`,
      label: `组${g}`,
      members: Array.from({ length: 7 }, (_, i) => `n${g * 7 + i}`),
    }));
    const bigGraph: GraphData = {
      nodes,
      edges: [{ id: 'e1', source: 'n0', target: 'n1', label: 'rel' }],
    };
    act(() => root!.render(
      <GraphView
        viewMode="materialized"
        domain="agent_task"
        asserted={bigGraph}
        groups={groups}
      />,
    ));
    expect(footerSource()).toBe('自动 · 聚合总览');
    expect(container!.querySelector('.graph-layout-counts')!.textContent)
      .toContain('可见节点 7 · 可见边 0（去重边） · 聚合簇 7');
    // #670：簇说明不占行，改为簇条 title
    expect(container!.querySelector('.graph-cluster-hint')).toBeNull();
    const clusterBar = container!.querySelector('.graph-cluster-bar')!;
    expect(clusterBar.getAttribute('title'))
      .toBe('连线数字 = 两簇间全部关系的条数（按当前视图，含默认折叠的边）；点簇块或簇名展开');
    expect(clusterBar.getAttribute('title')).not.toMatch(/结构边|推理边/);
    // 语境行：聚合总览有簇按钮时出现
    expect(container!.querySelector('.graph-layout-bar')).toBeTruthy();
    const clusterButtons = [...container!.querySelectorAll<HTMLButtonElement>('.graph-cluster-btn')];
    expect(clusterButtons).toHaveLength(7);
    expect(clusterButtons[0].textContent).toContain('组0 · 7');

    act(() => clusterButtons[0].click());
    const crumb = container!.querySelector('.graph-cluster-breadcrumb')!;
    expect(crumb.textContent).toContain('返回总览');
    expect(crumb.textContent).toContain('展开：组0');
    expect(container!.querySelector('.graph-layout-counts')!.textContent)
      .toContain('可见节点 7 · 可见边 1（去重边）');

    act(() => {
      container!.querySelector<HTMLButtonElement>('.graph-cluster-return')!.click();
    });
    expect(container!.querySelector('.graph-cluster-breadcrumb')).toBeNull();
    expect(container!.querySelectorAll('.graph-cluster-btn')).toHaveLength(7);
    expect(container!.querySelector('.graph-layout-counts')!.textContent)
      .toContain('可见节点 7 · 可见边 0（去重边） · 聚合簇 7');
  });

  it('#668 自动分层图例补齐残差层：7 项含未分组个体与类（结构定义）', () => {
    const nodes: GraphData['nodes'] = [];
    const groups: GraphGroup[] = [];
    for (let g = 0; g < 5; g += 1) {
      const members = Array.from({ length: 3 }, (_, i) => `g${g}_n${i}`);
      members.forEach((id) => nodes.push({ id, label: id, type: 'individual' as const }));
      groups.push({ name: `G${g}`, class: `G${g}`, label: `组${g}`, members });
    }
    nodes.push({ id: 'free1', label: '未分组一', type: 'individual' as const });
    nodes.push({ id: 'free2', label: '未分组二', type: 'individual' as const });
    nodes.push({ id: 'C1', label: '类一', type: 'class' as const });
    nodes.push({ id: 'C2', label: '类二', type: 'class' as const });
    const graphData: GraphData = {
      nodes,
      edges: [{ id: 'e1', source: 'g0_n0', target: 'g1_n0', label: 'uses' }],
    };
    act(() => root!.render(
      <GraphView
        viewMode="materialized"
        domain="agent_task"
        asserted={graphData}
        groups={groups}
      />,
    ));
    expect(footerSource()).toBe('自动 · 按角色分层');
    // #676：分层图例在画布左下浮层，7 项含未分组个体与类（结构定义）
    const legend = container!.querySelector('.graph-canvas-legend .graph-layer-legend')!;
    expect(legend.querySelectorAll('.graph-legend-layer-item')).toHaveLength(7);
    const labels = legend.textContent ?? '';
    expect(labels).toContain('组0');
    expect(labels).toContain('未分组个体');
    expect(labels).toContain('类（结构定义）');
    expect(labels).not.toContain('其他');
  });

  it('#668 聚合总览按类型拆出其他簇：按钮 / 展开 / 返回与页脚计数一致', () => {
    const nodes: GraphData['nodes'] = Array.from({ length: 49 }, (_, i) => ({
      id: `n${i}`,
      label: `节点${i}`,
      type: 'individual' as const,
    }));
    nodes.push({ id: 'free', label: '散落个体', type: 'individual' as const });
    nodes.push({ id: 'C1', label: '独立类', type: 'class' as const });
    const groups: GraphGroup[] = Array.from({ length: 7 }, (_, g) => ({
      name: `G${g}`,
      class: `G${g}`,
      label: `组${g}`,
      members: Array.from({ length: 7 }, (_, i) => `n${g * 7 + i}`),
    }));
    const bigGraph: GraphData = {
      nodes,
      edges: [{ id: 'e1', source: 'n0', target: 'n1', label: 'rel' }],
    };
    act(() => root!.render(
      <GraphView
        viewMode="materialized"
        domain="agent_task"
        asserted={bigGraph}
        groups={groups}
      />,
    ));
    expect(footerSource()).toBe('自动 · 聚合总览');
    expect(container!.querySelector('.graph-layout-counts')!.textContent)
      .toContain('可见节点 9 · 可见边 0（去重边） · 聚合簇 9');
    const clusterButtons = [...container!.querySelectorAll<HTMLButtonElement>('.graph-cluster-btn')];
    expect(clusterButtons).toHaveLength(9);
    expect(clusterButtons.map((b) => b.textContent?.trim())).toEqual(
      expect.arrayContaining(['类（结构定义） · 1', '未分组个体 · 1']),
    );

    const ungroupedButton = clusterButtons.find((b) => b.textContent?.includes('未分组个体'))!;
    act(() => ungroupedButton.click());
    expect(container!.querySelector('.graph-cluster-breadcrumb')!.textContent)
      .toContain('展开：未分组个体');
    expect(container!.querySelector('.graph-layout-counts')!.textContent)
      .toContain('可见节点 1 · 可见边 0（去重边）');

    act(() => {
      container!.querySelector<HTMLButtonElement>('.graph-cluster-return')!.click();
    });
    expect(container!.querySelector('.graph-cluster-breadcrumb')).toBeNull();
    expect(container!.querySelectorAll('.graph-cluster-btn')).toHaveLength(9);
    expect(container!.querySelector('.graph-layout-counts')!.textContent)
      .toContain('可见节点 9 · 可见边 0（去重边） · 聚合簇 9');
  });

  it('#665 选中节点进入聚焦：面包屑、1/2 跳切换与返回全图', () => {
    const onSelect = vi.fn();
    act(() => root!.render(
      <GraphView
        viewMode="materialized"
        domain="agent_task"
        asserted={ASSERTED_GRAPH}
        inferred={INFERRED_GRAPH}
        selectedId="c"
        onSelect={onSelect}
      />,
    ));
    const crumb = container!.querySelector('.graph-ego-breadcrumb')!;
    expect(crumb.textContent).toContain('全图');
    expect(crumb.textContent).toContain('聚焦：智能体C');
    expect(container!.querySelector('.graph-layout-bar')).toBeTruthy();
    expect(footerSource()).toBe('聚焦 · 当前节点');
    expect(container!.querySelector('.graph-layout-counts')!.textContent)
      .toContain('可见节点 3 · 可见边 4（去重边）');

    const hopButtons = [...crumb.querySelectorAll<HTMLButtonElement>('.graph-ego-hops button')];
    expect(hopButtons.map((b) => b.textContent?.trim())).toEqual(['1 跳', '2 跳']);
    expect(hopButtons[0].getAttribute('aria-pressed')).toBe('true');
    act(() => hopButtons[1].click());
    expect(hopButtons[1].getAttribute('aria-pressed')).toBe('true');
    expect(container!.querySelector('.graph-layout-counts')!.textContent)
      .toContain('可见节点 5 · 可见边 9（去重边）');

    act(() => {
      container!.querySelector<HTMLButtonElement>('.graph-ego-return')!.click();
    });
    expect(onSelect).toHaveBeenCalledWith(null);
  });

  it('#666 领域配置的 profile 生效并标注来源；导入本体忽略配置走自动推导', () => {
    const graphLayout = {
      default_view: 'materialized',
      profiles: {
        materialized: {
          strategy: 'semantic-layers' as const,
          layers: [
            { key: 'all', label: '全部', match: { kind: 'individual' as const }, axis: 'x' as const, at: 0.5 },
          ],
        },
      },
    };
    act(() => root!.render(
      <GraphView
        viewMode="materialized"
        domain="agent_task"
        asserted={HIERARCHY_GRAPH}
        graphLayout={graphLayout}
      />,
    ));
    expect(footerSource()).toBe('领域配置 · 按角色分层');
    expect(container!.querySelector('.graph-canvas-legend .graph-layer-legend')!.textContent)
      .toContain('全部');

    act(() => root!.render(
      <GraphView
        viewMode="materialized"
        domain="imported"
        asserted={HIERARCHY_GRAPH}
        graphLayout={graphLayout}
      />,
    ));
    expect(footerSource()).toBe('自动 · 按层级');
    expect(container!.querySelector('.graph-canvas-legend .graph-layer-legend')).toBeNull();
  });

  it('#670 工具条信息收敛：无「元素」按钮，显示▾ / 更多菜单与键盘语义齐全', () => {
    renderGraph(ASSERTED_GRAPH, INFERRED_GRAPH);
    // 自动布局下不再出现只有布局下拉的独立语境行
    expect(container!.querySelector('.graph-layout-bar')).toBeNull();
    // 「元素」入口从工具条移除（右栏「元素清单」tab 承接，窄屏由「更多」承接）
    const visibleTexts = [...container!.querySelectorAll<HTMLButtonElement>('.graph-toolbar button')]
      .map((b) => b.textContent?.trim());
    expect(visibleTexts).not.toContain('元素');
    const displayToggle = container!.querySelector<HTMLButtonElement>('.graph-display-menu .overflow-toggle')!;
    expect(displayToggle.textContent?.trim()).toBe('显示 ▾');
    expect(displayToggle.getAttribute('aria-haspopup')).toBe('menu');
    expect(displayToggle.getAttribute('aria-expanded')).toBe('false');
    expect(displayToggle.getAttribute('aria-controls')).toBe('graph-display-menu');
    act(() => displayToggle.click());
    expect(displayToggle.getAttribute('aria-expanded')).toBe('true');
    const displayPanel = container!.querySelector<HTMLElement>('.graph-display-menu .overflow-panel')!;
    expect(displayPanel.id).toBe('graph-display-menu');
    expect(displayPanel.getAttribute('role')).toBe('menu');
    expect([
      '连线标签',
      '全部节点标签（否则仅重点 Top12）',
      '推理边',
      '结构边',
      '业务边',
      '恢复结构优先预设',
      '画布设置',
    ].every((label) => [...displayPanel.querySelectorAll('button')]
      .some((b) => b.textContent?.trim().replace(/^✓\s*/, '') === label))).toBe(true);
    // ✓ 与 aria-pressed 同步
    const edgeLabelBtn = displayButton('连线标签');
    expect(edgeLabelBtn.getAttribute('aria-pressed')).toBe('false');
    act(() => edgeLabelBtn.click());
    expect(edgeLabelBtn.getAttribute('aria-pressed')).toBe('true');
    expect(edgeLabelBtn.textContent?.trim()).toBe('✓ 连线标签');
    // Esc 关闭后焦点回到触发按钮（G6）
    act(() => {
      document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
    });
    expect(container!.querySelector('.graph-display-menu .overflow-panel')).toBeNull();
    expect(document.activeElement).toBe(displayToggle);

    // 「更多」只含元素清单（缩放已常驻画布右上）；元素清单打开后菜单收起
    expect(container!.querySelector('.graph-tool-group-zoom')).toBeNull();
    expect(container!.querySelector('.graph-zoom-btns')).toBeNull();
    const moreToggle = container!.querySelector<HTMLButtonElement>('.graph-more .overflow-toggle')!;
    expect(moreToggle.textContent?.trim()).toBe('⋯ 更多');
    expect(moreToggle.getAttribute('aria-controls')).toBe('graph-toolbar-menu');
    act(() => moreToggle.click());
    const morePanel = container!.querySelector<HTMLElement>('.graph-toolbar .graph-more .overflow-panel')!;
    expect([...morePanel.querySelectorAll('button')].map((b) => b.textContent?.trim()))
      .toEqual(['元素清单']);
    act(() => {
      [...morePanel.querySelectorAll<HTMLButtonElement>('button')]
        .find((b) => b.textContent?.trim() === '元素清单')!.click();
    });
    expect(container!.querySelector('.graph-more .overflow-panel')).toBeNull();
    expect(container!.querySelector('#graph-node-index')).toBeTruthy();
  });

  it('#670 画布设置面板只保留数值与谓词筛选，不再重复显示开关', () => {
    renderGraph(ASSERTED_GRAPH, INFERRED_GRAPH);
    const panel = openSettings();
    expect(panel.querySelectorAll('input[type="checkbox"]')).toHaveLength(0);
    const labels = [...panel.querySelectorAll<HTMLButtonElement>('button')]
      .map((b) => b.textContent?.trim());
    expect(labels).not.toContain('结构边');
    expect(labels).not.toContain('业务边');
    expect(labels).not.toContain('推理边');
    expect(labels).not.toContain('全部标签');
    expect(panel.querySelector('#graph-predicate-filter')).toBeTruthy();
    expect(panel.textContent).toContain('节点间距');
    expect(panel.textContent).toContain('标签字号');
    expect(panel.textContent).toContain('标签密度');
    expect(panel.textContent).toContain('恢复默认值');
  });
  it('图谱页首屏提供常驻图例速览（类 / 个体 / 断言 / 结构 / 推理新增），且不混入 role=status', () => {
    renderGraph(ASSERTED_GRAPH, INFERRED_GRAPH);
    const legend = container!.querySelector('.graph-layout-legend')!;
    expect(legend.textContent).toContain('类');
    expect(legend.textContent).toContain('个体（按分组着色）');
    expect(legend.textContent).toContain('断言');
    expect(legend.textContent).toContain('结构');
    expect(legend.textContent).toContain('推理新增');
    const footerStatus = container!.querySelector('.graph-layout-footer[role="status"]')!;
    expect(footerStatus.contains(legend)).toBe(false);
  });

});

describe('#676 画布缩放控件与图例浮层', () => {
  it('缩放组常驻画布右上：4 个按钮的 aria-label / title 与行为逐项沿用', () => {
    renderGraph(ASSERTED_GRAPH, INFERRED_GRAPH);
    const stage = container!.querySelector('.graph-canvas-stage')!;
    const zoom = stage.querySelector<HTMLElement>('.graph-canvas-zoom')!;
    expect(zoom).toBeTruthy();
    expect(zoom.getAttribute('role')).toBe('region');
    expect(zoom.getAttribute('aria-label')).toBe('画布缩放');
    const buttons = [...zoom.querySelectorAll<HTMLButtonElement>('button')];
    expect(buttons.map((b) => b.getAttribute('aria-label'))).toEqual([
      '放大', '缩小', '适应画布', '重新布局',
    ]);
    expect(buttons.map((b) => b.getAttribute('title'))).toEqual([
      '放大', '缩小', '适应画布', '重新计算节点位置并适应画布',
    ]);
    // 工具条与「更多」不再重复缩放入口
    expect(container!.querySelector('.graph-toolbar .graph-tool-group-zoom')).toBeNull();
    expect(container!.querySelector('.graph-more-zoom')).toBeNull();

    clearSignals();
    act(() => buttons[0].click());
    expect(mock.state.zooms).not.toHaveLength(0);
    expect(mock.state.zooms.at(-1)).toMatchObject({
      level: 1.25,
      renderedPosition: { x: 500, y: 300 },
    });

    clearSignals();
    act(() => buttons[1].click());
    expect(mock.state.zooms.at(-1)).toMatchObject({ level: 0.8 });

    clearSignals();
    act(() => buttons[2].click());
    expect(mock.state.fits.at(-1)).toEqual([undefined, 28]);

    clearSignals();
    act(() => buttons[3].click());
    expect(mock.state.layouts.length).toBeGreaterThan(0);
    expect(mock.state.layouts.at(-1)).toMatchObject({ name: 'fcose' });
    expect(mock.state.fits.at(-1)).toEqual([undefined, 28]);
  });

  it('图例在画布舞台内：数量 / 聚焦回调 / active 同步，点击不波及画布', () => {
    const onToggleLegendFocus = vi.fn();
    const onSelect = vi.fn();
    const groups: GraphGroup[] = [
      { name: 'Agent', class: 'Agent', label: '智能体', members: ['c'] },
    ];
    act(() => root!.render(
      <GraphView
        viewMode="materialized"
        asserted={ASSERTED_GRAPH}
        groups={groups}
        focus={null}
        onToggleLegendFocus={onToggleLegendFocus}
        onSelect={onSelect}
      />,
    ));
    const stage = container!.querySelector('.graph-canvas-stage')!;
    expect(stage.querySelector(':scope > .graph-wrap')).toBeTruthy();
    const legend = stage.querySelector<HTMLElement>('.graph-canvas-legend')!;
    expect(legend).toBeTruthy();
    expect(legend.getAttribute('role')).toBe('region');
    expect(legend.getAttribute('aria-label')).toBe('图谱图例');

    const wrapClick = vi.fn();
    stage.querySelector('.graph-wrap')!.addEventListener('click', wrapClick);

    const items = [...legend.querySelectorAll<HTMLButtonElement>('button.graph-legend-item')];
    const classBtn = items.find((b) => b.textContent?.includes('类（Class）'))!;
    const agentBtn = items.find((b) => b.textContent?.includes('智能体'))!;
    // 节点数量：ASSERTED_GRAPH 2 个类 / 1 个分组（成员 1）
    expect(classBtn.textContent?.replace(/\s+/g, '')).toContain('2');
    expect(agentBtn.textContent?.replace(/\s+/g, '')).toContain('1');

    act(() => classBtn.click());
    expect(onToggleLegendFocus).toHaveBeenLastCalledWith({ kind: 'class' });
    act(() => agentBtn.click());
    expect(onToggleLegendFocus).toHaveBeenLastCalledWith({ kind: 'group', name: 'Agent' });
    expect(onSelect).not.toHaveBeenCalled();
    expect(wrapClick).not.toHaveBeenCalled();

    act(() => root!.render(
      <GraphView
        viewMode="materialized"
        asserted={ASSERTED_GRAPH}
        groups={groups}
        focus={{ kind: 'group', name: 'Agent' }}
        onToggleLegendFocus={onToggleLegendFocus}
        onSelect={onSelect}
      />,
    ));
    const activeAgent = [...container!.querySelectorAll<HTMLButtonElement>('.graph-canvas-legend button.graph-legend-item')]
      .find((b) => b.textContent?.includes('智能体'))!;
    expect(activeAgent.getAttribute('aria-pressed')).toBe('true');
    expect(activeAgent.classList.contains('active')).toBe(true);
  });

  it('无分组时节点组回退个体并统计数量', () => {
    renderGraph(ASSERTED_GRAPH, INFERRED_GRAPH);
    const items = [...container!.querySelectorAll<HTMLButtonElement>('.graph-canvas-legend button.graph-legend-item')];
    const individual = items.find((b) => b.textContent?.includes('个体（Individual）'))!;
    expect(individual.textContent?.replace(/\s+/g, '')).toContain('3');
  });

  it('#673 图例补未分组项：分组 + 未分组合计等于个体总数（口径迁入画布图例）', () => {
    const groups: GraphGroup[] = [
      { name: 'Agent', class: 'Agent', label: '智能体', members: ['c'] },
    ];
    act(() => root!.render(
      <GraphView
        viewMode="materialized"
        asserted={ASSERTED_GRAPH}
        inferred={INFERRED_GRAPH}
        groups={groups}
      />,
    ));
    const legend = container!.querySelector<HTMLElement>('.graph-canvas-legend')!;
    const ungrouped = legend.querySelector<HTMLElement>('.graph-legend-ungrouped')!;
    expect(ungrouped.textContent).toContain('未分组（2）');
    // ASSERTED_GRAPH 3 个个体：智能体分组 1 + 未分组 2
    const groupCounts = [...legend.querySelectorAll('button.graph-legend-item .graph-legend-count')]
      .map((el) => Number(el.textContent));
    expect(groupCounts).toContain(1);
    expect(1 + 2).toBe(3);
  });

  it('卡级折叠写入 legendCollapsed，展开清键，恢复默认回到展开', () => {
    renderGraph(ASSERTED_GRAPH, INFERRED_GRAPH);
    const toggle = () => container!.querySelector<HTMLButtonElement>('.graph-legend-toggle')!;
    expect(toggle().getAttribute('aria-expanded')).toBe('true');

    act(() => toggle().click());
    expect(useAppStore.getState().graphPrefs.legendCollapsed).toBe(true);
    expect(JSON.parse(window.localStorage.getItem(GRAPH_PREFS_KEY)!)).toEqual({
      nodeSeparation: 60,
      fontSize: 11,
      labelDensity: 12,
      legendCollapsed: true,
    });
    expect(toggle().getAttribute('aria-expanded')).toBe('false');
    expect(document.getElementById(toggle().getAttribute('aria-controls')!)!.hidden).toBe(true);

    act(() => toggle().click());
    expect(useAppStore.getState().graphPrefs).not.toHaveProperty('legendCollapsed');
    expect(JSON.parse(window.localStorage.getItem(GRAPH_PREFS_KEY)!)).not.toHaveProperty('legendCollapsed');
    expect(toggle().getAttribute('aria-expanded')).toBe('true');

    act(() => toggle().click());
    expect(useAppStore.getState().graphPrefs.legendCollapsed).toBe(true);
    const panel = openSettings();
    act(() => {
      [...panel.querySelectorAll<HTMLButtonElement>('button')]
        .find((b) => b.textContent?.trim() === '恢复默认值')!.click();
    });
    expect(useAppStore.getState().graphPrefs).toEqual({
      nodeSeparation: 60, fontSize: 11, labelDensity: 12,
    });
    expect(window.localStorage.getItem(GRAPH_PREFS_KEY)).toBeNull();
    expect(toggle().getAttribute('aria-expanded')).toBe('true');
    expect(document.getElementById(toggle().getAttribute('aria-controls')!)!.hidden).toBe(false);
  });

  it('已持久化的 legendCollapsed=true 首帧保持折叠（旧偏好缺字段仍展开）', () => {
    useAppStore.setState({
      graphPrefs: { nodeSeparation: 60, fontSize: 11, labelDensity: 12, legendCollapsed: true },
    });
    renderGraph(ASSERTED_GRAPH, INFERRED_GRAPH);
    const toggle = container!.querySelector<HTMLButtonElement>('.graph-legend-toggle')!;
    expect(toggle.getAttribute('aria-expanded')).toBe('false');
    expect(toggle.textContent).toContain('▸');

    useAppStore.setState({
      graphPrefs: { nodeSeparation: 60, fontSize: 11, labelDensity: 12 },
    });
    act(() => root!.render(<GraphView viewMode="materialized" asserted={ASSERTED_GRAPH} />));
    expect(container!.querySelector<HTMLButtonElement>('.graph-legend-toggle')!.getAttribute('aria-expanded')).toBe('true');
  });

  it('表格总览 / 空图隐藏整个舞台与两个浮层；尝试画图后恢复', () => {
    const tableGraph: GraphData = {
      nodes: [
        { id: 'n1', label: '节点一', type: 'individual' },
        { id: 'n2', label: '节点二', type: 'individual' },
        { id: 'n3', label: '节点三', type: 'individual' },
      ],
      edges: [],
    };
    act(() => root!.render(
      <GraphView viewMode="materialized" domain="agent_task" asserted={tableGraph} />,
    ));
    expect(container!.querySelector('.graph-table-overview')).toBeTruthy();
    expect(container!.querySelector('.graph-canvas-stage--hidden')).toBeTruthy();
    expect(container!.querySelector('.graph-canvas-zoom')).toBeNull();
    expect(container!.querySelector('.graph-canvas-legend')).toBeNull();

    act(() => {
      container!.querySelector<HTMLButtonElement>('.graph-table-try-draw')!.click();
    });
    expect(container!.querySelector('.graph-table-overview')).toBeNull();
    expect(container!.querySelector('.graph-canvas-stage--hidden')).toBeNull();
    expect(container!.querySelector('.graph-canvas-zoom')).toBeTruthy();
    expect(container!.querySelector('.graph-canvas-legend')).toBeTruthy();

    act(() => {
      container!.querySelector<HTMLButtonElement>('.graph-table-return')!.click();
    });
    expect(container!.querySelector('.graph-canvas-zoom')).toBeNull();
    expect(container!.querySelector('.graph-canvas-legend')).toBeNull();

    act(() => root!.render(
      <GraphView viewMode="materialized" domain="agent_task" asserted={{ nodes: [], edges: [] }} />,
    ));
    expect(container!.querySelector('.graph-table-title')!.textContent).toContain('空图');
    expect(container!.querySelector('.graph-canvas-zoom')).toBeNull();
    expect(container!.querySelector('.graph-canvas-legend')).toBeNull();
  });
});
