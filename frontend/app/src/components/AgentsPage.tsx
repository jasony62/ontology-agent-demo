import { useCallback, useEffect, useMemo, useState } from 'react';
import { api } from '../api/client';
import type { AgentCard, AgentsResponse, CapabilityCard } from '../api/client';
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
  human: '人类操作留痕（human）',
  system: '系统自动事件（system）',
  cli: 'CLI 脚本留痕（cli）',
  test: '测试残留（verify-* / test*）',
  other: '非智能体留痕',
  non_delegable: '不可委托（裁定放行岗 AU）',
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

  const visibleRoles = useMemo(() => {
    const roles = data?.roles ?? [];
    if (!roleFilter) return roles;
    const q = roleFilter.trim().toLowerCase();
    return roles.filter((role) => role.code.toLowerCase() === q || role.name.toLowerCase() === q || role.code.toLowerCase().includes(q));
  }, [data, roleFilter]);

  const renderMetrics = (card: AgentCard) => (
    <dl className="agents-metrics" aria-label={`${card.name} 指标`}>
      {card.metrics.map((metric) => (
        <div
          key={metric.key}
          className={`agents-metric${metric.available ? '' : ' unavailable'}`}
          title={metric.source ? `来源：${metric.source}` : undefined}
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
          <p className="agents-anonymous-ratio">
            未归属占比 <b>{card.anonymous_ratio_display || '—'}</b>
            {typeof card.anonymous_events === 'number' && (
              <span className="agents-muted">（匿名事件 {card.anonymous_events} 条）</span>
            )}
          </p>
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
              <span key={source} className="agents-source-chip">{source}</span>
            ))}
            {card.hidden_reason && <span className="agents-muted">{card.hidden_reason}</span>}
          </div>
          {card.capability_cards.length > 0 && (
            <div className="agents-card-cards">
              {card.capability_cards.map((cardId) => (
                <button
                  key={cardId}
                  type="button"
                  className="btn link"
                  onClick={() => setActiveCardId(cardId)}
                >
                  能力卡 {cardId}
                </button>
              ))}
            </div>
          )}
        </footer>
      </article>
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
          <HelpPopover label="名册说明">
            只读投影、可重算：从账本事件、抽取 provenance 与 MCP 会话登记聚合。
            名册不是权限系统、不做配额，也不托管智能体进程。
          </HelpPopover>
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
            <HelpPopover label="名册说明">
              只读投影、可重算：从账本事件、抽取 provenance 与 MCP 会话登记聚合。
              名册不是权限系统、不做配额，也不托管智能体进程。
            </HelpPopover>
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
          {(mode === 'full' || mode === 'roster') && (() => {
            const visibleTotal = data.summary.trace_total_visible
              ?? visibleCards.reduce((sum, card) => sum + (card.kind === 'empty' ? 0 : Number(card.trace_total || 0)), 0);
            const hiddenTotal = data.summary.trace_total_hidden
              ?? hiddenCards.reduce((sum, card) => sum + (card.kind === 'empty' ? 0 : Number(card.trace_total || 0)), 0);
            const grandTotal = data.summary.trace_total ?? visibleTotal + hiddenTotal;
            return (
          <section className="agents-summary panel" aria-label="名册摘要">
            <div className="agents-summary-main">
              <div className="agents-summary-metric">
                <span>最近记录</span>
                <b>{formatMaybe(data.metrics.recent_at ?? data.summary.recent_at, data.metrics.recent_at_display)}</b>
              </div>
              <div className="agents-summary-metric">
                <span>留痕总数</span>
                <b>{data.metrics.trace_total_display ?? data.summary.trace_total_display}</b>
              </div>
              <div className="agents-summary-metric">
                <span>未归属占比</span>
                <b>{data.summary.anonymous_ratio_display}</b>
              </div>
              <div className="agents-summary-metric">
                <span>已登记会话</span>
                <b>{data.summary.sessions}</b>
              </div>
            </div>
            <p className="agents-summary-total">
              合计 <b>{grandTotal}</b> = 可见卡 <b>{visibleTotal}</b> + 默认隐藏卡 {hiddenCards.length} 张共 <b>{hiddenTotal}</b>
              {data.empty ? '。当前尚无智能体留痕。' : '。默认隐藏卡可在下方「默认隐藏的留痕」展开查看。'}
            </p>
            <div className="agents-human panel">
              <h4>人类留痕</h4>
              <p className="agents-human-metrics">
                最近记录 <b>{formatMaybe(data.human.recent_at, data.human.recent_at_display)}</b>
                {' · '}留痕总数 <b>{data.human.trace_total_display}</b>
              </p>
              <p className="agents-muted">{data.human.note}</p>
            </div>
          </section>
            );
          })()}

          {(mode === 'full' || mode === 'roster') && (
          <section className="agents-cards" aria-label="身份卡">
            <div className="agents-section-head">
              <h3>身份卡</h3>
              <span className="agents-muted">共 {visibleCards.length} 张</span>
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
            <section className="agents-hidden" aria-label="默认隐藏的留痕">
              <div className="agents-section-head">
                <h3>默认隐藏的留痕</h3>
                <span className="agents-muted">{hiddenCards.length} 张 · 默认归并</span>
                <HelpPopover label="隐藏留痕说明">
                  human / system / CLI 脚本 / 测试残留默认归并；展开与收起只是本页视图操作，账本只读、不改写。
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
              <span className="agents-muted">共 {visibleRoles.length} 席</span>
              <HelpPopover label="岗位说明">
                教学层：岗位只是 actor 命名约定，不设绑定、不做权限校验；actor 对齐岗位代号时身份卡显示岗位徽标。
              </HelpPopover>
            </div>
            {roleFilter && (
              <p className="agents-role-filter-note">
                当前筛选：<code>{roleFilter}</code> · 命中 {visibleRoles.length} 个岗位
                <button type="button" className="btn link" onClick={() => onNavigateRole?.('')}>显示全部岗位</button>
              </p>
            )}
            <div className="agents-role-grid">
              {visibleRoles.map((role) => (
                <div
                  key={role.code}
                  className={`agents-role-item${role.has_agent_card ? '' : ' non-delegable'}`}
                  data-role-code={role.code}
                >
                  <div className="agents-role-head">
                    <h4>{role.name}</h4>
                    <code>{role.code}</code>
                    {!role.has_agent_card && (
                      <span className="agents-role-note">无智能体卡 · 不可委托</span>
                    )}
                  </div>
                  <p className="agents-role-responsibility">{role.responsibility}</p>
                  {(() => {
                    const members = (data.cards ?? []).filter(
                      (card) => card.kind !== 'empty' && card.role?.code === role.code,
                    );
                    const latest = members
                      .filter((card) => card.recent_at)
                      .sort((a, b) => String(b.recent_at).localeCompare(String(a.recent_at)))[0];
                    return (
                      <div className="agents-role-activity">
                        <p className="agents-role-registered">
                          当前登记：{members.length > 0
                            ? members.map((card) => card.name || card.id).join('、')
                            : '暂无登记'}
                        </p>
                        <p className="agents-role-recent">
                          最近操作：{latest
                            ? `${latest.name || latest.id} · ${formatTime(latest.recent_at)}`
                            : '暂无记录'}
                        </p>
                      </div>
                    );
                  })()}
                  {role.capability_cards.length > 0 && (
                    <div className="agents-role-cards">
                      {role.capability_cards.map((cardId) => {
                        const link = CAPABILITY_PAGE_LINKS[cardId];
                        return (
                          <span key={cardId} className="agents-role-card-link">
                            {link ? (
                              <>
                                <a className="btn link" href={link.href} title={`目标页：${link.target}`}>
                                  {link.label}
                                </a>
                                <span className="agents-role-target">目标页：{link.target}</span>
                                <button
                                  type="button"
                                  className="btn link"
                                  title={`查看能力卡 ${cardId}`}
                                  onClick={() => setActiveCardId(cardId)}
                                >
                                  能力卡
                                </button>
                              </>
                            ) : (
                              <button
                                type="button"
                                className="btn link"
                                onClick={() => setActiveCardId(cardId)}
                              >
                                {cardId}
                              </button>
                            )}
                          </span>
                        );
                      })}
                    </div>
                  )}
                </div>
              ))}
            </div>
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
