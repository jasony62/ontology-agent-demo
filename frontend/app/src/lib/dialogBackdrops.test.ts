import { existsSync, readFileSync, readdirSync, statSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { describe, expect, it } from 'vitest';

/**
 * #700：全站弹窗改为主动关闭（× / 取消 / Esc）。
 *
 * jsdom 行为用例覆盖关键入口；这里再从源码层守住两条容易回退的结构：
 *  - 任何 `*backdrop*` 容器都不能再绑定点击 / mousedown 关闭回调；
 *  - 开发规范等标题行统一用 `.modal-header`，不再误写无样式的 `.modal-head`。
 */
function collectTsx(dir: string): string[] {
  const files: string[] = [];
  for (const entry of readdirSync(dir)) {
    const path = join(dir, entry);
    if (statSync(path).isDirectory()) {
      files.push(...collectTsx(path));
    } else if (path.endsWith('.tsx') && !path.includes('.test.')) {
      files.push(path);
    }
  }
  return files;
}

const srcRoot = existsSync(resolve(process.cwd(), 'src'))
  ? resolve(process.cwd(), 'src')
  : resolve(process.cwd(), 'frontend/app/src');
const tsxFiles = collectTsx(srcRoot);
const indexCss = readFileSync(join(srcRoot, 'styles/index.css'), 'utf8');

describe('弹窗遮罩与标题行结构守卫（#700）', () => {
  it('所有弹窗遮罩都不再绑定 onClick / onMouseDown 关闭回调', () => {
    const offenders: string[] = [];
    for (const file of tsxFiles) {
      const text = readFileSync(file, 'utf8');
      const backdropTags = text.match(
        /<div\b[^>]*className=(?:"[^"]*backdrop[^"]*"|\{[^}]*backdrop[^}]*\})[^>]*>/g,
      ) ?? [];
      for (const tag of backdropTags) {
        if (/\bonClick=|\bonMouseDown=/.test(tag)) {
          offenders.push(`${file}: ${tag.slice(0, 140)}`);
        }
      }
    }
    expect(offenders).toEqual([]);
  });

  it('标题行统一用 .modal-header，样式表补了 h3 字号与颜色', () => {
    expect(indexCss).toMatch(/\.modal-header h3 \{[^}]*font-size: 16px[^}]*color: #33455f/);
    for (const file of tsxFiles) {
      expect(readFileSync(file, 'utf8')).not.toContain('className="modal-head"');
    }
  });
});
