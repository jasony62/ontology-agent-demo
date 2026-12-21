import { act } from 'react';
import { createRoot } from 'react-dom/client';
import type { Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type {
  AgentCard,
  AgentClient,
  AgentMetric,
  AgentProjectDevelopment,
  AgentRoleDef,
  AgentSessionInfo,
  AgentsResponse,
  CapabilityCard,
  CapabilityCardsResponse,
  HomeActivityResponse,
  HomeStatusResponse,
  McpSyncStatus,
} from '../api/client';
import HomePage from './HomePage';
import AgentsPage from './AgentsPage';

/** React 19 的 act 环境标记 */
(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

// #738：能力地图按 资料 → 抽取 → CQ → 建模 → 质量 → 服务 排序
const CARD_SEEDS: Array<[string, string, string, string, string]> = [
  ['materials-extracts', '资料与原料', 'materials', '资料与原料', 'MD'],
  ['extraction-scoring', '抽取与评分', 'extraction', '抽取与评分', 'guanjia'],
  ['cq-training', '题库与训练', 'cq', '题库与训练', 'chutiguan'],
  ['modeling-advice', '建模与建议', 'modeling', '建模与建议', 'jianmoguan'],
  ['quality-gates', '质量与门禁', 'quality', '质量与门禁', 'AD'],
  ['service-open', '服务与开放', 'service', '服务与开放', 'guanjia'],
];

function makeCard(
  id: string,
  name: string,
  category: string,
  categoryLabel: string,
  role: string,
): CapabilityCard {
  return {
    id,
    name,
    category,
    category_label: categoryLabel,
    title: `教学：${name}`,
    definition: `定义：${name}`,
    inputs: [`${name}输入`],
    outputs: [`${name}产物`],
    acceptance: [`${name}验收口径`],
    responsibility: {
      human: `${name}人工职责`,
      agent: `${name}智能体职责`,
    },
    entrance: {
      human: `人入口：${name}`,
      agent: `智能体入口：${name}`,
    },
    example_prompt: `请执行：${name}示例指令`,
    minimal_sequence: [`${id}_step_a`, `${id}_step_b`],
    roles: [role],
  };
}

const CARDS: CapabilityCard[] = CARD_SEEDS.map((seed) => makeCard(...seed));

const CARDS_RESPONSE: CapabilityCardsResponse = {
  version: 1,
  categories: CARD_SEEDS.map(([id, name, category]) => ({
    category,
    label: name,
    card_id: id,
  })),
  count: CARDS.length,
  cards: CARDS,
};

const HOME: HomeStatusResponse = {
  domain: 'agent_task',
  display_name: '智能体任务领域',
  imported: false,
  generated_at: '2026-12-16T08:00:00+00:00',
  empty: false,
  domain_empty: false,
  quality: { state: 'not_run', label: '未运行', ran_at: null },
  signals: {
    materials: true,
    extracts: true,
    advice: true,
    cq: true,
    sessions: false,
  },
  counts: {
    extracts_pending: 2,
    advice_pending: 1,
    cq_pending: 2,
    materials_failed: 0,
    mcp_unsynced: 1,
    cq_failed: 3,
  },
  badges: [
    {
      key: 'extracts_pending',
      label: '待审原料',
      count: 2,
      href: '#/materials/extracts?status=raw',
      filter: { page: 'materials/extracts', param: 'status', value: 'raw' },
    },
    {
      key: 'advice_pending',
      label: '待决建议',
      count: 1,
      href: '#/ontology/advice?review=pending',
      filter: { page: 'ontology/advice', param: 'review', value: 'pending' },
    },
    {
      key: 'cq_pending',
      label: '待裁定 CQ',
      count: 2,
      href: '#/cq/overview',
      filter: { page: 'cq/overview', param: '', value: '' },
    },
    {
      key: 'materials_failed',
      label: '资料转换失败',
      count: 0,
      href: '#/materials?status=failed',
      filter: { page: 'materials', param: 'status', value: 'failed' },
    },
    {
      key: 'mcp_unsynced',
      label: 'MCP 未同步',
      count: 1,
      href: '#/access/mcp',
      filter: { page: 'access/mcp', param: '', value: '' },
    },
  ],
  references: { materials_total: 4, extracts_total: 2, advice_total: 3, cq_total: 25 },
};

const HOME_ACTIVITY: HomeActivityResponse = {
  domain: 'agent_task',
  display_name: '智能体任务领域',
  generated_at: '2026-12-16T08:00:00+00:00',
  total: 0,
  items: [],
};

const MCP_SYNC: McpSyncStatus = {
  running: true,
  synced: true,
  api_domain: 'agent_task',
  mcp_domain: 'agent_task',
  tools: 12,
  domain_tools: 10,
};

const SESSION: AgentSessionInfo = {
  session_id: 'sess-0001',
  client_name: 'claude-code',
  client_version: '1.0',
  protocol_version: '2025-06-18',
  endpoint: '/mcp/ontology',
  transport: 'streamable-http',
  domain: 'agent_task',
  initialized_at: '2026-12-16T07:00:00+00:00',
  last_seen_at: '2026-12-16T07:30:00+00:00',
  tool_calls: 5,
  write_actions: 1,
  last_tool: 'ontology_advice_shape',
};

function metrics(third: AgentMetric): AgentMetric[] {
  return [
    {
      key: 'recent_at',
      label: '最近落账',
      value: '2026-12-16T08:00:00+00:00',
      display: '2026-12-16 08:00',
      available: true,
      source: 'training_log',
    },
    {
      key: 'trace_total',
      label: '留痕（事件）',
      value: 12,
      display: '12',
      available: true,
      source: 'training_log',
    },
    third,
  ];
}

const THIRD_MISSING: AgentMetric = {
  key: 'regression_pass_rate',
  label: '回归通过率',
  value: null,
  display: '—',
  available: false,
  source: 'cq',
};

const THIRD_ANONYMOUS: AgentMetric = {
  key: 'anonymous_ratio',
  label: '未归因占比',
  value: 0.25,
  display: '25.0%',
  available: true,
  source: 'training_log',
};

function baseCard(patch: Partial<AgentCard> & Pick<AgentCard, 'id' | 'kind' | 'name'>): AgentCard {
  const m = metrics(THIRD_MISSING);
  return {
    identity_kind: patch.kind,
    actor: '',
    actor_type: '',
    role: null,
    role_label: '',
    default_hidden: false,
    hidden_reason: '',
    hidden_group: '',
    metrics: m,
    recent_at: null,
    trace_total: 0,
    third_metric: m[2],
    sources: [],
    capability_cards: [],
    ...patch,
  };
}

const NAMED_AGENT = baseCard({
  id: 'agent:guanjia',
  kind: 'agent',
  identity_kind: 'actor',
  name: '训练管家智能体',
  actor: 'guanjia',
  actor_type: 'agent',
  role: { code: 'guanjia', name: '训练管家', has_agent_card: true, non_delegable: false },
  role_label: '训练管家',
  recent_at: '2026-12-16T08:00:00+00:00',
  trace_total: 12,
  sources: ['training_log', 'advice'],
  capability_cards: ['cq-training'],
});

const MANUAL_CARD = baseCard({
  id: 'manual:guanjia',
  kind: 'manual',
  identity_kind: 'manual',
  name: '手工指令 · guanjia',
  actor: 'guanjia',
  actor_type: 'human',
  hint: '人工直接调用抽取工具留下的原料。',
  sources: ['extraction'],
});

const ANONYMOUS_CARD = baseCard({
  id: 'anonymous',
  kind: 'anonymous',
  identity_kind: 'anonymous',
  name: '匿名通道桶',
  anonymous_events: 2,
  anonymous_ratio: 0.5,
  anonymous_ratio_display: '50%',
  metrics: metrics(THIRD_ANONYMOUS),
  sources: ['training_log'],
});

const EMPTY_CARD = baseCard({
  id: 'empty',
  kind: 'empty',
  identity_kind: 'empty',
  name: '尚未接入智能体',
  message: '尚未接入智能体：从接入向导复制 MCP 配置开始。',
  non_identity: true,
  metrics: [],
  third_metric: THIRD_MISSING,
  sources: ['mcp'],
});

const HIDDEN_HUMAN_CARD = baseCard({
  id: 'hidden:human',
  kind: 'hidden',
  identity_kind: 'human',
  name: 'web',
  actor: 'web',
  default_hidden: true,
  hidden_reason: 'human 留痕默认归并',
  hidden_group: 'human',
  trace_total: 12,
  sources: ['training_log'],
});

function makeClient(
  id: string,
  name: string,
  connections: number,
  extra: Partial<AgentClient> = {},
): AgentClient {
  const sessions = Array.from({ length: connections }, (_, index) => ({
    session_id: `${id}-sess-${index + 1}`,
    initialized_at: '2026-12-16T07:00:00+00:00',
    last_seen_at: '2026-12-16T07:30:00+00:00',
    tool_calls: 0,
    write_actions: 0,
    last_tool: extra.tool_calls ? 'ontology_advice_shape' : '',
    endpoint: '/mcp/ontology',
    domain: 'agent_task',
    transport: 'streamable-http',
    client_version: '1.0',
    protocol_version: '2025-06-18',
  }));
  return {
    id,
    name,
    unsigned: false,
    role: null,
    role_label: '',
    connections,
    tool_calls: 0,
    write_actions: 0,
    production: false,
    last_tool: '',
    first_seen_at: '2026-12-16T07:00:00+00:00',
    last_seen_at: '2026-12-16T07:30:00+00:00',
    endpoints: ['/mcp/ontology'],
    sessions,
    hidden: false,
    hidden_reason: '',
    hidden_group: '',
    ...extra,
  };
}

const CLIENTS: AgentClient[] = [
  makeClient('client:__unsigned__', '未署名客户端', 4, { unsigned: true }),
  makeClient('client:v', 'v', 3),
  makeClient('client:t', 't', 2),
  makeClient('client:check', 'check', 1),
  makeClient('client:probe', 'probe', 1),
  makeClient('client:oa-verify', 'oa-verify', 13, {
    hidden: true,
    hidden_reason: '测试残留（verify-* / test* 等）',
    hidden_group: 'test',
  }),
];

const PROJECT_DEV: AgentProjectDevelopment = {
  unavailable: false,
  role_labels: {
    knowledge: '知识获取',
    modeling: '本体建模',
    evidence: '证据整理',
    quality: '质检/复核',
    question: '出题官',
    training: '训练管家',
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
    last_validation: {
      at: '2026-12-20T01:05:00+00:00',
      result: 'failed',
      artifact_seq: 18,
      message: '包名不合法',
    },
    last_activity: '2026-12-20T01:10:00+00:00',
  }],
};

const ROLES: AgentRoleDef[] = [
  {
    code: 'guanjia', name: '训练管家', aliases: ['guanjia'],
    has_agent_card: true, non_delegable: false,
    capability_cards: ['cq-training', 'service-open'],
    responsibility: '跟踪轮次与回归结果、整理现状与时间线。',
  },
  {
    code: 'MD', name: '知识获取', aliases: ['MD'],
    has_agent_card: true, non_delegable: false,
    capability_cards: ['materials-extracts'],
    responsibility: '收集和整理业务资料。',
  },
  {
    code: 'jianmoguan', name: '建模官', aliases: ['jianmuguan', 'jianmoguan'],
    has_agent_card: true, non_delegable: false,
    capability_cards: ['modeling-advice'],
    responsibility: '提出本体改进建议。',
  },
  {
    code: 'chutiguan', name: '出题官', aliases: ['chutiguan'],
    has_agent_card: true, non_delegable: false,
    capability_cards: ['cq-training'],
    responsibility: '编写 CQ 题与训练轮次。',
  },
  {
    code: 'zhengjuguan', name: '证据官', aliases: ['zhengjuguan'],
    has_agent_card: true, non_delegable: false,
    capability_cards: ['extraction-scoring'],
    responsibility: '整理证据与原料。',
  },
  {
    code: 'AD', name: '断言质检', aliases: ['AD'],
    has_agent_card: true, non_delegable: false,
    capability_cards: ['quality-gates'],
    responsibility: '检查断言与门禁。',
  },
  {
    code: 'AU', name: '裁定放行岗', aliases: ['AU', '裁定放行岗'],
    has_agent_card: false, non_delegable: true,
    capability_cards: [],
    responsibility: '人工裁定放行，不可委托给智能体。',
  },
];

const MCP_CONFIG = {
  transport: 'streamable-http',
  url: 'http://127.0.0.1:9000/mcp/ontology',
  cq_url: 'http://127.0.0.1:9000/mcp/cq',
  domain: 'agent_task',
  port: 9000,
  start_command: '.venv/bin/python mcp/mcp_server.py --domain agent_task --port 9000',
  stdio_command: '.venv/bin/python mcp/mcp_server.py --domain agent_task --transport stdio',
};

const AGENTS: AgentsResponse = {
  version: 2,
  domain: 'agent_task',
  display_name: '智能体任务领域',
  imported: false,
  generated_at: '2026-12-16T08:00:00+00:00',
  replayable: true,
  empty: false,
  summary: {
    events: {
      agent_total: 4,
      named: 2,
      anonymous: 2,
      anonymous_ratio: 0.5,
      anonymous_ratio_display: '50%',
      hidden_human: 12,
      hidden_other: 0,
      recent_at: '2026-12-16T08:00:00+00:00',
      recent_at_display: '2026-12-16 08:00',
    },
    connections: {
      clients: 5,
      production_clients: 0,
      idle_clients: 5,
      total: 11,
      tool_calls: 0,
      write_actions: 0,
      hidden_clients: 1,
      hidden_total: 13,
      recent_at: '2026-12-16T07:30:00+00:00',
      recent_at_display: '2026-12-16 07:30',
    },
    other_channels: {
      connections: 49,
      tool_calls: 67,
      write_actions: 22,
      by_domain: [{ domain: 'project', connections: 49, tool_calls: 67, write_actions: 22 }],
    },
  },
  human: {
    events: 12,
    recent_at: '2026-12-16T07:50:00+00:00',
    recent_at_display: '2026-12-16 07:50',
    note: 'human 留痕默认隐藏；裁定放行岗（AU）的指标挂在这里。',
  },
  cards: [
    NAMED_AGENT,
    MANUAL_CARD,
    ANONYMOUS_CARD,
    HIDDEN_HUMAN_CARD,
  ],
  clients: CLIENTS,
  project_development: PROJECT_DEV,
  roles: ROLES,
  actor_convention: '写工具 actor 用小写字母开头、最长 32 位 [a-z0-9_-]，例如 guanjia / chutiguan。',
  mcp: MCP_CONFIG,
  wizard: {
    steps: [
      {
        id: 'connect',
        order: 1,
        title: '复制 MCP 配置',
        description: '把双端点配置写入外部智能体的 MCP 客户端；actor 按岗位代号命名。',
        mcp: MCP_CONFIG,
        actor_convention: '写工具 actor 用小写字母开头。',
      },
      {
        id: 'verify',
        order: 2,
        title: '连接验证',
        description: '启用 MCP 后客户端会发 initialize；会话登记亮灯即连接成功（不落任务台账）。',
        sessions: [SESSION],
        sessions_count: 11,
        clients: CLIENTS.filter((client) => !client.hidden),
      },
      {
        id: 'first_task',
        order: 3,
        title: '第一单',
        description: '复制一段能力卡示例指令给外部智能体试跑；教学演示不落账、不生成任务实例。',
        example_prompt: '',
        example_prompt_hint: '打开能力卡复制示例指令；产物经既有通道回流，裁定留痕在账本。',
      },
    ],
  },
};

function jsonRes(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: okText(status),
    json: async () => body,
  } as unknown as Response;
}

