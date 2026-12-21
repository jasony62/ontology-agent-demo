import { useAppStore } from '../store/appStore';
import { useDialogA11y } from '../lib/useDialogA11y';

interface Props {
  onClose: () => void;
}

/** 从 health 响应里取字符串字段：类型不对或为空一律当「未知」，不编造值。 */
function infoText(info: Record<string, unknown> | null, key: string): string {
  const value = info?.[key];
  return typeof value === 'string' && value.trim() ? value.trim() : '';
}

/** #733：运行开关状态；结构缺失或类型不对时返回 null（一律显示「未知」，不编「未启用」）。 */
interface RuntimeFlags {
  team_p1_enabled: boolean;
  remote_mode: boolean;
  admin_token_configured: boolean;
  auth_mode: string;
}

function runtimeFlags(info: Record<string, unknown> | null): RuntimeFlags | null {
  const raw = info?.runtime_flags;
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return null;
  const obj = raw as Record<string, unknown>;
  if (typeof obj.team_p1_enabled !== 'boolean') return null;
  if (typeof obj.remote_mode !== 'boolean') return null;
  if (typeof obj.admin_token_configured !== 'boolean') return null;
  if (typeof obj.auth_mode !== 'string' || !obj.auth_mode.trim()) return null;
  return {
    team_p1_enabled: obj.team_p1_enabled,
    remote_mode: obj.remote_mode,
    admin_token_configured: obj.admin_token_configured,
    auth_mode: obj.auth_mode.trim(),
  };
}

/**
 * 关于本系统（#401）：版本信息的详情入口。
 *
 * 两个「版本」必须分开——`system_version` 是发版号（与 git tag / pyproject.toml 一致），
 * `ontology_version` 是本体自身版本（`owl:versionInfo` 或文件时间）。#364 专门澄清过
 * 这个混淆，这里在说明文字里再写一次，避免用户拿本体版本去对 tag。
 *
 * 数据全部来自 `GET /api/health`（页头同一次请求已存进 store），本组件不发新请求；
 * 后端未连接或字段缺失时显示「未知」，不填 `v0.0.0` 之类的假值。
 */
export default function AboutDialog({ onClose }: Props) {
  const backendOk = useAppStore((s) => s.backendOk);
  const backendInfo = useAppStore((s) => s.backendInfo);
  const dialogRef = useDialogA11y(onClose);

  const systemVersion = backendOk ? infoText(backendInfo, 'system_version') : '';
  const ontologyVersion = backendOk ? infoText(backendInfo, 'ontology_version') : '';
  const domain = backendOk ? infoText(backendInfo, 'domain') : '';
  const reasoner = backendOk ? infoText(backendInfo, 'reasoner') : '';
  const address = typeof window !== 'undefined' ? window.location.origin : '';
  // 后端未连接或字段缺失时三项一律「未知」，不编造「未启用」。
  const flags = backendOk ? runtimeFlags(backendInfo) : null;
  const teamState = !flags
    ? { text: '未知', tone: 'is-unknown' }
    : flags.team_p1_enabled
      ? { text: '已启用', tone: 'is-on' }
      : { text: '未启用 · 只读', tone: 'is-unknown' };
  const remoteState = !flags
    ? { text: '未知', tone: 'is-unknown' }
    : flags.remote_mode
      ? { text: '已启用', tone: 'is-on' }
      : { text: '未启用', tone: 'is-unknown' };
  const authState = !flags
    ? { text: '未知', tone: 'is-unknown' }
    : flags.auth_mode === 'local'
      ? { text: '本机可信模式', tone: 'is-unknown' }
      : flags.auth_mode === 'token'
        ? { text: '双 token 模式', tone: 'is-on' }
        : { text: '异常态', tone: 'is-warn' };

  return (
    <div className="modal-backdrop" role="presentation">
      <div
        className="modal about-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="about-title"
        tabIndex={-1}
        ref={dialogRef}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="modal-header">
          <h2 id="about-title">关于本系统</h2>
          <button type="button" className="modal-close" aria-label="关闭" onClick={onClose}>×</button>
        </div>
        <p className="about-lead">
          版本信息取自后端 <code>/api/health</code>，刷新页面即随服务更新；前端自身的{' '}
          <code>package.json</code> 版本是脚手架初始值，不代表发版号，这里不采用。
        </p>
        <dl className="about-list">
          <dt>系统版本</dt>
          <dd>
            {systemVersion ? <code>v{systemVersion}</code> : <span className="about-unknown">未知</span>}
            <div className="about-note">发版号，与 git tag、<code>pyproject.toml</code> 一致。</div>
          </dd>
          <dt>本体版本</dt>
          <dd>
            {ontologyVersion || <span className="about-unknown">未知</span>}
            <div className="about-note">
              本体自身版本（<code>owl:versionInfo</code> 或文件时间），与上面的发版号不是同一个概念。
            </div>
          </dd>
          <dt>当前领域</dt>
          <dd>{domain || <span className="about-unknown">未知</span>}</dd>
          <dt>推理器</dt>
          <dd>{reasoner || <span className="about-unknown">未知</span>}</dd>
          <dt>后端地址</dt>
          <dd>{address ? <code>{address}</code> : <span className="about-unknown">未知</span>}</dd>
        </dl>
        <section className="about-section" aria-labelledby="about-flags-title">
          <h3 id="about-flags-title">运行开关</h3>
          <ul className="about-flags">
            <li className="about-flag">
              <div className="about-flag-head">
                <b>团队设置（P1）</b>
                <span className={`about-flag-badge ${teamState.tone}`}>{teamState.text}</span>
              </div>
              <div className="about-flag-body">
                团队分工能否修改。开启：进程环境变量 <code>ONTOLOGY_ENABLE_TEAM_P1=1</code>，重启 API 进程后生效。
              </div>
            </li>
            <li className="about-flag">
              <div className="about-flag-head">
                <b>远程模式</b>
                <span className={`about-flag-badge ${remoteState.tone}`}>{remoteState.text}</span>
              </div>
              <div className="about-flag-body">
                写操作要不要带 token。开启：<code>ONTOLOGY_REMOTE_MODE=1</code> 并配置{' '}
                <code>ONTOLOGY_ADMIN_TOKEN</code>，重启后生效。
              </div>
            </li>
            <li className="about-flag">
              <div className="about-flag-head">
                <b>鉴权方式</b>
                <span className={`about-flag-badge ${authState.tone}`}>{authState.text}</span>
              </div>
              <div className="about-flag-body">
                本机可信：写操作不需要 token，仅限本机访问。双 token：写操作需 <code>ADMIN_TOKEN</code>，
                智能体用项目级 <code>AGENT_TOKEN</code>。由是否配置 <code>ADMIN_TOKEN</code> 与远程模式决定，
                改法见上一项。
              </div>
            </li>
          </ul>
          {backendOk && !flags && (
            <p className="about-note" role="status">
              后端未返回运行开关状态（需升级后端），三项均显示「未知」。
            </p>
          )}
        </section>
        {!backendOk && (
          <p className="about-lead about-warn" role="status">
            后端未连接：版本与领域信息暂时取不到，启动服务后刷新页面即可。
          </p>
        )}
        <div className="actions">
          <button type="button" className="btn secondary" onClick={onClose}>关闭</button>
        </div>
      </div>
    </div>
  );
}
