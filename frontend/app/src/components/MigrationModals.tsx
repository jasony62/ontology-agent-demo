import { useState } from 'react';
import { api, ApiError } from '../api/client';
import type { MigrationBundleOptions, MigrationBundleReport } from '../api/client';
import { useDialogA11y } from '../lib/useDialogA11y';

/** 业务语言标签：界面不出现路径 / 字段名 / 校验码。 */
const NOT_INCLUDED_LABELS: Record<string, string> = {
  'metrics.jsonl': '指标记录',
  'runs/': '回归记录',
};

function kindLabel(kind?: string): string {
  if (kind === 'domain-bundle') return '已安装领域包迁移包';
  if (kind === 'imported-workspace-bundle') return '导入本体迁移包';
  return '迁移包';
}

function notIncludedText(values?: string[]): string {
  if (!values || values.length === 0) return '全部可选项已包含';
  return values.map((item) => NOT_INCLUDED_LABELS[item] || '其它可选项').join('、');
}

function assetLines(assets?: Record<string, unknown>): string[] {
  if (!assets) return [];
  const num = (value: unknown) => (typeof value === 'number' && Number.isFinite(value) ? value : 0);
  return [
    `题目 ${num(assets.cq_cases)} 道`,
    `题目变更记录 ${num(assets.cq_audit_lines)} 条`,
    `出题要求 ${num(assets.cq_requirements)} 条`,
    `资料抽取条目 ${num(assets.extraction_drafts)} 条`,
    `改进建议 ${num(assets.proposals)} 条`,
    `训练记录 ${num(assets.training_log_lines)} 条`,
    `指标记录 ${num(assets.metrics_lines)} 条`,
    `回归记录 ${num(assets.runs)} 份`,
  ];
}

const BUNDLE_ERROR_TEXT: Record<string, { message: string; fix: string }> = {
  BUNDLE_SCHEMA_INVALID: {
    message: '迁移包格式不兼容或缺少必要内容，无法导入。',
    fix: '请在兼容版本环境重新导出迁移包。',
  },
  BUNDLE_CHECKSUM_MISMATCH: {
    message: '迁移包内容校验不一致，文件可能已损坏。',
    fix: '迁移包可能已损坏，请在源环境重新导出后重试。',
  },
  BUNDLE_UNSAFE: {
    message: '迁移包包含不安全的文件或体积超限，已拒绝处理。',
    fix: '请从源环境重新导出，不要手工改动迁移包。',
  },
  BUNDLE_CONFLICT: {
    message: '目标环境已存在同名对象，需要确认覆盖。',
    fix: '请勾选确认覆盖（覆盖前会自动备份旧对象），或先卸载 / 删除同名对象。',
  },
  BUNDLE_PACKAGE_CONTRACT_FAILED: {
    message: '迁移包内的领域包未通过契约检查，无法安装。',
    fix: '请按源环境的校验结果修正领域包后重新导出迁移包。',
  },
  BUNDLE_META_INVALID: {
    message: '导入本体的身份信息与本体文件不一致，无法还原。',
    fix: '请在源环境重新导出迁移包。',
  },
};

function errorMessage(error: unknown): { message: string; fix: string } {
  if (error instanceof ApiError) {
    const detail = (error.detail && typeof error.detail === 'object')
      ? (error.detail as { code?: string; message?: string; fix?: string })
      : null;
    const friendly = detail?.code ? BUNDLE_ERROR_TEXT[detail.code] : undefined;
    if (friendly) return { ...friendly };
    return {
      message: detail?.message || error.message,
      fix: typeof detail?.fix === 'string' ? detail.fix : '',
    };
  }
  return { message: error instanceof Error ? error.message : String(error), fix: '' };
}

export interface BundleExportModalProps {
  kind: 'domain-bundle' | 'imported-workspace-bundle';
  name: string;
  displayName?: string;
  onClose: () => void;
}

