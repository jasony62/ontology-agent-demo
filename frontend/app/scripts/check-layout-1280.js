/**
 * 1280 双栏布局自查脚本（#516 / #517）。
 *
 * 为什么不是自动测试：仓库目前没有 Playwright（约 200MB 依赖 + 一个 CI job），
 * jsdom 又不算几何，所以把 issue 里的量测口径固化成这个开发自查脚本。
 * 真正的「不越界」必须在真实浏览器里量，截图「好像好了」不算验收。
 *
 * 用法：
 *   1. `npm run dev`，把浏览器窗口设成 1280×672（或 DevTools 设备模式）；
 *   2. 打开图谱工作台，分别在「编辑器折叠 / 编辑器打开」与
 *      「领域包 / 通用 / 导入」态各跑一次；
 *   3. DevTools Console 粘贴本文件全部内容回车。
 *
 * 全部 PASS 表示该状态下 #516 / #517 的几何验收通过；FAIL 会给出实测值。
 * 1440×900 也应跑一次：页头动作应全部展开、不出现「更多」，工具栏不溢出。
 */
(() => {
  const results = [];
  const pass = (name, ok, detail = '') => results.push({ 项: name, 结果: ok ? 'PASS' : 'FAIL', 实测: detail });
  const rect = (el) => (el ? el.getBoundingClientRect() : null);

  const visible = (el) => {
    const style = getComputedStyle(el);
    const box = el.getBoundingClientRect();
    return style.display !== 'none' && style.visibility !== 'hidden' && box.width > 0 && box.height > 0;
  };

  const toolbar = document.querySelector('.graph-toolbar');
  const side = document.querySelector('.graph-side');
  const overview = document.querySelector('.graph-overview');

  if (toolbar) {
    // 验收 1：工具栏自身不溢出
    pass(
      '工具栏 scrollWidth <= clientWidth（#516）',
      toolbar.scrollWidth <= toolbar.clientWidth + 1,
      `${toolbar.scrollWidth} / ${toolbar.clientWidth}`,
    );

    // 验收 2：最后一个可见元素的右边界不越过侧栏左边界 8px
    if (side) {
      const items = [...toolbar.querySelectorAll('button, a, input')].filter(visible);
      const last = items[items.length - 1];
      const lastRect = rect(last);
      const sideRect = rect(side);
      if (lastRect && sideRect) {
        pass(
          '工具栏末位元素不压侧栏（#516）',
          lastRect.right <= sideRect.left - 8,
          `末位 right=${lastRect.right.toFixed(0)} / 侧栏 left=${sideRect.left.toFixed(0)}`,
        );
      }
    }
  }

  // 验收 3：概览标题首字中心点的最上层元素必须在 .graph-overview 内
  const overviewTitle = overview?.querySelector('h2');
  const titleRect = rect(overviewTitle);
  if (overviewTitle && titleRect) {
    const x = titleRect.left + 4;
    const y = titleRect.top + titleRect.height / 2;
    const hit = document.elementsFromPoint(x, y)[0];
    pass(
      '「图谱概览」首字未被遮挡（#516）',
      !!hit && (hit === overviewTitle || overview.contains(hit)),
      hit ? `${hit.tagName.toLowerCase()}.${String(hit.className || '').split(' ')[0]}` : '无命中',
    );
  }

  // 验收 4：侧栏滚到底后「图例」分组可见
  if (side) {
    const before = side.scrollTop;
    side.scrollTop = side.scrollHeight;
    const legend = [...side.querySelectorAll('h3')].find((el) => el.textContent?.includes('图例'));
    const legendRect = rect(legend);
    const sideRect = rect(side);
    pass(
      '侧栏滚到底可见「图例」（#516）',
      !legend || !sideRect || (legendRect.top >= sideRect.top && legendRect.bottom <= sideRect.bottom + 1),
      legendRect && sideRect ? `图例 ${legendRect.top.toFixed(0)}–${legendRect.bottom.toFixed(0)} / 侧栏 ${sideRect.top.toFixed(0)}–${sideRect.bottom.toFixed(0)}` : '未找到图例',
    );
    side.scrollTop = before;
  }

  // 验收 5：查看器打开时画布与侧栏的上下分界仍在视口内，侧栏 ≥ 180px
  if (side) {
    const sideRect = rect(side);
    if (sideRect) {
      pass(
        '侧栏高度 ≥ 180px 且在视口内（#516）',
        sideRect.height >= 180 && sideRect.top < innerHeight && sideRect.bottom > 0,
        `height=${sideRect.height.toFixed(0)} top=${sideRect.top.toFixed(0)} bottom=${sideRect.bottom.toFixed(0)}`,
      );
    }
  }

  const domainSwitch = document.querySelector('.domain-switch');
  if (domainSwitch) {
    pass(
      '页头领域区 scrollWidth <= clientWidth（#517）',
      domainSwitch.scrollWidth <= domainSwitch.clientWidth + 1,
      `${domainSwitch.scrollWidth} / ${domainSwitch.clientWidth}`,
    );
  }

  const header = document.querySelector('.app-header');
  if (header) {
    pass(
      '页头外壳不横向溢出（#517）',
      header.scrollWidth <= header.clientWidth + 1,
      `${header.scrollWidth} / ${header.clientWidth}`,
    );

    // 验收 1：页头文字元素中心点取样，命中元素必须是它自己或它的容器
    const targets = [
      ...header.querySelectorAll(
        'h1, .app-sub, .app-nav button, .domain-label, .domain-switch select, .mode-dot, .mode-badge, .health, .header-actions button, .header-actions a',
      ),
    ].filter(visible);
    const stacked = [];
    for (const el of targets) {
      const box = rect(el);
      if (!box) continue;
      const hit = document.elementsFromPoint(box.left + box.width / 2, box.top + box.height / 2)[0];
      if (hit && hit !== el && !el.contains(hit) && !hit.contains(el)) {
        stacked.push(`${el.textContent?.trim().slice(0, 12) || el.tagName} → ${hit.textContent?.trim().slice(0, 12) || hit.tagName}`);
      }
    }
    pass('页头无叠字（#517）', stacked.length === 0, stacked.join('；') || '无重叠');
  }

  console.table(results);
  const failed = results.filter((item) => item.结果 === 'FAIL');
  if (failed.length) {
    console.warn(`存在 ${failed.length} 项未通过；请检查当前窗口宽度与编辑器/导入态是否与验收场景一致。`);
  } else {
    console.info('当前状态下 1280 布局验收全部通过。记得再跑 1440×900 与另外两种领域模式。');
  }
})();
