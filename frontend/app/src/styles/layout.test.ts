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
    expect(indexCss).toContain('@container graph-canvas (max-width: 520px)');
    // #676：缩放组已常驻画布右上，820 档不再承担收缩放
    expect(indexCss).not.toContain('@container graph-canvas (max-width: 820px)');
  });

  it('#670 搜索组有下限、非搜索项不压缩，不再按视口 1200 隐藏图谱控件', () => {
    expect(indexCss).toMatch(/\.graph-toolbar > :not\(\.graph-tool-group-search\) \{[^}]*flex: 0 0 auto/);
    expect(indexCss).toMatch(/\.graph-toolbar > \.graph-tool-group-search \{[^}]*flex: 1 1 200px[^}]*min-width: 160px/);
    expect(indexCss).toMatch(/\.graph-search \{[^}]*width: 100%[^}]*min-width: 0/);
    expect(indexCss).not.toMatch(/@media \(max-width: 1200px\) \{[^}]*\.graph-zoom-btns/);
  });

  it('#670 页面动作分档收进「更多」，窄屏触控 44px；#676 缩放不再进工具条 / 更多', () => {
    const actions = containerBlock(indexCss, 'graph-canvas', 1120);
    expect(actions).toContain('.graph-tool-group-page-actions');
    expect(actions).toContain('.graph-more');
    expect(indexCss).not.toContain('.graph-tool-group-zoom');
    expect(indexCss).not.toContain('.graph-more-zoom');
    expect(indexCss).not.toContain('.graph-zoom-btns');
  });

  it('#670 折行不改变 DOM 顺序（Tab 顺序一致），「更多」面板在折行后左对齐不越界', () => {
    const wrap = containerBlock(indexCss, 'graph-canvas', 980);
    expect(wrap).toContain('flex-wrap: wrap');
    expect(wrap).toContain('left: 0; right: auto');
    expect(indexCss).not.toMatch(/\.graph-toolbar[^{]*\{[^}]*\border:/);
    // #670 G5 / #676：「更多」只列出当前真正收起的入口，右栏并排时不重复列元素清单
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
  it('#741 ≤900px 保留一级导航横向可滚动胶囊条，更多菜单不再承担页面导航', () => {
    expect(indexCss).not.toMatch(/\.app-nav \{ display: none; \}/);
    expect(indexCss).not.toContain('.menu-nav-item');
    const narrow = mediaBlocks(indexCss, 900);
    expect(narrow).toContain('.app-nav {');
    expect(narrow).toContain('overflow-x: auto');
    expect(narrow).toContain("min-height: 44px");
    expect(narrow).toContain('.app-header-ia .header-primary');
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

  it('#656 G3 / #676 ≤900px 图谱画布高度链：舞台与画布均为 360px 下限覆盖 min-height:0', () => {
    const narrow = containerBlock(layoutCss, 'graph-pane', 900);
    expect(narrow).toContain('.workspace-graph .graph-canvas-stage { min-height: 360px; }');
    expect(narrow).toContain('.workspace-graph .graph-wrap { min-height: 360px; }');
    expect(narrow).toContain('.workspace-graph .graph-col { min-height: 560px; }');
    expect(narrow).toContain('.workspace-graph .graph-shell { min-height: 460px; }');
    const indexBlock = containerBlock(indexCss, 'graph-pane', 900);
    expect(indexBlock).toContain('.workspace-graph .graph-col');
    expect(indexBlock).toContain('min-height: 560px');
    expect(indexBlock).toContain('.workspace-graph .graph-shell { min-height: 460px; }');
    expect(indexBlock).toContain('.workspace-graph .graph-canvas-stage { min-height: 360px; }');
  });
});

describe('画布缩放控件与图例浮层（#676）', () => {
  it('舞台包装画布与两个浮层，高度链迁到舞台，画布仍在舞台内撑满', () => {
    expect(indexCss).toMatch(
      /\.graph-canvas-stage \{[^}]*position: relative;[^}]*flex: 1 1 auto;[^}]*min-height: 0;[^}]*display: flex;/,
    );
    expect(indexCss).toContain('.graph-canvas-stage--hidden { display: none; }');
    expect(indexCss).toMatch(/\.graph-canvas-stage > \.graph-wrap \{[^}]*flex: 1 1 auto;[^}]*min-height: 0/);
    expect(layoutCss).toMatch(
      /\.workspace-graph \.graph-canvas-stage \{[^}]*flex: 1 1 auto;[^}]*min-height: 0/,
    );
    expect(indexCss).toMatch(/\.graph-wrap \{[^}]*height: 520px/);
  });

  it('缩放组在画布右上、图例卡片在画布左下，浮层 z-index 低于左上浮层与 overflow 菜单', () => {
    expect(indexCss).toMatch(
      /\.graph-canvas-zoom \{[^}]*position: absolute;[^}]*top: 8px; right: 8px;[^}]*z-index: 10;[^}]*flex-direction: column;/,
    );
    expect(indexCss).toMatch(
      /\.legend\.graph-canvas-legend \{[^}]*position: absolute;[^}]*left: 8px; bottom: 8px;[^}]*z-index: 10;/,
    );
    const zoomZ = indexCss.match(/\.graph-canvas-zoom \{[^}]*z-index: (\d+)/)?.[1];
    const legendZ = indexCss.match(/\.legend\.graph-canvas-legend \{[^}]*z-index: (\d+)/)?.[1];
    const nodeIndexZ = indexCss.match(/\.graph-node-index \{[^}]*z-index: (\d+)/)?.[1];
    const overflowZ = indexCss.match(/\.overflow-panel \{[^}]*z-index: (\d+)/)?.[1];
    expect(Number(zoomZ)).toBeGreaterThanOrEqual(5);
    expect(Number(zoomZ)).toBeLessThan(Number(nodeIndexZ));
    expect(Number(legendZ)).toBeGreaterThanOrEqual(5);
    expect(Number(legendZ)).toBeLessThan(Number(nodeIndexZ));
    expect(Number(nodeIndexZ)).toBeLessThan(Number(overflowZ));
  });

  it('缩放按钮 32px，窄容器放大到 44px 触控', () => {
    expect(indexCss).toMatch(
      /\.graph-zoom-btn \{[^}]*width: 32px; height: 32px;/,
    );
    const narrow = containerBlock(indexCss, 'graph-canvas', 520);
    expect(narrow).toContain('.graph-canvas-zoom .graph-zoom-btn { width: 44px; height: 44px; }');
  });

  it('图例卡片宽度 196–220px、最大高度 min(60%, 380px)、内部滚动并拦截指针事件', () => {
    const legendRule = indexCss.match(/\.legend\.graph-canvas-legend \{([^}]*)\}/)?.[1] ?? '';
    expect(legendRule).toContain('width: clamp(196px, 30%, 220px)');
    expect(legendRule).toContain('max-height: min(60%, 380px)');
    expect(legendRule).toContain('pointer-events: auto');
    expect(legendRule).toContain('flex-direction: column');
    expect(indexCss).toMatch(/\.graph-legend-body \{[^}]*overflow-y: auto;/);
    expect(indexCss).toMatch(/\.graph-legend-body\[hidden\],\s*\.graph-legend-group-body\[hidden\] \{ display: none; \}/);
  });

  it('右栏概览不再保留图例块规则', () => {
    expect(indexCss).not.toContain('.overview-legend {');
    expect(indexCss).not.toContain('.overview-section--legend');
    expect(indexCss).not.toContain('.overview-help summary');
  });
});