/** #770：导出完整迁移包弹窗：资产清单（必含 / 可选）+ 指标 / 回归裁剪 + 还原形态与不包含项。 */
export function BundleExportModal({ kind, name, displayName, onClose }: BundleExportModalProps) {
  const dialogRef = useDialogA11y(onClose);
  const [options, setOptions] = useState<MigrationBundleOptions>({ include_metrics: true, include_runs: true });
  const isDomain = kind === 'domain-bundle';
  const url = isDomain
    ? api.domainBundleExportUrl(name, options)
    : api.workspaceBundleExportUrl(name, options);
  const label = displayName || name;

  return (
    <div className="modal-backdrop" role="presentation">
      <div
        className="modal migration-modal"
        role="dialog"
        aria-modal="true"
        aria-label="导出完整迁移包"
        tabIndex={-1}
        ref={dialogRef}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="modal-header">
          <h3>导出完整迁移包</h3>
          <button type="button" className="btn link" onClick={onClose} aria-label="关闭">×</button>
        </div>
        <p className="domain-install-hint">
          {isDomain
            ? `把「${label}」的领域包与工作区业务资产打成一个迁移包，换环境后可一次还原。`
            : `把「${label}」的导入本体与逐步积累的业务资产打成一个迁移包，换环境后可一次还原。`}
        </p>

        <section className="migration-block" aria-label="迁移包资产清单">
          <h4>资产清单</h4>
          <ul className="domain-check-list">
            <li className="is-ok">
              <b>必含 · 本体与包体</b>
              <span>
                {isDomain
                  ? '本体文件、资料原件与台账、规则、形状、配置、说明与包代码'
                  : '导入的本体文件与导入记录（不含资料区）'}
              </span>
            </li>
            <li className="is-ok">
              <b>必含 · 业务资产</b>
              <span>题目与变更记录、出题配置与要求、资料抽取条目、改进建议与提示词、训练记录、回归记录</span>
            </li>
            <li>
              <b>可选 · 可裁剪</b>
              <span>指标记录、回归记录（在下方勾选，取消后可不带）</span>
            </li>
          </ul>
        </section>

        <section className="migration-block" aria-label="导出可选项">
          <h4>导出可选项</h4>
          <div className="migration-options">
            <label>
              <input
                type="checkbox"
                checked={options.include_metrics}
                onChange={(e) => setOptions((prev) => ({ ...prev, include_metrics: e.target.checked }))}
              />
              包含指标记录
            </label>
            <label>
              <input
                type="checkbox"
                checked={options.include_runs}
                onChange={(e) => setOptions((prev) => ({ ...prev, include_runs: e.target.checked }))}
              />
              包含回归记录
            </label>
          </div>
          <p className="domain-muted">取消勾选的可选项不会静默丢失：迁移包会如实记录，导入报告会标明「未包含」。</p>
        </section>

        <section className="migration-block" aria-label="不包含项与还原形态">
          <h4>不包含项与还原形态</h4>
          <p className="domain-muted">
            不包含：开发项目历史、账号与令牌、全局审计、上传文件、候选产物、当前工作区指针；一次只迁移一个业务载体。
          </p>
          <p className="domain-muted">
            还原形态：
            {isDomain
              ? '目标环境还原为已安装领域包，并成为当前生效领域（不保留源环境发布历史）。'
              : '目标环境还原为「导入本体」列表中的一条，不自动切换当前工作区；导入的本体没有资料区，需要连资料迁移请先转为领域包项目。'}
          </p>
        </section>

        <div className="modal-actions">
          <a
            className="btn primary"
            href={url}
            download
            data-testid="migration-export-download"
          >
            下载完整迁移包
          </a>
          <button type="button" className="btn secondary" onClick={onClose}>关闭</button>
        </div>
      </div>
    </div>
  );
}

export interface BundleImportModalProps {
  onClose: () => void;
  onImported?: (report: MigrationBundleReport) => void | Promise<void>;
}

