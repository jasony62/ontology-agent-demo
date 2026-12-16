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

describe('#635 图谱画布偏好读写', () => {
  it('无键时回落默认 60 / 11', () => {
    expect(loadGraphPrefs()).toEqual({ nodeSeparation: 60, fontSize: 11 });
    expect(DEFAULT_GRAPH_PREFS).toEqual({ nodeSeparation: 60, fontSize: 11 });
  });

  it('保存后按完整对象读回', () => {
    saveGraphPrefs({ nodeSeparation: 90, fontSize: 13 });
    expect(window.localStorage.getItem(GRAPH_PREFS_KEY)).toBe(
      JSON.stringify({ nodeSeparation: 90, fontSize: 13 }),
    );
    expect(loadGraphPrefs()).toEqual({ nodeSeparation: 90, fontSize: 13 });
  });

  it('恢复默认移除存储键并回到默认值', () => {
    saveGraphPrefs({ nodeSeparation: 40, fontSize: 10 });
    resetGraphPrefs();
    expect(window.localStorage.getItem(GRAPH_PREFS_KEY)).toBeNull();
    expect(loadGraphPrefs()).toEqual(DEFAULT_GRAPH_PREFS);
  });
});

describe('#635 图谱画布偏好坏值回落', () => {
  it.each([
    ['坏 JSON', '{ not json'],
    ['字符串字段', JSON.stringify({ nodeSeparation: '60', fontSize: 11 })],
    ['间距为 0', JSON.stringify({ nodeSeparation: 0, fontSize: 11 })],
    ['间距 999', JSON.stringify({ nodeSeparation: 999, fontSize: 11 })],
    ['字号 999', JSON.stringify({ nodeSeparation: 60, fontSize: 999 })],
    ['一项非法时整体回落', JSON.stringify({ nodeSeparation: 40, fontSize: 999 })],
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
    expect(() => saveGraphPrefs({ nodeSeparation: 60, fontSize: 13 })).not.toThrow();
    expect(() => resetGraphPrefs()).not.toThrow();
  });
});
