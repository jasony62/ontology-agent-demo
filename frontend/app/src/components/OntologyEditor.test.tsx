import { act } from 'react';
import { createRoot } from 'react-dom/client';
import type { Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import OntologyEditor from './OntologyEditor';
import OntologyEditView from './OntologyEditView';
import { useEditorStore } from '../store/editorStore';
import { useAppStore } from '../store/appStore';
import type { EditModel } from '../data/editModel';

/** React 19 的 act 环境标记：不设会有 "not wrapped in act" 警告 */
(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

/** 取自 onto_playground 的真实形状：用多字中文标签验证主行不被截断。 */
const MODEL: EditModel = {
  ontologyName: 'onto_playground',
  namespace: 'http://ontology.localhost/onto_playground#',
  classes: [
    { id: 'DomainPackage', label: '领域包', parent: null, description: '' },
    { id: 'Capability', label: '能力', parent: null, description: '' },
  ],
  objectProps: [
    {
      id: 'declaresCapability',
      label: '由某包声明',
      domain: 'DomainPackage',
      range: 'Capability',
      characteristics: [],
    },
  ],
  dataProps: [
    { id: 'servedOn', label: '服务在通道', domain: 'DomainPackage', range: 'string' },
  ],
  individuals: [
    { id: 'cap_coding', label: '可达通道', types: ['Capability'], assertions: [] },
  ],
};

let root: Root | null = null;
let container: HTMLDivElement | null = null;

beforeEach(() => {
  useAppStore.setState({ sourceName: 'agent_task_ontology.owl', ontologyMode: null });
  useEditorStore.setState({
    model: MODEL,
    history: [],
    future: [],
    dirty: false,
    loading: false,
    error: null,
    savedFilename: null,
    saveResult: null,
  });
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(() => {
  if (root) act(() => root!.unmount());
  root = null;
  container?.remove();
  container = null;
  vi.unstubAllGlobals();
});

function render() {
  act(() => {
    root!.render(<OntologyEditor />);
  });
}

function tabs(): HTMLButtonElement[] {
  return [...container!.querySelectorAll<HTMLButtonElement>('.ef-nav-item')];
}

function click(el: Element) {
  act(() => {
    (el as HTMLElement).click();
  });
}

/** #648 P1-4：删除动作收进行尾「⋯」菜单并在菜单内二次确认。 */
function confirmDelete(ariaLabel: string) {
  const action = container!.querySelector<HTMLButtonElement>(`button[aria-label="${ariaLabel}"]`)!;
  const menu = action.closest('.ef-row-menu')!;
  click(action);
  const confirm = [...menu.querySelectorAll<HTMLButtonElement>('button')]
    .find((button) => button.textContent === '确认删除')!;
  expect(confirm).toBeTruthy();
  click(confirm);
}

describe('OntologyEditor（#89 分类导航 + 单一工作区）', () => {
  it('四类导航与计数常驻可见，默认选中类层次', () => {
    render();

    expect(tabs().map((t) => t.textContent)).toEqual([
      '类层次2',
      '对象属性1',
      '数据属性1',
      '实例1',
    ]);
    expect(tabs()[0].getAttribute('aria-selected')).toBe('true');
    expect(tabs()[1].getAttribute('aria-selected')).toBe('false');
    // 当前领域已在页面顶部显示，编辑区不再重复大标题
    expect(container!.querySelector('.editor-panel h2')).toBeNull();
  });

  it('切换分类后，主行中文名完整可读、不出现省略号', () => {
    render();

    click(tabs()[1]);
    const title = container!.querySelector('.ef-row-title');
    expect(title?.textContent).toBe('由某包声明');
    expect(title?.getAttribute('title')).toBe('由某包声明');
    expect(title?.textContent).not.toContain('…');

    // 次行仍保留英文短名与 domain → range 的辅助信息
    const subline = container!.querySelector('.ef-row-subline');
    expect(subline?.textContent).toContain('declaresCapability');
    expect(subline?.textContent).toContain('DomainPackage → Capability');

    click(tabs()[3]);
    expect(container!.querySelector('.ef-row-title')?.textContent).toBe('可达通道');
  });

  it('切换分类不重置 dirty 标记与撤销栈', () => {
    render();
    act(() => {
      useEditorStore.getState().commit({
        ...MODEL,
        classes: [...MODEL.classes, { id: 'NewClass3', label: '新类3', parent: null, description: '' }],
      });
    });
    expect(useEditorStore.getState().dirty).toBe(true);
    expect(useEditorStore.getState().history).toHaveLength(1);

    click(tabs()[2]);

    expect(useEditorStore.getState().dirty).toBe(true);
    expect(useEditorStore.getState().history).toHaveLength(1);
    act(() => useEditorStore.getState().undo());
    expect(useEditorStore.getState().model?.classes).toHaveLength(2);
  });

  it('删除按钮收进「⋯」菜单，键盘可聚焦且带 aria-label，需二次确认', () => {
    render();
    click(tabs()[1]);

    const summary = container!.querySelector<HTMLElement>('summary[aria-label="更多操作：由某包声明"]');
    expect(summary).not.toBeNull();
    act(() => summary!.focus());
    expect(document.activeElement).toBe(summary);

    const del = container!.querySelector<HTMLButtonElement>('button[aria-label="删除 由某包声明"]');
    expect(del).not.toBeNull();
    click(del!);
    expect(useEditorStore.getState().model?.objectProps).toHaveLength(1);
    const confirm = [...container!.querySelectorAll<HTMLButtonElement>('button')]
      .find((button) => button.textContent === '确认删除')!;
    expect(confirm).toBeTruthy();
    click(confirm);
    expect(useEditorStore.getState().model?.objectProps).toHaveLength(0);
  });
});

describe('OntologyEditor 右栏与保存后果（#648 P1-4）', () => {
  it('默认展示根类详情，取消选中后给建议，保存后果默认收起', () => {
    render();
    const detail = container!.querySelector('.editor-class-detail')!;
    expect(detail).toBeTruthy();
    expect(detail.textContent).toContain('领域包');
    expect(detail.textContent).toContain('http://ontology.localhost/onto_playground#DomainPackage');
    expect(detail.textContent).toContain('由某包声明');
    expect(detail.textContent).toContain('服务在通道');

    click(detail.querySelector('.editor-class-clear')!);
    const empty = container!.querySelector('.editor-class-empty')!;
    expect(empty.textContent).toContain('从左侧选择一个类');
    expect(empty.querySelectorAll('button')).toHaveLength(2);
    expect(container!.querySelector('.editor-props-panel')?.textContent).not.toContain('树限定 760px');
  });

  it('保存后果默认收起在「这次保存会发生什么」里', () => {
    act(() => { root!.render(<OntologyEditView />); });
    const more = container!.querySelector<HTMLDetailsElement>('.ef-context-more')!;
    expect(more.open).toBe(false);
    expect(more.querySelector('summary')?.textContent).toBe('这次保存会发生什么');
    expect(more.textContent).toContain('重建引擎并自动重推理');
  });

  it('#774 编辑页上下文条不再重复显示「当前文件」，仅保留折叠说明', () => {
    act(() => { root!.render(<OntologyEditView />); });
    const context = container!.querySelector('.ef-context')!;
    expect(context.textContent).not.toContain('当前文件：');
    expect(context.textContent).not.toContain('只读副本');
    expect(context.querySelector('.ef-context-file')).toBeNull();
    expect(context.querySelector('.ef-context-more')).toBeTruthy();
  });

  it('删除菜单内取消不会改模型', () => {
    render();
    const action = container!.querySelector<HTMLButtonElement>('button[aria-label="删除 领域包"]')!;
    const menu = action.closest('.ef-row-menu')!;
    click(action);
    expect(menu.textContent).toContain('确定删除？');
    const cancel = [...menu.querySelectorAll<HTMLButtonElement>('button')]
      .find((button) => button.textContent === '取消')!;
    expect(cancel).toBeTruthy();
    click(cancel);
    expect(useEditorStore.getState().model?.classes.map((c) => c.id)).toEqual(['DomainPackage', 'Capability']);
  });
});

describe('OntologyEditor 新建实例（#102 P2）', () => {
  it('新增实例探测空闲 id，并默认带上第一个类作为类型', () => {
    useEditorStore.setState({
      model: {
        ...MODEL,
        individuals: [
          { id: 'ind1', label: '个体1', types: ['Capability'], assertions: [] },
          { id: 'ind3', label: '个体3', types: ['Capability'], assertions: [] },
        ],
      },
    });
    render();
    click(tabs()[3]);
    const add = [...container!.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim() === '+ 新增实例')!;
    expect(add).toBeTruthy();
    click(add);

    const inds = useEditorStore.getState().model!.individuals;
    expect(inds.map((i) => i.id)).toContain('ind2');
    expect(inds.find((i) => i.id === 'ind2')!.types).toEqual(['DomainPackage']);
  });

  it('无类型实例在实时校验里被指出', () => {
    useEditorStore.setState({
      model: {
        ...MODEL,
        individuals: [{ id: 'bad', label: '无类型', types: [], assertions: [] }],
      },
    });
    render();
    click(tabs()[3]);
    expect(container!.textContent).toContain('未声明类型');
  });
});

describe('OntologyEditor 写盘文案与覆盖确认（#92 #100）', () => {  function toolbarButton(text: string): HTMLButtonElement {
    const hit = [...container!.querySelectorAll<HTMLButtonElement>('button')].find((b) => b.textContent?.trim() === text);
    if (!hit) throw new Error(`button not found: ${text}`);
    return hit;
  }

  it('#641 P1-7 两个按钮为主次动作，加载态不再出现「保存中…」', () => {
    render();
    expect(toolbarButton('生成新文件')).toBeTruthy();
    expect(toolbarButton('覆盖当前文件')).toBeTruthy();
    expect(container!.textContent).not.toContain('另存为新本体');
    expect(container!.textContent).not.toContain('保存中…');
    // 右侧选中类概览与类数量口径（业务类 + owl:Thing）
    const props = container!.querySelector('.editor-props-panel')!;
    expect(props).toBeTruthy();
    expect(props.getAttribute('aria-label')).toBe('选中类概览');
    expect(props.textContent).toContain('选中类概览');
    expect(props.textContent).toContain('此处仅速览；点属性可定位到中间清单，编辑请在中间进行。');
    expect(props.textContent).not.toContain('属性面板');
    expect(props.textContent).toContain('类数量');
  });

  it('#773 右栏对象属性 / 数据属性行可点击定位到中间清单，目标卡片展开且已展开不折叠', () => {
    useEditorStore.setState({
      model: {
        ...MODEL,
        objectProps: [
          ...MODEL.objectProps,
          { id: 'dependsOn', label: '依赖', domain: 'DomainPackage', range: 'Capability', characteristics: [] },
        ],
        dataProps: [
          ...MODEL.dataProps,
          { id: 'displayName', label: '显示名', domain: 'DomainPackage', range: 'string' },
        ],
      },
    });
    render();
    const panel = container!.querySelector<HTMLElement>('.editor-props-panel')!;
    const propButtons = () => [...panel.querySelectorAll<HTMLButtonElement>('button.editor-class-prop-link')];
    expect(propButtons()).toHaveLength(4);

    const objectButton = propButtons().find((b) => b.textContent?.includes('由某包声明'))!;
    click(objectButton);
    expect(tabs()[1].getAttribute('aria-selected')).toBe('true');
    expect(tabs()[0].getAttribute('aria-selected')).toBe('false');
    const search = container!.querySelector<HTMLInputElement>('.ef-search')!;
    expect(search.value).toBe('declaresCapability');
    let openRows = [...container!.querySelectorAll<HTMLElement>('.ef-row.open')];
    expect(openRows).toHaveLength(1);
    expect(openRows[0].textContent).toContain('由某包声明');
    // 目标卡片已展开时再次点击不折叠
    click(propButtons().find((b) => b.textContent?.includes('由某包声明'))!);
    openRows = [...container!.querySelectorAll<HTMLElement>('.ef-row.open')];
    expect(openRows).toHaveLength(1);
    expect(openRows[0].textContent).toContain('由某包声明');

    // 清空搜索后确认其他卡片保持原折叠态（未展开）
    const rowById = (id: string) => [...container!.querySelectorAll<HTMLElement>('.ef-row')]
      .find((row) => row.querySelector('.ef-row-id')?.textContent === id)!;
    const setSearchValue = (value: string) => {
      const input = container!.querySelector<HTMLInputElement>('.ef-search')!;
      const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!;
      act(() => {
        setter.call(input, value);
        input.dispatchEvent(new Event('input', { bubbles: true }));
      });
    };
    setSearchValue('');
    expect(rowById('dependsOn').classList.contains('open')).toBe(false);
    expect(rowById('declaresCapability').classList.contains('open')).toBe(true);

    const dataButton = propButtons().find((b) => b.textContent?.includes('服务在通道'))!;
    click(dataButton);
    expect(tabs()[2].getAttribute('aria-selected')).toBe('true');
    expect(container!.querySelector<HTMLInputElement>('.ef-search')!.value).toBe('servedOn');
    openRows = [...container!.querySelectorAll<HTMLElement>('.ef-row.open')];
    expect(openRows).toHaveLength(1);
    expect(openRows[0].textContent).toContain('服务在通道');
    // 数据属性其他卡片仍保持折叠
    setSearchValue('');
    expect(rowById('displayName').classList.contains('open')).toBe(false);
    expect(rowById('servedOn').classList.contains('open')).toBe(true);
  });

  it('#128 导入的本体是只读副本：两个保存入口置灰并给出原因', () => {
    act(() => useAppStore.setState({ ontologyMode: 'imported' }));
    render();

    const saveNew = toolbarButton('生成新文件');
    const overwrite = toolbarButton('覆盖当前文件');
    expect(saveNew.disabled).toBe(true);
    expect(overwrite.disabled).toBe(true);
    expect(saveNew.title).toContain('只读副本');
    expect(overwrite.title).toContain('不能覆盖原文件');
    expect(container!.textContent).toContain('当前是导入的本体（只读副本）');
    expect(container!.textContent).toContain('请先在页头「导出」得到文件');
  });

  it('点覆盖先出结构化确认框，取消后不发请求、状态不变', () => {
    const fetchSpy = vi.fn();
    vi.stubGlobal('fetch', fetchSpy);
    render();

    click(toolbarButton('覆盖当前文件'));

    const dialog = container!.querySelector<HTMLElement>('[role="dialog"]');
    expect(dialog).not.toBeNull();
    expect(dialog!.textContent).toContain('覆盖当前本体文件？');
    expect(dialog!.textContent).toContain('agent_task_ontology.owl');
    expect(dialog!.textContent).toContain('草图改动会被丢弃');
    expect(container!.querySelectorAll('.overwrite-impact-list li')).toHaveLength(6);
    expect(dialog!.textContent).toContain('确认覆盖 agent_task_ontology.owl');

    const cancel = [...dialog!.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.trim() === '取消')!;
    click(cancel);

    expect(container!.querySelector('[role="dialog"]')).toBeNull();
    expect(fetchSpy).not.toHaveBeenCalled();
    expect(useEditorStore.getState().dirty).toBe(false);
  });

  it('校验不通过时两个入口都不弹确认框、不发请求', () => {
    const fetchSpy = vi.fn();
    vi.stubGlobal('fetch', fetchSpy);
    act(() => {
      useEditorStore.getState().commit({
        ...MODEL,
        classes: [...MODEL.classes, { id: '', label: '坏类', parent: null, description: '' }],
      });
    });
    render();

    click(toolbarButton('覆盖当前文件'));
    expect(container!.querySelector('[role="dialog"]')).toBeNull();
    expect(fetchSpy).not.toHaveBeenCalled();

    click(toolbarButton('生成新文件'));
    expect(container!.querySelector('[role="dialog"]')).toBeNull();
    expect(fetchSpy).not.toHaveBeenCalled();
    expect(container!.textContent).toContain('项校验错误');
  });

  it('确认覆盖后按 overwrite 模式发起保存请求', async () => {
    const fetchSpy = vi.fn(async () => ({
      ok: false,
      status: 500,
      statusText: 'Boom',
      json: async () => ({ detail: 'boom' }),
    }));
    vi.stubGlobal('fetch', fetchSpy);
    render();

    click(toolbarButton('覆盖当前文件'));
    const confirm = [...container!.querySelectorAll<HTMLButtonElement>('[role="dialog"] button')]
      .find((b) => b.textContent?.includes('确认覆盖'))!;
    await act(async () => {
      confirm.click();
      await Promise.resolve();
    });

    expect(fetchSpy).toHaveBeenCalledTimes(1);
    const [url, init] = fetchSpy.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe('/api/ontology/save');
    expect(JSON.parse(String(init.body))).toMatchObject({ mode: 'overwrite' });
    expect(container!.textContent).toContain('保存失败');
  });

  it('生成新文件成功后回执用按钮同款文案，不再出现「另存」', async () => {
    const fetchSpy = vi.fn(async (url: string) => {
      if (String(url) === '/api/ontology/save') {
        return {
          ok: true,
          status: 200,
          statusText: 'OK',
          json: async () => ({
            status: 'ok',
            path: '/tmp/agent_task_ontology-edited.owl',
            filename: 'agent_task_ontology-edited.owl',
            mode: 'new',
            stats: { triples_before: 1183, triples_after: 1323, inferred_added: 140, classes: 27, individuals: 29 },
            materialized: {
              stats: { triples_asserted: 393, triples_materialized: 1183, inferred_added: 790 },
              asserted: { nodes: [], edges: [] },
              inferred: { nodes: [], edges: [] },
            },
          }),
        };
      }
      return { ok: true, status: 200, statusText: 'OK', json: async () => ({ filename: 'agent_task_ontology-edited.owl', content: '' }) };
    });
    vi.stubGlobal('fetch', fetchSpy);
    render();

    click(toolbarButton('生成新文件'));
    // 覆盖 saveModel → source 两段异步链，等一个宏任务把微任务队列排空
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 0));
    });

    expect(container!.textContent).toContain('已保存（生成新文件）');
    expect(container!.textContent).not.toContain('另存');
  });
});

