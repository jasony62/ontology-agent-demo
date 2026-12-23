import { act } from 'react';
import { createRoot } from 'react-dom/client';
import type { Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import App from './App';
import { useAppStore } from './store/appStore';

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
  useAppStore.setState({ openOverflow: null });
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
    expect(container!.querySelector('.cq-head')?.textContent ?? '').not.toContain('CQ 集');
    expect(container!.querySelector('.cq-breadcrumb')).toBeNull();
    expect(container!.querySelector('#cq-tab-cq-training')?.getAttribute('aria-selected')).toBe('true');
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
    expect(container!.querySelector('.materials-head h2')?.textContent).toBe('资料库');
    const nav = container!.querySelector('.app-nav')!;
    expect([...nav.querySelectorAll('a')].map((b) => b.textContent)).toContain('资料');
    expect(nav.querySelector('a.active')?.textContent).toBe('资料');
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

  it('hashchange 到 #materials 切到资料页，一级导航也能进入', async () => {
    await renderAt('/');
    expect(container!.querySelector('.materials-page')).toBeNull();

    await act(async () => {
      window.history.replaceState(null, '', '#materials');
      window.dispatchEvent(new Event('hashchange'));
    });
    await flush();
    expect(container!.querySelector('.materials-page')).toBeTruthy();

    await renderAt('/');
    const entry = [...container!.querySelectorAll<HTMLAnchorElement>('.app-nav a')]
      .find((item) => item.textContent === '资料')!;
    expect(entry).toBeTruthy();
    act(() => entry.click());
    await flush();
    expect(container!.querySelector('.materials-page')).toBeTruthy();
    expect(window.location.hash).toBe('#/materials');
  });
});