describe('领域中心审计表排版守卫（#722）', () => {
  it('不再用通配末列 nowrap 误伤长文本列，操作列专用 class 生效', () => {
    expect(indexCss).not.toMatch(/\.domains-table td:last-child\s*\{[^}]*white-space:\s*nowrap/);
    expect(indexCss).toMatch(/\.domain-cell-actions\s*\{[^}]*white-space:\s*nowrap/);
    expect(indexCss).toMatch(/\.domains-table \.badge\s*\{[^}]*white-space:\s*nowrap/);
  });

  it('审计表最小宽 1360px、短列不折行、中长列省略、失败原因限宽换行', () => {
    expect(indexCss).toMatch(/\.domains-audit-table\s*\{[^}]*min-width:\s*1360px/);
    expect(indexCss).toMatch(/\.domains-audit-table td\.audit-cell-nowrap\s*\{[^}]*white-space:\s*nowrap/);
    expect(indexCss).toMatch(/\.domains-audit-table td\.audit-cell-error\s*\{[^}]*min-width:\s*280px;[^}]*max-width:\s*420px/);
    expect(indexCss).toMatch(/\.audit-cell-ellipsis\s*\{[^}]*max-width:\s*160px;[^}]*overflow:\s*hidden;[^}]*text-overflow:\s*ellipsis/);
  });
});


