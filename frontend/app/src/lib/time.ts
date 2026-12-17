/**
 * 统一时间展示（#250 R5）：后端 ISO（UTC，带 +00:00）→ 浏览器本地时间。
 *
 * 只改展示，不改存储；输出 `YYYY-MM-DD HH:mm:ss`，不带时区后缀。
 * 无法解析时原样返回，避免把后端新格式静默显示成空白。
 */
/**
 * 相对时间（#648 P1-5）：今天 HH:mm / 昨天 HH:mm / N 天前 / M月D日 HH:mm / YYYY-MM-DD HH:mm。
 * 按本地日历日计算，避免跨午夜时差把「昨天」算成「今天」。
 */
export function formatRelativeTime(value?: string | null, now: number = Date.now()): string {
  const text = String(value ?? '').trim();
  if (!text) return '—';
  const date = new Date(text);
  if (Number.isNaN(date.getTime())) return text;
  const pad = (part: number) => String(part).padStart(2, '0');
  const hm = `${pad(date.getHours())}:${pad(date.getMinutes())}`;
  const nowDate = new Date(now);
  const dayNumber = (d: Date) => Date.UTC(d.getFullYear(), d.getMonth(), d.getDate()) / 86_400_000;
  const dayDiff = Math.round(dayNumber(nowDate) - dayNumber(date));
  if (dayDiff === 0) return `今天 ${hm}`;
  if (dayDiff === 1) return `昨天 ${hm}`;
  if (dayDiff > 1 && dayDiff < 7) return `${dayDiff} 天前`;
  if (date.getFullYear() === nowDate.getFullYear()) {
    return `${date.getMonth() + 1}月${date.getDate()}日 ${hm}`;
  }
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${hm}`;
}

export function formatLocalTime(value?: string | null): string {
  const text = String(value ?? '').trim();
  if (!text) return '—';
  const date = new Date(text);
  if (Number.isNaN(date.getTime())) return text;
  const pad = (part: number) => String(part).padStart(2, '0');
  return [
    `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`,
    `${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`,
  ].join(' ');
}
