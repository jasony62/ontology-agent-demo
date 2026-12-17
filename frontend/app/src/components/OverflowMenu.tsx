import { useEffect, useRef } from 'react';
import type { ReactNode } from 'react';
import { useAppStore } from '../store/appStore';

interface Props {
  /** 菜单唯一 id：同一时刻只开一个（#134 R7） */
  id: string;
  label?: string;
  title?: string;
  className?: string;
  /** 默认前缀「⋯ 」表示窄屏收口；图谱「显示▾」这类常驻菜单传 false */
  showEllipsis?: boolean;
  /** 点菜单内动作后是否自动收起；含弹窗类动作的菜单传 false（收起会连带卸载弹窗） */
  closeOnAction?: boolean;
  children: ReactNode;
}

/**
 * 窄屏「更多」菜单（#134 R6/R7）。
 *
 * 打开状态放在全局 store 里而不是组件内部：页头与图谱工具栏各有一个菜单，
 * 同时展开会互相遮挡，所以用同一个 `openOverflow` 保证同一时刻只开一个；
 * 点击外部或按 Esc 关闭，点菜单里的动作后也自动收起。
 */
export default function OverflowMenu({
  id, label = '更多', title, className, showEllipsis = true, closeOnAction = true, children,
}: Props) {
  const open = useAppStore((s) => s.openOverflow === id);
  const setOpenOverflow = useAppStore((s) => s.setOpenOverflow);
  const wrapRef = useRef<HTMLDivElement | null>(null);
  const triggerRef = useRef<HTMLButtonElement | null>(null);
  const panelId = `${id}-menu`;

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (event: PointerEvent) => {
      if (!wrapRef.current?.contains(event.target as Node)) setOpenOverflow(null);
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return;
      // 弹窗打开时 Esc 归弹窗：先让弹窗关闭并把焦点还给菜单内触发项，
      // 否则菜单先卸载会让焦点掉到 body。
      if (document.querySelector('[role="dialog"][aria-modal="true"]')) return;
      setOpenOverflow(null);
      // #670 G6：Esc 收起菜单后焦点回到触发按钮，键盘用户不会丢失上下文。
      triggerRef.current?.focus();
    };
    document.addEventListener('pointerdown', onPointerDown);
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('pointerdown', onPointerDown);
      document.removeEventListener('keydown', onKeyDown);
    };
  }, [open, setOpenOverflow]);

  return (
    <div className={`overflow-menu${className ? ` ${className}` : ''}`} ref={wrapRef}>
      <button
        ref={triggerRef}
        type="button"
        className="secondary overflow-toggle"
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={panelId}
        title={title ?? '宽度不足时收起的入口'}
        onClick={() => setOpenOverflow(open ? null : id)}
      >
        {showEllipsis ? `⋯ ${label}` : label}
      </button>
      {open && (
        <div
          id={panelId}
          className="overflow-panel"
          role="menu"
          aria-label={label}
          onClick={closeOnAction ? () => setOpenOverflow(null) : undefined}
        >
          {children}
        </div>
      )}
    </div>
  );
}
