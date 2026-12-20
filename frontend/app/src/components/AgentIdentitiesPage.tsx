import { useCallback, useEffect, useMemo, useState } from 'react';
import { api } from '../api/client';
import type { AgentClient, AgentCard, AgentsResponse } from '../api/client';
import { formatTime } from '../lib/format';
import { projectStatusLabel } from '../lib/projectLabels';

/**
 * #725 F2：接入 › 智能体与岗位。
 * 按三个身份来源分组（项目开发 / 领域账本与七席 / 仅连接客户端），不跨来源归并、
 * 不凭名字猜测、不合成「智能体总数」；页面只读，不签发 token、不提供登记或绑定。
 */
function recentText(value: string | null | undefined): string {
  return value ? formatTime(value) : '—';
}

export default function AgentIdentitiesPage() {
  const [data, setData] = useState<AgentsResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setData(await api.agents());
    } catch (e) {
      setData(null);
      setError(`无法读取智能体与岗位：${e instanceof Error ? e.message : String(e)}`);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { void load(); }, [load]);

  const projectDev = data?.project_development;
  const roleLabels = projectDev?.role_labels ?? {};
  const projectItems = projectDev?.unavailable ? [] : (projectDev?.items ?? []);
  const projectAgents = useMemo(
    () => projectItems.flatMap((item) => item.team_agents.map((agent) => ({ item, agent }))),
    [projectItems],
  );
  const ledgerCards = useMemo(
    () => (data?.cards ?? []).filter((card) => card.kind === 'agent' && !card.default_hidden),
    [data],
  );
  const visibleClients = useMemo(
    () => (data?.clients ?? []).filter((client) => !client.hidden),
    [data],
  );
  const hiddenClients = useMemo(
    () => (data?.clients ?? []).filter((client) => client.hidden),
    [data],
  );
  const registeredByRole = useMemo(() => {
    const map: Record<string, AgentCard[]> = {};
    for (const card of data?.cards ?? []) {
      if (card.kind !== 'agent' || card.default_hidden || !card.role) continue;
      const code = card.role.code;
      if (!map[code]) map[code] = [];
      map[code].push(card);
    }
    return map;
  }, [data]);
  const registeredSeats = useMemo(
    () => (data?.roles ?? []).filter((role) => (registeredByRole[role.code] || []).length > 0).length,
    [data, registeredByRole],
  );
  const unassignedCards = useMemo(
    () => (data?.cards ?? []).filter((card) => {
      if (card.default_hidden) return false;
      if (card.kind === 'anonymous') return true;
      return card.kind === 'agent' && card.role == null;
    }),
    [data],
  );

  if (loading && !data && !error) {
    return (
      <section className="agents-identity-page" aria-label="智能体与岗位">
        <p className="agents-muted">正在读取智能体与岗位…</p>
      </section>
    );
  }

  if (error && !data) {
    return (
      <section className="agents-identity-page" aria-label="智能体与岗位">
        <div className="agents-error" role="alert">
          <span>{error}</span>
          <button type="button" className="btn link" onClick={() => void load()}>重试</button>
        </div>
      </section>
    );
  }

  if (!data) return null;

  const events = data.summary.events;
  const connections = data.summary.connections;
  const projectIdentityCount = projectDev?.unavailable ? 0 : projectAgents.length;
  const ledgerIdentityCount = ledgerCards.length;
  const totalRecorded = projectIdentityCount + ledgerIdentityCount;
  const projectSummaryText = projectItems
    .filter((item) => item.agents > 0)
    .map((item) => {
      const roleCount = item.roles.length;
      const rolePart = item.roles_merged ? `${roleCount} 角色合并` : `${roleCount} 角色`;
      return `${item.name} · ${rolePart} · ${item.submissions} 次提交`;
    })
    .join('、');
  const ledgerSummaryText = ledgerCards
    .map((card) => `${card.name} · 自报 · ${card.trace_total} 条事件`)
    .join('、');
  const visibleConnections = visibleClients.reduce((sum, client) => sum + Number(client.connections || 0), 0);
  const roleNames = (roles: string[]) => roles.map((key) => roleLabels[key] ?? key);

  return (
    <section className="agents-identity-page" aria-label="智能体与岗位">
      <div className="agents-identity-status panel" role="status">
        <p>
          {`有记录的外部智能体身份 ${totalRecorded} 个：项目开发 ${projectIdentityCount} 个`}
          {projectSummaryText ? `（${projectSummaryText}）` : ''}
          {` · 领域账本 ${ledgerIdentityCount} 个`}
          {ledgerSummaryText ? `（${ledgerSummaryText}）` : ''}
          {'。'}
        </p>
        <p className="agents-muted">
          {`另有仅连接客户端 ${connections.clients} 个、匿名事件 ${events.anonymous} 条、测试残留 ${hiddenClients.length} 组（${connections.hidden_total} 次连接）。`}
        </p>
      </div>

      <section className="agents-identity-section panel" aria-label="项目开发智能体">
        <div className="agents-section-head">
          <h3>项目开发智能体（{projectIdentityCount}）</h3>
          <span className="agents-muted">领域中心在建项目的团队角色分配；不按当前领域过滤</span>
        </div>
        {projectDev?.unavailable ? (
          <p className="agents-project-unavailable" role="status">项目开发数据暂不可用</p>
        ) : projectAgents.length === 0 ? (
          <p className="agents-muted">还没有带团队智能体的开发项目。</p>
        ) : (
          <div className="agents-identity-project-list">
            {projectAgents.map(({ item, agent }) => {
              const names = roleNames(agent.roles);
              return (
                <article
                  key={`${item.id}:${agent.agent_id}`}
                  className="agents-identity-project-card"
                  data-project-id={item.id}
                >
                  <header className="agents-identity-card-head">
                    <b>{item.name}</b>
                    {item.package_name && <code>{item.package_name}</code>}
                    <span className={`badge agents-project-status status-${item.status}`}>{projectStatusLabel(item.status)}</span>
                    <span className="agents-muted">{item.team_template_label}模板</span>
                  </header>
                  <p className="agents-identity-binding">
                    团队智能体 <code>{agent.agent_id}</code> 绑定 {names.join('、')}
                  </p>
                  <p className="agents-muted agents-identity-line">
                    提交 {item.submissions} 次 ·
                    {item.submitter ? (
                      <> 实际提交者 <code>{item.submitter}</code>（{item.submitter_bound ? '已绑定角色组' : '未绑定角色组'}） ·</>
                    ) : (
                      <> 暂无实际提交者 ·</>
                    )}
                    {' '}token {item.tokens_issued} 个
                  </p>
                  <p className="agents-identity-trust-note">角色只是团队文件里的分配，尚未经 token 校验</p>
                  <div className="agents-identity-access">
                    <p>
                      接入行：端点 <code>/mcp/project</code> · 项目级 <code>AGENT_TOKEN</code> ·
                      配置与凭证出处：领域中心 → 项目 → 交接
                    </p>
                    {item.tokens_issued === 0 && (
                      <p className="agents-muted">尚未签发项目 token，智能体还不能通过该通道写入；请在项目交接里签发。</p>
                    )}
                    <div className="domains-actions domains-actions--compact">
                      <a className="btn link" href="#/access/mcp?section=project-channel">去 MCP 配置查看项目通道</a>
                      <a className="btn link" href="#/domains/projects">打开项目</a>
                    </div>
                  </div>
                </article>
              );
            })}
          </div>
        )}
      </section>

      <section className="agents-identity-section panel" aria-label="领域训练七席">
        <div className="agents-section-head">
          <h3>领域训练 · 七席（{registeredSeats}/7）</h3>
          <span className="agents-muted">教学层，不设绑定、不做权限校验</span>
        </div>
        <div className="agents-identity-seats">
          {data.roles.map((role) => {
            const members = registeredByRole[role.code] || [];
            return (
              <div
                key={role.code}
                className={`agents-identity-seat${role.has_agent_card ? '' : ' non-delegable'}`}
                data-role-code={role.code}
              >
                <div className="agents-identity-seat-head">
                  <b>{role.name}</b>
                  <code title={role.code}>{role.code}</code>
                </div>
                {!role.has_agent_card && (
                  <span className="agents-role-note">无智能体卡 · 不可委托</span>
                )}
                <p className="agents-muted agents-identity-seat-state">
                  {members.length > 0
                    ? `当前登记：${members.map((card) => card.name).join('、')}`
                    : '暂无登记'}
                </p>
              </div>
            );
          })}
        </div>
        <p className="agents-muted agents-identity-hint">
          登记提示：写工具 actor 对齐岗位代号（如 guanjia / chutiguan）后，账本事件会自动归入对应岗位；本页不提供登记或绑定。
        </p>

        <div className="agents-identity-unassigned-wrap">
          <h4>未归岗位的账本身份（{unassignedCards.length}）</h4>
          {unassignedCards.length === 0 ? (
            <p className="agents-muted">账本事件都已对齐七席。</p>
          ) : (
            <ul className="agents-identity-unassigned">
              {unassignedCards.map((card) => (
                <li key={card.id}>
                  <b>{card.name}</b>
                  <span>{card.trace_total} 条事件</span>
                  <span className="agents-muted">最近 {recentText(card.recent_at)}</span>
                  <span className="agents-muted">
                    {card.kind === 'anonymous' ? '默认未署名通道（mcp） · 不是七席别名' : '不是七席别名'}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </div>
      </section>

      <section className="agents-identity-section panel" aria-label="仅连接的 MCP 客户端">
        <div className="agents-section-head">
          <h3>仅连接的 MCP 客户端（{visibleClients.length} 个 · {visibleConnections} 次连接）</h3>
          <span className="agents-muted">当前领域通道；按客户端名归并</span>
        </div>
        {visibleClients.length === 0 ? (
          <p className="agents-muted">当前领域还没有 MCP 客户端连接。</p>
        ) : (
          <div className="agents-identity-table-wrap">
            <table className="agents-identity-clients-table">
              <thead>
                <tr>
                  <th>客户端</th>
                  <th>连接</th>
                  <th>工具调用</th>
                  <th>写动作</th>
                  <th>最近连接</th>
                </tr>
              </thead>
              <tbody>
                {visibleClients.map((client: AgentClient) => (
                  <tr key={client.id} data-client-id={client.id}>
                    <td>{client.name}</td>
                    <td>{client.connections}</td>
                    <td>{client.tool_calls}</td>
                    <td>{client.write_actions}</td>
                    <td>{recentText(client.last_seen_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {hiddenClients.length > 0 && (
          <details className="agents-identity-hidden-clients">
            <summary>测试残留（{hiddenClients.length} 组）</summary>
            <ul>
              {hiddenClients.map((client) => (
                <li key={client.id}>
                  <b>{client.name}</b>
                  <span> · 1 个客户端 · {client.connections} 次连接</span>
                </li>
              ))}
            </ul>
          </details>
        )}
        <p className="agents-muted agents-identity-align">
          对齐说明：连接记录不会自动归到具名智能体或岗位；需要归属时，请在写工具调用中传 actor 岗位代号。
        </p>
      </section>

      <footer className="agents-identity-foot">
        <p className="agents-muted">只读、可重算；不签发 token、不做权限校验，也不托管智能体进程。</p>
        <a className="btn link" href="#/access/roster">名册查看联动与连接记录</a>
      </footer>
    </section>
  );
}
