import { act } from 'react';
import type { ComponentProps } from 'react';
import { createRoot } from 'react-dom/client';
import type { Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import DomainsPage from './DomainsPage';
import DomainInstallModal from './DomainInstallModal';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let root: Root | null = null;
let container: HTMLDivElement | null = null;

const flush = async () => {
  await act(async () => {
    await Promise.resolve();
    await new Promise((resolve) => { setTimeout(resolve, 0); });
  });
};

function jsonResponse(data: unknown, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: status === 200 ? 'OK' : 'ERR',
    json: async () => data,
  } as unknown as Response;
}

function stubApi(routes: Array<{ match: (url: string, init?: RequestInit) => boolean; reply: (url: string, init?: RequestInit) => unknown | Response }>) {
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    for (const route of routes) {
      if (route.match(url, init)) {
        const reply = route.reply(url, init);
        return reply instanceof Response || (reply && typeof reply === 'object' && 'json' in (reply as object))
          ? reply as Response
          : jsonResponse(reply);
      }
    }
    throw new Error(`offline: ${url}`);
  });
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
}

beforeEach(() => {
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
  Object.defineProperty(navigator, 'clipboard', {
    value: { writeText: vi.fn(async () => undefined) },
    configurable: true,
  });
});

afterEach(() => {
  act(() => root?.unmount());
  root = null;
  container?.remove();
  container = null;
  vi.unstubAllGlobals();
});

async function render(props: Partial<ComponentProps<typeof DomainsPage>> = {}) {
  const done: ComponentProps<typeof DomainsPage> = {
    active: 'domains-installed',
    domainName: '智能体任务编排',
    ...props,
  };
  await act(async () => { root!.render(<DomainsPage {...done} />); });
  await flush();
}

// #706 / #708：七阶段导航辅助
function stageTab(drawer: HTMLElement, label: string): HTMLButtonElement {
  const tab = [...drawer.querySelectorAll<HTMLButtonElement>('[role="tab"]')]
    .find((b) => b.querySelector('.domain-stage-name')?.textContent === label);
  if (!tab) throw new Error(`未找到阶段：${label}`);
  return tab;
}

async function openStage(drawer: HTMLElement, label: string) {
  const tab = stageTab(drawer, label);
  await act(async () => { tab.click(); });
  await flush();
}

function activeStageLabel(drawer: HTMLElement): string {
  const selected = drawer.querySelector<HTMLButtonElement>('[role="tab"][aria-selected="true"]');
  return selected?.querySelector('.domain-stage-name')?.textContent || '';
}

const DOMAIN_INFO = {
  current: 'agent_task',
  display_name: '智能体任务编排',
  root: '/tmp/domains',
  installed: ['agent_task'],
  installed_details: [{
    name: 'agent_task',
    display_name: '智能体任务编排',
    version: '0.1.0',
    source_kind: 'managed',
    source: 'project:proj_1',
    status: 'ok',
    health: { ok: true, drift: false, checksum: 'abc', actual_checksum: 'abc' },
    capabilities: ['graph_export'],
    capabilities_count: 1,
    cq_coverage: { cases: 5, suite: 'agent_task' },
    last_validated_at: '2026-12-18T01:00:00+00:00',
    updated_at: '2026-12-18T02:00:00+00:00',
    checksum: 'abc',
    owner_project_id: 'proj_1',
    current_release: '1.0.0',
  }],
  mode: 'domain',
  name: 'agent_task',
  ontology: 'agent_task_ontology.owl',
};

const DOMAIN_DETAIL = {
  name: 'agent_task',
  display_name: '智能体任务编排',
  identity: {
    name: 'agent_task',
    display_name: '智能体任务编排',
    version: '0.1.0',
    source: 'project:proj_1',
    checksum: 'abc',
    owner_project_id: 'proj_1',
    current_release: '1.0.0',
    updated_at: '2026-12-18T02:00:00+00:00',
    capabilities_count: 1,
    cq_coverage: { cases: 5, suite: 'agent_task' },
    last_validated_at: '2026-12-18T01:00:00+00:00',
  },
  health: { ok: true, drift: false, contract: { ok: true } },
  content: { files: ['__init__.py', 'guide.json'], file_count: 2, onto_file: 'x.owl', capabilities: ['graph_export'], cq_coverage: { cases: 5 } },
  releases: [{
    version: '1.0.0', status: 'current', installed: true, created_at: '2026-12-17T00:00:00+00:00',
    checksum: 'abc', artifact_seq: 1, package_zip_exists: true,
  }],
  guide: { display_name: '智能体任务编排' },
  materials: {
    materials_id: 'sha256:m1', runtime_materials_id: 'sha256:m1', release_materials_id: 'sha256:m1',
    release_version: '1.0.0', count: 1,
    files: [{ material_id: 'mat_0001', filename: '制度.docx', format: 'docx', sha256: 'a'.repeat(64), tags: ['制度'], convert_status: 'converted' }],
    source_project_id: 'proj_1', solidified: false, runtime_only: true,
    note: '运行态后续新增资料不会自动改变已发布 release 的 materials_id；需重新生成 release 才能固化。',
  },
  audit: [{ id: 'aud_1', timestamp: '2026-12-17T00:00:00+00:00', action: 'install.success', actor: 'local-admin', result: 'success' }],
};

describe('领域包中心页面（#679–#685）', () => {
  it('已安装：读取 /api/domains 渲染表格字段，点击行打开详情抽屉（身份 / 健康 / 内容 / 版本 / guide / 审计）与 P1 操作', async () => {
    const fetchMock = stubApi([
      { match: (url) => url.endsWith('/api/domains'), reply: () => DOMAIN_INFO },
      { match: (url) => url.endsWith('/api/domains/agent_task'), reply: () => DOMAIN_DETAIL },
    ]);
    await render();

    expect(container!.querySelector('.domains-installed')).toBeTruthy();
    const table = container!.querySelector('.domains-table')!;
    expect(table.textContent).toContain('智能体任务编排');
    expect(table.textContent).toContain('0.1.0');
    expect(table.textContent).toContain('项目托管');
    expect(table.textContent).toContain('健康');
    expect(table.textContent).toContain('5 题');
    expect(table.textContent).not.toContain('示例数据');

    // 搜索 / 筛选
    const search = container!.querySelector<HTMLInputElement>('input[aria-label="搜索已安装领域"]')!;
    await act(async () => {
      const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!;
      setter.call(search, '不存在');
      search.dispatchEvent(new Event('input', { bubbles: true }));
    });
    expect(container!.textContent).toContain('没有符合筛选条件的领域包');
    await act(async () => {
      const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!;
      setter.call(search, '');
      search.dispatchEvent(new Event('input', { bubbles: true }));
    });

    const row = container!.querySelector<HTMLTableRowElement>('tbody tr')!;
    await act(async () => { row.click(); });
    await flush();
    expect(fetchMock.mock.calls.some((call) => String(call[0]).endsWith('/api/domains/agent_task'))).toBe(true);
    const drawer = container!.querySelector<HTMLElement>('.domain-drawer')!;
    for (const title of ['身份', '健康', '内容', '版本历史', '资料', 'Guide 预览', '审计', '操作']) {
      expect(drawer.textContent).toContain(title);
    }
    // #686：领域包详情资料区展示 materials_id / 文件数 / 来源项目 / 固化状态（runtime-only 标记）
    expect(drawer.textContent).toContain('sha256:m1');
    expect(drawer.textContent).toContain('runtime-only');
    expect(drawer.textContent).toContain('mat_0001');
    expect(drawer.textContent).toContain('P1 生命周期已启用');
    const exportLink = drawer.querySelector<HTMLAnchorElement>('a[download]')!;
    expect(exportLink.getAttribute('href')).toBe('/api/domains/agent_task/export');
    // #746：当前运行领域不再只给灰按钮，而是明确说明与可执行路径
    expect([...drawer.querySelectorAll<HTMLButtonElement>('button')].some((b) => b.textContent?.trim() === '卸载')).toBe(false);
    expect(drawer.textContent).toContain('这是当前运行领域。卸载会让系统没有领域可服务，需要先切换。');
    expect(drawer.textContent).toContain('唯一的已安装领域，不能卸载；请先安装/导入另一个领域');
  });

  it('已安装：错误态与空态都不崩', async () => {
    stubApi([{ match: (url) => url.endsWith('/api/domains'), reply: () => jsonResponse({ detail: 'boom' }, 500) }]);
    await render();
    expect(container!.querySelector('.domains-state--error')?.textContent).toContain('重试');

    act(() => root!.unmount());
    root = createRoot(container!);
    stubApi([{ match: (url) => url.endsWith('/api/domains'), reply: () => ({ ...DOMAIN_INFO, installed: [], installed_details: [] }) }]);
    await render();
    expect(container!.textContent).toContain('尚未安装任何领域包');
  });

  it('开发中：空态给四个入口；项目卡展示阶段/开发智能体/待人工处理并可进入项目详情', async () => {
    const projectSummary = {
      id: 'proj_1',
      name: '演示项目',
      status: 'needs_fix',
      archived: false,
      dev_agent: 'coder-1',
      package_name: 'demo',
      source_kind: 'upload',
      updated_at: '2026-12-18T02:00:00+00:00',
      pending_human: true,
      artifact_seq: 1,
      current_artifact_seq: 1,
      approved_artifact_seq: null,
      installed_version: null,
    };
    const projectDetail = {
      ...projectSummary,
      brief: {
        goal: '目标', scope: ['范围A'], non_goals: [], cqs: ['CQ1'], terms: [],
        examples: [], rules_source: '', acceptance: [],
      },
      task_packet: { markdown: '# 任务包\nP0 只做契约校验', dev_prompt: '开发提示' },
      artifacts: [{
        artifact_seq: 1, filename: 'pkg.zip', size: 100, sha256: 'x', checksum: 'abc',
        content_id: 'sha256:abc', submitted_by: 'agent', submitted_at: '2026-12-18T01:00:00+00:00',
      }],
      validation: {
        ok: false, status: 'fix', artifact_seq: 1, checksum: 'abc', content_id: 'sha256:abc',
        checks: [{ name: 'contract', ok: false, detail: '缺 __init__.py' }],
        errors: ['缺少 __init__.py'], fixes: ['补 __init__.py'], validated_by: 'admin',
        validated_at: '2026-12-18T01:01:00+00:00',
      },
      reviews: [],
      releases: [],
      timeline: [{ ts: '2026-12-18T01:00:00+00:00', action: 'project.created', actor: 'local-admin', result: 'ok' }],
      install_records: [],
      tokens: [],
      source: { kind: 'managed', has_snapshot: false, has_unsynced_changes: false, uses_snapshot_for_install: true },
    };
    stubApi([
      { match: (url, init) => url.includes('/api/domain-projects') && (!init?.method || init.method === 'GET') && !url.includes('/proj_1'), reply: () => ({ projects: [], count: 0 }) },
    ]);
    await render({ active: 'domains-projects' });
    expect(container!.querySelector('.domains-project-empty')).toBeTruthy();
    for (const label of ['交给开发智能体', '从领域包模板新建', '安装已有包', '导入 OWL']) {
      expect(container!.textContent).toContain(label);
    }

    // 有项目卡
    act(() => root!.unmount());
    root = createRoot(container!);
    stubApi([
      { match: (url) => url.endsWith('/api/domain-projects?include_archived=true'), reply: () => ({ projects: [projectSummary], count: 1 }) },
      { match: (url) => url.endsWith('/api/domain-projects/proj_1'), reply: () => projectDetail },
    ]);
    await render({ active: 'domains-projects' });
    const card = container!.querySelector('.domain-project-card')!;
    expect(card.textContent).toContain('演示项目');
    expect(card.textContent).toContain('待修复');
    expect(card.textContent).toContain('coder-1');
    expect(card.textContent).toContain('是');
    const open = [...card.querySelectorAll<HTMLButtonElement>('button')].find((b) => b.textContent?.trim() === '进入项目')!;
    await act(async () => { open.click(); });
    await flush();
    const drawer = container!.querySelector<HTMLElement>('.domain-project-drawer')!;
    expect(drawer).toBeTruthy();
    // #706 / #708：needs_fix 默认落在「验收」，七阶段导航为 tablist
    expect([...drawer.querySelectorAll('[role="tablist"] [role="tab"] .domain-stage-name')].map((n) => n.textContent))
      .toEqual(['资料', '目标', '交接', '开发', '验收', '发布', '记录']);
    expect(activeStageLabel(drawer)).toBe('验收');
    expect(drawer.textContent).toContain('产物与自动检查');
    expect(drawer.textContent).toContain('审核依据');
    expect(drawer.textContent).toContain('人工审核');
    expect(drawer.textContent).toContain('缺少 __init__.py');
    expect(drawer.textContent).toContain('补 __init__.py');

    // #708：「资料」与「目标」是两个独立阶段
    await openStage(drawer, '资料');
    for (const title of ['资料快照', '资料正文']) {
      expect(drawer.textContent).toContain(title);
    }
    expect(drawer.textContent).not.toContain('项目目标 · 这个包要做什么');
    expect(drawer.textContent).not.toContain('缺少 __init__.py');
    await openStage(drawer, '目标');
    for (const title of ['项目目标 · 这个包要做什么', '团队模式', '项目来源']) {
      expect(drawer.textContent).toContain(title);
    }
    expect(drawer.textContent).not.toContain('资料快照');
    expect(drawer.textContent).not.toContain('缺少 __init__.py');

    // 交接阶段：访问凭证（AGENT_TOKEN）与任务包
    await openStage(drawer, '交接');
    for (const title of ['访问凭证', 'AGENT_TOKEN', '任务包与开发提示']) {
      expect(drawer.textContent).toContain(title);
    }
    expect(drawer.textContent).toContain('P0 只做契约校验');
  });

  it('导入本体：独立分组显示只读标识 / 原始文件名 / 统计与操作；创建项目调用 from-imported', async () => {
    const fetchMock = stubApi([
      {
        match: (url) => url.endsWith('/api/ontology/workspaces'),
        reply: () => ({
          current: 'ws_1',
          workspaces: [{
            id: 'ws_1', display_name: '导入样例', original_filename: 'sample.owl',
            imported_at: '2026-12-18T01:00:00+00:00', current: true, source_bytes: 123,
            cq_cases: 3, runs: 2, audit_lines: 1, metrics_lines: 0, training_log_lines: 0,
          }],
        }),
      },
      {
        match: (url, init) => url.endsWith('/api/domain-projects/from-imported/ws_1') && init?.method === 'POST',
        reply: () => ({ id: 'proj_new', name: '导入样例 领域包', status: 'brief_ready' }),
      },
    ]);
    await render({ active: 'domains-imported' });
    const table = container!.querySelector('.domains-table')!;
    expect(table.textContent).toContain('导入样例');
    expect(table.textContent).toContain('sample.owl');
    expect(table.textContent).toContain('只读副本');
    expect(table.textContent).toContain('当前');
    expect(table.textContent).toContain('3 题 / 2 次');
    const exportLink = table.querySelector<HTMLAnchorElement>('a[download]')!;
    expect(exportLink.getAttribute('href')).toBe('/api/ontology/workspaces/ws_1/source');
    const create = [...table.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.includes('以此为起点创建领域包项目'))!;
    await act(async () => { create.click(); });
    await flush();
    // #686：先打开可选资料快照弹窗，再确认创建项目
    const modal = container!.querySelector<HTMLElement>('[aria-label="从导入本体创建领域包项目"]')!;
    expect(modal).toBeTruthy();
    expect(modal.textContent).toContain('资料快照文件（可选');
    const confirm = [...modal.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim() === '创建项目')!;
    await act(async () => { confirm.click(); });
    await flush();
    expect(fetchMock.mock.calls.some((call) => String(call[0]).includes('/api/domain-projects/from-imported/ws_1'))).toBe(true);
    expect(window.location.hash).toContain('#/domains/projects?project=proj_new');
  });

  it('#695 开发规范：顶部入口打开弹窗（开发提示 / _minimal 下载 / 兼容矩阵 / P0 边界），4 Tab 无「契约与模板」', async () => {
    stubApi([
      { match: (url) => url.endsWith('/api/domains'), reply: () => DOMAIN_INFO },
      {
        match: (url) => url.endsWith('/api/authoring/contract'),
        reply: () => ({
          contract_version: '1', plugin_api: '2',
          dev_prompt: '开发提示：P0 只做契约校验',
          validation_scope: 'P0 只做契约校验（installable / fix）；T1–T6 gate 属 P1。',
        }),
      },
      {
        match: (url) => url.endsWith('/api/authoring/templates'),
        reply: () => ({ templates: [{ id: '_minimal', name: '最小领域包模板' }], _minimal: { id: '_minimal', files: { '__init__.py': 'NAME = "minimal"', 'guide.json': '{}' } } }),
      },
      {
        match: (url) => url.endsWith('/api/authoring/compat'),
        reply: () => ({
          plugin_api: '2', guide_versions: ['1'], python: '>=3.10', p0_scope: 'P0 只做契约校验',
          matrix: [{ component: '领域包契约', supported: 'PLUGIN_API=2', required: 'NAME', notes: '导入边界' }],
        }),
      },
    ]);
    await render({ active: 'domains-installed' });
    const tabs = [...container!.querySelectorAll<HTMLButtonElement>('.domains-tabs [role="tab"]')];
    expect(tabs.map((tab) => tab.textContent)).toEqual(['已安装', '开发中', '导入本体', '安装记录 / 审计']);
    expect(container!.querySelector('.domains-tabs')?.textContent).not.toContain('契约与模板');
    expect(container!.querySelector('.page-header-sub')?.textContent).toBe('已安装 / 开发中 / 导入本体 / 安装记录');
    expect(container!.querySelector('.page-header-sub')?.textContent).not.toContain('契约与模板');
    // 顶部只保留一个「安装领域包」主入口
    expect([...container!.querySelectorAll<HTMLButtonElement>('button')].filter((b) => b.textContent?.trim() === '安装领域包')).toHaveLength(1);
    const devBtn = container!.querySelector<HTMLButtonElement>('button[aria-label="开发规范"]')!;
    expect(devBtn).toBeTruthy();
    await act(async () => { devBtn.click(); });
    await flush();
    const modal = container!.querySelector<HTMLElement>('[aria-label="领域包开发规范"]')!;
    expect(modal).toBeTruthy();
    expect(modal.textContent).toContain('P0 只做契约校验');
    expect(modal.textContent).toContain('开发提示：P0 只做契约校验');
    expect(modal.textContent).not.toContain('domain check --all');
    const download = modal.querySelector<HTMLAnchorElement>('a[download="_minimal.zip"]')!;
    expect(download.getAttribute('href')).toBe('/api/authoring/templates/_minimal');
    expect(modal.textContent).toContain('领域包契约');
    const copy = [...modal.querySelectorAll<HTMLButtonElement>('button')].find((b) => b.textContent?.trim() === '复制通用契约提示')!;
    await act(async () => { copy.click(); });
    await flush();
    expect(navigator.clipboard.writeText).toHaveBeenCalledWith('开发提示：P0 只做契约校验');
    expect(modal.textContent).toContain('内容已复制');
    const close = modal.querySelector<HTMLButtonElement>('button[aria-label="关闭开发规范"]')!;
    await act(async () => { close.click(); });
    expect(container!.querySelector('[aria-label="领域包开发规范"]')).toBeFalsy();
  });

  it('#756 安装记录：只请求一页服务端审计，空态显示「暂无记录」', async () => {
    const fetchMock = stubApi([
      {
        match: (url) => url.includes('/api/domain-projects/audit'),
        reply: () => ({
          entries: [{ id: 'a1', timestamp: '2026-12-18T01:00:00+00:00', action: 'install.success', package: 'agent_task', version: '1.0.0', actor: 'admin', checksum: 'abcdef0123456789', backup_id: 'bk1', result: 'success', error: null }],
          total: 1, limit: 20, offset: 0,
        }),
      },
      { match: (url) => url.endsWith('/api/domains/agent_task/audit'), reply: () => ({ package: 'agent_task', entries: [] }) },
    ]);
    await render({ active: 'domains-audit' });
    const table = container!.querySelector('.domains-audit-table')!;
    expect(table.textContent).toContain('安装成功');
    expect(table.textContent).toContain('agent_task');
    expect(table.textContent).toContain('1.0.0');
    expect(table.textContent).toContain('bk1');
    const checksumCode = table.querySelector<HTMLElement>('code[title="abcdef0123456789"]')!;
    expect(checksumCode.textContent).toBe('abcdef012345…');
    expect(table.querySelector('.audit-cell-ellipsis[title="agent_task"]')?.textContent).toBe('agent_task');
    expect(table.querySelector('.audit-cell-ellipsis[title="admin"]')?.textContent).toBe('admin');
    expect(table.querySelector('.audit-cell-nowrap .badge')?.textContent).toBe('success');
    // 单请求：不再拉 /api/domains 与各领域 /audit，也不做客户端合并
    const urls = fetchMock.mock.calls.map((call) => String(call[0]));
    expect(urls).toHaveLength(1);
    expect(urls[0]).toContain('/api/domain-projects/audit?limit=20&offset=0');
    expect(urls.some((url) => url.endsWith('/audit') && url.includes('/api/domains/'))).toBe(false);

    act(() => root!.unmount());
    root = createRoot(container!);
    stubApi([
      { match: (url) => url.includes('/api/domain-projects/audit'), reply: () => ({ entries: [], total: 0, limit: 20, offset: 0 }) },
    ]);
    await render({ active: 'domains-audit' });
    expect(container!.textContent).toContain('暂无记录');
  });

  it('#756 审计表格：翻页只发一次请求、页码与总数正确、包名过滤重置页码', async () => {
    const all = Array.from({ length: 120 }, (_, index) => ({
      id: `a${index}`,
      timestamp: new Date(Date.UTC(2026, 11, 20, 12, 0, 0) - index * 1000).toISOString(),
      action: 'install.success',
      package: index >= 117 ? 'pkg_b' : 'pkg_a',
      version: `v${index}`,
      actor: 'admin',
      result: 'success',
    }));
    const fetchMock = stubApi([
      {
        match: (url) => url.includes('/api/domain-projects/audit'),
        reply: (url) => {
          const parsed = new URL(url, 'http://localhost');
          const limit = Number(parsed.searchParams.get('limit') || '20');
          const offset = Number(parsed.searchParams.get('offset') || '0');
          const pkg = parsed.searchParams.get('package') || '';
          const filtered = pkg ? all.filter((entry) => entry.package === pkg) : all;
          return { entries: filtered.slice(offset, offset + limit), total: filtered.length, limit, offset };
        },
      },
    ]);
    await render({ active: 'domains-audit' });

    let table = container!.querySelector('table.domains-audit-table')!;
    expect(table.querySelectorAll('tbody tr')).toHaveLength(20);
    expect(table.textContent).toContain('v0');
    expect(table.textContent).not.toContain('v20');
    let pager = container!.querySelector('.domains-pager')!;
    expect(pager.textContent).toContain('共 120 条');
    expect(pager.textContent).toContain('第 1 / 6 页');
    expect(pager.textContent).toContain('每页 20 条');
    const prevButton = () => [...container!.querySelectorAll<HTMLButtonElement>('.domains-pager button')]
      .find((button) => button.textContent?.trim() === '上一页')!;
    const nextButton = () => [...container!.querySelectorAll<HTMLButtonElement>('.domains-pager button')]
      .find((button) => button.textContent?.trim() === '下一页')!;
    expect(prevButton().disabled).toBe(true);
    expect(nextButton().disabled).toBe(false);
    expect(fetchMock.mock.calls).toHaveLength(1);

    // 下一页：只发一次 offset=20 的请求，条目与第 1 页不重复
    await act(async () => { nextButton().click(); });
    await flush();
    expect(fetchMock.mock.calls).toHaveLength(2);
    const page2 = new URL(String(fetchMock.mock.calls[1][0]), 'http://localhost');
    expect(page2.searchParams.get('limit')).toBe('20');
    expect(page2.searchParams.get('offset')).toBe('20');
    table = container!.querySelector('table.domains-audit-table')!;
    expect(table.querySelectorAll('tbody tr')).toHaveLength(20);
    expect(table.textContent).toContain('v20');
    expect(table.textContent).not.toContain('v19');
    pager = container!.querySelector('.domains-pager')!;
    expect(pager.textContent).toContain('第 2 / 6 页');
    expect(prevButton().disabled).toBe(false);

    // 包名过滤：>=400 之后不存在的记录也能翻到（此处验证过滤与页码收窄）
    const filterInput = container!.querySelector<HTMLInputElement>('input[aria-label="按包名筛选审计"]')!;
    const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!;
    await act(async () => {
      setter.call(filterInput, 'pkg_b');
      filterInput.dispatchEvent(new Event('input', { bubbles: true }));
    });
    await flush();
    await act(async () => {
      container!.querySelector<HTMLButtonElement>('.domains-audit-filter button[type="submit"]')!.click();
    });
    await flush();
    const filteredUrl = new URL(String(fetchMock.mock.calls[fetchMock.mock.calls.length - 1][0]), 'http://localhost');
    expect(filteredUrl.searchParams.get('package')).toBe('pkg_b');
    expect(filteredUrl.searchParams.get('offset')).toBe('0');
    table = container!.querySelector('table.domains-audit-table')!;
    expect(table.querySelectorAll('tbody tr')).toHaveLength(3);
    expect(table.textContent).toContain('v117');
    expect(table.textContent).toContain('v119');
    expect(table.textContent).not.toContain('v116');
    pager = container!.querySelector('.domains-pager')!;
    expect(pager.textContent).toContain('共 3 条');
    expect(pager.textContent).toContain('第 1 / 1 页');
    expect(nextButton().disabled).toBe(true);
  });

  it('安装向导：上传 zip → 自动项目 → 校验报告（fix 可下载 / installable 可批准安装）', async () => {
    let validationCount = 0;
    const fetchMock = stubApi([
      {
        match: (url, init) => url.endsWith('/api/domain-projects') && init?.method === 'POST',
        reply: () => ({ id: 'proj_inst', name: 'pkg（上传安装）', status: 'draft' }),
      },
      {
        match: (url) => url.endsWith('/api/domain-projects/proj_inst/artifacts'),
        reply: () => ({
          artifact_seq: 1, filename: 'pkg.zip', size: 10, sha256: 'x', checksum: 'cs',
          content_id: 'sha256:cs', submitted_by: 'local-admin', submitted_at: '2026-12-18T01:00:00+00:00',
        }),
      },
      {
        match: (url) => url.endsWith('/api/domain-projects/proj_inst/validate'),
        reply: () => {
          validationCount += 1;
          return validationCount === 1
            ? {
                ok: false, status: 'fix', artifact_seq: 1, checksum: 'cs', content_id: 'sha256:cs',
                package_name: 'demo', checks: [{ name: 'contract', ok: false, detail: '缺 __init__.py' }],
                errors: ['缺 __init__.py'], fixes: ['补 __init__.py'], validated_by: 'local-admin',
                validated_at: '2026-12-18T01:00:00+00:00',
              }
            : {
                ok: true, status: 'installable', artifact_seq: 1, checksum: 'cs', content_id: 'sha256:cs',
                package_name: 'demo', checks: [{ name: 'contract', ok: true, detail: '契约校验通过' }],
                errors: [], fixes: [], validated_by: 'local-admin', validated_at: '2026-12-18T01:00:00+00:00',
              };
        },
      },
      {
        match: (url) => url.endsWith('/api/domain-projects/proj_inst/reviews'),
        reply: () => ({ review_id: 'rev_1', artifact_seq: 1, decision: 'approve', comment: '', reviewed_by: 'local-admin', created_at: '2026-12-18T01:00:00+00:00' }),
      },
      {
        match: (url) => url.endsWith('/api/domain-projects/proj_inst/releases'),
        reply: () => ({ version: '1.0.0', domain: 'demo', status: 'active' }),
      },
      {
        match: (url) => url.endsWith('/api/domain-projects/proj_inst/releases/1.0.0/install'),
        reply: () => ({
          ok: true, recorded: true, activated: false, idempotent: false,
          name: 'demo', release_version: '1.0.0', checksum: 'cs',
          install_record_id: 'inst_1', content_id: 'sha256:cs',
        }),
      },
    ]);
    const onInstalled = vi.fn();
    act(() => {
      root!.render(<DomainInstallModal onClose={() => {}} onInstalled={onInstalled} />);
    });
    const input = container!.querySelector<HTMLInputElement>('input[type="file"]')!;
    const file = new File(['zip-bytes'], 'pkg.zip', { type: 'application/zip' });
    await act(async () => {
      Object.defineProperty(input, 'files', { value: [file], configurable: true });
      input.dispatchEvent(new Event('change', { bubbles: true }));
    });
    const clickButton = async (text: string) => {
      const btn = [...container!.querySelectorAll<HTMLButtonElement>('button')].find((b) => b.textContent?.trim() === text)!;
      await act(async () => { btn.click(); });
      await flush();
    };
    await clickButton('上传并校验');
    expect(container!.querySelector('.domain-install-report')?.textContent).toContain('fix');
    expect(container!.querySelector('.domain-install-report')?.textContent).toContain('补 __init__.py');
    expect(container!.textContent).toContain('下载报告');
    expect([...container!.querySelectorAll<HTMLButtonElement>('button')].some((b) => b.textContent?.trim() === '批准并安装')).toBe(false);

    // 重新校验返回 installable → 可批准并创建安装记录（不替换运行态）
    await clickButton('重新校验');
    expect(container!.querySelector('.domain-install-report')?.textContent).toContain('installable');
    await clickButton('批准并创建安装记录');
    expect(container!.textContent).toContain('安装记录已创建：1.0.0');
    expect(container!.textContent).toContain('inst_1');
    expect(container!.textContent).toContain('待激活');
    expect(container!.textContent).toContain('尚未替换运行态 domains/');
    expect(container!.textContent).not.toContain('安装成功');
    expect(container!.textContent).toContain('checksum');
    expect(onInstalled).toHaveBeenCalled();
    const urls = fetchMock.mock.calls.map((call) => `${String(call[0])} ${(call[1] as RequestInit | undefined)?.method || 'GET'}`);
    expect(urls.some((u) => u.includes('/api/domain-projects proj') || (u.includes('/api/domain-projects') && u.endsWith('POST')))).toBe(true);
    expect(urls.some((u) => u.includes('/releases/1.0.0/install') && u.endsWith('POST'))).toBe(true);
  });

  it('#686 新建项目向导可选择上传资料 / 从当前领域引用，项目详情资料阶段支持正文 / 上传 / 引用 / 证据跳转', async () => {
    const material = {
      material_id: 'mat_0001', file_id: 'mat_0001', filename: '制度.docx', format: 'docx', ext: 'docx',
      track: 'convert', sha256: 'a'.repeat(64), size: 100, convert_status: 'converted', chars: 20,
      tags: ['制度'], referenced_by: [], origin: { kind: 'domain', domain: 'agent_task', source_material_id: 'mat_0001' },
      snapshot_path: 'input/materials/raw/mat_0001.docx',
    };
    const projectSummary = {
      id: 'proj_mat', name: '资料项目', status: 'approved', archived: false, dev_agent: '',
      package_name: 'mat_pkg', source_kind: 'managed', updated_at: '2026-12-18T02:00:00+00:00',
      pending_human: false, artifact_seq: 1, current_artifact_seq: 1, approved_artifact_seq: 1,
      installed_version: null,
    };
    const evidence = [{
      kind: 'material', material_id: 'mat_0001', sha256: 'a'.repeat(64),
      locator: '第 1 段', quote: '原文摘录',
    }];
    const projectDetail = {
      ...projectSummary,
      brief: {
        goal: '资料驱动', scope: [], non_goals: [], cqs: [], terms: [], examples: [], rules_source: '',
        acceptance: [], materials: ['mat_0001'], materials_policy: { require_citations: true, allow_supplement: false },
      },
      task_packet: null,
      artifacts: [],
      validation: null,
      reviews: [{
        review_id: 'rev_1', artifact_seq: 1, decision: 'approve', comment: '证据齐全',
        evidence, reviewed_by: 'local-admin', created_at: '2026-12-18T02:00:00+00:00',
      }],
      releases: [],
      timeline: [],
      install_records: [],
      tokens: [],
      source: { kind: 'managed', has_snapshot: false, has_unsynced_changes: false, uses_snapshot_for_install: true },
      materials: {
        project_id: 'proj_mat', count: 1, total: 1, materials_id: 'sha256:m1', materials: [material],
      },
    };
    const fetchMock = stubApi([
      { match: (url) => url.endsWith('/api/domain-projects?include_archived=true'), reply: () => ({ projects: [projectSummary], count: 1 }) },
      { match: (url) => url.endsWith('/api/domain-projects/proj_mat'), reply: () => projectDetail },
      {
        match: (url) => url.includes('/api/domain-projects/proj_mat/materials/mat_0001/content'),
        reply: () => ({
          project_id: 'proj_mat', material_id: 'mat_0001', file_id: 'mat_0001', format: 'docx',
          track: 'convert', convert_status: 'converted', chars: 6, source: 'md',
          content: '制度正文内容', material,
        }),
      },
      {
        match: (url, init) => url.endsWith('/api/domain-projects/proj_mat') && init?.method === 'PATCH',
        reply: () => projectDetail,
      },
      {
        match: (url, init) => url.endsWith('/api/domain-projects/proj_mat/materials') && init?.method === 'POST',
        reply: () => ({ project_id: 'proj_mat', material, duplicate: false, materials_id: 'sha256:m1' }),
      },
      { match: (url) => url.endsWith('/api/domains'), reply: () => DOMAIN_INFO },
      {
        match: (url) => url.endsWith('/api/domains/current/materials'),
        reply: () => ({
          domain: 'agent_task', epoch: 'e1', count: 2, total: 2,
          materials: [
            { ...material, file_id: 'mat_0001', filename: '制度.docx' },
            { ...material, file_id: 'mat_0002', filename: '术语.txt', format: 'txt', tags: [] },
          ],
        }),
      },
      {
        match: (url, init) => url.endsWith('/api/domain-projects/proj_mat/materials/from-domain') && init?.method === 'POST',
        reply: () => ({
          project_id: 'proj_mat', domain: 'agent_task', count: 1,
          copied: [{ ...material, material_id: 'mat_0002', file_id: 'mat_0002', filename: '术语.txt' }],
          materials_id: 'sha256:m2',
        }),
      },
      {
        match: (url, init) => url.endsWith('/api/domain-projects/proj_mat/reviews') && init?.method === 'POST',
        reply: () => ({
          review_id: 'rev_2', artifact_seq: 1, decision: 'approve', comment: '',
          evidence, reviewed_by: 'local-admin', created_at: '2026-12-18T02:00:00+00:00',
        }),
      },
    ]);
    await render({ active: 'domains-projects', projectId: 'proj_mat' });
    const drawer = container!.querySelector<HTMLElement>('.domain-project-drawer')!;
    expect(drawer).toBeTruthy();
    // #706：approved 默认落在「发布」；切到「验收」人工审核区，证据可跳到项目资料正文
    expect(activeStageLabel(drawer)).toBe('发布');
    await openStage(drawer, '验收');
    const jump = [...drawer.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim() === '查看资料正文')!;
    expect(jump).toBeTruthy();
    await act(async () => { jump.click(); });
    await flush();
    expect(fetchMock.mock.calls.some((call) => String(call[0]).includes('/materials/mat_0001/content'))).toBe(true);
    // #706 / #708：跳转后切到「资料」阶段并选中资料正文
    expect(activeStageLabel(drawer)).toBe('资料');
    expect(drawer.querySelector('.domain-material-content')?.textContent).toContain('制度正文内容');

    // 资料阶段：资料清单 / 来源 / 引用 / 正文
    expect(drawer.textContent).toContain('sha256:m1');
    expect(drawer.textContent).toContain('当前领域 agent_task / mat_0001');
    expect(drawer.textContent).toContain('引用：mat_0001');

    // 移出 / 加入引用 → PATCH brief.materials
    const toggleRef = [...drawer.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim() === '移出引用')!;
    await act(async () => { toggleRef.click(); });
    await flush();
    const patchCall = fetchMock.mock.calls.find((call) => (call[1] as RequestInit | undefined)?.method === 'PATCH')!;
    expect(JSON.parse(String((patchCall[1] as RequestInit).body))).toMatchObject({ brief: { materials: [] } });

    // 上传资料
    const fileInput = drawer.querySelector<HTMLInputElement>('.domain-project-materials input[type="file"]')!;
    const file = new File(['hello'], '新资料.txt', { type: 'text/plain' });
    await act(async () => {
      Object.defineProperty(fileInput, 'files', { value: [file], configurable: true });
      fileInput.dispatchEvent(new Event('change', { bubbles: true }));
    });
    const uploadBtn = [...drawer.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim() === '上传资料')!;
    await act(async () => { uploadBtn.click(); });
    await flush();
    expect(fetchMock.mock.calls.some((call) => (call[1] as RequestInit | undefined)?.method === 'POST'
      && String(call[0]).endsWith('/api/domain-projects/proj_mat/materials'))).toBe(true);

    // 从当前领域引用
    const fromDomainBtn = [...drawer.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim() === '从当前领域引用')!;
    await act(async () => { fromDomainBtn.click(); });
    await flush();
    const checkbox = drawer.querySelector<HTMLInputElement>('.domain-domain-materials input[type="checkbox"]')!;
    await act(async () => { checkbox.click(); });
    const copyBtn = [...drawer.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.includes('引用所选资料（1）'))!;
    await act(async () => { copyBtn.click(); });
    await flush();
    expect(fetchMock.mock.calls.some((call) => (call[1] as RequestInit | undefined)?.method === 'POST'
      && String(call[0]).endsWith('/api/domain-projects/proj_mat/materials/from-domain'))).toBe(true);
  });

  it('#686 新建项目向导提供「暂不添加 / 上传资料 / 从当前领域引用」三种资料方式', async () => {
    stubApi([
      { match: (url) => url.endsWith('/api/domain-projects?include_archived=true'), reply: () => ({ projects: [], count: 0 }) },
      { match: (url) => url.endsWith('/api/domains'), reply: () => DOMAIN_INFO },
      { match: (url) => url.endsWith('/api/domains/current/materials'), reply: () => ({ domain: 'agent_task', epoch: 'e', count: 0, total: 0, materials: [] }) },
    ]);
    await render({ active: 'domains-projects' });
    const newBtn = [...container!.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim() === '新建项目')!;
    await act(async () => { newBtn.click(); });
    const modal = container!.querySelector<HTMLElement>('[aria-label="新建领域包项目"]')!;
    const mode = modal.querySelector<HTMLSelectElement>('select[aria-label="项目资料方式"]')!;
    expect([...mode.options].map((o) => o.textContent)).toEqual(['暂不添加资料', '上传资料（可多选）', '从当前领域引用只读快照']);
    await act(async () => {
      const setter = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value')!.set!;
      setter.call(mode, 'upload');
      mode.dispatchEvent(new Event('change', { bubbles: true }));
    });
    await flush();
    expect(modal.querySelector<HTMLInputElement>('input[type="file"][multiple]')).toBeTruthy();
  });
});

