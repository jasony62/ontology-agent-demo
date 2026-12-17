/**
 * 图谱分组 → 配色与图例。
 *
 * 这里刻意只做纯计算，不碰 React、不碰 cytoscape：**配色规则可测**，
 * 而"某个节点为什么是绿的"这类问题不该只能靠肉眼看图回答。
 *
 * 为什么颜色由前端定而不由领域声明：
 *   领域知道"哪些类算一组"（业务事实），不知道"用户看的是深色还是浅色主题"
 *   （呈现事实）。让领域在 config 里写色值，等于把主题耦合进业务配置，
 *   换皮肤要改每个领域包。
 */

import type { GraphGroup } from '../api/client';

/** 分组调色板：顺序稳定，第 n 组取第 n 色，与领域声明顺序一致 */
export const GROUP_PALETTE = [
  '#3f6f8a', // 石青
  '#c07f36', // 赭黄
  '#4f6fa8', // 靛蓝
  '#a9545c', // 砖红
  '#6f7a3f', // 橄榄
  '#8a6142', // 棕
  '#4f7d7a', // 灰青
  '#7d7f8a', // 石墨
] as const;

// 语义色（推理青 #2f8f6b / 结构紫 #7a6fb0 / 警示锈红 #d83b01 / 成功绿 #107c10）
// 不进入这张调色板：节点色只表示"属于哪个分组"，线色才表示"从哪来"。
// 两者共用同一个绿或紫，会让刚学会"绿=推出来的"的读者立刻推翻自己的理解。

/** 超出调色板长度的分组循环取色：宁可两组同色，也不让后来的组无声无色 */
export function groupColor(index: number): string {
  return GROUP_PALETTE[index % GROUP_PALETTE.length];
}

/**
 * 回落用的两色（领域未声明分组、或节点是类时）。
 *
 * 与 GROUP_PALETTE 放在一起导出，是为了让「图例」和「画布」读同一份常量——
 * 这两处一旦各写一份十六进制，改色时必然漏掉一处，而症状只是"图例颜色对不上"，
 * 没人会为它开 issue。
 */
export const CLASS_COLOR = '#4a90a4';
// 未分组个体回落中性灰蓝：与「任务」赭黄 / 类青绿都拉开距离，且在图例有对应项
export const INDIVIDUAL_COLOR = '#6b7785';

/** 推理新增（边 + 节点）的语义色；与分组调色板严格不重叠 */
export const INFERRED_COLOR = '#2f8f6b';

/** 结构边（subClassOf 类层级 / rdf:type 实例归类）配色，图例与画布共用 */
export const STRUCTURE_EDGE_COLOR = '#7a6fb0';

export interface LegendItem {
  name: string;
  label: string;
  color: string;
  count: number;
}

/**
 * 图例点击聚焦的目标。
 *
 * `class` / `individual` 是节点自身类型；`group` 是领域声明的分组（成员是个体）。
 * 之所以不用「颜色」当筛选键：分组数超过调色板长度时会循环取色，
 * 两个组同色就会一起亮——按名字筛才不会串组。
 */
export type LegendFocus =
  | { kind: 'class' }
  | { kind: 'individual' }
  | { kind: 'group'; name: string };

/** 两个图例聚焦目标是否相同：再次点击同一项 = 取消聚焦 */
export function sameLegendFocus(current: LegendFocus | null, next: LegendFocus): boolean {
  if (!current || current.kind !== next.kind) return false;
  if (current.kind === 'group' && next.kind === 'group') return current.name === next.name;
  return true;
}

export interface GroupView {
  /** 个体短名 → 颜色。类节点不走这张表（类统一用一种颜色） */
  colorOf: Map<string, string>;
  /** 个体短名 → 所属分组名。图例点击聚焦时用它反查成员，与 colorOf 共用「先声明者赢」 */
  groupOf: Map<string, string>;
  /** 图例项：只含**有成员**的组 */
  legend: LegendItem[];
}

/**
 * 由后端声明构造「个体上色表 + 图例」。
 *
 * 两条取舍：
 *  - 空组不进图例。图例是读图的索引，摆一个 0 项的"处置措施"只会让人
 *    以为图漏渲染了；组成员为空说明当前本体确实没有这些个体。
 *  - 同名成员出现在多个组时，**先声明的组赢**（`if (!colorOf.has(x))`）。
 *    重复归属多半是配置写重了，静默取后者会让颜色随声明顺序抖动，
 *    而先到先得更可预期——真要排查，看 config 一眼就能发现。
 */
export function buildGroupView(groups: GraphGroup[]): GroupView {
  const colorOf = new Map<string, string>();
  const groupOf = new Map<string, string>();
  const legend: LegendItem[] = [];

  groups.forEach((group, index) => {
    const members = group.members ?? [];
    if (members.length === 0) return;
    const color = groupColor(index);
    for (const name of members) {
      if (!colorOf.has(name)) {
        colorOf.set(name, color);
        groupOf.set(name, group.name);
      }
    }
    legend.push({
      name: group.name,
      // label 缺失（本体没写 rdfs:label）时回落组名，不让图例出现空白
      label: (group.label ?? '').trim() || group.name,
      color,
      count: members.length,
    });
  });

  return { colorOf, groupOf, legend };
}
