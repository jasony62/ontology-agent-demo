import type { AgentProjectDevelopment, AgentProjectDevelopmentItem } from '../api/client';
import { formatTime } from '../lib/format';
import { projectStatusLabel } from '../lib/projectLabels';

/**
 * #725：名册页「项目开发」维度。
 * 数据来自 GET /api/agents 的 project_development（与岗位页、MCP 配置页同源），
 * 只读、不按当前领域过滤、不把连接归到项目行。
 */
export default function AgentProjectDevelopmentSection({
  data,
}: {
  data: AgentProjectDevelopment;
}) {
  const items = data.items ?? [];
  const roleLabels = data.role_labels ?? {};

  if (data.unavailable) {
    return (
      <section className="agents-project panel" aria-label="项目开发">
        <div className="agents-section-head">
          <h3>项目开发</h3>
          <span className="agents-muted">另一条产品线，不受当前领域过滤</span>
        </div>
        <p className="agents-project-unavailable" role="status">项目开发数据暂不可用</p>
      </section>
    );
  }

  const roleNames = (roles: string[]) => roles.map((key) => roleLabels[key] ?? key);
  const renderProject = (item: AgentProjectDevelopmentItem) => {
    const roleText = roleNames(item.roles);
    const mergedText = item.roles_merged
      ? `${roleText.length} 个角色合并`
      : `${roleText.length} 个角色`;
    const agentLabel = item.team_template === 'light' && item.agents === 1
      ? '通用开发智能体'
      : '开发智能体';
    const validation = item.last_validation;
    const validationText = validation
      ? `${validation.result === 'failed' ? '失败' : validation.result === 'ok' ? '通过' : (validation.result || '—')}`
        + (validation.message ? `（${validation.message}）` : '')
        + (validation.artifact_seq != null ? ` · 产物 #${validation.artifact_seq}` : '')
      : '暂无校验';
    return (
      <article key={item.id} className="panel agents-project-item" data-project-id={item.id}>
        <header className="agents-project-head">
          <div className="agents-project-title">
            <h4>{item.name}</h4>
            {item.package_name && <code>{item.package_name}</code>}
            <span className={`badge agents-project-status status-${item.status}`}>{projectStatusLabel(item.status)}</span>
          </div>
          <a className="btn link" href="#/domains/projects">打开项目</a>
        </header>
        <p className="agents-project-line agents-muted">
          {item.team_template_label}模板 · {agentLabel} ×{item.agents}（{mergedText}）· 独立 token {item.tokens_issued} 个
        </p>
        <p className="agents-project-line">
          产物提交 {item.submissions} 次
          {item.last_submission_at ? `（最近 ${formatTime(item.last_submission_at)}）` : ''}
          {' · '}最新校验 {validationText}
        </p>
        <p className="agents-project-line">
          {item.submitter ? (
            <>
              提交身份 <code>{item.submitter}</code>
              （{item.submitter_bound ? '已绑定角色组' : '未绑定角色组'}）
            </>
          ) : (
            <>尚无提交身份</>
          )}
        </p>
        {item.submissions === 0 && (
          <p className="agents-project-line agents-muted">还没有产物提交记录。</p>
        )}
        {item.tokens_issued === 0 && (
          <p className="agents-project-line agents-muted">尚未签发项目 token，智能体还不能通过该通道写入。</p>
        )}
        {item.team_agents.length > 0 && (
          <details className="agents-project-team">
            <summary>展开团队角色（{item.roles.length}）</summary>
            {item.team_agents.map((agent) => (
              <div key={agent.agent_id} className="agents-project-team-row">
                <code>{agent.agent_id}</code>
                <span>{roleNames(agent.roles).join('、')}</span>
              </div>
            ))}
          </details>
        )}
      </article>
    );
  };

  return (
    <section className="agents-project panel" aria-label="项目开发">
      <div className="agents-section-head">
        <h3>项目开发（{data.projects}）</h3>
        <span className="agents-muted">另一条产品线，不受当前领域过滤</span>
      </div>
      {data.projects === 0 || items.length === 0 ? (
        <p className="agents-muted">
          还没有开发中的领域包项目。
          <a className="btn link" href="#/domains/projects">去领域中心</a>
        </p>
      ) : (
        <>
          <p className="agents-project-summary agents-muted">
            进行中 {data.active} · 团队智能体 {data.agents} · 产物提交 {data.submissions} 次
            {' · '}最近活动 {formatTime(data.recent_at || '')}
            <a className="btn link" href="#/domains/projects">打开项目</a>
          </p>
          <div className="agents-project-list">
            {items.map(renderProject)}
          </div>
        </>
      )}
      <p className="agents-muted agents-project-note">
        项目开发通道按项目级 AGENT_TOKEN 鉴权；这里的连接与提交不并入当前领域七席或其它通道统计。
      </p>
    </section>
  );
}