function okText(status: number): string {
  return status >= 200 && status < 300 ? 'OK' : 'Error';
}

interface StubOptions {
  home?: HomeStatusResponse;
  agents?: AgentsResponse;
  cards?: CapabilityCard[];
  activity?: HomeActivityResponse;
  mcpSync?: McpSyncStatus | null;
  projects?: Array<Record<string, unknown>>;
}

function stubCowork(options: StubOptions = {}) {
  const calls: string[] = [];
  const cards = options.cards ?? CARDS;
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input);
    calls.push(url);
    const parsed = new URL(url, 'http://localhost');
    const path = parsed.pathname;
    if (path === '/api/home/status') {
      return jsonRes(options.home ?? HOME);
    }
    if (path === '/api/home/activity') {
      return jsonRes(options.activity ?? HOME_ACTIVITY);
    }
    if (path === '/api/domains/current/mcp-sync') {
      return jsonRes(options.mcpSync ?? MCP_SYNC);
    }
    if (path === '/api/agents') {
      return jsonRes(options.agents ?? AGENTS);
    }
    if (path === '/api/domain-projects') {
      return jsonRes({ projects: options.projects ?? [], count: (options.projects ?? []).length });
    }
    if (path === '/api/domains/current/capability-cards') {
      const id = parsed.searchParams.get('id') || '';
      if (id) {
        const card = cards.find((item) => item.id === id);
        if (!card) return jsonRes({ detail: `未知能力卡：${id}` }, 404);
        return jsonRes({ version: 1, card });
      }
      return jsonRes({ ...CARDS_RESPONSE, cards, count: cards.length });
    }
    throw new Error(`unexpected fetch ${url}`);
  }));
  return calls;
}

