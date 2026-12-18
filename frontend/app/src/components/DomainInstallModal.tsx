import { useRef, useState } from 'react';
import { api } from '../api/client';
import type { DomainArtifact, DomainValidation } from '../api/client';
import { useDialogA11y } from '../lib/useDialogA11y';

interface Props {
  onClose: () => void;
  onInstalled?: () => void | Promise<void>;
}

function newKey(): string {
  try {
    if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') return `ui-${crypto.randomUUID()}`;
  } catch {
    /* 非安全上下文回落 */
  }
  return `ui-${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

/**
 * 最小安装向导（#680）：上传 zip → 自动 import 项目 → 校验报告（installable / fix）
 * → 批准并生成 release → 安装 → 结果（版本 / checksum / backup_id / MCP 同步）。
 * 允许「只校验不安装」；失败可下载 JSON 报告。
 */
export default function DomainInstallModal({ onClose, onInstalled }: Props) {
  const dialogRef = useDialogA11y(onClose);
  const [file, setFile] = useState<File | null>(null);
  const [version, setVersion] = useState('1.0.0');
  const [projectId, setProjectId] = useState('');
  const [artifact, setArtifact] = useState<DomainArtifact | null>(null);
  const [validation, setValidation] = useState<DomainValidation | null>(null);
  const [result, setResult] = useState<Record<string, unknown> | null>(null);
  const [busy, setBusy] = useState<'idle' | 'validating' | 'installing' | 'done'>('idle');
  const [error, setError] = useState('');
  const [phase, setPhase] = useState<'pick' | 'validated' | 'installed'>('pick');
  const idempotencyRef = useRef<string>('');

  const pickFile = (next: File | null) => {
    setFile(next);
    setProjectId('');
    setArtifact(null);
    setValidation(null);
    setResult(null);
    setError('');
    setPhase('pick');
    setBusy('idle');
    idempotencyRef.current = newKey();
  };

  const validateOnly = async () => {
    if (!file) {
      setError('请选择领域包 zip 文件');
      return;
    }
    if (!version.trim()) {
      setError('请填写 release 版本号（如 1.0.0）');
      return;
    }
    setBusy('validating');
    setError('');
    try {
      let pid = projectId;
      if (!pid) {
        const project = await api.createDomainProject({
          name: `${file.name.replace(/\.zip$/i, '') || '上传领域包'}（上传安装）`,
          source_ref: { kind: 'upload', filename: file.name },
        });
        pid = project.id;
        setProjectId(pid);
      }
      let uploaded = artifact;
      if (!uploaded) {
        uploaded = await api.submitDomainArtifact(pid, file, idempotencyRef.current || newKey());
        setArtifact(uploaded);
      }
      const report = await api.validateDomainArtifact(pid, uploaded.artifact_seq);
      setValidation(report);
      setPhase('validated');
      await onInstalled?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy('idle');
    }
  };

  const approveAndInstall = async () => {
    if (!projectId || !artifact || !validation) return;
    if (!validation.ok) return;
    if (!version.trim()) {
      setError('请填写 release 版本号');
      return;
    }
    setBusy('installing');
    setError('');
    try {
      await api.reviewDomainProject(projectId, {
        artifact_seq: artifact.artifact_seq,
        decision: 'approve',
        comment: '安装向导批准（ADMIN）',
      });
      await api.createDomainRelease(projectId, version.trim(), artifact.artifact_seq);
      const installed = await api.installDomainRelease(projectId, version.trim());
      setResult(installed);
      setPhase('installed');
      setBusy('done');
      await onInstalled?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      setBusy('idle');
    }
  };

  const downloadReport = () => {
    const payload = {
      project_id: projectId,
      artifact,
      validation,
      exported_at: new Date().toISOString(),
      note: 'P0 只做契约校验（installable / fix）；不含 T1–T6 gate',
    };
    const blob = new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `validation-${projectId || 'report'}.json`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const mcpSync = result?.mcp_sync as Record<string, unknown> | undefined;

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div
        className="modal domain-install-modal"
        role="dialog"
        aria-modal="true"
        aria-label="安装领域包"
        tabIndex={-1}
        ref={dialogRef}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="modal-head">
          <h3>安装领域包</h3>
          <button type="button" className="btn link" onClick={onClose} aria-label="关闭">×</button>
        </div>
        <p className="domain-install-hint">
          上传 zip 自动创建 import 项目并走同一安装链路；P0 只做契约校验（installable / fix），
          不提供 T1–T6 gate。可只校验不安装，失败可下载报告。
        </p>

        <div className="domain-install-form">
          <label className="field">
            <span>领域包 zip</span>
            <input
              type="file"
              accept=".zip,application/zip"
              onChange={(e) => pickFile(e.target.files?.[0] ?? null)}
              disabled={busy !== 'idle'}
            />
          </label>
          <label className="field domain-install-version">
            <span>release 版本</span>
            <input
              type="text"
              value={version}
              onChange={(e) => setVersion(e.target.value)}
              placeholder="1.0.0"
              disabled={busy === 'validating' || busy === 'installing' || phase === 'installed'}
            />
          </label>
          <div className="domain-install-actions">
            <button
              type="button"
              className="btn primary"
              onClick={() => void validateOnly()}
              disabled={!file || busy !== 'idle' || phase === 'installed'}
            >
              {busy === 'validating' ? '校验中…' : phase === 'pick' ? '上传并校验' : '重新校验'}
            </button>
            {phase === 'validated' && validation?.ok && (
              <button
                type="button"
                className="btn"
                onClick={() => void approveAndInstall()}
                disabled={busy !== 'idle'}
              >
                {busy === 'installing' ? '安装中…' : '批准并安装'}
              </button>
            )}
          </div>
        </div>

        {error && <div className="domain-install-error" role="alert">{error}</div>}

        {validation && (
          <section className="domain-install-report" aria-label="契约校验报告">
            <h4>
              校验报告：
              <span className={`badge ${validation.ok ? 'domain-badge-ok' : 'domain-badge-fix'}`}>
                {validation.status}
              </span>
            </h4>
            <p className="domain-muted">
              产物 #{validation.artifact_seq} · 包名 {validation.package_name || '—'} · checksum{' '}
              <code>{validation.checksum || '—'}</code> · 校验人 {validation.validated_by}
            </p>
            <ul className="domain-check-list">
              {validation.checks.map((check) => (
                <li key={check.name} className={check.ok ? 'is-ok' : 'is-bad'}>
                  <b>{check.ok ? '✓' : '✗'} {check.name}</b>
                  {check.detail ? <span>：{check.detail}</span> : null}
                </li>
              ))}
            </ul>
            {validation.errors.length > 0 && (
              <div className="domain-fix-box">
                <b>需要修复：</b>
                <ul>
                  {validation.errors.map((item) => <li key={item}>{item}</li>)}
                  {validation.fixes.map((item) => <li key={`fix-${item}`}>fix：{item}</li>)}
                </ul>
              </div>
            )}
            <div className="domain-install-actions">
              <button type="button" className="btn secondary" onClick={downloadReport}>下载报告</button>
              {phase === 'validated' && !validation.ok && (
                <span className="domain-muted">可只校验不安装：修复后重新上传。</span>
              )}
            </div>
          </section>
        )}

        {phase === 'installed' && result && (
          <section className="domain-install-success" aria-label="安装结果">
            <h4>安装成功：{String(result.release_version || result.version || version)}</h4>
            <dl className="domain-kv">
              <dt>包名</dt><dd>{String(result.name || '—')}</dd>
              <dt>版本</dt><dd>{String(result.release_version || version)}</dd>
              <dt>checksum</dt><dd><code>{String(result.checksum || '—')}</code></dd>
              <dt>backup_id</dt><dd>{String(result.backup_id || '（首次安装无备份）')}</dd>
              <dt>MCP 同步</dt>
              <dd>{mcpSync?.synced ? '已同步' : `未同步${mcpSync?.error ? `：${String(mcpSync.error)}` : ''}`}</dd>
            </dl>
            <p className="domain-muted">已写入安装记录与审计；P1 的更新 / 任意版本回滚 / 卸载 / 版本对比可在「领域」中操作。</p>
          </section>
        )}

        <div className="modal-actions">
          <button type="button" className="btn secondary" onClick={onClose}>
            {phase === 'installed' ? '完成' : '关闭'}
          </button>
        </div>
      </div>
    </div>
  );
}