/** #770：导入完整迁移包弹窗：选择迁移包 → 预检与确认（自动识别类型 / 冲突）→ 还原并生效。 */
export function BundleImportModal({ onClose, onImported }: BundleImportModalProps) {
  const [file, setFile] = useState<File | null>(null);
  const [step, setStep] = useState<'pick' | 'confirm' | 'done'>('pick');
  const [preview, setPreview] = useState<MigrationBundleReport | null>(null);
  const [result, setResult] = useState<MigrationBundleReport | null>(null);
  const [confirmOverwrite, setConfirmOverwrite] = useState(false);
  const [busy, setBusy] = useState<'' | 'preflight' | 'import'>('');
  const [error, setError] = useState('');
  const [errorFix, setErrorFix] = useState('');
  const dialogRef = useDialogA11y(() => { if (busy === '') onClose(); });

  const pickFile = (next: File | null) => {
    setFile(next);
    setPreview(null);
    setResult(null);
    setStep('pick');
    setConfirmOverwrite(false);
    setError('');
    setErrorFix('');
  };

  const runPreflight = async () => {
    if (!file) {
      setError('请选择迁移包 zip 文件');
      setErrorFix('');
      return;
    }
    setBusy('preflight');
    setError('');
    setErrorFix('');
    try {
      const report = await api.preflightImportBundle(file);
      setPreview(report);
      setConfirmOverwrite(false);
      setStep('confirm');
    } catch (e) {
      const info = errorMessage(e);
      setError(info.message);
      setErrorFix(info.fix);
    } finally {
      setBusy('');
    }
  };

  const runImport = async () => {
    if (!file) return;
    setBusy('import');
    setError('');
    setErrorFix('');
    try {
      const report = await api.importBundle(file, confirmOverwrite);
      setResult(report);
      setStep('done');
      await onImported?.(report);
    } catch (e) {
      const info = errorMessage(e);
      setError(info.message);
      setErrorFix(info.fix);
    } finally {
      setBusy('');
    }
  };

  const conflict = preview?.conflict;
  const hasConflict = Boolean(conflict?.exists);
  const targetName = preview?.display_name || preview?.package_name || preview?.workspace_id || preview?.id || '';
  const isDomain = preview?.kind === 'domain-bundle';

  return (
    <div className="modal-backdrop" role="presentation">
      <div
        className="modal migration-modal"
        role="dialog"
        aria-modal="true"
        aria-label="导入完整迁移包"
        tabIndex={-1}
        ref={dialogRef}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="modal-header">
          <h3>导入完整迁移包</h3>
          <button
            type="button"
            className="btn link"
            onClick={onClose}
            disabled={busy !== ''}
            aria-label="关闭"
          >×</button>
        </div>
        <p className="domain-install-hint">
          整包还原一个业务载体及其全部业务资产；会自动识别迁移包类型，先预检再确认还原。
        </p>

        <ol className="migration-steps" aria-label="导入步骤">
          <li className={step === 'pick' ? 'is-active' : 'is-done'}>1 选择迁移包</li>
          <li className={step === 'confirm' ? 'is-active' : step === 'done' ? 'is-done' : ''}>2 预检与确认</li>
          <li className={step === 'done' ? 'is-active' : ''}>3 还原并生效</li>
        </ol>

        {error && (
          <div className="domain-install-error" role="alert">
            <div>{error}</div>
            {errorFix && <div className="migration-fix">处理建议：{errorFix}</div>}
          </div>
        )}

        {step === 'pick' && (
          <section className="migration-block" aria-label="选择迁移包">
            <label className="field">
              <span>迁移包 zip</span>
              <input
                type="file"
                accept=".zip,application/zip"
                aria-label="选择迁移包 zip"
                onChange={(e) => pickFile(e.target.files?.[0] ?? null)}
                disabled={busy !== ''}
              />
            </label>
            <p className="domain-muted">
              支持「已安装领域包」与「导入本体」两类迁移包；不要解压或手工改动其中的文件。
            </p>
            <div className="domain-install-actions">
              <button
                type="button"
                className="btn primary"
                onClick={() => void runPreflight()}
                disabled={!file || busy !== ''}
              >
                {busy === 'preflight' ? '预检中…' : '下一步：预检'}
              </button>
            </div>
          </section>
        )}

        {step === 'confirm' && preview && (
          <>
            <section className="migration-block" aria-label="预检报告">
              <h4>
                预检通过：
                <span className="badge domain-badge-ok">{kindLabel(preview.kind)}</span>
              </h4>
              <dl className="domain-kv">
                <dt>导入对象</dt><dd>{targetName || nameOrDash(preview)}</dd>
                <dt>还原文件数</dt><dd>{Number(preview.workspace_files || 0) + Number(preview.package_files || 0)}</dd>
                <dt>未包含的可选项</dt><dd>{notIncludedText(preview.not_included)}</dd>
              </dl>
              <div className="migration-asset-lines">
                {assetLines(preview.assets).map((line) => (
                  <span key={line} className="badge">{line}</span>
                ))}
              </div>
              <p className="domain-muted">
                还原形态：
                {isDomain
                  ? '还原为已安装领域包，并成为当前生效领域。'
                  : '还原为「导入本体」列表中的一条，不自动切换当前工作区；导入的本体没有资料区。'}
              </p>
            </section>

            {hasConflict && (
              <div className="domain-warning-inline migration-conflict" role="alert">
                <b>同名对象已存在：</b>{conflict?.message}
                <label className="migration-overwrite">
                  <input
                    type="checkbox"
                    checked={confirmOverwrite}
                    onChange={(e) => setConfirmOverwrite(e.target.checked)}
                    disabled={busy !== ''}
                  />
                  确认覆盖同名对象（覆盖前会自动备份旧对象）
                </label>
              </div>
            )}

            <div className="modal-actions">
              <button
                type="button"
                className="btn primary"
                onClick={() => void runImport()}
                disabled={busy !== '' || (hasConflict && !confirmOverwrite)}
              >
                {busy === 'import' ? '还原中…' : '还原并生效'}
              </button>
              <button
                type="button"
                className="btn secondary"
                onClick={() => { setStep('pick'); setPreview(null); setConfirmOverwrite(false); setError(''); setErrorFix(''); }}
                disabled={busy !== ''}
              >
                重新选择
              </button>
            </div>
          </>
        )}

        {step === 'done' && result && (
          <>
            <section className="migration-block domain-install-success" aria-label="导入结果">
              <h4>导入完成：{kindLabel(result.kind)}</h4>
              <dl className="domain-kv">
                <dt>导入对象</dt><dd>{result.display_name || result.package_name || result.workspace_id || result.id || '—'}</dd>
                <dt>还原文件数</dt><dd>{Number(result.restored_files || 0)}</dd>
                <dt>未包含的可选项</dt><dd>{notIncludedText(result.not_included)}</dd>
                <dt>生效状态</dt>
                <dd>
                  {result.kind === 'domain-bundle'
                    ? '已安装并成为当前生效领域'
                    : '已还原到「导入本体」列表，未自动切换当前工作区'}
                </dd>
              </dl>
              <div className="migration-asset-lines">
                {assetLines(result.assets).map((line) => (
                  <span key={line} className="badge">{line}</span>
                ))}
              </div>
              {result.overwritten && <p className="domain-muted">已覆盖目标环境的同名对象，旧对象已在备份目录保留。</p>}
            </section>
            <div className="modal-actions">
              <button type="button" className="btn primary" onClick={onClose}>完成</button>
            </div>
          </>
        )}

        {step !== 'done' && (
          <div className="modal-actions">
            <button type="button" className="btn secondary" onClick={onClose} disabled={busy !== ''}>取消</button>
          </div>
        )}
      </div>
    </div>
  );
}

function nameOrDash(report: MigrationBundleReport): string {
  return report.name || report.package_name || report.workspace_id || '—';
}
