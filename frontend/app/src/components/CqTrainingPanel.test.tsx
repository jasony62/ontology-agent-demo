import { act } from 'react';
import { createRoot } from 'react-dom/client';
import type { Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { CqDecision, CqLifecycleCase, CqResumeResponse } from '../api/client';
import CqTrainingPanel from './CqTrainingPanel';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const DECISION = {
  decision_id: 'd-1', kind: 'expectation', question: '期望口径是什么？',
  options: ['A', 'B'], recommended: 'A', reason: 'A 与本体重合（attribution_conclusion）',
  background: '需要确认题目口径（见 context_gaps）',
  context: '这题能对上本体里的「绩效等级」，目前查到 0 条证据。上次回归没通过。',
  case_id: 'Q1', status: 'pending',
};

const RESOLVED = {
  decision_id: 'd-2', kind: 'expectation', question: '已决题怎么处理？',
  options: ['A', 'B'], recommended: 'A', reason: '理由', background: '背景',
  case_id: 'Q2', status: 'resolved', conclusion: 'adopt', basis: 'self', authorized: true,
  latest_feedback: { option: 'A', conclusion: 'adopt', basis: 'self', authorized: true },
};

const RESUME: CqResumeResponse = {
  ontology_id: 'ws-1',
  depth: 'snapshot',
  current_round: 'R02-MVP-20261205',
  summary: {
    total: 2, by_type: {}, by_status: {}, located: 1, answerable: 1, gap: 1,
    coverage_light: 0.5, coverage_real: 0.5, pending_decisions: 1,
  },
  last_regression: null,
  pending_decisions: [DECISION],
  resolved_decisions: [RESOLVED],
  pending_followups: [],
  counts: { followup: 0, pending: 1, resolved: 1 },
  circuit_breaker: { open: false },
  iterations: [],
  recent_iteration: null,
  intent_pending: [],
  lifecycle: {
    summary: {
      questions: 2,
      stages: { authored: 0, regression: 0, pending: 1, resolved: 1, fixing: 0, passed: 0, followup: 0 },
      pending_questions: 1,
      resolved_questions: 1,
      followup_questions: 0,
      failed_questions: 0,
      passed_questions: 0,
      decision_counts: { pending: 1, followup: 0, resolved: 1 },
      circuit_breaker: { open: false },
      coverage_real: 0.5,
    },
    cases: [{
      case_id: 'Q1', cq: '期望口径是什么？', status: 'active', expected_type: 'expectation',
      assertion_summary: '应判定为「是」', located: true, answerable: true,
      stage: 'pending', stage_label: '待裁定', priority: 1, failure_triggered: false,
      activity_at: '2026-11-15T00:00:00+00:00', last_run: null, intent_pending: false,
      decisions: [DECISION], pending_decision: DECISION, latest_decision: DECISION,
      iterations: [],
    }, {
      case_id: 'Q2', cq: '已决题怎么处理？', status: 'active', expected_type: 'expectation',
      assertion_summary: '应判定为「是」', located: true, answerable: true,
      stage: 'resolved', stage_label: '已裁定', priority: 4, failure_triggered: false,
      activity_at: '2026-11-15T00:01:00+00:00', last_run: null, intent_pending: false,
      decisions: [RESOLVED], pending_decision: null, latest_decision: RESOLVED,
      iterations: [],
    }],
  },
  next_actions: [{
    action_id: 'a1', action: 'generate_cases', status: 'pending',
    requested_at: '2026-11-16T00:25:48+00:00',
  }],
  context_gaps: [{ gap_type: 'G1', object: 'last_regression', suggestion: '补一条归因结论（attribution_conclusion）' }],
  next_suggested: { action: 'close_gaps', count: 1, text: '先补齐 1 项缺口（见 context_gaps）' },
};

let root: Root | null = null;
let container: HTMLDivElement | null = null;

function stubFetch(
  resume: CqResumeResponse = RESUME,
  options: { failResume?: boolean; decisionError?: unknown } = {},
) {
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const method = String(init?.method || 'GET').toUpperCase();
    if (url.includes('/cq/decision') && method === 'POST') {
      if (options.decisionError) {
        return {
          ok: false, status: 422, statusText: 'Unprocessable Entity',
          json: async () => ({ detail: options.decisionError }),
        } as unknown as Response;
      }
      return {
        ok: true, status: 200,
        json: async () => ({ ontology_id: 'ws-1', action: 'feedback', decision_id: 'd-1', status: 'resolved' }),
      } as unknown as Response;
    }
    if (url.includes('/cq/cases/request') && method === 'POST') {
      return {
        ok: true, status: 200,
        json: async () => ({ ok: true, action: { action_id: 'a2', action: 'generate_cases' } }),
      } as unknown as Response;
    }
    if (url.includes('/cq/actions/') && url.endsWith('/complete') && method === 'POST') {
      return {
        ok: true, status: 200,
        json: async () => ({ ok: true, event: { action_id: 'a1', status: 'cancelled' } }),
      } as unknown as Response;
    }
    if (url.includes('/cq/cases/Q1/events')) {
      return {
        ok: true, status: 200,
        json: async () => ({ ontology_id: 'ws-1', case_id: 'Q1', items: [
          { source: 'training', category: 'decisions', kind: 'decision_asked',
            ts: '2026-11-15T00:01:00+00:00', case_id: 'Q1', summary: '提问：期望口径是什么？',
            actor_type: 'agent', actor: 'mcp', content: { decision_id: 'd-1', case_id: 'Q1' } },
          { source: 'training', category: 'decisions', kind: 'feedback_received',
            ts: '2026-11-15T00:02:00+00:00', case_id: 'Q1', summary: '反馈：就是 A',
            actor_type: 'human', actor: 'web', content: { feedback_text: '就是 A', conclusion: 'adopt' } },
        ] }),
      } as unknown as Response;
    }
    if (url.includes('/cq/resume')) {
      if (options.failResume) {
        return { ok: false, status: 500, json: async () => ({ detail: '现场读取失败' }) } as unknown as Response;
      }
      return { ok: true, status: 200, json: async () => resume } as unknown as Response;
    }
    return { ok: false, status: 404, json: async () => ({ detail: 'no' }) } as unknown as Response;
  }));
}

async function flush() {
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
}

