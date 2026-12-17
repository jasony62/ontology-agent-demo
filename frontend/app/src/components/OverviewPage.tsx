import { useCallback, useEffect, useState } from 'react';
import { api } from '../api/client';
import type {
  CapabilityCard,
  HomeActivityItem,
  HomeActivityResponse,
  HomeBadge,
  HomeStatusResponse,
  McpSyncStatus,
} from '../api/client';
import CapabilityCardDrawer from './CapabilityCardDrawer';
import PageHeader from './PageHeader';
import AsyncSection from './AsyncSection';
import ValueOrUnknown from './ValueOrUnknown';
import { navigate, resolveDomainDisplayName, routeHash, type Breadcrumb } from '../lib/routes';
import { displayDomain, formatTime } from '../lib/format';

/**
 * 概览（#637，由 #632 首页改写；#646 / #647 二轮验收重排；#650 P1-5 / P2 再排）：
 * 待办条 → 关键状态 3 张卡 → 最近活动（默认 5 条关键事件 + 合并后的浏览）→ 可折叠能力地图。
 *
 * 信息架构只调容器与呈现：原有状态聚合、能力卡抽屉四段、空态导入弹窗全部保留。
 * 最近活动按时间倒序，不按 actor 过滤；没有时间戳的条目由后端过滤。
 * #650 P1-5：纯浏览（workbench_viewed）默认合并为「查看了工作台 × N · 最近 HH:mm」并补 actor；
 * 「全部动态」就地展开保留接口返回的全部条目（不新建路由/抽屉）。
 */
interface Props {
  /** 「导入 OWL」起步项复用页头导入弹层。 */
  onImport?: () => void;
  /** App 受控：能力卡抽屉对应 `#/overview/capability/:id`。 */
  activeCardId?: string | null;
  onOpenCard?: (id: string) => void;
  onCloseCard?: () => void;
  domainName?: string;
  summaryLine?: string;
  breadcrumbs?: Breadcrumb[];
}

const CATEGORY_ROUTES: Record<string, string> = {
  modeling: '#/ontology/advice',
  materials: '#/materials',
  extraction: '#/materials/extracts?status=raw',
  cq: '#/cq',
  quality: '#/ontology/quality',
  service: '#/access/mcp',
};

const SOURCE_LABELS: Record<string, string> = {
  training: '训练',
  advice: '改进建议',
  advice_request: '建议请求',
  extraction: '原料抽取',
  audit: '本体保存',
  mcp: 'MCP 同步',
};

/** 事件类型 → 概览来源标签（#650 P1-5：状态变更 / 决策事件按业务语义归类）。 */
const EVENT_LABELS: Record<string, string> = {
  regression_run: '运行评估',
  material_added: '上传资料',
  feedback_received: '裁定 CQ',
  decision_asked: '裁定 CQ',
  action_requested: '裁定 CQ',
  round_opened: '裁定 CQ',
  round_closed: '裁定 CQ',
  mcp_sync: 'MCP 同步',
  mcp_reloaded: 'MCP 同步',
};

function isBrowseActivity(item: HomeActivityItem): boolean {
  return item.kind === 'workbench_viewed'
    || /^查看了工作台/.test(String(item.summary || ''));
}

function activityLabel(item: HomeActivityItem): string {
  if (item.source === 'advice' || item.source === 'advice_request') return '提交建议';
  if (item.source === 'mcp' || item.source === 'mcp_sync') return 'MCP 同步';
  if (item.kind && EVENT_LABELS[item.kind]) return EVENT_LABELS[item.kind];
  if (isBrowseActivity(item)) return '查看工作台';
  return SOURCE_LABELS[item.source] || item.action || item.source;
}

function clockText(ts: string): string {
  return formatTime(ts).match(/\d{2}:\d{2}/)?.[0] ?? formatTime(ts);
}

type StatusTone = 'ok' | 'pending';

interface CapabilityState {
  tone: StatusTone;
  label: '正常' | '异常';
  /** 主指标（值 + 单位），只放可计量的规模；没有就显示 — */
  primary: string | null;
  /** 待办 / 说明文案，与主指标分列，不再混写 */
  todo: string | null;
}

