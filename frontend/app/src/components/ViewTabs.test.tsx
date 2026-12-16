import { act, useState } from 'react';
import { createRoot } from 'react-dom/client';
import type { Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import ViewTabs from './ViewTabs';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let root: Root | null = null;
let container: HTMLDivElement | null = null;

const flush = async () => {
  await act(async () => {
    await Promise.resolve();
  });
};

beforeEach(() => {
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
  window.history.replaceState(null, '', '/');
});

afterEach(() => {
  act(() => { root?.unmount(); });
  container?.remove();
  container = null;
  root = null;
  vi.unstubAllGlobals();
  window.history.replaceState(null, '', '/');
});

function Harness({ onSelect }: { onSelect?: (key: string) => void }) {
  const [active, setActive] = useState('a');
  return (
    <ViewTabs
      ariaLabel="测试视图"
      idPrefix="demo"
      active={active}
      onSelect={(key) => {
        setActive(key);
        onSelect?.(key);
      }}
      items={[
        { key: 'a', label: '甲' },
        { key: 'b', label: '乙（禁用）', disabled: true },
        { key: 'c', label: '丙' },
        { key: 'd', label: '丁' },
      ]}
    />
  );
}

function tabs(): HTMLButtonElement[] {
  return [...container!.querySelectorAll<HTMLButtonElement>('[role="tab"]')];
}

function press(key: string) {
  const target = document.activeElement as HTMLElement;
  act(() => {
    target.dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true }));
  });
}

describe('ViewTabs（#637 统一二级视图 Tabs）', () => {
  it('暴露 tablist / tab / aria-selected 与 roving tabIndex，禁用项不可选', async () => {
    const onSelect = vi.fn();
    act(() => { root!.render(<Harness onSelect={onSelect} />); });
    await flush();

    const list = container!.querySelector('[role="tablist"]')!;
    expect(list.getAttribute('aria-label')).toBe('测试视图');
    const all = tabs();
    expect(all).toHaveLength(4);
    expect(all.map((tab) => tab.textContent)).toEqual(['甲', '乙（禁用）', '丙', '丁']);
    expect(all.map((tab) => tab.getAttribute('aria-selected'))).toEqual(['true', 'false', 'false', 'false']);
    expect(all.map((tab) => tab.tabIndex)).toEqual([0, -1, -1, -1]);
    expect(all[1].disabled).toBe(true);
    expect(all[0].id).toBe('demo-a');

    await act(async () => { all[1].click(); });
    expect(onSelect).not.toHaveBeenCalled();
  });

  it('方向键在可用 tab 间循环（跳过禁用项），Home / End 定位首尾，并同步选中', async () => {
    const onSelect = vi.fn();
    act(() => { root!.render(<Harness onSelect={onSelect} />); });
    await flush();

    tabs()[0].focus();
    press('ArrowRight');
    expect(document.activeElement).toBe(tabs()[2]);
    expect(tabs()[2].getAttribute('aria-selected')).toBe('true');
    expect(onSelect).toHaveBeenLastCalledWith('c');

    press('ArrowLeft');
    expect(document.activeElement).toBe(tabs()[0]);
    expect(tabs()[0].getAttribute('aria-selected')).toBe('true');
    expect(onSelect).toHaveBeenLastCalledWith('a');

    press('ArrowDown');
    expect(document.activeElement).toBe(tabs()[2]);
    press('ArrowUp');
    expect(document.activeElement).toBe(tabs()[0]);

    press('End');
    expect(document.activeElement).toBe(tabs()[3]);
    expect(onSelect).toHaveBeenLastCalledWith('d');

    press('Home');
    expect(document.activeElement).toBe(tabs()[0]);
    expect(onSelect).toHaveBeenLastCalledWith('a');
    expect(onSelect).toHaveBeenCalledTimes(6);
  });

  it('不传 onSelect 时按 item.href 用 pushState 导航并触发路由更新', async () => {
    act(() => {
      root!.render(
        <ViewTabs
          ariaLabel="链接视图"
          active="ontology-graph"
          items={[
            { key: 'ontology-graph', label: '图谱', href: '#/ontology/graph' },
            { key: 'ontology-quality', label: '质量', href: '#/ontology/quality' },
          ]}
        />,
      );
    });
    await flush();

    await act(async () => { tabs()[1].click(); });
    await flush();
    expect(window.location.hash).toBe('#/ontology/quality');
  });
});
