import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  DEFAULT_GRAPH_PREFS,
  GRAPH_PREFS_KEY,
  loadGraphPrefs,
  resetGraphPrefs,
  saveGraphPrefs,
} from './graphPrefs';

beforeEach(() => {
  window.localStorage.clear();
});

afterEach(() => {
  vi.restoreAllMocks();
  window.localStorage.clear();
});

describe('#635 / #656 图谱画布偏好读写', () => {
  it('无键时回落默认 60 / 11 / 12', () => {
    expect(loadGraphPrefs()).toEqual({ nodeSeparation: 60, fontSize: 11, labelDensity: 12 });
    expect(DEFAULT_GRAPH_PREFS).toEqual({ nodeSeparation: 60, fontSize: 11, labelDensity: 12 });
  });

  it('保存后按完整对象读回（含标签密度）', () => {
    saveGraphPrefs({ nodeSeparation: 90, fontSize: 13, labelDensity: 24 });
    expect(window.localStorage.getItem(GRAPH_PREFS_KEY)).toBe(
      JSON.stringify({ nodeSeparation: 90, fontSize: 13, labelDensity: 24 }),
    );
    expect(loadGraphPrefs()).toEqual({ nodeSeparation: 90, fontSize: 13, labelDensity: 24 });
  });

  it('#656 G2 旧偏好缺 labelDensity：字段级补默认 12，保留合法间距 / 字号', () => {
    window.localStorage.setItem(
      GRAPH_PREFS_KEY,
      JSON.stringify({ nodeSeparation: 90, fontSize: 13 }),
    );
    expect(loadGraphPrefs()).toEqual({ nodeSeparation: 90, fontSize: 13, labelDensity: 12 });
  });

  it('恢复默认移除存储键并回到默认值', () => {
    saveGraphPrefs({ nodeSeparation: 40, fontSize: 10, labelDensity: 30 });
    resetGraphPrefs();
    expect(window.localStorage.getItem(GRAPH_PREFS_KEY)).toBeNull();
    expect(loadGraphPrefs()).toEqual(DEFAULT_GRAPH_PREFS);
  });

  it('#665 手动布局映射与三项基础偏好互不覆盖，空映射不写入', () => {
    saveGraphPrefs({
      nodeSeparation: 90,
      fontSize: 13,
      labelDensity: 24,
      manualStrategies: { 'agent_task::diff': 'hierarchy' },
    });
    expect(JSON.parse(window.localStorage.getItem(GRAPH_PREFS_KEY)!)).toEqual({
      nodeSeparation: 90,
      fontSize: 13,
      labelDensity: 24,
      manualStrategies: { 'agent_task::diff': 'hierarchy' },
    });
    expect(loadGraphPrefs()).toEqual({
      nodeSeparation: 90,
      fontSize: 13,
      labelDensity: 24,
      manualStrategies: { 'agent_task::diff': 'hierarchy' },
    });

    saveGraphPrefs({ nodeSeparation: 90, fontSize: 13, labelDensity: 24, manualStrategies: {} });
    expect(JSON.parse(window.localStorage.getItem(GRAPH_PREFS_KEY)!)).toEqual({
      nodeSeparation: 90,
      fontSize: 13,
      labelDensity: 24,
    });
  });

  it('#665 旧对象补 labelDensity 时同时保留合法手动映射，非法映射值被剔除', () => {
    window.localStorage.setItem(
      GRAPH_PREFS_KEY,
      JSON.stringify({
        nodeSeparation: 90,
        fontSize: 13,
        manualStrategies: {
          'agent_task::diff': 'hierarchy',
          'bad::key': 'not-a-strategy',
          'other::key': 'cluster-overview',
        },
      }),
    );
    expect(loadGraphPrefs()).toEqual({
      nodeSeparation: 90,
      fontSize: 13,
      labelDensity: 12,
      manualStrategies: {
        'agent_task::diff': 'hierarchy',
        'other::key': 'cluster-overview',
      },
    });

    window.localStorage.setItem(
      GRAPH_PREFS_KEY,
      JSON.stringify({
        nodeSeparation: 90,
        fontSize: 13,
        labelDensity: 12,
        manualStrategies: { 'bad::key': 'nope' },
      }),
    );
    expect(loadGraphPrefs()).toEqual({ nodeSeparation: 90, fontSize: 13, labelDensity: 12 });
  });
});

