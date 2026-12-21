import { describe, expect, it } from 'vitest';
import {
  ACCESS_TABS,
  DOMAINS_TABS,
  CQ_TABS,
  MATERIALS_TABS,
  ONTOLOGY_TABS,
  PRIMARY_NAV,
  adviceHash,
  canonicalizeHash,
  graphFocusHash,
  parseRoute,
  resolveDomainDisplayName,
  resolveLegacyRoute,
  routeHash,
  routeTitle,
} from './routes';

describe('五对象路由解析（#637）', () => {
  it('#738 / #737 一级导航按生命周期固定为 概览 / 领域包 / 资料 / CQ / 本体 / 接入，每个对象使用同一套 Tab 列表', () => {
    expect(PRIMARY_NAV.map((item) => item.label)).toEqual(['概览', '领域包', '资料', 'CQ', '本体', '接入']);
    expect(PRIMARY_NAV.map((item) => item.object)).toEqual(['overview', 'domains', 'materials', 'cq', 'ontology', 'access']);
    expect(PRIMARY_NAV.map((item) => item.href)).toEqual([
      '#/overview', '#/domains/installed', '#/materials', '#/cq', '#/ontology/graph', '#/access/roster',
    ]);
    expect(ONTOLOGY_TABS.map((tab) => tab.label)).toEqual(['图谱', '编辑', '改进建议', '质量', '说明']);
    expect(MATERIALS_TABS.map((tab) => tab.label)).toEqual(['资料', '原料审核']);
    expect(CQ_TABS.map((tab) => tab.label)).toEqual(['概览', '题目', '训练']);
    expect(DOMAINS_TABS.map((tab) => tab.label)).toEqual(['已安装', '开发中', '导入本体', '安装记录 / 审计']);
    expect(DOMAINS_TABS.map((tab) => tab.href)).toEqual([
      '#/domains/installed', '#/domains/projects', '#/domains/imported', '#/domains/audit',
    ]);
    expect(DOMAINS_TABS.some((tab) => tab.key === 'domains-contracts')).toBe(false);
    expect(ACCESS_TABS.map((tab) => tab.label)).toEqual(['名册', '智能体与岗位', 'MCP 配置']);
  });

  it('规范地址解析出对象、视图、query、能力卡 id / 资料 id 与面包屑', () => {
    const overview = parseRoute('#/overview');
    expect(overview).toMatchObject({ name: 'overview', object: 'overview', path: '/overview', title: '概览' });

    const cap = parseRoute('#/overview/capability/modeling-advice?from=table');
    expect(cap).toMatchObject({
      name: 'capability', object: 'overview', capabilityId: 'modeling-advice', title: '能力卡',
    });
    expect(cap.params.get('from')).toBe('table');
    expect(cap.breadcrumbs.map((crumb) => crumb.label)).toEqual(['概览', '能力卡']);

    const graph = parseRoute('#/ontology/graph?focus=t_login_dev');
    expect(graph).toMatchObject({ name: 'ontology-graph', object: 'ontology', title: '图谱' });
    expect(graph.params.get('focus')).toBe('t_login_dev');
    expect(graph.breadcrumbs[0]).toMatchObject({ label: '本体', hash: '#/ontology/graph' });

    expect(parseRoute('#/ontology/edit').name).toBe('ontology-edit');
    expect(parseRoute('#/ontology/advice?review=pending')).toMatchObject({
      name: 'ontology-advice', object: 'ontology', title: '改进建议',
    });
    expect(parseRoute('#/ontology/quality').name).toBe('ontology-quality');
    expect(parseRoute('#/ontology/guide').name).toBe('ontology-guide');

    const materials = parseRoute('#/materials');
    expect(materials).toMatchObject({ name: 'materials', object: 'materials', title: '资料' });
    const material = parseRoute('#/materials/mat_0001?status=failed');
    expect(material).toMatchObject({
      name: 'materials', object: 'materials', materialId: 'mat_0001', hash: '#/materials/mat_0001?status=failed',
    });
    expect(material.breadcrumbs.map((crumb) => crumb.label)).toEqual(['资料', 'mat_0001']);
    const extracts = parseRoute('#/materials/extracts?status=raw');
    expect(extracts).toMatchObject({
      name: 'materials-extracts', object: 'materials', title: '原料审核', hash: '#/materials/extracts?status=raw',
    });

    expect(parseRoute('#/cq').name).toBe('cq-overview');
    expect(parseRoute('#/cq/cases?gap=待裁定')).toMatchObject({
      name: 'cq-cases', object: 'cq', title: '题目',
    });
    expect(parseRoute('#/cq/training').name).toBe('cq-training');

    expect(parseRoute('#/domains').name).toBe('domains-installed');
    expect(parseRoute('#/domains').object).toBe('domains');
    expect(parseRoute('#/domains').hash).toBe('#/domains/installed');
    expect(parseRoute('#/domains/projects?project=p1')).toMatchObject({
      name: 'domains-projects', object: 'domains', title: '开发中',
    });
    expect(parseRoute('#/domains/projects?project=p1').params.get('project')).toBe('p1');
    expect(parseRoute('#/domains/imported').name).toBe('domains-imported');
    // #695 旧深链：#/domains/contracts → 已安装 + devdocs=1（自动打开开发规范）
    const oldContracts = parseRoute('#/domains/contracts');
    expect(oldContracts.name).toBe('domains-installed');
    expect(oldContracts.hash).toBe('#/domains/installed?devdocs=1');
    expect(oldContracts.params.get('devdocs')).toBe('1');
    expect(oldContracts.breadcrumbs[0]).toMatchObject({ label: '领域包', hash: '#/domains/installed' });
    expect(resolveLegacyRoute('#/domains/contracts')).toBe('#/domains/installed?devdocs=1');
    expect(parseRoute('#/domains/audit')).toMatchObject({ name: 'domains-audit', title: '安装记录 / 审计' });

    expect(parseRoute('#/access/roster').name).toBe('access-roster');
    expect(parseRoute('#/access/roles?role=AU')).toMatchObject({
      name: 'access-roles', object: 'access', title: '智能体与岗位',
    });
    expect(parseRoute('#/access/mcp').name).toBe('access-mcp');
  });

  it('#/cq/overview 作为概览别名被接受并规范到 #/cq', () => {
    const route = parseRoute('#/cq/overview');
    expect(route.name).toBe('cq-overview');
    expect(route.object).toBe('cq');
    expect(route.hash).toBe('#/cq');
  });

  it('未知地址落到 404 视图而不是静默吞回首页', () => {
    const route = parseRoute('#/does/not/exist?x=1');
    expect(route.name).toBe('not-found');
    expect(route.object).toBeNull();
    expect(route.title).toBe('未找到页面');
    expect(route.hash).toBe('#/does/not/exist?x=1');
    expect(route.breadcrumbs.map((crumb) => crumb.label)).toEqual(['未找到页面']);
  });
});

