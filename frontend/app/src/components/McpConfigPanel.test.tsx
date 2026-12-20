import { act } from 'react';
import { createRoot } from 'react-dom/client';
import type { Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { AgentsResponse, DomainGuide, McpSyncStatus } from '../api/client';
import McpConfigPanel from './McpConfigPanel';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const GUIDE: DomainGuide = {
  domain: 'agent_task',
  display_name: '智能体任务编排',
  mode: 'domain',
  loaded_at: '2026-12-16T00:00:00+00:00',
  guide_version: '1',
  contract_ok: true,
  profile: {
    display_name: '智能体任务编排',
    summary: '测试用领域',
    scenarios: [],
    covers: [],
    not_covers: [],
    capability_notes: {},
    constraints: [],
    examples: [],
    integrations: ['REST：只读能力查询端点'],
  },
  runtime: {
    query_kinds: [],
    apply_kinds: [],
    declared_capabilities: [],
    other_capabilities: [],
    entity_schema: {
      creatable: true,
      class: 'Task',
      id_field: 'name',
      label_field: null,
      fields: [
        { name: 'name', property: 'name', kind: 'literal', type: 'str', many: false, required: true },
        { name: 'owner', property: 'assigned_to', kind: 'node', type: 'Agent', many: false, required: false },
      ],
      example_payload: { name: '示例任务', owner: 'dev_agent' },
      create_endpoint: 'POST /api/domains/current/entities',
    },
    ontology: 'agent_task_ontology.owl',
    ontology_display: 'agent_task_ontology.owl',
    mcp: {
      transport: 'streamable-http',
      url: 'http://127.0.0.1:9000/mcp/ontology',
      cq_url: 'http://127.0.0.1:9000/mcp/cq',
      domain: 'agent_task',
      port: 9000,
      start_command: '.venv/bin/python mcp/mcp_server.py --domain agent_task --port 9000',
      stdio_command: '.venv/bin/python mcp/mcp_server.py --domain agent_task --transport stdio',
    },
    counts: { triples: 100, asserted: 80, inferred: 20, classes: 5, individuals: 9 },
    rules: null,
    graph_groups: [],
    individuals: [],
  },
  reconcile: {
    notes_without_capability: [],
    capabilities_without_note: [],
    unavailable_examples: [],
  },
  examples: [],
};

const AGENTS: AgentsResponse = {
  version: 2,
  domain: 'agent_task',
  display_name: '智能体任务编排',
  imported: false,
  generated_at: '2026-12-16T00:00:00+00:00',
  replayable: true,
  empty: false,
  summary: {
    events: {
      agent_total: 0,
      named: 0,
      anonymous: 0,
      anonymous_ratio: null,
      anonymous_ratio_display: '—',
      hidden_human: 0,
      hidden_other: 0,
      recent_at: null,
      recent_at_display: '—',
    },
    connections: {
      clients: 0,
      production_clients: 0,
      idle_clients: 0,
      total: 0,
      tool_calls: 0,
      write_actions: 0,
      hidden_clients: 0,
      hidden_total: 0,
      recent_at: null,
      recent_at_display: '—',
    },
    other_channels: { connections: 0, tool_calls: 0, write_actions: 0, by_domain: [] },
  },
  human: {
    events: 0,
    recent_at: null,
    recent_at_display: '—',
    note: 'human 留痕默认隐藏。',
  },
  cards: [],
  clients: [],
  project_development: {
    unavailable: false,
    role_labels: {
      knowledge: '知识获取', modeling: '本体建模', evidence: '证据整理',
      quality: '质检/复核', question: '出题官', training: '训练管家',
    },
    projects: 1,
    active: 1,
    agents: 1,
    submissions: 18,
    recent_at: '2026-12-20T01:10:00+00:00',
    items: [{
      id: 'proj_1',
      name: '合同解析',
      package_name: 'contract-parse',
      status: 'needs_fix',
      team_template: 'light',
      team_template_label: '轻量',
      agents: 1,
      roles: ['knowledge', 'modeling', 'evidence', 'quality', 'question', 'training'],
      roles_merged: true,
      team_agents: [{
        agent_id: 'team_9213b7c8-agent-1',
        roles: ['knowledge', 'modeling', 'evidence', 'quality', 'question', 'training'],
      }],
      tokens_issued: 0,
      submissions: 18,
      last_submission_at: '2026-12-20T01:00:00+00:00',
      submitter: 'agent:proj_fea3b17273',
      submitter_bound: false,
      last_validation: { at: '2026-12-20T01:05:00+00:00', result: 'failed', artifact_seq: 18, message: '包名不合法' },
      last_activity: '2026-12-20T01:10:00+00:00',
    }],
  },
  roles: [],
  actor_convention: '写工具 actor 用小写字母开头。',
  mcp: {
    transport: 'streamable-http',
    url: 'http://127.0.0.1:9000/mcp/ontology',
    cq_url: 'http://127.0.0.1:9000/mcp/cq',
    domain: 'agent_task',
    port: 9000,
    start_command: '.venv/bin/python mcp/mcp_server.py --domain agent_task --port 9000',
    stdio_command: '.venv/bin/python mcp/mcp_server.py --domain agent_task --transport stdio',
  },
  wizard: {
    steps: [{
      id: 'connect',
      order: 1,
      title: '复制 MCP 配置',
      description: '先复制 MCP 配置并写入客户端。',
      actor_convention: '写工具 actor 用小写字母开头。',
    }],
  },
};

const MCP_SYNC_MISMATCH: McpSyncStatus = {
  running: true,
  synced: false,
  api_domain: 'agent_task',
  mcp_domain: 'imported',
  tools: 15,
  domain_tools: 0,
  reason: 'MCP 仍是旧领域',
};

function jsonRes(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: status >= 200 && status < 300 ? 'OK' : 'Error',
    json: async () => body,
  } as unknown as Response;
}

