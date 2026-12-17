/**
 * #665 手动布局覆盖的持久化键与读写辅助。
 *
 * 记忆键 = domain + view（+ 导入态的 workspaceId）：
 * 内置领域没有 workspace 时退回 domain + view；导入不同本体 / 切领域
 * 会换键，因此不会继承上一次的手动策略。
 */

import type { GraphViewMode, LayoutStrategy, ManualLayoutStrategy } from './types';

export const MANUAL_STRATEGY_VALUES: readonly LayoutStrategy[] = [
  'semantic-layers',
  'hierarchy',
  'cluster-overview',
  'force-fallback',
  'ego-focus',
];

export function isLayoutStrategy(value: unknown): value is LayoutStrategy {
  return typeof value === 'string'
    && (MANUAL_STRATEGY_VALUES as readonly string[]).includes(value);
}

export type ManualStrategyMap = Record<string, LayoutStrategy>;

export function manualStrategyKey(
  domain: string | null | undefined,
  viewMode: GraphViewMode,
  workspaceId?: string | null,
): string {
  const normalizedDomain = (domain ?? '').trim();
  const domainPart = normalizedDomain || 'default';
  const base = `${domainPart}::${viewMode}`;
  const workspace = (workspaceId ?? '').trim();
  return workspace ? `${base}::${workspace}` : base;
}

/** 从持久化映射里读当前键的手动策略；没有 / 非法返回 null（自动）。 */
export function getManualStrategy(
  map: Record<string, unknown> | null | undefined,
  key: string,
): LayoutStrategy | null {
  if (!map || typeof map !== 'object') return null;
  const value = map[key];
  return isLayoutStrategy(value) ? value : null;
}

/**
 * 写入 / 清除某个键的手动策略，返回新的映射。
 * 选择 auto（或全部清空）时返回 undefined，调用方应省略 manualStrategies 字段，
 * 以保持 `graphPrefs` 旧对象的精确形状（#635/#656 兼容）。
 */
export function withManualStrategy(
  map: Record<string, unknown> | null | undefined,
  key: string,
  strategy: ManualLayoutStrategy | null | undefined,
): ManualStrategyMap | undefined {
  const next: ManualStrategyMap = {};
  if (map && typeof map === 'object') {
    for (const [k, v] of Object.entries(map)) {
      if (isLayoutStrategy(v)) next[k] = v;
    }
  }
  if (!strategy || strategy === 'auto' || !isLayoutStrategy(strategy)) {
    delete next[key];
  } else {
    next[key] = strategy;
  }
  return Object.keys(next).length > 0 ? next : undefined;
}