describe('旧地址兼容层（至少保留两个发布版本）', () => {
  it('空地址 / #home / #/ 映射到概览并保留 query', () => {
    expect(resolveLegacyRoute('')).toBe('#/overview');
    expect(resolveLegacyRoute('#home')).toBe('#/overview');
    expect(resolveLegacyRoute('#home?tab=1')).toBe('#/overview?tab=1');
    expect(resolveLegacyRoute('#/')).toBe('#/overview');
    expect(resolveLegacyRoute('#/?from=old')).toBe('#/overview?from=old');
  });

  it('#graph / #guide / #agents / #cq* / #materials* 映射到新地址并保留 query', () => {
    expect(resolveLegacyRoute('#graph')).toBe('#/ontology/graph');
    expect(resolveLegacyRoute('#graph?focus=t_login')).toBe('#/ontology/graph?focus=t_login');
    expect(resolveLegacyRoute('#graph?advice=pending')).toBe('#/ontology/advice?review=pending');
    expect(resolveLegacyRoute('#graph?advice=pending&category=rule')).toBe(
      '#/ontology/advice?category=rule&review=pending',
    );
    expect(resolveLegacyRoute('#guide')).toBe('#/ontology/guide');
    expect(resolveLegacyRoute('#guide?x=1')).toBe('#/ontology/guide?x=1');
    expect(resolveLegacyRoute('#agents')).toBe('#/access/roster');
    expect(resolveLegacyRoute('#agents?role=AU')).toBe('#/access/roster?role=AU');
    expect(resolveLegacyRoute('#cq')).toBe('#/cq');
    expect(resolveLegacyRoute('#cq/cases?q=登录&gap=未通过')).toBe('#/cq/cases?q=登录&gap=未通过');
    expect(resolveLegacyRoute('#cq/training')).toBe('#/cq/training');
    expect(resolveLegacyRoute('#materials?status=failed')).toBe('#/materials?status=failed');
    expect(resolveLegacyRoute('#materials/extracts?status=raw')).toBe('#/materials/extracts?status=raw');
    expect(resolveLegacyRoute('#materials/mat_0001')).toBe('#/materials/mat_0001');
    expect(resolveLegacyRoute('#/domains')).toBe('#/domains/installed');
    expect(resolveLegacyRoute('#/domains?tab=projects')).toBe('#/domains/installed?tab=projects');
  });

  it('规范地址不重复映射；canonicalizeHash 未知地址保持原样', () => {
    expect(resolveLegacyRoute('#/ontology/graph')).toBeNull();
    expect(resolveLegacyRoute('#/overview')).toBeNull();
    expect(canonicalizeHash('#/ontology/guide')).toBe('#/ontology/guide');
    expect(canonicalizeHash('#unknown')).toBe('#unknown');
    expect(parseRoute('#graph?advice=pending').hash).toBe('#/ontology/advice?review=pending');
  });
});