describe('方案 v0.9 增量（#689 / #690 / #691 / #692）', () => {
  const baseProject = (overrides: Record<string, unknown> = {}) => ({
    id: 'proj_v09',
    name: 'v0.9 项目',
    status: 'approved',
    archived: false,
    dev_agent: 'coder',
    package_name: 'v09_pkg',
    source_kind: 'managed',
    updated_at: '2026-12-19T02:00:00+00:00',
    pending_human: false,
    artifact_seq: 1,
    current_artifact_seq: 1,
    approved_artifact_seq: 1,
    installed_version: null,
    brief: { goal: '目标', scope: [], non_goals: [], cqs: [], terms: [], examples: [], rules_source: '', acceptance: [] },
    task_packet: null,
    artifacts: [],
    validation: null,
    reviews: [],
    releases: [],
    timeline: [],
    install_records: [],
    activate_records: [],
    tokens: [],
    source: { kind: 'managed', has_snapshot: false, has_unsynced_changes: false, uses_snapshot_for_install: true },
    team_template: 'light',
    team_template_source: 'recommended',
    team_template_locked_at: null,
    ...overrides,
  });

  const buildTeam = (overrides: Record<string, unknown> = {}) => ({
    project_id: 'proj_v09',
    team_id: 'team_1',
    team_template: 'light',
    team_template_label: '轻量',
    team_template_source: 'recommended',
    team_template_locked_at: null,
    compliance_required: false,
    template_options: [
      { key: 'light', label: '轻量', p1_only: false, active: true },
      { key: 'standard', label: '标准', p1_only: true, active: false },
      { key: 'strict', label: '严格', p1_only: true, active: false },
    ],
    roles: [
      { key: 'knowledge', label: '知识获取', agent: '通用开发智能体', agent_id: 'team_1-agent-1', session: 'session-1', session_id: 's1', token_id: null, token_mask: null, merged: true, self_review: false, last_role_run: null },
      { key: 'modeling', label: '本体建模', agent: '通用开发智能体', agent_id: 'team_1-agent-1', session: 'session-1', session_id: 's1', token_id: null, token_mask: null, merged: true, self_review: false, last_role_run: null },
      { key: 'evidence', label: '证据整理', agent: '通用开发智能体', agent_id: 'team_1-agent-1', session: 'session-1', session_id: 's1', token_id: null, token_mask: null, merged: true, self_review: false, last_role_run: null },
      { key: 'quality', label: '质检/复核', agent: '通用开发智能体', agent_id: 'team_1-agent-1', session: 'session-1', session_id: 's1', token_id: null, token_mask: null, merged: true, self_review: true, last_role_run: { status: 'completed', recorded_at: '2026-12-19T01:00:00+00:00' } },
      { key: 'question', label: '出题官', agent: '通用开发智能体', agent_id: 'team_1-agent-1', session: 'session-1', session_id: 's1', token_id: null, token_mask: null, merged: true, self_review: true, last_role_run: null },
      { key: 'training', label: '训练管家', agent: '通用开发智能体', agent_id: 'team_1-agent-1', session: 'session-1', session_id: 's1', token_id: null, token_mask: null, merged: true, self_review: false, last_role_run: null },
    ],
    sessions: [{ session_id: 's1', session: 'session-1', agent_id: 'team_1-agent-1', agent: '通用开发智能体', roles: ['knowledge'] }],
    tokens: [],
    tokens_masked: [],
    agent_count: 1,
    session_count: 1,
    token_count: 0,
    has_self_review: true,
    isolation: { agent_count: 1, session_count: 1, token_count: 0, token_granularity: '项目级（共享）', workspace: '共享项目工作区', concurrency: 1 },
    role_runs: [],
    can_edit: false,
    can_edit_reason: 'P0 只读：标准 / 严格切换属 P1',
    p1_can_edit: true,
    p1_locked_reason: null,
    p1_enabled: false,
    can_manage_p1: false,
    can_manage_reason: '当前为 P0 只读；标准 / 严格属 P1，需显式开启 ONTOLOGY_ENABLE_TEAM_P1=1。',
    ...overrides,
  });

  it('#689 项目页安装只生成记录，激活二次确认后才调用 activate', async () => {
    let detail: Record<string, unknown> = baseProject({
      releases: [{
        version: '1.0.0', domain: 'v09_pkg', status: 'available', installed: false,
        activated: false, install_recorded: false, pending_activation: false,
        package_zip_exists: true, created_at: '2026-12-19T01:00:00+00:00',
      }],
    });
    const fetchMock = stubApi([
      { match: (url) => url.endsWith('/api/domain-projects?include_archived=true'), reply: () => ({ projects: [detail], count: 1 }) },
      { match: (url) => url.endsWith('/api/domain-projects/proj_v09/team'), reply: () => buildTeam() },
      { match: (url, init) => url.endsWith('/api/domain-projects/proj_v09') && (!init?.method || init.method === 'GET'), reply: () => detail },
      {
        match: (url, init) => url.endsWith('/api/domain-projects/proj_v09/releases/1.0.0/install') && init?.method === 'POST',
        reply: () => {
          detail = {
            ...detail,
            status: 'installed',
            installed_version: '1.0.0',
            install_records: [{ id: 'inst_1', timestamp: '2026-12-19T01:10:00+00:00', action: 'install', actor: 'local-admin', version: '1.0.0', checksum: 'abc', result: 'success' }],
            releases: [{
              ...(detail.releases as Array<Record<string, unknown>>)[0],
              status: 'available', installed: false, activated: false,
              install_recorded: true, pending_activation: true,
            }],
          };
          return { ok: true, recorded: true, activated: false, idempotent: false, install_record_id: 'inst_1', release_version: '1.0.0', checksum: 'abc', content_id: 'sha256:abc' };
        },
      },
      {
        match: (url, init) => url.endsWith('/api/domain-projects/proj_v09/releases/1.0.0/activate') && init?.method === 'POST',
        reply: () => {
          detail = {
            ...detail,
            status: 'active',
            activated_version: '1.0.0',
            activate_records: [{ id: 'act_1', timestamp: '2026-12-19T01:20:00+00:00', action: 'activate', actor: 'local-admin', version: '1.0.0', backup_id: 'v09_pkg-bak', result: 'success' }],
            releases: [{
              ...(detail.releases as Array<Record<string, unknown>>)[0],
              status: 'current', installed: true, activated: true,
              install_recorded: true, pending_activation: false,
            }],
          };
          return { ok: true, activated: true, activate_record_id: 'act_1', release_version: '1.0.0', backup_id: 'v09_pkg-bak', health: { ok: true }, mcp_sync: { synced: true } };
        },
      },
    ]);
    await render({ active: 'domains-projects', projectId: 'proj_v09' });
    const drawer = container!.querySelector<HTMLElement>('.domain-project-drawer')!;
    expect(drawer).toBeTruthy();
    const installBtn = [...drawer.querySelectorAll<HTMLButtonElement>('button')].find((b) => b.textContent?.trim() === '安装')!;
    expect(installBtn).toBeTruthy();
    const activateBefore = [...drawer.querySelectorAll<HTMLButtonElement>('button')].find((b) => b.textContent?.trim() === '激活')!;
    expect(activateBefore.disabled).toBe(true);

    await act(async () => { installBtn.click(); });
    await flush();
    expect(fetchMock.mock.calls.some((call) => String(call[0]).endsWith('/releases/1.0.0/install') && (call[1] as RequestInit | undefined)?.method === 'POST')).toBe(true);
    expect(drawer.textContent).toContain('尚未替换运行态');
    expect(drawer.textContent).toContain('已安装待激活');
    // install 响应未包含 backup_id，激活前不能出现已激活提示
    expect(container!.textContent).not.toContain('已激活 release');

    const activateBtn = [...drawer.querySelectorAll<HTMLButtonElement>('button')].find((b) => b.textContent?.trim() === '激活')!;
    expect(activateBtn.disabled).toBe(false);
    await act(async () => { activateBtn.click(); });
    const modal = container!.querySelector<HTMLElement>('[aria-label="确认激活 release"]')!;
    expect(modal).toBeTruthy();
    expect(modal.textContent).toContain('备份当前运行的旧版本');
    expect(modal.textContent).toContain('替换运行态');
    expect(modal.textContent).toContain('可能短暂中断');
    expect(modal.textContent).toContain('失败会恢复旧领域并保留安装记录');
    // 二次确认前没有调用 activate
    expect(fetchMock.mock.calls.some((call) => String(call[0]).endsWith('/releases/1.0.0/activate'))).toBe(false);
    const confirmBtn = [...modal.querySelectorAll<HTMLButtonElement>('button')].find((b) => b.textContent?.trim() === '确认激活')!;
    await act(async () => { confirmBtn.click(); });
    await flush();
    expect(fetchMock.mock.calls.some((call) => String(call[0]).endsWith('/releases/1.0.0/activate') && (call[1] as RequestInit | undefined)?.method === 'POST')).toBe(true);
    expect(container!.querySelector('[aria-label="确认激活 release"]')).toBeFalsy();
    expect(container!.textContent).toContain('已激活 release 1.0.0');
    expect(container!.textContent).toContain('backup_id');
  });

  it('#689 包详情分别展示安装态 / 激活态：安装记录不显示 backup，激活记录显示 backup_id', async () => {
    const detail = {
      ...DOMAIN_DETAIL,
      current_release: '1.0.0',
      installed_version: '1.1.0',
      install_records: [
        { id: 'inst_2', timestamp: '2026-12-19T01:00:00+00:00', action: 'install', actor: 'local-admin', version: '1.1.0', checksum: 'def', result: 'success' },
      ],
      activate_records: [
        { id: 'act_1', timestamp: '2026-12-18T01:00:00+00:00', action: 'activate', actor: 'local-admin', version: '1.0.0', backup_id: 'agent_task-bak-1', result: 'success' },
        { id: 'act_2', timestamp: '2026-12-19T00:30:00+00:00', action: 'activate', actor: 'local-admin', version: '1.1.0', backup_id: null, result: 'failed', error: 'reload 失败' },
      ],
    };
    stubApi([
      { match: (url) => url.endsWith('/api/domains'), reply: () => DOMAIN_INFO },
      { match: (url) => url.endsWith('/api/domains/agent_task'), reply: () => detail },
      { match: (url) => url.endsWith('/api/auth/status'), reply: () => ({ mode: 'local', token_required: false, admin_token_configured: false, remote_mode: false }) },
    ]);
    await render();
    const row = container!.querySelector<HTMLTableRowElement>('tbody tr')!;
    await act(async () => { row.click(); });
    await flush();
    const drawer = container!.querySelector<HTMLElement>('.domain-drawer')!;
    expect(drawer.textContent).toContain('安装态 / 激活态');
    // #746：detail.name === info.current → 当前生效；不再误标「已激活」
    expect(drawer.textContent).toContain('当前生效');
    expect(drawer.textContent).toContain('不显示 backup（install 只记账）');
    expect(drawer.textContent).toContain('backup_id：agent_task-bak-1');
    expect(drawer.textContent).toContain('backup_id：（首次无旧版）');
    expect(drawer.textContent).toContain('reload 失败');
  });

  it('#690 包详情显示历史包名待认领与可认领项目，确认后调用 claim 并刷新', async () => {
    let claimed = false;
    const detail = () => ({
      ...DOMAIN_DETAIL,
      legacyClaim: !claimed,
      legacy_claim: !claimed,
      legacy_project_id: claimed ? null : 'dp_legacy_agent_task',
      claimable_projects: claimed ? [] : [{ id: 'proj_real', name: '真实开发项目', package_name: 'agent_task', status: 'approved' }],
    });
    const fetchMock = stubApi([
      { match: (url) => url.endsWith('/api/domains'), reply: () => DOMAIN_INFO },
      { match: (url) => url.endsWith('/api/domains/agent_task'), reply: () => detail() },
      { match: (url) => url.endsWith('/api/auth/status'), reply: () => ({ mode: 'local', token_required: false, admin_token_configured: false, remote_mode: false }) },
      {
        match: (url, init) => url.endsWith('/api/packages/agent_task/claim') && init?.method === 'POST',
        reply: () => {
          claimed = true;
          return { ok: true, package: 'agent_task', from_project_id: 'dp_legacy_agent_task', to_project_id: 'proj_real', owner_project_id: 'proj_real', legacy_claim: false };
        },
      },
    ]);
    await render();
    const row = container!.querySelector<HTMLTableRowElement>('tbody tr')!;
    await act(async () => { row.click(); });
    await flush();
    let drawer = container!.querySelector<HTMLElement>('.domain-drawer')!;
    expect(drawer.textContent).toContain('历史包名待认领');
    expect(drawer.textContent).toContain('dp_legacy_agent_task');
    const claimBtn = [...drawer.querySelectorAll<HTMLButtonElement>('button')].find((b) => b.textContent?.trim() === '认领历史包名')!;
    expect(claimBtn.disabled).toBe(false);
    await act(async () => { claimBtn.click(); });
    drawer = container!.querySelector<HTMLElement>('.domain-drawer')!;
    expect(drawer.textContent).toContain('真实开发项目');
    expect(drawer.textContent).toContain('合成项目留史但不再占用 owner，P0 不可撤销');
    const select = drawer.querySelector<HTMLSelectElement>('select[aria-label="认领目标项目"]')!;
    expect(select.value).toBe('proj_real');
    // 用原生 setter 触发一次变更，确保目标项目由选择框提供
    await act(async () => {
      const setter = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value')!.set!;
      setter.call(select, 'proj_real');
      select.dispatchEvent(new Event('change', { bubbles: true }));
    });
    const confirm = [...drawer.querySelectorAll<HTMLButtonElement>('button')].find((b) => b.textContent?.trim() === '确认认领')!;
    await act(async () => { confirm.click(); });
    await flush();
    const claimCall = fetchMock.mock.calls.find((call) => String(call[0]).endsWith('/api/packages/agent_task/claim'))!;
    expect(JSON.parse(String((claimCall[1] as RequestInit).body))).toEqual({ target_project_id: 'proj_real' });
    expect(container!.textContent).toContain('已认领历史包名');
    drawer = container!.querySelector<HTMLElement>('.domain-drawer')!;
    expect(drawer.textContent).not.toContain('历史包名待认领');
  });

  it('#690 非 ADMIN / 远程只读模式禁用认领按钮并说明原因', async () => {
    const detail = {
      ...DOMAIN_DETAIL,
      legacyClaim: true,
      legacy_claim: true,
      legacy_project_id: 'dp_legacy_agent_task',
      claimable_projects: [{ id: 'proj_real', name: '真实开发项目', package_name: 'agent_task', status: 'approved' }],
    };
    stubApi([
      { match: (url) => url.endsWith('/api/domains'), reply: () => DOMAIN_INFO },
      { match: (url) => url.endsWith('/api/domains/agent_task'), reply: () => detail },
      { match: (url) => url.endsWith('/api/auth/status'), reply: () => ({ mode: 'token', token_required: true, admin_token_configured: true, remote_mode: true }) },
    ]);
    await render();
    const row = container!.querySelector<HTMLTableRowElement>('tbody tr')!;
    await act(async () => { row.click(); });
    await flush();
    const drawer = container!.querySelector<HTMLElement>('.domain-drawer')!;
    const claimBtn = [...drawer.querySelectorAll<HTMLButtonElement>('button')].find((b) => b.textContent?.trim() === '认领历史包名')!;
    expect(claimBtn.disabled).toBe(true);
    expect(drawer.textContent).toContain('认领仅本机 ADMIN / ADMIN_TOKEN 可用');
  });

  it('#694 / #731 默认 team P0 只读：不渲染「团队设置 →」，折叠块摘要五项与语义说明可见', async () => {
    const detail = baseProject({ team_template: 'light', team_template_source: 'recommended', team_template_locked_at: null });
    stubApi([
      { match: (url) => url.endsWith('/api/domain-projects?include_archived=true'), reply: () => ({ projects: [detail], count: 1 }) },
      { match: (url) => url.endsWith('/api/domain-projects/proj_v09') , reply: () => detail },
      { match: (url) => url.endsWith('/api/domain-projects/proj_v09/team'), reply: () => buildTeam({ p1_enabled: false, can_manage_p1: false }) },
    ]);
    await render({ active: 'domains-projects', projectId: 'proj_v09' });
    const drawer = container!.querySelector<HTMLElement>('.domain-project-drawer')!;
    // #706 / #708：approved 默认落在「发布」，切到「目标」查看团队模式
    expect(activeStageLabel(drawer)).toBe('发布');
    await openStage(drawer, '目标');
    const card = drawer.querySelector<HTMLElement>('.domain-team-card')!;
    expect(card.textContent).toContain('团队模式（当前只读）');
    expect(card.textContent).toContain('团队模式决定这个项目由几个角色分工、是否自审、令牌如何隔离；它不影响外部智能体怎么接入（接入设置管这件事）。');
    // 折叠块摘要保留现有五项
    const collapse = card.querySelector<HTMLDetailsElement>('details.domain-team-collapse')!;
    expect(collapse).toBeTruthy();
    const summary = collapse.querySelector('summary')!;
    for (const text of ['当前模板', '轻量', 'Agent 数', 'session 数', '自审', '生效状态', '未锁定']) {
      expect(summary.textContent).toContain(text);
    }
    // can_manage_p1=false：不渲染团队设置入口
    expect([...card.querySelectorAll('button')].some((b) => b.textContent?.includes('团队设置'))).toBe(false);
    expect(container!.querySelector('[aria-label="团队设置"]')).toBeNull();
  });

  it('#694 / #731 非 ADMIN（gate 开启）只读且不渲染团队设置入口', async () => {
    const detail = baseProject({ team_template: 'light', team_template_source: 'recommended', team_template_locked_at: null });
    stubApi([
      { match: (url) => url.endsWith('/api/domain-projects?include_archived=true'), reply: () => ({ projects: [detail], count: 1 }) },
      { match: (url) => url.endsWith('/api/domain-projects/proj_v09'), reply: () => detail },
      {
        match: (url) => url.endsWith('/api/domain-projects/proj_v09/team'),
        reply: () => buildTeam({ p1_enabled: true, can_manage_p1: false, can_manage_reason: '仅 ADMIN 可发起 P1 团队变更；当前为只读身份。' }),
      },
    ]);
    await render({ active: 'domains-projects', projectId: 'proj_v09' });
    const drawer = container!.querySelector<HTMLElement>('.domain-project-drawer')!;
    await openStage(drawer, '目标');
    const card = drawer.querySelector<HTMLElement>('.domain-team-card')!;
    expect(card.textContent).toContain('团队模式（当前只读）');
    expect([...card.querySelectorAll('button')].some((b) => b.textContent?.includes('团队设置'))).toBe(false);
  });

  it('#691 P1 发起团队变更需二次确认并调用 PATCH；锁定后只能新建 team 记录（POST /teams）', async () => {
    let detail = baseProject({ team_template: 'light', team_template_source: 'recommended', team_template_locked_at: null });
    let team = buildTeam({ p1_enabled: true, can_manage_p1: true, can_manage_reason: null });
    const fetchMock = stubApi([
      { match: (url) => url.endsWith('/api/domain-projects?include_archived=true'), reply: () => ({ projects: [detail], count: 1 }) },
      { match: (url) => url.endsWith('/api/domain-projects/proj_v09'), reply: () => detail },
      { match: (url, init) => url.endsWith('/api/domain-projects/proj_v09/team') && (!init?.method || init.method === 'GET'), reply: () => team },
      {
        match: (url, init) => url.endsWith('/api/domain-projects/proj_v09/team') && init?.method === 'PATCH',
        reply: (_url, init) => {
          const body = JSON.parse(String(init?.body || '{}'));
          expect(body).toMatchObject({ team_template: 'standard', expected_locked_at: null });
          detail = { ...detail, team_template: 'standard', team_template_source: 'user_selected' };
          team = buildTeam({
            team_template: 'standard', team_template_label: '标准', team_template_source: 'user_selected',
            p1_enabled: true, can_manage_p1: true, can_manage_reason: null,
            agent_count: 3, session_count: 3, token_count: 3, has_self_review: true,
            tokens: [{ agent_id: 'team_1-agent-1', role_group: 'knowledge', token_id: 'tok_1', masked: 'oa_agent_…aaaa', actor: 'team:team_1:knowledge', expires_at: '2027-01-01T00:00:00+00:00' }],
            isolation: { agent_count: 3, session_count: 3, token_count: 3, token_granularity: '按 Agent 分组（3 组 token）', workspace: '按 Agent 分组隔离（3 个工作区）', concurrency: 3 },
          });
          return team;
        },
      },
      {
        match: (url, init) => url.endsWith('/api/domain-projects/proj_v09/teams') && init?.method === 'POST',
        reply: (_url, init) => {
          const body = JSON.parse(String(init?.body || '{}'));
          expect(body).toMatchObject({ team_template: 'standard', reason: 'P1 新建团队记录' });
          team = buildTeam({
            team_id: 'team_2', team_template: 'standard', team_template_source: 'user_selected',
            team_template_locked_at: null, p1_enabled: true, can_manage_p1: true, can_manage_reason: null,
            agent_count: 3, session_count: 3, token_count: 3,
            isolation: { agent_count: 3, session_count: 3, token_count: 3, token_granularity: '按 Agent 分组（3 组 token）', workspace: '按 Agent 分组隔离（3 个工作区）', concurrency: 3 },
          });
          return team;
        },
      },
    ]);
    await render({ active: 'domains-projects', projectId: 'proj_v09' });
    let drawer = container!.querySelector<HTMLElement>('.domain-project-drawer')!;
    await openStage(drawer, '目标');
    const openTeam = [...drawer.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim().startsWith('团队设置'))!;
    expect(openTeam.textContent).toContain('P1');
    await act(async () => { openTeam.click(); });
    await flush();
    let teamDrawer = container!.querySelector<HTMLElement>('[aria-label="团队设置"]')!;
    // #694：P1 显式开启后显示「P1 已启用（ADMIN）」，不再出现 P0 只读状态行
    expect(teamDrawer.textContent).toContain('P1 已启用（ADMIN）');
    expect(teamDrawer.textContent).not.toContain('P0 只读：是');
    expect(teamDrawer.textContent).not.toContain('当前为 P0 只读');
    const changeBtn = [...teamDrawer.querySelectorAll<HTMLButtonElement>('button')].find((b) => b.textContent?.trim() === '发起团队变更')!;
    expect(changeBtn).toBeTruthy();
    await act(async () => { changeBtn.click(); });
    const confirmPanel = teamDrawer.querySelector<HTMLElement>('[aria-label="确认团队变更"]')!;
    expect(confirmPanel).toBeTruthy();
    expect(confirmPanel.textContent).toContain('不会重跑已完成角色');
    expect(confirmPanel.textContent).toContain('切换前请再次确认');
    // 选择标准并确认
    const pickStandard = [...confirmPanel.querySelectorAll<HTMLButtonElement>('button')].find((b) => b.textContent?.startsWith('标准'))!;
    await act(async () => { pickStandard.click(); });
    const confirm = [...confirmPanel.querySelectorAll<HTMLButtonElement>('button')].find((b) => b.textContent?.trim() === '确认执行')!;
    await act(async () => { confirm.click(); });
    await flush();
    expect(fetchMock.mock.calls.some((call) => (call[1] as RequestInit | undefined)?.method === 'PATCH' && String(call[0]).endsWith('/api/domain-projects/proj_v09/team'))).toBe(true);
    teamDrawer = container!.querySelector<HTMLElement>('[aria-label="团队设置"]')!;
    expect(teamDrawer.textContent).toContain('已切换团队模板：标准');
    expect(teamDrawer.textContent).toContain('3 组 token');
    // #696：token 行优先显示 agent_id，同时保留 actor 兼容信息
    expect(teamDrawer.textContent).toContain('team_1-agent-1');
    expect(teamDrawer.textContent).toContain('oa_agent_…aaaa');
    expect(teamDrawer.textContent).toContain('actor team:team_1:knowledge');

    // 锁定后：PATCH 入口消失，只能新建 team 记录
    team = buildTeam({
      team_template: 'standard', team_template_source: 'user_selected',
      team_template_locked_at: '2026-12-19T03:00:00+00:00',
      p1_can_edit: false, p1_locked_reason: '已产生 RoleRun 锁定团队模板；必须 POST /teams 新建团队记录，不重跑已完成角色。',
      p1_enabled: true, can_manage_p1: true, can_manage_reason: null,
      agent_count: 3, session_count: 3, token_count: 3,
    });
    const refreshBtn = container!.querySelector<HTMLElement>('[aria-label="团队设置"]')!.querySelector<HTMLButtonElement>('button[aria-label="关闭团队设置"]')!;
    // 重新打开抽屉以读取锁定状态
    await act(async () => { refreshBtn.click(); });
    drawer = container!.querySelector<HTMLElement>('.domain-project-drawer')!;
    await act(async () => {
      [...drawer.querySelectorAll<HTMLButtonElement>('button')].find((b) => b.textContent?.trim().startsWith('团队设置'))!.click();
    });
    await flush();
    teamDrawer = container!.querySelector<HTMLElement>('[aria-label="团队设置"]')!;
    expect(teamDrawer.textContent).toContain('已产生 RoleRun · 团队模板锁定');
    expect(teamDrawer.textContent).toContain('必须 POST /teams 新建团队记录');
    expect([...teamDrawer.querySelectorAll<HTMLButtonElement>('button')].some((b) => b.textContent?.trim() === '发起团队变更')).toBe(false);
    const newBtn = [...teamDrawer.querySelectorAll<HTMLButtonElement>('button')].find((b) => b.textContent?.trim() === '新建团队记录')!;
    expect(newBtn).toBeTruthy();
    await act(async () => { newBtn.click(); });
    const newConfirm = teamDrawer.querySelector<HTMLElement>('[aria-label="确认团队变更"]')!;
    expect(newConfirm.textContent).toContain('保留旧记录');
    expect(newConfirm.textContent).toContain('不迁移');
    const newConfirmBtn = [...newConfirm.querySelectorAll<HTMLButtonElement>('button')].find((b) => b.textContent?.trim() === '确认执行')!;
    await act(async () => { newConfirmBtn.click(); });
    await flush();
    expect(fetchMock.mock.calls.some((call) => (call[1] as RequestInit | undefined)?.method === 'POST' && String(call[0]).endsWith('/api/domain-projects/proj_v09/teams'))).toBe(true);
    expect(container!.querySelector<HTMLElement>('[aria-label="团队设置"]')!.textContent).toContain('已新建团队记录：标准');
  });

  it('#695 新建项目弹窗与项目页复用同一份开发规范弹窗', async () => {
    const specRoutes = [
      { match: (url: string) => url.endsWith('/api/authoring/contract'), reply: () => ({ contract_version: '1', plugin_api: '2', dev_prompt: '开发规范提示', validation_scope: 'P0 只做契约校验' }) },
      { match: (url: string) => url.endsWith('/api/authoring/templates'), reply: () => ({ templates: [{ id: '_minimal', name: '最小领域包模板' }], _minimal: { id: '_minimal', files: { '__init__.py': 'NAME = "minimal"' } } }) },
      { match: (url: string) => url.endsWith('/api/authoring/compat'), reply: () => ({ plugin_api: '2', guide_versions: ['1'], python: '>=3.10', matrix: [{ component: '领域包契约', supported: 'PLUGIN_API=2', required: 'NAME', notes: '导入边界' }] }) },
    ];
    stubApi([
      { match: (url) => url.endsWith('/api/domain-projects?include_archived=true'), reply: () => ({ projects: [], count: 0 }) },
      ...specRoutes,
    ]);
    await render({ active: 'domains-projects' });
    const newBtn = [...container!.querySelectorAll<HTMLButtonElement>('button')].find((b) => b.textContent?.trim() === '新建项目')!;
    await act(async () => { newBtn.click(); });
    const createModal = container!.querySelector<HTMLElement>('[aria-label="新建领域包项目"]')!;
    const specBtn = [...createModal.querySelectorAll<HTMLButtonElement>('button')].find((b) => b.textContent?.trim() === '开发规范')!;
    expect(specBtn).toBeTruthy();
    await act(async () => { specBtn.click(); });
    await flush();
    const specModal = container!.querySelector<HTMLElement>('[aria-label="领域包开发规范"]')!;
    expect(specModal).toBeTruthy();
    expect(specModal.textContent).toContain('开发规范提示');
    expect(specModal.textContent).toContain('领域包契约');
    // 关闭开发规范后新建项目弹窗仍在
    await act(async () => { specModal.querySelector<HTMLButtonElement>('button[aria-label="关闭开发规范"]')!.click(); });
    expect(container!.querySelector('[aria-label="新建领域包项目"]')).toBeTruthy();

    // 项目页同样能打开同一份开发规范
    act(() => root!.unmount());
    root = createRoot(container!);
    const detail = baseProject();
    stubApi([
      { match: (url) => url.endsWith('/api/domain-projects?include_archived=true'), reply: () => ({ projects: [detail], count: 1 }) },
      { match: (url) => url.endsWith('/api/domain-projects/proj_v09'), reply: () => detail },
      { match: (url) => url.endsWith('/api/domain-projects/proj_v09/team'), reply: () => buildTeam() },
      ...specRoutes,
    ]);
    await render({ active: 'domains-projects', projectId: 'proj_v09' });
    const drawer = container!.querySelector<HTMLElement>('.domain-project-drawer')!;
    // #706：开发规范入口只在「交接」阶段的任务包卡片头部
    expect([...drawer.querySelectorAll<HTMLButtonElement>('button')].some((b) => b.textContent?.trim() === '开发规范')).toBe(false);
    await openStage(drawer, '交接');
    const projectSpecBtn = [...drawer.querySelectorAll<HTMLButtonElement>('button')].find((b) => b.textContent?.trim() === '开发规范')!;
    expect(projectSpecBtn).toBeTruthy();
    await act(async () => { projectSpecBtn.click(); });
    await flush();
    const projectSpecModal = container!.querySelector<HTMLElement>('[aria-label="领域包开发规范"]')!;
    expect(projectSpecModal).toBeTruthy();
    expect(projectSpecModal.textContent).toContain('开发规范提示');
    expect(projectSpecModal.textContent).toContain('下载 _minimal 模板');
  });

  it('#696 项目页 AGENT_TOKEN 列表优先显示 agent_id，旧 token 回落 actor', async () => {
    const detail = baseProject({
      tokens: [
        {
          token_id: 'tok_1', project_id: 'proj_v09', actor: 'team:team_1:knowledge',
          agent_id: 'team_1-agent-1', role_group: 'knowledge', created_at: '2026-12-19T01:00:00+00:00',
          expires_at: '2027-01-01T00:00:00+00:00', revoked: false, expired: false, active: true,
        },
        {
          token_id: 'tok_old', project_id: 'proj_v09', actor: 'legacy-actor',
          agent_id: null, role_group: null, created_at: '2026-12-19T01:00:00+00:00',
          expires_at: '2027-01-01T00:00:00+00:00', revoked: false, expired: false, active: true,
        },
      ],
    });
    stubApi([
      { match: (url) => url.endsWith('/api/domain-projects?include_archived=true'), reply: () => ({ projects: [detail], count: 1 }) },
      { match: (url) => url.endsWith('/api/domain-projects/proj_v09'), reply: () => detail },
      { match: (url) => url.endsWith('/api/domain-projects/proj_v09/team'), reply: () => buildTeam() },
    ]);
    await render({ active: 'domains-projects', projectId: 'proj_v09' });
    const drawer = container!.querySelector<HTMLElement>('.domain-project-drawer')!;
    // #706：AGENT_TOKEN 列表位于「交接」阶段
    await openStage(drawer, '交接');
    expect(drawer.textContent).toContain('team_1-agent-1');
    expect(drawer.textContent).toContain('agent_id team_1-agent-1');
    expect(drawer.textContent).toContain('角色组 knowledge');
    expect(drawer.textContent).toContain('actor team:team_1:knowledge');
    // 旧 token 无 agent_id 时回落 actor
    expect(drawer.textContent).toContain('legacy-actor');
  });
});

