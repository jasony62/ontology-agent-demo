import { useCallback, useEffect, useState } from 'react';

/**
 * #637 五对象信息架构的唯一路由解析与导航工具。
 *
 * 约定：
 *  - 对象 / 视图 / 能力卡抽屉进 hash（`#/...`），筛选参数进 hash query；
 *  - 一级入口切换、视图切换、抽屉打开用 pushState；同视图筛选变化用 replaceState；
 *  - 旧地址（#home / #graph / #guide / #agents / #cq* / #materials*）经兼容层
 *    一次性映射到新地址并保留 query，兼容层至少保留两个发布版本。
 */

export type PrimaryObject = 'overview' | 'ontology' | 'materials' | 'cq' | 'domains' | 'access';

export type RouteName =
  | 'overview'
  | 'capability'
  | 'ontology-graph'
  | 'ontology-edit'
  | 'ontology-advice'
  | 'ontology-quality'
  | 'ontology-guide'
  | 'materials'
  | 'materials-extracts'
  | 'cq-overview'
  | 'cq-cases'
  | 'cq-training'
  | 'domains-installed'
  | 'domains-projects'
  | 'domains-imported'
  | 'domains-audit'
  | 'access-roster'
  | 'access-roles'
  | 'access-mcp'
  | 'not-found';

export interface Breadcrumb {
  label: string;
  hash?: string;
}

export interface AppRoute {
  name: RouteName;
  /** 所属一级对象；404 为 null */
  object: PrimaryObject | null;
  view: string;
  /** 规范化后的 hash（含 query） */
  hash: string;
  /** hash 内 path（不含 # 与 query），如 /ontology/graph */
  path: string;
  params: URLSearchParams;
  capabilityId?: string;
  materialId?: string;
  /** 页面标题里的视图名 */
  title: string;
  breadcrumbs: Breadcrumb[];
}

export interface PrimaryNavItem {
  object: PrimaryObject;
  label: string;
  href: string;
  /** 该对象下任一视图都高亮 */
  match: RouteName[];
  /** 语义说明（#732）：仅同名易混对象需要，用 title 承载不新增常驻文字 */
  title?: string;
}

// #738：按真实主线排序——概览 / 领域包 / 资料 / CQ / 本体 / 接入（入口仍 6 个）。
export const PRIMARY_NAV: PrimaryNavItem[] = [
  {
    object: 'overview',
    label: '概览',
    href: '#/overview',
    match: ['overview', 'capability'],
  },
  {
    object: 'domains',
    label: '领域包',
    href: '#/domains/installed',
    match: ['domains-installed', 'domains-projects', 'domains-imported', 'domains-audit'],
    title: '领域包（管理面）：已安装 / 开发中 / 导入本体 / 安装记录；切换生效的领域包在页头「当前领域包」',
  },
  {
    object: 'materials',
    label: '资料',
    href: '#/materials',
    match: ['materials', 'materials-extracts'],
  },
  {
    object: 'cq',
    label: 'CQ',
    href: '#/cq',
    match: ['cq-overview', 'cq-cases', 'cq-training'],
  },
  {
    object: 'ontology',
    label: '本体',
    href: '#/ontology/graph',
    match: ['ontology-graph', 'ontology-edit', 'ontology-advice', 'ontology-quality', 'ontology-guide'],
  },
  {
    object: 'access',
    label: '接入',
    href: '#/access/roster',
    match: ['access-roster', 'access-roles', 'access-mcp'],
  },
];

export const ONTOLOGY_TABS = [
  { key: 'ontology-graph', label: '图谱', href: '#/ontology/graph' },
  { key: 'ontology-edit', label: '编辑', href: '#/ontology/edit' },
  { key: 'ontology-advice', label: '改进建议', href: '#/ontology/advice' },
  { key: 'ontology-quality', label: '质量', href: '#/ontology/quality' },
  { key: 'ontology-guide', label: '说明', href: '#/ontology/guide' },
];

