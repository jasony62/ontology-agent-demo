import { act } from 'react';
import { createRoot } from 'react-dom/client';
import type { Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import ClearImportedModal from './ClearImportedModal';
import { api } from '../api/client';
import { useAppStore } from '../store/appStore';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const WORKSPACE = {
  id: 'ws-1',
  display_name: '任务工时本体',
  original_filename: 'workhour.owl',
  imported_at: '2026-11-16T12:00:00+00:00',
  current: true,
  source_bytes: 2048,
  cq_cases: 8,
  runs: 3,
  audit_lines: 12,
  metrics_lines: 4,
  training_log_lines: 5,
};

let root: Root | null = null;
let container: HTMLDivElement | null = null;

async function flush() {
  await act(async () => {
    for (let i = 0; i < 4; i += 1) await Promise.resolve();
  });
}

beforeEach(() => {
  useAppStore.setState({ notice: null, error: null });
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
  vi.spyOn(api, 'listOntologyWorkspaces').mockResolvedValue({
    current: 'ws-1', workspaces: [WORKSPACE],
  } as never);
  vi.spyOn(api, 'ontologyWorkspace').mockResolvedValue(WORKSPACE as never);
  vi.spyOn(api, 'switchToDefaultDomain').mockResolvedValue({
    status: 'ok', exited: true, domain: 'agent_task', workspace: 'ws-1',
  } as never);
  vi.spyOn(api, 'deleteWorkspaceSource').mockResolvedValue({
    status: 'ok', exited: true, workspace: 'ws-1',
  } as never);
  vi.spyOn(api, 'deleteWorkspace').mockResolvedValue({
    status: 'ok', exited: true, workspace: 'ws-1',
  } as never);
});

afterEach(() => {
  act(() => root?.unmount());
  root = null;
  container?.remove();
  container = null;
  vi.restoreAllMocks();
});

describe('管理导入数据（#276 / #354）', () => {
  it('弹窗用准确名称，并说明重新导入会不会带回复旧题集', async () => {
    act(() => root!.render(<ClearImportedModal onClose={() => undefined} />));
    await flush();

    const text = container!.textContent ?? '';
    expect(text).toContain('管理导入数据');
    expect(text).not.toContain('清除导入的本体');
    expect(text).toContain('重新导入同一份文件就会回到同一个工作区');
    expect(text).toContain('下面每种操作都写明题集去留与重新导入的结果');
  });

  it('列出本体大小、CQ 题数、跑分与日志，默认动作是退出导入且不删数据', async () => {
    const onSynced = vi.fn(async () => undefined);
    const onClose = vi.fn();
    act(() => root!.render(<ClearImportedModal onClose={onClose} onSynced={onSynced} />));
    await flush();

    const text = container!.textContent ?? '';
    expect(text).toContain('任务工时本体');
    expect(text).toContain('2.0 KB');
    expect(text).toContain('8 道题');
    expect(text).toContain('3 次');
    expect(text).toContain('只读副本');
    // 退出档也写清磁盘数据和重新导入的结果。
    expect(text).toContain('不删任何文件');
    expect(text).toContain('重新导入同一份本体会再次看到它们');

    const exit = [...container!.querySelectorAll<HTMLButtonElement>('button')]
      .find((btn) => btn.textContent === '退出导入并切回默认领域（不删数据）')!;
    await act(async () => { exit.click(); });
    await flush();

    expect(api.switchToDefaultDomain).toHaveBeenCalledTimes(1);
    expect(api.deleteWorkspaceSource).not.toHaveBeenCalled();
    expect(onSynced).toHaveBeenCalledTimes(1);
    expect(onClose).toHaveBeenCalledTimes(1);
    const notice = useAppStore.getState().notice ?? '';
    expect(notice).toContain('已切回默认领域');
    expect(notice).toContain('CQ 题集 8 道');
    expect(notice).toContain('再次看到');
  });

  it('保留题的档位必须勾选知晓具体题数与跑分数才能确认', async () => {
    act(() => root!.render(<ClearImportedModal onClose={() => undefined} />));
    await flush();

    const expand = [...container!.querySelectorAll<HTMLButtonElement>('button')]
      .find((btn) => btn.textContent === '一并删除磁盘数据')!;
    await act(async () => { expand.click(); });
    await flush();

    const radios = [...container!.querySelectorAll<HTMLInputElement>('input[type="radio"]')];
    expect(radios).toHaveLength(2);
    expect(radios[0].checked).toBe(true);
    const retained = container!.textContent ?? '';
    expect(retained).toContain('仅删本体源文件（推荐）');
    expect(retained).toContain('保留 CQ 题集 8 道、跑分记录 3 次');
    expect(retained).toContain('重新导入同一份本体会再次出现');

    const remove = [...container!.querySelectorAll<HTMLButtonElement>('button')]
      .find((btn) => btn.textContent === '删除磁盘数据')!;
    await act(async () => { remove.click(); });
    await flush();

    expect(container!.textContent).toContain('不可撤销');
    expect(container!.textContent).toContain('重新导入同一份本体');

    const confirm = [...container!.querySelectorAll<HTMLButtonElement>('.cq-decision-confirm button')]
      .find((btn) => btn.textContent === '确认删除')!;
    // 未勾选知晓前不可静默通过。
    expect(confirm.disabled).toBe(true);

    const ack = container!.querySelector<HTMLInputElement>('.clear-import-ack input')!;
    expect(ack.checked).toBe(false);
    await act(async () => { ack.click(); });
    expect(confirm.disabled).toBe(false);

    await act(async () => { confirm.click(); });
    await flush();

    expect(api.deleteWorkspaceSource).toHaveBeenCalledWith('ws-1');
    expect(api.deleteWorkspace).not.toHaveBeenCalled();
    const notice = useAppStore.getState().notice ?? '';
    expect(notice).toContain('CQ 题集 8 道');
    expect(notice).toContain('再次看到');
  });

  it('全部删除写明题数与「不会恢复」，走 cascade_cq=true', async () => {
    act(() => root!.render(<ClearImportedModal onClose={() => undefined} />));
    await flush();

    const expand = [...container!.querySelectorAll<HTMLButtonElement>('button')]
      .find((btn) => btn.textContent === '一并删除磁盘数据')!;
    await act(async () => { expand.click(); });
    await flush();

    const radios = [...container!.querySelectorAll<HTMLInputElement>('input[type="radio"]')];
    await act(async () => { radios[1].click(); });
    expect(radios[1].checked).toBe(true);
    expect(container!.textContent).toContain('重新导入不会恢复');

    const remove = [...container!.querySelectorAll<HTMLButtonElement>('button')]
      .find((btn) => btn.textContent === '删除磁盘数据')!;
    await act(async () => { remove.click(); });
    await flush();

    // 全删档不要求勾选，但确认文案必须带具体数量与恢复结果。
    const warning = container!.querySelector('.cq-decision-confirm')!.textContent ?? '';
    expect(warning).toContain('题集 8 道');
    expect(warning).toContain('跑分记录 3 次');
    expect(warning).toContain('不会恢复');

    const confirm = [...container!.querySelectorAll<HTMLButtonElement>('.cq-decision-confirm button')]
      .find((btn) => btn.textContent === '确认删除')!;
    expect(confirm.disabled).toBe(false);
    await act(async () => { confirm.click(); });
    await flush();

    expect(api.deleteWorkspace).toHaveBeenCalledWith('ws-1', true);
    const notice = useAppStore.getState().notice ?? '';
    expect(notice).toContain('重新导入不会恢复');
  });

  it('删除成功但 MCP 未跟随同步时，成功提示里补告警（#424）', async () => {
    vi.mocked(api.deleteWorkspaceSource).mockResolvedValue({
      status: 'ok', exited: true, workspace: 'ws-1', domain: 'agent_task',
      mcp_synced: false, mcp_error: 'MCP 未同步：连接拒绝',
    } as never);

    act(() => root!.render(<ClearImportedModal onClose={() => undefined} />));
    await flush();

    const expand = [...container!.querySelectorAll<HTMLButtonElement>('button')]
      .find((btn) => btn.textContent === '一并删除磁盘数据')!;
    await act(async () => { expand.click(); });
    await flush();

    const remove = [...container!.querySelectorAll<HTMLButtonElement>('button')]
      .find((btn) => btn.textContent === '删除磁盘数据')!;
    await act(async () => { remove.click(); });
    await flush();

    const ack = container!.querySelector<HTMLInputElement>('.clear-import-ack input')!;
    await act(async () => { ack.click(); });
    const confirm = [...container!.querySelectorAll<HTMLButtonElement>('.cq-decision-confirm button')]
      .find((btn) => btn.textContent === '确认删除')!;
    await act(async () => { confirm.click(); });
    await flush();

    const notice = useAppStore.getState().notice ?? '';
    expect(notice).toContain('已删除');
    expect(notice).toContain('MCP 未同步到「agent_task」');
    expect(notice).toContain('连接拒绝');
  });
});

describe('行级删除导入本体包（#723）', () => {
  const TARGET = {
    ...WORKSPACE,
    id: 'ws-row',
    display_name: '行级删除本体',
    original_filename: 'row.owl',
    current: false,
  };

  it('传入目标工作区时不读 list.current；默认仅删源文件，两段确认与勾选知晓', async () => {
    const onSynced = vi.fn(async () => undefined);
    const onClose = vi.fn();
    const onResult = vi.fn();
    vi.mocked(api.deleteWorkspaceSource).mockResolvedValue({
      status: 'ok', exited: false, workspace: 'ws-row',
    } as never);
    act(() => root!.render(
      <ClearImportedModal workspace={TARGET} onClose={onClose} onSynced={onSynced} onResult={onResult} />,
    ));
    await flush();

    expect(api.listOntologyWorkspaces).not.toHaveBeenCalled();
    expect(api.ontologyWorkspace).not.toHaveBeenCalled();
    const text = container!.textContent ?? '';
    expect(text).toContain('删除导入本体包');
    expect(text).not.toContain('管理导入数据');
    expect(text).toContain('行级删除本体');
    expect(text).toContain('row.owl');
    expect(text).toContain('2.0 KB');
    expect(text).toContain('8 道题');
    expect(text).toContain('3 次');
    expect(text).not.toContain('当前正在使用此工作区');
    expect(text).not.toContain('退出导入并切回默认领域');
    const radios = [...container!.querySelectorAll<HTMLInputElement>('input[type="radio"]')];
    expect(radios).toHaveLength(2);
    expect(radios[0].checked).toBe(true);

    const remove = [...container!.querySelectorAll<HTMLButtonElement>('button')]
      .find((btn) => btn.textContent?.trim() === '删除…')!;
    expect(remove).toBeTruthy();
    await act(async () => { remove.click(); });
    expect(api.deleteWorkspaceSource).not.toHaveBeenCalled();
    const confirm = [...container!.querySelectorAll<HTMLButtonElement>('.cq-decision-confirm button')]
      .find((btn) => btn.textContent?.trim() === '确认删除')!;
    expect(confirm.disabled).toBe(true);
    // 确认态取消：退回并清空勾选
    const ack = container!.querySelector<HTMLInputElement>('.clear-import-ack input')!;
    await act(async () => { ack.click(); });
    expect(ack.checked).toBe(true);
    const cancelConfirm = [...container!.querySelectorAll<HTMLButtonElement>('.cq-decision-confirm button')]
      .find((btn) => btn.textContent?.trim() === '取消')!;
    await act(async () => { cancelConfirm.click(); });
    expect(container!.querySelector('.cq-decision-confirm')).toBeNull();
    // 再次删除并勾选确认
    await act(async () => {
      [...container!.querySelectorAll<HTMLButtonElement>('button')]
        .find((btn) => btn.textContent?.trim() === '删除…')!.click();
    });
    const ack2 = container!.querySelector<HTMLInputElement>('.clear-import-ack input')!;
    expect(ack2.checked).toBe(false);
    await act(async () => { ack2.click(); });
    const confirm2 = [...container!.querySelectorAll<HTMLButtonElement>('.cq-decision-confirm button')]
      .find((btn) => btn.textContent?.trim() === '确认删除')!;
    await act(async () => { confirm2.click(); });
    await flush();
    expect(api.deleteWorkspaceSource).toHaveBeenCalledWith('ws-row');
    expect(api.deleteWorkspace).not.toHaveBeenCalled();
    expect(onResult).toHaveBeenCalledWith(expect.stringContaining('CQ 题集 8 道、跑分记录 3 次'));
    expect(onSynced).toHaveBeenCalledTimes(1);
    expect(onClose).toHaveBeenCalledTimes(1);
    const notice = useAppStore.getState().notice ?? '';
    expect(notice).toContain('已删除「行级删除本体」的本体源文件');
    expect(notice).toContain('再次看到');
  });

  it('当前激活行显示切回默认领域提示；全部删除走 cascade_cq=true 并带 MCP 告警', async () => {
    const currentTarget = { ...TARGET, current: true, id: 'ws-row-current' };
    vi.mocked(api.deleteWorkspace).mockResolvedValue({
      status: 'ok', exited: true, workspace: 'ws-row-current', domain: 'agent_task',
      mcp_synced: false, mcp_error: 'MCP 未同步：连接拒绝',
    } as never);
    act(() => root!.render(<ClearImportedModal workspace={currentTarget} onClose={() => undefined} />));
    await flush();
    expect(container!.textContent).toContain('当前正在使用此工作区；删除会先切回默认领域并同步 MCP');
    const radios = [...container!.querySelectorAll<HTMLInputElement>('input[type="radio"]')];
    await act(async () => { radios[1].click(); });
    await act(async () => {
      [...container!.querySelectorAll<HTMLButtonElement>('button')]
        .find((btn) => btn.textContent?.trim() === '删除…')!.click();
    });
    const confirm = [...container!.querySelectorAll<HTMLButtonElement>('.cq-decision-confirm button')]
      .find((btn) => btn.textContent?.trim() === '确认删除') as HTMLButtonElement;
    expect(confirm.disabled).toBe(false);
    await act(async () => { confirm.click(); });
    await flush();
    expect(api.deleteWorkspace).toHaveBeenCalledWith('ws-row-current', true);
    const notice = useAppStore.getState().notice ?? '';
    expect(notice).toContain('整个工作区');
    expect(notice).toContain('重新导入不会恢复');
    expect(notice).toContain('MCP 未同步到「agent_task」');
    expect(notice).toContain('连接拒绝');
  });

  it('失败时弹窗保持打开并显示可读错误，不触发同步回调', async () => {
    const onSynced = vi.fn();
    const onClose = vi.fn();
    vi.mocked(api.deleteWorkspaceSource).mockRejectedValue(new Error('工作区被占用'));
    act(() => root!.render(<ClearImportedModal workspace={TARGET} onClose={onClose} onSynced={onSynced} />));
    await flush();
    await act(async () => {
      [...container!.querySelectorAll<HTMLButtonElement>('button')]
        .find((btn) => btn.textContent?.trim() === '删除…')!.click();
    });
    const ack = container!.querySelector<HTMLInputElement>('.clear-import-ack input')!;
    await act(async () => { ack.click(); });
    const confirm = [...container!.querySelectorAll<HTMLButtonElement>('.cq-decision-confirm button')]
      .find((btn) => btn.textContent?.trim() === '确认删除')!;
    await act(async () => { confirm.click(); });
    await flush();
    expect(container!.querySelector('[aria-label="删除导入本体包"]')).toBeTruthy();
    expect(container!.textContent).toContain('工作区被占用');
    expect(onSynced).not.toHaveBeenCalled();
    expect(onClose).not.toHaveBeenCalled();
  });
});