let root: Root | null = null;
let container: HTMLDivElement | null = null;

const flush = async () => {
  await act(async () => {
    await Promise.resolve();
    await new Promise((resolve) => { setTimeout(resolve, 0); });
  });
};

async function renderHome(options: StubOptions = {}, onImport?: () => void) {
  const calls = stubCowork(options);
  act(() => { root!.render(<HomePage onImport={onImport} />); });
  await flush();
  return calls;
}

async function renderAgents(options: StubOptions = {}) {
  const calls = stubCowork(options);
  act(() => { root!.render(<AgentsPage />); });
  await flush();
  return calls;
}

function setSelectValue(select: HTMLSelectElement, value: string) {
  const setter = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value')!.set!;
  setter.call(select, value);
  select.dispatchEvent(new Event('change', { bubbles: true }));
}

beforeEach(() => {
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
  window.history.replaceState(null, '', '/');
  window.localStorage.clear();
});

afterEach(() => {
  act(() => { root?.unmount(); });
  container?.remove();
  container = null;
  root = null;
  vi.unstubAllGlobals();
  window.localStorage.clear();
  window.history.replaceState(null, '', '/');
});

describe('概览（#637，由 #632 首页改写）', () => {
  it('#736 / #738 / #739 能力地图主线/进阶、状态词典、能力线顺序与待办口径', async () => {
    await renderHome();

    expect(container!.querySelector('.home-page')).toBeTruthy();
    // #736：开始/继续区块在待办之前，且心智模型只出现一次
    const begin = container!.querySelector('.home-begin')!;
    const status = container!.querySelector('.home-status')!;
    expect(begin).toBeTruthy();
    expect(begin.compareDocumentPosition(status) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect((container!.textContent || '').match(/一个领域包 = 本体 \+ 资料 \+ CQ \+ 能力\/工具/g)).toHaveLength(1);
    // 无项目：新建领域包 primary / 导入已有 OWL secondary / 查看示例领域 link
    const newLink = begin.querySelector<HTMLAnchorElement>('a.btn.primary')!;
    expect(newLink.textContent).toBe('新建领域包');
    expect(newLink.getAttribute('href')).toBe('#/domains/projects?new=1');
    expect([...begin.querySelectorAll('button, a')].map((n) => n.textContent?.trim()))
      .toEqual(expect.arrayContaining(['新建领域包', '导入已有 OWL', '查看示例领域']));
    const mainline = [...begin.querySelectorAll('.home-mainline li')].map((li) => li.textContent || '');
    expect(mainline).toHaveLength(4);
    expect(mainline[0]).toContain('选择/新建领域包');
    expect(mainline[1]).toContain('资料入库并抽取');
    expect(mainline[2]).toContain('建 CQ 并训练');
    expect(mainline[3]).toContain('本体打磨与质量');

    // #739：待办口径改为「N 类待办 · M 个待处理项」
    expect(status.querySelector('h3')?.textContent).toContain('4 类待办 · 6 个待处理项');
    expect(status.querySelector('.home-period-note')?.textContent).toBe('监控 5 项');
    expect(status.querySelectorAll('.home-badge')).toHaveLength(5);
    const table = container!.querySelector('.home-map-table')!;
    // #650 P2-2：数量拆成「主指标 / 待办」两列
    expect(table.querySelectorAll('thead th').length).toBe(8);
    expect(table.querySelectorAll('colgroup col')).toHaveLength(8);
    expect([...table.querySelectorAll('thead th')].map((th) => th.textContent))
      .toEqual(['能力线', '人干什么', '智能体干什么', '入口', '状态', '主指标', '待办', '']);
    // #738：#646 默认只露前 3 条（资料 / 抽取 / CQ），前三条标「主线」
    expect(container!.querySelectorAll('.home-map-row')).toHaveLength(3);
    let cards = [...container!.querySelectorAll('.home-map-row')];
    expect(cards.map((card) => card.querySelector('th a')?.textContent))
      .toEqual(['资料与原料', '抽取与评分', '题库与训练']);
    expect(cards.map((card) => card.getAttribute('data-phase'))).toEqual(['主线', '主线', '主线']);
    const expand = [...container!.querySelectorAll<HTMLButtonElement>('.home-map-more button')]
      .find((button) => button.textContent?.includes('展开全部（6 条）'))!;
    expect(expand).toBeTruthy();
    await act(async () => { expand.click(); });
    await flush();
    cards = [...container!.querySelectorAll('.home-map-row')];
    expect(cards).toHaveLength(6);
    expect(container!.querySelectorAll('tr.home-map-card')).toHaveLength(0);
    expect(cards.map((card) => card.querySelector('th a')?.textContent)).toEqual(
      CARD_SEEDS.map(([, name]) => name),
    );
    expect(cards.map((card) => card.getAttribute('data-phase')))
      .toEqual(['主线', '主线', '主线', '进阶', '进阶', '进阶']);
    for (const card of cards) {
      const cells = [...card.querySelectorAll('.home-map-clamp')].map((cell) => cell.textContent);
      expect(cells).toHaveLength(2);
      expect(cells[0]).toContain('人工职责');
      expect(cells[1]).toContain('智能体职责');
      const chip = card.querySelector('.home-status-chip')!;
      expect(chip.textContent).not.toBe('');
      expect(card.querySelector('.home-map-primary')).toBeTruthy();
      expect(card.querySelector('.home-map-todo')).toBeTruthy();
    }
    const byCategory = (category: string) => cards.find((card) => card.getAttribute('data-category') === category)!;
    // #739：质量无历史 → 中性「未运行」，不是异常
    const qualityRow = byCategory('quality');
    expect(qualityRow.querySelector('.home-status-chip')?.textContent).toBe('未运行');
    expect(qualityRow.querySelector('.home-status-chip')?.className).toContain('is-neutral');
    expect(qualityRow.textContent).not.toContain('异常');
    expect(qualityRow.textContent).not.toContain('闸门已接入，暂无历史结果');
    // #739：CQ 待裁定 → 待你处理 N，不是异常
    const cqRow = byCategory('cq');
    expect(cqRow.querySelector('.home-status-chip')?.textContent).toBe('待你处理 2');
    expect(cqRow.querySelector('.home-status-chip')?.className).toContain('is-pending');
    expect(cqRow.textContent).not.toContain('异常');
    expect(byCategory('materials').textContent).toContain('已完成');
    expect(byCategory('service').textContent).toContain('正常');
    expect(byCategory('service').querySelector('.home-status-chip')?.className).toContain('is-ok');

    const badges = [...container!.querySelectorAll<HTMLAnchorElement>('.home-badge')];
    expect(badges).toHaveLength(5);
    expect(badges.map((badge) => badge.querySelector('.home-badge-label')?.textContent))
      .toEqual(['待审原料', '待决建议', '待裁定 CQ', '资料转换失败', 'MCP 未同步']);
    expect(badges.map((badge) => badge.querySelector('.home-badge-count')?.textContent))
      .toEqual(['2', '1', '2', '0', '1']);
    expect(badges.map((badge) => badge.getAttribute('href'))).toEqual([
      '#/materials/extracts?status=raw',
      '#/ontology/advice?review=pending',
      '#/cq/overview',
      '#/materials?status=failed',
      '#/access/mcp',
    ]);
    expect(badges[0].classList.contains('has-count')).toBe(true);
    expect(badges[3].classList.contains('has-count')).toBe(false);
    expect(badges[4].classList.contains('has-count')).toBe(true);

    // 只呈现现状，不排序不建议：无「建议先做 X」文案
    expect(container!.textContent).not.toContain('建议先做');
  });

  it('#736 空态出现开始区块：新建领域包 / 导入已有 OWL / 四步主线 CTA', async () => {
    const onImport = vi.fn();
    await renderHome({ home: { ...HOME, empty: true, domain_empty: true } }, onImport);

    const begin = container!.querySelector('.home-begin')!;
    expect(begin).toBeTruthy();
    expect(begin.textContent).toContain('当前领域还没有内容');
    const primary = begin.querySelector<HTMLAnchorElement>('a.btn.primary')!;
    expect(primary.textContent).toBe('新建领域包');
    expect(primary.getAttribute('href')).toBe('#/domains/projects?new=1');
    const importBtn = [...begin.querySelectorAll<HTMLButtonElement>('button')]
      .find((button) => button.textContent?.trim() === '导入已有 OWL')!;
    await act(async () => { importBtn.click(); });
    expect(onImport).toHaveBeenCalledTimes(1);
    const links = [...begin.querySelectorAll<HTMLAnchorElement>('a')].map((a) => a.getAttribute('href'));
    expect(links).toContain('#/materials');
    expect(links).toContain('#/cq');
    expect(links).toContain('#/ontology/quality');
  });

  it('#736 示例领域显示「示例」标签与从空白开始 / 清空示例出口', async () => {
    const onClearSample = vi.fn();
    stubCowork({ home: { ...HOME, sample: true } });
    act(() => { root!.render(<HomePage onClearSample={onClearSample} />); });
    await flush();

    const begin = container!.querySelector('.home-begin')!;
    expect(begin.querySelector('.home-sample-badge')?.textContent).toBe('示例');
    expect(begin.textContent).toContain('示例待办不是你的任务');
    expect(begin.querySelector<HTMLAnchorElement>('a[href="#/domains/projects?new=1"]')).toBeTruthy();
    expect(begin.textContent).toContain('从空白开始');
    const clear = [...begin.querySelectorAll<HTMLButtonElement>('button')]
      .find((button) => button.textContent?.trim() === '清空示例')!;
    await act(async () => { clear.click(); });
    expect(onClearSample).toHaveBeenCalledTimes(1);
  });

  it('#736 有项目时显示继续上次：项目名 · 下一步动作', async () => {
    await renderHome({
      projects: [{
        id: 'proj_1', name: '合同解析', status: 'planned', archived: false,
        updated_at: '2026-12-18T01:00:00+00:00', pending_human: false,
      }],
    });

    const begin = container!.querySelector('.home-begin')!;
    const primary = begin.querySelector<HTMLAnchorElement>('a.btn.primary')!;
    expect(primary.textContent).toContain('继续上次：合同解析 · 下一步：复制任务包给开发智能体');
    expect(primary.getAttribute('href')).toBe('#/domains/projects?project=proj_1');
    expect(begin.textContent).toContain('新建领域包');
  });

  it('#739 状态词典：通过 / 未通过 / 待处理 / 未运行映射到不同文案与颜色', async () => {
    const states = [
      { quality: { state: 'not_run', label: '未运行', ran_at: null }, tone: 'is-neutral', label: '未运行' },
      { quality: { state: 'pending', label: '运行中', ran_at: null }, tone: 'is-pending', label: '进行中' },
      { quality: { state: 'pass', label: '通过', ran_at: '2026-12-18T00:00:00Z' }, tone: 'is-ok', label: '已通过' },
      { quality: { state: 'fail', label: '未通过', ran_at: '2026-12-18T00:00:00Z' }, tone: 'is-bad', label: '未通过' },
      { quality: { state: 'failed', label: '未通过', ran_at: '2026-12-18T00:00:00Z' }, tone: 'is-bad', label: '未通过' },
    ];
    for (const row of states) {
      act(() => { root!.unmount(); });
      root = createRoot(container!);
      await renderHome({ home: { ...HOME, quality: row.quality } });
      const expand = [...container!.querySelectorAll<HTMLButtonElement>('.home-map-more button')]
        .find((button) => button.textContent?.includes('展开全部（6 条）'))!;
      await act(async () => { expand.click(); });
      await flush();
      const quality = container!.querySelector('.home-map-row[data-category="quality"]')!;
      const chip = quality.querySelector('.home-status-chip')!;
      expect(chip.textContent).toBe(row.label);
      expect(chip.className).toContain(row.tone);
    }
  });

  it('#739 真实故障（资料转换失败 / MCP 未运行）仍保留红色异常', async () => {
    await renderHome({
      home: {
        ...HOME,
        counts: { ...HOME.counts, materials_failed: 2, mcp_unsynced: 1 },
      },
      mcpSync: { ...MCP_SYNC, running: false, synced: false, tools: 12 },
    });
    const expand = [...container!.querySelectorAll<HTMLButtonElement>('.home-map-more button')]
      .find((button) => button.textContent?.includes('展开全部（6 条）'))!;
    await act(async () => { expand.click(); });
    await flush();
    const materials = container!.querySelector('.home-map-row[data-category="materials"]')!;
    expect(materials.querySelector('.home-status-chip')?.textContent).toBe('异常');
    expect(materials.querySelector('.home-status-chip')?.className).toContain('is-bad');
    expect(materials.textContent).toContain('转换失败 2 份');
    const service = container!.querySelector('.home-map-row[data-category="service"]')!;
    expect(service.querySelector('.home-status-chip')?.textContent).toBe('异常');
    expect(service.querySelector('.home-status-chip')?.className).toContain('is-bad');
    expect(service.textContent).toContain('MCP 未运行');
  });

  it('最近活动按接口顺序渲染，未知计数显示「—」而不是 0', async () => {
    await renderHome({
      home: {
        ...HOME,
        badges: HOME.badges.map((badge) => (
          badge.key === 'mcp_unsynced' ? { ...badge, count: null } : badge
        )),
      },
      activity: {
        ...HOME_ACTIVITY,
        total: 2,
        items: [
          {
            source: 'training', ts: '2026-12-16T08:00:00+00:00', actor: 'chutiguan',
            summary: '收轮 r1', action: '查看轮次', href: '#/cq/training',
          },
          {
            source: 'audit', ts: '2026-12-16T07:00:00+00:00', actor: 'yang',
            summary: '保存本体', action: '查看质量', href: '#/ontology/quality',
          },
        ],
      },
    });

    const mcpBadge = container!.querySelector('[data-badge-key="mcp_unsynced"]')!;
    expect(mcpBadge.querySelector('.home-badge-count')?.textContent).toBe('—');
    const rows = [...container!.querySelectorAll('.home-activity-item')];
    expect(rows).toHaveLength(2);
    expect(rows[0].textContent).toContain('收轮 r1');
    expect(rows[0].querySelector('.home-activity-link')?.getAttribute('href')).toBe('#/cq/training');
    expect(rows[1].textContent).toContain('保存本体');
  });

  it('#650 P1-5 / P2-1 关键状态 3 卡在活动前、第三卡为「CQ 与建议」，活动默认 5 事件 + 合并浏览，全部动态就地展开', async () => {
    const browse = (ts: string, actor: string) => ({
      source: 'training', kind: 'workbench_viewed', ts, actor,
      summary: '查看了工作台', action: '查看', href: '#/overview',
    });
    const events = Array.from({ length: 6 }, (_, index) => ({
      source: 'training', kind: 'regression_run',
      ts: `2026-12-16T0${6 - index}:00:00+00:00`, actor: 'chutiguan',
      summary: `事件 ${index + 1}`, action: '查看', href: '#/cq',
    }));
    const items = [
      browse('2026-12-16T07:50:00+00:00', 'web'),
      browse('2026-12-16T07:40:00+00:00', 'web'),
      browse('2026-12-16T07:30:00+00:00', 'mcp'),
      ...events,
    ];
    const calls = await renderHome({
      activity: { ...HOME_ACTIVITY, total: items.length, items },
    });

    expect(calls.some((url) => url === '/api/home/activity?limit=50')).toBe(true);
    const keyStatus = container!.querySelector('.home-key-status')!;
    expect(keyStatus).toBeTruthy();
    const keyCards = [...keyStatus.querySelectorAll('.home-key-card')];
    expect(keyCards.map((card) => card.querySelector('.home-key-label')?.textContent))
      .toEqual(['资料库', '原料抽取', 'CQ 与建议']);
    // #657 P2-3：CQ 卡主指标为题量，待裁定 / 改进建议 / 待决退到副标注，仍 3 卡
    expect(keyCards[2].querySelector('.home-key-value')?.textContent).toBe('25 题');
    expect(keyCards[2].querySelector('.home-key-sub')?.textContent)
      .toContain('待裁定 2');
    expect(keyCards[2].textContent).toContain('改进建议 3 条');
    const activity = container!.querySelector('.home-activity')!;
    expect(keyStatus.compareDocumentPosition(activity) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();

    const rows = [...container!.querySelectorAll('.home-activity-item')];
    expect(rows).toHaveLength(6);
    expect(rows[0].getAttribute('data-activity-kind')).toBe('merged-browse');
    expect(rows[0].textContent).toMatch(/查看了工作台 × 3 · 最近 \d{2}:\d{2} · 操作者 web \/ mcp/);
    expect(rows.some((row) => row.textContent?.includes('事件 6'))).toBe(false);
    const more = container!.querySelector<HTMLButtonElement>('.home-activity-more button')!;
    expect(more.textContent).toBe('全部动态（9 条）');

    await act(async () => { more.click(); });
    const expandedRows = [...container!.querySelectorAll('.home-activity-item')];
    expect(expandedRows).toHaveLength(9);
    expect(container!.querySelector('[data-activity-kind="merged-browse"]')).toBeNull();
    expect(expandedRows.some((row) => row.textContent?.includes('事件 6'))).toBe(true);
    expect(expandedRows.filter((row) => row.getAttribute('data-activity-kind') === 'browse')).toHaveLength(3);
    expect(container!.querySelector('.home-activity-more button')?.textContent).toBe('收起动态');
  });

  it('打开能力卡抽屉会请求 ?id= 详情并展示全部文档字段，关闭按钮可退出', async () => {
    const calls = await renderHome();
    const open = container!.querySelector<HTMLButtonElement>('.home-card-open')!;
    await act(async () => { open.click(); });
    await flush();

    // #738：默认第一条是物料与原料
    expect(calls.some((url) => url === '/api/domains/current/capability-cards?id=materials-extracts'))
      .toBe(true);
    const drawer = container!.querySelector('.cards-drawer');
    expect(drawer).toBeTruthy();
    expect(drawer!.getAttribute('role')).toBe('dialog');
    const text = drawer!.textContent ?? '';
    expect(text).toContain('定义：资料与原料');
    expect(text).toContain('资料与原料验收口径');
    expect(text).toContain('请执行：资料与原料示例指令');
    expect(text).toContain('materials-extracts_step_a');
    expect(text).toContain('MD');
    expect(text).not.toContain('定义：抽取与评分');

    const close = drawer!.querySelector<HTMLButtonElement>('button[aria-label="关闭能力卡"]')!;
    await act(async () => { close.click(); });
    await flush();
    expect(container!.querySelector('.cards-drawer')).toBeNull();
  });

  it('抽屉地址进 URL：打开 pushState 到能力卡地址，焦点进入抽屉，Esc 关闭后 replaceState 回概览并归还焦点', async () => {
    await renderHome();
    const open = container!.querySelector<HTMLButtonElement>('.home-card-open')!;
    open.focus();
    await act(async () => { open.click(); });
    await flush();

    expect(window.location.hash).toBe('#/overview/capability/materials-extracts');
    const drawer = container!.querySelector<HTMLElement>('.cards-drawer')!;
    expect(drawer).toBeTruthy();
    expect(drawer.contains(document.activeElement)).toBe(true);

    await act(async () => {
      document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
    });
    await flush();
    expect(container!.querySelector('.cards-drawer')).toBeNull();
    expect(window.location.hash).toBe('#/overview');
    expect(document.activeElement).toBe(open);
  });
});

describe('智能体名册（#632 / #725 v2）', () => {
  it('#742 概览两组 + 范围说明 + 项目通道说明（不再重复项目卡）+ 事件身份卡 + 仅连接客户端折叠与展开', async () => {
    const calls = await renderAgents();

    expect(container!.querySelector('.agents-page')).toBeTruthy();
    const summaryText = container!.querySelector('.agents-summary')!.textContent ?? '';
    expect(summaryText).toContain('4 条事件');
    expect(summaryText).toContain('具名 2');
    expect(summaryText).toContain('匿名 2');
    expect(summaryText).toContain('未归属占比 50%（2 ÷ 4，仅事件维度）');
    expect(summaryText).toContain('5 个客户端');
    expect(summaryText).toContain('已投产 0');
    expect(summaryText).toContain('仅连接 5 个（11 次连接）');
    expect(summaryText).toContain('工具调用 0');
    expect(summaryText).toContain('写动作 0');
    expect(summaryText).not.toContain('83');
    expect(container!.querySelector('.agents-account-bar')).toBeNull();

    // 范围说明：其它通道默认不展开客户端；点「查看」按通道一行
    expect(summaryText).toContain('另有 49 次连接来自其它通道，不计入本页统计');
    expect(summaryText).not.toContain('领域包项目管理');
    const otherBtn = [...container!.querySelectorAll<HTMLButtonElement>('.agents-scope-line button')]
      .find((btn) => btn.textContent?.trim() === '查看')!;
    await act(async () => { otherBtn.click(); });
    const otherRow = container!.querySelector('.agents-other-channels')!;
    expect(otherRow.textContent).toContain('领域包项目管理');
    expect(otherRow.textContent).toContain('49 次连接');
    expect(otherRow.textContent).toContain('工具调用 67');
    expect(otherRow.textContent).toContain('写动作 22');
    expect(container!.textContent).not.toContain('qwenpaw');

    // #742：接入页不再渲染项目卡片，只保留一句说明 + 链接到领域包项目
    expect(container!.querySelector('.agents-project')).toBeNull();
    const channel = container!.querySelector('.agents-project-channel')!;
    expect(channel).toBeTruthy();
    expect(channel.textContent).toContain('项目开发通道的令牌与连接见领域包项目');
    const projectLink = channel.querySelector<HTMLAnchorElement>('a[href="#/domains/projects"]')!;
    expect(projectLink).toBeTruthy();
    expect(channel.textContent).not.toContain('合同解析');
    expect(channel.textContent).not.toContain('产物提交 18 次');
    const summaryEl = container!.querySelector('.agents-summary')!;
    const cardsEl = container!.querySelector('.agents-cards')!;
    expect(summaryEl.compareDocumentPosition(channel) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(channel.compareDocumentPosition(cardsEl) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();

    // 事件身份区只渲染事件身份（无 session 卡、无 empty 卡）
    const visible = [...container!.querySelectorAll('.agents-card-grid .agents-card')];
    expect(visible.map((card) => card.getAttribute('data-agent-id'))).toEqual([
      'agent:guanjia',
      'manual:guanjia',
      'anonymous',
    ]);
    expect(visible[0].textContent).toContain('具名智能体');
    const agentMetrics = [...visible[0].querySelectorAll('.agents-metric')];
    expect(agentMetrics.map((item) => item.querySelector('dt')?.textContent))
      .toEqual(['最近记录', '留痕（事件）', '回归通过率']);
    expect(visible[2].textContent).toContain('50%');

    // MCP 客户端：已投产常显空态；仅连接默认折叠
    const clientsSection = container!.querySelector('.agents-clients')!;
    expect(clientsSection.textContent).toContain('已投产（0）');
    expect(clientsSection.textContent).toContain('仅连接、无写动作（5 个 · 11 次连接 · 0 次工具调用）');
    expect(clientsSection.querySelector('.agents-client-table')).toBeNull();
    const toggle = [...clientsSection.querySelectorAll<HTMLButtonElement>('button')]
      .find((btn) => btn.textContent?.includes('展开查看'))!;
    expect(toggle.textContent).toBe('展开查看（5）');
    await act(async () => { toggle.click(); });
    const rows = [...clientsSection.querySelectorAll<HTMLTableRowElement>('tbody tr[data-client-id]')];
    expect(rows.map((row) => [...row.querySelectorAll('td')][0].textContent)).toEqual([
      '未署名客户端', 'v', 't', 'check', 'probe',
    ]);
    expect(rows.map((row) => [...row.querySelectorAll('td')][1].textContent)).toEqual(['4', '3', '2', '1', '1']);
    for (const row of rows) {
      expect([...row.querySelectorAll('td')][2].textContent).toBe('0');
      expect([...row.querySelectorAll('td')][3].textContent).toBe('0');
    }
    // 查看会话：行下展开明细，工具名只在明细里
    const sessionBtn = [...rows[0].querySelectorAll<HTMLButtonElement>('button')]
      .find((btn) => btn.textContent?.includes('查看会话（4）'))!;
    await act(async () => { sessionBtn.click(); });
    const detail = clientsSection.querySelector('.agents-client-sessions')!;
    expect(detail).toBeTruthy();
    expect(detail.textContent).toContain('初始化');
    expect(detail.textContent).toContain('/mcp/ontology');
    expect(rows[0].textContent).not.toContain('ontology_advice_shape');

    // 本地存储与视图操作不向服务端写任何东西
    expect(calls.every((url) => url === '/api/agents' || url.includes('/capability-cards'))).toBe(true);
    // 页头只保留一句定位；设计说明收进「?」浮层
    expect(container!.querySelector('.agents-lead')?.textContent).toContain('这里看谁在用');
    expect(container!.querySelector('.agents-help')?.textContent).toContain('名册不是权限系统');
  });

  it('项目开发数据不可用时接入页仍只显示说明链接，上方概览与身份卡照常', async () => {
    await renderAgents({
      agents: {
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
      },
    });
    expect(container!.querySelector('.agents-summary')?.textContent).toContain('4 条事件');
    expect(container!.querySelector('.agents-project')).toBeNull();
    expect(container!.querySelector('.agents-project-channel')?.textContent)
      .toContain('项目开发通道的令牌与连接见领域包项目');
    expect(container!.querySelector('.agents-cards')).toBeTruthy();
  });

  it('#650 P1-3 身份卡能力卡去重后只渲染一个「查看能力卡」', async () => {
    const cards = AGENTS.cards.map((card) => (
      card.id === 'agent:guanjia'
        ? { ...card, capability_cards: ['cq-training', 'cq-training'] }
        : card
    ));
    await renderAgents({ agents: { ...AGENTS, cards } });

    const identity = container!.querySelector('[data-agent-id="agent:guanjia"]')!;
    const buttons = [...identity.querySelectorAll<HTMLButtonElement>('button')]
      .filter((button) => (button.textContent || '').startsWith('查看能力卡'));
    expect(buttons).toHaveLength(1);
    expect(buttons[0].textContent).toBe('查看能力卡');
  });

  it('空名册只给事件身份空态引导；只有连接时 empty=false 而是客户区有内容', async () => {
    const emptyAgents: AgentsResponse = {
      ...AGENTS,
      empty: true,
      summary: {
        ...AGENTS.summary,
        events: {
          ...AGENTS.summary.events,
          agent_total: 0,
          named: 0,
          anonymous: 0,
          anonymous_ratio: null,
          anonymous_ratio_display: '—',
        },
        connections: {
          ...AGENTS.summary.connections,
          clients: 0,
          production_clients: 0,
          idle_clients: 0,
          total: 0,
          hidden_clients: 0,
          hidden_total: 0,
        },
        other_channels: { connections: 0, tool_calls: 0, write_actions: 0, by_domain: [] },
      },
      cards: [EMPTY_CARD],
      clients: [],
    };
    await renderAgents({ agents: emptyAgents });
    const grid = container!.querySelector('.agents-card-grid')!;
    expect(grid.querySelectorAll('.agents-card')).toHaveLength(1);
    expect(grid.textContent).toContain('尚未接入智能体');
    expect(container!.querySelector('.agents-clients')?.textContent).toContain('仅连接、无写动作（0 个 · 0 次连接 · 0 次工具调用）');

    act(() => { root!.unmount(); });
    root = createRoot(container!);
    await renderAgents({
      agents: {
        ...emptyAgents,
        empty: false,
        summary: {
          ...emptyAgents.summary,
          connections: { ...emptyAgents.summary.connections, clients: 1, idle_clients: 1, total: 1 },
        },
        cards: [],
        clients: [makeClient('client:v', 'v', 1)],
      },
    });
    expect(container!.querySelector('.agents-cards')?.textContent).toContain('暂无账本事件身份');
    expect(container!.querySelector('.agents-clients')?.textContent).toContain('仅连接、无写动作（1 个 · 1 次连接 · 0 次工具调用）');
  });

  it('未归属留痕默认折叠：测试残留 1 组 13 次连接、人类 web 12 条事件，不出现 13 张卡', async () => {
    await renderAgents();
    const section = container!.querySelector('.agents-hidden')!;
    expect(section).toBeTruthy();
    expect(section.textContent).toContain('未归属留痕（2 组）');
    expect(section.querySelector('.agents-hidden-rows')).toBeNull();
    const groups = [...section.querySelectorAll('.agents-hidden-group')];
    expect(groups).toHaveLength(2);
    const testGroup = groups.find((group) => group.textContent?.includes('测试残留'))!;
    expect(testGroup.textContent).toContain('oa-verify · 1 个客户端 · 13 次连接');
    const humanGroup = groups.find((group) => group.textContent?.includes('人类操作留痕'))!;
    expect(humanGroup.textContent).toContain('web · 12 条事件');

    const testToggle = testGroup.querySelector<HTMLButtonElement>('button')!;
    expect(testToggle.getAttribute('aria-expanded')).toBe('false');
    await act(async () => { testToggle.click(); });
    expect(container!.querySelectorAll('.agents-card').length).toBeLessThan(10);
    expect(testGroup.querySelector('.agents-hidden-rows')?.textContent).toContain('oa-verify');
    expect(window.localStorage.getItem('oa.agents.hidden.v1')).toBe('{"test":true}');
    const humanToggle = humanGroup.querySelector<HTMLButtonElement>('button')!;
    await act(async () => { humanToggle.click(); });
    expect(humanGroup.querySelector('.agents-hidden-rows')?.textContent).toContain('web · 12 条事件');

    const hideBtn = [...testGroup.querySelectorAll<HTMLButtonElement>('.agents-hidden-head button')]
      .find((button) => button.textContent === '收起归并')!;
    await act(async () => { hideBtn.click(); });
    expect(testGroup.querySelector('.agents-hidden-rows')).toBeNull();
  });

  it('接入向导三屏：连接验证按客户端渲染，不再逐条列会话', async () => {
    await renderAgents();

    const tabs = [...container!.querySelectorAll<HTMLButtonElement>('.wizard-step-tab')];
    expect(tabs).toHaveLength(3);
    expect(tabs.map((tab) => tab.textContent)).toEqual([
      '1复制 MCP 配置',
      '2连接验证',
      '3第一单',
    ]);

    let screen = container!.querySelector('.wizard-screen')!;
    expect(screen.textContent).toContain('http://127.0.0.1:9000/mcp/ontology');
    expect(screen.textContent).toContain('http://127.0.0.1:9000/mcp/cq');
    expect(screen.textContent).toContain('actor 命名约定');

    await act(async () => { tabs[1].click(); });
    await flush();
    screen = container!.querySelector('.wizard-screen')!;
    expect(screen.querySelector('.wizard-light.on')).toBeTruthy();
    expect(screen.textContent).toContain('已登记 5 个客户端 · 11 次连接：连接成功');
    expect(screen.textContent).toContain('未署名客户端');
    expect(screen.textContent).toContain('4 次连接');

    await act(async () => { tabs[2].click(); });
    await flush();
    screen = container!.querySelector('.wizard-screen')!;
    const select = screen.querySelector<HTMLSelectElement>('select[aria-label="选择示例能力卡"]')!;
    expect(select.options).toHaveLength(6);
    expect(select.value).toBe('materials-extracts');
    expect(screen.querySelector('.code-block pre')?.textContent)
      .toBe('请执行：资料与原料示例指令');
    expect(screen.textContent).toContain('教学演示不落账');

    await act(async () => { setSelectValue(select, 'cq-training'); });
    await flush();
    screen = container!.querySelector('.wizard-screen')!;
    expect(screen.querySelector('.code-block pre')?.textContent)
      .toBe('请执行：题库与训练示例指令');
  });
});
