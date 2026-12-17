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
 * 概览（#637，由 #632 首页改写；#646 / #647 二轮验收重排）：
 * 待办条 → 最近活动（至少 5 条）→ 关键状态 3 张卡 → 可折叠能力地图。
 *
 * 信息架构只调容器与呈现：原有状态聚合、能力卡抽屉四段、空态导入弹窗全部保留。
 * 最近活动按时间倒序，不按 actor 过滤；没有时间戳的条目由后端过滤。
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
};

type StatusTone = 'ok' | 'pending' | 'unverified';

interface CapabilityState {
  tone: StatusTone;
  label: string;
  quantity: string | null;
}

/** 状态与数量拆成两列（#646 P0-3）：状态只放三档语义 chip，数量右对齐单列。 */
function capabilityState(
  card: CapabilityCard,
  status: HomeStatusResponse | null,
  mcp: McpSyncStatus | null,
): CapabilityState {
  const category = card.category;
  const counts = status?.counts ?? {};
  const refs = status?.references ?? {};
  if (category === 'materials') {
    const total = refs.materials_total;
    const failed = counts.materials_failed ?? 0;
    return {
      tone: failed > 0 ? 'pending' : 'ok',
      label: failed > 0 ? '待处理' : '正常',
      quantity: typeof total === 'number' ? `${total} 份` : null,
    };
  }
  if (category === 'extraction') {
    const pending = counts.extracts_pending;
    return {
      tone: typeof pending === 'number' ? (pending > 0 ? 'pending' : 'ok') : 'unverified',
      label: typeof pending === 'number' ? (pending > 0 ? '待处理' : '正常') : '未验证',
      quantity: typeof pending === 'number' ? `${pending} 待审` : null,
    };
  }
  if (category === 'cq') {
    const pending = counts.cq_pending;
    return {
      tone: typeof pending === 'number' ? (pending > 0 ? 'pending' : 'ok') : 'unverified',
      label: typeof pending === 'number' ? (pending > 0 ? '待处理' : '正常') : '未验证',
      quantity: typeof pending === 'number' ? `${pending} 待裁定` : null,
    };
  }
  if (category === 'quality') {
    return { tone: 'unverified', label: '未验证', quantity: '闸门已接入，暂无历史结果' };
  }
  if (category === 'service') {
    if (!mcp || typeof mcp.tools !== 'number') {
      return { tone: 'unverified', label: '未验证', quantity: null };
    }
    const bad = mcp.running === false || mcp.synced === false;
    return {
      tone: bad ? 'pending' : 'ok',
      label: bad ? '待处理' : '正常',
      quantity: `${mcp.tools} 个工具`,
    };
  }
  if (category === 'modeling') {
    const pending = counts.advice_pending;
    return {
      tone: typeof pending === 'number' ? (pending > 0 ? 'pending' : 'ok') : 'unverified',
      label: typeof pending === 'number' ? (pending > 0 ? '待处理' : '正常') : '未验证',
      quantity: typeof pending === 'number' ? `${pending} 待决` : null,
    };
  }
  return { tone: 'unverified', label: '未验证', quantity: null };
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
  const [copiedId, setCopiedId] = useState<string | null>(null);

  const controlled = activeCardId !== undefined;
  const currentCardId = controlled ? activeCardId : localCardId;

  const loadActivity = useCallback(async () => {
    setActivityLoading(true);
    setActivityError(null);
    try {
      setActivity(await api.homeActivity(10));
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

      <section className="home-activity" aria-label="最近活动">
        <div className="home-section-head">
          <h3>最近活动</h3>
          <span className="home-muted">按时间倒序；没有时间戳的事件不展示。</span>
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
            <ol className="home-activity-list">
              {activity.items.slice(0, 10).map((item: HomeActivityItem, index) => (
                <li key={`${item.source}-${item.event_id || index}`} className="home-activity-item panel">
                  <time dateTime={item.ts} title={item.ts}>{formatTime(item.ts)}</time>
                  <span className="home-activity-source">{SOURCE_LABELS[item.source] || item.action || item.source}</span>
                  <span className="home-activity-summary">{item.summary}</span>
                  <a href={item.href} className="home-activity-link">{item.action || '查看'} →</a>
                </li>
              ))}
            </ol>
          ) : null}
        </AsyncSection>
      </section>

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
              <span className="home-key-label">CQ 题集</span>
              <b className="home-key-value">
                待裁定 {status.counts?.cq_pending ?? '—'}
              </b>
              <span className="home-key-sub">
                改进建议 {status.references?.advice_total ?? '—'} 条 · 待决 {status.counts?.advice_pending ?? '—'}
              </span>
            </a>
          </div>
        </section>
      )}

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
                <col style={{ width: 190 }} />
                <col style={{ width: 220 }} />
                <col style={{ width: 170 }} />
                <col style={{ width: 86 }} />
                <col style={{ width: 170 }} />
                <col style={{ width: 72 }} />
              </colgroup>
              <thead>
                <tr>
                  <th scope="col">能力线</th>
                  <th scope="col">人干什么</th>
                  <th scope="col">智能体干什么</th>
                  <th scope="col">入口</th>
                  <th scope="col">状态</th>
                  <th scope="col">数量</th>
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
                      <td className="home-map-quantity">
                        {state.quantity !== null ? state.quantity : <ValueOrUnknown value={null} />}
                      </td>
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