export const MATERIALS_TABS = [
  { key: 'materials', label: '资料', href: '#/materials' },
  { key: 'materials-extracts', label: '原料审核', href: '#/materials/extracts?status=raw' },
];

export const CQ_TABS = [
  { key: 'cq-overview', label: '概览', href: '#/cq' },
  { key: 'cq-cases', label: '题目', href: '#/cq/cases' },
  { key: 'cq-training', label: '训练', href: '#/cq/training' },
];

export const DOMAINS_TABS = [
  { key: 'domains-installed', label: '已安装', href: '#/domains/installed' },
  { key: 'domains-projects', label: '开发中', href: '#/domains/projects' },
  { key: 'domains-imported', label: '导入本体', href: '#/domains/imported' },
  { key: 'domains-audit', label: '安装记录 / 审计', href: '#/domains/audit' },
];

export const ACCESS_TABS = [
  { key: 'access-roster', label: '名册', href: '#/access/roster' },
  { key: 'access-roles', label: '智能体与岗位', href: '#/access/roles' },
  { key: 'access-mcp', label: 'MCP 配置', href: '#/access/mcp' },
];

function splitHash(hash: string): { path: string; query: string } {
  const raw = (hash || '').trim();
  const withoutHash = raw.startsWith('#') ? raw.slice(1) : raw;
  const qIndex = withoutHash.indexOf('?');
  if (qIndex < 0) return { path: withoutHash, query: '' };
  return { path: withoutHash.slice(0, qIndex), query: withoutHash.slice(qIndex + 1) };
}

function composeHash(path: string, query: string): string {
  return `#${path}${query ? `?${query}` : ''}`;
}

/**
 * 旧地址 → 新地址。只处理旧格式；新地址与未知地址返回 null。
 * query 原样保留，`#graph?advice=...` 的 advice 改名 review。
 */
export function resolveLegacyRoute(hash: string): string | null {
  const raw = (hash || '').trim();
  if (raw === '' || raw === '#' || raw === '#/' || raw === '/' || raw.startsWith('#/?') || raw.startsWith('/?')) {
    const q = raw.includes('?') ? raw.slice(raw.indexOf('?') + 1) : '';
    return composeHash('/overview', q);
  }
  if (raw === '#home' || raw.startsWith('#home?')) {
    const { query } = splitHash(raw);
    return composeHash('/overview', query);
  }
  const { path, query } = splitHash(raw);
  const params = new URLSearchParams(query);
  if (path === 'graph' || path.startsWith('graph/')) {
    if (params.has('advice')) {
      const review = params.get('advice') || '';
      params.delete('advice');
      if (review) params.set('review', review);
      const q = params.toString();
      return composeHash('/ontology/advice', q);
    }
    return composeHash('/ontology/graph', query);
  }
  if (path === 'guide' || path.startsWith('guide/')) {
    return composeHash('/ontology/guide', query);
  }
  if (path === 'agents' || path.startsWith('agents/')) {
    return composeHash('/access/roster', query);
  }
  if (path === 'cq' || path.startsWith('cq/')) {
    return composeHash(`/${path}`, query);
  }
  if (path === 'materials' || path.startsWith('materials/')) {
    return composeHash(`/${path}`, query);
  }
  // #679：领域包中心默认落「已安装」
  if (path === '/domains' || path === '/domains/') {
    return composeHash('/domains/installed', query);
  }
  // #695：「契约与模板」不再占 Tab，旧深链落到已安装并自动打开「开发规范」
  if (path === '/domains/contracts' || path === '/domains/contracts/') {
    params.set('devdocs', '1');
    return composeHash('/domains/installed', params.toString());
  }
  return null;
}

/** 把旧地址映射为新地址；未知 / 新地址原样返回。 */
export function canonicalizeHash(hash: string): string {
  return resolveLegacyRoute(hash) ?? (hash || '#/overview');
}

