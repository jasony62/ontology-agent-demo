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
