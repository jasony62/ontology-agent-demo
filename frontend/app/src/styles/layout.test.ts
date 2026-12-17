import { existsSync, readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';

/**
 * 1280 双栏布局的结构守卫（#516 / #517）。
 *
 * jsdom 不算几何，真正的「不越界」仍靠 `scripts/check-layout-1280.js` 在浏览器里量；
 * 这里守住的是那两个最容易挂错的**结构前提**：
 *  - 工具栏容器查询必须挂在画布列（graph-canvas），不能挂回整块工作区；
 *  - 页头动作的收口阈值必须在 1366，不能退回 1200。
 * 结构挂对了，几何修复才有生效的可能；挂错了截图看起来也可能「好像好了」。
 */
function readCss(relative: string): string {
  const candidates = [
    resolve(process.cwd(), relative),
    resolve(process.cwd(), 'frontend/app', relative),
  ];
  const cssPath = candidates.find((path) => existsSync(path)) ?? candidates[0];
  return readFileSync(cssPath, 'utf8');
}

const indexCss = readCss('src/styles/index.css');
const layoutCss = readCss('src/styles/workspace-layout.css');

function containerBlock(css: string, name: string, width: number): string {
  const pattern = new RegExp(
    `@container ${name} \\(max-width: ${width}px\\) \\{([\\s\\S]*?)\\n\\}`,
  );
  return css.match(pattern)?.[1] ?? '';
}

describe('图谱工具栏容器查询挂载点（#516）', () => {
  it('容器挂在画布列上，而不是整块工作区', () => {
    expect(indexCss).toMatch(
      /\.workspace-graph \.graph-col \{[^}]*container-name: graph-canvas/,
    );
    expect(indexCss).toContain('@container graph-canvas (max-width: 920px)');
  });

  it('graph-pane 900 只负责上下堆叠，不再隐藏工具栏按钮', () => {
    const block = containerBlock(indexCss, 'graph-pane', 900);
    expect(block).toContain('flex-direction: column');
    expect(block).not.toContain('.graph-more');
    expect(block).not.toContain('.graph-index-toggle');
  });

  it('工具栏有不越界兜底', () => {
    expect(indexCss).toMatch(/\.graph-toolbar \{[^}]*max-width: 100%/);
    expect(indexCss).toMatch(/\.graph-toolbar > \* \{[^}]*min-width: 0/);
  });

  it('侧栏滚动条常驻、概览标题吸顶', () => {
    expect(layoutCss).toMatch(
      /\.workspace-graph \.graph-side \{[^}]*scrollbar-gutter: stable/,
    );
    expect(indexCss).toMatch(
      /\.graph-overview h2 \{[^}]*position: sticky/,
    );
  });
});

describe('页头收口阈值（#517）', () => {
  it('页头动作在 1366 收进「更多」', () => {
    const block = indexCss.match(
      /@media \(max-width: 1366px\) \{([\s\S]*?)\n\}/,
    )?.[1] ?? '';
    expect(block).toContain('.header-actions');
    expect(block).toContain('.header-more');
  });

  it('1200 档不再承担页头动作收纳', () => {
    const block = indexCss.match(
      /@media \(max-width: 1200px\) \{([\s\S]*?)\n\}/,
    )?.[1] ?? '';
    expect(block).not.toContain('.header-actions');
  });
});

describe('五对象首屏与呈现层守卫（#639 / #640 / #641）', () => {
  it('滚动页子项不被压缩，Tabs 有最小高度', () => {
    expect(indexCss).toMatch(/\.app-main--scroll > \* \{[^}]*flex: 0 0 auto/);
    expect(indexCss).toMatch(/\.view-tabs \{[^}]*flex: none;[^}]*min-height: 38px/);
  });

  it('概览能力地图固定表格布局，待办为 44px 状态条', () => {
    expect(indexCss).toMatch(/\.home-map-table \{[^}]*table-layout: fixed/);
    expect(indexCss).toMatch(/\.home-status \{[^}]*min-height: 44px/);
  });

  it('质量闸门「已接入」用中性灰，不冒充绿色通过', () => {
    const block = indexCss.match(/\.quality-gate-status\.is-verified \{([^}]*)\}/)?.[1] ?? '';
    expect(block).toContain('var(--heading)');
    expect(block).not.toContain('var(--success)');
  });
});
