import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import {
  buildInferenceNotice,
  dismissNotice,
  isNoticeDismissed,
  restoreNotice,
} from './inferenceBanner';
import type { NoticeSnapshot } from './inferenceBanner';

/** agent_task 基线（#54/#55 实测）等比的假数据：64 断言边 + 22 推理边（10 条 can_execute）。 */
function snapshotWith(canExecuteCount: number): NoticeSnapshot {
  const inferred = [
    ...Array.from({ length: canExecuteCount }, () => ({ label: 'can_execute' })),
    ...Array.from({ length: 6 }, () => ({ label: 'depends_on' })),
    ...Array.from({ length: 6 }, () => ({ label: 'required_by' })),
  ];
  return {
    asserted: { edges: Array.from({ length: 64 }, (_, i) => ({ label: `rel${i}` })) },
    inferred: { edges: inferred },
    stats: { triples_asserted: 233, triples_materialized: 778, inferred_added: 545 },
  };
}

// sessionStorage 在 jsdom 中可直接读写；测试前后各清一次，别让状态跨用例泄漏。
beforeEach(() => {
  sessionStorage.clear();
});

afterEach(() => {
  sessionStorage.clear();
});

describe('buildInferenceNotice：计数全部来自数据，禁止常量', () => {
  it('文案 A（全貌）：并集连线数、新增数、can_execute 条数正确，口径说明在悬浮提示', () => {
    const text = buildInferenceNotice(snapshotWith(10), 'materialized')!;

    // #650 P1-2：全量与当前视图并列可解释，不抹掉任一真实数字
    expect(text.lead).toContain('全量 86（声明 64 + 推理 22）· 当前视图 86（去重，部分骨架折叠进节点）');
    expect(text.lead).toContain('其中 10 条是「谁能做这个任务」');
    expect(text.action).toContain('点它或「看一条推理依据」查前提链');
    // 三元组与连线的口径差不占正文，收进悬浮提示（#131）
    expect(text.detail).toContain('545 个推理三元组在图上表现为 22 条连线');
    expect(text.detail).toContain('全量 = 声明边 64 条 + 推理边 22 条');
    expect(text.lead).not.toContain('545 个推理三元组');
  });

  it('全量 vs 当前视图：可见边数由画布上报，缺省时回退为总边数', () => {
    const withVisible = buildInferenceNotice(snapshotWith(10), 'materialized', false, 48)!;
    expect(withVisible.lead).toContain('全量 86（声明 64 + 推理 22）· 当前视图 48（去重，部分骨架折叠进节点）');
    expect(withVisible.detail).toContain('当前视图 48 条');

    const fallback = buildInferenceNotice(snapshotWith(10), 'materialized', false, null)!;
    expect(fallback.lead).toContain('当前视图 86');
  });

  it('文案 B（原始）：断言数 / 隐藏的推理数正确，指向「推理全貌」', () => {
    const text = buildInferenceNotice(snapshotWith(10), 'asserted')!;

    expect(text.lead).toContain('当前只显示声明过的 64 条连线');
    expect(text.lead).toContain('另有 22 条推理新增（10 条「谁能做这个任务」）');
    expect(text.action).toContain('点「推理全貌」可见');
  });

  it('文案 C（新增）：只讲推理边与缺失的断言边', () => {
    const text = buildInferenceNotice(snapshotWith(10), 'diff')!;

    expect(text.lead).toContain('这里只有推理新增的 22 条连线；声明过的 64 条已隐藏');
    expect(text.action).toContain('点「推理全貌」看声明与推理叠加');
  });

  it('数据变化数字跟着变（抓硬编码常量）：换一组数据 / 无 can_execute 的领域', () => {
    const other = snapshotWith(0);
    other.asserted = { edges: Array.from({ length: 31 }, (_, i) => ({ label: `x${i}` })) };
    other.inferred = { edges: Array.from({ length: 7 }, () => ({ label: 'has_root_cause' })) };
    other.stats = { triples_asserted: 100, triples_materialized: 180, inferred_added: 80 };

    const a = buildInferenceNotice(other, 'materialized')!;
    expect(a.lead).toContain('全量 38（声明 31 + 推理 7）· 当前视图 38（去重，部分骨架折叠进节点）');
    // 没有 can_execute 边（如 fault_diag）→ 不出现领域句，也不出现 0 条的空话
    expect(a.lead).not.toContain('谁能做这个任务');
    expect(a.detail).toContain('80 个推理三元组');
  });

  it('generic 模式：三个视图都不出现领域措辞，数字保留', () => {
    for (const viewMode of ['materialized', 'asserted', 'diff'] as const) {
      const text = buildInferenceNotice(snapshotWith(10), viewMode, true)!;
      expect(`${text.lead}${text.action}`).not.toContain('谁能做这个任务');
      expect(text.lead).toContain('22');
      expect(text.lead).toContain('64');
    }
  });

  it('stats 未加载（null）→ 不渲染', () => {
    const mat = snapshotWith(10);
    mat.stats = null;
    expect(buildInferenceNotice(mat, 'materialized')).toBeNull();
  });
});

describe('关闭标记：sessionStorage 读写（本次会话内有效）', () => {
  it('默认未关闭；dismiss 后置位并写入 sessionStorage；restore 后清除', () => {
    expect(isNoticeDismissed()).toBe(false);

    dismissNotice();
    expect(isNoticeDismissed()).toBe(true);
    expect(sessionStorage.getItem('ontology:inference-banner:dismissed')).toBe('1');

    restoreNotice();
    expect(isNoticeDismissed()).toBe(false);
    expect(sessionStorage.getItem('ontology:inference-banner:dismissed')).toBeNull();
  });
});