function makeRoute(
  name: RouteName,
  object: PrimaryObject | null,
  path: string,
  query: string,
  extra: { capabilityId?: string; materialId?: string; breadcrumbs?: Breadcrumb[] } = {},
): AppRoute {
  const hash = composeHash(path, query);
  const params = new URLSearchParams(query);
  const titleMap: Record<RouteName, string> = {
    overview: '概览',
    capability: '能力卡',
    'ontology-graph': '图谱',
    'ontology-edit': '编辑',
    'ontology-advice': '改进建议',
    'ontology-quality': '质量',
    'ontology-guide': '说明',
    materials: '资料',
    'materials-extracts': '原料审核',
    'cq-overview': '概览',
    'cq-cases': '题目',
    'cq-training': '训练',
    'domains-installed': '已安装',
    'domains-projects': '开发中',
    'domains-imported': '导入本体',
    'domains-audit': '安装记录 / 审计',
    'access-roster': '名册',
    'access-roles': '智能体与岗位',
    'access-mcp': 'MCP 配置',
    'not-found': '未找到页面',
  };
  const objectLabel = PRIMARY_NAV.find((item) => item.object === object)?.label;
  const title = titleMap[name];
  let breadcrumbs: Breadcrumb[];
  if (name === 'not-found') {
    breadcrumbs = [{ label: '未找到页面' }];
  } else if (name === 'overview') {
    breadcrumbs = [{ label: '概览' }];
  } else if (name === 'capability') {
    breadcrumbs = [
      { label: '概览', hash: '#/overview' },
      { label: '能力卡' },
    ];
  } else if (name === 'materials' && extra.materialId) {
    breadcrumbs = [
      { label: '资料', hash: '#/materials' },
      { label: extra.materialId! },
    ];
  } else if (name.startsWith('ontology-')) {
    breadcrumbs = [
      { label: '本体', hash: '#/ontology/graph' },
      { label: title },
    ];
  } else if (name.startsWith('domains-')) {
    breadcrumbs = [
      { label: '领域包', hash: '#/domains/installed' },
      { label: title },
    ];
  } else if (name.startsWith('access-')) {
    breadcrumbs = [
      { label: '接入', hash: '#/access/roster' },
      { label: title },
    ];
  } else if (name === 'materials-extracts') {
    breadcrumbs = [
      { label: '资料', hash: '#/materials' },
      { label: '原料审核' },
    ];
  } else if (name.startsWith('cq-')) {
    breadcrumbs = [
      { label: 'CQ', hash: '#/cq' },
      { label: title },
    ];
  } else if (name.startsWith('materials')) {
    breadcrumbs = [{ label: '资料' }];
  } else {
    breadcrumbs = [{ label: objectLabel || title }];
  }
  if (extra.breadcrumbs) breadcrumbs = extra.breadcrumbs;
  // 面包屑第一段带上领域名由页面渲染时统一拼接。
  return {
    name,
    object,
    view: name,
    hash,
    path,
    params,
    title,
    breadcrumbs,
    ...(extra.capabilityId ? { capabilityId: extra.capabilityId } : {}),
    ...(extra.materialId ? { materialId: extra.materialId } : {}),
  };
}

