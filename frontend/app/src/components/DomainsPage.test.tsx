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
    for (const title of ['Brief', '任务包与开发提示', 'AGENT_TOKEN', '版本 / 产物', '人工审核', 'Release 与安装 / 版本生命周期', '项目来源', '时间线']) {
      expect(drawer.textContent).toContain(title);
    }
    expect(drawer.textContent).toContain('缺少 __init__.py');
    expect(drawer.textContent).toContain('补 __init__.py');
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

  it('契约与模板：展示开发提示 / _minimal 下载 / 兼容矩阵与 P0 边界，复制按钮工作', async () => {
    stubApi([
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
    await render({ active: 'domains-contracts' });
    expect(container!.textContent).toContain('P0 只做契约校验');
    expect(container!.textContent).toContain('开发提示：P0 只做契约校验');
    expect(container!.textContent).not.toContain('domain check --all');
    const download = container!.querySelector<HTMLAnchorElement>('a[download="_minimal.zip"]')!;
    expect(download.getAttribute('href')).toBe('/api/authoring/templates/_minimal');
    expect(container!.textContent).toContain('领域包契约');
    const copy = [...container!.querySelectorAll<HTMLButtonElement>('button')].find((b) => b.textContent?.trim() === '复制开发提示')!;
    await act(async () => { copy.click(); });
    await flush();
    expect(navigator.clipboard.writeText).toHaveBeenCalledWith('开发提示：P0 只做契约校验');
    expect(container!.textContent).toContain('内容已复制');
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
        reply: () => ({ installed: true, ok: true, name: 'demo', release_version: '1.0.0', checksum: 'cs', backup_id: 'bk-1', mcp_sync: { synced: false, error: 'MCP 未运行' } }),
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

    // 重新校验返回 installable → 可批准并安装
    await clickButton('重新校验');
    expect(container!.querySelector('.domain-install-report')?.textContent).toContain('installable');
    await clickButton('批准并安装');
    expect(container!.textContent).toContain('安装成功：1.0.0');
    expect(container!.textContent).toContain('bk-1');
    expect(container!.textContent).toContain('checksum');
    expect(onInstalled).toHaveBeenCalled();
    const urls = fetchMock.mock.calls.map((call) => `${String(call[0])} ${(call[1] as RequestInit | undefined)?.method || 'GET'}`);
    expect(urls.some((u) => u.includes('/api/domain-projects proj') || (u.includes('/api/domain-projects') && u.endsWith('POST')))).toBe(true);
    expect(urls.some((u) => u.includes('/releases/1.0.0/install') && u.endsWith('POST'))).toBe(true);
  });

  it('#686 新建项目向导可选择上传资料 / 从当前领域引用，项目详情「资料」Tab 支持正文 / 上传 / 引用 / Brief 引用 / 证据跳转', async () => {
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
    // 人工审核区显示证据并可跳到项目资料正文
    const jump = [...drawer.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim() === '查看资料正文')!;
    expect(jump).toBeTruthy();
    await act(async () => { jump.click(); });
    await flush();
    expect(fetchMock.mock.calls.some((call) => String(call[0]).includes('/materials/mat_0001/content'))).toBe(true);
    expect(drawer.querySelector('.domain-material-content')?.textContent).toContain('制度正文内容');

    // 资料 Tab：清单 / 来源 / Brief 引用 / 正文
    const materialsTab = [...drawer.querySelectorAll<HTMLButtonElement>('.domain-drawer-tabs button')]
      .find((b) => b.textContent?.includes('资料（1）'))!;
    expect(materialsTab.getAttribute('aria-selected')).toBe('true');
    expect(drawer.textContent).toContain('sha256:m1');
    expect(drawer.textContent).toContain('当前领域 agent_task / mat_0001');
    expect(drawer.textContent).toContain('Brief 引用：mat_0001');

    // 移出 / 加入 Brief 引用 → PATCH brief.materials
    const toggleRef = [...drawer.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim() === '移出 Brief 引用')!;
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

