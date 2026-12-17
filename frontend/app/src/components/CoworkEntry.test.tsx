import { act } from 'react';
import { createRoot } from 'react-dom/client';
import type { Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type {
  AgentCard,
  AgentMetric,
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

const CARD_SEEDS: Array<[string, string, string, string, string]> = [
  ['modeling-advice', '建模与建议', 'modeling', '建模与建议', 'jianmoguan'],
  ['materials-extracts', '资料与原料', 'materials', '资料与原料', 'MD'],
  ['extraction-scoring', '抽取与评分', 'extraction', '抽取与评分', 'guanjia'],
  ['cq-training', '题库与训练', 'cq', '题库与训练', 'chutiguan'],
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
      href: '#/cq/cases?gap=待裁定',
      filter: { page: 'cq/cases', param: 'gap', value: '待裁定' },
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
      label: '留痕总数',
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

const SESSION_CARD = baseCard({
  id: 'session:sess-0001',
  kind: 'session',
  identity_kind: 'session',
  name: 'MCP 会话 claude-code',
  actor: 'mcp',
  actor_type: 'agent',
  status: 'idle',
  production: false,
  status_label: '未投产',
  session: SESSION,
  metrics: metrics({
    key: 'write_actions',
    label: '写入动作',
    value: 1,
    display: '1',
    available: true,
    source: 'mcp_sessions',
  }),
  sources: ['mcp_sessions'],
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
  anonymous_events: 3,
  anonymous_ratio: 0.25,
  anonymous_ratio_display: '25.0%',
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
  name: '人工审核留痕',
  actor: 'web',
  default_hidden: true,
  hidden_reason: 'human 留痕默认归并',
  hidden_group: 'human',
  trace_total: 2,
  sources: ['training_log'],
});

const HIDDEN_TEST_CARD = baseCard({
  id: 'hidden:verify-123',
  kind: 'hidden',
  identity_kind: 'test',
  name: 'verify-123',
  actor: 'verify-123',
  default_hidden: true,
  hidden_reason: '测试残留默认归并',
  hidden_group: 'test',
  sources: ['training_log'],
});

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
  version: 1,
  domain: 'agent_task',
  display_name: '智能体任务领域',
  imported: false,
  generated_at: '2026-12-16T08:00:00+00:00',
  replayable: true,
  empty: false,
  summary: {
    total: 7,
    visible: 5,
    hidden: 2,
    named_agents: 1,
    sessions: 1,
    idle_sessions: 1,
    manual: 1,
    anonymous: 1,
    anonymous_events: 3,
    agent_events: 12,
    anonymous_ratio: 0.25,
    anonymous_ratio_display: '25.0%',
    recent_at: '2026-12-16T08:00:00+00:00',
    recent_at_display: '2026-12-16 08:00',
    trace_total: 14,
    trace_total_display: '14',
    trace_total_visible: 12,
    trace_total_hidden: 2,
  },
  metrics: {
    recent_at: '2026-12-16T08:00:00+00:00',
    recent_at_display: '2026-12-16 08:00',
    trace_total: 14,
    trace_total_display: '14',
  },
  human: {
    recent_at: '2026-12-16T07:50:00+00:00',
    recent_at_display: '2026-12-16 07:50',
    trace_total: 8,
    trace_total_display: '8',
    note: 'human 留痕默认隐藏；裁定放行岗（AU）的指标挂在这里。',
  },
  cards: [
    NAMED_AGENT,
    SESSION_CARD,
    MANUAL_CARD,
    ANONYMOUS_CARD,
    EMPTY_CARD,
    HIDDEN_HUMAN_CARD,
    HIDDEN_TEST_CARD,
  ],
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
        sessions_count: 1,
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
  it('六条能力线能力地图表、五项待办徽标直达筛选视图，空态指引在有内容时退场', async () => {
    await renderHome();

    expect(container!.querySelector('.home-page')).toBeTruthy();
    const status = container!.querySelector('.home-status')!;
    expect(status.querySelector('.home-period-note')?.textContent).toBe('监控 5 项');
    expect(status.querySelectorAll('.home-badge')).toHaveLength(5);
    const table = container!.querySelector('.home-map-table')!;
    // #650 P2-2：数量拆成「主指标 / 待办」两列，状态只管正常 / 异常
    expect(table.querySelectorAll('thead th').length).toBe(8);
    expect(table.querySelectorAll('colgroup col')).toHaveLength(8);
    expect([...table.querySelectorAll('thead th')].map((th) => th.textContent))
      .toEqual(['能力线', '人干什么', '智能体干什么', '入口', '状态', '主指标', '待办', '']);
    // #646：能力地图默认只露前 3 条，展开全部后六条齐备
    expect(container!.querySelectorAll('.home-map-row')).toHaveLength(3);
    const expand = [...container!.querySelectorAll<HTMLButtonElement>('.home-map-more button')]
      .find((button) => button.textContent?.includes('展开全部（6 条）'))!;
    expect(expand).toBeTruthy();
    await act(async () => { expand.click(); });
    await flush();
    const cards = [...container!.querySelectorAll('.home-map-row')];
    expect(cards).toHaveLength(6);
    expect(container!.querySelectorAll('tr.home-map-card')).toHaveLength(0);
    expect(cards.map((card) => card.querySelector('th a')?.textContent)).toEqual(
      CARD_SEEDS.map(([, name]) => name),
    );
    for (const card of cards) {
      const cells = [...card.querySelectorAll('.home-map-clamp')].map((cell) => cell.textContent);
      expect(cells).toHaveLength(2);
      expect(cells[0]).toContain('人工职责');
      expect(cells[1]).toContain('智能体职责');
      const chip = card.querySelector('.home-status-chip')!;
      expect(['正常', '异常']).toContain(chip.textContent);
      expect(card.querySelector('.home-map-primary')).toBeTruthy();
      expect(card.querySelector('.home-map-todo')).toBeTruthy();
    }
    const qualityRow = cards.find((card) => card.getAttribute('data-category') === 'quality')!;
    expect(qualityRow.textContent).toContain('闸门已接入，暂无历史结果');
    const serviceRow = cards.find((card) => card.getAttribute('data-category') === 'service')!;
    expect(serviceRow.textContent).toContain('12 个工具');
    const materialsRow = cards.find((card) => card.getAttribute('data-category') === 'materials')!;
    expect(materialsRow.textContent).toContain('4 份');

    const badges = [...container!.querySelectorAll<HTMLAnchorElement>('.home-badge')];
    expect(badges).toHaveLength(5);
    expect(badges.map((badge) => badge.querySelector('.home-badge-label')?.textContent))
      .toEqual(['待审原料', '待决建议', '待裁定 CQ', '资料转换失败', 'MCP 未同步']);
    expect(badges.map((badge) => badge.querySelector('.home-badge-count')?.textContent))
      .toEqual(['2', '1', '2', '0', '1']);
    expect(badges.map((badge) => badge.getAttribute('href'))).toEqual([
      '#/materials/extracts?status=raw',
      '#/ontology/advice?review=pending',
      '#/cq/cases?gap=待裁定',
      '#/materials?status=failed',
      '#/access/mcp',
    ]);
    expect(badges[0].classList.contains('has-count')).toBe(true);
    expect(badges[3].classList.contains('has-count')).toBe(false);
    expect(badges[4].classList.contains('has-count')).toBe(true);

    // 只呈现现状，不排序不建议：无「建议先做 X」文案
    expect(container!.textContent).not.toContain('建议先做');
    // 有内容时空态起步指引整体退场
    expect(container!.querySelector('.home-start')).toBeNull();
  });

  it('空系统显示三条平级起步路径：传资料 / 导入 OWL / 接入智能体', async () => {
    const onImport = vi.fn();
    await renderHome({ home: { ...HOME, empty: true } }, onImport);

    const start = container!.querySelector('.home-start');
    expect(start).toBeTruthy();
    const items = [...start!.querySelectorAll('.home-start-item')];
    expect(items).toHaveLength(3);
    expect(items[0].textContent).toContain('上传第一份资料');
    expect(items[1].textContent).toContain('导入一份 OWL 本体');
    expect(items[2].textContent).toContain('接入外部智能体');
    expect(items[0].getAttribute('href')).toBe('#/materials');
    expect(items[2].getAttribute('href')).toBe('#/access/roster');

    await act(async () => {
      (items[1] as HTMLButtonElement).click();
    });
    expect(onImport).toHaveBeenCalledTimes(1);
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

    expect(calls.some((url) => url === '/api/domains/current/capability-cards?id=modeling-advice'))
      .toBe(true);
    const drawer = container!.querySelector('.cards-drawer');
    expect(drawer).toBeTruthy();
    expect(drawer!.getAttribute('role')).toBe('dialog');
    const text = drawer!.textContent ?? '';
    expect(text).toContain('定义：建模与建议');
    expect(text).toContain('建模与建议验收口径');
    expect(text).toContain('请执行：建模与建议示例指令');
    expect(text).toContain('modeling-advice_step_a');
    expect(text).toContain('jianmoguan');
    expect(text).not.toContain('定义：资料与原料');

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

    expect(window.location.hash).toBe('#/overview/capability/modeling-advice');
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

describe('智能体名册（#632）', () => {
  it('五类卡片穷举、统一三格指标诚实缺省、岗位徽标与 AU 不可委托', async () => {
    await renderAgents();

    expect(container!.querySelector('.agents-page')).toBeTruthy();
    const visible = [...container!.querySelectorAll('.agents-card-grid .agents-card')];
    expect(visible).toHaveLength(5);
    expect(visible.map((card) => card.getAttribute('data-agent-id'))).toEqual([
      'agent:guanjia',
      'session:sess-0001',
      'manual:guanjia',
      'anonymous',
      'empty',
    ]);
    expect(visible[0].textContent).toContain('具名智能体');
    expect(visible[1].textContent).toContain('未投产');
    expect(visible[3].textContent).toContain('25.0%');
    expect(visible[4].classList.contains('non-identity')).toBe(true);
    expect(visible[4].textContent).toContain('尚未接入智能体');

    // 主指标统一两格 + 第三格按岗位动态选；数据面未接入显示「—」
    const agentMetrics = [...visible[0].querySelectorAll('.agents-metric')];
    expect(agentMetrics.map((item) => item.querySelector('dt')?.textContent))
      .toEqual(['最近记录', '留痕总数', '回归通过率']);
    expect(agentMetrics[2].textContent).toContain('—');
    expect(agentMetrics[2].classList.contains('unavailable')).toBe(true);
    expect(visible[0].querySelector('.agents-role-badge')?.textContent)
      .toContain('岗位 · 训练管家');
    expect(visible[0].querySelector('.agents-actor')?.textContent).toBe('actor=guanjia');

    // 摘要与人类留痕
    const summary = container!.querySelector('.agents-summary')!.textContent ?? '';
    expect(summary).toMatch(/12-16 \d{2}:\d{2}/);
    expect(summary).toContain('14');
    expect(summary).toContain('实时累计');
    expect(summary).toContain('25.0%');
    expect(summary).toContain('人类留痕');
    expect(summary).toContain('AU');
    // 页头只保留一句定位；设计说明收进「?」浮层
    expect(container!.querySelector('.agents-lead')?.textContent).toContain('这里看谁在用');
    expect(container!.querySelector('.agents-lead')?.textContent).not.toContain('名册不是权限系统');
    expect(container!.querySelector('.agents-help')?.textContent).toContain('名册不是权限系统');

    // 七席岗位视角：AU 没有智能体卡、标记不可委托；岗位卡给出业务文案与目标页
    const roleItems = [...container!.querySelectorAll('.agents-role-item')];
    expect(roleItems).toHaveLength(7);
    const au = roleItems.find((item) => item.getAttribute('data-role-code') === 'AU')!;
    expect(au.classList.contains('non-delegable')).toBe(true);
    expect(au.textContent).toContain('无智能体卡 · 不可委托');
    const ad = roleItems.find((item) => item.getAttribute('data-role-code') === 'AD')!;
    expect(ad.textContent).toContain('去质量检查');
    expect(ad.textContent).not.toContain('目标页：质量检查');
    expect(ad.querySelector('a[title*="质量检查"]')).toBeTruthy();
    expect(ad.querySelector('code')?.getAttribute('title')).toContain('断言质检');
    const evidence = roleItems.find((item) => item.getAttribute('data-role-code') === 'zhengjuguan')!;
    expect(evidence.textContent).toContain('去原料评分');
    expect(evidence.textContent).not.toContain('目标页：原料审核');
    expect(evidence.querySelector('a[title*="原料审核"]')).toBeTruthy();
    const guanjia = roleItems.find((item) => item.getAttribute('data-role-code') === 'guanjia')!;
    expect(guanjia.textContent).toContain('当前登记：');
    expect(guanjia.textContent).toContain('最近操作：');

    // P1-6：可委托 6 席（3 列×2 行）+ 人类保留 1 席整行；不出现「共 7 席」
    const groups = [...container!.querySelectorAll('.agents-role-group-title')].map((node) => node.textContent);
    expect(groups).toEqual(['可委托智能体（6）', '人类保留（1）']);
    expect(container!.querySelector('.agents-roles')?.textContent).not.toContain('共 7 席');
    // P1-9：账目等式与堆叠条、隐藏段按人类/系统拆出
    const summaryText = container!.querySelector('.agents-summary')!.textContent ?? '';
    expect(summaryText).toContain('合计 14 条留痕 = 可见身份卡 4 张（12 条） + 默认隐藏 2 张（2 条）');
    expect(summaryText).toContain('可见留痕 12 条中 3 条未归属；隐藏 2 条另计');
    expect(container!.querySelector('.agents-account-bar')).toBeTruthy();
    const hiddenText = container!.querySelector('.agents-hidden')!.textContent ?? '';
    expect(hiddenText).toContain('未归属留痕（2）');
    expect(hiddenText).toContain('人类 2 条');
    expect(hiddenText).toContain('系统 0 条');
    // 来源 chip 与指标来源标题中文化，不直接露源码标识
    expect(container!.querySelector('.agents-source-chip')?.textContent).toBe('训练日志');
    expect(container!.querySelector('[data-agent-id="agent:guanjia"] .agents-metric')?.getAttribute('title')).toBe('来源：训练日志');
    // #650 P2-3：mcp 显示层标「未署名」，技术详情（title）保留原值
    const mcpChip = container!.querySelector('[data-agent-id="empty"] .agents-source-chip')!;
    expect(mcpChip.textContent).toBe('MCP 通道（未署名）');
    expect(mcpChip.getAttribute('title')).toBe('mcp');
    const hiddenHuman = container!.querySelector('[data-agent-id="hidden:human"]');
    expect(hiddenHuman).toBeNull();
    expect(container!.querySelector('.agents-hidden .agents-muted')?.textContent).not.toContain('human');
  });

  it('#650 P1-3 岗位卡「查看能力卡」最多一个：多张折叠成菜单，能力卡去重，入口去重', async () => {
    const duplicatedRoles = AGENTS.roles.map((role) => {
      if (role.code === 'guanjia') {
        return {
          ...role,
          capability_cards: ['cq-training', 'cq-training', 'service-open', 'service-open'],
        };
      }
      if (role.code === 'AD') {
        return { ...role, capability_cards: ['quality-gates', 'quality-gates'] };
      }
      return role;
    });
    await renderAgents({ agents: { ...AGENTS, roles: duplicatedRoles } });

    const guanjia = [...container!.querySelectorAll('.agents-role-item')]
      .find((item) => item.getAttribute('data-role-code') === 'guanjia')!;
    const cardButtons = [...guanjia.querySelectorAll<HTMLButtonElement>('button')]
      .filter((button) => (button.textContent || '').startsWith('查看能力卡'));
    expect(cardButtons).toHaveLength(1);
    expect(cardButtons[0].textContent).toBe('查看能力卡（2）');
    await act(async () => { cardButtons[0].click(); });
    const menu = guanjia.querySelector('.agents-card-cards-menu')!;
    expect(menu).toBeTruthy();
    const menuItems = [...menu.querySelectorAll<HTMLButtonElement>('[role="menuitem"]')];
    expect(menuItems.map((item) => item.textContent)).toEqual(['题库与训练', '服务与开放']);
    await act(async () => { menuItems[0].click(); });
    await flush();
    expect(container!.querySelector('.cards-drawer')).toBeTruthy();

    const ad = [...container!.querySelectorAll('.agents-role-item')]
      .find((item) => item.getAttribute('data-role-code') === 'AD')!;
    const links = [...ad.querySelectorAll<HTMLAnchorElement>('a')]
      .filter((link) => (link.textContent || '').includes('去质量检查'));
    expect(links).toHaveLength(1);
    const adCardButtons = [...ad.querySelectorAll<HTMLButtonElement>('button')]
      .filter((button) => (button.textContent || '').startsWith('查看能力卡'));
    expect(adCardButtons).toHaveLength(1);
    expect(adCardButtons[0].textContent).toBe('查看能力卡');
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

  it('七席都没有登记时给页级三步空态，岗位筛选支持旧别名（#648 P1-6）', async () => {
    const emptyAgents: AgentsResponse = {
      ...AGENTS,
      cards: [EMPTY_CARD, HIDDEN_HUMAN_CARD, HIDDEN_TEST_CARD],
    };
    await renderAgents({ agents: emptyAgents });
    const roles = container!.querySelector('.agents-roles')!;
    const empty = roles.querySelector('.agents-role-empty')!;
    expect(empty.textContent).toContain('还没有智能体登记岗位');
    expect(empty.querySelectorAll('ol li')).toHaveLength(3);
    expect(roles.textContent).not.toContain('暂无登记');
    expect(roles.querySelectorAll('.agents-role-item')).toHaveLength(7);

    act(() => { root!.unmount(); });
    root = createRoot(container!);
    stubCowork({ agents: emptyAgents });
    act(() => {
      root!.render(<AgentsPage mode="roles" roleFilter="jianmuguan" embedded />);
    });
    await flush();
    const items = [...container!.querySelectorAll('.agents-role-item')];
    expect(items.map((item) => item.getAttribute('data-role-code'))).toEqual(['jianmoguan']);
    expect(container!.querySelector('.agents-role-filter-note')?.textContent).toContain('建模官');
  });

  it('human / CLI / 测试残留默认归并，展开与收起仅视图层且记忆到 localStorage', async () => {
    const calls = await renderAgents();

    const hiddenSection = container!.querySelector('.agents-hidden');
    expect(hiddenSection).toBeTruthy();
    expect(container!.querySelector('.agents-hidden-cards')).toBeNull();
    expect(container!.querySelector('[data-agent-id="hidden:human"]')).toBeNull();
    const groups = [...container!.querySelectorAll('.agents-hidden-group')];
    expect(groups).toHaveLength(2);

    const humanGroup = groups.find((group) => group.textContent?.includes('人类操作留痕'))!;
    expect(humanGroup).toBeTruthy();
    const toggle = humanGroup.querySelector<HTMLButtonElement>('button')!;
    expect(toggle.getAttribute('aria-expanded')).toBe('false');
    await act(async () => { toggle.click(); });
    await flush();

    expect(container!.querySelector('[data-agent-id="hidden:human"]')).toBeTruthy();
    expect(container!.querySelector('[data-agent-id="hidden:verify-123"]')).toBeNull();
    expect(window.localStorage.getItem('oa.agents.hidden.v1')).toBe('{"human":true}');
    // 归并只改本页视图，不向服务端写任何东西
    expect(calls.every((url) => url === '/api/agents' || url.includes('/capability-cards')))
      .toBe(true);

    // 重放（重新挂载）恢复本地视图偏好
    act(() => { root!.unmount(); });
    root = createRoot(container!);
    act(() => { root!.render(<AgentsPage />); });
    await flush();
    expect(container!.querySelector('[data-agent-id="hidden:human"]')).toBeTruthy();

    const hideBtn = [...container!.querySelectorAll<HTMLButtonElement>('.agents-hidden-head button')]
      .find((button) => button.textContent === '收起归并')!;
    await act(async () => { hideBtn.click(); });
    await flush();
    expect(container!.querySelector('[data-agent-id="hidden:human"]')).toBeNull();
    expect(window.localStorage.getItem('oa.agents.hidden.v1')).toBe('{"human":false}');
  });

  it('接入向导三屏：复制 MCP 双端点配置 → 会话登记亮灯 → 第一单教学示例', async () => {
    await renderAgents();

    const tabs = [...container!.querySelectorAll<HTMLButtonElement>('.wizard-step-tab')];
    expect(tabs).toHaveLength(3);
    expect(tabs.map((tab) => tab.textContent)).toEqual([
      '1复制 MCP 配置',
      '2连接验证',
      '3第一单',
    ]);

    // 第一屏：双端点 + actor 命名约定
    let screen = container!.querySelector('.wizard-screen')!;
    let text = screen.textContent ?? '';
    expect(text).toContain('http://127.0.0.1:9000/mcp/ontology');
    expect(text).toContain('http://127.0.0.1:9000/mcp/cq');
    expect(text).toContain('actor 命名约定');
    expect(screen.querySelector('.code-block pre')?.textContent)
      .toContain('http://127.0.0.1:9000/mcp/cq');

    // 第二屏：会话登记亮灯
    await act(async () => { tabs[1].click(); });
    await flush();
    screen = container!.querySelector('.wizard-screen')!;
    expect(screen.querySelector('.wizard-light.on')).toBeTruthy();
    expect(screen.textContent).toContain('已登记 1 个会话：连接成功');
    expect(screen.textContent).toContain('claude-code');

    // 第三屏：第一单领取能力卡示例指令（教学演示不落账）
    await act(async () => { tabs[2].click(); });
    await flush();
    screen = container!.querySelector('.wizard-screen')!;
    const select = screen.querySelector<HTMLSelectElement>('select[aria-label="选择示例能力卡"]')!;
    expect(select.options).toHaveLength(6);
    expect(select.value).toBe('modeling-advice');
    expect(screen.querySelector('.code-block pre')?.textContent)
      .toBe('请执行：建模与建议示例指令');
    expect(screen.textContent).toContain('教学演示不落账');

    await act(async () => { setSelectValue(select, 'cq-training'); });
    await flush();
    screen = container!.querySelector('.wizard-screen')!;
    expect(screen.querySelector('.code-block pre')?.textContent)
      .toBe('请执行：题库与训练示例指令');
  });
});
