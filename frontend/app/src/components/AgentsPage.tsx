import { useCallback, useEffect, useMemo, useState } from 'react';
import { api } from '../api/client';
import type { AgentCard, AgentRoleDef, AgentsResponse, CapabilityCard } from '../api/client';
import CapabilityCardDrawer from './CapabilityCardDrawer';
import CopyBlock from './CopyBlock';
import { displayDomain, formatTime } from '../lib/format';
import { TERM_ALIASES } from '../lib/copy';

/**
 * 智能体名册（#632）：只读投影、可重算。
 *
 * 五类卡片穷举：具名智能体 / MCP 会话未投产 / 匿名通道桶 / 手工指令 / 空态引导。
 *  - 主指标统一两格（最近落账 + 留痕总数），第三格按岗位动态选，缺数据显示「—」；
 *  - human / system / CLI / 测试残留默认隐藏，按组归并可展开（仅视图层，账本只读）；
 *  - 接入向导三屏：复制配置 → 连接验证 → 第一单（教学演示不落账）。
 *  - 名册不是权限系统、不做配额；不托管智能体进程。
 */

const HIDDEN_GROUPS_KEY = 'oa.agents.hidden.v1';

const HIDDEN_GROUP_LABELS: Record<string, string> = {
  human: '人类操作留痕',
  system: '系统自动事件',
  cli: 'CLI 脚本留痕',
  test: '测试残留',
  other: '非智能体留痕',
  non_delegable: '不可委托（裁定放行岗 AU）',
};

/** 来源标识 → 中文名（#648 P1-9）：页面不出现 training_log / mcp 等源码标识。 */
const SOURCE_LABELS: Record<string, string> = {
  // #650 P2-3：名册里 mcp 未署名，展示层标「未署名」；技术详情（title / 原始值）仍保留 mcp。
  mcp: 'MCP 通道（未署名）',
  training_log: '训练日志',
  training: '训练日志',
  guanjia: '管家通道',
  extraction: '原料抽取',
  extraction_provenance: '抽取来源',
  mcp_sessions: 'MCP 会话',
  advice: '改进建议',
  advice_request: '建议请求',
  audit: '审计',
  cq: '题库训练',
  quality: '质量检查',
};

function sourceLabel(source: string): string {
  return SOURCE_LABELS[source] ?? aliasText(source);
}

/** 把来源 / 隐藏原因里的英文标识转成中文，避免源码式露出。 */
function chineseTerms(text: string): string {
  let out = aliasText(text);
  out = out.replace(
    /\b(training_log|training|mcp_sessions|mcp|guanjia|extraction_provenance|extraction|advice_request|advice|audit|cq|quality)\b/g,
    (match) => SOURCE_LABELS[match] ?? match,
  );
  out = out
    .replace(/\bhuman\b/gi, '人类')
    .replace(/\bsystem\b/gi, '系统')
    .replace(/\bcli\b/gi, 'CLI')
    .replace(/\btest\b/gi, '测试');
  return out;
}

/** MD / AD 等字母岗位代号的中文说明（#648 P1-6 tooltip）。 */
const ROLE_CODE_TITLES: Record<string, string> = {
  MD: '知识获取岗代号（资料与原料）',
  AD: '断言质检岗代号（质量与门禁）',
  AU: '裁定放行岗代号（人类保留，不可委托）',
};

function formatMaybe(value: string | null | undefined, display?: string | null): string {
  const raw = String(value ?? '').trim();
  if (raw) return formatTime(raw);
  const text = String(display ?? '').trim();
  return text || '—';
}

function aliasText(text: string): string {
  let out = text;
  for (const [from, to] of Object.entries(TERM_ALIASES)) out = out.split(from).join(to);
  return out;
}

/** 岗位能力卡 → 目标页（#641 P1-10）：业务页前缀 + 目标页名。 */
const CAPABILITY_PAGE_LINKS: Record<string, { label: string; href: string; target: string }> = {
  'quality-gates': { label: '去质量检查', href: '#/ontology/quality', target: '质量检查' },
  'extraction-scoring': { label: '去原料评分', href: '#/materials/extracts?status=raw', target: '原料审核' },
};

/** 标题旁「?」说明气泡：设计说明收进这里，页面正文只留一句定位（#641 P1-10）。 */
function HelpPopover({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <details className="agents-help">
      <summary aria-label={label} title="说明">?</summary>
      <div className="agents-help-body">{children}</div>
    </details>
  );
}

const KIND_LABELS: Record<string, string> = {
  agent: '具名智能体',
  session: 'MCP 会话',
  manual: '手工指令',
  anonymous: '匿名通道桶',
  empty: '空态引导',
  hidden: '隐藏留痕',
};

