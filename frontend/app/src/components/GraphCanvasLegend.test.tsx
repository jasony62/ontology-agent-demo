import { act } from 'react';
import type { ComponentProps } from 'react';
import { createRoot } from 'react-dom/client';
import type { Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import GraphCanvasLegend from './GraphCanvasLegend';
import type { GraphGroup } from '../api/client';
import type { LegendFocus } from '../lib/graphGroups';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let root: Root | null = null;
let container: HTMLDivElement | null = null;

const GROUPS: GraphGroup[] = [
  { name: 'Agent', class: 'Agent', label: '智能体', members: ['a1', 'a2'] },
  { name: 'Task', class: 'Task', label: '任务', members: ['t1'] },
];

beforeEach(() => {
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(() => {
  act(() => root?.unmount());
  root = null;
  container?.remove();
  container = null;
});

function render(props: Partial<ComponentProps<typeof GraphCanvasLegend>> = {}) {
  const done: ComponentProps<typeof GraphCanvasLegend> = {
    groups: GROUPS,
    focus: null,
    onToggleFocus: vi.fn(),
    collapsed: false,
    onToggleCollapsed: vi.fn(),
    classCount: 3,
    individualCount: 5,
    ...props,
  };
  act(() => root!.render(<GraphCanvasLegend {...done} />));
  return done;
}

function findGroupToggle(title: string): HTMLButtonElement | undefined {
  return [...container!.querySelectorAll<HTMLButtonElement>('.graph-legend-group-toggle')]
    .find((b) => b.textContent?.includes(title));
}

function groupToggle(title: string): HTMLButtonElement {
  const hit = findGroupToggle(title);
  if (!hit) throw new Error(`group toggle not found: ${title}`);
  return hit;
}

describe('#676 画布图例浮层', () => {
  it('默认展开：节点 / 关系两组齐全，节点带数量与 aria-pressed，无分层时不渲染分层组', () => {
    const onToggleFocus = vi.fn();
    render({ onToggleFocus });
    const card = container!.querySelector<HTMLElement>('.graph-canvas-legend')!;
    expect(card.getAttribute('role')).toBe('region');
    expect(card.getAttribute('aria-label')).toBe('图谱图例');

    const toggle = container!.querySelector<HTMLButtonElement>('.graph-legend-toggle')!;
    expect(toggle.textContent).toContain('图例');
    expect(toggle.getAttribute('aria-expanded')).toBe('true');
    const bodyId = toggle.getAttribute('aria-controls')!;
    const body = document.getElementById(bodyId)!;
    expect(body).toBeTruthy();
    expect(body.hidden).toBe(false);

    expect(body.textContent).toContain('节点');
    expect(body.textContent).toContain('关系');
    expect(body.textContent).toContain('结构边');
    expect(body.textContent).toContain('原始断言边');
    expect(body.textContent).toContain('推理新增边');
    expect(container!.querySelector('.graph-legend-group-toggle[aria-expanded="false"]')).toBeNull();
    expect(findGroupToggle('分层')).toBeUndefined();

    const items = [...card.querySelectorAll<HTMLButtonElement>('button.graph-legend-item')];
    expect(items).toHaveLength(3);
    const textOf = (b: HTMLButtonElement) => b.textContent?.replace(/\s+/g, '') ?? '';
    const classBtn = items.find((b) => b.textContent?.includes('类（Class）'))!;
    const agentBtn = items.find((b) => b.textContent?.includes('智能体'))!;
    const taskBtn = items.find((b) => b.textContent?.includes('任务'))!;
    expect(textOf(classBtn)).toContain('3');
    expect(textOf(agentBtn)).toContain('2');
    expect(textOf(taskBtn)).toContain('1');
    expect(classBtn.getAttribute('aria-pressed')).toBe('false');
    expect(agentBtn.getAttribute('aria-pressed')).toBe('false');
    // 未传 ungroupedCount 时不补「未分组」项
    expect(container!.querySelector('.graph-legend-ungrouped')).toBeNull();

    act(() => classBtn.click());
    expect(onToggleFocus).toHaveBeenCalledWith({ kind: 'class' });
    act(() => agentBtn.click());
    expect(onToggleFocus).toHaveBeenCalledWith({ kind: 'group', name: 'Agent' });
  });

  it('无分组时节点组回退「个体」一项 + 数量', () => {
    const onToggleFocus = vi.fn();
    render({ groups: [], individualCount: 7, onToggleFocus });
    const buttons = [...container!.querySelectorAll<HTMLButtonElement>('button.graph-legend-item')];
    expect(buttons).toHaveLength(2);
    const individual = buttons.find((b) => b.textContent?.includes('个体（Individual）'))!;
    expect(individual.textContent).toContain('7');
    expect(individual.getAttribute('aria-pressed')).toBe('false');
    act(() => individual.click());
    expect(onToggleFocus).toHaveBeenCalledWith({ kind: 'individual' });
  });

  it('#673 有分组且存在未分组个体时补「未分组（n）」静态项，无分组时不重复', () => {
    render({ ungroupedCount: 2 });
    const ungrouped = container!.querySelector<HTMLElement>('.graph-legend-ungrouped')!;
    expect(ungrouped.tagName).toBe('SPAN');
    expect(ungrouped.textContent).toContain('未分组（2）');
    expect(ungrouped.getAttribute('title')).toContain('graph_groups');
    expect(ungrouped.querySelector('.dot')).toBeTruthy();
    expect(container!.querySelectorAll('button.graph-legend-ungrouped')).toHaveLength(0);

    // 无分组时节点组已回退为「个体」，不再额外重复「未分组（n）」
    act(() => root!.render(
      <GraphCanvasLegend
        groups={[]}
        focus={null}
        onToggleFocus={() => {}}
        ungroupedCount={2}
        collapsed={false}
        onToggleCollapsed={() => {}}
      />,
    ));
    expect(container!.querySelector('.graph-legend-ungrouped')).toBeNull();
  });

  it('点击聚焦后 active / aria-pressed 与 focus 同步', () => {
    const focus: LegendFocus = { kind: 'group', name: 'Agent' };
    render({ focus });
    const buttons = [...container!.querySelectorAll<HTMLButtonElement>('button.graph-legend-item')];
    const agent = buttons.find((b) => b.textContent?.includes('智能体'))!;
    const cls = buttons.find((b) => b.textContent?.includes('类（Class）'))!;
    expect(agent.getAttribute('aria-pressed')).toBe('true');
    expect(agent.classList.contains('active')).toBe(true);
    expect(cls.getAttribute('aria-pressed')).toBe('false');
    expect(cls.classList.contains('active')).toBe(false);
  });

  it('卡级折叠：只剩「图例 ▸」，aria-expanded / aria-controls 正确且正文隐藏', () => {
    const onToggleCollapsed = vi.fn();
    render({ collapsed: true, onToggleCollapsed });
    const toggle = container!.querySelector<HTMLButtonElement>('.graph-legend-toggle')!;
    expect(toggle.getAttribute('aria-expanded')).toBe('false');
    expect(toggle.textContent).toContain('▸');
    const body = document.getElementById(toggle.getAttribute('aria-controls')!)!;
    expect(body.hidden).toBe(true);
    // 折叠时只剩卡头按钮，其余按钮都在隐藏正文里
    const card = container!.querySelector<HTMLElement>('.graph-canvas-legend')!;
    const visibleButtons = [...card.querySelectorAll<HTMLButtonElement>('button')]
      .filter((b) => !body.contains(b));
    expect(visibleButtons).toHaveLength(1);
    expect(visibleButtons[0].classList.contains('graph-legend-toggle')).toBe(true);
    act(() => toggle.click());
    expect(onToggleCollapsed).toHaveBeenCalledTimes(1);

    act(() => root!.render(
      <GraphCanvasLegend
        groups={GROUPS}
        focus={null}
        onToggleFocus={() => {}}
        collapsed={false}
        onToggleCollapsed={onToggleCollapsed}
      />,
    ));
    expect(container!.querySelector<HTMLButtonElement>('.graph-legend-toggle')!.getAttribute('aria-expanded')).toBe('true');
    expect(container!.querySelector<HTMLElement>('.graph-legend-body')!.hidden).toBe(false);
  });

  it('三组各自折叠：默认全展开，键盘可点开 / 收起且互不影响', () => {
    render({
      layerLegend: [
        { key: 'agent', label: 'Agent 执行者' },
        { key: 'task', label: 'Task 任务' },
      ],
    });
    expect(container!.querySelectorAll('.graph-legend-group')).toHaveLength(3);
    const nodes = groupToggle('节点');
    const edges = groupToggle('关系');
    const layers = groupToggle('分层');
    for (const toggle of [nodes, edges, layers]) {
      expect(toggle.getAttribute('aria-expanded')).toBe('true');
      const target = document.getElementById(toggle.getAttribute('aria-controls')!)!;
      expect(target.hidden).toBe(false);
    }

    act(() => nodes.click());
    expect(nodes.getAttribute('aria-expanded')).toBe('false');
    expect(document.getElementById(nodes.getAttribute('aria-controls')!)!.hidden).toBe(true);
    expect(edges.getAttribute('aria-expanded')).toBe('true');
    expect(layers.getAttribute('aria-expanded')).toBe('true');

    act(() => nodes.click());
    expect(nodes.getAttribute('aria-expanded')).toBe('true');
    expect(document.getElementById(nodes.getAttribute('aria-controls')!)!.hidden).toBe(false);
  });

  it('分层组仅在 layerLegend 非空时出现，条目不可点、首词加粗', () => {
    render();
    expect(findGroupToggle('分层')).toBeUndefined();
    expect(container!.querySelector('.graph-layer-legend')).toBeNull();

    act(() => root!.render(
      <GraphCanvasLegend
        groups={GROUPS}
        focus={null}
        onToggleFocus={() => {}}
        layerLegend={[
          { key: 'agent', label: 'Agent 执行者' },
          { key: 'task', label: 'Task 任务' },
          { key: 'capability', label: 'Capability 能力' },
        ]}
        collapsed={false}
        onToggleCollapsed={() => {}}
      />,
    ));
    const layers = groupToggle('分层');
    expect(layers).toBeTruthy();
    const legend = container!.querySelector('.graph-layer-legend')!;
    expect(legend.getAttribute('aria-label')).toBe('推理新增三栏说明');
    expect(legend.querySelectorAll('span')).toHaveLength(3);
    expect(legend.textContent).toContain('Agent');
    expect(legend.textContent).toContain('Task');
    expect(legend.textContent).toContain('Capability');
    expect(legend.querySelector('b')?.textContent).toBe('Agent');
    expect(legend.querySelectorAll('button')).toHaveLength(0);
  });

  it('节点色 / 形状 / Thing 说明随图例放到底部，不再出现在右栏概览', () => {
    render();
    const note = container!.querySelector('.graph-legend-note')!;
    expect(note.textContent).toContain('节点色 = 所属分组');
    expect(note.textContent).toContain('兜底类');
    expect(note.querySelector('code')?.textContent).toBe('owl:Thing');
  });
});
