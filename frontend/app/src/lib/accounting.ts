/**
 * 三元组统一口径（#646 P0-1）。
 *
 * 恒等式：入图断言 + 推理 = 三元组总数。
 * 源文件断言（declared_file）与入图断言（asserted_in_graph）之间可能因
 * BNode 重标识产生差额；断言图实体可能还包含运行时夹具（asserted_loaded）。
 * 图谱连线是去重边，单位与三元组不同，只作补充说明，不参与加法。
 */
export interface AccountingCountsLike {
  triples?: number;
  asserted?: number;
  asserted_loaded?: number;
  asserted_in_graph?: number;
  inferred?: number;
}

export interface TripleAccounting {
  triples: number | null;
  assertedInGraph: number | null;
  inferred: number | null;
  declaredFile: number | null;
  assertedLoaded: number | null;
  runtimeFixtures: number | null;
  bnodeGap: number | null;
  inferredEdges: number | null;
}

export function tripleAccounting(
  counts: AccountingCountsLike | null | undefined,
  inferredEdges?: number | null,
): TripleAccounting {
  const triples = typeof counts?.triples === 'number' ? counts.triples : null;
  const inferred = typeof counts?.inferred === 'number' ? counts.inferred : null;
  const declaredFile = typeof counts?.asserted === 'number' ? counts.asserted : null;
  const assertedLoaded = typeof counts?.asserted_loaded === 'number'
    ? counts.asserted_loaded
    : declaredFile;
  const assertedInGraph = typeof counts?.asserted_in_graph === 'number'
    ? counts.asserted_in_graph
    : (triples !== null && inferred !== null ? Math.max(0, triples - inferred) : null);
  const runtimeFixtures = declaredFile !== null && assertedLoaded !== null
    ? Math.max(0, assertedLoaded - declaredFile)
    : null;
  const bnodeGap = declaredFile !== null && assertedInGraph !== null
    ? Math.max(0, declaredFile - assertedInGraph)
    : null;
  return {
    triples,
    assertedInGraph,
    inferred,
    declaredFile,
    assertedLoaded,
    runtimeFixtures,
    bnodeGap,
    inferredEdges: typeof inferredEdges === 'number' ? inferredEdges : null,
  };
}

export function accountingFormula(accounting: TripleAccounting): string {
  const show = (value: number | null) => (value === null ? '—' : String(value));
  return `入图断言 ${show(accounting.assertedInGraph)} + 推理 ${show(accounting.inferred)} = ${show(accounting.triples)}`;
}

export function accountingTooltip(accounting: TripleAccounting): string {
  const show = (value: number | null) => (value === null ? '—' : String(value));
  const parts = [
    `源文件声明断言 ${show(accounting.declaredFile)} 条`,
    `断言图已加载 ${show(accounting.assertedLoaded)} 条`,
  ];
  if (accounting.runtimeFixtures !== null) {
    parts.push(`其中运行时夹具 ${accounting.runtimeFixtures} 条`);
  }
  parts.push(`入图断言 ${show(accounting.assertedInGraph)} 条`);
  if (accounting.bnodeGap !== null) {
    parts.push(`BNode 重标识未入闭包 ${accounting.bnodeGap} 条`);
  }
  parts.push(`推理三元组 ${show(accounting.inferred)} 条`);
  if (accounting.inferredEdges !== null) {
    parts.push(`图谱去重推理边 ${accounting.inferredEdges} 条（与三元组口径不同）`);
  }
  parts.push('口径：入图断言 + 推理 = 三元组总数');
  return parts.join('；');
}