/** 能力地图四维拆列（#650 P2-2）：状态只放正常/异常，主指标与待办各占一列。 */
function capabilityState(
  card: CapabilityCard,
  status: HomeStatusResponse | null,
  mcp: McpSyncStatus | null,
): CapabilityState {
  const category = card.category;
  const counts = status?.counts ?? {};
  const refs = status?.references ?? {};
  const ok = (primary: string | null, todo: string | null): CapabilityState =>
    ({ tone: 'ok', label: '正常', primary, todo });
  const bad = (primary: string | null, todo: string | null): CapabilityState =>
    ({ tone: 'pending', label: '异常', primary, todo });
  if (category === 'materials') {
    const total = refs.materials_total;
    const failed = counts.materials_failed ?? 0;
    const primary = typeof total === 'number' ? `${total} 份` : null;
    return failed > 0 ? bad(primary, `转换失败 ${failed} 份`) : ok(primary, '转换失败 0 份');
  }
  if (category === 'extraction') {
    const total = refs.extracts_total;
    const pending = counts.extracts_pending;
    const primary = typeof total === 'number' ? `${total} 条` : null;
    if (typeof pending !== 'number') return bad(primary, '未取得待审数');
    return pending > 0 ? bad(primary, `待审 ${pending} 条`) : ok(primary, '无待审');
  }
  if (category === 'cq') {
    const total = refs.cq_total;
    const pending = counts.cq_pending;
    const primary = typeof total === 'number' ? `${total} 题` : null;
    if (typeof pending !== 'number') return bad(primary, '未取得待裁定数');
    return pending > 0 ? bad(primary, `待裁定 ${pending} 条`) : ok(primary, '无待裁定');
  }
  if (category === 'quality') {
    return bad(null, '闸门已接入，暂无历史结果');
  }
  if (category === 'service') {
    if (!mcp || typeof mcp.tools !== 'number') {
      return bad(null, '未检测到 MCP 服务');
    }
    const primary = `${mcp.tools} 个工具`;
    if (mcp.running === false) return bad(primary, 'MCP 未运行');
    if (mcp.synced === false) return bad(primary, 'MCP 未同步');
    return ok(primary, '已同步');
  }
  if (category === 'modeling') {
    const total = refs.advice_total;
    const pending = counts.advice_pending;
    const primary = typeof total === 'number' ? `${total} 条` : null;
    if (typeof pending !== 'number') return bad(primary, '未取得待决数');
    return pending > 0 ? bad(primary, `待决 ${pending} 条`) : ok(primary, '无待决');
  }
  return bad(null, null);
}

type ActivityEntry =
  | { kind: 'event'; ts: string; item: HomeActivityItem }
  | {
    kind: 'browse';
    ts: string;
    count: number;
    latest: HomeActivityItem;
    actors: string[];
  };

function activityEntries(items: HomeActivityItem[]): ActivityEntry[] {
  const browse = items.filter(isBrowseActivity);
  const events = items.filter((item) => !isBrowseActivity(item));
  const entries: ActivityEntry[] = events.slice(0, 5).map((item) => ({
    kind: 'event',
    ts: item.ts,
    item,
  }));
  if (browse.length > 0) {
    const actors = Array.from(new Set(browse.map((item) => item.actor).filter(Boolean)));
    entries.push({
      kind: 'browse',
      ts: browse[0].ts,
      count: browse.length,
      latest: browse[0],
      actors,
    });
  }
  return entries.sort((a, b) => {
    const ta = Date.parse(a.ts);
    const tb = Date.parse(b.ts);
    if (!Number.isNaN(ta) && !Number.isNaN(tb) && ta !== tb) return tb - ta;
    return String(b.ts).localeCompare(String(a.ts));
  });
}

function toolNameOf(card: CapabilityCard): string {
  return card.minimal_sequence?.[0] || card.id;
}