describe('OntologyEditor 互斥公理（#112）', () => {
  function openClass(id: string) {
    const summary = [...container!.querySelectorAll<HTMLElement>('.ef-class-summary')]
      .find((el) => el.textContent?.includes(id))!;
    click(summary);
  }

  it('类编辑框展示「与谁互斥」，无声明时给出空态', () => {
    render();
    openClass('DomainPackage');
    expect(container!.textContent).toContain('与谁互斥');
    expect(container!.querySelector('.ef-disjoint-empty')?.textContent).toContain('未声明互斥');
  });

  it('可以从下拉添加一条互斥公理', () => {
    render();
    openClass('DomainPackage');
    const select = container!.querySelector<HTMLSelectElement>('.ef-disjoint-add')!;
    act(() => {
      select.value = 'Capability';
      select.dispatchEvent(new Event('change', { bubbles: true }));
    });
    expect(useEditorStore.getState().model?.disjoints).toEqual([
      { a: 'DomainPackage', b: 'Capability' },
    ]);
    expect(container!.textContent).toContain('能力');
  });

  it('移除标签会删掉该对互斥（含反向声明）', () => {
    useEditorStore.setState({
      model: {
        ...MODEL,
        disjoints: [
          { a: 'DomainPackage', b: 'Capability' },
          { a: 'Capability', b: 'DomainPackage' },
        ],
      },
    });
    render();
    openClass('DomainPackage');
    const tags = container!.querySelectorAll('.ef-disjoint-tag');
    expect(tags).toHaveLength(1);
    click(container!.querySelector('.ef-disjoint-remove')!);
    expect(useEditorStore.getState().model?.disjoints).toEqual([]);
  });

  it('删除类时一并删除以它为端点的互斥公理，并在通知里说明', () => {
    useEditorStore.setState({
      model: {
        ...MODEL,
        disjoints: [{ a: 'DomainPackage', b: 'Capability' }],
      },
    });
    render();
    openClass('DomainPackage');
    confirmDelete('删除 领域包');

    const model = useEditorStore.getState().model!;
    expect(model.classes.map((c) => c.id)).toEqual(['Capability']);
    expect(model.disjoints).toEqual([]);
    expect(container!.querySelector('.notice-banner')?.textContent).toContain('1 条');
  });
});

