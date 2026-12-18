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

describe('图谱工具栏容器查询挂载点（#516 / #670）', () => {
  it('容器挂在画布列上，而不是整块工作区', () => {
    expect(indexCss).toMatch(
      /\.workspace-graph \.graph-col \{[^}]*container-name: graph-canvas/,
    );
    expect(indexCss).toContain('@container graph-canvas (max-width: 1120px)');
    expect(indexCss).toContain('@container graph-canvas (max-width: 980px)');
    expect(indexCss).toContain('@container graph-canvas (max-width: 820px)');
    expect(indexCss).toContain('@container graph-canvas (max-width: 520px)');
  });

  it('#670 搜索组有下限、非搜索项不压缩，不再按视口 1200 隐藏图谱控件', () => {
    expect(indexCss).toMatch(/\.graph-toolbar > :not\(\.graph-tool-group-search\) \{[^}]*flex: 0 0 auto/);
    expect(indexCss).toMatch(/\.graph-toolbar > \.graph-tool-group-search \{[^}]*flex: 1 1 200px[^}]*min-width: 160px/);
    expect(indexCss).toMatch(/\.graph-search \{[^}]*width: 100%[^}]*min-width: 0/);
    expect(indexCss).not.toMatch(/@media \(max-width: 1200px\) \{[^}]*\.graph-zoom-btns/);
  });

  it('#670 页面动作 / 缩放分档收进「更多」，窄屏触控 44px', () => {
    const actions = containerBlock(indexCss, 'graph-canvas', 1120);
    expect(actions).toContain('.graph-tool-group-page-actions');
    expect(actions).toContain('.graph-more');
    const zoom = containerBlock(indexCss, 'graph-canvas', 820);
    expect(zoom).toContain('.graph-tool-group-zoom');
  });

  it('#670 折行不改变 DOM 顺序（Tab 顺序一致），「更多」面板在折行后左对齐不越界', () => {
    const wrap = containerBlock(indexCss, 'graph-canvas', 980);
    expect(wrap).toContain('flex-wrap: wrap');
    expect(wrap).toContain('left: 0; right: auto');
    expect(indexCss).not.toMatch(/\.graph-toolbar[^{]*\{[^}]*\border:/);
    // #670 G5：「更多」只列出当前真正收起的入口，避免与可见入口 / 右栏 tab 重复
    expect(indexCss).toMatch(/@container graph-canvas \(min-width: 821px\)[\s\S]*?\.graph-more-zoom \{ display: none; \}/);
    expect(indexCss).toMatch(/@container graph-pane \(min-width: 901px\)[\s\S]*?\.graph-more-index \{ display: none; \}/);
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

/** 取出指定断点的全部媒体块并拼接（同名断点可能有多个）。 */
function mediaBlocks(css: string, width: number): string {
  const pattern = new RegExp(
    `@media \\(max-width: ${width}px\\) \\{([\\s\\S]*?)\\n\\}`,
    'g',
  );
  const parts: string[] = [];
  let match: RegExpExecArray | null;
  while ((match = pattern.exec(css)) !== null) parts.push(match[1]);
  return parts.join('\n');
}

describe('全量检查整改结构守卫（#652 / #653 / #654）', () => {
  it('#653 A-1 宽屏隐藏「更多」内导航，≤900px 显示并满足 44px 触控高度', () => {
    expect(indexCss).toMatch(
      /\.overflow-panel \.menu-nav-label,\s*\.overflow-panel \.menu-nav-item \{ display: none; \}/,
    );
    expect(indexCss).toMatch(
      /\.overflow-panel \.overflow-group-label\.menu-nav-first \{[^}]*border-top: 0/,
    );
    const narrow = mediaBlocks(indexCss, 900);
    expect(narrow).toContain('.overflow-panel .menu-nav-label { display: block; }');
    expect(narrow).toContain('.overflow-panel .menu-nav-item { display: flex; align-items: center; min-height: 44px; }');
    expect(narrow).toContain('.overflow-panel .menu-nav-item.active');
  });

  it('#653 A-2 ≤900px 编辑三栏纵向堆叠（nowrap）且面板不裁切', () => {
    const narrow = mediaBlocks(indexCss, 900);
    expect(narrow).toContain('.editor-panel { overflow: visible;');
    expect(narrow).toMatch(/\.editor-body \{[^}]*flex-direction: column;[^}]*flex-wrap: nowrap;/);
    expect(narrow).toMatch(/\.ef-workspace \{[^}]*overflow: visible;[^}]*overscroll-behavior: auto;/);
    expect(narrow).toMatch(/\.editor-props-panel \{[^}]*flex-basis: auto;[^}]*overflow: visible;[^}]*overscroll-behavior: auto;/);
    expect(layoutCss).toContain('@media (max-width: 900px)');
    expect(mediaBlocks(layoutCss, 900)).toContain('.editor-panel { overflow: visible; }');
  });

  it('#653 A-3 / #654 B-5 代码块可换行不裁切，≤1000px MCP 双栏改单列、按钮不断字', () => {
    expect(indexCss).toMatch(/\.code-block \{[^}]*min-width: 0;[^}]*max-width: 100%/);
    expect(indexCss).toMatch(/\.code-block pre \{[^}]*white-space: pre-wrap;[^}]*overflow-wrap: anywhere;/);
    expect(indexCss).toMatch(/\.code-copy \{[^}]*white-space: nowrap/);
    expect(indexCss).toMatch(/\.mcp-config-panel \.btn,\s*\.mcp-config-panel \.mcp-sync-action \{ white-space: nowrap; \}/);
    const mid = mediaBlocks(indexCss, 1000);
    expect(mid).toContain('.guide-mcp-grid { grid-template-columns: minmax(0, 1fr); }');
    expect(mid).toContain('.guide-mcp-grid .guide-card { min-width: 0; }');
  });

  it('#654 B-1 / B-6 CQ 概览 KPI 与质量四闸在 ≤1200px 改 2×2', () => {
    expect(indexCss).toMatch(/\.cq-overview-stats \{ display: grid; grid-template-columns: repeat\(4, minmax\(0, 1fr\)\); gap: 8px; \}/);
    const mid = mediaBlocks(indexCss, 1200);
    expect(mid).toContain('.cq-overview-stats { grid-template-columns: repeat(2, minmax(0, 1fr)); }');
    expect(mid).toContain('.quality-gates { grid-template-columns: repeat(2, minmax(0, 1fr)); }');
  });

  it('#654 B-4 问题清单错误态为 flex 行并带可重试按钮样式', () => {
    expect(indexCss).toContain('.quality-issue-errors { display: flex; flex-direction: column; gap: 6px; }');
    expect(indexCss).toMatch(/\.quality-issue-errors \.quality-error \{ display: flex;[^}]*flex-wrap: wrap;/);
    expect(indexCss).toMatch(/\.quality-issue-errors \.quality-error-retry \{[^}]*white-space: nowrap/);
  });

  it('#656 G3 ≤900px 图谱画布高度链：画布自身 360px 下限覆盖同文件 min-height:0', () => {
    const narrow = containerBlock(layoutCss, 'graph-pane', 900);
    expect(narrow).toContain('.workspace-graph .graph-wrap { min-height: 360px; }');
    expect(narrow).toContain('.workspace-graph .graph-col { min-height: 560px; }');
    expect(narrow).toContain('.workspace-graph .graph-shell { min-height: 460px; }');
    const indexBlock = containerBlock(indexCss, 'graph-pane', 900);
    expect(indexBlock).toContain('.workspace-graph .graph-col');
    expect(indexBlock).toContain('min-height: 560px');
    expect(indexBlock).toContain('.workspace-graph .graph-shell { min-height: 460px; }');
  });
});
