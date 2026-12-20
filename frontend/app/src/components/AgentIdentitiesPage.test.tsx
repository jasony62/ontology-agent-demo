import { act } from 'react';
import { createRoot } from 'react-dom/client';
import type { Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { AgentCard, AgentClient, AgentsResponse } from '../api/client';
import AgentIdentitiesPage from './AgentIdentitiesPage';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const ROLES = [
  ['guanjia', '训练管家', true], ['MD', '知识获取', true], ['jianmoguan', '建模官', true],
  ['chutiguan', '出题官', true], ['zhengjuguan', '证据官', true], ['AD', '断言质检', true],
  ['AU', '裁定放行岗', false],
].map(([code, name, hasCard]) => ({
  code: String(code), name: String(name), aliases: [String(code)],
  has_agent_card: Boolean(hasCard), non_delegable: !hasCard,
  capability_cards: [], responsibility: `${name}职责`,
}));

function client(id: string, name: string, connections: number, extra: Partial<AgentClient> = {}): AgentClient {
  return {
    id, name, unsigned: false, role: null, role_label: '',
    connections, tool_calls: 0, write_actions: 0, production: false, last_tool: '',
    first_seen_at: '2026-12-16T07:00:00+00:00', last_seen_at: '2026-12-16T07:30:00+00:00',
    endpoints: ['/mcp/ontology'], sessions: [], hidden: false, hidden_reason: '', hidden_group: '',
    ...extra,
  };
}

function card(patch: Partial<AgentCard> & Pick<AgentCard, 'id' | 'kind' | 'name'>): AgentCard {
  const third = {
    key: 'third', label: '第三指标', value: null, display: '—', available: false, source: '',
  };
  return {
    identity_kind: patch.kind, actor: '', actor_type: '', role: null, role_label: '',
    default_hidden: false, hidden_reason: '', hidden_group: '',
    metrics: [], recent_at: null, trace_total: 0, third_metric: third,
    sources: [], capability_cards: [], ...patch,
  };
}

const AGENTS: AgentsResponse = {
  version: 2,
  domain: 'agent_task',
  display_name: '智能体任务领域',
  imported: false,
  generated_at: '2026-12-20T22:41:00+00:00',
  replayable: true,
  empty: false,
  summary: {
    events: {
      agent_total: 4, named: 2, anonymous: 2, anonymous_ratio: 0.5, anonymous_ratio_display: '50%',
      hidden_human: 12, hidden_other: 0,
      recent_at: '2026-12-16T10:12:00+00:00', recent_at_display: '2026-12-16 10:12',
    },
    connections: {
      clients: 5, production_clients: 0, idle_clients: 5, total: 11, tool_calls: 0, write_actions: 0,
      hidden_clients: 1, hidden_total: 13,
      recent_at: '2026-12-16T10:12:00+00:00', recent_at_display: '2026-12-16 10:12',
    },
    other_channels: { connections: 49, tool_calls: 67, write_actions: 22, by_domain: [] },
  },
  human: { events: 12, recent_at: null, recent_at_display: '—', note: 'human 留痕默认隐藏。' },
  cards: [
    card({
      id: 'agent:agent', kind: 'agent', identity_kind: 'named', name: 'agent',
      actor: 'agent', actor_type: 'agent', trace_total: 2, recent_at: '2026-12-16T10:12:00+00:00',
    }),
    card({
      id: 'anonymous', kind: 'anonymous', identity_kind: 'anonymous', name: '匿名通道（mcp）',
      anonymous_events: 2, anonymous_ratio: 0.5, anonymous_ratio_display: '50%',
      trace_total: 2, recent_at: '2026-12-08T12:14:00+00:00',
    }),
  ],
  clients: [
    client('client:__unsigned__', '未署名客户端', 4, { unsigned: true }),
    client('client:v', 'v', 3),
    client('client:t', 't', 2),
    client('client:check', 'check', 1),
    client('client:probe', 'probe', 1),
    client('client:oa-verify', 'oa-verify', 13, {
      hidden: true, hidden_reason: '测试残留', hidden_group: 'test',
    }),
  ],
  project_development: {
    unavailable: false,
    role_labels: {
      knowledge: '知识获取', modeling: '本体建模', evidence: '证据整理',
      quality: '质检/复核', question: '出题官', training: '训练管家',
    },
    projects: 1, active: 1, agents: 1, submissions: 18,
    recent_at: '2026-12-20T23:05:00+00:00',
    items: [{
      id: 'proj_fea3b17273', name: '合同解析', package_name: 'contract-parse', status: 'needs_fix',
      team_template: 'light', team_template_label: '轻量', agents: 1,
      roles: ['knowledge', 'modeling', 'evidence', 'quality', 'question', 'training'],
      roles_merged: true,
      team_agents: [{
        agent_id: 'team_9213b7c8-agent-1',
        roles: ['knowledge', 'modeling', 'evidence', 'quality', 'question', 'training'],
      }],
      tokens_issued: 0, submissions: 18,
      last_submission_at: '2026-12-20T22:55:00+00:00',
      submitter: 'agent:proj_fea3b17273', submitter_bound: false,
      last_validation: { at: '2026-12-20T23:00:00+00:00', result: 'failed', artifact_seq: 18, message: '包名不合法' },
      last_activity: '2026-12-20T23:05:00+00:00',
    }],
  },
  roles: ROLES,
  actor_convention: '写工具 actor 用小写字母开头。',
  mcp: {
    transport: 'streamable-http', url: 'http://127.0.0.1:9000/mcp/ontology',
    cq_url: 'http://127.0.0.1:9000/mcp/cq', domain: 'agent_task', port: 9000,
    start_command: '', stdio_command: '',
  },
  wizard: { steps: [] },
};

let root: Root | null = null;
let container: HTMLDivElement | null = null;
const flush = async () => {
  await act(async () => {
    await Promise.resolve();
    await new Promise((resolve) => { setTimeout(resolve, 0); });
  });
};

function stubAgents(body: AgentsResponse = AGENTS) {
  const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input);
    if (url.endsWith('/api/agents')) {
      return { ok: true, status: 200, statusText: 'OK', json: async () => body } as unknown as Response;
    }
    throw new Error(`unexpected fetch ${url}`);
  });
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
}