describe('人机协同入口（#632）', () => {
  it('默认 / 落工作台首页并高亮首页导航，请求首页状态与能力卡', async () => {
    const fetchMock = vi.fn(async () => { throw new Error('offline'); });
    vi.stubGlobal('fetch', fetchMock);
    await renderAt('/');

    expect(container!.querySelector('.home-page')).toBeTruthy();
    const nav = container!.querySelector('.app-nav')!;
    expect([...nav.querySelectorAll('a')].map((b) => b.textContent)).toContain('概览');
    expect(nav.querySelector('a.active')?.textContent).toBe('概览');
    const urls = fetchMock.mock.calls.map((call) => String((call as unknown as [string])[0]));
    expect(urls.some((url) => url.endsWith('/api/home/status'))).toBe(true);
    expect(urls.some((url) => url.endsWith('/api/domains/current/capability-cards'))).toBe(true);
    expect(urls.some((url) => url.includes('/api/home/activity'))).toBe(true);
  });

  it('#agents 冷启动进智能体名册并请求名册投影', async () => {
    const fetchMock = vi.fn(async () => { throw new Error('offline'); });
    vi.stubGlobal('fetch', fetchMock);
    await renderAt('#agents');

    expect(container!.querySelector('.agents-page')).toBeTruthy();
    expect(container!.querySelector('.home-page')).toBeNull();
    expect(container!.querySelector('.app-nav a.active')?.textContent).toBe('接入');
    expect(container!.querySelector('.page-header h2')?.textContent).toBe('接入');
    expect(container!.querySelector('.view-tab.active')?.textContent).toBe('名册');
    const urls = fetchMock.mock.calls.map((call) => String((call as unknown as [string])[0]));
    expect(urls.some((url) => url.endsWith('/api/agents'))).toBe(true);
  });

  it('#/access/roles 渲染「智能体与岗位」页，页签与副标题按 #725 更新', async () => {
    await renderAt('#/access/roles');
    expect(container!.querySelector('.agents-identity-page')).toBeTruthy();
    expect(container!.querySelector('.view-tab.active')?.textContent).toBe('智能体与岗位');
    expect(container!.querySelector('.page-header')?.textContent).toContain('有哪些外部智能体、各自在哪个岗位');
    const tabs = [...container!.querySelectorAll('.view-tab')].map((tab) => tab.textContent);
    expect(tabs).toEqual(['名册', '智能体与岗位', 'MCP 配置']);
  });

  it('显式 #graph 仍进图谱工作台，不再被默认首页吞掉', async () => {
    await renderAt('#graph');

    expect(container!.querySelector('.home-page')).toBeNull();
    expect(container!.querySelector('.app-nav a.active')?.textContent).toBe('本体');
    expect(container!.querySelector('.page-header h2')?.textContent).toBe('本体');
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

describe('六对象信息架构（#637 + #679 领域）', () => {
  it('一级导航固定六项，当前对象高亮并带 aria-current，标题同步为「视图 · 领域 · 本体工作台」', async () => {
    await renderAt('#/overview');

    const nav = container!.querySelector('.app-nav')!;
    const links = [...nav.querySelectorAll('a')];
    // #738 / #737：按生命周期重排并统一称「领域包」
    expect(links.map((link) => link.textContent)).toEqual(['概览', '领域包', '资料', 'CQ', '本体', '接入']);
    expect(links.map((link) => link.getAttribute('href'))).toEqual([
      '#/overview', '#/domains/installed', '#/materials', '#/cq', '#/ontology/graph', '#/access/roster',
    ]);
    expect(nav.querySelector('a.active')?.textContent).toBe('概览');
    expect(nav.querySelector('a.active')?.getAttribute('aria-current')).toBe('page');
    expect(container!.querySelector('.page-header h2')?.textContent).toBe('概览');
    expect(document.title).toBe('概览 · — · 本体工作台');
  });

  it('点击一级导航切到本体，push 规范地址并渲染对象壳与共享 Tabs', async () => {
    await renderAt('#/overview');

    const ontologyLink = [...container!.querySelectorAll<HTMLAnchorElement>('.app-nav a')]
      .find((link) => link.textContent === '本体')!;
    await act(async () => { ontologyLink.click(); });
    await flush();

    expect(window.location.hash).toBe('#/ontology/graph');
    expect(container!.querySelector('.app-nav a.active')?.textContent).toBe('本体');
    expect(container!.querySelector('.page-header h2')?.textContent).toBe('本体');
    const tabs = [...container!.querySelectorAll<HTMLButtonElement>('.ontology-tabs [role="tab"]')];
    expect(tabs.map((tab) => tab.textContent)).toEqual(['图谱', '编辑', '改进建议', '质量', '说明']);
    expect(tabs.find((tab) => tab.getAttribute('aria-selected') === 'true')?.textContent).toBe('图谱');
    expect(document.title).toBe('图谱 · — · 本体工作台');
  });

  it.each([
    ['#/ontology/quality', '本体', '质量', '.ontology-quality-view', '质量 · — · 本体工作台'],
    ['#/ontology/guide', '本体', '说明', '.ontology-guide-view', '说明 · — · 本体工作台'],
    ['#/materials/extracts?status=raw', '资料', '原料审核', '.materials-page', '原料审核 · — · 本体工作台'],
    ['#/cq/cases', 'CQ', '题目', '.cq-page', '题目 · — · 本体工作台'],
    ['#/domains/installed', '领域包', '已安装', '.domains-page', '已安装 · — · 本体工作台'],
    ['#/domains/projects', '领域包', '开发中', '.domains-page', '开发中 · — · 本体工作台'],
    ['#/domains/imported', '领域包', '导入本体', '.domains-page', '导入本体 · — · 本体工作台'],
    ['#/domains/contracts', '领域包', '已安装', '.domains-page', '已安装 · — · 本体工作台'],
    ['#/domains/audit', '领域包', '安装记录 / 审计', '.domains-page', '安装记录 / 审计 · — · 本体工作台'],
    ['#/access/roles', '接入', '智能体与岗位', '.agents-identity-page', '智能体与岗位 · — · 本体工作台'],
    ['#/access/mcp', '接入', 'MCP 配置', '.mcp-config-panel', 'MCP 配置 · — · 本体工作台'],
  ])('规范深链 %s 直达对应视图与标题', async (hash, navLabel, tabLabel, selector, title) => {
    await renderAt(hash);

    expect(container!.querySelector('.app-nav a.active')?.textContent).toBe(navLabel);
    expect(container!.querySelector(`${selector}`)).toBeTruthy();
    expect(container!.querySelector('.view-tab.active')?.textContent).toBe(tabLabel);
    expect(document.title).toBe(title);
  });

  it('#695 #/domains/contracts 旧深链落到已安装并自动打开「开发规范」，不落 404', async () => {
    await renderAt('#/domains/contracts');

    expect(window.location.hash).toBe('#/domains/installed?devdocs=1');
    expect(container!.querySelector('.domains-page')).toBeTruthy();
    expect(container!.querySelector('.view-tab.active')?.textContent).toBe('已安装');
    const modal = container!.querySelector<HTMLElement>('[aria-label="领域包开发规范"]');
    expect(modal).toBeTruthy();
    expect(modal?.textContent).toContain('领域包开发规范');
    expect(container!.querySelector('.domains-tabs')?.textContent).not.toContain('契约与模板');
    expect(container!.querySelector('.domains-tabs')?.textContent).toContain('安装记录 / 审计');
  });

  it('#/domains 入口规范化到默认 #/domains/installed（刷新不 404）', async () => {
    await renderAt('#/domains');

    expect(window.location.hash).toBe('#/domains/installed');
    expect(container!.querySelector('.domains-page')).toBeTruthy();
    expect(container!.querySelector('.app-nav a.active')?.textContent).toBe('领域包');
    expect(container!.querySelector('.view-tab.active')?.textContent).toBe('已安装');
  });

  it('#/cq/overview 作为别名打开 CQ 概览', async () => {
    await renderAt('#/cq/overview');

    expect(container!.querySelector('.cq-page')).toBeTruthy();
    expect(container!.querySelector('.cq-tab.active')?.textContent).toBe('概览');
    expect(container!.querySelector('.cq-overview')).toBeTruthy();
    expect(document.title).toBe('概览 · — · 本体工作台');
  });

  it.each([
    ['#home', '#/overview', '.home-page'],
    ['#graph', '#/ontology/graph', '.graph-view, .ontology-graph-view'],
    ['#graph?advice=pending', '#/ontology/advice?review=pending', '.ontology-advice-view'],
    ['#guide', '#/ontology/guide', '.ontology-guide-view'],
    ['#agents', '#/access/roster', '.agents-page'],
    ['#cq/training', '#/cq/training', '.cq-page'],
    ['#materials?status=failed', '#/materials?status=failed', '.materials-page'],
  ])('旧地址 %s 一次性规范化为 %s 并保留 query', async (legacy, canonical, selector) => {
    await renderAt(legacy);

    expect(window.location.hash).toBe(canonical);
    expect(container!.querySelector(selector)).toBeTruthy();
  });

  it('未知地址显示 404 视图与返回概览入口，不静默回首页', async () => {
    await renderAt('#/nope?x=1');

    const page = container!.querySelector('.not-found-page');
    expect(page).toBeTruthy();
    expect(page!.textContent).toContain('#/nope?x=1');
    expect(page!.textContent).toContain('404');
    const back = page!.querySelector<HTMLAnchorElement>('a[href="#/overview"]');
    expect(back).toBeTruthy();
    expect(container!.querySelector('.app-nav a.active')).toBeNull();
    expect(document.title).toBe('未找到页面 · — · 本体工作台');
    // #650 P2-10：404 文案去发布版本细节
    const card = page!.querySelector('.not-found-card')!;
    expect(card.textContent).toContain('请检查地址，或从页头返回概览重新开始');
    expect(card.textContent).not.toContain('发布版本');
    expect(card.textContent).not.toContain('兼容层');
  });

  it('#650 P1-4 MCP 副标题只说用途，设计说明收进 ? 帮助', async () => {
    await renderAt('#/access/mcp');

    const subtitle = container!.querySelector('.access-subtitle-mcp')!;
    expect(subtitle).toBeTruthy();
    const help = subtitle.querySelector<HTMLButtonElement>('.cq-help')!;
    expect(help).toBeTruthy();
    expect(help.getAttribute('aria-label')).toContain('当前领域的完整 MCP 配置只在本页渲染一份');
    expect(help.getAttribute('aria-label')).toContain('项目开发通道（/mcp/project）按项目配置');
    // 直接可见文字（去掉帮助气泡）只有一句定位
    const visible = [...subtitle.childNodes]
      .filter((node) => node.nodeType === Node.TEXT_NODE)
      .map((node) => node.textContent)
      .join('')
      .trim();
    expect(visible).toBe('把当前领域接进你的 MCP 客户端');
  });
});

describe('页头分层（#640 P1-1）', () => {
  const HEALTH = {
    status: 'ok', system_version: '0.10.3', ontology_version: '1.4',
    domain: 'agent_task', reasoner: 'OWL 2 RL (owlrl)',
  };
  const DOMAINS = {
    current: 'agent_task',
    display_name: '智能体任务编排',
    root: '/tmp',
    installed: ['agent_task', 'ontology_playground'],
    installed_details: [
      { name: 'agent_task', display_name: '智能体任务编排' },
      { name: 'ontology_playground', display_name: '本体试炼场' },
    ],
    mode: 'domain',
    name: 'agent_task',
  };

  function stubHeaderCalls() {
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith('/api/health')) {
        return { ok: true, status: 200, json: async () => HEALTH } as unknown as Response;
      }
      if (url.endsWith('/api/domains')) {
        return { ok: true, status: 200, json: async () => DOMAINS } as unknown as Response;
      }
      throw new Error('offline');
    }));
  }

  it('任何宽度只有一个主操作「导入」+「更多」，其余动作按本体文件与系统分组', async () => {
    stubHeaderCalls();
    await renderAt('/');

    const actions = container!.querySelector('.app-header-actions-layer')!;
    expect([...actions.children].map((node) => node.className)).not.toContain('toolbar');
    const primary = actions.querySelector<HTMLButtonElement>('.header-primary')!;
    expect(primary.textContent).toBe('导入');
    expect(actions.querySelectorAll('.header-primary')).toHaveLength(1);

    const toggle = actions.querySelector<HTMLButtonElement>('.overflow-toggle')!;
    act(() => toggle.click());
    const groups = [...actions.querySelectorAll('.overflow-group-label')];
    // #741：更多只放系统动作，不再承担页面导航
    expect(groups.map((node) => node.textContent)).toEqual(['本体文件', '系统']);
    const labels = [...actions.querySelectorAll('.overflow-panel button, .overflow-panel a')]
      .map((node) => node.textContent);
    for (const label of ['导入', '导出', 'OWL 源码', '重载', 'API 文档', '关于本系统']) {
      expect(labels).toContain(label);
    }
    expect(actions.querySelectorAll('.overflow-panel .menu-nav-item')).toHaveLength(0);
    expect(actions.querySelectorAll('.overflow-panel .menu-nav-label')).toHaveLength(0);
  });

  it('#741 一级导航常驻可横向滚动（≤900px 不再隐藏），当前页高亮与 aria-current 保留', async () => {
    stubHeaderCalls();
    await renderAt('#/cq');

    const nav = container!.querySelector('.app-nav')!;
    const links = [...nav.querySelectorAll('a')];
    expect(links.map((node) => node.textContent)).toEqual(['概览', '领域包', '资料', 'CQ', '本体', '接入']);
    expect(nav.querySelector('a.active')?.textContent).toBe('CQ');
    expect(nav.querySelector('a.active')?.getAttribute('aria-current')).toBe('page');

    const actions = container!.querySelector('.app-header-actions-layer')!;
    act(() => actions.querySelector<HTMLButtonElement>('.overflow-toggle')!.click());
    expect([...actions.querySelectorAll('.overflow-panel button, .overflow-panel a')]
      .map((node) => node.textContent)).not.toContain('概览');
  });

  it('#654 B-3 启动失败提示 8001 端口，完整启动命令收进 ? 详情且不出现 8000', async () => {
    await renderAt('/');

    const banner = container!.querySelector('.error-banner')!;
    expect(banner).toBeTruthy();
    expect(banner.querySelector('.error-banner-text')?.textContent)
      .toBe('无法连接当前服务，请确认 8001 端口推理服务已启动');
    expect(banner.textContent).not.toContain('8000');
    const help = banner.querySelector<HTMLButtonElement>('.cq-help')!;
    expect(help).toBeTruthy();
    const helpText = help.getAttribute('aria-label') ?? '';
    expect(helpText).toContain('完整启动命令');
    expect(helpText).toContain('make run');
    expect(helpText).toContain('uvicorn api.main:app');
    expect(helpText).toContain('--port 8001');
    expect(helpText).not.toContain('8000');
    expect(help.querySelector('.cq-help-pop')?.textContent).toContain('完整启动命令');
  });

  it('健康状态收成圆点并通过悬浮说明给出连接状态与版本', async () => {
    stubHeaderCalls();
    await renderAt('/');

    const health = container!.querySelector('.health.health-dot')!;
    expect(health.getAttribute('role')).toBe('status');
    expect(health.getAttribute('title')).toContain('后端已连接');
    expect(health.getAttribute('title')).toContain('v0.10.3');
  });

  it('领域下拉选项用中文展示名，原始 ID 放在 title', async () => {
    stubHeaderCalls();
    await renderAt('/');

    const options = [...container!.querySelectorAll<HTMLOptionElement>('.domain-switch select option')];
    expect(options.map((option) => option.value)).toEqual(['agent_task', 'ontology_playground', '__manage_domains__']);
    expect(options.map((option) => option.textContent)).toEqual(['智能体任务编排', '本体试炼场', '管理领域包']);
    expect(options.map((option) => option.getAttribute('title'))).toEqual([
      '智能体任务编排（agent_task）',
      '本体试炼场（ontology_playground）',
      null,
    ]);
  });

  it('顶栏领域下拉底部「管理领域包」跳到 #/domains/installed', async () => {
    stubHeaderCalls();
    await renderAt('/');
    const select = container!.querySelector<HTMLSelectElement>('.domain-switch select')!;
    act(() => {
      select.value = '__manage_domains__';
      select.dispatchEvent(new Event('change', { bubbles: true }));
    });
    await flush();
    expect(window.location.hash).toBe('#/domains/installed');
    expect(container!.querySelector('.domains-page')).toBeTruthy();
    expect(container!.querySelector('.app-nav a.active')?.textContent).toBe('领域包');
  });

  it('#732 页头品牌名、副标题、主导航与当前领域包标签不重名', async () => {
    stubHeaderCalls();
    await renderAt('/');

    expect(container!.querySelector('.app-brand h1')?.textContent).toBe('本体工作台');
    expect(container!.querySelector('.app-sub')?.textContent).toBe('本体推理 · OWL 2 RL 推理');
    const navLabels = [...container!.querySelectorAll('.app-nav a')].map((a) => a.textContent);
    expect(navLabels).toContain('领域包');
    expect(navLabels).not.toContain('领域');
    expect(container!.querySelector('.domain-label')?.textContent).toBe('当前领域包');
    expect(container!.querySelector('.domain-switch')?.getAttribute('title')).toContain('运行态选择器');
    expect(container!.querySelector('.domain-switch select')?.getAttribute('aria-label')).toContain('当前领域包');
    // 页头文字中不存在两个同名相邻的「领域」
    const headerText = container!.querySelector('.app-header')?.textContent ?? '';
    expect(headerText).not.toContain('本体图谱工作台');
  });
});

