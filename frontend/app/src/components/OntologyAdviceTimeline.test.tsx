import { act } from 'react';
import { createRoot } from 'react-dom/client';
import type { Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import OntologyAdviceTimeline from './OntologyAdviceTimeline';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const PROPOSAL = {
  id: 'P1', title: '给 Task 补逆属性', category: 'axiom', review: 'approved', status: 'applied',
  created_at: '2026-12-06T10:00:00+00:00',
};

const DETAIL = {
  ontology_id: 'ws-1',
  proposal: {
    ...PROPOSAL,
    diff: { objectProps: [{ id: 'executedBy' }] },
    source: [{ kind: 'text', ref: '体检结论', verified: false }],
    events: [
      { action: 'submit', at: '2026-12-06T10:00:00+00:00', actor_type: 'agent', actor: 'jianmuguan' },
      { action: 'approve_apply', at: '2026-12-06T10:30:00+00:00', actor_type: 'human', actor: 'lianluoguan', note: '预检通过' },
    ],
    preflight: {
      ok: true, checked_at: '2026-12-06T10:20:00+00:00', next: '预检通过（G1/G2/G3/G4 已验）',
      connected_gates: ['G1', 'G2', 'G3', 'G4'], verified_gates: ['G1', 'G2', 'G3', 'G4'],
      deferred_gates: [], baseline: { gates: {}, already_failing: [] },
      gates: {}, diff_check: { ok: true, errors: [] },
      source_check: null, conflict: null, simulation: null,
    },
  },
  actions: [],
};

const AUDIT = {
  ontology_id: 'ws-1',
  entries: [{
    ts: '2026-12-06T10:31:00+00:00', action: 'save', domain: 'agent_task', ontology_id: 'ws-1',
    path: '/tmp/onto.owl', mode: 'overwrite', actor_type: 'human', actor: 'web',
    actor_self_reported: true, reason: '采纳本体改进建议 P1', proposal_id: 'P1',
    outcome: 'ok', before_hash: 'a', after_hash: 'b', before_summary: {}, after_summary: {}, detail: '',
  }],
};

const ROUNDS = {
  ontology_id: 'ws-1', current_round: 'R01-20261206',
  rounds: [{
    round_id: 'R01-20261206', opened_at: '2026-12-06T09:00:00+00:00', closed_at: '',
    opened_count: 1, closed_count: 0, event_count: 4, post_close_count: 0,
    outcome: '', next_round: '', note: '', is_current: true,
  }, {
    round_id: 'IR-20261207-01', opened_at: '2026-12-07T10:00:00+00:00', closed_at: '',
    opened_count: 1, closed_count: 0, event_count: 2, post_close_count: 0,
    outcome: '', next_round: '', note: '', is_current: false,
  }],
};

const RUNS = {
  ontology_id: 'ws-1',
  runs: [{
    suite: 't', ran_at: '2026-12-06T10:40:00+00:00', total: 8, pass: 7, fail: 1,
    cannot_tell: 0, not_tested: 0, coverage_real: 0.875, cases: [],
    actor_type: 'human', actor: 'web', round_id: 'R01-20261206',
  }],
};

let root: Root | null = null;
let container: HTMLDivElement | null = null;

function json(payload: unknown): Response {
  return { ok: true, status: 200, json: async () => payload } as unknown as Response;
}

function stubFetch() {
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const method = String(init?.method || 'GET').toUpperCase();
    if (method !== 'GET') return json({ detail: 'unexpected write' });
    if (url.includes('/advice/P1')) return json(DETAIL);
    if (url.endsWith('/advice')) {
      return json({
        ontology_id: 'ws-1',
        counts: { none: 0, pending: 0, approved: 1, rejected: 0, total: 1, applied: 1 },
        proposals: [PROPOSAL], requests: [],
      });
    }
    if (url.includes('/ontology/audit')) return json(AUDIT);
    if (url.includes('/cq/rounds')) return json(ROUNDS);
    if (url.includes('/cq/runs')) return json(RUNS);
    return json({});
  }));
}

async function flush() {
  await act(async () => {
    for (let i = 0; i < 4; i += 1) await Promise.resolve();
  });
}

beforeEach(() => {
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(() => {
  act(() => root?.unmount());
  root = null;
  container?.remove();
  container = null;
  vi.unstubAllGlobals();
});

describe('改进时间线（#491 / #492）', () => {
  it('单页呈现提出 → 预检 → 人决策 → 写盘 → 回归，节点可展开原始事件', async () => {
    stubFetch();
    act(() => root!.render(<OntologyAdviceTimeline onClose={() => undefined} />));
    await flush();

    const labels = [...container!.querySelectorAll('.oa-timeline-node-head strong')]
      .map((node) => node.textContent);
    expect(labels).toEqual(['提出', '预检', '人决策', '写盘', '回归运行']);
    expect(container!.textContent).toContain('lianluoguan');
    expect(container!.textContent).toContain('（自报）');
    expect(container!.textContent).toContain('7/8 通过');
    expect(container!.querySelectorAll('.oa-timeline-body details').length).toBe(5);
    expect(container!.textContent).not.toContain('决策人可验证');
    expect(vi.mocked(fetch).mock.calls.every(([, init]) =>
      String(init?.method || 'GET').toUpperCase() === 'GET')).toBe(true);
  });

  it('轮次切换后回归节点按轮重取，缺失数据保留占位', async () => {
    stubFetch();
    act(() => root!.render(<OntologyAdviceTimeline onClose={() => undefined} />));
    await flush();

    const select = [...container!.querySelectorAll<HTMLSelectElement>('select')]
      .find((node) => node.parentElement?.textContent?.includes('回归轮次'))!;
    const setValue = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value')!.set!;
    await act(async () => {
      setValue.call(select, 'R01-20261206');
      select.dispatchEvent(new Event('change', { bubbles: true }));
    });
    await flush();

    const runCalls = vi.mocked(fetch).mock.calls.filter(([url]) =>
      String(url).includes('/cq/runs'));
    expect(runCalls.some(([url]) => String(url).includes('round=R01-20261206'))).toBe(true);
  });

  it('#531 回归轮次下拉取 all 视图，IR- 改进轮也在选项里', async () => {
    stubFetch();
    act(() => root!.render(<OntologyAdviceTimeline onClose={() => undefined} />));
    await flush();

    // 缺省 cq 视图会丢掉 IR- 轮；这条时间线必须显式取 all。
    const roundCalls = vi.mocked(fetch).mock.calls.filter(([url]) =>
      String(url).includes('/cq/rounds'));
    expect(roundCalls.length).toBeGreaterThan(0);
    expect(roundCalls.every(([url]) => String(url).includes('kind=all'))).toBe(true);

    const select = [...container!.querySelectorAll<HTMLSelectElement>('select')]
      .find((node) => node.parentElement?.textContent?.includes('回归轮次'))!;
    const options = [...select.options].map((option) => option.value);
    expect(options).toContain('R01-20261206');
    expect(options).toContain('IR-20261207-01');
  });
});
