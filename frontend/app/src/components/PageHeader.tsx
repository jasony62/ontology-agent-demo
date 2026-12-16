import type { ReactNode } from 'react';
import type { Breadcrumb } from '../lib/routes';

export interface PageHeaderProps {
  title: string;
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
  breadcrumbs,
  domainName,
  className,
}: PageHeaderProps) {
  return (
    <header className={`page-header${className ? ` ${className}` : ''}`}>
      {breadcrumbs && breadcrumbs.length > 0 && (
        <nav className="breadcrumbs" aria-label="面包屑">
          {domainName && <span className="breadcrumb-domain">{domainName}</span>}
          {breadcrumbs.map((crumb, index) => (
            <span key={`${crumb.label}-${index}`} className="breadcrumb-item">
              <span className="breadcrumb-sep" aria-hidden="true">›</span>
              {crumb.hash && index < breadcrumbs.length - 1 ? (
                <a href={crumb.hash}>{crumb.label}</a>
              ) : (
                <span aria-current={index === breadcrumbs.length - 1 ? 'page' : undefined}>
                  {crumb.label}
                </span>
              )}
            </span>
          ))}
        </nav>
      )}
      <div className="page-header-main">
        <div className="page-header-title">
          <h2>{title}</h2>
          {badge && <span className="page-header-badge">{badge}</span>}
          {subtitle && <p className="page-header-sub">{subtitle}</p>}
        </div>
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
