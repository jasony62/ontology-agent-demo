import { act } from 'react';
import { createRoot } from 'react-dom/client';
import type { Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { CqCoverageResponse, DomainGuide, OntologySaveAuditEntry } from '../api/client';
import OntologyQualityView from './OntologyQualityView';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
Element.prototype.scrollIntoView = () => {};

const GUIDE: DomainGuide = {
  domain: 'agent_task',
  display_name: '智能体任务领域',
  mode: 'domain',
  loaded_at: '2026-12-16T00:00:00+00:00',
  guide_version: '1',
  contract_ok: true,
  profile: {
    display_name: '智能体任务领域',
    summary: '测试用领域',
    scenarios: [],
    covers: [],
    not_covers: [],
    capability_notes: {},
    constraints: ['R1 能力覆盖约束'],
    examples: [],
    integrations: [],
  },
  runtime: {
    query_kinds: [],
    apply_kinds: [],
    declared_capabilities: [],
    other_capabilities: [],
    entity_schema: null,
    ontology: 'agent_task_ontology.owl',
    ontology_display: 'agent_task_ontology.owl',
    mcp: {
      transport: 'streamable-http',
      url: 'http://127.0.0.1:9000/mcp/ontology',
      cq_url: 'http://127.0.0.1:9000/mcp/cq',
      domain: 'agent_task',
      port: 9000,
      start_command: '',
      stdio_command: '',
    },
    counts: { triples: 100, asserted: 80, inferred: 20, classes: 5, individuals: 9 },
    isolated_individuals: {
      count: 1,
      individuals: [{ name: 'ind_orphan', label: '孤点', types: ['Agent'] }],
    },
    rules: {
      ok: true,
      total_derived: 7,
      exceeded_iterations: false,
      elapsed_ms: 12,
      materialize_ms: 30,
      files: [{
        file: 'R1_capability_coverage.ttl',
        label: '能力覆盖',
        comment: '推导可执行智能体',
        rule_count: 1,
        derived: 7,
        derived_triples: [{ s: 'dev_agent', p: 'can_execute', o: 't_login' }],
        derived_truncated: false,
        sample_query: 'SELECT ?s ?o WHERE { ?s ?p ?o } LIMIT 5',
        error: null,
      }],
      note: null,
    },
    gates: {
      verified: [{ id: 'G1', name: 'DL 格式', enabled: true }],
      skipped: [{ id: 'G3', name: '物化冒烟', reason: '导入态跳过' }],
      closed: [{ id: 'G4', name: 'SHACL 形状', reason: 'pipeline 关闭' }],
    },
    policy: {
      available: false,
      classes: [],
      predicates: [],
      channels: [],
      not_applied: [],
      error: '未配置语义白名单策略。',
    },
    graph_groups: [],
    individuals: ['ind_orphan'],
  },
  reconcile: {
    notes_without_capability: [],
    capabilities_without_note: [],
    unavailable_examples: [],
  },
  examples: [],
};

const AUDIT: OntologySaveAuditEntry = {
  ts: '2026-12-16T07:00:00+00:00',
  action: 'save',
  domain: 'agent_task',
  ontology_id: 'ws-1',
  path: 'agent_task_ontology.owl',
  mode: 'overwrite',
  actor_type: 'human',
  actor: 'yang',
  actor_self_reported: false,
  reason: '',
  proposal_id: '',
  outcome: 'ok',
  before_hash: '',
  after_hash: '',
  before_summary: {},
  after_summary: {},
  detail: '保存成功',
};

const COVERAGE: CqCoverageResponse = {
  ontology_id: 'ws-1',
  summary: {
    cases: 4,
    elements: 2,
    mentioned: 1,
    uncovered: 1,
    mention_coverage: 0.5,
    cases_without_anchor: 1,
    locate_errors: 0,
    unmatched_anchors: 1,
  },
  elements: [
    { name: 'Agent', label: '智能体', kind: 'class', mentioned: true, case_ids: ['Q1'] },
    { name: 'Certification', label: '资质认证', kind: 'class', mentioned: false, case_ids: [] },
  ],
  uncovered: [
    { name: 'Certification', label: '资质认证', kind: 'class', mentioned: false, case_ids: [] },
  ],
  unmatched_anchors: [{ term: '登录模块开发', source: 'label' }],
};

interface StubOptions {
  consistencyUnsupported?: boolean;
  clean?: boolean;
  noRules?: boolean;
  manyUncovered?: boolean;
  failConsistency?: boolean;
  failCoverage?: boolean;
  failBulk?: boolean;
}

function jsonRes(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: status >= 200 && status < 300 ? 'OK' : 'Bad Request',
    json: async () => body,
  } as unknown as Response;
}