describe('#700 首次用户可读性与弹窗交互', () => {
  const specRoutes = () => [
    {
      match: (url: string) => url.endsWith('/api/authoring/contract'),
      reply: () => ({
        contract_version: '1',
        plugin_api: '2',
        dev_prompt: '开发提示：P0 只做契约校验',
        validation_scope: 'P0 只做契约校验（installable / fix）；T1–T6 gate 属 P1。',
      }),
    },
    {
      match: (url: string) => url.endsWith('/api/authoring/templates'),
      reply: () => ({
        templates: [{ id: '_minimal', name: '最小领域包模板' }],
        _minimal: { id: '_minimal', files: { '__init__.py': 'NAME = "minimal"', 'guide.json': '{}' } },
      }),
    },
    {
      match: (url: string) => url.endsWith('/api/authoring/compat'),
      reply: () => ({
        plugin_api: '2',
        guide_versions: ['1'],
        python: '>=3.10',
        matrix: [{ component: '领域包契约', supported: 'PLUGIN_API=2', required: 'NAME', notes: 'ready 判定' }],
      }),
    },
  ];

  it('#700 新建项目与开发规范弹窗：点遮罩不关闭，× / 取消 / Esc 主动关闭，规范标题同行且首屏无研发代号', async () => {
    stubApi([
      { match: (url) => url.endsWith('/api/domain-projects?include_archived=true'), reply: () => ({ projects: [], count: 0 }) },
      ...specRoutes(),
    ]);
    await render({ active: 'domains-projects' });
    const newBtn = [...container!.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim() === '新建项目')!;
    await act(async () => { newBtn.click(); });
    let modal = container!.querySelector<HTMLElement>('[aria-label="新建领域包项目"]')!;
    expect(modal.querySelector('.modal-header h3')?.textContent).toBe('新建领域包项目');
    const closeBtn = modal.querySelector<HTMLButtonElement>('.modal-header button[aria-label="关闭新建项目"]')!;
    expect(closeBtn.textContent).toBe('×');

    // 点遮罩不关闭
    await act(async () => { modal.parentElement!.click(); });
    expect(container!.querySelector('[aria-label="新建领域包项目"]')).toBeTruthy();
    // Esc 关闭
    await act(async () => {
      document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
    });
    expect(container!.querySelector('[aria-label="新建领域包项目"]')).toBeFalsy();

    // × 关闭
    await act(async () => { newBtn.click(); });
    modal = container!.querySelector<HTMLElement>('[aria-label="新建领域包项目"]')!;
    await act(async () => { modal.querySelector<HTMLButtonElement>('button[aria-label="关闭新建项目"]')!.click(); });
    expect(container!.querySelector('[aria-label="新建领域包项目"]')).toBeFalsy();

    // 取消关闭
    await act(async () => { newBtn.click(); });
    modal = container!.querySelector<HTMLElement>('[aria-label="新建领域包项目"]')!;
    const cancel = [...modal.querySelectorAll<HTMLButtonElement>('button')].find((b) => b.textContent?.trim() === '取消')!;
    await act(async () => { cancel.click(); });
    expect(container!.querySelector('[aria-label="新建领域包项目"]')).toBeFalsy();

    // 开发规范弹窗
    const devBtn = container!.querySelector<HTMLButtonElement>('button[aria-label="开发规范"]')!;
    await act(async () => { devBtn.click(); });
    await flush();
    let spec = container!.querySelector<HTMLElement>('[aria-label="领域包开发规范"]')!;
    expect(spec.querySelector('.modal-header h3')?.textContent).toBe('领域包开发规范');
    expect(spec.querySelector('.modal-head')).toBeNull();
    const specClose = spec.querySelector<HTMLButtonElement>('.modal-header button[aria-label="关闭开发规范"]')!;
    expect(specClose.textContent).toBe('×');
    const toolbar = spec.querySelector('.domain-spec-panel > .domains-tab-toolbar')!.textContent || '';
    expect(toolbar).toContain('开发交给外部智能体');
    expect(toolbar).toContain('这页给你通用契约：通用开发提示、最小模板、契约要求。它们不绑定项目，也不含凭证。');
    expect(toolbar).toContain('要交给某个项目的智能体：新建项目 → 填项目目标与资料 → 在「交接」阶段生成任务包');
    expect(toolbar).not.toContain('开发提示（复制给智能体）');
    // 首屏（折叠内容之外）不出现 P0 / P1 / T1–T6 / ready
    const firstScreen = spec.cloneNode(true) as HTMLElement;
    firstScreen.querySelectorAll('details').forEach((node) => node.remove());
    expect(firstScreen.textContent || '').toContain('必须有：包内本体文件');
    expect(firstScreen.textContent || '').toContain('禁止：引用宿主内部模块');
    expect(firstScreen.textContent || '').not.toMatch(/P0|P1|T1|T6|\bready\b/);
    // 折叠区保留完整开发提示与契约说明
    const promptFold = spec.querySelector<HTMLDetailsElement>('.domain-dev-prompt-fold')!;
    expect(promptFold.open).toBe(false);
    expect(promptFold.textContent).toContain('开发提示：P0 只做契约校验');
    expect(spec.textContent).toContain('P0 只做契约校验（installable / fix）');

    // 点遮罩不关闭；Esc 关闭
    await act(async () => { spec.parentElement!.click(); });
    expect(container!.querySelector('[aria-label="领域包开发规范"]')).toBeTruthy();
    await act(async () => {
      document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
    });
    expect(container!.querySelector('[aria-label="领域包开发规范"]')).toBeFalsy();

    // 重新打开后 × 关闭
    await act(async () => { devBtn.click(); });
    await flush();
    spec = container!.querySelector<HTMLElement>('[aria-label="领域包开发规范"]')!;
    await act(async () => { spec.querySelector<HTMLButtonElement>('button[aria-label="关闭开发规范"]')!.click(); });
    expect(container!.querySelector('[aria-label="领域包开发规范"]')).toBeFalsy();
  });

  const makeProject = (overrides: Record<string, unknown> = {}) => ({
    id: 'proj_700',
    name: '首次项目',
    status: 'brief_ready',
    archived: false,
    dev_agent: '',
    package_name: '',
    source_kind: 'managed',
    updated_at: '2026-12-20T01:00:00+00:00',
    pending_human: false,
    artifact_seq: 1,
    current_artifact_seq: 1,
    approved_artifact_seq: null,
    installed_version: null,
    brief: {
      goal: '目标', scope: [], non_goals: [], cqs: [], terms: [], examples: [],
      rules_source: '制度A\n制度B', acceptance: [],
    },
    task_packet: {
      markdown: '# 任务包\nP0 只做契约校验\nT1–T6 gate 与 ready 判定',
      dev_prompt: '开发提示：P0 只做契约校验',
    },
    artifacts: [],
    validation: null,
    reviews: [],
    releases: [],
    timeline: [],
    install_records: [],
    activate_records: [],
    tokens: [],
    source: { kind: 'managed', has_snapshot: false, has_unsynced_changes: false, uses_snapshot_for_install: true },
    team_template: 'light',
    team_template_source: 'recommended',
    team_template_locked_at: null,
    ...overrides,
  });

  const teamStub = {
    project_id: 'proj_700',
    team_id: 'team_700',
    team_template: 'light',
    team_template_label: '轻量',
    team_template_source: 'recommended',
    team_template_locked_at: null,
    compliance_required: false,
    template_options: [],
    roles: [],
    sessions: [],
    tokens: [],
    tokens_masked: [],
    agent_count: 0,
    session_count: 0,
    token_count: 0,
    has_self_review: false,
    isolation: { agent_count: 0, session_count: 0, token_count: 0, token_granularity: '项目级（共享）', workspace: '共享项目工作区', concurrency: 1 },
    role_runs: [],
    can_edit: false,
    can_edit_reason: null,
    p1_can_edit: false,
    p1_locked_reason: null,
    p1_enabled: false,
    can_manage_p1: false,
    can_manage_reason: null,
  };

  it('#700 项目详情：项目目标 11 字段常驻说明与仅项目名必填，规则依据多行保存，任务包折叠/动作链与用户语言', async () => {
    let detail = makeProject();
    let patchPayload: Record<string, unknown> | null = null;
    stubApi([
      { match: (url) => url.endsWith('/api/domain-projects?include_archived=true'), reply: () => ({ projects: [detail], count: 1 }) },
      {
        match: (url, init) => url.endsWith('/api/domain-projects/proj_700') && init?.method === 'PATCH',
        reply: (_url, init) => {
          patchPayload = JSON.parse(String(init?.body || '{}'));
          detail = {
            ...detail,
            name: String(patchPayload!.name || detail.name),
            updated_at: '2026-12-20T01:05:00+00:00',
            brief: { ...detail.brief, ...(patchPayload!.brief as Record<string, unknown>) },
          };
          return detail;
        },
      },
      { match: (url) => url.endsWith('/api/domain-projects/proj_700/team'), reply: () => teamStub },
      { match: (url) => url.endsWith('/api/domain-projects/proj_700'), reply: () => detail },
      {
        match: (url) => url.endsWith('/api/domain-projects/proj_700/gates'),
        reply: () => ({
          project_id: 'proj_700',
          artifact_seq: 1,
          tasks: [{ task: 'T1', gate: '领域选型', result: 'pass' }],
          summary: { ok: true, pass: 2, fail: 1, manual: 1, exit_code: 0 },
          ready: true,
          ready_conditions: [{ key: 'validate', label: '产物已通过自动检查', ok: true, evidence: {} }],
        }),
      },
    ]);
    await render({ active: 'domains-projects', projectId: 'proj_700' });
    const drawer = container!.querySelector<HTMLElement>('.domain-project-drawer')!;
    expect(drawer).toBeTruthy();

    // 项目详情遮罩不再点击关闭
    await act(async () => { drawer.parentElement!.click(); });
    expect(container!.querySelector('.domain-project-drawer')).toBeTruthy();

    // 首屏（折叠内容之外）不出现 P0 / P1 / T1–T6 / ready
    const firstScreen = drawer.cloneNode(true) as HTMLElement;
    firstScreen.querySelectorAll('details').forEach((node) => node.remove());
    expect(firstScreen.textContent || '').not.toMatch(/P0|P1|T1|T6|\bready\b/);

    // #706：每次从当前阶段重新查询区块（只渲染当前阶段）
    const sectionByTitle = (title: string) =>
      [...drawer.querySelectorAll<HTMLElement>('.domain-detail-section')]
        .find((s) => s.querySelector('h4')?.textContent === title)!;

    // 项目目标（原 Brief）：11 个字段都有常驻中文说明，仅项目名必填
    const briefSection = sectionByTitle('项目目标 · 这个包要做什么');
    expect(briefSection.textContent).toContain('只有「项目名」必填');
    const fields = [...briefSection.querySelectorAll<HTMLElement>('.domain-form-grid > .field')];
    expect(fields).toHaveLength(11);
    const labels = fields.map((f) =>
      [...f.children].find((el) => el.tagName === 'SPAN' && !el.classList.contains('field-hint')) as HTMLElement);
    expect(labels.map((el) => el.textContent)).toEqual([
      '项目名（必填）', '包名', '开发智能体', '这个包要解决什么问题',
      '覆盖范围（每行一条）', '不覆盖什么（每行一条）', '典型问题（每行一条）',
      '业务术语（每行一条）', '输入输出示例（每行一条）', '规则依据', '完成标准（每行一条）',
    ]);
    expect(labels.filter((el) => el.textContent?.includes('必填')).map((el) => el.textContent)).toEqual(['项目名（必填）']);
    expect(labels.map((el) => el.getAttribute('title'))).toEqual([
      'name', 'package_name', 'dev_agent', 'goal', 'scope', 'non_goals',
      'cqs', 'terms', 'examples', 'rules_source', 'acceptance',
    ]);
    const hints = fields.map((f) => f.querySelector('.field-hint')?.textContent?.trim() || '');
    expect(hints.every(Boolean)).toBe(true);
    expect(hints[2]).toContain('打算让哪个智能体来开发这个包');
    expect(hints[9]).toContain('业务规则出自哪份制度或文档');

    // 规则依据为多行 textarea，回显两行并原样保存换行
    const rulesField = fields[9];
    expect(rulesField.querySelector('input')).toBeNull();
    const rulesArea = rulesField.querySelector<HTMLTextAreaElement>('textarea')!;
    expect(rulesArea.rows).toBe(2);
    expect(rulesArea.value).toBe('制度A\n制度B');
    await act(async () => {
      const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')!.set!;
      setter.call(rulesArea, '制度 A\n制度 B');
      rulesArea.dispatchEvent(new Event('input', { bubbles: true }));
    });
    const saveBtn = [...briefSection.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim() === '保存项目目标')!;
    await act(async () => { saveBtn.click(); });
    await flush();
    expect(patchPayload).toMatchObject({ brief: { rules_source: '制度 A\n制度 B' } });

    // 任务包（交接阶段）：动作链、默认折叠、复制按钮在折叠外
    await openStage(drawer, '交接');
    const taskSection = sectionByTitle('任务包与开发提示');
    expect(taskSection.textContent).toContain('任务包是该项目交给智能体的完整材料（含目标、资料、契约与项目开发提示）；只复制某一段可能缺少项目上下文。');
    const taskFold = taskSection.querySelector<HTMLDetailsElement>('details.domain-task-packet-fold')!;
    expect(taskFold).toBeTruthy();
    expect(taskFold.open).toBe(false);
    expect(taskFold.textContent).toContain('# 任务包');
    const copyBtns = [...taskSection.querySelectorAll<HTMLButtonElement>('button')]
      .filter((b) => b.textContent?.includes('复制'));
    expect(copyBtns.map((b) => b.textContent?.trim())).toEqual(['复制任务包', '复制任务包 JSON', '复制项目开发提示']);
    expect(copyBtns[0].closest('details')).toBeNull();
    const otherCopy = taskSection.querySelector<HTMLDetailsElement>('details.domain-copy-other-fold')!;
    expect(otherCopy.open).toBe(false);
    expect(otherCopy.querySelector('summary')?.textContent).toBe('其他复制方式');
    expect(copyBtns[1].closest('details')).toBe(otherCopy);
    expect(copyBtns[2].closest('details')).toBe(otherCopy);
    expect(otherCopy.textContent).toContain('结构化原始数据，程序对接或排查时用，一般不手发');
    expect(otherCopy.textContent).toContain('只有提示词与项目编号，不含目标和资料，已有会话补发时用');

    // #712：接入设置常驻在抽屉顶部，不在阶段内单列签发入口
    const accessSettings = drawer.querySelector<HTMLDetailsElement>('.domain-access-settings')!;
    expect(accessSettings).toBeTruthy();
    expect(accessSettings.open).toBe(false);
    expect(accessSettings.textContent).toContain('接入设置');
    expect(accessSettings.textContent).toContain('一次性设置，与阶段无关，做一次即可');
    expect(accessSettings.textContent).toContain('AGENT_TOKEN');
    expect(accessSettings.textContent).toContain('令牌只对当前项目有效，明文只显示一次；不能安装、激活、审核或发布。');
    expect(accessSettings.textContent).not.toContain('project_id');
    const handoffStage = drawer.querySelector<HTMLElement>('.domain-stage-content')!;
    expect(handoffStage.querySelector('.domain-access-settings')).toBeNull();
    expect(handoffStage.textContent).toContain('客户端配置与访问凭证在抽屉顶部「接入设置」，已配过可跳过');

    await openStage(drawer, '验收');
    const artifactSection = sectionByTitle('产物与自动检查');
    expect(artifactSection.textContent).toContain('上传开发智能体交付的领域包压缩包');
    expect(artifactSection.textContent).toContain('顶层不要多套一层目录');
    expect(artifactSection.textContent).toContain('重复提交同一批内容时用同一个编号');
    expect([...artifactSection.querySelectorAll<HTMLButtonElement>('button')]
      .some((b) => b.textContent?.trim() === '自动检查（能否安装）')).toBe(true);
    expect(artifactSection.textContent).not.toContain('契约校验（P0）');

    // #713：审核依据（判断材料留验收，发布结论归发布）
    const gatesSection = sectionByTitle('审核依据');
    expect(gatesSection.textContent).toContain('这几项供你决定通过、退回或拒绝；不是发布结论');
    expect(gatesSection.textContent).toContain('领域选型、结构设计、本体构建、推理验证、安装接入、总结回流六件事');
    const runGates = [...gatesSection.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim() === '运行审核依据（只读）')!;
    await act(async () => { runGates.click(); });
    await flush();
    expect(gatesSection.textContent).not.toContain('能否进入发布');
    expect(gatesSection.textContent).not.toContain('选择是否进入人工审核');
    expect(gatesSection.textContent).toContain('自动通过 2 · 不通过 1 · 待人工确认 1');
    expect(drawer.textContent).toContain('审核依据完成（需要人判断的项会标为「待人工确认」）');
  });

  it('#700 旧项目单行规则依据回显保持单行', async () => {
    const detail = makeProject({
      brief: {
        goal: '目标', scope: [], non_goals: [], cqs: [], terms: [], examples: [],
        rules_source: '旧项目单行制度', acceptance: [],
      },
      task_packet: null,
    });
    stubApi([
      { match: (url) => url.endsWith('/api/domain-projects?include_archived=true'), reply: () => ({ projects: [detail], count: 1 }) },
      { match: (url) => url.endsWith('/api/domain-projects/proj_700'), reply: () => detail },
      { match: (url) => url.endsWith('/api/domain-projects/proj_700/team'), reply: () => teamStub },
    ]);
    await render({ active: 'domains-projects', projectId: 'proj_700' });
    const drawer = container!.querySelector<HTMLElement>('.domain-project-drawer')!;
    const fields = [...drawer.querySelectorAll<HTMLElement>('.domain-form-grid > .field')];
    const rulesArea = fields[9].querySelector<HTMLTextAreaElement>('textarea')!;
    expect(rulesArea.value).toBe('旧项目单行制度');
    expect(rulesArea.value).not.toContain('\n');
  });
});

