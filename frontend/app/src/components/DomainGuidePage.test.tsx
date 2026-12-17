import { act } from 'react';
import { createRoot } from 'react-dom/client';
import type { Root } from 'react-dom/client';
import type { ReactElement } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import DomainGuidePage from './DomainGuidePage';
import OntologyGuideView from './OntologyGuideView';

const callUrl = (call: unknown) => String((call as unknown as [string])[0]);
import type { DomainGuide, GuideExample } from '../api/client';

/** React 19 的 act 环境标记 */
(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
Element.prototype.scrollIntoView = () => {};

const GUIDE: DomainGuide = {
  domain: 'agent_task',
  display_name: '智能体任务编排',
  mode: 'domain',
  loaded_at: '2026-11-10T12:00:00+00:00',
  guide_version: '1',
  contract_ok: true,
  profile: {
    display_name: '智能体任务编排',
    summary: '把任务、智能体、能力与约束建成可推理的本体。',
    scenarios: ['任务分派前查可执行者'],
    covers: ['能力匹配', '任务编排'],
    not_covers: ['自然语言问答'],
    capability_notes: {
      capability_match: '谁能做这个任务',
      assign: '分配任务并检查冲突',
      diagnose: '这个包没有实现 diagnose',
    },
    constraints: ['构件齐备闸门 G1–G4'],
    examples: [],
    integrations: ['REST：只读能力查询端点'],
  },
  runtime: {
    query_kinds: ['capability_match', 'orchestrate'],
    apply_kinds: ['assign'],
    declared_capabilities: ['capability_match', 'orchestrate', 'assign', 'graph_export'],
    other_capabilities: ['graph_export'],
    entity_schema: {
      class: 'simple_task_class',
      id_field: 'name',
      label_field: null,
      fields: [{ name: 'name', property: 'name', kind: 'literal', type: 'str', many: false, required: true }],
    },
    ontology: 'agent_task_ontology.owl',
    mcp: {
      transport: 'streamable-http',
      url: 'http://127.0.0.1:9000/mcp/ontology',
      cq_url: 'http://127.0.0.1:9000/mcp/cq',
      domain: 'agent_task',
      port: 9000,
      start_command: '.venv/bin/python mcp/mcp_server.py --domain agent_task --port 9000',
      stdio_command: '.venv/bin/python mcp/mcp_server.py --domain agent_task --transport stdio',
    },
    counts: { triples: 100, asserted: 80, inferred: 20, classes: 12, individuals: 23 },
    inference: { total: 20, reflexive: 12, meta: 5, business: 3 },
    health: {
      profile: 'reasoning_ready',
      profile_label: '有推理素材：23 个个体 + 39 条公理',
      facts: { individuals: 23, axioms: 39, inferred: 20, business_inferred: 3 },
      expectations: [
        { feature: '推理新增业务结论', available: true, detail: '业务派生 3 条' },
        { feature: '查依据（点推理连线看前提）', available: true, detail: '有业务个体，可逐条展开前提链' },
      ],
      suggestion: '切到「推理新增」看结论，再点一条绿色虚线查依据。',
    },
    rules: {
      ok: true, total_derived: 7, exceeded_iterations: false,
      elapsed_ms: 12, materialize_ms: 30,
      files: [{
        file: 'R1_capability_coverage.ttl',
        label: '能力全覆盖',
        comment: '为每个任务推导可执行它的智能体。',
        rule_count: 1,
        derived: 7,
        derived_triples: [
          { s: 'dev_agent', p: 'can_execute', o: 't_login_dev' },
          { s: 'junior_dev', p: 'can_execute', o: 't_login_dev' },
        ],
        derived_truncated: false,
        sample_query: 'SELECT ?s ?o WHERE { ?s <http://ontology.localhost/agent-task#can_execute> ?o } LIMIT 5',
        error: null,
      }], note: null,
    },
    gates: {
      verified: [
        { id: 'G1', name: 'DL 格式', enabled: true },
        { id: 'G2', name: '一致性', enabled: true },
        { id: 'G3', name: '物化冒烟', enabled: true },
        { id: 'G4', name: 'SHACL 形状', enabled: true },
      ],
      skipped: [],
      closed: [],
    },
    policy: {
      available: true,
      classes: ['Agent', 'Task', 'Capability', 'ComplianceRequirement'],
      predicates: ['has_capability', 'required_by', 'can_execute', 'depends_on', 'assigned_to'],
      channels: ['MCP 语义白名单工具'],
      not_applied: ['REST /api/query', '界面 SPARQL 面板'],
    },
    graph_groups: [{ name: 'Agent', class: 'Agent', label: '智能体', members: ['dev_agent'] }],
    individuals: ['dev_agent', 'junior_dev', 't_login_dev'],
  },
  reconcile: {
    notes_without_capability: [{ capability: 'diagnose', note: '这个包没有实现 diagnose' }],
    capabilities_without_note: ['graph_export'],
    unavailable_examples: [{ id: 'T2-08', reason: '该能力会修改本体，不提供页内试跑' }],
  },
  examples: [
    {
      id: 'T2-01',
      question: '哪些智能体可以执行「登录模块开发」？',
      capability: 'capability_match',
      params: { task: 't_login_dev' },
      answer_hint: 'dev_agent、junior_dev',
      via: 'R1 能力匹配',
      endpoint: 'POST /api/domains/current/capabilities/query',
      safe: true,
      reason: null,
    },
    {
      id: 'T2-08',
      question: '把「敏感数据报表开发」分配给「初级研发Agent」会怎样？',
      capability: 'assign',
      params: { task: 't_compliance_dev', agent: 'junior_dev' },
      answer_hint: '触发 R4 合规冲突',
      via: 'R4 合规冲突',
      endpoint: null,
      safe: false,
      reason: '该能力会修改本体，不提供页内试跑',
    },
  ],
};

let root: Root | null = null;
let container: HTMLDivElement | null = null;

/**
 * 测试夹具补齐 #139 的 `capability_slots`：槽位来自能力说明 ∪ 题目里的能力名，
 * 状态直接沿用框架已判定的 `safe / reason`（测试不重造后端判定）。
 */
function withGuide(guide: DomainGuide): DomainGuide {
  if (guide.capability_slots) return guide;
  const capabilities = [
    ...new Set([
      ...Object.keys(guide.profile.capability_notes),
      ...guide.examples.map((example) => example.capability),
    ]),
  ];
  return {
    ...guide,
    capability_slots: capabilities.map((capability) => {
      const examples = guide.examples.filter((item) => item.capability === capability);
      const runnable = examples.some((item) => item.safe);
      const state = examples.length === 0 ? 'no_example' : runnable ? 'runnable' : 'write_only';
      return {
        capability,
        note: guide.profile.capability_notes[capability] ?? null,
        state,
        reason: state === 'runnable' ? null : (examples[0]?.reason ?? '当前不可试跑'),
        next_steps: state === 'runnable'
          ? []
          : [{ action: 'open_endpoint', label: '看请求参数与示例（第 05 问）' }],
        examples,
      };
    }),
  };
}

beforeEach(() => {
  window.localStorage.clear();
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
  vi.restoreAllMocks();
});

function render(node: ReactElement) {
  act(() => root!.render(node));
}

function buttons(text?: string): HTMLButtonElement[] {
  const all = [...container!.querySelectorAll('button')];
  return text ? all.filter((b) => b.textContent?.includes(text)) : all;
}

function runtimeGroup(title: string): HTMLElement {
  return [...container!.querySelectorAll<HTMLElement>('#guide-runtime .guide-runtime-group')]
    .find((group) => group.querySelector('.guide-runtime-group-title')?.textContent?.includes(title))!;
}

describe('本体 › 说明（#637）', () => {
  it('sections 裁剪时只渲染保留章节，不再输出完整 MCP 配置', () => {
    render(
      <DomainGuidePage
        guide={withGuide(GUIDE)}
        error={null}
        loading={false}
        onRetry={() => {}}
        sections={['overview', 'examples', 'capabilities']}
      />,
    );
    const text = container!.textContent ?? '';
    expect(text).toContain('这个包是干什么的');
    expect(text).toContain('能问它什么');
    expect(text).toContain('能让它做什么');
    expect(text).not.toContain('怎么接进去');
    expect(text).not.toContain('现在跑的是哪一份');
    expect(text).not.toContain('mcpServers');
  });

  it('OntologyGuideView 保留三行速读与 01–03 问，旧入口指向质量与接入 MCP 配置', () => {
    render(
      <OntologyGuideView
        guide={withGuide(GUIDE)}
        error={null}
        loading={false}
        onRetry={() => {}}
      />,
    );
    const text = container!.textContent ?? '';
    expect(text).toContain('三行速读');
    expect(text).toContain('智能体任务编排');
    expect(text).not.toContain('mcpServers');
    const headings = [...container!.querySelectorAll('h2')].map((node) => node.textContent);
    expect(headings).not.toContain('怎么接进去');
    expect(headings).not.toContain('现在跑的是哪一份');
    const pointers = container!.querySelector('.ontology-guide-pointers')!;
    expect(pointers.querySelector('a[href="#/ontology/quality"]')?.textContent).toContain('本体 › 质量');
    expect(pointers.querySelector('a[href="#/access/mcp"]')?.textContent).toContain('接入 › MCP 配置');
    // #654 B-7：迁移指针去掉「04/05/06 问」这类内部编号与设计口吻
    expect(pointers.textContent).not.toContain('04 问');
    expect(pointers.textContent).not.toContain('05 问');
    expect(pointers.textContent).not.toContain('06 问');
    expect(pointers.textContent).not.toContain('怎么接进去');
    expect(pointers.textContent).not.toContain('全站唯一一份');
    expect(text).not.toContain('怎么接进去');
    expect(text).not.toContain('02 区');
    expect(text).not.toContain('03 区');
    expect(pointers.textContent).toContain('当前领域的完整 MCP 配置见');
  });
});

describe('DomainGuidePage（#103 当前领域单页）', () => {
  it('渲染六问目录、覆盖 / 不覆盖与示例题，safe 由响应决定', () => {
    render(<DomainGuidePage guide={withGuide(GUIDE)} error={null} loading={false} onRetry={() => {}} />);

    const text = container!.textContent ?? '';
    for (const title of ['这个包是干什么的', '能问它什么', '能让它做什么', '凭什么可信', '怎么接进去', '现在跑的是哪一份']) {
      expect(text).toContain(title);
    }
    expect(text).toContain('智能体任务编排');
    expect(text).toContain('自然语言问答');
    expect(text).toContain('可在页内试跑');
    expect(text).toContain('仅预览请求');

    // 声明存在但没写说明的能力照样显示，并带正式空态文案
    expect(text).toContain('该包暂未提供用途说明');
    expect(text).toContain('说明与实际不符');
    expect(text).toContain('会写盘');
    expect(text).toContain('照着做 · 请求预览');
    // #121：推理新增拆成自反 / 元层 / 业务，不再只给一个总数
    expect(text).toContain('推理新增构成：自反 12 · 元层 5 · 业务派生 3');
    expect(text).toContain('MCP 接入');
    expect(text).toContain(`http://${window.location.hostname}:9000/mcp/ontology`);
    expect(text).not.toContain('URL 填 http://127.0.0.1:9000/mcp。');
    expect(text).toContain(`http://${window.location.hostname}:9000/mcp/cq`);
    expect(text).toContain('stdio 是单通道');
    expect(text).toContain('mcpServers');
    expect(text).toContain('<项目根目录>/.venv/bin/python');
  });

  it('#277 说明页显示 MCP 实时领域、工具数与不同步提示', () => {
    render(
      <DomainGuidePage
        guide={withGuide(GUIDE)}
        error={null}
        loading={false}
        onRetry={() => {}}
        mcpSync={{
          running: true, synced: false, api_domain: 'agent_task',
          mcp_domain: 'imported', tools: 15, domain_tools: 0,
        }}
      />,
    );

    const text = container!.textContent ?? '';
    expect(text).toContain('MCP 当前领域');
    expect(text).toContain('imported');
    expect(text).toContain('工具 15 个');
    expect(text).toContain('MCP 仍指向 imported，页面是 智能体任务编排（agent_task）');
  });

  it('#135 切题后把新展开的卡片滚到内容区顶部，而不是 section 顶部', () => {
    // 全局 scrollIntoView 在文件顶部被打成空实现：这里换成 spy，断言真的定位到卡片。
    const scroll = vi.spyOn(Element.prototype, 'scrollIntoView');
    render(<DomainGuidePage guide={withGuide(GUIDE)} error={null} loading={false} onRetry={() => {}} />);

    const cardOf = (id: string) => container!.querySelector(`#guide-example-${id}`)!;
    const openOf = (id: string) =>
      [...cardOf(id).querySelectorAll('button')].find((b) => b.textContent === '照着做')!;
    const section = document.getElementById('guide-examples');

    act(() => openOf('T2-01').click());
    expect(scroll).toHaveBeenCalledTimes(1);
    expect(scroll.mock.contexts[0]).toBe(cardOf('T2-01'));

    // 第 2 题：上一题收起 + 本题展开，仍要定位到新卡片（旧实现在这里只改 state、不滚动）
    act(() => openOf('T2-08').click());
    expect(cardOf('T2-01').className).not.toContain('open');
    expect(scroll).toHaveBeenCalledTimes(2);
    expect(scroll.mock.contexts[1]).toBe(cardOf('T2-08'));

    // 定位目标是卡片，不是 02 区 section 顶部
    expect(scroll.mock.contexts.every((ctx) => ctx !== section)).toBe(true);
  });

  it('#135 试跑返回后不再二次滚动，当前题不被顶走', async () => {
    const fetchMock = vi.fn(async () => ({
      ok: true,
      status: 200,
      statusText: 'OK',
      json: async () => ({ matches: ['dev_agent'], derivation: ['前提 A → 结论 B'] }),
    }));
    vi.stubGlobal('fetch', fetchMock);
    const scroll = vi.spyOn(Element.prototype, 'scrollIntoView');

    render(<DomainGuidePage guide={withGuide(GUIDE)} error={null} loading={false} onRetry={() => {}} />);
    const card = container!.querySelector('#guide-example-T2-01')!;
    act(() => ([...card.querySelectorAll('button')].find((b) => b.textContent === '照着做') as HTMLButtonElement).click());
    expect(scroll).toHaveBeenCalledTimes(1);

    const run = [...card.querySelectorAll('button')].find((b) => b.textContent === '用示例问一次') as HTMLButtonElement;
    await act(async () => {
      run.click();
    });

    // 结果只往卡片内部追加：不再把用户从结果区拽回题头
    expect(card.textContent).toContain('本次真实返回');
    expect(scroll).toHaveBeenCalledTimes(1);
  });

  it('#135 发送入口放在参数之后、请求预览之前，展开首屏可见', () => {
    render(<DomainGuidePage guide={withGuide(GUIDE)} error={null} loading={false} onRetry={() => {}} />);
    const card = container!.querySelector('#guide-example-T2-01')!;
    act(() => ([...card.querySelectorAll('button')].find((b) => b.textContent === '照着做') as HTMLButtonElement).click());

    const action = card.querySelector('.guide-do-action')!;
    const params = card.querySelector('.guide-param-grid')!;
    const requestStep = [...card.querySelectorAll('.guide-do-step')]
      .find((el) => el.textContent?.includes('2 · 系统会发出什么请求'))!;

    expect(action).not.toBeNull();
    expect(action.textContent).toContain('用示例问一次');
    // params 在 action 之前，action 在请求预览之前
    expect(params.compareDocumentPosition(action) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(action.compareDocumentPosition(requestStep) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it('#135 换包后不残留展开项与滚动位置', () => {
    render(<DomainGuidePage guide={withGuide(GUIDE)} error={null} loading={false} onRetry={() => {}} />);
    const card = container!.querySelector('#guide-example-T2-01')!;
    act(() => ([...card.querySelectorAll('button')].find((b) => b.textContent === '照着做') as HTMLButtonElement).click());
    expect(container!.querySelector('.guide-example.open')).not.toBeNull();

    const content = container!.querySelector('.guide-content') as HTMLDivElement;
    content.scrollTop = 620;

    render(<DomainGuidePage guide={withGuide({ ...GUIDE, domain: 'other_domain' })} error={null} loading={false} onRetry={() => {}} />);
    expect(container!.querySelector('.guide-example.open')).toBeNull();
    expect(content.scrollTop).toBe(0);
  });

  it('#129 本体体检：分型、预期与下一步同屏给出', () => {
    render(<DomainGuidePage guide={withGuide(GUIDE)} error={null} loading={false} onRetry={() => {}} />);
    const text = container!.textContent ?? '';

    expect(text).toContain('本体体检');
    expect(text).toContain('有推理素材：23 个个体 + 39 条公理');
    expect(text).toContain('个体 23 · TBox 公理 39 · 推理新增 20（业务 3）');
    expect(text).toContain('推理新增业务结论');
    expect(text).toContain('业务派生 3 条');
    expect(text).toContain('下一步：切到「推理新增」看结论');
  });

  it('#130 类计数含 owl:Thing 时标注业务类，与示例题「共 N 个类」对得上', () => {
    const guide: DomainGuide = {
      ...GUIDE,
      imported: true,
      runtime: {
        ...GUIDE.runtime,
        counts: { ...GUIDE.runtime.counts, classes: 4, business_classes: 3 },
      },
    };
    render(<DomainGuidePage guide={withGuide(guide)} error={null} loading={false} onRetry={() => {}} />);
    // #657 P2-2：主指标显示类总数 4，副标注给业务类 3 与口径说明
    expect(container!.textContent).toContain('业务类 3（owl:Thing 不计）');
    expect(container!.textContent).not.toContain('含 owl:Thing 共 4');
    expect(container!.querySelector('.guide-count-sub')?.textContent)
      .toBe('业务类 3（owl:Thing 不计）');
  });

  it('只读示例：下拉候选来自 runtime.individuals，换值后请求体同步变化', async () => {
    const fetchMock = vi.fn(async () => ({
      ok: true,
      status: 200,
      statusText: 'OK',
      json: async () => ({ matches: ['dev_agent'], derivation: ['前提 A → 结论 B'] }),
    }));
    vi.stubGlobal('fetch', fetchMock);

    render(<DomainGuidePage guide={withGuide(GUIDE)} error={null} loading={false} onRetry={() => {}} />);

    const card = container!.querySelector('#guide-example-T2-01')!;
    const open = [...card.querySelectorAll('button')].find((b) => b.textContent === '照着做')!;
    act(() => open.click());

    const select = card.querySelector('select')!;
    expect([...select.options].map((o) => o.value)).toEqual(['dev_agent', 'junior_dev', 't_login_dev']);

    act(() => {
      select.value = 'junior_dev';
      select.dispatchEvent(new Event('change', { bubbles: true }));
    });

    const run = [...card.querySelectorAll('button')].find((b) => b.textContent === '用示例问一次')!;
    await act(async () => {
      run.click();
    });

    const [url, options] = fetchMock.mock.calls.find((call) => callUrl(call).includes('/capabilities/query')) as unknown as [string, RequestInit];
    expect(url).toBe('/api/domains/current/capabilities/query');
    expect(JSON.parse(String(options.body))).toEqual({
      kind: 'capability_match',
      params: { task: 'junior_dev' },
    });
    expect(card.textContent).toContain('依据链');
    expect(card.textContent).toContain('前提 A → 结论 B');
    expect(card.textContent).toContain('本次真实返回');
    expect(card.textContent).not.toContain('示例返回');
  });

  it('变更能力示例只给请求预览与原因，不出现试跑按钮', () => {
    render(<DomainGuidePage guide={withGuide(GUIDE)} error={null} loading={false} onRetry={() => {}} />);

    const card = container!.querySelector('#guide-example-T2-08')!;
    const open = [...card.querySelectorAll('button')].find((b) => b.textContent === '照着做')!;
    act(() => open.click());

    expect(card.textContent).toContain('该能力会修改本体，不提供页内试跑');
    expect([...card.querySelectorAll('button')].some((b) => b.textContent === '用示例问一次')).toBe(false);
    expect(card.textContent).toContain('仅预览');
  });

  it('空槽位是正式状态：明确说「未声明任何能力槽位」，不显示空表也不拿别的包填充', () => {
    const empty: DomainGuide = {
      ...GUIDE,
      profile: { ...GUIDE.profile, examples: [], capability_notes: {} },
      examples: [],
      reconcile: {
        notes_without_capability: [],
        capabilities_without_note: ['graph_export'],
        unavailable_examples: [],
      },
    };
    render(<DomainGuidePage guide={withGuide(empty)} error={null} loading={false} onRetry={() => {}} />);

    const text = container!.textContent ?? '';
    expect(text).toContain('该包未声明任何能力槽位');
    expect(text).toContain('该包暂未提供用途说明');
    expect(container!.querySelectorAll('.guide-example')).toHaveLength(0);
  });

  it('通用模式下领域能力整组置灰并给出原因', () => {
    const generic: DomainGuide = { ...GUIDE, mode: 'generic' };
    render(<DomainGuidePage guide={withGuide(generic)} error={null} loading={false} onRetry={() => {}} />);

    const text = container!.textContent ?? '';
    expect(text).toContain('领域能力整组不可用');
    expect(container!.querySelectorAll('.guide-cap-grid .guide-cap-group.is-disabled')).toHaveLength(3);
  });

  it('#521 按来源分组：本包 / 系统自带两层，槽位不再只标一侧', () => {
    const frameworkExample: GuideExample = {
      id: 'T2-05',
      question: '本体里有哪些类？',
      capability: 'query_sparql',
      params: {},
      answer_hint: 'Agent、Task',
      via: '通用端点',
      endpoint: 'POST /api/query',
      safe: true,
      reason: null,
    };
    const genericCapabilities = [
      { capability: 'query_sparql', endpoint: '/api/query', state: 'available', example_count: 1 },
      { capability: 'individuals', endpoint: '/api/individuals', state: 'available', example_count: 0 },
      { capability: 'types_of', endpoint: '/api/types', state: 'available', example_count: 0 },
      { capability: 'property_values', endpoint: '/api/property', state: 'available', example_count: 0 },
      { capability: 'classes', endpoint: '/api/classes', state: 'available', example_count: 0 },
      { capability: 'infer', endpoint: '/api/infer', state: 'available', example_count: 0 },
      { capability: 'proof', endpoint: 'GET /api/ontology/proof', state: 'available', example_count: 0 },
    ];
    const frameworkGuide: DomainGuide = {
      ...GUIDE,
      // 所有领域能力都写了说明：这样页面里不该再出现「包没写说明」那句话。
      profile: {
        ...GUIDE.profile,
        capability_notes: {
          ...GUIDE.profile.capability_notes,
          orchestrate: '把任务拆成可执行步骤',
          graph_export: '导出当前图谱',
        },
      },
      reconcile: {
        notes_without_capability: [],
        capabilities_without_note: [],
        unavailable_examples: [],
      },
      runtime: { ...GUIDE.runtime, generic_capabilities: genericCapabilities },
      examples: [frameworkExample],
      capability_slots: [
        {
          capability: 'capability_match',
          origin: 'domain',
          note: '谁能做这个任务',
          state: 'no_example',
          reason: '当前本体缺少能出题的内容',
          next_steps: [{ action: 'open_endpoint', label: '直接调用通用只读端点（第 05 问）' }],
          examples: [],
        },
        {
          capability: 'query_sparql',
          origin: 'framework',
          note: null,
          state: 'runnable',
          reason: null,
          next_steps: [],
          examples: [frameworkExample],
        },
      ],
    };

    render(<DomainGuidePage guide={frameworkGuide} error={null} loading={false} onRetry={() => {}} />);

    const text = container!.textContent ?? '';
    // 03 问：两层分组 + 系统自带 7 项全量，含 0 题的 classes / infer / proof。
    expect(text).toContain('本包能力');
    expect(text).toContain('系统自带能力');
    expect(text).toContain('/api/classes');
    expect(text).toContain('/api/infer');
    expect(text).toContain('GET /api/ontology/proof');
    expect(text).toContain('当前题库没有引用这道能力');
    expect(text).toContain('1 道示例题');
    // 系统自带能力的空说明不再是「包没写」。
    expect(text).toContain('系统自带能力，不需要领域包声明用途');
    expect(text).not.toContain('该包暂未提供用途说明');

    // 02 区：来源用组标题表达，槽位里不再出现「框架通用」徽标。
    const examplesSection = container!.querySelector('#guide-examples')!;
    const groups = [...examplesSection.querySelectorAll('.guide-slot-group')];
    expect(groups).toHaveLength(2);
    expect(groups[0].querySelector('.guide-slot-group-title')?.textContent).toBe('本包能力');
    expect(groups[1].querySelector('.guide-slot-group-title')?.textContent).toBe('系统自带能力');
    expect(groups[0].textContent).toContain('capability_match');
    expect(groups[1].textContent).toContain('query_sparql');
    expect(text).not.toContain('框架通用');

    // 通用模式：本包三组置灰，系统自带层仍可用——这正是两者的边界。
    render(<DomainGuidePage guide={{ ...frameworkGuide, mode: 'generic' }} error={null} loading={false} onRetry={() => {}} />);
    expect(container!.querySelectorAll('.guide-cap-grid .guide-cap-group.is-disabled')).toHaveLength(3);
    const frameworkGroup = container!.querySelector('.guide-cap-group-framework')!;
    expect(frameworkGroup.classList.contains('is-disabled')).toBe(false);
    expect(frameworkGroup.textContent).toContain('系统自带');
  });

  it('#526 已声明但未接通道：说事实、不再猜「仅 MCP」，下一步不指向 05 问', () => {
    const notWired: DomainGuide = {
      ...GUIDE,
      capability_slots: [{
        capability: 'graph_export',
        origin: 'domain',
        note: '导出当前图谱',
        state: 'not_wired',
        reason: '该能力已声明，但没有注册只读 / 变更处理器：页内没有可调用的通用端点',
        next_steps: [{ action: 'open_declaration', label: '看声明清单（第 03 问）' }],
        examples: [],
      }],
      runtime: { ...GUIDE.runtime, generic_capabilities: [] },
    };

    render(<DomainGuidePage guide={notWired} error={null} loading={false} onRetry={() => {}} />);
    const text = container!.textContent ?? '';

    expect(text).toContain('未接入调用通道');
    expect(text).toContain('没有注册只读 / 变更处理器');
    expect(text).toContain('看声明清单（第 03 问）');
    expect(text).not.toContain('可能仅 MCP 暴露');
    expect(text).not.toContain('仅经 MCP 暴露');
    expect(text).not.toContain('MCP 接入与工具说明');
  });

  it('导入的本体：页头 / 运行态显示展示名，横幅讲清只读边界（#119）', () => {
    const imported: DomainGuide = {
      ...GUIDE,
      domain: 'imported',
      display_name: '导入的本体',
      imported: true,
      examples: [],
      profile: { ...GUIDE.profile, display_name: '导入的本体' },
      runtime: {
        ...GUIDE.runtime,
        ontology: '3f2a1b9c-people.owl',
        individuals: [],
        mcp: {
          ...GUIDE.runtime.mcp,
          note: 'MCP 工具在启动时按领域注册；导入的本体没有领域适配器。',
        },
        inference: { total: 20, reflexive: 12, meta: 8, business: 0 },
      },
      reconcile: { notes_without_capability: [], capabilities_without_note: [], unavailable_examples: [] },
    };
    render(<DomainGuidePage guide={withGuide(imported)} error={null} loading={false} onRetry={() => {}} />);

    const text = container!.textContent ?? '';
    // 内部标识 imported 不上页面；展示名只在 06 问的「领域」里保留一处
    expect(text).not.toContain('imported');
    const domainRow = [...container!.querySelectorAll('.guide-kv')]
      .find((row) => row.textContent?.startsWith('领域'));
    expect(domainRow?.textContent).toContain('导入的本体');
    expect(text).toContain('只读：领域专属推理不可用');
    expect(text).toContain('导入的本体（只读）');
    // 真实文件名出现在运行态，而不是拿来当领域名
    expect(text).toContain('3f2a1b9c-people.owl');
    // 领域专属推理不可用，且说明重启后的去向（而不是暗示导入是持久的）
    expect(text).toContain('领域专属推理不可用');
    expect(text).toContain('重启服务会回到默认领域');
    // MCP 启动命令退回默认领域时，页面要讲清原因
    expect(text).toContain('MCP 工具在启动时按领域注册');
    // 业务派生为 0 是一句明确结论，不是让用户自己猜
    expect(text).toContain('业务派生 0（推不出新的业务结论）');
  });

  it('只读 GET 示例：请求走查询串，curl 预览不带 -X / -d（#119）', async () => {
    const fetchMock = vi.fn(async () => ({
      ok: true,
      status: 200,
      statusText: 'OK',
      json: async () => ({ mode: 'asserted', rule: null, premises: [] }),
    }));
    vi.stubGlobal('fetch', fetchMock);

    const imported: DomainGuide = {
      ...GUIDE,
      domain: 'imported',
      display_name: '导入的本体',
      imported: true,
      examples: [{
        id: 'IMP-07',
        question: '「alice」是「Person」这条结论凭什么成立？',
        capability: 'proof',
        params: { s: 'alice', p: 'type', o: 'Person' },
        answer_hint: '断言：这条结论直接写在导入的本体里，没有推理前提',
        via: '推导依据（断言 / 推理 / 推不出）',
        group: '查依据',
        endpoint: 'GET /api/ontology/proof',
        safe: true,
        reason: null,
      }],
    };
    render(<DomainGuidePage guide={withGuide(imported)} error={null} loading={false} onRetry={() => {}} />);

    const card = container!.querySelector('#guide-example-IMP-07')!;
    const open = [...card.querySelectorAll('button')].find((b) => b.textContent === '照着做')!;
    act(() => open.click());

    const expectedUrl = '/api/ontology/proof?s=alice&p=type&o=Person';
    expect(card.textContent).toContain(`${window.location.origin}${expectedUrl}`);
    // GET 请求不该出现 JSON 体或 -X，否则照着 curl 会发成 POST
    expect(card.textContent).toContain('curl -s ');
    expect(card.textContent).not.toContain('-d \'');

    const run = [...card.querySelectorAll('button')].find((b) => b.textContent === '用示例问一次')!;
    await act(async () => {
      run.click();
    });

    const [url] = fetchMock.mock.calls.find((call) => callUrl(call).includes('/api/ontology/proof')) as unknown as [string, RequestInit];
    expect(url).toBe(expectedUrl);
    expect(card.textContent).toContain('本次真实返回');
    expect(card.textContent).toContain('asserted');
  });

  it('通用只读端点示例：按 endpoint 派发，请求体就是题目 params（#109）', async () => {
    const sparql = 'SELECT ?dep WHERE { ?s ?p ?dep }';
    const fetchMock = vi.fn(async () => ({
      ok: true,
      status: 200,
      statusText: 'OK',
      json: async () => ({ rows: [] }),
    }));
    vi.stubGlobal('fetch', fetchMock);

    const withGeneric: DomainGuide = {
      ...GUIDE,
      examples: [
        ...GUIDE.examples,
        {
          id: 'T2-05',
          question: '「登录测试」的依赖链是什么？',
          capability: 'query_sparql',
          params: { sparql },
          answer_hint: 't_login_dev',
          via: '传递依赖',
          endpoint: 'POST /api/query',
          safe: true,
          reason: null,
        },
      ],
    };
    render(<DomainGuidePage guide={withGuide(withGeneric)} error={null} loading={false} onRetry={() => {}} />);

    const card = container!.querySelector('#guide-example-T2-05')!;
    const open = [...card.querySelectorAll('button')].find((b) => b.textContent === '照着做')!;
    act(() => open.click());

    // SPARQL 文本不是本体个体：不给下拉，按原文静态展示，并指路图谱页
    expect(card.querySelector('select')).toBeNull();
    expect(card.textContent).toContain('复制后可到「本体 › 图谱 → SPARQL 查询」直接粘贴执行');
    // 请求预览指向真实端点，而不是能力查询端点
    expect(card.textContent).toContain('/api/query');
    expect(card.textContent).not.toContain('/api/domains/current/capabilities/query');

    const run = [...card.querySelectorAll('button')].find((b) => b.textContent === '用示例问一次')!;
    await act(async () => {
      run.click();
    });

    const [url, options] = fetchMock.mock.calls.find((call) => callUrl(call) === '/api/query') as unknown as [string, RequestInit];
    expect(url).toBe('/api/query');
    expect(JSON.parse(String(options.body))).toEqual({ sparql });
  });

  it('编排结果渲染执行方案卡：步骤 / 执行者 / 约束徽标 / 依据链（#110）', async () => {
    const plan = {
      task: 't_feature',
      task_label: '新功能上线',
      is_complex: true,
      steps: [
        {
          idx: 1, task: 't_req', task_label: '需求分析任务', risk_level: 1,
          executor: 'req_agent', executor_label: '需求分析Agent', kind: 'conclusion',
          reason: '具备能力 需求分析能力',
          constraints: [
            { rule: 'R5', label: '人工介入', satisfied: true, detail: '无需人工介入' },
            { rule: 'R6', label: '双人复核', satisfied: true, detail: '未触发' },
          ],
          requires_confirmation: false, requires_dual_review: false,
          reviewers: [],
        },
        {
          idx: 2, task: 't_deploy', task_label: '生产部署发布', risk_level: 4,
          executor: 'deploy_agent', executor_label: '部署Agent', kind: 'conclusion',
          reason: '具备能力 部署发布能力',
          constraints: [
            { rule: 'R5', label: '人工介入', satisfied: true, detail: '无需人工介入' },
            { rule: 'R6', label: '双人复核', satisfied: false, detail: '风险等级 4 ≥ 4 的简单任务，需第二名复核人放行' },
          ],
          requires_confirmation: false, requires_dual_review: true,
          reviewers: [
            { agent: 'test_agent', agent_label: '测试Agent' },
            { agent: 'dev_agent', agent_label: '研发Agent' },
            { agent: 'req_agent', agent_label: '需求分析Agent' },
          ],
        },
      ],
      warnings: ['第 2 步「生产部署发布」触发 R6 双人复核：风险等级 4 ≥ 4 的简单任务'],
      requires_confirmation: true,
      requires_dual_review: true,
      derivation: ['总方案依据'],
      sub_derivations: [[], ['部署步骤依据']],
    };
    const fetchMock = vi.fn(async () => ({
      ok: true,
      status: 200,
      statusText: 'OK',
      json: async () => plan,
    }));
    vi.stubGlobal('fetch', fetchMock);

    const withPlan: DomainGuide = {
      ...GUIDE,
      examples: [
        ...GUIDE.examples,
        {
          id: 'T2-15',
          question: '「新功能上线」该怎么排？',
          capability: 'orchestrate',
          params: { task: 't_feature' },
          answer_hint: '5 步',
          via: '任务编排',
          endpoint: 'POST /api/domains/current/capabilities/query',
          safe: true,
          reason: null,
        },
      ],
    };
    render(<DomainGuidePage guide={withGuide(withPlan)} error={null} loading={false} onRetry={() => {}} />);

    const card = container!.querySelector('#guide-example-T2-15')!;
    const open = [...card.querySelectorAll('button')].find((b) => b.textContent === '照着做')!;
    act(() => open.click());
    const run = [...card.querySelectorAll('button')].find((b) => b.textContent === '用示例问一次')!;
    await act(async () => {
      run.click();
    });

    expect(card.textContent).toContain('执行方案');
    expect(card.textContent).toContain('共 2 步 · 2 个执行者');
    expect(card.textContent).toContain('1 处需双人复核');
    expect(card.textContent).toContain('第 2 步「生产部署发布」触发 R6 双人复核');
    expect(card.textContent).toContain('R6 双人复核');
    expect(card.textContent).toContain('风险 4');
    // 方案只呈现，不提供执行 / 调度按钮
    const planButtons = [...card.querySelectorAll('.guide-plan button')];
    expect(planButtons.length).toBe(2);
    expect(planButtons.every((b) => !/执行|调度|运行中/.test(b.textContent ?? ''))).toBe(true);

    const stepButtons = [...card.querySelectorAll('.guide-plan-step')] as HTMLButtonElement[];
    act(() => stepButtons[1].click());
    expect(card.textContent).toContain('风险等级 4 ≥ 4 的简单任务，需第二名复核人放行');
    expect(card.textContent).toContain('部署步骤依据');
    // #113：展开后列出可复核人，且不含本步执行者 deploy_agent
    const reviewerBox = card.querySelector('.guide-plan-reviewers')!;
    expect(reviewerBox).not.toBeNull();
    expect(reviewerBox.textContent).toContain('可复核人');
    expect(reviewerBox.textContent).toContain('测试Agent');
    expect(reviewerBox.textContent).toContain('研发Agent');
    expect(reviewerBox.textContent).toContain('需求分析Agent');
    expect(reviewerBox.textContent).not.toContain('部署Agent');
  });

  it('范式要素对照表：有则渲染四列表，无则不显示空表（#111）', () => {
    const withMap: DomainGuide = {
      ...GUIDE,
      profile: {
        ...GUIDE.profile,
        paradigm_map: [
          { element: '任务', in_ontology: 'Task', where: '编排的对象', yours: '工单' },
          { element: '能力', in_ontology: 'Capability', where: 'R1 的依据', yours: '技能' },
        ],
      },
    };
    render(<DomainGuidePage guide={withGuide(withMap)} error={null} loading={false} onRetry={() => {}} />);
    const paradigm = container!.querySelector('.guide-paradigm')!;
    expect(paradigm).not.toBeNull();
    expect(paradigm.textContent).toContain('范式要素对照');
    const table = paradigm.querySelector('.guide-table')!;
    expect(table).not.toBeNull();
    expect(table.textContent).toContain('本体里叫什么');
    expect(table.textContent).toContain('你的系统里通常对应什么');
    expect(table.textContent).toContain('工单');
    expect(table.querySelectorAll('tbody tr')).toHaveLength(2);

    act(() => root!.unmount());
    root = createRoot(container!);
    render(<DomainGuidePage guide={withGuide(GUIDE)} error={null} loading={false} onRetry={() => {}} />);
    expect(container!.querySelector('.guide-paradigm')).toBeNull();
  });

  it('#538 核对列：四态各一行，来源与本体名由后端判定', () => {
    const withMap: DomainGuide = {
      ...GUIDE,
      profile: {
        ...GUIDE.profile,
        paradigm_map: [
          { element: '任务', in_ontology: 'Task', where: '编排', yours: '工单', ontology_refs: ['Task'] },
          { element: '执行者', in_ontology: 'Agent', where: 'w', yours: '员工', ontology_refs: ['Agent'] },
          { element: '工具', in_ontology: 'Tool', where: 'w', yours: 'CLI', ontology_refs: ['Tool'] },
          { element: '规则', in_ontology: 'rules/*.ttl', where: 'w', yours: '制度', kind: 'implementation' },
        ],
      },
      runtime: {
        ...GUIDE.runtime,
        paradigm_check: [
          { element: '任务', kind: 'ontology', refs: [{ name: 'Task', exists: true, as: 'class' }], status: 'verified' },
          { element: '执行者', kind: 'ontology', refs: [{ name: 'Agent', exists: false, as: null }], status: 'mismatch', missing: ['Agent'] },
          { element: '工具', kind: 'ontology', refs: [], status: 'unverifiable' },
          { element: '规则', kind: 'implementation', refs: [], status: 'implementation' },
        ],
      },
    };
    render(<DomainGuidePage guide={withGuide(withMap)} error={null} loading={false} onRetry={() => {}} />);
    const table = container!.querySelector('.guide-paradigm .guide-table')!;
    expect(table.textContent).toContain('核对');
    expect(table.textContent).toContain('本体中已核对');
    expect(table.textContent).toContain('本体中找不到 Agent');
    expect(table.textContent).toContain('未声明可核对的本体名');
    expect(table.textContent).toContain('实现层，不是本体类');
    expect(table.querySelectorAll('tbody tr')).toHaveLength(4);
  });

  it('#538 老响应没有 paradigm_check 时照旧四列，不显示核对列', () => {
    const withMap: DomainGuide = {
      ...GUIDE,
      profile: {
        ...GUIDE.profile,
        paradigm_map: [{ element: '任务', in_ontology: 'Task', where: '编排', yours: '工单' }],
      },
      runtime: { ...GUIDE.runtime, paradigm_check: undefined },
    };
    render(<DomainGuidePage guide={withGuide(withMap)} error={null} loading={false} onRetry={() => {}} />);
    const table = container!.querySelector('.guide-paradigm .guide-table')!;
    const headers = [...table.querySelectorAll('thead th')].map((th) => th.textContent);
    expect(headers).toHaveLength(4);
    expect(headers).not.toContain('核对');
  });

  it('#538 两句提示语：说明是手写迁移层，第四列是类比物', () => {
    const withMap: DomainGuide = {
      ...GUIDE,
      profile: {
        ...GUIDE.profile,
        paradigm_map: [{ element: '任务', in_ontology: 'Task', where: '编排', yours: '工单' }],
      },
    };
    render(<DomainGuidePage guide={withGuide(withMap)} error={null} loading={false} onRetry={() => {}} />);
    const hint = container!.querySelector('.guide-paradigm .guide-section-hint')!;
    expect(hint.textContent).toContain('不是从本体自动生成的视图');
    expect(hint.textContent).toContain('本体里没有这些类');
    expect(hint.textContent).toContain('以第二列为准');
  });

  it('#538 R 编号导航：点按钮切到 04 问并展开规则清单', () => {
    const withMap: DomainGuide = {
      ...GUIDE,
      profile: {
        ...GUIDE.profile,
        paradigm_map: [{ element: '任务', in_ontology: 'Task', where: 'R1 的依据', yours: '工单' }],
      },
    };
    render(<DomainGuidePage guide={withGuide(withMap)} error={null} loading={false} onRetry={() => {}} />);
    const nav = container!.querySelector('.guide-paradigm-rules')!;
    expect(nav.textContent).toContain('第三列的 R 编号是领域包内部编号');
    const button = buttons('打开 04 问规则清单')[0];
    act(() => button.click());
    const firstRule = container!.querySelector<HTMLDetailsElement>('#guide-trust details.guide-rule-file');
    expect(firstRule).not.toBeNull();
    expect(firstRule!.open).toBe(true);
    expect(firstRule!.querySelector('.guide-rule-body')).not.toBeNull();
  });

  it('#539 05 问可写态：标题、字段表、示例 curl（不落盘）', () => {
    const writable: DomainGuide = {
      ...GUIDE,
      runtime: {
        ...GUIDE.runtime,
        entity_schema: {
          ...GUIDE.runtime.entity_schema!,
          creatable: true,
          example_payload: { name: '示例名称' },
          create_endpoint: 'POST /api/domains/current/entities',
        },
      },
    };
    render(<DomainGuidePage guide={withGuide(writable)} error={null} loading={false} onRetry={() => {}} />);
    const section = container!.querySelector('#guide-integrations')!;
    expect(section.textContent).toContain('用接口新建实体：字段怎么填');
    expect(section.textContent).toContain('当前领域可写');
    const table = section.querySelector('.guide-table')!;
    expect(table.textContent).toContain('name');
    expect(table.textContent).toContain('主键');
    const notes = [...section.querySelectorAll('.guide-code-note')].map((node) => node.textContent ?? '');
    const curlNote = notes.find((text) => text.includes('这条会改图')) ?? '';
    expect(curlNote).toContain('默认不落盘');
    const code = [...section.querySelectorAll('pre')]
      .map((pre) => pre.textContent ?? '')
      .find((text) => text.includes('/api/domains/current/entities')) ?? '';
    expect(code).toContain('/api/domains/current/entities');
    expect(code).not.toContain('persist');
  });

  it('#539 05 问只读态：只说原因与可用写路径，不给字段表与 curl', () => {
    const readonly: DomainGuide = {
      ...GUIDE,
      runtime: {
        ...GUIDE.runtime,
        entity_schema: {
          creatable: false,
          reason: { code: 'no_entity_schema', message: '当前领域未声明实体创建形状', why: '只读领域没有 write 能力。' },
          available: { capabilities: ['classes'], write_paths: [], hints: [] },
        },
      },
    };
    render(<DomainGuidePage guide={withGuide(readonly)} error={null} loading={false} onRetry={() => {}} />);
    const section = container!.querySelector('#guide-integrations')!;
    expect(section.textContent).toContain('用接口新建实体：字段怎么填');
    expect(section.textContent).toContain('当前领域未声明实体创建形状');
    expect(section.textContent).toContain('只读领域没有 write 能力。');
    expect(section.textContent).toContain('当前没有写入口');
    expect(section.querySelector('.guide-table')).toBeNull();
    const notes = [...section.querySelectorAll('.guide-code-note')].map((node) => node.textContent ?? '');
    expect(notes.some((text) => text.includes('这条会改图'))).toBe(false);
  });

  it('预测配对题：先猜 → 再跑 → 对错，猜之前不显示答案（#111）', async () => {
    const fetchMock = vi.fn(async () => ({
      ok: true,
      status: 200,
      statusText: 'OK',
      json: async () => ({ results: [{ o: 'true' }] }),
    }));
    vi.stubGlobal('fetch', fetchMock);

    const withPredict: DomainGuide = {
      ...GUIDE,
      examples: [
        ...GUIDE.examples,
        {
          id: 'P1-01',
          question: '把 t_deploy 的风险从 4 改成 3，还需要双人复核吗？',
          capability: 'property_values',
          params: { subject: 't_deploy', property: 'needs_second_review' },
          answer_hint: '不需要：R6 只在风险 ≥ 4 时触发',
          via: 'R6 双人复核（预测配对）',
          endpoint: 'POST /api/property',
          safe: true,
          reason: null,
          predict: {
            prompt: '改动后还需要双人复核吗？',
            options: ['需要', '不需要'],
            answer: '不需要',
            explain: 'R6 的判据是 SimpleTask 且 risk_level ≥ 4；改成 3 后不再触发。',
          },
        },
      ],
    };
    render(<DomainGuidePage guide={withGuide(withPredict)} error={null} loading={false} onRetry={() => {}} />);

    const card = container!.querySelector('#guide-example-P1-01')!;
    // 猜之前：题干卡片不展示期望答案
    expect(card.textContent).not.toContain('期望答案');
    const open = [...card.querySelectorAll('button')].find((b) => b.textContent === '照着做')!;
    act(() => open.click());

    const run = [...card.querySelectorAll('button')].find((b) => b.textContent === '先猜后验') as HTMLButtonElement;
    expect(run.disabled).toBe(true);
    expect(card.textContent).not.toContain('参考答案');

    const option = card.querySelector('input[value="不需要"]') as HTMLInputElement;
    act(() => option.click());
    expect(run.disabled).toBe(false);

    await act(async () => {
      run.click();
    });

    expect(card.textContent).toContain('✓ 预测正确');
    expect(card.textContent).toContain('参考答案：不需要');
    expect(card.textContent).toContain('R6 的判据');
    expect(card.textContent).toContain('当前模型（改动前）的返回');
    // 只发一次查询，没有任何埋点 / 上报（训练现场已移出本页，#203）
    expect(fetchMock.mock.calls).toHaveLength(1);

    // 结果出来后预测锁定：不能再改选项把「先猜」变成「看完再选」
    const wrong = card.querySelector('input[value="需要"]') as HTMLInputElement;
    expect(wrong.disabled).toBe(true);
    expect(option.disabled).toBe(true);
    expect(card.textContent).toContain('✓ 预测正确');
  });

  it('#137 首屏只留现状卡：文件名 + 数字，摘要全页只渲染一次、三步条已删除', () => {
    render(<DomainGuidePage guide={withGuide(GUIDE)} error={null} loading={false} onRetry={() => {}} />);
    const text = container!.textContent ?? '';

    expect(container!.querySelector('.guide-status-name')?.textContent).toBe('agent_task_ontology.owl');
    expect(container!.querySelector('.guide-status-facts')?.textContent).toContain('个体');
    // profile.summary 只在 01 区出现一次
    expect(text.split(GUIDE.profile.summary).length - 1).toBe(1);
    // 常驻三步条与首屏状态 pill 都已移除
    expect(container!.querySelector('.guide-steps')).toBeNull();
    expect(container!.querySelector('.guide-pill')).toBeNull();
  });

  it('#372 现状卡标出游离个体，展开可见短名与类型', () => {
    const guide = withGuide({
      ...GUIDE,
      runtime: {
        ...GUIDE.runtime,
        isolated_individuals: {
          count: 2,
          individuals: [
            { name: 'respHR', label: '人事责任', types: ['Responsibility'] },
            { name: 'respFinance', label: '财务责任', types: [] },
          ],
        },
      },
    });
    render(<DomainGuidePage guide={guide} error={null} loading={false} onRetry={() => {}} />);

    const block = container!.querySelector('.guide-isolated') as HTMLDetailsElement;
    expect(block).toBeTruthy();
    expect(block.querySelector('summary')?.textContent).toContain('2 个游离个体');
    expect(block.textContent).toContain('不是漏数');
    const items = [...block.querySelectorAll('.guide-isolated-list li')];
    expect(items).toHaveLength(2);
    expect(items[0].textContent).toContain('respHR');
    expect(items[0].textContent).toContain('Responsibility');
    expect(items[1].textContent).toContain('respFinance');
  });

  it('#372 没有游离个体时不渲染该说明', () => {
    render(<DomainGuidePage guide={withGuide(GUIDE)} error={null} loading={false} onRetry={() => {}} />);
    expect(container!.querySelector('.guide-isolated')).toBeNull();
  });

  it('SPARQL 参数按原文显示、不加 JSON 引号，并提供复制按钮', async () => {
    const guide = withGuide({
      ...GUIDE,
      examples: [
        ...GUIDE.examples,
        {
          id: 'T2-SPARQL',
          question: '哪些依赖：登录测试？',
          capability: 'query_sparql',
          params: { sparql: 'SELECT ?s WHERE { ?s a ?t } LIMIT 5' },
          answer_hint: 't_login_dev',
          via: 'query_sparql',
          endpoint: 'POST /api/query',
          safe: true,
          reason: null,
        },
      ],
    });
    render(<DomainGuidePage guide={guide} error={null} loading={false} onRetry={() => {}} />);

    const card = container!.querySelector('#guide-example-T2-SPARQL')!;
    const open = [...card.querySelectorAll('button')]
      .find((button) => button.textContent === '照着做') as HTMLButtonElement;
    act(() => open.click());

    const code = card.querySelector('.guide-param-static') as HTMLElement;
    expect(code.textContent).toBe('SELECT ?s WHERE { ?s a ?t } LIMIT 5');
    expect(code.textContent!.startsWith('"')).toBe(false);
    const copy = [...card.querySelectorAll('button')]
      .find((button) => button.textContent === '复制') as HTMLButtonElement;
    expect(copy).toBeTruthy();
    expect(card.textContent).toContain('本体 › 图谱 → SPARQL 查询');

    // 剪贴板内容必须是原文，粘贴到图谱页即可直接执行
    const writeText = vi.fn(async () => undefined);
    Object.defineProperty(navigator, 'clipboard', {
      value: { writeText }, configurable: true,
    });
    await act(async () => { copy.click(); });
    expect(writeText).toHaveBeenCalledWith('SELECT ?s WHERE { ?s a ?t } LIMIT 5');
  });

  it('#378 业务派生为 0 时直说推不出新业务结论', () => {
    const guide = withGuide({
      ...GUIDE,
      runtime: {
        ...GUIDE.runtime,
        inference: { total: 20, reflexive: 12, meta: 8, business: 0 },
      },
    });
    render(<DomainGuidePage guide={guide} error={null} loading={false} onRetry={() => {}} />);
    const toggle = container!.querySelector('.guide-glossary-toggle input') as HTMLInputElement;
    act(() => toggle.click());

    const cell = [...container!.querySelectorAll('.guide-status-facts > div')]
      .find((node) => node.textContent?.includes('业务派生'))!;
    // 数字是独立指标，不把长句塞进指标区
    expect(cell.querySelector('b')?.textContent).toBe('0');
    const facts = container!.querySelector('.guide-status-facts')!.textContent ?? '';
    expect(facts).not.toContain('推不出新的业务结论');

    // 解释走气泡：点开仍能看到「长期为 0」的说明
    const mark = cell.querySelector('.term-mark') as HTMLElement;
    act(() => mark.click());
    // 一句话默认态先给「是什么」；细说点「完整说明」再展开
    const tip = document.querySelector('.term-tooltip') as HTMLElement;
    const more = [...tip.querySelectorAll('button')].find((b) => b.textContent === '完整说明')!;
    act(() => more.click());
    expect(document.querySelector('.term-tooltip')!.textContent).toContain('长期为 0');
    // 04 区仍给同口径的结论
    expect(container!.textContent).toContain('业务派生 0（推不出新的业务结论）');
  });

  it('#373 现状卡的「业务派生」可见、可点开，展开后有完整说明', () => {
    render(<DomainGuidePage guide={withGuide(GUIDE)} error={null} loading={false} onRetry={() => {}} />);
    const toggle = container!.querySelector('.guide-glossary-toggle input') as HTMLInputElement;
    act(() => toggle.click());

    const mark = [...container!.querySelectorAll('.term-mark')]
      .find((node) => node.textContent === '业务派生') as HTMLElement;
    expect(mark).toBeTruthy();
    const derivedCell = [...container!.querySelectorAll('.guide-status-facts > div')]
      .find((node) => node.textContent?.includes('业务派生'))!;
    expect(derivedCell.querySelector('b')?.textContent).toBe('3');
    // 不再只有原生 title 提示
    expect(container!.querySelector('.guide-status-facts [title="推理明细口径（含自反 / 元层），与图谱概览里「推出来的」物化三元组统计可能相差数十条"]')).toBeNull();

    act(() => mark.click());
    const tooltip = document.querySelector('.term-tooltip')!;
    expect(tooltip.textContent).toContain('推理算出的、文件里原本没写的新业务事实');
    expect(tooltip.textContent).not.toContain('为什么要有它');
    const more = [...tooltip.querySelectorAll('button')]
      .find((button) => button.textContent === '完整说明')!;
    act(() => more.click());
    expect(document.querySelector('.term-tooltip')!.textContent).toContain('为什么要有它');

  });

  it('#137 首次进来点「试一题」会真发一次只读请求，跑过即消失', async () => {
    const fetchMock = vi.fn(async () => ({
      ok: true,
      status: 200,
      statusText: 'OK',
      json: async () => ({ matches: ['dev_agent'] }),
    }));
    vi.stubGlobal('fetch', fetchMock);
    render(<DomainGuidePage guide={withGuide(GUIDE)} error={null} loading={false} onRetry={() => {}} />);

    const banner = container!.querySelector('.guide-first-run')!;
    const start = [...banner.querySelectorAll<HTMLButtonElement>('button')]
      .find((button) => button.textContent === '试一题')!;
    expect(start).toBeTruthy();
    await act(async () => { start.click(); });

    expect(fetchMock.mock.calls).toHaveLength(1);
    expect(container!.textContent).toContain('本次真实返回');
    expect(container!.querySelector('.guide-first-run')).toBeNull();
    expect(window.localStorage.getItem('oa.onboarding.dismissed.v1')).toBe('1');
  });

  it('#137 01 区 scenarios 是可点入口，点击后确有页面变化', () => {
    const scroll = vi.spyOn(Element.prototype, 'scrollIntoView');
    render(<DomainGuidePage guide={withGuide(GUIDE)} error={null} loading={false} onRetry={() => {}} />);

    const scenario = [...container!.querySelectorAll<HTMLButtonElement>('.guide-tag-action')][0];
    act(() => scenario.click());
    expect(scroll).toHaveBeenCalled();
    expect(scenario.className).toContain('guide-tag-action');
  });

  it('#139 不可执行的槽位未展开就给出原因与可点的下一步', () => {
    const scroll = vi.spyOn(Element.prototype, 'scrollIntoView');
    const withSlots: DomainGuide = {
      ...GUIDE,
      profile: {
        ...GUIDE.profile,
        capability_notes: { capability_match: '谁能做这个任务', assign: '分配任务' },
      },
      examples: [GUIDE.examples[1]],
    };
    render(<DomainGuidePage guide={withGuide(withSlots)} error={null} loading={false} onRetry={() => {}} />);

    const slots = [...container!.querySelectorAll('.guide-slot')];
    expect(slots).toHaveLength(2);
    const blocked = slots.find((slot) => slot.textContent?.includes('仅预览请求'))!;
    expect(blocked.textContent).toContain('为什么：');
    expect(blocked.textContent).toContain('怎么才能用：');
    expect(blocked.textContent).toContain('该能力会修改本体');

    const step = [...blocked.querySelectorAll<HTMLButtonElement>('button.guide-step')][0];
    act(() => step.click());
    expect(scroll.mock.contexts).toContain(document.getElementById('guide-integrations'));
  });

  it('#534 04 区只答「凭什么可信」，闸门归位到 03 变更能力组', () => {
    const trustGuide: DomainGuide = {
      ...GUIDE,
      profile: { ...GUIDE.profile, constraints: ['只读：不覆盖原文件'] },
      runtime: { ...GUIDE.runtime, rules: null },
      examples: [],
    };
    render(<DomainGuidePage guide={withGuide(trustGuide)} error={null} loading={false} onRetry={() => {}} />);

    const trust = container!.querySelector('#guide-trust')!;
    expect(trust.textContent).toContain('凭什么可信');
    // #534：内容里没有拦截动作，标题与卡内不再承诺「什么会被拦」
    expect(trust.textContent).not.toContain('什么会被拦');
    expect(trust.textContent).not.toContain('真实闸门在能力层');
    expect(trust.textContent).toContain('当前领域没有加载规则层');
    expect(trust.textContent).not.toContain('约束摘要');
    expect(trust.textContent).not.toContain('该包没有规则执行报告');
    // 闸门归位到 03 变更能力组末尾
    expect(container!.querySelector('#guide-capabilities')!.textContent).toContain('写入不可撤销');
    // 作者声明的口径归到 06 问排障
    expect(container!.querySelector('#guide-runtime')!.textContent).toContain('只读：不覆盖原文件');
  });

  it('#534 04 右卡只留规则成败与新增结论，规则文件用业务 label 展开', () => {
    render(<DomainGuidePage guide={withGuide(GUIDE)} error={null} loading={false} onRetry={() => {}} />);

    const trust = container!.querySelector('#guide-trust')!;
    expect(trust.textContent).toContain('推理层状态');
    expect(trust.textContent).toContain('本次新增结论');
    expect(trust.textContent).toContain('7 条');
    // 耗时默认收起在「激活耗时（排查用）」里
    const cost = trust.querySelector<HTMLDetailsElement>('details.guide-rule-cost')!;
    expect(cost).toBeTruthy();
    expect(cost.open).toBe(false);
    expect(cost.textContent).toContain('激活耗时（排查用）');

    // 规则文件标题用 label，文件名退到展开区
    const item = trust.querySelector<HTMLDetailsElement>('details.guide-rule-file')!;
    expect(item.querySelector('summary')!.textContent).toContain('能力全覆盖');
    expect(item.querySelector('summary')!.textContent).not.toContain('R1_capability_coverage.ttl');
    act(() => {
      item.open = true;
      item.dispatchEvent(new Event('toggle', { bubbles: true }));
    });
    expect(item.textContent).toContain('为每个任务推导可执行它的智能体。');
    expect(item.textContent).toContain('本次激活实际派生');
    expect(item.textContent).toContain('can_execute');
    expect(item.textContent).toContain('SELECT ?s ?o');
  });

  it('#534 规则样例「填入查询框」把 sample_query 交给父级，不自动执行', () => {
    const onFillSparql = vi.fn();
    render(
      <DomainGuidePage
        guide={withGuide(GUIDE)}
        error={null}
        loading={false}
        onRetry={() => {}}
        onFillSparql={onFillSparql}
      />,
    );
    const trust = container!.querySelector('#guide-trust')!;
    const item = trust.querySelector<HTMLDetailsElement>('details.guide-rule-file')!;
    act(() => {
      item.open = true;
      item.dispatchEvent(new Event('toggle', { bubbles: true }));
    });
    const fill = [...item.querySelectorAll<HTMLButtonElement>('button')]
      .find((node) => node.textContent === '填入查询框')!;
    act(() => fill.click());
    expect(onFillSparql).toHaveBeenCalledTimes(1);
    expect(onFillSparql.mock.calls[0][0]).toContain('SELECT ?s ?o');
  });

  it('#534 规则预览调用只读端点，结果与激活派生并列并标注不改动本体', async () => {
    const fetchMock = vi.fn(async (_input: RequestInfo | URL, _init?: RequestInit) => ({
      ok: true,
      status: 200,
      statusText: 'OK',
      json: async () => ({
        preview: true,
        ok: true,
        total_derived: 2,
        exceeded_iterations: false,
        elapsed_ms: 1,
        materialize_ms: 2,
        note: null,
        files: [{
          file: 'R1_capability_coverage.ttl',
          label: '能力全覆盖',
          comment: '',
          rule_count: 1,
          derived: 2,
          derived_triples: [{ s: 'dev_agent', p: 'can_execute', o: 't_double_dev' }],
          derived_truncated: false,
          sample_query: null,
          error: null,
        }],
      }),
    }));
    vi.stubGlobal('fetch', fetchMock);
    render(<DomainGuidePage guide={withGuide(GUIDE)} error={null} loading={false} onRetry={() => {}} />);

    const item = container!.querySelector<HTMLDetailsElement>('#guide-trust details.guide-rule-file')!;
    act(() => {
      item.open = true;
      item.dispatchEvent(new Event('toggle', { bubbles: true }));
    });
    const preview = [...item.querySelectorAll<HTMLButtonElement>('button')]
      .find((node) => node.textContent === '预览这条规则')!;
    await act(async () => { preview.click(); });

    const urls = fetchMock.mock.calls.map((call) => callUrl(call));
    expect(urls).toContain('/api/domains/current/rules/preview');
    const body = JSON.parse(String((fetchMock.mock.calls[0][1] as RequestInit | undefined)?.body));
    expect(body).toEqual({ file: 'R1_capability_coverage.ttl' });
    expect(item.textContent).toContain('预览派生（不改动本体）');
    expect(item.textContent).toContain('t_double_dev');
  });

  it('#534 报错规则显示错误原文，不显示样例与预览按钮', () => {
    const badGuide: DomainGuide = {
      ...GUIDE,
      runtime: {
        ...GUIDE.runtime,
        rules: {
          ...GUIDE.runtime.rules!,
          ok: false,
          files: [{
            file: 'R0_bad_syntax.ttl', label: '坏规则', comment: '',
            rule_count: 0, derived: null, error: 'Turtle 解析失败',
          }],
        },
      },
    };
    render(<DomainGuidePage guide={withGuide(badGuide)} error={null} loading={false} onRetry={() => {}} />);
    const item = container!.querySelector<HTMLDetailsElement>('#guide-trust details.guide-rule-file')!;
    act(() => {
      item.open = true;
      item.dispatchEvent(new Event('toggle', { bubbles: true }));
    });
    expect(item.textContent).toContain('Turtle 解析失败');
    expect(item.textContent).not.toContain('预览这条规则');
    expect(item.querySelector('.guide-rule-triples')).toBeNull();
  });

  it('#536 06 区拆「包作者口径」与「系统实测」，声明原文逐字不变', () => {
    const constraints = [
      '构件齐备闸门 G1–G4：建模范式、一致性、能力冒烟与 SHACL 形状',
      '访问策略只允许 4 类主体 / 5 个谓词，越界请求会被拦下',
      'R4：合规任务分配给未持有效认证的智能体会产生合规冲突',
      'R5 / R6：高风险任务在无人能担责或满足条件时派生人工介入 / 双人复核标记；R6a 给出复核候选（持有效认证且非执行者）',
    ];
    const guide: DomainGuide = {
      ...GUIDE,
      profile: { ...GUIDE.profile, constraints },
    };
    render(<DomainGuidePage guide={withGuide(guide)} error={null} loading={false} onRetry={() => {}} />);

    const runtime = container!.querySelector('#guide-runtime')!;
    expect(runtime.textContent).toContain('包作者口径');
    expect(runtime.textContent).toContain('系统实测');
    const author = runtimeGroup('包作者口径');
    for (const line of constraints) expect(author.textContent).toContain(line);
    // 「越界请求会被拦下」只在包作者声明里出现一次，不混进系统实测
    expect((runtime.textContent ?? '').split('越界请求会被拦下')).toHaveLength(2);
    expect(runtimeGroup('系统实测').textContent).not.toContain('越界请求会被拦下');
  });

  it('#536 系统实测显示闸门开关与实际白名单通道', () => {
    const guide: DomainGuide = {
      ...GUIDE,
      runtime: {
        ...GUIDE.runtime,
        gates: {
          verified: [
            { id: 'G2', name: '一致性', enabled: true },
          ],
          skipped: [
            { id: 'G3', name: '物化冒烟', reason: '冒烟断言集为空' },
            { id: 'G4', name: 'SHACL 形状', reason: 'SHACL 形状文件不存在' },
          ],
          closed: [
            { id: 'G1', name: 'DL 格式', reason: '已在 pipeline/gates.json 关闭' },
          ],
        },
      },
    };
    render(<DomainGuidePage guide={withGuide(guide)} error={null} loading={false} onRetry={() => {}} />);

    const measured = runtimeGroup('系统实测');
    expect(measured.textContent).toContain('构件齐备闸门');
    expect(measured.textContent).toContain('G1 DL 格式 · 已关闭');
    expect(measured.textContent).toContain('G2 一致性 · 已启用');
    expect(measured.textContent).toContain('G3 物化冒烟 · 跳过（未验）');
    expect(measured.textContent).toContain('G4 SHACL 形状 · 跳过（未验）');
    expect(measured.textContent).not.toContain('第二期接入');
    expect(measured.textContent).toContain('类 4 个');
    expect(measured.textContent).toContain('ComplianceRequirement');
    expect(measured.textContent).toContain('仅 MCP 语义白名单工具生效');
    expect(measured.textContent).toContain('REST /api/query');
    expect(measured.textContent).toContain('界面 SPARQL 面板不受约束');
  });

  it('#536 无策略文件的包显示「本包未配置」，不显示空名单', () => {
    const guide: DomainGuide = {
      ...GUIDE,
      runtime: {
        ...GUIDE.runtime,
        policy: {
          available: false,
          classes: [],
          predicates: [],
          channels: ['MCP 语义白名单工具'],
          not_applied: ['REST /api/query', '界面 SPARQL 面板'],
        },
      },
    };
    render(<DomainGuidePage guide={withGuide(guide)} error={null} loading={false} onRetry={() => {}} />);

    const measured = runtimeGroup('系统实测');
    expect(measured.textContent).toContain('本包未配置');
    expect(measured.textContent).not.toContain('类 0 个');
    expect(measured.textContent).not.toContain('谓词 0 个');
  });

  it('#536 R 编号跳到 04 规则项并展开，R4 标「代码校验」', () => {
    const constraints = [
      'R4：合规任务分配给未持有效认证的智能体会产生合规冲突',
      'R5 / R6：高风险任务在无人能担责或满足条件时派生人工介入 / 双人复核标记；R6a 给出复核候选（持有效认证且非执行者）',
    ];
    const guide: DomainGuide = {
      ...GUIDE,
      profile: { ...GUIDE.profile, constraints },
      runtime: {
        ...GUIDE.runtime,
        rules: {
          ...GUIDE.runtime.rules!,
          total_derived: 2,
          files: [{
            file: 'R5_high_risk_manual.ttl',
            label: '高风险人工介入',
            comment: '无人可担责时派生人工介入标记。',
            rule_count: 1,
            derived: 2,
            derived_triples: [],
            derived_truncated: false,
            sample_query: null,
            error: null,
          }],
        },
      },
    };
    const scroll = vi.spyOn(Element.prototype, 'scrollIntoView');
    render(<DomainGuidePage guide={withGuide(guide)} error={null} loading={false} onRetry={() => {}} />);

    const measured = runtimeGroup('系统实测');
    expect(measured.textContent).toContain('1 个规则文件，本次派生 2 条');
    const r4 = [...measured.querySelectorAll('.guide-rule-ref-code')]
      .find((node) => node.textContent?.includes('R4'))!;
    expect(r4.textContent).toContain('代码校验');

    const r5 = [...measured.querySelectorAll<HTMLButtonElement>('button')]
      .find((node) => node.textContent === 'R5')!;
    act(() => r5.click());

    const detail = container!.querySelector<HTMLDetailsElement>(
      '#guide-rule-R5_high_risk_manual-ttl',
    )!;
    expect(detail.open).toBe(true);
    expect(detail.textContent).toContain('高风险人工介入');
    expect(detail.textContent).toContain('无人可担责时派生人工介入标记。');
    expect(scroll).toHaveBeenCalled();
  });

  it('#536 无规则文件时「规则与边界」计数为 0，空口径不报错', () => {
    const guide: DomainGuide = {
      ...GUIDE,
      profile: { ...GUIDE.profile, constraints: [] },
      runtime: { ...GUIDE.runtime, rules: null },
    };
    render(<DomainGuidePage guide={withGuide(guide)} error={null} loading={false} onRetry={() => {}} />);

    const author = runtimeGroup('包作者口径');
    expect(author.textContent).toContain('本包没有额外声明口径');
    const measured = runtimeGroup('系统实测');
    expect(measured.textContent).toContain('0 个规则文件，本次派生 0 条');
    // 末句移入系统实测组，不在组外
    expect(measured.textContent).toContain('切换领域 / 重载领域不落盘');
    expect(container!.querySelector('#guide-runtime > .guide-muted')).toBeNull();
  });

  it('#138 术语提示默认关闭，开启后渲染标记并记住选择', () => {
    render(<DomainGuidePage guide={withGuide(GUIDE)} error={null} loading={false} onRetry={() => {}} />);
    expect(container!.querySelectorAll('.term-mark')).toHaveLength(0);

    const toggle = container!.querySelector('.guide-glossary-toggle input') as HTMLInputElement;
    expect(toggle.checked).toBe(false);
    act(() => toggle.click());
    expect(container!.querySelectorAll('.term-mark').length).toBeGreaterThan(0);
    expect(window.localStorage.getItem('oa.glossary.off.v1')).toBe('0');
    act(() => toggle.click());
    expect(container!.querySelectorAll('.term-mark')).toHaveLength(0);
    expect(window.localStorage.getItem('oa.glossary.off.v1')).toBe('1');
  });

  it('#640 P1-3 领域相同但 epoch 旧时提示重载工具，且「正在看」只出现一次', () => {
    render(
      <DomainGuidePage
        guide={withGuide(GUIDE)}
        error={null}
        loading={false}
        onRetry={() => {}}
        mcpSync={{
          running: true, synced: false, api_domain: 'agent_task',
          mcp_domain: 'agent_task', api_epoch: 'e2', mcp_epoch: 'e1',
          tools: 15, domain_tools: 0,
        }}
      />,
    );
    const text = container!.textContent ?? '';
    expect(text).toContain('领域相同，MCP 仍是旧版本，点此重载工具');
    expect(text).not.toContain('与页面不一致');
    const progress = [...container!.querySelectorAll('.guide-status-pos')];
    expect(progress).toHaveLength(1);
    expect(progress[0].textContent).toMatch(/正在看 \d{2} \/ \d{2}/);
  });

  it('读不到说明时明确失败并可重试，不拿缓存当现状', () => {
    const onRetry = vi.fn();
    render(<DomainGuidePage guide={null} error="无法读取当前领域信息：500" loading={false} onRetry={onRetry} />);

    const text = container!.textContent ?? '';
    expect(text).toContain('无法读取当前领域信息');
    expect(text).toContain('500');

    const retry = buttons('重试')[0];
    act(() => retry.click());
    expect(onRetry).toHaveBeenCalledTimes(1);
  });

  it('题目分组退为槽位内次级信息：group 标签随题显示，不再单独决定区块（#114/#139）', () => {
    const grouped: DomainGuide = {
      ...GUIDE,
      examples: [
        { ...GUIDE.examples[0] },
        { ...GUIDE.examples[0], id: 'T2-15', question: '「新功能上线」怎么排？', group: '看一次编排' },
        { ...GUIDE.examples[0], id: 'P1-01', question: '改一处风险会怎样？', group: '预测一次变化' },
      ],
    };
    render(<DomainGuidePage guide={withGuide(grouped)} error={null} loading={false} onRetry={() => {}} />);

    // 题目都挂在能力槽位下；分组只作为题卡上的标签
    const slotWithExamples = [...container!.querySelectorAll('.guide-slot')]
      .find((slot) => slot.querySelectorAll('.guide-example').length > 0)!;
    expect(slotWithExamples.querySelectorAll('.guide-example')).toHaveLength(3);
    const tags = [...slotWithExamples.querySelectorAll('.guide-example-group-tag')].map((el) => el.textContent);
    expect(tags).toContain('看一次编排');
    expect(tags).toContain('预测一次变化');
    expect(container!.querySelector('.guide-group-title')).toBeNull();
  });

  it('推演题：请求走 /simulate，并排给出改动前后（#115）', async () => {
    const simulation = {
      capability: 'property_values',
      params: { subject: 't_deploy', property: 'needs_second_review' },
      edits: [{
        op: 'set', subject: 't_deploy', predicate: 'has_risk_level', value: 3, kind: 'literal',
      }],
      baseline: { subject: 't_deploy', property: 'needs_second_review', values: ['true'] },
      simulated: { subject: 't_deploy', property: 'needs_second_review', values: [] },
      readonly: true,
    };
    const fetchMock = vi.fn(async () => ({
      ok: true,
      status: 200,
      statusText: 'OK',
      json: async () => simulation,
    }));
    vi.stubGlobal('fetch', fetchMock);

    const withSimulate: DomainGuide = {
      ...GUIDE,
      examples: [{
        ...GUIDE.examples[0],
        id: 'P1-01',
        question: '把风险 4 改成 3，还需要双人复核吗？',
        capability: 'property_values',
        params: { subject: 't_deploy', property: 'needs_second_review' },
        via: 'R6 双人复核（预测配对）',
        endpoint: 'POST /api/property',
        predict: {
          prompt: '改动后还需要双人复核吗？',
          options: ['需要', '不需要'],
          answer: '不需要',
          explain: '改成 3 后 R6 不再触发。',
        },
        simulate: {
          edits: [{
            op: 'set', subject: 't_deploy', predicate: 'has_risk_level', value: 3, kind: 'literal',
          }],
        },
      }],
    };
    render(<DomainGuidePage guide={withGuide(withSimulate)} error={null} loading={false} onRetry={() => {}} />);

    const card = container!.querySelector('#guide-example-P1-01')!;
    act(() => ([...card.querySelectorAll('button')].find((b) => b.textContent === '照着做') as HTMLButtonElement).click());

    // 请求预览指向推演入口，并带上 edits
    expect(card.textContent).toContain('/api/domains/current/simulate');
    expect(card.textContent).toContain('has_risk_level');

    const run = [...card.querySelectorAll('button')].find((b) => b.textContent === '先猜后验') as HTMLButtonElement;
    const option = card.querySelector('input[value="不需要"]') as HTMLInputElement;
    act(() => option.click());
    await act(async () => {
      run.click();
    });

    const [url, init] = fetchMock.mock.calls.find((call) => callUrl(call).includes('/simulate')) as unknown as [string, RequestInit];
    expect(url).toBe('/api/domains/current/simulate');
    const body = JSON.parse(String(init.body));
    expect(body.capability).toBe('property_values');
    expect(body.edits[0]).toMatchObject({ predicate: 'has_risk_level', value: 3 });

    expect(card.textContent).toContain('✓ 预测正确');
    expect(card.textContent).toContain('改动前（当前模型）');
    expect(card.textContent).toContain('改动后（只读推演，不写入系统）');
    expect(card.textContent).toContain('true');
    // 只发一次推演请求，无额外写操作
    expect(fetchMock.mock.calls.filter((call) => callUrl(call).includes('/simulate'))).toHaveLength(1);
  });

  it('02 只展开有示例的槽位，无题无通道的收成一条（评审 P1）', () => {
    const guide: DomainGuide = {
      ...GUIDE,
      capability_slots: [
        { capability: 'capability_match', origin: 'domain', note: '能做', state: 'runnable', reason: null, next_steps: [], examples: [GUIDE.examples[0]] },
        { capability: 'classify', origin: 'domain', note: '分类', state: 'not_wired', reason: '没有注册处理器', next_steps: [{ action: 'open_declaration', label: '看声明清单（第 03 问）' }], examples: [] },
        { capability: 'consistency', origin: 'domain', note: '一致性', state: 'not_wired', reason: '没有注册处理器', next_steps: [{ action: 'open_declaration', label: '看声明清单（第 03 问）' }], examples: [] },
      ],
    };
    render(<DomainGuidePage guide={guide} error={null} loading={false} onRetry={() => {}} />);

    expect(container!.querySelectorAll('.guide-slot-list .guide-slot')).toHaveLength(1);
    const collapsed = container!.querySelector('.guide-slot-collapsed')!;
    expect(collapsed.textContent).toContain('另有 2 项');
    expect(collapsed.textContent).toContain('classify');
    expect(collapsed.textContent).toContain('consistency');
    expect(collapsed.textContent).not.toContain('本槽位当前没有可出题的内容');
  });

  it('04 对账常驻，并解释声明 + 推出与去重后的差额（评审 P1）', () => {
    const guide: DomainGuide = {
      ...GUIDE,
      runtime: {
        ...GUIDE.runtime,
        counts: { triples: 90, asserted: 80, inferred: 20, classes: 12, individuals: 23 },
      },
    };
    render(<DomainGuidePage guide={withGuide(guide)} error={null} loading={false} onRetry={() => {}} />);

    const trust = container!.querySelector('#guide-trust')!;
    expect(trust.textContent).toContain('对账：领域声明');
    expect(trust.textContent).toContain('BNode 重标识未入闭包 10 条');
    expect(trust.textContent).toContain('入图断言 70 + 推理 20 = 90');
    expect(trust.textContent).toContain('源文件声明断言 80 条');
  });

  it('04 对账的「说明缺失 / 说明多余」方向正确（评审 P1）', () => {
    const guide: DomainGuide = {
      ...GUIDE,
      reconcile: {
        notes_without_capability: [{ capability: 'diagnose', note: '这个包没有实现 diagnose' }],
        capabilities_without_note: ['graph_export', 'explain'],
        unavailable_examples: [],
      },
    };
    render(<DomainGuidePage guide={withGuide(guide)} error={null} loading={false} onRetry={() => {}} />);
    const trust = container!.querySelector('#guide-trust')!.textContent ?? '';
    expect(trust).toContain('说明缺失 2');
    expect(trust).toContain('说明多余 1');
  });

  it('04「查一条推断依据」带个体跳图谱（评审 P1）', () => {
    const onOpenProof = vi.fn();
    render(
      <DomainGuidePage
        guide={withGuide(GUIDE)}
        error={null}
        loading={false}
        onRetry={() => {}}
        onOpenProof={onOpenProof}
      />,
    );
    const button = buttons('查一条推断依据')[0];
    act(() => button.click());
    expect(onOpenProof).toHaveBeenCalledWith(GUIDE.runtime.individuals[0]);
  });

  it('02 系统自带能力收进 details，不默认铺开（评审 P2）', () => {
    const base = withGuide(GUIDE);
    const guide: DomainGuide = {
      ...base,
      capability_slots: [
        ...(base.capability_slots ?? []),
        { capability: 'query_sparql', origin: 'framework', note: null, state: 'runnable', reason: null, next_steps: [], examples: [] },
      ],
    };
    render(<DomainGuidePage guide={guide} error={null} loading={false} onRetry={() => {}} />);
    const details = container!.querySelector('.guide-framework-slots')!;
    expect(details).not.toBeNull();
    expect(details.hasAttribute('open')).toBe(false);
    expect(details.querySelectorAll('.guide-slot').length).toBeGreaterThan(0);
    expect(container!.querySelector('.code-copy')?.getAttribute('aria-label')).toContain('复制');
    expect(container!.querySelector('.sr-only[role="status"]')).not.toBeNull();
  });

  it('首屏提供「试一题」入口，不用先滚到 02（评审 P2）', () => {
    render(<DomainGuidePage guide={withGuide(GUIDE)} error={null} loading={false} onRetry={() => {}} />);
    expect(container!.querySelectorAll('.guide-health-try')).toHaveLength(1);
    expect(container!.querySelector('#guide-integrations .guide-table-wrap table')).not.toBeNull();
  });

  it('05 区 MCP 工具清单带出 materials 三工具与建议工具（#622）', () => {
    render(<DomainGuidePage guide={withGuide(GUIDE)} error={null} loading={false} onRetry={() => {}} />);
    const tools = container!.querySelector('.guide-mcp-tools')!;
    expect(tools).toBeTruthy();
    const text = tools.textContent ?? '';
    expect(text).toContain('materials_list');
    expect(text).toContain('materials_read');
    expect(text).toContain('materials_search');
    expect(text).toContain('ontology_advice_context');
    expect(text).toContain('ontology_advice_submit');
    expect(text).toContain('advice_round_open');
    expect(text).toContain('共 8 个');
    expect(text).toContain('上传、删除与重转只在人工工作台或 CLI 操作');
  });
});
