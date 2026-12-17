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
 * 概览（#637，由 #632 首页改写）：五项待办 + 六行能力地图表 + 最近活动 + 空态三路径。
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


function capabilityStatus(
  card: CapabilityCard,
  status: HomeStatusResponse | null,
  mcp: McpSyncStatus | null,
): string | null {
  const category = card.category;
  const counts = status?.counts ?? {};
  const refs = status?.references ?? {};
  if (category === 'materials') {
    const total = refs.materials_total;
    return typeof total === 'number' ? `${total} 份` : null;
  }
  if (category === 'extraction') {
    const pending = counts.extracts_pending;
    return typeof pending === 'number' ? `${pending} 待审` : null;
  }
  if (category === 'cq') {
    const pending = counts.cq_pending;
    return typeof pending === 'number' ? `${pending} 待裁定` : null;
  }
  if (category === 'quality') {
    return '已接入 · 未验历史';
  }
  if (category === 'service') {
    if (!mcp || typeof mcp.tools !== 'number') return null;
    return `${mcp.tools} 个工具`;
  }
  if (category === 'modeling') {
    const pending = counts.advice_pending;
    return typeof pending === 'number' ? `${pending} 待决` : null;
  }
  return null;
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

  const controlled = activeCardId !== undefined;
  const currentCardId = controlled ? activeCardId : localCardId;

  const loadActivity = useCallback(async () => {
    setActivityLoading(true);
    setActivityError(null);
    try {
      setActivity(await api.homeActivity(8));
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
  const displayName = domainName || resolveDomainDisplayName(null, status ? {
    display_name: status.display_name || status.domain,
  } : null);
  const domainWithId = displayDomain(status?.domain, displayName);

  return (
    <section className="home-page overview-page" aria-label="概览">
      <PageHeader
        title="概览"
        breadcrumbs={breadcrumbs}
        domainName={displayName}
        subtitle={summaryLine || `当前领域 ${domainWithId}${status?.generated_at ? ` · 生成于 ${formatTime(status.generated_at)}` : ''}`}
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
          title={`只呈现现状、不排序不建议；点击计数直达对应筛选视图。${status.generated_at ? ` 生成于 ${formatTime(status.generated_at)}` : ''}`}
        >
          <div className="home-section-head">
            <h3>待办 <span className="home-period-note" title="本期先展示这些待办信号，不代表其它质量问题不存在">第 1 期 {badges.length} 项</span></h3>
            <span className="sr-only">
              只呈现现状、不排序不建议；点击计数直达对应筛选视图。
              {status.generated_at ? ` 生成于 ${formatTime(status.generated_at)}` : ''}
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

      <section className="home-map" aria-label="能力地图">
        <div className="home-section-head">
          <h3>能力地图 · 六条能力线</h3>
          <span className="home-muted">点击任一能力线进入对应入口；点「详情」打开能力卡（定义 / 验收口径 / 示例指令 / 最小调用序列）。</span>
        </div>
        {cards.length === 0 && !loading && !error && (
          <p className="home-muted">能力卡文档暂不可用。</p>
        )}
        {cards.length > 0 && (
          <div className="home-map-table-wrap panel">
            <table className="home-map-table">
              <colgroup>
                <col style={{ width: 200 }} />
                <col style={{ width: 210 }} />
                <col style={{ width: 250 }} />
                <col style={{ width: 240 }} />
                <col style={{ width: 100 }} />
                <col style={{ width: 72 }} />
              </colgroup>
              <thead>
                <tr>
                  <th scope="col">能力线</th>
                  <th scope="col">人干什么</th>
                  <th scope="col">智能体干什么</th>
                  <th scope="col">入口</th>
                  <th scope="col">状态</th>
                  <th scope="col" aria-label="详情" />
                </tr>
              </thead>
              <tbody>
                {cards.map((card) => {
                  const href = CATEGORY_ROUTES[card.category] || '#/overview';
                  const statusText = capabilityStatus(card, status, mcp);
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
                      <td>{card.responsibility.human}</td>
                      <td>{card.responsibility.agent}</td>
                      <td>
                        <span className="home-map-entrance">
                          <span className="home-tag human">人</span>{card.entrance.human}
                        </span>
                        <span className="home-map-entrance">
                          <span className="home-tag agent">智能体</span>{card.entrance.agent}
                        </span>
                      </td>
                      <td className="home-map-status">
                        {statusText !== null ? statusText : <ValueOrUnknown value={null} />}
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
          </div>
        )}
      </section>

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
              {activity.items.map((item: HomeActivityItem, index) => (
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
