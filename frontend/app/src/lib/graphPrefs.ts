/**
 * 图谱画布个人偏好（#635）：节点间距、标签字号与标签密度（#656）。
 *
 * 偏好只存浏览器本地 localStorage，不跨设备、不跟账号、不写后端。
 * 与 inferenceBanner.ts 的提示横幅不同：横幅是给后来者看的提示，
 * 关闭状态不该永久保留；这里是纯显示偏好，本就该跨会话记住。
 */

export const GRAPH_PREFS_KEY = 'ontology:graph-prefs';

/** 默认值单一事实源：面板提示、初始值、恢复默认三处共用 */
export const DEFAULT_GRAPH_PREFS: GraphPrefs = {
  nodeSeparation: 60,
  fontSize: 11,
  labelDensity: 12,
};

/** 手工写入兼容范围：超出范围或类型不对一律整体回落默认 */
export const GRAPH_PREFS_RANGE = {
  nodeSeparation: { min: 30, max: 120 },
  fontSize: { min: 9, max: 16 },
  labelDensity: { min: 4, max: 60 },
} as const;

export interface GraphPrefs {
  nodeSeparation: number;
  fontSize: number;
  /** #656 G2：常驻标签数量上限（默认 12；滑杆 UI 仍按节点数收敛） */
  labelDensity: number;
  /**
   * #665 P4：手动布局覆盖映射（记忆键 → 布局策略）。
   * 键由 lib/graphLayout/preferences 生成（domain + view + workspaceId）。
   * 无手动覆盖时整个字段省略，保持 #635/#656 旧对象的精确形状。
   */
  manualStrategies?: Record<string, string>;
  /**
   * #676：画布左下图例卡片是否折叠（仅 true 写入；缺省 = 展开）。
   * 旧偏好缺该字段时按字段级兼容处理，不整体回落默认。
   */
  legendCollapsed?: boolean;
}

/**
 * 实际传给 fCoSE 的节点间距（#635）：窄屏沿用现有 0.6 比例
 *（默认 60 → 36，与改造前逐像素一致）；宽屏取偏好原值。
 */
export function prefSeparation(width: number, prefs: GraphPrefs): number {
  return width < 480 ? Math.round(prefs.nodeSeparation * 0.6) : prefs.nodeSeparation;
}

function isInRange(value: unknown, min: number, max: number): value is number {
  return typeof value === 'number' && Number.isFinite(value) && value >= min && value <= max;
}

function fallback(): GraphPrefs {
  return { ...DEFAULT_GRAPH_PREFS };
}

function storage(): Storage | null {
  try {
    return typeof localStorage === 'undefined' ? null : localStorage;
  } catch {
    // 某些隐私模式下连 localStorage 属性访问本身都会抛异常
    return null;
  }
}

/**
 * 读取偏好：无键、坏 JSON、字段类型或范围非法 → 整体回落默认。
 * 任一项非法都不保留另一项，避免半套偏好把面板状态搞乱。
 * #656 G2 老偏好兼容：旧对象不带 labelDensity 时按字段级补默认 12，
 * 保留合法的间距 / 字号，不因缺新字段把 #635 老用户的偏好整体丢掉。
 */
const MANUAL_STRATEGIES = new Set([
  'semantic-layers',
  'hierarchy',
  'cluster-overview',
  'force-fallback',
  'ego-focus',
]);

/** 只保留合法策略值；整块非法 / 空映射都丢弃，不影响三项基础偏好。 */
function parseManualStrategies(value: unknown): Record<string, string> | undefined {
  if (typeof value !== 'object' || value === null || Array.isArray(value)) return undefined;
  const out: Record<string, string> = {};
  for (const [key, strategy] of Object.entries(value as Record<string, unknown>)) {
    if (typeof key !== 'string' || !key) continue;
    if (typeof strategy !== 'string' || !MANUAL_STRATEGIES.has(strategy)) continue;
    out[key] = strategy;
  }
  return Object.keys(out).length > 0 ? out : undefined;
}

export function loadGraphPrefs(): GraphPrefs {
  try {
    const raw = storage()?.getItem(GRAPH_PREFS_KEY);
    if (!raw) return fallback();
    const parsed: unknown = JSON.parse(raw);
    if (typeof parsed !== 'object' || parsed === null || Array.isArray(parsed)) return fallback();
    const candidate = parsed as Partial<Record<keyof GraphPrefs, unknown>>;
    const sep = candidate.nodeSeparation;
    const font = candidate.fontSize;
    if (
      !isInRange(sep, GRAPH_PREFS_RANGE.nodeSeparation.min, GRAPH_PREFS_RANGE.nodeSeparation.max) ||
      !isInRange(font, GRAPH_PREFS_RANGE.fontSize.min, GRAPH_PREFS_RANGE.fontSize.max)
    ) {
      return fallback();
    }
    const manualStrategies = parseManualStrategies(candidate.manualStrategies);
    // #676：仅显式 true 保留折叠状态；缺省 / 非布尔一律按展开（字段级兼容，不整体回落）
    const legendCollapsed = candidate.legendCollapsed === true ? true : undefined;
    const withOptional = (prefs: GraphPrefs): GraphPrefs => {
      let next = prefs;
      if (manualStrategies) next = { ...next, manualStrategies };
      if (legendCollapsed) next = { ...next, legendCollapsed };
      return next;
    };
    const density = candidate.labelDensity;
    if (density === undefined) {
      return withOptional({ nodeSeparation: sep, fontSize: font, labelDensity: DEFAULT_GRAPH_PREFS.labelDensity });
    }
    if (!isInRange(density, GRAPH_PREFS_RANGE.labelDensity.min, GRAPH_PREFS_RANGE.labelDensity.max)) {
      return fallback();
    }
    return withOptional({ nodeSeparation: sep, fontSize: font, labelDensity: density });
  } catch {
    return fallback();
  }
}

/** 写入完整偏好对象；隐私模式 / 配额不足时静默忽略，保持当前内存态 */
export function saveGraphPrefs(prefs: GraphPrefs): void {
  try {
    const payload: Record<string, unknown> = {
      nodeSeparation: prefs.nodeSeparation,
      fontSize: prefs.fontSize,
      labelDensity: prefs.labelDensity,
    };
    const manual = parseManualStrategies(prefs.manualStrategies);
    if (manual) payload.manualStrategies = manual;
    // #676：仅折叠时写入 true；展开 / 缺省不写，保持旧对象精确形状
    if (prefs.legendCollapsed === true) payload.legendCollapsed = true;
    storage()?.setItem(GRAPH_PREFS_KEY, JSON.stringify(payload));
  } catch {
    /* 浏览器本地偏好写不进去就只当本次会话生效 */
  }
}

/** 恢复默认：移除存储键，下次加载回到 DEFAULT_GRAPH_PREFS */
export function resetGraphPrefs(): void {
  try {
    storage()?.removeItem(GRAPH_PREFS_KEY);
  } catch {
    /* 同上 */
  }
}