describe('#706 / #708 领域中心项目信息页七阶段重构', () => {
  const base706 = (overrides: Record<string, unknown> = {}) => ({
    id: 'proj_706',
    name: '六阶段项目',
    status: 'draft',
    archived: false,
    dev_agent: '',
    package_name: 'demo_706',
    source_kind: 'managed',
    updated_at: '2026-12-20T01:00:00+00:00',
    pending_human: false,
    artifact_seq: null,
    current_artifact_seq: null,
    approved_artifact_seq: null,
    activated_version: null,
    installed_version: null,
    brief: { goal: '', scope: [], non_goals: [], cqs: [], terms: [], examples: [], rules_source: '', acceptance: [] },
    task_packet: null,
    artifacts: [],
    validation: null,
    reviews: [],
    releases: [],
    timeline: [],
    install_records: [],
    activate_records: [],
    tokens: [],
    source: { kind: 'managed', has_snapshot: false, has_unsynced_changes: false, uses_snapshot_for_install: true },
    team_template: 'light',
    team_template_source: 'recommended',
    team_template_locked_at: null,
    ...overrides,
  });

  const team706 = {
    project_id: 'proj_706',
    team_id: 'team_706',
    team_template: 'light',
    team_template_label: '轻量',
    team_template_source: 'recommended',
    team_template_locked_at: null,
    compliance_required: false,
    template_options: [],
    roles: [],
    sessions: [],
    tokens: [],
    tokens_masked: [],
    agent_count: 0,
    session_count: 0,
    token_count: 0,
    has_self_review: false,
    isolation: { agent_count: 0, session_count: 0, token_count: 0, token_granularity: '项目级（共享）', workspace: '共享项目工作区', concurrency: 1 },
    role_runs: [],
    can_edit: false,
    can_edit_reason: null,
    p1_can_edit: false,
    p1_locked_reason: null,
    p1_enabled: false,
    can_manage_p1: false,
    can_manage_reason: null,
  };

  const stubProject = (
    detail: Record<string, unknown>,
    extraRoutes: Parameters<typeof stubApi>[0] = [],
  ) => stubApi([
    { match: (url) => url.endsWith('/api/domain-projects?include_archived=true'), reply: () => ({ projects: [detail], count: 1 }) },
    ...extraRoutes,
    { match: (url) => url.endsWith('/api/domain-projects/proj_706/team'), reply: () => team706 },
    { match: (url) => url.endsWith('/api/domain-projects/proj_706'), reply: () => detail },
  ]);

  const openProject = async (
    detail: Record<string, unknown>,
    extraRoutes: Parameters<typeof stubApi>[0] = [],
  ) => {
    stubProject(detail, extraRoutes);
    await render({ active: 'domains-projects', projectId: 'proj_706' });
    return container!.querySelector<HTMLElement>('.domain-project-drawer')!;
  };

  it('#706 / #708 七阶段默认落点按状态表计算：草稿→资料，目标已填写→目标，已规划→交接，已交出→开发，审核/拒绝→验收，批准/安装/激活/回滚→发布，归档→记录', async () => {
    const activeToken = {
      token_id: 'tok_1', project_id: 'proj_706', actor: 'agent', agent_id: 'agent-1', role_group: null,
      created_at: '2026-12-20T01:00:00+00:00', expires_at: '2027-01-01T00:00:00+00:00',
      revoked: false, expired: false, active: true,
    };
    const packet = { markdown: '# 任务包\nbrief.json 已嵌入', dev_prompt: '开发提示' };
    const cases: Array<{ name: string; overrides: Record<string, unknown>; stage: string; badge?: string }> = [
      { name: 'draft', overrides: { status: 'draft', brief: { goal: '' } }, stage: '资料', badge: '草稿' },
      { name: 'brief_ready', overrides: { status: 'brief_ready' }, stage: '目标', badge: '目标已填写' },
      { name: 'planned 无任务包', overrides: { status: 'planned' }, stage: '交接', badge: '已规划' },
      { name: 'planned + token + task_packet', overrides: { status: 'planned', task_packet: packet, tokens: [activeToken] }, stage: '开发' },
      { name: 'planned 有任务包无 token', overrides: { status: 'planned', task_packet: packet }, stage: '交接' },
      { name: 'submitted', overrides: { status: 'submitted' }, stage: '验收' },
      { name: 'validating', overrides: { status: 'validating' }, stage: '验收' },
      { name: 'needs_fix', overrides: { status: 'needs_fix' }, stage: '验收' },
      { name: 'ready_for_review', overrides: { status: 'ready_for_review' }, stage: '验收' },
      { name: 'rejected', overrides: { status: 'rejected' }, stage: '验收', badge: '已拒绝' },
      { name: 'approved', overrides: { status: 'approved' }, stage: '发布', badge: '已批准' },
      { name: 'installed', overrides: { status: 'installed' }, stage: '发布' },
      { name: 'active', overrides: { status: 'active' }, stage: '发布' },
      { name: 'rolled_back', overrides: { status: 'rolled_back' }, stage: '发布' },
      { name: 'archived', overrides: { status: 'archived', archived: true }, stage: '记录', badge: '已归档' },
    ];
    for (const item of cases) {
      act(() => root!.unmount());
      root = createRoot(container!);
      const drawer = await openProject(base706(item.overrides));
      expect(activeStageLabel(drawer), item.name).toBe(item.stage);
      if (item.badge) {
        expect(drawer.querySelector('.domain-drawer-head .badge')?.textContent, item.name).toBe(item.badge);
      }
    }
  });

  it('#706 / #708 阶段导航是 tablist/tab/tabpanel，键盘可达；draft 默认只显示资料，后置阶段仍可点开查看', async () => {
    const drawer = await openProject(base706({ status: 'draft', brief: { goal: '' } }));
    const tablist = drawer.querySelector<HTMLElement>('[role="tablist"][aria-label="项目阶段"]')!;
    expect(tablist).toBeTruthy();
    const tabs = [...tablist.querySelectorAll<HTMLButtonElement>('[role="tab"]')];
    expect(tabs).toHaveLength(7);
    expect(tabs.map((t) => t.getAttribute('aria-selected'))).toEqual(['true', 'false', 'false', 'false', 'false', 'false', 'false']);
    expect(tabs[0].getAttribute('aria-controls')).toBe('project-stage-panel-materials');
    const panel = drawer.querySelector<HTMLElement>('[role="tabpanel"]')!;
    expect(panel.getAttribute('aria-labelledby')).toBe('project-stage-tab-materials');
    expect(panel.textContent).toContain('你现在可以做什么');
    // draft 默认不渲染后置操作
    expect(drawer.textContent).not.toContain('人工审核');
    expect(drawer.textContent).not.toContain('生成 release');
    expect(drawer.textContent).not.toContain('回滚到该版本');
    expect(drawer.textContent).not.toContain('删除未安装项目');

    // 点击任何阶段都可以查看（非权限门禁）
    await openStage(drawer, '验收');
    expect(activeStageLabel(drawer)).toBe('验收');
    expect(drawer.querySelector('[role="tab"][aria-selected="true"]')?.getAttribute('id')).toBe('project-stage-tab-accept');
    expect(drawer.querySelector('[role="tabpanel"]')?.getAttribute('aria-labelledby')).toBe('project-stage-tab-accept');
    expect(drawer.textContent).toContain('产物与自动检查');
    expect(drawer.textContent).toContain('人工审核');
    const approveBtn = [...drawer.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim() === '通过并进入发布')!;
    expect(approveBtn.disabled).toBe(true);

    await openStage(drawer, '发布');
    expect(drawer.textContent).toContain('发布版本与版本生命周期');
    const createRelease = [...drawer.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim() === '生成 release')!;
    expect(createRelease.disabled).toBe(true);

    await openStage(drawer, '记录');
    expect(drawer.textContent).toContain('时间线');
    expect(drawer.textContent).toContain('项目操作');
    expect(drawer.textContent).toContain('删除未安装项目');

    // 键盘方向键 / Home / End 切换
    await openStage(drawer, '资料');
    await act(async () => {
      stageTab(drawer, '资料').dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true }));
    });
    await flush();
    expect(activeStageLabel(drawer)).toBe('目标');
    await act(async () => {
      stageTab(drawer, '目标').dispatchEvent(new KeyboardEvent('keydown', { key: 'End', bubbles: true }));
    });
    await flush();
    expect(activeStageLabel(drawer)).toBe('记录');
    await act(async () => {
      stageTab(drawer, '记录').dispatchEvent(new KeyboardEvent('keydown', { key: 'Home', bubbles: true }));
    });
    await flush();
    expect(activeStageLabel(drawer)).toBe('资料');
  });

  it('#706 / #708 13 块信息按阶段各出现一次并标注面向对象，界面文案不再出现 Brief（任务包内的 brief.json 除外）', async () => {
    const packet = { markdown: '# 任务包\nP0 只做契约校验\nbrief.json 已嵌入', dev_prompt: '开发提示' };
    const detail = base706({
      status: 'active',
      activated_version: '1.0.0',
      artifact_seq: 1,
      current_artifact_seq: 1,
      brief: { goal: '目标', scope: ['范围'], non_goals: [], cqs: [], terms: [], examples: [], rules_source: '制度', acceptance: [] },
      task_packet: packet,
      tokens: [{
        token_id: 'tok_1', project_id: 'proj_706', actor: 'agent', agent_id: 'agent-1', role_group: null,
        created_at: '2026-12-20T01:00:00+00:00', expires_at: '2027-01-01T00:00:00+00:00',
        revoked: false, expired: false, active: true,
      }],
      timeline: [
        { ts: '2026-12-20T01:00:00+00:00', action: 'project.updated', fields: ['brief'], actor: 'local-admin', result: 'ok' },
      ],
    });
    const drawer = await openProject(detail);
    const headings: string[] = [];
    const allText: string[] = [];
    for (const stage of ['资料', '目标', '交接', '开发', '验收', '发布', '记录']) {
      await openStage(drawer, stage);
      const sections = [...drawer.querySelectorAll<HTMLElement>('.domain-detail-section')];
      headings.push(...sections.map((s) => s.querySelector('h4')?.textContent || ''));
      for (const section of sections) {
        if ((section.querySelector('h4')?.textContent || '') === '交接清单') continue;
        expect(section.querySelector('.domain-audience')).toBeTruthy();
      }
      const clone = drawer.cloneNode(true) as HTMLElement;
      clone.querySelectorAll('.domain-task-packet-fold').forEach((node) => node.remove());
      allText.push(clone.textContent || '');
    }
    const expectedBlocks = [
      '资料快照', '资料正文', '项目目标 · 这个包要做什么', '团队模式', '项目来源',
      '任务包与开发提示', '产物与自动检查', '审核依据', '人工决定',
      '发布前检查', '发布版本与版本生命周期', '时间线', '项目操作',
    ];
    for (const block of expectedBlocks) {
      const count = headings.filter((h) =>
        h === block
        || h.startsWith(`${block}（`)
        || (block === '资料正文' && h.startsWith('资料正文'))).length;
      expect(count, block).toBe(1);
    }
    expect(allText.join('\n')).not.toMatch(/Brief|brief_ready/);

    // 任务包 Markdown 保持默认折叠，内部原始 brief.json 仍保留
    await openStage(drawer, '交接');
    const fold = drawer.querySelector<HTMLDetailsElement>('details.domain-task-packet-fold')!;
    expect(fold.open).toBe(false);
    expect(fold.textContent).toContain('brief.json 已嵌入');

    // 状态徽标：brief_ready 显示「目标已填写」
    act(() => root!.unmount());
    root = createRoot(container!);
    const briefDrawer = await openProject(base706({ status: 'brief_ready' }));
    expect(briefDrawer.querySelector('.domain-drawer-head .badge')?.textContent).toBe('目标已填写');
    expect(briefDrawer.textContent).not.toContain('Brief 就绪');
  });

  it('#706 按钮启用条件保持：approve 要求 installable、激活要求先安装；关闭再打开按状态重新落点', async () => {
    const artifact = {
      artifact_seq: 1, filename: 'demo.zip', size: 100, sha256: 'x', checksum: 'cs',
      content_id: 'sha256:cs', submitted_by: 'agent', submitted_at: '2026-12-20T01:00:00+00:00',
    };
    const validation = {
      ok: true, status: 'installable', artifact_seq: 1, checksum: 'cs', content_id: 'sha256:cs',
      checks: [{ name: 'contract', ok: true, detail: '契约校验通过' }],
      errors: [], fixes: [], validated_by: 'admin', validated_at: '2026-12-20T01:01:00+00:00',
    };
    // 非 installable 时 approve 禁用
    const fixDetail = base706({
      status: 'needs_fix', artifact_seq: 1, current_artifact_seq: 1,
      artifacts: [artifact], validation: { ...validation, ok: false, status: 'fix' },
    });
    const fixDrawer = await openProject(fixDetail);
    expect(activeStageLabel(fixDrawer)).toBe('验收');
    const fixApprove = [...fixDrawer.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim() === '通过并进入发布')!;
    expect(fixApprove.disabled).toBe(true);
    act(() => root!.unmount());
    root = createRoot(container!);

    const detail = base706({
      status: 'ready_for_review',
      artifact_seq: 1,
      current_artifact_seq: 1,
      approved_artifact_seq: null,
      artifacts: [artifact],
      validation,
      releases: [{
        version: '1.0.0', domain: 'demo_706', status: 'available', installed: false,
        activated: false, install_recorded: false, pending_activation: false,
        package_zip_exists: true, created_at: '2026-12-20T01:00:00+00:00',
      }],
    });
    let current = detail;
    let patchCount = 0;
    const fetchMock = stubApi([
      { match: (url) => url.endsWith('/api/domain-projects?include_archived=true'), reply: () => ({ projects: [current], count: 1 }) },
      {
        match: (url, init) => url.endsWith('/api/domain-projects/proj_706') && init?.method === 'PATCH',
        reply: (_url, init) => {
          patchCount += 1;
          const body = JSON.parse(String(init?.body || '{}'));
          current = { ...current, brief: { ...current.brief, ...(body.brief || {}) } };
          return current;
        },
      },
      { match: (url) => url.endsWith('/api/domain-projects/proj_706/team'), reply: () => team706 },
      { match: (url) => url.endsWith('/api/domain-projects/proj_706'), reply: () => current },
    ]);
    await render({ active: 'domains-projects', projectId: 'proj_706' });
    let drawer = container!.querySelector<HTMLElement>('.domain-project-drawer')!;
    expect(activeStageLabel(drawer)).toBe('验收');
    const approveBtn = [...drawer.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim() === '通过并进入发布')!;
    expect(approveBtn.disabled).toBe(false);

    // 发布阶段：未安装时激活禁用、安装可点
    await openStage(drawer, '发布');
    expect(drawer.textContent).toContain('安装只创建安装记录（不改 domains/）；激活才会备份旧版、替换 domains/ 并全局切换。');
    const activateRelease = [...drawer.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim() === '激活')!;
    expect(activateRelease.disabled).toBe(true);
    const installBtn = [...drawer.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim() === '安装')!;
    expect(installBtn.disabled).toBe(false);

    // 同一次打开内手动切到目标、改动目标后保存（触发 refresh），阶段不跳回
    await openStage(drawer, '目标');
    const goalArea = drawer.querySelector<HTMLTextAreaElement>('span[title="goal"]')!.closest('label')!.querySelector('textarea')!;
    await act(async () => {
      const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')!.set!;
      setter.call(goalArea, '目标已调整');
      goalArea.dispatchEvent(new Event('input', { bubbles: true }));
    });
    const saveBtn = [...drawer.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim() === '保存项目目标')!;
    expect(saveBtn.disabled).toBe(false);
    await act(async () => { saveBtn.click(); });
    await flush();
    expect(patchCount).toBe(1);
    expect(activeStageLabel(drawer)).toBe('目标');

    // 关闭再打开：默认落点按状态重新计算（ready_for_review → 验收）
    await act(async () => {
      drawer.querySelector<HTMLButtonElement>('button[aria-label="关闭项目详情"]')!.click();
    });
    await flush();
    expect(container!.querySelector('.domain-project-drawer')).toBeFalsy();
    const reopen = [...container!.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim() === '进入项目')!;
    await act(async () => { reopen.click(); });
    await flush();
    drawer = container!.querySelector<HTMLElement>('.domain-project-drawer')!;
    expect(activeStageLabel(drawer)).toBe('验收');
    expect(fetchMock.mock.calls.some((call) => String(call[0]).includes('/api/domain-projects/proj_706'))).toBe(true);
  });

  it('#706 审核证据跳资料正文可定位，时间线历史 Brief 文案迁移为目标已填写', async () => {
    const material = {
      material_id: 'mat_0001', file_id: 'mat_0001', filename: '制度.docx', format: 'docx', ext: 'docx',
      track: 'convert', sha256: 'a'.repeat(64), size: 100, convert_status: 'converted', chars: 20,
      tags: ['制度'], referenced_by: [], origin: { kind: 'domain', domain: 'agent_task', source_material_id: 'mat_0001' },
      snapshot_path: 'input/materials/raw/mat_0001.docx',
    };
    const detail = base706({
      status: 'approved',
      current_artifact_seq: 1,
      approved_artifact_seq: 1,
      brief: { goal: '资料驱动', materials: ['mat_0001'] },
      materials: { project_id: 'proj_706', count: 1, total: 1, materials_id: 'sha256:m1', materials: [material] },
      reviews: [{
        review_id: 'rev_1', artifact_seq: 1, decision: 'approve', comment: '证据齐全',
        evidence: [{ kind: 'material', material_id: 'mat_0001', sha256: 'a'.repeat(64), locator: '第 1 段', quote: '原文摘录' }],
        reviewed_by: 'local-admin', created_at: '2026-12-20T02:00:00+00:00',
      }],
      timeline: [
        { ts: '2026-12-20T01:00:00+00:00', action: 'project.updated', fields: ['brief'], actor: 'local-admin', result: 'ok' },
        { ts: '2026-12-20T00:50:00+00:00', action: 'legacy.saved', label: '保存 Brief，项目进入 Brief 就绪', actor: 'local-admin', result: 'ok' },
      ],
    });
    const originalScroll = Element.prototype.scrollIntoView;
    const scrollMock = vi.fn();
    Element.prototype.scrollIntoView = scrollMock;
    try {
      const fetchMock = stubProject(detail, [
        {
          match: (url) => url.includes('/api/domain-projects/proj_706/materials/mat_0001/content'),
          reply: () => ({
            project_id: 'proj_706', material_id: 'mat_0001', file_id: 'mat_0001', format: 'docx',
            track: 'convert', convert_status: 'converted', chars: 6, source: 'md',
            content: '制度正文内容', material,
          }),
        },
      ]);
      await render({ active: 'domains-projects', projectId: 'proj_706' });
      const drawer = container!.querySelector<HTMLElement>('.domain-project-drawer')!;
      expect(activeStageLabel(drawer)).toBe('发布');
      await openStage(drawer, '验收');
      const jump = [...drawer.querySelectorAll<HTMLButtonElement>('button')]
        .find((b) => b.textContent?.trim() === '查看资料正文')!;
      expect(jump).toBeTruthy();
      await act(async () => { jump.click(); });
      await flush();
      await flush();
      expect(activeStageLabel(drawer)).toBe('资料');
      expect(fetchMock.mock.calls.some((call) => String(call[0]).includes('/materials/mat_0001/content'))).toBe(true);
      expect(drawer.querySelector('.domain-material-content')?.textContent).toContain('制度正文内容');
      expect(drawer.querySelector('.domain-project-material-list li.is-active')?.textContent).toContain('mat_0001');
      expect(scrollMock).toHaveBeenCalled();

      await openStage(drawer, '记录');
      const timeline = drawer.querySelector('.domain-timeline')!;
      expect(timeline.textContent).toContain('保存项目目标，项目进入目标已填写');
      expect(timeline.textContent).not.toContain('Brief');
    } finally {
      Element.prototype.scrollIntoView = originalScroll;
    }
  });
});

describe('#708 项目目标回填与七阶段（资料 / 目标拆分）', () => {
  const material708 = {
    material_id: 'mat_0001', file_id: 'mat_0001', filename: '制度.docx', format: 'docx', ext: 'docx',
    track: 'convert', sha256: 'a'.repeat(64), size: 100, convert_status: 'converted', chars: 20,
    tags: ['制度'], referenced_by: [], origin: { kind: 'domain', domain: 'agent_task', source_material_id: 'mat_0001' },
    snapshot_path: 'input/materials/raw/mat_0001.docx',
  };
  const team708 = {
    project_id: 'proj_708', team_id: 'team_708', team_template: 'light', team_template_label: '轻量',
    team_template_source: 'recommended', team_template_locked_at: null, compliance_required: false,
    template_options: [], roles: [], sessions: [], tokens: [], tokens_masked: [],
    agent_count: 0, session_count: 0, token_count: 0, has_self_review: false,
    isolation: { agent_count: 0, session_count: 0, token_count: 0, token_granularity: '项目级（共享）', workspace: '共享项目工作区', concurrency: 1 },
    role_runs: [], can_edit: false, can_edit_reason: null, p1_can_edit: false, p1_locked_reason: null,
    p1_enabled: false, can_manage_p1: false, can_manage_reason: null,
  };
  const base708 = (overrides: Record<string, unknown> = {}) => ({
    id: 'proj_708', name: '回填项目', status: 'brief_ready', archived: false, dev_agent: '',
    package_name: 'demo_708', source_kind: 'managed', updated_at: '2026-12-20T01:00:00+00:00',
    pending_human: false, artifact_seq: null, current_artifact_seq: null, approved_artifact_seq: null,
    activated_version: null, installed_version: null,
    brief: {
      goal: '目标', scope: ['原范围'], non_goals: ['不做'], cqs: [], terms: ['人工术语'],
      examples: [], rules_source: '制度 A', acceptance: [],
    },
    brief_locks: ['scope'],
    brief_sources: {
      non_goals: { kind: 'agent', material_ids: ['mat_0001'], actor: 'agent:proj_708', at: '2026-12-20T01:02:00+00:00' },
      terms: { kind: 'human', actor: 'local-admin', at: '2026-12-20T01:03:00+00:00' },
    },
    brief_backfill: { applied: ['non_goals', 'terms'], skipped: ['scope'], actor: 'agent:proj_708', at: '2026-12-20T01:02:00+00:00' },
    task_packet: null, artifacts: [], validation: null, reviews: [], releases: [], timeline: [],
    install_records: [], activate_records: [], tokens: [],
    source: { kind: 'managed', has_snapshot: false, has_unsynced_changes: false, uses_snapshot_for_install: true },
    team_template: 'light', team_template_source: 'recommended', team_template_locked_at: null,
    materials: { project_id: 'proj_708', count: 1, total: 1, materials_id: 'sha256:m1', materials: [material708] },
    ...overrides,
  });

  it('#708 目标阶段 7 项显性回填 / 锁定 / 来源标记，首屏无内部代号', async () => {
    let detail: Record<string, unknown> = base708();
    const lockBodies: Array<Record<string, unknown>> = [];
    const fetchMock = stubApi([
      { match: (url) => url.endsWith('/api/domain-projects?include_archived=true'), reply: () => ({ projects: [detail], count: 1 }) },
      {
        match: (url, init) => url.endsWith('/api/domain-projects/proj_708') && init?.method === 'PATCH',
        reply: (_url, init) => {
          const body = JSON.parse(String(init?.body || '{}')) as Record<string, unknown>;
          if ('brief_locks' in body) lockBodies.push(body);
          detail = {
            ...detail,
            ...(body.name ? { name: body.name } : {}),
            ...(body.dev_agent !== undefined ? { dev_agent: body.dev_agent } : {}),
            ...(body.package_name !== undefined ? { package_name: body.package_name } : {}),
            ...(body.brief_locks !== undefined ? { brief_locks: body.brief_locks } : {}),
            ...(body.brief ? { brief: { ...(detail.brief as Record<string, unknown>), ...(body.brief as Record<string, unknown>) } } : {}),
            updated_at: '2026-12-20T01:05:00+00:00',
          };
          return detail;
        },
      },
      {
        match: (url, init) => url.endsWith('/api/admin/agent-tokens') && init?.method === 'POST',
        reply: () => ({
          token: 'oa_agent_plain_708', token_id: 'tok_708', project_id: 'proj_708',
          expires_at: '2027-01-01T00:00:00+00:00', actor: 'agent:proj_708',
        }),
      },
      { match: (url) => url.endsWith('/api/domain-projects/proj_708/team'), reply: () => team708 },
      { match: (url) => url.endsWith('/api/domain-projects/proj_708'), reply: () => detail },
    ]);
    await render({ active: 'domains-projects', projectId: 'proj_708' });
    const drawer = container!.querySelector<HTMLElement>('.domain-project-drawer')!;
    // 目标已填写 → 目标阶段；首屏不出现内部代号
    expect(activeStageLabel(drawer)).toBe('目标');
    const firstScreen = drawer.cloneNode(true) as HTMLElement;
    firstScreen.querySelectorAll('details').forEach((node) => node.remove());
    expect(firstScreen.textContent || '').not.toMatch(/brief|P0|P1|T1|T6|\bready\b/i);

    // 分组与 7 项徽标 / 锁定状态 / 来源
    expect(drawer.textContent).toContain('你决定');
    expect(drawer.textContent).toContain('智能体补全 · 可回填');
    expect(drawer.textContent).toContain('以下 7 项由智能体读资料后补全；你可以逐项锁定，不让智能体改');
    expect(drawer.textContent).toContain('7 项中 2 项已回填，1 项已锁定跳过');
    const fields = [...drawer.querySelectorAll<HTMLLabelElement>('.domain-form-grid > .field[data-backfill-key]')];
    expect(fields).toHaveLength(7);
    for (const field of fields) expect(field.querySelector('.domain-backfill-badge')?.textContent).toBe('由智能体补全');
    const fieldByKey = (key: string) => drawer.querySelector<HTMLLabelElement>(`.field[data-backfill-key="${key}"]`)!;
    expect(fieldByKey('scope').querySelector('.domain-lock-state')?.textContent).toBe('已锁定 · 智能体不会改');
    expect(fieldByKey('scope').querySelector<HTMLTextAreaElement>('textarea')!.readOnly).toBe(true);
    expect(fieldByKey('scope').querySelector<HTMLTextAreaElement>('textarea')!.value).toBe('原范围');
    expect(fieldByKey('non_goals').querySelector('.domain-lock-state')?.textContent).toBe('可回填');
    expect(fieldByKey('non_goals').querySelector<HTMLTextAreaElement>('textarea')!.readOnly).toBe(false);
    expect(fieldByKey('non_goals').textContent).toContain('由智能体依据资料 mat_0001 回填');
    expect(fieldByKey('terms').textContent).toContain('人工确认');

    // 切换锁：cqs 锁定 → PATCH brief_locks；scope 解除锁定 → PATCH brief_locks
    const clickFieldButton = async (key: string, text: string) => {
      const btn = [...fieldByKey(key).querySelectorAll<HTMLButtonElement>('button')]
        .find((b) => b.textContent?.trim() === text)!;
      expect(btn).toBeTruthy();
      await act(async () => { btn.click(); });
      await flush();
    };
    await clickFieldButton('cqs', '锁定');
    expect(lockBodies[0]).toEqual({ brief_locks: ['scope', 'cqs'] });
    expect(fieldByKey('cqs').querySelector('.domain-lock-state')?.textContent).toBe('已锁定 · 智能体不会改');
    expect(fieldByKey('cqs').querySelector<HTMLTextAreaElement>('textarea')!.readOnly).toBe(true);
    await clickFieldButton('scope', '解除锁定');
    expect(lockBodies[1]).toEqual({ brief_locks: ['cqs'] });
    expect(fieldByKey('scope').querySelector('.domain-lock-state')?.textContent).toBe('可回填');

    // #712：「让智能体补全项目目标」首屏回答三问，折叠区保留短指令与工具名
    const backfillBtn = [...drawer.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim() === '让智能体补全项目目标')!;
    await act(async () => { backfillBtn.click(); });
    const panel = drawer.querySelector<HTMLElement>('.domain-backfill-panel')!;
    expect(panel).toBeTruthy();
    expect(panel.getAttribute('aria-label')).toBe('让智能体补全项目目标');
    const panelFirst = panel.cloneNode(true) as HTMLElement;
    panelFirst.querySelectorAll('details').forEach((node) => node.remove());
    expect(panelFirst.textContent).toContain('要不要接');
    expect(panelFirst.textContent).toContain('怎么接');
    expect(panelFirst.textContent).toContain('接了做什么');
    expect(panelFirst.textContent).toContain('没有可用的智能体，直接在下面 7 项里自己填，效果一样');
    expect(panelFirst.textContent).not.toContain('domain_project_brief_update');
    expect(panelFirst.textContent).not.toContain('/mcp/project');
    const backfillFold = panel.querySelector<HTMLDetailsElement>('details.domain-backfill-details')!;
    expect(backfillFold.open).toBe(false);
    expect(backfillFold.textContent).toContain('读资料要有出处');
    expect(backfillFold.textContent).toContain('domain_project_brief_update');
    for (const tool of ['domain_project_context', 'domain_project_materials', 'domain_project_material_read', 'domain_project_brief_update']) {
      expect(backfillFold.textContent).toContain(tool);
    }
    // 不在补全动作里嵌入 ADMIN 签发：没有签发按钮，凭证在顶部接入设置
    expect([...panel.querySelectorAll<HTMLButtonElement>('button')].some((b) => b.textContent?.includes('签发'))).toBe(false);
    const copyAll = [...panel.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim() === '复制给智能体的内容')!;
    await act(async () => { copyAll.click(); });
    const copied = (navigator.clipboard.writeText as unknown as { mock: { calls: string[][] } }).mock.calls.at(-1)?.[0] || '';
    expect(copied).toContain('domain_project_brief_update');
    expect(copied).toContain('凭证与端点由用户提供；先调用 domain_project_context 读取项目上下文，再按以上指令执行。');
    expect(copied).not.toContain('接入设置');
    expect(copied).not.toContain('http://127.0.0.1:9000/mcp/project');
    expect(copied).not.toContain('oa_agent_plain_708');
    // 顶部接入设置签发凭证（常设区）
    const issueBtn = [...drawer.querySelectorAll<HTMLButtonElement>('.domain-access-settings button')]
      .find((b) => b.textContent?.trim() === '签发 AGENT_TOKEN')!;
    await act(async () => { issueBtn.click(); });
    await flush();
    expect(drawer.querySelector('.domain-access-settings')?.textContent).toContain('oa_agent_plain_708');
    expect(fetchMock.mock.calls.some((call) => (call[1] as RequestInit | undefined)?.method === 'PATCH')).toBe(true);
  });

  it('#708 资料正文默认折叠；目标阶段顶部可跳回资料正文并展开定位', async () => {
    const detail = base708({ status: 'draft' });
    const fetchMock = stubApi([
      { match: (url) => url.endsWith('/api/domain-projects?include_archived=true'), reply: () => ({ projects: [detail], count: 1 }) },
      {
        match: (url) => url.includes('/api/domain-projects/proj_708/materials/mat_0001/content'),
        reply: () => ({
          project_id: 'proj_708', material_id: 'mat_0001', file_id: 'mat_0001', format: 'docx',
          track: 'convert', convert_status: 'converted', chars: 6, source: 'md',
          content: '制度正文内容', material: material708,
        }),
      },
      { match: (url) => url.endsWith('/api/domain-projects/proj_708/team'), reply: () => team708 },
      { match: (url) => url.endsWith('/api/domain-projects/proj_708'), reply: () => detail },
    ]);
    await render({ active: 'domains-projects', projectId: 'proj_708' });
    const drawer = container!.querySelector<HTMLElement>('.domain-project-drawer')!;
    // 草稿默认落「资料」，资料正文折叠
    expect(activeStageLabel(drawer)).toBe('资料');
    const preview = drawer.querySelector<HTMLDetailsElement>('details.domain-material-preview')!;
    expect(preview).toBeTruthy();
    expect(preview.open).toBe(false);
    // 资料阶段不含项目目标；切到目标阶段不含资料快照
    expect(drawer.textContent).not.toContain('项目目标 · 这个包要做什么');
    await openStage(drawer, '目标');
    expect(drawer.textContent).not.toContain('资料快照');
    expect(drawer.textContent).toContain('项目目标 · 这个包要做什么');
    // 目标阶段顶部跳回资料正文：切阶段、展开预览并拉正文
    const jump = [...drawer.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim() === '查看资料正文')!;
    expect(jump).toBeTruthy();
    await act(async () => { jump.click(); });
    await flush();
    await flush();
    expect(activeStageLabel(drawer)).toBe('资料');
    expect(drawer.querySelector<HTMLDetailsElement>('details.domain-material-preview')!.open).toBe(true);
    expect(fetchMock.mock.calls.some((call) => String(call[0]).includes('/materials/mat_0001/content'))).toBe(true);
    expect(drawer.querySelector('.domain-material-content')?.textContent).toContain('制度正文内容');
  });
});

