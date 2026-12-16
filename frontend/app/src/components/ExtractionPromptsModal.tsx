import { useCallback, useEffect, useMemo, useState } from 'react';
import { useDialogA11y } from '../lib/useDialogA11y';
import { api, ApiError } from '../api/client';
import type {
  ExtractionPromptsPreviewResponse,
  ExtractionPromptsResponse,
  MaterialItem,
} from '../api/client';

/**
 * 抽取提示词配置弹窗（#623 E2 的 Web 入口）。
 *
 * 可编辑（「怎么抽」）：description / category_prompts / scoring_guide / rules；
 * 只读（「schema / 契约」）：schema / contract / output_format——由框架 schema
 * 与领域 extraction_spec.json 实时派生，后端 PUT 会拒绝不一致提交。
 *
 * 三层合并（框架默认 → 领域包 → 工作区）：保存只写当前工作区覆盖；
 * 恢复默认只删除工作区覆盖，回落到领域包 / 框架默认。
 */

export interface ExtractionPromptsModalProps {
  epoch?: string;
  onClose: () => void;
  onSaved?: (res: ExtractionPromptsResponse) => void;
}

const CATEGORY_ZH: Record<string, string> = {
  rule: '规则',
  process: '流程',
  terminology: '术语',
  caliber: '口径',
};

const SCORING_ZH: Record<string, string> = {
  summary: '概述',
  D4: '通用性',
  D5: '确定性模糊度',
  basis_rule: '依据要求',
  missing_rule: '缺失处理',
};

const SOURCE_LABELS: Record<string, string> = {
  default: '框架默认',
  domain: '领域包',
  workspace: '工作区覆盖',
};

interface PromptConfig {
  version?: unknown;
  description?: unknown;
  category_prompts?: unknown;
  scoring_guide?: unknown;
  rules?: unknown;
  schema?: unknown;
  contract?: unknown;
  output_format?: unknown;
  [key: string]: unknown;
}

function sourceLabel(source: string): string {
  return SOURCE_LABELS[source] ?? (source || '—');
}

function asStringRecord(value: unknown): Record<string, string> {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return {};
  const result: Record<string, string> = {};
  for (const [key, item] of Object.entries(value as Record<string, unknown>)) {
    result[key] = typeof item === 'string' ? item : JSON.stringify(item ?? '');
  }
  return result;
}

function rulesToText(value: unknown): string {
  if (Array.isArray(value)) return value.map((item) => String(item)).join('\n');
  return typeof value === 'string' ? value : '';
}

function textToRules(value: string): string[] {
  return value.split('\n').map((line) => line.trim()).filter(Boolean);
}

function guideFromValue(value: unknown): string | Record<string, string> {
  if (typeof value === 'string') return value;
  return asStringRecord(value);
}

function jsonText(value: unknown): string {
  try {
    return JSON.stringify(value ?? {}, null, 2);
  } catch {
    return String(value ?? '');
  }
}

function describeError(err: unknown): string {
  if (err instanceof ApiError) {
    const detail = err.detail && typeof err.detail === 'object'
      ? err.detail as Record<string, unknown>
      : {};
    if (err.code === 'EPOCH_MISMATCH' || detail.code === 'EPOCH_MISMATCH') {
      const current = String(detail.current_domain || detail.domain || '当前领域');
      return `领域已切换为 ${current}，旧领域提示词配置已失效；请关闭后刷新页面重试。`;
    }
    return err.message;
  }
  return err instanceof Error ? err.message : String(err);
}

