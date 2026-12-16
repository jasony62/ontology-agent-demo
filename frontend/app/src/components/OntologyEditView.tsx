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
