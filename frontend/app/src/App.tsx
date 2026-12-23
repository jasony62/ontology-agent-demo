import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useAppStore } from './store/appStore';
import { api } from './api/client';
import type { DomainGuide, DomainInfo, McpSyncStatus, QueryVisualResult } from './api/client';
import { parseRDF } from './lib/rdf/parser';
import { mergeOntologyIntoGraph } from './data/toGraphData';
import { validateOntology } from './data/validate';
import ImportModal from './components/ImportModal';
import ClearImportedModal from './components/ClearImportedModal';
import ExportDialog from './components/ExportDialog';
import AboutDialog from './components/AboutDialog';
import SourceView from './components/SourceView';
import InferenceNotice from './components/InferenceNotice';
import CqPage from './components/CqPage';
import MaterialsPage from './components/MaterialsPage';
import OverviewPage from './components/OverviewPage';
import AgentsPage from './components/AgentsPage';
import AgentIdentitiesPage from './components/AgentIdentitiesPage';
import DomainsPage from './components/DomainsPage';
import OverflowMenu from './components/OverflowMenu';
import NewContentBanner from './components/NewContentBanner';
import NotFoundPage from './components/NotFoundPage';
import PageHeader from './components/PageHeader';
import HelpTip from './components/HelpTip';
import ViewTabs from './components/ViewTabs';
import OntologyGraphView from './components/OntologyGraphView';
import OntologyEditView from './components/OntologyEditView';
import OntologyAdviceView from './components/OntologyAdviceView';
import OntologyQualityView from './components/OntologyQualityView';
import OntologyGuideView from './components/OntologyGuideView';
import McpConfigPanel from './components/McpConfigPanel';
import useContentProbe from './hooks/useContentProbe';
import { useEditorStore } from './store/editorStore';
import {
  ACCESS_TABS,
  PRIMARY_NAV,
  ONTOLOGY_TABS,
  navigate,
  resolveDomainDisplayName,
  routeHash,
  routeTitle,
  useHashRoute,
} from './lib/routes';
import type { AppRoute } from './lib/routes';
import { displayDomain, domainLabel, mcpSyncReason } from './lib/format';

/** 当前本体文件名（#774）：编辑页与其他本体页共用同一来源，切页时首行文件名一字不差。 */
function ontologyDisplayName(
  guide: DomainGuide | null,
  sourceName: string,
): string {
  const runtime = guide?.runtime;
  return runtime?.ontology_display || runtime?.ontology || sourceName || '—';
}

/** 页面标题里的本体副行：文件名 · 版本 · 计数（缺字段统一显示 —，不编造 0）。 */
function ontologySubtitle(
  guide: DomainGuide | null,
  sourceName: string,
): string {
  const runtime = guide?.runtime;
  const filename = ontologyDisplayName(guide, sourceName);
  const version = guide?.guide_version ? `guide v${guide.guide_version}` : '—';
  const counts = runtime?.counts;
  const countText = counts
    ? `${counts.classes} 类 / ${counts.individuals} 个体 / ${counts.triples} 三元组`
    : '— 类 / — 个体 / — 三元组';
  return `${filename} · ${version} · ${countText}`;
}

/** 编辑页页头（#648 P1-4 / #774）：文件名在前 + 27 / 26 口径，只读态也并入首行。 */
function ontologyEditSubtitle(
  guide: DomainGuide | null,
  sourceName: string,
  readOnly = false,
): string {
  const counts = guide?.runtime?.counts;
  const filename = ontologyDisplayName(guide, sourceName);
  const suffix = readOnly ? ' · 导入的本体 · 只读副本，保存已关闭' : '';
  if (!counts) return `${ontologySubtitle(guide, sourceName)}${suffix}`;
  const business = counts.business_classes ?? counts.classes;
  const countText = business !== counts.classes
    ? `${counts.classes} 类（业务 ${business}，含 owl:Thing）`
    : `${counts.classes} 类`;
  return `${filename} · ${countText}${suffix}`;
}

