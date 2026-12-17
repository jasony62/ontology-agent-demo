import { useCallback, useEffect, useMemo, useState } from 'react';
import { useAppStore } from '../store/appStore';
import { api } from '../api/client';
import type { GraphData, QueryVisualResult } from '../api/client';
import type { GraphLayoutConfig } from '../lib/graphLayout/types';
import type { LegendFocus } from '../lib/graphGroups';
import { sameLegendFocus } from '../lib/graphGroups';
import { detectEscapedSparql, escapedSparqlHint } from '../lib/sparqlEscape';
import { replaceRouteQuery } from '../lib/routes';
import GraphView from './GraphView';
import GraphErrorBoundary from './GraphErrorBoundary';
import GraphSidePanel from './GraphSidePanel';
import GraphOverview from './GraphOverview';
import ViewModeToggle from './ViewModeToggle';
import { NoticeRestoreButton } from './InferenceNotice';
import ViewTabs from './ViewTabs';

interface Props {
  /** 当前领域标识；布局 profile 解析用（generic 模式强制不命中） */
  domainId?: string;
  /** #665：导入工作区 id；手动布局记忆键包含它，换本体不继承上次策略 */
  workspaceId?: string;
  /** #666：领域 config.json 的 graph_layout（仅领域包链路；导入本体 / 通用模式忽略） */
  graphLayout?: GraphLayoutConfig | null;
  refreshing: boolean;
  onRefresh: () => void;
  onEdit: () => void;
  onEditFor: (req: { id: string; name: string; kind: 'class' | 'relation' | 'instance' }) => void;
  focusHref?: string;
  issueLevels?: Record<string, 'blocker' | 'required'>;
  // SPARQL 状态由 App 统一持有，便于说明 / 质量页跨视图回填。
  sparqlOpen: boolean;
  setSparqlOpen: (open: boolean | ((prev: boolean) => boolean)) => void;
  sparqlText: string;
  setSparqlText: (value: string) => void;
  sparqlReasoning: 'owlrl' | 'none';
  setSparqlReasoning: (value: 'owlrl' | 'none') => void;
  sparqlBusy: boolean;
  setSparqlBusy: (busy: boolean) => void;
  sparqlError: string | null;
  setSparqlError: (error: string | null) => void;
  sparqlEscapeFix: { unescaped: string; hint: string } | null;
  setSparqlEscapeFix: (fix: { unescaped: string; hint: string } | null) => void;
  sparqlResult: QueryVisualResult | null;
  setSparqlResult: (result: QueryVisualResult | null) => void;
}

function collectFocusCandidates(graphData: GraphData | null, inferred: GraphData | null): Array<{ id: string; label: string }> {
  const map = new Map<string, string>();
  for (const g of [graphData, inferred]) {
    for (const n of g?.nodes ?? []) {
      const id = (n.id ?? '').trim();
      if (!id || map.has(id)) continue;
      map.set(id, (n.label ?? '').trim() || id);
    }
  }
  return Array.from(map.entries()).map(([id, label]) => ({ id, label }));
}

/**
 * 本体 › 图谱（#637）：沿用 GraphView 三态与 #635 偏好，
 * 右侧栏拆成「检视器 / 元素清单」两个 Tab；焦点与 SPARQL 状态跨视图可控。
 */