describe('#712 / #713 / #714 项目页接入引导、验收可理解性与开发回音卡', () => {
  const teamStub = {
    project_id: 'proj_ux', team_id: 'team_ux', team_template: 'light', team_template_label: '轻量',
    team_template_source: 'recommended', team_template_locked_at: null, compliance_required: false,
    template_options: [], roles: [], sessions: [], tokens: [], tokens_masked: [],
    agent_count: 0, session_count: 0, token_count: 0, has_self_review: false,
    isolation: { agent_count: 0, session_count: 0, token_count: 0, token_granularity: '项目级（共享）', workspace: '共享项目工作区', concurrency: 1 },
    role_runs: [], can_edit: false, can_edit_reason: null, p1_can_edit: false, p1_locked_reason: null,
    p1_enabled: false, can_manage_p1: false, can_manage_reason: null,
  };
  const material = (id: string) => ({
    material_id: id, file_id: id, filename: `${id}.txt`, format: 'txt', ext: 'txt',
    track: 'inline', sha256: 'a'.repeat(64), size: 10, convert_status: 'native', chars: 4,
    tags: [], referenced_by: [], origin: { kind: 'upload' }, snapshot_path: `input/materials/raw/${id}.txt`,
  });
  const artifact = (seq: number, extra: Record<string, unknown> = {}) => ({
    artifact_seq: seq, filename: `pkg-${seq}.zip`, size: 100, sha256: 'x', checksum: 'cs', content_id: 'sha256:cs',
    submitted_by: 'agent-1', submitted_at: '2026-12-20T01:00:00+00:00', source: 'mcp', ...extra,
  });
  const validation = (ok: boolean, overrides: Record<string, unknown> = {}) => ({
    ok, status: ok ? 'installable' : 'fix', artifact_seq: 1, checksum: 'cs', content_id: 'sha256:cs',
    checks: [{ name: 'contract', ok, detail: ok ? '契约校验通过' : '缺 guide.json' }],
    errors: ok ? [] : ['guide.json 缺少 required_slots'],
    fixes: ok ? [] : ['补齐 guide_required_slots 后重新提交。'],
    validated_by: 'admin', validated_at: '2026-12-20T01:01:00+00:00', ...overrides,
  });
  const base = (overrides: Record<string, unknown> = {}) => ({
    id: 'proj_ux', name: '体验项目', status: 'brief_ready', archived: false, dev_agent: '',
    package_name: 'ux_pkg', source_kind: 'managed', updated_at: '2026-12-20T01:00:00+00:00',
    pending_human: false, artifact_seq: null, current_artifact_seq: null, approved_artifact_seq: null,
    activated_version: null, installed_version: null,
    brief: { goal: '目标', scope: [], non_goals: [], cqs: [], terms: [], examples: [], rules_source: '', acceptance: [] },
    brief_locks: [], brief_sources: {}, brief_backfill: null,
    task_packet: null, artifacts: [], validation: null, reviews: [], releases: [], timeline: [],
    install_records: [], activate_records: [], tokens: [],
    source: { kind: 'managed', has_snapshot: false, has_unsynced_changes: false, uses_snapshot_for_install: true },
    team_template: 'light', team_template_source: 'recommended', team_template_locked_at: null,
    mcp_endpoint: 'http://127.0.0.1:9123/mcp/project',
    materials: { project_id: 'proj_ux', count: 0, total: 0, materials_id: null, materials: [] },
    ...overrides,
  });
  const open = async (detail: Record<string, unknown>, extraRoutes: Parameters<typeof stubApi>[0] = []) => {
    stubApi([
      { match: (url) => url.endsWith('/api/domain-projects?include_archived=true'), reply: () => ({ projects: [detail], count: 1 }) },
      ...extraRoutes,
      { match: (url) => url.endsWith('/api/domain-projects/proj_ux/team'), reply: () => teamStub },
      { match: (url) => url.endsWith('/api/domain-projects/proj_ux'), reply: () => detail },
    ]);
    await render({ active: 'domains-projects', projectId: 'proj_ux' });
    return container!.querySelector<HTMLElement>('.domain-project-drawer')!;
  };

  it('#712 补全面板首屏三段用户说明；条件建议覆盖资料 0/1/2 × 空项 0/3/7', async () => {
    const cases: Array<{ materials: number; empty: number; expectRecommend: boolean }> = [];
    for (const materials of [0, 1, 2]) for (const empty of [0, 3, 7]) {
      cases.push({ materials, empty, expectRecommend: materials >= 1 && empty >= 3 });
    }
    const keys = ['scope', 'non_goals', 'cqs', 'terms', 'examples', 'rules_source', 'acceptance'];
    for (const item of cases) {
      act(() => root!.unmount());
      root = createRoot(container!);
      const mats = [material('mat_1'), material('mat_2')];
      const brief: Record<string, unknown> = {
        goal: '目标', scope: [], non_goals: [], cqs: [], terms: [], examples: [], rules_source: '', acceptance: [],
        materials: mats.slice(0, item.materials).map((m) => m.material_id),
      };
      // 空项数：前 (7-empty) 项填上值，其余留空
      keys.slice(0, 7 - item.empty).forEach((key) => {
        brief[key] = key === 'rules_source' ? '制度' : ['已填'];
      });
      const detail = base({
        brief,
        materials: { project_id: 'proj_ux', count: item.materials, total: item.materials, materials_id: item.materials ? 'm1' : null, materials: mats.slice(0, item.materials) },
      });
      const drawer = await open(detail);
      const panelBtn = [...drawer.querySelectorAll<HTMLButtonElement>('button')]
        .find((b) => b.textContent?.trim() === '让智能体补全项目目标')!;
      await act(async () => { panelBtn.click(); });
      const panel = drawer.querySelector<HTMLElement>('.domain-backfill-panel')!;
      const first = panel.cloneNode(true) as HTMLElement;
      first.querySelectorAll('details').forEach((node) => node.remove());
      const text = first.textContent || '';
      expect(text).toContain('要不要接');
      expect(text).toContain('怎么接');
      expect(text).toContain('接了做什么');
      expect(text).toContain('没有可用的智能体，直接在下面 7 项里自己填，效果一样');
      expect(text).not.toContain('domain_project_brief_update');
      expect(text).not.toContain('/mcp/project');
      if (item.expectRecommend) {
        expect(text, `${item.materials}/${item.empty}`).toContain(`已引用 ${item.materials} 份资料，其中 ${item.empty} 项说明还没填。建议交给智能体逐条提炼并标出出处；你只需核对。`);
      } else {
        expect(text, `${item.materials}/${item.empty}`).toContain('说明项不多或资料较少，自己填更快。随时可以回来改用智能体。');
        expect(text, `${item.materials}/${item.empty}`).not.toContain('建议交给智能体');
      }
    }
  });

  it('#712 接入设置常设区默认折叠、端点按当前主机、复制配置与签发/吊销闭环', async () => {
    const postCalls: Array<{ url: string; body: Record<string, unknown> }> = [];
    const detail = base({
      tokens: [{
        token_id: 'tok_old', project_id: 'proj_ux', actor: 'agent:proj_ux', agent_id: null, role_group: null,
        created_at: '2026-12-20T01:00:00+00:00', expires_at: '2027-01-01T00:00:00+00:00',
        revoked: false, expired: false, active: true,
      }],
    });
    const fetchMock = stubApi([
      { match: (url) => url.endsWith('/api/domain-projects?include_archived=true'), reply: () => ({ projects: [detail], count: 1 }) },
      {
        match: (url, init) => url.endsWith('/api/admin/agent-tokens') && init?.method === 'POST',
        reply: (_url, init) => {
          const body = JSON.parse(String(init?.body || '{}')) as Record<string, unknown>;
          postCalls.push({ url: '/api/admin/agent-tokens', body });
          return { token: 'oa_agent_new_712', token_id: 'tok_712', project_id: 'proj_ux', expires_at: '2027-01-01T00:00:00+00:00', actor: 'agent:proj_ux' };
        },
      },
      {
        match: (url, init) => url.endsWith('/api/admin/agent-tokens/tok_old') && init?.method === 'DELETE',
        reply: () => ({ ok: true, token: { token_id: 'tok_old' } }),
      },
      { match: (url) => url.endsWith('/api/domain-projects/proj_ux/team'), reply: () => teamStub },
      { match: (url) => url.endsWith('/api/domain-projects/proj_ux'), reply: () => detail },
    ]);
    await render({ active: 'domains-projects', projectId: 'proj_ux' });
    const drawer = container!.querySelector<HTMLElement>('.domain-project-drawer')!;
    // 常设区在抽屉顶部、阶段导航外；默认折叠
    const access = drawer.querySelector<HTMLDetailsElement>('.domain-access-settings')!;
    expect(access).toBeTruthy();
    expect(access.open).toBe(false);
    expect(access.compareDocumentPosition(drawer.querySelector('.domain-stage-nav')!)).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
    expect(access.querySelector('summary')?.textContent).toContain('接入设置');
    expect(access.querySelector('summary')?.textContent).toContain('一次性设置，与阶段无关，做一次即可');
    // 展开后端点按当前访问主机 + 后端端口
    await act(async () => {
      const summary = access.querySelector('summary')!;
      summary.click();
    });
    expect(access.textContent).toContain(`http://${window.location.hostname}:9123/mcp/project`);
    expect(access.textContent).not.toContain('默认本机地址');
    const expectedConfig = JSON.stringify({ mcpServers: { 'ontology-project': { type: 'http', url: `http://${window.location.hostname}:9123/mcp/project` } } }, null, 2);
    expect(access.querySelector('.domain-mcp-config')?.textContent).toBe(expectedConfig);
    expect(access.textContent).toContain('首次使用时把这段加入智能体客户端的 MCP 配置，之后只需发送复制的指令');
    expect(access.textContent).toContain('客户端配置只含地址；调用工具时把签发的 AGENT_TOKEN 作为 token 参数传给工具（服务端同机也可用环境变量 ONTOLOGY_AGENT_TOKEN）。');
    expect(access.textContent).toContain('外部智能体运行在容器内时，把客户端地址的主机换成它能访问的地址（例如 host.docker.internal），同时服务端以 --allowed-hosts host.docker.internal:* 放行。');
    const copyConfig = [...access.querySelectorAll<HTMLButtonElement>('button')].find((b) => b.textContent?.trim() === '复制配置')!;
    await act(async () => { copyConfig.click(); });
    expect((navigator.clipboard.writeText as unknown as { mock: { calls: string[][] } }).mock.calls.at(-1)?.[0]).toBe(expectedConfig);
    // 签发 / 明文只显示一次 / 列表 / 吊销
    const issue = [...access.querySelectorAll<HTMLButtonElement>('button')].find((b) => b.textContent?.trim() === '签发 AGENT_TOKEN')!;
    await act(async () => { issue.click(); });
    await flush();
    expect(postCalls[0]?.body).toMatchObject({ project_id: 'proj_ux', expires_in_seconds: 86400 });
    const accessAfter = drawer.querySelector<HTMLElement>('.domain-access-settings')!;
    expect(accessAfter.querySelector('.domain-token-once')?.textContent).toContain('oa_agent_new_712');
    expect(accessAfter.textContent).toContain('tok_old');
    const revoke = [...accessAfter.querySelectorAll<HTMLButtonElement>('button')].find((b) => b.textContent?.trim() === '吊销')!;
    await act(async () => { revoke.click(); });
    await flush();
    expect(fetchMock.mock.calls.some((call) => String(call[0]).endsWith('/api/admin/agent-tokens/tok_old') && (call[1] as RequestInit | undefined)?.method === 'DELETE')).toBe(true);
    // 阶段内（目标 / 交接）没有独立签发按钮，只有回指
    await openStage(drawer, '交接');
    const stage = drawer.querySelector<HTMLElement>('.domain-stage-content')!;
    expect([...stage.querySelectorAll<HTMLButtonElement>('button')].some((b) => b.textContent?.includes('签发'))).toBe(false);
    expect(stage.textContent).toContain('客户端配置与访问凭证在抽屉顶部「接入设置」，已配过可跳过');
    await openStage(drawer, '目标');
    const goalStage = drawer.querySelector<HTMLElement>('.domain-stage-content')!;
    expect([...goalStage.querySelectorAll<HTMLButtonElement>('button')].some((b) => b.textContent?.includes('签发'))).toBe(false);
    expect(goalStage.textContent).toContain('请先在项目顶部「接入设置」签发或配置');
  });

  it('#712 端点字段缺失时回落默认本机地址并标注', async () => {
    const detail = base({ mcp_endpoint: undefined });
    const drawer = await open(detail);
    const access = drawer.querySelector<HTMLElement>('.domain-access-settings')!;
    expect(access.textContent).toContain(`http://${window.location.hostname}:9000/mcp/project`);
    expect(access.textContent).toContain('默认本机地址');
  });

  it('#713 验收首屏四态动作链、多包关系与审核/发布检查拆分', async () => {
    const states = [
      { detail: base({ status: 'draft', brief: { goal: '' } }), lead: '把智能体交付的 zip 传上来', chain: '提交 → 自动检查 → 批准或退回' },
      {
        detail: base({
          status: 'needs_fix', artifact_seq: 1, current_artifact_seq: 1,
          artifacts: [artifact(1)], validation: validation(false),
        }),
        lead: '让智能体按修复清单改一版再交', chain: '复制修复清单 → 交给智能体 → 提交新包',
      },
      {
        detail: base({
          status: 'ready_for_review', artifact_seq: 1, current_artifact_seq: 1,
          artifacts: [artifact(1)], validation: validation(true),
        }),
        lead: '确认能否接受这一份产物', chain: '看校验报告 → 通过 / 退回',
      },
      {
        detail: base({
          status: 'approved', artifact_seq: 1, current_artifact_seq: 1, approved_artifact_seq: 1,
          artifacts: [artifact(1)], validation: validation(true),
        }),
        lead: '到「发布」生成版本', chain: '发布前检查 → 生成 release',
      },
    ];
    for (const item of states) {
      act(() => root!.unmount());
      root = createRoot(container!);
      const drawer = await open(item.detail);
      await openStage(drawer, '验收');
      const guide = drawer.querySelector<HTMLElement>('.domain-accept-guide')!;
      expect(guide).toBeTruthy();
      expect(guide.textContent).toContain(item.lead);
      expect(guide.textContent).toContain(item.chain);
      expect(drawer.querySelector('.domain-stage-content')!.textContent).not.toContain('能否进入发布');
    }
    // 多包关系说明与状态标记
    act(() => root!.unmount());
    root = createRoot(container!);
    const detail = base({
      status: 'ready_for_review', artifact_seq: 3, current_artifact_seq: 3,
      artifacts: [artifact(1, { source: 'upload', submitted_by: 'me' }), artifact(2), artifact(3)],
      validation: validation(true, { artifact_seq: 3 }),
    });
    const drawer = await open(detail);
    const content = drawer.querySelector<HTMLElement>('.domain-stage-content')!;
    expect(content.textContent).toContain('每次提交生成新编号，只审最新一份；新提交会清掉上一份的批准，旧包只留档。');
    const items = [...content.querySelectorAll<HTMLLIElement>('.domain-artifact-list li')];
    expect(items.map((li) => li.querySelector('.badge')?.textContent)).toEqual(['当前待审', '历史留档', '历史留档']);
    expect(items[0].textContent).toContain('pkg-3.zip');
    expect(items[2].textContent).toContain('pkg-1.zip');
    expect(items[2].textContent).toContain('me');
    expect(items[2].textContent).not.toContain('sha256:cs');
  });

  it('#713 审核依据 manual 项给判断材料、T4 待裁定条目与包内文件；发布前检查分组与回指', async () => {
    const detail = base({
      status: 'ready_for_review', artifact_seq: 2, current_artifact_seq: 2,
      artifacts: [artifact(2)], validation: validation(true, { artifact_seq: 2 }),
    });
    const tasks = [
      { task: 'T1', gate: '领域选型', result: 'manual', evidence: { note: 't1' } },
      { task: 'T2', gate: '结构设计', result: 'pass', evidence: { classes: 3 } },
      { task: 'T3', gate: '本体构建', result: 'pass', evidence: { triples: 10 } },
      {
        task: 'T4', gate: '推理验证', result: 'manual',
        evidence: {
          summary: { verifiable: 1, evidence: 0, undecided: 1, unknown: 0 },
          by_rule: [{ id: 'R2', verdict: 'verifiable', gaps: ['no_negative'], reason: '缺反例' }],
          by_case: [
            { id: 'Q01', rule: 'R1', source: 'cq_tests', verdict: 'verifiable' },
            { id: 'C-05', rule: 'R2', source: 'checks', verdict: 'undecided', detail: 'mode_decision' },
          ],
          human_review: ['C-05'], old_shape_note: null,
        },
      },
      { task: 'T5', gate: '领域包接入', result: 'pass', evidence: {} },
      { task: 'T6', gate: '总结回流', result: 'manual', evidence: { note: 't6' } },
    ];
    const readyConditions = [
      { key: 'contract_validation', label: '契约校验 installable', ok: true, evidence: {} },
      { key: 'materials_snapshot', label: '资料快照与 brief 一致', ok: true, evidence: {} },
      { key: 'artifact_approved', label: '当前 artifact 已人工批准', ok: true, evidence: {} },
      { key: 'release_created', label: '已由已批准 artifact 创建 release', ok: false, evidence: {} },
      { key: 'gates', label: 'T1–T6 六任务 gate 无 fail', ok: true, evidence: {} },
    ];
    stubApi([
      { match: (url) => url.endsWith('/api/domain-projects?include_archived=true'), reply: () => ({ projects: [detail], count: 1 }) },
      {
        match: (url) => url.endsWith('/api/domain-projects/proj_ux/gates'),
        reply: () => ({
          project_id: 'proj_ux', artifact_seq: 2, tasks,
          summary: { ok: false, pass: 3, fail: 0, manual: 3, exit_code: 2 },
          ready: false, ready_conditions: readyConditions,
        }),
      },
      {
        match: (url) => url.includes('/api/domain-projects/proj_ux/artifact-files'),
        reply: () => ({
          project_id: 'proj_ux', artifact_seq: 2, count: 4,
          files: [
            { kind: 'spec', label: '领域规格书', name: 'DOMAIN_SPEC.md', size: 10, content: '规格书正文' },
            { kind: 'cases', label: '题集', name: 'cq_tests.json', size: 10, content: '{"cases":[]}' },
            { kind: 'checks', label: 'checks.json', name: 'checks.json', size: 10, content: '{"checks":[]}' },
            { kind: 'structure', label: '结构对照表', name: 'STRUCTURE.md', size: 10, content: '结构对照正文' },
          ],
        }),
      },
      { match: (url) => url.endsWith('/api/domain-projects/proj_ux/team'), reply: () => teamStub },
      { match: (url) => url.endsWith('/api/domain-projects/proj_ux'), reply: () => detail },
    ]);
    await render({ active: 'domains-projects', projectId: 'proj_ux' });
    const drawer = container!.querySelector<HTMLElement>('.domain-project-drawer')!;
    // 验收阶段：审核依据，不是发布结论
    expect(drawer.querySelector('.domain-stage-content')!.textContent).not.toContain('交付前检查');
    const auditSection = [...drawer.querySelectorAll<HTMLElement>('.domain-detail-section')]
      .find((s) => s.querySelector('h4')?.textContent === '审核依据')!;
    expect(auditSection).toBeTruthy();
    expect(auditSection.textContent).toContain('这几项供你决定通过、退回或拒绝；不是发布结论');
    const runAudit = [...auditSection.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim() === '运行审核依据（只读）')!;
    await act(async () => { runAudit.click(); });
    await flush();
    expect(auditSection.textContent).not.toContain('能否进入发布');
    expect(auditSection.textContent).not.toContain('已创建 release');
    expect(auditSection.textContent).not.toContain('发布前就绪');
    const manualDetails = [...auditSection.querySelectorAll<HTMLDetailsElement>('details.domain-manual-detail')];
    expect(manualDetails).toHaveLength(3);
    for (const d of manualDetails) {
      expect(d.open).toBe(false);
      expect(d.textContent).toContain('判断要点');
      expect(d.textContent).toContain('去哪看');
    }
    expect(auditSection.textContent).toContain('概念边界、可推理规则密度、业务锚点');
    expect(auditSection.textContent).toContain('包内《领域规格书》');
    expect(auditSection.textContent).toContain('包内题集与 checks.json 的正例 / 反例 / 边界例');
    expect(auditSection.textContent).toContain('包内结构对照表与偏差说明');
    expect(auditSection.textContent).toContain('C-05');
    expect(auditSection.textContent).toContain('规则 R2');
    expect(auditSection.textContent).toContain('预期不可判');
    expect(auditSection.textContent).toContain('规格书正文');
    expect(auditSection.textContent).toContain('结构对照正文');
    // 发布阶段：发布前检查在生成 release 上方；发布前就绪按子集算
    await openStage(drawer, '发布');
    const releaseContent = drawer.querySelector<HTMLElement>('.domain-stage-content')!;
    const headings = [...releaseContent.querySelectorAll<HTMLElement>('.domain-detail-section h4')].map((h) => h.textContent);
    expect(headings.indexOf('发布前检查')).toBeLessThan(headings.indexOf('发布版本与版本生命周期'));
    const precheck = releaseContent.querySelector<HTMLElement>('.domain-release-precheck')!;
    expect(precheck.textContent).toContain('生成版本前最后一次确认，只读');
    expect(precheck.textContent).toContain('发布前就绪：是');
    expect(precheck.textContent).toContain('契约校验 installable');
    expect(precheck.textContent).toContain('资料快照一致');
    expect(precheck.textContent).toContain('当前产物已批准');
    expect(precheck.textContent).toContain('六任务无 fail');
    expect(precheck.textContent).toContain('回指验收阶段「审核依据」');
    expect(precheck.textContent).toContain('生成版本后自动成立');
    expect(precheck.textContent).toContain('不计入发布前结论');
    const backToAudit = [...precheck.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim() === '查看审核依据')!;
    await act(async () => { backToAudit.click(); });
    await flush();
    expect(activeStageLabel(drawer)).toBe('验收');
  });

  it('#713 审核意见文案、按钮语义、折叠证据、退回反馈卡与交接回灌提示', async () => {
    let detail: Record<string, unknown> = base({
      status: 'needs_fix', artifact_seq: 1, current_artifact_seq: 1,
      artifacts: [artifact(1)], validation: validation(false, { artifact_seq: 1 }),
      task_packet: { markdown: '# 任务包\n旧任务包', dev_prompt: '开发提示' },
    });
    let planCalls = 0;
    const fetchMock = stubApi([
      { match: (url) => url.endsWith('/api/domain-projects?include_archived=true'), reply: () => ({ projects: [detail], count: 1 }) },
      {
        match: (url, init) => url.endsWith('/api/domain-projects/proj_ux/reviews') && init?.method === 'POST',
        reply: (_url, init) => {
          const body = JSON.parse(String(init?.body || '{}')) as Record<string, unknown>;
          detail = {
            ...detail,
            status: 'needs_fix',
            review_feedback: {
              artifact_seq: body.artifact_seq, decision: body.decision, comment: body.comment,
              errors: ['guide.json 缺少 required_slots'], fixes: ['补齐 guide_required_slots 后重新提交。'],
            },
            reviews: [{
              review_id: 'rev_713', artifact_seq: body.artifact_seq, decision: body.decision,
              comment: body.comment, reviewed_by: 'admin', created_at: '2026-12-20T02:00:00+00:00',
            }],
          };
          return detail.reviews ? (detail.reviews as unknown[])[0] : {};
        },
      },
      {
        match: (url, init) => url.endsWith('/api/domain-projects/proj_ux/plan') && init?.method === 'POST',
        reply: () => {
          planCalls += 1;
          detail = { ...detail, status: 'planned', task_packet: { markdown: '# 任务包\n## 上一轮反馈（来自 #1 产物）', dev_prompt: '开发提示' } };
          return detail;
        },
      },
      { match: (url) => url.endsWith('/api/domain-projects/proj_ux/team'), reply: () => teamStub },
      { match: (url) => url.endsWith('/api/domain-projects/proj_ux'), reply: () => detail },
    ]);
    await render({ active: 'domains-projects', projectId: 'proj_ux' });
    const drawer = container!.querySelector<HTMLElement>('.domain-project-drawer')!;
    const content = drawer.querySelector<HTMLElement>('.domain-stage-content')!;
    const decisionSection = [...content.querySelectorAll<HTMLElement>('.domain-detail-section')]
      .find((s) => s.querySelector('h4')?.textContent === '人工决定')!;
    const textarea = decisionSection.querySelector<HTMLTextAreaElement>('textarea')!;
    expect(textarea.placeholder).toBe('退回时填写：告诉智能体要改什么。通过时填写只作记录。');
    expect(decisionSection.textContent).toContain('退回/拒绝时写入下一轮任务包；通过时只留审计记录。');
    const evidenceFold = decisionSection.querySelector<HTMLDetailsElement>('details.domain-evidence-builder')!;
    expect(evidenceFold).toBeTruthy();
    expect(evidenceFold.open).toBe(false);
    expect(evidenceFold.querySelector('summary')?.textContent).toBe('补充证据（可选，用于说明判断依据）');
    const buttonTexts = [...decisionSection.querySelectorAll<HTMLButtonElement>('.domains-actions button')].map((b) => b.textContent?.trim());
    expect(buttonTexts).toEqual(['通过并进入发布', '退回修改', '拒绝（终止项目）']);
    // 填写意见并退回
    await act(async () => {
      const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')!.set!;
      setter.call(textarea, 'CQ 的预期结果写成了自然语言，需要改成 SPARQL 可判的断言。');
      textarea.dispatchEvent(new Event('input', { bubbles: true }));
    });
    const returnBtn = [...decisionSection.querySelectorAll<HTMLButtonElement>('.domains-actions button')]
      .find((b) => b.textContent?.trim() === '退回修改')!;
    await act(async () => { returnBtn.click(); });
    await flush();
    const card = drawer.querySelector<HTMLElement>('.domain-feedback-card')!;
    expect(card).toBeTruthy();
    expect(card.textContent).toContain('反馈已生成');
    const copyFeedback = [...card.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim() === '复制反馈给智能体')!;
    await act(async () => { copyFeedback.click(); });
    const copied = (navigator.clipboard.writeText as unknown as { mock: { calls: string[][] } }).mock.calls.at(-1)?.[0] || '';
    expect(copied).toContain('产物 #1');
    expect(copied).toContain('退回修改');
    expect(copied).toContain('CQ 的预期结果写成了自然语言');
    expect(copied).toContain('契约校验 · 不通过：guide.json 缺少 required_slots');
    expect(copied).toContain('修复建议：补齐 guide_required_slots 后重新提交。');
    expect(copied).toContain('domain_project_reviews');
    expect(copied).toContain('domain_project_artifact_submit');
    // 交接阶段提示有上一轮反馈，按钮改为按反馈重新生成
    await openStage(drawer, '交接');
    const handoff = drawer.querySelector<HTMLElement>('.domain-stage-content')!;
    expect(handoff.textContent).toContain('有上一轮反馈，重新生成后智能体可以读到');
    const regen = [...handoff.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim() === '按上一轮反馈重新生成任务包')!;
    expect(regen).toBeTruthy();
    await act(async () => { regen.click(); });
    await flush();
    expect(planCalls).toBe(1);
    expect(fetchMock.mock.calls.some((call) => String(call[0]).endsWith('/api/domain-projects/proj_ux/plan'))).toBe(true);
  });

  it('#713 通过时不显示反馈卡；交接空任务包时可直接生成任务包', async () => {
    let detail: Record<string, unknown> = base({
      status: 'ready_for_review', artifact_seq: 1, current_artifact_seq: 1,
      artifacts: [artifact(1)], validation: validation(true, { artifact_seq: 1 }),
    });
    stubApi([
      { match: (url) => url.endsWith('/api/domain-projects?include_archived=true'), reply: () => ({ projects: [detail], count: 1 }) },
      {
        match: (url, init) => url.endsWith('/api/domain-projects/proj_ux/reviews') && init?.method === 'POST',
        reply: () => {
          detail = { ...detail, status: 'approved', approved_artifact_seq: 1 };
          return { review_id: 'r1', artifact_seq: 1, decision: 'approve', comment: '', reviewed_by: 'admin', created_at: '2026-12-20T02:00:00+00:00' };
        },
      },
      { match: (url) => url.endsWith('/api/domain-projects/proj_ux/team'), reply: () => teamStub },
      { match: (url) => url.endsWith('/api/domain-projects/proj_ux'), reply: () => detail },
    ]);
    await render({ active: 'domains-projects', projectId: 'proj_ux' });
    const drawer = container!.querySelector<HTMLElement>('.domain-project-drawer')!;
    const approve = [...drawer.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim() === '通过并进入发布')!;
    await act(async () => { approve.click(); });
    await flush();
    expect(drawer.querySelector('.domain-feedback-card')).toBeNull();
    expect(drawer.textContent).not.toContain('复制反馈给智能体');
    // 空任务包的交接阶段露出生成入口
    act(() => root!.unmount());
    root = createRoot(container!);
    let planned = 0;
    const emptyDetail = base({ status: 'brief_ready' });
    const f = stubApi([
      { match: (url) => url.endsWith('/api/domain-projects?include_archived=true'), reply: () => ({ projects: [emptyDetail], count: 1 }) },
      {
        match: (url, init) => url.endsWith('/api/domain-projects/proj_ux/plan') && init?.method === 'POST',
        reply: () => { planned += 1; return { ...emptyDetail, status: 'planned', task_packet: { markdown: '# 任务包', dev_prompt: '' } }; },
      },
      { match: (url) => url.endsWith('/api/domain-projects/proj_ux/team'), reply: () => teamStub },
      { match: (url) => url.endsWith('/api/domain-projects/proj_ux'), reply: () => emptyDetail },
    ]);
    await render({ active: 'domains-projects', projectId: 'proj_ux' });
    const d = container!.querySelector<HTMLElement>('.domain-project-drawer')!;
    await openStage(d, '交接');
    const gen = [...d.querySelectorAll<HTMLButtonElement>('.domain-stage-content button')]
      .find((b) => b.textContent?.trim() === '生成任务包')!;
    expect(gen).toBeTruthy();
    await act(async () => { gen.click(); });
    await flush();
    expect(planned).toBe(1);
    expect(f.mock.calls.some((call) => String(call[0]).endsWith('/api/domain-projects/proj_ux/plan'))).toBe(true);
    // #747：目标阶段不再渲染生成按钮，只留说明与跳转
    await openStage(d, '目标');
    expect([...d.querySelectorAll<HTMLButtonElement>('.domain-stage-content button')]
      .some((b) => b.textContent?.trim() === '生成任务包')).toBe(false);
    expect(d.querySelector('.domain-stage-content')?.textContent).toContain('到交接生成任务包');
  });

  it('#714 开发阶段五态回音卡、无交接清单、阶段倒挂修正与无通用引导条', async () => {
    const packet = { markdown: '# 任务包', dev_prompt: '开发提示' };
    const cases = [
      {
        name: 'S0', detail: base({ status: 'draft', brief: { goal: '' } }), title: '还没生成任务包',
        primary: '去交接生成任务包', secondary: '',
      },
      {
        name: 'S1', detail: base({
          status: 'planned', task_packet: packet,
          timeline: [{ ts: '2026-12-20T01:00:00+00:00', action: 'project.planned', actor: 'admin', result: 'ok' }],
        }),
        title: '正在等智能体交回产物', primary: '去交接查看', secondary: '',
      },
      {
        name: 'S2', detail: base({
          status: 'submitted', artifact_seq: 1, current_artifact_seq: 1,
          artifacts: [artifact(1, { source: 'mcp', submitted_by: 'agent-9', submitted_at: '2026-12-20T01:00:00+00:00' })],
        }),
        title: '已收到第 1 版产物，但项目未生成任务包', primary: '去验收查看', secondary: '去交接生成任务包',
      },
      {
        name: 'S3', detail: base({
          status: 'ready_for_review', task_packet: packet, artifact_seq: 1, current_artifact_seq: 1,
          artifacts: [artifact(1, { source: 'upload', submitted_by: 'me', submitted_at: '2026-12-20T01:00:00+00:00' })],
          timeline: [{ ts: '2026-12-20T01:00:00+00:00', action: 'project.planned', actor: 'admin', result: 'ok' }],
        }),
        title: '已收到第 1 版产物', primary: '去验收', secondary: '',
      },
      {
        name: 'S4', detail: base({
          status: 'approved', task_packet: packet, artifact_seq: 1, current_artifact_seq: 1, approved_artifact_seq: 1,
          artifacts: [artifact(1, { source: 'mcp', submitted_by: 'agent-9', submitted_at: '2026-12-20T01:00:00+00:00' })],
          timeline: [{ ts: '2026-12-20T01:00:00+00:00', action: 'project.planned', actor: 'admin', result: 'ok' }],
        }),
        title: '当前产物已批准', primary: '去发布', secondary: '',
      },
    ];
    for (const item of cases) {
      act(() => root!.unmount());
      root = createRoot(container!);
      const drawer = await open(item.detail);
      await openStage(drawer, '开发');
      const stage = drawer.querySelector<HTMLElement>('.domain-stage-content')!;
      const card = stage.querySelector<HTMLElement>('.domain-echo-card')!;
      expect(card, item.name).toBeTruthy();
      expect(card.textContent, item.name).toContain(item.title);
      const buttons = [...card.querySelectorAll<HTMLButtonElement>('button')].map((b) => b.textContent?.trim());
      expect(buttons[0], item.name).toBe(item.primary);
      if (item.secondary) expect(buttons[1], item.name).toBe(item.secondary);
      else expect(buttons).toHaveLength(1);
      // 不再出现交接清单与伪字段/通用引导条
      expect(stage.textContent, item.name).not.toContain('交接清单');
      expect(stage.textContent, item.name).not.toContain('交给谁');
      expect(stage.textContent, item.name).not.toContain('何时交的');
      expect(stage.textContent, item.name).not.toContain('返回交接内容');
      expect(stage.querySelector('.domain-stage-lead'), item.name).toBeNull();
      // 其余阶段仍保留通用引导条
      await openStage(drawer, '资料');
      expect(drawer.querySelector('.domain-stage-lead')).toBeTruthy();
      if (item.name === 'S1') {
        expect(card.textContent).toContain('任务包生成于');
        expect(card.textContent).toContain('已等约');
        expect(card.textContent).toContain('检查访问凭证是否仍有效');
      }
      if (item.name === 'S2') {
        expect(card.textContent).toContain('第 1 版提交于');
        expect(card.textContent).toContain('agent-9');
        expect(card.textContent).toContain('来源 MCP 提交');
        expect(card.textContent).toContain('没有经过交接任务包');
        const devTab = stageTab(drawer, '开发');
        const handoffTab = stageTab(drawer, '交接');
        expect(devTab.textContent).not.toContain('未经过交接');
        expect(devTab.textContent).toContain('已完成');
        expect(handoffTab.textContent).toContain('已跳过（直接提交）');
        expect(devTab.getAttribute('title')).toContain('直接提交');
        expect(handoffTab.getAttribute('title')).toContain('直接提交');
      }
      if (item.name === 'S3') {
        expect(card.textContent).toContain('来源 界面上传');
        expect(card.textContent).toContain('me');
        expect(card.textContent).toContain('第 1 版提交于');
      }
      if (item.name === 'S4') {
        expect(card.textContent).toContain('第 1 版于');
        expect(card.textContent).toContain('提交');
      }
    }
  });
});

