import { Fragment, useCallback, useEffect, useMemo, useState } from 'react';
import { api } from '../api/client';
import type { AgentCard, AgentClient, AgentsResponse, CapabilityCard } from '../api/client';
import CapabilityCardDrawer from './CapabilityCardDrawer';
import CopyBlock from './CopyBlock';
import { displayDomain, formatTime } from '../lib/format';
import { TERM_ALIASES } from '../lib/copy';

/**
 * 智能体名册（#632 / #725 version 2）：只读投影、可重算。
 *
 * 四个维度各算各的、不相加：
 *  - 账本事件（谁在写，事件身份卡 / 匿名通道 / 隐藏留痕）；
 *  - MCP 连接（当前领域通道，按客户端名归并，客户端表格 + 会话明细）；
 *  - 其它通道（跨领域 / 项目通道，只给按通道聚合计数）。
 * 名册不是权限系统、不做配额，也不托管智能体进程。
 * #742：项目开发只在「领域包 > 开发中」，名册仅保留一句说明与链接。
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

const OTHER_CHANNEL_LABELS: Record<string, string> = {
  project: '领域包项目管理',
};

/** 来源标识 → 中文名（#648 P1-9）：页面不出现 training_log / mcp 等源码标识。 */
const SOURCE_LABELS: Record<string, string> = {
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
  /** #637：full=原完整页（默认）；roster/wizard=接入对象下名册视图 / 内嵌向导区块。 */
  mode?: 'full' | 'roster' | 'wizard';
  /** 内嵌在接入对象壳中时省略自身页头。 */
  embedded?: boolean;
  /** MCP 配置面板已展示完整配置时，向导第一步不再重复复制块。 */
  wizardCompact?: boolean;
}

