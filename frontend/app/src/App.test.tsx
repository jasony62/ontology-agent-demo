import { act } from 'react';
import { createRoot } from 'react-dom/client';
import type { Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import App from './App';

/** React 19 的 act 环境标记 */
(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let container: HTMLDivElement | null = null;
let root: Root | null = null;

const flush = async () => {
  await act(async () => {
    await Promise.resolve();
    await new Promise((resolve) => { setTimeout(resolve, 0); });
  });
};

beforeEach(() => {
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
  // 冷启动只需要路由正确；接口全部离线，页面照常显示骨架与错误提示。
  vi.stubGlobal('fetch', vi.fn(async () => { throw new Error('offline'); }));
});

afterEach(() => {
  act(() => { root?.unmount(); });
  container?.remove();
  container = null;
  root = null;
  vi.unstubAllGlobals();
  window.history.replaceState(null, '', '/');
});

async function renderAt(hash: string) {
  window.history.replaceState(null, '', hash);
  act(() => { root!.render(<App />); });
  await flush();
}

describe('首屏深链路由（#344）', () => {
  it('#cq/training 冷启动直接进 CQ 页并选中训练 tab', async () => {
    await renderAt('#cq/training');

    expect(container!.querySelector('.cq-page')).toBeTruthy();
    expect(container!.querySelector('.cq-breadcrumb')?.textContent).toContain('训练');
    expect(container!.querySelector('.cq-tab.active')?.textContent).toBe('训练');
  });

  it('#cq 冷启动进 CQ 页并落在概览', async () => {
    await renderAt('#cq');

    expect(container!.querySelector('.cq-page')).toBeTruthy();
    expect(container!.querySelector('.cq-tab.active')?.textContent).toBe('概览');
    expect(container!.querySelector('.cq-overview')).toBeTruthy();
    expect(container!.querySelector('.cq-overview-stats')?.textContent).toContain('待裁定');
  });

  it('#cq/cases 冷启动进 CQ 页并选中题目 tab', async () => {
    await renderAt('#cq/cases');

    expect(container!.querySelector('.cq-page')).toBeTruthy();
    expect(container!.querySelector('.cq-tab.active')?.textContent).toBe('题目');
  });

  it('#cq/cases?q=… 冷启动恢复筛选词', async () => {
    // 只有题集接口可用，其余离线；有数据才会渲染列表与搜索框。
    const set = {
      ontology_id: 'ws-1', suite: 'demo', version: 1,
      updated_at: '2026-11-19T00:00:00+00:00',
      summary: {
        total: 1, by_type: {}, by_status: { active: 1 }, located: 1,
        answerable: 1, gap: 0, coverage_light: 1, coverage_real: 1,
      },
      cases: [{
        id: 'Q1', cq: '登录模块开发', expected_type: 'retrieval',
        status: 'active', located: true, answerable: true, blockers: [],
      }],
      provenance: { known: true, stale: false },
    };
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
      if (String(input).endsWith('/cq/set')) {
        return { ok: true, status: 200, json: async () => set } as unknown as Response;
      }
      throw new Error('offline');
    }));

    await renderAt('#cq/cases?q=%E7%99%BB%E5%BD%95');

    const search = container!.querySelector<HTMLInputElement>('input.cq-search');
    expect(search?.value).toBe('登录');
    expect(container!.querySelector('.cq-tab.active')?.textContent).toBe('题目');
  });
});


describe('资料页第四页签（#622）', () => {
  it('#materials 冷启动进入资料页', async () => {
    await renderAt('#materials');

    expect(container!.querySelector('.materials-page')).toBeTruthy();
    expect(container!.querySelector('.materials-head h2')?.textContent).toBe('资料管理');
    const nav = container!.querySelector('.app-nav')!;
    expect([...nav.querySelectorAll('button')].map((b) => b.textContent)).toContain('资料');
    expect(nav.querySelector('button.active')?.textContent).toBe('资料');
  });

  it('#materials/mat_0001 深链冷启动打开资料页并请求该资料正文', async () => {
    const fetchMock = vi.fn(async () => { throw new Error('offline'); });
    vi.stubGlobal('fetch', fetchMock);
    await renderAt('#materials/mat_0001');

    expect(container!.querySelector('.materials-page')).toBeTruthy();
    const urls = fetchMock.mock.calls.map((call) => String((call as unknown as [string])[0]));
    expect(urls.some((url) => url.endsWith('/api/domains/current/materials/mat_0001/content'))).toBe(true);
    expect(container!.querySelector('.materials-detail h3')?.textContent).toContain('mat_0001');
  });

  it('hashchange 到 #materials 切到资料页，点「更多」菜单也能进入', async () => {
    await renderAt('/');
    expect(container!.querySelector('.materials-page')).toBeNull();

    await act(async () => {
      window.history.replaceState(null, '', '#materials');
      window.dispatchEvent(new Event('hashchange'));
    });
    await flush();
    expect(container!.querySelector('.materials-page')).toBeTruthy();

    await renderAt('/');
    const toggle = container!.querySelector('.overflow-toggle') as HTMLButtonElement;
    act(() => toggle.click());
    const entry = [...container!.querySelectorAll('.overflow-panel button')]
      .find((item) => item.textContent === '资料') as HTMLButtonElement;
    expect(entry).toBeTruthy();
    act(() => entry.click());
    await flush();
    expect(container!.querySelector('.materials-page')).toBeTruthy();
    expect(window.location.hash).toBe('#materials');
  });
});

