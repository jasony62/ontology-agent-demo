/**
 * 图谱画布个人偏好（#635）：节点间距与标签字号。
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
};

/** 手工写入兼容范围：超出范围或类型不对一律整体回落默认 */
export const GRAPH_PREFS_RANGE = {
  nodeSeparation: { min: 30, max: 120 },
  fontSize: { min: 9, max: 16 },
} as const;

export interface GraphPrefs {
  nodeSeparation: number;
  fontSize: number;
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
 */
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
    return { nodeSeparation: sep, fontSize: font };
  } catch {
    return fallback();
  }
}

/** 写入完整偏好对象；隐私模式 / 配额不足时静默忽略，保持当前内存态 */
export function saveGraphPrefs(prefs: GraphPrefs): void {
  try {
    storage()?.setItem(
      GRAPH_PREFS_KEY,
      JSON.stringify({ nodeSeparation: prefs.nodeSeparation, fontSize: prefs.fontSize }),
    );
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