export default function App() {
  const route = useHashRoute();
  const backendOk = useAppStore((s) => s.backendOk);
  const backendInfo = useAppStore((s) => s.backendInfo);
  const setBackendOk = useAppStore((s) => s.setBackendOk);
  const setMaterialized = useAppStore((s) => s.setMaterialized);
  const setSource = useAppStore((s) => s.setSource);
  const setOntology = useAppStore((s) => s.setOntology);
  const setGraphData = useAppStore((s) => s.setGraphData);
  const setGraphGroups = useAppStore((s) => s.setGraphGroups);
  const setError = useAppStore((s) => s.setError);
  const notice = useAppStore((s) => s.notice);
  const setNotice = useAppStore((s) => s.setNotice);
  const setGuideHealth = useAppStore((s) => s.setGuideHealth);
  const setSelectedId = useAppStore((s) => s.setSelectedId);
  const error = useAppStore((s) => s.error);
  const setViewMode = useAppStore((s) => s.setViewMode);
  const sourceName = useAppStore((s) => s.sourceName);
  const ontology = useAppStore((s) => s.ontology);
  const ontologyMode = useAppStore((s) => s.ontologyMode);
  const setOntologyMode = useAppStore((s) => s.setOntologyMode);
  const setEditorRequest = useAppStore((s) => s.setEditorRequest);

  const [importOpen, setImportOpen] = useState(false);
  const [clearImportedOpen, setClearImportedOpen] = useState(false);
  const [exportOpen, setExportOpen] = useState(false);
  const [sourceOpen, setSourceOpen] = useState(false);
  // #401：关于 / 版本信息弹层（数据来自 store 里的 health，不额外请求）
  const [aboutOpen, setAboutOpen] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const sysVersion = backendOk
    ? String(backendInfo?.system_version ?? '').trim()
    : '';

  // 当前领域说明的唯一数据源：随 /api/domains 一起在 loadWorkspace 中刷新
  const [guide, setGuide] = useState<DomainGuide | null>(null);
  const [guideError, setGuideError] = useState<string | null>(null);
  const [guideLoading, setGuideLoading] = useState(false);
  // 待审建议数：页头 / tab 角标同源
  const [pendingSuggestions, setPendingSuggestions] = useState(0);
  // #395：智能体异步提交的「有新内容」提示（只提示，点一下才刷新）
  const [newContent, setNewContent] = useState(false);
  // 人确认刷新后递增：建议面板据此重读，不依赖页面重建
  const [contentRefreshToken, setContentRefreshToken] = useState(0);
  // 领域包切换器：清单来自 /api/domains（切换不落盘，进程重启回默认领域）
  const [domainInfo, setDomainInfo] = useState<DomainInfo | null>(null);
  // #679：领域包中心鉴权模式提示（本机可信 / 双 token）
  const [authWarning, setAuthWarning] = useState<string | null>(null);
  // #665：当前导入工作区 id（手动布局记忆键含它；非导入 / 读取失败为空）
  const [workspaceId, setWorkspaceId] = useState<string | null>(null);
  // 只有「真的切了领域」才重挂 CQ / 资料 / 接入页；首次从 null 变成已加载不应该重建整页。
  const [domainEpoch, setDomainEpoch] = useState(0);
  // #277：MCP 实际领域与 API 是否一致（未运行时不显示误导性的「已同步」）
  const [mcpSync, setMcpSync] = useState<McpSyncStatus | null>(null);
  const [mcpWarning, setMcpWarning] = useState<string | null>(null);
  const [domainBusy, setDomainBusy] = useState(false);
  const [domainNote, setDomainNote] = useState<string | null>(null);
  // #654 B-3：启动失败时，完整启动命令收进错误横幅的「?」详情，正文只说端口与结论。
  const [startupHelp, setStartupHelp] = useState<string | null>(null);

  // #374：图谱页内的 SPARQL 查询与命中高亮（查询文本由用户输入，不预置示例）。
  // 状态挂在 App，便于说明 / 质量视图跨视图回填后切到图谱执行。
  const [sparqlOpen, setSparqlOpen] = useState(false);
  const [sparqlText, setSparqlText] = useState('');
  const [sparqlBusy, setSparqlBusy] = useState(false);
  const [sparqlError, setSparqlError] = useState<string | null>(null);
  // #382：报错时若识别出「粘贴来的转义文本」，附上诊断与还原后的文本供一键重试
  const [sparqlEscapeFix, setSparqlEscapeFix] = useState<{
    unescaped: string;
    hint: string;
  } | null>(null);
  const [sparqlResult, setSparqlResult] = useState<QueryVisualResult | null>(null);
  // #534：查询口径——推理闭包（缺省，规则派生 / 物化结论可见）或断言图（只看写进去的数据）。
  const [sparqlReasoning, setSparqlReasoning] = useState<'owlrl' | 'none'>('owlrl');

  // 独立 selector（zustand getSnapshot 需稳定引用，禁止返回对象字面量）
  const editorCloseStore = useEditorStore((s) => s.closeEditor);
  const editorDirty = useEditorStore((s) => s.dirty);

  const domainDisplay = resolveDomainDisplayName(guide, domainInfo);
  const domainId = domainInfo?.current || guide?.domain || '';
  const domainNameFor = useCallback((id: string) => {
    const detail = domainInfo?.installed_details?.find((item) => item.name === id);
    if (detail?.display_name) return domainLabel(id, detail.display_name);
    if (id === domainId && domainDisplay) return domainDisplay;
    return id;
  }, [domainInfo, domainId, domainDisplay]);

  // 每次路由变化同步页面标题：视图 · 领域 · 本体工作台（#637 / #732）
  useEffect(() => {
    document.title = routeTitle(route, domainDisplay);
  }, [route, domainDisplay]);

  // 离开编辑视图且有未保存改动时拦截并提示（#637 3.2）
  const prevRouteRef = useRef<AppRoute['name']>(route.name);
  useEffect(() => {
    const prev = prevRouteRef.current;
    prevRouteRef.current = route.name;
    if (prev === 'ontology-edit' && route.name !== 'ontology-edit' && editorDirty) {
      const ok = window.confirm('有未保存的编辑修改，确定离开编辑视图？');
      if (!ok) navigate('#/ontology/edit', { replace: true });
    }
  }, [route.name, editorDirty]);

  /** 视图切换：默认 pushState（一级入口 / 视图 / 抽屉）。 */
  const go = useCallback((hash: string) => {
    navigate(hash);
  }, []);

  // 领域页 04「查一条推断依据」：切到图谱的推理视图，并选中一个个体看前提链。
  const openProofFromGuide = (subject?: string) => {
    navigate('/ontology/graph');
    setViewMode('diff');
    setSelectedId(subject || null);
  };

  // #534：04 规则样例的「填入查询框」——切到图谱、打开 SPARQL 面板并回填，不自动执行。
  const fillSparqlFromGuide = (query: string) => {
    navigate('/ontology/graph');
    setSparqlText(query);
    setSparqlOpen(true);
  };

  // 打开在线编辑视图：从画布跳转时记下定位请求，编辑器消费后自动切换分类并预填搜索。
  const openEditorView = (req?: { id: string; name: string; kind: 'class' | 'relation' | 'instance' }) => {
    if (req) setEditorRequest(req);
    navigate('/ontology/edit');
  };

  const proposeFromGuide = (category: string) => {
    navigate(routeHash('/ontology/advice', { category }));
  };

  const openRulesFromGuide = (slug?: string) => {
    navigate(slug
      ? routeHash('/ontology/quality', { rule: slug })
      : routeHash('/ontology/quality', { rules: 'open' }));
  };

  const openRuleFromGuide = (slug: string) => {
    navigate(routeHash('/ontology/quality', { rule: slug }));
  };

  // 挂载初始化 / 领域切换后刷新：健康检查 → 本体模式 → 物化数据 → 图谱分组 → 源码 → 领域清单
  // #19：health 失败提示"服务未启动"；materialized/source 失败提示"本体文件/加载问题"，不再误报
  const loadWorkspace = useCallback(async () => {
    try {
      const health = await api.health();
      setBackendOk(true, health);
      setStartupHelp(null);
    } catch (e) {
      setBackendOk(false);
      setError('无法连接当前服务，请确认 8001 端口推理服务已启动');
      setStartupHelp(
        `完整启动命令：cd <项目根目录> && make run；或 .venv/bin/uvicorn api.main:app --host 127.0.0.1 --port 8001。连接错误：${e instanceof Error ? e.message : String(e)}`,
      );
      return;
    }
    try {
      const st = await api.status();
      setOntologyMode(st.mode);
    } catch {
      setOntologyMode(null);
    }
    // 后端断言图是合并草图的底图；解析源码后要用它重建一份「模型 + 实例事实」的图谱。
    let baseAsserted = null;
    try {
      const mat = await api.materialized();
      setMaterialized(mat);
      baseAsserted = mat.asserted;
      // 先不画：等源码解析出草图模型后一次性画「模型 + 实例事实」，
      // 否则会出现后端短名（Agent）与草图 id（agent）并存的瞬间双节点。
    } catch (e) {
      setError(`本体加载/物化失败：${e instanceof Error ? e.message : String(e)}\n请检查当前本体文件是否可读（通用模式下文件缺失时重载本体或重启服务恢复默认本体）。`);
    }
    // 图谱分组是**可选**的展示约定：拿不到就回落到 类/个体 两色，
    // 所以这里静默降级、不进错误横幅——为了配色去拿一个红色提示打断读图，不值当。
    try {
      const { groups } = await api.graphGroups();
      setGraphGroups(groups ?? []);
    } catch {
      setGraphGroups([]);
    }
    // #665：导入工作区 id 参与手动布局记忆键；拿不到就退回 domain + view（不提示、不阻断读图）
    try {
      const workspaces = await api.listOntologyWorkspaces();
      setWorkspaceId(workspaces.current ?? null);
    } catch {
      setWorkspaceId(null);
    }
    try {
      const src = await api.source();
      setSource(src.content, src.display_name ?? src.filename, src.format);
      try {
        const { ontology } = parseRDF(src.content);
        setOntology(ontology);
        // 草图画布与右侧编辑框共用同一份 Ontology：以模型为准重建节点，
        // 结构边按 parent / types 生成，个体事实边从断言图保留（#91 §5）。
        setGraphData(mergeOntologyIntoGraph(baseAsserted, null, ontology));
      } catch {
        // 默认本体含 parser 未覆盖的公理时：保留后端图数据，模型置空
        setOntology(null);
        if (baseAsserted) setGraphData(baseAsserted);
      }
    } catch (e) {
      if (baseAsserted) setGraphData(baseAsserted);
      setError(`OWL 源码读取失败：${e instanceof Error ? e.message : String(e)}\n本体文件可能缺失，可重新加载本体或重启服务恢复默认本体。`);
    }
    // 领域清单是切换器的数据源：拿不到就禁用下拉，但读图不受影响
    let latestDomainInfo: DomainInfo | null = null;
    try {
      latestDomainInfo = await api.domains();
      setDomainInfo(latestDomainInfo);
    } catch {
      setDomainInfo(null);
    }
    // #679 / #681 / #755：鉴权模式提示只在接入页展示，文案按使用者口径（不写环境变量名）
    try {
      const auth = await api.authStatus();
      if (auth.mode === 'local') {
        setAuthWarning('当前为本机可信模式，仅本机可访问。外部智能体接入请在本页配置 MCP 地址与项目级 AGENT_TOKEN。');
      } else if (auth.mode === 'token') {
        setAuthWarning('当前为双 token 模式：写操作需 ADMIN_TOKEN，智能体用项目级 AGENT_TOKEN。');
      } else {
        setAuthWarning(null);
      }
    } catch {
      setAuthWarning(null);
    }
    // #277：MCP 领域同步状态；读不到就当作未运行，不显示「已同步」
    try {
      setMcpSync(await api.mcpSyncStatus());
    } catch {
      setMcpSync(null);
    }
    // 待审建议数：角标要在打开建议视图之前就正确，因此随工作区一起刷新。
    try {
      const advice = await api.adviceList();
      setPendingSuggestions(advice.counts.pending);
    } catch {
      setPendingSuggestions(0);
    }
    // 当前领域说明：声明 + 实测 + 对账一次拿到。失败时清空而不是拿上一次
    // 缓存当现状——换包后若接口不可用，页面必须明确说"读不到"。
    setGuideLoading(true);
    try {
      let nextGuide = await api.guide();
      // #737：当前领域以服务端为单一事实源；若清单与说明不一致，主动校正并提示，
      // 不静默保留旧值（例如切换后页头显示新领域、页面仍是旧领域）。
      if (latestDomainInfo?.current && nextGuide.domain && nextGuide.domain !== latestDomainInfo.current) {
        const corrected = await api.domains();
        latestDomainInfo = corrected;
        setDomainInfo(corrected);
        nextGuide = await api.guide();
        const label = corrected.display_name || corrected.current;
        setDomainNote(`已按服务端校正当前领域包为 ${label}`);
        window.setTimeout(() => setDomainNote(null), 4000);
      }
      setGuide(nextGuide);
      setGuideHealth(nextGuide.runtime.health ?? null);
      setGuideError(null);
    } catch (e) {
      setGuide(null);
      setGuideHealth(null);
      setGuideError(`无法读取当前领域信息：${e instanceof Error ? e.message : String(e)}`);
    } finally {
      setGuideLoading(false);
    }
  }, [setBackendOk, setMaterialized, setSource, setOntology, setGraphData, setGraphGroups, setError, setOntologyMode, setGuideHealth]);

  useEffect(() => {
    void loadWorkspace();
  }, [loadWorkspace]);

  /**
   * #395 内容探测（图谱视图）：只比对指纹，不调用任何会改页面的加载函数。
   *
   * 信号：
   *  - 建议：`updated_at` + 待审数 + 总数 + 最新一条的 `created_at`；
   *  - 本体：`pending_changes` / `dirty` / 文件名。
   * 只读、失败静默；编辑态保护由「只挂提示、点了才刷新」保证。
   */
  const graphProbe = useContentProbe({
    enabled: route.name === 'ontology-graph' && backendOk,
    resetKey: `${domainInfo?.current ?? ''}|${sourceName}`,
    probe: async () => {
      const [advice, status] = await Promise.all([api.adviceList(), api.status()]);
      return JSON.stringify([
        advice.updated_at ?? '',
        advice.counts.pending,
        advice.counts.total,
        advice.proposals[0]?.created_at ?? '',
        status.pending_changes,
        status.dirty,
        status.ontology,
      ]);
    },
    onChanged: () => setNewContent(true),
  });

  /** 人确认后刷新：重读工作区 + 重读建议面板 + 清提示 / 重置基线 */
  const refreshGraphContent = useCallback(async () => {
    if (refreshing) return;
    setRefreshing(true);
    setNewContent(false);
    graphProbe.reset();
    setContentRefreshToken((value) => value + 1);
    try {
      await loadWorkspace();
    } finally {
      setRefreshing(false);
    }
  }, [graphProbe.reset, loadWorkspace, refreshing]);

  // 换领域 / 换本体后旧提示没有意义（基线由 resetKey 负责重建）
  useEffect(() => {
    setNewContent(false);
  }, [domainInfo?.current, sourceName]);

  // #131：导入的本体先看「我声明的模型长什么样」——推理全貌是第二步诉求。
  // 只在模式切换时改默认值，用户之后手动切视图不受影响。
  useEffect(() => {
    if (ontologyMode === 'imported') setViewMode('asserted');
  }, [ontologyMode, setViewMode]);

  // #126：成功提示不常驻——给足读完三行体检结论的时间，然后自动收起；
  // 用户也可以点 × 立即关闭。
  useEffect(() => {
    if (!notice) return;
    const timer = window.setTimeout(() => setNotice(null), 12000);
    return () => window.clearTimeout(timer);
  }, [notice, setNotice]);

  // Esc 清除图谱选中：此前只能点空白处，键盘用户没有退路。
  // 弹窗自己处理 Esc（useDialogA11y），输入框里的 Esc 保持浏览器默认。
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return;
      if (document.querySelector('.modal-backdrop')) return;
      const t = e.target as HTMLElement | null;
      if (t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.tagName === 'SELECT' || t.isContentEditable)) return;
      if (useAppStore.getState().selectedId) setSelectedId(null);
    };
    document.addEventListener('keydown', onKeyDown);
    return () => document.removeEventListener('keydown', onKeyDown);
  }, [setSelectedId]);

  // 在线编辑有未保存修改时，刷新 / 关标签页要拦一道——编辑器不再是唯一的编辑入口，
  // 浏览器的默认关闭行为不能绕过 dirty（P0：改动不许无声消失）。
  useEffect(() => {
    if (!editorDirty) return;
    const onBeforeUnload = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = '';
    };
    window.addEventListener('beforeunload', onBeforeUnload);
    return () => window.removeEventListener('beforeunload', onBeforeUnload);
  }, [editorDirty]);

  /**
   * 领域切换 / 重载的公共流程。
   *
   * 后端把「失败保持原状」做在了 activate 里（400 + 旧领域继续服务），
   * 所以这里失败只提示、不回滚任何前端状态——回滚反而会把正确的现状改坏。
   */
  const runDomainAction = async (label: string, action: () => Promise<{ domain: string; triples?: number; mcp_synced?: boolean; mcp_error?: string | null }>) => {
    if (domainBusy) return;
    // 内存改动不会跟着领域走：切走就没了，先拦一道
    if (editorDirty && !window.confirm(`在线编辑器有未保存的修改，${label}会丢掉这些修改。继续？`)) return;
    setDomainBusy(true);
    setDomainNote(`${label}中…`);
    setError(null);
    try {
      const res = await action();
      setSelectedId(null);
      // 上一个领域的编辑模型不能带进新本体：清掉在线编辑，下次进入编辑视图重新拉取
      editorCloseStore();
      setGuide(null);
      setDomainEpoch((value) => value + 1);
      await loadWorkspace();
      setDomainNote(`${label}完成：${res.domain}${typeof res.triples === 'number' ? ` · ${res.triples} 三元组` : ''}`);
      window.setTimeout(() => setDomainNote(null), 4000);
      // #277 R12：领域切换成功、MCP 未跟上时给 warning（不是错误）
      if (res.mcp_synced === false) {
        setMcpWarning(`领域已切换，但 MCP 服务未同步：${res.mcp_error || '未知原因'}。智能体暂时还在用旧领域。`);
      } else {
        setMcpWarning(null);
      }
    } catch (e) {
      setDomainNote(null);
      setError(`${label}失败（后端保证当前领域仍可用）：${e instanceof Error ? e.message : String(e)}`);
    } finally {
      setDomainBusy(false);
    }
  };

  const syncMcpNow = async () => {
    setDomainBusy(true);
    try {
      const res = await api.syncMcpDomain();
      setMcpSync(res);
      if (res.mcp_synced === false) {
        setMcpWarning(`MCP 同步失败：${res.mcp_error || res.reason || '未知原因'}`);
      } else {
        setMcpWarning(null);
        setDomainNote(`MCP 已同步：${domainNameFor(res.mcp_domain || res.api_domain)} · ${res.tools ?? '—'} 个工具`);
        window.setTimeout(() => setDomainNote(null), 4000);
      }
    } catch (e) {
      setMcpWarning(`MCP 同步失败：${e instanceof Error ? e.message : String(e)}`);
    } finally {
      setDomainBusy(false);
    }
  };

  // 节点角标：blocker 优先于 required（#91 S8，取消底部常驻校验清单）
  const issueLevels = useMemo(() => {
    const levels: Record<string, 'blocker' | 'required'> = {};
    if (!ontology) return levels;
    for (const issue of validateOntology(ontology)) {
      if (!issue.targetId) continue;
      if (issue.level === 'blocker' || !levels[issue.targetId]) levels[issue.targetId] = issue.level;
    }
    return levels;
  }, [ontology]);

  const primaryActive = (object: string | null) => route.object === object;

  const ontologyTabItems = ONTOLOGY_TABS.map((tab) => (
    tab.key === 'ontology-advice' && pendingSuggestions > 0
      ? { ...tab, badge: pendingSuggestions }
      : tab
  ));

  const accessSubtitle = route.name === 'access-roster'
    ? '谁在用'
    : route.name === 'access-roles'
      ? '有哪些外部智能体、各自在哪个岗位'
      : route.name === 'access-mcp'
        ? (
          <span className="access-subtitle-mcp">
            把当前领域接进你的 MCP 客户端
            <HelpTip text="当前领域的完整 MCP 配置只在本页渲染一份；项目开发通道（/mcp/project）按项目配置，配置与 AGENT_TOKEN 在领域包对应项目的交接里。" />
          </span>
        )
        : '接入';

  // #753：编辑页自己锁定视口，由中间 .ef-workspace 滚动；不能挂 app-main--scroll，
  // 否则 > * { flex: 0 0 auto } 会把编辑面板撑成内容高度，内部滚动失效。
  const mainScroll = route.name !== 'ontology-graph'
    && route.name !== 'ontology-edit'
    && !route.name.startsWith('cq-')
    && route.name !== 'materials'
    && route.name !== 'materials-extracts';

  const renderOverview = () => (
    <OverviewPage
      key={`home-${domainEpoch}-${domainInfo?.current ?? ''}`}
      onImport={() => setImportOpen(true)}
      activeCardId={route.name === 'capability' ? route.capabilityId ?? null : null}
      onOpenCard={(id) => go(routeHash(`/overview/capability/${encodeURIComponent(id)}`))}
      onCloseCard={() => navigate('#/overview', { replace: true })}
      domainName={domainDisplay}
      breadcrumbs={route.breadcrumbs}
      onClearSample={() => go('#/domains/imported')}
    />
  );

  const renderOntology = () => (
    <>
      <PageHeader
        title="本体"
        domainName={domainDisplay}
        breadcrumbs={route.breadcrumbs}
        subtitle={route.name === 'ontology-edit'
          ? ontologyEditSubtitle(guide, sourceName, ontologyMode === 'imported')
          : ontologySubtitle(guide, sourceName)}
      />
      <ViewTabs
        className="ontology-tabs"
        idPrefix="ontology-view"
        ariaLabel="本体视图切换"
        active={route.name}
        items={ontologyTabItems}
      />
      {route.name === 'ontology-graph' && (
        <>
          {ontologyMode === 'generic' && (
            <div className="mode-banner">
              当前为非默认本体（通用模式）：领域推理（能力匹配 / 任务编排 / 合规冲突检测）不可用；图谱 / 物化 / SPARQL 不受影响。重启服务可恢复默认本体。
            </div>
          )}
          {/* #55：推理提示横幅——Inspector 能给出依据后，才敢说「点任意虚线看依据」 */}
          <InferenceNotice />
          {newContent && (
            <NewContentBanner
              label="智能体提交了新内容"
              hint="页面不会自动刷新，编辑中的内容不受影响"
              onRefresh={() => void refreshGraphContent()}
            />
          )}
          <OntologyGraphView
            domainId={domainId}
            workspaceId={workspaceId ?? undefined}
            graphLayout={guide?.runtime?.graph_layout ?? null}
            refreshing={refreshing}
            onRefresh={() => void refreshGraphContent()}
            onEdit={() => openEditorView()}
            onEditFor={(req) => openEditorView(req)}
            focusHref={route.hash}
            issueLevels={issueLevels}
            sparqlOpen={sparqlOpen}
            setSparqlOpen={setSparqlOpen}
            sparqlText={sparqlText}
            setSparqlText={setSparqlText}
            sparqlReasoning={sparqlReasoning}
            setSparqlReasoning={setSparqlReasoning}
            sparqlBusy={sparqlBusy}
            setSparqlBusy={setSparqlBusy}
            sparqlError={sparqlError}
            setSparqlError={setSparqlError}
            sparqlEscapeFix={sparqlEscapeFix}
            setSparqlEscapeFix={setSparqlEscapeFix}
            sparqlResult={sparqlResult}
            setSparqlResult={setSparqlResult}
          />
        </>
      )}
      {route.name === 'ontology-edit' && (
        <OntologyEditView key={`editor-${domainInfo?.current ?? ''}-${sourceName}`} />
      )}
      {route.name === 'ontology-advice' && (
        <OntologyAdviceView
          key={`advice-${domainInfo?.current ?? 'domain'}`}
          review={route.params.get('review') || ''}
          category={route.params.get('category') || ''}
          refreshToken={contentRefreshToken}
          onPendingChange={setPendingSuggestions}
          onBaselineReset={graphProbe.reset}
          onApplied={() => void loadWorkspace()}
        />
      )}
      {route.name === 'ontology-quality' && (
        <OntologyQualityView
          guide={guide}
          guideLoading={guideLoading}
          guideError={guideError}
          onRetryGuide={() => void loadWorkspace()}
          domainName={domainDisplay}
          breadcrumbs={route.breadcrumbs}
          onFillSparql={fillSparqlFromGuide}
          onOpenProof={openProofFromGuide}
          embedded
        />
      )}
      {route.name === 'ontology-guide' && (
        <OntologyGuideView
          guide={guide}
          error={guideError}
          loading={guideLoading}
          onRetry={() => void loadWorkspace()}
          domainName={domainDisplay}
          breadcrumbs={route.breadcrumbs}
          onImport={() => setImportOpen(true)}
          onReloadDomain={() => void runDomainAction('重载领域', () => api.reloadDomain())}
          onSwitchDomain={(name) => void runDomainAction('切换领域', () => api.activateDomain(name))}
          mcpSync={mcpSync}
          onPropose={proposeFromGuide}
          onOpenProof={openProofFromGuide}
          onFillSparql={fillSparqlFromGuide}
          onOpenRules={openRulesFromGuide}
          onOpenRule={openRuleFromGuide}
          embedded
        />
      )}
    </>
  );

  const renderDomains = () => (
    <DomainsPage
      key={`domains-${route.name}-${route.params.get('project') ?? ''}-${route.params.get('devdocs') ?? ''}`}
      active={route.name}
      domainName={domainDisplay}
      projectId={route.params.get('project') || ''}
      initialDevSpecOpen={route.params.get('devdocs') === '1'}
      initialNewProject={route.params.get('new') === '1'}
      onWorkspaceChanged={() => void loadWorkspace()}
      onOpenImport={() => setImportOpen(true)}
    />
  );

  const renderAccess = () => (
    <>
      <PageHeader
        title="接入"
        domainName={domainDisplay}
        breadcrumbs={route.breadcrumbs}
        subtitle={<span>{accessSubtitle}</span>}
      />
      {authWarning && (
        <div className="notice-banner" role="status">{authWarning}</div>
      )}
      <ViewTabs
        className="access-tabs"
        idPrefix="access-view"
        ariaLabel="接入视图切换"
        active={route.name}
        items={ACCESS_TABS}
      />
      {route.name === 'access-roster' && (
        <AgentsPage key={`roster-${domainEpoch}-${domainInfo?.current ?? ''}`} mode="roster" embedded />
      )}
      {route.name === 'access-roles' && (
        <AgentIdentitiesPage key={`identities-${domainEpoch}-${domainInfo?.current ?? ''}`} />
      )}
      {route.name === 'access-mcp' && (
        <McpConfigPanel
          key={`mcp-${domainEpoch}-${domainInfo?.current ?? ''}`}
          guide={guide}
          loading={guideLoading}
          error={guideError}
          onRetryGuide={() => void loadWorkspace()}
          mcpSync={mcpSync}
          onSyncMcp={() => void syncMcpNow()}
          domainName={domainDisplay}
        />
      )}
    </>
  );

  return (
    <div className={`app${route.name === 'ontology-edit' ? ' app--edit-viewport' : ''}`}>
      <header className="app-header app-header-ia">
        {/* #637 页头三层：导航层 / 状态层 / 动作层 */}
        <div className="app-header-layer app-header-nav-layer">
          <div className="app-brand">
            <h1>本体工作台</h1>
            <span className="app-sub">本体推理 · OWL 2 RL 推理</span>
          </div>
          <nav className="app-nav" aria-label="页面切换">
            {PRIMARY_NAV.map((item) => {
              const active = primaryActive(item.object);
              return (
                <a
                  key={item.object}
                  href={item.href}
                  className={active ? 'active' : ''}
                  title={item.title}
                  aria-current={active ? 'page' : undefined}
                  onClick={(event) => {
                    event.preventDefault();
                    go(item.href);
                  }}
                >
                  {item.label}
                </a>
              );
            })}
          </nav>
        </div>

        <div className="app-header-layer app-header-status-layer">
          {/* #137 R1：页头只保留领域下拉这一个名字显示；红色徽标改为「只读」状态标签。
              #732 / #737：标签保持「当前领域包」，与主导航「领域包」（管理面）区分；
              运行态切换不落盘，管理已安装 / 开发中 / 导入本体 / 安装记录见「领域包」。 */}
          <div className="domain-switch" title="当前领域包（运行态选择器；切换不落盘，重启服务回默认领域。管理面见「领域包」）">
            <span className="domain-label">当前领域包</span>
            <select
              aria-label="当前领域包（切换不落盘，重启服务回默认领域）"
              value={domainInfo?.current ?? ''}
              disabled={domainBusy || !domainInfo}
              aria-busy={!domainInfo}
              onChange={(e) => {
                const next = e.target.value;
                if (next === '__manage_domains__') {
                  go('#/domains/installed');
                  return;
                }
                if (!next || next === domainInfo?.current) return;
                void runDomainAction('切换领域', () => api.activateDomain(next));
              }}
            >
              {domainInfo ? (
                <>
                  {/* 当前领域不在 installed 里（「导入的本体」/ 异常状态）也要能
                      显式显示：展示名用后端给的 display_name，不把 imported 这种
                      内部标识挂到页头。 */}
                  {!domainInfo.installed.includes(domainInfo.current) && (
                    <option
                      value={domainInfo.current}
                      title={displayDomain(domainInfo.current, domainInfo.display_name)}
                    >
                      {domainInfo.display_name || domainInfo.current}
                    </option>
                  )}
                  {domainInfo.installed.map((n) => {
                    const detail = domainInfo.installed_details?.find((item) => item.name === n);
                    const label = domainLabel(n, detail?.display_name);
                    return (
                      <option
                        key={n}
                        value={n}
                        title={displayDomain(n, detail?.display_name)}
                      >
                        {label}
                      </option>
                    );
                  })}
                </>
              ) : (
                <option value="">同步中…</option>
              )}
              <option value="__manage_domains__">管理领域包</option>
            </select>
            {(ontologyMode === 'generic' || ontologyMode === 'imported') && (
              <span
                className="mode-dot"
                role="img"
                aria-label={ontologyMode === 'imported' ? '本体只读' : '通用模式'}
                title={ontologyMode === 'imported'
                  ? '本体是导入的只读副本：本体结构不可改；CQ 题集仍可编辑、评估与导出'
                  : '通用模式：领域专属推理不可用；CQ 题集仍可编辑'}
              />
            )}
            {mcpSync?.degraded && (
              <span
                className="mode-badge mcp-warn"
                title={mcpSync.degraded_reason || 'MCP 以 --domain imported 启动但没有导入态本体，已降级到默认领域'}
              >
                MCP 降级运行
              </span>
            )}
            {mcpSync?.running && (
              mcpSync.synced ? (
                <span
                  className="mode-badge mcp-ok"
                  title={`MCP 已同步（${mcpSync.mcp_domain}）· ${mcpSync.domain_tools ?? 0} 个领域工具 / ${mcpSync.tools ?? 0} 个总数`}
                >
                  MCP 已同步
                </span>
              ) : (
                <button
                  type="button"
                  className="mode-badge mcp-warn mcp-action"
                  disabled={domainBusy}
                  aria-label="MCP 未同步，点击立即同步"
                  title={`${mcpSyncReason(mcpSync, domainNameFor)}；点击立即同步`}
                  onClick={() => void syncMcpNow()}
                >
                  MCP 未同步
                </button>
              )
            )}
            {domainNote && <span className="domain-note">{domainNote}</span>}
          </div>
        </div>

        <div className="app-header-right app-header-layer app-header-actions-layer">
          <span
            className={`health health-dot${backendOk ? ' ok' : ''}`}
            role="status"
            title={backendOk
              ? `后端已连接${sysVersion ? ` · 系统版本 v${sysVersion}` : ''}`
              : '后端未连接：请确认服务已启动'}
          >
            <span className="sr-only">
              {backendOk ? '后端已连接' : '后端未连接'}
              {backendOk && sysVersion && (
                <span className="app-version" title={`系统版本 v${sysVersion}（发版号，与 git tag 一致）`}>
                  {' · '}v{sysVersion}
                </span>
              )}
            </span>
          </span>
          {/* #640 P1-1：任何宽度只留一个主操作「导入」+「更多」；其余动作按组收进菜单。 */}
          <button type="button" className="header-primary" onClick={() => setImportOpen(true)}>
            导入
          </button>
          <OverflowMenu id="header" className="header-more" title="更多动作">
            {/* #741：更多只放系统动作；页面导航在 ≤900px 由横向可滚动胶囊条承担。 */}
            <span className="overflow-group-label">本体文件</span>
            <button type="button" onClick={() => setImportOpen(true)}>导入</button>
            {ontologyMode === 'imported' && (
              <button type="button" onClick={() => setClearImportedOpen(true)}>管理导入数据</button>
            )}
            <button type="button" onClick={() => setExportOpen(true)}>导出</button>
            <button type="button" onClick={() => setSourceOpen(true)} disabled={!sourceName}>OWL 源码</button>
            <span className="overflow-group-label">系统</span>
            <button
              type="button"
              onClick={() => void runDomainAction('重载领域', () => api.reloadDomain())}
              disabled={domainBusy || !domainInfo}
              title="L2 重载：重读领域代码（adapter.py）并重建引擎；改了领域 Python 代码后用它（L1 重载本体不会重跑包代码）"
            >
              重载
            </button>
            <a href="/api-docs" target="_blank" rel="noreferrer">API 文档</a>
            <button type="button" onClick={() => setAboutOpen(true)}>关于本系统</button>
          </OverflowMenu>
        </div>
      </header>

      <main className={`app-main${mainScroll ? ' app-main--scroll' : ''}`}>
        {mcpWarning && (
          <div className="notice-banner warn" role="status">
            <span>{mcpWarning}</span>
            <button type="button" className="btn link" onClick={() => void syncMcpNow()} disabled={domainBusy}>
              立即同步
            </button>
            <button type="button" className="btn link" onClick={() => setMcpWarning(null)}>知道了</button>
          </div>
        )}
        {notice && (
          <div className="notice-banner app-notice" role="status">
            <span className="app-notice-text">{notice}</span>
            <button
              type="button"
              className="app-notice-close"
              aria-label="关闭提示"
              title="关闭提示"
              onClick={() => setNotice(null)}
            >
              ×
            </button>
          </div>
        )}
        {error && (
          <div className="error-banner" role="alert">
            <span className="error-banner-text">{error}</span>
            {startupHelp && <HelpTip text={startupHelp} />}
          </div>
        )}

        {(route.name === 'overview' || route.name === 'capability') && renderOverview()}

        {route.object === 'ontology' && renderOntology()}

        {route.object === 'materials' && (
          <MaterialsPage
            key={`materials-${domainEpoch}`}
            domainName={domainDisplay}
            domainId={domainId}
          />
        )}

        {route.object === 'cq' && (
          <CqPage key={`cq-${domainEpoch}`} />
        )}

        {route.object === 'domains' && renderDomains()}

        {route.object === 'access' && renderAccess()}

        {route.name === 'not-found' && (
          <NotFoundPage
            attemptedHash={route.hash}
            breadcrumbs={route.breadcrumbs}
            domainName={domainDisplay}
          />
        )}
      </main>

      {importOpen && (
        <ImportModal
          onClose={() => setImportOpen(false)}
          onSynced={loadWorkspace}
        />
      )}
      {clearImportedOpen && (
        <ClearImportedModal
          onClose={() => setClearImportedOpen(false)}
          onSynced={loadWorkspace}
        />
      )}
      {exportOpen && <ExportDialog onClose={() => setExportOpen(false)} />}
      {sourceOpen && <SourceView onClose={() => setSourceOpen(false)} />}
      {aboutOpen && <AboutDialog onClose={() => setAboutOpen(false)} />}
    </div>
  );
}