async function renderPage(body: AgentsResponse = AGENTS) {
  const fetchMock = stubAgents(body);
  act(() => { root!.render(<AgentIdentitiesPage />); });
  await flush();
  return fetchMock;
}

beforeEach(() => {
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(() => {
  act(() => { root?.unmount(); });
  container?.remove();
  container = null;
  root = null;
  vi.unstubAllGlobals();
});

describe('#725 智能体与岗位页', () => {
  it('状态条按来源分列，不合成总数，不出现 qwenpaw', async () => {
    const fetchMock = await renderPage();
    const page = container!.querySelector('.agents-identity-page')!;
    const status = page.querySelector('.agents-identity-status')!.textContent ?? '';
    expect(status).toContain('有记录的外部智能体身份 2 个');
    expect(status).toContain('项目开发 1 个（合同解析 · 6 角色合并 · 18 次提交）');
    expect(status).toContain('领域账本 1 个（agent · 自报 · 2 条事件）');
    expect(status).toContain('另有仅连接客户端 5 个、匿名事件 2 条、测试残留 1 组（13 次连接）');
    expect(page.textContent).not.toContain('qwenpaw');
    expect(fetchMock.mock.calls.map((call) => String(call[0]))).toEqual(['/api/agents']);
  });

  it('项目开发智能体卡：团队绑定 6 角色、token 0 提示、提交者未绑定与接入行', async () => {
    await renderPage();
    const card = container!.querySelector('.agents-identity-project-card')!;
    expect(card).toBeTruthy();
    expect(card.textContent).toContain('合同解析');
    expect(card.textContent).toContain('contract-parse');
    expect(card.textContent).toContain('待修复');
    expect(card.textContent).toContain('轻量模板');
    expect(card.textContent).toContain('team_9213b7c8-agent-1');
    for (const name of ['知识获取', '本体建模', '证据整理', '质检/复核', '出题官', '训练管家']) {
      expect(card.textContent).toContain(name);
    }
    expect(card.textContent).toContain('提交 18 次');
    expect(card.textContent).toContain('agent:proj_fea3b17273');
    expect(card.textContent).toContain('未绑定角色组');
    expect(card.textContent).toContain('token 0 个');
    expect(card.textContent).toContain('角色只是团队文件里的分配，尚未经 token 校验');
    expect(card.textContent).toContain('/mcp/project');
    expect(card.textContent).toContain('项目级 AGENT_TOKEN');
    expect(card.textContent).toContain('领域中心 → 项目 → 交接');
    expect(card.textContent).toContain('尚未签发项目 token');
    expect(card.querySelector<HTMLAnchorElement>('a[href="#/access/mcp?section=project-channel"]')).toBeTruthy();
    expect(card.querySelector<HTMLAnchorElement>('a[href="#/domains/projects"]')).toBeTruthy();
    expect(card.textContent).not.toMatch(/oa_agent_/);
  });

  it('七席 0/7 全空态、未归岗位 2 项、仅连接 5 行与测试残留折叠', async () => {
    await renderPage();
    const page = container!.querySelector('.agents-identity-page')!;
    const seats = page.querySelector('.agents-identity-section[aria-label="领域训练七席"]')!;
    expect(seats.textContent).toContain('领域训练 · 七席（0/7）');
    const seatCards = [...seats.querySelectorAll('.agents-identity-seat')];
    expect(seatCards).toHaveLength(7);
    for (const seat of seatCards) expect(seat.textContent).toContain('暂无登记');
    const au = seatCards.find((seat) => seat.getAttribute('data-role-code') === 'AU')!;
    expect(au.textContent).toContain('无智能体卡 · 不可委托');
    expect([...seats.querySelectorAll('button')].some((btn) => /登记|绑定/.test(btn.textContent || ''))).toBe(false);

    const unassigned = seats.querySelector('.agents-identity-unassigned')!;
    expect(seats.textContent).toContain('未归岗位的账本身份（2）');
    const rows = [...unassigned.querySelectorAll('li')];
    expect(rows).toHaveLength(2);
    expect(rows[0].textContent).toContain('agent');
    expect(rows[0].textContent).toContain('2 条事件');
    expect(rows[0].textContent).toContain('不是七席别名');
    expect(rows[1].textContent).toContain('匿名通道');
    expect(rows[1].textContent).toContain('mcp');

    const clients = page.querySelector('.agents-identity-section[aria-label="仅连接的 MCP 客户端"]')!;
    expect(clients.textContent).toContain('仅连接的 MCP 客户端（5 个 · 11 次连接）');
    const tableRows = [...clients.querySelectorAll('.agents-identity-clients-table tbody tr')];
    expect(tableRows).toHaveLength(5);
    expect(tableRows.map((row) => row.querySelector('td')?.textContent)).toEqual([
      '未署名客户端', 'v', 't', 'check', 'probe',
    ]);
    for (const row of tableRows) {
      const cells = [...row.querySelectorAll('td')].map((td) => td.textContent);
      expect(cells[3]).toBe('0');
    }
    const hiddenFold = clients.querySelector<HTMLDetailsElement>('.agents-identity-hidden-clients')!;
    expect(hiddenFold.open).toBe(false);
    expect(hiddenFold.textContent).toContain('测试残留（1 组）');
    expect(hiddenFold.textContent).toContain('oa-verify');
    expect(hiddenFold.textContent).toContain('1 个客户端');
    expect(hiddenFold.textContent).toContain('13 次连接');
    expect(page.textContent).toContain('只读、可重算；不签发 token、不做权限校验，也不托管智能体进程。');
    expect(page.querySelector('a[href="#/access/roster"]')?.textContent).toBe('名册查看联动与连接记录');
  });

  it('unavailable=true 只降级项目组，七席与客户端照常', async () => {
    await renderPage({
      ...AGENTS,
      project_development: {
        unavailable: true, role_labels: {}, projects: 0, active: 0,
        agents: 0, submissions: 0, recent_at: null, items: [],
      },
    });
    const page = container!.querySelector('.agents-identity-page')!;
    expect(page.querySelector('.agents-identity-section[aria-label="项目开发智能体"]')?.textContent)
      .toContain('项目开发数据暂不可用');
    expect(page.textContent).toContain('领域训练 · 七席（0/7）');
    expect(page.textContent).toContain('仅连接的 MCP 客户端（5 个 · 11 次连接）');
  });
});