describe('#737 当前领域包单一事实源与同步状态', () => {
  const okJson = (body: unknown) => ({ ok: true, status: 200, json: async () => body }) as unknown as Response;

  it('domainInfo 未加载时选择器禁用并显示「同步中」', async () => {
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith('/api/health')) return okJson({ system_version: '0.15.2' });
      throw new Error('offline');
    }));
    await renderAt('/');
    await flush();
    const select = container!.querySelector<HTMLSelectElement>('.domain-switch select')!;
    expect(select.disabled).toBe(true);
    expect(select.options[0]?.textContent).toContain('同步中');
  });

  it('domainInfo 与 guide 不一致时主动校正并提示，不静默保留旧值', async () => {
    let domainsCalls = 0;
    const oldInfo = {
      current: 'contract_parse', display_name: '合同解析（contract_parse）', root: '/tmp/domains',
      installed: ['contract_parse', 'agent_task'], installed_details: [], mode: 'domain', name: 'contract_parse',
    };
    const newInfo = {
      current: 'agent_task', display_name: '智能体任务编排', root: '/tmp/domains',
      installed: ['contract_parse', 'agent_task'], installed_details: [], mode: 'domain', name: 'agent_task',
    };
    const guide = {
      domain: 'agent_task', display_name: '智能体任务编排', imported: false, mode: 'domain',
      guide_version: '1', runtime: { health: {}, counts: {}, query_kinds: [], apply_kinds: [], declared_capabilities: [] },
      profile: { display_name: '智能体任务编排' }, examples: [], reconcile: {},
    };
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith('/api/health')) return okJson({ system_version: '0.15.2' });
      if (url.endsWith('/api/domains')) {
        domainsCalls += 1;
        return okJson(domainsCalls === 1 ? oldInfo : newInfo);
      }
      if (url.endsWith('/api/domains/current/guide')) return okJson(guide);
      throw new Error('offline');
    }));
    await renderAt('/');
    await flush();
    await flush();
    expect(domainsCalls).toBe(2);
    const select = container!.querySelector<HTMLSelectElement>('.domain-switch select')!;
    expect(select.disabled).toBe(false);
    expect(select.value).toBe('agent_task');
    expect(container!.querySelector('.domain-note')?.textContent)
      .toContain('已按服务端校正当前领域包为 智能体任务编排');
  });
});

