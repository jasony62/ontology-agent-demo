import { act } from 'react';
import { createRoot } from 'react-dom/client';
import type { Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import AsyncSection from './AsyncSection';
import ValueOrUnknown from './ValueOrUnknown';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let root: Root | null = null;
let container: HTMLDivElement | null = null;

beforeEach(() => {
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(() => {
  act(() => { root?.unmount(); });
  container?.remove();
  container = null;
  root = null;
  vi.unstubAllGlobals();
});

describe('ValueOrUnknown（#637 未知绝不显示 0）', () => {
  it('null / undefined / 显式 unknown 都显示「—」并带 title', () => {
    act(() => {
      root!.render(
        <div>
          <ValueOrUnknown value={null} />
          <ValueOrUnknown value={undefined} />
          <ValueOrUnknown value={0} unknown />
        </div>,
      );
    });
    const nodes = [...container!.querySelectorAll<HTMLElement>('.value-or-unknown')];
    expect(nodes).toHaveLength(3);
    for (const node of nodes) {
      expect(node.textContent).toBe('—');
      expect(node.dataset.state).toBe('unknown');
      expect(node.getAttribute('title')).toContain('未知');
    }
  });

  it('真实 0 显示为 0，空串按 emptyText 展示，有值原样展示', () => {
    act(() => {
      root!.render(
        <div>
          <ValueOrUnknown value={0} />
          <ValueOrUnknown value="" emptyText="暂无" />
          <ValueOrUnknown value="12 条" />
          <ValueOrUnknown value={null} unknownText="N/A" tooltip="接口不可用" />
        </div>,
      );
    });
    const nodes = [...container!.querySelectorAll<HTMLElement>('.value-or-unknown')];
    expect(nodes.map((node) => node.textContent)).toEqual(['0', '暂无', '12 条', 'N/A']);
    expect(nodes.map((node) => node.dataset.state)).toEqual(['value', 'empty', 'value', 'unknown']);
    expect(nodes[3].getAttribute('title')).toBe('接口不可用');
  });
});

describe('AsyncSection（#637 加载 / 错 / 未知 / 空 / 就绪五态）', () => {
  it('各状态只渲染对应提示，就绪时才渲染子内容', () => {
    const renderState = (props: Parameters<typeof AsyncSection>[0]) => {
      act(() => {
        root!.render(<AsyncSection {...props}><div className="child">内容</div></AsyncSection>);
      });
      return container!.querySelector('.async-section') as HTMLElement;
    };

    const loading = renderState({ loading: true, loadingText: '加载中…' });
    expect(loading.dataset.state).toBe('loading');
    expect(loading.textContent).toContain('加载中…');
    expect(loading.querySelector('.child')).toBeNull();

    const unknown = renderState({ unknown: true, unknownText: '状态未知' });
    expect(unknown.dataset.state).toBe('unknown');
    expect(unknown.textContent).toContain('状态未知');
    expect(unknown.querySelector('.child')).toBeNull();

    const empty = renderState({ empty: true, emptyText: '还没有记录' });
    expect(empty.dataset.state).toBe('empty');
    expect(empty.textContent).toContain('还没有记录');
    expect(empty.querySelector('.child')).toBeNull();

    const ready = renderState({});
    expect(ready.dataset.state).toBe('ready');
    expect(ready.querySelector('.child')?.textContent).toBe('内容');
  });

  it('错误态展示错误信息并可重试；errorText 可覆盖展示文案', async () => {
    const onRetry = vi.fn();
    act(() => {
      root!.render(
        <AsyncSection error="读取失败" onRetry={onRetry}>
          <div>内容</div>
        </AsyncSection>,
      );
    });
    const alert = container!.querySelector('[role="alert"]')!;
    expect(alert.textContent).toContain('读取失败');
    const retry = [...alert.querySelectorAll<HTMLButtonElement>('button')]
      .find((button) => button.textContent === '重试')!;
    await act(async () => { retry.click(); });
    expect(onRetry).toHaveBeenCalledTimes(1);

    act(() => {
      root!.render(
        <AsyncSection error="原始错误" errorText="自定义错误" loadingText="加载">
          <div>内容</div>
        </AsyncSection>,
      );
    });
    expect(container!.querySelector('[role="alert"]')?.textContent).toContain('自定义错误');
  });
});
