import type { DomainGuide, GuideEntityField, McpSyncStatus } from '../api/client';
import CopyBlock, { pretty } from './CopyBlock';
import AsyncSection from './AsyncSection';
import AgentsPage from './AgentsPage';
import McpProjectChannelSection from './McpProjectChannelSection';
import { resolveDomainDisplayName } from '../lib/routes';
import { displayDomain, mcpSyncReason } from '../lib/format';

interface Props {
  guide: DomainGuide | null;
  loading?: boolean;
  error?: string | null;
  onRetryGuide?: () => void;
  mcpSync?: McpSyncStatus | null;
  onSyncMcp?: () => void;
  domainName?: string;
}

function withCurrentHost(raw: string): string {
  if (!raw) return raw;
  try {
    const url = new URL(raw);
    url.hostname = window.location.hostname;
    return url.toString().replace(/\/$/, '');
  } catch {
    return raw;
  }
}

/**
 * 接入 › MCP 配置（#637）：全站唯一一份完整 MCP 配置。
 * 旧入口保留为指针：说明 05 问链接到本页、CQ 概览只留链接与可复制 cq_url、
 * 接入向导三屏在本页内嵌展示（第一步不再重复完整配置）。
 * 同时承接 #539 实体字段 schema 与最小 curl。
 */