let root: Root | null = null;
let container: HTMLDivElement | null = null;

const flush = async () => {
  await act(async () => {
    await Promise.resolve();
    await new Promise((resolve) => { setTimeout(resolve, 0); });
  });
};

function stubAgents() {
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input);
    if (url.endsWith('/api/agents')) return jsonRes(AGENTS);
    if (url.includes('/api/domains/current/capability-cards')) {
      return jsonRes({ version: 1, cards: [], count: 0 });
    }
    throw new Error(`unexpected fetch ${url}`);
  }));
}

function renderPanel(guide: DomainGuide | null = GUIDE, mcpSync: McpSyncStatus | null = null, onSyncMcp?: () => void) {
  act(() => {
    root!.render(
      <McpConfigPanel
        guide={guide}
        loading={false}
        error={null}
        mcpSync={mcpSync}
        onSyncMcp={onSyncMcp}
      />,
    );
  });
}

beforeEach(() => {
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
  stubAgents();
});

afterEach(() => {
  act(() => { root?.unmount(); });
  container?.remove();
  container = null;
  root = null;
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('接入 › MCP 配置（#637 全站唯一完整配置）', () => {
  it('展示领域展示名、完整 HTTP / stdio 配置、工具清单与同步状态；不一致时可立即同步', async () => {
    const onSync = vi.fn();
    renderPanel(GUIDE, MCP_SYNC_MISMATCH, onSync);
    await flush();

    const card = container!.querySelector('.mcp-config-card')!;
    expect(card.textContent).toContain('智能体任务编排');
    expect(card.textContent).toContain('当前领域的 MCP 配置');
    expect(card.textContent).not.toContain('唯一配置入口');
    expect(card.textContent).toContain('REST：只读能力查询端点');
    expect(card.textContent).toContain('MCP 当前领域：imported');
    expect(card.textContent).toContain('工具 15 个');
    expect(card.textContent).toContain('MCP 仍指向 imported，页面是 智能体任务编排（agent_task）');

    const fullConfigButtons = [...container!.querySelectorAll('button')]
      .filter((button) => button.getAttribute('aria-label') === '复制MCP 客户端完整配置');
    expect(fullConfigButtons).toHaveLength(1);
    const fullBlock = fullConfigButtons[0].closest('.code-block')!;
    expect(fullBlock.querySelector('pre')?.textContent).toContain('mcpServers');
    expect(fullBlock.querySelector('pre')?.textContent).toContain('ontology-agent-demo-cq');
    expect(fullBlock.querySelector('pre')?.textContent).toContain('/mcp/ontology');
    expect(fullBlock.querySelector('pre')?.textContent).toContain('/mcp/cq');
    expect(fullBlock.querySelector('pre')?.textContent).not.toContain('/mcp/project');
    expect(container!.querySelector('button[aria-label="复制stdio 客户端配置"]')).toBeTruthy();
    expect(container!.querySelector('button[aria-label="复制MCP 启动命令"]')).toBeTruthy();
    expect(container!.querySelector('button[aria-label="复制stdio 启动命令"]')).toBeTruthy();

    expect(card.textContent).toContain('materials_list');
    expect(card.textContent).toContain('ontology_advice_submit');

    const sync = [...card!.querySelectorAll<HTMLButtonElement>('.mcp-sync-action')]
      .find((button) => button.textContent === '立即同步')!;
    await act(async () => { sync.click(); });
    expect(onSync).toHaveBeenCalledTimes(1);
  });

  it('#539 可写领域实体字段表与最小 curl 在 MCP 配置页呈现，默认不落盘', async () => {
    renderPanel();
    await flush();

    const card = container!.querySelector('.mcp-config-card')!;
    expect(card.textContent).toContain('用接口新建实体：字段怎么填');
    expect(card.textContent).toContain('当前领域可写');
    const table = card.querySelector('.mcp-entity-table')!;
    expect(table).toBeTruthy();
    expect(table.textContent).toContain('name');
    expect(table.textContent).toContain('（主键）');
    expect(table.textContent).toContain('个体引用');
    expect(table.textContent).toContain('assigned_to');

    const entityCurl = [...card.querySelectorAll('.code-block pre')]
      .map((pre) => pre.textContent ?? '')
      .find((text) => text.includes('/api/domains/current/entities'))!;
    expect(entityCurl).toContain('示例任务');
    expect(entityCurl).toContain('dev_agent');
    const entityCopy = [...card.querySelectorAll('button')]
      .find((button) => button.getAttribute('aria-label') === '复制示例 curl')!;
    const entityBlock = entityCopy.closest('.code-block')!;
    expect(entityBlock.querySelector('.guide-code-note')?.textContent).toContain('默认不落盘');
    expect(entityBlock.querySelector('pre')?.textContent ?? '').not.toContain('persist');
  });

  it('#539 只读领域只说明原因与可用写入口，不渲染字段表与示例 curl', async () => {
    const readonly: DomainGuide = {
      ...GUIDE,
      runtime: {
        ...GUIDE.runtime,
        entity_schema: {
          creatable: false,
          reason: {
            code: 'no_entity_schema',
            message: '当前领域未声明实体创建形状',
            why: '只读领域没有 write 能力。',
          },
          available: { capabilities: ['classes'], write_paths: [], hints: [] },
        },
      },
    };
    renderPanel(readonly);
    await flush();

    const card = container!.querySelector('.mcp-config-card')!;
    expect(card.textContent).toContain('当前领域未声明实体创建形状');
    expect(card.textContent).toContain('只读领域没有 write 能力。');
    expect(card.textContent).toContain('当前没有写入口');
    expect(card.querySelector('.mcp-entity-table')).toBeNull();
    expect([...card.querySelectorAll('button')]
      .some((button) => button.getAttribute('aria-label') === '复制示例 curl')).toBe(false);
  });

  it('实体 schema 缺失时如实说明', async () => {
    const missing: DomainGuide = {
      ...GUIDE,
      runtime: { ...GUIDE.runtime, entity_schema: null },
    };
    renderPanel(missing);
    await flush();
    expect(container!.querySelector('.mcp-entity-missing')?.textContent)
      .toContain('该包未提供实体 schema');
  });

  it('内嵌接入向导第一步只给指针，不再重复渲染完整 MCP 配置', async () => {
    renderPanel();
    await flush();

    const wizard = container!.querySelector('.mcp-wizard-card')!;
    expect(wizard).toBeTruthy();
    expect(wizard.querySelector('.wizard-compact-pointer')?.textContent)
      .toContain('MCP 端点、客户端配置与启动命令见上方「MCP 配置」区');
    expect(wizard.textContent).not.toContain('mcpServers');
    expect(wizard.querySelectorAll('.code-block')).toHaveLength(0);
    expect(wizard.textContent).toContain('actor 命名约定');
  });
});


describe('#725 MCP 配置页项目开发通道只读区块', () => {
  it('两张配置卡之后、工具清单之前渲染项目通道；只含地址、不签发不展示令牌', async () => {
    renderPanel();
    await flush();

    const card = container!.querySelector('.mcp-config-card')!;
    const section = card.querySelector('#project-channel')!;
    expect(section).toBeTruthy();
    expect(section.textContent).toContain('项目开发通道（/mcp/project）');
    expect(section.textContent).toContain('上面的通用配置只覆盖当前领域的训练通道；项目开发通道按项目独立，按项目级 AGENT_TOKEN 鉴权，不在通用配置里。');
    expect(section.textContent).toContain('http://localhost:9000/mcp/project');
    expect(section.textContent).toContain('ontology-project');
    expect(section.textContent).toContain('完整配置与 AGENT_TOKEN 签发在领域中心 → 项目 → 交接；本页不签发、不展示令牌');
    expect(section.textContent).toContain('合同解析');
    expect(section.textContent).toContain('待修复');
    expect(section.textContent).toContain('项目 token 0 个');
    expect(section.textContent).toContain('尚未签发项目 token，智能体还不能通过该通道写入');
    expect(section.querySelector('a[href="#/domains/projects"]')?.textContent).toBe('打开项目');
    // 位置：配置卡之后、工具清单之前
    const toolsHead = [...card.querySelectorAll('h4')]
      .find((head) => head.textContent === 'MCP 工具清单')!;
    expect(section.compareDocumentPosition(toolsHead) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    // 不出现 token 值；不提供签发 / 吊销按钮
    expect(card.textContent).not.toContain('oa_agent_');
    expect([...section.querySelectorAll('button')].map((btn) => btn.textContent?.trim()))
      .not.toContain('签发 AGENT_TOKEN');
    expect(section.querySelector('button[aria-label*="令牌"]')).toBeNull();
    // 通用完整配置仍不含 /mcp/project
    const fullButtons = [...card.querySelectorAll('button')]
      .filter((button) => button.getAttribute('aria-label') === '复制MCP 客户端完整配置');
    expect(fullButtons).toHaveLength(1);
    expect(fullButtons[0].closest('.code-block')?.querySelector('pre')?.textContent)
      .not.toContain('/mcp/project');
  });

  it('项目开发数据不可用时只降级该区块，上方配置与工具清单不受影响', async () => {
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith('/api/agents')) {
        return jsonRes({
          ...AGENTS,
          project_development: {
            unavailable: true,
            role_labels: {},
            projects: 0,
            active: 0,
            agents: 0,
            submissions: 0,
            recent_at: null,
            items: [],
          },
        });
      }
      if (url.includes('/api/domains/current/capability-cards')) {
        return jsonRes({ version: 1, cards: [], count: 0 });
      }
      throw new Error(`unexpected fetch ${url}`);
    }));
    renderPanel();
    await flush();

    const card = container!.querySelector('.mcp-config-card')!;
    expect(card.querySelector('#project-channel')?.textContent).toContain('项目开发数据暂不可用');
    expect(card.textContent).toContain('当前领域的 MCP 配置');
    expect(card.textContent).toContain('MCP 工具清单');
    const fullButtons = [...card.querySelectorAll('button')]
      .filter((button) => button.getAttribute('aria-label') === '复制MCP 客户端完整配置');
    expect(fullButtons).toHaveLength(1);
  });
});