function stubQualityCalls(options: StubOptions = {}) {
  const calls: Array<{ url: string; method: string }> = [];
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const method = String(init?.method || 'GET').toUpperCase();
    calls.push({ url, method });
    const parsed = new URL(url, 'http://localhost');
    const path = parsed.pathname;
    if (path === '/api/domains/current/consistency') {
      if (options.failConsistency) {
        return jsonRes({ detail: '一致性接口暂时不可用' }, 500);
      }
      if (options.consistencyUnsupported) {
        return jsonRes({ detail: { code: 'NOT_SUPPORTED', message: '当前领域未提供一致性检查' } }, 400);
      }
      if (options.noRules) {
        return jsonRes({ consistent: true, assignment_count: 0, conflicts: [], notes: [] });
      }
      if (options.clean) {
        return jsonRes({ consistent: true, assignment_count: 3, conflicts: [], notes: [] });
      }
      return jsonRes({
        consistent: false,
        assignment_count: 3,
        conflicts: [{ task: 't_login_dev', summary: '双派给两人' }],
        notes: ['备注一'],
      });
    }
    if (path === '/api/ontology/audit') {
      return jsonRes({ ontology_id: 'ws-1', entries: [AUDIT] });
    }
    if (path === '/api/domains/current/cq/coverage') {
      if (options.failCoverage) {
        return jsonRes({ detail: '覆盖度接口暂时不可用' }, 500);
      }
      if (options.manyUncovered) {
        const missing = Array.from({ length: 7 }, (_, index) => ({
          name: `Uncovered${index + 1}`,
          label: `未覆盖类${index + 1}`,
          kind: 'class',
          mentioned: false,
          case_ids: [],
        }));
        return jsonRes({
          ...COVERAGE,
          summary: {
            ...COVERAGE.summary,
            elements: 8,
            mentioned: 1,
            uncovered: missing.length,
            mention_coverage: 1 / 8,
          },
          elements: [COVERAGE.elements[0], ...missing],
          uncovered: missing,
        });
      }
      if (options.clean) {
        return jsonRes({
          ...COVERAGE,
          summary: {
            ...COVERAGE.summary,
            mentioned: 2, uncovered: 0, mention_coverage: 1,
            cases_without_anchor: 0, unmatched_anchors: 0,
          },
          elements: COVERAGE.elements.map((item) => ({ ...item, mentioned: true, case_ids: ['Q1'] })),
          uncovered: [],
          unmatched_anchors: [],
        });
      }
      return jsonRes(COVERAGE);
    }
    if (path === '/api/domains/current/cq/cases/request') {
      if (options.failBulk) {
        return jsonRes({ detail: '批量生成接口暂时不可用' }, 500);
      }
      return jsonRes({ ok: true, action: { id: 'act-1' } });
    }
    throw new Error(`unexpected fetch ${method} ${url}`);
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

function renderQuality(
  guide: DomainGuide | null = GUIDE,
  options: { guideError?: string | null; onRetryGuide?: () => void } = {},
) {
  act(() => {
    root!.render(
      <OntologyQualityView
        guide={guide}
        guideLoading={false}
        guideError={options.guideError ?? null}
        onRetryGuide={options.onRetryGuide ?? (() => {})}
        domainName="智能体任务领域"
      />,
    );
  });
}

async function exportMarkdownText(): Promise<string> {
  const blobs: Blob[] = [];
  const originalCreate = URL.createObjectURL;
  const originalRevoke = URL.revokeObjectURL;
  URL.createObjectURL = vi.fn((blob: Blob) => {
    blobs.push(blob);
    return `blob:quality-${blobs.length}`;
  }) as typeof URL.createObjectURL;
  URL.revokeObjectURL = vi.fn() as typeof URL.revokeObjectURL;
  const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
  try {
    await act(async () => {
      container!.querySelector<HTMLButtonElement>('.quality-export .overflow-toggle')!.click();
    });
    const md = [...container!.querySelectorAll<HTMLButtonElement>('button')]
      .find((button) => button.textContent === '导出 Markdown')!;
    await act(async () => { md.click(); });
    return await blobs[0].text();
  } finally {
    click.mockRestore();
    URL.createObjectURL = originalCreate;
    URL.revokeObjectURL = originalRevoke;
  }
}

function cleanGuide(): DomainGuide {
  return {
    ...GUIDE,
    runtime: { ...GUIDE.runtime, isolated_individuals: { count: 0, individuals: [] } },
  };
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
  vi.restoreAllMocks();
});

