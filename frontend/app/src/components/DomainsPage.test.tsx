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
    const uninstallBtn = [...drawer.querySelectorAll<HTMLButtonElement>('button')].find((b) => b.textContent?.trim() === '卸载')!;
    expect(uninstallBtn.disabled).toBe(true); // 当前生效领域拒绝卸载，需先切换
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
    for (const label of ['交给开发智能体', '从模板新建', '安装已有包', '导入 OWL']) {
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
    expect(drawer.textContent).toContain('交付前检查');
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
    expect(container!.querySelector('.page-header-sub')?.textContent).toBe('领域包中心：已安装 / 开发中 / 导入本体 / 安装记录与审计');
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
    const copy = [...modal.querySelectorAll<HTMLButtonElement>('button')].find((b) => b.textContent?.trim() === '复制开发提示')!;
    await act(async () => { copy.click(); });
    await flush();
    expect(navigator.clipboard.writeText).toHaveBeenCalledWith('开发提示：P0 只做契约校验');
    expect(modal.textContent).toContain('内容已复制');
    const close = modal.querySelector<HTMLButtonElement>('button[aria-label="关闭开发规范"]')!;
    await act(async () => { close.click(); });
    expect(container!.querySelector('[aria-label="领域包开发规范"]')).toBeFalsy();
  });

  it('安装记录：聚合全局审计与各领域审计，空态显示「暂无记录」', async () => {
    stubApi([
      { match: (url) => url.endsWith('/api/domains'), reply: () => DOMAIN_INFO },
      {
        match: (url) => url.includes('/api/domain-projects/audit'),
        reply: () => ({
          entries: [{ id: 'a1', timestamp: '2026-12-18T01:00:00+00:00', action: 'install.success', package: 'agent_task', version: '1.0.0', actor: 'admin', checksum: 'abcdef0123456789', backup_id: 'bk1', result: 'success', error: null }],
          install_records: [],
          count: 1,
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
    expect(table.textContent).toContain('abcdef0123456789');

    act(() => root!.unmount());
    root = createRoot(container!);
    stubApi([
      { match: (url) => url.endsWith('/api/domains'), reply: () => ({ ...DOMAIN_INFO, installed: [], installed_details: [] }) },
      { match: (url) => url.includes('/api/domain-projects/audit'), reply: () => ({ entries: [], install_records: [], count: 0 }) },
    ]);
    await render({ active: 'domains-audit' });
    expect(container!.textContent).toContain('暂无记录');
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
    expect(drawer.textContent).toContain('已安装待激活');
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

  it('#694 默认 local-admin 团队设置 P0 只读：无“发起团队变更”与标准/严格可点击项，文案指向 gate', async () => {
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
    expect(drawer.textContent).toContain('团队模式');
    expect(drawer.textContent).toContain('当前模板');
    expect(drawer.textContent).toContain('轻量');
    const openBtn = [...drawer.querySelectorAll<HTMLButtonElement>('button')].find((b) => b.textContent?.trim() === '团队设置 →')!;
    expect(openBtn).toBeTruthy();
    await act(async () => { openBtn.click(); });
    await flush();
    const teamDrawer = container!.querySelector<HTMLElement>('[aria-label="团队设置"]')!;
    expect(teamDrawer).toBeTruthy();
    for (const text of ['团队模板', '角色与 Agent', '隔离方式', '生效与切换', '知识获取', '本体建模', '证据整理', '质检/复核', '出题官', '训练管家', '共享项目工作区', 'session 数', 'token 粒度']) {
      expect(teamDrawer.textContent).toContain(text);
    }
    // 默认 local-admin + gate 关闭：标准 / 严格在 P0 只读口径里不是可点击按钮
    const allButtons = [...teamDrawer.querySelectorAll<HTMLButtonElement>('button')];
    expect(allButtons.some((b) => b.textContent?.trim() === '标准' || b.textContent?.trim() === '严格')).toBe(false);
    expect(allButtons.some((b) => b.textContent?.trim() === '发起团队变更')).toBe(false);
    expect(teamDrawer.textContent).toContain('当前为 P0 只读；标准 / 严格属 P1，需显式开启 ONTOLOGY_ENABLE_TEAM_P1=1');
    expect(teamDrawer.textContent).not.toContain('P0 只读：是');
    expect(teamDrawer.textContent).not.toContain('P1 已启用');
    // 合并 / 自审 / RoleRun 状态可读
    expect(teamDrawer.textContent).toContain('合并');
    expect(teamDrawer.textContent).toContain('自审');
    expect(teamDrawer.textContent).toContain('completed');
  });

  it('#694 非 ADMIN（gate 开启）只读且不出现 P1 可变更入口', async () => {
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
    await act(async () => {
      [...drawer.querySelectorAll<HTMLButtonElement>('button')].find((b) => b.textContent?.trim() === '团队设置 →')!.click();
    });
    await flush();
    const teamDrawer = container!.querySelector<HTMLElement>('[aria-label="团队设置"]')!;
    expect(teamDrawer.textContent).toContain('仅 ADMIN 可发起 P1 团队变更');
    expect(teamDrawer.textContent).not.toContain('发起团队变更 ');
    expect([...teamDrawer.querySelectorAll<HTMLButtonElement>('button')].some((b) => b.textContent?.trim() === '发起团队变更')).toBe(false);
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
    await act(async () => {
      [...drawer.querySelectorAll<HTMLButtonElement>('button')].find((b) => b.textContent?.trim() === '团队设置 →')!.click();
    });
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
      [...drawer.querySelectorAll<HTMLButtonElement>('button')].find((b) => b.textContent?.trim() === '团队设置 →')!.click();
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
    expect(toolbar).toContain('这页给你三样东西');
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
    expect(taskSection.textContent).toContain('复制开发提示 → 交给智能体 → 拿到 zip → 回来提交');
    const taskFold = taskSection.querySelector<HTMLDetailsElement>('details.domain-task-packet-fold')!;
    expect(taskFold).toBeTruthy();
    expect(taskFold.open).toBe(false);
    expect(taskFold.textContent).toContain('# 任务包');
    const copyBtns = [...taskSection.querySelectorAll<HTMLButtonElement>('button')]
      .filter((b) => b.textContent?.includes('复制'));
    expect(copyBtns.map((b) => b.textContent?.trim())).toEqual(['复制任务包 Markdown', '复制任务包 JSON', '复制开发提示']);
    for (const btn of copyBtns) expect(btn.closest('details')).toBeNull();

    // token / 上传 / 自动检查的用户语言（#706：token 在交接阶段）
    const tokenSection = sectionByTitle('访问凭证');
    expect(tokenSection.textContent).toContain('AGENT_TOKEN');
    expect(tokenSection.textContent).toContain('令牌只对当前项目有效，明文只显示一次；不能安装、激活、审核或发布。');
    expect(tokenSection.textContent).not.toContain('project_id');

    await openStage(drawer, '验收');
    const artifactSection = sectionByTitle('产物与自动检查');
    expect(artifactSection.textContent).toContain('上传开发智能体交付的领域包压缩包');
    expect(artifactSection.textContent).toContain('顶层不要多套一层目录');
    expect(artifactSection.textContent).toContain('重复提交同一批内容时用同一个编号');
    expect([...artifactSection.querySelectorAll<HTMLButtonElement>('button')]
      .some((b) => b.textContent?.trim() === '自动检查（能否安装）')).toBe(true);
    expect(artifactSection.textContent).not.toContain('契约校验（P0）');

    // 交付前检查：标题 / 说明 / 结果文案中文化
    const gatesSection = sectionByTitle('交付前检查');
    expect(gatesSection.textContent).toContain('检查能否进入发布：领域选型、结构设计、本体构建、推理验证、安装接入、总结回流六件事');
    const runGates = [...gatesSection.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim() === '运行交付前检查（只读）')!;
    await act(async () => { runGates.click(); });
    await flush();
    expect(gatesSection.textContent).toContain('能否进入发布：是');
    expect(gatesSection.textContent).not.toContain('是否满足进入人工审核的条件');
    expect(gatesSection.textContent).toContain('自动通过 2 · 不通过 1 · 待人工确认 1');
    expect(drawer.textContent).toContain('交付前检查完成（需要人判断的项会标为「待人工确认」）');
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
      .find((b) => b.textContent?.trim() === '批准 approve')!;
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
      '访问凭证', '任务包与开发提示', '产物与自动检查', '交付前检查', '人工审核',
      '发布版本与版本生命周期', '时间线', '项目操作',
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
      .find((b) => b.textContent?.trim() === '批准 approve')!;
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
      .find((b) => b.textContent?.trim() === '批准 approve')!;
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

    // 同一次打开内手动切到目标后保存（触发 refresh），阶段不跳回
    await openStage(drawer, '目标');
    const saveBtn = [...drawer.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim() === '保存项目目标')!;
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

    // 「让智能体补全项目目标」产出短指令 / 凭证复用交接阶段 / MCP 端点与工具名
    const backfillBtn = [...drawer.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim() === '让智能体补全项目目标')!;
    await act(async () => { backfillBtn.click(); });
    const panel = drawer.querySelector<HTMLElement>('.domain-backfill-panel')!;
    expect(panel).toBeTruthy();
    expect(panel.getAttribute('aria-label')).toBe('让智能体补全项目目标');
    expect(panel.textContent).toContain('短指令');
    expect(panel.textContent).toContain('读资料要有出处');
    expect(panel.textContent).toContain('domain_project_brief_update');
    expect(panel.textContent).toContain('http://127.0.0.1:9000/mcp/project');
    for (const tool of ['domain_project_context', 'domain_project_materials', 'domain_project_material_read', 'domain_project_brief_update']) {
      expect(panel.textContent).toContain(tool);
    }
    expect(panel.textContent).toContain('尚未签发 AGENT_TOKEN');
    // 不在补全动作里嵌入 ADMIN 签发：没有签发按钮
    expect([...panel.querySelectorAll<HTMLButtonElement>('button')].some((b) => b.textContent?.includes('签发'))).toBe(false);

    // 去交接阶段用现有入口签发，再回目标阶段看到明文
    await act(async () => {
      [...panel.querySelectorAll<HTMLButtonElement>('button')].find((b) => b.textContent?.trim() === '去交接阶段')!.click();
    });
    await flush();
    expect(activeStageLabel(drawer)).toBe('交接');
    const issueBtn = [...drawer.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim() === '签发 AGENT_TOKEN')!;
    await act(async () => { issueBtn.click(); });
    await flush();
    expect(drawer.textContent).toContain('oa_agent_plain_708');
    await openStage(drawer, '目标');
    expect(drawer.querySelector('.domain-backfill-panel')?.textContent).toContain('oa_agent_plain_708');
    const copyAll = [...drawer.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim() === '复制交给智能体的内容')!;
    await act(async () => { copyAll.click(); });
    const copied = (navigator.clipboard.writeText as unknown as { mock: { calls: string[][] } }).mock.calls.at(-1)?.[0] || '';
    expect(copied).toContain('oa_agent_plain_708');
    expect(copied).toContain('domain_project_brief_update');
    expect(copied).toContain('http://127.0.0.1:9000/mcp/project');
    expect(copied).toContain('已锁定、不要修改：典型问题');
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
