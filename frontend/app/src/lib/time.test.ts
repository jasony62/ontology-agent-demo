import { describe, expect, it } from 'vitest';
import { formatLocalTime, formatRelativeTime } from './time';

function localParts(iso: string): string {
  const date = new Date(iso);
  const pad = (part: number) => String(part).padStart(2, '0');
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`;
}

describe('formatLocalTime（#250 R5）', () => {
  it('把 UTC ISO 串转成本地时间且不带时区后缀', () => {
    const iso = '2026-11-15T00:01:00+00:00';
    const shown = formatLocalTime(iso);
    expect(shown).toBe(localParts(iso));
    expect(shown).not.toContain('T');
    expect(shown).not.toContain('+');
    expect(shown).toMatch(/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$/);
  });

  it('空值与无法解析的值不会变成空白', () => {
    expect(formatLocalTime('')).toBe('—');
    expect(formatLocalTime(null)).toBe('—');
    expect(formatLocalTime(undefined)).toBe('—');
    expect(formatLocalTime('不是时间')).toBe('不是时间');
  });
});

describe('formatRelativeTime（#648 P1-5）', () => {
  const now = new Date(2026, 11, 17, 12, 0, 0).getTime();

  it('按本地日历日输出今天 / 昨天 / N 天前 / 月日 / 跨年', () => {
    expect(formatRelativeTime(new Date(2026, 11, 17, 8, 12, 0).toISOString(), now)).toBe('今天 08:12');
    expect(formatRelativeTime(new Date(2026, 11, 16, 8, 12, 0).toISOString(), now)).toBe('昨天 08:12');
    expect(formatRelativeTime(new Date(2026, 11, 14, 9, 5, 0).toISOString(), now)).toBe('3 天前');
    expect(formatRelativeTime(new Date(2026, 11, 1, 9, 5, 0).toISOString(), now)).toBe('12月1日 09:05');
    expect(formatRelativeTime(new Date(2025, 11, 31, 23, 5, 0).toISOString(), now)).toBe('2025-12-31 23:05');
  });

  it('空值与非法值有诚实回退', () => {
    expect(formatRelativeTime('', now)).toBe('—');
    expect(formatRelativeTime(null, now)).toBe('—');
    expect(formatRelativeTime('不是时间', now)).toBe('不是时间');
  });
});
