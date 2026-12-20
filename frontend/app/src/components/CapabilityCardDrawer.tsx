import { useCallback, useEffect, useState } from 'react';
import { api } from '../api/client';
import type { CapabilityCard } from '../api/client';
import { useDialogA11y } from '../lib/useDialogA11y';
import CopyBlock from './CopyBlock';

/**
 * 能力卡抽屉详情（#632）：Web 出口。
 *
 * 与 REST / MCP / CLI 同源逐字一致——正文全部来自
 * `GET /api/domains/current/capability-cards?id=...`（静态 `capability_cards.json`），
 * 页面不另存一份文案。只读教学卡：不留任务实例 / 状态 / 回执。
 */
interface Props {
  cardId: string;
  onClose: () => void;
  /** 列表已加载时先用它占位，详情请求回来后替换为同一份服务端数据。 */
  initialCard?: CapabilityCard | null;
}

export default function CapabilityCardDrawer({ cardId, onClose, initialCard = null }: Props) {
  const [card, setCard] = useState<CapabilityCard | null>(initialCard);
  const [loading, setLoading] = useState(!initialCard);
  const [error, setError] = useState<string | null>(null);
  const dialogRef = useDialogA11y(onClose);

  const load = useCallback(async (id: string) => {
    setLoading(true);
    setError(null);
    try {
      const res = await api.capabilityCard(id);
      setCard(res.card);
    } catch (err) {
      // 已有列表占位数据时保留展示；否则如实报错，不编造卡片内容。
      setError(`无法读取能力卡：${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (!cardId) return;
    setCard(initialCard ?? null);
    void load(cardId);
    // initialCard 仅用于初始占位；cardId 变化时重新请求
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [cardId]);

  const active = card;
  const titleId = `cap-card-title-${cardId}`;

  return (
    <div className="cards-drawer-backdrop" role="presentation">
      <aside
        className="cards-drawer"
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
        ref={dialogRef}
        onClick={(event) => event.stopPropagation()}
      >
        <header className="cards-drawer-head">
          <div>
            <span className="cards-drawer-kicker">
              {active ? `${active.category_label || active.category} · 能力卡` : '能力卡'}
            </span>
            <h2 id={titleId}>{active ? active.name : cardId}</h2>
            {active && <p className="cards-drawer-title">{active.title}</p>}
          </div>
          <button
            type="button"
            className="modal-close cards-drawer-close"
            aria-label="关闭能力卡"
            title="关闭"
            onClick={onClose}
          >
            ×
          </button>
        </header>

        {loading && !active && <p className="cards-muted">正在读取能力卡…</p>}
        {error && !active && (
          <div className="cards-error" role="alert">
            <span>{error}</span>
            <button type="button" className="btn link" onClick={() => void load(cardId)}>
              重试
            </button>
          </div>
        )}

        {active && (
          <div className="cards-drawer-body">
            {error && (
              <div className="cards-note" role="status">
                {error}（显示的是列表已加载的同源数据）
              </div>
            )}
            <section className="cards-section">
              <h3>定义</h3>
              <p className="cards-text">{active.definition}</p>
            </section>

            <div className="cards-grid">
              <section className="cards-section">
                <h3>输入</h3>
                <ul className="cards-list">
                  {active.inputs.map((item) => <li key={item}>{item}</li>)}
                </ul>
              </section>
              <section className="cards-section">
                <h3>产物</h3>
                <ul className="cards-list">
                  {active.outputs.map((item) => <li key={item}>{item}</li>)}
                </ul>
              </section>
            </div>

            <section className="cards-section">
              <h3>验收口径</h3>
              <ul className="cards-list">
                {active.acceptance.map((item) => <li key={item}>{item}</li>)}
              </ul>
            </section>

            <section className="cards-section">
              <h3>责任分工</h3>
              <dl className="cards-pairs">
                <div>
                  <dt>人</dt>
                  <dd>{active.responsibility.human}</dd>
                </div>
                <div>
                  <dt>智能体</dt>
                  <dd>{active.responsibility.agent}</dd>
                </div>
              </dl>
            </section>

            <section className="cards-section">
              <h3>入口</h3>
              <dl className="cards-pairs">
                <div>
                  <dt>人</dt>
                  <dd>{active.entrance.human}</dd>
                </div>
                <div>
                  <dt>智能体</dt>
                  <dd>{active.entrance.agent}</dd>
                </div>
              </dl>
            </section>

            <section className="cards-section">
              <h3>给智能体的示例指令</h3>
              <CopyBlock code={active.example_prompt} label="示例指令" />
              <p className="cards-hint">复制即走；系统内不留任务实例、状态或回执。</p>
            </section>

            <section className="cards-section">
              <h3>最小调用序列</h3>
              <ol className="cards-sequence">
                {active.minimal_sequence.map((step) => (
                  <li key={step}><code>{step}</code></li>
                ))}
              </ol>
            </section>

            {active.roles.length > 0 && (
              <section className="cards-section">
                <h3>对应岗位</h3>
                <div className="cards-roles">
                  {active.roles.map((role) => (
                    <span key={role} className="cards-role-chip">{role}</span>
                  ))}
                </div>
              </section>
            )}
          </div>
        )}
      </aside>
    </div>
  );
}