describe('OntologyEditor 逆属性（#117 阶段 2）', () => {
  it('设置逆属性会同步另一侧，并清掉冲突的旧对', () => {
    useEditorStore.setState({
      model: {
        ...MODEL,
        objectProps: [
          { id: 'declaresCapability', label: '由某包声明', domain: 'DomainPackage', range: 'Capability', characteristics: [], inverseOf: null },
          { id: 'providedBy', label: '提供者', domain: 'Capability', range: 'DomainPackage', characteristics: [], inverseOf: 'declaresCapability' },
          { id: 'otherRelation', label: '其它关系', domain: 'Capability', range: 'DomainPackage', characteristics: [], inverseOf: null },
        ],
      },
    });
    render();
    click(tabs()[1]);
    click(container!.querySelectorAll('.ef-row-toggle')[0]);

    const select = container!.querySelector<HTMLSelectElement>('select[aria-label="declaresCapability 逆属性"]')!;
    act(() => {
      select.value = 'providedBy';
      select.dispatchEvent(new Event('change', { bubbles: true }));
    });

    const props = useEditorStore.getState().model!.objectProps;
    const byId = Object.fromEntries(props.map((p) => [p.id, p]));
    expect(byId.declaresCapability.inverseOf).toBe('providedBy');
    expect(byId.providedBy.inverseOf).toBe('declaresCapability');
    expect(byId.otherRelation.inverseOf).toBeNull();
  });
});

