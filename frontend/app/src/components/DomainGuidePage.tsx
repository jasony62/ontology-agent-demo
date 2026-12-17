import { useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { api } from '../api/client';
import type { DomainGuide, GuideCapabilitySlot, GuideExample, GuideParadigmCheck, GuideRulesFile, GuideRulesReport, GuideRuntime, McpSyncStatus } from '../api/client';
import { formatLocalTime } from '../lib/time';
import { classCountLabel, displayDomain, mcpSyncReason } from '../lib/format';
import { GlossaryProvider, TermText } from './TermText';
import CopyBlock, { pretty } from './CopyBlock';
import TripleAccountingLine from './TripleAccountingLine';
import { tripleAccounting } from '../lib/accounting';
import { navigate } from '../lib/routes';

interface Props {
  guide: DomainGuide | null;
  error: string | null;
  loading: boolean;
  onRetry: () => void;
  /** #139：槽位「导入含业务个体的本体」入口 */
  onImport?: () => void;
  /** #139：通用模式槽位的「重载领域，回到领域包」入口 */
  onReloadDomain?: () => void;
  /** #139：切换领域包（target 由后端给） */
  onSwitchDomain?: (domain: string) => void;
  /** #277：MCP 实时同步状态（由 App 统一读取，本页只展示） */
  mcpSync?: McpSyncStatus | null;
  /** #393：体检卡的「让智能体提具体方案」——带建议类别跳到图谱页建议面板 */
  onPropose?: (category: string) => void;
  /** 04「查一条推断依据」：跳到图谱推理视图并选中个体 */
  onOpenProof?: (subject?: string) => void;
  /** #534：04 规则样例的「填入查询框」——把 sample_query 回填到 SPARQL 面板，不自动执行 */
  onFillSparql?: (query: string) => void;
  /** #637：按信息架构只渲染指定章节；缺省全部六问（兼容旧页面与测试）。 */
  sections?: SectionId[];
  /** #637：跨视图规则锚点 /「打开 04 问规则清单」跳转到质量视图。 */
  onOpenRules?: (slug?: string) => void;
  /** #637：06 问 R* 跳转目标在质量视图时的回调。 */
  onOpenRule?: (slug: string) => void;
}

/*
 * 信息归属表（#137 R8）——新增徽标 / 提示 / 文案前先查表：
 *
 *   身份      页头领域下拉（唯一一处名字显示）
 *   状态      01 区现状卡（文件名 + 业务类 / 个体 / 推理新增）
 *   细节与依据 01–06 正文（同一字段只渲染一次，换位置必须换视角）
 *   边界      例外横幅（只写后果）或 03 区能力说明
 *   排障      06 问（guide_version / 契约 / 模式 / 口径）
 *   引导      01 的「试一题」是快捷入口；02 的首次引导一次真能跑完，跑过即消失
 *   术语解释  就地注解层（#138）：不占布局、不入目录、不重复事实
 *
 * 一句话：同一事实只在一个位置出现一次；换位置复述必须换视角。
 */

const SECTIONS = [
  { id: 'overview', no: '01', title: '这个包是干什么的' },
  { id: 'examples', no: '02', title: '能问它什么' },
  { id: 'capabilities', no: '03', title: '能让它做什么' },
  { id: 'trust', no: '04', title: '凭什么可信' },
  { id: 'integrations', no: '05', title: '怎么接进去' },
  { id: 'runtime', no: '06', title: '现在跑的是哪一份' },
] as const;

export type SectionId = (typeof SECTIONS)[number]['id'];

/** 把服务端给的 URL 主机名换成当前访问主机，端口与路径保持不变。 */
function withCurrentHost(raw: string): string {
  if (!raw) return raw;
  try {
    const url = new URL(raw);
    url.hostname = window.location.hostname;
    return url.toString().replace(/\/$/, '');
  } catch {
    return raw;
  }
}

/** #137：首次引导的本地记忆键；与旧页头提示共用，升级后不会重复打扰。 */
const OFFER_ONBOARDING_KEY = 'oa.onboarding.dismissed.v1';

/** #139：槽位状态 → 用户能读懂的徽标文案。 */
const SLOT_STATE_LABEL: Record<string, string> = {
  runnable: '可在页内试跑',
  no_example: '当前不可试跑',
  blocked_generic: '通用模式不可用',
  write_only: '仅预览请求',
  // #526：不再猜「仅 MCP」——框架只能确定「没注册处理器」。
  not_wired: '未接入调用通道',
};

/**
 * #137 R3：把作者写的 scenario 映射到页面上真能发生的一次动作。
 * 先按能力关键词找对应示例题，找不到就滚到最相关的区——每个可点项都必有变化。
 */
function scenarioCapabilityHints(text: string): string[] {
  const hints: string[] = [];
  if (/类|分类|层次/.test(text)) hints.push('classes');
  if (/个体|实例/.test(text)) hints.push('individuals');
  if (/类型/.test(text)) hints.push('types_of');
  if (/属性|取值/.test(text)) hints.push('property_values');
  if (/SPARQL|查询/i.test(text)) hints.push('query_sparql');
  if (/推理|派生|新增/.test(text)) hints.push('infer');
  if (/依据|凭什么|证明/.test(text)) hints.push('proof');
  return hints;
}

function scenarioSection(text: string): SectionId {
  if (/接入|MCP|REST|curl/i.test(text)) return 'integrations';
  if (/可信|依据|凭什么|证明/.test(text)) return 'trust';
  if (/能力|能做|写入/.test(text)) return 'capabilities';
  return 'examples';
}

/** #114：示例题分组顺序——北极星入口与预测题置顶，未声明 group 的归入「其余示例」 */
/** 深色代码块 + 复制按钮（与既有「服务能力」弹窗同一视觉语义） */
/** 静态参数预览：字符串按原文显示（SPARQL 不再被 JSON 引号包住），并提供复制。 */
function StaticParam({ value }: { value: unknown }) {
  const [copied, setCopied] = useState(false);
  const text = typeof value === 'string' ? value : pretty(value);
  return (
    <div className="guide-param-static-row">
      <code className="guide-param-static">{text}</code>
      <button
        type="button"
        className="btn ghost guide-param-copy"
        onClick={async () => {
          try {
            await navigator.clipboard.writeText(text);
            setCopied(true);
            setTimeout(() => setCopied(false), 1500);
          } catch {
            /* clipboard 不可用时静默：内容仍可手动选中复制 */
          }
        }}
      >
        {copied ? '已复制 ✓' : '复制'}
      </button>
    </div>
  );
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

/** 推导链一步的可读文本：领域模板产出可能是字符串或 {kind, content}。 */
function derivationText(step: unknown): string {
  if (typeof step === 'string') return step;
  if (isRecord(step) && typeof step.content === 'string') return step.content;
  return pretty(step);
}

function capabilityNote(guide: DomainGuide, capability: string): string | null {
  return guide.profile.capability_notes[capability] ?? null;
}

/** 能力查询端点：请求体要包成 {kind, params}，其余通用端点原样透传。 */
const CAPABILITY_QUERY_PATH = '/api/domains/current/capabilities/query';
const SIMULATE_PATH = '/api/domains/current/simulate';

/** 示例题的 endpoint 形如 "POST /api/query"；拆成方法 + 路径。 */
function parseEndpoint(endpoint: string | null): { method: string; path: string } | null {
  if (!endpoint) return null;
  const idx = endpoint.indexOf(' ');
  if (idx < 0) return { method: 'POST', path: endpoint };
  return { method: endpoint.slice(0, idx).toUpperCase(), path: endpoint.slice(idx + 1) };
}

/**
 * 示例题实际请求的端点：带 `simulate` 的题走只读推演入口，其余按 guide 声明。
 */
function exampleTarget(example: GuideExample): { method: string; path: string } | null {
  if (example.simulate) return { method: 'POST', path: SIMULATE_PATH };
  return parseEndpoint(example.endpoint);
}

/**
 * 示例题「系统会发出什么请求」的请求体。
 * 能力查询端点由框架分发，需要 kind；通用只读端点（/api/query 等）直接吃
 * 题目 params 的字段，前端不解释键名（字段形状由后端 schema 决定）。
 * 推演题把题目声明的 edits 一并交给后端——改动只落在副本上。
 */
function exampleRequestBody(
  example: GuideExample,
  params: Record<string, unknown>,
): Record<string, unknown> {
  if (example.simulate) {
    return { capability: example.capability, params, edits: example.simulate.edits };
  }
  const target = parseEndpoint(example.endpoint);
  if (target && target.path !== CAPABILITY_QUERY_PATH) return params;
  return { kind: example.capability, params };
}

/** 执行方案卡（#110）：只呈现系统推导出的方案，不提供任何执行 / 调度入口。 */
function PlanCard({ plan }: { plan: Record<string, unknown> }) {
  const [openStep, setOpenStep] = useState<number | null>(null);
  const steps = (Array.isArray(plan.steps) ? plan.steps : []).filter(isRecord);
  const warnings = (Array.isArray(plan.warnings) ? plan.warnings : []).map(String);
  const subDerivations = Array.isArray(plan.sub_derivations) ? plan.sub_derivations : [];
  const executors = new Set(
    steps.map((s) => s.executor).filter((v): v is string => typeof v === 'string' && v !== ''),
  );
  const confirmCount = steps.filter((s) => s.requires_confirmation === true).length;
  const dualCount = steps.filter((s) => s.requires_dual_review === true).length;

  return (
    <div className="guide-plan">
      <div className="guide-plan-head">
        <h5>执行方案</h5>
        <div className="guide-plan-summary">
          共 {steps.length} 步 · {executors.size} 个执行者
          {confirmCount > 0 && ` · ${confirmCount} 处需人工确认`}
          {dualCount > 0 && ` · ${dualCount} 处需双人复核`}
        </div>
      </div>
      <p className="guide-plan-note">以下为推理得出的安排建议，不会自动执行，也不做排班调度。</p>
      {warnings.length > 0 && (
        <ul className="guide-plan-warnings">
          {warnings.map((w, i) => <li key={i}>{w}</li>)}
        </ul>
      )}
      <ol className="guide-plan-steps">
        {steps.map((step, i) => {
          const idx = typeof step.idx === 'number' ? step.idx : i + 1;
          const risk = typeof step.risk_level === 'number' ? step.risk_level : null;
          const constraints = (Array.isArray(step.constraints) ? step.constraints : []).filter(isRecord);
          const reviewers = (Array.isArray(step.reviewers) ? step.reviewers : []).filter(isRecord);
          const unmet = constraints.filter((c) => c.satisfied === false);
          const active = openStep === i;
          return (
            <li key={i} className={active ? 'is-open' : ''}>
              <button className="guide-plan-step" onClick={() => setOpenStep(active ? null : i)}>
                <span className="guide-plan-idx">{idx}</span>
                <span className="guide-plan-task">{String(step.task_label ?? step.task ?? '')}</span>
                <span className="guide-plan-exec">{String(step.executor_label ?? '待人工确认')}</span>
                <span className={`guide-plan-risk risk-${risk ?? 0}`}>风险 {risk ?? '-'}</span>
                <span className="guide-plan-badges">
                  {unmet.map((c, j) => (
                    <span key={j} className={`guide-plan-badge rule-${String(c.rule ?? '').toLowerCase()}`}>
                      {String(c.rule ?? '')} {String(c.label ?? '')}
                    </span>
                  ))}
                </span>
              </button>
              {active && (
                <div className="guide-plan-detail">
                  <p>{String(step.reason ?? '')}</p>
                  {constraints.length > 0 && (
                    <ul className="guide-plan-constraints">
                      {constraints.map((c, j) => (
                        <li key={j} className={c.satisfied === false ? 'is-unmet' : ''}>
                          <strong>{String(c.rule ?? '')} {String(c.label ?? '')}</strong>
                          <span>{String(c.detail ?? '')}</span>
                        </li>
                      ))}
                    </ul>
                  )}
                  {step.requires_dual_review === true && (
                    <div className="guide-plan-reviewers">
                      <h5>可复核人 <span className="guide-plan-review-note">（持有效认证，不是本步执行者）</span></h5>
                      {reviewers.length > 0 ? (
                        <ul>
                          {reviewers.map((r, k) => (
                            <li key={k}>
                              <b>{String(r.agent_label ?? r.agent ?? '')}</b>
                              <code>{String(r.agent ?? '')}</code>
                            </li>
                          ))}
                        </ul>
                      ) : (
                        <p className="guide-plan-review-empty">
                          暂无其他持有效认证的 Agent，需人工指定复核人。
                        </p>
                      )}
                    </div>
                  )}
                  {Array.isArray(subDerivations[i]) && (subDerivations[i] as unknown[]).length > 0 && (
                    <div className="guide-derivation">
                      <h5>依据链</h5>
                      <ol>
                        {(subDerivations[i] as unknown[]).map((d, k) => <li key={k}>{derivationText(d)}</li>)}
                      </ol>
                    </div>
                  )}
                </div>
              )}
            </li>
          );
        })}
      </ol>
    </div>
  );
}

/** 能力清单分组：只读 / 变更 / 其他已声明（未接入调用通道） */
function CapabilityGroup({
  title,
  hint,
  kinds,
  guide,
  disabled,
  write,
  endpoint,
  frameworkCaps,
  footer,
}: {
  title: string;
  hint: string;
  kinds: string[];
  guide: DomainGuide;
  disabled: boolean;
  /** true=变更能力（会写盘）；false=只读能力；undefined=未接入调用通道 */
  write?: boolean;
  endpoint?: string;
  /** #521：框架自带能力集合；判 fallback 文案用，防止把框架能力读成「包没写说明」 */
  frameworkCaps?: Set<string>;
  /** #534：组尾说明（写入闸门归位到变更能力组，不再与规则列表相邻） */
  footer?: ReactNode;
}) {
  const mismatched = new Set(
    guide.reconcile.notes_without_capability.map((item) => item.capability),
  );
  return (
    <div className={`guide-cap-group ${disabled ? 'is-disabled' : ''}`}>
      <div className="guide-cap-head">
        <h4>{title}</h4>
        <span className="guide-cap-count">{kinds.length} 项</span>
      </div>
      <p className="guide-cap-hint">{hint}</p>
      {kinds.length === 0 ? (
        <div className="guide-empty-inline">该包在此分组下没有能力</div>
      ) : (
        <ul className="guide-cap-list">
          {kinds.map((kind) => {
            const note = capabilityNote(guide, kind);
            const body = write
              ? { kind, params: {}, persist: false }
              : { kind, params: {} };
            return (
              <li key={kind} className={mismatched.has(kind) ? 'is-mismatched' : undefined}>
                <div className="guide-cap-line">
                  <code>{kind}</code>
                  {write !== undefined && (
                    <span className={`guide-badge ${write ? 'warn' : 'ok'}`}>
                      {write ? '会写盘' : '只读'}
                    </span>
                  )}
                  {mismatched.has(kind) && (
                    <span className="guide-badge warn">说明与实际不符</span>
                  )}
                </div>
                <span className="guide-cap-note">
                  {note
                    ? <TermText text={note} scope="capabilities" site={`note-${kind}`} />
                    : frameworkCaps?.has(kind)
                      ? '系统自带能力，不需要领域包声明用途'
                      : '该包暂未提供用途说明'}
                </span>
                {endpoint ? (
                  <details className="guide-cap-request">
                    <summary>照着做 · 请求预览</summary>
                    <CopyBlock
                      code={`curl -s -X POST ${window.location.origin}${endpoint} \\\n  -H 'Content-Type: application/json' \\\n  -d '${JSON.stringify(body)}'`}
                      note={write ? '会改图 / 落盘，需确认后再执行' : '只读端点，可重复执行'}
                      label={`${kind} 请求`}
                    />
                  </details>
                ) : (
                  <span className="guide-cap-no-rest">未接入调用通道：页内没有可调用的通用端点</span>
                )}
              </li>
            );
          })}
        </ul>
      )}
      {footer}
    </div>
  );
}

/** 能力来源分层（#521 评论）：来源是组的属性，用分组表达，不靠单个徽标。 */
function CapabilityLayer({
  title,
  hint,
  meta,
  children,
}: {
  title: string;
  hint: string;
  meta: string;
  children: ReactNode;
}) {
  return (
    <section className="guide-cap-layer">
      <div className="guide-cap-layer-head">
        <h3>{title}</h3>
        <span className="guide-cap-count">{meta}</span>
      </div>
      <p className="guide-cap-layer-hint">{hint}</p>
      <div className="guide-cap-grid">{children}</div>
    </section>
  );
}

/** 系统自带能力组（#521）：换领域仍在；标题由外层分组给，不再重复。 */
function FrameworkCapabilityGroup({
  items,
  guide,
}: {
  items: NonNullable<DomainGuide['runtime']['generic_capabilities']>;
  guide: DomainGuide;
}) {
  if (items.length === 0) {
    return <div className="guide-empty-inline">当前后端没有上报系统自带能力</div>;
  }
  return (
    <div className="guide-cap-group guide-cap-group-framework">
      <ul className="guide-cap-list">
        {items.map((item) => {
          const note = capabilityNote(guide, item.capability);
          return (
            <li key={item.capability}>
              <div className="guide-cap-line">
                <code>{item.capability}</code>
                <span className="guide-badge muted">系统自带</span>
              </div>
              <span className="guide-cap-note">
                {note
                  ? <TermText text={note} scope="capabilities" site={`note-${item.capability}`} />
                  : '系统自带能力，不需要领域包声明用途'}
              </span>
              <div className="guide-cap-framework-meta">
                <code>{item.endpoint}</code>
                <span>
                  {item.example_count > 0
                    ? `${item.example_count} 道示例题`
                    : '当前题库没有引用这道能力'}
                </span>
              </div>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

/** 一次能力返回的统一呈现：方案卡（orchestrate）、依据链、原始 JSON。 */
function ResultBody({ data }: { data: unknown }) {
  return (
    <>
      {isRecord(data) && Array.isArray(data.steps) && (
        <PlanCard plan={data} />
      )}
      {isRecord(data) && Array.isArray(data.derivation) && (
        <div className="guide-derivation">
          <h5>依据链</h5>
          <ol>
            {(data.derivation as unknown[]).map((step, i) => (
              <li key={i}>{derivationText(step)}</li>
            ))}
          </ol>
        </div>
      )}
      <CopyBlock code={pretty(data)} label="真实返回" />
    </>
  );
}

function ExamplePanel({
  example,
  runtime,
  draft,
  onParamChange,
  result,
  running,
  onRun,
}: {
  example: GuideExample;
  runtime: GuideRuntime;
  draft: Record<string, unknown>;
  onParamChange: (key: string, value: string) => void;
  result: { loading: boolean; data?: unknown; error?: string } | undefined;
  running: boolean;
  onRun: () => void;
}) {
  const [guess, setGuess] = useState<string | null>(null);
  const [submittedGuess, setSubmittedGuess] = useState<string | null>(null);
  const requestBody = exampleRequestBody(example, draft);
  const target = exampleTarget(example);
  const getQuery = target?.method === 'GET'
    ? new URLSearchParams(
      Object.entries(requestBody)
        .filter(([, value]) => value !== undefined && value !== null)
        .map(([key, value]) => [key, String(value)]),
    ).toString()
    : '';
  const curlTarget = `${window.location.origin}${target?.path ?? CAPABILITY_QUERY_PATH}`
    + (getQuery ? `?${getQuery}` : '');
  const curlCode = target?.method === 'GET'
    ? `curl -s ${curlTarget}`
    : `curl -s -X ${target?.method ?? 'POST'} ${curlTarget} \\\n  -H 'Content-Type: application/json' \\\n  -d '${JSON.stringify(requestBody)}'`;
  const params = Object.entries(draft);
  const predict = example.predict;
  // 结果一到就锁定预测：允许事后改选项会让「先猜」失去意义，预测正确率也不可测
  const predictLocked = predict != null && result?.data !== undefined;
  const predictRevealed = predictLocked && submittedGuess != null;
  const simulation = result?.data !== undefined
    && isRecord(result.data)
    && isRecord(result.data.baseline)
    && isRecord(result.data.simulated)
    ? result.data
    : null;
  const submit = () => {
    if (predict && guess != null) setSubmittedGuess(guess);
    onRun();
  };
  return (
    <div className="guide-do-panel">
      <div className="guide-do-step">
        <div className="guide-do-label">1 · 我要填什么</div>
        {params.length === 0 ? (
          <div className="guide-empty-inline">这道题不需要参数</div>
        ) : (
          <div className="guide-param-grid">
            {params.map(([key, value]) => {
              // 只有「本体里真实存在的个体」才给下拉：类名 / SPARQL 文本这类参数
              // 换成下拉会给出错误候选，页内只作静态预览。
              const selectable =
                example.safe && typeof value === 'string' && runtime.individuals.includes(value);
              return (
                <label className="field" key={key}>
                  <span className="field-label">{key}</span>
                  {selectable ? (
                    <select value={String(value)} onChange={(e) => onParamChange(key, e.target.value)}>
                      {runtime.individuals.map((name) => (
                        <option key={name} value={name}>{name}</option>
                      ))}
                    </select>
                  ) : (
                    <StaticParam value={value} />
                  )}
                  <span className="field-hint">
                    {selectable ? (
                      <TermText
                        text="候选值来自当前本体，可直接换一个再发"
                        scope="examples"
                        site={`param-hint-${example.id}-${key}`}
                      />
                    ) : typeof value === 'string' && /^\s*(SELECT|ASK|CONSTRUCT|DESCRIBE)\b/i.test(value) ? (
                      <>
                        <TermText
                          text="复制后可到「本体 › 图谱 → SPARQL 查询」直接粘贴执行"
                          scope="examples"
                          site={`param-hint-${example.id}-${key}`}
                        />
                        <a className="btn link guide-sparql-link" href="#/ontology/graph">打开本体 › 图谱 →</a>
                      </>
                    ) : example.safe ? (
                      <TermText
                        text="该参数不是本体个体，按原值透传"
                        scope="examples"
                        site={`param-hint-${example.id}-${key}`}
                      />
                    ) : (
                      <TermText
                        text="领域参数原样透传，此处只作预览"
                        scope="examples"
                        site={`param-hint-${example.id}-${key}`}
                      />
                    )}
                  </span>
                </label>
              );
            })}
          </div>
        )}
      </div>

      {/* #135 R5：展开面板常常高于可视区，发送入口放在参数之后、请求预览之前，
          保证卡片滚到顶部后首屏就能看到「用示例问一次」，不用先往下翻一屏。 */}
      {example.safe && (
        <div className="guide-do-action">
          {predict && (
            <div className="guide-predict">
              <div className="guide-predict-q">
                先猜一下：<TermText text={predict.prompt} scope="examples" site={`predict-${example.id}`} />
              </div>
              <div className="guide-predict-options">
                {predict.options.map((option) => (
                  <label
                    key={option}
                    className={`guide-predict-option ${guess === option ? 'is-selected' : ''}`}
                  >
                    <input
                      type="radio"
                      name={`predict-${example.id}`}
                      value={option}
                      checked={guess === option}
                      disabled={predictLocked}
                      onChange={() => setGuess(option)}
                    />
                    <span>{option}</span>
                  </label>
                ))}
              </div>
              {!guess && <div className="guide-run-note">选一个预测后，才能点「先猜后验」。</div>}
            </div>
          )}
          <div className="guide-do-buttons">
            <button
              className="btn"
              onClick={submit}
              disabled={running || result?.loading || (predict != null && (guess == null || predictLocked))}
            >
              {running || result?.loading ? '发送中…' : predict ? '先猜后验' : '用示例问一次'}
            </button>
            <div className="guide-run-note">
              {predict
                ? example.simulate
                  ? '先记录你的预测，再在断言图副本上推演改动；结果区并排给出改动前后与对错'
                  : '先记录你的预测，再发送只读查询；结果区会给出对错与解释'
                : '本次真实返回 · 只读请求 · 数据来自当前本体'}
            </div>
            {result?.error && <div className="guide-error-inline">{result.error}</div>}
          </div>
        </div>
      )}

      <div className="guide-do-step">
        <div className="guide-do-label">2 · 系统会发出什么请求</div>
        <div className="guide-endpoint"><code>{example.endpoint ?? '不提供页内试跑'}</code></div>
        <CopyBlock
          code={curlCode}
          label={`${example.id} 请求`}
          note={
            example.simulate
              ? '只读推演：在断言图副本上施加改动并重新推理，不改活图、不落盘'
              : example.endpoint
                ? '只读请求：不改图、不落盘，可重复执行'
                : '仅预览：该题不提供页内试跑'
          }
        />
      </div>

      <div className="guide-do-step">
        <div className="guide-do-label">3 · 发一次会得到什么</div>
        {!example.safe ? (
          <div className="guide-blocked">{example.reason ?? '该题当前不可试跑'}</div>
        ) : (
          <>
            {predictRevealed && predict && (
              <div className={`guide-predict-result ${submittedGuess === predict.answer ? 'ok' : 'bad'}`}>
                <strong>{submittedGuess === predict.answer ? '✓ 预测正确' : '✗ 预测不符'}</strong>
                <div>你的预测：{submittedGuess}</div>
                <div>参考答案：{predict.answer}</div>
                <p><TermText text={predict.explain} scope="examples" site={`explain-${example.id}`} /></p>
              </div>
            )}
            {simulation && (
              <div className="guide-simulation">
                <div className="guide-sim-col">
                  <div className="guide-run-note">改动前（当前模型）</div>
                  <div className="guide-result">
                    <ResultBody data={simulation.baseline} />
                  </div>
                </div>
                <div className="guide-sim-col">
                  <div className="guide-run-note">改动后（只读推演，不写入系统）</div>
                  <div className="guide-result">
                    <ResultBody data={simulation.simulated} />
                  </div>
                </div>
              </div>
            )}
            {!simulation && result?.data !== undefined && (
              <div className="guide-result">
                {predict && <div className="guide-run-note">当前模型（改动前）的返回：</div>}
                <ResultBody data={result.data} />
              </div>
            )}
          </>
        )}
      </div>
    </div>
  );
}

/**
 * #534：单条规则文件（`<details>`）——标题用业务 label，展开看 comment、
 * 派生样例、可复制查询与只读预览。原先只显示文件名，读者无从判断规则在做什么。
 */
export function RuleFileItem({
  file,
  onFillSparql,
}: {
  file: GuideRulesFile;
  onFillSparql?: (query: string) => void;
}) {
  const [preview, setPreview] = useState<GuideRulesReport | null>(null);
  const [previewBusy, setPreviewBusy] = useState(false);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [showAllActive, setShowAllActive] = useState(false);
  const [showAllPreview, setShowAllPreview] = useState(false);

  const title = (file.label ?? '').trim() || file.file;
  const activeTriples = file.derived_triples ?? [];
  const previewFile = preview?.files?.find((item) => item.file === file.file) ?? preview?.files?.[0] ?? null;
  const previewTriples = previewFile?.derived_triples ?? [];

  const runPreview = async () => {
    setPreviewBusy(true);
    setPreviewError(null);
    try {
      setPreview(await api.rulesPreview(file.file));
    } catch (e) {
      setPreviewError(e instanceof Error ? e.message : String(e));
    } finally {
      setPreviewBusy(false);
    }
  };

  const renderTriples = (
    triples: GuideRulesFile['derived_triples'],
    expanded: boolean,
    setExpanded: (value: boolean) => void,
  ) => {
    const list = triples ?? [];
    if (list.length === 0) {
      return <div className="guide-muted">没有新增结论</div>;
    }
    const visible = expanded ? list : list.slice(0, 5);
    return (
      <>
        <ul className="guide-rule-triples">
          {visible.map((triple, index) => (
            <li key={`${triple.s}-${triple.p}-${triple.o}-${index}`}>
              <code>{triple.s}</code>
              <span className="guide-rule-pred">{triple.p}</span>
              <code>{triple.o}</code>
            </li>
          ))}
        </ul>
        {list.length > 5 && !expanded && (
          <button type="button" className="btn link" onClick={() => setExpanded(true)}>
            展开全部（还有 {list.length - 5} 条）
          </button>
        )}
      </>
    );
  };

  return (
    <li>
      <details className="guide-rule-file" id={`guide-rule-${ruleSlug(file.file)}`}>
        <summary>
          <span className="guide-rule-title">{title}</span>
          <span className={`guide-rule-count ${file.error ? 'bad' : ''}`}>
            {file.error ? '有错误' : `新增 ${file.derived ?? 0} 条`}
          </span>
        </summary>
        <div className="guide-rule-body">
          {title !== file.file && <div className="guide-rule-id"><code>{file.file}</code></div>}
          {file.comment && <p className="guide-rule-comment">{file.comment}</p>}
          {file.error ? (
            <div className="guide-blocked">错误：{file.error}</div>
          ) : (
            <>
              <div className="guide-rule-caption">
                本次激活实际派生 <b>{file.derived ?? 0}</b> 条
                {file.derived_truncated && (
                  <span className="guide-muted">（只列前 {activeTriples.length} 条，未列全）</span>
                )}
              </div>
              {renderTriples(activeTriples, showAllActive, setShowAllActive)}
              {file.sample_query && (
                <div className="guide-rule-query">
                  <CopyBlock
                    code={file.sample_query}
                    note="完整 IRI 免去前缀映射；宾语留变量，IRI 与字面量都能查。"
                    label="规则样例查询"
                  />
                  {onFillSparql && (
                    <button
                      type="button"
                      className="btn secondary"
                      onClick={() => onFillSparql(file.sample_query as string)}
                    >
                      填入查询框
                    </button>
                  )}
                </div>
              )}
              <div className="guide-rule-preview">
                <button
                  type="button"
                  className="btn secondary"
                  disabled={previewBusy}
                  onClick={() => void runPreview()}
                >
                  {previewBusy ? '预览中…' : '预览这条规则'}
                </button>
                <span className="guide-muted">预览不改动当前本体</span>
                {previewError && <div className="guide-blocked">预览失败：{previewError}</div>}
                {previewFile && (
                  <div className="guide-rule-preview-result">
                    <div className="guide-rule-caption">
                      预览派生（不改动本体） <b>{previewFile.derived ?? 0}</b> 条
                      {previewFile.derived_truncated && (
                        <span className="guide-muted">（只列前 {previewTriples.length} 条，未列全）</span>
                      )}
                    </div>
                    {previewFile.error ? (
                      <div className="guide-blocked">错误：{previewFile.error}</div>
                    ) : (
                      renderTriples(previewTriples, showAllPreview, setShowAllPreview)
                    )}
                  </div>
                )}
              </div>
            </>
          )}
        </div>
      </details>
    </li>
  );
}

/** #536：规则文件的稳定锚点（06 的 R* 跳转到 04 的规则清单）。 */
export const ruleSlug = (file: string) => file.replace(/[^A-Za-z0-9_-]+/g, '-');

/** #536：R* 导航目标——规则文件存在则跳转展开，否则标「代码校验」。 */
function ruleRefs(
  files: GuideRulesFile[],
  constraints: string[],
): { id: string; file: GuideRulesFile | null }[] {
  const byId = new Map<string, GuideRulesFile>();
  for (const file of files) {
    const match = /^(R\d+[a-z]?)(?=[_.-])/i.exec(file.file || '');
    if (match) byId.set(match[1], file);
  }
  const ids = new Set<string>(byId.keys());
  // 包作者在口径里点名的编号也要出现在导航里：没有对应规则文件的，
  // 说明它落在领域代码中（如 R4 合规校验），不产出派生。
  for (const line of constraints) {
    for (const match of (line || '').matchAll(/\bR\d+[a-z]?\b/g)) ids.add(match[0]);
  }
  return [...ids]
    .sort((a, b) => a.localeCompare(b, 'en', { numeric: true }))
    .map((id) => ({ id, file: byId.get(id) ?? null }));
}

/** #538：核对列的文案（四态由后端判定，前端只翻译）。 */
function paradigmCheckLabel(check?: GuideParadigmCheck): string {
  if (!check || check.status === 'unverifiable') return '未声明可核对的本体名';
  if (check.status === 'verified') return '本体中已核对';
  if (check.status === 'implementation') return '实现层，不是本体类';
  const missing = check.missing?.length
    ? check.missing.join('、')
    : check.refs.filter((ref) => !ref.exists).map((ref) => ref.name).join('、');
  return `本体中找不到 ${missing || '声明项'}`;
}

export default function DomainGuidePage({
  guide, error, loading, onRetry, onImport, onReloadDomain, onSwitchDomain, mcpSync, onPropose,
  onOpenProof, onFillSparql, sections, onOpenRules, onOpenRule,
}: Props) {
  const visibleSections = useMemo(
    () => (sections && sections.length > 0 ? SECTIONS.filter((section) => sections.includes(section.id)) : [...SECTIONS]),
    [sections],
  );
  const visibleIds = useMemo(() => new Set<SectionId>(visibleSections.map((section) => section.id)), [visibleSections]);
  const sectionCount = String(visibleSections.length || SECTIONS.length).padStart(2, '0');
  const contentRef = useRef<HTMLDivElement | null>(null);
  const [active, setActive] = useState<SectionId>(visibleSections[0]?.id ?? 'overview');
  const [showToc, setShowToc] = useState(true);
  const [openExample, setOpenExample] = useState<string | null>(null);
  // #135：滚动定位请求「排到 DOM 提交之后」再执行，token 让重复请求也能触发一次 effect。
  const [pendingReveal, setPendingReveal] = useState<{ id: string; token: number } | null>(null);

  const [drafts, setDrafts] = useState<Record<string, Record<string, unknown>>>({});
  // #137 R5：02 的首次引导一次真跑；用本地记忆保证只出现一次。01 另有同名快捷入口。
  const [showFirstRun, setShowFirstRun] = useState(() => {
    try {
      return window.localStorage.getItem(OFFER_ONBOARDING_KEY) !== '1';
    } catch {
      return true;
    }
  });
  // #138 R7 / #641 P2：术语提示默认关，用户显式开启后本地记住。
  const [glossaryOn, setGlossaryOn] = useState(() => {
    try {
      return window.localStorage.getItem('oa.glossary.off.v1') === '0';
    } catch {
      return false;
    }
  });
  const toggleGlossary = () => {
    const next = !glossaryOn;
    setGlossaryOn(next);
    try {
      window.localStorage.setItem('oa.glossary.off.v1', next ? '0' : '1');
    } catch {
      // 隐私模式下不可写：本次会话生效即可
    }
  };
  const [results, setResults] = useState<
    Record<string, { loading: boolean; data?: unknown; error?: string }>
  >({});

  // 换包后整体换内容：新的 guide 对象 → 参数草稿、展开项与旧结果全部作废，
  // 不把上一个包的题干 / 能力名 / 数值带进来。
  useEffect(() => {
    setPendingReveal(null);
    if (!guide) {
      setDrafts({});
      setResults({});
      setOpenExample(null);
      return;
    }
    const next: Record<string, Record<string, unknown>> = {};
    for (const example of guide.examples) next[example.id] = { ...example.params };
    setDrafts(next);
    setResults({});
    setOpenExample(null);
    // 滚动容器会被复用：旧包的阅读位置不能带进新包（#135 V6）。
    setActive(visibleSections[0]?.id ?? 'overview');
    if (contentRef.current) contentRef.current.scrollTop = 0;
  }, [guide]);

  const firstSafe = useMemo(
    () => guide?.examples.find((example) => example.safe) ?? null,
    [guide],
  );
  // #130 R3：类计数含 owl:Thing 兜底根，示例题 IMP-01 的「共 N 个类」不含它。
  // 只在导入的本体上标注（默认领域没有类示例题，多一个「业务类」反而多一个问题）。
  const counts = guide?.runtime.counts;
  const classLabel =
    counts && counts.business_classes !== undefined
    && counts.business_classes !== counts.classes
      ? `业务类 ${counts.business_classes}（owl:Thing 不计）`
      : '业务类';

  // 内容短到无需滚动时砍掉左栏，不留装饰目录；内容变长（换包 / 展开示例）再回来。
  useEffect(() => {
    if (!guide) return;
    const el = contentRef.current;
    if (!el) return;
    const measure = () => setShowToc(el.scrollHeight > el.clientHeight + 32);
    measure();
    const observer = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(measure);
    observer?.observe(el);
    window.addEventListener('resize', measure);
    return () => {
      observer?.disconnect();
      window.removeEventListener('resize', measure);
    };
  }, [guide]);

  const scrollToSection = (id: SectionId) => {
    if (!visibleIds.has(id)) {
      if (id === 'trust' && onOpenRules) onOpenRules();
      else if (id === 'integrations') navigate('#/access/mcp');
      else if (id === 'runtime' && onOpenRules) onOpenRules();
      return;
    }
    setActive(id);
    document.getElementById(`guide-${id}`)?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  };

  const handleScroll = () => {
    const container = contentRef.current;
    if (!container) return;
    const top = container.getBoundingClientRect().top;
    let current: SectionId = visibleSections[0]?.id ?? 'overview';
    for (const section of visibleSections) {
      const el = document.getElementById(`guide-${section.id}`);
      if (el && el.getBoundingClientRect().top - top <= 80) current = section.id;
    }
    setActive(current);
  };

  /**
   * #135：把展开的示例题卡片带回内容区顶部（唯一入口）。
   *
   * 只登记请求，真正的 scrollIntoView 放在 useLayoutEffect 里：切题时旧卡收起 + 新卡展开
   * 会让容器高度骤变，同步滚动算在旧高度上，实测 scrollTop 恒定不动。目标始终是卡片
   * 本身（`#guide-example-<id>`），复用 `.guide-example` 已有的 scroll-margin-top: 8px。
   */
  const revealExample = (id: string) => {
    setActive('examples');
    setPendingReveal((current) => ({ id, token: (current?.token ?? 0) + 1 }));
  };

  useLayoutEffect(() => {
    if (!pendingReveal) return;
    const card = document.getElementById(`guide-example-${pendingReveal.id}`);
    // 槽位里的题目默认折叠：定位前先展开所属槽位，否则滚过去也看不见。
    card?.closest('details')?.setAttribute('open', '');
    card?.scrollIntoView?.({ behavior: 'smooth', block: 'start' });
  }, [pendingReveal]);

  /**
   * #536：从 06 的 R* 跳到 04 的对应规则项并展开。
   * 规则项就是 `<details>` 本身，直接设 open 再滚过去；展开会让 04 变高，
   * 但定位在展开之后执行，目标位置仍准确。
   */
  const revealRule = (file: GuideRulesFile) => {
    const slug = ruleSlug(file.file);
    if (!visibleIds.has('trust') && onOpenRule) {
      onOpenRule(slug);
      return;
    }
    setActive('trust');
    const target = document.getElementById(`guide-rule-${slug}`);
    if (target instanceof HTMLDetailsElement) target.open = true;
    (target ?? undefined)?.scrollIntoView?.({ behavior: 'smooth', block: 'start' });
  };

  /**
   * #538：01 问的 R 编号只给导航——滚到 04 问规则清单并展开第一条。
   * 没有规则文件时退回 04 区顶部（空态本身也说明没有规则层）。
   */
  const revealRules = () => {
    if (!visibleIds.has('trust') && onOpenRules) {
      onOpenRules();
      return;
    }
    setActive('trust');
    const first = document.querySelector('#guide-trust details.guide-rule-file');
    if (first instanceof HTMLDetailsElement) {
      first.open = true;
      first.scrollIntoView?.({ behavior: 'smooth', block: 'start' });
      return;
    }
    scrollToSection('trust');
  };

  const toggleExample = (id: string) => {
    if (openExample === id) {
      setOpenExample(null);
      return;
    }
    // 先登记定位，等 setOpenExample 的 DOM 提交完成后由上面的 effect 执行。
    revealExample(id);
    setOpenExample(id);
  };

  const runExample = async (example: GuideExample) => {
    setResults((current) => ({ ...current, [example.id]: { loading: true } }));
    try {
      const params = drafts[example.id] ?? example.params;
      const data = example.simulate
        ? await api.simulate({
            capability: example.capability,
            params,
            edits: example.simulate.edits,
          })
        : await (async () => {
            const target = exampleTarget(example);
            if (!target || target.path === CAPABILITY_QUERY_PATH) {
              return api.queryCapability(example.capability, params);
            }
            return target.method === 'GET'
              ? api.getJson(target.path, params)
              : api.postJson(target.path, params);
          })();
      // 结果只往卡片内部追加，卡片顶部不动，因此不再二次滚动：
      // 旧实现在这里同步 scrollIntoView，返回时会把正在看结果的用户拽回题头（#135 R3/V4）。
      setResults((current) => ({ ...current, [example.id]: { loading: false, data } }));
    } catch (e) {
      setResults((current) => ({
        ...current,
        [example.id]: {
          loading: false,
          error: `请求失败：${e instanceof Error ? e.message : String(e)}`,
        },
      }));
    }
  };

  const dismissFirstRun = () => {
    setShowFirstRun(false);
    try {
      window.localStorage.setItem(OFFER_ONBOARDING_KEY, '1');
    } catch {
      // 隐私模式下不可写：本次会话隐藏即可
    }
  };

  // #137 R5：不是「展开看看」的第三个假按钮——展开 + 定位 + 真发一次只读请求。
  const runFirstExample = () => {
    if (!firstSafe) return;
    dismissFirstRun();
    revealExample(firstSafe.id);
    setOpenExample(firstSafe.id);
    void runExample(firstSafe);
  };

  const handleScenario = (text: string) => {
    const hints = scenarioCapabilityHints(text);
    const example = hints.length
      ? guide?.examples.find((item) => item.safe && hints.includes(item.capability))
      : undefined;
    if (example) {
      revealExample(example.id);
      setOpenExample(example.id);
      return;
    }
    scrollToSection(scenarioSection(text));
  };

  const handleSlotStep = (step: GuideCapabilitySlot['next_steps'][number]) => {
    switch (step.action) {
      case 'open_endpoint':
        scrollToSection('integrations');
        break;
      case 'open_write_flow':
        scrollToSection('capabilities');
        break;
      // #526：已声明但未接通道时指到 03 的声明清单，而不是 05 的 MCP 接入。
      case 'open_declaration':
        scrollToSection('capabilities');
        break;
      case 'reload_domain':
        if (onReloadDomain) onReloadDomain();
        else scrollToSection('runtime');
        break;
      case 'switch_domain':
        if (step.target && onSwitchDomain) onSwitchDomain(step.target);
        else scrollToSection('overview');
        break;
      case 'import_ontology':
        if (onImport) onImport();
        else scrollToSection('runtime');
        break;
      default:
        scrollToSection('integrations');
    }
  };

  if (!guide) {
    return (
      <div className="domain-guide">
        <div className="guide-error-page">
          <h2>{error ? '无法读取当前领域信息' : '正在读取当前领域信息…'}</h2>
          {error ? (
            <>
              <p>{error}</p>
              <button className="btn" onClick={onRetry}>重试</button>
            </>
          ) : (
            <p className="guide-muted">正在从当前领域句柄读取声明与运行态，请稍候。</p>
          )}
        </div>
      </div>
    );
  }

  if (!guide.contract_ok) {
    return (
      <div className="domain-guide">
        <div className="guide-error-page">
          <h2>该包未通过契约校验</h2>
          <p>当前领域 {guide.domain} 的说明文件不合格，页面不降级成半个内容。请修复后重载领域。</p>
          <button className="btn" onClick={onRetry}>重试</button>
        </div>
      </div>
    );
  }

  const { profile, runtime, reconcile } = guide;
  const generic = guide.mode === 'generic';
  const imported = guide.imported === true;
  const otherCapabilities = runtime.other_capabilities;
  const slots = guide.capability_slots ?? [];
  // #521 评论：来源是组的属性。02 区按本包 / 系统自带分区，槽位只留状态徽标。
  const domainSlots = slots.filter((slot) => slot.origin !== 'framework');
  const frameworkSlots = slots.filter((slot) => slot.origin === 'framework');
  // #521：来源判定只看能力名归属。旧后端不发 `generic_capabilities` 时集合为空，
  // 页面回到「包声明」的原语义，不猜测。
  const genericCapabilities = runtime.generic_capabilities ?? [];
  const frameworkCaps = new Set(genericCapabilities.map((item) => item.capability));
  const businessClasses = runtime.counts.business_classes ?? runtime.counts.classes;
  const hasExtraOwlThing = runtime.counts.business_classes !== undefined
    && runtime.counts.business_classes !== runtime.counts.classes;
  // 02 只展开有示例或可直接试跑的槽位；其余收成一条，去 03 看声明清单。
  const primaryDomainSlots = domainSlots.filter(
    (slot) => slot.examples.length > 0 || slot.state === 'runnable',
  );
  const collapsedDomainSlots = domainSlots.filter(
    (slot) => slot.examples.length === 0 && slot.state !== 'runnable',
  );
  const domainDeclared = runtime.query_kinds.length + runtime.apply_kinds.length + otherCapabilities.length;
  const domainWired = runtime.query_kinds.length + runtime.apply_kinds.length;
  const tripleStats = tripleAccounting(runtime.counts);
  const capabilitiesWithoutNote = reconcile.capabilities_without_note
    .filter((cap) => !frameworkCaps.has(cap));
  const mcpDisplayUrl = withCurrentHost(runtime.mcp.url);
  const cqDisplayUrl = withCurrentHost(runtime.mcp.cq_url);
  // #536：06「系统实测」的规则与边界行——规则文件数 / 派生数，以及 R* 导航。
  const ruleFiles = runtime.rules?.files ?? [];
  const refs = ruleRefs(ruleFiles, profile.constraints);
  // #538：01 问对照表只在至少一行可核对时显示核对列；全不可核对（老包）照旧四列。
  const paradigmRows = profile.paradigm_map ?? [];
  const paradigmChecks = new Map(
    (runtime.paradigm_check ?? []).map((check) => [check.element, check]),
  );
  const showParadigmCheck = (runtime.paradigm_check ?? [])
    .some((check) => check.status !== 'unverifiable');
  const paradigmHasRules = paradigmRows.some((row) => /\bR\d/.test(`${row.where} ${row.in_ontology}`));
  // #539：05 问实体字段——可写判定与 schema 端点同源；旧后端无 creatable 按可写处理。
  const entitySchema = runtime.entity_schema;
  const entityWritable = !!entitySchema && entitySchema.creatable !== false;
  const entityFields = entityWritable ? (entitySchema?.fields ?? []) : [];
  const entityCreatePath = (entitySchema?.create_endpoint ?? 'POST /api/domains/current/entities')
    .split(/\s+/).pop();

  const renderExample = (example: GuideExample) => {
    const open = openExample === example.id;
    return (
      <article
        id={`guide-example-${example.id}`}
        key={example.id}
        className={`guide-example ${open ? 'open' : ''}`}
      >
        <div className="guide-example-head">
          <span className="guide-example-id">{example.id}</span>
          <div className="guide-example-title">
            <h4><TermText text={example.question} scope="examples" site={`q-${example.id}`} /></h4>
            <div className="guide-example-meta">
              <code>{example.capability}</code>
              <span>{example.via}</span>
              {example.group && <span className="guide-example-group-tag">{example.group}</span>}
            </div>
          </div>
          <span className={`guide-badge ${example.safe ? 'ok' : 'muted'}`}>
            {example.safe ? '可在页内试跑' : '仅预览请求'}
          </span>
        </div>
        <div className="guide-example-foot">
          <span className="guide-answer-hint">
            {example.predict ? (
              <TermText
                text="预测配对题：展开后先选一个预测，再点「先猜后验」"
                scope="examples"
                site={`predict-hint-${example.id}`}
              />
            ) : (
              <>期望答案：<TermText text={example.answer_hint} scope="examples" site={`answer-${example.id}`} /></>
            )}
          </span>
          <button className="btn secondary" onClick={() => toggleExample(example.id)}>
            {open ? '收起' : '照着做'}
          </button>
        </div>
        {open && (
          <ExamplePanel
            example={example}
            runtime={runtime}
            draft={drafts[example.id] ?? example.params}
            onParamChange={(key, value) => setDrafts((current) => ({
              ...current,
              [example.id]: { ...(current[example.id] ?? example.params), [key]: value },
            }))}
            result={results[example.id]}
            running={results[example.id]?.loading ?? false}
            onRun={() => void runExample(example)}
          />
        )}
      </article>
    );
  };

  const renderSlot = (slot: GuideCapabilitySlot) => (
    <article className="guide-slot" key={slot.capability}>
      <div className="guide-slot-head">
        <div className="guide-slot-title">
          <code>{slot.capability}</code>
          <span className={`guide-badge slot-${slot.state}`}>
            {SLOT_STATE_LABEL[slot.state] ?? slot.state}
          </span>
        </div>
        <p className="guide-slot-note">
          {slot.note
            ? <TermText text={slot.note} scope="examples" site={`note-${slot.capability}`} />
            : slot.origin === 'framework'
              ? '系统自带能力，不需要领域包声明用途'
              : '该包暂未提供用途说明'}
        </p>
        {slot.state !== 'runnable' && (
          <div className="guide-slot-blocked">
            <div className="guide-slot-reason">
              <b>为什么：</b>
              <TermText
                text={slot.reason ?? '当前不可试跑'}
                scope="examples"
                site={`reason-${slot.capability}`}
              />
            </div>
            {slot.next_steps.length > 0 && (
              <div className="guide-slot-steps">
                <b>怎么才能用：</b>
                {slot.next_steps.map((step) => (
                  <button
                    type="button"
                    key={`${step.action}-${step.label}`}
                    className="guide-step"
                    onClick={() => handleSlotStep(step)}
                  >
                    {step.label}
                  </button>
                ))}
              </div>
            )}
          </div>
        )}
      </div>
      {slot.examples.length > 0 ? (
        <details className="guide-slot-examples">
          <summary>{slot.examples.length} 道示例题</summary>
          <div className="guide-example-list">
            {slot.examples.map(renderExample)}
          </div>
        </details>
      ) : (
        <div className="guide-slot-empty">本槽位当前没有可出题的内容。</div>
      )}
    </article>
  );


  return (
    <GlossaryProvider
      enabled={glossaryOn}
      resetKey={`${guide.domain}:${guide.loaded_at}:${guide.guide_version}`}
    >
    <div className="domain-guide">
      <a className="guide-skip" href="#guide-overview">跳到正文</a>
      {/* #137 R2：现状卡 = 文件名 + 可扫读指标；不复述 display_name / summary / 内部状态 */}
      <div className="guide-head guide-status">
        <div className="guide-status-id">
          <span className="guide-status-label">当前本体</span>
          <b className="guide-status-name" title={runtime.ontology}>
            {runtime.ontology_display ?? runtime.ontology}
          </b>
        </div>
        <div className="guide-status-facts">
          <div
            title={hasExtraOwlThing
              ? `含 owl:Thing 共 ${runtime.counts.classes} 类；${classCountLabel(businessClasses, runtime.counts.classes)}`
              : undefined}
          >
            <b>{hasExtraOwlThing ? runtime.counts.classes : businessClasses}</b>
            <span>
              {hasExtraOwlThing
                ? '类'
                : <TermText text="业务类" scope="overview" site="status-business" />}
              {hasExtraOwlThing && (
                <small className="guide-count-sub">
                  {classCountLabel(businessClasses, runtime.counts.classes)}
                </small>
              )}
            </span>
          </div>
          <div><b>{runtime.counts.individuals}</b><span><TermText text="个体" scope="overview" site="status-individuals" /></span></div>
          <div><b>{runtime.counts.inferred}</b><span><TermText text="推理新增" scope="overview" site="status-inferred" /></span></div>
          {/* #378 反馈：业务派生是一个独立指标，数字与其它指标并排；解释交给术语气泡 */}
          {runtime.inference && (
            <div>
              <b>{runtime.inference.business}</b>
              <span><TermText text="业务派生" scope="overview" site="status-business-derived" /></span>
            </div>
          )}
        </div>
        <span className="guide-status-pos">
          正在看 {visibleSections.find((section) => section.id === active)?.no ?? visibleSections[0]?.no ?? '01'} / {sectionCount}
        </span>
        <label className="guide-glossary-toggle guide-glossary-toggle-head">
          <input type="checkbox" checked={glossaryOn} onChange={toggleGlossary} />
          术语提示
        </label>
        {loading && <span className="guide-muted">刷新中…</span>}
      </div>

      {/* #372：游离个体与图谱孤立点同源；只解释形态，不编造关系 */}
      {runtime.isolated_individuals && runtime.isolated_individuals.count > 0 && (
        <details className="guide-isolated">
          <summary>
            个体里有 {runtime.isolated_individuals.count} 个游离个体
            <span className="guide-muted">（只有文字描述、没有对象关系，图谱上是孤立点）</span>
          </summary>
          <p className="guide-muted">
            这不是漏数：它们在文件里本来就没有指向其他资源的关系，所以画不出连线。
          </p>
          <ul className="guide-isolated-list">
            {runtime.isolated_individuals.individuals.map((item) => (
              <li key={item.name}>
                <code>{item.name}</code>
                {item.types.length > 0 && (
                  <span className="guide-muted">{item.types.join(' / ')}</span>
                )}
              </li>
            ))}
          </ul>
        </details>
      )}

      {/* #137 R4：例外横幅只写后果，generic / imported 按优先级只取一条 */}
      {generic ? (
        <div className="mode-banner">
          <TermText
            text="领域能力整组不可用；图谱 / 物化 / SPARQL 等通用能力不受影响。重启服务可回到默认领域。"
            scope="banner"
            site="generic"
          />
        </div>
      ) : imported ? (
        <div className="mode-banner">
          <TermText
            text="只读：领域专属推理不可用；重启服务会回到默认领域，导入文件仍保留在 data/uploads/。"
            scope="banner"
            site="imported"
          />
        </div>
      ) : null}

      <div className={`guide-layout ${showToc ? '' : 'no-toc'}`}>
        {showToc && (
          <nav className="guide-toc" aria-label="六问目录">
            {visibleSections.map((section, index) => (
              <button
                key={section.id}
                className={`guide-toc-item ${active === section.id ? 'active' : ''}`}
                aria-current={active === section.id ? 'step' : undefined}
                onClick={() => scrollToSection(section.id)}
              >
                <span className="guide-toc-no">{section.no}</span>
                <span>{section.title}</span>
                {active === section.id && <span className="guide-toc-pos">{String(index + 1).padStart(2, '0')}/{sectionCount}</span>}
              </button>
            ))}
          </nav>
        )}

        <div className="guide-content" ref={contentRef} onScroll={handleScroll}>
          {visibleIds.has('overview') && (
          <section id="guide-overview" className="guide-section">
            <div className="guide-section-head"><span>01</span><h2>这个包是干什么的</h2></div>
            <div className="guide-hero">
              {/* #137 R3：profile.summary 全页只在这里渲染一次 */}
              <p className="guide-hero-summary">
                <TermText text={profile.summary} scope="overview" site="summary" />
              </p>
              {profile.scenarios.length > 0 && (
                <div className="guide-tags">
                  {profile.scenarios.map((item) => (
                    <button
                      type="button"
                      key={item}
                      className="guide-tag guide-tag-action"
                      onClick={() => handleScenario(item)}
                      title="点击直接跳到对应示例题或正文"
                    >
                      {item}
                    </button>
                  ))}
                </div>
              )}
            </div>
            {runtime.health && (
              <div className={`guide-health ${runtime.health.profile}`} role="note">
                <div className="guide-health-head">
                  <span className="guide-health-label">
                    <TermText text="本体体检" scope="overview" site="health-label" />
                  </span>
                  <b>{runtime.health.profile_label}</b>
                </div>
                <div className="guide-health-facts">
                  <TermText
                    text={`个体 ${runtime.health.facts.individuals} · TBox 公理 ${runtime.health.facts.axioms} · 推理新增 ${runtime.health.facts.inferred}（业务 ${runtime.health.facts.business_inferred}）`}
                    scope="overview"
                    site="health-facts"
                  />
                </div>
                <ul className="guide-health-list">
                  {runtime.health.expectations.map((item) => (
                    <li key={item.feature} className={item.available ? 'ok' : 'off'}>
                      <span className="guide-health-mark" aria-hidden="true">{item.available ? '✓' : '—'}</span>
                      <b>{item.feature}</b>：
                      <TermText text={item.detail} scope="overview" site={`health-${item.feature}`} />
                    </li>
                  ))}
                </ul>
                <div className="guide-health-next">
                  <b>下一步：</b>
                  <TermText text={runtime.health.suggestion} scope="overview" site="health-next" />
                  {firstSafe && (
                    <button
                      type="button"
                      className="btn secondary guide-health-try"
                      title="展开第一道可试跑的题，就地发一次只读请求"
                      onClick={runFirstExample}
                    >
                      试一题
                    </button>
                  )}
                  {onPropose && (
                    <button
                      type="button"
                      className="btn secondary guide-health-propose"
                      title="带着体检上下文打开右侧改进建议面板，让智能体按缺口提具体方案"
                      onClick={() => onPropose(
                        runtime.health?.profile === 'terminology_only' ? 'instance' : 'axiom',
                      )}
                    >
                      让智能体提具体方案 →
                    </button>
                  )}
                </div>
              </div>
            )}
            <div className="guide-two-col">
              <div className="guide-card">
                <h3>覆盖什么</h3>
                {profile.covers.length ? (
                  <ul className="guide-list">
                    {profile.covers.map((item) => (
                      <li key={item}><TermText text={item} scope="overview" site={`cover-${item}`} /></li>
                    ))}
                  </ul>
                ) : (
                  <div className="guide-empty-inline">该包未声明覆盖范围</div>
                )}
              </div>
              <div className="guide-card">
                <h3>不覆盖什么</h3>
                {profile.not_covers.length ? (
                  <ul className="guide-list muted">
                    {profile.not_covers.map((item) => (
                      <li key={item}><TermText text={item} scope="overview" site={`not-cover-${item}`} /></li>
                    ))}
                  </ul>
                ) : (
                  <div className="guide-empty-inline">该包未声明不覆盖范围</div>
                )}
              </div>
            </div>
            {paradigmRows.length > 0 && (
              <div className="guide-paradigm">
                <h3>范式要素对照</h3>
                <p className="guide-section-hint">
                  <TermText
                    text="以下由领域包手写，是从业务词汇到本体词汇的迁移对照，不是从本体自动生成的视图。"
                    scope="overview"
                    site="paradigm-hint"
                  />
                  <br />
                  <TermText
                    text="「你的系统里通常对应什么」列是你自己系统里的类比物，本体里没有这些类，以第二列为准。"
                    scope="overview"
                    site="paradigm-yours-hint"
                  />
                </p>
                <div className="guide-table-wrap">
                  <table className="guide-table">
                    <thead>
                      <tr>
                        <th>要素</th>
                        <th>本体里叫什么</th>
                        <th>在系统哪一步起作用</th>
                        <th>你的系统里通常对应什么</th>
                        {showParadigmCheck && <th>核对</th>}
                      </tr>
                    </thead>
                    <tbody>
                      {paradigmRows.map((row) => {
                        const check = paradigmChecks.get(row.element);
                        return (
                          <tr key={row.element}>
                            <td>{row.element}</td>
                            <td><code>{row.in_ontology}</code></td>
                            <td><TermText text={row.where} scope="overview" site={`where-${row.element}`} /></td>
                            <td><TermText text={row.yours} scope="overview" site={`yours-${row.element}`} /></td>
                            {showParadigmCheck && (
                              <td className={`guide-paradigm-check ${check?.status ?? 'unverifiable'}`}>
                                {paradigmCheckLabel(check)}
                              </td>
                            )}
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
                {paradigmHasRules && (
                  <p className="guide-section-hint guide-paradigm-rules">
                    <TermText
                      text="第三列的 R 编号是领域包内部编号，规则清单见 04 问。"
                      scope="overview"
                      site="paradigm-rules"
                    />
                    <button type="button" className="btn link" onClick={revealRules}>
                      打开 04 问规则清单 →
                    </button>
                  </p>
                )}
              </div>
            )}
          </section>  )}


          {visibleIds.has('examples') && (
          <section id="guide-examples" className="guide-section">
            <div className="guide-section-head"><span>02</span><h2>能问它什么</h2></div>
            <p className="guide-section-hint">
              <TermText
                text="示例题随领域包预置，是「固定参数 + 只读请求」，不是自然语言问答；点开就能看到请求与真实返回。槽位分「本包能力」与「系统自带能力」两层，题目只是挂在槽位下的示例。"
                scope="examples"
                site="hint"
              />
            </p>
            <p className="guide-muted">
              <TermText
                text="规则推出的结论在推理闭包里。要只看自己写进去的数据，把查询口径切到「断言图」。"
                scope="examples"
                site="reasoning-scope"
              />
            </p>

            {showFirstRun && (
              <div className="guide-first-run" role="note">
                {firstSafe ? (
                  <>
                    <span>第一次用？用下面这道题真跑一次，看看返回什么。</span>
                    <button type="button" className="btn" onClick={runFirstExample}>试一题</button>
                  </>
                ) : (
                  <span>该领域当前没有可页内试跑的示例题，可以按第 05 问直接发请求。</span>
                )}
                <button
                  type="button"
                  className="guide-first-run-close"
                  aria-label="关闭首次提示"
                  title="关闭提示"
                  onClick={dismissFirstRun}
                >
                  ×
                </button>
              </div>
            )}

            {slots.length === 0 ? (
              <div className="guide-empty">该包未声明任何能力槽位。</div>
            ) : (
              <div className="guide-slot-groups">
                {domainSlots.length > 0 && (
                  <section className="guide-slot-group">
                    <h3 className="guide-slot-group-title">本包能力</h3>
                    <p className="guide-slot-group-hint">
                      随当前领域包变化：换包后这一组按新包的声明与处理器重算。
                    </p>
                    <div className="guide-slot-list">
                      {primaryDomainSlots.map(renderSlot)}
                    </div>
                    {collapsedDomainSlots.length > 0 && (
                      <details className="guide-slot-collapsed">
                        <summary>
                          另有 {collapsedDomainSlots.length} 项已声明但页内无题、无调用通道：
                          {collapsedDomainSlots.map((slot) => slot.capability).join(' · ')}
                        </summary>
                        <div className="guide-slot-collapsed-list">
                          {collapsedDomainSlots.map((slot) => (
                            <article className="guide-slot guide-slot-compact" key={slot.capability}>
                              <div className="guide-slot-head">
                                <div className="guide-slot-title">
                                  <code>{slot.capability}</code>
                                  <span className={`guide-badge slot-${slot.state}`}>
                                    {SLOT_STATE_LABEL[slot.state] ?? slot.state}
                                  </span>
                                </div>
                                <p className="guide-slot-note">
                                  {slot.note || '该包暂未提供用途说明'}
                                </p>
                                <div className="guide-slot-blocked">
                                  <div className="guide-slot-reason">
                                    <b>为什么：</b>
                                    {slot.reason ?? '当前不可试跑'}
                                  </div>
                                  {slot.next_steps.length > 0 && (
                                    <div className="guide-slot-steps">
                                      <b>怎么才能用：</b>
                                      {slot.next_steps.map((step) => (
                                        <button
                                          type="button"
                                          key={`${step.action}-${step.label}`}
                                          className="guide-step"
                                          onClick={() => handleSlotStep(step)}
                                        >
                                          {step.label}
                                        </button>
                                      ))}
                                    </div>
                                  )}
                                </div>
                              </div>
                            </article>
                          ))}
                        </div>
                        <button
                          type="button"
                          className="btn link"
                          onClick={() => scrollToSection('capabilities')}
                        >
                          看第 03 问的声明清单 →
                        </button>
                      </details>
                    )}
                  </section>
                )}
                {frameworkSlots.length > 0 && (
                  <section className="guide-slot-group">
                    <h3 className="guide-slot-group-title">系统自带能力</h3>
                    <p className="guide-slot-group-hint">
                      平台提供，换任意领域都在；通用模式下本包能力不可用时这一组仍可查。
                    </p>
                    <details className="guide-framework-slots">
                      <summary>
                        系统自带能力 {frameworkSlots.length} 项（均可试跑，展开看示例）
                      </summary>
                      <div className="guide-slot-list">
                        {frameworkSlots.map(renderSlot)}
                      </div>
                    </details>
                  </section>
                )}
              </div>
            )}
          </section>  )}


          {visibleIds.has('capabilities') && (
          <section id="guide-capabilities" className="guide-section">
            <div className="guide-section-head"><span>03</span><h2>能让它做什么</h2></div>
            <p className="guide-section-hint">
              <TermText
                text="只读能力可以反复调用；变更能力会改本体，页内不提供试跑。口径与「预览 / 写入 / 导出」一致：写入是不可逆的，必须走既有确认流程。"
                scope="capabilities"
                site="hint"
              />
            </p>
            {generic && (
              <div className="guide-blocked">
                <TermText
                  text="当前为通用模式：领域能力整组不可用。切回领域模式后再试。"
                  scope="capabilities"
                  site="generic-blocked"
                />
              </div>
            )}
            <div className="guide-cap-layers">
              <CapabilityLayer
                title="本包能力"
                hint="只读 / 变更 / 其他已声明三组都来自当前领域包：换包时随包变化，包不注册就没有。"
                meta={`${domainDeclared} 项 · 可调用 ${domainWired} · 未接通道 ${otherCapabilities.length}`}
              >
                <CapabilityGroup
                  title="只读能力"
                  hint="POST /api/domains/current/capabilities/query · 不改图、不落盘"
                  kinds={runtime.query_kinds}
                  guide={guide}
                  disabled={generic}
                  write={false}
                  endpoint="/api/domains/current/capabilities/query"
                  frameworkCaps={frameworkCaps}
                />
                <CapabilityGroup
                  title="变更能力（会写盘 / 改图）"
                  hint="POST /api/domains/current/capabilities/apply · 不保证幂等"
                  kinds={runtime.apply_kinds}
                  guide={guide}
                  disabled={generic}
                  write
                  endpoint="/api/domains/current/capabilities/apply"
                  frameworkCaps={frameworkCaps}
                  footer={(
                    <div className="guide-gate">
                      <b>改本体要走确认，写入不可撤销</b>：
                      <TermText
                        text={imported || generic
                          ? '当前没有注册任何写入能力，能调的只有只读查询（见本组与只读能力组）。'
                          : '写操作只走本组变更能力，并且必须走既有确认流程；写入不可逆。'}
                        scope="trust"
                        site="gate"
                      />
                    </div>
                  )}
                />
                <CapabilityGroup
                  title="其他已声明能力"
                  hint="已声明但没有注册只读 / 变更处理器，页内不提供试跑"
                  kinds={otherCapabilities}
                  guide={guide}
                  disabled={generic}
                  frameworkCaps={frameworkCaps}
                />
              </CapabilityLayer>
              {/* #521：系统自带能力单独成层——通用模式下本包三组置灰，这一层
                  仍可用，正好说明能力没有跟着包一起消失。 */}
              <CapabilityLayer
                title="系统自带能力"
                hint="不依赖领域包声明：换任意领域都在；通用模式下上面三层置灰时这一层仍可用。"
                meta={`${genericCapabilities.length} 项`}
              >
                <FrameworkCapabilityGroup items={genericCapabilities} guide={guide} />
              </CapabilityLayer>
            </div>
            {reconcile.capabilities_without_note.filter((cap) => !frameworkCaps.has(cap)).length > 0 && (
              <div className="guide-note-box">
                以下能力实测存在、但该包暂未提供用途说明：
                {reconcile.capabilities_without_note
                  .filter((cap) => !frameworkCaps.has(cap))
                  .map((cap) => <code key={cap}>{cap}</code>)}
              </div>
            )}
            {reconcile.notes_without_capability.length > 0 && (
              <div className="guide-cap-group is-disabled guide-mismatch-group">
                <div className="guide-cap-head">
                  <h4>说明与实际不符</h4>
                  <span className="guide-cap-count">{reconcile.notes_without_capability.length} 项</span>
                </div>
                <ul className="guide-cap-list">
                  {reconcile.notes_without_capability.map((item) => (
                    <li key={item.capability} className="is-mismatched">
                      <code>{item.capability}</code>
                      <span className="guide-cap-note">{item.note}</span>
                      <span className="guide-badge warn">说明与实际不符</span>
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </section>  )}


          {visibleIds.has('trust') && (
          <section id="guide-trust" className="guide-section">
            <div className="guide-section-head"><span>04</span><h2>凭什么可信</h2></div>
            <p className="guide-section-hint">
              <TermText
                text="左边是可核验的证据，右边是本次推理的实际状态。这里不拦任何操作——写操作只在第 03 问的变更能力里。"
                scope="trust"
                site="hint"
              />
            </p>
            <div className="guide-two-col">
              <div className="guide-card">
                <h3>凭什么可信</h3>
                <div className="guide-muted guide-reconcile-note">
                  <TripleAccountingLine counts={runtime.counts} />
                </div>
                <div className="guide-stats">
                  <div><b>{tripleStats.triples ?? '—'}</b><span>三元组总数</span></div>
                  <div><b>{tripleStats.assertedInGraph ?? '—'}</b><span>入图断言</span></div>
                  <div><b>{tripleStats.inferred ?? '—'}</b><span>推理</span></div>
                  <div title={hasExtraOwlThing
                    ? `含 owl:Thing 共 ${runtime.counts.classes} 类；${classCountLabel(businessClasses, runtime.counts.classes)}`
                    : undefined}
                  >
                    <b>{hasExtraOwlThing ? runtime.counts.classes : businessClasses}</b>
                    <span title="业务类不含 owl:Thing 兜底根">
                      {hasExtraOwlThing ? '类' : classLabel}
                      {hasExtraOwlThing && (
                        <small className="guide-count-sub">{classLabel}</small>
                      )}
                    </span>
                  </div>
                  <div><b>{runtime.counts.individuals}</b><span><TermText text="个体" scope="trust" site="trust-individuals" /></span></div>
                </div>
                {runtime.inference && (
                  <div className="guide-muted">
                    <TermText
                      text={`推理新增构成：自反 ${runtime.inference.reflexive} · 元层 ${runtime.inference.meta} · 业务派生 ${runtime.inference.business}${runtime.inference.business === 0 ? '（推不出新的业务结论）' : ''}`}
                      scope="trust"
                      site="inference"
                    />
                  </div>
                )}
                <div className="guide-reconcile">
                  <span>
                    对账：领域声明 {domainDeclared} 项 · 可调用 {domainWired} 项 · 未接通道 {otherCapabilities.length} 项
                  </span>
                  <span>
                    说明缺失 {capabilitiesWithoutNote.length} · 说明多余 {reconcile.notes_without_capability.length}
                  </span>
                </div>
                {reconcile.unavailable_examples.length > 0 && (
                  <p className="guide-muted guide-unavailable">
                    另有 {reconcile.unavailable_examples.length} 道示例不提供页内试跑：
                    {reconcile.unavailable_examples.map((item) => (
                      <span key={item.id}>{item.id}{item.reason ? `（${item.reason}）` : ''}</span>
                    ))}
                  </p>
                )}
                <p className="guide-proof-entry">
                  <TermText
                    text="任意一条结论都能查推导依据（"
                    scope="trust"
                    site="proof-lead"
                  />
                  <code>GET /api/ontology/proof</code>
                  <TermText
                    text="），不是信我，是可核。"
                    scope="trust"
                    site="proof-tail"
                  />
                  {onOpenProof && (
                    <button
                      type="button"
                      className="btn secondary guide-proof-action"
                      onClick={() => onOpenProof(runtime.individuals[0])}
                      title="切到图谱页的推理视图，并选中一个个体查看前提链"
                    >
                      查一条推断依据 →
                    </button>
                  )}
                  <a href="/api-docs" target="_blank" rel="noreferrer">打开接口文档 ↗</a>
                </p>
              </div>
              <div className="guide-card">
                <h3>推理层状态</h3>
                {runtime.rules ? (
                  <div className="guide-rules">
                    <div className="guide-kv"><span>规则执行</span><b>{runtime.rules.ok ? '成功' : '有错误'}</b></div>
                    <div className="guide-kv"><span>本次新增结论</span><b>{runtime.rules.total_derived ?? '—'} 条</b></div>
                    <p className="guide-muted guide-rule-note">
                      <TermText
                        text="这是规则层（rules/*.ttl）本次推理新增的结论，与上方物化推出来的数不是同一口径：规则派生只由规则文件产出，物化是 OWL RL 闭包。"
                        scope="trust"
                        site="rules-scope"
                      />
                    </p>
                    {runtime.rules.files.length > 0 && (
                      <ul className="guide-rule-files">
                        {runtime.rules.files.map((file) => (
                          <RuleFileItem key={file.file} file={file} onFillSparql={onFillSparql} />
                        ))}
                      </ul>
                    )}
                    <details className="guide-rule-cost">
                      <summary>激活耗时（排查用）</summary>
                      <div className="guide-kv"><span>物化 / 规则</span><b>{runtime.rules.materialize_ms ?? '—'} ms / {runtime.rules.elapsed_ms ?? '—'} ms</b></div>
                      <p className="guide-muted">本次引擎重建的一次性开销，与查询、写操作无关；规模变大后用它判断是不是引擎变慢。</p>
                    </details>
                  </div>
                ) : (
                  <div className="guide-empty-inline">
                    <TermText
                      text="当前领域没有加载规则层（rules/*.ttl），因此没有规则要执行；带规则层的领域包会在这里显示「规则是否成功 / 新增多少条结论 / 每个文件派生什么」。"
                      scope="trust"
                      site="rules-empty"
                    />
                  </div>
                )}
                <p className="guide-muted">
                  <TermText
                    text="规则推出的结论在推理闭包里。要只看自己写进去的数据，把查询口径切到「断言图」。"
                    scope="trust"
                    site="rules-reasoning"
                  />
                </p>
              </div>
            </div>
          </section>  )}


          {visibleIds.has('integrations') && (
          <section id="guide-integrations" className="guide-section">
            <div className="guide-section-head"><span>05</span><h2>怎么接进去</h2></div>
            {profile.integrations.length ? (
              <ul className="guide-list">
                {profile.integrations.map((item) => (
                  <li key={item}><TermText text={item} scope="integrations" site={`integration-${item}`} /></li>
                ))}
              </ul>
            ) : (
              <div className="guide-empty-inline">该包未提供接入说明</div>
            )}

            <h3 className="guide-subhead">MCP 接入（智能体自动发现工具）</h3>
            <p className="guide-section-hint">
              <TermText
                text="MCP Server 自带引擎，不需要先启动 REST API；工具随当前领域注册。页面切换领域后会自动通知 MCP 同步，未同步时页头会提示并可一键修复。"
                scope="integrations"
                site="mcp-hint"
              />
            </p>
            {mcpSync?.running ? (
              <p className={mcpSync.synced ? 'guide-muted' : 'guide-muted mcp-warn-text'}>
                MCP 当前领域：<b>{mcpSync.mcp_domain ? displayDomain(mcpSync.mcp_domain, mcpSync.mcp_domain === guide.domain ? guide.display_name : undefined) : '未知'}</b>
                {' · '}工具 {mcpSync.tools ?? '—'} 个（领域专属 {mcpSync.domain_tools ?? 0} 个）
                {mcpSync.synced
                  ? ' · 与页面一致'
                  : ` · ${mcpSyncReason(mcpSync, (id) => displayDomain(id, id === guide.domain ? guide.display_name : undefined))}`}
                {mcpSync.degraded && (
                  <span className="mcp-warn-text">
                    {' '}· 已降级启动（{mcpSync.degraded_reason || '当前没有导入态本体'}）
                  </span>
                )}
              </p>
            ) : (
              <p className="guide-muted">未检测到 MCP 服务；启动后这里会显示它实际绑定的领域与工具数。</p>
            )}
            {runtime.mcp.note && (
              <p className="guide-muted">
                <TermText text={runtime.mcp.note} scope="integrations" site="mcp-note" />
              </p>
            )}
            <h4 className="guide-subhead">MCP 工具清单</h4>
            <ul className="guide-list guide-mcp-tools">
              <li>
                <code>materials_list</code> / <code>materials_read</code> / <code>materials_search</code>：
                领域资料只读三工具（清单 / 读正文 / 关键词检索，响应带当前领域与 epoch；
                上传、删除与重转只在人工工作台或 CLI 操作）。
              </li>
              <li>
                <code>ontology_advice_context</code> / <code>ontology_advice_validate</code> /{' '}
                <code>ontology_advice_submit</code> 等 6 个建议工具，加 <code>advice_round_open</code> /{' '}
                <code>advice_round_close</code> 共 8 个：改进建议上下文、形状、校验、提交、恢复、清单与改进轮开关（框架级，随本体走）。
              </li>
              <li>
                领域专属工具随当前领域包注册（数量见上方实时状态）；引擎通用查询工具与{' '}
                <code>mcp_status</code> 自省工具不随领域变化。
              </li>
            </ul>
            <div className="guide-mcp-grid">
              <div className="guide-card">
                <h4>Streamable HTTP（豆包等连接器）</h4>
                <p className="guide-muted">
                  连接器传输类型选 HTTP，URL 填 <code>{mcpDisplayUrl}</code>
                  （本体推理工具；CQ 出题 / 训练工具在 <code>{cqDisplayUrl}</code>，完整配置见「接入 › MCP 配置」，CQ 概览页保留 cq_url 指针）。
                  主机名已按当前访问地址替换；MCP 与 API 同主机、不同端口，经反向代理时请按实际协议与主机调整。
                </p>
                <CopyBlock code={`# 启动 MCP Server\n${runtime.mcp.start_command}`} label="MCP 启动命令" />
                <CopyBlock
                  code={pretty({
                    mcpServers: {
                      'ontology-agent-demo': {
                        type: 'http',
                        url: mcpDisplayUrl,
                      },
                    },
                  })}
                  label="HTTP 客户端配置"
                  note="通用 MCP 客户端配置；字段名以客户端为准（部分客户端用 transport 替代 type）"
                />
              </div>
              <div className="guide-card">
                <h4>stdio（本地 MCP 客户端）</h4>
                <p className="guide-muted">
                  stdio 是单通道：这一份命令同时含本体与 CQ 全部工具，不需要分别配置。
                </p>
                <CopyBlock code={runtime.mcp.stdio_command} label="stdio 启动命令" />
                <CopyBlock
                  code={pretty({
                    mcpServers: {
                      'ontology-agent-demo': {
                        command: '<项目根目录>/.venv/bin/python',
                        args: [
                          '<项目根目录>/mcp/mcp_server.py',
                          '--domain', runtime.mcp.domain,
                          '--transport', 'stdio',
                        ],
                      },
                    },
                  })}
                  label="stdio 客户端配置"
                  note="把 <项目根目录> 换成仓库在本机的绝对路径"
                />
              </div>
            </div>

            <h4 className="guide-subhead">最小 curl</h4>
            <CopyBlock
              code={`curl -s -X POST ${window.location.origin}/api/domains/current/capabilities/query \\\n  -H 'Content-Type: application/json' \\\n  -d '${JSON.stringify(firstSafe ? { kind: firstSafe.capability, params: firstSafe.params } : { kind: '<能力名>', params: {} })}'`}
              label="最小 curl"
              note="可直接粘到终端运行；只读端点，不改图、不落盘"
            />
            {/* #145：示例没覆盖到字面量时也能直接查——属性值不只有对象属性 */}
            <h4 className="guide-subhead">直接查任意个体的属性（含字面量）</h4>
            <CopyBlock
              code={`curl -s -X POST ${window.location.origin}/api/property \\\n  -H 'Content-Type: application/json' \\\n  -d '{"subject":"<个体短名>","property":"<属性短名>"}'`}
              label="属性查询 curl"
              note="对象属性与字面量属性都支持；主体 / 属性不存在时返回空列表，不是报错"
            />
            <div className="guide-inline-links">
              <a href="/api-docs" target="_blank" rel="noreferrer">打开完整接口文档 ↗</a>
              <span>参数与错误码以 OpenAPI 为准</span>
            </div>
            <h4 className="guide-subhead">用接口新建实体：字段怎么填</h4>
            {entitySchema && !entityWritable ? (
              <div className="guide-empty-inline">
                <div>{entitySchema.reason?.message ?? '当前领域不可写。'}</div>
                {entitySchema.reason?.why && <p className="guide-muted">{entitySchema.reason.why}</p>}
                <p className="guide-muted">
                  {entitySchema.available?.write_paths?.length
                    ? `可用的写入口：${entitySchema.available.write_paths.join('、')}`
                    : '当前没有写入口'}
                </p>
              </div>
            ) : entitySchema && entityFields.length > 0 ? (
              <>
                <p className="guide-section-hint">
                  <TermText
                    text="以下是当前领域声明的实体字段，用于构造 POST /api/domains/current/entities 的请求体。页面不提供新建入口，写入走接口。"
                    scope="integrations"
                    site="entity-schema-hint"
                  />
                </p>
                <div className="guide-writable-note">当前领域可写</div>
                <div className="guide-table-wrap">
                <table className="guide-table">
                  <thead><tr><th scope="col">字段</th><th scope="col">类型</th><th scope="col">必填</th><th scope="col">写入属性</th></tr></thead>
                  <tbody>
                    {entityFields.map((field) => (
                      <tr key={field.name}>
                        <td><code>{field.name}</code>{field.name === entitySchema.id_field ? '（主键）' : ''}</td>
                        <td>{field.kind === 'node' ? '个体引用' : field.type}{field.many ? '[]' : ''}</td>
                        <td>{field.required ? '是' : '否'}</td>
                        <td><code>{field.property}</code></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                </div>
                {entitySchema.example_payload && (
                  <CopyBlock
                    code={`curl -s -X POST ${window.location.origin}${entityCreatePath} \\\n  -H 'Content-Type: application/json' \\\n  -d '${JSON.stringify({ payload: entitySchema.example_payload })}'`}
                    label="示例 curl"
                    note="这条会改图；默认不落盘，需要落盘在请求体加 persist: true"
                  />
                )}
              </>
            ) : (
              <div className="guide-empty-inline">该包未提供实体 schema</div>
            )}
          </section>  )}


          {visibleIds.has('runtime') && (
          <section id="guide-runtime" className="guide-section">
            <div className="guide-section-head"><span>06</span><h2>现在跑的是哪一份</h2></div>
            <div className="guide-runtime-grid">
              <div className="guide-kv"><span>领域</span><b>{profile.display_name || guide.display_name || guide.domain}</b></div>
              <div className="guide-kv"><span>已加载本体</span><b title={runtime.ontology}>{runtime.ontology_display ?? runtime.ontology}</b></div>
              <div className="guide-kv"><span>模式</span><b>{imported ? '导入的本体（只读）' : generic ? '通用（自定义本体）' : '领域'}</b></div>
              <div className="guide-kv"><span>加载时刻</span><b>{formatLocalTime(guide.loaded_at)}</b></div>
              <div className="guide-kv"><span>说明文件</span><b>guide_version {guide.guide_version} · 契约通过</b></div>
              <div className="guide-kv"><span>三元组</span><b><TripleAccountingLine counts={runtime.counts} /></b></div>
              <div className="guide-kv"><span>图谱分组</span><b>{runtime.graph_groups.length} 组</b></div>
            </div>
            {runtime.graph_groups.length > 0 && (
              <div className="guide-tags">
                {runtime.graph_groups.map((group) => (
                  <span key={group.name} className="guide-tag">
                    {group.label} · {group.members.length}
                  </span>
                ))}
              </div>
            )}
            {/* #536：作者声明与系统实测分开——来源不同不能同组渲染 */}
            <div className="guide-runtime-constraints">
              <h3 className="guide-subhead">口径说明</h3>
              <div className="guide-runtime-group">
                <div className="guide-runtime-group-title">
                  包作者口径
                  <span>由当前领域包声明，框架原样呈现，不代表已核验。</span>
                </div>
                {profile.constraints.length > 0 ? (
                  <ul className="guide-list muted">
                    {profile.constraints.map((item) => (
                      <li key={item}><TermText text={item} scope="runtime" site={`constraint-${item}`} /></li>
                    ))}
                  </ul>
                ) : (
                  <div className="guide-empty-inline">本包没有额外声明口径。</div>
                )}
              </div>
              <div className="guide-runtime-group">
                <div className="guide-runtime-group-title">
                  系统实测
                  <span>由框架按当前运行态计算，随领域切换同步更新。</span>
                </div>
                <ul className="guide-list guide-runtime-measured">
                  {runtime.gates && (
                    <li>
                      <div className="guide-runtime-label">
                        <TermText text="构件齐备闸门" scope="runtime" site="gates" />
                      </div>
                      <div className="guide-runtime-chips">
                        {runtime.gates.verified.map((gate) => (
                          <span
                            key={gate.id}
                            className={`guide-gate-chip${gate.enabled ? '' : ' off'}`}
                            title={gate.enabled ? '写入预检会执行这道闸门' : '已在 pipeline/gates.json 关闭'}
                          >
                            {gate.id} {gate.name} · {gate.enabled ? '已启用' : '已关闭'}
                          </span>
                        ))}
                        {runtime.gates.skipped.map((gate) => (
                          <span
                            key={gate.id}
                            className="guide-gate-chip skipped"
                            title={gate.reason}
                          >
                            {gate.id} {gate.name} · 跳过（未验）
                          </span>
                        ))}
                        {runtime.gates.closed.map((gate) => (
                          <span
                            key={gate.id}
                            className="guide-gate-chip off"
                            title={gate.reason ?? '已在 pipeline/gates.json 关闭'}
                          >
                            {gate.id} {gate.name} · 已关闭
                          </span>
                        ))}
                      </div>
                    </li>
                  )}
                  {runtime.policy && (
                    <li>
                      <div className="guide-runtime-label">
                        <TermText text="语义白名单" scope="runtime" site="policy" />
                      </div>
                      {runtime.policy.available ? (
                        <div className="guide-runtime-value">
                          <div>类 {runtime.policy.classes.length} 个：<code>{runtime.policy.classes.join('、') || '无'}</code></div>
                          <div>谓词 {runtime.policy.predicates.length} 个：<code>{runtime.policy.predicates.join('、') || '无'}</code></div>
                          <div className="guide-muted">
                            <TermText
                              text={`仅 ${runtime.policy.channels.join('、')}生效；${runtime.policy.not_applied.length > 1
                                ? `${runtime.policy.not_applied.slice(0, -1).join('、')}与${runtime.policy.not_applied[runtime.policy.not_applied.length - 1]}`
                                : runtime.policy.not_applied[0] ?? '无'}不受约束。`}
                              scope="runtime"
                              site="policy-scope"
                            />
                          </div>
                        </div>
                      ) : runtime.policy.error ? (
                        <div className="guide-runtime-value guide-blocked">{runtime.policy.error}</div>
                      ) : (
                        <div className="guide-runtime-value">本包未配置（MCP 工具不做类 / 谓词过滤）。</div>
                      )}
                    </li>
                  )}
                  <li>
                    <div className="guide-runtime-label">规则与边界</div>
                    <div className="guide-runtime-value">
                      {ruleFiles.length} 个规则文件，本次派生 {runtime.rules?.total_derived ?? 0} 条。
                      {refs.length > 0 && (
                        <div className="guide-runtime-chips">
                          <span className="guide-muted">R 编号：</span>
                          {refs.map((ref) => (ref.file ? (
                            <button
                              key={ref.id}
                              type="button"
                              className="btn link guide-rule-ref"
                              title="跳到第 04 问的规则清单并展开"
                              onClick={() => revealRule(ref.file as GuideRulesFile)}
                            >
                              {ref.id}
                            </button>
                          ) : (
                            <span
                              key={ref.id}
                              className="guide-rule-ref guide-rule-ref-code"
                              title="规则清单里没有这个编号：它在领域代码里执行，不产出派生"
                            >
                              {ref.id} 代码校验
                            </span>
                          )))}
                        </div>
                      )}
                    </div>
                  </li>
                  <li className="guide-runtime-value guide-muted">
                    <TermText
                      text="切换领域 / 重载领域不落盘；进程重启会回到配置里的默认领域。第 06 问的内容随当前句柄实时计算，不来自缓存。"
                      scope="runtime"
                      site="note"
                    />
                  </li>
                </ul>
              </div>
            </div>
          </section>  )}


          <div className="guide-back-top">
            <button className="btn secondary" onClick={() => scrollToSection('overview')}>回到第 01 问</button>
          </div>
        </div>
      </div>
    </div>
    </GlossaryProvider>
  );
}
