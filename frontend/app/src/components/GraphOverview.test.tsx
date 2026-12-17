import { act } from 'react';
import { createRoot } from 'react-dom/client';
import type { Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import GraphOverview from './GraphOverview';
import { useAppStore } from '../store/appStore';

/** React 19 的 act 环境标记 */
(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let root: Root | null = null;
let container: HTMLDivElement | null = null;

beforeEach(() => {
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
  useAppStore.setState({
    graphGroups: [{ name: 'Agent', class: 'Agent', label: '智能体', members: ['dev_agent'] }],
    materialized: {
      asserted: null,
      inferred: null,
      stats: { triples_asserted: 1268, triples_materialized: 2594, inferred_added: 1326 },
    },
    graphData: {
      nodes: [
        { id: 'employee', label: '员工', type: 'class' },
        { id: 'task', label: '任务', type: 'class' },
        { id: 'opA', label: '工时填报', type: 'individual' },
        { id: 'opB', label: '工时核定', type: 'individual' },
      ],
      edges: [
        { id: 'e1', source: 'opA', target: 'employee', label: 'appliesTo', provenance: 'asserted' },
        { id: 'e2', source: 'opB', target: 'task', label: 'basedOn', provenance: 'asserted' },
        { id: 'e3', source: 'employee', target: 'task', label: '可执行', provenance: 'asserted' },
      ],
    },
    sourceName: '任务工时绩效管理本体-v0.2.rdf',
    ontologyMode: 'imported',
    guideHealth: {
      profile: 'reasoning_ready',
      profile_label: '有推理素材：44 个个体 + 139 条公理',
      facts: { individuals: 44, axioms: 139, inferred: 1326, business_inferred: 0 },
      expectations: [],
      suggestion: '切到「推理新增」看结论。',
    },
    viewMode: 'asserted',
  });
});

afterEach(() => {
  act(() => root?.unmount());
  root = null;
  container?.remove();
  container = null;
});

function render() {
  act(() => root!.render(<GraphOverview focus={null} onToggleFocus={() => {}} />));
}

describe('图谱概览四组信息（#134 R5）', () => {
  it('本体身份 / 结构规模 / 推理结果 / 可用性与下一步同屏给出', () => {
    render();
    const text = container!.textContent ?? '';

    for (const title of ['本体身份', '本体规模', '推理结果', '可用性与下一步']) {
      expect(text).toContain(title);
    }
    // 本体身份：真实文件名（不带 uuid）、来源、运行模式
    expect(text).toContain('任务工时绩效管理本体-v0.2.rdf');
    expect(text).toContain('导入 / 自定义');
    expect(text).toContain('导入的本体（只读副本）');
    // 结构规模：类 / 个体 / 连线
    expect(text).toContain('类');
    expect(text).toContain('个体');
    expect(text).toContain('连线');
    expect(container!.querySelectorAll('.overview-stats--compact .num')).toHaveLength(3);
    // 推理结果三数保留
    expect(text).toContain('1268');
    expect(text).toContain('2594');
    expect(text).toContain('1326');
    // 可用性：只读原因 + 领域专属推理缺什么 + 去当前领域入口
    expect(text).toContain('导入的本体为只读副本');
    expect(text).toContain('领域专属推理');
    expect(container!.querySelector('a[href="#/ontology/guide"]')).not.toBeNull();
    expect(text).toContain('兜底类');
  });

  it('概览不再重复画布工具栏的视图切换（避免同屏两套控件）', () => {
    render();
    expect(container!.querySelectorAll('.overview-view-btn')).toHaveLength(0);
  });

  it('图例仍可点击聚焦', () => {
    const onToggleFocus = vi.fn();
    act(() => root!.render(<GraphOverview focus={null} onToggleFocus={onToggleFocus} />));
    const agentLegend = [...container!.querySelectorAll<HTMLButtonElement>('.overview-legend button')]
      .find((b) => b.textContent?.includes('智能体'))!;
    act(() => agentLegend.click());
    expect(onToggleFocus).toHaveBeenCalledWith({ kind: 'group', name: 'Agent' });
  });

  it('统计写出口径算式，图例排在推理统计之前（首页复评）', () => {
    render();
    const text = container!.textContent ?? '';
    expect(text).toContain('1268 + 1326 = 2594');
    expect(text).toContain('推理新增边');
    const html = container!.innerHTML;
    expect(html.indexOf('图例')).toBeLessThan(html.indexOf('推理结果'));
  });

  it('#670 分层视图的层名图例展示在「图例」折叠区内，无分层时不渲染', () => {
    render();
    expect(container!.querySelector('.overview-legend-layers')).toBeNull();

    act(() => root!.render(
      <GraphOverview
        focus={null}
        onToggleFocus={() => {}}
        layerLegend={[
          { key: 'agent', label: 'Agent 执行者' },
          { key: 'task', label: 'Task 任务' },
          { key: 'capability', label: 'Capability 能力' },
        ]}
      />,
    ));
    const legend = container!.querySelector('.overview-legend-layers .graph-layer-legend')!;
    expect(legend).toBeTruthy();
    expect(legend.querySelectorAll('span')).toHaveLength(3);
    expect(legend.textContent).toContain('Agent');
    expect(legend.textContent).toContain('Task');
    expect(legend.textContent).toContain('Capability');
    expect(legend.querySelector('b')?.textContent).toBe('Agent');
  });
  it('图例补未分组项，个体图例合计等于个体总数（图谱页复评）', () => {
    render();
    expect(container!.textContent).toContain('未分组（2）');
  });

});
