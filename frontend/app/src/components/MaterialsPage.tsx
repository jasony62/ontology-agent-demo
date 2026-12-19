import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { marked } from 'marked';
import { api, ApiError } from '../api/client';
import { formatLocalTime, formatRelativeTime } from '../lib/time';
import type {
  DomainProjectSummary,
  MaterialItem,
  MaterialReadResponse,
  MaterialSearchResponse,
} from '../api/client';
import ExtractionWorkbench from './ExtractionWorkbench';
import ExtractionPromptsModal from './ExtractionPromptsModal';
import PageHeader from './PageHeader';
import ViewTabs from './ViewTabs';
import { useDialogA11y } from '../lib/useDialogA11y';
import { canonicalizeHash, navigate, routeHash } from '../lib/routes';
import { displayDomain } from '../lib/format';

/**
 * 资料页（#622）：领域包 `materials/` 资产的第四页签。
 *
 * - `#materials` 进入资料列表；`#materials/{file_id}` 深链直接打开被引资料
 *   （建议详情里的素材引用就是这条链接）；
 * - `#materials/extracts` 二级视图是原料审核工作台（#623 E11 / #624）：
 *   五态筛选、合成分排序 + 三级色标、evidence 原文 ⇄ payload 左右对照、
 *   批量流转、stale 三处置与改判；
 * - convert 轨默认用 marked 渲染 Markdown 预览，可切到源码；
 *   inline 轨直接等宽显示 raw 原文（与上传原件逐字一致）；
 * - 上传 / 删除 / 改标签 / 重转是人工写操作，MCP 只有只读三工具；
 * - 写操作带当前领域 epoch，领域切换后旧 epoch 的写请求返回 409，
 *   页面提示当前领域名并刷新当前领域资料。
 */

type Feedback = { kind: 'ok' | 'error'; text: string };
type ViewMode = 'rendered' | 'source';
type PageView = 'materials' | 'extracts';

const STATUS_LABELS: Record<string, string> = {
  native: '原文直读',
  converted: '已转换',
  failed: '转换失败',
};

const STATUS_FILTERS: Array<{ value: string; label: string }> = [
  { value: '', label: '全部状态' },
  { value: 'native', label: '原文直读' },
  { value: 'converted', label: '已转换' },
  { value: 'failed', label: '转换失败' },
];

function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

function statusLabel(status: string): string {
  return STATUS_LABELS[status] ?? status;
}

function canonicalMaterialsHash(): string {
  const raw = String(window.location.hash || '');
  const canonical = canonicalizeHash(raw);
  return canonical.startsWith('#/materials') ? canonical : '#/materials';
}

function parsePageView(): PageView {
  const canonical = canonicalMaterialsHash();
  if (canonical.startsWith('#/materials/extracts')) return 'extracts';
  return 'materials';
}

function parseMaterialHash(): string {
  const canonical = canonicalMaterialsHash();
  const path = canonical.slice(1).split('?')[0];
  if (!path.startsWith('/materials/')) return '';
  const segment = path.slice('/materials/'.length);
  if (!segment) return '';
  try {
    const value = decodeURIComponent(segment).trim();
    return value === 'extracts' ? '' : value;
  } catch {
    return segment === 'extracts' ? '' : segment;
  }
}

function materialHash(fileId: string): string {
  return fileId ? routeHash(`/materials/${encodeURIComponent(fileId)}`) : routeHash('/materials');
}

/** #632：首页徽标「资料转换失败」深链 `#/materials?status=failed` 的状态筛选。 */
function parseMaterialStatus(): string {
  const canonical = canonicalMaterialsHash();
  if (canonical.startsWith('#/materials/extracts')) return '';
  const queryIndex = canonical.indexOf('?');
  if (queryIndex < 0) return '';
  const status = new URLSearchParams(canonical.slice(queryIndex + 1)).get('status') || '';
  return STATUS_FILTERS.some((item) => item.value === status) ? status : '';
}

function materialsStatusHash(status: string): string {
  return routeHash('/materials', { status });
}

function errorDetail(err: unknown): Record<string, unknown> {
  if (err instanceof ApiError && err.detail && typeof err.detail === 'object') {
    return err.detail as Record<string, unknown>;
  }
  return {};
}

function describeError(err: unknown): string {
  if (err instanceof ApiError) {
    const detail = errorDetail(err);
    if (err.code === 'EPOCH_MISMATCH' || detail.code === 'EPOCH_MISMATCH') {
      const current = String(detail.current_domain || detail.domain || '当前领域');
      return `领域已切换为 ${current}，旧领域的资料页已失效；已刷新当前领域资料，请重试。`;
    }
    return err.message;
  }
  return err instanceof Error ? err.message : String(err);
}

/** 本地 Markdown 渲染：去掉脚本与事件属性，避免上传文档带入可执行内容。 */
function renderMarkdown(source: string): string {
  let raw = '';
  try {
    const parsed = marked.parse(source, { async: false, gfm: true });
    raw = typeof parsed === 'string' ? parsed : '';
  } catch {
    return '';
  }
  try {
    const doc = new DOMParser().parseFromString(raw, 'text/html');
    doc.querySelectorAll('script, style, iframe, object, embed').forEach((node) => node.remove());
    doc.querySelectorAll('*').forEach((node) => {
      for (const attr of Array.from(node.attributes)) {
        const name = attr.name.toLowerCase();
        if (name.startsWith('on')) node.removeAttribute(attr.name);
        if ((name === 'href' || name === 'src') && /^\s*javascript:/i.test(attr.value)) {
          node.removeAttribute(attr.name);
        }
      }
    });
    return doc.body.innerHTML;
  } catch {
    return raw;
  }
}