describe('本体 › 质量（#637 第一期接线）', () => {
  it('四闸按已接入 / 已跳过 / 已关闭如实呈现，不出现未支持的「通过」文案', async () => {
    stubQualityCalls();
    renderQuality();
    await flush();

    const cards = [...container!.querySelectorAll<HTMLElement>('.quality-gate-card')];
    expect(cards.map((card) => card.dataset.status)).toEqual(['verified', 'skipped', 'closed']);
    expect(cards.map((card) => card.querySelector('header')?.textContent)).toEqual([
      'G1已接入', 'G3已跳过', 'G4已关闭',
    ]);
    expect(cards[1].textContent).toContain('导入态跳过');
    expect(cards[2].textContent).toContain('pipeline 关闭');
    expect(container!.textContent).not.toContain('通过');
    // #654 B-2：路线图口径不外泄
    expect(container!.querySelector('.quality-section')?.textContent).not.toContain('第 1 期');
  });

  it('一致性走 POST、审计带 limit=20、覆盖度与问题清单可定位到图谱 / CQ', async () => {
    const calls = stubQualityCalls();
    renderQuality();
    await flush();

    const consistencyCall = calls.find((call) => call.url.endsWith('/api/domains/current/consistency'));
    expect(consistencyCall?.method).toBe('POST');
    const auditCall = calls.find((call) => call.url.includes('/api/ontology/audit'));
    expect(auditCall).toBeTruthy();
    expect(new URL(auditCall!.url, 'http://localhost').searchParams.get('limit')).toBe('20');

    const cards = [...container!.querySelectorAll<HTMLElement>('.quality-card')];
    const consistency = cards.find((card) => card.getAttribute('aria-label') === '一致性检查')!;
    expect(consistency.textContent).toContain('1 条冲突');
    expect(consistency.textContent).toContain('检查 3 条分配');
    expect(consistency.textContent).not.toContain('条规则');
    expect(consistency.textContent).toContain('独立检查，不等于 G2 闸门');
    expect(consistency.textContent).toContain('双派给两人');
    expect(consistency.textContent).toContain('备注一');

    const audit = cards.find((card) => card.getAttribute('aria-label') === '最近审计')!;
    expect(audit.textContent).toContain('agent_task_ontology.owl');
    expect(audit.textContent).toContain('yang');

    const coverage = cards.find((card) => card.getAttribute('aria-label') === 'CQ 覆盖')!;
    expect(coverage.textContent).toContain('已提及 1 / 2 个本体要素');
    expect(coverage.textContent).toContain('未覆盖 1');

    const isolated = cards.find((card) => card.getAttribute('aria-label') === '孤立个体')!;
    expect(isolated.querySelector('a')?.getAttribute('href')).toBe('#/ontology/graph?focus=ind_orphan');

    // #641 P1-9：问题清单按「未覆盖 / 闸门失败 / 孤立个体 / 未锚定」分组
    const groups = [...container!.querySelectorAll('.quality-issue-group')];
    expect(groups.map((group) => group.querySelector('h4')?.textContent
      ?.replace(/^[▾▸]\s*/, '').replace(/\s.*$/, '').trim()))
      .toEqual(['未覆盖', '闸门失败', '孤立个体', '未锚定']);
    // #650 P1-1：组头按全量汇总，当前只显示并集前 5 条
    expect(groups[0].querySelector('h4')?.textContent).toContain('未覆盖 1 · 当前显示 1');
    const issueRows = [...container!.querySelectorAll('.quality-issue-row')];
    // #647 P1-2：未覆盖行没有单独类型标签，压成一行「类名 · id · 无 CQ 提及」
    expect(issueRows[0].querySelector('.quality-issue-type')).toBeNull();
    expect(issueRows[0].querySelector('.quality-issue-subject')?.textContent)
      .toBe('资质认证 · Certification · 无 CQ 提及');
    expect(issueRows.slice(1).map((row) => row.querySelector('.quality-issue-type')?.textContent)).toEqual([
      '一致性冲突', '孤立个体', 'CQ 锚点未对上',
    ]);
    expect(issueRows[0].querySelector('a')?.getAttribute('href')).toBe('#/cq');
    expect(issueRows[1].querySelector('a')?.getAttribute('href')).toContain('#/ontology/graph?focus=');
    expect(issueRows[2].textContent).toContain('ind_orphan');
    expect(issueRows[2].querySelector('a')?.getAttribute('href')).toBe('#/ontology/graph?focus=ind_orphan');
    expect(issueRows[3].querySelector('a')?.getAttribute('href')).toBe('#/cq');
  });

  it('#650 P0-2 未运行且接口返回 clean 时仍是灰色未判定，全页无绿色通过，导出一致', async () => {
    stubQualityCalls({ clean: true });
    renderQuality(cleanGuide());
    await flush();

    const consistency = [...container!.querySelectorAll<HTMLElement>('.quality-card')]
      .find((card) => card.getAttribute('aria-label') === '一致性检查')!;
    const summary = consistency.querySelector('.quality-consistency-summary')!;
    expect(summary.classList.contains('is-unjudged')).toBe(true);
    expect(summary.textContent).toContain('未判定');
    expect(summary.textContent).toContain('尚未运行检查');
    expect(summary.textContent).not.toContain('未发现冲突');
    expect(container!.querySelector('.quality-consistency-summary.is-pass')).toBeNull();
    expect(container!.querySelector('.quality-run-result.is-pass')).toBeNull();
    expect(container!.querySelectorAll('.is-pass')).toHaveLength(0);
    expect(container!.querySelector('.quality-status-band')?.getAttribute('data-state')).toBe('not-run');

    const md = await exportMarkdownText();
    expect(md).toContain('一致性检查：未判定 / 尚未运行检查');
  });

  it('#650 P0-2 运行检查后 clean 且规则数 > 0 才显示绿色「未发现冲突」', async () => {
    stubQualityCalls({ clean: true });
    renderQuality(cleanGuide());
    await flush();
    expect(container!.querySelector('.quality-consistency-summary.is-pass')).toBeNull();

    const run = [...container!.querySelectorAll<HTMLButtonElement>('button')]
      .find((button) => button.textContent === '重跑一致性与覆盖')!;
    await act(async () => { run.click(); });
    await flush();

    const summary = container!.querySelector('.quality-consistency-summary.is-pass')!;
    expect(summary).toBeTruthy();
    expect(summary.textContent).toContain('已检查 3 条分配，未发现冲突');
    expect(summary.textContent).not.toContain('规则');
    expect(container!.querySelector('.quality-run-result.is-pass')).toBeTruthy();
    const md = await exportMarkdownText();
    expect(md).toContain('一致性检查：已检查 3 条分配，未发现冲突');
    expect(md).not.toContain('检查 3 条规则');
  });

  it('#650 P0-2 / #652 0 条分配显示「当前无分配记录」，不显示绿色通过或 0 冲突', async () => {
    stubQualityCalls({ noRules: true });
    renderQuality(cleanGuide());
    await flush();

    const summary = container!.querySelector('.quality-consistency-summary')!;
    expect(summary.classList.contains('is-unjudged')).toBe(true);
    expect(summary.textContent).toContain('未判定');
    expect(summary.textContent).toContain('当前无分配记录，未执行合规冲突检查 / 状态未知');
    expect(summary.textContent).not.toContain('没有可检查规则');
    expect(summary.textContent).not.toContain('检查 0 条规则');
    expect(container!.querySelector('.quality-consistency-summary.is-pass')).toBeNull();
    expect(container!.querySelectorAll('.is-pass')).toHaveLength(0);
    const md = await exportMarkdownText();
    expect(md).toContain('一致性检查：未判定 / 当前无分配记录，未执行合规冲突检查 / 状态未知');
    expect(md).not.toContain('没有可检查规则');
    expect(md).not.toContain('检查 0 条规则');
  });

  it('#650 P1-1 问题组头按全量汇总，底部展开说明分项条数，展开后行数对得上', async () => {
    stubQualityCalls({ manyUncovered: true });
    renderQuality();
    await flush();

    expect(container!.querySelectorAll('.quality-issue-row')).toHaveLength(5);
    const firstGroup = container!.querySelector('.quality-issue-group')!;
    // 默认 5 条先含 1 条闸门失败（排序在前），因此未覆盖组当前显示 4 条
    expect(firstGroup.querySelector('h4')?.textContent).toContain('未覆盖 7 · 当前显示 4');
    const more = container!.querySelector<HTMLButtonElement>('.quality-issues-more button')!;
    expect(more.textContent)
      .toBe('展开全部（10 条：未覆盖 7 + 闸门失败 1 + 孤立个体 1 + 锚点未对上 1）');

    await act(async () => { more.click(); });
    expect(container!.querySelectorAll('.quality-issue-row')).toHaveLength(10);
    const groups = [...container!.querySelectorAll('.quality-issue-group')];
    expect(groups).toHaveLength(4);
    expect(groups[0].querySelector('h4')?.textContent).toContain('未覆盖 7 · 已显示全部');
    expect(container!.querySelector('.quality-issues-more button')?.textContent).toBe('只显示前 5 条');
  });

  it('#650 P2-9 状态带补声明 / 入图与 BNode 差额说明', async () => {
    stubQualityCalls();
    renderQuality();
    await flush();

    const band = container!.querySelector('.quality-status-band')!;
    expect(band.textContent).toContain('声明 80 · 入图 80（0 条 BNode 未入闭包）');

    act(() => { root!.unmount(); });
    root = createRoot(container!);
    renderQuality({
      ...GUIDE,
      runtime: {
        ...GUIDE.runtime,
        counts: { ...GUIDE.runtime.counts, triples: 100, asserted: 97, asserted_in_graph: 77, inferred: 23 },
      },
    });
    await flush();
    const gapBand = container!.querySelector('.quality-status-band')!;
    expect(gapBand.textContent).toContain('声明 97 · 入图 77（20 条 BNode 未入闭包）');
  });

  it('R 编号锚点定位并展开对应规则文件详情', async () => {
    stubQualityCalls();
    renderQuality();
    await flush();

    const anchor = [...container!.querySelectorAll<HTMLButtonElement>('.quality-rule-anchor')]
      .find((button) => button.textContent === 'R1')!;
    expect(anchor).toBeTruthy();
    const details = container!.querySelector<HTMLDetailsElement>('.quality-rule-files details.guide-rule-file')!;
    expect(details).toBeTruthy();
    expect(details.open).toBe(false);
    await act(async () => { anchor.click(); });
    expect(details.open).toBe(true);
  });

  it('导出 Markdown 与 JSON：包含闸门状态、一致性、审计、规则与问题清单', async () => {
    stubQualityCalls();
    renderQuality();
    await flush();

    const blobs: Blob[] = [];
    const names: string[] = [];
    const originalCreate = URL.createObjectURL;
    const originalRevoke = URL.revokeObjectURL;
    URL.createObjectURL = vi.fn((blob: Blob) => {
      blobs.push(blob);
      return `blob:quality-${blobs.length}`;
    }) as typeof URL.createObjectURL;
    URL.revokeObjectURL = vi.fn() as typeof URL.revokeObjectURL;
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
      names.push(this.download);
    });

    try {
      await act(async () => {
        container!.querySelector<HTMLButtonElement>('.quality-export .overflow-toggle')!.click();
      });
      const md = [...container!.querySelectorAll<HTMLButtonElement>('button')]
        .find((button) => button.textContent === '导出 Markdown')!;
      expect(md).toBeTruthy();
      await act(async () => { md.click(); });
      expect(blobs).toHaveLength(1);
      const mdText = await blobs[0].text();
      expect(mdText).toContain('# 质量与门禁报告 · 智能体任务领域');
      expect(mdText).toContain('G1 DL 格式：已接入');
      expect(mdText).toContain('G3 物化冒烟：已跳过（导入态跳过）');
      expect(mdText).toContain('G4 SHACL 形状：已关闭（pipeline 关闭）');
      expect(mdText).toContain('一致性检查：1 条冲突 · 检查 3 条分配');
      expect(mdText).not.toContain('检查 3 条规则');
      expect(mdText).toContain('游离个体：1');
      expect(mdText).toContain('覆盖 1/2 · 未覆盖 1');
      expect(mdText).toContain('agent_task_ontology.owl');

      await act(async () => {
        container!.querySelector<HTMLButtonElement>('.quality-export .overflow-toggle')!.click();
      });
      const json = [...container!.querySelectorAll<HTMLButtonElement>('button')]
        .find((button) => button.textContent === '导出 JSON')!;
      expect(json).toBeTruthy();
      await act(async () => { json.click(); });
      expect(blobs).toHaveLength(2);
      const parsed = JSON.parse(await blobs[1].text());
      expect(parsed.domain).toBe('智能体任务领域');
      expect(parsed.gates).toEqual(GUIDE.runtime.gates);
      expect(parsed.consistency.consistent).toBe(false);
      expect(parsed.audit).toHaveLength(1);
      expect(parsed.isolated_individuals.count).toBe(1);
      expect(parsed.cq_coverage.summary.uncovered).toBe(1);
      expect(parsed.rules.total_derived).toBe(7);
      expect(parsed.issues).toHaveLength(4);
      expect(names).toEqual(['quality-report-agent_task.md', 'quality-report-agent_task.json']);
    } finally {
      click.mockRestore();
      URL.createObjectURL = originalCreate;
      URL.revokeObjectURL = originalRevoke;
    }
  });

  it('领域未提供一致性检查时如实说明，不显示「0 条冲突」', async () => {
    stubQualityCalls({ consistencyUnsupported: true });
    renderQuality();
    await flush();

    const consistency = [...container!.querySelectorAll<HTMLElement>('.quality-card')]
      .find((card) => card.getAttribute('aria-label') === '一致性检查')!;
    expect(consistency.querySelector('[data-state="unsupported"]')?.textContent)
      .toContain('当前领域未提供一致性检查');
    expect(consistency.textContent).not.toContain('0 条冲突');
    expect(consistency.textContent).not.toContain('未发现冲突');
  });

  it('口径说明抽屉：打开聚焦、Esc 关闭并把焦点还给触发按钮', async () => {
    stubQualityCalls();
    renderQuality();
    await flush();

    await act(async () => {
      container!.querySelector<HTMLButtonElement>('.quality-more .overflow-toggle')!.click();
    });
    const trigger = [...container!.querySelectorAll<HTMLButtonElement>('button')]
      .find((button) => button.textContent === '口径说明')!;
    expect(trigger).toBeTruthy();
    trigger.focus();
    await act(async () => { trigger.click(); });
    const drawer = container!.querySelector('.quality-criteria-drawer')!;
    expect(drawer).toBeTruthy();
    expect(drawer.getAttribute('role')).toBe('dialog');
    expect(drawer.textContent).toContain('三元组口径');
    expect(drawer.textContent).toContain('入图断言');
    expect(drawer.textContent).toContain('推理');
    expect(drawer.textContent).toContain('源文件断言');
    expect(drawer.textContent).toContain('规则派生');
    expect(drawer.contains(document.activeElement)).toBe(true);

    await act(async () => {
      document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
    });
    expect(container!.querySelector('.quality-criteria-drawer')).toBeNull();
    expect(document.activeElement).toBe(trigger);
  });

  it('缺闸门与缺孤立个体数据时显示「—」与未知说明，不编造 0', async () => {
    stubQualityCalls();
    const guide: DomainGuide = {
      ...GUIDE,
      runtime: {
        ...GUIDE.runtime,
        gates: undefined,
        isolated_individuals: undefined,
      },
    };
    renderQuality(guide);
    await flush();

    const gateSection = container!.querySelector('section[aria-label="四闸接入状态"]')!;
    expect(gateSection.textContent).toContain('当前领域未提供闸门接入信息');
    expect(gateSection.querySelector('.value-or-unknown')?.textContent).toBe('—');
    expect(gateSection.textContent).not.toContain('G1');
    const isolated = [...container!.querySelectorAll<HTMLElement>('.quality-card')]
      .find((card) => card.getAttribute('aria-label') === '孤立个体')!;
    expect(isolated.textContent).toContain('状态未知');
    expect(isolated.querySelector('.value-or-unknown')?.textContent).toBe('—');
  });

  it('#641 P1-9 运行检查后显示通过 / 失败与上次运行时间，未运行时不显示', async () => {
    stubQualityCalls({ clean: true });
    const cleanGuide: DomainGuide = {
      ...GUIDE,
      runtime: { ...GUIDE.runtime, isolated_individuals: { count: 0, individuals: [] } },
    };
    renderQuality(cleanGuide);
    await flush();
    expect(container!.querySelector('.quality-run-result')).toBeNull();

    const run = [...container!.querySelectorAll<HTMLButtonElement>('button')]
      .find((button) => button.textContent === '重跑一致性与覆盖')!;
    await act(async () => { run.click(); });
    await flush();
    const pass = container!.querySelector('.quality-run-result')!;
    expect(pass.textContent).toContain('通过');
    expect(pass.textContent).toContain('上次运行');
    expect(pass.classList.contains('is-pass')).toBe(true);

    // 清理后再运行一次：冲突出现 → 失败
    vi.unstubAllGlobals();
    stubQualityCalls();
    renderQuality();
    await flush();
    const runFail = [...container!.querySelectorAll<HTMLButtonElement>('button')]
      .find((button) => button.textContent === '重跑一致性与覆盖')!;
    await act(async () => { runFail.click(); });
    await flush();
    const fail = container!.querySelector('.quality-run-result')!;
    expect(fail.textContent).toContain('失败');
    expect(fail.classList.contains('is-fail')).toBe(true);
  });

  it('#641 P1-9 已接入状态灰显，不是绿色通过', async () => {
    stubQualityCalls();
    renderQuality();
    await flush();
    const status = container!.querySelector('.quality-gate-status.is-verified')!;
    expect(status.textContent).toBe('已接入');
    expect(status.closest('.quality-gate-card')?.getAttribute('data-status')).toBe('verified');
  });

  it('#641 P1-9 忽略问题必须填理由，刷新后保留并可恢复显示', async () => {
    window.localStorage.clear();
    stubQualityCalls();
    renderQuality();
    await flush();

    const row = container!.querySelectorAll('.quality-issue-row')[0];
    await act(async () => {
      row.querySelector<HTMLButtonElement>('.quality-issue-menu .overflow-toggle')!.click();
    });
    const ignore = [...row.querySelectorAll<HTMLButtonElement>('.quality-issue-menu button')]
      .find((button) => button.textContent === '忽略')!;
    expect(ignore).toBeTruthy();
    await act(async () => { ignore.click(); });
    const input = row.querySelector<HTMLInputElement>('input[aria-label="忽略理由"]')!;
    const confirm = [...row.querySelectorAll<HTMLButtonElement>('button')]
      .find((button) => button.textContent === '确认忽略')!;
    expect(confirm.disabled).toBe(true);
    const setValue = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!;
    await act(async () => {
      setValue.call(input, '资质项暂不出题');
      input.dispatchEvent(new Event('input', { bubbles: true }));
    });
    await act(async () => { confirm.click(); });
    await flush();

    expect([...container!.querySelectorAll('.quality-issue-row')]
      .some((row) => row.textContent?.includes('Certification'))).toBe(false);
    const details = container!.querySelector('details.quality-ignored')!;
    expect(details.textContent).toContain('已忽略 1 条');
    expect(details.textContent).toContain('资质项暂不出题');
    expect(window.localStorage.getItem('oa.quality.ignored.v1')).toContain('资质项暂不出题');

    const restore = [...details.querySelectorAll<HTMLButtonElement>('button')]
      .find((button) => button.textContent === '恢复显示')!;
    await act(async () => { restore.click(); });
    await flush();
    expect([...container!.querySelectorAll('.quality-issue-row')]
      .some((row) => row.textContent?.includes('Certification'))).toBe(true);
    expect(container!.querySelector('details.quality-ignored')).toBeNull();
  });

  it('#641 P1-9 批量生成 CQ 题目走 CQ 请求接口并提示去题目页', async () => {
    const calls = stubQualityCalls();
    renderQuality();
    await flush();
    const bulk = [...container!.querySelectorAll<HTMLButtonElement>('button')]
      .find((button) => button.textContent === '批量生成 CQ 题目')!;
    await act(async () => { bulk.click(); });
    const dialog = container!.querySelector('.quality-bulk-dialog')!;
    expect(dialog).toBeTruthy();
    expect(dialog.textContent).toContain('将针对 1 个未覆盖类批量生成 CQ 题目');
    const confirm = [...dialog.querySelectorAll<HTMLButtonElement>('button')]
      .find((button) => button.textContent?.startsWith('确认生成'))!;
    expect(confirm).toBeTruthy();
    await act(async () => { confirm.click(); });
    await flush();
    const req = calls.find((call) => call.url.endsWith('/api/domains/current/cq/cases/request'));
    expect(req?.method).toBe('POST');
    expect(container!.querySelector('.quality-notice')?.textContent)
      .toContain('CQ › 题目');
  });

  it('#654 B-4 一致性 / 覆盖度失败时问题清单只显示错误态与重试，不说「当前没有可定位问题」', async () => {
    window.localStorage.clear();
    const calls = stubQualityCalls({ failConsistency: true, failCoverage: true, clean: true });
    renderQuality(cleanGuide());
    await flush();

    const section = container!.querySelector('section[aria-label="可定位问题"]')!;
    expect(section.querySelector('.quality-issue-errors')).toBeTruthy();
    expect(section.textContent).toContain('一致性检查失败：一致性接口暂时不可用');
    expect(section.textContent).toContain('无法读取 CQ 覆盖度：覆盖度接口暂时不可用');
    expect(section.textContent).not.toContain('当前没有可定位问题');
    expect(section.querySelectorAll('.quality-issue-row')).toHaveLength(0);

    const retries = [...section.querySelectorAll<HTMLButtonElement>('.quality-error-retry')];
    expect(retries).toHaveLength(2);
    const before = calls.filter((call) => call.url.endsWith('/api/domains/current/consistency')).length;
    await act(async () => { retries[0].click(); });
    await flush();
    const after = calls.filter((call) => call.url.endsWith('/api/domains/current/consistency')).length;
    expect(after).toBe(before + 1);
    expect(section.querySelector('.quality-issue-errors')).toBeTruthy();

    const md = await exportMarkdownText();
    expect(md).toContain('读取问题清单失败：');
    expect(md).not.toContain('当前没有可定位问题');
  });

  it('#654 B-4 批量生成失败时问题清单显示错误态 + 重试，不显示空态或问题列表', async () => {
    window.localStorage.clear();
    stubQualityCalls({ failBulk: true });
    renderQuality();
    await flush();

    const bulk = [...container!.querySelectorAll<HTMLButtonElement>('button')]
      .find((button) => button.textContent === '批量生成 CQ 题目')!;
    await act(async () => { bulk.click(); });
    const confirm = [...container!.querySelectorAll<HTMLButtonElement>('.quality-bulk-dialog button')]
      .find((button) => button.textContent?.startsWith('确认生成'))!;
    await act(async () => { confirm.click(); });
    await flush();

    const section = container!.querySelector('section[aria-label="可定位问题"]')!;
    expect(section.querySelector('.quality-issue-errors')?.textContent)
      .toContain('批量生成 CQ 题目失败：批量生成接口暂时不可用');
    expect(section.querySelectorAll('.quality-issue-row')).toHaveLength(0);
    expect(section.textContent).not.toContain('当前没有可定位问题');
    expect(section.querySelector<HTMLButtonElement>('.quality-error-retry')?.textContent).toBe('重试');
  });

  it('#657 P2-4 规则清单读取失败时显示「未取到，无法判断」+ 重试，不断言没有规则层', async () => {
    window.localStorage.clear();
    stubQualityCalls();
    const onRetryGuide = vi.fn();
    renderQuality(null, { guideError: '读取领域说明失败', onRetryGuide });
    await flush();

    const section = container!.querySelector('.quality-rules')!;
    expect(section.textContent).toContain('规则清单未取到，无法判断');
    expect(section.textContent).not.toContain('当前领域没有加载规则层');
    const retry = [...section.querySelectorAll<HTMLButtonElement>('button')]
      .find((button) => button.textContent === '重试')!;
    expect(retry).toBeTruthy();
    await act(async () => { retry.click(); });
    expect(onRetryGuide).toHaveBeenCalledTimes(1);
  });

  it('#657 P2-4 真无规则层时仍保留「当前领域没有加载规则层」', async () => {
    window.localStorage.clear();
    stubQualityCalls();
    const noRulesGuide: DomainGuide = {
      ...GUIDE,
      runtime: { ...GUIDE.runtime, rules: null },
    };
    renderQuality(noRulesGuide);
    await flush();

    const section = container!.querySelector('.quality-rules')!;
    expect(section.textContent).toContain('当前领域没有加载规则层');
    expect(section.textContent).not.toContain('规则清单未取到');
  });
});