describe('#720–#723 项目抽屉交互、审计表与导入本体行内删除', () => {
  const teamStub = {
    project_id: 'proj_721', team_id: 'team_721', team_template: 'light', team_template_label: '轻量',
    team_template_source: 'recommended', team_template_locked_at: null, compliance_required: false,
    template_options: [], roles: [], sessions: [], tokens: [], tokens_masked: [],
    agent_count: 0, session_count: 0, token_count: 0, has_self_review: false,
    isolation: { agent_count: 0, session_count: 0, token_count: 0, token_granularity: '项目级（共享）', workspace: '共享项目工作区', concurrency: 1 },
    role_runs: [], can_edit: false, can_edit_reason: null, p1_can_edit: false, p1_locked_reason: null,
    p1_enabled: false, can_manage_p1: false, can_manage_reason: null,
  };
  const artifact = (seq: number, extra: Record<string, unknown> = {}) => ({
    artifact_seq: seq, filename: `pkg-${seq}.zip`, size: 100, sha256: 'x', checksum: `cs${seq}`, content_id: `sha256:cs${seq}`,
    submitted_by: 'agent-1', submitted_at: `2026-12-20T01:0${seq}:00+00:00`, source: 'mcp', ...extra,
  });
  const validation = (ok: boolean, seq = 1) => ({
    ok, status: ok ? 'installable' : 'fix', artifact_seq: seq, checksum: `cs${seq}`, content_id: `sha256:cs${seq}`,
    checks: [{ name: 'contract', ok, detail: ok ? '契约校验通过' : '缺 guide.json' }],
    errors: ok ? [] : ['guide.json 缺少 required_slots'], fixes: ok ? [] : ['补齐 guide_required_slots 后重新提交。'],
    validated_by: 'admin', validated_at: '2026-12-20T01:01:00+00:00',
  });
  const base = (overrides: Record<string, unknown> = {}) => ({
    id: 'proj_721', name: '交互项目', status: 'brief_ready', archived: false, dev_agent: '',
    package_name: 'old_pkg', source_kind: 'managed', updated_at: '2026-12-20T01:00:00+00:00',
    pending_human: false, artifact_seq: null, current_artifact_seq: null, approved_artifact_seq: null,
    activated_version: null, installed_version: null,
    brief: { goal: '目标', scope: [], non_goals: [], cqs: [], terms: [], examples: [], rules_source: '', acceptance: [] },
    brief_locks: [], brief_sources: {}, brief_backfill: null,
    task_packet: null, artifacts: [], validation: null, reviews: [], releases: [], timeline: [],
    install_records: [], activate_records: [], tokens: [],
    source: { kind: 'managed', has_snapshot: false, has_unsynced_changes: false, uses_snapshot_for_install: true },
    team_template: 'light', team_template_source: 'recommended', team_template_locked_at: null,
    materials: { project_id: 'proj_721', count: 0, total: 0, materials_id: null, materials: [] },
    ...overrides,
  });
  const openProject = async (detail: Record<string, unknown>, extraRoutes: Parameters<typeof stubApi>[0] = []) => {
    const fetchMock = stubApi([
      { match: (url) => url.endsWith('/api/domain-projects?include_archived=true'), reply: () => ({ projects: [detail], count: 1 }) },
      ...extraRoutes,
      { match: (url) => url.endsWith('/api/domain-projects/proj_721/team'), reply: () => teamStub },
      { match: (url) => url.endsWith('/api/domain-projects/proj_721'), reply: () => detail },
    ]);
    await render({ active: 'domains-projects', projectId: 'proj_721' });
    return { drawer: container!.querySelector<HTMLElement>('.domain-project-drawer')!, fetchMock };
  };
  const fieldByTitle = (drawer: HTMLElement, title: string) =>
    [...drawer.querySelectorAll<HTMLElement>('.domain-form-grid > .field')]
      .find((field) => field.querySelector(`[title="${title}"]`))!;

  it('#721 包名规则提示、就地预检禁用保存、保存回执与发布后锁定置灰', async () => {
    let detail: Record<string, unknown> = base();
    const patchBodies: Array<Record<string, unknown>> = [];
    const { drawer } = await openProject(base(), [
      {
        match: (url, init) => url.endsWith('/api/domain-projects/proj_721') && init?.method === 'PATCH',
        reply: (_url, init) => {
          const body = JSON.parse(String(init?.body || '{}')) as Record<string, unknown>;
          patchBodies.push(body);
          detail = {
            ...detail,
            ...(body.name !== undefined ? { name: body.name } : {}),
            ...(body.package_name !== undefined ? { package_name: body.package_name } : {}),
            updated_at: '2026-12-20T01:05:00+00:00',
          };
          return detail;
        },
      },
    ]);
    const pkgField = fieldByTitle(drawer, 'package_name');
    expect(pkgField.textContent).toContain('小写字母或下划线开头，只含小写字母、数字、下划线；不能含横线、点、空格、中文；不能用 current、imported');
    expect(pkgField.textContent).toContain('customer_ops 可，customer-ops、1crm、current 不可');
    const input = pkgField.querySelector<HTMLInputElement>('input')!;
    const saveBtn = [...drawer.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim() === '保存项目目标')!;
    for (const bad of ['customer-ops', '1crm', 'current', '中文包名']) {
      await act(async () => {
        const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!;
        setter.call(input, bad);
        input.dispatchEvent(new Event('input', { bubbles: true }));
      });
      expect(pkgField.querySelector('.domain-error-text')?.textContent, bad).toContain('包名不合法');
      expect(saveBtn.disabled, bad).toBe(true);
    }
    await act(async () => { saveBtn.click(); });
    expect(patchBodies).toHaveLength(0);
    await act(async () => {
      const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!;
      setter.call(input, 'customer_ops');
      input.dispatchEvent(new Event('input', { bubbles: true }));
    });
    expect(pkgField.querySelector('.domain-error-text')).toBeNull();
    expect(saveBtn.disabled).toBe(false);
    await act(async () => { saveBtn.click(); });
    await flush();
    expect(patchBodies[0]).toMatchObject({ package_name: 'customer_ops' });
    expect(drawer.textContent).toContain('已保存 · 包名 customer_ops');

    // 发布后锁定：输入框置灰并说明原因
    act(() => root!.unmount());
    root = createRoot(container!);
    const locked = await openProject(base({
      package_name: 'locked_pkg',
      releases: [{ version: '1.0.0', status: 'available' }],
    }));
    const lockedField = fieldByTitle(locked.drawer, 'package_name');
    expect(lockedField.querySelector<HTMLInputElement>('input')!.disabled).toBe(true);
    expect(lockedField.textContent).toContain('已有发布或安装记录，包名已锁定');
  });

  it('#721 刷新按钮取新数据；脏表单刷新不覆盖输入并提示', async () => {
    let serverDetail: Record<string, unknown> = base({
      brief: { goal: '旧目标', scope: [], non_goals: [], cqs: [], terms: [], examples: [], rules_source: '', acceptance: [] },
    });
    let resolveSecond: ((value: unknown) => void) | null = null;
    let getCount = 0;
    const fetchMock = stubApi([
      { match: (url) => url.endsWith('/api/domain-projects?include_archived=true'), reply: () => ({ projects: [serverDetail], count: 1 }) },
      {
        match: (url) => url.endsWith('/api/domain-projects/proj_721/team'),
        reply: () => teamStub,
      },
      {
        match: (url) => url.endsWith('/api/domain-projects/proj_721'),
        reply: () => {
          getCount += 1;
          if (getCount === 2 && resolveSecond) {
            return new Promise((resolve) => { resolveSecond = resolve; }).then(() => serverDetail);
          }
          return serverDetail;
        },
      },
    ]);
    await render({ active: 'domains-projects', projectId: 'proj_721' });
    const drawer = container!.querySelector<HTMLElement>('.domain-project-drawer')!;
    const refreshBtn = [...drawer.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim() === '刷新')!;
    expect(refreshBtn).toBeTruthy();
    // 外部回填：不脏时刷新回填字段并提示回填项数
    serverDetail = base({
      updated_at: '2026-12-20T01:03:00+00:00',
      brief: { goal: '旧目标', scope: ['新范围'], non_goals: [], cqs: [], terms: [], examples: [], rules_source: '', acceptance: [] },
      brief_sources: { scope: { kind: 'agent', material_ids: ['mat_1'] } },
      brief_backfill: { applied: ['scope'], skipped: [], at: '2026-12-20T01:02:00+00:00' },
    });
    await act(async () => { refreshBtn.click(); });
    await flush();
    expect(drawer.textContent).toContain('已刷新 · 数据更新于');
    expect(drawer.textContent).toContain('智能体已回填 1 项');
    expect(fieldByTitle(drawer, 'scope').querySelector('textarea')!.value).toBe('新范围');

    // 脏表单：先编辑 goal，再让服务端有新状态，刷新不覆盖输入
    const goalInput = fieldByTitle(drawer, 'goal').querySelector<HTMLTextAreaElement>('textarea')!;
    await act(async () => {
      const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')!.set!;
      setter.call(goalInput, '我还没保存的新目标');
      goalInput.dispatchEvent(new Event('input', { bubbles: true }));
    });
    serverDetail = { ...(serverDetail as Record<string, unknown>), name: '服务端新名字', status: 'planned', updated_at: '2026-12-20T01:06:00+00:00' };
    await act(async () => { refreshBtn.click(); });
    await flush();
    expect(drawer.textContent).toContain('项目状态已刷新；表单有未保存修改，未覆盖');
    expect(fieldByTitle(drawer, 'goal').querySelector('textarea')!.value).toBe('我还没保存的新目标');
    expect(drawer.querySelector('.domain-drawer-head h3')?.textContent).toBe('服务端新名字');
    // 刷新中按钮禁用并显示文案（用延迟响应验证）
    getCount = 0;
    let release: (() => void) | null = null;
    const slowFetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith('/api/domain-projects/proj_721')) {
        await new Promise<void>((resolve) => { release = resolve; });
        return jsonResponse(serverDetail);
      }
      if (url.endsWith('/api/domain-projects/proj_721/team')) return jsonResponse(teamStub);
      throw new Error(`offline: ${url}`);
    });
    vi.stubGlobal('fetch', slowFetch);
    const refreshAgain = [...drawer.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim() === '刷新')!;
    await act(async () => { refreshAgain.click(); });
    expect(refreshAgain.disabled).toBe(true);
    expect(refreshAgain.textContent).toBe('刷新中…');
    await act(async () => { release?.(); await Promise.resolve(); });
    await flush();
    expect(fetchMock).toBeTruthy();
  });

  it('#721 / #731 删除未安装项目二次确认：键入项目名后成功回到 #/domains/projects，失败留在抽屉', async () => {
    window.location.hash = '#/domains/projects?project=proj_721';
    let failDelete = false;
    const fetchMock = stubApi([
      { match: (url) => url.endsWith('/api/domain-projects?include_archived=true'), reply: () => ({ projects: [base()], count: 1 }) },
      {
        match: (url, init) => url.endsWith('/api/domain-projects/proj_721') && init?.method === 'DELETE',
        reply: () => (failDelete
          ? jsonResponse({ detail: { code: 'PROJECT_INSTALLED', message: '项目已安装为领域包，请先卸载后再删除' } }, 409)
          : { ok: true, deleted: 'proj_721' }),
      },
      { match: (url) => url.endsWith('/api/domain-projects/proj_721/team'), reply: () => teamStub },
      { match: (url) => url.endsWith('/api/domain-projects/proj_721'), reply: () => base() },
    ]);
    await render({ active: 'domains-projects', projectId: 'proj_721' });
    let drawer = container!.querySelector<HTMLElement>('.domain-project-drawer')!;
    await openStage(drawer, '记录');
    const delBtn = [...drawer.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim() === '删除未安装项目')!;
    await act(async () => { delBtn.click(); });
    let dialog = container!.querySelector<HTMLElement>('[aria-label^="确认删除项目"]')!;
    expect(dialog).toBeTruthy();
    const confirm = [...dialog.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim() === '确认删除')!;
    expect(confirm.disabled).toBe(true);
    const input = dialog.querySelector<HTMLInputElement>('input')!;
    await act(async () => {
      const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!;
      setter.call(input, base().name as string);
      input.dispatchEvent(new Event('input', { bubbles: true }));
    });
    expect(confirm.disabled).toBe(false);
    await act(async () => { confirm.click(); });
    await flush();
    expect(window.location.hash).toBe('#/domains/projects');
    expect(container!.querySelector('.domain-project-drawer')).toBeNull();
    expect(container!.textContent).not.toContain('删除项目失败');

    // 删除失败：留在抽屉并显示可读错误（确认框关闭，错误沿用抽屉区域）
    failDelete = true;
    act(() => root!.unmount());
    root = createRoot(container!);
    window.location.hash = '#/domains/projects?project=proj_721';
    stubApi([
      { match: (url) => url.endsWith('/api/domain-projects?include_archived=true'), reply: () => ({ projects: [base()], count: 1 }) },
      {
        match: (url, init) => url.endsWith('/api/domain-projects/proj_721') && init?.method === 'DELETE',
        reply: () => jsonResponse({ detail: { code: 'PROJECT_INSTALLED', message: '项目已安装为领域包，请先卸载后再删除' } }, 409),
      },
      { match: (url) => url.endsWith('/api/domain-projects/proj_721/team'), reply: () => teamStub },
      { match: (url) => url.endsWith('/api/domain-projects/proj_721'), reply: () => base() },
    ]);
    await render({ active: 'domains-projects', projectId: 'proj_721' });
    drawer = container!.querySelector<HTMLElement>('.domain-project-drawer')!;
    await openStage(drawer, '记录');
    const delBtn2 = [...drawer.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim() === '删除未安装项目')!;
    await act(async () => { delBtn2.click(); });
    dialog = container!.querySelector<HTMLElement>('[aria-label^="确认删除项目"]')!;
    const input2 = dialog.querySelector<HTMLInputElement>('input')!;
    await act(async () => {
      const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!;
      setter.call(input2, base().name as string);
      input2.dispatchEvent(new Event('input', { bubbles: true }));
    });
    const confirm2 = [...dialog.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim() === '确认删除')!;
    await act(async () => { confirm2.click(); });
    await flush();
    expect(container!.querySelector('.domain-project-drawer')).toBeTruthy();
    expect(container!.textContent).toContain('删除项目失败');
    expect(container!.textContent).toContain('项目已安装为领域包');
    expect(fetchMock).toBeTruthy();
  });

  it('#721 补全入口在 7 项字段之前；生成任务包说明、空目标拦截与回执', async () => {
    const detail = base();
    let planCalls = 0;
    const fetchMock = stubApi([
      { match: (url) => url.endsWith('/api/domain-projects?include_archived=true'), reply: () => ({ projects: [detail], count: 1 }) },
      {
        match: (url, init) => url.endsWith('/api/domain-projects/proj_721/plan') && init?.method === 'POST',
        reply: () => {
          planCalls += 1;
          return {
            ...detail,
            task_packet: { markdown: '# 任务包', dev_prompt: 'dev' },
            materials: { project_id: 'proj_721', count: 2, total: 2, materials_id: 'm', materials: [{}, {}] },
          };
        },
      },
      { match: (url) => url.endsWith('/api/domain-projects/proj_721/team'), reply: () => teamStub },
      { match: (url) => url.endsWith('/api/domain-projects/proj_721'), reply: () => detail },
    ]);
    await render({ active: 'domains-projects', projectId: 'proj_721' });
    const drawer = container!.querySelector<HTMLElement>('.domain-project-drawer')!;
    const group = drawer.querySelector<HTMLElement>('.domain-goal-group-head--row')!;
    const toggle = group.querySelector<HTMLButtonElement>('button')!;
    expect(toggle.textContent?.trim()).toBe('让智能体补全项目目标');
    expect(toggle.getAttribute('aria-expanded')).toBe('false');
    expect(toggle.getAttribute('aria-label')).toBe('让智能体补全项目目标');
    const firstField = drawer.querySelector<HTMLElement>('.domain-form-grid > .field[data-backfill-key]')!;
    expect(toggle.compareDocumentPosition(firstField) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    await act(async () => { toggle.click(); });
    const panel = drawer.querySelector<HTMLElement>('.domain-backfill-panel')!;
    expect(panel.compareDocumentPosition(firstField) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    // 动作行不再有同名按钮
    const allBackfillButtons = [...drawer.querySelectorAll<HTMLButtonElement>('button')]
      .filter((b) => b.textContent?.trim() === '让智能体补全项目目标');
    expect(allBackfillButtons).toHaveLength(1);
    // #747：目标阶段只保留到交接生成任务包的说明/跳转，交接是唯一生成入口
    await openStage(drawer, '交接');
    const explains = [...drawer.querySelectorAll<HTMLElement>('.domain-task-packet-explain')];
    expect(explains.length).toBeGreaterThanOrEqual(1);
    expect(explains[0].textContent).toContain('会重新打包目标、7 项说明、资料与契约；不改变已提交产物和已批准结论。');
    // 生成回执
    const genBtn = [...drawer.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim() === '生成任务包')!;
    await act(async () => { genBtn.click(); });
    await flush();
    expect(planCalls).toBe(1);
    expect(drawer.textContent).toMatch(/任务包已生成（\d{2}:\d{2}）· 目标已填 · 说明项 \d\/7 · 资料 2 份；下一步到交接复制给智能体/);
    expect(fetchMock).toBeTruthy();

    // 空目标：不发请求并提示先填目标
    act(() => root!.unmount());
    root = createRoot(container!);
    const emptyGoal = base({ status: 'draft', brief: { goal: '', scope: [], non_goals: [], cqs: [], terms: [], examples: [], rules_source: '', acceptance: [] } });
    let emptyPlanCalls = 0;
    stubApi([
      { match: (url) => url.endsWith('/api/domain-projects?include_archived=true'), reply: () => ({ projects: [emptyGoal], count: 1 }) },
      {
        match: (url, init) => url.endsWith('/api/domain-projects/proj_721/plan') && init?.method === 'POST',
        reply: () => { emptyPlanCalls += 1; return emptyGoal; },
      },
      { match: (url) => url.endsWith('/api/domain-projects/proj_721/team'), reply: () => teamStub },
      { match: (url) => url.endsWith('/api/domain-projects/proj_721'), reply: () => emptyGoal },
    ]);
    await render({ active: 'domains-projects', projectId: 'proj_721' });
    const d2 = container!.querySelector<HTMLElement>('.domain-project-drawer')!;
    await openStage(d2, '交接');
    const genBtn2 = [...d2.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim() === '生成任务包')!;
    await act(async () => { genBtn2.click(); });
    await flush();
    expect(emptyPlanCalls).toBe(0);
    expect(d2.textContent).toContain('先在『这个包要解决什么问题』填写目标，再生成任务包');
  });

  it('#721 复制按钮主次、其他复制方式折叠与带类型名的复制提示', async () => {
    const detail = base({
      status: 'planned',
      task_packet: { markdown: '# 任务包\n完整文本', dev_prompt: '项目开发提示文本' },
      timeline: [{ ts: '2026-12-20T01:00:00+00:00', action: 'project.planned', actor: 'admin', result: 'ok' }],
    });
    const { drawer } = await openProject(detail);
    await openStage(drawer, '交接');
    const primary = [...drawer.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim() === '复制任务包')!;
    expect(primary.closest('details')).toBeNull();
    const otherFold = drawer.querySelector<HTMLDetailsElement>('details.domain-copy-other-fold')!;
    expect(otherFold.open).toBe(false);
    await act(async () => { primary.click(); });
    await flush();
    expect(drawer.textContent).toContain('任务包 Markdown已复制');
    const jsonBtn = [...otherFold.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim() === '复制任务包 JSON')!;
    await act(async () => { jsonBtn.click(); });
    await flush();
    expect(drawer.textContent).toContain('任务包 JSON已复制');
    const devBtn = [...otherFold.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim() === '复制项目开发提示')!;
    await act(async () => { devBtn.click(); });
    await flush();
    expect(drawer.textContent).toContain('项目开发提示已复制');
  });

  it('#721 验收产物列表最新在前，6 条默认 5 条可展开收起', async () => {
    const artifacts = [1, 2, 3, 4, 5, 6].map((seq) => artifact(seq));
    const detail = base({
      status: 'ready_for_review', artifact_seq: 6, current_artifact_seq: 6,
      artifacts, validation: validation(true, 6),
    });
    const { drawer } = await openProject(detail);
    const list = drawer.querySelector<HTMLElement>('.domain-artifact-list')!;
    let items = [...list.querySelectorAll<HTMLLIElement>('li')];
    expect(items).toHaveLength(5);
    expect(items[0].textContent).toContain('pkg-6.zip');
    expect(items[0].querySelector('.badge')?.textContent).toBe('当前待审');
    expect(list.textContent).not.toContain('pkg-1.zip');
    const expand = [...drawer.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim() === '展开其余 1 条（共 6 条）')!;
    expect(expand).toBeTruthy();
    await act(async () => { expand.click(); });
    items = [...drawer.querySelectorAll<HTMLLIElement>('.domain-artifact-list li')];
    expect(items).toHaveLength(6);
    expect(items[5].textContent).toContain('pkg-1.zip');
    const collapse = [...drawer.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim() === '收起')!;
    expect(collapse).toBeTruthy();
    await act(async () => { collapse.click(); });
    expect(drawer.querySelectorAll<HTMLLIElement>('.domain-artifact-list li')).toHaveLength(5);
  });

  it('#721 审核前比对最新版次：过期不提交、更新详情并保留意见与证据；随后可提交最新版', async () => {
    let latest: Record<string, unknown> = base({
      status: 'ready_for_review', artifact_seq: 1, current_artifact_seq: 1,
      artifacts: [artifact(1)], validation: validation(true, 1),
    });
    let firstGet = true;
    const reviewCalls: Array<Record<string, unknown>> = [];
    stubApi([
      { match: (url) => url.endsWith('/api/domain-projects?include_archived=true'), reply: () => ({ projects: [latest], count: 1 }) },
      {
        match: (url, init) => url.endsWith('/api/domain-projects/proj_721/reviews') && init?.method === 'POST',
        reply: (_url, init) => {
          const body = JSON.parse(String(init?.body || '{}')) as Record<string, unknown>;
          reviewCalls.push(body);
          latest = { ...latest, status: 'needs_fix', approved_artifact_seq: null };
          return { review_id: 'rev_721', artifact_seq: body.artifact_seq, decision: body.decision, comment: body.comment, reviewed_by: 'admin', created_at: '2026-12-20T02:00:00+00:00' };
        },
      },
      { match: (url) => url.endsWith('/api/domain-projects/proj_721/team'), reply: () => teamStub },
      {
        match: (url) => url.endsWith('/api/domain-projects/proj_721'),
        reply: () => {
          if (firstGet) { firstGet = false; return latest; }
          return latest;
        },
      },
    ]);
    await render({ active: 'domains-projects', projectId: 'proj_721' });
    const drawer = container!.querySelector<HTMLElement>('.domain-project-drawer')!;
    const reviewSection = [...drawer.querySelectorAll<HTMLElement>('.domain-detail-section')]
      .find((sec) => sec.querySelector('h4')?.textContent === '人工决定')!;
    expect(reviewSection.textContent).toContain('只审最新一版；智能体再交一版后需刷新再决定');
    const commentBox = reviewSection.querySelector<HTMLTextAreaElement>('textarea')!;
    await act(async () => {
      const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')!.set!;
      setter.call(commentBox, '请按新版本修改');
      commentBox.dispatchEvent(new Event('input', { bubbles: true }));
    });
    // 页面停留期间智能体再交一版：后端当前最新变为第 2 版
    latest = {
      ...latest, artifact_seq: 2, current_artifact_seq: 2,
      artifacts: [artifact(1), artifact(2, { submitted_at: '2026-12-20T01:02:00+00:00' })],
      validation: validation(true, 2),
    };
    const returnBtn = [...reviewSection.querySelectorAll<HTMLButtonElement>('.domains-actions button')]
      .find((b) => b.textContent?.trim() === '退回修改')!;
    await act(async () => { returnBtn.click(); });
    await flush();
    expect(reviewCalls).toHaveLength(0);
    const notice = drawer.textContent || '';
    expect(notice).toContain('智能体刚提交了第 2 版产物（你看的是第 1 版），已更新到最新版；请核对后再决定');
    expect([...drawer.querySelectorAll<HTMLElement>('.domain-detail-section')]
      .find((sec) => sec.querySelector('h4')?.textContent === '人工决定')!
      .querySelector<HTMLTextAreaElement>('textarea')!.value).toBe('请按新版本修改');
    // 核对后再次提交最新版：正常发请求
    const reviewSection2 = [...drawer.querySelectorAll<HTMLElement>('.domain-detail-section')]
      .find((sec) => sec.querySelector('h4')?.textContent === '人工决定')!;
    const returnBtn2 = [...reviewSection2.querySelectorAll<HTMLButtonElement>('.domains-actions button')]
      .find((b) => b.textContent?.trim() === '退回修改')!;
    await act(async () => { returnBtn2.click(); });
    await flush();
    expect(reviewCalls).toHaveLength(1);
    expect(reviewCalls[0]).toMatchObject({ artifact_seq: 2, decision: 'return', comment: '请按新版本修改' });
  });

  it('#722 审计表长文本与短列结构化显示', async () => {
    const longPackage = 'contract-parse-super-long-package-name-2026';
    const longActor = 'agent:proj_fea3b127273.very.long.actor';
    const longError = '包名不合法：须小写字母或下划线开头，只含小写字母、数字、下划线；这是一条很长的失败原因，应当折行完整显示，不在右侧被裁切。';
    const longChecksum = '0123456789abcdef0123456789abcdef';
    stubApi([
      { match: (url) => url.endsWith('/api/domains'), reply: () => DOMAIN_INFO },
      {
        match: (url) => url.includes('/api/domain-projects/audit'),
        reply: () => ({
          entries: [{
            id: 'a722', timestamp: '2026-12-20T01:00:00+00:00', action: 'install.success',
            package: longPackage, version: '1.0.0', actor: longActor, checksum: longChecksum,
            backup_id: 'bk_722', result: 'failed', error: longError,
          }],
          install_records: [], count: 1,
        }),
      },
      { match: (url) => url.endsWith('/api/domains/agent_task/audit'), reply: () => ({ package: 'agent_task', entries: [] }) },
    ]);
    await render({ active: 'domains-audit' });
    const table = container!.querySelector<HTMLElement>('.domains-audit-table')!;
    expect(table).toBeTruthy();
    const pkgSpan = table.querySelector<HTMLElement>(`.audit-cell-ellipsis[title="${longPackage}"]`)!;
    expect(pkgSpan.textContent).toBe(longPackage);
    const actorSpan = table.querySelector<HTMLElement>(`.audit-cell-ellipsis[title="${longActor}"]`)!;
    expect(actorSpan.textContent).toBe(longActor);
    const checksumCode = table.querySelector<HTMLElement>(`code[title="${longChecksum}"]`)!;
    expect(checksumCode.textContent).toBe('0123456789ab…');
    const badge = table.querySelector<HTMLElement>('.audit-cell-nowrap .badge')!;
    expect(badge.textContent).toBe('failed');
    const errorCell = table.querySelector<HTMLElement>('td.domain-error-text.audit-cell-error')!;
    expect(errorCell.textContent).toBe(longError);
    const rowCells = [...table.querySelectorAll<HTMLTableCellElement>('tbody tr td')];
    expect(rowCells[0].className).toContain('audit-cell-nowrap');
    expect(rowCells[1].className).toContain('audit-cell-nowrap');
    expect(rowCells[2].className).toContain('audit-cell-ellipsis-cell');
    expect(rowCells[3].className).toContain('audit-cell-nowrap');
    expect(rowCells[4].className).toContain('audit-cell-ellipsis-cell');
    expect(rowCells[5].className).toContain('audit-cell-nowrap');
    expect(rowCells[6].className).toContain('audit-cell-nowrap');
    expect(rowCells[7].className).toContain('audit-cell-nowrap');
    expect(rowCells[8].className).toContain('audit-cell-error');
  });

  it('#723 导入本体每行可删除：非当前行仅删源文件、当前行全删带切换提示与 MCP 告警', async () => {
    const wsCurrent = {
      id: 'ws-current', display_name: '当前导入本体', original_filename: 'current.owl',
      imported_at: '2026-12-18T01:00:00+00:00', current: true, source_bytes: 2048,
      cq_cases: 8, runs: 3, audit_lines: 4, metrics_lines: 0, training_log_lines: 2,
    };
    const wsOther = {
      id: 'ws-other', display_name: '其他导入本体', original_filename: 'other.owl',
      imported_at: '2026-12-17T01:00:00+00:00', current: false, source_bytes: 4096,
      cq_cases: 5, runs: 1, audit_lines: 1, metrics_lines: 0, training_log_lines: 0,
    };
    let workspaces = [wsCurrent, wsOther];
    let currentId: string | null = 'ws-current';
    let deleteCalls: string[] = [];
    let listCalls = 0;
    const onWorkspaceChanged = vi.fn(async () => undefined);
    const fetchMock = stubApi([
      {
        match: (url) => url.endsWith('/api/ontology/workspaces'),
        reply: () => { listCalls += 1; return { current: currentId, workspaces }; },
      },
      {
        match: (url, init) => url.endsWith('/api/ontology/workspaces/ws-other/source') && init?.method === 'DELETE',
        reply: () => {
          deleteCalls.push('ws-other/source');
          workspaces = workspaces.filter((item) => item.id !== 'ws-other');
          return { status: 'ok', exited: false, workspace: 'ws-other' };
        },
      },
      {
        match: (url, init) => url.endsWith('/api/ontology/workspaces/ws-current?cascade_cq=true') && init?.method === 'DELETE',
        reply: () => {
          deleteCalls.push('ws-current/cascade_cq=true');
          workspaces = workspaces.filter((item) => item.id !== 'ws-current');
          currentId = 'agent_task';
          return {
            status: 'ok', exited: true, workspace: 'ws-current', domain: 'agent_task',
            mcp_synced: false, mcp_error: 'MCP 未同步：连接拒绝',
          };
        },
      },
    ]);
    await render({ active: 'domains-imported', onWorkspaceChanged });
    const table = container!.querySelector<HTMLElement>('.domains-imported .domains-table')!;
    const rows = [...table.querySelectorAll<HTMLTableRowElement>('tbody tr')];
    expect(rows).toHaveLength(2);
    for (const row of rows) {
      const actionButtons = [...row.querySelectorAll<HTMLButtonElement>('button')].map((b) => b.textContent?.trim());
      expect(actionButtons[actionButtons.length - 1]).toBe('删除');
      const actionTd = row.querySelector<HTMLTableCellElement>('td:last-child')!;
      expect(actionTd.className).toContain('domain-cell-actions');
    }
    // 非当前行：默认仅删源文件，不显示当前使用提示，不渲染退出导入
    const otherRow = rows.find((row) => row.textContent?.includes('其他导入本体'))!;
    await act(async () => {
      [...otherRow.querySelectorAll<HTMLButtonElement>('button')].find((b) => b.textContent?.trim() === '删除')!.click();
    });
    await flush();
    let modal = container!.querySelector<HTMLElement>('[aria-label="删除导入本体包"]')!;
    expect(modal).toBeTruthy();
    expect(modal.querySelector('h3')?.textContent).toBe('删除导入本体包');
    expect(modal.textContent).toContain('其他导入本体');
    expect(modal.textContent).toContain('other.owl');
    expect(modal.textContent).toContain('4.0 KB');
    expect(modal.textContent).toContain('5 道题');
    expect(modal.textContent).toContain('1 次');
    expect(modal.textContent).not.toContain('当前正在使用此工作区');
    expect(modal.textContent).not.toContain('退出导入并切回默认领域');
    expect([...modal.querySelectorAll<HTMLInputElement>('input[type="radio"]')][0].checked).toBe(true);
    const initialListCalls = listCalls;
    const deleteStep = [...modal.querySelectorAll<HTMLButtonElement>('button')].find((b) => b.textContent?.trim() === '删除…')!;
    await act(async () => { deleteStep.click(); });
    const confirmBtn = () => [...modal.querySelectorAll<HTMLButtonElement>('.cq-decision-confirm button')]
      .find((b) => b.textContent?.trim() === '确认删除') as HTMLButtonElement;
    expect(confirmBtn().disabled).toBe(true);
    const ack = modal.querySelector<HTMLInputElement>('.clear-import-ack input')!;
    await act(async () => { ack.click(); });
    expect(confirmBtn().disabled).toBe(false);
    await act(async () => { confirmBtn().click(); });
    await flush();
    expect(deleteCalls).toEqual(['ws-other/source']);
    expect(listCalls).toBeGreaterThan(initialListCalls);
    expect(onWorkspaceChanged).toHaveBeenCalled();
    expect(container!.querySelector('[aria-label="删除导入本体包"]')).toBeNull();
    expect(container!.querySelector('.domains-banner')?.textContent).toContain('已删除「其他导入本体」的本体源文件');
    expect(container!.querySelector('.domains-banner')?.textContent).toContain('CQ 题集 5 道、跑分记录 1 次');
    expect(container!.querySelector('.domains-banner')?.textContent).toContain('再次看到');
    expect(container!.querySelector('.domains-imported .domains-table')?.textContent).not.toContain('其他导入本体');

    // 当前激活行：提示会切回默认领域；全部删除 + MCP 告警
    const currentRow = [...container!.querySelectorAll<HTMLTableRowElement>('.domains-imported tbody tr')]
      .find((row) => row.textContent?.includes('当前导入本体'))!;
    await act(async () => {
      [...currentRow.querySelectorAll<HTMLButtonElement>('button')].find((b) => b.textContent?.trim() === '删除')!.click();
    });
    await flush();
    modal = container!.querySelector<HTMLElement>('[aria-label="删除导入本体包"]')!;
    expect(modal.textContent).toContain('当前正在使用此工作区；删除会先切回默认领域并同步 MCP');
    const radios = [...modal.querySelectorAll<HTMLInputElement>('input[type="radio"]')];
    await act(async () => { radios[1].click(); });
    const deleteStep2 = [...modal.querySelectorAll<HTMLButtonElement>('button')].find((b) => b.textContent?.trim() === '删除…')!;
    await act(async () => { deleteStep2.click(); });
    const confirm2 = [...modal.querySelectorAll<HTMLButtonElement>('.cq-decision-confirm button')]
      .find((b) => b.textContent?.trim() === '确认删除')!;
    expect(confirm2.disabled).toBe(false);
    await act(async () => { confirm2.click(); });
    await flush();
    expect(deleteCalls).toEqual(['ws-other/source', 'ws-current/cascade_cq=true']);
    expect(window.location.hash).toBeTruthy();
    expect(container!.querySelector('.domains-banner')?.textContent).toContain('整个工作区');
    expect(container!.querySelector('.domains-banner')?.textContent).toContain('重新导入不会恢复');
    expect(container!.querySelector('.domains-banner')?.textContent).toContain('MCP 未同步到「agent_task」');
    expect(fetchMock).toBeTruthy();
  });

  it('#731 D1 删除项目二次确认：未输入项目名不可确认、取消与 Esc 不发请求', async () => {
    const deleteCalls: string[] = [];
    const { drawer } = await openProject(base(), [
      {
        match: (url, init) => url.endsWith('/api/domain-projects/proj_721') && init?.method === 'DELETE',
        reply: () => { deleteCalls.push('DELETE'); return { ok: true }; },
      },
    ]);
    await openStage(drawer, '记录');
    const openDelete = () => [...drawer.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim() === '删除未安装项目')!;
    await act(async () => { openDelete().click(); });
    let dialog = container!.querySelector<HTMLElement>('[aria-label^="确认删除项目"]')!;
    expect(dialog).toBeTruthy();
    expect(dialog.textContent).toContain('确认删除项目：交互项目');
    expect(dialog.textContent).toContain('不可恢复');
    expect(dialog.textContent).toContain('AGENT_TOKEN');
    expect(dialog.textContent).toContain('已安装的同名领域包不受影响');
    const input = dialog.querySelector<HTMLInputElement>('input')!;
    expect(input.value).toBe('');
    expect(dialog.contains(document.activeElement)).toBe(true);
    const confirmBtn = () => [...dialog!.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim() === '确认删除')!;
    expect(confirmBtn().disabled).toBe(true);
    await act(async () => {
      const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!;
      setter.call(input, '交互项');
      input.dispatchEvent(new Event('input', { bubbles: true }));
    });
    expect(confirmBtn().disabled).toBe(true);
    // 取消：关闭弹窗且不发 DELETE
    const cancelBtn = [...dialog.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim() === '取消')!;
    await act(async () => { cancelBtn.click(); });
    expect(container!.querySelector('[aria-label^="确认删除项目"]')).toBeNull();
    expect(deleteCalls).toHaveLength(0);
    expect(container!.querySelector('.domain-project-drawer')).toBeTruthy();
    // Esc 关闭
    await act(async () => { openDelete().click(); });
    dialog = container!.querySelector<HTMLElement>('[aria-label^="确认删除项目"]')!;
    expect(dialog).toBeTruthy();
    await act(async () => {
      document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
    });
    expect(container!.querySelector('[aria-label^="确认删除项目"]')).toBeNull();
    expect(deleteCalls).toHaveLength(0);
  });

  it('#731 D2 保存项目目标按需高亮：无改动置灰、改一处可点、保存后回到灰', async () => {
    let detail: Record<string, unknown> = base();
    const patchBodies: Array<Record<string, unknown>> = [];
    const { drawer } = await openProject(base(), [
      {
        match: (url, init) => url.endsWith('/api/domain-projects/proj_721') && init?.method === 'PATCH',
        reply: (_url, init) => {
          const body = JSON.parse(String(init?.body || '{}')) as Record<string, unknown>;
          patchBodies.push(body);
          detail = {
            ...detail,
            ...(body.brief ? { brief: { ...(detail.brief as Record<string, unknown>), ...(body.brief as Record<string, unknown>) } } : {}),
            updated_at: '2026-12-20T01:05:00+00:00',
          };
          return detail;
        },
      },
    ]);
    await openStage(drawer, '目标');
    const saveBtn = [...drawer.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim() === '保存项目目标')!;
    expect(saveBtn.disabled).toBe(true);
    expect(saveBtn.className).toContain('secondary');
    expect(saveBtn.className).not.toContain('primary');
    expect(saveBtn.getAttribute('title')).toBe('未做修改');
    expect(drawer.textContent).toContain('未做任何修改，保存按钮保持灰');
    // 行尾空白经 splitLines 归一等价，不产生假差异
    const scopeArea = drawer.querySelector<HTMLTextAreaElement>('span[title="scope"]')!.closest('label')!.querySelector('textarea')!;
    await act(async () => {
      const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')!.set!;
      setter.call(scopeArea, '   ');
      scopeArea.dispatchEvent(new Event('input', { bubbles: true }));
    });
    expect(saveBtn.disabled).toBe(true);
    // 改动一处：可点并提示改了几处
    const goalArea = drawer.querySelector<HTMLTextAreaElement>('span[title="goal"]')!.closest('label')!.querySelector('textarea')!;
    await act(async () => {
      const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')!.set!;
      setter.call(goalArea, '新的目标');
      goalArea.dispatchEvent(new Event('input', { bubbles: true }));
    });
    expect(saveBtn.disabled).toBe(false);
    expect(saveBtn.className).toContain('primary');
    expect(drawer.textContent).toContain('已修改 1 处');
    await act(async () => { saveBtn.click(); });
    await flush();
    expect(patchBodies).toHaveLength(1);
    expect(patchBodies[0]).toMatchObject({ brief: { goal: '新的目标' } });
    // 保存成功后刷新 detail，脏状态清空，按钮回到灰
    expect(saveBtn.disabled).toBe(true);
    expect(saveBtn.className).toContain('secondary');
    expect(saveBtn.getAttribute('title')).toBe('未做修改');
  });

  it('#731 D3 阶段导航两行结构：序号/名称/状态一行，不再出现「未经过交接」错行，提示留在开发面板', async () => {
    const { drawer } = await openProject(base({
      status: 'ready_for_review', artifact_seq: 1, current_artifact_seq: 1,
      artifacts: [artifact(1, { source: 'upload' })], task_packet: null,
    }));
    const nav = drawer.querySelector<HTMLElement>('.domain-stage-nav')!;
    const tabs = [...nav.querySelectorAll<HTMLButtonElement>('[role="tab"]')];
    expect(tabs).toHaveLength(7);
    for (const tab of tabs) {
      const row = tab.querySelector<HTMLElement>('.domain-stage-tab-row')!;
      expect(row).toBeTruthy();
      expect(row.children).toHaveLength(3);
      expect(row.querySelector('.domain-stage-idx')).toBeTruthy();
      expect(row.querySelector('.domain-stage-name')).toBeTruthy();
      expect(row.querySelector('.domain-stage-state')).toBeTruthy();
      expect(tab.querySelector('.domain-stage-tip')).toBeNull();
    }
    expect(nav.textContent).not.toContain('未经过交接');
    await openStage(drawer, '开发');
    expect(drawer.querySelector('.domain-stage-content')!.textContent).toContain('没有经过交接任务包');
  });

  it('#731 D4 发布阶段两个生成按钮说明与前置条件：未通过提示、通过后空版本禁用并给明文原因', async () => {
    const authRoute = {
      match: (url: string) => url.endsWith('/api/auth/status'),
      reply: () => ({ mode: 'local', token_required: false, admin_token_configured: false, remote_mode: false }),
    };
    const unapproved = base({
      status: 'ready_for_review', artifact_seq: 1, current_artifact_seq: 1,
      artifacts: [artifact(1)], validation: validation(true, 1), approved_artifact_seq: null,
    });
    const first = await openProject(unapproved, [authRoute]);
    await openStage(first.drawer, '发布');
    let text = first.drawer.textContent ?? '';
    expect(text).toContain('把当前已验收通过的产物冻结为一个发布版本');
    expect(text).toContain('同项目内版本号不可重复');
    expect(text).toContain('需先在「验收」阶段通过当前产物');
    expect(text).toContain('把项目当前源码导出为一份新产物');
    expect(text).toContain('仅管理员可见');
    const releaseBtn1 = [...first.drawer.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim() === '生成 release')!;
    expect(releaseBtn1.disabled).toBe(true);
    // 已通过审核：显示可生成；版本号为空时禁用并在按钮下方给出原因
    act(() => root!.unmount());
    root = createRoot(container!);
    const approved = { ...unapproved, approved_artifact_seq: 1 };
    const second = await openProject(approved, [authRoute]);
    await openStage(second.drawer, '发布');
    text = second.drawer.textContent ?? '';
    expect(text).toContain('当前产物已通过审核，可生成版本');
    const releaseBtn2 = [...second.drawer.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim() === '生成 release')!;
    // 默认预填 1.0.0：可生成
    expect(releaseBtn2.disabled).toBe(false);
    const versionInput = [...second.drawer.querySelectorAll<HTMLLabelElement>('label.field')]
      .find((label) => label.textContent?.includes('release 版本号'))!.querySelector('input')!;
    // 清空版本号：禁用并在按钮下方明文说明原因
    await act(async () => {
      const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!;
      setter.call(versionInput, '   ');
      versionInput.dispatchEvent(new Event('input', { bubbles: true }));
    });
    expect(releaseBtn2.disabled).toBe(true);
    expect(second.drawer.textContent).toContain('版本号为空：请先填写版本号再生成 release');
    await act(async () => {
      const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!;
      setter.call(versionInput, '1.0.0');
      versionInput.dispatchEvent(new Event('input', { bubbles: true }));
    });
    expect(releaseBtn2.disabled).toBe(false);
    expect(second.drawer.textContent).not.toContain('版本号为空：请先填写版本号再生成 release');
  });

  it('#731 D5 项目来源：无外部来源降级一行+高级折叠；linked/git 默认展开由未同步改动决定，错误行始终可见', async () => {
    const sectionOf = (drawer: HTMLElement) => [...drawer.querySelectorAll<HTMLElement>('.domain-detail-section')]
      .find((section) => section.querySelector('h4')?.textContent === '项目来源')!;
    const first = await openProject(base());
    await openStage(first.drawer, '目标');
    let section = sectionOf(first.drawer);
    expect(section.querySelector('.domain-source-summary-line')!.textContent)
      .toContain('项目来源：系统托管（无外部目录 / Git 来源）');
    expect(section.querySelector('details.domain-source-form summary')!.textContent)
      .toBe('登记外部来源（高级）');
    expect(section.querySelector('details.domain-source-collapse')).toBeNull();
    expect([...section.querySelectorAll('button')].some((b) => b.textContent?.trim() === '同步快照')).toBe(false);

    act(() => root!.unmount());
    root = createRoot(container!);
    const linked = base({
      source: {
        kind: 'linked', path: '/allowed/pkg', has_snapshot: true, has_unsynced_changes: true,
        snapshot_files: ['a.txt'], last_sync_at: '2026-12-20T01:00:00+00:00', last_error: '上次同步失败',
      },
    });
    const second = await openProject(linked);
    await openStage(second.drawer, '目标');
    section = sectionOf(second.drawer);
    let collapse = section.querySelector<HTMLDetailsElement>('details.domain-source-collapse')!;
    expect(collapse.open).toBe(true);
    expect(collapse.querySelector('summary')!.textContent).toContain('外部目录');
    expect(collapse.querySelector('summary')!.textContent).toContain('有未同步改动');
    expect(section.textContent).toContain('上次同步失败');
    for (const label of ['同步快照', '转为系统托管', '查看快照']) {
      expect([...section.querySelectorAll('button')].some((b) => b.textContent?.trim() === label), label).toBe(true);
    }

    act(() => root!.unmount());
    root = createRoot(container!);
    let syncCalls = 0;
    const cleanSource = {
      kind: 'git', url: 'https://example.com/pkg.git', commit: 'abc', has_snapshot: true,
      has_unsynced_changes: false, snapshot_files: ['b.txt'], last_sync_at: '2026-12-20T01:30:00+00:00',
    };
    const third = await openProject(base({ source: cleanSource }), [
      {
        match: (url, init) => url.endsWith('/api/domain-projects/proj_721/source/sync') && init?.method === 'POST',
        reply: () => { syncCalls += 1; return { ok: true, source: cleanSource }; },
      },
    ]);
    await openStage(third.drawer, '目标');
    section = sectionOf(third.drawer);
    collapse = section.querySelector<HTMLDetailsElement>('details.domain-source-collapse')!;
    expect(collapse.open).toBe(false);
    expect(collapse.querySelector('summary')!.textContent).toContain('Git 快照');
    expect(collapse.querySelector('summary')!.textContent).toContain('快照可用');
    const syncBtn = [...section.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim() === '同步快照')!;
    await act(async () => { syncBtn.click(); });
    await flush();
    expect(syncCalls).toBe(1);
  });

  it('#731 D6 团队模式折叠块：P0 只读无入口，P1 开启后入口恢复并带 P1 标记', async () => {
    const first = await openProject(base());
    await openStage(first.drawer, '目标');
    let card = first.drawer.querySelector<HTMLElement>('.domain-team-card')!;
    expect(card.textContent).toContain('团队模式（当前只读）');
    const summary = card.querySelector('details.domain-team-collapse summary')!;
    for (const label of ['当前模板', 'Agent 数', 'session 数', '自审', '生效状态']) {
      expect(summary.textContent).toContain(label);
    }
    expect([...card.querySelectorAll('button')].some((b) => b.textContent?.includes('团队设置'))).toBe(false);

    act(() => root!.unmount());
    root = createRoot(container!);
    const p1Team = { ...teamStub, p1_enabled: true, can_manage_p1: true, can_manage_reason: null };
    const second = await openProject(base(), [
      { match: (url) => url.endsWith('/api/domain-projects/proj_721/team'), reply: () => p1Team },
    ]);
    await openStage(second.drawer, '目标');
    card = second.drawer.querySelector<HTMLElement>('.domain-team-card')!;
    const entry = [...card.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim().startsWith('团队设置'))!;
    expect(entry).toBeTruthy();
    expect(entry.textContent).toContain('P1');
    await act(async () => { entry.click(); });
    await flush();
    expect(container!.querySelector('[aria-label="团队设置"]')).toBeTruthy();
  });
});


