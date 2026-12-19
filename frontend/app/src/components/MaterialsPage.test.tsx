import { act } from 'react';
import { createRoot } from 'react-dom/client';
import type { Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type {
  ExtractDetailResponse,
  ExtractionItem,
  MaterialItem,
  MaterialReadResponse,
  MaterialSearchResponse,
} from '../api/client';
import MaterialsPage from './MaterialsPage';

/** React 19 的 act 环境标记 */
(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const MAT_CONVERT: MaterialItem = {
  file_id: 'mat_0001',
  filename: '制度说明.docx',
  format: 'docx',
  ext: 'docx',
  track: 'convert',
  sha256: 'a'.repeat(64),
  size: 1024,
  convert_status: 'converted',
  chars: 20,
  tags: ['制度'],
  referenced_by: ['adv_0001'],
};

const MAT_INLINE: MaterialItem = {
  file_id: 'mat_0002',
  filename: 'schema.sql',
  format: 'sql',
  ext: 'sql',
  track: 'inline',
  sha256: 'b'.repeat(64),
  size: 64,
  convert_status: 'native',
  chars: 28,
  tags: [],
  referenced_by: [],
};

const MAT_FAILED: MaterialItem = {
  file_id: 'mat_0003',
  filename: 'broken.pdf',
  format: 'pdf',
  ext: 'pdf',
  track: 'convert',
  sha256: 'c'.repeat(64),
  size: 12,
  convert_status: 'failed',
  convert_stage: 'pdf',
  convert_error: 'PDF 解析失败',
  chars: 0,
  tags: [],
  referenced_by: [],
};

const CONVERT_CONTENT = [
  '# 制度说明',
  '',
  '**重点**：超过 500 元需审批。',
  '',
  '<script>alert(1)</script>',
  '',
  '[坏链接](javascript:alert(1))',
].join('\n');

const INLINE_CONTENT = 'SELECT *\nFROM users;\n';

const DEFAULT_CONTENT: Record<string, MaterialReadResponse> = {
  mat_0001: {
    file_id: 'mat_0001',
    format: 'docx',
    track: 'convert',
    convert_status: 'converted',
    chars: 20,
    source: 'md',
    content: CONVERT_CONTENT,
    material: MAT_CONVERT,
    domain: 'agent_task',
    epoch: 'agent_task:hash1',
  },
  mat_0002: {
    file_id: 'mat_0002',
    format: 'sql',
    track: 'inline',
    convert_status: 'native',
    chars: INLINE_CONTENT.length,
    source: 'raw',
    content: INLINE_CONTENT,
    material: MAT_INLINE,
    domain: 'agent_task',
    epoch: 'agent_task:hash1',
  },
};

function jsonRes(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: status === 409 ? 'Conflict' : 'OK',
    json: async () => body,
  } as unknown as Response;
}

interface ListPayload {
  materials: MaterialItem[];
  domain: string;
  epoch: string;
}

const EXTRACTS: ExtractionItem[] = [
  {
    extract_id: 'ext_0001',
    category: 'rule',
    source_doc: { file_id: 'mat_0001', line_start: 2, line_end: 2 },
    evidence: '规则一：超过 500 元需审批。',
    payload: { condition: '金额超过 500 元', action: '审批', threshold: '500' },
    provenance: { extractor: 'guanjia', time: '2026-12-16T00:00:00Z', source_sha256: 'a'.repeat(64) },
    status: 'raw',
    scoring: {
      composite: 82.5,
      label: '推荐入库',
      machine_label: '推荐入库',
      machine_label_key: 'recommend',
      dimensions: { D1: 80, D2: 90, D3: 70, D4: 85, D5: 88 },
      deterministic: {
        D1: { score: 80, basis: '标签：制度' },
        D2: { score: 90, basis: '命中 2 个领域词' },
        D3: { score: 70, basis: '与库内低相似', confidence: 0.8 },
      },
      companion: {
        generality: { score: 85, basis: '跨流程适用', basis_located: true, frozen: true },
        determinacy: { score: 88, basis: '条件明确', basis_located: false, frozen: true },
      },
    },
    composite: 82.5,
    machine_label: '推荐入库',
    source_changed: false,
  },
  {
    extract_id: 'ext_0002',
    category: 'process',
    source_doc: { file_id: 'mat_0001', line_start: 5, line_end: 5 },
    evidence: '流程：申请 → 审批 → 报销。',
    payload: { nodes: ['申请', '审批', '报销'], transitions: ['申请 → 审批', '审批 → 报销'] },
    provenance: { extractor: 'guanjia', time: '2026-12-16T00:00:01Z', source_sha256: 'old' },
    status: 'stale',
    scoring: {
      composite: 48,
      label: '需人工判断',
      machine_label: '需人工判断',
      machine_label_key: 'manual',
      dimensions: { D1: 60, D2: 40, D3: 50, D4: null, D5: null },
      deterministic: {
        D1: { score: 60, basis: '标签：制度' },
        D2: { score: 40, basis: '未命中领域词' },
        D3: { score: 50, basis: '低相似', confidence: 0.3 },
      },
      companion: {
        generality: { score: null, display: '未评' },
        determinacy: { score: null, display: '未评' },
      },
      missing_companion: true,
      forced_manual: true,
    },
    composite: 48,
    machine_label: '需人工判断',
    source_changed: true,
    evidence_located: false,
    stale_notice: '源已变且 evidence 不可定位；请处置：重抽覆盖 / 确认仍有效 / 不再适用',
  },
];

const PROMPTS_CONFIG: Record<string, unknown> = {
  version: 1,
  description: '从资料抽取业务规则、流程、术语与口径',
  category_prompts: {
    rule: '抽取业务规则',
    process: '抽取业务流程',
    terminology: '抽取业务术语',
    caliber: '抽取统计口径',
  },
  scoring_guide: {
    summary: '同趟给出 D4 / D5 伴生分',
    D4: '通用性说明',
    D5: '确定性模糊度说明',
  },
  rules: ['evidence 必须是原文摘录'],
  schema: {
    skeleton_fields: ['extract_id', 'category', 'source_doc', 'evidence', 'payload', 'provenance', 'status'],
    categories: {
      rule: { label: '规则', base: true },
      process: { label: '流程', base: true },
      terminology: { label: '术语', base: true },
      caliber: { label: '口径', base: true },
    },
  },
  contract: {
    skeleton_fields: ['extract_id', 'category', 'source_doc', 'evidence', 'payload', 'provenance', 'status'],
    statuses: ['raw', 'reviewed', 'adopted', 'discarded', 'stale', 'superseded'],
    evidence_required: true,
  },
  output_format: '输出 JSON 对象：{"extracts": [...]}',
};

const DEFAULT_PROMPTS_CONFIG: Record<string, unknown> = {
  ...PROMPTS_CONFIG,
  description: '默认说明',
  category_prompts: {
    rule: '默认规则要求',
    process: '默认流程要求',
    terminology: '默认术语要求',
    caliber: '默认口径要求',
  },
  rules: ['默认规则'],
};

const EXTRACT_DETAILS: Record<string, ExtractDetailResponse> = Object.fromEntries(
  EXTRACTS.map((item) => [
    item.extract_id,
    {
      ontology_id: 'agent_task',
      extract: item,
      material: MAT_CONVERT,
      source_content: '制度说明\n规则一：超过 500 元需审批。\n流程：申请 → 审批 → 报销。',
      domain: 'agent_task',
      epoch: 'agent_task:hash1',
    },
  ]),
);

interface StubOptions {
  materials?: MaterialItem[];
  promptsConfig?: Record<string, unknown>;
  promptsSource?: string;
  content?: Record<string, MaterialReadResponse>;
  listEpoch?: { domain: string; epoch: string };
  /** 每次 GET 清单按顺序取的响应；越界后取最后一个。 */
  listSequence?: ListPayload[];
  upload?: { status?: number; body: unknown };
  tags?: { status?: number; body: unknown };
  convert?: { status?: number; body: unknown };
  delete?: { status?: number; body: unknown };
  search?: MaterialSearchResponse;
  extracts?: ExtractionItem[];
  extractDetails?: Record<string, ExtractDetailResponse>;
  projects?: Array<{ id: string; name: string; package_name?: string | null; status: string; archived?: boolean }>;
}

interface StubState {
  materials: MaterialItem[];
  extracts: ExtractionItem[];
  promptsConfig: Record<string, unknown>;
  promptsSource: string;
  domain: string;
  epoch: string;
  listCalls: number;
  calls: Array<{ url: string; method: string; init?: RequestInit }>;
}

function stubMaterials(options: StubOptions = {}): StubState {
  const state: StubState = {
    materials: [...(options.materials ?? [MAT_CONVERT, MAT_INLINE])],
    extracts: [...(options.extracts ?? EXTRACTS)],
    promptsConfig: { ...PROMPTS_CONFIG, ...(options.promptsConfig ?? {}) },
    promptsSource: options.promptsSource ?? 'default',
    domain: options.listEpoch?.domain ?? 'agent_task',
    epoch: options.listEpoch?.epoch ?? 'agent_task:hash1',
    listCalls: 0,
    calls: [],
  };
  const contentMap = options.content ?? DEFAULT_CONTENT;
  const detailMap = options.extractDetails ?? EXTRACT_DETAILS;

  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), 'http://localhost');
    const method = String(init?.method || 'GET').toUpperCase();
    state.calls.push({ url: url.pathname + url.search, method, init });
    const path = url.pathname;

    if (path.endsWith('/api/domains/current/extraction/prompts') && method === 'GET') {
      return jsonRes({
        ontology_id: 'agent_task',
        domain: state.domain,
        epoch: state.epoch,
        source: state.promptsSource,
        config: state.promptsConfig,
        editable_fields: ['version', 'description', 'category_prompts', 'scoring_guide', 'rules'],
        readonly_fields: ['schema', 'contract', 'output_format'],
      });
    }
    if (path.endsWith('/api/domains/current/extraction/prompts') && method === 'PUT') {
      const body = JSON.parse(String(init?.body || '{}'));
      state.promptsConfig = {
        ...state.promptsConfig,
        ...(body.config || {}),
        schema: state.promptsConfig.schema,
        contract: state.promptsConfig.contract,
        output_format: state.promptsConfig.output_format,
      };
      state.promptsSource = 'workspace';
      return jsonRes({
        ontology_id: 'agent_task',
        domain: state.domain,
        epoch: state.epoch,
        source: state.promptsSource,
        config: state.promptsConfig,
        editable_fields: ['version', 'description', 'category_prompts', 'scoring_guide', 'rules'],
        readonly_fields: ['schema', 'contract', 'output_format'],
      });
    }
    if (path.endsWith('/api/domains/current/extraction/prompts') && method === 'DELETE') {
      state.promptsConfig = { ...DEFAULT_PROMPTS_CONFIG };
      state.promptsSource = 'default';
      return jsonRes({
        ontology_id: 'agent_task',
        domain: state.domain,
        epoch: state.epoch,
        source: state.promptsSource,
        config: state.promptsConfig,
        editable_fields: ['version', 'description', 'category_prompts', 'scoring_guide', 'rules'],
        readonly_fields: ['schema', 'contract', 'output_format'],
      });
    }
    if (path.endsWith('/extraction/prompts/preview') && method === 'POST') {
      const body = JSON.parse(String(init?.body || '{}'));
      const ids: string[] = body.material_ids ?? [];
      const draft = body.config ?? state.promptsConfig;
      const prompt = [
        String(draft.description || ''),
        `规则：${(Array.isArray(draft.rules) ? draft.rules : []).join(' / ')}`,
        String((draft.category_prompts as Record<string, string> | undefined)?.rule || ''),
        `资料：${ids.join(',')}`,
      ].join('\n');
      return jsonRes({
        ontology_id: 'agent_task',
        source: 'draft',
        prompt,
        prompt_chars: prompt.length,
        config: draft,
        materials: ids.map((id) => ({ file_id: id, filename: `${id}.txt` })),
        material_count: ids.length,
        schema: state.promptsConfig.schema,
        domain: state.domain,
        epoch: state.epoch,
      });
    }
    if (path.endsWith('/api/domains/current/extracts') && method === 'GET') {
      const status = url.searchParams.get('status') || '';
      const rows = status
        ? state.extracts.filter((item) => item.status === status)
        : state.extracts;
      return jsonRes({
        ontology_id: 'agent_task',
        count: rows.length,
        total: state.extracts.length,
        extracts: rows,
        status_counts: state.extracts.reduce<Record<string, number>>((acc, item) => {
          acc[item.status] = (acc[item.status] ?? 0) + 1;
          return acc;
        }, {}),
        label_counts: {},
        domain: state.domain,
        epoch: state.epoch,
      });
    }
    if (path.endsWith('/extracts/batch') && method === 'POST') {
      const body = JSON.parse(String(init?.body || '{}'));
      const ids: string[] = body.extract_ids ?? [];
      const action = String(body.action || '');
      let dispositionChanged = 0;
      const updated = state.extracts
        .filter((item) => ids.includes(item.extract_id))
        .map((item) => {
          const label = item.machine_label || item.scoring?.label || '';
          const changed = (
            (label === '不建议入库' && (action === 'adopted' || action === 'reviewed'))
            || (label === '推荐入库' && action === 'discarded')
          );
          if (changed) dispositionChanged += 1;
          return {
            ...item,
            status: action,
            human_disposition: body.human_disposition || '',
            scoring: {
              ...(item.scoring ?? {}),
              human_disposition: body.human_disposition || '',
              disposition_changed: changed,
            },
          };
        });
      state.extracts = state.extracts.map((item) => {
        const next = updated.find((row) => row.extract_id === item.extract_id);
        return next ?? item;
      });
      return jsonRes({
        ontology_id: 'agent_task',
        updated,
        count: updated.length,
        changed: updated.length,
        disposition_changed: dispositionChanged,
        events: [],
        domain: state.domain,
        epoch: state.epoch,
      });
    }
    const extractDetailMatch = path.match(/\/extracts\/([^/]+)$/);
    if (extractDetailMatch && method === 'GET') {
      const id = decodeURIComponent(extractDetailMatch[1]);
      const base = detailMap[id];
      if (!base) {
        return jsonRes({
          detail: { code: 'NOT_FOUND', message: `原料不存在：${id}` },
        }, 404);
      }
      const current = state.extracts.find((item) => item.extract_id === id) ?? base.extract;
      return jsonRes({ ...base, extract: current });
    }

    if (path.endsWith('/api/domains/current/materials') && method === 'GET') {
      state.listCalls += 1;
      if (options.listSequence?.length) {
        const payload = options.listSequence[Math.min(state.listCalls - 1, options.listSequence.length - 1)];
        return jsonRes({
          count: payload.materials.length,
          total: payload.materials.length,
          materials: payload.materials,
          domain: payload.domain,
          epoch: payload.epoch,
        });
      }
      const status = url.searchParams.get('status') || '';
      const rows = status
        ? state.materials.filter((item) => item.convert_status === status)
        : state.materials;
      return jsonRes({
        count: rows.length,
        total: state.materials.length,
        materials: rows,
        domain: state.domain,
        epoch: state.epoch,
      });
    }
    if (path.endsWith('/api/domains/current/materials') && method === 'POST') {
      if (options.upload) {
        return jsonRes(options.upload.body, options.upload.status ?? 200);
      }
      const body = init?.body as FormData;
      return jsonRes({
        material: MAT_CONVERT,
        duplicate: false,
        domain: state.domain,
        epoch: state.epoch,
        _uploaded: body?.get('file') instanceof File,
      });
    }
    if (path.endsWith('/materials/search')) {
      const q = url.searchParams.get('q') || '';
      const fallback: MaterialSearchResponse = {
        query: q,
        count: 0,
        total: 0,
        materials: [],
        truncated: false,
        domain: state.domain,
        epoch: state.epoch,
      };
      return jsonRes(options.search ?? fallback);
    }
    if (path.endsWith('/tags') && method === 'PUT') {
      if (options.tags) {
        return jsonRes(options.tags.body, options.tags.status ?? 200);
      }
      return jsonRes({
        material: state.materials[0],
        domain: state.domain,
        epoch: state.epoch,
      });
    }
    if (path.endsWith('/convert') && method === 'POST') {
      if (options.convert) {
        return jsonRes(options.convert.body, options.convert.status ?? 200);
      }
      return jsonRes({
        material: state.materials[0],
        converted: true,
        unchanged: false,
        domain: state.domain,
        epoch: state.epoch,
      });
    }
    const contentMatch = path.match(/\/materials\/([^/]+)\/content$/);
    if (contentMatch && method === 'GET') {
      const id = decodeURIComponent(contentMatch[1]);
      const data = contentMap[id];
      if (!data) {
        return jsonRes({
          detail: { code: 'NOT_FOUND', message: `资料不存在：${id}`, file_id: id },
        }, 404);
      }
      return jsonRes(data);
    }
    if (path.endsWith('/api/domain-projects') && method === 'GET') {
      const projects = options.projects ?? [];
      return jsonRes({ projects, count: projects.length });
    }
    if (path.endsWith('/materials/from-domain') && method === 'POST') {
      return jsonRes({
        project_id: 'proj_ref',
        domain: state.domain,
        copied: [{ ...MAT_CONVERT, material_id: 'mat_0001', origin: { kind: 'domain', domain: state.domain, source_material_id: 'mat_0001' } }],
        count: 1,
        materials_id: 'sha256:copied',
      });
    }
    const deleteMatch = path.match(/\/materials\/([^/]+)$/);
    if (deleteMatch && method === 'DELETE') {
      if (options.delete) {
        return jsonRes(options.delete.body, options.delete.status ?? 200);
      }
      const id = decodeURIComponent(deleteMatch[1]);
      state.materials = state.materials.filter((item) => item.file_id !== id);
      return jsonRes({
        removed: true,
        material: MAT_CONVERT,
        domain: state.domain,
        epoch: state.epoch,
      });
    }
    throw new Error(`unexpected fetch ${method} ${path}`);
  }));

  return state;
}