describe('#676 图例卡折叠偏好 legendCollapsed', () => {
  it('默认无该键（展开）；仅折叠时写入 true，展开 / 缺省不写', () => {
    expect(loadGraphPrefs()).not.toHaveProperty('legendCollapsed');
    expect(DEFAULT_GRAPH_PREFS).not.toHaveProperty('legendCollapsed');

    saveGraphPrefs({ nodeSeparation: 60, fontSize: 11, labelDensity: 12, legendCollapsed: true });
    expect(window.localStorage.getItem(GRAPH_PREFS_KEY)).toBe(
      JSON.stringify({ nodeSeparation: 60, fontSize: 11, labelDensity: 12, legendCollapsed: true }),
    );
    expect(loadGraphPrefs()).toEqual({
      nodeSeparation: 60, fontSize: 11, labelDensity: 12, legendCollapsed: true,
    });

    saveGraphPrefs({ nodeSeparation: 60, fontSize: 11, labelDensity: 12, legendCollapsed: false });
    expect(JSON.parse(window.localStorage.getItem(GRAPH_PREFS_KEY)!)).not.toHaveProperty('legendCollapsed');
    expect(window.localStorage.getItem(GRAPH_PREFS_KEY)).toBe(
      JSON.stringify({ nodeSeparation: 60, fontSize: 11, labelDensity: 12 }),
    );
    expect(loadGraphPrefs()).toEqual({ nodeSeparation: 60, fontSize: 11, labelDensity: 12 });
  });

  it('旧偏好缺 legendCollapsed：字段级兼容展开，保留合法基础偏好与手动布局映射', () => {
    window.localStorage.setItem(
      GRAPH_PREFS_KEY,
      JSON.stringify({
        nodeSeparation: 90,
        fontSize: 13,
        labelDensity: 24,
        manualStrategies: { 'agent_task::diff': 'hierarchy' },
      }),
    );
    expect(loadGraphPrefs()).toEqual({
      nodeSeparation: 90,
      fontSize: 13,
      labelDensity: 24,
      manualStrategies: { 'agent_task::diff': 'hierarchy' },
    });
  });

  it('legendCollapsed 非法值忽略不整体回落（仅显式 true 生效）', () => {
    window.localStorage.setItem(
      GRAPH_PREFS_KEY,
      JSON.stringify({ nodeSeparation: 90, fontSize: 13, labelDensity: 24, legendCollapsed: 'yes' }),
    );
    expect(loadGraphPrefs()).toEqual({ nodeSeparation: 90, fontSize: 13, labelDensity: 24 });

    window.localStorage.setItem(
      GRAPH_PREFS_KEY,
      JSON.stringify({ nodeSeparation: 90, fontSize: 13, labelDensity: 24, legendCollapsed: false }),
    );
    expect(loadGraphPrefs()).toEqual({ nodeSeparation: 90, fontSize: 13, labelDensity: 24 });
  });

  it('恢复默认移除存储键，折叠状态回到展开', () => {
    saveGraphPrefs({ nodeSeparation: 60, fontSize: 11, labelDensity: 12, legendCollapsed: true });
    resetGraphPrefs();
    expect(window.localStorage.getItem(GRAPH_PREFS_KEY)).toBeNull();
    expect(loadGraphPrefs()).not.toHaveProperty('legendCollapsed');
  });
});

describe('#635 / #656 图谱画布偏好坏值回落', () => {
  it.each([
    ['坏 JSON', '{ not json'],
    ['字符串字段', JSON.stringify({ nodeSeparation: '60', fontSize: 11 })],
    ['间距为 0', JSON.stringify({ nodeSeparation: 0, fontSize: 11 })],
    ['间距 999', JSON.stringify({ nodeSeparation: 999, fontSize: 11 })],
    ['字号 999', JSON.stringify({ nodeSeparation: 60, fontSize: 999 })],
    ['一项非法时整体回落', JSON.stringify({ nodeSeparation: 40, fontSize: 999 })],
    ['密度 3', JSON.stringify({ nodeSeparation: 60, fontSize: 11, labelDensity: 3 })],
    ['密度 61', JSON.stringify({ nodeSeparation: 60, fontSize: 11, labelDensity: 61 })],
    ['密度非数字', JSON.stringify({ nodeSeparation: 60, fontSize: 11, labelDensity: '12' })],
    ['显式非法密度整体回落', JSON.stringify({ nodeSeparation: 40, fontSize: 13, labelDensity: 999 })],
    ['非对象', JSON.stringify([60, 11])],
  ])('%s → 整体回落默认', (_label, raw) => {
    window.localStorage.setItem(GRAPH_PREFS_KEY, raw);
    expect(loadGraphPrefs()).toEqual(DEFAULT_GRAPH_PREFS);
  });

  it('读写抛异常时不崩溃，写失败静默忽略', () => {
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
      throw new Error('denied');
    });
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new Error('denied');
    });
    vi.spyOn(Storage.prototype, 'removeItem').mockImplementation(() => {
      throw new Error('denied');
    });
    expect(loadGraphPrefs()).toEqual(DEFAULT_GRAPH_PREFS);
    expect(() => saveGraphPrefs({ nodeSeparation: 60, fontSize: 13, labelDensity: 12 })).not.toThrow();
    expect(() => resetGraphPrefs()).not.toThrow();
  });
});