export default function ExtractionPromptsModal({
  epoch: initialEpoch = '',
  onClose,
  onSaved,
}: ExtractionPromptsModalProps) {
  const [config, setConfig] = useState<PromptConfig | null>(null);
  const [source, setSource] = useState('');
  const [domain, setDomain] = useState('');
  const [epoch, setEpoch] = useState(initialEpoch);
  const [editableFields, setEditableFields] = useState<string[]>([]);
  const [readonlyFields, setReadonlyFields] = useState<string[]>([]);

  const [description, setDescription] = useState('');
  const [categoryPrompts, setCategoryPrompts] = useState<Record<string, string>>({});
  const [scoringGuide, setScoringGuide] = useState<string | Record<string, string>>({});
  const [rulesText, setRulesText] = useState('');

  const [materials, setMaterials] = useState<MaterialItem[]>([]);
  const [selectedMaterialIds, setSelectedMaterialIds] = useState<string[]>([]);
  const [preview, setPreview] = useState<ExtractionPromptsPreviewResponse | null>(null);

  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [dirty, setDirty] = useState(false);
  const [confirmingClose, setConfirmingClose] = useState(false);
  const [confirmingReset, setConfirmingReset] = useState(false);
  const [tab, setTab] = useState<'basic' | 'scoring' | 'rules' | 'contract' | 'preview'>('basic');
  const PROMPT_TABS = [
    ['basic', '说明与分类'],
    ['scoring', '评分指南'],
    ['rules', '抽取规则'],
    ['contract', '只读契约'],
    ['preview', '提示词预览'],
  ] as const;

  const applyResponse = useCallback((res: ExtractionPromptsResponse) => {
    const data = (res.config ?? {}) as PromptConfig;
    setConfig(data);
    setSource(res.source || '');
    setDomain(res.domain || '');
    setEpoch(res.epoch || initialEpoch);
    setEditableFields(res.editable_fields ?? []);
    setReadonlyFields(res.readonly_fields ?? []);
    setDescription(String(data.description ?? ''));
    const schema = (data.schema ?? {}) as Record<string, unknown>;
    const rawSchemaCategories = (schema.categories ?? {}) as Record<string, unknown>;
    const existingCategories = asStringRecord(data.category_prompts);
    const merged: Record<string, string> = {};
    for (const key of Object.keys(rawSchemaCategories)) merged[key] = '';
    for (const [key, value] of Object.entries(existingCategories)) merged[key] = value;
    setCategoryPrompts(merged);
    setScoringGuide(guideFromValue(data.scoring_guide));
    setRulesText(rulesToText(data.rules));
    setDirty(false);
    setConfirmingClose(false);
  }, [initialEpoch]);

  const load = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const res = await api.extractionPrompts();
      applyResponse(res);
    } catch (err) {
      setError(describeError(err));
    } finally {
      setLoading(false);
    }
  }, [applyResponse]);

  useEffect(() => {
    void load();
    let alive = true;
    api.materialsList()
      .then((res) => {
        if (!alive) return;
        setMaterials(res.materials ?? []);
        if (res.domain) setDomain((cur) => cur || res.domain);
        if (res.epoch) setEpoch((cur) => cur || res.epoch);
      })
      .catch(() => {
        // 资料清单只用于预览勾选，读取失败不阻断提示词维护。
      });
    return () => { alive = false; };
  }, [load]);

  const schema = useMemo(
    () => ((config?.schema ?? {}) as Record<string, unknown>),
    [config],
  );
  const schemaCategories = useMemo(
    () => ((schema.categories ?? {}) as Record<string, Record<string, unknown>>),
    [schema],
  );
  const categoryKeys = useMemo(
    () => Array.from(new Set([...Object.keys(categoryPrompts), ...Object.keys(schemaCategories)])),
    [categoryPrompts, schemaCategories],
  );
  const scoringEntries = useMemo(
    () => (typeof scoringGuide === 'string'
      ? [['scoring_guide', scoringGuide] as [string, string]]
      : Object.entries(scoringGuide)),
    [scoringGuide],
  );

  const draftConfig = useMemo<Record<string, unknown> | null>(() => {
    if (!config) return null;
    const categories: Record<string, string> = {};
    for (const key of categoryKeys) {
      categories[key] = String(categoryPrompts[key] ?? '');
    }
    return {
      version: config.version ?? 1,
      description,
      category_prompts: categories,
      scoring_guide: scoringGuide,
      rules: textToRules(rulesText),
    };
  }, [config, description, categoryPrompts, scoringGuide, rulesText, categoryKeys]);

  const runPreview = async () => {
    if (!draftConfig) return;
    setBusy('preview');
    setError('');
    setNotice('');
    try {
      const res = await api.extractionPromptsPreview({
        config: draftConfig,
        material_ids: selectedMaterialIds,
      });
      setPreview(res);
      if (res.epoch) setEpoch(res.epoch);
      if (res.domain) setDomain(res.domain);
    } catch (err) {
      setPreview(null);
      setError(describeError(err));
    } finally {
      setBusy('');
    }
  };

  const save = async () => {
    if (!draftConfig) return;
    setBusy('save');
    setError('');
    setNotice('');
    try {
      const res = await api.extractionPromptsSave(draftConfig, epoch);
      applyResponse(res);
      setNotice('已保存到当前工作区；下次 ontology_extract / extraction_save 生效，已有原料不变。');
      onSaved?.(res);
    } catch (err) {
      setError(describeError(err));
    } finally {
      setBusy('');
    }
  };

  const reset = async () => {
    setConfirmingReset(false);
    setBusy('reset');
    setError('');
    setNotice('');
    try {
      const res = await api.extractionPromptsReset(epoch);
      applyResponse(res);
      setPreview(null);
      setNotice('已恢复默认提示词（删除工作区覆盖，回落到领域包 / 框架默认）。');
      onSaved?.(res);
    } catch (err) {
      setError(describeError(err));
    } finally {
      setBusy('');
    }
  };

  const toggleMaterial = (fileId: string) => {
    setSelectedMaterialIds((cur) => (
      cur.includes(fileId) ? cur.filter((id) => id !== fileId) : [...cur, fileId]
    ));
  };

  const updateCategoryPrompt = (key: string, value: string) => {
    setCategoryPrompts((cur) => ({ ...cur, [key]: value }));
  };

  const updateGuideEntry = (key: string, value: string) => {
    setScoringGuide((cur) => {
      if (typeof cur === 'string') return value;
      return { ...cur, [key]: value };
    });
  };

  const handleClose = useCallback(() => {
    if (dirty) {
      setConfirmingClose(true);
      return;
    }
    onClose();
  }, [dirty, onClose]);
  const dialogRef = useDialogA11y(handleClose);

  return (
    <div className="oa-modal-backdrop" role="presentation" onMouseDown={handleClose}>
      <div
        ref={dialogRef}
        className={`oa-modal materials-prompts${config && !loading ? ' has-config' : ''}`}
        role="dialog"
        aria-modal="true"
        aria-label="抽取提示词配置"
        onMouseDown={(event) => event.stopPropagation()}
      >
        <header className="oa-modal-head">
          <div>
            <h2>抽取提示词</h2>
            <p className="oa-proposal-muted">
              维护「资料 → 待审原料」的可编辑提示词；当前领域 <code>{domain || '—'}</code> ·
              来源 <strong>{sourceLabel(source)}</strong>。只读契约段由 schema / 领域
              <code> extraction_spec.json</code> 派生，不可改写。
            </p>
          </div>
          <div className="materials-prompts-head-actions">
            {dirty && <span className="materials-badge warn">未保存</span>}
            <button type="button" className="btn ghost" onClick={handleClose}>关闭</button>
          </div>
        </header>

        {config && !loading && (
          <nav className="materials-prompts-tabs" role="tablist" aria-label="提示词配置分区">
            {PROMPT_TABS.map(([key, label], index) => (
              <button
                key={key}
                type="button"
                role="tab"
                id={`prompts-tab-${key}`}
                aria-controls={`prompts-panel-${key}`}
                aria-selected={tab === key}
                tabIndex={tab === key ? 0 : -1}
                className={`materials-prompts-tab${tab === key ? ' active' : ''}`}
                onClick={() => setTab(key)}
                onKeyDown={(event) => {
                  if (event.key !== 'ArrowRight' && event.key !== 'ArrowLeft') return;
                  event.preventDefault();
                  const delta = event.key === 'ArrowRight' ? 1 : -1;
                  const next = PROMPT_TABS[(index + delta + PROMPT_TABS.length) % PROMPT_TABS.length][0];
                  setTab(next);
                  document.getElementById(`prompts-tab-${next}`)?.focus();
                }}
              >
                {label}
              </button>
            ))}
          </nav>
        )}

        {confirmingClose && (
          <div className="materials-confirm" role="alert">
            <span>有未保存的修改，确定关闭？</span>
            <button type="button" className="btn secondary" onClick={() => setConfirmingClose(false)}>
              继续编辑
            </button>
            <button type="button" className="btn danger" onClick={onClose}>
              放弃并关闭
            </button>
          </div>
        )}

        {loading ? (
          <p className="oa-proposal-muted">加载抽取提示词配置…</p>
        ) : !config ? (
          <div className="materials-prompts-error" role="alert">
            {error || '读取抽取提示词失败。'}
            <button type="button" className="btn link" onClick={() => void load()}>重试</button>
          </div>
        ) : (
          <div className="materials-prompts-body">
            {error && <p className="materials-prompts-error" role="alert">{error}</p>}
            {notice && <p className="materials-prompts-notice" role="status">{notice}</p>}

            <section className="materials-prompts-section" role="tabpanel" id="prompts-panel-basic" aria-labelledby="prompts-tab-basic" hidden={tab !== 'basic'}>
              <h3>说明（可改）</h3>
              <p className="oa-proposal-muted">
                一句话说明本次抽取的目标与范围；详细要求写在各分类与规则里。
              </p>
              <textarea
                aria-label="抽取提示词说明"
                rows={3}
                value={description}
                onChange={(event) => { setDescription(event.target.value); setDirty(true); }}
                placeholder="一句话说明本次抽取的目标与范围"
              />

              <h3>分类抽取要求（可改）</h3>
              <div className="materials-prompts-grid">
                {categoryKeys.map((key) => {
                  const meta = schemaCategories[key] ?? {};
                  const label = String(meta.label || key);
                  const zh = CATEGORY_ZH[key] || (label !== key ? label : '');
                  return (
                    <label key={key} className="materials-prompts-field">
                      <span>
                        <code>{key}</code>{zh ? ` ${zh}` : ''}
                        {meta.base === false ? ' · 领域扩展' : ''}
                      </span>
                      <textarea
                        aria-label={`分类要求 ${key}`}
                        rows={4}
                        value={categoryPrompts[key] ?? ''}
                        onChange={(event) => { updateCategoryPrompt(key, event.target.value); setDirty(true); }}
                        placeholder={`${zh || label} 的抽取要求`}
                      />
                    </label>
                  );
                })}
              </div>
            </section>

            <section className="materials-prompts-section" role="tabpanel" id="prompts-panel-scoring" aria-labelledby="prompts-tab-scoring" hidden={tab !== 'scoring'}>
              <h3>伴生评分指南（可改，D4 通用性 / D5 确定性模糊度）</h3>
              <div className="materials-prompts-grid">
                {scoringEntries.map(([key, value]) => {
                  const zh = SCORING_ZH[key];
                  return (
                    <label
                      key={key}
                      className={`materials-prompts-field${key === 'summary' ? ' materials-prompts-field-wide' : ''}`}
                    >
                      <span><code>{key}</code>{zh ? ` ${zh}` : ''}</span>
                      <textarea
                        aria-label={`评分指南 ${key}`}
                        rows={key === 'summary' ? 3 : 4}
                        value={value}
                        onChange={(event) => { updateGuideEntry(key, event.target.value); setDirty(true); }}
                      />
                    </label>
                  );
                })}
              </div>
            </section>

            <section className="materials-prompts-section materials-prompts-rules-section" role="tabpanel" id="prompts-panel-rules" aria-labelledby="prompts-tab-rules" hidden={tab !== 'rules'}>
              <h3>抽取规则（可改，一行一条）</h3>
              <textarea
                aria-label="抽取规则"
                rows={6}
                value={rulesText}
                onChange={(event) => { setRulesText(event.target.value); setDirty(true); }}
                placeholder="一条规则一行，例如：evidence 必须是资料原文摘录……"
              />
            </section>

            <section className="materials-prompts-section" role="tabpanel" id="prompts-panel-contract" aria-labelledby="prompts-tab-contract" hidden={tab !== 'contract'}>
              <h3>只读契约段（由 schema / 领域 spec 派生，不可编辑）</h3>
              <p className="oa-proposal-muted">
                可编辑字段：{editableFields.join(' / ') || '—'}；只读字段：
                {readonlyFields.join(' / ') || '—'}
              </p>
              <div className="materials-prompts-readonly-grid">
                <details>
                  <summary>schema（只读）</summary>
                  <pre className="materials-prompts-pre">{jsonText(schema)}</pre>
                </details>
                <details>
                  <summary>contract（只读）</summary>
                  <pre className="materials-prompts-pre">{jsonText(config.contract)}</pre>
                </details>
                <details>
                  <summary>output_format（只读）</summary>
                  <pre className="materials-prompts-pre">{String(config.output_format ?? '')}</pre>
                </details>
              </div>
            </section>

            <section className="materials-prompts-section" role="tabpanel" id="prompts-panel-preview" aria-labelledby="prompts-tab-preview" hidden={tab !== 'preview'}>
              <h3>提示词预览（只读，与 ontology_extract 同一拼装函数）</h3>
              <p className="oa-proposal-muted">
                勾选要附带进提示词预览的资料片段（可留空只看提示词与 schema）。
              </p>
              {materials.length > 0 ? (
                <div className="materials-prompts-materials" role="group" aria-label="预览资料选择">
                  {materials.map((item) => (
                    <label key={item.file_id} className="materials-prompts-material">
                      <input
                        type="checkbox"
                        aria-label={`预览资料 ${item.file_id}`}
                        checked={selectedMaterialIds.includes(item.file_id)}
                        onChange={() => toggleMaterial(item.file_id)}
                      />
                      <code>{item.file_id}</code>
                      <span>{item.filename}</span>
                    </label>
                  ))}
                </div>
              ) : (
                <p className="oa-proposal-muted">当前领域还没有资料；仍可生成不含资料片段的提示词预览。</p>
              )}
              <div className="materials-prompts-actions">
                <button
                  type="button"
                  className="btn secondary"
                  disabled={busy !== ''}
                  onClick={() => { setTab('preview'); void runPreview(); }}
                >
                  {busy === 'preview' ? '预览中…' : '生成预览'}
                </button>
                {preview && (
                  <span className="oa-proposal-muted">
                    {preview.prompt_chars} 字符 · {preview.material_count} 份资料片段 · 来源{' '}
                    {sourceLabel(preview.source)}
                  </span>
                )}
              </div>
              {preview && (
                <pre className="materials-prompts-preview" aria-label="抽取提示词预览结果">
                  {preview.prompt}
                </pre>
              )}
            </section>
          </div>
        )}

        <footer className="materials-prompts-foot">
          {confirmingReset && (
            <div className="materials-confirm" role="alert">
              <span>恢复默认会删除当前工作区对抽取提示词的覆盖，回落到领域包 / 框架默认。</span>
              <button type="button" className="btn danger" disabled={busy !== ''} onClick={() => void reset()}>
                确认恢复
              </button>
              <button type="button" className="btn secondary" onClick={() => setConfirmingReset(false)}>
                取消
              </button>
            </div>
          )}
          <div className="oa-modal-actions">
            <button
              type="button"
              className="btn ghost"
              disabled={busy !== '' || loading || !config}
              onClick={() => setConfirmingReset(true)}
            >
              {busy === 'reset' ? '恢复中…' : '恢复默认'}
            </button>
            <span className="materials-prompts-foot-state oa-proposal-muted">
              {dirty ? '有未保存的修改' : '已与当前来源一致'}
            </span>
            <button
              type="button"
              className="btn"
              disabled={busy !== '' || loading || !config || !dirty}
              title={dirty ? '' : '没有未保存的修改'}
              onClick={() => void save()}
            >
              {busy === 'save' ? '保存中…' : '保存'}
            </button>
          </div>
        </footer>
      </div>
    </div>
  );
}