export default function OntologyGraphView({
  domainId,
  workspaceId,
  graphLayout,
  refreshing,
  onRefresh,
  onEdit,
  onEditFor,
  focusHref,
  issueLevels,
  sparqlOpen,
  setSparqlOpen,
  sparqlText,
  setSparqlText,
  sparqlReasoning,
  setSparqlReasoning,
  sparqlBusy,
  setSparqlBusy,
  sparqlError,
  setSparqlError,
  sparqlEscapeFix,
  setSparqlEscapeFix,
  sparqlResult,
  setSparqlResult,
}: Props) {
  const graphData = useAppStore((s) => s.graphData);
  const materialized = useAppStore((s) => s.materialized);
  const graphGroups = useAppStore((s) => s.graphGroups);
  const viewMode = useAppStore((s) => s.viewMode);
  const selectedId = useAppStore((s) => s.selectedId);
  const setSelectedId = useAppStore((s) => s.setSelectedId);
  const ontology = useAppStore((s) => s.ontology);
  const ontologyMode = useAppStore((s) => s.ontologyMode);
  const layoutDomain = ontologyMode === 'generic' ? '' : domainId;
  const [focus, setFocus] = useState<LegendFocus | null>(null);
  const [sidebarTab, setSidebarTab] = useState<'inspector' | 'elements'>('inspector');
  // #648 P1-8：右侧图谱概览改可折叠抽屉，默认收起，把画布空间还给图谱。
  const [overviewOpen, setOverviewOpen] = useState(false);
  const [filter, setFilter] = useState('');
  // #670 D2=A：分层图例由 GraphView 上报（只有命中分层 profile 时非空），移入右栏概览「图例」折叠区
  const [layerLegend, setLayerLegend] = useState<Array<{ key: string; label: string }>>([]);
  const handleLayerLegendChange = useCallback((next: Array<{ key: string; label: string }>) => {
    setLayerLegend((prev) => {
      if (prev.length === next.length && prev.every((item, index) => item.key === next[index].key && item.label === next[index].label)) {
        return prev;
      }
      return next;
    });
  }, []);

  // 换领域 / 重载本体后旧焦点可能指向不存在的组
  useEffect(() => {
    setFocus(null);
  }, [graphGroups]);

  const toggleFocus = (next: LegendFocus) => setFocus((cur) => (sameLegendFocus(cur, next) ? null : next));

  // #637：`#/ontology/graph?focus=:iri` 定位到对应节点
  useEffect(() => {
    if (!focusHref) return;
    const queryIndex = focusHref.indexOf('?');
    const param = queryIndex >= 0 ? new URLSearchParams(focusHref.slice(queryIndex + 1)).get('focus') || '' : '';
    if (!param) return;
    const candidates = collectFocusCandidates(graphData, materialized.inferred);
    const decoded = (() => {
      try { return decodeURIComponent(param); } catch { return param; }
    })();
    const match = candidates.find((item) => item.id === decoded)
      ?? candidates.find((item) => item.id.endsWith(`/${decoded}`) || item.id.endsWith(`#${decoded}`))
      ?? candidates.find((item) => item.label === decoded);
    if (match) setSelectedId(match.id);
    else setSelectedId(decoded);
  }, [focusHref, graphData, materialized.inferred, setSelectedId]);

  const elements = useMemo(() => {
    const nodes = collectFocusCandidates(graphData, materialized.inferred);
    const nodeMap = new Map<string, string>();
    for (const n of [...(graphData?.nodes ?? []), ...(materialized.inferred?.nodes ?? []), ...(materialized.asserted?.nodes ?? [])]) {
      const id = (n.id ?? '').trim();
      if (id && !nodeMap.has(id)) nodeMap.set(id, (n.label ?? '').trim() || id);
    }
    const edgeMap = new Map<string, { id: string; label: string }>();
    for (const g of [graphData, materialized.inferred, materialized.asserted]) {
      for (const e of g?.edges ?? []) {
        const rawId = e.id || `${e.source}--${e.label}--${e.target}`;
        const id = `edge|${rawId}`;
        if (!rawId || edgeMap.has(id)) continue;
        const from = nodeMap.get(e.source) ?? e.source;
        const to = nodeMap.get(e.target) ?? e.target;
        edgeMap.set(id, { id, label: `${e.label || rawId}：${from} → ${to}` });
      }
    }
    return { nodes, edges: Array.from(edgeMap.values()) };
  }, [graphData, materialized.inferred, materialized.asserted]);

  const q = filter.trim().toLowerCase();
  const filteredNodes = q
    ? elements.nodes.filter((n) => n.label.toLowerCase().includes(q) || n.id.toLowerCase().includes(q))
    : elements.nodes;
  const filteredEdges = q
    ? elements.edges.filter((e) => e.label.toLowerCase().includes(q) || e.id.toLowerCase().includes(q))
    : elements.edges;

  const handleSelect = useCallback((id: string | null) => {
    setSelectedId(id);
    if (id && !id.startsWith('edge|') && !id.startsWith('sketch|')) {
      replaceRouteQuery('/ontology/graph', { focus: id });
    } else if (!id) {
      replaceRouteQuery('/ontology/graph', { focus: null });
    }
  }, [setSelectedId]);

  const handleNodeIndexOpen = useCallback((open: boolean) => {
    if (open) setSparqlOpen(false);
  }, [setSparqlOpen]);

  const runSparqlQuery = async (overrideText?: string) => {
    const text = (overrideText ?? sparqlText).trim();
    if (!text) {
      setSparqlError('请先输入一句 SPARQL 查询');
      setSparqlEscapeFix(null);
      return;
    }
    setSparqlBusy(true);
    setSparqlError(null);
    setSparqlEscapeFix(null);
    try {
      setSparqlResult(await api.queryVisual(text, sparqlReasoning));
    } catch (e) {
      setSparqlError(`查询失败：${e instanceof Error ? e.message : String(e)}`);
      const escaped = detectEscapedSparql(text);
      if (escaped) {
        setSparqlEscapeFix({ unescaped: escaped.unescaped, hint: escapedSparqlHint(escaped.sequences) });
      }
    } finally {
      setSparqlBusy(false);
    }
  };

  const retrySparqlUnescaped = () => {
    if (sparqlEscapeFix === null) return;
    setSparqlText(sparqlEscapeFix.unescaped);
    void runSparqlQuery(sparqlEscapeFix.unescaped);
  };

  const sparqlPanel = sparqlOpen ? (
    <div className="graph-sparql-panel" role="region" aria-label="SPARQL 查询">
      <div className="graph-sparql-head">
        <b>SPARQL 查询</b>
        <button
          type="button"
          className="btn ghost"
          title="收起面板；查询文本与命中高亮都会保留"
          onClick={() => setSparqlOpen(false)}
        >
          收起
        </button>
      </div>
      <div className="graph-sparql-reasoning" role="radiogroup" aria-label="查询口径">
        <label>
          <input
            type="radio"
            name="sparql-reasoning"
            checked={sparqlReasoning === 'owlrl'}
            onChange={() => setSparqlReasoning('owlrl')}
          />
          推理闭包
        </label>
        <label>
          <input
            type="radio"
            name="sparql-reasoning"
            checked={sparqlReasoning === 'none'}
            onChange={() => setSparqlReasoning('none')}
          />
          断言图
        </label>
      </div>
      <p className="graph-sparql-hint">推理新增的结论在结果表里，图上只高亮已有节点。</p>
      <textarea
        className="graph-sparql-input"
        rows={3}
        value={sparqlText}
        placeholder="SELECT ?s ?p ?o WHERE { ?s ?p ?o } LIMIT 50"
        onChange={(event) => setSparqlText(event.target.value)}
      />
      <div className="graph-sparql-actions">
        <button
          type="button"
          className="btn"
          disabled={sparqlBusy}
          onClick={() => void runSparqlQuery()}
        >
          {sparqlBusy ? '查询中…' : '执行'}
        </button>
        {sparqlResult && (
          <>
            <span className="graph-sparql-hit">
              命中 {sparqlResult.nodes.length} 个节点 · {sparqlResult.edges.length} 条边
            </span>
            <button
              type="button"
              className="btn secondary graph-sparql-clear"
              title="清除命中高亮；查询文本保留，可再次执行"
              onClick={() => setSparqlResult(null)}
            >
              清除高亮
            </button>
          </>
        )}
      </div>
      {sparqlError && (
        <div className="element-readonly-note" role="alert">
          <span>{sparqlError}</span>
          {sparqlEscapeFix && (
            <div className="graph-sparql-escape">
              <p>{sparqlEscapeFix.hint}</p>
              <button
                type="button"
                className="btn secondary"
                title={'把字面的 \\n 还原为换行、\\" 还原为引号，回填输入框并重新执行'}
                onClick={retrySparqlUnescaped}
              >
                还原转义后重试
              </button>
            </div>
          )}
        </div>
      )}
      {sparqlResult && (
        <div className="graph-sparql-result">
          {sparqlResult.askAnswer != null ? (
            <p>ASK 结果：<b>{String(sparqlResult.askAnswer)}</b></p>
          ) : (
            <>
              <p className="guide-muted">
                命中项保持原色，其余淡化；共 {sparqlResult.row_count} 行。
              </p>
              {sparqlResult.nodes.length > 0 && sparqlResult.edges.length === 0 && (
                <p className="guide-muted">
                  只命中节点：SPARQL 只返回投影变量，谓词写成常量或 s/p/o 未全投影时拼不出连线，这是预期行为。
                </p>
              )}
              {sparqlResult.results.length > 0 && (
                <details className="graph-sparql-results" open>
                  <summary>查询结果 · {sparqlResult.row_count} 行</summary>
                  <div className="graph-sparql-table">
                    <table>
                      <thead>
                        <tr>
                          {Object.keys(sparqlResult.results[0]).map((key) => <th key={key}>{key}</th>)}
                        </tr>
                      </thead>
                      <tbody>
                        {sparqlResult.results.slice(0, 50).map((row, index) => (
                          <tr key={index}>
                            {Object.keys(sparqlResult.results[0]).map((key) => (
                              <td key={key}>{String(row[key] ?? '')}</td>
                            ))}
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </details>
              )}
            </>
          )}
        </div>
      )}
    </div>
  ) : null;

  return (
    <div className="panel workspace-graph ontology-graph-view">
      <div className="graph-row">
        <div className="graph-col">
          <GraphErrorBoundary>
            <GraphView
              viewMode={viewMode}
              domain={layoutDomain}
              workspaceId={workspaceId}
              graphLayout={layoutDomain ? graphLayout ?? null : null}
              asserted={viewMode === 'diff' ? null : graphData}
              inferred={materialized.inferred}
              groups={graphGroups}
              focus={focus}
              selectedId={selectedId}
              issueLevels={issueLevels}
              queryHighlight={sparqlResult ? { nodes: sparqlResult.nodes, edges: sparqlResult.edges } : null}
              toolbarLeading={(
                <span className="graph-tool-group graph-tool-group-view">
                  <ViewModeToggle />
                  <NoticeRestoreButton />
                </span>
              )}
              toolbarActions={(
                <>
                  <button
                    type="button"
                    className="btn secondary graph-toolbar-sparql"
                    aria-expanded={sparqlOpen}
                    onClick={() => setSparqlOpen((open) => !open)}
                    title="执行 SPARQL 并淡化未命中的节点 / 连线"
                  >
                    SPARQL 查询{sparqlResult ? ' · 已高亮' : ''}
                  </button>
                  <button
                    type="button"
                    className="btn secondary"
                    disabled={refreshing}
                    onClick={onRefresh}
                    title="重新读取本体与改进建议；不会重载领域代码，也不会覆盖未保存的编辑"
                  >
                    {refreshing ? '刷新中…' : '刷新'}
                  </button>
                  <span className="graph-toolbar-create">
                    <button type="button" className="btn secondary" onClick={onEdit}>
                      编辑本体
                    </button>
                  </span>
                </>
              )}
              toolbarOverflow={(
                <>
                  <button
                    type="button"
                    className="btn secondary"
                    aria-expanded={sparqlOpen}
                    onClick={() => setSparqlOpen((open) => !open)}
                  >
                    SPARQL 查询
                  </button>
                  <button type="button" className="btn secondary" disabled={refreshing} onClick={onRefresh}>
                    {refreshing ? '刷新中…' : '刷新'}
                  </button>
                  <button type="button" className="btn secondary" onClick={onEdit}>
                    编辑本体
                  </button>
                </>
              )}
              belowToolbar={sparqlPanel}
              overlayOpen={sparqlOpen}
              onNodeIndexOpen={handleNodeIndexOpen}
              onLayerLegendChange={handleLayerLegendChange}
              onSelect={handleSelect}
            />
          </GraphErrorBoundary>
        </div>
        <aside className="graph-side graph-side-ia" aria-label="图谱侧栏">
          <div className="graph-overview-drawer">
            <button
              type="button"
              className="graph-overview-toggle"
              aria-expanded={overviewOpen}
              aria-controls="graph-overview-panel"
              onClick={() => setOverviewOpen((open) => !open)}
            >
              <span>图谱概览</span>
              <span aria-hidden="true">{overviewOpen ? '收起 ▾' : '展开 ▸'}</span>
            </button>
            {overviewOpen && (
              <div id="graph-overview-panel" className="graph-overview-panel">
                <GraphOverview focus={focus} onToggleFocus={toggleFocus} layerLegend={layerLegend} />
              </div>
            )}
          </div>
          <ViewTabs
            className="graph-side-tabs"
            ariaLabel="图谱侧栏视图"
            idPrefix="graph-side"
            active={sidebarTab}
            onSelect={(key) => setSidebarTab(key as 'inspector' | 'elements')}
            items={[
              { key: 'inspector', label: '选中项' },
              { key: 'elements', label: '元素清单' },
            ]}
          />
          <div className="graph-side-body" id="graph-side-panel" role="tabpanel">
            {sidebarTab === 'inspector' ? (
              <GraphSidePanel
                onEditInPanel={onEditFor}
              />
            ) : (
              <div className="graph-elements-panel">
                <label className="field">
                  <span className="field-label">筛选元素</span>
                  <input
                    aria-label="筛选元素"
                    placeholder="按名称或 IRI 筛选"
                    value={filter}
                    onChange={(event) => setFilter(event.target.value)}
                  />
                </label>
                <div className="graph-elements-group">
                  <h4>节点 · {filteredNodes.length}</h4>
                  <ul>
                    {filteredNodes.map((node) => (
                      <li key={node.id}>
                        <button
                          type="button"
                          className={`graph-elements-item${selectedId === node.id ? ' active' : ''}`}
                          onClick={() => {
                            handleSelect(node.id);
                            setSidebarTab('inspector');
                          }}
                        >
                          <span>{node.label}</span>
                          <code>{node.id}</code>
                        </button>
                      </li>
                    ))}
                    {filteredNodes.length === 0 && <li className="graph-elements-empty">没有匹配的节点</li>}
                  </ul>
                </div>
                <div className="graph-elements-group">
                  <h4>关系 · {filteredEdges.length}</h4>
                  <ul>
                    {filteredEdges.map((edge) => (
                      <li key={edge.id}>
                        <button
                          type="button"
                          className={`graph-elements-item${selectedId === edge.id ? ' active' : ''}`}
                          onClick={() => {
                            handleSelect(edge.id);
                            setSidebarTab('inspector');
                          }}
                        >
                          <span>{edge.label}</span>
                        </button>
                      </li>
                    ))}
                    {filteredEdges.length === 0 && <li className="graph-elements-empty">没有匹配的关系</li>}
                  </ul>
                </div>
              </div>
            )}
          </div>
        </aside>
      </div>
      {ontology === null && graphData && (
        <p className="graph-side-note">当前本体模型未解析，侧栏以只读 Inspector 方式展示。</p>
      )}
    </div>
  );
}
