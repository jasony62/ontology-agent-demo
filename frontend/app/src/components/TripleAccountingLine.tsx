import { useAppStore } from '../store/appStore';
import type { AccountingCountsLike } from '../lib/accounting';
import { accountingFormula, accountingTooltip, tripleAccounting } from '../lib/accounting';

interface Props {
  counts?: AccountingCountsLike | null;
  /** 图谱去重推理边数（与三元组口径不同）；不传时尝试读 store 的物化图谱 */
  inferredEdges?: number | null;
  className?: string;
}

/** 质量页 / 说明页顶部的统一三元组口径行（#646 P0-1）。 */
export default function TripleAccountingLine({ counts, inferredEdges, className }: Props) {
  const storeEdges = useAppStore((s) => (
    typeof inferredEdges === 'number'
      ? null
      : s.materialized.inferred?.edges?.length ?? s.graphData?.stats?.inferred_edges ?? null
  ));
  const accounting = tripleAccounting(counts, typeof inferredEdges === 'number' ? inferredEdges : storeEdges);
  const tooltip = accountingTooltip(accounting);
  return (
    <span className={`triple-accounting${className ? ` ${className}` : ''}`}>
      <span className="triple-accounting-formula">{accountingFormula(accounting)}</span>
      <span className="triple-accounting-help" title={tooltip} tabIndex={0} role="note" aria-label={`口径说明：${tooltip}`}>
        口径
      </span>
      <span className="sr-only">{tooltip}</span>
    </span>
  );
}
