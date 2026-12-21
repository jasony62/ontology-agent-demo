import { describe, expect, it } from 'vitest';
import {
  classCountLabel,
  displayDomain,
  domainLabel,
  formatTime,
  mcpSyncReason,
  suiteDisplayName,
} from './format';

describe('lib/format（#640 P1-2 / P1-3）', () => {
  it('formatTime 转为本地 MM-DD HH:mm 并附相对时间，不出现 +00:00', () => {
    const local = new Date(2026, 11, 16, 8, 11, 0);
    const iso = local.toISOString();
    const now = local.getTime() + 8 * 60_000;
    const text = formatTime(iso, now);
    expect(text).toBe('12-16 08:11 · 8 分钟前');
    expect(text).not.toContain('+00:00');
    expect(text).not.toContain('T');
  });

  it('formatTime 相对时间分级与缺失 / 非法输入', () => {
    const base = new Date(2026, 11, 16, 8, 0, 0);
    expect(formatTime(base.toISOString(), base.getTime() + 20_000)).toBe('12-16 08:00 · 刚刚');
    expect(formatTime(base.toISOString(), base.getTime() + 3 * 3_600_000)).toBe('12-16 08:00 · 3 小时前');
    expect(formatTime(base.toISOString(), base.getTime() + 2 * 86_400_000)).toBe('12-16 08:00 · 2 天前');
    expect(formatTime(base.toISOString(), base.getTime() + 45 * 86_400_000)).toBe('12-16 08:00');
    expect(formatTime('', 0)).toBe('—');
    expect(formatTime(null, 0)).toBe('—');
    expect(formatTime('not-a-date', 0)).toBe('not-a-date');
  });

  it('displayDomain 拼展示名与原始 ID；显示名已含 ID 时不再重复追加；domainLabel 用于紧凑选项', () => {
    expect(displayDomain('agent_task', '智能体任务编排')).toBe('智能体任务编排（agent_task）');
    expect(displayDomain('agent_task', 'agent_task')).toBe('agent_task');
    // #737：合同解析（contract_parse）（contract_parse）消失
    expect(displayDomain('contract_parse', '合同解析（contract_parse）')).toBe('合同解析（contract_parse）');
    expect(displayDomain('contract_parse', '合同解析（contract_parse）')).not.toMatch(/（contract_parse）（contract_parse）/);
    expect(displayDomain('agent_task')).toBe('agent_task');
    expect(displayDomain(null, null)).toBe('—');
    expect(domainLabel('agent_task', '智能体任务编排')).toBe('智能体任务编排');
    expect(domainLabel('agent_task')).toBe('agent_task');
    expect(domainLabel('', '')).toBe('—');
  });

  it('suiteDisplayName 只把 *_cq_regression 换成业务名，其余题集原样保留', () => {
    expect(suiteDisplayName('agent_task_cq_regression', '智能体任务编排'))
      .toBe('智能体任务编排 · 回归题集');
    expect(suiteDisplayName('agent_task_cq_regression')).toBe('agent_task · 回归题集');
    expect(suiteDisplayName('demo_cq', '智能体任务编排')).toBe('demo_cq');
    expect(suiteDisplayName('')).toBe('—');
  });

  it('#657 P2-2 classCountLabel 主次分离：26/27 不并置误读', () => {
    expect(classCountLabel(26, 27)).toBe('业务类 26（owl:Thing 不计）');
    expect(classCountLabel(27, 27)).toBe('业务类 27');
  });

  it('mcpSyncReason 区分领域不同与领域相同但 epoch 旧', () => {
    const displayFor = (id: string) => (id === 'imported' ? '导入的本体（imported）' : `智能体任务编排（${id}）`);
    expect(mcpSyncReason({
      synced: false, api_domain: 'agent_task', mcp_domain: 'imported',
    }, displayFor)).toBe('MCP 仍指向 导入的本体（imported），页面是 智能体任务编排（agent_task）');

    expect(mcpSyncReason({
      synced: false, api_domain: 'agent_task', mcp_domain: 'agent_task',
      api_epoch: 'e2', mcp_epoch: 'e1',
    }, displayFor)).toBe('领域相同，MCP 仍是旧版本，点此重载工具');

    expect(mcpSyncReason({
      synced: false, api_domain: 'agent_task', mcp_domain: null,
    }, displayFor)).toBe('MCP 仍指向 未知，页面是 智能体任务编排（agent_task）');

    expect(mcpSyncReason({
      synced: false, api_domain: 'agent_task', mcp_domain: 'agent_task',
      reason: '自定义原因',
    }, displayFor)).toBe('自定义原因');
    expect(mcpSyncReason({
      synced: false, api_domain: 'agent_task', mcp_domain: 'agent_task',
    }, displayFor)).toBe('MCP 仍是旧领域，点此重载工具');
  });
});
