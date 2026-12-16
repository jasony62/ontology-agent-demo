import { useCallback } from 'react';
import OntologyProposalPanel from './OntologyProposalPanel';
import type { OntologyProposalPanelProps } from './OntologyProposalPanel';
import { replaceRouteQuery } from '../lib/routes';

interface Props extends Omit<OntologyProposalPanelProps, 'initialReview' | 'initialCategory' | 'onReviewChange' | 'onCategoryChange'> {
  review?: string;
  category?: string;
}

function currentHashQuery(): string {
  const hash = window.location.hash || '';
  const idx = hash.indexOf('?');
  return idx >= 0 ? hash.slice(idx + 1) : '';
}

/**
 * 本体 › 改进建议（#637）：路由 query `review` / `category` 与面板筛选同步。
 * 筛选变化走同视图 replace，不新增历史记录；打开/关闭面板仍由路由控制。
 */
export default function OntologyAdviceView({ review = '', category = '', ...rest }: Props) {
  const onReviewChange = useCallback((next: string) => {
    replaceRouteQuery('/ontology/advice', { review: next || null }, currentHashQuery());
  }, []);
  const onCategoryChange = useCallback((next: string) => {
    replaceRouteQuery('/ontology/advice', { category: next || null }, currentHashQuery());
  }, []);

  return (
    <div className="ontology-advice-view panel">
      <OntologyProposalPanel
        {...rest}
        initialReview={review}
        initialCategory={category}
        onReviewChange={onReviewChange}
        onCategoryChange={onCategoryChange}
      />
    </div>
  );
}
