import { useEffect } from 'react';
import { api } from '../api/client';
import { useEditorStore } from '../store/editorStore';
import { useAppStore } from '../store/appStore';
import OntologyEditor from './OntologyEditor';
import AsyncSection from './AsyncSection';

/**
 * 本体 › 编辑（#637）：独立视图，复用既有 OntologyEditor 与 editorStore。
 * 首次进入才拉取编辑模型；切换视图不关闭编辑器，未保存修改保留。
 */
export default function OntologyEditView() {
  const model = useEditorStore((s) => s.model);
  const loading = useEditorStore((s) => s.loading);
  const error = useEditorStore((s) => s.error);
  const open = useEditorStore((s) => s.open);
  const setLoading = useEditorStore((s) => s.setLoading);
  const setError = useEditorStore((s) => s.setError);
  const sourceName = useAppStore((s) => s.sourceName);
  const ontologyMode = useAppStore((s) => s.ontologyMode);

  useEffect(() => {
    if (useEditorStore.getState().model) return;
    let alive = true;
    setLoading(true);
    setError(null);
    api.editModel()
      .then((next) => {
        if (!alive) return;
        open(next);
      })
      .catch((e) => {
        if (!alive) return;
        setError(`编辑模型加载失败：${e instanceof Error ? e.message : String(e)}`);
      })
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => { alive = false; };
  }, [open, setError, setLoading, sourceName]);

  return (
    <div className="ontology-edit-view">
      {/* #641 P1-7 / #648 P1-4：页头下只保留当前文件一行，保存后果默认收起 */}
      <div className="ef-context" role="note" aria-label="编辑说明">
        <p className="ef-context-file">
          当前文件：<code>{sourceName || '—'}</code>
          {ontologyMode === 'imported' ? '（导入的本体 · 只读副本，保存已关闭）' : ''}
        </p>
        <details className="ef-context-more">
          <summary>这次保存会发生什么</summary>
          <p className="ef-context-line">
            这里修改的是<b>类与属性</b>（含实例与互斥公理）；保存后后端会重建引擎并自动重推理。
            「生成新文件」写入 data/uploads/ 并进入通用模式，不改当前领域文件；「覆盖当前文件」需要二次确认，会立即重载当前领域并影响所有使用者。
          </p>
        </details>
      </div>
      <AsyncSection
        loading={loading && !model}
        error={!model ? error : null}
        onRetry={() => {
          setError(null);
          const store = useEditorStore.getState();
          store.setLoading(true);
          api.editModel()
            .then((next) => open(next))
            .catch((e) => setError(`编辑模型加载失败：${e instanceof Error ? e.message : String(e)}`))
            .finally(() => store.setLoading(false));
        }}
        loadingText="正在读取在线编辑模型…"
      >
        <OntologyEditor />
      </AsyncSection>
      {model && error && <p className="materials-error" role="alert">{error}</p>}
    </div>
  );
}
