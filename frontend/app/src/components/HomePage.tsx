import { useCallback, useEffect, useState } from 'react';
import { api } from '../api/client';
import type { CapabilityCard, HomeBadge, HomeStatusResponse } from '../api/client';
import CapabilityCardDrawer from './CapabilityCardDrawer';

/**
 * 工作台首页（#632）：服务地图 + 状态聚合 + 空态指引。
 *
 * 第一原则：系统管理能力、不管理流程。
 *  - 只呈现现状：四计数徽标与六条能力线，不排序、不建议、不出现「先做 X」；
 *  - 空态指引只在空系统（后端 `empty === true`）出现，三条起步说明平级并列；
 *  - 任一内容生成后由后端 signals 判定 empty=false，整块退场。
 */
interface Props {
  /** 「导入 OWL」起步项复用页头导入弹层。 */
  onImport?: () => void;
}

function responsibilityLine(card: CapabilityCard): { human: string; agent: string } {
  return card.responsibility;
}

function entranceLine(card: CapabilityCard): { human: string; agent: string } {
  return card.entrance;
}

export default function HomePage({ onImport }: Props) {
  const [status, setStatus] = useState<HomeStatusResponse | null>(null);
  const [cards, setCards] = useState<CapabilityCard[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [activeCardId, setActiveCardId] = useState<string | null>(null);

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
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const activeCard = activeCardId
    ? cards.find((item) => item.id === activeCardId) ?? null
    : null;

  const badges: HomeBadge[] = status?.badges ?? [];

  return (
    <section className="home-page" aria-label="工作台首页">
      <header className="home-head">
        <div>
          <h2>工作台首页</h2>
          <p className="home-lead">
            当前领域 <code>{status?.display_name || status?.domain || '—'}</code>
            {' · '}系统管理能力、不管理流程：这里只呈现现状与能力入口，不保存任务实例或状态回执。
          </p>
        </div>
        <div className="home-head-actions">
          <button
            type="button"
            className="btn secondary"
            onClick={() => void load()}
            disabled={loading}
          >
            {loading ? '刷新中…' : '刷新'}
          </button>
        </div>
      </header>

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
        <section className="home-status" aria-label="状态聚合">
          <div className="home-section-head">
            <h3>状态聚合</h3>
            <span className="home-muted">
              只呈现现状、不排序不建议；点击计数直达对应筛选视图。生成于{' '}
              {status.generated_at || '—'}
            </span>
          </div>
          <div className="home-badges">
            {badges.map((badge) => (
              <a
                key={badge.key}
                className={`home-badge${badge.count > 0 ? ' has-count' : ''}`}
                href={badge.href}
                title={`${badge.label}：${badge.count}（前往筛选视图）`}
              >
                <span className="home-badge-label">{badge.label}</span>
                <span className="home-badge-count">{badge.count}</span>
              </a>
            ))}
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
            <a className="home-start-item panel" href="#materials">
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
            <a className="home-start-item panel" href="#agents">
              <span className="home-start-step">路径三</span>
              <h4>接入外部智能体</h4>
              <p>在「智能体名册」复制 MCP 双端点配置，按岗位命名 actor 并连接验证。</p>
              <span className="home-start-link">前往智能体名册 →</span>
            </a>
          </div>
        </section>
      )}

      <section className="home-map" aria-label="服务地图">
        <div className="home-section-head">
          <h3>服务地图 · 六条能力线</h3>
          <span className="home-muted">点击任一能力线打开能力卡：定义、验收口径、示例指令与最小调用序列。</span>
        </div>
        {cards.length === 0 && !loading && !error && (
          <p className="home-muted">能力卡文档暂不可用。</p>
        )}
        <div className="home-map-grid">
          {cards.map((card) => {
            const resp = responsibilityLine(card);
            const entrance = entranceLine(card);
            return (
              <article key={card.id} className="panel home-map-card">
                <header className="home-map-card-head">
                  <div>
                    <h4>{card.name}</h4>
                    <p className="home-map-title">{card.title}</p>
                  </div>
                  <button
                    type="button"
                    className="btn secondary home-card-open"
                    onClick={() => setActiveCardId(card.id)}
                  >
                    打开能力卡
                  </button>
                </header>
                <div className="home-map-cols">
                  <div className="home-map-col">
                    <h5>产物是什么</h5>
                    <ul>
                      {card.outputs.map((item) => <li key={item}>{item}</li>)}
                    </ul>
                  </div>
                  <div className="home-map-col">
                    <h5>谁负责干</h5>
                    <p className="home-map-who"><span className="home-tag human">人</span>{resp.human}</p>
                    <p className="home-map-who"><span className="home-tag agent">智能体</span>{resp.agent}</p>
                  </div>
                  <div className="home-map-col">
                    <h5>入口在哪</h5>
                    <p className="home-map-who"><span className="home-tag human">人</span>{entrance.human}</p>
                    <p className="home-map-who"><span className="home-tag agent">智能体</span>{entrance.agent}</p>
                  </div>
                </div>
              </article>
            );
          })}
        </div>
      </section>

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
