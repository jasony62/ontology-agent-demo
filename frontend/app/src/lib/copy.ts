/**
 * #637：统一动作显示词表。
 *
 * 统一的是显示文案，不是动作集合——各动作的确认话术与副作用仍由各业务组件维护。
 */
export const ACTION_COPY = {
  edit: '编辑',
  tryRun: '试跑',
  submitAdvice: '提交建议',
  adopt: '采纳',
  reject: '驳回',
  openRound: '发起新一轮',
  closeRound: '收轮',
  batchDispose: '批量处置',
  upload: '上传资料',
  retry: '重试',
  refresh: '刷新',
  import: '导入',
  export: '导出',
  save: '保存',
  cancel: '取消',
  close: '关闭',
  delete: '删除',
  copy: '复制',
  backToOverview: '返回概览',
} as const;

/**
 * 术语别名（#641 P2）：界面显示统一用右侧新词，旧词只在代码/历史数据里出现。
 * 别名索引保留：替换只改展示，不改事件名、接口字段或文件键。
 */
export const TERM_ALIASES = {
  落账: '记录',
  开轮: '发起评估',
  穷举: '覆盖',
  收口: '归档',
  未归因: '未归属',
  锚点: '定位证据',
} as const;

/** 统一口径展示名：三处新增来源不混用「推理新增」。 */
export const METRIC_COPY = {
  inferred: '推理新增',
  materialized: '物化新增',
  rulesDerived: '规则派生',
  unknown: '—',
} as const;

export const UNKNOWN = '—';
