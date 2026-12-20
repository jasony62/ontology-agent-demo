/** 领域项目状态中文标签（#725 抽到公共 lib，供领域中心与接入区共用；不新造文案）。 */
export const PROJECT_STATUS_LABELS: Record<string, string> = {
  draft: '草稿',
  brief_ready: '目标已填写',
  planned: '已规划',
  building: '开发中',
  submitted: '已提交产物',
  validating: '校验中',
  needs_fix: '待修复',
  ready_for_review: '待审核',
  approved: '已批准',
  installed: '已安装',
  active: '已激活',
  rejected: '已拒绝',
  rolled_back: '已回滚',
  archived: '已归档',
};

export function projectStatusLabel(status: string): string {
  return PROJECT_STATUS_LABELS[status] ?? status;
}
