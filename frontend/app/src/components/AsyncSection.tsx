import type { ReactNode } from 'react';

export interface AsyncSectionProps {
  loading?: boolean;
  error?: ReactNode;
  empty?: boolean;
  unknown?: boolean;
  onRetry?: () => void;
  loadingText?: string;
  emptyText?: string;
  errorText?: string;
  unknownText?: string;
  retryLabel?: string;
  className?: string;
  children?: ReactNode;
}

/**
 * 四态区段容器（#637）：加载 / 空 / 错 / 未知分别可区分，错误可重试。
 * 状态判定由调用方按后端事实传入，组件不自行猜测。
 */
export default function AsyncSection({
  loading = false,
  error = null,
  empty = false,
  unknown = false,
  onRetry,
  loadingText = '正在读取…',
  emptyText = '暂无内容',
  errorText,
  unknownText = '状态未知',
  retryLabel = '重试',
  className,
  children,
}: AsyncSectionProps) {
  let state: 'loading' | 'error' | 'unknown' | 'empty' | 'ready' = 'ready';
  if (loading) state = 'loading';
  else if (error) state = 'error';
  else if (unknown) state = 'unknown';
  else if (empty) state = 'empty';

  return (
    <div className={`async-section${className ? ` ${className}` : ''}`} data-state={state}>
      {state === 'loading' && <p className="async-section-state" role="status">{loadingText}</p>}
      {state === 'error' && (
        <div className="async-section-state async-section-error" role="alert">
          <span>{errorText ?? (typeof error === 'string' ? error : '读取失败')}</span>
          {onRetry && (
            <button type="button" className="btn link" onClick={onRetry}>
              {retryLabel}
            </button>
          )}
        </div>
      )}
      {state === 'unknown' && (
        <p className="async-section-state async-section-unknown" role="status">{unknownText}</p>
      )}
      {state === 'empty' && (
        <p className="async-section-state async-section-empty" role="status">{emptyText}</p>
      )}
      {state === 'ready' && children}
    </div>
  );
}
