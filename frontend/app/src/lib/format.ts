/**
 * 统一展示格式化（#640 P1-2）：时间与领域名只走这里。
 *
 * - `formatTime` 把后端 ISO（通常带 +00:00）转成本地 `MM-DD HH:mm · 相对时间`，
 *   全站不再直接显示原始时间戳后缀；
 * - `displayDomain` 把内部领域标识与展示名拼成 `智能体任务编排（agent_task）`，
 *   中文界面不出现裸 ID。
 */

function pad2(value: number): string {
  return String(value).padStart(2, '0');
}

function relativeFrom(ms: number, nowMs: number): string {
  const diff = Math.max(0, nowMs - ms);
  const minute = 60_000;
  const hour = 60 * minute;
  const day = 24 * hour;
  if (diff < minute) return '刚刚';
  if (diff < hour) return `${Math.floor(diff / minute)} 分钟前`;
  if (diff < day) return `${Math.floor(diff / hour)} 小时前`;
  if (diff < 30 * day) return `${Math.floor(diff / day)} 天前`;
  return '';
}

/** ISO 时间 → `12-17 08:11 · 8 分钟前`；无法解析时原样返回，不显示空白。 */
export function formatTime(value?: string | null, now: number = Date.now()): string {
  const text = String(value ?? '').trim();
  if (!text) return '—';
  const date = new Date(text);
  if (Number.isNaN(date.getTime())) return text;
  const base = `${pad2(date.getMonth() + 1)}-${pad2(date.getDate())} ${pad2(date.getHours())}:${pad2(date.getMinutes())}`;
  const rel = relativeFrom(date.getTime(), now);
  return rel ? `${base} · ${rel}` : base;
}

/** 领域展示名 + 原始 ID：`智能体任务编排（agent_task）`。原始 ID 不裸露。 */
export function displayDomain(id?: string | null, displayName?: string | null): string {
  const rawId = String(id ?? '').trim();
  const name = String(displayName ?? '').trim();
  if (name && rawId && name !== rawId) {
    // #737：显示名已经包含 ID 时不再重复追加「（id）」。
    if (name.includes(rawId)) return name;
    return `${name}（${rawId}）`;
  }
  return name || rawId || '—';
}

/** 领域展示名（不带括号 ID），用于下拉选项等紧凑位置；原始 ID 放进 title。 */
export function domainLabel(id?: string | null, displayName?: string | null): string {
  const rawId = String(id ?? '').trim();
  const name = String(displayName ?? '').trim();
  return name || rawId || '—';
}

/**
 * CQ 题集内部标识（`agent_task_cq_regression`）→ 业务名。
 * 展示用「智能体任务编排 · 回归题集」，原始 ID 放 title。
 */
export function suiteDisplayName(suite: string, domainName?: string): string {
  const raw = String(suite ?? '').trim();
  if (!raw) return '—';
  if (!raw.endsWith('_cq_regression')) return raw;
  const base = String(domainName ?? '').trim() || raw.replace(/_cq_regression$/, '') || raw;
  return `${base} · 回归题集`;
}

/**
 * 类数量统一口径（#639 P0-3 / #657 P2-2）：类计数含 owl:Thing 兜底根，业务类不含。
 * 主指标显示「类 27」，副标注单独给出 `业务类 26（owl:Thing 不计）`，避免 26/27 并置误读。
 */
export function classCountLabel(business: number, total: number): string {
  return business === total
    ? `业务类 ${business}`
    : `业务类 ${business}（owl:Thing 不计）`;
}

export interface McpSyncLike {
  synced?: boolean;
  api_domain?: string;
  mcp_domain?: string | null;
  api_epoch?: string | null;
  mcp_epoch?: string | null;
  reason?: string | null;
}

/**
 * MCP 未同步原因（#640 P1-3）：领域不同与领域相同但 epoch 旧是两种原因，
 * 不能都给「与页面不一致」。
 */
export function mcpSyncReason(
  sync: McpSyncLike,
  displayFor: (id: string) => string = (id) => id,
): string {
  const apiDomain = String(sync.api_domain ?? '').trim();
  const mcpDomain = String(sync.mcp_domain ?? '').trim();
  if (mcpDomain !== apiDomain) {
    return `MCP 仍指向 ${mcpDomain ? displayFor(mcpDomain) : '未知'}，页面是 ${apiDomain ? displayFor(apiDomain) : '未知'}`;
  }
  if (sync.api_epoch && sync.mcp_epoch && sync.mcp_epoch !== sync.api_epoch) {
    return '领域相同，MCP 仍是旧版本，点此重载工具';
  }
  return String(sync.reason ?? '').trim() || 'MCP 仍是旧领域，点此重载工具';
}
