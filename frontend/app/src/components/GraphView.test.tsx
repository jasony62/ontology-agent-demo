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
    style: () => styleApi,
    resize: () => {},
    center: () => {},
  };
  return { default: Object.assign(vi.fn(() => core), { use: vi.fn() }) };
});

vi.mock('cytoscape-fcose', () => ({ default: {} }));

import GraphView, { buildStylesheet, prefSeparation } from './GraphView';
import { useAppStore } from '../store/appStore';
import { GRAPH_PREFS_KEY } from '../lib/graphPrefs';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let root: Root | null = null;
let container: HTMLDivElement | null = null;

function renderView(overlayOpen = false, onNodeIndexOpen?: (open: boolean) => void) {
  act(() => root!.render(
    <GraphView viewMode="materialized" overlayOpen={overlayOpen} onNodeIndexOpen={onNodeIndexOpen} />,
  ));
}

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
}

beforeEach(() => {
  window.localStorage.clear();
  mock.state.width = 1000;
  clearSignals();
  useAppStore.setState({
    graphPrefs: { nodeSeparation: 60, fontSize: 11 },
    openOverflow: null,
    viewMode: 'materialized',
    selectedId: null,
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
  vi.restoreAllMocks();
});

describe('#635 图谱画布偏好纯函数', () => {
  it('窄屏沿用 0.6 比例，默认 60 时为 36；宽屏取原值', () => {
    const prefs = { nodeSeparation: 60, fontSize: 11 };
    expect(prefSeparation(479, prefs)).toBe(36);
    expect(prefSeparation(480, prefs)).toBe(60);
    expect(prefSeparation(390, { nodeSeparation: 90, fontSize: 11 })).toBe(54);
  });

  it('初始样式表按字号生成节点与连线字体', () => {
    const sheet = buildStylesheet(13);
    const node = sheet.find((s) => s.selector === 'node')!;
    const edge = sheet.find((s) => s.selector === 'edge')!;
    expect((node.style as Record<string, unknown>)['font-size']).toBe(13);
    expect((edge.style as Record<string, unknown>)['font-size']).toBe(13);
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
    expect(pressed).toEqual(['标准 60', '标准 11']);
    expect(panel.textContent).toContain('调大后节点会重新排布，手工拖过的位置不保留');
    expect(panel.textContent).toContain('只改字号，不改节点位置');
    expect(panel.textContent).toContain('只影响画布显示，不改本体数据');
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

    expect(useAppStore.getState().graphPrefs).toEqual({ nodeSeparation: 60, fontSize: 13 });
    expect(JSON.parse(window.localStorage.getItem(GRAPH_PREFS_KEY)!)).toEqual({
      nodeSeparation: 60,
      fontSize: 13,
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

    expect(useAppStore.getState().graphPrefs).toEqual({ nodeSeparation: 90, fontSize: 11 });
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
    expect(useAppStore.getState().graphPrefs).toEqual({ nodeSeparation: 90, fontSize: 13 });
    clearSignals();

    act(() => button('恢复默认值').click());

    expect(useAppStore.getState().graphPrefs).toEqual({ nodeSeparation: 60, fontSize: 11 });
    expect(window.localStorage.getItem(GRAPH_PREFS_KEY)).toBeNull();
    const pressed = [...panel.querySelectorAll<HTMLButtonElement>('button[aria-pressed="true"]')]
      .map((b) => b.textContent?.trim());
    expect(pressed).toEqual(['标准 60', '标准 11']);
    expect(mock.state.layouts.some((o) => o.nodeSeparation === 60)).toBe(true);
    expect(mock.state.fits.length).toBeGreaterThan(0);
    expect(mock.state.styleCalls.some((c) => c.decl['font-size'] === 11)).toBe(true);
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
});
