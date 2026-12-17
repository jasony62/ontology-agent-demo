import type { GraphLayoutProfile } from './types';

/**
 * agent_task 的「推理新增」三栏讲解 profile（docs/GRAPH_LAYOUT.md §4 示例）。
 * Agent 在左、Task 居中、Capability 在右；任务依赖在中间栏自上而下排。
 */
export const AGENT_TASK_DIFF: GraphLayoutProfile = {
  id: 'agent_task/diff',
  match: { domain: 'agent_task', viewMode: 'diff' },
  strategy: 'semantic-layers',
  layers: [
    {
      key: 'agent',
      label: 'Agent 执行者',
      match: { typesAny: ['agent'] },
      axis: 'x',
      at: 0.17,
      orderBy: { by: 'degree' },
      labelPlacement: 'right',
    },
    {
      key: 'task',
      label: 'Task 任务',
      match: { typesAny: ['task'] },
      axis: 'x',
      at: 0.5,
      orderBy: { by: 'topo', predicate: 'depends_on', direction: 'down' },
      labelPlacement: 'below',
    },
    {
      key: 'capability',
      label: 'Capability 能力',
      match: { typesAny: ['capability'] },
      axis: 'x',
      at: 0.83,
      orderBy: { by: 'degree' },
      labelPlacement: 'left',
    },
  ],
  labels: { mode: 'all' },
  edges: { crossLayerOpacity: 0.55, labels: 'hover' },
  fit: { padding: 28, maxZoom: 1.1, includeLabels: true },
};

export const BUILT_IN_PROFILES: readonly GraphLayoutProfile[] = [AGENT_TASK_DIFF];

/**
 * P5 预留：把当前领域 `graph_layout.profiles` 与内置 profile 合并。
 * P1 不接入后端配置端点，显式传入空列表时只返回内置 profile。
 * TODO(P5): 从当前领域配置读取 graph_layout.profiles，并将同名 id 的配置合并到内置清单。
 */
export function mergeLayoutProfiles(
  configured: GraphLayoutProfile[] = [],
): GraphLayoutProfile[] {
  if (configured.length === 0) return [...BUILT_IN_PROFILES];
  const merged = new Map(BUILT_IN_PROFILES.map((profile) => [profile.id, profile]));
  for (const profile of configured) merged.set(profile.id, profile);
  return Array.from(merged.values());
}
