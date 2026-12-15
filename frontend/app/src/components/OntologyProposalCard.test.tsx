import { act } from 'react';
import { createRoot } from 'react-dom/client';
import type { Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import type { AdviceProposalDetail } from '../api/client';
import OntologyProposalCard from './OntologyProposalCard';

/** React 19 的 act 环境标记 */
(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const DETAIL: AdviceProposalDetail = {
  id: 'P1',
  title: '补齐差旅审批约束',
  category: 'axiom',
  category_label: '补公理',
  review: 'pending',
  status: 'draft',
  revision: 0,
  why: '制度要求超过 500 元需部门负责人审批。',
  expected: '新增审批约束推理结论。',
  risk: '无已知风险。',
  diff: {},
  source: [],
  events: [],
};

let root: Root | null = null;
let container: HTMLDivElement | null = null;

beforeEach(() => {
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(() => {
  act(() => root?.unmount());
  root?.unmount();
  container?.remove();
  container = null;
  root = null;
});

function renderSource(source: AdviceProposalDetail['source']) {
  act(() => {
    root!.render(
      <OntologyProposalCard
        detail={{ ...DETAIL, source }}
        actions={[]}
        busy={false}
        note=""
        onNoteChange={() => {}}
        onPreflight={() => {}}
        onConfirmApply={() => {}}
        onAction={() => {}}
      />,
    );
  });
}

describe('建议详情素材引用深链（#622）', () => {
  it('material 依据渲染为 #materials/{file_id} 深链并标出已核验素材', () => {
    renderSource([
      { kind: 'material', ref: 'mat_0001', note: '差旅制度 §3', verified: true },
    ]);

    const link = container!.querySelector<HTMLAnchorElement>('.oa-proposal-material-link')!;
    expect(link).toBeTruthy();
    expect(link.getAttribute('href')).toBe('#materials/mat_0001');
    expect(link.textContent).toBe('mat_0001');
    expect(link.title).toContain('资料页');
    expect(container!.querySelector('.oa-proposal-ok')?.textContent).toBe('已核验素材');
    expect(container!.querySelector('.oa-proposal-bad')).toBeNull();
  });

  it('未能核验的素材引用照常出深链，但明确标「未能核验素材」', () => {
    renderSource([
      { kind: 'material', ref: 'mat_0099', verified: false },
    ]);

    const link = container!.querySelector<HTMLAnchorElement>('.oa-proposal-material-link')!;
    expect(link.getAttribute('href')).toBe('#materials/mat_0099');
    expect(container!.querySelector('.oa-proposal-bad')?.textContent).toBe('未能核验素材');
    expect(container!.querySelector('.oa-proposal-ok')).toBeNull();
  });

  it('text / file 依据仍用 code 展示，不生成资料深链', () => {
    renderSource([
      { kind: 'text', ref: '人工口述', verified: false },
      { kind: 'file', ref: 'notes.md', verified: false },
    ]);

    expect(container!.querySelector('.oa-proposal-material-link')).toBeNull();
    const codes = [...container!.querySelectorAll('.oa-proposal-source code')]
      .map((node) => node.textContent);
    expect(codes).toEqual(['人工口述', 'notes.md']);
  });
});