describe('接入区与 MCP 项目通道样式守卫（#725）', () => {
  it('会话明细限高 280px 可滚动；概览两列与项目通道区块在窄屏收单列', () => {
    expect(indexCss).toMatch(/\.agents-client-sessions\s*\{[^}]*max-height:\s*280px;[^}]*overflow:\s*auto/);
    expect(indexCss).toMatch(/\.agents-overview\s*\{[^}]*grid-template-columns:\s*repeat\(2/);
    expect(indexCss).toMatch(/\.mcp-project-channel\b/);
    expect(indexCss).toMatch(/\.agents-identity-page\b/);
    expect(indexCss).toMatch(/@media \(max-width:\s*900px\)[\s\S]*\.agents-overview\s*\{\s*grid-template-columns:\s*1fr/);
  });
});

describe('编辑页视口滚动守卫（#753）', () => {
  const desktopBlock = [...indexCss.matchAll(
    /@media \(min-width: 901px\) \{([\s\S]*?)\n\}/g,
  )].map((match) => match[1]).find((block) => block.includes('.app--edit-viewport')) ?? '';

  it('桌面编辑页锁定视口，面板占满剩余高度', () => {
    expect(desktopBlock).toContain('.app.app--edit-viewport { height: 100vh; height: 100dvh; overflow: hidden; }');
    expect(desktopBlock).toContain('.app--edit-viewport .app-main { min-height: 0; overflow: hidden; }');
    expect(desktopBlock).toContain('.app--edit-viewport .ontology-edit-view { flex: 1 1 auto; min-height: 0; }');
    expect(desktopBlock).toContain('.app--edit-viewport .ontology-edit-view > .async-section { flex: 1 1 auto; min-height: 0; }');
    expect(desktopBlock).toContain('.app--edit-viewport .editor-panel { flex: 1 1 auto; min-height: 0; }');
  });

  it('中间工作区保留独立纵向滚动，窄屏仍放开整页滚动', () => {
    expect(indexCss).toMatch(/\.ef-workspace \{[^}]*overflow-y: auto; overflow-x: hidden/);
    const narrow = mediaBlocks(indexCss, 900);
    expect(narrow).toMatch(/\.ef-workspace \{[^}]*overflow: visible; overscroll-behavior: auto;/);
  });
});

describe('领域包筛选控件与审计分页样式守卫（#755 / #756）', () => {
  it('筛选条件标签与控件同行、容器居中对齐，导入本体筛选组同步，窄屏只允许组间换行', () => {
    expect(indexCss).toMatch(/\.domains-filters \{[^}]*align-items: center;/);
    expect(indexCss).toMatch(/\.domains-filters \.field \{[^}]*display: flex;[^}]*flex-direction: row;[^}]*align-items: center;[^}]*gap: 6px;/);
    expect(indexCss).toMatch(/\.domains-filters \.field \{[\s\S]*?white-space: nowrap;/);
    expect(indexCss).toMatch(/\.domains-imported-filters \{[^}]*align-items: center;/);
    expect(indexCss).not.toMatch(/\.domains-imported-filters \{[^}]*margin-bottom/);
    expect(indexCss).toContain('.domains-audit .domains-tab-toolbar { justify-content: flex-end; }');
    const narrow = mediaBlocks(indexCss, 880);
    expect(narrow).toContain('.domains-filters .field { flex: 0 0 auto; max-width: 100%; }');
    expect(narrow).toContain('.domains-filters .domains-search { flex: 1 1 100%; }');
    expect(indexCss).not.toContain('.domains-auth-note');
  });

  it('审计分页控件与表内长文本样式并存', () => {
    expect(indexCss).toMatch(/\.domains-pager \{[^}]*display: flex;[^}]*align-items: center;[^}]*flex-wrap: wrap;/);
    expect(indexCss).toMatch(/\.domains-pager-current \{[^}]*color: var\(--heading\);/);
    expect(indexCss).toMatch(/\.domains-audit-table \{[^}]*min-width: 1360px;/);
  });
});

