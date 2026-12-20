import { useCallback, useEffect, useMemo, useState } from 'react';
import { api, ApiError } from '../api/client';
import type {
  AdviceDetailResponse,
  AdviceListResponse,
  AdvicePreflight,
  AdviceProposal,
  AdviceRequestCard,
  AdviceRoundPreview,
  CqRoundListResponse,
} from '../api/client';
import { useDialogA11y } from '../lib/useDialogA11y';
import OntologyAdviceConfigModal from './OntologyAdviceConfigModal';
import OntologyAdviceTimeline from './OntologyAdviceTimeline';
import OntologyProposalCard from './OntologyProposalCard';

/**
 * 改进建议面板（#391 / #393 / #544）：列表 38% + 详情 62%。
 *
 * 数据边界：
 *  - 状态、可用动作、预检结果全部来自后端；前端不自造动作码或状态；
 *  - 采纳是两步（预检 → 确认写盘），第一期刻意保留这一步；
 *  - 「＋ 请求提议」登记结构化任务单，不代智能体创作；
 *  - 请求三态中文词读后端 `status_label`，前端不另拼一套；
 *  - 轮次开 / 收与判据预览复用 CQ 页的交互资产，预览只读、不改事件流。
 */
export interface OntologyProposalPanelProps {
  /** 采纳写盘后通知外层刷新图谱 / 本体 / 说明页。 */
  onApplied?: () => void;
  /** 待审数变化（页头 / 图标条 / tab 角标同源）。 */
  onPendingChange?: (count: number) => void;
  /** 从领域页体检卡带过来的上下文：预选类别筛选。 */
  initialCategory?: string;
  /** #632：首页徽标 / 深链带入的审核态筛选（如 `pending`）。 */
  initialReview?: string;
  /** #395：人确认刷新后递增，触发面板重读（不从页面重建） */
  refreshToken?: number;
  /** #395：面板自身的写操作也会改资产指纹，完成后重置父级探测基线 */
  onBaselineReset?: () => void;
  /** #637：筛选变化同步到路由 query（同视图 replaceState）。 */
  onReviewChange?: (review: string) => void;
  onCategoryChange?: (category: string) => void;
}

const REVIEW_OPTIONS = [
  { value: '', label: '全部审核态' },
  { value: 'pending', label: '待审核' },
  { value: 'approved', label: '已通过' },
  { value: 'rejected', label: '已拒绝' },
];

const STATUS_OPTIONS = [
  { value: '', label: '全部运营态' },
  { value: 'draft', label: '草稿' },
  { value: 'applied', label: '已落地' },
];

const CATEGORY_OPTIONS = [
  { value: '', label: '全部类别' },
  { value: 'axiom', label: '补公理' },
  { value: 'terminology', label: '术语与层级' },
  { value: 'instance', label: '实例数据' },
  { value: 'hygiene', label: '命名与注释' },
  { value: 'other', label: '其他' },
];

const REQUEST_STATUS_OPTIONS = [
  { value: 'pending', label: '待响应' },
  { value: 'answered', label: '已响应' },
  { value: 'withdrawn', label: '已撤销' },
  { value: '', label: '待响应 + 已响应' },
];

const ROUND_OUTCOME_LABELS: Record<string, string> = {
  closed: '正常结束',
  carried: '带到下一轮',
  abandoned: '放弃本轮',
};

const CRITERION_RESULT_LABELS: Record<string, string> = {
  pass: '通过',
  fail: '未通过',
  deferred: '未跑',
  unverified: '无法核对',
  not_applicable: '不适用',
};

const REQUEST_STATUS_LABELS: Record<string, string> = {
  pending: '待响应',
  answered: '已响应',
  withdrawn: '已撤销',
};