let root: Root | null = null;
let container: HTMLDivElement | null = null;

const flush = async () => {
  await act(async () => {
    await Promise.resolve();
    await new Promise((resolve) => { setTimeout(resolve, 0); });
  });
};

async function renderPage(hash = '#materials') {
  window.history.replaceState(null, '', hash);
  act(() => { root!.render(<MaterialsPage />); });
  await flush();
}

function buttonByText(text: string): HTMLButtonElement {
  const button = [...container!.querySelectorAll<HTMLButtonElement>('button')]
    .find((item) => item.textContent?.trim() === text);
  if (!button) throw new Error(`未找到按钮：${text}`);
  return button;
}

function setInputValue(input: HTMLInputElement, value: string) {
  const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!;
  setter.call(input, value);
  input.dispatchEvent(new Event('input', { bubbles: true }));
}

function setTextareaValue(input: HTMLTextAreaElement, value: string) {
  const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')!.set!;
  setter.call(input, value);
  input.dispatchEvent(new Event('input', { bubbles: true }));
}

beforeEach(() => {
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
  window.history.replaceState(null, '', '/');
});

afterEach(() => {
  act(() => { root?.unmount(); });
  container?.remove();
  container = null;
  root = null;
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  window.history.replaceState(null, '', '/');
});

describe('资料页（#622）', () => {
  it('convert 轨深链：默认 Markdown 预览并清理脚本，切换源码查看 Markdown 原文', async () => {
    const state = stubMaterials();
    await renderPage('#materials/mat_0001');

    expect(state.calls.some((call) => call.url.endsWith('/materials/mat_0001/content'))).toBe(true);
    const preview = container!.querySelector('.materials-markdown')!;
    expect(preview).toBeTruthy();
    expect(preview.querySelector('h1')?.textContent).toBe('制度说明');
    expect(preview.querySelector('strong')?.textContent).toBe('重点');
    expect(preview.querySelector('script')).toBeNull();
    const link = preview.querySelector('a');
    expect(link?.getAttribute('href') || '').not.toMatch(/^javascript:/i);
    const detailText = container!.querySelector('.materials-detail')!.textContent ?? '';
    expect(detailText).toContain('convert 转码轨');
    expect(detailText).toContain('已转换');
    expect(detailText).toContain('adv_0001');
    // #650 P2-5：文件名做主行，资料 ID 移到次行
    const detailHead = container!.querySelector('.materials-detail-head')!;
    const h3 = detailHead.querySelector('h3')!;
    expect(h3.textContent).toBe('制度说明.docx');
    expect(h3.textContent).not.toContain('mat_0001');
    expect(detailHead.querySelector('.materials-meta-primary')?.textContent).toContain('mat_0001');

    await act(async () => { buttonByText('源码').click(); });
    const source = container!.querySelector('.materials-source')!;
    expect(source).toBeTruthy();
    expect(source.textContent).toBe(CONVERT_CONTENT);
    expect(container!.querySelector('.materials-markdown')).toBeNull();

    await act(async () => { buttonByText('预览').click(); });
    expect(container!.querySelector('.materials-markdown')).toBeTruthy();
  });

  it('#650 P2-5 资料列表文件名做主行，file_id 移入次行', async () => {
    stubMaterials();
    await renderPage('#materials');

    const item = [...container!.querySelectorAll('.materials-item')]
      .find((button) => button.textContent?.includes('mat_0001'))!;
    expect(item).toBeTruthy();
    expect(item.querySelector('.materials-item-title')?.textContent).toBe('制度说明.docx');
    const meta = [...item.querySelectorAll('.materials-item-meta')]
      .map((node) => node.textContent || '')
      .join(' ');
    expect(meta).toContain('mat_0001');
  });

  it('inline 轨：等宽直读原文，不提供预览切换与重新转换', async () => {
    stubMaterials();
    await renderPage('#materials/mat_0002');

    const source = container!.querySelector<HTMLPreElement>('.materials-source')!;
    expect(source).toBeTruthy();
    expect(source.dataset.track).toBe('inline');
    expect(source.textContent).toBe(INLINE_CONTENT);
    expect(container!.querySelector('.materials-view-toggle')).toBeNull();
    expect(container!.querySelector('.materials-markdown')).toBeNull();
    const text = container!.querySelector('.materials-detail')!.textContent ?? '';
    expect(text).toContain('inline 直读轨');
    expect(text).toContain('inline 直读：正文与原始件逐字一致');
    expect([...container!.querySelectorAll('button')].map((b) => b.textContent)).not.toContain('重新转换');
  });

  it('页内 hashchange 深链切到另一份资料并重新读取正文', async () => {
    const state = stubMaterials();
    await renderPage('#materials');
    // 桌面端默认选中第一条，右栏不再是大片空白提示
    expect(container!.querySelector('.materials-detail')?.textContent).toContain('mat_0001');

    await act(async () => {
      window.history.replaceState(null, '', '#materials/mat_0002');
      window.dispatchEvent(new Event('hashchange'));
    });
    await flush();

    expect(state.calls.some((call) => call.url.endsWith('/materials/mat_0002/content'))).toBe(true);
    expect(container!.querySelector('.materials-source')?.textContent).toBe(INLINE_CONTENT);
  });

  it('点击列表项选中资料并把地址栏改为 #materials/{file_id}', async () => {
    stubMaterials();
    await renderPage('#materials');

    const item = [...container!.querySelectorAll<HTMLButtonElement>('.materials-item')]
      .find((button) => button.textContent?.includes('mat_0002'))!;
    await act(async () => { item.click(); });
    await flush();

    expect(window.location.hash).toBe('#/materials/mat_0002');
    expect(container!.querySelector('.materials-source')?.textContent).toBe(INLINE_CONTENT);
  });

  it('重复上传：POST 带文件 / 标签 / epoch，命中幂等提示并选中既有资料', async () => {
    const state = stubMaterials({
      upload: {
        status: 200,
        body: {
          material: MAT_CONVERT,
          duplicate: true,
          domain: 'agent_task',
          epoch: 'agent_task:hash1',
        },
      },
    });
    await renderPage('#materials');
    await act(async () => { buttonByText('上传资料').click(); });
    expect(container!.querySelector('.materials-upload-modal')).toBeTruthy();

    const fileInput = container!.querySelector<HTMLInputElement>('input[type="file"]')!;
    const file = new File(['hello'], '制度说明.docx', { type: 'application/octet-stream' });
    Object.defineProperty(fileInput, 'files', { value: [file], configurable: true });
    await act(async () => { fileInput.dispatchEvent(new Event('change', { bubbles: true })); });
    const tagsInput = container!.querySelector<HTMLInputElement>('input[aria-label="上传标签"]')!;
    act(() => { setInputValue(tagsInput, '制度,差旅'); });

    await act(async () => { buttonByText('确认上传').click(); });
    await flush();

    const post = state.calls.find((call) => call.method === 'POST' && call.url.endsWith('/api/domains/current/materials'))!;
    expect(post).toBeTruthy();
    const form = post.init?.body as FormData;
    expect((form.get('file') as File).name).toBe('制度说明.docx');
    expect(form.get('tags')).toBe('制度,差旅');
    expect(form.get('epoch')).toBe('agent_task:hash1');

    expect(state.listCalls).toBeGreaterThanOrEqual(2);
    expect(window.location.hash).toBe('#/materials/mat_0001');
    const feedback = container!.querySelector('.materials-feedback')!;
    expect(feedback.textContent).toContain('已存在相同文件（sha256 幂等命中）：mat_0001');
  });

  it('上传转换失败：定位失败资料并显示失败环节，不影响其他资料', async () => {
    const state = stubMaterials({
      materials: [MAT_CONVERT, MAT_INLINE, MAT_FAILED],
      upload: {
        status: 400,
        body: {
          detail: {
            code: 'CONVERSION_FAILED',
            message: 'PDF 解析失败',
            file_id: 'mat_0003',
            stage: 'pdf',
          },
        },
      },
      content: {
        ...DEFAULT_CONTENT,
        mat_0003: {
          file_id: 'mat_0003',
          format: 'pdf',
          track: 'convert',
          convert_status: 'failed',
          chars: 0,
          source: 'raw',
          content: '',
          content_base64: true,
          material: MAT_FAILED,
          domain: 'agent_task',
          epoch: 'agent_task:hash1',
        },
      },
    });
    await renderPage('#materials');
    await act(async () => { buttonByText('上传资料').click(); });

    const fileInput = container!.querySelector<HTMLInputElement>('input[type="file"]')!;
    Object.defineProperty(fileInput, 'files', {
      value: [new File(['bad'], 'broken.pdf', { type: 'application/pdf' })],
      configurable: true,
    });
    await act(async () => { fileInput.dispatchEvent(new Event('change', { bubbles: true })); });
    await act(async () => { buttonByText('确认上传').click(); });
    await flush();

    expect(state.listCalls).toBeGreaterThanOrEqual(2);
    expect(window.location.hash).toBe('#/materials/mat_0003');
    expect(container!.querySelector('.materials-feedback.error')?.textContent).toContain('PDF 解析失败');
    expect(container!.querySelector('.materials-failed')?.textContent).toContain('转换失败（环节：pdf）');
    expect([...container!.querySelectorAll('.materials-item')].map((item) => item.textContent).join(' '))
      .toContain('mat_0001');
  });

  it('删除需二次确认；确认后带 epoch 删除并清空选中', async () => {
    const state = stubMaterials();
    await renderPage('#materials/mat_0001');

    await act(async () => { buttonByText('删除').click(); });
    expect(buttonByText('确认删除')).toBeTruthy();
    expect(state.calls.some((call) => call.method === 'DELETE')).toBe(false);

    await act(async () => { buttonByText('取消').click(); });
    expect(container!.querySelectorAll('button').length).toBeGreaterThan(0);
    expect([...container!.querySelectorAll('button')].map((b) => b.textContent)).not.toContain('确认删除');

    await act(async () => { buttonByText('删除').click(); });
    await act(async () => { buttonByText('确认删除').click(); });
    await flush();

    const del = state.calls.find((call) => call.method === 'DELETE')!;
    expect(del).toBeTruthy();
    expect(del.url).toContain('/materials/mat_0001');
    expect(new URL(del.url, 'http://localhost').searchParams.get('epoch')).toBe('agent_task:hash1');
    expect(container!.querySelector('.materials-feedback')?.textContent).toContain('已删除 mat_0001。');
    expect(window.location.hash).toBe('#/materials');
    expect(container!.querySelector('.materials-detail')?.textContent).toContain('从左侧选择一份资料查看正文');
  });

  it('转换失败行提供「重试转换」与「查看原因」：重试带 force/epoch，查看原因打开失败资料并显示失败环节', async () => {
    const state = stubMaterials({ materials: [MAT_CONVERT, MAT_INLINE, MAT_FAILED] });
    await renderPage('#/materials');

    const row = [...container!.querySelectorAll('.materials-item-row')]
      .find((node) => node.textContent?.includes('mat_0003'))!;
    expect(row).toBeTruthy();
    const retry = row.querySelector<HTMLButtonElement>('.materials-retry')!;
    expect(retry.textContent).toBe('重试转换');
    const reason = row.querySelector<HTMLButtonElement>('.materials-view-reason')!;
    expect(reason.textContent).toBe('查看原因');

    await act(async () => { reason.click(); });
    await flush();
    expect(window.location.hash).toBe('#/materials/mat_0003');
    expect(container!.querySelector('.materials-failed')?.textContent)
      .toContain('转换失败（环节：pdf）');

    await act(async () => { retry.click(); });
    await flush();
    const convert = state.calls.find((call) => call.method === 'POST' && call.url.includes('/materials/mat_0003/convert'))!;
    expect(convert).toBeTruthy();
    const convertUrl = new URL(convert.url, 'http://localhost');
    expect(convertUrl.searchParams.get('force')).toBe('true');
    expect(convertUrl.searchParams.get('epoch')).toBe('agent_task:hash1');
    expect(container!.querySelector('.materials-feedback')?.textContent).toContain('已重新转换 mat_0003。');
  });

  it('保存标签与重新转换都携带当前 epoch', async () => {
    const state = stubMaterials();
    await renderPage('#materials/mat_0001');

    const tagInput = container!.querySelector<HTMLInputElement>('input[aria-label="资料标签"]')!;
    act(() => { setInputValue(tagInput, '制度, 差旅'); });
    await act(async () => { buttonByText('保存标签').click(); });
    await flush();

    const put = state.calls.find((call) => call.method === 'PUT')!;
    expect(put.url).toContain('/materials/mat_0001/tags');
    expect(JSON.parse(String(put.init?.body))).toEqual({
      tags: ['制度', '差旅'],
      epoch: 'agent_task:hash1',
    });
    expect(container!.querySelector('.materials-feedback')?.textContent).toContain('已更新 mat_0001 的标签。');

    await act(async () => { buttonByText('重新转换').click(); });
    await flush();
    const convert = state.calls.find((call) => call.method === 'POST' && call.url.includes('/convert'))!;
    expect(convert).toBeTruthy();
    const convertUrl = new URL(convert.url, 'http://localhost');
    expect(convertUrl.searchParams.get('force')).toBe('true');
    expect(convertUrl.searchParams.get('epoch')).toBe('agent_task:hash1');
    expect(container!.querySelector('.materials-feedback')?.textContent).toContain('已重新转换 mat_0001。');
  });

  it('旧 epoch 写请求 409：提示切换后的当前领域名并刷新资料清单', async () => {
    const state = stubMaterials({
      listSequence: [
        { materials: [MAT_CONVERT, MAT_INLINE], domain: 'agent_task', epoch: 'agent_task:hash1' },
        { materials: [], domain: 'other_domain', epoch: 'other_domain:newhash' },
      ],
      tags: {
        status: 409,
        body: {
          detail: {
            code: 'EPOCH_MISMATCH',
            message: '领域已切换',
            domain: 'agent_task',
            current_domain: 'other_domain',
            current_epoch: 'other_domain:newhash',
            epoch: 'agent_task:hash1',
          },
        },
      },
    });

    await renderPage('#materials/mat_0001');
    await act(async () => { buttonByText('保存标签').click(); });
    await flush();

    const feedback = container!.querySelector('.materials-feedback.error')!;
    expect(feedback.textContent).toContain('领域已切换为 other_domain');
    expect(state.listCalls).toBeGreaterThanOrEqual(2);
    expect(container!.querySelector('.materials-head')?.textContent).toContain('other_domain');
  });

  it('搜索命中后展示摘要并点击打开资料', async () => {
    const search: MaterialSearchResponse = {
      query: '报销',
      count: 1,
      total: 1,
      materials: [{
        file_id: 'mat_0001',
        filename: '制度说明.docx',
        format: 'docx',
        track: 'convert',
        chars: 20,
        convert_status: 'converted',
        tags: ['制度'],
        referenced_by: [],
        score: 3,
        matched_in: ['content'],
        snippet: '差旅报销制度：超过 500 元需审批。',
      }],
      truncated: false,
      domain: 'agent_task',
      epoch: 'agent_task:hash1',
    };
    const state = stubMaterials({ search });
    await renderPage('#materials');

    const searchInput = container!.querySelector<HTMLInputElement>('input[aria-label="搜索资料"]')!;
    act(() => { setInputValue(searchInput, '报销'); });
    await act(async () => { buttonByText('搜索').click(); });
    await flush();

    const searchCall = state.calls.find((call) => call.url.includes('/materials/search'))!;
    expect(searchCall.url).toContain('q=%E6%8A%A5%E9%94%80');
    const list = container!.querySelector('[aria-label="搜索结果"]')!;
    expect(list.textContent).toContain('“报销” 命中 1 条');
    expect(list.textContent).toContain('差旅报销制度：超过 500 元需审批。');

    const hit = list.querySelector<HTMLButtonElement>('.materials-item')!;
    await act(async () => { hit.click(); });
    await flush();
    expect(window.location.hash).toBe('#/materials/mat_0001');
    expect(container!.querySelector('.materials-markdown')).toBeTruthy();

    await act(async () => { buttonByText('清除搜索').click(); });
    expect(container!.querySelector('[aria-label="搜索结果"]')).toBeNull();
    expect(container!.querySelector('[aria-label="资料列表"]')).toBeTruthy();
  });

  it('原料审核工作台 #materials/extracts：五态筛选、合成分 + 三级色标、evidence ⇄ payload 对照与 stale 三处置', async () => {
    const state = stubMaterials();
    await renderPage('#materials/extracts');
    expect(state.calls.some((call) => call.method === 'GET' && call.url.includes('/api/domains/current/extracts'))).toBe(true);
    expect(container!.querySelector('.materials-extracts')).toBeTruthy();
    // 五态筛选
    for (const status of ['raw', 'reviewed', 'adopted', 'discarded', 'stale']) {
      expect(container!.querySelector(`[data-status="${status}"]`)).toBeTruthy();
    }
    const item = container!.querySelector<HTMLElement>('[data-extract-id="ext_0001"]')!;
    expect(item.textContent).toContain('82.5');
    expect(item.querySelector('.materials-extract-label')?.className).toContain('recommend');
    expect(item.textContent).toContain('推荐入库');
    const manualLabel = container!.querySelector('[data-extract-id="ext_0002"] .materials-extract-label');
    expect(manualLabel?.className).toContain('manual');
    expect(container!.querySelector('[data-extract-id="ext_0002"]')?.textContent).toContain('源已变');

    // 点击 stale 原料：evidence 原文 ⇄ payload 左右对照 + 五维明细（含未评）
    const staleItem = container!.querySelector<HTMLElement>('[data-extract-id="ext_0002"]')!;
    await act(async () => { staleItem.click(); });
    await flush();
    const detail = container!.querySelector('.materials-detail')!;
    expect(detail.textContent).toContain('evidence 原文');
    expect(detail.textContent).toContain('payload（结构化字段）');
    expect(detail.textContent).toContain('"nodes"');
    expect(detail.textContent).toContain('流程：申请 → 审批 → 报销。');
    expect(detail.querySelectorAll('[data-dim]').length).toBe(5);
    expect(detail.querySelector('[data-dim="D4"]')?.textContent).toContain('未评');
    expect(detail.textContent).toContain('缺少伴生分');
    // stale 三处置
    expect(buttonByText('重抽覆盖')).toBeTruthy();
    expect(buttonByText('确认仍有效')).toBeTruthy();
    expect(buttonByText('不再适用')).toBeTruthy();
    await act(async () => { buttonByText('确认仍有效').click(); });
    await flush();
    await act(async () => { buttonByText('确认执行').click(); });
    await flush();
    const batchCall = state.calls.find((call) => call.method === 'POST' && call.url.endsWith('/extracts/batch'))!;
    expect(batchCall).toBeTruthy();
    expect(JSON.parse(String(batchCall.init?.body))).toMatchObject({
      extract_ids: ['ext_0002'],
      action: '确认仍有效',
      epoch: 'agent_task:hash1',
    });
    expect(container!.querySelector('.materials-feedback')?.textContent).toContain('确认仍有效');
  });

  it('原料审核工作台：状态筛选请求、批量流转与改判留痕反馈', async () => {
    const state = stubMaterials();
    await renderPage('#materials/extracts');

    await act(async () => {
      (container!.querySelector('[data-status="raw"]') as HTMLButtonElement).click();
    });
    await flush();
    expect(state.calls.some((call) => call.url.includes('/extracts?') && call.url.includes('status=raw'))).toBe(true);
    expect(container!.querySelector('[data-extract-id="ext_0002"]')).toBeNull();

    // 勾选 + 批量通过（带 epoch）
    const checkbox = container!.querySelector<HTMLInputElement>('input[aria-label="选择 ext_0001"]')!;
    await act(async () => { checkbox.click(); });
    await act(async () => { buttonByText('批量采纳').click(); });
    await flush();
    await act(async () => { buttonByText('确认执行').click(); });
    await flush();
    const batch = state.calls.filter((call) => call.method === 'POST' && call.url.endsWith('/extracts/batch')).pop()!;
    expect(JSON.parse(String(batch.init?.body))).toMatchObject({
      extract_ids: ['ext_0001'],
      action: 'adopted',
      human_disposition: '通过',
      epoch: 'agent_task:hash1',
    });
    expect(container!.querySelector('.materials-feedback')?.textContent).toContain('已处理 1 条');

    // 回全部列表、打开推荐条目、填写理由后改判拒绝 → disposition_changed 留痕
    await act(async () => {
      (container!.querySelector('[data-status="all"]') as HTMLButtonElement).click();
    });
    await flush();
    const row = container!.querySelector<HTMLElement>('[data-extract-id="ext_0001"]')!;
    await act(async () => { row.click(); });
    await flush();
    const reasonInput = container!.querySelector<HTMLInputElement>('input[aria-label="处置理由"]')!;
    act(() => { setInputValue(reasonInput, '与现行制度冲突'); });
    await act(async () => { buttonByText('改判丢弃（需理由）').click(); });
    await flush();
    await act(async () => { buttonByText('确认执行').click(); });
    await flush();
    const override = state.calls.filter((call) => call.method === 'POST' && call.url.endsWith('/extracts/batch')).pop()!;
    expect(JSON.parse(String(override.init?.body))).toMatchObject({
      extract_ids: ['ext_0001'],
      action: 'discarded',
      human_disposition: '拒绝',
      reason: '与现行制度冲突',
    });
    expect(container!.querySelector('.materials-feedback')?.textContent).toContain('改判留痕 1 条');
  });

  it('抽取提示词 Web 入口：查看只读契约、编辑、预览、保存与恢复默认', async () => {
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    const state = stubMaterials();
    await renderPage('#materials');
    await act(async () => { buttonByText('提取提示词').click(); });
    await flush();

    const dialog = container!.querySelector<HTMLElement>('[role="dialog"][aria-label="抽取提示词配置"]')!;
    expect(dialog).toBeTruthy();
    expect(dialog.textContent).toContain('框架默认');
    expect([...dialog.querySelectorAll('.materials-prompts-tab')].map((tab) => tab.textContent))
      .toEqual(['说明与分类', '评分指南', '抽取规则', '只读契约', '提示词预览']);
    expect(dialog.querySelector('.materials-prompts-section:not([hidden])')?.textContent)
      .toContain('说明（可改）');
    const firstTab = dialog.querySelector('.materials-prompts-tab')!;
    expect(firstTab.getAttribute('aria-controls')).toBe('prompts-panel-basic');
    expect(dialog.classList.contains('has-config')).toBe(true);
    const panelIds = [...dialog.querySelectorAll('[role="tabpanel"]')].map((panel) => panel.id);
    expect(panelIds).toEqual([
      'prompts-panel-basic', 'prompts-panel-scoring', 'prompts-panel-rules',
      'prompts-panel-contract', 'prompts-panel-preview',
    ]);
    expect(dialog.textContent).toContain('schema（只读）');
    expect(dialog.textContent).toContain('contract（只读）');
    expect(dialog.textContent).toContain('output_format（只读）');
    expect(dialog.querySelector('.materials-prompts-pre')?.textContent).toContain('skeleton_fields');
    expect(dialog.textContent).not.toContain('rule rule');
    expect(dialog.textContent).toContain('规则');

    const desc = dialog.querySelector<HTMLTextAreaElement>('textarea[aria-label="抽取提示词说明"]')!;
    const ruleCategory = dialog.querySelector<HTMLTextAreaElement>('textarea[aria-label="分类要求 rule"]')!;
    const ruleGuide = dialog.querySelector<HTMLTextAreaElement>('textarea[aria-label="抽取规则"]')!;
    const d4 = dialog.querySelector<HTMLTextAreaElement>('textarea[aria-label="评分指南 D4"]')!;
    act(() => { setTextareaValue(desc, '新的抽取目标'); });
    act(() => { setTextareaValue(ruleCategory, '只抽可验证规则'); });
    act(() => { setTextareaValue(ruleGuide, '规则 A\n规则 B'); });
    act(() => { setTextareaValue(d4, '新版通用性说明'); });

    const materialCheck = dialog.querySelector<HTMLInputElement>('input[aria-label="预览资料 mat_0001"]')!;
    await act(async () => { materialCheck.click(); });
    await act(async () => { buttonByText('生成预览').click(); });
    await flush();

    const previewCall = state.calls.find((call) => call.method === 'POST' && call.url.endsWith('/extraction/prompts/preview'))!;
    const previewBody = JSON.parse(String(previewCall.init?.body));
    expect(previewBody.material_ids).toEqual(['mat_0001']);
    expect(previewBody.config).toMatchObject({
      description: '新的抽取目标',
      rules: ['规则 A', '规则 B'],
      category_prompts: { rule: '只抽可验证规则' },
      scoring_guide: { D4: '新版通用性说明' },
    });
    expect(dialog.querySelector('[aria-label="抽取提示词预览结果"]')?.textContent).toContain('新的抽取目标');

    await act(async () => { buttonByText('保存').click(); });
    await flush();
    const saveCall = state.calls.find((call) => call.method === 'PUT' && call.url.endsWith('/extraction/prompts'))!;
    const saveBody = JSON.parse(String(saveCall.init?.body));
    expect(saveBody.epoch).toBe('agent_task:hash1');
    expect(saveBody.config).toMatchObject({
      description: '新的抽取目标',
      rules: ['规则 A', '规则 B'],
    });
    expect(dialog.querySelector('.materials-prompts-notice')?.textContent).toContain('已保存到当前工作区');
    expect(container!.querySelector('.materials-feedback')?.textContent).toContain('抽取提示词已更新');

    await act(async () => { buttonByText('恢复默认').click(); });
    await flush();
    await act(async () => { buttonByText('确认恢复').click(); });
    await flush();
    const resetCall = state.calls.find((call) => call.method === 'DELETE' && call.url.includes('/extraction/prompts'))!;
    expect(resetCall.url).toContain('epoch=agent_task%3Ahash1');
    expect(dialog.querySelector('.materials-prompts-notice')?.textContent).toContain('已恢复默认提示词');
    expect((dialog.querySelector('textarea[aria-label="抽取提示词说明"]') as HTMLTextAreaElement).value).toBe('默认说明');
  });

  it('审核动作先出确认条，取消不发请求（评审 P0）', async () => {
    const state = stubMaterials();
    await renderPage('#materials/extracts');
    await act(async () => { buttonByText('采纳').click(); });
    await flush();
    const postsBefore = state.calls.filter((call) => call.method === 'POST' && call.url.endsWith('/extracts/batch'));
    expect(postsBefore).toHaveLength(0);
    const confirm = container!.querySelector('.materials-confirm')!;
    expect(confirm.textContent).toContain('确认「采纳」');
    await act(async () => { buttonByText('取消').click(); });
    await flush();
    expect(state.calls.filter((call) => call.method === 'POST' && call.url.endsWith('/extracts/batch'))).toHaveLength(0);

    await act(async () => { buttonByText('采纳').click(); });
    await flush();
    await act(async () => { buttonByText('确认执行').click(); });
    await flush();
    expect(state.calls.filter((call) => call.method === 'POST' && call.url.endsWith('/extracts/batch'))).toHaveLength(1);
  });

  it('切换原料清空处置理由；筛选后隐藏勾选被剔除（评审 P0）', async () => {
    stubMaterials();
    await renderPage('#materials/extracts');
    const reasonInput = container!.querySelector<HTMLInputElement>('input[aria-label="处置理由"]')!;
    act(() => { setInputValue(reasonInput, '只针对第一条'); });
    const second = container!.querySelector<HTMLElement>('[data-extract-id="ext_0002"]')!;
    await act(async () => { second.click(); });
    await flush();
    expect(container!.querySelector<HTMLInputElement>('input[aria-label="处置理由"]')!.value).toBe('');

    const checkbox = container!.querySelector<HTMLInputElement>('input[aria-label="选择 ext_0001"]')!;
    await act(async () => { checkbox.click(); });
    await flush();
    expect(container!.querySelector('.materials-extracts-batch')?.textContent).toContain('已选 1 条');
    await act(async () => {
      (container!.querySelector('[data-status="stale"]') as HTMLButtonElement).click();
    });
    await flush();
    expect(container!.querySelector('.materials-extracts-batch')?.textContent).toContain('已选 0 条');
  });

  it('批量动作按所选条目状态收敛，且列表把 reviewed 显示为已审核（评审 P1）', async () => {
    const state = stubMaterials({
      extracts: EXTRACTS.map((item) => (
        item.extract_id === 'ext_0001' ? { ...item, human_disposition: 'reviewed' } : item
      )),
    });
    await renderPage('#materials/extracts');
    expect(container!.querySelector('[data-extract-id="ext_0001"]')?.textContent).toContain('人工：已审核');

    const rawBox = container!.querySelector<HTMLInputElement>('input[aria-label="选择 ext_0001"]')!;
    const staleBox = container!.querySelector<HTMLInputElement>('input[aria-label="选择 ext_0002"]')!;
    await act(async () => { rawBox.click(); });
    await act(async () => { staleBox.click(); });
    await flush();
    // 批量采纳只带尚可采纳的 ext_0001，不含 stale 的 ext_0002
    await act(async () => { buttonByText('批量采纳').click(); });
    await flush();
    const confirm = container!.querySelector('.materials-confirm')!;
    expect(confirm.textContent).toContain('ext_0001');
    expect(confirm.textContent).not.toContain('ext_0002');
    await act(async () => { buttonByText('确认执行').click(); });
    await flush();
    const batch = state.calls.filter((call) => call.method === 'POST' && call.url.endsWith('/extracts/batch')).pop()!;
    expect(JSON.parse(String(batch.init?.body)).extract_ids).toEqual(['ext_0001']);
  });

  it('审核详情动作条常驻，下一条待审可跳转（评审 P1）', async () => {
    stubMaterials({
      extracts: EXTRACTS.map((item) => (
        item.extract_id === 'ext_0002' ? { ...item, status: 'raw', stale_notice: '' } : item
      )),
    });
    await renderPage('#materials/extracts');
    expect(container!.querySelector('.materials-detail-actionbar')?.textContent).toContain('采纳');
    const next = [...container!.querySelectorAll<HTMLButtonElement>('button')]
      .find((button) => button.textContent?.includes('下一条待审'))!;
    await act(async () => { next.click(); });
    await flush();
    expect(container!.querySelector('.materials-extracts-item.active')?.textContent).toContain('ext_0002');
  });

  it('首页徽标深链 #materials?status=failed 按状态筛选并直达转换失败视图（#632）', async () => {
    const state = stubMaterials({ materials: [MAT_CONVERT, MAT_INLINE, MAT_FAILED] });
    await renderPage('#materials?status=failed');

    expect(state.calls.some((call) => call.method === 'GET'
      && call.url === '/api/domains/current/materials?status=failed')).toBe(true);
    const select = container!.querySelector<HTMLSelectElement>('select[aria-label="资料状态筛选"]')!;
    expect(select.value).toBe('failed');
    const items = [...container!.querySelectorAll('.materials-item')];
    expect(items).toHaveLength(1);
    expect(items[0].textContent).toContain('mat_0003');
    // 筛选深链不自动改写成单份资料深链
    expect(window.location.hash).toBe('#materials?status=failed');

    // 切换筛选同步请求与地址栏
    await act(async () => {
      const setter = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value')!.set!;
      setter.call(select, '');
      select.dispatchEvent(new Event('change', { bubbles: true }));
    });
    await flush();
    expect(state.calls.some((call) => call.method === 'GET'
      && call.url === '/api/domains/current/materials')).toBe(true);
    expect(window.location.hash).not.toContain('status=');
    expect(container!.querySelectorAll('.materials-item')).toHaveLength(3);
  });

  it('资料页页头计数与子标题去重，保存后果信息收进「详情」（#648 P1-5）', async () => {
    stubMaterials();
    await renderPage('#materials/mat_0001');

    expect(container!.querySelector('.materials-head h2')?.textContent).toBe('资料库');
    const subtitle = container!.querySelector('.materials-subtitle')?.textContent ?? '';
    expect(subtitle).toContain('2 份资料');
    expect(subtitle).toContain('1 条待审原料');
    const primaryMeta = container!.querySelector('.materials-meta-primary')?.textContent ?? '';
    expect(primaryMeta).toContain('Markdown');
    expect(primaryMeta).toContain('20 字');
    expect(primaryMeta).not.toContain('docx');
    expect(container!.querySelector('.materials-meta-more summary')?.textContent).toBe('详情');
    expect(container!.querySelector('.materials-meta-more')?.textContent).toContain('docx');
    // 标签只有一个保存动作：回车加 chip
    const tagInput = container!.querySelector<HTMLInputElement>('input[aria-label="资料标签"]')!;
    act(() => {
      setInputValue(tagInput, '新增');
      tagInput.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
    });
    expect(container!.querySelector('.materials-tag-chips')?.textContent).toContain('新增');
    expect([...container!.querySelectorAll<HTMLButtonElement>('.materials-tags button[type="submit"]')]
      .map((button) => button.textContent)).toEqual(['保存标签']);
    // 删除收进「更多」菜单
    expect(container!.querySelector('.materials-more')?.textContent).toContain('删除');
  });

  it('原料总数为 0 时给全宽三步空态并隐藏筛选与右栏；筛选为 0 时保留布局并可清除筛选（#648 P1-7）', async () => {
    stubMaterials({ materials: [], extracts: [] });
    await renderPage('#materials/extracts');
    const empty = container!.querySelector('.materials-extracts-empty-full')!;
    expect(empty).toBeTruthy();
    expect(empty.textContent).toContain('上传资料');
    expect(empty.textContent).toContain('智能体抽取');
    expect(empty.textContent).toContain('人工审核');
    expect(empty.querySelector('a')?.textContent).toBe('去资料页上传');
    expect(container!.querySelector('.materials-extracts-head')).toBeNull();
    expect(container!.querySelector('.materials-extracts-detail')).toBeNull();
    expect([...container!.querySelectorAll('button')].some((b) => b.textContent === '提取提示词'))
      .toBe(false);

    act(() => { root!.unmount(); });
    root = createRoot(container!);
    stubMaterials();
    await renderPage('#materials/extracts?status=discarded');
    const filtered = container!.querySelector('.materials-extracts-filtered-empty')!;
    expect(filtered.textContent).toContain('当前筛选无结果');
    expect(container!.querySelector('.materials-extracts-head')).toBeTruthy();
    expect(container!.querySelector('.materials-extracts-detail')).toBeTruthy();
    const clear = [...filtered.querySelectorAll<HTMLButtonElement>('button')]
      .find((button) => button.textContent === '清除筛选')!;
    await act(async () => { clear.click(); });
    await flush();
    expect(window.location.hash).toBe('#/materials/extracts');
    expect(container!.querySelectorAll('[data-extract-id]').length).toBeGreaterThan(0);
  });

  it('首页徽标深链 #materials/extracts?status=raw 直达待审原料筛选（#632）', async () => {
    const state = stubMaterials();
    await renderPage('#materials/extracts?status=raw');

    expect(state.calls.some((call) => call.method === 'GET'
      && call.url.includes('/extracts?') && call.url.includes('status=raw'))).toBe(true);
    const rawBtn = container!.querySelector<HTMLButtonElement>('[data-status="raw"]')!;
    expect(rawBtn.getAttribute('aria-pressed')).toBe('true');
    expect(rawBtn.classList.contains('active')).toBe(true);
    expect(container!.querySelector('[data-extract-id="ext_0002"]')).toBeNull();
  });

  it('#686 资料页「引用到建域项目」：选择项目后复制只读快照并反馈', async () => {
    const state = stubMaterials({
      projects: [
        { id: 'proj_ref', name: '资料引用项目', package_name: 'ref_pkg', status: 'brief_ready', archived: false },
        { id: 'proj_arch', name: '已归档项目', package_name: 'arch', status: 'archived', archived: true },
      ],
    });
    await renderPage('#materials/mat_0001');
    const btn = [...container!.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim() === '引用到建域项目')!;
    expect(btn).toBeTruthy();
    await act(async () => { btn.click(); });
    await flush();
    const modal = container!.querySelector<HTMLElement>('[aria-label="引用到建域项目"]')!;
    expect(modal).toBeTruthy();
    const select = modal.querySelector<HTMLSelectElement>('select[aria-label="目标建域项目"]')!;
    expect([...select.options].map((o) => o.textContent)).toEqual(['资料引用项目（ref_pkg）']);
    const confirm = [...modal.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.includes('确认引用'))!;
    await act(async () => { confirm.click(); });
    await flush();
    const call = state.calls.find((c) => c.method === 'POST' && c.url.endsWith('/api/domain-projects/proj_ref/materials/from-domain'))!;
    expect(call).toBeTruthy();
    const body = JSON.parse(String(call.init?.body || '{}'));
    expect(body).toEqual({ domain: 'agent_task', material_ids: ['mat_0001'] });
    expect(container!.querySelector('.materials-feedback')?.textContent).toContain('已引用到建域项目「资料引用项目」');
    expect(container!.querySelector('[aria-label="引用到建域项目"]')).toBeNull();
  });

  it('#686 没有建域项目时引用弹窗给出新建入口', async () => {
    stubMaterials({ projects: [] });
    await renderPage('#materials/mat_0001');
    const btn = [...container!.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim() === '引用到建域项目')!;
    await act(async () => { btn.click(); });
    await flush();
    const modal = container!.querySelector<HTMLElement>('[aria-label="引用到建域项目"]')!;
    expect(modal.textContent).toContain('还没有可用的建域项目');
    expect(modal.querySelector('a[href="#/domains/projects"]')).toBeTruthy();
  });
})