function loadHiddenPrefs(): Record<string, boolean> {
  try {
    const raw = window.localStorage.getItem(HIDDEN_GROUPS_KEY);
    if (!raw) return {};
    const parsed = JSON.parse(raw);
    return parsed && typeof parsed === 'object' ? parsed as Record<string, boolean> : {};
  } catch {
    return {};
  }
}

function saveHiddenPrefs(next: Record<string, boolean>) {
  try {
    window.localStorage.setItem(HIDDEN_GROUPS_KEY, JSON.stringify(next));
  } catch {
    /* 本地存储不可用时只影响本次记忆，不影响账本只读 */
  }
}

export interface AgentsPageProps {
  /** #637：full=原完整页（默认，兼容旧测试）；roster/roles/wizard=接入对象下三个视图/内嵌区块。 */
  mode?: 'full' | 'roster' | 'roles' | 'wizard';
  /** 内嵌在接入对象壳中时省略自身页头。 */
  embedded?: boolean;
  /** 岗位视图按岗位代号 / 名称筛选（来自路由 query）。 */
  roleFilter?: string;
  /** MCP 配置面板已展示完整配置时，向导第一步不再重复复制块。 */
  wizardCompact?: boolean;
  onNavigateRole?: (code: string) => void;
}

export default function AgentsPage({
  mode = 'full',
  embedded = false,
  roleFilter = '',
  wizardCompact = false,
  onNavigateRole,
}: AgentsPageProps = {}) {
  const [data, setData] = useState<AgentsResponse | null>(null);
  const [cards, setCards] = useState<CapabilityCard[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [expandedGroups, setExpandedGroups] = useState<Record<string, boolean>>(() => loadHiddenPrefs());
  const [wizardStep, setWizardStep] = useState(0);
  const [sampleCardId, setSampleCardId] = useState('');
  const [activeCardId, setActiveCardId] = useState<string | null>(null);
  // #650 P1-3：多张能力卡折叠为一个入口；记录当前展开的卡片名菜单键。
  const [openCardsMenu, setOpenCardsMenu] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    const [agentsRes, cardsRes] = await Promise.allSettled([
      api.agents(),
      api.capabilityCards(),
    ]);
    if (agentsRes.status === 'fulfilled') {
      setData(agentsRes.value);
    } else {
      setData(null);
      setError(`无法读取智能体名册：${agentsRes.reason instanceof Error
        ? agentsRes.reason.message
        : String(agentsRes.reason)}`);
    }
    if (cardsRes.status === 'fulfilled') {
      setCards(cardsRes.value.cards ?? []);
    } else {
      setCards([]);
    }
    setLoading(false);
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    if (cards.length === 0) return;
    if (!sampleCardId || !cards.some((item) => item.id === sampleCardId)) {
      setSampleCardId(cards[0].id);
    }
  }, [cards, sampleCardId]);

  const toggleGroup = (group: string) => {
    setExpandedGroups((prev) => {
      const next = { ...prev, [group]: !prev[group] };
      saveHiddenPrefs(next);
      return next;
    });
  };

  const visibleCards = useMemo(
    () => (data?.cards ?? []).filter((card) => !card.default_hidden && card.kind !== 'hidden'),
    [data],
  );
  const hiddenCards = useMemo(
    () => (data?.cards ?? []).filter((card) => card.default_hidden),
    [data],
  );
  const hiddenGroups = useMemo(() => {
    const groups: Record<string, AgentCard[]> = {};
    for (const card of hiddenCards) {
      const group = card.hidden_group || card.identity_kind || 'other';
      if (!groups[group]) groups[group] = [];
      groups[group].push(card);
    }
    return Object.entries(groups);
  }, [hiddenCards]);

  const activeCard = activeCardId
    ? cards.find((item) => item.id === activeCardId) ?? null
    : null;

  const steps = data?.wizard?.steps ?? [];
  const currentStep = steps[wizardStep] ?? steps[0] ?? null;
  const sampleCard = cards.find((item) => item.id === sampleCardId) ?? cards[0] ?? null;

  const rosterHelpContent = (
    <>
      <p>只读投影、可重算：从账本事件、抽取来源与 MCP 会话聚合。</p>
      <p>actor 约定：{data?.actor_convention || '写工具 actor 用小写字母开头、最长 32 位 [a-z0-9_-]。'}</p>
      <p>写操作未自报 actor 会回落到默认 MCP 通道，归入匿名通道桶；留空不影响调用，只影响归属。</p>
      <p>名册不是权限系统、不做配额，也不托管智能体进程。</p>
    </>
  );

  const mcpConfigText = useMemo(() => {
    const mcp = data?.mcp;
    if (!mcp) return '';
    return JSON.stringify({
      mcpServers: {
        ontology: { type: mcp.transport, url: mcp.url },
        cq: { type: mcp.transport, url: mcp.cq_url },
      },
    }, null, 2);
  }, [data]);

  const roleMembers = useCallback(
    (roleCode: string) => (data?.cards ?? []).filter(
      (card) => card.kind !== 'empty' && card.role?.code === roleCode,
    ),
    [data],
  );
  const allRolesEmpty = useMemo(() => {
    const allRoles = data?.roles ?? [];
    return allRoles.length > 0 && allRoles.every((role) => roleMembers(role.code).length === 0);
  }, [data, roleMembers]);

  const visibleRoles = useMemo(() => {
    const roles = data?.roles ?? [];
    if (!roleFilter) return roles;
    const q = roleFilter.trim().toLowerCase();
    return roles.filter((role) => {
      const aliases = role.aliases ?? [];
      return role.code.toLowerCase() === q
        || role.name.toLowerCase() === q
        || role.code.toLowerCase().includes(q)
        || aliases.some((alias) => alias.toLowerCase() === q);
    });
  }, [data, roleFilter]);

  const visibleIdentityCount = visibleCards.filter((card) => card.kind !== 'empty').length;
  const visibleTotal = data
    ? (data.summary.trace_total_visible
      ?? visibleCards.reduce((sum, card) => sum + (card.kind === 'empty' ? 0 : Number(card.trace_total || 0)), 0))
    : 0;
  const hiddenTotal = data
    ? (data.summary.trace_total_hidden
      ?? hiddenCards.reduce((sum, card) => sum + (card.kind === 'empty' ? 0 : Number(card.trace_total || 0)), 0))
    : 0;
  const grandTotal = visibleTotal + hiddenTotal;
  const hiddenTraceByGroup = (group: string) => hiddenCards
    .filter((card) => (card.hidden_group || card.identity_kind) === group)
    .reduce((sum, card) => sum + Number(card.trace_total || 0), 0);
  const humanHiddenTrace = hiddenTraceByGroup('human');
  const systemHiddenTrace = hiddenTraceByGroup('system');
  const anonymousEvents = data?.summary.anonymous_events ?? 0;
  const denominatorNote = `可见留痕 ${visibleTotal} 条中 ${anonymousEvents} 条未归属；隐藏 ${hiddenTotal} 条另计`;
  const capabilityCardName = (cardId: string) => cards.find((item) => item.id === cardId)?.name || '能力卡';
  // #650 P1-3：能力卡 id 先去重（保留首次出现顺序），同名按钮最多渲染一个。
  const uniqueCapabilityCards = (ids: string[]) => Array.from(new Set(ids.filter(Boolean)));
  const delegableRoles = visibleRoles.filter((role) => role.has_agent_card);
  const humanRoles = visibleRoles.filter((role) => !role.has_agent_card);

  const renderMetrics = (card: AgentCard) => (
    <dl className="agents-metrics" aria-label={`${card.name} 指标`}>
      {card.metrics.map((metric) => (
        <div
          key={metric.key}
          className={`agents-metric${metric.available ? '' : ' unavailable'}`}
          title={metric.source ? `来源：${metric.source === 'mcp' ? metric.source : sourceLabel(metric.source)}` : undefined}
        >
          <dt>{aliasText(metric.label)}</dt>
          <dd>
            {metric.key === 'recent_at' || metric.key === 'recent'
              ? formatMaybe(typeof metric.value === 'string' ? metric.value : null, metric.display)
              : metric.display}
          </dd>
        </div>
      ))}
    </dl>
  );

  const renderCard = (card: AgentCard, hidden = false) => {
    const kind = card.kind === 'hidden' ? card.identity_kind || 'hidden' : card.kind;
    const isAnonymous = kind === 'anonymous';
    const isSession = kind === 'session';
    const isEmpty = kind === 'empty';
    return (
      <article
        key={card.id}
        className={`panel agents-card agents-card-${kind}${hidden ? ' is-hidden' : ''}${isEmpty ? ' non-identity' : ''}`}
        data-agent-id={card.id}
      >
        <header className="agents-card-head">
          <div className="agents-card-title">
            <h4>{card.name || card.id}</h4>
            <span className={`agents-kind-badge kind-${kind}`}>
              {KIND_LABELS[kind] ?? kind}
            </span>
            {card.role_label && (
              <span className="agents-role-badge" title={`岗位：${card.role_label}${card.role?.code ? `（${card.role.code}）` : ''}`}>
                岗位 · {card.role_label}
              </span>
            )}
            {isSession && card.status_label && (
              <span className={`agents-status-badge${card.production ? ' active' : ''}`}>
                {card.status_label}
              </span>
            )}
          </div>
          {card.actor && <code className="agents-actor">actor={card.actor}</code>}
        </header>

        {isEmpty && (
          <p className="agents-empty-message">
            {card.message || '尚未接入智能体：从接入向导复制 MCP 配置开始。'}
          </p>
        )}

        {isAnonymous && (
          <>
            <p className="agents-anonymous-ratio">
              未归属占比 <b>{card.anonymous_ratio_display || '—'}</b>
              {typeof card.anonymous_events === 'number' && (
                <span className="agents-muted">（匿名事件 {card.anonymous_events} 条）</span>
              )}
            </p>
            <p className="agents-muted agents-denominator">{denominatorNote}</p>
          </>
        )}

        {isSession && card.session && (
          <p className="agents-session-meta">
            客户端 {card.session.client_name || '—'} · 初始化 {formatTime(card.session.initialized_at)} ·
            写动作 {card.session.write_actions} · 工具调用 {card.session.tool_calls}
          </p>
        )}

        {!isEmpty && renderMetrics(card)}

        {(card.hint || card.message) && !isEmpty && (
          <p className="agents-card-hint">{card.hint || card.message}</p>
        )}

        <footer className="agents-card-foot">
          <div className="agents-sources">
            {card.sources.map((source) => (
              <span key={source} className="agents-source-chip" title={source}>
                {sourceLabel(source)}
              </span>
            ))}
            {card.hidden_reason && (
              <span className="agents-muted" title={card.hidden_reason}>
                {chineseTerms(card.hidden_reason)}
              </span>
            )}
          </div>
          {(() => {
            const cardIds = uniqueCapabilityCards(card.capability_cards);
            if (cardIds.length === 0) return null;
            const menuKey = `identity:${card.id}`;
            if (cardIds.length === 1) {
              const cardId = cardIds[0];
              return (
                <div className="agents-card-cards">
                  <button
                    type="button"
                    className="btn link"
                    title={`查看能力卡 ${capabilityCardName(cardId)}（${cardId}）`}
                    aria-label={`查看能力卡 ${capabilityCardName(cardId)}`}
                    onClick={() => setActiveCardId(cardId)}
                  >
                    查看能力卡
                  </button>
                </div>
              );
            }
            return (
              <div className="agents-card-cards">
                <button
                  type="button"
                  className="btn link"
                  aria-expanded={openCardsMenu === menuKey}
                  title={`查看 ${cardIds.length} 张能力卡`}
                  onClick={() => setOpenCardsMenu((cur) => (cur === menuKey ? null : menuKey))}
                >
                  查看能力卡（{cardIds.length}）
                </button>
                {openCardsMenu === menuKey && (
                  <div className="agents-card-cards-menu" role="menu" aria-label="能力卡列表">
                    {cardIds.map((cardId) => (
                      <button
                        key={cardId}
                        type="button"
                        role="menuitem"
                        className="btn link"
                        onClick={() => { setActiveCardId(cardId); setOpenCardsMenu(null); }}
                      >
                        {capabilityCardName(cardId)}
                      </button>
                    ))}
                  </div>
                )}
              </div>
            );
          })()}
        </footer>
      </article>
    );
  };

  const renderRoleCard = (role: AgentRoleDef, suppressEmpty: boolean) => {
    const members = roleMembers(role.code);
    const latest = members
      .filter((card) => card.recent_at)
      .sort((a, b) => String(b.recent_at).localeCompare(String(a.recent_at)))[0];
    return (
      <div
        key={role.code}
        className={`agents-role-item${role.has_agent_card ? '' : ' non-delegable'}`}
        data-role-code={role.code}
      >
        <div className="agents-role-head">
          <h4>{role.name}</h4>
          <code title={ROLE_CODE_TITLES[role.code] ?? `岗位代号：${role.code}`}>{role.code}</code>
          {!role.has_agent_card && (
            <span className="agents-role-note">无智能体卡 · 不可委托</span>
          )}
        </div>
        <p className="agents-role-responsibility">{role.responsibility}</p>
        {!suppressEmpty && (
          <div className="agents-role-activity">
            {members.length > 0 ? (
              <>
                <p className="agents-role-registered">
                  当前登记：{members.map((card) => card.name || card.id).join('、')}
                </p>
                <p className="agents-role-recent">
                  最近操作：{latest
                    ? `${latest.name || latest.id} · ${formatTime(latest.recent_at)}`
                    : '暂无记录'}
                </p>
              </>
            ) : (
              <p className="agents-role-registered agents-muted">暂无登记</p>
            )}
          </div>
        )}
        {(() => {
          const cardIds = uniqueCapabilityCards(role.capability_cards);
          if (cardIds.length === 0) return null;
          // #650 P1-3：同一岗位的卡片入口收拢——「去…」按目标页去重只留一个主入口，
          // 「查看能力卡」整个岗位只渲染一个（多张显示数量，点开展开卡片名列表）。
          const links = cardIds
            .map((cardId) => CAPABILITY_PAGE_LINKS[cardId])
            .filter((link): link is { label: string; href: string; target: string } => Boolean(link));
          const seenLinks = new Set<string>();
          const uniqueLinks = links.filter((link) => {
            if (seenLinks.has(link.href)) return false;
            seenLinks.add(link.href);
            return true;
          });
          const firstWithLink = cardIds.find((cardId) => CAPABILITY_PAGE_LINKS[cardId]);
          const menuKey = `role:${role.code}`;
          return (
            <div className="agents-role-cards">
              {uniqueLinks.map((link) => (
                <a
                  key={link.href}
                  className="btn link"
                  href={link.href}
                  title={`${link.target}（${firstWithLink ?? link.target}）`}
                >
                  {link.label}
                </a>
              ))}
              {cardIds.length === 1 ? (
                <button
                  type="button"
                  className="btn link"
                  title={`查看能力卡 ${capabilityCardName(cardIds[0])}（${cardIds[0]}）`}
                  aria-label={`查看能力卡 ${capabilityCardName(cardIds[0])}`}
                  onClick={() => setActiveCardId(cardIds[0])}
                >
                  查看能力卡
                </button>
              ) : (
                <>
                  <button
                    type="button"
                    className="btn link"
                    aria-expanded={openCardsMenu === menuKey}
                    title={`查看 ${cardIds.length} 张能力卡`}
                    onClick={() => setOpenCardsMenu((cur) => (cur === menuKey ? null : menuKey))}
                  >
                    查看能力卡（{cardIds.length}）
                  </button>
                  {openCardsMenu === menuKey && (
                    <div className="agents-card-cards-menu" role="menu" aria-label="能力卡列表">
                      {cardIds.map((cardId) => (
                        <button
                          key={cardId}
                          type="button"
                          role="menuitem"
                          className="btn link"
                          title={`查看能力卡 ${capabilityCardName(cardId)}（${cardId}）`}
                          onClick={() => { setActiveCardId(cardId); setOpenCardsMenu(null); }}
                        >
                          {capabilityCardName(cardId)}
                        </button>
                      ))}
                    </div>
                  )}
                </>
              )}
            </div>
          );
        })()}
      </div>
    );
  };

  return (
    <section
      className={`agents-page agents-page--${mode}${embedded ? ' is-embedded' : ''}`}
      aria-label="智能体名册"
    >
      {!embedded && (
      <header className="agents-head">
        <div className="agents-head-title">
          <h2>智能体名册</h2>
          <HelpPopover label="名册说明">{rosterHelpContent}</HelpPopover>
          <p className="agents-lead">这里看谁在用、用了什么工具、哪些没归到人。</p>
        </div>
        <div className="agents-head-actions">
          <button
            type="button"
            className="btn secondary"
            onClick={() => void load()}
            disabled={loading}
          >
            {loading ? '刷新中…' : '刷新名册'}
          </button>
        </div>
      </header>
      )}
      {embedded && mode === 'roster' && (
        <div className="agents-embedded-toolbar">
          <p className="agents-lead">这里看谁在用、用了什么工具、哪些没归到人。</p>
          <div className="agents-embedded-toolbar-actions">
            <HelpPopover label="名册说明">{rosterHelpContent}</HelpPopover>
            <button type="button" className="btn secondary" onClick={() => void load()} disabled={loading}>
              {loading ? '刷新中…' : '刷新名册'}
            </button>
          </div>
        </div>
      )}

      {error && (
        <div className="agents-error" role="alert">
          <span>{error}</span>
          <button type="button" className="btn link" onClick={() => void load()}>
            重试
          </button>
        </div>
      )}

      {loading && !data && !error && <p className="agents-muted">正在读取名册投影…</p>}

      {data && (
        <>
          {(mode === 'full' || mode === 'roster') && (
          <section className="agents-summary panel" aria-label="名册摘要">
            <div className="agents-summary-main">
              <div className="agents-summary-metric">
                <span>最近记录</span>
                <b>{formatMaybe(data.metrics.recent_at ?? data.summary.recent_at, data.metrics.recent_at_display)}</b>
              </div>
              <div className="agents-summary-metric">
                <span title="按当前账本实时累计，不是采集时的固定快照">
                  留痕总数 <small className="agents-live-note">实时累计</small>
                </span>
                <b>{data.metrics.trace_total_display ?? data.summary.trace_total_display}</b>
              </div>
              <div className="agents-summary-metric" title={denominatorNote}>
                <span>未归属占比</span>
                <b>{data.summary.anonymous_ratio_display}</b>
                <small className="agents-metric-note">{denominatorNote}</small>
              </div>
              <div className="agents-summary-metric">
                <span>已登记会话</span>
                <b>{data.summary.sessions}</b>
              </div>
            </div>
            <p className="agents-summary-total">
              合计 <b>{grandTotal}</b> 条留痕 = 可见身份卡 <b>{visibleIdentityCount}</b> 张（<b>{visibleTotal}</b> 条）
              {' '}+ 默认隐藏 <b>{hiddenCards.length}</b> 张（<b>{hiddenTotal}</b> 条）
              {data.empty ? '。当前尚无智能体留痕。' : '。默认隐藏卡可在下方「未归属留痕」展开查看。'}
            </p>
            <div
              className="agents-account-bar"
              role="img"
              aria-label={`可见留痕 ${visibleTotal} 条，默认隐藏 ${hiddenTotal} 条`}
            >
              {grandTotal > 0 && visibleTotal > 0 && (
                <span
                  className="agents-account-visible"
                  style={{ flexGrow: visibleTotal }}
                  title={`可见身份卡 ${visibleIdentityCount} 张 · ${visibleTotal} 条`}
                />
              )}
              {grandTotal > 0 && hiddenTotal > 0 && (
                <span
                  className="agents-account-hidden"
                  style={{ flexGrow: hiddenTotal }}
                  title={`默认隐藏 ${hiddenCards.length} 张 · ${hiddenTotal} 条`}
                />
              )}
            </div>
            <div className="agents-human panel">
              <h4>人类留痕</h4>
              <p className="agents-human-metrics">
                最近记录 <b>{formatMaybe(data.human.recent_at, data.human.recent_at_display)}</b>
                {' · '}<span title="按当前账本实时累计">留痕总数</span> <b>{data.human.trace_total_display}</b>
              </p>
              <p className="agents-muted">{chineseTerms(data.human.note)}</p>
            </div>
          </section>
          )}

          {(mode === 'full' || mode === 'roster') && (
          <section className="agents-cards" aria-label="身份卡">
            <div className="agents-section-head">
              <h3>身份卡（{visibleIdentityCount}）</h3>
              <span className="agents-muted">可见留痕 {visibleTotal} 条</span>
              <HelpPopover label="身份卡说明">
                五类覆盖：具名智能体 / MCP 会话 / 手工指令 / 匿名通道桶 / 空态引导（非身份卡）。
              </HelpPopover>
            </div>
            {visibleCards.length === 0 && !loading && (
              <p className="agents-muted">暂无可见身份卡。</p>
            )}
            <div className="agents-card-grid">
              {visibleCards.map((card) => renderCard(card))}
            </div>
          </section>
          )}

          {(mode === 'full' || mode === 'roster') && hiddenGroups.length > 0 && (
            <section className="agents-hidden" aria-label="未归属留痕">
              <div className="agents-section-head">
                <h3>未归属留痕（{hiddenTotal}）</h3>
                <span className="agents-muted">
                  {hiddenCards.length} 张 · 人类 {humanHiddenTrace} 条 · 系统 {systemHiddenTrace} 条
                </span>
                <HelpPopover label="隐藏留痕说明">
                  人类 / 系统 / CLI 脚本 / 测试残留默认归并；展开与收起只是本页视图操作，账本只读、不改写。
                </HelpPopover>
              </div>
              <div className="agents-hidden-groups">
                {hiddenGroups.map(([group, groupCards]) => {
                  const expanded = Boolean(expandedGroups[group]);
                  return (
                    <div key={group} className={`panel agents-hidden-group${expanded ? ' expanded' : ''}`}>
                      <header className="agents-hidden-head">
                        <div>
                          <h4>{HIDDEN_GROUP_LABELS[group] ?? group}</h4>
                          <span className="agents-muted">{groupCards.length} 张卡片</span>
                        </div>
                        <button
                          type="button"
                          className="btn secondary"
                          aria-expanded={expanded}
                          onClick={() => toggleGroup(group)}
                        >
                          {expanded ? '收起归并' : `展开查看（${groupCards.length}）`}
                        </button>
                      </header>
                      {expanded && (
                        <div className="agents-hidden-cards">
                          {groupCards.map((card) => renderCard(card, true))}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            </section>
          )}

          {(mode === 'full' || mode === 'roles') && (
          <section className="agents-roles panel" aria-label="岗位视角">
            <div className="agents-section-head">
              <h3>岗位视角（七席）</h3>
              <HelpPopover label="岗位说明">
                <p>教学层：岗位只是 actor 命名约定，不设绑定、不做权限校验；actor 对齐岗位代号时身份卡显示岗位徽标。</p>
                <p>
                  actor 约定：{data.actor_convention || '写工具 actor 用小写字母开头、最长 32 位 [a-z0-9_-]。'}
                </p>
              </HelpPopover>
            </div>
            {roleFilter && (
              <p className="agents-role-filter-note">
                当前筛选：{visibleRoles.map((role) => role.name).join('、') || roleFilter} · 命中 {visibleRoles.length} 个岗位
                <button type="button" className="btn link" onClick={() => onNavigateRole?.('')}>显示全部岗位</button>
              </p>
            )}
            {allRolesEmpty && (
              <div className="agents-role-empty panel" role="status">
                <h4>还没有智能体登记岗位</h4>
                <p className="agents-muted">如何登记岗位：三步把外部智能体对齐到七席。</p>
                <ol className="agents-role-empty-steps">
                  <li>
                    <b>复制 MCP 配置</b>
                    <span>在「MCP 配置」复制双端点配置，启动外部智能体。</span>
                  </li>
                  <li>
                    <b>按岗位代号命名 actor</b>
                    <span>写工具时把 actor 设为 guanjia / chutiguan 等岗位代号或别名。</span>
                  </li>
                  <li>
                    <b>首次调用自动聚合</b>
                    <span>名册从账本事件读取演员，岗位卡自动显示登记与最近操作。</span>
                  </li>
                </ol>
              </div>
            )}
            {delegableRoles.length > 0 && (
              <div className="agents-role-group">
                <h4 className="agents-role-group-title">可委托智能体（{delegableRoles.length}）</h4>
                <div className="agents-role-grid">
                  {delegableRoles.map((role) => renderRoleCard(role, allRolesEmpty))}
                </div>
              </div>
            )}
            {humanRoles.length > 0 && (
              <div className="agents-role-group agents-role-group-human">
                <h4 className="agents-role-group-title">人类保留（{humanRoles.length}）</h4>
                <div className="agents-role-grid agents-role-grid-human">
                  {humanRoles.map((role) => renderRoleCard(role, allRolesEmpty))}
                </div>
              </div>
            )}
            {visibleRoles.length === 0 && <p className="agents-muted">没有匹配的岗位。</p>}
          </section>
          )}

          {(mode === 'full' || mode === 'wizard') && (
          <section className="agents-wizard panel" aria-label="接入向导">
            <div className="agents-section-head">
              <h3>接入向导</h3>
              <span className="agents-muted">三步接入</span>
              <HelpPopover label="接入向导说明">
                复制配置 → 连接验证 → 第一单（教学演示，不记录账本、不生成任务实例）。
              </HelpPopover>
            </div>
            <div className="wizard-steps" role="tablist" aria-label="接入向导步骤">
              {steps.map((step, index) => (
                <button
                  key={step.id}
                  type="button"
                  role="tab"
                  aria-selected={index === wizardStep}
                  className={`wizard-step-tab${index === wizardStep ? ' active' : ''}`}
                  onClick={() => setWizardStep(index)}
                >
                  <span className="wizard-step-num">{step.order ?? index + 1}</span>
                  <span>{step.title}</span>
                </button>
              ))}
            </div>

            {currentStep && (
              <div className="wizard-screen" role="tabpanel" aria-label={currentStep.title}>
                <p className="wizard-desc">{currentStep.description}</p>

                {currentStep.id === 'connect' && (
                  <>
                    {wizardCompact ? (
                      <p className="agents-note wizard-compact-pointer">
                        MCP 端点、客户端配置与启动命令见上方「MCP 配置」区；此处只保留接入步骤与 actor 命名约定。
                      </p>
                    ) : (
                      <>
                        <div className="wizard-endpoints">
                          <div className="wizard-endpoint">
                            <span className="wizard-endpoint-label">本体 MCP 端点</span>
                            <code>{data.mcp.url}</code>
                          </div>
                          <div className="wizard-endpoint">
                            <span className="wizard-endpoint-label">CQ MCP 端点</span>
                            <code>{data.mcp.cq_url}</code>
                          </div>
                          <div className="wizard-endpoint">
                            <span className="wizard-endpoint-label">领域 / 传输</span>
                            <code>{displayDomain(data.domain, data.display_name)} · {data.mcp.transport}</code>
                          </div>
                        </div>
                        <CopyBlock code={mcpConfigText} label="MCP 配置" />
                        <CopyBlock code={data.mcp.start_command} label="启动命令" />
                        {data.mcp.note && <p className="agents-note">{data.mcp.note}</p>}
                      </>
                    )}
                    <div className="wizard-actor-convention">
                      <h4>actor 命名约定</h4>
                      <p>{data.actor_convention || currentStep.actor_convention}</p>
                      <p className="agents-muted">
                        写操作未自报 actor 会回落到默认通道 mcp，归入匿名通道桶；留空不影响调用，只影响归因。
                      </p>
                    </div>
                  </>
                )}

                {currentStep.id === 'verify' && (
                  <>
                    <div className="wizard-verify">
                      <span
                        className={`wizard-light${(currentStep.sessions_count ?? 0) > 0 ? ' on' : ''}`}
                        role="img"
                        aria-label={(currentStep.sessions_count ?? 0) > 0 ? '会话登记亮灯' : '尚未登记会话'}
                      />
                      <div>
                        <b>
                          {(currentStep.sessions_count ?? 0) > 0
                            ? `已登记 ${currentStep.sessions_count} 个会话：连接成功`
                            : '尚未登记会话：启用 MCP 后客户端发 initialize 即登记亮灯'}
                        </b>
                        <p className="agents-muted">
                          会话登记只记协议初始化与工具调用计数，不落任务台账。
                        </p>
                      </div>
                    </div>
                    {currentStep.sessions && currentStep.sessions.length > 0 && (
                      <ul className="wizard-sessions">
                        {currentStep.sessions.map((session) => (
                          <li key={session.session_id} className="wizard-session">
                            <span className="wizard-session-name">
                              {session.client_name || `MCP 会话 ${session.session_id.slice(0, 8)}`}
                            </span>
                            <span className="agents-muted">
                              初始化 {formatTime(session.initialized_at)} · 最近 {formatTime(session.last_seen_at)} ·
                              工具调用 {session.tool_calls} · 写动作 {session.write_actions}
                            </span>
                          </li>
                        ))}
                      </ul>
                    )}
                    <button
                      type="button"
                      className="btn secondary"
                      onClick={() => void load()}
                      disabled={loading}
                    >
                      {loading ? '核验中…' : '刷新会话登记'}
                    </button>
                  </>
                )}

                {currentStep.id === 'first_task' && (
                  <>
                    <label className="field wizard-sample-select">
                      <span className="field-label">选择一段能力卡示范指令</span>
                      <select
                        aria-label="选择示例能力卡"
                        value={sampleCard?.id ?? ''}
                        onChange={(event) => setSampleCardId(event.target.value)}
                      >
                        {cards.map((card) => (
                          <option key={card.id} value={card.id}>{card.name}</option>
                        ))}
                      </select>
                    </label>
                    {sampleCard ? (
                      <>
                        <CopyBlock
                          code={sampleCard.example_prompt}
                          label={`${sampleCard.name}示例指令`}
                          note="复制给外部智能体试跑；教学演示不记录账本、不生成任务实例。"
                        />
                        <p className="agents-muted">
                          {currentStep.example_prompt_hint
                            || '打开能力卡复制示例指令；产物经既有通道回流，裁定留痕在账本。'}
                        </p>
                        <button
                          type="button"
                          className="btn link"
                          onClick={() => setActiveCardId(sampleCard.id)}
                        >
                          查看完整能力卡（{sampleCard.name}）
                        </button>
                      </>
                    ) : (
                      <p className="agents-muted">
                        能力卡文档暂不可用，请稍后刷新；也可直接打开某一能力线的详情查看示例指令。
                      </p>
                    )}
                  </>
                )}

                <div className="wizard-nav">
                  <button
                    type="button"
                    className="btn secondary"
                    disabled={wizardStep <= 0}
                    onClick={() => setWizardStep((step) => Math.max(0, step - 1))}
                  >
                    上一步
                  </button>
                  <button
                    type="button"
                    className="btn"
                    disabled={wizardStep >= steps.length - 1}
                    onClick={() => setWizardStep((step) => Math.min(steps.length - 1, step + 1))}
                  >
                    下一步
                  </button>
                </div>
              </div>
            )}
          </section>
          )}
        </>
      )}

      {activeCardId && (
        <CapabilityCardDrawer
          cardId={activeCardId}
          initialCard={activeCard}
          onClose={() => setActiveCardId(null)}
        />
      )}
    </section>
  );
}
