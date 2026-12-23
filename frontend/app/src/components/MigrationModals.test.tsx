import { act } from 'react';
import type { ComponentProps } from 'react';
import { createRoot } from 'react-dom/client';
import type { Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import DomainsPage from './DomainsPage';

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
});

afterEach(() => {
  act(() => { root?.unmount(); });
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
  }],
  mode: 'domain',
  name: 'agent_task',
  ontology: 'agent_task_ontology.owl',
};

const DOMAIN_DETAIL = {
  name: 'agent_task',
  display_name: '智能体任务编排',
  identity: {
    name: 'agent_task', display_name: '智能体任务编排', version: '0.1.0',
    source: 'project:proj_1', checksum: 'abc', owner_project_id: 'proj_1',
    current_release: '1.0.0', updated_at: '2026-12-18T02:00:00+00:00',
    capabilities_count: 1, cq_coverage: { cases: 5, suite: 'agent_task' },
    last_validated_at: '2026-12-18T01:00:00+00:00',
  },
  health: { ok: true, drift: false, contract: { ok: true } },
  content: { files: ['__init__.py', 'guide.json'], file_count: 2, onto_file: 'x.owl', capabilities: ['graph_export'], cq_coverage: { cases: 5 } },
  releases: [{ version: '1.0.0', status: 'current', installed: true, created_at: '2026-12-17T00:00:00+00:00', checksum: 'abc', artifact_seq: 1, package_zip_exists: true }],
  guide: { display_name: '智能体任务编排' },
  materials: { materials_id: 'sha256:m1', runtime_materials_id: 'sha256:m1', release_materials_id: 'sha256:m1', release_version: '1.0.0', count: 0, files: [] },
  audit: [],
};

const LOCAL_AUTH = { mode: 'local', token_required: false, admin_token_configured: false, remote_mode: false };

