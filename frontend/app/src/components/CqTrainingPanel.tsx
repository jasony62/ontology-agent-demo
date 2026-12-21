import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { api } from '../api/client';
import type {
  CqDecision,
  CqLifecycleCase,
  CqResumeResponse,
  CqTimelineItem,
} from '../api/client';
import { plainCopy, decisionKindLabel } from '../lib/cqCopy';
import {
  actionLabel,
  actorChannelText,
  actorIcon,
  conclusionLabel,
  contentFieldLabel,
  eventLabel,
  missingLabel,
  runStateLabel,
  timelineSummaryText,
} from '../lib/cqLabels';
import { notifyCqTrainingChanged } from '../lib/cqTrainingEvent';
import { formatLocalTime } from '../lib/time';
import { formatTime } from '../lib/format';
import HelpTip from './HelpTip';
import TechDetails from './TechDetails';

/**
 * 训练现场（#203 / #219）：以「题」为主语的看板。
 *
 *  - 概览数字由题卡阶段 roll-up：待裁定 / 已裁定按题数，决策条数另列；
 *  - 题卡显示当前阶段与阶段条，待裁定段内嵌现有决策卡；
 *  - 「逐题处理」只看待裁定题，提交后自动进入下一题；
 *  - 「这道题的记录」按时间正序展示该题的事件流（人 / 智能体 / 系统可筛）。
 */
const STAGE_BAR = ['authored', 'regression', 'pending', 'resolved', 'fixing', 'passed'] as const;
const STAGES = [...STAGE_BAR, 'followup'] as const;
const STAGE_LABELS: Record<string, string> = {
  authored: '已建题',
  regression: '回归',
  pending: '待裁定',
  resolved: '已裁定',
  fixing: '修复中',
  passed: '回归通过',
  followup: '待跟进',
};
const STAGE_ACTIONS: Record<string, string> = {
  authored: '还没有可自动验收的检查；等智能体补断言，或到题目页核对。',
  regression: '还没评估或上次没通过；先跑一轮评估，或等智能体归因。',
  resolved: '已经拍板，等智能体按结论行动。',
  fixing: '智能体正在修复这轮改动。',
  passed: '上次回归通过，可以归档。',
  followup: '还需要继续跟进。',
};

type SortMode = 'action' | 'activity' | 'case';

// #336：阶段条上的裁定 / 处置留痕（叠加在「当前阶段」之上，不是进度）。
const DISPOSITION_LABELS: Record<string, string> = {
  approve_activate: '审核通过并启用',
  revise: '交回改写',
  reject: '拒绝出队',
  defer: '暂缓',
};

