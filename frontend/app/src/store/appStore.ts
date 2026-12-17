import { create } from 'zustand';
import type { Ontology } from '../data/ontology';
import type { GraphData, GraphGroup, GuideHealth, MaterializedStats } from '../api/client';
import { isNoticeDismissed } from '../lib/inferenceBanner';
import {
  DEFAULT_GRAPH_PREFS,
  loadGraphPrefs,
  resetGraphPrefs as clearStoredGraphPrefs,
  saveGraphPrefs,
} from '../lib/graphPrefs';
import type { GraphPrefs } from '../lib/graphPrefs';
import type { GraphViewMode } from '../lib/graphLayout/types';

export type ViewMode = GraphViewMode;

interface AppState {
  // 后端连接状态
  backendOk: boolean;
  backendInfo: Record<string, unknown> | null;
  // 当前本体（本地模型，来自默认本体 / 导入解析）
  ontology: Ontology | null;
  // 后端图数据（/api/domains/current/ontology，领域图）与物化数据
  graphData: GraphData | null;
  // 领域声明的图谱分组（上色 / 图例）；未声明的领域为空数组
  graphGroups: GraphGroup[];
  materialized: {
    asserted: GraphData | null;
    inferred: GraphData | null;
    stats: MaterializedStats | null;
  };
  // 原始 OWL 文本
  sourceXml: string;
  sourceName: string;
  /** 实际格式（#405）：xml / turtle / nt / n3 / json-ld；源码高亮与下载 MIME 据此选择。 */
  sourceFormat: string;
  // 视图模式
  viewMode: ViewMode;
  // 是否已同步到后端推理引擎（通用模式）
  syncedToBackend: boolean;
  error: string | null;
  // #126：成功通道。导入同步成功的好消息走绿色 notice，不再借用红色 error 横幅；
  // null 表示没有提示。
  notice: string | null;
  // #129：当前本体体检（分型 / 预期 / 下一步），来自 guide.runtime.health。
  // 图谱侧板据此给「下一步」，不用再自己猜导入后该看什么。
  guideHealth: GuideHealth | null;
  // 图谱选中项（节点 id 或 "edge|{edgeId}"；新建关系草稿为 "sketch|rel|{id}"）
  selectedId: string | null;
  // 新建元素后需要聚焦的编辑框（ElementEditor 消费一次）
  editorFocusId: string | null;
  // 从画布「在在线编辑器中修改 →」跳转时的定位请求：打开编辑器后切到对应分类并预填搜索。
  // null 表示没有待处理的跳转；OntologyEditor 消费一次后清空。
  editorRequest: { id: string; name: string; kind: 'class' | 'relation' | 'instance' } | null;
  // 本体模式（default=预置领域，imported=导入的本体，generic=旧版通用模式；null=未知）
  ontologyMode: 'default' | 'imported' | 'generic' | null;
  // #55：推理提示横幅的关闭标记。一个全局开关（不按视图分别记忆）——三个文案
  // 是同一件事的三个角度，关掉一个说明已经明白。初始值来自 sessionStorage，
  // 本次会话内有效；读写入口在 lib/inferenceBanner，store 只做跨组件的响应式镜像。
  noticeDismissed: boolean;
  // #134：窄屏「更多」菜单同一时刻只开一个。存菜单 id（页头 / 图谱工具栏…），
  // null = 全关；点外部由 OverflowMenu 统一关闭。
  openOverflow: string | null;
  // #635：图谱画布个人偏好（节点间距 / 标签字号），浏览器本地持久化；
  // 与「标签」开关、视图模式、选中项分离，恢复默认不动那四项。
  graphPrefs: GraphPrefs;
  // #650 P1-2：图谱画布当前实际可见连线数（去重后），供推理横幅与全量口径并列展示；
  // null = 画布尚未挂载或未上报。
  graphVisibleEdges: number | null;

  setBackendOk: (ok: boolean, info?: Record<string, unknown>) => void;
  setOntology: (o: Ontology | null) => void;
  setGraphData: (g: GraphData | null) => void;
  setGraphGroups: (g: GraphGroup[]) => void;
  setMaterialized: (m: AppState['materialized']) => void;
  setSource: (xml: string, name: string, format?: string) => void;
  setViewMode: (m: ViewMode) => void;
  setSynced: (v: boolean) => void;
  setError: (e: string | null) => void;
  setNotice: (n: string | null) => void;
  setGuideHealth: (h: GuideHealth | null) => void;
  setSelectedId: (id: string | null) => void;
  setEditorFocusId: (id: string | null) => void;
  setEditorRequest: (r: AppState['editorRequest']) => void;
  setOntologyMode: (m: 'default' | 'imported' | 'generic' | null) => void;
  setNoticeDismissed: (v: boolean) => void;
  setOpenOverflow: (id: string | null) => void;
  setGraphPrefs: (v: GraphPrefs) => void;
  resetGraphPrefs: () => void;
  setGraphVisibleEdges: (count: number | null) => void;
}

export const useAppStore = create<AppState>((set) => ({
  backendOk: false,
  backendInfo: null,
  ontology: null,
  graphData: null,
  graphGroups: [],
  materialized: { asserted: null, inferred: null, stats: null },
  sourceXml: '',
  sourceName: '',
  sourceFormat: 'xml',
  // #640 裁定：画布默认「推理全貌」（materialized）——结构优先、默认推理全貌，
  // 三档视图与切换按钮全部保留，用户可主动切到「推理新增」。
  viewMode: 'materialized',
  syncedToBackend: false,
  error: null,
  notice: null,
  guideHealth: null,
  selectedId: null,
  editorFocusId: null,
  editorRequest: null,
  ontologyMode: null,
  noticeDismissed: isNoticeDismissed(),
  openOverflow: null,
  graphPrefs: loadGraphPrefs(),
  graphVisibleEdges: null,

  setBackendOk: (ok, info) => set({ backendOk: ok, backendInfo: info ?? null }),
  setOntology: (o) => set({ ontology: o }),
  setGraphData: (g) => set({ graphData: g }),
  setGraphGroups: (g) => set({ graphGroups: g }),
  setMaterialized: (m) => set({ materialized: m }),
  setSource: (xml, name, format) => set({
    sourceXml: xml,
    sourceName: name,
    sourceFormat: format || 'xml',
  }),
  setViewMode: (m) => set({ viewMode: m }),
  setSynced: (v) => set({ syncedToBackend: v }),
  setError: (e) => set({ error: e }),
  setNotice: (n) => set({ notice: n }),
  setGuideHealth: (h) => set({ guideHealth: h }),
  setSelectedId: (id) => set({ selectedId: id }),
  setEditorFocusId: (id) => set({ editorFocusId: id }),
  setEditorRequest: (r) => set({ editorRequest: r }),
  setOntologyMode: (m) => set({ ontologyMode: m }),
  setNoticeDismissed: (v) => set({ noticeDismissed: v }),
  setOpenOverflow: (id) => set({ openOverflow: id }),
  // 先写内存再持久化：localStorage 不可用时当次会话照常生效
  setGraphPrefs: (v) => {
    set({ graphPrefs: v });
    saveGraphPrefs(v);
  },
  resetGraphPrefs: () => {
    set({ graphPrefs: { ...DEFAULT_GRAPH_PREFS } });
    clearStoredGraphPrefs();
  },
  setGraphVisibleEdges: (count) => set({ graphVisibleEdges: count }),
}));