describe('#726 / #729 源已删状态与训练固化来源/下载入口', () => {
  const teamStub = {
    project_id: 'proj_729', team_id: 'team_729', team_template: 'light', team_template_label: '轻量',
    team_template_source: 'recommended', team_template_locked_at: null, compliance_required: false,
    template_options: [], roles: [], sessions: [], tokens: [], tokens_masked: [],
    agent_count: 0, session_count: 0, token_count: 0, has_self_review: false,
    isolation: { agent_count: 0, session_count: 0, token_count: 0, token_granularity: '项目级（共享）', workspace: '共享项目工作区', concurrency: 1 },
    role_runs: [], can_edit: false, can_edit_reason: null, p1_can_edit: false, p1_locked_reason: null,
    p1_enabled: false, can_manage_p1: false, can_manage_reason: null,
  };
  const artifact = (seq: number, extra: Record<string, unknown> = {}) => ({
    artifact_seq: seq, filename: `pkg-${seq}.zip`, size: 100, sha256: 'x', checksum: `cs${seq}`,
    content_id: `sha256:cs${seq}`, submitted_by: 'admin', submitted_at: '2026-12-20T01:00:00+00:00',
    source: 'upload', ...extra,
  });
  const base = (overrides: Record<string, unknown> = {}) => ({
    id: 'proj_729', name: '训练固化项目', status: 'approved', archived: false, dev_agent: '',
    package_name: 'train_pkg', source_kind: 'managed', updated_at: '2026-12-20T01:00:00+00:00',
    pending_human: false, artifact_seq: 1, current_artifact_seq: 1, approved_artifact_seq: 1,
    activated_version: null, installed_version: null,
    brief: { goal: '目标', scope: [], non_goals: [], cqs: [], terms: [], examples: [], rules_source: '', acceptance: [] },
    brief_locks: [], brief_sources: {}, brief_backfill: null,
    task_packet: null, artifacts: [], validation: null, reviews: [], releases: [], timeline: [],
    install_records: [], activate_records: [], tokens: [],
    source: { kind: 'managed', has_snapshot: false, has_unsynced_changes: false, uses_snapshot_for_install: true },
    team_template: 'light', team_template_source: 'recommended', team_template_locked_at: null,
    materials: { project_id: 'proj_729', count: 0, total: 0, materials_id: null, materials: [] },
    ...overrides,
  });

  const openProject729 = async (
    detail: Record<string, unknown>,
    authMode: 'local' | 'token',
    extraRoutes: Parameters<typeof stubApi>[0] = [],
  ) => {
    const fetchMock = stubApi([
      { match: (url) => url.endsWith('/api/domain-projects?include_archived=true'), reply: () => ({ projects: [detail], count: 1 }) },
      { match: (url) => url.endsWith('/api/auth/status'), reply: () => ({ mode: authMode, token_required: authMode !== 'local', admin_token_configured: authMode !== 'local', remote_mode: authMode !== 'local' }) },
      ...extraRoutes,
      { match: (url) => url.endsWith('/api/domain-projects/proj_729/team'), reply: () => teamStub },
      { match: (url) => url.endsWith('/api/domain-projects/proj_729'), reply: () => detail },
    ]);
    await render({ active: 'domains-projects', projectId: 'proj_729' });
    return { drawer: container!.querySelector<HTMLElement>('.domain-project-drawer')!, fetchMock };
  };

  it('#729 版本行来源徽标、产物行训练固化徽标、admin 下载与生成训练固化产物回执', async () => {
    const detail = base({
      artifacts: [
        artifact(1, { source: 'admin_export', content_origin: 'training_export', content_origin_label: '训练成果固化' }),
      ],
      releases: [
        { version: '1.0.0', status: 'current', created_at: '2026-12-20T01:00:00+00:00', package_zip_exists: true, content_origin: 'training_export', content_origin_label: '训练成果固化' },
        { version: '0.9.0', status: 'available', created_at: '2026-12-19T01:00:00+00:00', package_zip_exists: true, content_origin: 'agent_dev', content_origin_label: '外部智能体开发' },
      ],
    });
    const exportCalls: Array<Record<string, unknown>> = [];
    const { drawer } = await openProject729(detail, 'local', [
      {
        match: (url, init) => url.endsWith('/api/domain-projects/proj_729/artifacts/training-export') && init?.method === 'POST',
        reply: () => {
          exportCalls.push({ called: true });
          return artifact(2, {
            source: 'admin_export', content_origin: 'training_export', content_origin_label: '训练成果固化',
            fallback_runtime: true, warnings: ['资料快照不一致，已按项目资料重新注入'],
          });
        },
      },
    ]);

    await openStage(drawer, '验收');
    const artifactList = drawer.querySelector('.domain-artifact-list')!;
    expect(artifactList.textContent).toContain('训练固化产物');
    expect(artifactList.textContent).toContain('来源 训练固化导出');

    await openStage(drawer, '发布');
    const releaseList = drawer.querySelector('.domain-release-list')!;
    expect(releaseList.textContent).toContain('训练固化');
    expect(releaseList.textContent).toContain('智能体交付');
    const download = [...releaseList.querySelectorAll<HTMLAnchorElement>('a')]
      .find((link) => link.textContent?.trim() === '下载')!;
    expect(download).toBeTruthy();
    expect(download.getAttribute('href')).toBe('/api/domain-projects/proj_729/releases/1.0.0/package');

    const exportBtn = [...drawer.querySelectorAll<HTMLButtonElement>('button')]
      .find((btn) => btn.textContent?.trim() === '生成训练固化产物')!;
    expect(exportBtn).toBeTruthy();
    await act(async () => { exportBtn.click(); });
    await flush();
    expect(exportCalls).toHaveLength(1);
    const banner = drawer.querySelector('.domains-banner')!;
    expect(banner.textContent).toContain('已生成训练固化产物 #2');
    expect(banner.textContent).toContain('已回退使用运行副本源码');
    expect(banner.textContent).toContain('提示：资料快照不一致，已按项目资料重新注入');
    expect(banner.textContent).toContain('仍需人工审核通过后才能发布');
  });

  it('#729 生成训练固化产物失败给出可见错误；非 admin 不显示下载与生成按钮', async () => {
    const detail = base({
      artifacts: [artifact(1)],
      releases: [{ version: '1.0.0', status: 'current', created_at: '2026-12-20T01:00:00+00:00', package_zip_exists: true, content_origin: 'agent_dev' }],
    });
    const { drawer } = await openProject729(detail, 'local', [
      {
        match: (url, init) => url.endsWith('/api/domain-projects/proj_729/artifacts/training-export') && init?.method === 'POST',
        reply: () => jsonResponse({ detail: { code: 'PENDING_CANDIDATES', message: '训练成果还有待确认候选：c-1' } }, 409),
      },
    ]);
    await openStage(drawer, '发布');
    const exportBtn = [...drawer.querySelectorAll<HTMLButtonElement>('button')]
      .find((btn) => btn.textContent?.trim() === '生成训练固化产物')!;
    await act(async () => { exportBtn.click(); });
    await flush();
    expect(drawer.textContent).toContain('生成训练固化产物失败');
    expect(drawer.textContent).toContain('训练成果还有待确认候选');

    act(() => root!.unmount());
    root = createRoot(container!);
    const nonAdmin = await openProject729(detail, 'token');
    await openStage(nonAdmin.drawer, '发布');
    expect([...nonAdmin.drawer.querySelectorAll('a')].some((link) => link.textContent?.trim() === '下载')).toBe(false);
    expect([...nonAdmin.drawer.querySelectorAll('button')].some((btn) => btn.textContent?.trim() === '生成训练固化产物')).toBe(false);
    // 版本来源徽标仍显示
    expect(nonAdmin.drawer.querySelector('.domain-release-list')?.textContent).toContain('智能体交付');
  });

  it('#729 审计表动作标签识别训练固化导出与 release 下载', async () => {
    stubApi([
      { match: (url) => url.endsWith('/api/domains'), reply: () => DOMAIN_INFO },
      {
        match: (url) => url.includes('/api/domain-projects/audit'),
        reply: () => ({
          entries: [
            { id: 'a1', timestamp: '2026-12-20T01:00:00+00:00', action: 'artifact.training_export', actor: 'admin', package: 'train_pkg', result: 'ok' },
            { id: 'a2', timestamp: '2026-12-20T01:01:00+00:00', action: 'release.downloaded', actor: 'agent', package: 'train_pkg', version: '1.0.0', result: 'ok' },
          ],
          install_records: [], count: 2,
        }),
      },
      { match: (url) => url.endsWith('/api/domains/agent_task/audit'), reply: () => ({ package: 'agent_task', entries: [] }) },
    ]);
    await render({ active: 'domains-audit' });
    const table = container!.querySelector('.domains-audit-table')!;
    expect(table.textContent).toContain('生成训练固化产物');
    expect(table.textContent).toContain('下载 release 包体');
  });

  it('#726 源已删工作区仍在列表可见、CQ 题数可读、切换与导出不可用', async () => {
    stubApi([
      {
        match: (url) => url.endsWith('/api/ontology/workspaces'),
        reply: () => ({
          current: null,
          workspaces: [
            {
              id: 'ws-normal', display_name: '正常本体', original_filename: 'normal.owl',
              imported_at: '2026-12-18T01:00:00+00:00', current: true, source_deleted: false,
              source_bytes: 2048, cq_cases: 3, runs: 1, audit_lines: 1, metrics_lines: 0, training_log_lines: 0,
            },
            {
              id: 'ws-deleted', display_name: '已删源本体', original_filename: 'deleted.owl',
              imported_at: '2026-12-17T01:00:00+00:00', current: false, source_deleted: true,
              source_bytes: 0, cq_cases: 5, runs: 2, audit_lines: 2, metrics_lines: 0, training_log_lines: 0,
            },
          ],
        }),
      },
    ]);
    await render({ active: 'domains-imported' });
    const rows = [...container!.querySelectorAll<HTMLTableRowElement>('.domains-imported tbody tr')];
    expect(rows).toHaveLength(2);
    const deletedRow = rows.find((row) => row.textContent?.includes('已删源本体'))!;
    expect(deletedRow.textContent).toContain('源已删');
    expect(deletedRow.textContent).toContain('5 题 / 2 次');
    const switchBtn = [...deletedRow.querySelectorAll<HTMLButtonElement>('button')]
      .find((btn) => btn.textContent?.trim() === '查看 / 切换')!;
    expect(switchBtn.disabled).toBe(true);
    expect([...deletedRow.querySelectorAll('a')].some((a) => a.textContent?.includes('导出源文件'))).toBe(false);
    const normalRow = rows.find((row) => row.textContent?.includes('正常本体'))!;
    expect(normalRow.textContent).not.toContain('源已删');
    expect([...normalRow.querySelectorAll('a')].some((a) => a.textContent?.includes('导出源文件'))).toBe(true);
  });
});