export default function CqTrainingPanel({
  focusCaseId, onFocusHandled, onGoToCases, onDisposeCase, round = '',
}: {
  focusCaseId?: string | null;
  onFocusHandled?: () => void;
  onGoToCases?: () => void;
  /** 回答完直接跳到该题的处置区，省掉「切题目页 → 找这题 → 滚到处置」。 */
  onDisposeCase?: (caseId: string) => void;
  round?: string;
} = {}) {
  const [resume, setResume] = useState<CqResumeResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState<string | null>(null);
  // #349：等待条从题库页迁来，催办 / 取消能力一起搬，不能只搬界面。
  const [actionBusy, setActionBusy] = useState(false);
  const [lastResult, setLastResult] = useState<string | null>(null);
  // 回答完把「去处置」挂出来；轮级决策没有题目可处置，保持为空。
  const [lastDisposeCaseId, setLastDisposeCaseId] = useState<string | null>(null);
  const [filter, setFilter] = useState('all');
  const [sortMode, setSortMode] = useState<SortMode>('action');
  const [focusMode, setFocusMode] = useState(false);
  const [focusIndex, setFocusIndex] = useState(0);
  // #744：有待裁定题时首屏自动进入逐题向导（只自动一次，用户退出后不再拉回）。
  const autoWizardRef = useRef(false);
  const [gapsOpen, setGapsOpen] = useState(false);
  const [visibleLimit, setVisibleLimit] = useState(8);
  const sortTouched = useRef(false);
  const [openCaseId, setOpenCaseId] = useState<string | null>(null);
  const [historyStage, setHistoryStage] = useState('');
  const [caseEvents, setCaseEvents] = useState<CqTimelineItem[]>([]);
  const [eventsLoading, setEventsLoading] = useState(false);
  const [eventsError, setEventsError] = useState<string | null>(null);
  const viewReported = useRef(false);
  // #460：轮级决策不挂题，单列一区；默认展开，免得「去处理」点了看不到内容。
  const [roundOpen, setRoundOpen] = useState(true);
  const roundRef = useRef<HTMLElement | null>(null);
  // 授权按轮生效：勾一次，本轮所有决策卡都可提交；换轮重新确认。
  const [roundAuthorized, setRoundAuthorized] = useState(false);
  const authorizeAll = useCallback(() => setRoundAuthorized(true), []);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const next = await api.cqResume('snapshot', round);
      setResume(next);
      if (!viewReported.current) {
        viewReported.current = true;
        const pending = (next.lifecycle?.summary?.pending_questions ?? 0) > 0;
        void api.cqTelemetryView({ pending }).catch(() => undefined);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }, [round]);

  useEffect(() => {
    void load();
  }, [load]);

  const urgeAgent = useCallback(async () => {
    setActionBusy(true);
    setError(null);
    try {
      await api.cqRequestCases({ note: '（催促）请尽快生成候选题' });
      setLastResult('已再次提醒智能体；生成后这里会显示进度。');
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setActionBusy(false);
    }
  }, [load]);

  const cancelRequest = useCallback(async (actionId: string) => {
    setActionBusy(true);
    setError(null);
    try {
      await api.cqActionComplete(actionId, 'cancelled', '人已取消请求');
      setLastResult('已取消这次请求；需要时再让智能体生成。');
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setActionBusy(false);
    }
  }, [load]);

  const openHistory = useCallback(async (caseId: string, stage = '') => {
    setOpenCaseId(caseId);
    setHistoryStage(stage);
    setCaseEvents([]);
    setEventsError(null);
    setEventsLoading(true);
    try {
      const result = await api.cqCaseEvents(caseId);
      setCaseEvents(result.items);
    } catch (err) {
      setEventsError(err instanceof Error ? err.message : String(err));
    } finally {
      setEventsLoading(false);
    }
  }, []);

  useEffect(() => {
    if (focusCaseId) {
      setFilter('all');
      setFocusMode(false);
      void openHistory(focusCaseId);
      onFocusHandled?.();
    }
  }, [focusCaseId, onFocusHandled, openHistory]);

  const submit = async (decision: CqDecision, payload: {
    option?: string;
    feedback_text?: string;
    conclusion?: 'adopt' | 'reject' | 'defer';
    authorized?: boolean;
  }) => {
    setBusy(decision.decision_id);
    setError(null);
    try {
      const result = await api.cqDecision({
        action: 'feedback',
        decision_id: decision.decision_id,
        // #451：轮次从 cq_resume 回读；拿不到时仍按原行为提交，不归轮也不报错。
        ...(resume?.current_round ? { round_id: resume.current_round } : {}),
        // #327：投影修复前 context 可能是 null；前端再兜一层，绝不把 null 发出去。
        context: decision.context ?? '',
        ...payload,
      });
      const anchor = decision.case_id ? `#${decision.case_id}` : '';
      // #460：轮级决策不挂题，提交后没有「题目详情 → 处置区」这一步。
      const suffix = decision.case_id
        ? (payload.option
          ? `下一步到处置区决定这题怎么处理。`
          : `这题仍在待裁定，可继续选择回答或到处置区处理。`)
        : '这是轮级决策，不需要再到题目处置区。';
      setLastDisposeCaseId(decision.case_id ? decision.case_id : null);
      setLastResult(
        (payload.option
          ? `回答已记录${anchor ? ` ${anchor}` : ''}；${suffix}`
          : `说明已记录${anchor ? ` ${anchor}` : ''}；${suffix}`)
        + (result.intent_pending_marked ? ' · 题目意图待确认' : ''),
      );
      await load();
      notifyCqTrainingChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  const lifecycle = resume?.lifecycle;
  const summary = lifecycle?.summary;
  const cases = lifecycle?.cases ?? [];
  // #470：resume 已按轮过滤待决；题卡仍全量展示，但「待裁定」只认本轮返回的决策。
  const roundPendingIds = useMemo(
    () => new Set((resume?.pending_decisions ?? []).map((item) => item.decision_id)),
    [resume],
  );
  const pendingCases = cases.filter((item) => {
    if (item.stage !== 'pending') return false;
    // #475：同一题可能挂多条 pending；任意一条属于当前轮就算待裁定，不能只看第一条。
    const decisions = (item.decisions?.length ? item.decisions : [item.pending_decision])
      .filter((decision): decision is CqDecision => Boolean(decision))
      .filter((decision) => decision.status === 'pending');
    return decisions.some(
      (decision) => !round || roundPendingIds.has(decision.decision_id),
    );
  });
  // #460：轮级决策没有 case_id，题卡是唯一渲染单元时会被漏掉；单列一区。
  const roundDecisions = useMemo(
    () => (resume?.pending_decisions ?? []).filter((item) => !String(item.case_id || '')),
    [resume],
  );
  // #476：轮级 followup（defer / 未授权）不挂题，也要回到轮级区，避免永久悬置。
  const roundFollowups = useMemo(
    () => (resume?.pending_followups ?? []).filter((item) => !String(item.case_id || '')),
    [resume],
  );
  const roundItems = useMemo(
    () => [...roundDecisions, ...roundFollowups],
    [roundDecisions, roundFollowups],
  );
  const pendingTotal = pendingCases.length + roundItems.length;
  // #280：审核是另一条队列——与「待决」同页但含义不同，统一叫「待审核」。
  const reviewPending = cases.filter(
    (item) => item.review?.required
      && String(item.review.state || 'none') !== 'approved',
  ).length;
  // #255：三态化——读不到就明说「未知」，不能拿 0 兜底说「没有待决」。
  const resumeState: 'loading' | 'unknown' | 'ready' = resume
    ? 'ready'
    : error ? 'unknown' : 'loading';
  const pendingAgentActions = resume?.next_actions ?? [];
  // #641 P1-11：不再显示「743 小时未响应」；取最早一条请求的时间，按「日期 + 相对时间」展示。
  const oldestRequestAt = pendingAgentActions
    .map((item) => String(item.requested_at || ''))
    .filter(Boolean)
    .sort()[0] || '';
  // 失败题与未评估题共用 stage=regression；用 failure_triggered 在界面上拆开，
  // 免得 0/20 之后把「已经跑过且没通过」说成「待评估」。
  const failedCases = useMemo(
    () => cases.filter((item) => item.stage === 'regression' && item.failure_triggered),
    [cases],
  );
  const regressionTotal = summary?.stages?.regression ?? 0;
  const unverifiedCount = Math.max(0, regressionTotal - failedCases.length);
  const filtered = useMemo(() => {
    const rows = filter === 'all'
      ? [...cases]
      : filter === 'failed'
        ? cases.filter((item) => item.stage === 'regression' && item.failure_triggered)
        : filter === 'unverified'
          ? cases.filter((item) => item.stage === 'regression' && !item.failure_triggered)
          : cases.filter((item) => item.stage === filter);
    if (sortMode === 'activity') {
      rows.sort((a, b) => String(b.activity_at || '').localeCompare(String(a.activity_at || '')));
    } else if (sortMode === 'case') {
      rows.sort((a, b) => String(a.short_id || a.case_id).localeCompare(String(b.short_id || b.case_id)));
    }
    return rows;
  }, [cases, filter, sortMode]);
  // #297：无待决时「行动优先」退化成随机——自动切回题号，并注明当前规则。
  useEffect(() => {
    if (!sortTouched.current && resume && pendingCases.length === 0 && sortMode === 'action') {
      setSortMode('case');
    }
  }, [resume, pendingCases.length, sortMode]);
  useEffect(() => {
    setVisibleLimit(8);
  }, [filter, sortMode]);
  const activeRound = resume?.current_round || '';
  const authorizeRound = round && round !== '__unassigned__' ? round : activeRound;
  useEffect(() => {
    setRoundAuthorized(false);
  }, [round, activeRound]);
  const visibleRows = filtered.slice(0, visibleLimit);
  const focusCase = pendingCases[Math.min(focusIndex, Math.max(0, pendingCases.length - 1))];
  useEffect(() => {
    if (!resume || autoWizardRef.current || pendingCases.length === 0) return;
    autoWizardRef.current = true;
    setFocusMode(true);
    setFocusIndex(0);
  }, [resume, pendingCases.length]);
  useEffect(() => {
    if (!focusMode || pendingCases.length === 0) return;
    if (focusIndex >= pendingCases.length) setFocusIndex(0);
  }, [focusMode, focusIndex, pendingCases.length]);
  const decisionCounts = summary?.decision_counts ?? {
    pending: resume?.counts?.pending ?? 0,
    followup: resume?.counts?.followup ?? 0,
    resolved: resume?.counts?.resolved ?? 0,
  };
  // #470：按轮时概览数字跟随后端过滤结果，不再显示题集累计。
  const pendingQuestionCount = round
    ? pendingCases.length
    : summary?.pending_questions ?? 0;
  const gaps = resume?.context_gaps ?? [];
  const evaluation = resume?.evaluation;
  // #650 P0-1：本轮是否评估只认 fresh；stale 只作「上次评估已过期」提示，不进本轮 KPI 与题卡文案。
  const currentEvaluated = evaluation?.state === 'fresh';
  // 没跑过评估时不能把「未验证」显示成 0%；分母为 0 时显示「—」（#641 P1-11）。
  const coverageReal = summary?.coverage_real ?? resume?.summary?.coverage_real ?? 0;
  const regressionDenominator = resume?.last_regression
    ? resume.last_regression.total
    : (summary?.questions ?? resume?.summary?.total ?? 0);
  const passRateAvailable = currentEvaluated && regressionDenominator > 0;
  const suggestedAction = String(resume?.next_suggested?.action || '');
  // #291：评估仍有效时不再推荐"跑回归"，改为请求生成更多题。
  const nextAction = suggestedAction === 'run_regression' && currentEvaluated
    ? 'generate_cases'
    : suggestedAction;
  const nextText = suggestedAction === 'run_regression' && currentEvaluated
    ? `评估有效（${formatLocalTime(evaluation?.ran_at)}），无需重跑；可请求智能体生成更多题`
    : (plainCopy(resume?.next_suggested?.text) || '—');
  const nextDisabled = !nextAction
    || (nextAction === 'answer_decisions' && pendingTotal === 0);
  const handleNext = () => {
    if (nextAction === 'answer_decisions') {
      if (pendingCases.length > 0) {
        setFilter('pending');
        setFocusMode(true);
        return;
      }
      // 只有轮级决策时，题卡区没有可聚焦的行，直接定位到轮级待确认区。
      if (roundItems.length > 0) {
        setRoundOpen(true);
        roundRef.current?.scrollIntoView?.({ behavior: 'smooth', block: 'center' });
      }
      return;
    }
    if (nextAction === 'follow_up') {
      setFilter('followup');
      setFocusMode(false);
      return;
    }
    if (nextAction === 'close_gaps') {
      setGapsOpen(true);
      return;
    }
    if (nextAction === 'run_regression') {
      onGoToCases?.();
      return;
    }
    if (nextAction === 'generate_cases') {
      void api.cqRequestCases({ note: '请根据当前本体生成更多候选题' })
        .then(() => load())
        .catch((err) => setError(err instanceof Error ? err.message : String(err)));
      return;
    }
    if (nextAction === 'handle_circuit_breaker') {
      setFilter('pending');
      setFocusMode(pendingCases.length > 0);
    }
  };

  return (
    <section className="guide-section cq-training">
      <div className="guide-section-head">
        <span>训练</span>
        <h3>训练现场</h3>
        <button
          className="btn secondary cq-training-refresh"
          type="button"
          onClick={() => void load()}
          disabled={loading}
          title="只重新读取现场，不产生写入"
        >
          刷新
        </button>
      </div>
      {pendingCases.length === 0 && (
        <p className="guide-section-hint">
          以题为主语：每题一张卡，看它现在走到哪、需要你做什么。待裁定卡直接回答，已裁定会留在这道题的轨迹里。
        </p>
      )}
      {pendingAgentActions.length > 0 && (
        <div className="cq-waiting" role="status" aria-label="等待智能体">
          <b>⏳ 等待中</b>
          <span>
            智能体待办 {pendingAgentActions.length} 项：
            {pendingAgentActions.map((item) => actionLabel(item.action)).join('、')}
            {' · '}
            {oldestRequestAt ? `请求于 ${formatTime(oldestRequestAt)}` : '刚刚请求'}
            {' · 未响应'}
          </span>
          <button
            type="button"
            className="btn secondary"
            disabled={actionBusy}
            onClick={() => void urgeAgent()}
          >
            催一下
          </button>
          <button
            type="button"
            className="btn link"
            disabled={actionBusy}
            onClick={() => void cancelRequest(pendingAgentActions[0].action_id)}
          >
            取消请求
          </button>
        </div>
      )}
      <div className="cq-role-strip" aria-label="人机分工">
        <span className="cq-role agent">
          <b>🤖 智能体</b>
          {pendingAgentActions.length > 0
            ? `待响应 ${pendingAgentActions.length} 项（见上方等待条）`
            : '当前没有待响应动作'}
        </span>
        <span className="cq-role human">
          <b>🧑 你</b>
          {resumeState === 'loading' && <span className="guide-muted">正在读取待裁定…</span>}
          {resumeState === 'unknown' && (
            <>
              <span className="cq-unknown">待裁定状态未知</span>
              <button type="button" className="btn link" onClick={() => void load()}>重试</button>
            </>
          )}
          {resumeState === 'ready' && (
            pendingTotal > 0
              ? [
                pendingCases.length > 0 ? `${pendingCases.length} 题待裁定` : '',
                roundItems.length > 0 ? `${roundItems.length} 条轮级待确认` : '',
              ].filter(Boolean).join(' · ')
              : round
                ? '当前轮次没有待裁定；可确认题目或运行评估'
                : '当前没有待裁定；可确认题目或运行评估'
          )}
          {resumeState === 'ready' && pendingTotal > 0 && (
            <span className="guide-muted">
              {pendingCases.length > 0 ? '用下方「逐题处理」开始' : '用下方「轮级待确认」回答'}
            </span>
          )}
        </span>
      </div>
      {resumeState === 'ready' && pendingTotal > 0 && (
        <label
          className={
            'cq-training-authorize cq-round-authorize'
            + (roundAuthorized ? ' is-authorized' : ' warn')
          }
        >
          <input
            type="checkbox"
            checked={roundAuthorized}
            onChange={(event) => setRoundAuthorized(event.target.checked)}
          />
          <span id={AUTHORIZE_HINT_ID}>
            {roundAuthorized ? (
              <>
                <b>已授权{authorizeRound ? `本轮（${authorizeRound}）` : '本页'}</b>
                ：取消勾选可收回授权。
              </>
            ) : (
              <>
                <b>{authorizeRound ? `本轮授权（${authorizeRound}）` : '本次授权（当前未发起新一轮）'}</b>
                ：勾选后可直接选择回答并提交；只对{authorizeRound ? '本轮' : '本页操作'}有效。
              </>
            )}
          </span>
        </label>
      )}
      {resumeState === 'ready' && roundItems.length > 0 && (
        <section
          className="cq-round-decisions"
          aria-label="轮级待确认"
          ref={roundRef}
        >
          <div className="cq-round-decisions-head">
            <div>
              <b>轮级待确认</b>
              <span className="guide-muted">对整轮的表态，不挂具体题目</span>
            </div>
            <button
              type="button"
              className="btn link"
              aria-expanded={roundOpen}
              onClick={() => setRoundOpen((open) => !open)}
            >
              {roundOpen ? '收起' : `展开（${roundItems.length}）`}
            </button>
          </div>
          {roundOpen && roundItems.map((decision) => (
            <DecisionCard
              key={decision.decision_id}
              decision={decision}
              busy={busy === decision.decision_id}
              onSubmit={submit}
              authorized={roundAuthorized}
              onAuthorize={authorizeAll}
            />
          ))}
        </section>
      )}
      {reviewPending > 0 && (
        <p className="guide-section-hint cq-training-todo">
          有 {reviewPending} 题在等审核结论；在题目详情 → 处置区点「审核通过并启用」或「交回改写」，不再拦回归。
        </p>
      )}

      {error && (
        <div className="element-readonly-note">
          {error}
          <button type="button" className="btn link" onClick={() => void load()}>重试</button>
        </div>
      )}
      {loading && !resume && <div className="guide-muted">正在读取训练现场…</div>}

      {resume && (
        <>
          <div className="cq-training-stats" role="group" aria-label="训练概览">
            <button type="button" className="cq-training-stat" onClick={() => setFilter('all')}>
              <b title={currentEvaluated && !passRateAvailable ? '评估题为 0，分母为 0' : undefined}>
                {passRateAvailable ? `${Math.round(coverageReal * 100)}%` : '—'}
              </b>
              <span>本轮通过率{currentEvaluated ? '' : '（尚未评估）'}</span>
            </button>
            {unverifiedCount > 0 && (
              <button
                type="button"
                className={`cq-training-stat${filter === 'unverified' ? ' active' : ''}`}
                onClick={() => setFilter('unverified')}
              >
                <b>{unverifiedCount}</b>
                <span>待评估题</span>
              </button>
            )}
            {failedCases.length > 0 && (
              <button
                type="button"
                className={`cq-training-stat${filter === 'failed' ? ' active' : ''}`}
                onClick={() => setFilter('failed')}
              >
                <b>{failedCases.length}</b>
                <span>回归未通过</span>
              </button>
            )}
            <button
              type="button"
              className={`cq-training-stat${filter === 'pending' ? ' active' : ''}`}
              onClick={() => {
                setFilter('pending');
                if (pendingCases.length > 0) setFocusMode(true);
              }}
            >
              <b>{pendingQuestionCount}</b>
              <span>本轮待裁定 {pendingQuestionCount} · 历史决策 {decisionCounts.resolved}</span>
            </button>
            <button
              type="button"
              className={`cq-training-stat${filter === 'resolved' ? ' active' : ''}${(summary?.resolved_questions ?? 0) === 0 ? ' zero' : ''}`}
              onClick={() => setFilter('resolved')}
            >
              <b>{summary?.resolved_questions ?? 0}</b>
              <span>已裁定题 · {decisionCounts.resolved} 条决策</span>
            </button>
            <button
              type="button"
              className={`cq-training-stat${filter === 'followup' ? ' active' : ''}${(summary?.followup_questions ?? 0) === 0 ? ' zero' : ''}`}
              onClick={() => setFilter('followup')}
            >
              <b>{summary?.followup_questions ?? 0}</b>
              <span>待跟进题</span>
            </button>
            {reviewPending > 0 && (
              <div className="cq-training-stat review">
                <b>{reviewPending}</b>
                <span>
                  待审核题
                  <HelpTip text="必审的题在题干或断言改动后需要重新确认；审核未通过会拦住回归。" />
                </span>
              </div>
            )}
            {summary?.circuit_breaker?.open && (
              <div className="cq-training-stat danger">
                <b>已触发</b>
                <span>
                  熔断
                  <HelpTip text="连续多轮没有进展时暂停自动流程，等你处理。" />
                </span>
              </div>
            )}
          </div>
          {evaluation?.state === 'stale' && (
            <p className="guide-muted cq-training-stale" role="status">
              上次评估已过期（{evaluation.reason || '题集或本体在评估后变化'}）；本轮尚未评估，先重新跑一轮评估。
            </p>
          )}
          <p className="guide-muted cq-training-normal">
            熔断说明
            <HelpTip text="熔断：连续多轮没有进展时才会暂停自动流程，等你处理；当前未触发。" />
          </p>

          {pendingCases.length === 0 && (
          <details className="cq-training-guide">
            <summary>从这里开始</summary>
            <span>
              {pendingCases.length > 0
                ? `智能体已经把待裁定事项准备好了：先处理「待裁定」的 ${pendingCases.length} 题。`
                : roundItems.length > 0
                  ? `有 ${roundItems.length} 条轮级待确认（含待跟进）：在「轮级待确认」区回答，不挂具体题目。`
                  : '当前没有待裁定；可以逐题看阶段与依据，或到下方全部事件记录看历史。'}
            </span>
            <span className="guide-muted">
              概览看总量 → 题看板看每题 → 点题卡看这道题的记录；全部事件记录在下方。
            </span>
          </details>
          )}

          {!(nextAction === 'answer_decisions' && pendingCases.length > 0) && (
          <div className="cq-training-next">
            <b>下一步</b>
            <span>{nextText}</span>
            <button
              type="button"
              className="btn secondary"
              onClick={handleNext}
              disabled={nextDisabled}
            >
              {nextAction === 'run_regression'
                ? '去题目页运行评估'
                : nextAction === 'generate_cases'
                  ? '请求生成更多题'
                : nextAction === 'close_gaps'
                  ? '查看缺口'
                  : nextAction === 'follow_up'
                    ? '看待跟进'
                    : '去处理'}
            </button>
          </div>
          )}

          {lastResult && (
            <div className="notice-banner cq-training-result" role="status">
              <span>{lastResult}</span>
              {lastDisposeCaseId && onDisposeCase && (
                <button
                  type="button"
                  className="btn link"
                  onClick={() => onDisposeCase(lastDisposeCaseId)}
                >
                  去处置这道题 →
                </button>
              )}
            </div>
          )}

          {focusMode && (
            <section className="cq-focus-mode cq-wizard" aria-label="逐题处理">
              <div className="cq-focus-head">
                <b>逐题处理</b>
                <span className="guide-muted">
                  {pendingCases.length > 0
                    ? `第 ${Math.min(focusIndex + 1, pendingCases.length)} / ${pendingCases.length} 题`
                      + (focusCase?.case_id ? ` · #${focusCase.case_id}` : '')
                    : '当前没有待裁定的题'}
                </span>
                <button type="button" className="btn link" onClick={() => setFocusMode(false)}>
                  退出向导
                </button>
              </div>
              {focusCase ? (
                <>
                  <p className="cq-wizard-outcome" role="status">
                    处理完这题会发生什么：提交后记录你的回答，题目状态不变，下一步到处置区决定这题怎么处理；
                    暂缓作答不会跳过待裁定统计。
                  </p>
                  <CaseWizardCard
                    item={focusCase}
                    busy={busy}
                    onSubmit={submit}
                    onHistory={(stage) => void openHistory(focusCase.case_id, stage)}
                    roundPendingIds={round ? roundPendingIds : undefined}
                    authorized={roundAuthorized}
                    onAuthorize={authorizeAll}
                    roundEvaluated={currentEvaluated}
                  />
                  <details className="cq-wizard-stage-history">
                    <summary>阶段历史与这道题的记录</summary>
                    <StageBar
                      stage={focusCase.stage}
                      onSelect={(stage) => {
                        void openHistory(focusCase.case_id, stage);
                      }}
                    />
                    <div className="domains-actions">
                      <button
                        type="button"
                        className="btn link"
                        onClick={() => void openHistory(focusCase.case_id)}
                      >
                        加载这道题的记录
                      </button>
                    </div>
                    {openCaseId === focusCase.case_id && (
                      <CaseHistory
                        key={`${focusCase.case_id}-${historyStage}`}
                        caseId={focusCase.case_id}
                        title={focusCase.cq}
                        items={caseEvents}
                        loading={eventsLoading}
                        error={eventsError}
                        initialStage={historyStage}
                        onClose={() => setOpenCaseId(null)}
                      />
                    )}
                  </details>
                  <div className="cq-focus-actions cq-wizard-nav">
                    <button
                      type="button"
                      className="btn secondary"
                      onClick={() => setFocusIndex((index) => (index - 1 + pendingCases.length) % Math.max(1, pendingCases.length))}
                    >
                      上一题
                    </button>
                    <button
                      type="button"
                      className="btn secondary"
                      onClick={() => setFocusIndex((index) => (index + 1) % Math.max(1, pendingCases.length))}
                    >
                      下一题
                    </button>
                    <button type="button" className="btn secondary" onClick={() => setFocusMode(false)}>
                      查看全部题目
                    </button>
                    <button type="button" className="btn link" onClick={() => setFocusMode(false)}>
                      退出向导
                    </button>
                  </div>
                </>
              ) : (
                <div className="guide-empty-inline">没有待你决的题了。</div>
              )}
            </section>
          )}

          {!focusMode && (
          <section className="cq-board" aria-label="题看板">
            <div className="cq-board-head">
              <div>
                <h4>题看板</h4>
                {pendingCases.length === 0 && (
                  <p className="guide-muted">默认按「需要我做什么」排序；答完一题位置不会整屏乱跳。</p>
                )}
              </div>
              <div className="cq-board-controls">
                <select
                  aria-label="排序"
                  value={sortMode}
                  onChange={(event) => {
                    sortTouched.current = true;
                    setSortMode(event.target.value as SortMode);
                  }}
                >
                  <option value="action">行动优先</option>
                  <option value="activity">最近活动</option>
                  <option value="case">题号</option>
                </select>
                {pendingCases.length > 0 && (
                  <button type="button" className="btn" onClick={() => setFocusMode(true)}>
                    逐题处理（{pendingCases.length}）
                  </button>
                )}
              </div>
            </div>
            <div className="cq-stage-filters" role="group" aria-label="按阶段筛选">
              <button
                type="button"
                className={`cq-filter${filter === 'all' ? ' active' : ''}`}
                onClick={() => setFilter('all')}
              >
                全部 {cases.length}
              </button>
              {STAGES.filter((stage) => (summary?.stages?.[stage] ?? 0) > 0 || filter === stage).map((stage) => (
                <button
                  key={stage}
                  type="button"
                  className={`cq-filter${filter === stage ? ' active' : ''}`}
                  onClick={() => setFilter(stage)}
                >
                  {STAGE_LABELS[stage]} {summary?.stages?.[stage] ?? 0}
                </button>
              ))}
            </div>
            {cases.length === 0 ? (
              <div className="guide-empty-inline">当前没有题目。</div>
            ) : filtered.length === 0 ? (
              <div className="guide-empty-inline">这个阶段没有题。</div>
            ) : (
              <div className="cq-case-board">
                {visibleRows.map((item) => {
                  const pendingIdx = pendingCases.findIndex((pending) => pending.case_id === item.case_id);
                  return (
                  <Fragment key={item.case_id}>
                    <CaseCard
                      item={item}
                      busy={busy}
                      onSubmit={submit}
                      onHistory={(stage) => void openHistory(item.case_id, stage)}
                      roundPendingIds={round ? roundPendingIds : undefined}
                      authorized={roundAuthorized}
                      onAuthorize={authorizeAll}
                      roundEvaluated={currentEvaluated}
                      collapsed
                      onOpenWizard={pendingIdx >= 0 ? () => {
                        setFilter('pending');
                        setFocusIndex(pendingIdx);
                        setFocusMode(true);
                      } : undefined}
                    />
                    {openCaseId === item.case_id && (
                      <CaseHistory
                        key={`${item.case_id}-${historyStage}`}
                        caseId={item.short_id || item.case_id}
                        title={item.cq}
                        items={caseEvents}
                        loading={eventsLoading}
                        error={eventsError}
                        initialStage={historyStage}
                        onClose={() => setOpenCaseId(null)}
                      />
                    )}
                  </Fragment>
                  );
                })}
                {filtered.length > visibleRows.length && (
                  <button
                    type="button"
                    className="btn secondary cq-load-more"
                    onClick={() => setVisibleLimit((limit) => limit + 8)}
                  >
                    显示更多（剩余 {filtered.length - visibleRows.length} 题）
                  </button>
                )}
              </div>
            )}
          </section>
          )}

          {gaps.length > 0 && (
            <details
              className="cq-training-gaps cq-training-gaps-folded"
              open={gapsOpen}
              onToggle={(event) => setGapsOpen(event.currentTarget.open)}
            >
              <summary>本轮缺口（{gaps.length}）</summary>
              <ul>
                {gaps.map((gap) => (
                  <li key={`${gap.gap_type}-${gap.object || ''}`}>
                    <code>{gap.gap_type}</code>
                    <span>{plainCopy(gap.suggestion)}</span>
                    {plainCopy(gap.object) && <i>{plainCopy(gap.object)}</i>}
                  </li>
                ))}
              </ul>
              <TechDetails
                items={gaps.map((gap) => ({
                  label: gap.gap_type,
                  lines: [gap.object || '', gap.suggestion],
                }))}
              />
            </details>
          )}
        </>
      )}
    </section>
  );
}

function visibleCaseDecisions(item: CqLifecycleCase, roundPendingIds?: Set<string>): CqDecision[] {
  const allDecisions = item.decisions ?? [];
  const candidates = allDecisions.filter(
    (decision) => decision.status === 'pending' || decision.status === 'followup',
  );
  const visible = candidates.filter(
    (decision) => decision.status === 'followup'
      || !roundPendingIds
      || roundPendingIds.has(decision.decision_id),
  );
  const fallback = item.stage === 'followup' ? item.latest_decision : item.pending_decision;
  if (allDecisions.length) return visible;
  return fallback && (
    fallback.status === 'followup'
    || !roundPendingIds
    || roundPendingIds.has(fallback.decision_id)
  )
    ? [fallback]
    : [];
}

function CaseOutcome({ item, roundEvaluated }: { item: CqLifecycleCase; roundEvaluated: boolean }) {
  const blockers = item.missing ?? item.blockers ?? [];
  const historyText = item.last_run
    ? `${runStateLabel(item.last_run.state)}${item.last_run.ran_at ? `（${formatTime(item.last_run.ran_at)}）` : ''}`
    : '尚未评估';
  const historyDate = item.last_run?.ran_at
    ? formatTime(item.last_run.ran_at).split(' ')[0]
    : '';
  const lastRunSentence = item.last_run
    ? `上次 ${historyDate || '—'} ${item.last_run.state === 'pass' ? '通过' : runStateLabel(item.last_run.state)}`
    : '上次尚未评估';
  const deliveryText = item.graduated
    ? '可交付'
    : blockers.length > 0
      ? `暂不可交付（${blockers.map(missingLabel).join(' / ')}）`
      : item.graduated === false
        ? '暂不可交付'
        : '—';
  return (
    <div className="cq-case-outcome">
      <span className="cq-case-outcome-history">历史是否通过：<b>{historyText}</b></span>
      {roundEvaluated ? (
        <span className="cq-case-outcome-delivery">本轮是否可交付：<b>{deliveryText}</b></span>
      ) : (
        <span className="cq-case-outcome-delivery">
          <b>{lastRunSentence}；本轮未评估，暂不可归档</b>
        </span>
      )}
    </div>
  );
}

function CaseCard({
  item, busy, onSubmit, onHistory, roundPendingIds, authorized, onAuthorize,
  roundEvaluated = false, focus = false, collapsed = false, onOpenWizard,
}: {
  item: CqLifecycleCase;
  busy: string | null;
  /** #648 P1-10 / #650 P0-1：本轮是否已经评估（只认 fresh）；未评估时题卡不显示可归档/交付结论 */
  roundEvaluated?: boolean;
  authorized: boolean;
  onAuthorize?: () => void;
  onSubmit: (decision: CqDecision, payload: {
    option?: string;
    feedback_text?: string;
    conclusion?: 'adopt' | 'reject' | 'defer';
    authorized?: boolean;
  }) => Promise<void>;
  onHistory: (stage?: string) => void;
  /** #475 / #470：按轮时只渲染本轮可见的待决；不传表示全部。 */
  roundPendingIds?: Set<string>;
  focus?: boolean;
  /** #744：题看板卡片默认折叠；点击标题进入向导（非待裁定题展开详情）。 */
  collapsed?: boolean;
  onOpenWizard?: () => void;
}) {
  const detailsRef = useRef<HTMLDetailsElement | null>(null);
  // #475：同题多条 pending 时全部渲染，不能只画排序后的第一条。
  const decisionsToShow = visibleCaseDecisions(item, roundPendingIds);
  const header = (
    <div
      className={`cq-case-card-head${collapsed ? ' cq-case-card-summary' : ''}`}
      role={collapsed ? 'button' : undefined}
      tabIndex={collapsed ? 0 : undefined}
      onClick={collapsed ? (event) => {
        event.stopPropagation();
        if (onOpenWizard) onOpenWizard();
        else if (detailsRef.current) detailsRef.current.open = !detailsRef.current.open;
      } : undefined}
      onKeyDown={collapsed ? (event) => {
        if (event.key === 'Enter' || event.key === ' ') {
          event.preventDefault();
          if (onOpenWizard) onOpenWizard();
          else if (detailsRef.current) detailsRef.current.open = !detailsRef.current.open;
        }
      } : undefined}
    >
      <span className="cq-case-id" title={`题目 ID：${item.case_id}`}>#{item.short_id || item.ordinal || item.case_id}</span>
      <h4>{plainCopy(item.cq) || '未命名题目'}</h4>
      <span className={`cq-stage-badge stage-${item.stage}`}>{item.stage_label}</span>
      {item.graduated && <span className="cq-badge ok">已可交付</span>}
      {item.failure_triggered && <span className="cq-stage-alert">回归失败</span>}
      {item.intent_pending && <span className="guide-badge">意图待确认</span>}
      {collapsed && <span className="cq-case-open-hint">{onOpenWizard ? '进入逐题处理 →' : '展开查看 →'}</span>}
    </div>
  );
  const body = (
    <>
      {(item.latest_decision?.status === 'resolved' || item.last_disposition) && (
        <div className="cq-stage-marks">
          {item.latest_decision?.status === 'resolved' && (
            <span className="cq-stage-mark">已裁定</span>
          )}
          {item.last_disposition && (
            <span className="cq-stage-mark">
              已处置 · {DISPOSITION_LABELS[String(item.last_disposition.action)] ?? '已记录'}
            </span>
          )}
        </div>
      )}
      <CaseOutcome item={item} roundEvaluated={roundEvaluated} />
      {(item.pending_actions?.length ?? 0) > 0 && (
        <div className="cq-case-action-pending">
          智能体下一步：{item.pending_actions?.map((action) => actionLabel(action.action)).join('、')}
        </div>
      )}
      {decisionsToShow.length > 0 ? (
        decisionsToShow.map((decision) => (
          <DecisionCard
            key={decision.decision_id}
            decision={decision}
            caseId={item.short_id || item.case_id}
            caseTitle={item.cq}
            busy={busy === decision.decision_id}
            onSubmit={onSubmit}
            showAnchor={false}
            authorized={authorized}
            onAuthorize={onAuthorize}
          />
        ))
      ) : (
        <div className="cq-case-action">
          <p>
            {item.stage === 'regression' && item.failure_triggered
              ? '上次评估没通过；看缺口与依据，或等智能体归因。'
              : item.stage === 'passed'
                ? (roundEvaluated
                  ? '本轮通过，可以归档。'
                  : `上次 ${item.last_run?.ran_at ? formatTime(item.last_run.ran_at).split(' ')[0] : '—'} ${item.last_run?.state === 'pass' ? '通过' : '未通过'}；本轮未评估，暂不可归档。`)
                : STAGE_ACTIONS[item.stage] ?? '—'}
          </p>
          {item.latest_decision && <DecisionSummary decision={item.latest_decision} />}
        </div>
      )}
      <div className="cq-case-foot">
        <span className="guide-muted">{item.assertion_summary || '还没有可自动验收的检查'}</span>
        <button type="button" className="btn link" onClick={() => onHistory()}>
          看这道题的记录
        </button>
      </div>
    </>
  );
  if (collapsed) {
    return (
      <article
        className={`cq-case-card is-collapsed stage-${item.stage}`}
        data-case-id={item.case_id}
        onClick={(event) => {
          if ((event.target as HTMLElement).closest('details')) return;
          if (onOpenWizard) onOpenWizard();
        }}
      >
        {header}
        <details className="cq-case-collapse" ref={detailsRef}>
          <summary>展开这道题的详情</summary>
          <div className="cq-case-collapse-body">
            <StageBar stage={item.stage} onSelect={onHistory} />
            {body}
          </div>
        </details>
      </article>
    );
  }
  return (
    <article className={`cq-case-card stage-${item.stage}${focus ? ' focus' : ''}`}>
      {header}
      <StageBar stage={item.stage} onSelect={onHistory} />
      {body}
    </article>
  );
}

function CaseWizardCard({
  item, busy, onSubmit, onHistory, roundPendingIds, authorized, onAuthorize, roundEvaluated,
}: {
  item: CqLifecycleCase;
  busy: string | null;
  roundEvaluated: boolean;
  authorized: boolean;
  onAuthorize?: () => void;
  onSubmit: (decision: CqDecision, payload: {
    option?: string;
    feedback_text?: string;
    conclusion?: 'adopt' | 'reject' | 'defer';
    authorized?: boolean;
  }) => Promise<void>;
  onHistory: (stage?: string) => void;
  roundPendingIds?: Set<string>;
}) {
  const decisionsToShow = visibleCaseDecisions(item, roundPendingIds);
  return (
    <article className={`cq-case-card cq-wizard-card stage-${item.stage}`}>
      <div className="cq-case-card-head">
        <span className="cq-case-id" title={`题目 ID：${item.case_id}`}>#{item.short_id || item.ordinal || item.case_id}</span>
        {decisionsToShow.length === 0 && <h4>{plainCopy(item.cq) || '未命名题目'}</h4>}
        <span className={`cq-stage-badge stage-${item.stage}`}>{item.stage_label}</span>
        {item.graduated && <span className="cq-badge ok">已可交付</span>}
        {item.failure_triggered && <span className="cq-stage-alert">回归失败</span>}
      </div>
      {decisionsToShow.length > 0 ? (
        decisionsToShow.map((decision) => (
          <DecisionCard
            key={decision.decision_id}
            decision={decision}
            caseId={item.short_id || item.case_id}
            caseTitle={item.cq}
            busy={busy === decision.decision_id}
            onSubmit={onSubmit}
            showAnchor={false}
            authorized={authorized}
            onAuthorize={onAuthorize}
            wizard
          />
        ))
      ) : (
        <>
          <CaseOutcome item={item} roundEvaluated={roundEvaluated} />
          <div className="cq-case-action">
            <p>{STAGE_ACTIONS[item.stage] ?? '这题当前不需要作答。'}</p>
            {item.latest_decision && <DecisionSummary decision={item.latest_decision} />}
          </div>
        </>
      )}
      <div className="cq-case-foot">
        <span className="guide-muted">{item.assertion_summary || '还没有可自动验收的检查'}</span>
        <button type="button" className="btn link" onClick={() => onHistory()}>看这道题的记录</button>
      </div>
    </article>
  );
}

function StageBar({ stage, onSelect }: { stage: string; onSelect: (stage?: string) => void }) {
  // #296：终态（通过）不再渲染 7 格阶段条，避免 56 格重复表达同一状态。
  if (stage === 'passed') return null;
  // #325：阶段是按优先级重算的「当前状态」，不是走过的时间线；
  // 只高亮当前格，其余格子样式一致，避免「前面都走过了」的假进度。
  return (
    <div className="cq-stage-bar-wrap">
      <span className="cq-stage-caption">阶段 · 点击查看该阶段的记录（回归可能反复，阶段是当前状态）</span>
      <div className="cq-stage-bar" role="group" aria-label="题目阶段">
        {STAGE_BAR.map((item) => (
          <button
            key={item}
            type="button"
            className={`cq-stage-step${item === stage ? ' active' : ''}`}
            onClick={() => onSelect(item)}
            title={`只看「${STAGE_LABELS[item]}」阶段的事件`}
          >
            {STAGE_LABELS[item]}
          </button>
        ))}
        {stage === 'followup' && <span className="cq-stage-step active">待跟进</span>}
      </div>
    </div>
  );
}

function DecisionSummary({ decision }: { decision: CqDecision }) {
  const conclusion = conclusionLabel(decision.conclusion);
  const basis = decision.basis === 'expert'
    ? `已问${plainCopy(decision.follow_up_with) || '他人'}确认`
    : decision.basis === 'self' ? '自己判断' : '';
  const option = typeof decision.latest_feedback?.option === 'string'
    ? decision.latest_feedback.option
    : '';
  const text = typeof decision.latest_feedback?.feedback_text === 'string'
    ? decision.latest_feedback.feedback_text
    : '';
  return (
    <div className="cq-decision-summary">
      {conclusion && <span>结论：{conclusion}</span>}
      {option && <span>选择：{plainCopy(option)}</span>}
      {text && <span>反馈：{plainCopy(text)}</span>}
      {basis && <span>依据：{basis}</span>}
      <span>{decision.authorized === false ? '未授权' : '已授权'}</span>
    </div>
  );
}

function CaseHistory({
  caseId, title, items, loading, error, initialStage, onClose,
}: {
  caseId: string;
  title: string;
  items: CqTimelineItem[];
  loading: boolean;
  error: string | null;
  initialStage: string;
  onClose: () => void;
}) {
  const [actor, setActor] = useState('');
  const [stage, setStage] = useState(initialStage);
  const filtered = items.filter((item) => {
    if (actor && item.actor_type !== actor) return false;
    if (stage && eventStage(item) !== stage) return false;
    return true;
  });
  return (
    <section className="cq-case-history" aria-label="这道题的记录">
      <div className="cq-case-history-head">
        <div>
          <h4>这道题的记录</h4>
          <p className="guide-muted">{caseId} · {title}</p>
        </div>
        <button type="button" className="btn secondary" onClick={onClose}>收起</button>
      </div>
      <div className="cq-case-history-filters">
        <label className="field">
          <span className="field-label">主体</span>
          <select value={actor} onChange={(event) => setActor(event.target.value)}>
            <option value="">全部</option>
            <option value="human">人</option>
            <option value="agent">智能体</option>
            <option value="system">系统</option>
          </select>
        </label>
        <label className="field">
          <span className="field-label">阶段</span>
          <select value={stage} onChange={(event) => setStage(event.target.value)}>
            <option value="">全部</option>
            {STAGES.map((item) => (
              <option key={item} value={item}>{STAGE_LABELS[item]}</option>
            ))}
          </select>
        </label>
      </div>
      {loading && <div className="guide-muted">正在读取这道题的记录…</div>}
      {error && <div className="element-readonly-note">{error}</div>}
      {!loading && !error && filtered.length === 0 && (
        <div className="guide-empty-inline">这道题还没有匹配的事件。</div>
      )}
      <ol className="cq-case-events">
        {filtered.map((event, index) => (
          <li
            key={`${event.ts}-${event.kind}-${index}`}
            className={`cq-case-event ${event.actor_type || 'system'}`}
          >
            <div className="cq-case-event-head">
              <span className="cq-actor">{actorIcon(event.actor_type)} {actorChannelText(event.actor_type, event.actor)}</span>
              <time>{formatLocalTime(event.ts)}</time>
              <span className="guide-badge muted">{eventLabel(event.kind)}</span>
            </div>
            <p>{plainCopy(timelineSummaryText(event))}</p>
            {event.content && Object.keys(event.content).length > 0 && (
              <TechDetails
                label="展开看这条的技术细节"
                items={[{ label: event.kind || '事件', lines: contentLines(event.content) }]}
              />
            )}
          </li>
        ))}
      </ol>
    </section>
  );
}

// 未授权提示只保留在顶部授权条一处，卡内不再重复；所有可提交控件都指向它。
const AUTHORIZE_HINT_ID = 'cq-round-authorize-hint';

type PendingDecision =
  | { kind: 'option'; option: string }
  | { kind: 'other' }
  | { kind: 'text' }
  // #488：暂缓是状态转移（进 followup），不是对同一问题的另一种回答。
  | { kind: 'defer' };

function DecisionCard({
  decision, caseId, caseTitle, busy, onSubmit, showAnchor = true, authorized, onAuthorize, wizard = false,
}: {
  decision: CqDecision;
  caseId?: string;
  caseTitle?: string;
  busy: boolean;
  /** 由训练现场统一授权：本轮勾一次，所有卡共享。 */
  authorized: boolean;
  /** 卡内确认时可选「本轮剩下不再逐题确认」，由现场统一记下。 */
  onAuthorize?: () => void;
  /** 嵌在题卡里时隐藏重复的 #Qxx 锚点 */
  showAnchor?: boolean;
  /** #744：向导模式只展示题干 / 为什么问你 / 推荐动作 / 一个 primary 按钮，其余折叠。 */
  wizard?: boolean;
  onSubmit: (decision: CqDecision, payload: {
    option?: string;
    feedback_text?: string;
    conclusion?: 'adopt' | 'reject' | 'defer';
    authorized?: boolean;
  }) => Promise<void>;
}) {
  const [text, setText] = useState('');
  // 同一页会有多张决策卡：提示 id 必须按 decision 唯一，否则 aria-describedby 指到别张卡。
  // #256 / #262：任意提交（选项 / 暂缓 / 补充反馈）都先确认；
  // 结论由选项推定，卡上不再有第二个能改同一决策的控件。
  const [pending, setPending] = useState<PendingDecision | null>(null);
  // 卡内确认时决定是否把「本轮剩下不再逐题确认」一起记下。
  const [authorizeRest, setAuthorizeRest] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const confirmRef = useRef<HTMLButtonElement | null>(null);

  // #271 / R23：确认条出现后把焦点送到「确认提交」，键盘 / 读屏用户不必再找。
  useEffect(() => {
    if (pending) confirmRef.current?.focus();
  }, [pending]);

  // #257：决策对象顶到最上面——题号 + 题干首句，避免连续处理时张冠李戴。
  const anchorId = String(caseId || decision.case_id || '');
  const anchorTitle = plainCopy(caseTitle || decision.question || '');
  const shortTitle = anchorTitle.length > 30 ? `${anchorTitle.slice(0, 30)}…` : anchorTitle;

  // #330：依据来源只保留一个选填说明，随任意提交路径一起写入 feedback_text；
  // 「谁负责」由授权勾选框承担，不再用 basis / follow_up_with 两个枚举字段。
  const receipt = () => ({ authorized: true });

  const clearPending = () => {
    setPending(null);
    setNotice(null);
    setAuthorizeRest(false);
  };

  const confirmPending = () => {
    if (!pending) return;
    const current = pending;
    if (!authorized && authorizeRest) onAuthorize?.();
    clearPending();
    const note = text.trim() || undefined;
    if (current.kind === 'option') {
      void onSubmit(decision, {
        option: current.option, feedback_text: note, ...receipt(),
      });
      return;
    }
    if (current.kind === 'other') {
      // 「其他」是合法回答出口：不写文字也能关闭第一步。
      void onSubmit(decision, {
        option: '其他', feedback_text: note || '其他', ...receipt(),
      });
      return;
    }
    if (current.kind === 'defer') {
      // #488：显式结论 defer —— 决策转入 followup，后续仍可继续表态。
      void onSubmit(decision, {
        conclusion: 'defer', feedback_text: note, ...receipt(),
      });
      return;
    }
    void onSubmit(decision, { feedback_text: text, ...receipt() });
  };

  const choose = (option: string) => {
    // #334：选项只是语义回答，不再推定「采纳 / 驳回」，也不改题目状态。
    setPending({ kind: 'option', option });
    setNotice(
      `回答将记录为「${plainCopy(option)}」；题目状态不变，下一步到处置区处理。`,
    );
  };

  const chooseOther = () => {
    setPending({ kind: 'other' });
    setNotice('将把这段回答记为「其他」；题目状态不变，下一步到处置区处理。');
  };

  const chooseDefer = () => {
    // #488：暂缓与 #256/#262 的「不设第二个改结论控件」不冲突——
    // 它不改变对问题的回答，只把决策挂起为 followup，等人稍后继续表态。
    setPending({ kind: 'defer' });
    setNotice('将把这件决策记为「暂缓作答」；它会进入待跟进，之后仍可继续表态。');
  };

  const submitText = () => {
    setPending({ kind: 'text' });
    setNotice('将记录这段说明；如果还没选回答，这题仍停在待裁定。');
  };

  // 键盘路径：1-4 选答案，Enter 确认；输入框里不抢键。
  const onCardKeyDown = (event: React.KeyboardEvent<HTMLDivElement>) => {
    const target = event.target as HTMLElement;
    if (target.closest('input, textarea, select')) return;
    if (event.key === 'Enter') {
      if (pending && !target.closest('button')) {
        event.preventDefault();
        confirmPending();
      }
      return;
    }
    const index = Number(event.key);
    const options = decision.options || [];
    if (index >= 1 && index <= options.length) {
      event.preventDefault();
      choose(options[index - 1]);
    }
  };

  const contextText = plainCopy(decision.context);
  const backgroundText = plainCopy(decision.background);
  const showContextSeparately = Boolean(contextText)
    && !backgroundText.includes(contextText)
    && !contextText.includes(backgroundText);

  const confirmBar = pending && (
    <div className="cq-decision-confirm" role="alert">
      <span>
        {!authorized && '这一条将记为「你已确认」。'}
        {notice}
      </span>
      {!authorized && (
        <label className="cq-inline-authorize">
          <input
            type="checkbox"
            checked={authorizeRest}
            onChange={(event) => setAuthorizeRest(event.target.checked)}
          />
          本轮剩下不再逐题确认
        </label>
      )}
      <button type="button" className="btn" ref={confirmRef} onClick={confirmPending}>
        确认提交
      </button>
      <button type="button" className="btn secondary" onClick={clearPending}>
        取消
      </button>
    </div>
  );

  const optionsList = (
    <div className="cq-training-options">
      {(decision.options || []).map((option, index) => (
        <button
          key={option}
          type="button"
          className={`btn ${!wizard && decision.recommended === option ? 'primary' : 'secondary'}`}
          disabled={busy}
          aria-keyshortcuts={String(index + 1)}
          onClick={() => choose(option)}
        >
          {plainCopy(option)}
          {!wizard && decision.recommended === option && <span className="cq-training-rec">推荐</span>}
        </button>
      ))}
      {/* #334：明确的「其他 / 自定义回答」出口；不写文字也算合法回答。 */}
      <button
        type="button"
        className="btn secondary"
        disabled={busy}
        onClick={chooseOther}
      >
        其他 / 自定义回答
      </button>
      {/* #488：暂缓作答 = 显式结论 defer，进入 followup 后可继续表态。 */}
      <button
        type="button"
        className="btn secondary cq-training-defer"
        disabled={busy}
        onClick={chooseDefer}
      >
        暂缓作答
      </button>
    </div>
  );

  const receiptBlock = (
    <div className="cq-training-receipt">
      <label className="field cq-training-basis">
        <span className="field-label">依据来源与说明（选填）</span>
        <textarea
          rows={2}
          value={text}
          placeholder="可写查了什么、问了谁、为什么这样判断"
          onChange={(event) => setText(event.target.value)}
        />
      </label>
      {text.trim() && (
        <button
          type="button"
          className="btn link cq-training-note-submit"
          disabled={busy}
          onClick={submitText}
        >
          只提交说明
        </button>
      )}
    </div>
  );

  const techBlock = (
    <TechDetails
      items={[{
        label: decisionKindLabel(decision.kind),
        lines: [
          `决策编号：${decision.decision_id}`,
          decision.case_id ? `对应题目：${decision.case_id}` : '',
          `类别：${decision.kind || ''}`,
          `原始背景：${decision.background || ''}`,
          `原始上下文：${decision.context || ''}`,
          `原始理由：${decision.reason || ''}`,
        ],
      }]}
    />
  );

  if (wizard) {
    const recommended = decision.recommended || (decision.options || [])[0] || '';
    return (
      <div className="cq-training-card cq-wizard-decision" onKeyDown={onCardKeyDown}>
        <div className="cq-training-card-head">
          {showAnchor && anchorId && <span className="cq-decision-anchor">#{anchorId}</span>}
          <span className="guide-badge muted">{decisionKindLabel(decision.kind)}</span>
          {shortTitle && <span className="cq-decision-title" title={anchorTitle}>{shortTitle}</span>}
        </div>
        <div className="cq-training-evidence">
          <b>为什么问你</b>
          <p>{backgroundText || '—'}</p>
          {showContextSeparately && (
            <details className="cq-wizard-context">
              <summary>现场依据</summary>
              <p>{contextText}</p>
            </details>
          )}
        </div>
        <h4>{plainCopy(decision.question) || '未命名问题'}</h4>
        <div className="cq-wizard-recommend">
          <b>推荐动作：{plainCopy(recommended) || '其他 / 自定义回答'}</b>
          {decision.reason && <p>推荐理由：{plainCopy(decision.reason)}</p>}
        </div>
        <div className="cq-wizard-primary-row">
          <button
            type="button"
            className="btn primary cq-wizard-primary"
            disabled={busy}
            onClick={() => {
              if (recommended) choose(recommended);
              else chooseOther();
            }}
          >
            {recommended ? `采用推荐：${plainCopy(recommended)}` : '其他 / 自定义回答'}
          </button>
        </div>
        {confirmBar}
        <details className="cq-wizard-more">
          <summary>其他回答方式 / 暂缓 / 说明</summary>
          {optionsList}
          <p className="cq-wizard-defer-note">
            暂缓作答不会跳过待裁定统计：这题仍留在待裁定里，之后可继续表态。
          </p>
          {receiptBlock}
          {(decision.options || []).length === 0 && (
            <p className="field-hint cq-training-no-options">
              这道题没有给选项：把回答写进上面的说明框，再点「其他 / 自定义回答」。
            </p>
          )}
          {techBlock}
        </details>
      </div>
    );
  }

  return (
    <div className="cq-training-card" onKeyDown={onCardKeyDown}>
      <div className="cq-training-card-head">
        {showAnchor && anchorId && <span className="cq-decision-anchor">#{anchorId}</span>}
        <span className="guide-badge muted">{decisionKindLabel(decision.kind)}</span>
        {shortTitle && <span className="cq-decision-title" title={anchorTitle}>{shortTitle}</span>}
      </div>
      <div className="cq-training-evidence">
        <b>为什么问你</b>
        <p>{backgroundText || '—'}</p>
        {showContextSeparately && (
          <>
            <b>现场依据</b>
            <p>{contextText}</p>
          </>
        )}
      </div>
      <h4>{plainCopy(decision.question) || '未命名问题'}</h4>

      {optionsList}
      {receiptBlock}
      {confirmBar}

      {(decision.options || []).length === 0 && (
        <p className="field-hint cq-training-no-options">
          这道题没有给选项：把回答写进上面的说明框，再点「其他 / 自定义回答」。
        </p>
      )}
      {decision.reason && (
        <div className="guide-muted">推荐理由：{plainCopy(decision.reason)}</div>
      )}

      {techBlock}
    </div>
  );
}

function eventStage(event: CqTimelineItem): string {
  const kind = String(event.kind || '');
  if (kind === 'case_authored' || kind === 'case_released' || kind === 'add') return 'authored';
  if (kind === 'regression_case' || kind === 'regression_run') {
    const state = String((event.content as Record<string, unknown> | undefined)?.state || '');
    return state === 'pass' ? 'passed' : 'regression';
  }
  if (kind === 'iteration_archive' || kind === 'gate_result') return 'fixing';
  if (kind === 'decision_asked' || kind === 'decision_agenda' || kind === 'intent_pending_marked') return 'pending';
  if (kind === 'feedback_received') {
    return (event.content as Record<string, unknown> | undefined)?.conclusion === 'defer'
      ? 'followup'
      : 'resolved';
  }
  if (kind === 'decision_resolved_by_self') return 'resolved';
  return '';
}

function contentLines(content: Record<string, unknown>): string[] {
  return [
    '技术视图（业务阅读可忽略）',
    ...Object.entries(content).map(([key, value]) => {
      const text = typeof value === 'object' && value !== null
        ? JSON.stringify(value)
        : String(value ?? '');
      return `${contentFieldLabel(key)}：${text}`;
    }),
  ];
}