export default function AgentsPage({
  mode = 'full',
  embedded = false,
  wizardCompact = false,
}: AgentsPageProps = {}) {
  const [data, setData] = useState<AgentsResponse | null>(null);
  const [cards, setCards] = useState<CapabilityCard[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [expandedGroups, setExpandedGroups] = useState<Record<string, boolean>>(() => loadHiddenPrefs());
  const [wizardStep, setWizardStep] = useState(0);
  const [sampleCardId, setSampleCardId] = useState('');
  const [activeCardId, setActiveCardId] = useState<string | null>(null);
  const [openCardsMenu, setOpenCardsMenu] = useState<string | null>(null);
  const [otherChannelsOpen, setOtherChannelsOpen] = useState(false);
  const [idleClientsOpen, setIdleClientsOpen] = useState(false);
  const [openClientSessions, setOpenClientSessions] = useState<Record<string, boolean>>({});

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

  useEffect(() => { void load(); }, [load]);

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

  const toggleClientSessions = (clientId: string) => {
    setOpenClientSessions((prev) => ({ ...prev, [clientId]: !prev[clientId] }));
  };

  const allCards = data?.cards ?? [];
  const visibleCards = useMemo(
    () => allCards.filter((card) => !card.default_hidden && card.kind !== 'hidden' && card.kind !== 'empty'),
    [allCards],
  );
  const emptyCard = useMemo(() => allCards.find((card) => card.kind === 'empty') ?? null, [allCards]);
  const hiddenCards = useMemo(() => allCards.filter((card) => card.default_hidden), [allCards]);
  const clients = data?.clients ?? [];
  const visibleClients = useMemo(() => clients.filter((client) => !client.hidden), [clients]);
  const productionClients = useMemo(() => visibleClients.filter((client) => client.production), [visibleClients]);
  const idleClients = useMemo(() => visibleClients.filter((client) => !client.production), [visibleClients]);
  const hiddenClients = useMemo(() => clients.filter((client) => client.hidden), [clients]);

  const hiddenGroupEntries = useMemo(() => {
    const map: Record<string, { cards: AgentCard[]; clients: AgentClient[] }> = {};
    for (const card of hiddenCards) {
      const group = card.hidden_group || card.identity_kind || 'other';
      if (!map[group]) map[group] = { cards: [], clients: [] };
      map[group].cards.push(card);
    }
    for (const client of hiddenClients) {
      const group = client.hidden_group || 'test';
      if (!map[group]) map[group] = { cards: [], clients: [] };
      map[group].clients.push(client);
    }
    const preferred = ['test', 'human', 'system', 'cli', 'other', 'non_delegable'];
    return Object.entries(map).sort(([a], [b]) => {
      const ia = preferred.indexOf(a);
      const ib = preferred.indexOf(b);
      return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib) || a.localeCompare(b);
    });
  }, [hiddenCards, hiddenClients]);

  const activeCard = activeCardId
    ? cards.find((item) => item.id === activeCardId) ?? null
    : null;

  const steps = data?.wizard?.steps ?? [];
  const currentStep = steps[wizardStep] ?? steps[0] ?? null;
  const sampleCard = cards.find((item) => item.id === sampleCardId) ?? cards[0] ?? null;

  const rosterHelpContent = (
    <>
      <p>只读投影、可重算：账本事件、MCP 连接与项目开发四个维度各算各的，不相加。</p>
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

  const capabilityCardName = (cardId: string) => cards.find((item) => item.id === cardId)?.name || '能力卡';
  const uniqueCapabilityCards = (ids: string[]) => Array.from(new Set(ids.filter(Boolean)));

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

  const renderCard = (card: AgentCard) => {
    const kind = card.kind === 'hidden' ? card.identity_kind || 'hidden' : card.kind;
    const isAnonymous = kind === 'anonymous';
    const isEmpty = kind === 'empty';
    return (
      <article
        key={card.id}
        className={`panel agents-card agents-card-${kind}${isEmpty ? ' non-identity' : ''}`}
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
          </div>
          {card.actor && <code className="agents-actor">actor={card.actor}</code>}
        </header>

        {isEmpty && (
          <p className="agents-empty-message">
            {card.message || '尚未接入智能体：从接入向导复制 MCP 配置开始。'}
          </p>
        )}

        {isAnonymous && (
          <p className="agents-anonymous-ratio">
            未归属占比 <b>{card.anonymous_ratio_display || '—'}</b>
            {typeof card.anonymous_events === 'number' && (
              <span className="agents-muted">（匿名事件 {card.anonymous_events} 条）</span>
            )}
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

  const renderClientTable = (rows: AgentClient[]) => (
    <div className="agents-client-table-wrap">
      <table className="agents-client-table">
        <thead>
          <tr>
            <th>客户端</th>
            <th>连接</th>
            <th>工具调用</th>
            <th>写动作</th>
            <th>最近连接</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((client) => {
            const sessionsOpen = Boolean(openClientSessions[client.id]);
            return (
              <Fragment key={client.id}>
                <tr data-client-id={client.id}>
                  <td><b>{client.name}</b>{client.role_label ? ` · ${client.role_label}` : ''}</td>
                  <td>{client.connections}</td>
                  <td>{client.tool_calls}</td>
                  <td>{client.write_actions}</td>
                  <td>{formatMaybe(client.last_seen_at)}</td>
                  <td>
                    <button
                      type="button"
                      className="btn link"
                      aria-expanded={sessionsOpen}
                      onClick={() => toggleClientSessions(client.id)}
                    >
                      查看会话（{client.sessions.length}）
                    </button>
                  </td>
                </tr>
                {sessionsOpen && (
                  <tr className="agents-client-sessions-row">
                    <td colSpan={6}>
                      <div className="agents-client-sessions" aria-label={`${client.name} 会话明细`}>
                        <ul>
                          {client.sessions.map((session) => (
                            <li key={session.session_id}>
                              <code>{session.session_id}</code>
                              <span>初始化 {formatTime(session.initialized_at)}</span>
                              <span>最近活跃 {formatTime(session.last_seen_at)}</span>
                              <span>端点 <code>{session.endpoint || '—'}</code></span>
                              <span>工具调用 {session.tool_calls}</span>
                              <span>写动作 {session.write_actions}</span>
                              <span>最近工具 {session.last_tool || '—'}</span>
                            </li>
                          ))}
                        </ul>
                      </div>
                    </td>
                  </tr>
                )}
              </Fragment>
            );
          })}
        </tbody>
      </table>
    </div>
  );

  const renderHiddenSummary = (group: string, cardsInGroup: AgentCard[], clientsInGroup: AgentClient[]) => {
    const parts: string[] = [];
    for (const client of clientsInGroup) {
      parts.push(`${client.name} · 1 个客户端 · ${client.connections} 次连接`);
    }
    for (const card of cardsInGroup) {
      parts.push(`${card.name} · ${card.trace_total} 条事件`);
    }
    const fallback = group === 'test' ? '测试残留' : (HIDDEN_GROUP_LABELS[group] ?? group);
    return parts.join('；') || fallback;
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
            <div className="agents-overview">
              <div className="agents-overview-card" aria-label="账本留痕">
                <span className="agents-overview-label">账本留痕</span>
                <b>{data.summary.events.agent_total} 条事件</b>
                <p className="agents-muted">
                  具名 {data.summary.events.named} · 匿名 {data.summary.events.anonymous} ·
                  {' '}未归属占比 {data.summary.events.anonymous_ratio_display}（{data.summary.events.anonymous} ÷ {data.summary.events.agent_total}，仅事件维度）·
                  {' '}最近落账 {formatMaybe(data.summary.events.recent_at, data.summary.events.recent_at_display)}
                </p>
              </div>
              <div className="agents-overview-card" aria-label="MCP 连接（当前领域通道）">
                <span className="agents-overview-label">MCP 连接（当前领域通道）</span>
                <b>{data.summary.connections.clients} 个客户端</b>
                <p className="agents-muted">
                  已投产 {data.summary.connections.production_clients} ·
                  {' '}仅连接 {data.summary.connections.idle_clients} 个（{data.summary.connections.total} 次连接）·
                  {' '}工具调用 {data.summary.connections.tool_calls} ·
                  {' '}写动作 {data.summary.connections.write_actions} ·
                  {' '}最近连接 {formatMaybe(data.summary.connections.recent_at, data.summary.connections.recent_at_display)}
                </p>
              </div>
            </div>
            <p className="agents-scope-line">
              只统计当前领域通道；
              {data.summary.other_channels.connections > 0
                ? `另有 ${data.summary.other_channels.connections} 次连接来自其它通道，不计入本页统计`
                : '没有来自其它通道的连接'}
              {data.summary.other_channels.by_domain.length > 0 && (
                <button
                  type="button"
                  className="btn link"
                  aria-expanded={otherChannelsOpen}
                  onClick={() => setOtherChannelsOpen((value) => !value)}
                >
                  {otherChannelsOpen ? '收起' : '查看'}
                </button>
              )}
            </p>
            {otherChannelsOpen && data.summary.other_channels.by_domain.length > 0 && (
              <ul className="agents-other-channels" aria-label="其它通道">
                {data.summary.other_channels.by_domain.map((row) => (
                  <li key={row.domain}>
                    <b>{OTHER_CHANNEL_LABELS[row.domain] ?? row.domain}</b>
                    <span>{row.connections} 次连接</span>
                    <span>工具调用 {row.tool_calls}</span>
                    <span>写动作 {row.write_actions}</span>
                  </li>
                ))}
              </ul>
            )}
          </section>
          )}

          {(mode === 'full' || mode === 'roster') && (
            <section className="agents-project-channel panel" aria-label="项目开发通道">
              <p className="agents-muted">
                项目开发通道的令牌与连接见领域包项目。
                <a className="btn link" href="#/domains/projects">前往领域包项目</a>
              </p>
            </section>
          )}

          {(mode === 'full' || mode === 'roster') && (
          <section className="agents-cards" aria-label="事件身份">
            <div className="agents-section-head">
              <h3>事件身份（{visibleCards.length}）</h3>
              <span className="agents-muted">从账本事件聚合；连接见下方 MCP 客户端</span>
              <HelpPopover label="事件身份说明">
                事件身份只来自账本事件：具名智能体 / 手工指令 / 匿名通道桶 / 空态引导；不把每次 MCP 连接当成一个身份。
              </HelpPopover>
            </div>
            {visibleCards.length === 0 && !emptyCard && (
              <p className="agents-muted">暂无账本事件身份（连接见下方 MCP 客户端）。</p>
            )}
            <div className="agents-card-grid">
              {visibleCards.map((card) => renderCard(card))}
              {emptyCard && renderCard(emptyCard)}
            </div>
          </section>
          )}

          {(mode === 'full' || mode === 'roster') && (
          <section className="agents-clients" aria-label="MCP 客户端">
            <div className="agents-section-head">
              <h3>MCP 客户端（{visibleClients.length}）</h3>
              <span className="agents-muted">
                {data.summary.connections.total} 次连接 · 工具调用 {data.summary.connections.tool_calls} · 写动作 {data.summary.connections.write_actions}
              </span>
              <HelpPopover label="MCP 客户端说明">
                按客户端名归并（去空白、忽略大小写；空名归为一组「未署名客户端」）；测试残留整组归入未归属留痕。
              </HelpPopover>
            </div>
            <div className="agents-client-group">
              <div className="agents-client-group-head">
                <h4>已投产（{productionClients.length}）</h4>
              </div>
              {productionClients.length === 0 ? (
                <p className="agents-muted">暂无已投产客户端（写动作 &gt; 0）。</p>
              ) : renderClientTable(productionClients)}
            </div>
            <div className="agents-client-group">
              <div className="agents-client-group-head">
                <h4>
                  仅连接、无写动作（{idleClients.length} 个 · {idleClients.reduce((sum, client) => sum + client.connections, 0)} 次连接 · {idleClients.reduce((sum, client) => sum + client.tool_calls, 0)} 次工具调用）
                </h4>
                {idleClients.length > 0 && (
                  <button
                    type="button"
                    className="btn secondary"
                    aria-expanded={idleClientsOpen}
                    onClick={() => setIdleClientsOpen((value) => !value)}
                  >
                    {idleClientsOpen ? '收起' : `展开查看（${idleClients.length}）`}
                  </button>
                )}
              </div>
              {idleClientsOpen && idleClients.length > 0 && renderClientTable(idleClients)}
            </div>
          </section>
          )}

          {(mode === 'full' || mode === 'roster') && hiddenGroupEntries.length > 0 && (
            <section className="agents-hidden" aria-label="未归属留痕">
              <div className="agents-section-head">
                <h3>未归属留痕（{hiddenGroupEntries.length} 组）</h3>
                <span className="agents-muted">
                  人类 {data.summary.events.hidden_human} 条 · 其它 {data.summary.events.hidden_other} 条
                </span>
                <HelpPopover label="隐藏留痕说明">
                  人类 / 系统 / CLI 脚本 / 测试残留默认归并；展开与收起只是本页视图操作，账本只读、不改写。
                </HelpPopover>
              </div>
              <div className="agents-hidden-groups">
                {hiddenGroupEntries.map(([group, entry]) => {
                  const expanded = Boolean(expandedGroups[group]);
                  const itemCount = entry.cards.length + entry.clients.length;
                  return (
                    <div key={group} className={`panel agents-hidden-group${expanded ? ' expanded' : ''}`}>
                      <header className="agents-hidden-head">
                        <div>
                          <h4>{HIDDEN_GROUP_LABELS[group] ?? group}</h4>
                          <span className="agents-muted">{renderHiddenSummary(group, entry.cards, entry.clients)}</span>
                        </div>
                        <button
                          type="button"
                          className="btn secondary"
                          aria-expanded={expanded}
                          onClick={() => toggleGroup(group)}
                        >
                          {expanded ? '收起归并' : `展开查看（${itemCount}）`}
                        </button>
                      </header>
                      {expanded && (
                        <div className="agents-hidden-rows">
                          <ul>
                            {entry.clients.map((client) => (
                              <li key={client.id}>
                                <b>{client.name}</b>
                                <span> · 1 个客户端 · {client.connections} 次连接</span>
                                <span className="agents-muted">
                                  {' '}· 工具调用 {client.tool_calls} · 最近 {formatMaybe(client.last_seen_at)}
                                </span>
                              </li>
                            ))}
                            {entry.cards.map((card) => (
                              <li key={card.id}>
                                <b>{card.name}</b>
                                <span> · {card.trace_total} 条事件</span>
                                {card.hidden_reason && (
                                  <span className="agents-muted"> · {chineseTerms(card.hidden_reason)}</span>
                                )}
                              </li>
                            ))}
                          </ul>
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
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
                    {(() => {
                      const verifyClients = currentStep.clients ?? [];
                      const sessionsCount = currentStep.sessions_count ?? verifyClients.reduce(
                        (sum, client) => sum + client.connections, 0,
                      );
                      const connected = verifyClients.length > 0 || sessionsCount > 0;
                      return (
                        <>
                          <div className="wizard-verify">
                            <span
                              className={`wizard-light${connected ? ' on' : ''}`}
                              role="img"
                              aria-label={connected ? '连接登记亮灯' : '尚未登记客户端'}
                            />
                            <div>
                              <b>
                                {connected
                                  ? `已登记 ${verifyClients.length} 个客户端 · ${sessionsCount} 次连接：连接成功`
                                  : '尚未登记客户端：启用 MCP 后客户端发 initialize 即登记亮灯'}
                              </b>
                              <p className="agents-muted">
                                会话登记只记协议初始化与工具调用计数，不落任务台账。
                              </p>
                            </div>
                          </div>
                          {verifyClients.length > 0 && (
                            <ul className="wizard-sessions">
                              {verifyClients.map((client) => (
                                <li key={client.id} className="wizard-session">
                                  <span className="wizard-session-name">{client.name}</span>
                                  <span className="agents-muted">
                                    {client.connections} 次连接 · 工具调用 {client.tool_calls} ·
                                    写动作 {client.write_actions} · 最近 {formatMaybe(client.last_seen_at)}
                                  </span>
                                </li>
                              ))}
                            </ul>
                          )}
                        </>
                      );
                    })()}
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
