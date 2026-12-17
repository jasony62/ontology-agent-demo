import type { GraphLayoutProfile, GraphViewMode } from './types';
import { BUILT_IN_PROFILES } from './profiles';

function matchesViewMode(profile: GraphLayoutProfile, viewMode: GraphViewMode): boolean {
  const expected = profile.match.viewMode;
  if (!expected) return true;
  return Array.isArray(expected) ? expected.includes(viewMode) : expected === viewMode;
}

/**
 * P1：只按显式内置 profile 命中（agent_task + diff），其余返回 null，
 * 由 GraphView 沿用现有 fcose 力导向路径。不在这里做 §3 的自动推导（P2）。
 */
export function resolveProfile(
  viewMode: GraphViewMode,
  domain?: string | null,
): GraphLayoutProfile | null {
  const normalizedDomain = (domain ?? '').trim();
  if (!normalizedDomain) return null;
  return BUILT_IN_PROFILES.find((profile) => (
    (!profile.match.domain || profile.match.domain === normalizedDomain)
    && matchesViewMode(profile, viewMode)
  )) ?? null;
}
