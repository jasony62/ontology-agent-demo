export interface ValueOrUnknownProps {
  value: unknown;
  /** 显式未知（接口失败 / 未提供）；优先于 value */
  unknown?: boolean;
  /** 空值兜底（null/undefined 一律未知，不显示 0） */
  emptyText?: string;
  unknownText?: string;
  tooltip?: string;
  className?: string;
}

/**
 * 有值 / 无 / 未知三态统一呈现（#637）。
 * 未知绝不显示 0：null / undefined / 显式 unknown 都显示「—」并带 title。
 */
export default function ValueOrUnknown({
  value,
  unknown = false,
  emptyText,
  unknownText = '—',
  tooltip = '未知（接口未提供或读取失败）',
  className,
}: ValueOrUnknownProps) {
  if (unknown || value === null || value === undefined) {
    return (
      <span
        className={`value-or-unknown is-unknown${className ? ` ${className}` : ''}`}
        data-state="unknown"
        title={tooltip}
      >
        {unknownText}
      </span>
    );
  }
  if (value === '') {
    return (
      <span
        className={`value-or-unknown is-empty${className ? ` ${className}` : ''}`}
        data-state="empty"
        title={emptyText || '暂无'}
      >
        {emptyText || '—'}
      </span>
    );
  }
  return (
    <span className={`value-or-unknown is-value${className ? ` ${className}` : ''}`} data-state="value">
      {String(value)}
    </span>
  );
}