describe('CQ 题目页空间布局与页头单行守卫（#759）', () => {
  it('工具栏保留 row 设计，不再被后置纵向规则覆盖', () => {
    expect(indexCss).toMatch(/\.cq-toolbar\.cq-toolbar-ia \{[^}]*flex-direction: row;/);
    expect(indexCss).not.toMatch(/\.cq-toolbar\.cq-toolbar-ia \{[^}]*flex-direction: column/);
    expect(indexCss).not.toMatch(/\.cq-toolbar-ia \.cq-head \{[^}]*width: 100%/);
    expect(indexCss).toMatch(/\.cq-toolbar-ia \.cq-head \.page-header-main \{[^}]*flex-wrap: nowrap;/);
  });

  it('tabs 与主操作同一行，轮次条收成同行紧凑指示器', () => {
    expect(indexCss).toMatch(/\.cq-toolbar-ia \.cq-tabs-row \{[^}]*display: flex;[^}]*align-items: center;/);
    expect(indexCss).toMatch(/\.cq-toolbar-ia \.cq-round-bar \{[^}]*margin: 0;/);
    expect(indexCss).toMatch(/\.cq-toolbar-ia \.cq-round-actions \{ margin-left: 0; \}/);
  });

  it('「更多」浮层固定定位且高于页内浮层，页签独占导航容器（#768）', () => {
    expect(indexCss).toMatch(/\.cq-toolbar\.cq-toolbar-ia \{[^}]*column-gap: 0;[^}]*row-gap: 4px;[^}]*flex-wrap: wrap;/);
    expect(indexCss).toMatch(/\.cq-views-nav \{[^}]*display: flex;[^}]*align-items: center;[^}]*margin-right: 16px;/);
    expect(indexCss).toMatch(/\.cq-toolbar-ia \.page-header-actions \{ gap: 8px; margin-right: 8px; \}/);
    expect(indexCss).toMatch(/\.cq-toolbar-ia \.cq-tabs-row \{[^}]*gap: 8px;/);
    expect(indexCss).toMatch(/\.cq-toolbar-ia \.cq-toolbar-actions \{[^}]*gap: 8px;/);
    expect(indexCss).toMatch(/\.cq-toolbar-ia \.cq-primary-actions \{ gap: 8px; \}/);
    expect(indexCss).toMatch(/\.cq-more-panel \{[^}]*position: fixed;[^}]*z-index: 65;/);
    expect(indexCss).toMatch(/\.cq-more-panel \{[\s\S]*?max-height: calc\(100dvh - 120px\);[^}]*overflow-y: auto;/);
    expect(indexCss).not.toContain('.cq-breadcrumb');
    expect(indexCss).not.toContain('.cq-abbr');
  });

  it('列表头内交付徽标、来源筛选 chip 与折叠明细样式', () => {
    expect(indexCss).toMatch(/\.cq-list-head-main \{[^}]*display: flex;/);
    expect(indexCss).toMatch(/\.cq-delivery\.cq-delivery-badge \{[^}]*margin: 0;/);
    expect(indexCss).toMatch(/\.cq-source-stats \{[^}]*flex: 1 1 100%;[^}]*margin: 0;/);
    expect(indexCss).toMatch(/\.cq-quality-summary \{ color: var\(--muted\);/);
  });
});

