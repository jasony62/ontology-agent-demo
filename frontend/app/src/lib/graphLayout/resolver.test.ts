import { describe, expect, it } from 'vitest';
import { AGENT_TASK_DIFF } from './profiles';
import { resolveProfile } from './resolver';

describe('#659 图谱布局 profile resolver', () => {
  it('命中 agent_task + diff 时返回内置三栏 profile', () => {
    const profile = resolveProfile('diff', 'agent_task');
    expect(profile).toBe(AGENT_TASK_DIFF);
    expect(profile).toMatchObject({
      id: 'agent_task/diff',
      strategy: 'semantic-layers',
      labels: { mode: 'all' },
      edges: { crossLayerOpacity: 0.55, labels: 'hover' },
      fit: { padding: 28, maxZoom: 1.1, includeLabels: true },
    });
    expect(profile?.layers?.map((layer) => [layer.key, layer.at])).toEqual([
      ['agent', 0.17],
      ['task', 0.5],
      ['capability', 0.83],
    ]);
  });

  it('未命中的视图 / 异构领域返回 null（走现有 fcose 路径）', () => {
    expect(resolveProfile('materialized', 'agent_task')).toBeNull();
    expect(resolveProfile('asserted', 'agent_task')).toBeNull();
    expect(resolveProfile('diff', 'ontology_playground')).toBeNull();
    expect(resolveProfile('diff', 'imported')).toBeNull();
    expect(resolveProfile('diff', '')).toBeNull();
    expect(resolveProfile('diff', undefined)).toBeNull();
  });
});