export default function McpConfigPanel({
  guide,
  loading = false,
  error = null,
  onRetryGuide,
  mcpSync,
  onSyncMcp,
  domainName,
}: Props) {
  const displayName = domainName || resolveDomainDisplayName(guide, null);
  const domainWithId = guide ? displayDomain(guide.domain, displayName) : displayName;

  if (!guide) {
    return (
      <section className="mcp-config-panel panel" aria-label="MCP 配置">
        <AsyncSection
          loading={loading}
          error={error}
          onRetry={onRetryGuide}
          loadingText="正在读取当前领域的接入配置…"
          emptyText="当前领域尚未提供接入配置。"
          unknownText="当前领域尚未提供接入配置。"
          empty={!loading && !error}
        >
          <p className="guide-muted">当前领域尚未提供接入配置。</p>
        </AsyncSection>
      </section>
    );
  }

  const runtime = guide.runtime;
  const mcp = runtime.mcp;
  const imported = guide.imported === true;
  const generic = guide.mode === 'generic';
  const mcpDisplayUrl = withCurrentHost(mcp.url);
  const cqDisplayUrl = withCurrentHost(mcp.cq_url);
  const firstSafe = guide.examples.find((example) => example.safe) ?? null;

  const entitySchema = runtime.entity_schema;
  const entityWritable = !!entitySchema && entitySchema.creatable !== false;
  const entityFields: GuideEntityField[] = entityWritable ? (entitySchema?.fields ?? []) : [];
  const entityCreatePath = (entitySchema?.create_endpoint ?? 'POST /api/domains/current/entities')
    .split(/\s+/).pop();

  const fullConfig = pretty({
    mcpServers: {
      'ontology-agent-demo': {
        type: 'http',
        url: mcpDisplayUrl,
      },
      'ontology-agent-demo-cq': {
        type: 'http',
        url: cqDisplayUrl,
      },
    },
  });

  return (
    <div className="mcp-config-panel">
      <section className="panel mcp-config-card" aria-label="MCP 配置">
        <header className="mcp-config-head">
          <div>
            <h3>当前领域的 MCP 配置</h3>
            <p className="guide-muted">
              {domainWithId} · {imported ? '导入的本体' : generic ? '通用模式' : '领域模式'} · 端点主机已按当前访问地址替换
            </p>
          </div>
          <span className="mcp-config-domain" title={`当前领域：${displayDomain(mcp.domain, displayName)}`}>
            <code>{displayDomain(mcp.domain, displayName)}</code>
          </span>
        </header>

        {guide.profile.integrations.length > 0 && (
          <ul className="guide-list mcp-config-integrations">
            {guide.profile.integrations.map((item) => (
              <li key={item}>{item}</li>
            ))}
          </ul>
        )}

        <p className="guide-section-hint">
          MCP Server 自带引擎，不需要先启动 REST API；工具随当前领域注册。
          页面切换领域后会自动通知 MCP 同步，未同步时页头会提示并可一键修复。
        </p>

        {mcpSync?.running ? (
          <p className={mcpSync.synced ? 'guide-muted mcp-sync-line' : 'guide-muted mcp-warn-text mcp-sync-line'}>
            MCP 当前领域：<b>{mcpSync.mcp_domain ? displayDomain(mcpSync.mcp_domain, mcpSync.mcp_domain === guide.domain ? displayName : undefined) : '未知'}</b>
            {' · '}工具 {mcpSync.tools ?? '—'} 个（领域专属 {mcpSync.domain_tools ?? 0} 个）
            {mcpSync.synced
              ? ' · 与页面一致'
              : ` · ${mcpSyncReason(mcpSync, (id) => displayDomain(id, id === guide.domain ? displayName : undefined))}`}
            {mcpSync.degraded && (
              <span className="mcp-warn-text">
                {' '}· 已降级启动（{mcpSync.degraded_reason || '当前没有导入态本体'}）
              </span>
            )}
            {!mcpSync.synced && onSyncMcp && (
              <button type="button" className="btn link mcp-sync-action" onClick={onSyncMcp}>
                立即同步
              </button>
            )}
          </p>
        ) : (
          <p className="guide-muted mcp-sync-line">未检测到 MCP 服务；启动后这里会显示它实际绑定的领域与工具数。</p>
        )}

        {mcp.note && <p className="guide-muted">{mcp.note}</p>}

        <div className="guide-mcp-grid">
          <div className="guide-card">
            <h4>Streamable HTTP（豆包等连接器）</h4>
            <p className="guide-muted">
              连接器传输类型选 HTTP，本体推理端点 <code>{mcpDisplayUrl}</code>，
              CQ 出题 / 训练端点在 <code>{cqDisplayUrl}</code>。
              主机名已按当前访问地址替换；MCP 与 API 同主机、不同端口，经反向代理时请按实际协议与主机调整。
            </p>
            <CopyBlock code={`# 启动 MCP Server\n${mcp.start_command}`} label="MCP 启动命令" />
            <CopyBlock
              code={fullConfig}
              label="MCP 客户端完整配置"
              note="通用 MCP 客户端配置（同时含本体与 CQ 端点）；字段名以客户端为准（部分客户端用 transport 替代 type）"
            />
          </div>
          <div className="guide-card">
            <h4>stdio（本地 MCP 客户端）</h4>
            <p className="guide-muted">
              stdio 是单通道：这一份命令同时含本体与 CQ 全部工具，不需要分别配置。
            </p>
            <CopyBlock code={mcp.stdio_command} label="stdio 启动命令" />
            <CopyBlock
              code={pretty({
                mcpServers: {
                  'ontology-agent-demo': {
                    command: '<项目根目录>/.venv/bin/python',
                    args: [
                      '<项目根目录>/mcp/mcp_server.py',
                      '--domain', mcp.domain,
                      '--transport', 'stdio',
                    ],
                  },
                },
              })}
              label="stdio 客户端配置"
              note="把 <项目根目录> 换成仓库在本机的绝对路径"
            />
          </div>
        </div>

        <McpProjectChannelSection mcpUrl={mcpDisplayUrl} />

        <h4 className="guide-subhead">MCP 工具清单</h4>
        <ul className="guide-list guide-mcp-tools">
          <li>
            <code>materials_list</code> / <code>materials_read</code> / <code>materials_search</code>：
            领域资料只读三工具（清单 / 读正文 / 关键词检索，响应带当前领域与 epoch；
            上传、删除与重转只在人工工作台或 CLI 操作）。
          </li>
          <li>
            <code>ontology_advice_context</code> / <code>ontology_advice_validate</code> /{' '}
            <code>ontology_advice_submit</code> 等 6 个建议工具，加 <code>advice_round_open</code> /{' '}
            <code>advice_round_close</code> 共 8 个：改进建议上下文、形状、校验、提交、恢复、清单与改进轮开关（框架级，随本体走）。
          </li>
          <li>
            领域专属工具随当前领域包注册（数量见上方实时状态）；引擎通用查询工具与{' '}
            <code>mcp_status</code> 自省工具不随领域变化。
          </li>
        </ul>

        <h4 className="guide-subhead">最小 curl</h4>
        <CopyBlock
          code={`curl -s -X POST ${window.location.origin}/api/domains/current/capabilities/query \\\n  -H 'Content-Type: application/json' \\\n  -d '${JSON.stringify(firstSafe ? { kind: firstSafe.capability, params: firstSafe.params } : { kind: '<能力名>', params: {} })}'`}
          label="最小 curl"
          note="可直接粘到终端运行；只读端点，不改图、不落盘"
        />
        <h4 className="guide-subhead">直接查任意个体的属性（含字面量）</h4>
        <CopyBlock
          code={`curl -s -X POST ${window.location.origin}/api/property \\\n  -H 'Content-Type: application/json' \\\n  -d '{"subject":"<个体短名>","property":"<属性短名>"}'`}
          label="属性查询 curl"
          note="对象属性与字面量属性都支持；主体 / 属性不存在时返回空列表，不是报错"
        />
        <div className="guide-inline-links">
          <a href="/api-docs" target="_blank" rel="noreferrer">打开完整接口文档 ↗</a>
          <span>参数与错误码以 OpenAPI 为准</span>
        </div>

        <h4 className="guide-subhead">用接口新建实体：字段怎么填</h4>
        {entitySchema && !entityWritable ? (
          <div className="guide-empty-inline mcp-entity-unavailable">
            <div>{entitySchema.reason?.message ?? '当前领域不可写。'}</div>
            {entitySchema.reason?.why && <p className="guide-muted">{entitySchema.reason.why}</p>}
            <p className="guide-muted">
              {entitySchema.available?.write_paths?.length
                ? `可用的写入口：${entitySchema.available.write_paths.join('、')}`
                : '当前没有写入口'}
            </p>
          </div>
        ) : entitySchema && entityFields.length > 0 ? (
          <>
            <p className="guide-section-hint">
              以下是当前领域声明的实体字段，用于构造 POST /api/domains/current/entities 的请求体。
              页面不提供新建入口，写入走接口。
            </p>
            <div className="guide-writable-note">当前领域可写</div>
            <div className="guide-table-wrap">
              <table className="guide-table mcp-entity-table">
                <thead><tr><th scope="col">字段</th><th scope="col">类型</th><th scope="col">必填</th><th scope="col">写入属性</th></tr></thead>
                <tbody>
                  {entityFields.map((field) => (
                    <tr key={field.name}>
                      <td><code>{field.name}</code>{field.name === entitySchema.id_field ? '（主键）' : ''}</td>
                      <td>{field.kind === 'node' ? '个体引用' : field.type}{field.many ? '[]' : ''}</td>
                      <td>{field.required ? '是' : '否'}</td>
                      <td><code>{field.property}</code></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {entitySchema.example_payload && (
              <CopyBlock
                code={`curl -s -X POST ${window.location.origin}${entityCreatePath} \\\n  -H 'Content-Type: application/json' \\\n  -d '${JSON.stringify({ payload: entitySchema.example_payload })}'`}
                label="示例 curl"
                note="这条会改图；默认不落盘，需要落盘在请求体加 persist: true"
              />
            )}
          </>
        ) : (
          <div className="guide-empty-inline mcp-entity-missing">该包未提供实体 schema</div>
        )}
      </section>

      <section className="panel mcp-wizard-card" aria-label="接入向导">
        <h3>三步接入向导</h3>
        <AgentsPage mode="wizard" embedded wizardCompact />
      </section>
    </div>
  );
}
