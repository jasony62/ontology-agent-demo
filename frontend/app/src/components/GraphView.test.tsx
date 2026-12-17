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
    zoom: () => 1,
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
import type { GraphData } from '../api/client';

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

function openSettings() {
  const toggle = container!.querySelector<HTMLButtonElement>('.overflow-toggle')!;
  act(() => toggle.click());
  const menuButton = [...container!.querySelectorAll<HTMLButtonElement>('.overflow-panel button')]
    .find((b) => b.textContent?.trim() === '画布设置')!;
  expect(menuButton).toBeTruthy();
  act(() => menuButton.click());
  return container!.querySelector<HTMLElement>('.graph-settings-panel')!;
}

function clearSignals() {
  mock.state.layouts.length = 0;
  mock.state.fits.length = 0;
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
});

describe('#635 GraphView 画布设置接线', () => {
  it('默认状态：首帧间距 60、字号 11，面板显示 60 / 11', () => {
    renderView();
    expect(mock.state.layouts[0]).toMatchObject({ name: 'fcose', nodeSeparation: 60 });
    expect(mock.state.fits).toHaveLength(1);

    const panel = openSettings();
    const pressed = [...panel.querySelectorAll<HTMLButtonElement>('button[aria-pressed="true"]')]
      .map((b) => b.textContent?.trim());
    // #650 P1-2：结构优先预设默认显示业务边与推理边，结构边折叠
    expect(pressed).toEqual(['标准 60', '标准 11', '业务边', '推理边']);
    expect(panel.textContent).toContain('调大后节点会重新排布，手工拖过的位置不保留');
    expect(panel.textContent).toContain('只改字号，不改节点位置');
    expect(panel.textContent).toContain('只影响画布显示，不改本体数据');
    // #650 P1-2：结构优先预设 = 结构边折叠、全部标签关闭、标签密度 12
    const structureToggle = [...panel.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim() === '结构边')!;
    expect(structureToggle.getAttribute('aria-pressed')).toBe('false');
    expect(panel.querySelector<HTMLInputElement>('#graph-label-density')?.value).toBe('12');
    expect(button('全部标签').getAttribute('aria-pressed')).toBe('false');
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
    expect(pressed).toEqual(['标准 60', '标准 11', '业务边', '推理边']);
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
    act(() => { container!.querySelector<HTMLButtonElement>('.graph-reset-view')!.click(); });
    expect(useAppStore.getState().graphPrefs.labelDensity).toBe(12);
    expect(container!.querySelector<HTMLInputElement>('#graph-label-density')?.value).toBe('12');
  });

  it('#657 P2-1 页脚与顶部同口径：不双称「画布」', () => {
    renderGraph(ASSERTED_GRAPH, INFERRED_GRAPH);
    const footer = container!.querySelector('.graph-edge-count')!;
    expect(footer.textContent?.trim()).toBe('当前显示 7 条（去重边）');
    expect(footer.textContent).not.toContain('画布');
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

  it('#650 P1-2「重置视图」恢复结构优先预设并重新布局', () => {
    renderGraph(ASSERTED_GRAPH, INFERRED_GRAPH);
    act(() => {
      container!.querySelector<HTMLButtonElement>('.graph-inference-guide-close')!.click();
    });
    const panel = openSettings();
    const press = (text: string) => act(() => {
      [...panel.querySelectorAll<HTMLButtonElement>('button')]
        .find((b) => b.textContent?.trim() === text)!.click();
    });
    press('结构边');
    act(() => { button('全部标签').click(); });
    expect(button('全部标签').getAttribute('aria-pressed')).toBe('true');
    expect(panel.querySelector<HTMLButtonElement>('button[aria-pressed="true"]')?.textContent).not.toBeNull();
    clearSignals();

    act(() => { container!.querySelector<HTMLButtonElement>('.graph-reset-view')!.click(); });

    expect(button('全部标签').getAttribute('aria-pressed')).toBe('false');
    const currentPanel = container!.querySelector('.graph-settings-panel')!;
    const structureToggle = [...currentPanel.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim() === '结构边')!;
    expect(structureToggle.getAttribute('aria-pressed')).toBe('false');
    expect(currentPanel.querySelector<HTMLInputElement>('#graph-label-density')?.value).toBe('12');
    expect(mock.state.layouts.length).toBeGreaterThan(0);
    expect(mock.state.fits.length).toBeGreaterThan(0);
    expect(container!.querySelector('.graph-inference-guide')).toBeTruthy();
  });

  it('#659 命中 agent_task + diff profile：走 semantic-layers、显示三栏图例、不跑 fcose', () => {
    act(() => root!.render(
      <GraphView viewMode="diff" domain="agent_task" inferred={INFERRED_GRAPH} />,
    ));
    const legend = container!.querySelector('.graph-layer-legend')!;
    expect(legend).toBeTruthy();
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

  it('#659 未命中 profile 的领域按原 fcose 路径布局且不显示三栏图例', () => {
    act(() => root!.render(
      <GraphView viewMode="diff" domain="ontology_playground" inferred={INFERRED_GRAPH} />,
    ));
    expect(container!.querySelector('.graph-layer-legend')).toBeNull();
    expect(mock.state.layouts).toHaveLength(1);
    expect(mock.state.layouts[0]).toMatchObject({ name: 'fcose' });
  });

  it('#650 P1-2 上报当前视图可见边数：默认折叠结构边并去重，开结构边后增加', () => {
    renderGraph(ASSERTED_GRAPH, INFERRED_GRAPH);
    // 业务边 3 + 推理边去重后 4（b1 与断言边同 id）
    expect(useAppStore.getState().graphVisibleEdges).toBe(7);

    const panel = openSettings();
    const structureToggle = [...panel.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim() === '结构边')!;
    act(() => { structureToggle.click(); });
    expect(useAppStore.getState().graphVisibleEdges).toBe(9);
  });
});