describe('标题、领域展示名与 hash 构造', () => {
  it('页面标题格式为「视图 · 领域 · 本体工作台」', () => {
    expect(routeTitle(parseRoute('#/overview'), '智能体任务领域'))
      .toBe('概览 · 智能体任务领域 · 本体工作台');
    expect(routeTitle(parseRoute('#/ontology/quality'), '导入的本体'))
      .toBe('质量 · 导入的本体 · 本体工作台');
    expect(routeTitle(parseRoute('#/unknown'), '')).toBe('未找到页面 · — · 本体工作台');
  });

  it('#737 领域展示名以 /api/domains（domainInfo）为单一事实源，其次 guide.display_name，再回退 current / —', () => {
    expect(resolveDomainDisplayName({ display_name: '旧说明' }, { display_name: '新领域包', current: 'x' }))
      .toBe('新领域包');
    expect(resolveDomainDisplayName({ display_name: '智能体任务编排' }, null))
      .toBe('智能体任务编排');
    expect(resolveDomainDisplayName({}, { display_name: '导入的本体', current: 'imported' }))
      .toBe('导入的本体');
    expect(resolveDomainDisplayName(null, { current: 'agent_task' })).toBe('agent_task');
    expect(resolveDomainDisplayName(null, null)).toBe('—');
  });

  it('routeHash 省略空值并正确编码；graphFocusHash / adviceHash 生成规范地址', () => {
    expect(routeHash('/materials', { status: '' })).toBe('#/materials');
    expect(routeHash('/materials', { status: 'failed' })).toBe('#/materials?status=failed');
    expect(routeHash('/materials/extracts', { status: 'raw' })).toBe('#/materials/extracts?status=raw');
    const tricky = 'http://example.org/onto#Agent_1';
    const focus = graphFocusHash(tricky);
    expect(parseRoute(focus).params.get('focus')).toBe(tricky);
    expect(adviceHash('pending')).toBe('#/ontology/advice?review=pending');
    expect(adviceHash()).toBe('#/ontology/advice');
  });
});