beforeEach(() => {
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(() => {
  act(() => root?.unmount());
  container?.remove();
  root = null;
  container = null;
  vi.unstubAllGlobals();
});

describe('训练现场（#198 / #203）', () => {
  it('展示摘要 / 缺口 / 待决卡片，不出现实现术语与重置入口', async () => {
    stubFetch();
    act(() => root!.render(<CqTrainingPanel />));
    await flush();

    const text = container!.textContent ?? '';
    expect(text).toContain('训练现场');
    // #648 P1-10：本轮尚未评估时不拿历史 coverage 冒充通过率
    expect(text).toContain('本轮通过率（尚未评估）');
    expect(text).not.toContain('50%');
    expect(container!.querySelector('.cq-training-stat b')?.textContent).toBe('—');
    expect(text).toContain('待裁定');
    expect(text).toContain('先补齐 1 项缺口');
    expect(text).toContain('补一条归因结论');
    expect(text).toContain('G1');
    expect(text).toContain('期望口径是什么？');
    expect(text).toContain('推荐理由');
    expect(text).toContain('需要确认题目口径');
    expect(text).toContain('A 与本体重合');
    // #211 / #229：卡片自带现场依据，不必跳到题目页
    expect(text).toContain('现场依据');
    expect(text).toContain('这题能对上本体里的「绩效等级」');
    expect(text).toContain('上次回归没通过');
    // #203 A6：实现术语（括注里的字段名 / 内部对象名）不进用户文案
    for (const term of ['context_gaps', 'attribution_conclusion', 'last_regression', '自举']) {
      expect(text).not.toContain(term);
    }
    for (const forbidden of ['重置', '恢复', '撤销']) {
      expect([...container!.querySelectorAll('button')].some((btn) => btn.textContent?.includes(forbidden)))
        .toBe(false);
    }
    expect([...container!.querySelectorAll('button')].filter((btn) => btn.textContent === '刷新')).toHaveLength(1);
  });

  it('已评估失败的题显示「回归未通过」，不再冒充「待评估」', async () => {
    const failed = {
      ...RESUME.lifecycle!.cases[0],
      case_id: 'Q3', short_id: 'Q3', cq: '失败的题',
      stage: 'regression', stage_label: '回归未通过', failure_triggered: true,
      pending_decision: null, latest_decision: null, decisions: [], last_run: { state: 'fail' },
    };
    stubFetch({
      ...RESUME,
      pending_decisions: [], resolved_decisions: [],
      lifecycle: {
        ...RESUME.lifecycle!,
        cases: [failed],
        summary: {
          ...RESUME.lifecycle!.summary,
          stages: { ...RESUME.lifecycle!.summary.stages, pending: 0, resolved: 0, regression: 1 },
          pending_questions: 0, resolved_questions: 0,
          decision_counts: { pending: 0, followup: 0, resolved: 0 },
        },
      },
    });
    act(() => root!.render(<CqTrainingPanel />));
    await flush();

    const text = container!.textContent ?? '';
    expect(text).toContain('回归未通过');
    expect(text).not.toContain('待评估题');
    const pill = [...container!.querySelectorAll<HTMLButtonElement>('button')]
      .find((button) => button.textContent?.includes('回归未通过'))!;
    expect(pill.textContent).toContain('1');
  });

  it('没跑过评估的题仍叫「未评估 / 待评估」，不冒充「回归未通过」', async () => {
    const unverified = {
      ...RESUME.lifecycle!.cases[0],
      case_id: 'Q4', short_id: 'Q4', cq: '还没跑的题',
      stage: 'regression', stage_label: '未评估', failure_triggered: false,
      pending_decision: null, latest_decision: null, decisions: [], last_run: null,
    };
    stubFetch({
      ...RESUME,
      pending_decisions: [], resolved_decisions: [],
      lifecycle: {
        ...RESUME.lifecycle!,
        cases: [unverified],
        summary: {
          ...RESUME.lifecycle!.summary,
          stages: { ...RESUME.lifecycle!.summary.stages, pending: 0, resolved: 0, regression: 1 },
          pending_questions: 0, resolved_questions: 0,
          decision_counts: { pending: 0, followup: 0, resolved: 0 },
        },
      },
    });
    act(() => root!.render(<CqTrainingPanel />));
    await flush();

    const text = container!.textContent ?? '';
    expect(text).toContain('待评估题');
    expect(text).not.toContain('回归未通过');
  });

  it('题卡排在缺口之前：打开即可回答', async () => {
    stubFetch();
    act(() => root!.render(<CqTrainingPanel />));
    await flush();

    const cards = container!.querySelector('.cq-focus-mode')!;
    const gaps = container!.querySelector('.cq-training-gaps')!;
    expect(cards).not.toBeNull();
    expect(gaps).not.toBeNull();
    expect(cards.compareDocumentPosition(gaps) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it('勾选授权后点选项需二次确认，确认才提交并自动重新读取现场（#256）', async () => {
    stubFetch();
    act(() => root!.render(<CqTrainingPanel />));
    await flush();

    const authorize = container!.querySelector<HTMLInputElement>(
      '.cq-training-authorize input')!;
    await act(async () => { authorize.click(); });

    const option = [...container!.querySelectorAll<HTMLButtonElement>('.cq-training-options button')]
      .find((button) => button.textContent?.startsWith('A'))!;
    await act(async () => { option.click(); });
    await flush();

    // 推荐项也要先确认；#334 起只记录回答，不再推定采纳/驳回。
    const confirm = container!.querySelector('.cq-decision-confirm')!;
    expect(confirm.textContent).toContain('回答将记录为「A」');
    expect(confirm.textContent).toContain('题目状态不变');
    // #271 / R23：确认条出现后焦点落在「确认提交」，键盘用户可直接回车
    expect(document.activeElement?.textContent).toBe('确认提交');
    expect(vi.mocked(fetch).mock.calls.some(([url, init]) =>
      String(url).includes('/cq/decision') && String(init?.method) === 'POST')).toBe(false);

    const submit = [...confirm.querySelectorAll<HTMLButtonElement>('button')]
      .find((button) => button.textContent === '确认提交')!;
    await act(async () => { submit.click(); });
    await flush();

    const call = vi.mocked(fetch).mock.calls.find(([url, init]) =>
      String(url).includes('/cq/decision') && String(init?.method) === 'POST');
    expect(call).toBeTruthy();
    const body = JSON.parse(String((call![1] as RequestInit).body));
    expect(body).toMatchObject({
      action: 'feedback', decision_id: 'd-1', option: 'A', authorized: true,
      round_id: 'R02-MVP-20261205',
    });
    expect(body).not.toHaveProperty('feedback_text');
    expect(body).not.toHaveProperty('basis');
    expect(body).not.toHaveProperty('follow_up_with');
    expect(container!.textContent).toContain('回答已记录 #Q1');
    expect(body).not.toHaveProperty('conclusion');
    const resumeCalls = vi.mocked(fetch).mock.calls.filter(([url]) => String(url).includes('/cq/resume'));
    expect(resumeCalls.length).toBeGreaterThanOrEqual(2);
  });

  it('决策卡可暂缓作答，提交 conclusion=defer（#488）', async () => {
    stubFetch();
    act(() => root!.render(<CqTrainingPanel />));
    await flush();

    const authorize = container!.querySelector<HTMLInputElement>(
      '.cq-training-authorize input')!;
    await act(async () => { authorize.click(); });

    const defer = [...container!.querySelectorAll<HTMLButtonElement>('.cq-training-options button')]
      .find((button) => button.textContent === '暂缓作答')!;
    await act(async () => { defer.click(); });
    await flush();

    const confirm = container!.querySelector('.cq-decision-confirm')!;
    expect(confirm.textContent).toContain('暂缓作答');
    expect(confirm.textContent).toContain('待跟进');
    const submit = [...confirm.querySelectorAll<HTMLButtonElement>('button')]
      .find((button) => button.textContent === '确认提交')!;
    await act(async () => { submit.click(); });
    await flush();

    const call = vi.mocked(fetch).mock.calls.find(([url, init]) =>
      String(url).includes('/cq/decision') && String(init?.method) === 'POST');
    expect(call).toBeTruthy();
    const body = JSON.parse(String((call![1] as RequestInit).body));
    expect(body).toMatchObject({
      action: 'feedback', decision_id: 'd-1', conclusion: 'defer', authorized: true,
    });
    expect(body).not.toHaveProperty('option');
  });

  it('回答完给「去处置这道题 →」，点击带出该题 case_id', async () => {
    const onDisposeCase = vi.fn();
    stubFetch();
    act(() => root!.render(<CqTrainingPanel onDisposeCase={onDisposeCase} />));
    await flush();

    const authorize = container!.querySelector<HTMLInputElement>(
      '.cq-training-authorize input')!;
    await act(async () => { authorize.click(); });
    const option = [...container!.querySelectorAll<HTMLButtonElement>('.cq-training-options button')]
      .find((button) => button.textContent?.startsWith('A'))!;
    await act(async () => { option.click(); });
    await flush();
    const submit = [...container!.querySelectorAll<HTMLButtonElement>('.cq-decision-confirm button')]
      .find((button) => button.textContent === '确认提交')!;
    await act(async () => { submit.click(); });
    await flush();

    const link = [...container!.querySelectorAll<HTMLButtonElement>('.cq-training-result button')]
      .find((button) => button.textContent?.includes('去处置这道题'))!;
    expect(link).toBeTruthy();
    await act(async () => { link.click(); });
    expect(onDisposeCase).toHaveBeenCalledWith('Q1');
  });

  it('轮级决策提交后不出现「去处置这道题」', async () => {
    const onDisposeCase = vi.fn();
    const roundDecision = { ...DECISION, decision_id: 'd-r', case_id: null };
    stubFetch({
      ...RESUME,
      pending_decisions: [roundDecision],
      lifecycle: { ...RESUME.lifecycle!, cases: [], summary: { ...RESUME.lifecycle!.summary, pending_questions: 0 } },
    });
    act(() => root!.render(<CqTrainingPanel onDisposeCase={onDisposeCase} />));
    await flush();

    const authorize = container!.querySelector<HTMLInputElement>('.cq-training-authorize input')!;
    await act(async () => { authorize.click(); });
    const option = [...container!.querySelectorAll<HTMLButtonElement>('.cq-training-options button')]
      .find((button) => button.textContent?.startsWith('A'))!;
    await act(async () => { option.click(); });
    await flush();
    const submit = [...container!.querySelectorAll<HTMLButtonElement>('.cq-decision-confirm button')]
      .find((button) => button.textContent === '确认提交')!;
    await act(async () => { submit.click(); });
    await flush();

    expect([...container!.querySelectorAll('button')]
      .some((button) => button.textContent?.includes('去处置这道题'))).toBe(false);
  });

  it('无当前轮次时决策仍提交，payload 不带 round_id（#451）', async () => {
    stubFetch({ ...RESUME, current_round: '' });
    act(() => root!.render(<CqTrainingPanel />));
    await flush();

    const authorize = container!.querySelector<HTMLInputElement>(
      '.cq-training-authorize input')!;
    await act(async () => { authorize.click(); });
    const option = [...container!.querySelectorAll<HTMLButtonElement>('.cq-training-options button')]
      .find((button) => button.textContent?.startsWith('A'))!;
    await act(async () => { option.click(); });
    await flush();
    const confirm = container!.querySelector('.cq-decision-confirm')!;
    const submit = [...confirm.querySelectorAll<HTMLButtonElement>('button')]
      .find((button) => button.textContent === '确认提交')!;
    await act(async () => { submit.click(); });
    await flush();

    const call = vi.mocked(fetch).mock.calls.find(([url, init]) =>
      String(url).includes('/cq/decision') && String(init?.method) === 'POST');
    const body = JSON.parse(String((call![1] as RequestInit).body));
    expect(body.option).toBe('A');
    expect(body).not.toHaveProperty('round_id');
    expect(container!.textContent).toContain('回答已记录 #Q1');
  });

  it('没有进行中的轮次时，授权条写明「当前未发起新一轮」', async () => {
    stubFetch({ ...RESUME, current_round: '' });
    act(() => root!.render(<CqTrainingPanel />));
    await flush();

    const bar = container!.querySelector('.cq-round-authorize')!;
    expect(bar.textContent).toContain('本次授权（当前未发起新一轮）');
    expect(bar.textContent).not.toContain('本轮授权');
  });

  it('未授权时点回答先在卡内确认，勾「本轮剩下」才记整轮授权（#212 / #334）', async () => {
    stubFetch();
    act(() => root!.render(<CqTrainingPanel />));
    await flush();

    const option = [...container!.querySelectorAll<HTMLButtonElement>('.cq-training-options button')]
      .find((button) => button.textContent?.startsWith('A'))!;
    expect(option.disabled).toBe(false);
    await act(async () => { option.click(); });
    await flush();

    const confirmBar = container!.querySelector('.cq-decision-confirm')!;
    expect(confirmBar.textContent).toContain('这一条将记为「你已确认」');
    expect(confirmBar.textContent).toContain('本轮剩下不再逐题确认');
    const authorizeRest = confirmBar.querySelector<HTMLInputElement>('input')!;
    expect(authorizeRest.checked).toBe(false);
    await act(async () => { authorizeRest.click(); });
    const submit = [...confirmBar.querySelectorAll<HTMLButtonElement>('button')]
      .find((button) => button.textContent === '确认提交')!;
    await act(async () => { submit.click(); });
    await flush();

    const call = vi.mocked(fetch).mock.calls.find(([url, init]) =>
      String(url).includes('/cq/decision') && String(init?.method) === 'POST');
    expect(JSON.parse(String((call![1] as RequestInit).body)).authorized).toBe(true);
    expect(container!.querySelector('.cq-round-authorize')?.className).toContain('is-authorized');
  });

  it('依据来源改为选填说明：无下拉、文字进 feedback_text（#330）', async () => {
    stubFetch();
    act(() => root!.render(<CqTrainingPanel />));
    await flush();

    // 下拉与「已问谁确认」输入框都不再出现；说明框就在授权勾选旁。
    expect(container!.querySelectorAll('.cq-training-receipt select')).toHaveLength(0);
    expect(container!.textContent).not.toContain('已问谁确认');
    expect(container!.textContent).toContain('依据来源与说明（选填）');

    const textarea = container!.querySelector<HTMLTextAreaElement>(
      '.cq-training-basis textarea')!;
    const setValue = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')!.set!;
    act(() => {
      setValue.call(textarea, '查了本体定义，也问了李四');
      textarea.dispatchEvent(new Event('input', { bubbles: true }));
    });

    const authorize = container!.querySelector<HTMLInputElement>('.cq-training-authorize input')!;
    await act(async () => { authorize.click(); });
    const option = [...container!.querySelectorAll<HTMLButtonElement>('.cq-training-options button')]
      .find((button) => button.textContent?.startsWith('A'))!;
    await act(async () => { option.click(); });
    await flush();
    const confirm = container!.querySelector('.cq-decision-confirm')!;
    const confirmSubmit = [...confirm.querySelectorAll<HTMLButtonElement>('button')]
      .find((button) => button.textContent === '确认提交')!;
    await act(async () => { confirmSubmit.click(); });
    await flush();

    const call = vi.mocked(fetch).mock.calls.find(([url, init]) =>
      String(url).includes('/cq/decision') && String(init?.method) === 'POST');
    const body = JSON.parse(String((call![1] as RequestInit).body));
    expect(body.option).toBe('A');
    expect(body.feedback_text).toBe('查了本体定义，也问了李四');
    expect(body).not.toHaveProperty('basis');
    expect(body).not.toHaveProperty('follow_up_with');
    expect(body.authorized).toBe(true);
  });

  it('说明为空时不出现「只提交说明」，输入后才出现（#330）', async () => {
    stubFetch();
    act(() => root!.render(<CqTrainingPanel />));
    await flush();

    const authorize = container!.querySelector<HTMLInputElement>('.cq-training-authorize input')!;
    await act(async () => { authorize.click(); });
    expect([...container!.querySelectorAll('button')]
      .some((button) => button.textContent === '只提交说明')).toBe(false);

    const textarea = container!.querySelector<HTMLTextAreaElement>('.cq-training-basis textarea')!;
    const setValue = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')!.set!;
    act(() => {
      setValue.call(textarea, '补充一句说明');
      textarea.dispatchEvent(new Event('input', { bubbles: true }));
    });
    const note = [...container!.querySelectorAll<HTMLButtonElement>('button')]
      .find((button) => button.textContent === '只提交说明')!;
    expect(note.disabled).toBe(false);
  });

  it('暂缓后的决策进入待跟进区，仍可继续提交结论（#212）', async () => {
    const followup = {
      ...RESUME.pending_decisions[0],
      decision_id: 'd-2', status: 'followup',
      latest_feedback: { conclusion: 'defer', basis: 'self', authorized: true },
    };
    stubFetch({
      ...RESUME,
      pending_decisions: [],
      pending_followups: [followup],
      counts: { followup: 1, pending: 0, resolved: 0 },
      lifecycle: {
        ...RESUME.lifecycle!,
        summary: {
          ...RESUME.lifecycle!.summary,
          stages: { ...RESUME.lifecycle!.summary.stages, pending: 0, followup: 1 },
          pending_questions: 0,
          followup_questions: 1,
          decision_counts: { pending: 0, followup: 1, resolved: 0 },
        },
        cases: [{
          ...RESUME.lifecycle!.cases[0],
          stage: 'followup', stage_label: '待跟进',
          decisions: [followup], pending_decision: null, latest_decision: followup,
        }],
      },
    });
    act(() => root!.render(<CqTrainingPanel />));
    await flush();

    const text = container!.textContent ?? '';
    expect(text).toContain('待跟进');
    expect(text).toContain('期望口径是什么？');
    expect(container!.querySelectorAll('.cq-case-card')).toHaveLength(1);
  });

  it('概览按题 roll-up，点已裁定筛到已裁定题卡（#219 / V9）', async () => {
    stubFetch();
    act(() => root!.render(<CqTrainingPanel />));
    await flush();

    const text = container!.textContent ?? '';
    expect(text).toContain('本轮待裁定 1 · 历史决策 1');
    expect(text).toContain('已裁定题 · 1 条决策');
    // #744：有待裁定题首屏自动进入向导；退出向导后回到题看板看全部 2 题
    expect(container!.querySelector('.cq-focus-mode')).not.toBeNull();
    const showAll = [...container!.querySelectorAll<HTMLButtonElement>('button')]
      .find((button) => button.textContent?.trim() === '查看全部题目')!;
    await act(async () => { showAll.click(); });
    await flush();
    expect(container!.querySelectorAll('.cq-case-card')).toHaveLength(2);

    const resolvedStat = [...container!.querySelectorAll<HTMLButtonElement>('.cq-training-stat')]
      .find((button) => button.textContent?.includes('已裁定题'))!;
    await act(async () => { resolvedStat.click(); });
    await flush();

    const cards = [...container!.querySelectorAll('.cq-case-card')];
    expect(cards).toHaveLength(1);
    expect(cards[0].textContent).toContain('已决题怎么处理？');
  });

  it('从待决直达「逐题处理」，首题即答题卡（#219 / V11）', async () => {
    stubFetch();
    act(() => root!.render(<CqTrainingPanel />));
    await flush();

    const pendingStat = [...container!.querySelectorAll<HTMLButtonElement>('.cq-training-stat')]
      .find((button) => button.textContent?.includes('本轮待裁定'))!;
    await act(async () => { pendingStat.click(); });
    await flush();

    const focus = container!.querySelector('.cq-focus-mode')!;
    expect(focus).not.toBeNull();
    expect(focus.textContent).toContain('逐题处理');
    expect(focus.textContent).toContain('第 1 / 1 题');
    expect(container!.querySelector('.cq-training-authorize input')).not.toBeNull();
    expect(focus.querySelectorAll('.cq-case-card')).toHaveLength(1);
  });

  it('题卡可下钻「这道题的记录」，主体与阶段可筛（#219 / V12）', async () => {
    stubFetch();
    act(() => root!.render(<CqTrainingPanel />));
    await flush();

    const historyButton = [...container!.querySelectorAll<HTMLButtonElement>('.cq-case-card button')]
      .find((button) => button.textContent === '看这道题的记录')!;
    await act(async () => { historyButton.click(); });
    await flush();

    const history = container!.querySelector('.cq-case-history')!;
    expect(history).not.toBeNull();
    expect(history.textContent).toContain('这道题的记录');
    expect(history.textContent).toContain('提问：期望口径是什么？');
    expect(history.textContent).toContain('反馈：就是 A');
    expect(history.textContent).toContain('智能体');
    expect(history.textContent).toContain('人');

    const selects = [...history.querySelectorAll<HTMLSelectElement>('.cq-case-history-filters select')];
    const setSelect = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value')!.set!;
    act(() => {
      setSelect.call(selects[0], 'human');
      selects[0].dispatchEvent(new Event('change', { bubbles: true }));
    });
    await flush();
    expect(history.textContent).toContain('反馈：就是 A');
    expect(history.textContent).not.toContain('提问：期望口径是什么？');
  });

  it('轮级决策不挂题也能在训练页提交（#460）', async () => {
    const round = {
      ...DECISION, decision_id: 'd-round', case_id: '',
      question: '是否接受本轮收口依据？',
    };
    stubFetch({
      ...RESUME,
      pending_decisions: [round],
      summary: { ...RESUME.summary, pending_decisions: 1 },
      lifecycle: {
        ...RESUME.lifecycle!,
        summary: {
          ...RESUME.lifecycle!.summary,
          pending_questions: 0,
          decision_counts: { pending: 1, followup: 0, resolved: 1 },
        },
        cases: RESUME.lifecycle!.cases.map((item) => ({
          ...item, stage: 'resolved', stage_label: '已裁定', pending_decision: null,
        })),
      },
      next_suggested: { action: 'answer_decisions', count: 1, text: '回答 1 个待决问题' },
    });
    act(() => root!.render(<CqTrainingPanel />));
    await flush();

    const text = container!.textContent ?? '';
    expect(text).toContain('1 条轮级待确认');
    expect(text).not.toContain('当前没有待裁定');
    const roundSection = container!.querySelector('.cq-round-decisions')!;
    expect(roundSection).not.toBeNull();
    expect(roundSection.textContent).toContain('是否接受本轮收口依据？');

    // 「下一步 → 去处理」不再因为题数为 0 而禁用。
    const go = [...container!.querySelectorAll<HTMLButtonElement>('button')]
      .find((button) => button.textContent === '去处理')!;
    expect(go.disabled).toBe(false);

    // 与题级卡同构：授权勾选 → 选项 → 二次确认 → 提交。
    const authorize = container!.querySelector<HTMLInputElement>(
      '.cq-training-authorize input')!;
    await act(async () => { authorize.click(); });
    const option = [...roundSection.querySelectorAll<HTMLButtonElement>('.cq-training-options button')]
      .find((button) => button.textContent?.startsWith('A'))!;
    await act(async () => { option.click(); });
    await flush();
    const confirm = roundSection.querySelector('.cq-decision-confirm')!;
    const submit = [...confirm.querySelectorAll<HTMLButtonElement>('button')]
      .find((button) => button.textContent === '确认提交')!;
    await act(async () => { submit.click(); });
    await flush();

    const call = vi.mocked(fetch).mock.calls.find(([url, init]) =>
      String(url).includes('/cq/decision') && String(init?.method) === 'POST');
    expect(call).toBeTruthy();
    const body = JSON.parse(String((call![1] as RequestInit).body));
    expect(body).toMatchObject({
      action: 'feedback', decision_id: 'd-round', option: 'A',
      round_id: 'R02-MVP-20261205',
    });
    expect(body).not.toHaveProperty('case_id');
  });

  it('有待决时只保留「逐题处理」入口，点击进入逐题（#228）', async () => {
    stubFetch({
      ...RESUME,
      next_suggested: { action: 'answer_decisions', count: 1, text: '回答 1 个待决问题' },
    });
    act(() => root!.render(<CqTrainingPanel />));
    await flush();

    // #744：有待裁定题时首屏自动进入向导；「下一步 → 去处理」默认收起
    expect(container!.querySelector('.cq-training-next')).toBeNull();
    expect(container!.querySelector('.cq-focus-mode')).not.toBeNull();
    // 退出向导后题看板仍保留「逐题处理」入口，点击可重新进入
    const exit = [...container!.querySelectorAll<HTMLButtonElement>('button')]
      .find((button) => button.textContent?.trim() === '退出向导')!;
    await act(async () => { exit.click(); });
    await flush();
    const entry = [...container!.querySelectorAll<HTMLButtonElement>('button')]
      .find((button) => button.textContent?.startsWith('逐题处理'))!;
    expect(entry).toBeTruthy();
    await act(async () => { entry.click(); });
    await flush();
    expect(container!.querySelector('.cq-focus-mode')).not.toBeNull();
  });

  it('选非推荐项不再静默改结论，需显式确认（#229）', async () => {
    stubFetch();
    act(() => root!.render(<CqTrainingPanel />));
    await flush();

    const authorize = container!.querySelector<HTMLInputElement>('.cq-training-authorize input')!;
    await act(async () => { authorize.click(); });
    const optionB = [...container!.querySelectorAll<HTMLButtonElement>('.cq-training-options button')]
      .find((button) => button.textContent === 'B')!;
    await act(async () => { optionB.click(); });
    await flush();

    expect(vi.mocked(fetch).mock.calls.some(([url, init]) =>
      String(url).includes('/cq/decision') && String(init?.method) === 'POST')).toBe(false);
    const confirm = container!.querySelector('.cq-decision-confirm')!;
    expect(confirm.textContent).toContain('回答将记录为「B」');
    expect(confirm.textContent).toContain('题目状态不变');
    const submit = [...confirm.querySelectorAll<HTMLButtonElement>('button')]
      .find((button) => button.textContent === '确认提交')!;
    await act(async () => { submit.click(); });
    await flush();
    const call = vi.mocked(fetch).mock.calls.find(([url, init]) =>
      String(url).includes('/cq/decision') && String(init?.method) === 'POST')!;
    const body = JSON.parse(String((call[1] as RequestInit).body));
    expect(body).toMatchObject({ option: 'B' });
    expect(body).not.toHaveProperty('conclusion');
  });

  it('评估有效时训练页下一步改为请求生成更多题（#291）', async () => {
    stubFetch({
      ...RESUME,
      evaluation: { state: 'fresh', ran_at: '2026-11-17T00:10:00+00:00' },
      next_suggested: { action: 'run_regression', count: 0, text: '跑一轮回归' },
    });
    act(() => root!.render(<CqTrainingPanel />));
    await flush();

    const next = container!.querySelector('.cq-training-next')!;
    expect(next.textContent).toContain('评估有效');
    expect(next.textContent).not.toContain('跑一轮回归');
    const action = [...next.querySelectorAll<HTMLButtonElement>('button')]
      .find((btn) => btn.textContent === '请求生成更多题')!;
    await act(async () => { action.click(); });
    await flush();
    expect(vi.mocked(fetch).mock.calls.some(([url, init]) =>
      String(url).includes('/cq/cases/request') && String(init?.method) === 'POST')).toBe(true);
  });

  it('0 值阶段 chip 不占位，通过态不再渲染 7 格阶段条（#296）', async () => {
    stubFetch({
      ...RESUME,
      lifecycle: {
        ...RESUME.lifecycle!,
        cases: [{
          ...RESUME.lifecycle!.cases[0],
          stage: 'passed', stage_label: '通过',
          pending_decision: null, latest_decision: null,
        }],
      },
    });
    act(() => root!.render(<CqTrainingPanel />));
    await flush();

    const filters = [...container!.querySelectorAll<HTMLButtonElement>('.cq-stage-filters button')]
      .map((btn) => btn.textContent);
    // 0 值阶段 chip 不渲染（原始 fixture：pending 1 / resolved 1）
    expect(filters).toEqual(['全部 1', '待裁定 1', '已裁定 1']);
    expect(filters).not.toContain('已建题 0');
    expect(filters).not.toContain('通过 0');
    expect(container!.querySelector('.cq-stage-bar')).toBeNull();
  });

  it('无待决时默认排序自动切到题号并注明（#297）', async () => {
    stubFetch({
      ...RESUME,
      pending_decisions: [],
      lifecycle: {
        ...RESUME.lifecycle!,
        summary: {
          ...RESUME.lifecycle!.summary,
          pending_questions: 0,
          decision_counts: { pending: 0, followup: 0, resolved: 2 },
        },
        cases: RESUME.lifecycle!.cases.map((item) => ({
          ...item, stage: 'resolved', stage_label: '已裁定',
          pending_decision: null,
        })),
      },
    });
    act(() => root!.render(<CqTrainingPanel />));
    await flush();

    const select = container!.querySelector<HTMLSelectElement>('.cq-board-controls select')!;
    expect(select.value).toBe('case');
  });

  it('大集分页：先显示 8 题，可继续加载（#297）', async () => {
    const cases = Array.from({ length: 25 }, (_, index) => ({
      ...RESUME.lifecycle!.cases[0],
      case_id: `C${index + 1}`,
      short_id: `Q${String(index + 1).padStart(2, '0')}`,
      cq: `第 ${index + 1} 题`,
      stage: 'resolved', stage_label: '已裁定',
      pending_decision: null, latest_decision: null,
    }));
    stubFetch({
      ...RESUME,
      pending_decisions: [],
      lifecycle: {
        ...RESUME.lifecycle!,
        summary: {
          ...RESUME.lifecycle!.summary,
          questions: 25,
          stages: { authored: 0, regression: 0, pending: 0, resolved: 25, fixing: 0, passed: 0, followup: 0 },
          pending_questions: 0,
          resolved_questions: 25,
          decision_counts: { pending: 0, followup: 0, resolved: 25 },
        },
        cases,
      },
    });
    act(() => root!.render(<CqTrainingPanel />));
    await flush();

    expect(container!.querySelectorAll('.cq-case-card')).toHaveLength(8);
    const more = [...container!.querySelectorAll<HTMLButtonElement>('button')]
      .find((btn) => btn.textContent?.includes('显示更多'))!;
    expect(more.textContent).toContain('剩余 17 题');
    await act(async () => { more.click(); });
    expect(container!.querySelectorAll('.cq-case-card')).toHaveLength(16);
  });

  it('有待审核题时训练页出独立提示与统计，不混进「待决」（#280）', async () => {
    stubFetch({
      ...RESUME,
      lifecycle: {
        ...RESUME.lifecycle!,
        cases: RESUME.lifecycle!.cases.map((item, index) => (index === 0
          ? { ...item, review: { required: true, state: 'pending' } }
          : item)),
      },
    });
    act(() => root!.render(<CqTrainingPanel />));
    await flush();

    const text = container!.textContent ?? '';
    expect(text).toContain('有 1 题在等审核结论');
    const reviewStat = [...container!.querySelectorAll('.cq-training-stat')]
      .find((node) => node.textContent?.includes('待审核题'))!;
    expect(reviewStat.textContent).toContain('1');
    // 与「待裁定题」分开命名，不共用「待审」
    expect(text).toContain('本轮待裁定');
    expect(text).not.toContain('待审题');
  });

  it('训练页顶部显示智能体待办，熔断未触发不占统计格（#264 / #270）', async () => {
    stubFetch();
    act(() => root!.render(<CqTrainingPanel />));
    await flush();

    const text = container!.textContent ?? '';
    expect(text).toContain('智能体待办 1 项');
    expect(text).toContain('生成候选题');
    // #641 P1-11：等待条改日期 + 相对时间，不再显示「已等待 743 小时」
    const waiting = container!.querySelector('.cq-waiting')!;
    expect(waiting.textContent).toMatch(/请求于 \d{2}-\d{2} \d{2}:\d{2} · /);
    expect(waiting.textContent).not.toContain('已等待');
    expect(waiting.textContent).not.toContain('+00:00');
    // 有待裁定时首屏先给活，「流程正常」让位（没有待办时仍然显示）
    expect(text).not.toContain('流程正常 · 熔断未触发');
    // 0 值统计弱化，不与真实数据同权重
    expect(container!.querySelectorAll('.cq-training-stat.zero').length).toBeGreaterThan(0);

    // 「取消请求」沿用现有处置完成接口，状态为 cancelled
    const cancel = [...waiting.querySelectorAll<HTMLButtonElement>('button')]
      .find((button) => button.textContent === '取消请求')!;
    expect(cancel).toBeTruthy();
    await act(async () => { cancel.click(); });
    await flush();
    const completeCall = vi.mocked(fetch).mock.calls.find(([url, init]) =>
      String(url).includes('/cq/actions/a1/complete') && String(init?.method) === 'POST');
    expect(completeCall).toBeTruthy();
    expect(JSON.parse(String((completeCall![1] as RequestInit).body)).status).toBe('cancelled');
    expect(container!.textContent).toContain('已取消这次请求');
  });

  it('#641 P1-11 题卡拆分「历史是否通过」与「本轮是否可交付」，不再共用一个「还差」', async () => {
    const failedCase = {
      ...RESUME.lifecycle!.cases[0],
      case_id: 'Q5', short_id: 'Q5', cq: '历史未通过且本轮不可交付的题',
      stage: 'regression', stage_label: '回归未通过',
      pending_decision: null, latest_decision: null, decisions: [],
      last_run: { state: 'fail', ran_at: '2026-11-16T00:25:48+00:00' },
      graduated: false, missing: ['assertion'],
    };
    stubFetch({
      ...RESUME,
      pending_decisions: [], resolved_decisions: [],
      lifecycle: {
        ...RESUME.lifecycle!,
        cases: [failedCase],
        summary: {
          ...RESUME.lifecycle!.summary,
          stages: { ...RESUME.lifecycle!.summary.stages, pending: 0, resolved: 0, regression: 1 },
          pending_questions: 0, resolved_questions: 0,
          decision_counts: { pending: 0, followup: 0, resolved: 0 },
        },
      },
    });
    act(() => root!.render(<CqTrainingPanel />));
    await flush();

    const card = container!.querySelector('.cq-case-card')!;
    expect(card.textContent).not.toContain('还差：');
    const history = card.querySelector('.cq-case-outcome-history')!;
    expect(history.textContent).toContain('历史是否通过');
    expect(history.textContent).toContain('回归未通过');
    expect(history.textContent).toMatch(/\d{2}-\d{2} \d{2}:\d{2}/);
    const delivery = card.querySelector('.cq-case-outcome-delivery')!;
    // #650 P0-1：未评估态只留「上次 …；本轮未评估，暂不可归档」一句，
    // 不再给「本轮是否可交付 / 暂不可交付 / N 题待回归」这些会读成本轮结论的文案。
    expect(delivery.textContent).toMatch(/上次 \d{2}-\d{2} 回归未通过；本轮未评估，暂不可归档/);
    expect(delivery.textContent).not.toContain('本轮是否可交付');
    expect(delivery.textContent).not.toContain('暂不可交付');
    expect(delivery.textContent).not.toContain('待回归');
  });

  it('#641 P1-11 回归通过率分母为 0 时显示「—」而不是 0%', async () => {
    stubFetch({
      ...RESUME,
      summary: { ...RESUME.summary, total: 0, coverage_real: 0.5 },
      lifecycle: {
        ...RESUME.lifecycle!,
        summary: { ...RESUME.lifecycle!.summary, questions: 0 },
        cases: [],
      },
    });
    act(() => root!.render(<CqTrainingPanel />));
    await flush();

    const stat = container!.querySelector('.cq-training-stat')!;
    expect(stat.textContent).toContain('本轮通过率');
    expect(stat.textContent).toContain('尚未评估');
    expect(stat.querySelector('b')?.textContent).toBe('—');
    expect(stat.textContent).not.toContain('0%');
  });

  it('#650 P0-1 stale 只作过期提示：本轮 KPI 仍是未评估「—」，题卡只留未评估一句', async () => {
    stubFetch({
      ...RESUME,
      evaluation: {
        state: 'stale', ran_at: '2026-11-16T00:10:00+00:00',
        reason: '本体在评估后重载或修改',
      },
      lifecycle: {
        ...RESUME.lifecycle!,
        cases: [{
          ...RESUME.lifecycle!.cases[0],
          last_run: { state: 'fail', ran_at: '2026-11-16T00:25:48+00:00' },
          pending_decision: null, latest_decision: null, decisions: [],
        }],
      },
    });
    act(() => root!.render(<CqTrainingPanel />));
    await flush();

    const stale = container!.querySelector('.cq-training-stale')!;
    expect(stale.textContent).toContain('上次评估已过期');
    expect(stale.textContent).toContain('本轮尚未评估');
    const stat = container!.querySelector('.cq-training-stat')!;
    expect(stat.querySelector('b')?.textContent).toBe('—');
    expect(stat.textContent).toContain('本轮通过率（尚未评估）');
    expect(stat.textContent).not.toContain('0%');
    expect(stat.textContent).not.toContain('50%');
    const card = container!.querySelector('.cq-case-card')!;
    expect(card.querySelector('.cq-case-outcome-delivery')?.textContent)
      .toMatch(/本轮未评估，暂不可归档/);
    expect(card.textContent).not.toContain('本轮通过，可以归档');
    expect(card.textContent).not.toContain('本轮是否可交付');
  });

  it('#650 P0-1 fresh 才给本轮通过率与交付结论', async () => {
    stubFetch({
      ...RESUME,
      evaluation: { state: 'fresh', ran_at: '2026-11-17T00:10:00+00:00' },
      lifecycle: {
        ...RESUME.lifecycle!,
        cases: [{
          ...RESUME.lifecycle!.cases[0],
          last_run: { state: 'pass', ran_at: '2026-11-16T00:25:48+00:00' },
          pending_decision: null, latest_decision: null, decisions: [],
        }],
      },
    });
    act(() => root!.render(<CqTrainingPanel />));
    await flush();

    expect(container!.querySelector('.cq-training-stale')).toBeNull();
    const stat = container!.querySelector('.cq-training-stat')!;
    expect(stat.querySelector('b')?.textContent).toBe('50%');
    expect(stat.textContent).toContain('本轮通过率');
    expect(stat.textContent).not.toContain('尚未评估');
    const card = container!.querySelector('.cq-case-card')!;
    expect(card.querySelector('.cq-case-outcome-delivery')?.textContent).toContain('本轮是否可交付');
    expect(card.textContent).not.toContain('本轮未评估');
  });

  it('现场读取失败时有可见错误与重试（#271）', async () => {
    stubFetch(RESUME, { failResume: true });
    act(() => root!.render(<CqTrainingPanel />));
    await flush();

    const text = container!.textContent ?? '';
    expect(text).toContain('现场读取失败');
    const retry = [...container!.querySelectorAll<HTMLButtonElement>('button')]
      .find((btn) => btn.textContent === '重试')!;
    expect(retry).toBeTruthy();
    const before = vi.mocked(fetch).mock.calls
      .filter(([url]) => String(url).includes('/cq/resume')).length;
    await act(async () => { retry.click(); });
    await flush();
    const after = vi.mocked(fetch).mock.calls
      .filter(([url]) => String(url).includes('/cq/resume')).length;
    expect(after).toBeGreaterThan(before);
  });

  it('同题两条 pending 决策都渲染且都能提交（#475）', async () => {
    const second = {
      ...DECISION, decision_id: 'd-second', question: '第二张卡也要能提交？',
      options: ['C', 'D'], recommended: 'C',
    };
    stubFetch({
      ...RESUME,
      pending_decisions: [DECISION, second],
      lifecycle: {
        ...RESUME.lifecycle!,
        summary: {
          ...RESUME.lifecycle!.summary,
          decision_counts: { pending: 2, followup: 0, resolved: 1 },
        },
        cases: RESUME.lifecycle!.cases.map((item, index) => (index === 0
          ? {
            ...item,
            decisions: [DECISION, second],
            pending_decision: DECISION,
            latest_decision: second,
          }
          : item)),
      },
    });
    act(() => root!.render(<CqTrainingPanel />));
    await flush();

    const cards = [...container!.querySelectorAll<HTMLElement>('.cq-training-card')];
    expect(cards.some((card) => card.textContent?.includes('期望口径是什么？'))).toBe(true);
    expect(cards.some((card) => card.textContent?.includes('第二张卡也要能提交？'))).toBe(true);

    const secondCard = cards.find((card) =>
      card.textContent?.includes('第二张卡也要能提交？'))!;
    const authorize = container!.querySelector<HTMLInputElement>(
      '.cq-training-authorize input')!;
    await act(async () => { authorize.click(); });
    const option = [...secondCard.querySelectorAll<HTMLButtonElement>('.cq-training-options button')]
      .find((button) => button.textContent?.startsWith('C'))!;
    await act(async () => { option.click(); });
    await flush();
    const confirm = secondCard.querySelector('.cq-decision-confirm')!;
    const submit = [...confirm.querySelectorAll<HTMLButtonElement>('button')]
      .find((button) => button.textContent === '确认提交')!;
    await act(async () => { submit.click(); });
    await flush();

    const call = vi.mocked(fetch).mock.calls.find(([url, init]) =>
      String(url).includes('/cq/decision') && String(init?.method) === 'POST');
    expect(call).toBeTruthy();
    expect(JSON.parse(String((call![1] as RequestInit).body))).toMatchObject({
      decision_id: 'd-second', option: 'C',
    });
  });

  it('轮级 followup 决策回到轮级区并可继续表态（#476）', async () => {
    const followup = {
      ...DECISION, decision_id: 'd-round-followup', case_id: '',
      question: '整轮暂缓后怎么继续？', status: 'followup',
      latest_feedback: { conclusion: 'defer', authorized: true },
    };
    stubFetch({
      ...RESUME,
      pending_decisions: [],
      pending_followups: [followup],
      counts: { followup: 1, pending: 0, resolved: 0 },
      lifecycle: {
        ...RESUME.lifecycle!,
        summary: {
          ...RESUME.lifecycle!.summary,
          pending_questions: 0,
          decision_counts: { pending: 0, followup: 1, resolved: 1 },
        },
        cases: RESUME.lifecycle!.cases.map((item) => ({
          ...item, pending_decision: null,
          stage: item.stage === 'pending' ? 'resolved' : item.stage,
          stage_label: item.stage === 'pending' ? '已裁定' : item.stage_label,
        })),
      },
    });
    act(() => root!.render(<CqTrainingPanel />));
    await flush();

    expect(container!.textContent).toContain('1 条轮级待确认');
    const roundSection = container!.querySelector('.cq-round-decisions')!;
    expect(roundSection).not.toBeNull();
    expect(roundSection.textContent).toContain('整轮暂缓后怎么继续？');

    const authorize = container!.querySelector<HTMLInputElement>(
      '.cq-training-authorize input')!;
    await act(async () => { authorize.click(); });
    const option = [...roundSection.querySelectorAll<HTMLButtonElement>('.cq-training-options button')]
      .find((button) => button.textContent?.startsWith('A'))!;
    await act(async () => { option.click(); });
    await flush();
    const confirm = roundSection.querySelector('.cq-decision-confirm')!;
    const submit = [...confirm.querySelectorAll<HTMLButtonElement>('button')]
      .find((button) => button.textContent === '确认提交')!;
    await act(async () => { submit.click(); });
    await flush();

    const call = vi.mocked(fetch).mock.calls.find(([url, init]) =>
      String(url).includes('/cq/decision') && String(init?.method) === 'POST');
    expect(call).toBeTruthy();
    expect(JSON.parse(String((call![1] as RequestInit).body)).decision_id)
      .toBe('d-round-followup');
  });

  it('按轮读取训练现场并只把该轮待决计入待裁定（#470）', async () => {
    stubFetch();
    act(() => root!.render(<CqTrainingPanel round="R02-MVP-20261205" />));
    await flush();

    const call = vi.mocked(fetch).mock.calls.find(([url]) =>
      String(url).includes('/cq/resume'));
    expect(call).toBeTruthy();
    expect(String(call![0])).toContain('round=R02-MVP-20261205');
    expect(container!.textContent).toContain('1 题待裁定');
  });

  it('决策卡首行给出题号与题干片段，两张同问句也能区分（#257）', async () => {
    stubFetch();
    act(() => root!.render(<CqTrainingPanel />));
    await flush();

    const card = container!.querySelector('.cq-case-card')!;
    expect(card.querySelector('.cq-case-id')!.textContent).toBe('#Q1');
    expect(card.querySelector('.cq-decision-title')!.textContent).toContain('期望口径是什么？');
    expect(card.querySelector('.cq-decision-title')!.getAttribute('title'))
      .toContain('期望口径是什么？');
    // 题卡头已经有 #Q1，内层决策卡不再重复一遍
    expect(card.querySelector('.cq-decision-anchor')).toBeNull();
  });

  it('授权按轮生效：全页一个勾选，勾一次所有决策卡可提交', async () => {
    stubFetch();
    act(() => root!.render(<CqTrainingPanel round="R02-MVP-20261205" />));
    await flush();

    const boxes = container!.querySelectorAll('.cq-training-authorize input');
    expect(boxes).toHaveLength(1);
    expect(container!.textContent).toContain('本轮授权');

    const option = [...container!.querySelectorAll<HTMLButtonElement>('.cq-training-options button')]
      .find((button) => button.textContent?.startsWith('A'))!;
    await act(async () => { (boxes[0] as HTMLInputElement).click(); });
    await flush();
    const bar = container!.querySelector('.cq-round-authorize')!;
    expect(bar.className).toContain('is-authorized');
    expect(bar.textContent).toContain('已授权');
    await act(async () => { option.click(); });
    await flush();
    expect(container!.querySelector('.cq-decision-confirm')).toBeTruthy();
  });

  it('决策卡支持 1-4 选答案、Enter 确认', async () => {
    stubFetch();
    act(() => root!.render(<CqTrainingPanel />));
    await flush();
    const authorize = container!.querySelector<HTMLInputElement>('.cq-training-authorize input')!;
    await act(async () => { authorize.click(); });

    const card = container!.querySelector('.cq-training-card')!;
    await act(async () => {
      card.dispatchEvent(new KeyboardEvent('keydown', { key: '1', bubbles: true }));
    });
    await flush();
    expect(container!.querySelector('.cq-decision-confirm')).toBeTruthy();
    await act(async () => {
      card.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
    });
    await flush();
    expect(vi.mocked(fetch).mock.calls.some(([url, init]) =>
      String(url).includes('/cq/decision') && String(init?.method) === 'POST')).toBe(true);
  });

  it('只提交说明后也出现「去处置这道题 →」', async () => {
    const onDisposeCase = vi.fn();
    stubFetch();
    act(() => root!.render(<CqTrainingPanel onDisposeCase={onDisposeCase} />));
    await flush();
    const authorize = container!.querySelector<HTMLInputElement>('.cq-training-authorize input')!;
    await act(async () => { authorize.click(); });
    const textarea = container!.querySelector<HTMLTextAreaElement>('.cq-training-basis textarea')!;
    const setValue = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')!.set!;
    act(() => {
      setValue.call(textarea, '补充一句说明');
      textarea.dispatchEvent(new Event('input', { bubbles: true }));
    });
    const note = [...container!.querySelectorAll<HTMLButtonElement>('button')]
      .find((button) => button.textContent === '只提交说明')!;
    await act(async () => { note.click(); });
    await flush();
    const submit = [...container!.querySelectorAll<HTMLButtonElement>('.cq-decision-confirm button')]
      .find((button) => button.textContent === '确认提交')!;
    await act(async () => { submit.click(); });
    await flush();
    const link = [...container!.querySelectorAll<HTMLButtonElement>('.cq-training-result button')]
      .find((button) => button.textContent?.includes('去处置这道题'))!;
    expect(link).toBeTruthy();
    await act(async () => { link.click(); });
    expect(onDisposeCase).toHaveBeenCalledWith('Q1');
  });

  it('未授权提示集中在顶部授权条，卡内不重复（#263）', async () => {
    stubFetch();
    act(() => root!.render(<CqTrainingPanel />));
    await flush();

    const card = container!.querySelector('.cq-training-card')!;
    expect(card.querySelector('.cq-decision-hint')).toBeNull();
    const hint = container!.querySelector('#cq-round-authorize-hint')!;
    expect(hint).not.toBeNull();
    expect(hint.textContent).toContain('授权');
    // 不再给每个按钮挂重复说明；确认条出现时由 role=alert 播报
    const options = card.querySelector('.cq-training-options')!;
    expect(options.querySelector('button')!.getAttribute('aria-describedby')).toBeNull();
  });

  it('事件技术细节用中文标签并标明技术视图（#230）', async () => {
    stubFetch();
    act(() => root!.render(<CqTrainingPanel />));
    await flush();

    const historyButton = [...container!.querySelectorAll<HTMLButtonElement>('.cq-case-card button')]
      .find((button) => button.textContent === '看这道题的记录')!;
    await act(async () => { historyButton.click(); });
    await flush();
    const history = container!.querySelector('.cq-case-history')!;
    const tech = [...history.querySelectorAll<HTMLButtonElement>('button')]
      .find((button) => button.textContent === '展开看这条的技术细节')!;
    await act(async () => { tech.click(); });
    await flush();
    expect(history.textContent).toContain('技术视图（业务阅读可忽略）');
    expect(history.textContent).toContain('题目编号');
    expect(history.textContent).not.toContain('case_id');
  });

  it('技术细节默认收起，展开后才出现实现标识（#208）', async () => {
    stubFetch();
    act(() => root!.render(<CqTrainingPanel />));
    await flush();

    const text = container!.textContent ?? '';
    expect(text).toContain('预期');
    expect(text).not.toContain('expectation');
    expect(text).not.toContain('d-1');

    const toggle = container!.querySelector<HTMLButtonElement>(
      '.cq-training-card .cq-tech-toggle')!;
    expect(toggle.textContent).toBe('展开看技术细节');
    await act(async () => { toggle.click(); });
    await flush();

    const expanded = container!.textContent ?? '';
    expect(expanded).toContain('d-1');
    expect(expanded).toContain('attribution_conclusion');
    expect(toggle.textContent).toBe('收起技术细节');
  });

  it('阶段条只高亮当前阶段，不把前序格子涂成「已走过」（#325）', async () => {
    stubFetch();
    act(() => root!.render(<CqTrainingPanel />));
    await flush();

    const bars = [...container!.querySelectorAll('.cq-stage-bar')];
    expect(bars.length).toBeGreaterThan(0);
    for (const bar of bars) {
      expect(bar.querySelectorAll('.cq-stage-step.active')).toHaveLength(1);
      expect(bar.querySelectorAll('.cq-stage-step.visited')).toHaveLength(0);
    }
    const regression = [...bars[0].querySelectorAll<HTMLButtonElement>('button')]
      .find((button) => button.textContent === '回归')!;
    expect(regression.className).not.toContain('active');
  });

  it('无 context 的待裁定题提交后 context 为空串，不再 422（#327）', async () => {
    const noContext: CqDecision = { ...DECISION };
    delete noContext.context;
    stubFetch({
      ...RESUME,
      pending_decisions: [noContext],
      lifecycle: {
        ...RESUME.lifecycle!,
        cases: [{
          ...RESUME.lifecycle!.cases[0],
          decisions: [noContext], pending_decision: noContext, latest_decision: noContext,
        }, RESUME.lifecycle!.cases[1]],
      },
    });
    act(() => root!.render(<CqTrainingPanel />));
    await flush();

    const authorize = container!.querySelector<HTMLInputElement>('.cq-training-authorize input')!;
    await act(async () => { authorize.click(); });
    const option = [...container!.querySelectorAll<HTMLButtonElement>('.cq-training-options button')]
      .find((button) => button.textContent?.startsWith('A'))!;
    await act(async () => { option.click(); });
    await flush();

    const confirm = container!.querySelector('.cq-decision-confirm')!;
    const submit = [...confirm.querySelectorAll<HTMLButtonElement>('button')]
      .find((button) => button.textContent === '确认提交')!;
    await act(async () => { submit.click(); });
    await flush();

    const call = vi.mocked(fetch).mock.calls.find(([url, init]) =>
      String(url).includes('/cq/decision') && String(init?.method) === 'POST');
    const body = JSON.parse(String((call![1] as RequestInit).body));
    expect(body.context).toBe('');
  });

  it('裁决提交失败时展示可读原因，不静默（#327）', async () => {
    stubFetch(RESUME, {
      decisionError: [{
        loc: ['body', 'context'],
        msg: 'Input should be a valid string',
        type: 'string_type',
      }],
    });
    act(() => root!.render(<CqTrainingPanel />));
    await flush();

    const authorize = container!.querySelector<HTMLInputElement>('.cq-training-authorize input')!;
    await act(async () => { authorize.click(); });
    const option = [...container!.querySelectorAll<HTMLButtonElement>('.cq-training-options button')]
      .find((button) => button.textContent?.startsWith('A'))!;
    await act(async () => { option.click(); });
    await flush();
    const confirm = container!.querySelector('.cq-decision-confirm')!;
    const submit = [...confirm.querySelectorAll<HTMLButtonElement>('button')]
      .find((button) => button.textContent === '确认提交')!;
    await act(async () => { submit.click(); });
    await flush();

    expect(container!.textContent).toContain('context：Input should be a valid string');
  });

  it('无选项的决策也能用「其他 / 自定义回答」关闭第一步（#334）', async () => {
    const noOptions: CqDecision = { ...DECISION, options: [], recommended: undefined };
    stubFetch({
      ...RESUME,
      pending_decisions: [noOptions],
      lifecycle: {
        ...RESUME.lifecycle!,
        cases: [{
          ...RESUME.lifecycle!.cases[0],
          decisions: [noOptions], pending_decision: noOptions, latest_decision: noOptions,
        }, RESUME.lifecycle!.cases[1]],
      },
    });
    act(() => root!.render(<CqTrainingPanel />));
    await flush();

    expect(container!.textContent).toContain('这道题没有给选项');
    const authorize = container!.querySelector<HTMLInputElement>('.cq-training-authorize input')!;
    await act(async () => { authorize.click(); });
    const textarea = container!.querySelector<HTMLTextAreaElement>('.cq-training-basis textarea')!;
    const setValue = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')!.set!;
    act(() => {
      setValue.call(textarea, '叫 has_assignment');
      textarea.dispatchEvent(new Event('input', { bubbles: true }));
    });
    const other = [...container!.querySelectorAll<HTMLButtonElement>('.cq-training-options button')]
      .find((button) => button.textContent === '其他 / 自定义回答')!;
    await act(async () => { other.click(); });
    await flush();
    const confirm = container!.querySelector('.cq-decision-confirm')!;
    const submit = [...confirm.querySelectorAll<HTMLButtonElement>('button')]
      .find((button) => button.textContent === '确认提交')!;
    await act(async () => { submit.click(); });
    await flush();

    const call = vi.mocked(fetch).mock.calls.find(([url, init]) =>
      String(url).includes('/cq/decision') && String(init?.method) === 'POST');
    const body = JSON.parse(String((call![1] as RequestInit).body));
    expect(body.option).toBe('其他');
    expect(body.feedback_text).toBe('叫 has_assignment');
    expect(container!.textContent).toContain('下一步到处置区');
  });

  it('阶段条保留「已裁定 / 已处置」标记，passed 显示「回归通过」（#336）', async () => {
    const resolvedCase = {
      ...RESUME.lifecycle!.cases[0],
      stage: 'passed', stage_label: '回归通过',
      pending_decision: null,
      latest_decision: { ...DECISION, status: 'resolved' },
      last_disposition: {
        action: 'approve_activate', review_state: 'approved',
        status: 'active', ts: '2026-11-18T10:00:00+00:00',
      },
    };
    stubFetch({
      ...RESUME,
      pending_decisions: [],
      lifecycle: { ...RESUME.lifecycle!, cases: [resolvedCase] },
    });
    act(() => root!.render(<CqTrainingPanel />));
    await flush();

    const text = container!.textContent ?? '';
    expect(text).toContain('回归通过');
    expect(text).toContain('已裁定');
    expect(text).toContain('已处置 · 审核通过并启用');
  });
});

describe('#744 逐题处理向导与折叠题卡', () => {
  function pendingResume(count: number): CqResumeResponse {
    const baseCase = RESUME.lifecycle!.cases[0];
    const cases: CqLifecycleCase[] = Array.from({ length: count }, (_, index) => {
      const n = index + 1;
      const decision: CqDecision = {
        ...DECISION,
        decision_id: `d-${n}`,
        case_id: `Q${n}`,
        question: `第 ${n} 题的题干？`,
      };
      return {
        ...baseCase,
        case_id: `Q${n}`,
        cq: `第 ${n} 题的题干？`,
        short_id: `Q${n}`,
        decisions: [decision],
        pending_decision: decision,
        latest_decision: decision,
      };
    });
    const pending = cases.map((item) => item.pending_decision!);
    return {
      ...RESUME,
      pending_decisions: pending,
      resolved_decisions: [],
      lifecycle: {
        ...RESUME.lifecycle!,
        summary: {
          ...RESUME.lifecycle!.summary,
          questions: count,
          pending_questions: count,
          resolved_questions: 0,
          stages: { ...RESUME.lifecycle!.summary.stages, pending: count, resolved: 0 },
          decision_counts: { pending: count, followup: 0, resolved: 0 },
        },
        cases,
      },
    };
  }

  it('有待裁定题时首屏自动进入向导；退出向导后看板卡片默认折叠，点击卡片进入向导', async () => {
    stubFetch(pendingResume(8));
    act(() => root!.render(<CqTrainingPanel />));
    await flush();

    // #744 验收：首屏只出现 1 道题的当前处理动作（自动进入向导）
    let wizard = container!.querySelector<HTMLElement>('.cq-focus-mode.cq-wizard')!;
    expect(wizard).toBeTruthy();
    expect(container!.querySelector('.cq-case-board')).toBeNull();
    expect(wizard.textContent).toContain('第 1 / 8 题');
    expect(wizard.textContent).toContain('处理完这题会发生什么');
    expect(wizard.textContent).toContain('第 1 题的题干？');
    expect(wizard.textContent).toContain('为什么问你');
    expect(wizard.textContent).toContain('推荐动作：A');
    expect(wizard.querySelectorAll('.cq-case-card')).toHaveLength(1);
    // 只显示一个 primary 按钮（采用推荐）
    const primaries = [...wizard.querySelectorAll<HTMLButtonElement>('button.btn.primary')];
    expect(primaries).toHaveLength(1);
    expect(primaries[0].textContent).toContain('采用推荐：A');
    // 其他回答方式 / 阶段历史 / 技术细节默认折叠
    const more = wizard.querySelector<HTMLDetailsElement>('details.cq-wizard-more')!;
    expect(more.open).toBe(false);
    expect(more.textContent).toContain('暂缓作答');
    expect(more.textContent).toContain('暂缓作答不会跳过待裁定统计');
    const historyFold = wizard.querySelector<HTMLDetailsElement>('details.cq-wizard-stage-history')!;
    expect(historyFold.open).toBe(false);
    expect(historyFold.querySelector('.cq-stage-bar')).toBeTruthy();

    // 退出向导后题看板仍可查看 8 题总览，卡片默认折叠
    const exit = [...wizard.querySelectorAll<HTMLButtonElement>('button')]
      .find((button) => button.textContent?.trim() === '退出向导')!;
    await act(async () => { exit.click(); });
    await flush();
    expect(container!.querySelector('.cq-focus-mode')).toBeNull();
    const board = container!.querySelector('.cq-case-board')!;
    expect(board).toBeTruthy();
    const boardCards = [...board.querySelectorAll<HTMLElement>('.cq-case-card')];
    expect(boardCards).toHaveLength(8);
    for (const card of boardCards) {
      expect(card.className).toContain('is-collapsed');
      expect(card.querySelector<HTMLDetailsElement>('details.cq-case-collapse')?.open).toBe(false);
    }
    // 点击看板卡片标题重新进入向导
    await act(async () => {
      boardCards[2].querySelector<HTMLElement>('.cq-case-card-head')!.click();
    });
    await flush();
    wizard = container!.querySelector<HTMLElement>('.cq-focus-mode.cq-wizard')!;
    expect(wizard.textContent).toContain('第 3 / 8 题');
  });

  it('无待裁定题时不自动进入向导，仍显示题看板', async () => {
    stubFetch({
      ...RESUME,
      pending_decisions: [],
      lifecycle: {
        ...RESUME.lifecycle!,
        cases: RESUME.lifecycle!.cases.filter((item) => item.stage !== 'pending'),
        summary: {
          ...RESUME.lifecycle!.summary,
          pending_questions: 0,
          stages: { ...RESUME.lifecycle!.summary.stages, pending: 0 },
          decision_counts: { pending: 0, followup: 0, resolved: 1 },
        },
      },
    });
    act(() => root!.render(<CqTrainingPanel />));
    await flush();
    expect(container!.querySelector('.cq-focus-mode')).toBeNull();
    expect(container!.querySelector('.cq-case-board')).toBeTruthy();
  });

  it('逐题处理可上一题 / 下一题 / 退出向导，重新进入不丢当前题', async () => {
    stubFetch(pendingResume(8));
    act(() => root!.render(<CqTrainingPanel />));
    await flush();
    let wizard = container!.querySelector<HTMLElement>('.cq-focus-mode')!;
    expect(wizard.textContent).toContain('第 1 / 8 题');

    const next = [...wizard.querySelectorAll<HTMLButtonElement>('button')]
      .find((button) => button.textContent?.trim() === '下一题')!;
    await act(async () => { next.click(); });
    wizard = container!.querySelector<HTMLElement>('.cq-focus-mode')!;
    expect(wizard.textContent).toContain('第 2 / 8 题');
    expect(wizard.textContent).toContain('第 2 题的题干？');

    const exit = [...wizard.querySelectorAll<HTMLButtonElement>('button')]
      .find((button) => button.textContent?.trim() === '退出向导')!;
    await act(async () => { exit.click(); });
    expect(container!.querySelector('.cq-focus-mode')).toBeNull();
    const reenter = [...container!.querySelectorAll<HTMLButtonElement>('button')]
      .find((button) => button.textContent?.startsWith('逐题处理'))!;
    await act(async () => { reenter.click(); });
    await flush();
    wizard = container!.querySelector<HTMLElement>('.cq-focus-mode')!;
    // 退出 / 重新进入不丢当前题
    expect(wizard.textContent).toContain('第 2 / 8 题');
    const prev = [...wizard.querySelectorAll<HTMLButtonElement>('button')]
      .find((button) => button.textContent?.trim() === '上一题')!;
    await act(async () => { prev.click(); });
    wizard = container!.querySelector<HTMLElement>('.cq-focus-mode')!;
    expect(wizard.textContent).toContain('第 1 / 8 题');
  });

  it('向导 primary 按钮选择推荐答案并进入确认提交；暂缓仍保留', async () => {
    stubFetch(pendingResume(2));
    act(() => root!.render(<CqTrainingPanel />));
    await flush();

    const primary = container!.querySelector<HTMLButtonElement>('.cq-wizard-primary')!;
    await act(async () => { primary.click(); });
    await flush();
    const confirm = container!.querySelector('.cq-decision-confirm')!;
    expect(confirm.textContent).toContain('回答将记录为「A」');
    expect(confirm.textContent).toContain('题目状态不变');
    const submit = [...confirm.querySelectorAll<HTMLButtonElement>('button')]
      .find((button) => button.textContent === '确认提交')!;
    await act(async () => { submit.click(); });
    await flush();
    const calls = vi.mocked(fetch).mock.calls.filter(([url, init]) =>
      String(url).includes('/cq/decision') && String(init?.method) === 'POST');
    expect(calls).toHaveLength(1);
  });
});
