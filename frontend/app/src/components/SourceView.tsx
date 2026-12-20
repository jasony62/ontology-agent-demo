import { highlightSource, RDF_HIGHLIGHT_DARK } from '../lib/rdf/highlighter';
import { sourceMeta } from '../lib/rdf/formats';
import { useAppStore } from '../store/appStore';
import { useDialogA11y } from '../lib/useDialogA11y';

interface Props {
  onClose: () => void;
}

export default function SourceView({ onClose }: Props) {
  const sourceXml = useAppStore((s) => s.sourceXml);
  const sourceName = useAppStore((s) => s.sourceName);
  const sourceFormat = useAppStore((s) => s.sourceFormat);
  const meta = sourceMeta(sourceFormat);

  const handleDownload = () => {
    // #405：MIME 与扩展名跟随实际格式，Turtle 不再被当成 RDF/XML 下载
    const blob = new Blob([sourceXml], { type: meta.mediaType });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = sourceName || `ontology${meta.extension}`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const dialogRef = useDialogA11y(onClose);

  return (
    <div className="modal-backdrop" role="presentation">
      <div className="modal" role="dialog" aria-modal="true" aria-label="OWL 源码" tabIndex={-1} ref={dialogRef} onClick={(e) => e.stopPropagation()}>
        <h3>OWL 源码 · {sourceName || `ontology${meta.extension}`}</h3>
        <div className="source-view">{highlightSource(sourceXml, sourceFormat, RDF_HIGHLIGHT_DARK)}</div>
        <div className="actions">
          <button className="btn secondary" onClick={onClose}>关闭</button>
          <button className="btn" onClick={handleDownload} title="原样备份 · 与系统当前文件完全一致">
            原样备份（下载原始文件）
          </button>
        </div>
      </div>
    </div>
  );
}