// ============================================================ #736–#747 主线改造回归
describe('#736–#747 工作台主线与项目/导入/卸载回归', () => {
  const team = (id: string) => ({
    project_id: id, team_id: 'team_1', team_template: 'light', team_template_label: '轻量',
    team_template_source: 'recommended', team_template_locked_at: null, compliance_required: false,
    template_options: [], token_count: 0, session_count: 1, agent_count: 1,
    has_self_review: true, isolation: {},
    roles: [], sessions: [], tokens: [], tokens_masked: [],
  });

  const makeDetail = (overrides: Record<string, unknown> = {}) => ({
    id: 'proj_t', name: '测试项目', status: 'brief_ready', archived: false, dev_agent: '',
    package_name: 'demo_pkg', source_kind: 'managed',
    brief: { goal: '目标', scope: [], non_goals: [], cqs: [], terms: [], examples: [], rules_source: '', acceptance: [] },
    task_packet: null, artifacts: [], validation: null, reviews: [], releases: [],
    timeline: [], install_records: [], activate_records: [], tokens: [],
    source: { kind: 'managed', has_snapshot: false, has_unsynced_changes: false, uses_snapshot_for_install: true },
    ...overrides,
  });

  const stubProject = (detail: Record<string, unknown>, extra: Parameters<typeof stubApi>[0] = []) => stubApi([
    { match: (url) => url.endsWith('/api/domain-projects?include_archived=true'), reply: () => ({ projects: [detail], count: 1 }) },
    { match: (url) => url.endsWith('/api/auth/status'), reply: () => ({ mode: 'local', token_required: false, admin_token_configured: false, remote_mode: false }) },
    { match: (url) => url.endsWith(`/api/domain-projects/${detail.id}/team`), reply: () => team(String(detail.id)) },
    ...extra,
    { match: (url) => url.endsWith(`/api/domain-projects/${detail.id}`), reply: () => detail },
  ]);

  it('#737 / #745 领域包页签命名统一、副标题收口、无孤立模板与重复 id', async () => {
    stubApi([
      { match: (url) => url.endsWith('/api/domains'), reply: () => ({ ...DOMAIN_INFO, installed: ['agent_task'], installed_details: [DOMAIN_INFO.installed_details[0]] }) },
      { match: (url) => url.endsWith('/api/auth/status'), reply: () => ({ mode: 'local' }) },
    ]);
    await render();
    expect(container!.querySelector('.page-header h2')?.textContent).toBe('领域包');
    expect(container!.querySelector('.page-header-sub')?.textContent).toBe('已安装 / 开发中 / 导入本体 / 安装记录');
    const text = container!.textContent || '';
    expect(text).not.toContain('领域中心');
    expect(text).not.toContain('领域包中心');
    expect(text).not.toMatch(/（[^）]+）（[^）]+）/);
    // 开发中：按钮层级 新建项目 primary / 安装已有包 secondary；空态从领域包模板新建
    act(() => root!.unmount());
    root = createRoot(container!);
    stubApi([{ match: (url) => url.endsWith('/api/domain-projects?include_archived=true'), reply: () => ({ projects: [], count: 0 }) }]);
    await render({ active: 'domains-projects' });
    const newBtn = [...container!.querySelectorAll<HTMLButtonElement>('button')].find((b) => b.textContent?.trim() === '新建项目')!;
    const installBtn = [...container!.querySelectorAll<HTMLButtonElement>('button')].find((b) => b.textContent?.trim() === '安装已有包')!;
    expect(newBtn.className).toContain('primary');
    expect(installBtn.className).toContain('secondary');
    expect(container!.querySelector('.domains-project-empty')?.textContent).toContain('从领域包模板新建');
    expect(container!.querySelector('.domains-project-empty')?.textContent).not.toContain('从模板新建 ');
  });

  it('#745 项目卡片显示下一步，未分配开发智能体不显示破折号', async () => {
    const summary = {
      id: 'proj_card', name: '合同解析', status: 'draft', archived: false,
      dev_agent: '', package_name: 'contract_parse', source_kind: 'managed',
      updated_at: '2026-12-18T01:00:00+00:00', pending_human: false,
    };
    stubApi([{ match: (url) => url.endsWith('/api/domain-projects?include_archived=true'), reply: () => ({ projects: [summary], count: 1 }) }]);
    await render({ active: 'domains-projects' });
    const card = container!.querySelector('.domain-project-card')!;
    expect(card.textContent).toContain('下一步：填写项目目标');
    expect(card.textContent).toContain('尚未分配开发智能体');
    expect(card.textContent).not.toContain('开发智能体—');
  });

  it('#740 直接提交显示已跳过/开发已完成；正常交接不误标跳过；顶部固定下一步卡', async () => {
    // 直接提交产物（无任务包）
    const direct = makeDetail({
      status: 'submitted', artifact_seq: 1, current_artifact_seq: 1,
      artifacts: [{ artifact_seq: 1, filename: 'pkg.zip', size: 1, sha256: 'x', checksum: 'c', content_id: 'sha256:c', submitted_at: '2026-12-20T01:00:00+00:00' }],
    });
    stubProject(direct);
    await render({ active: 'domains-projects', projectId: 'proj_t' });
    let drawer = container!.querySelector<HTMLElement>('.domain-project-drawer')!;
    expect(stageTab(drawer, '交接').textContent).toContain('已跳过（直接提交）');
    expect(stageTab(drawer, '开发').textContent).toContain('已完成');
    expect(drawer.querySelector('.domain-next-step')).toBeTruthy();

    // 正常交接（有任务包无产物）
    act(() => root!.unmount());
    root = createRoot(container!);
    const normal = makeDetail({
      status: 'planned', task_packet: { markdown: '# 任务包', dev_prompt: '提示' },
    });
    stubProject(normal);
    await render({ active: 'domains-projects', projectId: 'proj_t' });
    drawer = container!.querySelector<HTMLElement>('.domain-project-drawer')!;
    expect(stageTab(drawer, '交接').textContent).toContain('已完成');
    expect(stageTab(drawer, '开发').textContent).toContain('未开始');
    expect(drawer.textContent).not.toContain('已跳过（直接提交）');

    // 顶部下一步卡：一句话原因 + 唯一 primary 动作，点击跳到对应阶段
    act(() => root!.unmount());
    root = createRoot(container!);
    const ready = makeDetail({ status: 'brief_ready' });
    stubProject(ready);
    await render({ active: 'domains-projects', projectId: 'proj_t' });
    drawer = container!.querySelector<HTMLElement>('.domain-project-drawer')!;
    expect(activeStageLabel(drawer)).toBe('目标');
    const next = drawer.querySelector<HTMLElement>('.domain-next-step')!;
    expect(next.textContent).toContain('下一步');
    expect(next.textContent).toContain('目标已填写');
    const primary = next.querySelectorAll<HTMLButtonElement>('button.btn.primary');
    expect(primary).toHaveLength(1);
    expect(primary[0].textContent).toBe('去交接');
    await act(async () => { primary[0].click(); });
    await flush();
    expect(activeStageLabel(drawer)).toBe('交接');
  });

  it('#740 / #747 已激活项目默认显示已激活/无待办摘要，不显示生成任务包与发布表单', async () => {
    const active = makeDetail({
      status: 'active', activated_version: '1.0.0', approved_artifact_seq: 1,
      artifact_seq: 1, current_artifact_seq: 1, task_packet: null,
      artifacts: [{ artifact_seq: 1, filename: 'pkg.zip', size: 1, sha256: 'x', checksum: 'c', content_id: 'sha256:c' }],
      releases: [{ version: '1.0.0', status: 'current', activated: true, install_recorded: true, created_at: '2026-12-20T01:00:00+00:00', package_zip_exists: true }],
    });
    stubProject(active);
    await render({ active: 'domains-projects', projectId: 'proj_t' });
    const drawer = container!.querySelector<HTMLElement>('.domain-project-drawer')!;
    expect(activeStageLabel(drawer)).toBe('发布');
    expect(drawer.querySelector('.domain-next-step')?.textContent).toContain('已激活 / 无待办');
    expect(drawer.querySelector('.domain-stage-content')?.textContent).toContain('已激活，无待办');
    expect([...drawer.querySelectorAll<HTMLButtonElement>('button')].some((b) => b.textContent?.trim() === '生成 release')).toBe(false);
    expect(drawer.querySelector('.domain-generate-explain')).toBeNull();
    await openStage(drawer, '交接');
    expect([...drawer.querySelectorAll<HTMLButtonElement>('button')].some((b) => b.textContent?.trim() === '生成任务包')).toBe(false);
    expect(drawer.querySelector('.domain-stage-content')?.textContent).toContain('已激活，无待办');
  });

  it('#747 交接阶段三种状态只有一个主动作，旧包覆盖需二次确认', async () => {
    // 1) 无任务包：目标阶段无生成按钮；交接唯一 primary 生成任务包
    const plannedCalls: Array<Record<string, unknown>> = [];
    const empty = makeDetail({ status: 'brief_ready' });
    stubProject(empty, [{
      match: (url, init) => url.endsWith('/api/domain-projects/proj_t/plan') && init?.method === 'POST',
      reply: (_url, init) => {
        plannedCalls.push(JSON.parse(String(init?.body || '{}')));
        return { ...empty, status: 'planned', task_packet: { markdown: '# 任务包', dev_prompt: '' } };
      },
    }]);
    await render({ active: 'domains-projects', projectId: 'proj_t' });
    let drawer = container!.querySelector<HTMLElement>('.domain-project-drawer')!;
    await openStage(drawer, '目标');
    expect([...drawer.querySelectorAll<HTMLButtonElement>('.domain-stage-content button')]
      .some((b) => b.textContent?.trim() === '生成任务包')).toBe(false);
    expect(drawer.querySelector('.domain-stage-content')?.textContent).toContain('到交接生成任务包');
    await openStage(drawer, '交接');
    let taskSection = drawer.querySelector('.domain-stage-content')!;
    let primaries = [...taskSection.querySelectorAll<HTMLButtonElement>('button.btn.primary')];
    expect(primaries.map((b) => b.textContent?.trim())).toEqual(['生成任务包']);
    await act(async () => { primaries[0].click(); });
    await flush();
    expect(plannedCalls[0]).toMatchObject({ reason: '生成任务包' });

    // 2) 有任务包无反馈：复制任务包 primary，重新生成为次要并二次确认
    act(() => root!.unmount());
    root = createRoot(container!);
    let regenCalls: Array<Record<string, unknown>> = [];
    const withPacket = makeDetail({
      status: 'planned', task_packet: { markdown: '# 任务包\n旧内容', dev_prompt: '提示' },
    });
    stubProject(withPacket, [{
      match: (url, init) => url.endsWith('/api/domain-projects/proj_t/plan') && init?.method === 'POST',
      reply: (_url, init) => {
        regenCalls.push(JSON.parse(String(init?.body || '{}')));
        return { ...withPacket, status: 'planned', task_packet: { markdown: '# 任务包\n新内容', dev_prompt: '提示' } };
      },
    }]);
    await render({ active: 'domains-projects', projectId: 'proj_t' });
    drawer = container!.querySelector<HTMLElement>('.domain-project-drawer')!;
    await openStage(drawer, '交接');
    taskSection = drawer.querySelector('.domain-stage-content')!;
    primaries = [...taskSection.querySelectorAll<HTMLButtonElement>('button.btn.primary')];
    expect(primaries.map((b) => b.textContent?.trim())).toEqual(['复制任务包']);
    expect([...taskSection.querySelectorAll<HTMLButtonElement>('button')]
      .some((b) => b.textContent?.trim() === '生成任务包')).toBe(false);
    const regen = [...taskSection.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim() === '重新生成')!;
    expect(regen.className).toContain('secondary');
    const confirmMock = vi.fn().mockReturnValueOnce(false).mockReturnValueOnce(true);
    vi.stubGlobal('confirm', confirmMock);
    await act(async () => { regen.click(); });
    await flush();
    expect(confirmMock).toHaveBeenCalledWith(expect.stringContaining('旧任务包会被覆盖，可在时间线查看历史'));
    expect(regenCalls).toHaveLength(0);
    await act(async () => { regen.click(); });
    await flush();
    expect(regenCalls).toHaveLength(1);
    expect(regenCalls[0]).toMatchObject({ reason: '重新生成任务包' });
    expect(taskSection.textContent).toContain('会重新打包目标、7 项说明、资料与契约；不改变已提交产物和已批准结论。');
    expect(taskSection.textContent).toContain('旧任务包会被覆盖，可在时间线查看历史');

    // 3) 有上一轮反馈：唯一 primary 按上一轮反馈重新生成任务包
    act(() => root!.unmount());
    root = createRoot(container!);
    const feedback = makeDetail({
      status: 'needs_fix',
      task_packet: { markdown: '# 任务包', dev_prompt: '提示' },
      review_feedback: { artifact_seq: 1, decision: 'return', comment: '补契约', errors: [], fixes: [] },
    });
    stubProject(feedback);
    await render({ active: 'domains-projects', projectId: 'proj_t' });
    drawer = container!.querySelector<HTMLElement>('.domain-project-drawer')!;
    await openStage(drawer, '交接');
    taskSection = drawer.querySelector('.domain-stage-content')!;
    primaries = [...taskSection.querySelectorAll<HTMLButtonElement>('button.btn.primary')];
    expect(primaries.map((b) => b.textContent?.trim())).toEqual(['按上一轮反馈重新生成任务包']);
    expect(taskSection.textContent).toContain('有上一轮反馈');
  });

  it('#743 导入本体按名称+内容 hash 去重、示例/测试/业务标签、默认 5 条与搜索筛选', async () => {
    const ws = (
      id: string, name: string, hash: string, imported_at: string, category: string,
      extra: Record<string, unknown> = {},
    ) => ({
      id, display_name: name, original_filename: `${name}.ttl`, imported_at,
      source_type: 'upload', source_category: category, content_hash: hash, current_content_hash: hash,
      current: false, source_deleted: false, source_bytes: 10, cq_cases: 0, runs: 0,
      audit_lines: 0, metrics_lines: 0, training_log_lines: 0, ...extra,
    });
    const list = [
      ws('w1', '合同解析', 'sha256:h1', '2026-12-18T00:00:00+00:00', 'business'),
      ws('w2', '合同解析', 'sha256:h1', '2026-12-17T00:00:00+00:00', 'business'),
      ws('w3', '示例包', 'sha256:h2', '2026-12-19T00:00:00+00:00', 'example'),
      ws('w4', '测试残留', 'sha256:h3', '2026-12-20T00:00:00+00:00', 'test'),
      ws('w5', '业务四', 'sha256:h4', '2026-12-16T00:00:00+00:00', 'business'),
      ws('w6', '业务五', 'sha256:h5', '2026-12-15T00:00:00+00:00', 'business'),
      ws('w7', '业务六', 'sha256:h6', '2026-12-14T00:00:00+00:00', 'business'),
      ws('w8', '业务七', 'sha256:h7', '2026-12-13T00:00:00+00:00', 'business'),
    ];
    const fetchMock = stubApi([
      { match: (url) => url.endsWith('/api/ontology/workspaces'), reply: () => ({ current: null, workspaces: list }) },
      { match: (url) => url.endsWith('/api/auth/status'), reply: () => ({ mode: 'local' }) },
    ]);
    await render({ active: 'domains-imported' });
    let rows = [...container!.querySelectorAll<HTMLTableRowElement>('.domains-imported tbody tr[data-primary="true"]')];
    // 测试残留默认折叠；默认只显示 5 条
    expect(rows).toHaveLength(5);
    expect(container!.textContent).toContain('测试残留 1 条（默认折叠）');
    expect(container!.querySelector('tr[data-workspace-id="w4"]')).toBeNull();
    const contractRow = rows.find((row) => row.getAttribute('data-workspace-id') === 'w1')!;
    expect(contractRow.textContent).toContain('合同解析');
    expect(contractRow.textContent).toContain('业务');
    expect(contractRow.textContent).toContain('另有 1 个副本');
    // 行操作收进「更多」
    const more = contractRow.querySelector<HTMLDetailsElement>('details.domain-row-more')!;
    expect(more.textContent).toContain('更多');
    expect(more.textContent).toContain('导出源文件');
    expect(more.textContent).toContain('以此为起点创建领域包项目');
    expect(more.textContent).toContain('删除');
    // 展开副本
    const dupBtn = contractRow.querySelector<HTMLButtonElement>('.domain-duplicate-toggle')!;
    await act(async () => { dupBtn.click(); });
    expect(container!.querySelectorAll<HTMLTableRowElement>('tbody tr[data-workspace-id]').length).toBe(6);
    expect(container!.querySelector('tr[data-workspace-id="w2"]')?.textContent).toContain('副本');
    // 展开全部
    const expandAll = [...container!.querySelectorAll<HTMLButtonElement>('.domains-imported-more button')]
      .find((b) => b.textContent?.includes('展开全部'))!;
    await act(async () => { expandAll.click(); });
    rows = [...container!.querySelectorAll<HTMLTableRowElement>('.domains-imported tbody tr[data-primary="true"]')];
    expect(rows).toHaveLength(6);
    // 展开测试残留
    const testToggle = [...container!.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.includes('测试残留 1 条'))!;
    await act(async () => { testToggle.click(); });
    expect(container!.querySelector('tr[data-workspace-id="w4"]')?.textContent).toContain('测试');
    // 搜索与来源筛选
    const search = container!.querySelector<HTMLInputElement>('input[aria-label="搜索导入本体"]')!;
    const setSearch = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!;
    await act(async () => {
      setSearch.call(search, '示例');
      search.dispatchEvent(new Event('input', { bubbles: true }));
    });
    rows = [...container!.querySelectorAll<HTMLTableRowElement>('.domains-imported tbody tr[data-primary="true"]')];
    expect(rows.map((r) => r.getAttribute('data-workspace-id'))).toEqual(['w3']);
    expect(rows[0].textContent).toContain('示例');
    // 清空搜索，按来源筛选
    await act(async () => {
      setSearch.call(search, '');
      search.dispatchEvent(new Event('input', { bubbles: true }));
    });
    const sourceSelect = container!.querySelector<HTMLSelectElement>('select[aria-label="来源筛选"]')!;
    const setSelect = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value')!.set!;
    await act(async () => {
      setSelect.call(sourceSelect, 'example');
      sourceSelect.dispatchEvent(new Event('change', { bubbles: true }));
    });
    rows = [...container!.querySelectorAll<HTMLTableRowElement>('.domains-imported tbody tr[data-primary="true"]')];
    expect(rows.map((r) => r.getAttribute('data-workspace-id'))).toEqual(['w3']);
    expect(fetchMock).toBeTruthy();
  });

  it('#746 卸载路径：非当前领域输入门槛可见、摘要确认、无安装记录不标已激活', async () => {
    const info = {
      current: 'other_domain',
      installed: ['agent_task', 'other_domain'],
      installed_details: [
        { ...DOMAIN_INFO.installed_details[0], name: 'agent_task', display_name: '智能体任务编排', source_kind: 'managed' },
        { ...DOMAIN_INFO.installed_details[0], name: 'other_domain', display_name: '另一个领域', source_kind: 'managed' },
      ],
    };
    const detail = {
      ...DOMAIN_DETAIL,
      name: 'agent_task',
      identity: { ...DOMAIN_DETAIL.identity, name: 'agent_task' },
      install_records: [],
      activate_records: [],
      installed_version: null,
      current_release: null,
    };
    let deleted = '';
    stubApi([
      { match: (url) => url.endsWith('/api/domains'), reply: () => info },
      { match: (url) => url.endsWith('/api/domains/agent_task'), reply: () => detail },
      { match: (url) => url.endsWith('/api/auth/status'), reply: () => ({ mode: 'local' }) },
      {
        match: (url, init) => url.includes('/api/domains/agent_task?') && init?.method === 'DELETE',
        reply: (url) => { deleted = url; return { ok: true, uninstalled: 'agent_task', backup_id: 'bak-1', materials_kept: 1 }; },
      },
    ]);
    await render();
    const row = container!.querySelector<HTMLTableRowElement>('tbody tr')!;
    await act(async () => { row.click(); });
    await flush();
    const drawer = container!.querySelector<HTMLElement>('.domain-drawer')!;
    // 没有安装记录、没有激活版本 → 不得显示「已激活」
    expect(drawer.textContent).not.toContain('已激活');
    expect(drawer.textContent).toContain('已安装，未生效');
    expect(drawer.textContent).toContain('输入完整包名后可卸载');
    let confirmBtn = [...drawer.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim() === '输入包名后可卸载')!;
    expect(confirmBtn.disabled).toBe(true);
    const input = drawer.querySelector<HTMLInputElement>('input[aria-label="卸载确认包名"]')!;
    const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!;
    await act(async () => {
      setter.call(input, 'agent_task');
      input.dispatchEvent(new Event('input', { bubbles: true }));
    });
    confirmBtn = [...drawer.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim() === '卸载（会先备份）')!;
    expect(confirmBtn.disabled).toBe(false);
    await act(async () => { confirmBtn.click(); });
    const summary = drawer.querySelector<HTMLElement>('.domain-uninstall-confirm')!;
    expect(summary.textContent).toContain('包名：');
    expect(summary.textContent).toContain('版本：');
    expect(summary.textContent).toContain('备份位置');
    expect(summary.textContent).toContain('资料会保留');
    expect(summary.textContent).toContain('影响所有使用者');
    const finalBtn = [...summary.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim() === '确认卸载')!;
    await act(async () => { finalBtn.click(); });
    await flush();
    expect(deleted).toContain('/api/domains/agent_task');

    // 历史激活过（有激活记录但不是当前）
    act(() => root!.unmount());
    root = createRoot(container!);
    const hadHistory = {
      ...detail,
      activate_records: [{ id: 'act_1', action: 'activate', version: '1.0.0', result: 'success', timestamp: '2026-12-18T00:00:00+00:00' }],
    };
    stubApi([
      { match: (url) => url.endsWith('/api/domains'), reply: () => info },
      { match: (url) => url.endsWith('/api/domains/agent_task'), reply: () => hadHistory },
      { match: (url) => url.endsWith('/api/auth/status'), reply: () => ({ mode: 'local' }) },
    ]);
    await render();
    await act(async () => { container!.querySelector<HTMLTableRowElement>('tbody tr')!.click(); });
    await flush();
    expect(container!.querySelector('.domain-drawer')?.textContent).toContain('历史激活过');
  });

  it('#746 当前领域：有其他已安装领域时提供切换并卸载，切换失败保留当前领域并说明原因', async () => {
    const info = {
      current: 'agent_task',
      installed: ['agent_task', 'other_domain'],
      installed_details: [
        { ...DOMAIN_INFO.installed_details[0], name: 'agent_task', display_name: '智能体任务编排' },
        { ...DOMAIN_INFO.installed_details[0], name: 'other_domain', display_name: '另一个领域' },
      ],
    };
    const detail = {
      ...DOMAIN_DETAIL,
      name: 'agent_task',
      identity: { ...DOMAIN_DETAIL.identity, name: 'agent_task' },
    };
    const calls: string[] = [];
    stubApi([
      { match: (url) => url.endsWith('/api/domains'), reply: () => info },
      { match: (url) => url.endsWith('/api/domains/agent_task'), reply: () => detail },
      { match: (url) => url.endsWith('/api/auth/status'), reply: () => ({ mode: 'local' }) },
      {
        match: (url, init) => url.endsWith('/api/domains/other_domain/activate') && init?.method === 'POST',
        reply: () => {
          calls.push('activate');
          return { status: 'ok', domain: 'other_domain', loaded_at: '', triples: 1 };
        },
      },
      {
        match: (url, init) => url.includes('/api/domains/agent_task?') && init?.method === 'DELETE',
        reply: () => { calls.push('uninstall'); return { ok: true, uninstalled: 'agent_task' }; },
      },
    ]);
    await render();
    await act(async () => { container!.querySelector<HTMLTableRowElement>('tbody tr')!.click(); });
    await flush();
    let drawer = container!.querySelector<HTMLElement>('.domain-drawer')!;
    expect(drawer.textContent).toContain('这是当前运行领域。卸载会让系统没有领域可服务，需要先切换。');
    expect(drawer.textContent).toContain('当前生效');
    const select = drawer.querySelector<HTMLSelectElement>('select[aria-label="切换到其他已安装领域"]')!;
    expect([...select.options].map((o) => o.value)).toEqual(['', 'other_domain']);
    const setter = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value')!.set!;
    await act(async () => {
      setter.call(select, 'other_domain');
      select.dispatchEvent(new Event('change', { bubbles: true }));
    });
    const swap = [...drawer.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim() === '切换并卸载')!;
    await act(async () => { swap.click(); });
    await flush();
    expect(calls).toEqual(['activate', 'uninstall']);

    // 切换失败：保留当前领域并显示原因，不调用卸载
    act(() => root!.unmount());
    root = createRoot(container!);
    calls.length = 0;
    stubApi([
      { match: (url) => url.endsWith('/api/domains'), reply: () => info },
      { match: (url) => url.endsWith('/api/domains/agent_task'), reply: () => detail },
      { match: (url) => url.endsWith('/api/auth/status'), reply: () => ({ mode: 'local' }) },
      {
        match: (url, init) => url.endsWith('/api/domains/other_domain/activate') && init?.method === 'POST',
        reply: () => jsonResponse({ detail: '切换失败原因' }, 400),
      },
    ]);
    await render();
    await act(async () => { container!.querySelector<HTMLTableRowElement>('tbody tr')!.click(); });
    await flush();
    drawer = container!.querySelector<HTMLElement>('.domain-drawer')!;
    const sel2 = drawer.querySelector<HTMLSelectElement>('select[aria-label="切换到其他已安装领域"]')!;
    await act(async () => {
      setter.call(sel2, 'other_domain');
      sel2.dispatchEvent(new Event('change', { bubbles: true }));
    });
    const swap2 = [...drawer.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim() === '切换并卸载')!;
    await act(async () => { swap2.click(); });
    await flush();
    expect(calls).toEqual([]);
    expect(drawer.querySelector('.domains-banner')?.textContent).toContain('切换失败');
    expect(drawer.querySelector('.domains-banner')?.textContent).toContain('当前领域保持不变');
  });
});

describe('#740 验收补充：退回场景顶部下一步指向交接', () => {
  it('needs_fix + review_feedback 顶部为去交接；ready_for_review + 历史反馈仍为去验收', async () => {
    const team = (id: string) => ({
      project_id: id, team_id: 'team_1', team_template: 'light', team_template_label: '轻量',
      team_template_source: 'recommended', team_template_locked_at: null, compliance_required: false,
      template_options: [], token_count: 0, session_count: 1, agent_count: 1,
      has_self_review: true, isolation: {}, roles: [], sessions: [], tokens: [], tokens_masked: [],
    });
    const base = (overrides: Record<string, unknown> = {}) => ({
      id: 'proj_next', name: '退回项目', status: 'needs_fix', archived: false, dev_agent: '',
      package_name: 'demo_next', source_kind: 'managed',
      brief: { goal: '目标', scope: [], non_goals: [], cqs: [], terms: [], examples: [], rules_source: '', acceptance: [] },
      task_packet: { markdown: '# 任务包', dev_prompt: '提示' },
      artifacts: [{ artifact_seq: 1, filename: 'pkg.zip', size: 1, sha256: 'x', checksum: 'c', content_id: 'sha256:c' }],
      validation: null, reviews: [], releases: [], timeline: [], install_records: [], activate_records: [], tokens: [],
      review_feedback: {
        artifact_seq: 1, decision: 'return', comment: '补契约', errors: ['缺 guide.json'], fixes: ['补齐'], reviewed_at: '2026-12-20T00:00:00+00:00',
      },
      source: { kind: 'managed', has_snapshot: false, has_unsynced_changes: false, uses_snapshot_for_install: true },
      ...overrides,
    });
    const stub = (detail: Record<string, unknown>) => stubApi([
      { match: (url) => url.endsWith('/api/domain-projects?include_archived=true'), reply: () => ({ projects: [detail], count: 1 }) },
      { match: (url) => url.endsWith('/api/auth/status'), reply: () => ({ mode: 'local' }) },
      { match: (url) => url.endsWith('/api/domain-projects/proj_next/team'), reply: () => team('proj_next') },
      { match: (url) => url.endsWith('/api/domain-projects/proj_next'), reply: () => detail },
    ]);

    const returned = base({ status: 'needs_fix', current_artifact_seq: 1 });
    stub(returned);
    await render({ active: 'domains-projects', projectId: 'proj_next' });
    let drawer = container!.querySelector<HTMLElement>('.domain-project-drawer')!;
    let next = drawer.querySelector<HTMLElement>('.domain-next-step')!;
    expect(next.textContent).toContain('上一轮有退回/拒绝反馈');
    expect(next.querySelector<HTMLButtonElement>('button.btn.primary')?.textContent).toBe('去交接');
    // 点击后进入交接阶段（不是验收）
    await act(async () => { next.querySelector<HTMLButtonElement>('button.btn.primary')!.click(); });
    await flush();
    expect(activeStageLabel(drawer)).toBe('交接');

    // ready_for_review + 历史 review_feedback：重新提交后仍正常进入验收
    act(() => root!.unmount());
    root = createRoot(container!);
    const ready = base({
      status: 'ready_for_review', current_artifact_seq: 1,
      review_feedback: {
        artifact_seq: 1, decision: 'return', comment: '旧反馈', errors: [], fixes: [], reviewed_at: '2026-12-19T00:00:00+00:00',
      },
    });
    stub(ready);
    await render({ active: 'domains-projects', projectId: 'proj_next' });
    drawer = container!.querySelector<HTMLElement>('.domain-project-drawer')!;
    next = drawer.querySelector<HTMLElement>('.domain-next-step')!;
    expect(next.textContent).toContain('产物已提交，下一步查看自动校验并做人工决定。');
    expect(next.textContent).not.toContain('上一轮有退回/拒绝反馈');
    expect(next.querySelector<HTMLButtonElement>('button.btn.primary')?.textContent).toBe('去验收');
    expect(activeStageLabel(drawer)).toBe('验收');
  });
});

describe('#755 领域包页筛选控件、项目页说明与鉴权提示落点', () => {
  it('项目页不展示维护者视角说明句，三个按钮与项目卡片入口保留', async () => {
    stubApi([
      { match: (url) => url.endsWith('/api/domain-projects?include_archived=true'), reply: () => ({ projects: [], count: 0 }) },
      { match: (url) => url.endsWith('/api/auth/status'), reply: () => ({ mode: 'local' }) },
    ]);
    await render({ active: 'domains-projects' });
    const text = container!.textContent || '';
    expect(text).not.toContain('Web 不做 IDE');
    expect(text).not.toContain('人工审核后进入安装闭环');
    expect(text).not.toContain('本机可信模式');
    expect(container!.querySelector('.domains-auth-note')).toBeNull();
    const labels = [...container!.querySelectorAll<HTMLButtonElement>('button')].map((button) => button.textContent?.trim());
    for (const label of ['新建项目', '刷新', '安装已有包']) expect(labels).toContain(label);
    expect(container!.querySelector('.domains-project-empty')).toBeTruthy();
  });

  it('#771 导入本体与安装记录 / 审计工具栏单行化并删除重复标题', async () => {
    const ws = (id: string, name: string, category: string) => ({
      id, display_name: name, original_filename: `${name}.owl`, imported_at: '2026-12-18T00:00:00+00:00',
      source_type: 'upload', source_category: category, content_hash: `sha256:${id}`, current_content_hash: `sha256:${id}`,
      current: false, source_deleted: false, source_bytes: 10, cq_cases: 0, runs: 0,
      audit_lines: 0, metrics_lines: 0, training_log_lines: 0,
    });
    stubApi([
      {
        match: (url) => url.endsWith('/api/ontology/workspaces'),
        reply: () => ({ current: null, workspaces: [ws('w1', '合同解析', 'business'), ws('w2', '测试残留', 'test')] }),
      },
    ]);
    await render({ active: 'domains-imported', onOpenImport: () => undefined });
    const importedToolbar = container!.querySelector<HTMLElement>('.domains-imported .domains-tab-toolbar')!;
    expect(importedToolbar).toBeTruthy();
    // 标题已删除；筛选与动作同处工具栏（同一父容器）
    expect([...importedToolbar.querySelectorAll('b')].some((b) => b.textContent?.trim() === '导入本体')).toBe(false);
    const filters = importedToolbar.querySelector<HTMLElement>('.domains-filters.domains-imported-filters')!;
    const actions = importedToolbar.querySelector<HTMLElement>('.domains-actions')!;
    expect(filters).toBeTruthy();
    expect(actions).toBeTruthy();
    expect(filters.parentElement).toBe(importedToolbar);
    expect(actions.parentElement).toBe(importedToolbar);
    expect(importedToolbar.querySelector('input[aria-label="搜索导入本体"]')).toBeTruthy();
    expect(importedToolbar.querySelector('select[aria-label="来源筛选"]')).toBeTruthy();
    expect(importedToolbar.textContent).toContain('测试残留 1 条（默认折叠）');
    const importedButtons = [...importedToolbar.querySelectorAll<HTMLButtonElement>('button')].map((b) => b.textContent?.trim());
    expect(importedButtons).toContain('刷新');
    expect(importedButtons).toContain('导入 OWL');
    // 工具栏外不再有独立筛选行
    const separateFilters = [...container!.querySelectorAll<HTMLElement>('.domains-imported > .domains-filters')];
    expect(separateFilters).toHaveLength(0);

    act(() => { root!.unmount(); });
    root = createRoot(container!);
    stubApi([
      {
        match: (url) => url.includes('/api/domain-projects/audit'),
        reply: () => ({ entries: [], total: 0, limit: 20, offset: 0 }),
      },
    ]);
    await render({ active: 'domains-audit' });
    const auditToolbar = container!.querySelector<HTMLElement>('.domains-audit .domains-tab-toolbar')!;
    expect(auditToolbar).toBeTruthy();
    expect([...auditToolbar.querySelectorAll('b')].some((b) => b.textContent?.trim() === '安装记录 / 审计')).toBe(false);
    expect(auditToolbar.children).toHaveLength(1);
    expect(auditToolbar.querySelector('.domains-actions')).toBeTruthy();
    expect(auditToolbar.querySelector('form.domains-audit-filter')).toBeTruthy();
    expect(auditToolbar.querySelector('input[aria-label="按包名筛选审计"]')).toBeTruthy();
    const auditButtons = [...auditToolbar.querySelectorAll<HTMLButtonElement>('button')].map((b) => b.textContent?.trim());
    expect(auditButtons).toContain('筛选');
    expect(auditButtons).toContain('刷新');
  });
});
