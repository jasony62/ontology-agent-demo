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

/** 项目「下一步」文案（#736 / #745）：项目卡片、概览继续入口与详情顶部共用。 */
export function projectNextAction(project: { status?: string | null; pending_human?: boolean | null }): string {
  switch (project.status || '') {
    case 'draft':
    case 'brief_ready':
      return '填写项目目标';
    case 'planned':
      return '复制任务包给开发智能体';
    case 'building':
      return '等待智能体交回产物';
    case 'submitted':
    case 'validating':
    case 'ready_for_review':
      return '查看校验并做人工决定';
    case 'needs_fix':
    case 'rejected':
      return '按上一轮反馈重新生成任务包';
    case 'approved':
      return '生成发布版本';
    case 'installed':
      return '激活发布的版本';
    case 'active':
      return project.pending_human ? '处理待办' : '已激活，无待办';
    case 'rolled_back':
      return '检查回滚后的版本';
    case 'archived':
      return '查看归档项目';
    default:
      return project.pending_human ? '处理待人工事项' : '查看项目';
  }
}