export function parseRoute(inputHash: string): AppRoute {
  const canonical = canonicalizeHash(inputHash);
  const { path, query } = splitHash(canonical);
  const segments = path.split('/').filter(Boolean);

  if (segments.length === 1 && segments[0] === 'overview') {
    return makeRoute('overview', 'overview', '/overview', query);
  }
  if (segments.length === 3 && segments[0] === 'overview' && segments[1] === 'capability') {
    const id = decodeURIComponent(segments[2]);
    return makeRoute('capability', 'overview', `/overview/capability/${encodeURIComponent(id)}`, query, { capabilityId: id });
  }
  if (segments[0] === 'ontology' && segments.length === 2) {
    const view = segments[1];
    if (view === 'graph') return makeRoute('ontology-graph', 'ontology', '/ontology/graph', query);
    if (view === 'edit') return makeRoute('ontology-edit', 'ontology', '/ontology/edit', query);
    if (view === 'advice') return makeRoute('ontology-advice', 'ontology', '/ontology/advice', query);
    if (view === 'quality') return makeRoute('ontology-quality', 'ontology', '/ontology/quality', query);
    if (view === 'guide') return makeRoute('ontology-guide', 'ontology', '/ontology/guide', query);
  }
  if (segments[0] === 'materials') {
    if (segments.length === 1) {
      return makeRoute('materials', 'materials', '/materials', query);
    }
    if (segments.length === 2 && segments[1] === 'extracts') {
      return makeRoute('materials-extracts', 'materials', '/materials/extracts', query);
    }
    if (segments.length === 2) {
      const materialId = decodeURIComponent(segments[1]);
      return makeRoute('materials', 'materials', `/materials/${encodeURIComponent(materialId)}`, query, { materialId });
    }
  }
  if (segments[0] === 'cq' && segments.length <= 2) {
    const sub = segments[1] || 'overview';
    if (sub === 'overview') return makeRoute('cq-overview', 'cq', '/cq', query);
    if (sub === 'cases') return makeRoute('cq-cases', 'cq', '/cq/cases', query);
    if (sub === 'training') return makeRoute('cq-training', 'cq', '/cq/training', query);
  }
  if (segments[0] === 'domains') {
    const sub = segments[1] || 'installed';
    if (segments.length <= 2) {
      if (sub === 'installed') return makeRoute('domains-installed', 'domains', '/domains/installed', query);
      if (sub === 'projects') return makeRoute('domains-projects', 'domains', '/domains/projects', query);
      if (sub === 'imported') return makeRoute('domains-imported', 'domains', '/domains/imported', query);
      if (sub === 'audit') return makeRoute('domains-audit', 'domains', '/domains/audit', query);
    }
  }
  if (segments[0] === 'access' && segments.length === 2) {
    const sub = segments[1];
    if (sub === 'roster') return makeRoute('access-roster', 'access', '/access/roster', query);
    if (sub === 'roles') return makeRoute('access-roles', 'access', '/access/roles', query);
    if (sub === 'mcp') return makeRoute('access-mcp', 'access', '/access/mcp', query);
  }
  return makeRoute('not-found', null, path || '/', query);
}

/** 构造带 query 的 hash；空值参数不写入。 */
export function routeHash(
  path: string,
  params?: Record<string, string | null | undefined> | URLSearchParams,
): string {
  let query = '';
  if (params instanceof URLSearchParams) {
    query = params.toString();
  } else if (params) {
    const usp = new URLSearchParams();
    for (const [key, value] of Object.entries(params)) {
      if (value !== undefined && value !== null && value !== '') usp.set(key, value);
    }
    query = usp.toString();
  }
  const cleanPath = path.startsWith('#') ? path.slice(1) : path;
  return composeHash(cleanPath.startsWith('/') ? cleanPath : `/${cleanPath}`, query);
}

/** 同视图筛选变化：只替换当前位置的 hash query，不新增历史记录。 */
export function replaceRouteQuery(
  path: string,
  updates: Record<string, string | null | undefined>,
  currentQuery?: string,
) {
  const params = new URLSearchParams(currentQuery ?? '');
  for (const [key, value] of Object.entries(updates)) {
    if (value === null || value === undefined || value === '') params.delete(key);
    else params.set(key, value);
  }
  const next = routeHash(path, params);
  navigate(next, { replace: true });
  return next;
}

export const NAVIGATE_EVENT = 'oa:navigate';