async function copyText(text: string): Promise<boolean> {
  try {
    if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    // 回落到下面的兼容路径
  }
  try {
    if (typeof document !== 'undefined') {
      const input = document.createElement('textarea');
      input.value = text;
      input.style.position = 'fixed';
      input.style.opacity = '0';
      document.body.appendChild(input);
      input.select();
      const ok = document.execCommand?.('copy') ?? false;
      input.remove();
      return ok;
    }
  } catch {
    // 忽略，返回 false 由按钮文案提示
  }
  return false;
}

export default function OverviewPage({
  onImport,
  activeCardId,
  onOpenCard,
  onCloseCard,
  domainName,
  summaryLine,
  breadcrumbs,
}: Props) {
  const [status, setStatus] = useState<HomeStatusResponse | null>(null);
  const [cards, setCards] = useState<CapabilityCard[]>([]);
  const [activity, setActivity] = useState<HomeActivityResponse | null>(null);
  const [activityError, setActivityError] = useState<string | null>(null);
  const [activityLoading, setActivityLoading] = useState(true);
  const [mcp, setMcp] = useState<McpSyncStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [localCardId, setLocalCardId] = useState<string | null>(null);
  const [mapExpanded, setMapExpanded] = useState(false);
  const [activityExpanded, setActivityExpanded] = useState(false);
  const [copiedId, setCopiedId] = useState<string | null>(null);

  const controlled = activeCardId !== undefined;
  const currentCardId = controlled ? activeCardId : localCardId;

  const loadActivity = useCallback(async () => {
    setActivityLoading(true);
    setActivityError(null);
    try {
      // #650 P1-5：「全部动态」就地展开保留全部条目，取接口允许的最大条数。
      setActivity(await api.homeActivity(50));
    } catch (err) {
      setActivity(null);
      setActivityError(`无法读取最近活动：${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setActivityLoading(false);
    }
  }, []);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [home, cardDoc] = await Promise.all([api.homeStatus(), api.capabilityCards()]);
      setStatus(home);
      setCards(cardDoc.cards ?? []);
    } catch (err) {
      setStatus(null);
      setCards([]);
      setError(`无法读取首页状态：${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setLoading(false);
    }
    // 最近活动与 MCP 状态是补充信息：失败不遮住主内容，独立给出可重试错误。
    const [actResult, mcpResult] = await Promise.allSettled([
      loadActivity(),
      api.mcpSyncStatus(),
    ]);
    if (mcpResult.status === 'fulfilled') setMcp(mcpResult.value);
    else setMcp(null);
    void actResult;
  }, [loadActivity]);

  useEffect(() => {
    void load();
  }, [load]);

  const activeCard = currentCardId
    ? cards.find((item) => item.id === currentCardId) ?? null
    : null;

  const openCard = (id: string) => {
    if (onOpenCard) {
      onOpenCard(id);
    } else {
      setLocalCardId(id);
      navigate(routeHash(`/overview/capability/${encodeURIComponent(id)}`));
    }
  };

  const closeCard = () => {
    if (onCloseCard) {
      onCloseCard();
    } else {
      setLocalCardId(null);
      if (window.location.hash.startsWith('#/overview/capability/')) {
        navigate('#/overview', { replace: true });
      }
    }
  };

  const badges: HomeBadge[] = status?.badges ?? [];
  const todoCount = badges.filter((badge) => typeof badge.count === 'number' && badge.count > 0).length;
  const displayName = domainName || resolveDomainDisplayName(null, status ? {
    display_name: status.display_name || status.domain,
  } : null);
  const domainWithId = displayDomain(status?.domain, displayName);
  const visibleCards = mapExpanded ? cards : cards.slice(0, 3);

  const onCopyTool = async (card: CapabilityCard) => {
    const ok = await copyText(toolNameOf(card));
    if (ok) {
      setCopiedId(card.id);
      window.setTimeout(() => setCopiedId((current) => (current === card.id ? null : current)), 1600);
    }
  };

  return (
    <section className="home-page overview-page" aria-label="概览">
      <PageHeader
        title="概览"
        breadcrumbs={breadcrumbs}
        domainName={displayName}
        subtitle={summaryLine || `当前领域 ${domainWithId}${status?.generated_at ? ` · 数据截至 ${formatTime(status.generated_at)}` : ''}`}
        actions={(
          <button
            type="button"
            className="btn secondary"
            onClick={() => void load()}
            disabled={loading}
          >
            {loading ? '刷新中…' : '刷新'}
          </button>
        )}
      />

      {error && (
        <div className="home-error" role="alert">
          <span>{error}</span>
          <button type="button" className="btn link" onClick={() => void load()}>
            重试
          </button>
        </div>
      )}

      {loading && !status && !error && (
        <p className="home-muted">正在读取工作台现状…</p>
      )}

      {status && (
        <section
          className="home-status"
          aria-label="待办"
          title={`只呈现现状、不排序不建议；点击计数直达对应筛选视图。${status.generated_at ? ` 数据截至 ${formatTime(status.generated_at)}` : ''}`}
        >
          <div className="home-section-head">
            <h3>
              待办 {todoCount} 项
              <span
                className="home-period-note"
                title="第 1 期：本期先展示这些待办信号，不代表其它质量问题不存在"
              >
                监控 {badges.length} 项
              </span>
            </h3>
            <span className="sr-only">
              只呈现现状、不排序不建议；点击计数直达对应筛选视图。
              {status.generated_at ? ` 数据截至 ${formatTime(status.generated_at)}` : ''}
            </span>
          </div>
          <div className="home-badges">
            {badges.map((badge) => {
              const hasCount = typeof badge.count === 'number' && badge.count > 0;
              return (
                <a
                  key={badge.key}
                  className={`home-badge${hasCount ? ' has-count' : ''}`}
                  href={badge.href}
                  title={`${badge.label}：${badge.count ?? '—'}（前往筛选视图）`}
                  data-badge-key={badge.key}
                >
                  <span className="home-badge-label">{badge.label}</span>
                  <span className="home-badge-count">
                    <ValueOrUnknown value={badge.count} />
                  </span>
                </a>
              );
            })}
          </div>
        </section>
      )}

      {status?.empty && (
        <section className="home-start" aria-label="起步说明">
          <div className="home-section-head">
            <h3>空系统起步</h3>
            <span className="home-muted">
              三条路径平级并列：上传资料、导入 OWL，或直接接入外部智能体；任一内容生成后本指引自动退场。
            </span>
          </div>
          <div className="home-start-grid">
            <a className="home-start-item panel" href="#/materials">
              <span className="home-start-step">路径一</span>
              <h4>上传第一份资料</h4>
              <p>把业务文档放进「资料」页，供外部智能体检索、抽取与引用。</p>
              <span className="home-start-link">前往资料页 →</span>
            </a>
            <button
              type="button"
              className="home-start-item panel"
              onClick={() => onImport?.()}
            >
              <span className="home-start-step">路径二</span>
              <h4>导入一份 OWL 本体</h4>
              <p>导入即成为「导入的本体」领域，本体结构与通用查询立即一等可用。</p>
              <span className="home-start-link">打开导入 →</span>
            </button>
            <a className="home-start-item panel" href="#/access/roster">
              <span className="home-start-step">路径三</span>
              <h4>接入外部智能体</h4>
              <p>在「接入」复制 MCP 双端点配置，按岗位命名 actor 并连接验证。</p>
              <span className="home-start-link">前往接入 →</span>
            </a>
          </div>
        </section>
      )}

      {status && (
        <section className="home-key-status" aria-label="关键状态">
          <div className="home-section-head">
            <h3>关键状态</h3>
            <span className="home-muted">三个核心对象的当前规模，点击进入对应页面。</span>
          </div>
          <div className="home-key-grid">
            <a className="home-key-card panel" href="#/materials">
              <span className="home-key-label">资料库</span>
              <b className="home-key-value">{status.references?.materials_total ?? '—'} 份</b>
              <span className="home-key-sub">
                转换失败 {status.counts?.materials_failed ?? 0} 份
              </span>
            </a>
            <a className="home-key-card panel" href="#/materials/extracts?status=raw">
              <span className="home-key-label">原料抽取</span>
              <b className="home-key-value">{status.references?.extracts_total ?? '—'} 条</b>
              <span className="home-key-sub">
                待审 {status.counts?.extracts_pending ?? '—'} 条
              </span>
            </a>
            <a className="home-key-card panel" href="#/cq/cases">
              <span className="home-key-label">CQ 与建议</span>
              {/* #657 P2-3：主指标给题量规模，待裁定退到副标注；仍保持 3 卡不拆卡。 */}
              <b className="home-key-value">{status.references?.cq_total ?? '—'} 题</b>
              <span className="home-key-sub">
                待裁定 {status.counts?.cq_pending ?? '—'} · 改进建议 {status.references?.advice_total ?? '—'} 条 · 待决 {status.counts?.advice_pending ?? '—'}
              </span>
            </a>
          </div>
        </section>
      )}

      <section className="home-activity" aria-label="最近活动">
        <div className="home-section-head">
          <h3>最近活动</h3>
          <span className="home-muted">
            默认只列 5 条状态变更 / 决策事件；纯浏览合并展示，全部条目可就地展开。
          </span>
        </div>
        <AsyncSection
          loading={activityLoading}
          error={activityError}
          onRetry={() => void loadActivity()}
          loadingText="正在读取最近活动…"
        >
          {activity && activity.items.length === 0 ? (
            <p className="home-muted">还没有活动记录。</p>
          ) : activity ? (
            <>
              <ol className="home-activity-list">
                {!activityExpanded && activityEntries(activity.items).map((entry) => {
                  if (entry.kind === 'browse') {
                    const { latest, count, actors } = entry;
                    return (
                      <li
                        key="browse-merged"
                        className="home-activity-item home-activity-browse panel"
                        data-activity-kind="merged-browse"
                      >
                        <time dateTime={latest.ts} title={`${latest.ts} · 操作者 ${actors.join(' / ') || latest.actor || '—'}`}>
                          {formatTime(latest.ts)}
                        </time>
                        <span className="home-activity-source">查看工作台</span>
                        <span className="home-activity-summary">
                          查看了工作台 × {count} · 最近 {clockText(latest.ts)}
                          {` · 操作者 ${actors.join(' / ') || latest.actor || '—'}`}
                        </span>
                        <a href={latest.href} className="home-activity-link">{latest.action || '查看'} →</a>
                      </li>
                    );
                  }
                  const item = entry.item;
                  return (
                    <li
                      key={`${item.source}-${item.event_id || item.summary}`}
                      className="home-activity-item panel"
                      data-activity-kind="event"
                    >
                      <time dateTime={item.ts} title={`${item.ts} · 操作者 ${item.actor || '—'}`}>
                        {formatTime(item.ts)}
                      </time>
                      <span className="home-activity-source">{activityLabel(item)}</span>
                      <span className="home-activity-summary">{item.summary}</span>
                      <a href={item.href} className="home-activity-link">{item.action || '查看'} →</a>
                    </li>
                  );
                })}
                {activityExpanded && activity.items.map((item: HomeActivityItem, index) => (
                  <li
                    key={`${item.source}-${item.event_id || index}`}
                    className="home-activity-item panel"
                    data-activity-kind={isBrowseActivity(item) ? 'browse' : 'event'}
                  >
                    <time dateTime={item.ts} title={`${item.ts} · 操作者 ${item.actor || '—'}`}>
                      {formatTime(item.ts)}
                    </time>
                    <span className="home-activity-source">{activityLabel(item)}</span>
                    <span className="home-activity-summary">{item.summary}</span>
                    <a href={item.href} className="home-activity-link">{item.action || '查看'} →</a>
                  </li>
                ))}
              </ol>
              {(activity.items.length > activityEntries(activity.items).length || activityExpanded) && (
                <div className="home-activity-more">
                  <button
                    type="button"
                    className="btn link"
                    aria-expanded={activityExpanded}
                    onClick={() => setActivityExpanded((value) => !value)}
                  >
                    {activityExpanded ? '收起动态' : `全部动态（${activity.items.length} 条）`}
                  </button>
                </div>
              )}
            </>
          ) : null}
        </AsyncSection>
      </section>

      <section className="home-map" aria-label="能力地图">
        <div className="home-section-head">
          <h3>能力地图（{cards.length} 条）</h3>
          <span className="home-muted">点击任一能力线进入对应入口；点「详情」打开能力卡（定义 / 验收口径 / 示例指令 / 最小调用序列）。</span>
        </div>
        {cards.length === 0 && !loading && !error && (
          <p className="home-muted">能力卡文档暂不可用。</p>
        )}
        {cards.length > 0 && (
          <div className="home-map-table-wrap panel">
            <table className="home-map-table">
              <colgroup>
                <col style={{ width: 170 }} />
                <col style={{ width: 180 }} />
                <col style={{ width: 200 }} />
                <col style={{ width: 150 }} />
                <col style={{ width: 64 }} />
                <col style={{ width: 96 }} />
                <col style={{ width: 160 }} />
                <col style={{ width: 64 }} />
              </colgroup>
              <thead>
                <tr>
                  <th scope="col">能力线</th>
                  <th scope="col">人干什么</th>
                  <th scope="col">智能体干什么</th>
                  <th scope="col">入口</th>
                  <th scope="col">状态</th>
                  <th scope="col">主指标</th>
                  <th scope="col">待办</th>
                  <th scope="col" aria-label="详情" />
                </tr>
              </thead>
              <tbody>
                {visibleCards.map((card) => {
                  const href = CATEGORY_ROUTES[card.category] || '#/overview';
                  const state = capabilityState(card, status, mcp);
                  return (
                    <tr
                      key={card.id}
                      className="home-map-row"
                      data-card-id={card.id}
                      data-category={card.category}
                      onClick={() => navigate(href)}
                    >
                      <th scope="row">
                        <a href={href} onClick={(event) => event.stopPropagation()}>{card.name}</a>
                        <span className="home-map-title">{card.title}</span>
                      </th>
                      <td className="home-map-clamp">{card.responsibility.human}</td>
                      <td className="home-map-clamp">{card.responsibility.agent}</td>
                      <td>
                        <span className="home-map-links">
                          <a
                            href={href}
                            className="home-map-link"
                            onClick={(event) => event.stopPropagation()}
                          >
                            打开页面
                          </a>
                          <button
                            type="button"
                            className="home-map-link home-map-copy"
                            title={`复制工具名：${toolNameOf(card)}`}
                            onClick={(event) => {
                              event.stopPropagation();
                              void onCopyTool(card);
                            }}
                          >
                            {copiedId === card.id ? '已复制' : '复制工具名'}
                          </button>
                        </span>
                      </td>
                      <td className="home-map-state-cell">
                        <span className={`home-status-chip is-${state.tone}`}>{state.label}</span>
                      </td>
                      <td className="home-map-primary home-map-quantity">
                        {state.primary !== null ? state.primary : <ValueOrUnknown value={null} />}
                      </td>
                      <td className="home-map-todo">{state.todo ?? '—'}</td>
                      <td>
                        <button
                          type="button"
                          className="btn secondary home-card-open"
                          onClick={(event) => {
                            event.stopPropagation();
                            openCard(card.id);
                          }}
                        >
                          详情
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
            {cards.length > 3 && (
              <div className="home-map-more">
                <button
                  type="button"
                  className="btn link"
                  aria-expanded={mapExpanded}
                  onClick={() => setMapExpanded((value) => !value)}
                >
                  {mapExpanded ? '收起' : `展开全部（${cards.length} 条）`}
                </button>
              </div>
            )}
          </div>
        )}
      </section>

      {currentCardId && (
        <CapabilityCardDrawer
          cardId={currentCardId}
          initialCard={activeCard}
          onClose={closeCard}
        />
      )}
    </section>
  );
}