describe('人机协同入口（#632）', () => {
  it('默认 / 落工作台首页并高亮首页导航，请求首页状态与能力卡', async () => {
    const fetchMock = vi.fn(async () => { throw new Error('offline'); });
    vi.stubGlobal('fetch', fetchMock);
    await renderAt('/');

    expect(container!.querySelector('.home-page')).toBeTruthy();
    const nav = container!.querySelector('.app-nav')!;
    expect([...nav.querySelectorAll('button')].map((b) => b.textContent)).toContain('首页');
    expect(nav.querySelector('button.active')?.textContent).toBe('首页');
    const urls = fetchMock.mock.calls.map((call) => String((call as unknown as [string])[0]));
    expect(urls.some((url) => url.endsWith('/api/home/status'))).toBe(true);
    expect(urls.some((url) => url.endsWith('/api/domains/current/capability-cards'))).toBe(true);
  });

  it('#agents 冷启动进智能体名册并请求名册投影', async () => {
    const fetchMock = vi.fn(async () => { throw new Error('offline'); });
    vi.stubGlobal('fetch', fetchMock);
    await renderAt('#agents');

    expect(container!.querySelector('.agents-page')).toBeTruthy();
    expect(container!.querySelector('.home-page')).toBeNull();
    expect(container!.querySelector('.app-nav button.active')?.textContent).toBe('智能体名册');
    const urls = fetchMock.mock.calls.map((call) => String((call as unknown as [string])[0]));
    expect(urls.some((url) => url.endsWith('/api/agents'))).toBe(true);
  });

  it('显式 #graph 仍进图谱工作台，不再被默认首页吞掉', async () => {
    await renderAt('#graph');

    expect(container!.querySelector('.home-page')).toBeNull();
    expect(container!.querySelector('.app-nav button.active')?.textContent).toBe('图谱工作台');
  });

  it('#graph?advice=pending 打开建议面板并按审核态 pending 请求列表', async () => {
    const adviceList = {
      ontology_id: 'agent_task',
      counts: {
        none: 0, pending: 0, approved: 0, rejected: 0, total: 0, applied: 0,
        requests: { pending: 0, answered: 0, withdrawn: 0, total: 0 },
      },
      proposals: [],
      requests: [],
      updated_at: null,
    };
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes('/api/domains/current/advice')) {
        return { ok: true, status: 200, json: async () => adviceList } as unknown as Response;
      }
      if (url.endsWith('/api/cq/rounds?kind=improvement')) {
        return {
          ok: true, status: 200,
          json: async () => ({ ontology_id: 'agent_task', current_round: '', rounds: [] }),
        } as unknown as Response;
      }
      throw new Error('offline');
    });
    vi.stubGlobal('fetch', fetchMock);
    await renderAt('#graph?advice=pending');

    const panel = container!.querySelector('.oa-proposal-panel');
    expect(panel).toBeTruthy();
    const reviewSelect = panel!.querySelector<HTMLSelectElement>('select[aria-label="审核态筛选"]')!;
    expect(reviewSelect.value).toBe('pending');
    const urls = fetchMock.mock.calls.map((call) => String((call as unknown as [string])[0]));
    expect(urls.some((url) => url.includes('/api/domains/current/advice?')
      && new URL(url, 'http://localhost').searchParams.get('review') === 'pending')).toBe(true);
  });
});

describe('版本信息（#401）', () => {
  const HEALTH = {
    status: 'ok',
    system_version: '0.10.3',
    ontology_version: '1.4',
    domain: 'agent_task',
    reasoner: 'OWL 2 RL (owlrl)',
  };

  /** 只让 health 成功，其余接口离线：版本渲染不依赖其它数据。 */
  function stubHealthOnly() {
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
      if (String(input).endsWith('/api/health')) {
        return { ok: true, status: 200, json: async () => HEALTH } as unknown as Response;
      }
      throw new Error('offline');
    }));
  }

  it('页头显示后端下发的系统版本', async () => {
    stubHealthOnly();
    await renderAt('/');

    const health = container!.querySelector('.health');
    expect(health?.textContent).toContain('后端已连接');
    expect(health?.querySelector('.app-version')?.textContent).toContain('v0.10.3');
  });

  it('后端未连接时不显示版本号', async () => {
    await renderAt('/');

    const health = container!.querySelector('.health');
    expect(health?.textContent).toContain('后端未连接');
    expect(container!.querySelector('.app-version')).toBeNull();
  });

  it('「更多 → 关于本系统」打开详情，窄屏也能查到版本', async () => {
    stubHealthOnly();
    await renderAt('/');

    const toggle = container!.querySelector('.overflow-toggle') as HTMLButtonElement;
    act(() => toggle.click());
    const about = [...container!.querySelectorAll('.overflow-panel button')]
      .find((item) => item.textContent === '关于本系统') as HTMLButtonElement;
    expect(about).toBeTruthy();
    act(() => about.click());
    await flush();

    const dialog = container!.querySelector('.about-dialog');
    expect(dialog).toBeTruthy();
    const text = dialog!.textContent ?? '';
    expect(text).toContain('v0.10.3');
    expect(text).toContain('本体版本');
    expect(text).toContain('与上面的发版号不是同一个概念');

    const close = dialog!.querySelector('.modal-close') as HTMLButtonElement;
    act(() => close.click());
    await flush();
    expect(container!.querySelector('.about-dialog')).toBeNull();
  });
});
