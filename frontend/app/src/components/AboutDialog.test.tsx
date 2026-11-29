import { act } from 'react';
import { createRoot } from 'react-dom/client';
import type { Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import AboutDialog from './AboutDialog';
import { useAppStore } from '../store/appStore';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const HEALTH = {
  status: 'ok',
  system_version: '0.10.3',
  ontology_version: '1.4',
  domain: 'agent_task',
  reasoner: 'OWL 2 RL (owlrl)',
};

describe('AboutDialog（#401）', () => {
  let container: HTMLDivElement;
  let root: Root;

  beforeEach(() => {
    container = document.createElement('div');
    document.body.appendChild(container);
    root = createRoot(container);
  });

  afterEach(() => {
    act(() => root.unmount());
    container.remove();
    useAppStore.setState({ backendOk: false, backendInfo: null });
  });

  it('两个版本分开显示：系统版本来自 system_version，本体版本单独注明', () => {
    useAppStore.setState({ backendOk: true, backendInfo: HEALTH });
    act(() => root.render(<AboutDialog onClose={vi.fn()} />));

    const text = container.textContent ?? '';
    expect(text).toContain('关于本系统');
    expect(text).toContain('v0.10.3');
    expect(text).toContain('1.4');
    expect(text).toContain('与 git tag、pyproject.toml 一致');
    expect(text).toContain('与上面的发版号不是同一个概念');
    expect(text).toContain('agent_task');
    expect(text).toContain('OWL 2 RL (owlrl)');
    // 后端地址取当前页面 origin，不写死端口
    expect(text).toContain(window.location.origin);
  });

  it('字段缺失时显示「未知」，不编造版本号', () => {
    useAppStore.setState({ backendOk: true, backendInfo: { status: 'ok' } });
    act(() => root.render(<AboutDialog onClose={vi.fn()} />));

    const text = container.textContent ?? '';
    expect(text).toContain('未知');
    expect(text).not.toContain('v0.0.0');
    expect(text).not.toContain('vundefined');
  });

  it('后端未连接时说明取不到，并提示启动服务', () => {
    useAppStore.setState({ backendOk: false, backendInfo: null });
    act(() => root.render(<AboutDialog onClose={vi.fn()} />));

    const text = container.textContent ?? '';
    expect(text).toContain('后端未连接');
    expect(text).toContain('启动服务后刷新页面');
    expect(text).not.toContain('v0.10.3');
  });

  it('关闭按钮与 Esc 都走 onClose', () => {
    useAppStore.setState({ backendOk: true, backendInfo: HEALTH });
    const onClose = vi.fn();
    act(() => root.render(<AboutDialog onClose={onClose} />));

    const close = container.querySelector('.modal-close') as HTMLButtonElement;
    act(() => close.click());
    expect(onClose).toHaveBeenCalledTimes(1);

    act(() => {
      document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
    });
    expect(onClose).toHaveBeenCalledTimes(2);
  });
});