export default function MaterialsPage({ domainName, domainId }: { domainName?: string; domainId?: string } = {}) {
  const [items, setItems] = useState<MaterialItem[]>([]);
  const [domain, setDomain] = useState('');
  const [epoch, setEpoch] = useState('');
  const [listLoading, setListLoading] = useState(true);
  const [listError, setListError] = useState('');
  const [pendingExtracts, setPendingExtracts] = useState(0);
  const [extractsTotal, setExtractsTotal] = useState<number | null>(null);
  const [view, setView] = useState<PageView>(() => parsePageView());
  const [selectedId, setSelectedId] = useState<string>(() => parseMaterialHash());
  const [statusFilter, setStatusFilter] = useState<string>(() => parseMaterialStatus());
  const [feedback, setFeedback] = useState<Feedback | null>(null);
  const [promptsOpen, setPromptsOpen] = useState(false);

  const [query, setQuery] = useState('');
  const [searching, setSearching] = useState(false);
  const [searchResult, setSearchResult] = useState<MaterialSearchResponse | null>(null);
  const [searchError, setSearchError] = useState('');

  const [uploadFile, setUploadFile] = useState<File | null>(null);
  const [uploadTags, setUploadTags] = useState('');
  const [uploading, setUploading] = useState(false);
  const [uploadOpen, setUploadOpen] = useState(false);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const uploadDialogRef = useDialogA11y(() => setUploadOpen(false), uploadOpen);
  // #686：引用到建域项目（复制只读快照到 DomainProject.input/materials）
  const [referenceOpen, setReferenceOpen] = useState(false);
  const [referenceProjects, setReferenceProjects] = useState<DomainProjectSummary[]>([]);
  const [referenceLoading, setReferenceLoading] = useState(false);
  const [referenceError, setReferenceError] = useState('');
  const [referenceProjectId, setReferenceProjectId] = useState('');
  const [referencing, setReferencing] = useState(false);
  const referenceDialogRef = useDialogA11y(() => setReferenceOpen(false), referenceOpen);

  const [busyAction, setBusyAction] = useState<'' | 'delete' | 'tags' | 'convert'>('');
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  const [tagDraft, setTagDraft] = useState<string[]>([]);
  const [tagInput, setTagInput] = useState('');
  const [tagEditIndex, setTagEditIndex] = useState<number | null>(null);

  const [content, setContent] = useState<MaterialReadResponse | null>(null);
  const [contentLoading, setContentLoading] = useState(false);
  const [contentError, setContentError] = useState('');
  const [contentRev, setContentRev] = useState(0);
  const [viewMode, setViewMode] = useState<ViewMode>('rendered');

  const loadList = useCallback(async () => {
    setListLoading(true);
    setListError('');
    try {
      const res = await api.materialsList({ status: statusFilter });
      const list = res.materials ?? [];
      setItems(list);
      setDomain(res.domain || '');
      setEpoch(res.epoch || '');
      if (list.length > 0 && !parseMaterialHash() && window.innerWidth > 900) {
        setSelectedId(list[0].file_id);
        // 带状态筛选深链时保留 `?status=`，不把筛选视图改写成单份资料深链
        if (!statusFilter) {
          window.history.replaceState(null, '', materialHash(list[0].file_id));
        }
      }
    } catch (err) {
      setListError(describeError(err));
    } finally {
      setListLoading(false);
    }
  }, [statusFilter]);

  useEffect(() => {
    if (view === 'materials') void loadList();
  }, [loadList, view]);

  // 页头「M 条待审原料」：静默读取待审计数，失败不打扰资料阅读。
  useEffect(() => {
    if (view !== 'materials') return;
    let alive = true;
    api.extractsList({ status: 'raw' })
      .then((res) => {
        if (!alive) return;
        const fromCounts = res.status_counts?.raw;
        setPendingExtracts(
          typeof fromCounts === 'number'
            ? fromCounts
            : (res.extracts ?? []).filter((item) => item.status === 'raw').length,
        );
      })
      .catch(() => { /* 计数取不到时不显示错误，保持上一次值 */ });
    return () => { alive = false; };
  }, [view, listLoading, contentRev]);

  // #materials/{file_id} 与 #materials/extracts 深链：冷启动由初始 state 解析；
  // 页内点击建议里的深链 / 视图切换走 hashchange 或本地切换。
  useEffect(() => {
    const onHashChange = () => {
      const canonical = canonicalizeHash(String(window.location.hash || ''));
      if (!canonical.startsWith('#/materials')) return;
      const nextView = parsePageView();
      setView(nextView);
      setStatusFilter(nextView === 'extracts' ? '' : parseMaterialStatus());
      setSelectedId(nextView === 'extracts' ? '' : parseMaterialHash());
      setConfirmDeleteId(null);
      setFeedback(null);
    };
    window.addEventListener('hashchange', onHashChange);
    return () => window.removeEventListener('hashchange', onHashChange);
  }, []);

  const changeStatusFilter = useCallback((next: string) => {
    setStatusFilter(next);
    setSelectedId('');
    setContent(null);
    setContentError('');
    const nextHash = materialsStatusHash(next);
    if (window.location.hash !== nextHash) {
      navigate(nextHash, { replace: true });
    }
  }, []);

  const switchView = useCallback((next: PageView) => {
    setView(next);
    setConfirmDeleteId(null);
    setFeedback(null);
    if (next === 'extracts') {
      setSelectedId('');
      setContent(null);
      setContentError('');
      const nextHash = routeHash('/materials/extracts');
      if (window.location.hash !== nextHash) {
        navigate(nextHash);
      }
      return;
    }
    setSelectedId(parseMaterialHash());
    const nextHash = materialHash(parseMaterialHash());
    if (window.location.hash !== nextHash) {
      navigate(nextHash);
    }
  }, []);

  const selectMaterial = useCallback((fileId: string) => {
    setView('materials');
    setSelectedId(fileId);
    setConfirmDeleteId(null);
    setFeedback(null);
    const nextHash = materialHash(fileId);
    if (window.location.hash !== nextHash) {
      navigate(nextHash);
    }
  }, []);

  useEffect(() => {
    setViewMode('rendered');
    setContentError('');
    if (!selectedId) {
      setContent(null);
      setContentLoading(false);
      return;
    }
    let alive = true;
    setContentLoading(true);
    api.materialsContent(selectedId)
      .then((data) => {
        if (!alive) return;
        setContent(data);
      })
      .catch((err) => {
        if (!alive) return;
        setContent(null);
        const detail = errorDetail(err);
        if (err instanceof ApiError && detail.code === 'NOT_FOUND') {
          setContentError(`资料不存在：${selectedId}（可能已被删除，或不在当前领域）。`);
        } else {
          setContentError(describeError(err));
        }
      })
      .finally(() => {
        if (alive) setContentLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [selectedId, contentRev]);

  const selectedFromList = useMemo(
    () => items.find((item) => item.file_id === selectedId) ?? null,
    [items, selectedId],
  );
  const active: MaterialItem | null = selectedFromList ?? content?.material ?? null;
  const activeTagsKey = active ? active.tags.join('\u0000') : '';

  useEffect(() => {
    setTagDraft(activeTagsKey ? activeTagsKey.split('\u0000') : []);
    setTagInput('');
    setTagEditIndex(null);
  }, [selectedId, activeTagsKey]);

  const reportError = useCallback(async (err: unknown) => {
    setFeedback({ kind: 'error', text: describeError(err) });
    if (err instanceof ApiError && err.code === 'EPOCH_MISMATCH') {
      setSelectedId('');
      setContent(null);
      setContentError('');
      setConfirmDeleteId(null);
      window.history.replaceState(null, '', routeHash('/materials'));
      await loadList();
    }
  }, [loadList]);

  const runSearch = async (event: FormEvent) => {
    event.preventDefault();
    const q = query.trim();
    setSearchError('');
    if (!q) {
      setSearchResult(null);
      return;
    }
    setSearching(true);
    try {
      const res = await api.materialsSearch(q);
      setSearchResult(res);
    } catch (err) {
      setSearchError(describeError(err));
    } finally {
      setSearching(false);
    }
  };

  const clearSearch = () => {
    setQuery('');
    setSearchResult(null);
    setSearchError('');
  };

  const handleUpload = async (event: FormEvent) => {
    event.preventDefault();
    if (!uploadFile) {
      setFeedback({ kind: 'error', text: '请先选择要上传的文件。' });
      return;
    }
    if (uploadFile.size === 0) {
      setFeedback({ kind: 'error', text: '文件为空，无法上传；请检查原件后重试。' });
      return;
    }
    setUploading(true);
    setUploadOpen(false);
    setFeedback(null);
    try {
      const res = await api.materialsUpload(uploadFile, {
        tags: uploadTags.trim(),
        epoch,
      });
      await loadList();
      setUploadFile(null);
      setUploadTags('');
      if (fileInputRef.current) fileInputRef.current.value = '';
      if (res.material.file_id === selectedId) {
        setContentRev((value) => value + 1);
      } else {
        selectMaterial(res.material.file_id);
      }
      setFeedback({
        kind: 'ok',
        text: res.duplicate
          ? `已存在相同文件（sha256 幂等命中）：${res.material.file_id}`
          : `已上传：${res.material.file_id}（${statusLabel(res.material.convert_status)}）`,
      });
    } catch (err) {
      const detail = errorDetail(err);
      const failedId = typeof detail.file_id === 'string' ? detail.file_id : '';
      if (err instanceof ApiError && err.code === 'CONVERSION_FAILED' && failedId) {
        await loadList();
        selectMaterial(failedId);
      }
      await reportError(err);
    } finally {
      setUploading(false);
    }
  };

  const handleDelete = async (fileId: string) => {
    setBusyAction('delete');
    setFeedback(null);
    try {
      await api.materialsDelete(fileId, epoch);
      setConfirmDeleteId(null);
      await loadList();
      if (selectedId === fileId) {
        setSelectedId('');
        setContent(null);
        window.history.replaceState(null, '', routeHash('/materials'));
      }
      setFeedback({ kind: 'ok', text: `已删除 ${fileId}。` });
    } catch (err) {
      await reportError(err);
    } finally {
      setBusyAction('');
    }
  };

  const normalizeTagList = (raw: string[]): string[] => {
    const seen = new Set<string>();
    const out: string[] = [];
    for (const item of raw) {
      for (const part of item.split(/[,，]/)) {
        const tag = part.trim();
        if (!tag || seen.has(tag)) continue;
        seen.add(tag);
        out.push(tag);
      }
    }
    return out;
  };

  const commitTagInput = () => {
    const incoming = normalizeTagList([tagInput]);
    if (incoming.length === 0) return;
    setTagDraft((current) => {
      if (tagEditIndex !== null && tagEditIndex >= 0 && tagEditIndex < current.length) {
        const next = current.slice();
        next.splice(tagEditIndex, 1, incoming[0]);
        return normalizeTagList([...next, ...incoming.slice(1)]);
      }
      return normalizeTagList([...current, ...incoming]);
    });
    setTagInput('');
    setTagEditIndex(null);
  };

  const removeTag = (index: number) => {
    setTagDraft((current) => current.filter((_, i) => i !== index));
    setTagEditIndex((current) => (current === null ? null : current === index ? null : current > index ? current - 1 : current));
  };

  const editTag = (index: number) => {
    setTagDraft((current) => {
      const value = current[index];
      if (typeof value === 'string') {
        setTagInput(value);
        setTagEditIndex(index);
      }
      return current;
    });
  };

  const handleSaveTags = async (event: FormEvent) => {
    event.preventDefault();
    if (!selectedId) return;
    // 输入框里尚未回车的标签也一并算入保存，不丢用户刚敲的内容。
    const tags = normalizeTagList([...tagDraft, tagInput]);
    setBusyAction('tags');
    setFeedback(null);
    try {
      await api.materialsUpdateTags(selectedId, tags, epoch);
      await loadList();
      setTagInput('');
      setTagEditIndex(null);
      setFeedback({ kind: 'ok', text: `已更新 ${selectedId} 的标签。` });
    } catch (err) {
      await reportError(err);
    } finally {
      setBusyAction('');
    }
  };

  const handleConvert = async (fileId: string) => {
    setBusyAction('convert');
    setFeedback(null);
    try {
      const res = await api.materialsConvert(fileId, epoch, true);
      await loadList();
      setContentRev((value) => value + 1);
      setFeedback({
        kind: 'ok',
        text: res.unchanged ? `${fileId} 无需重转。` : `已重新转换 ${fileId}。`,
      });
    } catch (err) {
      await loadList();
      setContentRev((value) => value + 1);
      await reportError(err);
    } finally {
      setBusyAction('');
    }
  };

  const openReferenceModal = async () => {
    if (!selectedId) return;
    setReferenceOpen(true);
    setReferenceLoading(true);
    setReferenceError('');
    try {
      const data = await api.domainProjects(true);
      const projects = (data.projects || []).filter((item) => !item.archived);
      setReferenceProjects(projects);
      setReferenceProjectId((current) => current || projects[0]?.id || '');
    } catch (err) {
      setReferenceProjects([]);
      setReferenceError(err instanceof Error ? err.message : String(err));
    } finally {
      setReferenceLoading(false);
    }
  };

  const handleReferenceToProject = async () => {
    const sourceDomain = domain || domainId || '';
    if (!selectedId || !referenceProjectId) return;
    if (!sourceDomain) {
      setReferenceError('当前资料没有可识别的来源领域，无法复制快照。');
      return;
    }
    setReferencing(true);
    setReferenceError('');
    try {
      const res = await api.copyProjectMaterialsFromDomain(referenceProjectId, sourceDomain, [selectedId]);
      const copiedId = res.copied[0]?.material_id || '';
      const projectName = referenceProjects.find((item) => item.id === referenceProjectId)?.name || referenceProjectId;
      setFeedback({
        kind: 'ok',
        text: `已引用到建域项目「${projectName}」：${selectedId}${copiedId ? ` → ${copiedId}（只读快照）` : ''}`,
      });
      setReferenceOpen(false);
    } catch (err) {
      setReferenceError(err instanceof Error ? err.message : String(err));
    } finally {
      setReferencing(false);
    }
  };

  const track = active?.track || content?.track || '';
  const isMarkdown = track === 'convert'
    || active?.format === 'md'
    || active?.ext === 'md'
    || active?.ext === 'markdown'
    || content?.source === 'md';
  const renderedHtml = useMemo(() => {
    if (!content || content.content_base64) return '';
    if (!isMarkdown) return '';
    if (viewMode !== 'rendered') return '';
    return renderMarkdown(content.content);
  }, [content, isMarkdown, viewMode]);
  const busy = busyAction !== '' || uploading;
  const currentDomainId = domain || domainId || '';
  const currentDomainName = domainName && currentDomainId === domainId ? domainName : undefined;
  const hasMaterials = view === 'extracts' ? (extractsTotal ?? 0) > 0 : items.length > 0;

  return (
    <section className="materials-page" aria-label="资料管理">
      <PageHeader
        className="materials-head"
        title={view === 'extracts' ? '原料审核' : '资料库'}
        domainName={domainName || currentDomainId}
        breadcrumbs={view === 'extracts'
          ? [{ label: '资料', hash: '#/materials' }, { label: '原料审核' }]
          : selectedId
            ? [{ label: '资料', hash: '#/materials' }, { label: selectedId }]
            : [{ label: '资料' }]}
        subtitle={view === 'extracts' ? (
          <span className="materials-subtitle">
            可批量采纳、退回或改判。
            {' '}
            <details className="materials-help">
              <summary aria-label="原料审核术语说明" title="术语说明">?</summary>
              <div className="materials-help-pop">
                <p><b>evidence</b>：原料的原文证据摘录，用来在来源资料中定位依据。</p>
                <p><b>payload</b>：抽取出的结构化字段内容。</p>
                <p><b>门禁</b>：必须先通过的检查；这里标签只做排序预填，不是门禁。</p>
                <p><b>留痕</b>：人工处置会写入事件，便于追溯。</p>
                <p><b>disposition_changed</b>：人工结论与机器建议不一致时记下的改判标记。</p>
              </div>
            </details>
          </span>
        ) : (
          <span className="materials-subtitle">
            当前领域 <code>{displayDomain(currentDomainId, currentDomainName)}</code> ·{' '}
            {items.length} 份资料 · {pendingExtracts} 条待审原料
            {' '}
            <details className="materials-help">
              <summary aria-label="资料页说明" title="资料页说明">?</summary>
              <div className="materials-help-pop">
                <p>上传 / 删除仅人工操作，智能体经 MCP 只读。</p>
                <p>
                  只读工具：<code>materials_list</code> / <code>materials_read</code> /{' '}
                  <code>materials_search</code>。
                </p>
              </div>
            </details>
          </span>
        )}
        actions={(
          <>
            {view === 'materials' && (
              <button
                type="button"
                className="btn"
                onClick={() => setUploadOpen(true)}
              >
                上传资料
              </button>
            )}
            {hasMaterials && (
              <button
                type="button"
                className="btn secondary"
                onClick={() => setPromptsOpen(true)}
              >
                提取提示词
              </button>
            )}
            {view === 'materials' && (
              <button
                type="button"
                className="btn secondary"
                onClick={() => void loadList()}
                disabled={listLoading}
              >
                刷新
              </button>
            )}
          </>
        )}
      />
      <ViewTabs
        className="materials-subview-toggle"
        idPrefix="materials-view"
        ariaLabel="资料视图切换"
        active={view === 'extracts' ? 'materials-extracts' : 'materials'}
        onSelect={(key) => switchView(key === 'materials-extracts' ? 'extracts' : 'materials')}
        items={[
          { key: 'materials', label: '资料' },
          { key: 'materials-extracts', label: '原料审核' },
        ]}
      />

      {feedback && (
        <div
          className={`materials-feedback${feedback.kind === 'error' ? ' error' : ''}`}
          role={feedback.kind === 'error' ? 'alert' : 'status'}
        >
          <span>{feedback.text}</span>
          <button
            type="button"
            aria-label="关闭提示"
            title="关闭提示"
            onClick={() => setFeedback(null)}
          >
            ×
          </button>
        </div>
      )}

      {promptsOpen && (
        <ExtractionPromptsModal
          epoch={epoch}
          onClose={() => setPromptsOpen(false)}
          onSaved={(saved) => {
            if (saved.epoch) setEpoch(saved.epoch);
            if (saved.domain) setDomain(saved.domain);
            setFeedback({
              kind: 'ok',
              text: `抽取提示词已更新（来源：${saved.source || 'workspace'}）。`,
            });
          }}
        />
      )}

      {view === 'extracts' ? (
        <ExtractionWorkbench onTotalChange={setExtractsTotal} />
      ) : (
      <div className={`materials-layout${selectedId ? ' has-selection' : ''}`}>
        <aside className="materials-side panel">
          <label className="field materials-status-filter">
            <span className="field-label">转换状态</span>
            <select
              aria-label="资料状态筛选"
              value={statusFilter}
              onChange={(event) => changeStatusFilter(event.target.value)}
            >
              {STATUS_FILTERS.map((item) => (
                <option key={item.value} value={item.value}>{item.label}</option>
              ))}
            </select>
          </label>
          <form className="materials-search" onSubmit={runSearch}>
            <input
              aria-label="搜索资料"
              placeholder="搜索编号 / 文件名 / 标签 / 正文"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
            />
            <button className="btn" type="submit" disabled={searching}>
              {searching ? '搜索中…' : '搜索'}
            </button>
            {searchResult && (
              <button type="button" className="btn link" onClick={clearSearch}>
                清除搜索
              </button>
            )}
          </form>
          {searchError && <div className="materials-error" role="alert">{searchError}</div>}

          {searchResult ? (
            <div className="materials-list" aria-label="搜索结果">
              <p className="materials-meta">
                “{searchResult.query}” 命中 {searchResult.count} 条
                {searchResult.truncated ? '（已截断）' : ''}
              </p>
              {searchResult.materials.length === 0 ? (
                <p className="materials-empty">没有匹配的资料。</p>
              ) : searchResult.materials.map((hit) => (
                <button
                  key={hit.file_id}
                  type="button"
                  className={`materials-item${selectedId === hit.file_id ? ' active' : ''}`}
                  onClick={() => selectMaterial(hit.file_id)}
                >
                  <span className="materials-item-title">
                    <span>{hit.filename || hit.file_id}</span>
                  </span>
                  <span className="materials-item-meta">
                    <code>{hit.file_id}</code>
                  </span>
                  <span className="materials-item-badges">
                    <span className="materials-badge">{hit.format}</span>
                    <span className="materials-badge">{hit.track === 'inline' ? 'inline 直读' : 'convert 转码'}</span>
                    <span className={`materials-badge ${hit.convert_status}`}>
                      {statusLabel(hit.convert_status)}
                    </span>
                  </span>
                  {hit.snippet && <span className="materials-snippet">{hit.snippet}</span>}
                </button>
              ))}
            </div>
          ) : (
            <div className="materials-list" aria-label="资料列表">
              {listLoading && items.length === 0 && (
                <p className="materials-muted">正在读取资料台账…</p>
              )}
              {listError && (
                <div className="materials-error" role="alert">
                  {listError}
                  <button type="button" className="btn link" onClick={() => void loadList()}>
                    重试
                  </button>
                </div>
              )}
              {!listLoading && !listError && items.length === 0 && (
                <>
                  <p className="materials-empty">
                    还没有资料。上传业务文档后，智能体就能经 MCP 检索并引用。
                  </p>
                  <button
                    type="button"
                    className="btn"
                    onClick={() => setUploadOpen(true)}
                  >
                    上传第一份资料
                  </button>
                </>
              )}
              {items.map((item) => (
                <div key={item.file_id} className={`materials-item-row${selectedId === item.file_id ? ' active' : ''}`}>
                  <button
                    type="button"
                    className={`materials-item${selectedId === item.file_id ? ' active' : ''}`}
                    onClick={() => selectMaterial(item.file_id)}
                  >
                    <span className="materials-item-title">
                      <span>{item.filename || item.file_id}</span>
                    </span>
                    <span className="materials-item-badges">
                      <span className="materials-badge">{item.format}</span>
                      <span className="materials-badge">
                        {item.track === 'inline' ? 'inline 直读' : 'convert 转码'}
                      </span>
                      {item.convert_status !== 'native' && (
                        <span className={`materials-badge ${item.convert_status}`}>
                          {statusLabel(item.convert_status)}
                        </span>
                      )}
                    </span>
                    <span className="materials-item-meta">
                      <code>{item.file_id}</code> · {item.chars} 字 · {item.tags.length ? item.tags.join('、') : '无标签'}
                      {item.referenced_by.length > 0 ? ` · 被引用 ${item.referenced_by.length}` : ''}
                    </span>
                  </button>
                  {item.convert_status === 'failed' && (
                    <div className="materials-item-actions">
                      <button
                        type="button"
                        className="btn link materials-retry"
                        disabled={busy}
                        onClick={() => void handleConvert(item.file_id)}
                      >
                        {busyAction === 'convert' ? '转换中…' : '重试转换'}
                      </button>
                      <button
                        type="button"
                        className="btn link materials-view-reason"
                        onClick={() => selectMaterial(item.file_id)}
                      >
                        查看原因
                      </button>
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}

        </aside>

        <section className="materials-detail panel" aria-label="资料详情">
          {!selectedId ? (
            <p className="materials-empty">
              {items.length === 0
                ? '还没有资料。用页头上方「上传资料」按钮上传第一份业务文档，智能体就能经 MCP 检索和引用。'
                : '从左侧选择一份资料查看正文。'}
            </p>
          ) : (
            <>
              <header className="materials-detail-head">
                <div>
                  <button
                    type="button"
                    className="btn link materials-back"
                    onClick={() => selectMaterial('')}
                  >
                    ← 返回列表
                  </button>
                  <h3>
                    {active ? active.filename || selectedId : selectedId}
                  </h3>
                  {active && (
                    <>
                      <p className="materials-meta materials-meta-primary">
                        <code>{selectedId}</code> · {isMarkdown ? 'Markdown' : active.format} ·{' '}
                        {active.chars.toLocaleString('en-US')} 字
                        {typeof active.size === 'number' ? ` · ${formatSize(active.size)}` : ''}
                        {active.created_at ? ` · 上传于 ${formatRelativeTime(active.created_at)}` : ''}
                      </p>
                      <details className="materials-meta-more">
                        <summary>详情</summary>
                        <div className="materials-meta-detail">
                          <span>
                            {active.format} · {active.track === 'inline' ? 'inline 直读轨' : 'convert 转码轨'} ·{' '}
                            {statusLabel(active.convert_status)}
                          </span>
                          {active.created_at && (
                            <span>上传时间：{formatLocalTime(active.created_at)}</span>
                          )}
                          {active.sha256 && (
                            <span className="materials-sha" title={active.sha256}>
                              sha256 {active.sha256.slice(0, 12)}…
                            </span>
                          )}
                          {active.tags.length > 0 && (
                            <span>标签：{active.tags.join('、')}</span>
                          )}
                          {active.note && <span>{active.note}</span>}
                        </div>
                      </details>
                    </>
                  )}
                </div>
                <div className="materials-detail-actions">
                  {selectedId && (
                    <button
                      type="button"
                      className="btn secondary"
                      disabled={busy}
                      onClick={() => void openReferenceModal()}
                    >
                      引用到建域项目
                    </button>
                  )}
                  {active?.track === 'convert' && (
                    <button
                      type="button"
                      className="btn secondary"
                      disabled={busy}
                      onClick={() => void handleConvert(active.file_id)}
                    >
                      {busyAction === 'convert'
                        ? '转换中…'
                        : active.convert_status === 'failed' ? '重试转换' : '重新转换'}
                    </button>
                  )}
                  <details className="materials-more">
                    <summary
                      className="btn secondary materials-more-toggle"
                      aria-label={`更多操作：${selectedId}`}
                    >
                      更多
                    </summary>
                    <div className="materials-more-menu">
                      {confirmDeleteId === selectedId ? (
                        <>
                          <button
                            type="button"
                            className="btn danger"
                            disabled={busy}
                            onClick={() => void handleDelete(selectedId)}
                          >
                            {busyAction === 'delete' ? '删除中…' : '确认删除'}
                          </button>
                          <button
                            type="button"
                            className="btn secondary"
                            disabled={busyAction === 'delete'}
                            onClick={() => setConfirmDeleteId(null)}
                          >
                            取消
                          </button>
                        </>
                      ) : (
                        <button
                          type="button"
                          className="btn ghost danger-text"
                          disabled={busy}
                          onClick={() => setConfirmDeleteId(selectedId)}
                        >
                          删除
                        </button>
                      )}
                    </div>
                  </details>
                </div>
              </header>
              {active && (
                <form className="materials-tags tags-chip-editor" onSubmit={handleSaveTags}>
                  <span className="field-label">标签</span>
                  <div className="materials-tag-chips" aria-label="资料标签列表">
                    {tagDraft.map((tag, index) => (
                      <span key={`${tag}-${index}`} className="materials-tag-chip">
                        <span>{tag}</span>
                        <button
                          type="button"
                          className="materials-tag-chip-btn"
                          aria-label={`编辑标签 ${tag}`}
                          title="编辑"
                          onClick={() => editTag(index)}
                        >
                          ✎
                        </button>
                        <button
                          type="button"
                          className="materials-tag-chip-btn"
                          aria-label={`删除标签 ${tag}`}
                          title="删除"
                          onClick={() => removeTag(index)}
                        >
                          ×
                        </button>
                      </span>
                    ))}
                    {tagDraft.length === 0 && <span className="materials-muted">暂无标签</span>}
                  </div>
                  <div className="materials-tag-input-row">
                    <input
                      aria-label="资料标签"
                      placeholder={tagEditIndex !== null ? '修改标签后回车' : '输入标签后回车添加'}
                      value={tagInput}
                      onChange={(event) => setTagInput(event.target.value)}
                      onKeyDown={(event) => {
                        if (event.key === 'Enter' || event.key === ',' || event.key === '，') {
                          event.preventDefault();
                          commitTagInput();
                        }
                      }}
                    />
                    <button
                      type="submit"
                      className="btn secondary"
                      disabled={busy}
                    >
                      {busyAction === 'tags' ? '保存中…' : '保存标签'}
                    </button>
                  </div>
                </form>
              )}
              {confirmDeleteId === selectedId && active && active.referenced_by.length > 0 && (
                <div className="materials-delete-warn" role="alert">
                  这份资料被 {active.referenced_by.length} 条建议引用：
                  {active.referenced_by.map((id) => (
                    <code key={id} className="materials-ref-id">{id}</code>
                  ))}
                  ；删除后这些引用会失效。
                </div>
              )}

              {active?.convert_status === 'failed' && (
                <div className="materials-failed" role="alert">
                  转换失败（环节：{active.convert_stage || '未知'}）：
                  {active.convert_error || '未记录原因'}。可修复原件后重新上传，或点击「重试转换」重试。
                </div>
              )}
              {active && active.referenced_by.length > 0 && confirmDeleteId !== selectedId && (
                <p className="materials-meta">
                  已被建议引用：
                  {active.referenced_by.map((id) => (
                    <code key={id} className="materials-ref-id">{id}</code>
                  ))}
                </p>
              )}
              {active?.note && <p className="materials-meta">{active.note}</p>}

              {track === 'convert' || (track === 'inline' && isMarkdown) ? (
                <div className="materials-toolbar">
                  <div className="materials-view-toggle" role="group" aria-label="正文视图">
                    <button
                      type="button"
                      className={viewMode === 'rendered' ? 'active' : ''}
                      aria-pressed={viewMode === 'rendered'}
                      onClick={() => setViewMode('rendered')}
                    >
                      {track === 'convert' ? '预览' : '渲染'}
                    </button>
                    <button
                      type="button"
                      className={viewMode === 'source' ? 'active' : ''}
                      aria-pressed={viewMode === 'source'}
                      onClick={() => setViewMode('source')}
                    >
                      {track === 'convert' ? '源码' : '原文'}
                    </button>
                  </div>
                  <span className="materials-meta">
                    {track === 'inline'
                      ? 'inline 直读轨 · Markdown 渲染（原文逐字保留）'
                      : content && isMarkdown
                        ? (content.source === 'md' ? '转换产物（Markdown）' : '原始件')
                        : '转换产物（Markdown）'}
                  </span>
                </div>
              ) : track === 'inline' ? (
                <p className="materials-meta">inline 直读：正文与原始件逐字一致，不做转码。</p>
              ) : null}

              {contentLoading ? (
                <p className="materials-muted">正在读取正文…</p>
              ) : contentError ? (
                <div className="materials-error" role="alert">{contentError}</div>
              ) : content ? (
                content.content_base64 ? (
                  <div className="materials-muted-box">
                    该原始件为二进制内容，无法文本预览。
                  </div>
                ) : isMarkdown && viewMode === 'rendered' ? (
                  <div
                    className="materials-markdown"
                    dangerouslySetInnerHTML={{ __html: renderedHtml }}
                  />
                ) : (
                  <pre className="materials-source" data-track={track || content.track}>
                    {content.content}
                  </pre>
                )
              ) : null}
            </>
          )}
        </section>
      </div>
      )}

      {referenceOpen && (
        <div className="modal-backdrop" onClick={() => setReferenceOpen(false)}>
          <div
            className="modal materials-upload-modal materials-reference-modal"
            role="dialog"
            aria-modal="true"
            aria-label="引用到建域项目"
            tabIndex={-1}
            ref={referenceDialogRef}
            onClick={(event) => event.stopPropagation()}
          >
            <header className="modal-head">
              <h3>引用到建域项目</h3>
              <button
                type="button"
                className="modal-close"
                aria-label="关闭引用弹窗"
                onClick={() => setReferenceOpen(false)}
              >
                ×
              </button>
            </header>
            <div className="materials-upload">
              <p className="materials-muted">
                将 <code>{selectedId}</code> 复制为项目 <code>input/materials/</code> 的只读快照（源资料后续删除不影响项目）；
                智能体只能只读项目资料，上传 / 删除仅人工。
              </p>
              {referenceLoading && <p className="materials-muted">正在读取建域项目…</p>}
              {referenceError && <div className="materials-error" role="alert">{referenceError}</div>}
              {!referenceLoading && referenceProjects.length === 0 && !referenceError && (
                <p className="materials-empty">
                  还没有可用的建域项目；请先到 <a href="#/domains/projects">领域 › 开发中</a> 新建项目。
                </p>
              )}
              {referenceProjects.length > 0 && (
                <label className="field">
                  <span className="field-label">目标建域项目</span>
                  <select
                    aria-label="目标建域项目"
                    value={referenceProjectId}
                    onChange={(event) => setReferenceProjectId(event.target.value)}
                  >
                    {referenceProjects.map((project) => (
                      <option key={project.id} value={project.id}>
                        {project.name}（{project.package_name || project.id}）
                      </option>
                    ))}
                  </select>
                </label>
              )}
              <div className="materials-upload-actions">
                <button
                  className="btn"
                  type="button"
                  disabled={referencing || !referenceProjectId || referenceLoading}
                  onClick={() => void handleReferenceToProject()}
                >
                  {referencing ? '引用中…' : '确认引用（复制快照）'}
                </button>
                <button
                  type="button"
                  className="btn secondary"
                  disabled={referencing}
                  onClick={() => setReferenceOpen(false)}
                >
                  取消
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {uploadOpen && (
        <div className="modal-backdrop" onClick={() => setUploadOpen(false)}>
          <div
            className="modal materials-upload-modal"
            role="dialog"
            aria-modal="true"
            aria-labelledby="materials-upload-title"
            tabIndex={-1}
            ref={uploadDialogRef}
            onClick={(event) => event.stopPropagation()}
          >
            <header className="modal-head">
              <h3 id="materials-upload-title">上传资料</h3>
              <button
                type="button"
                className="modal-close"
                aria-label="关闭上传弹窗"
                onClick={() => setUploadOpen(false)}
              >
                ×
              </button>
            </header>
            <form className="materials-upload" onSubmit={handleUpload}>
              <p className="materials-muted">
                支持 txt / md / sql / json（inline 直读）与 docx / html / xlsx / csv / pdf（convert 转 Markdown）。
              </p>
              <label className="field">
                <span className="field-label">文件</span>
                <input
                  ref={fileInputRef}
                  type="file"
                  accept=".txt,.md,.sql,.json,.docx,.html,.xlsx,.csv,.pdf"
                  aria-label="选择资料文件"
                  onChange={(event) => setUploadFile(event.target.files?.[0] ?? null)}
                />
              </label>
              <label className="field">
                <span className="field-label">标签（逗号分隔，选填）</span>
                <input
                  aria-label="上传标签"
                  value={uploadTags}
                  onChange={(event) => setUploadTags(event.target.value)}
                />
              </label>
              <div className="materials-upload-actions">
                <button className="btn" type="submit" disabled={uploading || !uploadFile}>
                  {uploading ? '上传中…' : '确认上传'}
                </button>
                <button
                  type="button"
                  className="btn secondary"
                  disabled={uploading}
                  onClick={() => setUploadOpen(false)}
                >
                  取消
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </section>
  );
}
