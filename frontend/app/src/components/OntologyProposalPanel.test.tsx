import { act } from 'react';
import { createRoot } from 'react-dom/client';
import type { Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import OntologyProposalPanel from './OntologyProposalPanel';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const PASS_PREFLIGHT = {
  ok: true,
  checked_at: '2026-11-22T10:00:00+00:00',
  failed_at: null,
  next: '预检通过（G1/G2/G3/G4 已验 + 冲突扫描 + 预演）；可确认写盘。',
  connected_gates: ['G1', 'G2', 'G3', 'G4'],
  verified_gates: ['G1', 'G2', 'G3', 'G4'],
  deferred_gates: [],
  baseline: { gates: {}, already_failing: [] },
  gates: {
    G1: { gate: 'G1', status: 'pass' },
    G2: { gate: 'G2', status: 'pass' },
    G3: { gate: 'G3', status: 'pass' },
    G4: { gate: 'G4', status: 'pass' },
  },
  conflict: { summary: { conflicts: 0, warnings: 0 }, conflicts: [] },
  simulation: {
    current: { total: 10, business: 2 },
    proposed: { total: 14, business: 5 },
    delta: { inferred: 4, business: 3 },
  },
};

const FAIL_PREFLIGHT = {
  ...PASS_PREFLIGHT,
  ok: false,
  failed_at: 'G2',
  next: '预检未通过（G2）：类 Agent 与 Task 声明互斥但存在子类关系；建议保持待审，未写盘。',
  gates: { ...PASS_PREFLIGHT.gates, G2: { gate: 'G2', status: 'fail', remediation: '回 S2 修公理' } },
  conflict: { summary: { conflicts: 1, warnings: 0 }, conflicts: [{ type: 'disjoint_axiom_violation' }] },
};

const PREVIEW_CRITERIA = [
  { criterion: 'advice_event_coverage', label: '本轮建议事件全部可在时间线按轮查到', result: 'pass' },
  { criterion: 'human_adoption', label: '采纳动作的操作者是人', result: 'pass' },
  { criterion: 'write_audit_complete', label: '写盘有结构化审计，改前改后可查', result: 'not_applicable' },
  { criterion: 'regression_not_degraded', label: '写盘后回归通过数不低于写盘前', result: 'pass' },
];

interface RequestItem {
  id: string;
  title: string;
  detail?: string;
  note?: string;
  status: string;
  status_label: string;
  schema_version: number;
  answered_by?: string;
  migrated_from?: string;
}

interface StubOptions {
  preflight?: typeof PASS_PREFLIGHT | typeof FAIL_PREFLIGHT;
  startRound?: string;
  empty?: boolean;
}

function stubFetch(options: StubOptions = {}) {
  const calls: { url: string; method: string; body: unknown }[] = [];
  let review = 'pending';
  let status = 'draft';
  let preflight = options.preflight ?? PASS_PREFLIGHT;
  let currentRound = options.startRound ?? 'IR-20261208-01';
  let rounds = currentRound
    ? [{
      round_id: currentRound, opened_at: '2026-12-08T09:00:00+00:00', closed_at: '',
      opened_count: 1, closed_count: 0, event_count: 1, outcome: '', next_round: '',
      note: '', is_current: true, post_close_count: 0,
    }]
    : [];
  let requests: RequestItem[] = [
    { id: 'R1', title: '补业务公理', detail: '范围只改断言', status: 'pending', status_label: '待响应', schema_version: 2 },
    { id: 'R2', title: '补逆属性', status: 'answered', status_label: '已响应', schema_version: 2, answered_by: 'P1' },
    { id: 'R3', title: '旧备注任务', note: '旧备注任务\n旧说明', status: 'withdrawn', status_label: '已撤销', schema_version: 1, migrated_from: 'v1' },
  ];
  let proposals = [{
    id: 'P1', title: '给 Task 补一条 inverseOf', category: 'axiom', category_label: '补公理',
    review, status, revision: 0, round_id: currentRound || '', request_id: 'R2',
  }];

  const detail = (id: string) => ({
    ontology_id: 'agent_task',
    proposal: {
      ...(proposals.find((item) => item.id === id) ?? proposals[0]),
      review,
      status,
      why: '逆属性能让「谁能执行任务」双向可查。',
      expected: '预期多推出 3 条业务结论。',
      risk: '无已知风险。',
      diff: { objectProps: [{ id: 'executedBy', inverseOf: 'can_execute' }] },
      source: [
        { kind: 'iri', ref: 'Task', note: '体检缺口', verified: true },
        { kind: 'text', ref: '体检结论：业务派生不足', verified: false },
      ],
      events: review === 'pending' ? [] : [{ action: 'revise', at: '2026-11-22T11:00:00+00:00', note: '父类选错' }],
      preflight: null,
      request: id === 'P1' ? requests.find((item) => item.id === 'R2') : undefined,
    },
    actions: status === 'applied' ? [] : [
      { action: 'approve_apply', label: '采纳并写入本体', effect: '', requires_preflight: true },
      { action: 'revise', label: '退回修改', effect: '' },
      { action: 'reject', label: '拒绝', effect: '' },
      { action: 'defer', label: '暂缓', effect: '' },
    ],
  });

  const list = (params: URLSearchParams) => {
    const wanted = params.get('request_status') ?? '';
    const visibleRequests = wanted
      ? requests.filter((item) => item.status === wanted)
      : requests.filter((item) => item.status === 'pending' || item.status === 'answered');
    const requestCounts = {
      pending: requests.filter((item) => item.status === 'pending').length,
      answered: requests.filter((item) => item.status === 'answered').length,
      withdrawn: requests.filter((item) => item.status === 'withdrawn').length,
      total: requests.length,
    };
    if (options.empty) {
      return {
        ontology_id: 'agent_task',
        counts: {
          none: 0, pending: 0, approved: 0, rejected: 0,
          total: 0, applied: 0,
          requests: { pending: 0, answered: 0, withdrawn: 0, total: 0 },
        },
        proposals: [],
        requests: [],
        updated_at: null,
      };
    }
    return {
      ontology_id: 'agent_task',
      counts: {
        none: 0, pending: review === 'pending' ? 1 : 0, approved: 0, rejected: 0,
        total: 1, applied: status === 'applied' ? 1 : 0, requests: requestCounts,
      },
      proposals: proposals.map((item) => ({ ...item, review, status })),
      requests: visibleRequests,
      updated_at: null,
    };
  };

  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), 'http://localhost');
    const path = url.pathname;
    const method = String(init?.method || 'GET').toUpperCase();
    const body = init?.body ? JSON.parse(String(init.body)) : undefined;
    calls.push({ url: url.pathname + url.search, method, body });
    const json = (payload: unknown) => new Response(JSON.stringify(payload), {
      status: 200, headers: { 'Content-Type': 'application/json' },
    });

    if (path === '/api/domains/current/advice' && method === 'GET') return json(list(url.searchParams));
    if (/^\/api\/domains\/current\/advice\/P\d+$/.test(path) && method === 'GET') {
      return json(detail(path.split('/').pop() as string));
    }
    if (path.endsWith('/preflight')) {
      return json({ proposal_id: 'P1', preflight });
    }
    if (path.endsWith('/disposition')) {
      const proposalId = path.split('/').slice(-2)[0];
      const action = String(body?.action);
      if (action === 'approve_apply') { review = 'approved'; status = 'applied'; }
      if (action === 'revise') review = 'pending';
      const roundId = String(body?.round_id || '');
      if (roundId) {
        proposals = proposals.map((item) => (
          item.id === proposalId ? { ...item, round_id: roundId } : item
        ));
      }
      return json({
        action, label: action === 'approve_apply' ? '采纳并写入本体' : '退回修改',
        effect: '', note: '', review, status, idempotent: false,
        actions: status === 'applied' ? [] : [{ action: 'revise', label: '退回修改', effect: '' }],
        write: action === 'approve_apply' ? { preflight, save: { mode: 'overwrite' } } : null,
      });
    }
    if (path === '/api/domains/current/advice/requests' && method === 'POST') {
      const item: RequestItem = {
        id: `R${requests.length + 1}`,
        title: String(body?.title || ''),
        detail: String(body?.detail || ''),
        status: 'pending',
        status_label: '待响应',
        schema_version: 2,
      };
      requests = [item, ...requests];
      return json({ request: item });
    }
    if (path.startsWith('/api/domains/current/advice/requests/') && method === 'DELETE') {
      const id = path.split('/').pop() as string;
      requests = requests.map((item) => (
        item.id === id ? { ...item, status: 'withdrawn', status_label: '已撤销' } : item
      ));
      return json({ request: requests.find((item) => item.id === id) });
    }
    if (path === '/api/domains/current/cq/rounds' && method === 'GET') {
      return json({ ontology_id: 'agent_task', current_round: currentRound, rounds });
    }
    if (path === '/api/domains/current/advice/rounds/preview' && method === 'GET') {
      return json({
        round_id: url.searchParams.get('round_id'),
        recommended_outcome: 'closed',
        criteria: PREVIEW_CRITERIA,
      });
    }
    if (path === '/api/domains/current/advice/round/open' && method === 'POST') {
      currentRound = String(body?.round_id || 'IR-20261208-02');
      rounds = [{
        round_id: currentRound, opened_at: '2026-12-08T10:00:00+00:00', closed_at: '',
        opened_count: 1, closed_count: 0, event_count: 1, outcome: '', next_round: '',
        note: '', is_current: true, post_close_count: 0,
      }, ...rounds];
      return json({ round_id: currentRound, event: {}, current_round: currentRound, rounds });
    }
    if (path === '/api/domains/current/advice/round/close' && method === 'POST') {
      const roundId = String(body?.round_id || currentRound);
      currentRound = '';
      rounds = rounds.map((item) => (
        item.round_id === roundId
          ? { ...item, closed_count: 1, outcome: String(body?.outcome || 'closed'), is_current: false }
          : item
      ));
      return json({
        round_id: roundId, recommended_outcome: 'closed',
        outcome: String(body?.outcome || 'closed'), criteria: PREVIEW_CRITERIA,
        event: {}, current_round: '', rounds,
      });
    }
    if (path.endsWith('/advice/prompts')) {
      return json({
        ontology_id: 'agent_task', source: 'default',
        config: {
          description: '建议提示词',
          advice_generation: {
            category_taxonomy: { axiom: '补公理', terminology: '术语' },
            category_mix: { axiom: 3, terminology: 2 },
            writing_rules: ['一条建议只做一件事'],
            forbidden_fields: ['gates / gate_trace：由系统写入'],
            output_format: '提交时给出 title / category / diff。',
            diff_shape: '只接受编辑模型形状。',
          },
        },
      });
    }
    if (path.endsWith('/advice/requirements')) {
      return json({ ontology_id: 'agent_task', source: 'empty', count: 0, items: [] });
    }
    return new Response(JSON.stringify({ detail: `未覆盖的请求 ${method} ${path}` }), { status: 404 });
  }));
  return { calls, setPreflight: (next: typeof PASS_PREFLIGHT) => { preflight = next; } };
}