export default function OntologyProposalPanel({
  onApplied,
  onPendingChange,
  initialCategory = '',
  initialReview = '',
  refreshToken = 0,
  onBaselineReset,
  onReviewChange,
  onCategoryChange,
}: OntologyProposalPanelProps) {
  const [list, setList] = useState<AdviceListResponse | null>(null);
  const [detail, setDetail] = useState<AdviceDetailResponse | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [review, setReview] = useState(initialReview);
  const [status, setStatus] = useState('');
  const [category, setCategory] = useState(initialCategory);
  const [requestStatus, setRequestStatus] = useState('pending');
  const [roundFilter, setRoundFilter] = useState('');
  const [note, setNote] = useState('');
  const [assignRound, setAssignRound] = useState(false);
  const [preflight, setPreflight] = useState<AdvicePreflight | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [showConfig, setShowConfig] = useState(false);
  // #641 P1-6：五个筛选收成一行三个，其余进「更多筛选」。
  const [showMoreFilters, setShowMoreFilters] = useState(false);
  const [showTimeline, setShowTimeline] = useState(false);
  const [roundList, setRoundList] = useState<CqRoundListResponse | null>(null);
  const [roundPanel, setRoundPanel] = useState<'open' | 'close' | null>(null);
  const [roundDraft, setRoundDraft] = useState('');
  const [roundBaseline, setRoundBaseline] = useState('');
  const [roundNote, setRoundNote] = useState('');
  const [roundOutcome, setRoundOutcome] = useState<'closed' | 'abandoned' | 'carried'>('closed');
  const [roundPreview, setRoundPreview] = useState<AdviceRoundPreview | null>(null);
  const [roundPreviewBusy, setRoundPreviewBusy] = useState(false);
  const [showRequest, setShowRequest] = useState(false);
  // #700：三个弹窗各自接 Esc / 焦点循环；遮罩不再点击关闭。
  const requestDialogRef = useDialogA11y(() => setShowRequest(false), showRequest);
  const roundOpenDialogRef = useDialogA11y(() => setRoundPanel(null), roundPanel === 'open');
  const roundCloseDialogRef = useDialogA11y(() => setRoundPanel(null), roundPanel === 'close');
  const [requestTitle, setRequestTitle] = useState('');
  const [requestDetail, setRequestDetail] = useState('');

  // #632：深链 / 首页徽标再次带入审核态筛选时同步（面板已挂载时也能生效）
  useEffect(() => {
    setReview(initialReview);
  }, [initialReview]);

  useEffect(() => {
    if (initialCategory) setCategory(initialCategory);
  }, [initialCategory]);

  const currentRoundId = roundList?.current_round || '';

  const loadList = useCallback(async () => {
    const data = await api.adviceList({
      review,
      status,
      category,
      request_status: requestStatus,
    });
    setList(data);
    onPendingChange?.(data.counts.pending);
    return data;
  }, [review, status, category, requestStatus, onPendingChange]);

  const loadRounds = useCallback(async () => {
    try {
      const data = await api.cqRounds('improvement');
      setRoundList(data);
      return data;
    } catch {
      // 轮次是增强信息：读不到不阻断建议列表。
      return null;
    }
  }, []);

  const loadDetail = useCallback(async (proposalId: string) => {
    const data = await api.adviceDetail(proposalId);
    setDetail(data);
    setPreflight(data.proposal.preflight ?? null);
    return data;
  }, []);

  useEffect(() => {
    let alive = true;
    setLoading(true);
    (async () => {
      try {
        const data = await api.adviceList({
          review,
          status,
          category,
          request_status: requestStatus,
        });
        if (!alive) return;
        setList(data);
        onPendingChange?.(data.counts.pending);
        const keep = data.proposals.some((item) => item.id === selected);
        const nextId = keep ? selected : data.proposals[0]?.id ?? null;
        setSelected(nextId);
        if (nextId) {
          const data2 = await api.adviceDetail(nextId);
          if (!alive) return;
          setDetail(data2);
          setPreflight(data2.proposal.preflight ?? null);
        } else {
          setDetail(null);
          setPreflight(null);
        }
      } catch (exc) {
        if (alive) setError(exc instanceof Error ? exc.message : String(exc));
      } finally {
        if (alive) setLoading(false);
      }
    })();
    return () => { alive = false; };
    // selected 不放进依赖：切筛选时以新列表第一项为主，避免残留旧选择
    // refreshToken：人确认刷新后重读，但保留当前选中项
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [review, status, category, requestStatus, onPendingChange, refreshToken]);

  useEffect(() => {
    void loadRounds();
  }, [loadRounds, refreshToken]);

  useEffect(() => {
    setAssignRound(Boolean(currentRoundId));
  }, [currentRoundId, selected]);

  const visibleProposals = useMemo(() => {
    const proposals = list?.proposals ?? [];
    if (!roundFilter) return proposals;
    if (roundFilter === '__unassigned__') return proposals.filter((item) => !item.round_id);
    return proposals.filter((item) => item.round_id === roundFilter);
  }, [list, roundFilter]);

  const select = async (proposal: AdviceProposal) => {
    setSelected(proposal.id);
    setNote('');
    setNotice(null);
    setError(null);
    setBusy(true);
    try {
      await loadDetail(proposal.id);
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : String(exc));
    } finally {
      setBusy(false);
    }
  };

  const jumpToProposal = async (proposalId: string) => {
    setSelected(proposalId);
    setNote('');
    setNotice(null);
    setError(null);
    setBusy(true);
    try {
      await loadDetail(proposalId);
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : String(exc));
    } finally {
      setBusy(false);
    }
  };

  /** 手动刷新：重读列表与当前详情；父级提示条 / 基线一并复位 */
  const refresh = async () => {
    setBusy(true);
    setError(null);
    try {
      await Promise.all([loadList(), loadRounds()]);
      if (selected) await loadDetail(selected);
      onBaselineReset?.();
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : String(exc));
    } finally {
      setBusy(false);
    }
  };

  const runPreflight = async () => {
    if (!selected) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const data = await api.advicePreflight(selected);
      setPreflight(data.preflight);
      // 预检结果会写回建议资产（updated_at 变化），别让它变成「智能体新提交」
      onBaselineReset?.();
      // #542：结论（哪几道已验 / 跳过 / 关闭、存量失败不拦）由后端拼好，
      // 前端不再拿 connected_gates 本地拼「已验」——那会把跳过说成通过。
      setNotice(
        data.preflight.next
        || (data.preflight.ok ? '预检通过；确认后可写盘。' : '预检未通过：可查看原因后退回。'),
      );
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : String(exc));
    } finally {
      setBusy(false);
    }
  };

  const dispose = async (action: string) => {
    if (!selected) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const result = await api.adviceDispose(
        selected,
        action,
        note,
        assignRound ? currentRoundId : '',
      );
      setNotice(`${result.label}：${result.review} × ${result.status}${result.idempotent ? '（重复提交，未重复写入）' : ''}`);
      setNote('');
      setPreflight(null);
      await loadList();
      await loadDetail(selected);
      await loadRounds();
      if (action === 'approve_apply') onApplied?.();
    } catch (exc) {
      if (exc instanceof ApiError) {
        const blocked = (exc.detail as { preflight?: AdvicePreflight } | undefined)?.preflight;
        if (blocked) setPreflight(blocked);
      }
      setError(exc instanceof Error ? exc.message : String(exc));
    } finally {
      setBusy(false);
    }
  };

  const confirmApply = () => dispose('approve_apply');

  const createRequest = async () => {
    if (!requestTitle.trim()) {
      setError('任务标题必填：一句话说清要智能体改什么。');
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await api.adviceCreateRequest(requestTitle.trim(), requestDetail.trim());
      setRequestTitle('');
      setRequestDetail('');
      setShowRequest(false);
      setNotice('已登记请求；智能体写回后这里会出现待审草稿。');
      await loadList();
      await loadRounds();
      onBaselineReset?.();
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : String(exc));
    } finally {
      setBusy(false);
    }
  };

  const withdrawRequest = async (requestId: string) => {
    setBusy(true);
    try {
      await api.adviceWithdrawRequest(requestId);
      await loadList();
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : String(exc));
    } finally {
      setBusy(false);
    }
  };

  const openRound = async () => {
    setBusy(true);
    setError(null);
    try {
      const data = await api.adviceRoundOpen({
        ...(roundDraft.trim() ? { round_id: roundDraft.trim() } : {}),
        ...(roundNote.trim() ? { note: roundNote.trim() } : {}),
        ...(roundBaseline.trim() ? { baseline: roundBaseline.trim() } : {}),
      });
      setRoundList({ ontology_id: list?.ontology_id ?? '', current_round: data.current_round, rounds: data.rounds });
      setRoundPanel(null);
      setRoundDraft('');
      setRoundNote('');
      setRoundBaseline('');
      setNotice(`已发起新一轮：${data.round_id}。新提交建议会自动挂到这一轮。`);
      await loadList();
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : String(exc));
    } finally {
      setBusy(false);
    }
  };

  const loadRoundPreview = async () => {
    if (!currentRoundId) return;
    setRoundPreviewBusy(true);
    setError(null);
    try {
      const data = await api.adviceRoundPreview(currentRoundId);
      setRoundPreview(data);
      const recommended = data.recommended_outcome;
      if (recommended === 'closed' || recommended === 'abandoned' || recommended === 'carried') {
        setRoundOutcome(recommended);
      }
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : String(exc));
    } finally {
      setRoundPreviewBusy(false);
    }
  };

  const closeRound = async () => {
    if (!currentRoundId) return;
    setBusy(true);
    setError(null);
    try {
      const data = await api.adviceRoundClose(currentRoundId, {
        outcome: roundOutcome,
        ...(roundNote.trim() ? { note: roundNote.trim() } : {}),
      });
      setRoundList({ ontology_id: list?.ontology_id ?? '', current_round: data.current_round, rounds: data.rounds });
      setRoundPanel(null);
      setRoundPreview(null);
      setRoundNote('');
      setNotice(`已收轮：${currentRoundId}（${ROUND_OUTCOME_LABELS[data.outcome ?? roundOutcome] ?? data.outcome ?? roundOutcome}）。`);
      await loadList();
      if (selected) await loadDetail(selected);
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : String(exc));
    } finally {
      setBusy(false);
    }
  };

  const copyMcpInstruction = async () => {
    const instruction = '请用 MCP 工具生成一条本体改进建议：先调用 ontology_advice_context 读取当前本体与改进要求，再用 ontology_advice_shape 校验形状，最后调用 ontology_advice_submit 提交；我会在「本体 › 改进建议」审核。';
    try {
      await navigator.clipboard.writeText(instruction);
      setNotice('已复制 MCP 指令；粘贴给已接入的智能体即可提交建议。');
    } catch {
      setNotice(`复制失败，请手动复制：${instruction}`);
    }
  };

  const counts = list?.counts;
  const empty = useMemo(
    () => !loading && visibleProposals.length === 0 && (list?.requests.length ?? 0) === 0,
    [loading, visibleProposals, list],
  );

  const renderRequest = (request: AdviceRequestCard) => {
    const answeredProposal = request.answered_by
      ? (list?.proposals ?? []).find((item) => item.id === request.answered_by)
      : undefined;
    const migrated = request.migrated_from === 'v1';
    return (
      <div
        key={request.id}
        className={`oa-proposal-item is-request request-${request.status}`}
      >
        <div className="oa-request-head">
          <span className="oa-proposal-id">{request.id}</span>
          <span className="oa-request-dot">·</span>
          <strong className="oa-request-title">{request.title || '（未命名请求）'}</strong>
          <span className={`oa-proposal-chip request-${request.status}`}>
            {request.status_label ?? REQUEST_STATUS_LABELS[request.status] ?? request.status}
          </span>
        </div>
        {migrated && <p className="oa-proposal-muted oa-request-migrated">已从旧备注自动迁移</p>}
        {request.detail && (
          <details className="oa-request-detail">
            <summary>补充说明</summary>
            <p className="oa-proposal-muted">{request.detail}</p>
          </details>
        )}
        {request.status === 'answered' && request.answered_by && (
          <button
            type="button"
            className="btn link oa-request-backlink"
            title="跳转到回答这条请求的建议"
            onClick={() => void jumpToProposal(request.answered_by as string)}
          >
            ↳ 响应于 {request.answered_by}：{answeredProposal?.title ?? '（建议不在当前筛选）'}
          </button>
        )}
        {request.status === 'pending' && (
          <span className="oa-request-withdraw">
            <button
              type="button"
              className="btn ghost danger-text"
              disabled={busy}
              onClick={() => void withdrawRequest(request.id)}
            >
              撤销请求
            </button>
          </span>
        )}
      </div>
    );
  };

  return (
    <div className="oa-proposal-panel" aria-label="本体改进建议">
      <header className="oa-proposal-panel-head">
        <div className="oa-proposal-summary">
          <span className="oa-proposal-pill">待审 {counts?.pending ?? 0}</span>
          <span className="oa-proposal-pill muted">已落地 {counts?.applied ?? 0}</span>
          <span className="oa-proposal-pill muted">共 {counts?.total ?? 0}</span>
          <span className={`oa-proposal-pill${currentRoundId ? '' : ' muted'}`}>
            {currentRoundId
              ? `改进轮进行中 ${currentRoundId} · ${counts?.pending ?? 0} 条待审`
              : '未发起新一轮'}
          </span>
        </div>
        <div className="oa-proposal-panel-actions">
          <button
            type="button"
            className="btn secondary"
            onClick={() => void refresh()}
            disabled={busy}
            title="重新读取建议列表（不改变任何状态，也不覆盖未保存的审核意见）"
          >
            刷新
          </button>
          <button
            type="button"
            className="btn secondary"
            disabled={busy}
            title="发起新一轮图谱改进；轮号留空按当日序号自动分配"
            onClick={() => {
              setRoundDraft('');
              setRoundNote('');
              setRoundBaseline('');
              setRoundPanel('open');
            }}
          >
            发起新一轮
          </button>
          {currentRoundId && (
            <button
              type="button"
              className="btn secondary"
              disabled={busy}
              title="先看四条判据预览，再确认归档"
              onClick={() => {
                setRoundPreview(null);
                setRoundNote('');
                setRoundPanel('close');
                void loadRoundPreview();
              }}
            >
              收轮
            </button>
          )}
          <button
            type="button"
            className="btn secondary"
            onClick={() => setShowRequest(true)}
            title="只登记待办，不代智能体创作；智能体写回后变成待审草稿"
          >
            ＋ 请求提议
          </button>
          <button
            type="button"
            className="btn oa-advice-config-trigger"
            onClick={() => setShowConfig(true)}
            title="查看与修改智能体生成建议用的提示词和改进要求"
          >
            ⚙ 建议配置
          </button>
          <button
            type="button"
            className="btn secondary"
            onClick={() => setShowTimeline(true)}
            title="只读查看一条建议从提出到回归的完整时间线"
          >
            改进时间线
          </button>
        </div>
      </header>

      {error && <p className="oa-proposal-bad oa-proposal-banner">{error}</p>}
      {notice && <p className="oa-proposal-ok oa-proposal-banner">{notice}</p>}

      <div className="oa-proposal-body">
        <aside className="oa-proposal-list" aria-label="建议列表">
          <div className="oa-proposal-filters oa-proposal-filters-main">
            <select
              value={review}
              aria-label="审核态筛选"
              onChange={(event) => {
                setReview(event.target.value);
                onReviewChange?.(event.target.value);
              }}
            >
              {REVIEW_OPTIONS.map((item) => <option key={item.value} value={item.value}>{item.label}</option>)}
            </select>
            <select
              value={category}
              aria-label="类别筛选"
              onChange={(event) => {
                setCategory(event.target.value);
                onCategoryChange?.(event.target.value);
              }}
            >
              {CATEGORY_OPTIONS.map((item) => <option key={item.value} value={item.value}>{item.label}</option>)}
            </select>
            <select
              value={requestStatus}
              aria-label="请求状态筛选"
              onChange={(event) => setRequestStatus(event.target.value)}
            >
              {REQUEST_STATUS_OPTIONS.map((item) => (
                <option key={item.value} value={item.value}>{item.label}</option>
              ))}
            </select>
            <button
              type="button"
              className="btn link oa-proposal-more-filters"
              aria-expanded={showMoreFilters}
              onClick={() => setShowMoreFilters((prev) => !prev)}
            >
              {showMoreFilters ? '收起筛选' : '更多筛选'}
            </button>
          </div>
          {showMoreFilters && (
            <div className="oa-proposal-filters oa-proposal-filters-more">
              <select value={status} aria-label="运营态筛选" onChange={(event) => setStatus(event.target.value)}>
                {STATUS_OPTIONS.map((item) => <option key={item.value} value={item.value}>{item.label}</option>)}
              </select>
              <select
                value={roundFilter}
                aria-label="轮次筛选"
                onChange={(event) => setRoundFilter(event.target.value)}
              >
                <option value="">全部轮次</option>
                <option value="__unassigned__">未归轮</option>
                {(roundList?.rounds ?? []).map((item) => (
                  <option key={item.round_id} value={item.round_id}>
                    {item.round_id}
                    {item.outcome ? ` · ${ROUND_OUTCOME_LABELS[item.outcome] ?? item.outcome}` : ''}
                  </option>
                ))}
              </select>
            </div>
          )}

          {loading && <p className="oa-proposal-muted">加载中…</p>}

          {(list?.requests ?? []).map(renderRequest)}

          {visibleProposals.map((proposal) => (
            <button
              key={proposal.id}
              type="button"
              className={`oa-proposal-item${selected === proposal.id ? ' active' : ''}`}
              onClick={() => select(proposal)}
            >
              <span className="oa-proposal-id">{proposal.id}</span>
              <strong>{proposal.title}</strong>
              <span className="oa-proposal-chips">
                <span className="oa-proposal-chip">{proposal.category_label ?? proposal.category}</span>
                <span className={`oa-proposal-chip review-${proposal.review}`}>{proposal.review === 'pending' ? '待审核' : proposal.review === 'approved' ? '已通过' : proposal.review === 'rejected' ? '已拒绝' : '未提交'}</span>
                <span className={`oa-proposal-chip status-${proposal.status}`}>{proposal.status === 'applied' ? '已落地' : proposal.status === 'archived' ? '已归档' : '草稿'}</span>
                <span className="oa-proposal-chip">{proposal.round_id || '未归轮'}</span>
              </span>
            </button>
          ))}
        </aside>

        <main className="oa-proposal-detail">
          {detail ? (
            <OntologyProposalCard
              detail={detail.proposal}
              actions={detail.actions}
              busy={busy}
              note={note}
              preflight={preflight}
              currentRound={currentRoundId}
              assignRound={assignRound}
              onAssignRoundChange={setAssignRound}
              onNoteChange={setNote}
              onPreflight={runPreflight}
              onConfirmApply={confirmApply}
              onAction={dispose}
            />
          ) : empty ? (
            <div className="oa-proposal-empty oa-proposal-empty-detail">
              <p>还没有建议。主路径是智能体经 MCP 提交；也可以手动登记一条待办。</p>
              <div className="oa-proposal-empty-actions">
                <button
                  type="button"
                  className="btn"
                  onClick={() => void copyMcpInstruction()}
                >
                  让智能体提交建议（复制 MCP 指令）
                </button>
                <button
                  type="button"
                  className="btn secondary"
                  onClick={() => setShowRequest(true)}
                >
                  手动登记一条
                </button>
              </div>
            </div>
          ) : (
            !loading && <p className="oa-proposal-muted">从左侧选择一条建议查看详情。</p>
          )}
        </main>
      </div>

      {showRequest && (
        <div className="oa-modal-backdrop" role="presentation">
          <div
            className="oa-modal"
            role="dialog"
            aria-modal="true"
            aria-label="请求提议"
            tabIndex={-1}
            ref={requestDialogRef}
            onMouseDown={(event) => event.stopPropagation()}
          >
            <h2>请求智能体提议</h2>
            <p className="oa-proposal-muted">
              这里只登记任务单，不代智能体创作；标题与说明会出现在它的建议上下文里。
            </p>
            <label className="field">
              <span>任务标题（必填，≤80 字）</span>
              <input
                value={requestTitle}
                maxLength={80}
                aria-label="任务标题"
                placeholder="例如：补几条能推出业务结论的公理"
                onChange={(event) => setRequestTitle(event.target.value)}
              />
            </label>
            <p className="oa-proposal-muted">{requestTitle.length} / 80</p>
            <label className="field">
              <span>补充说明（可选，≤500 字）</span>
              <textarea
                rows={3}
                maxLength={500}
                value={requestDetail}
                aria-label="补充说明"
                placeholder="背景、范围或验收口径"
                onChange={(event) => setRequestDetail(event.target.value)}
              />
            </label>
            <p className="oa-proposal-muted">{requestDetail.length} / 500</p>
            <div className="oa-modal-actions">
              <button type="button" className="btn ghost" onClick={() => setShowRequest(false)}>取消</button>
              <button type="button" className="btn" disabled={busy || !requestTitle.trim()} onClick={() => void createRequest()}>
                发出请求
              </button>
            </div>
          </div>
        </div>
      )}

      {roundPanel === 'open' && (
        <div className="oa-modal-backdrop" role="presentation">
          <div
            className="oa-modal"
            role="dialog"
            aria-modal="true"
            aria-label="发起新一轮改进"
            tabIndex={-1}
            ref={roundOpenDialogRef}
            onMouseDown={(event) => event.stopPropagation()}
          >
            <h2>发起新一轮图谱改进</h2>
            <p className="oa-proposal-muted">
              发起新一轮后新提交的建议会自动挂到这一轮；轮次号留空按当日序号自动分配。
            </p>
            <label className="field">
              <span>轮次号（留空自动分配）</span>
              <input
                value={roundDraft}
                aria-label="轮次号"
                placeholder="如 IR-20261208-01"
                onChange={(event) => setRoundDraft(event.target.value)}
              />
            </label>
            <label className="field">
              <span>本轮目标 / 范围（选填）</span>
              <input
                value={roundNote}
                aria-label="本轮目标"
                placeholder="如：补齐业务派生，只改断言"
                onChange={(event) => setRoundNote(event.target.value)}
              />
            </label>
            <label className="field">
              <span>基线（选填）</span>
              <input
                value={roundBaseline}
                aria-label="基线"
                placeholder="如：上一版本体"
                onChange={(event) => setRoundBaseline(event.target.value)}
              />
            </label>
            <div className="oa-modal-actions">
              <button type="button" className="btn ghost" onClick={() => setRoundPanel(null)}>取消</button>
              <button type="button" className="btn" disabled={busy} onClick={() => void openRound()}>确认发起新一轮</button>
            </div>
          </div>
        </div>
      )}

      {roundPanel === 'close' && (
        <div className="oa-modal-backdrop" role="presentation">
          <div
            className="oa-modal"
            role="dialog"
            aria-modal="true"
            aria-label="收改进轮"
            tabIndex={-1}
            ref={roundCloseDialogRef}
            onMouseDown={(event) => event.stopPropagation()}
          >
            <h2>收一轮图谱改进</h2>
            <p className="oa-proposal-muted">本轮：{currentRoundId}。确认归档前先看判据预览，预览不写任何事件。</p>
            {roundPreviewBusy && <p className="oa-proposal-muted">正在预览判据…</p>}
            {!roundPreviewBusy && roundPreview && (
              <div className="oa-round-preview">
                <p>
                  推荐归档：<strong>
                    {ROUND_OUTCOME_LABELS[roundPreview.recommended_outcome] ?? roundPreview.recommended_outcome}
                  </strong>
                </p>
                {roundPreview.criteria.length === 0 ? (
                  <p className="oa-proposal-muted">本轮暂无建议，直接归档即可。</p>
                ) : (
                  <ul>
                    {roundPreview.criteria.map((item) => (
                      <li key={item.criterion}>
                        <strong>{item.label ?? item.criterion}</strong>
                        <span className={`oa-criterion result-${item.result}`}>
                          {CRITERION_RESULT_LABELS[item.result] ?? item.result}
                        </span>
                        {item.note && <span className="oa-proposal-muted">{item.note}</span>}
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            )}
            <label className="field">
              <span>本轮怎么结束</span>
              <select
                value={roundOutcome}
                aria-label="归档结论"
                onChange={(event) => setRoundOutcome(event.target.value as 'closed' | 'abandoned' | 'carried')}
              >
                <option value="closed">正常结束（本轮已交付）</option>
                <option value="carried">带到下一轮（继续修）</option>
                <option value="abandoned">放弃本轮（不带走）</option>
              </select>
            </label>
            <label className="field">
              <span>收轮说明（选填）</span>
              <input
                value={roundNote}
                aria-label="收轮说明"
                placeholder="如：本轮通过，下一轮补边界用例"
                onChange={(event) => setRoundNote(event.target.value)}
              />
            </label>
            <div className="oa-modal-actions">
              <button type="button" className="btn ghost" onClick={() => setRoundPanel(null)}>取消</button>
              <button type="button" className="btn" disabled={busy || roundPreviewBusy} onClick={() => void closeRound()}>
                确认收轮
              </button>
            </div>
          </div>
        </div>
      )}

      {showConfig && <OntologyAdviceConfigModal onClose={() => setShowConfig(false)} />}
      {showTimeline && <OntologyAdviceTimeline onClose={() => setShowTimeline(false)} />}
    </div>
  );
}