describe('#770 完整迁移包入口与弹窗', () => {
  it('页头仅管理员可见「导入完整迁移包」；选择 → 预检（自动识别与冲突）→ 确认覆盖 → 还原并生效', async () => {
    const onWorkspaceChanged = vi.fn();
    const calls: Array<{ preflight: string | null; confirm: string | null; file: unknown }> = [];
    stubApi([
      { match: (url) => url.endsWith('/api/domains'), reply: () => DOMAIN_INFO },
      { match: (url) => url.endsWith('/api/auth/status'), reply: () => LOCAL_AUTH },
      {
        match: (url, init) => url.endsWith('/api/migration/import-bundle') && init?.method === 'POST',
        reply: (_url, init) => {
          const form = init?.body as FormData;
          const preflight = form.get('preflight');
          calls.push({
            preflight: preflight == null ? null : String(preflight),
            confirm: form.get('confirm_overwrite') == null ? null : String(form.get('confirm_overwrite')),
            file: form.get('file'),
          });
          if (preflight === 'true') {
            return {
              preflight: true,
              kind: 'domain-bundle',
              id: 'agent_task',
              package_name: 'agent_task',
              display_name: '智能体任务编排',
              workspace_files: 4,
              package_files: 6,
              not_included: ['metrics.jsonl'],
              assets: { cq_cases: 2, extraction_drafts: 3, proposals: 1, training_log_lines: 2, metrics_lines: 0, runs: 1 },
              conflict: { exists: true, name: 'agent_task', message: '目标环境已存在同名领域包：agent_task' },
              restore: { activates_domain: true, switches_current_workspace: true },
            };
          }
          return {
            preflight: false,
            status: 'ok',
            kind: 'domain-bundle',
            id: 'agent_task',
            package_name: 'agent_task',
            display_name: '智能体任务编排',
            restored_files: 10,
            not_included: ['metrics.jsonl'],
            assets: { cq_cases: 2, extraction_drafts: 3, proposals: 1, training_log_lines: 2, metrics_lines: 0, runs: 1 },
            overwritten: true,
            activated: true,
          };
        },
      },
    ]);
    await render({ onWorkspaceChanged });
    const headerBtn = [...container!.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim() === '导入完整迁移包')!;
    expect(headerBtn).toBeTruthy();
    await act(async () => { headerBtn.click(); });
    await flush();
    const modal = container!.querySelector<HTMLElement>('[aria-label="导入完整迁移包"]')!;
    expect(modal).toBeTruthy();
    expect(modal.textContent).toContain('1 选择迁移包');
    expect(modal.textContent).toContain('2 预检与确认');
    expect(modal.textContent).toContain('3 还原并生效');
    // 未选文件时预检按钮禁用
    const preflightBtn = [...modal.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.includes('预检'))!;
    expect(preflightBtn.disabled).toBe(true);
    const input = modal.querySelector<HTMLInputElement>('input[type="file"]')!;
    const file = new File(['zip-bytes'], 'bundle.zip', { type: 'application/zip' });
    Object.defineProperty(input, 'files', { value: [file], configurable: true });
    await act(async () => { input.dispatchEvent(new Event('change', { bubbles: true })); });
    await act(async () => { preflightBtn.click(); });
    await flush();
    expect(calls).toHaveLength(1);
    expect(calls[0].preflight).toBe('true');
    expect(calls[0].file).toBeTruthy();
    // 预检报告：识别类型、包含项 / 未包含项、冲突需确认
    const confirmText = modal.textContent || '';
    expect(confirmText).toContain('已安装领域包迁移包');
    expect(confirmText).toContain('智能体任务编排');
    expect(confirmText).toContain('未包含的可选项');
    expect(confirmText).toContain('指标记录');
    expect(confirmText).toContain('题目 2 道');
    expect(confirmText).toContain('目标环境已存在同名领域包');
    expect(confirmText).not.toContain('metrics.jsonl');
    const importBtn = [...modal.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim() === '还原并生效')!;
    expect(importBtn.disabled).toBe(true);
    const overwrite = modal.querySelector<HTMLInputElement>('.migration-overwrite input[type="checkbox"]')!;
    await act(async () => { overwrite.click(); });
    expect(importBtn.disabled).toBe(false);
    await act(async () => { importBtn.click(); });
    await flush();
    expect(calls).toHaveLength(2);
    expect(calls[1].preflight).toBeNull();
    expect(calls[1].confirm).toBe('true');
    expect(onWorkspaceChanged).toHaveBeenCalled();
    const doneText = modal.textContent || '';
    expect(doneText).toContain('导入完成');
    expect(doneText).toContain('已安装并成为当前生效领域');
    expect(doneText).toContain('还原文件数');
    expect(doneText).toContain('已覆盖目标环境的同名对象');
    await act(async () => {
      [...modal.querySelectorAll<HTMLButtonElement>('button')]
        .find((b) => b.textContent?.trim() === '完成')!.click();
    });
    expect(container!.querySelector('[aria-label="导入完整迁移包"]')).toBeFalsy();
  });

  it('非管理员不渲染页头导入入口', async () => {
    stubApi([
      { match: (url) => url.endsWith('/api/domains'), reply: () => DOMAIN_INFO },
      { match: (url) => url.endsWith('/api/auth/status'), reply: () => ({ mode: 'token', token_required: true, admin_token_configured: true, remote_mode: true }) },
    ]);
    await render();
    const labels = [...container!.querySelectorAll<HTMLButtonElement>('button')].map((b) => b.textContent?.trim());
    expect(labels).not.toContain('导入完整迁移包');
    expect(labels).toContain('安装领域包');
  });

  it('导入预检异常展示包损坏提示与处理建议', async () => {
    stubApi([
      { match: (url) => url.endsWith('/api/domains'), reply: () => DOMAIN_INFO },
      { match: (url) => url.endsWith('/api/auth/status'), reply: () => LOCAL_AUTH },
      {
        match: (url, init) => url.endsWith('/api/migration/import-bundle') && init?.method === 'POST',
        reply: () => jsonResponse({
          detail: {
            code: 'BUNDLE_CHECKSUM_MISMATCH',
            message: '文件校验和不一致：workspace/cq_set.json',
            fix: '迁移包可能已损坏，请在源环境重新导出后重试。',
          },
        }, 400),
      },
    ]);
    await render();
    await act(async () => {
      [...container!.querySelectorAll<HTMLButtonElement>('button')]
        .find((b) => b.textContent?.trim() === '导入完整迁移包')!.click();
    });
    await flush();
    const modal = container!.querySelector<HTMLElement>('[aria-label="导入完整迁移包"]')!;
    const input = modal.querySelector<HTMLInputElement>('input[type="file"]')!;
    const file = new File(['bad'], 'bad.zip', { type: 'application/zip' });
    Object.defineProperty(input, 'files', { value: [file], configurable: true });
    await act(async () => { input.dispatchEvent(new Event('change', { bubbles: true })); });
    const preflightBtn = [...modal.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.includes('预检'))!;
    await act(async () => { preflightBtn.click(); });
    await flush();
    expect(modal.querySelector('[role="alert"]')?.textContent).toContain('迁移包内容校验不一致');
    expect(modal.textContent).toContain('处理建议：迁移包可能已损坏，请在源环境重新导出后重试。');
    expect(modal.textContent).not.toContain('BUNDLE_');
    expect(modal.textContent).not.toContain('cq_set.json');
  });

  it('已安装详情抽屉提供「导出完整迁移包」与对照说明，弹窗可裁剪指标 / 回归', async () => {
    stubApi([
      { match: (url) => url.endsWith('/api/domains'), reply: () => DOMAIN_INFO },
      { match: (url) => url.endsWith('/api/domains/agent_task'), reply: () => DOMAIN_DETAIL },
      { match: (url) => url.endsWith('/api/auth/status'), reply: () => LOCAL_AUTH },
    ]);
    await render();
    await act(async () => { container!.querySelector<HTMLTableRowElement>('tbody tr')!.click(); });
    await flush();
    const drawer = container!.querySelector<HTMLElement>('.domain-drawer')!;
    expect(drawer.textContent).toContain('导出完整迁移包');
    expect(drawer.textContent).toContain('『导出』只给当前本体文件；『导出完整迁移包』连题目、资料、抽取条目、建议与训练记录一起打包');
    const exportBtn = [...drawer.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim() === '导出完整迁移包')!;
    expect(exportBtn.disabled).toBe(false);
    await act(async () => { exportBtn.click(); });
    await flush();
    const modal = container!.querySelector<HTMLElement>('[aria-label="导出完整迁移包"]')!;
    expect(modal).toBeTruthy();
    const hook = modal.querySelector<HTMLAnchorElement>('[data-testid="migration-export-download"]')!;
    expect(hook.getAttribute('href')).toBe('/api/domains/agent_task/export-bundle?include_metrics=true&include_runs=true');
    expect(modal.textContent).toContain('资产清单');
    expect(modal.textContent).toContain('不包含项与还原形态');
    expect(modal.textContent).toContain('成为当前生效领域');
    expect(modal.textContent).toContain('指标记录');
    expect(modal.textContent).not.toContain('metrics.jsonl');
    const boxes = [...modal.querySelectorAll<HTMLInputElement>('input[type="checkbox"]')];
    expect(boxes).toHaveLength(2);
    await act(async () => { boxes[0].click(); });
    expect(hook.getAttribute('href')).toBe('/api/domains/agent_task/export-bundle?include_metrics=false&include_runs=true');
    await act(async () => { boxes[1].click(); });
    expect(hook.getAttribute('href')).toBe('/api/domains/agent_task/export-bundle?include_metrics=false&include_runs=false');
  });

  it('导入本体行内「更多」增加导出完整迁移包与说明，弹窗按导入本体还原形态提示', async () => {
    const list = [{
      id: 'w1', display_name: '合同解析', original_filename: '合同解析.owl', imported_at: '2026-12-18T00:00:00+00:00',
      source_type: 'upload', source_category: 'business', content_hash: 'sha256:h1', current_content_hash: 'sha256:h1',
      current: false, source_deleted: false, source_bytes: 10, cq_cases: 2, runs: 1,
      audit_lines: 1, metrics_lines: 1, training_log_lines: 1,
    }];
    stubApi([
      { match: (url) => url.endsWith('/api/ontology/workspaces'), reply: () => ({ current: null, workspaces: list }) },
      { match: (url) => url.endsWith('/api/auth/status'), reply: () => LOCAL_AUTH },
    ]);
    await render({ active: 'domains-imported' });
    const menu = container!.querySelector<HTMLElement>('tbody tr[data-primary="true"] .domain-row-more-menu')!;
    expect(menu.textContent).toContain('导出源文件');
    expect(menu.textContent).toContain('导出完整迁移包');
    expect(menu.textContent).toContain('导出源文件只给本体；导出完整迁移包连 CQ、训练记录一起带走。导入的本体没有资料区，需要连资料迁移请先转为领域包项目');
    const bundleBtn = [...menu.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim() === '导出完整迁移包')!;
    expect(bundleBtn.disabled).toBe(false);
    await act(async () => { bundleBtn.click(); });
    await flush();
    const modal = container!.querySelector<HTMLElement>('[aria-label="导出完整迁移包"]')!;
    const hook = modal.querySelector<HTMLAnchorElement>('[data-testid="migration-export-download"]')!;
    expect(hook.getAttribute('href')).toBe('/api/ontology/workspaces/w1/export-bundle?include_metrics=true&include_runs=true');
    expect(modal.textContent).toContain('不自动切换当前工作区');
    expect(modal.textContent).toContain('导入的本体没有资料区');
  });
});
