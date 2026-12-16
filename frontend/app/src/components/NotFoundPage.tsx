import PageHeader from './PageHeader';
import type { Breadcrumb } from '../lib/routes';

interface Props {
  attemptedHash?: string;
  breadcrumbs?: Breadcrumb[];
  domainName?: string;
}

/** 未知路由的 404 视图（#637）：不静默吞回首页，给回概览的明确入口。 */
export default function NotFoundPage({ attemptedHash, breadcrumbs, domainName }: Props) {
  return (
    <section className="not-found-page" aria-label="页面未找到">
      <PageHeader
        title="页面不存在"
        breadcrumbs={breadcrumbs}
        domainName={domainName}
        subtitle={(
          <span>
            没有找到与 <code>{attemptedHash || '#/unknown'}</code> 对应的视图。
          </span>
        )}
        actions={<a className="btn" href="#/overview">返回概览</a>}
      />
      <div className="panel not-found-card">
        <p className="not-found-code" aria-hidden="true">404</p>
        <p>地址可能已变更或输入有误。旧地址兼容层会继续保留两个发布版本；也可以直接回到概览重新开始。</p>
        <a className="btn secondary" href="#/overview">返回概览</a>
      </div>
    </section>
  );
}