describe('#755 鉴权模式提示只在接入页展示', () => {
  const okJson = (body: unknown) => ({ ok: true, status: 200, json: async () => body }) as unknown as Response;

  function stubAuth(mode: 'local' | 'token') {
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith('/api/health')) return okJson({ system_version: '0.15.3' });
      if (url.endsWith('/api/auth/status')) {
        return okJson({
          mode, token_required: mode !== 'local', admin_token_configured: mode !== 'local',
          remote_mode: mode !== 'local', warning: '环境变量 ONTOLOGY_ADMIN_TOKEN 提示',
        });
      }
      throw new Error('offline');
    }));
  }

  it.each([
    '#/access/roster',
    '#/access/roles',
    '#/access/mcp',
  ])('接入页 %s 共享本机可信模式提示，位置在页头之后、Tabs 之前', async (hash) => {
    stubAuth('local');
    await renderAt(hash);
    const notice = container!.querySelector<HTMLElement>('.notice-banner')!;
    expect(notice).toBeTruthy();
    expect(notice.textContent).toBe('当前为本机可信模式，仅本机可访问。外部智能体接入请在本页配置 MCP 地址与项目级 AGENT_TOKEN。');
    expect(notice.textContent).not.toContain('ONTOLOGY_ADMIN_TOKEN');
    const children = [...container!.querySelector('.app-main')!.children];
    const headerIndex = children.findIndex((node) => node.classList.contains('page-header'));
    const noticeIndex = children.findIndex((node) => node.classList.contains('notice-banner'));
    const tabsIndex = children.findIndex((node) => node.classList.contains('access-tabs'));
    expect(headerIndex).toBeGreaterThanOrEqual(0);
    expect(noticeIndex).toBe(headerIndex + 1);
    expect(tabsIndex).toBeGreaterThan(noticeIndex);
  });

  it('双 token 模式提示使用使用者口径，不暴露环境变量名', async () => {
    stubAuth('token');
    await renderAt('#/access/roster');
    const notice = container!.querySelector<HTMLElement>('.notice-banner')!;
    expect(notice.textContent).toBe('当前为双 token 模式：写操作需 ADMIN_TOKEN，智能体用项目级 AGENT_TOKEN。');
    expect(notice.textContent).not.toContain('ONTOLOGY_ADMIN_TOKEN');
  });

  it('领域包页不再展示鉴权提示', async () => {
    stubAuth('local');
    await renderAt('#/domains/installed');
    expect(container!.querySelector('.domains-page')).toBeTruthy();
    expect(container!.querySelector('.notice-banner')).toBeNull();
    expect(container!.querySelector('.domains-auth-note')).toBeNull();
  });
});

