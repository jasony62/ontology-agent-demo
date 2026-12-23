import type { ReactNode } from 'react';
import type { Breadcrumb } from '../lib/routes';

export interface PageHeaderProps {
  /** 允许只传动作的工具栏场景（#768：CQ 页头仅保留动作容器） */
  title?: string;
  subtitle?: ReactNode;
  badge?: ReactNode;
  actions?: ReactNode;
  overflow?: ReactNode;
  breadcrumbs?: Breadcrumb[];
  domainName?: string;
  className?: string;
}

/**
 * 页头统一容器（#637）：标题 / 副行 / 状态徽标 / 主动作 / overflow。
 * 只负责版式，不接管业务动作；各对象把既有动作原样传入。
 */
export default function PageHeader({
  title,
  subtitle,
  badge,
  actions,
  overflow,
  className,
}: PageHeaderProps) {
  // 面包屑导航与页头标题 / 当前激活的对象 Tab / 页头领域选择器重复，不再渲染；
  // props 暂时保留以兼容各对象的调用点（routes.ts 的 breadcrumbs 仍供导航元数据使用）。
  const hasHeading = Boolean(title || badge || subtitle);
  return (
    <header className={`page-header${className ? ` ${className}` : ''}`}>
      <div className="page-header-main">
        {hasHeading && (
          <div className="page-header-title">
            {title && <h2>{title}</h2>}
            {badge && <span className="page-header-badge">{badge}</span>}
            {subtitle && <p className="page-header-sub">{subtitle}</p>}
          </div>
        )}
        {(actions || overflow) && (
          <div className="page-header-actions">
            {actions}
            {overflow}
          </div>
        )}
      </div>
    </header>
  );
}