describe('OntologyEditor 定义类模板（#117 阶段 3）', () => {
  it('展示定义类并支持删除定义（类本身保留）', () => {
    useEditorStore.setState({
      model: {
        ...MODEL,
        classes: [...MODEL.classes, { id: 'DerivedPackage', label: '派生包', parent: null, description: '' }],
        definedClasses: [{
          name: 'DerivedPackage', baseClass: 'DomainPackage',
          property: 'declaresCapability', valueClass: 'Capability',
        }],
      },
    });
    render();

    expect(container!.textContent).toContain('定义类');
    expect(container!.textContent).toContain('DerivedPackage ≡ DomainPackage ⊓ ∃declaresCapability.Capability');
    confirmDelete('删除定义 DerivedPackage');
    expect(useEditorStore.getState().model?.definedClasses).toEqual([]);
    expect(useEditorStore.getState().model?.classes.map((c) => c.id)).toContain('DerivedPackage');
  });

  it('新建定义类会补上类声明与模板三元组', () => {
    render();
    click([...container!.querySelectorAll('button')].find((b) => b.textContent?.includes('新建定义类'))!);

    const name = container!.querySelector<HTMLInputElement>('input[placeholder="如 SeniorAgent"]')!;
    const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!;
    act(() => {
      setter.call(name, 'SeniorPackage');
      name.dispatchEvent(new Event('input', { bubbles: true }));
    });
    click([...container!.querySelectorAll('button')].find((b) => b.textContent === '保存定义')!);

    const model = useEditorStore.getState().model!;
    expect(model.classes.map((c) => c.id)).toContain('SeniorPackage');
    expect(model.definedClasses).toEqual([{
      name: 'SeniorPackage', baseClass: 'DomainPackage',
      property: 'declaresCapability', valueClass: 'DomainPackage',
    }]);
  });
});
