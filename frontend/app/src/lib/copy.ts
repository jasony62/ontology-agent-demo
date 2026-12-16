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
  openRound: '开轮',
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

/** 统一口径展示名：三处新增来源不混用「推理新增」。 */
export const METRIC_COPY = {
  inferred: '推理新增',
  materialized: '物化新增',
  rulesDerived: '规则派生',
  unknown: '—',
} as const;

export const UNKNOWN = '—';
