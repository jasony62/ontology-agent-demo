import { useRef } from 'react';
import type { KeyboardEvent, ReactNode } from 'react';
import { navigate } from '../lib/routes';

export interface ViewTabItem {
  key: string;
  label: ReactNode;
  href?: string;
  title?: string;
  disabled?: boolean;
  badge?: ReactNode;
}

export interface ViewTabsProps {
  items: ViewTabItem[];
  active: string;
  ariaLabel: string;
  /** 不传时按 item.href 用 pushState 导航（保留纯视图切换语义） */
  onSelect?: (key: string, item: ViewTabItem) => void;
  className?: string;
  /** 每个 tab 按钮附加的类名（兼容旧页面 CSS/测试钩子） */
  tabClassName?: string;
  idPrefix?: string;
}

/**
 * 统一二级视图 Tabs（#637）：
 * `role=tablist` + `role=tab` + `aria-selected`，方向键 / Home / End 切换。
 * 视图切换走路由 pushState，筛选参数由调用方决定是 replace 还是保留。
 */
export default function ViewTabs({
  items,
  active,
  ariaLabel,
  onSelect,
  className,
  tabClassName,
  idPrefix = 'view-tab',
}: ViewTabsProps) {
  const refs = useRef<Array<HTMLButtonElement | null>>([]);
  const enabledIndices = items.map((item, index) => (item.disabled ? -1 : index)).filter((i) => i >= 0);

  const select = (index: number) => {
    const item = items[index];
    if (!item || item.disabled) return;
    if (onSelect) onSelect(item.key, item);
    else if (item.href) navigate(item.href);
  };

  const onKeyDown = (event: KeyboardEvent<HTMLButtonElement>, index: number) => {
    if (enabledIndices.length === 0) return;
    const pos = enabledIndices.indexOf(index);
    if (pos < 0) return;
    let nextPos = pos;
    if (event.key === 'ArrowRight' || event.key === 'ArrowDown') nextPos = (pos + 1) % enabledIndices.length;
    else if (event.key === 'ArrowLeft' || event.key === 'ArrowUp') nextPos = (pos - 1 + enabledIndices.length) % enabledIndices.length;
    else if (event.key === 'Home') nextPos = 0;
    else if (event.key === 'End') nextPos = enabledIndices.length - 1;
    else return;
    event.preventDefault();
    const nextIndex = enabledIndices[nextPos];
    refs.current[nextIndex]?.focus();
    select(nextIndex);
  };

  return (
    <div
      className={`view-tabs${className ? ` ${className}` : ''}`}
      role="tablist"
      aria-label={ariaLabel}
    >
      {items.map((item, index) => {
        const selected = item.key === active;
        const tabId = `${idPrefix}-${item.key}`;
        return (
          <button
            key={item.key}
            ref={(node) => { refs.current[index] = node; }}
            id={tabId}
            type="button"
            role="tab"
            aria-selected={selected}
            aria-controls={`${idPrefix}-panel`}
            tabIndex={selected ? 0 : -1}
            className={`view-tab${selected ? ' active' : ''}${tabClassName ? ` ${tabClassName}` : ''}`}
            title={item.title}
            disabled={item.disabled}
            data-tab-key={item.key}
            onClick={() => select(index)}
            onKeyDown={(event) => onKeyDown(event, index)}
          >
            {item.label}
            {item.badge != null && <span className="view-tab-badge">{item.badge}</span>}
          </button>
        );
      })}
    </div>
  );
}
