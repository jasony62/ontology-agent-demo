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

  it('运行开关三项：runtime_flags 完整时显示状态、说明与改法', () => {
    useAppStore.setState({
      backendOk: true,
      backendInfo: {
        ...HEALTH,
        runtime_flags: {
          team_p1_enabled: false,
          remote_mode: false,
          admin_token_configured: false,
          auth_mode: 'local',
        },
      },
    });
    act(() => root.render(<AboutDialog onClose={vi.fn()} />));

    const section = container.querySelector('.about-section')!;
    const text = section.textContent ?? '';
    expect(text).toContain('运行开关');
    expect(text).toContain('团队设置（P1）');
    expect(text).toContain('未启用 · 只读');
    expect(text).toContain('ONTOLOGY_ENABLE_TEAM_P1=1');
    expect(text).toContain('重启 API 进程后生效');
    expect(text).toContain('远程模式');
    expect(text).toContain('ONTOLOGY_REMOTE_MODE=1');
    expect(text).toContain('ONTOLOGY_ADMIN_TOKEN');
    expect(text).toContain('鉴权方式');
    expect(text).toContain('本机可信模式');
    expect(text).toContain('双 token：');
  });

  it('运行开关：runtime_flags 缺失时三项均为未知，不编造未启用/已启用', () => {
    useAppStore.setState({ backendOk: true, backendInfo: HEALTH });
    act(() => root.render(<AboutDialog onClose={vi.fn()} />));

    const section = container.querySelector('.about-section')!;
    const badges = [...section.querySelectorAll('.about-flag-badge')].map((el) => el.textContent);
    expect(badges).toEqual(['未知', '未知', '未知']);
    expect(section.textContent).not.toContain('已启用');
    expect(section.textContent).not.toContain('未启用');
    expect(section.textContent).not.toContain('本机可信模式');
  });

  it('运行开关：team_p1_enabled=true 显示已启用且不再出现只读', () => {
    useAppStore.setState({
      backendOk: true,
      backendInfo: {
        ...HEALTH,
        runtime_flags: {
          team_p1_enabled: true,
          remote_mode: true,
          admin_token_configured: true,
          auth_mode: 'token',
        },
      },
    });
    act(() => root.render(<AboutDialog onClose={vi.fn()} />));

    const section = container.querySelector('.about-section')!;
    const flags = [...section.querySelectorAll('.about-flag')].map((el) => el.textContent ?? '');
    expect(flags[0]).toContain('已启用');
    expect(flags[0]).not.toContain('只读');
    expect(flags[1]).toContain('已启用');
    expect(flags[2]).toContain('双 token 模式');
    // 不泄露任何令牌明文
    expect(section.textContent).not.toContain('super-secret');
  });

  it('运行开关：远程缺令牌（remote-missing-token）显示异常态，不并入本机可信', () => {
    useAppStore.setState({
      backendOk: true,
      backendInfo: {
        ...HEALTH,
        runtime_flags: {
          team_p1_enabled: false,
          remote_mode: true,
          admin_token_configured: false,
          auth_mode: 'remote-missing-token',
        },
      },
    });
    act(() => root.render(<AboutDialog onClose={vi.fn()} />));

    const badges = [...container.querySelectorAll('.about-flag-badge')].map((el) => el.textContent);
    expect(badges[2]).toBe('异常态');
    expect(badges[2]).not.toBe('本机可信模式');
  });
});