describe('CQ 题目页滚动占位守卫（#761）', () => {
  it('直接子块不参与 flex 压缩，质量折叠条定位自洽', () => {
    expect(indexCss).toMatch(/\.cq-page > \* \{ flex: 0 0 auto; min-height: 0; \}/);
    expect(indexCss).toMatch(/\.cq-quality-detail \{[^}]*position: relative;[^}]*z-index: auto;[^}]*clear: both;/);
  });
});

describe('CQ 题目页双栏独立滚动与题目卡片布局守卫（#764 / #765）', () => {
  it('双栏按视口剩余高度定高，列表与详情各自滚动且链式滚动不穿透', () => {
    expect(indexCss).toContain('--cq-chrome:');
    expect(indexCss).toMatch(/\.cq-body \{[^}]*height: calc\(100dvh - var\(--cq-chrome\) - 16px\);[^}]*align-items: stretch/);
    expect(indexCss).toMatch(/\.cq-list \{[^}]*height: 100%;[^}]*min-height: 0/);
    expect(indexCss).toMatch(/\.cq-detail \{[^}]*height: 100%;[^}]*min-height: 0;/);
    expect(indexCss).toMatch(/\.cq-list ul \{[^}]*flex: 1 1 auto;[^}]*min-height: 0;[^}]*overflow: auto;[^}]*overscroll-behavior: contain;[^}]*scrollbar-width: thin/);
    expect(indexCss).toMatch(/\.cq-detail \{[^}]*overflow: auto;[^}]*overscroll-behavior: contain;[^}]*scrollbar-width: thin/);
    const listUl = indexCss.match(/\.cq-list ul \{([^}]*)\}/)?.[1] ?? '';
    expect(listUl).not.toContain('64vh');
    const detail = indexCss.match(/\.cq-detail \{([^}]*)\}/)?.[1] ?? '';
    expect(detail).not.toContain('72vh');
    // ≤900px 保留单列流式，不套定高与 contain。
    const narrow = mediaBlocks(indexCss, 900);
    expect(narrow).toMatch(/\.cq-body \{[^}]*height: auto/);
    expect(narrow).toMatch(/\.cq-detail \{[^}]*height: auto;[^}]*max-height: none;[^}]*overflow: visible/);
    // 901–993px 工具栏折两行、栏起点下移 38px，变量同步校准避免栏底越出首屏。
    expect(indexCss).toMatch(/@media \(min-width: 901px\) and \(max-width: 993px\) \{\s*:root \{ --cq-chrome: 199px; \}/);
  });

  it('题目卡片两行布局，状态与徽标左对齐横排，选中行有左标条', () => {
    expect(indexCss).toMatch(/\.cq-row \{[^}]*flex-wrap: nowrap;/);
    expect(indexCss).toMatch(/\.cq-row\.active \{[^}]*box-shadow: inset 3px 0 0 var\(--primary\)/);
    expect(indexCss).toMatch(/\.cq-row-content \{[^}]*flex: 1 1 auto;[^}]*min-width: 0;[^}]*flex-direction: column;/);
    expect(indexCss).toMatch(/\.cq-row-top \{[^}]*display: flex;[^}]*align-items: baseline;/);
    expect(indexCss).toMatch(/\.cq-row-cq \{[^}]*flex: 1 1 auto;[^}]*min-width: 0;[^}]*text-overflow: ellipsis;[^}]*white-space: nowrap;/);
    expect(indexCss).toMatch(/\.cq-row-bottom \{[^}]*display: flex;[^}]*gap: 4px;[^}]*flex-wrap: wrap;/);
    const statusRule = indexCss.match(/\.cq-row-status \{([^}]*)\}/)?.[1] ?? '';
    expect(statusRule).not.toContain('justify-content: flex-end');
    expect(statusRule).not.toContain('text-align: right');
    expect(indexCss).not.toMatch(/\.cq-row-status \{[^}]*justify-content: flex-end/);
    const chipRule = indexCss.match(/\.cq-status-chip \{([^}]*)\}/)?.[1] ?? '';
    expect(chipRule).not.toContain('margin-left');
    expect(indexCss).not.toContain('.cq-row-meta');
    expect(indexCss).not.toContain('.cq-row-main');
  });
});
