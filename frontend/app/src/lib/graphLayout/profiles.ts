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
// #666 起领域配置由 runtime.graph_layout 经 resolveLayout(input) 读入，
// 优先级高于这里的迁移期内置 profile；内置清单只作旧包回退。