describe('OntologyProposalPanel', () => {
  let container: HTMLDivElement;
  let root: Root;

  beforeEach(() => {
    container = document.createElement('div');
    document.body.appendChild(container);
    root = createRoot(container);
  });

  afterEach(() => {
    act(() => root.unmount());
    container.remove();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  async function flush() {
    for (let i = 0; i < 10; i += 1) {
      await act(async () => { await Promise.resolve(); });
    }
  }

  async function setInput(element: HTMLInputElement | HTMLTextAreaElement, value: string) {
    const proto = element instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    const setValue = Object.getOwnPropertyDescriptor(proto, 'value')?.set;
    await act(async () => {
      setValue?.call(element, value);
      element.dispatchEvent(new Event('input', { bubbles: true }));
    });
  }

  async function setSelect(element: HTMLSelectElement, value: string) {
    const setValue = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value')?.set;
    await act(async () => {
      setValue?.call(element, value);
      element.dispatchEvent(new Event('change', { bubbles: true }));
    });
  }

  function button(text: string) {
    return Array.from(container.querySelectorAll('button')).find((item) =>
      (item.textContent ?? '').includes(text)) as HTMLButtonElement | undefined;
  }

  it('列出建议并渲染后端下发的四个动作', async () => {
    stubFetch();
    await act(async () => {
      root.render(<OntologyProposalPanel />);
    });
    await flush();
    const text = container.textContent ?? '';
    expect(text).toContain('待审 1');
    expect(text).toContain('给 Task 补一条 inverseOf');
    expect(text).toContain('采纳并写入本体（先跑预检）');
    expect(text).toContain('退回修改');
    expect(text).toContain('拒绝');
    expect(text).toContain('暂缓');
  });

  it('采纳先跑预检，通过后才出现确认写盘；写盘后通知外层刷新', async () => {
    const stub = stubFetch();
    const onApplied = vi.fn();
    await act(async () => {
      root.render(<OntologyProposalPanel onApplied={onApplied} />);
    });
    await flush();

    await act(async () => { button('采纳并写入本体')?.click(); });
    await flush();
    expect(stub.calls.some((call) => call.url.includes('/advice/P1/preflight'))).toBe(true);
    expect(container.textContent).toContain('预检通过（G1/G2/G3/G4 已验');
    expect(container.textContent).not.toContain('第二期接入');
    expect(container.textContent).toContain('已核验 IRI');
    expect(container.textContent).toContain('未核验');

    const confirm = button('确认写盘');
    expect(confirm).toBeTruthy();
    await act(async () => { confirm?.click(); });
    await flush();
    expect(onApplied).toHaveBeenCalled();
    expect(container.textContent).toContain('已落地');
  });

  it('预检失败时主按钮变「查看原因并退回」，不留死按钮', async () => {
    stubFetch({ preflight: FAIL_PREFLIGHT });
    await act(async () => {
      root.render(<OntologyProposalPanel />);
    });
    await flush();

    await act(async () => { button('采纳并写入本体')?.click(); });
    await flush();
    expect(container.textContent).toContain('预检未通过');
    expect(container.textContent).toContain('查看原因并退回');
    expect(button('确认写盘')).toBeUndefined();
  });

  it('工具栏「刷新」重读列表并重置父级探测基线', async () => {
    const stub = stubFetch();
    const onBaselineReset = vi.fn();
    await act(async () => {
      root.render(<OntologyProposalPanel onBaselineReset={onBaselineReset} />);
    });
    await flush();
    const listCalls = () => stub.calls.filter((call) =>
      call.url.startsWith('/api/domains/current/advice?') && call.method === 'GET').length;
    const before = listCalls();
    await act(async () => { button('刷新')?.click(); });
    await flush();
    expect(listCalls()).toBeGreaterThan(before);
    expect(onBaselineReset).toHaveBeenCalled();
  });

  it('请求弹窗要求标题必填，提交 title + detail 而不是旧 note', async () => {
    const stub = stubFetch();
    await act(async () => {
      root.render(<OntologyProposalPanel />);
    });
    await flush();

    await act(async () => { button('请求提议')?.click(); });
    await flush();
    expect(container.textContent).toContain('只登记任务单，不代智能体创作');

    const send = button('发出请求');
    expect(send?.disabled).toBe(true);

    const title = container.querySelector('input[aria-label="任务标题"]') as HTMLInputElement;
    await setInput(title, '补几条公理');
    await flush();
    expect(button('发出请求')?.disabled).toBe(false);

    const detailInput = container.querySelector('textarea[aria-label="补充说明"]') as HTMLTextAreaElement;
    await setInput(detailInput, '范围只改断言');
    await flush();

    await act(async () => { button('发出请求')?.click(); });
    await flush();
    const posted = stub.calls.find((call) =>
      call.url === '/api/domains/current/advice/requests' && call.method === 'POST');
    expect(posted?.body).toEqual({ title: '补几条公理', detail: '范围只改断言' });
  });

  it('请求卡是 R{n} · 标题 + 状态 chip，补充说明默认折叠、点击展开', async () => {
    stubFetch();
    await act(async () => {
      root.render(<OntologyProposalPanel />);
    });
    await flush();
    const text = container.textContent ?? '';
    expect(text).toContain('R1');
    expect(text).toContain('补业务公理');
    expect(text).toContain('待响应');

    const details = container.querySelector('.oa-request-detail') as HTMLDetailsElement;
    expect(details).toBeTruthy();
    expect(details.open).toBe(false);
    await act(async () => {
      (details.querySelector('summary') as HTMLElement).click();
    });
    expect(details.open).toBe(true);
  });

  it('请求状态筛选默认传 pending，切到已响应出现回链并降低饱和度', async () => {
    const stub = stubFetch();
    await act(async () => {
      root.render(<OntologyProposalPanel />);
    });
    await flush();

    const firstList = stub.calls.find((call) =>
      call.url.startsWith('/api/domains/current/advice?'));
    expect(firstList?.url).toContain('request_status=pending');
    expect(container.textContent).not.toContain('↳ 响应于');

    const filter = container.querySelector('select[aria-label="请求状态筛选"]') as HTMLSelectElement;
    await setSelect(filter, 'answered');
    await flush();

    const answeredCall = [...stub.calls].reverse().find((call) =>
      call.url.startsWith('/api/domains/current/advice?'));
    expect(answeredCall?.url).toContain('request_status=answered');
    expect(container.textContent).toContain('↳ 响应于 P1：给 Task 补一条 inverseOf');
    expect(container.querySelector('.oa-proposal-item.request-answered')).toBeTruthy();
  });

  it('建议详情显示 request_id 对应的请求标题与轮号', async () => {
    stubFetch();
    await act(async () => {
      root.render(<OntologyProposalPanel />);
    });
    await flush();
    const text = container.textContent ?? '';
    expect(text).toContain('响应请求');
    expect(text).toContain('R2');
    expect(text).toContain('补逆属性');
    expect(text).toContain('IR-20261208-01');
  });

  it('面板头部显示当前轮；收轮前预览四条判据，确认后回落「未发起新一轮」', async () => {
    const stub = stubFetch();
    await act(async () => {
      root.render(<OntologyProposalPanel />);
    });
    await flush();
    expect(container.textContent).toContain('改进轮进行中 IR-20261208-01');

    const closeBtn = button('收轮')!;
    expect(closeBtn.getAttribute('title')).toContain('先看四条判据预览，再确认归档');
    await act(async () => { closeBtn.click(); });
    await flush();
    const previewCall = stub.calls.find((call) =>
      call.url.includes('/advice/rounds/preview'));
    expect(previewCall?.url).toContain('round_id=IR-20261208-01');
    const text = container.textContent ?? '';
    expect(text).toContain('本轮建议事件全部可在时间线按轮查到');
    expect(text).toContain('采纳动作的操作者是人');
    expect(text).toContain('写盘有结构化审计，改前改后可查');
    expect(text).toContain('写盘后回归通过数不低于写盘前');

    await act(async () => { button('确认收轮')?.click(); });
    await flush();
    expect(container.textContent).toContain('未发起新一轮');
  });

  it('发起新一轮成功后头部从未发起更新为当前轮', async () => {
    stubFetch({ startRound: '' });
    await act(async () => {
      root.render(<OntologyProposalPanel />);
    });
    await flush();
    expect(container.textContent).toContain('未发起新一轮');

    await act(async () => { button('发起新一轮')?.click(); });
    await flush();
    const roundInput = container.querySelector('input[aria-label="轮次号"]') as HTMLInputElement;
    await setInput(roundInput, 'IR-20261208-09');
    await act(async () => { button('确认发起新一轮')?.click(); });
    await flush();
    expect(container.textContent).toContain('改进轮进行中 IR-20261208-09');
  });

  it('处置时默认勾选归入当前轮，并随请求体发给后端', async () => {
    const stub = stubFetch();
    await act(async () => {
      root.render(<OntologyProposalPanel />);
    });
    await flush();

    const assign = container.querySelector('.oa-proposal-round-assign input') as HTMLInputElement;
    expect(assign).toBeTruthy();
    expect(assign.checked).toBe(true);

    await act(async () => { button('暂缓')?.click(); });
    await flush();
    const disposed = stub.calls.find((call) => call.url.endsWith('/advice/P1/disposition'));
    expect(disposed?.body).toMatchObject({ action: 'defer', round_id: 'IR-20261208-01' });
  });

  it('#641 P1-6 三个主筛选常驻，运营态与轮次收进「更多筛选」', async () => {
    stubFetch();
    await act(async () => {
      root.render(<OntologyProposalPanel />);
    });
    await flush();
    const main = container.querySelector('.oa-proposal-filters-main')!;
    expect(main.querySelectorAll('select')).toHaveLength(3);
    expect(main.querySelector('select[aria-label="审核态筛选"]')).toBeTruthy();
    expect(main.querySelector('select[aria-label="类别筛选"]')).toBeTruthy();
    expect(main.querySelector('select[aria-label="请求状态筛选"]')).toBeTruthy();
    expect(container.querySelector('select[aria-label="运营态筛选"]')).toBeNull();
    expect(container.querySelector('select[aria-label="轮次筛选"]')).toBeNull();

    await act(async () => { button('更多筛选')?.click(); });
    expect(container.querySelector('select[aria-label="运营态筛选"]')).toBeTruthy();
    expect(container.querySelector('select[aria-label="轮次筛选"]')).toBeTruthy();
    expect(button('收起筛选')).toBeTruthy();
  });

  it('#641 P1-6 无建议时详情区居中给智能体提交与手动登记两条路径', async () => {
    stubFetch({ empty: true });
    const writeText = vi.fn(async (_text: string) => undefined);
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true });
    await act(async () => {
      root.render(<OntologyProposalPanel />);
    });
    await flush();
    const empty = container.querySelector('.oa-proposal-empty-detail')!;
    expect(empty).toBeTruthy();
    const copy = button('让智能体提交建议（复制 MCP 指令）')!;
    expect(copy).toBeTruthy();
    expect(button('手动登记一条')).toBeTruthy();
    await act(async () => { copy.click(); });
    expect(writeText).toHaveBeenCalled();
    const copied = String(writeText.mock.calls[0][0]);
    expect(copied).toContain('ontology_advice_context');
    expect(copied).toContain('ontology_advice_shape');
    expect(copied).toContain('ontology_advice_submit');
  });
});