describe('#774 本体编辑页首行统一显示当前文件名', () => {
  const okJson = (body: unknown) => ({ ok: true, status: 200, json: async () => body }) as unknown as Response;

  function stubEditWorkspace(mode: 'default' | 'imported') {
    const guide = {
      domain: 'agent_task', display_name: '智能体任务编排', imported: mode === 'imported', mode,
      guide_version: '1',
      runtime: {
        ontology_display: 'agent_task_ontology.owl',
        ontology: 'agent_task_ontology.owl',
        health: {},
        counts: { classes: 27, business_classes: 26, individuals: 29, triples: 1228 },
        query_kinds: [], apply_kinds: [], declared_capabilities: [],
      },
      profile: { display_name: '智能体任务编排' }, examples: [], reconcile: {},
    };
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith('/api/health')) return okJson({ system_version: '0.15.4' });
      if (url.endsWith('/api/ontology/status')) return okJson({ mode, ontology: 'agent_task_ontology.owl' });
      if (url.endsWith('/api/domains')) {
        return okJson({
          current: 'agent_task', display_name: '智能体任务编排', root: '/tmp/domains',
          installed: ['agent_task'], installed_details: [], mode: 'domain', name: 'agent_task',
        });
      }
      if (url.endsWith('/api/domains/current/guide')) return okJson(guide);
      throw new Error('offline');
    }));
  }

  it('domain 模式：首行以文件名开头并保留 27 / 26 口径，第二行无「当前文件」', async () => {
    stubEditWorkspace('default');
    await renderAt('#/ontology/edit');
    await flush();
    await flush();
    const subtitle = container!.querySelector('.page-header-sub')?.textContent ?? '';
    expect(subtitle).toBe('agent_task_ontology.owl · 27 类（业务 26，含 owl:Thing）');
    expect(subtitle).not.toContain('导入的本体');
    const context = container!.querySelector<HTMLElement>('.ef-context')!;
    expect(context).toBeTruthy();
    expect(context.textContent).not.toContain('当前文件：');
    expect(context.querySelector('.ef-context-file')).toBeNull();
    expect(context.querySelector('.ef-context-more')).toBeTruthy();
  });

  it('imported 模式：只读态并入首行副标题，第二行不重复提示', async () => {
    stubEditWorkspace('imported');
    await renderAt('#/ontology/edit');
    await flush();
    await flush();
    const subtitle = container!.querySelector('.page-header-sub')?.textContent ?? '';
    expect(subtitle).toBe('agent_task_ontology.owl · 27 类（业务 26，含 owl:Thing） · 导入的本体 · 只读副本，保存已关闭');
    const context = container!.querySelector<HTMLElement>('.ef-context')!;
    expect(context.textContent).not.toContain('当前文件：');
    expect(context.textContent).not.toContain('只读副本');
  });
});
