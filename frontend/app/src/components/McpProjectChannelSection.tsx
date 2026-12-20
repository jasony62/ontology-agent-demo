import { useEffect, useState } from 'react';
import { api } from '../api/client';
import type { AgentProjectDevelopment } from '../api/client';
import CopyBlock, { pretty } from './CopyBlock';
import { projectStatusLabel } from '../lib/projectLabels';
import { formatTime } from '../lib/format';

/**
 * #725 F3：MCP 配置页「项目开发通道（/mcp/project）」只读区块。
 * 通用配置仍只覆盖当前领域（/mcp/ontology + /mcp/cq）；本区块只读说明按项目配置
 * 的通道，不签发、不展示令牌，数据取 /api/agents 的 project_development。
 */
export default function McpProjectChannelSection({
  mcpUrl,
}: {
  mcpUrl: string;
}) {
  const [data, setData] = useState<AgentProjectDevelopment | null>(null);
  const [unavailable, setUnavailable] = useState(false);

  useEffect(() => {
    let alive = true;
    api.agents()
      .then((res) => {
        if (!alive) return;
        setData(res.project_development);
        setUnavailable(Boolean(res.project_development?.unavailable));
      })
      .catch(() => {
        if (!alive) return;
        setData(null);
        setUnavailable(true);
      });
    return () => { alive = false; };
  }, []);

  useEffect(() => {
    try {
      const target = document.getElementById('project-channel');
      if (target && typeof target.scrollIntoView === 'function') {
        target.scrollIntoView({ block: 'start' });
      }
    } catch {
      /* 定位失败不影响只读展示 */
    }
  }, []);

  let projectEndpoint = `http://${window.location.hostname}:9000/mcp/project`;
  try {
    if (mcpUrl) {
      const url = new URL(mcpUrl, window.location.origin);
      url.pathname = '/mcp/project';
      url.hostname = window.location.hostname;
      projectEndpoint = url.toString().replace(/\/$/, '');
    }
  } catch {
    /* 非标准 URL 时退回默认主机拼接 */
  }
  const addressOnlyConfig = pretty({
    mcpServers: {
      'ontology-project': {
        type: 'http',
        url: projectEndpoint,
      },
    },
  });

  const items = data?.items ?? [];

  return (
    <section className="panel mcp-project-channel" id="project-channel" aria-label="项目开发通道">
      <header className="mcp-project-channel-head">
        <h3>项目开发通道（<code>/mcp/project</code>）</h3>
        <span className="agents-muted">只读说明 · 按项目配置</span>
      </header>
      <p className="guide-muted">
        上面的通用配置只覆盖当前领域的训练通道；项目开发通道按项目独立，按项目级 <code>AGENT_TOKEN</code> 鉴权，不在通用配置里。
      </p>
      <div className="mcp-project-channel-grid">
        <div>
          <p className="guide-muted">
            端点：<code>{projectEndpoint}</code>
          </p>
          <p className="guide-muted">
            鉴权与出处：完整配置与 <code>AGENT_TOKEN</code> 签发在领域中心 → 项目 → 交接；本页不签发、不展示令牌。
          </p>
        </div>
        <CopyBlock
          code={addressOnlyConfig}
          label="项目通道配置（仅地址）"
          note="只含地址，不含 token；完整配置与凭证在领域中心项目抽屉的「交接」里生成。"
        />
      </div>
      <h4 className="guide-subhead">在建项目</h4>
      {unavailable ? (
        <p className="mcp-project-channel-error" role="status">项目开发数据暂不可用</p>
      ) : !data ? (
        <p className="guide-muted">正在读取项目开发通道…</p>
      ) : items.length === 0 ? (
        <p className="guide-muted">
          还没有开发中的领域包项目。
          <a className="btn link" href="#/domains/projects">去领域中心</a>
        </p>
      ) : (
        <ul className="mcp-project-channel-list">
          {items.map((item) => (
            <li key={item.id} className="mcp-project-channel-item">
              <div className="mcp-project-channel-main">
                <b>{item.name}</b>
                <span className={`badge agents-project-status status-${item.status}`}>{projectStatusLabel(item.status)}</span>
                <span className="guide-muted">项目 token {item.tokens_issued} 个</span>
                {item.last_activity && (
                  <span className="guide-muted">最近活动 {formatTime(item.last_activity)}</span>
                )}
                <a className="btn link" href="#/domains/projects">打开项目</a>
              </div>
              {item.tokens_issued === 0 && (
                <p className="guide-muted">
                  尚未签发项目 token，智能体还不能通过该通道写入
                </p>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