function emitNavigate(hash: string) {
  window.dispatchEvent(new CustomEvent(NAVIGATE_EVENT, { detail: hash }));
  // 兼容仅监听 hashchange 的既有组件（jsdom 的 pushState 不会自动触发 hashchange）
  try {
    window.dispatchEvent(new HashChangeEvent('hashchange'));
  } catch {
    window.dispatchEvent(new Event('hashchange'));
  }
}

/**
 * 统一导航入口：默认 pushState；replace=true 时 replaceState。
 * 已位于目标地址时不再新增历史记录（避免后退原地打转）。
 */
export function navigate(hash: string, options: { replace?: boolean; state?: unknown } = {}) {
  const target = hash.startsWith('#') ? hash : `#${hash}`;
  const canonical = canonicalizeHash(target);
  if (options.replace) {
    window.history.replaceState(options.state ?? null, '', canonical);
  } else if (window.location.hash !== canonical) {
    window.history.pushState(options.state ?? null, '', canonical);
  }
  emitNavigate(canonical);
}

export function navigatePath(
  path: string,
  options: { replace?: boolean; query?: Record<string, string | null | undefined>; state?: unknown } = {},
) {
  navigate(routeHash(path, options.query), options);
}

export function useHashRoute(): AppRoute {
  const [route, setRoute] = useState<AppRoute>(() => {
    const raw = window.location.hash || '';
    const legacy = resolveLegacyRoute(raw);
    if (legacy && legacy !== raw) {
      // 旧地址冷启动一次性规范化到新地址，保留 query，不新增历史记录。
      window.history.replaceState(window.history.state, '', legacy);
    }
    return parseRoute(legacy ?? raw);
  });
  const sync = useCallback(() => {
    const raw = window.location.hash || '';
    const legacy = resolveLegacyRoute(raw);
    if (legacy && legacy !== raw) {
      // 旧地址一次性规范化到新地址，保留 query，不新增历史记录。
      window.history.replaceState(window.history.state, '', legacy);
    }
    const canonicalRaw = legacy ?? raw;
    setRoute((prev) => {
      const next = parseRoute(canonicalRaw);
      if (
        prev.hash === next.hash
        && prev.name === next.name
        && prev.capabilityId === next.capabilityId
        && prev.materialId === next.materialId
      ) {
        return prev;
      }
      return next;
    });
  }, []);
  useEffect(() => {
    const onHash = () => sync();
    window.addEventListener('hashchange', onHash);
    window.addEventListener('popstate', onHash);
    window.addEventListener(NAVIGATE_EVENT, onHash as EventListener);
    return () => {
      window.removeEventListener('hashchange', onHash);
      window.removeEventListener('popstate', onHash);
      window.removeEventListener(NAVIGATE_EVENT, onHash as EventListener);
    };
  }, [sync]);
  return route;
}

/** 当前 hash 里的 query 值（组件内部筛选读取用）。 */
export function currentHashParam(key: string): string {
  const { query } = splitHash(window.location.hash);
  return new URLSearchParams(query).get(key) ?? '';
}

export function routeTitle(route: AppRoute, domainDisplayName: string): string {
  const domain = domainDisplayName || '—';
  return `${route.title} · ${domain} · 本体工作台`;
}

export function resolveDomainDisplayName(
  guide: { display_name?: string; profile?: { display_name?: string } } | null | undefined,
  domainInfo: { display_name?: string; current?: string } | null | undefined,
): string {
  // #737：当前领域以服务端 /api/domains（domainInfo）为单一事实源，避免页头
  // 选择器已切换而 guide 仍停留在上一个领域时出现两套“当前领域”。
  return domainInfo?.display_name
    || guide?.display_name
    || guide?.profile?.display_name
    || domainInfo?.current
    || '—';
}

/** 把 full IRI / 短名编进 `#/ontology/graph?focus=`。 */
export function graphFocusHash(focusIri: string): string {
  return routeHash('/ontology/graph', { focus: focusIri });
}

export function adviceHash(review?: string): string {
  return routeHash('/ontology/advice', { review });
}
