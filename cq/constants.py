"""CQ 题型 / 状态受控词表（#169）。

题型对齐 CQ4OE 四类；`unknown` 仅作「缺失 / 非标准值」兜底。
状态是本项目的受控工作流词表；`unset` 仅作缺失兜底。

注意跨模块歧义：CQ 题型里的 `derived` = 「推导类问题」；证明 / 导出模块里的
`source="derived"` / `mode="derived"` 表示「由推理产生而非断言」。同名不同义，
阅读跨模块代码时不要混用。
"""

from __future__ import annotations

from ontology_plugin_sdk import process as _process

EXPECTED_TYPES = ("retrieval", "derived", "counting", "negative")
EXPECTED_TYPE_UNKNOWN = "unknown"
# 写入契约允许显式选 unknown（「未分型」是 UI 合法选项）；`set` 等历史值不再接受。
EXPECTED_TYPE_VALUES = EXPECTED_TYPES + (EXPECTED_TYPE_UNKNOWN,)
STATUS_VALUES = ("draft", "active", "archived")
STATUS_UNSET = "unset"
STATUS_CONTRACT_VALUES = STATUS_VALUES + (STATUS_UNSET,)

# 回归断言（单一 SPARQL 形态，#179）允许的判分类型。
# `contains` 只剩 SPARQL 一种语义（结果首列包含全部期望值），不再与旧的
# set_exact/contains/exact_struct 三档工具判分并存（#181）。
REGRESSION_EXPECT_TYPES = (
    "boolean",
    "exists",
    "count",
    "values",
    "set_exact",
    "contains",
)

# 历史遗留值：`set` 曾经是前端默认值；仅在读展示时归为 unknown，不再接受写入。
EXPECTED_TYPE_ALIASES = {"set": EXPECTED_TYPE_UNKNOWN}

EXPECTED_TYPE_LABELS = {
    "retrieval": "检索类",
    "derived": "推导类",
    "counting": "计数类",
    "negative": "反例类",
    "unknown": "未分型",
}
STATUS_LABELS = {
    "draft": "草稿",
    "active": "启用",
    "archived": "归档",
    "unset": "未分型",
}

# ---------------- 训练过程事件流（#194-#200） ----------------

# 动作受控词表（#195）：P0 只有 ask / feedback；withdraw 在 P1（本批已交付）。
DECISION_ACTIONS = ("ask", "feedback", "withdraw")
# 五类决策固定词表，调用方不得自定义；原 intent 已改名 expectation。
DECISION_KINDS = ("semantic", "expectation", "priority", "term", "scope")
# 审核门控（#279 / #285）：case 级 review.state 的合法枚举。
# 缺省（字段不出现）= 免审；required=true 时 state 必须显式给出。
REVIEW_STATES = ("none", "pending", "approved", "rejected")
REVIEW_FIELDS = ("required", "state", "by", "at", "comment")

# 反馈结论（#212）：采纳推荐 / 驳回或改选 / 暂缓；缺省时沿用旧口径（有内容即裁决）。
# #496 起七组通用枚举以 SDK 过程内核为准，这里只保留训练线的公开名字。
DECISION_CONCLUSIONS = _process.DECISION_CONCLUSIONS
# 依据来源：自己判断 / 已问他人确认（人名放 follow_up_with）。
FEEDBACK_BASES = _process.DECISION_BASES
FEEDBACK_SOURCES = _process.FEEDBACK_SOURCES
# 决策回写的机器行动（#238）：状态与允许的动作名。
ACTION_STATUSES = _process.ACTION_STATUSES
ACTION_NAMES = (
    "update_expectation", "update_ontology", "revise_case", "delete_case",
    "rerun_regression", "lock_graduation", "generate_cases",
)

# 轮次收口状态（#442）：closed 正常收口 / abandoned 放弃 / carried 顺延。
ROUND_OUTCOMES = _process.ROUND_OUTCOMES
# #468：timeline 的保留过滤值；不能反过来被当成真实轮次号，否则数据会静默消失。
ROUND_UNASSIGNED = "__unassigned__"
ROUND_RESERVED_IDS = frozenset({ROUND_UNASSIGNED})

# 验收判据结论（#443 / #601）：写入侧七值封闭。deferred = 本轮不采集，
# unverified = 做了但证不了，not_applicable = 不适用；三者读侧归一到统一态
# `unknown`，子原因记入 `result_detail`。新增 evidence（只出示）/ undecided（待人裁定）。
CRITERION_RESULTS = _process.CRITERION_RESULTS
CRITERION_UNKNOWN_DETAILS = _process.CRITERION_UNKNOWN_DETAILS

# 未关项类别（#485）：验证 / 已提 issue / 流程改进。
OPEN_ITEM_KINDS = _process.OPEN_ITEM_KINDS

# 处置动作（#332）：人对一道题的业务动作，封闭枚举，经专用端点写入。
# 与 DECISION_KINDS（智能体问什么）正交，不复用、不让调用方自由填。
DISPOSITION_ACTIONS = ("approve_activate", "revise", "reject", "defer")

# 状态翻转族：只能经 cq_decision / 专用处置端点写入，通用写工具拒绝。
TRAINING_STATE_EVENTS = (
    "decision_asked",
    "feedback_received",
    "decision_resolved_by_self",
    "intent_pending_marked",
    "case_disposed",
)
# 观测 / 证据族：可经 cq_training_write 写入；大体积证据落 evidence/。
TRAINING_OBSERVATION_EVENTS = (
    "case_authored",
    "case_released",
    # #463：整集入库的套件级留痕；与逐题 case_authored 并存，不改后者的语义。
    "case_suite_authored",
    "regression_run",
    "gate_result",
    "evidence_recorded",
    "iteration_started",
    "iteration_applied",
    "iteration_accepted",
    "attribution_conclusion",
    "circuit_breaker",
    "action_requested",
    "action_completed",
    "workbench_viewed",
    "round_opened",
    "round_closed",
    "criterion_result",
    # #481：建模官零建议轮的自写声明；与建议提交互斥，用于区分「没有」和「漏了」。
    "advice_skipped",
    # #485：跨轮未关项登记 / 关闭；同 item_ref 的两条事件构成跨轮关系。
    "open_item_recorded",
    "open_item_closed",
    # #622：资料生命周期事件；actor 随写入通道透传。
    "material_added",
    "material_converted",
    "material_removed",
    "material_adopted",
    # #623 / #624：语义抽取与原料评分事件；actor 随写入通道透传。
    "extraction_saved",
    "scored",
    "rescored",
    "disposition_changed",
)
TRAINING_EVENTS = TRAINING_STATE_EVENTS + TRAINING_OBSERVATION_EVENTS

# 轮次无关事件（#458）：体验 / 埋点类事件，不是某一轮的业务动作。
# `timeline` 的「未归属」只统计漏轮的业务事件；这类事件单列，判据 2 不看。
ROUND_AGNOSTIC_EVENTS = frozenset({"workbench_viewed"})

# 每类事件的 content 字段规格：字段名 → (类型, 是否必填, 允许的枚举/约束)。
# 额外字段一律拒绝（extra=forbid 语义）；event_id 由服务端注入，全局允许。
TRAINING_EVENT_SCHEMAS: dict[str, dict[str, tuple[type, bool, tuple | None]]] = {
    "decision_asked": {
        "decision_id": (str, True, None),
        "kind": (str, True, DECISION_KINDS),
        "question": (str, True, None),
        "options": (list, False, None),
        "recommended": (str, False, None),
        "reason": (str, True, None),
        "background": (str, True, None),
        "context": (str, False, None),
        "case_id": (str, False, None),
    },
    "feedback_received": {
        "decision_id": (str, True, None),
        "feedback_text": (str, False, None),
        "option": (str, False, None),
        "follow_up_with": (str, False, None),
        "source": (str, True, FEEDBACK_SOURCES),
        "conclusion": (str, False, DECISION_CONCLUSIONS),
        "basis": (str, False, FEEDBACK_BASES),
        "authorized": (bool, False, None),
        "superseded_by": (str, False, None),
    },
    "decision_resolved_by_self": {
        "decision_id": (str, True, None),
        "method": (str, True, None),
    },
    "intent_pending_marked": {
        "case_id": (str, True, None),
        "decision_id": (str, True, None),
    },
    "case_disposed": {
        "case_id": (str, True, None),
        "action": (str, True, DISPOSITION_ACTIONS),
        "note": (str, False, None),
        "review_state": (str, False, REVIEW_STATES),
        "status": (str, False, STATUS_CONTRACT_VALUES),
    },
    "case_authored": {"case_id": (str, True, None)},
    "case_released": {"case_id": (str, True, None)},
    # #463：套件级留痕不要求 case_id；summary 可选，round_id 由全局 setdefault 补。
    "case_suite_authored": {
        "suite": (str, True, None),
        "summary": (str, False, None),
    },
    "regression_run": {
        "run_ref": (str, True, None),
        "total": (int, True, None),
        "pass": (int, True, None),
        "fail": (int, True, None),
        "cannot_tell": (int, True, None),
        "not_tested": (int, True, None),
    },
    "gate_result": {
        "gate": (str, True, None),
        "status": (str, True, None),
        "evidence_ref": (str, False, None),
    },
    "evidence_recorded": {
        "evidence_ref": (str, True, None),
        "kind": (str, True, None),
        "summary": (str, False, None),
    },
    "iteration_started": {
        "iteration_id": (str, True, None),
        "translation_ref": (str, True, None),
        "gate_ref": (str, False, None),
    },
    "iteration_applied": {
        "iteration_id": (str, True, None),
        "translation_ref": (str, False, None),
    },
    "iteration_accepted": {"iteration_id": (str, True, None)},
    "attribution_conclusion": {
        "conclusion": (str, True, None),
        "run_ref": (str, False, None),
    },
    "circuit_breaker": {
        "reason": (str, True, None),
        "decision_id": (str, False, None),
    },
    "action_requested": {
        "action_id": (str, True, None),
        "action": (str, True, ACTION_NAMES),
        "decision_id": (str, False, None),
        "case_id": (str, False, None),
        "conclusion": (str, False, DECISION_CONCLUSIONS),
        "note": (str, False, None),
    },
    "action_completed": {
        "action_id": (str, True, None),
        "status": (str, True, ACTION_STATUSES),
        "note": (str, False, None),
    },
    "workbench_viewed": {
        "pending": (bool, True, None),
    },
    # #442：轮次边界。round_opened / round_closed 自带必填 round_id；
    # 其余事件由下方统一补可选 round_id，供 timeline 按轮过滤。
    "round_opened": {
        "round_id": (str, True, None),
        "snapshot_ref": (str, False, None),
        "baseline": (str, False, None),
        "note": (str, False, None),
        # #563：训练版本锚——开轮时的领域包内容身份。
        "base_content_id": (str, False, None),
        "result_content_id": (str, False, None),
    },
    "round_closed": {
        "round_id": (str, True, None),
        "outcome": (str, True, ROUND_OUTCOMES),
        "next_round": (str, False, None),
        "note": (str, False, None),
        # #563：开轮 / 收轮两个锚；源码在训练期间变动时两者不同。
        "base_content_id": (str, False, None),
        "result_content_id": (str, False, None),
    },
    # #443：每条验收判据一条事件；criterion 是跨轮稳定的 slug，不是当轮序号。
    # #601：result_detail 记录 unknown 的子原因（deferred / unverified / not_applicable）。
    "criterion_result": {
        "round_id": (str, True, None),
        "criterion": (str, True, None),
        "result": (str, True, CRITERION_RESULTS),
        "result_detail": (str, False, CRITERION_UNKNOWN_DETAILS),
        "evidence_ref": (str, False, None),
        "note": (str, False, None),
    },
    # #481：显式必填 round_id / reason；不走末尾 setdefault 的可选轮次横切。
    "advice_skipped": {
        "round_id": (str, True, None),
        "reason": (str, True, None),
        "evidence_ref": (str, False, None),
    },
    # #485：登记 / 关闭跨轮未关项；round_id 由全局横切注入（可选，但流程约定要带）。
    "open_item_recorded": {
        "title": (str, True, None),
        "kind": (str, True, OPEN_ITEM_KINDS),
        "item_ref": (str, True, None),
        "detail": (str, False, None),
    },
    "open_item_closed": {
        "item_ref": (str, True, None),
        "evidence_ref": (str, True, None),
        "resolution": (str, False, None),
    },
    # #622：资料事件。只记台账标识与格式化元信息，不塞正文。
    "material_added": {
        "file_id": (str, True, None),
        "format": (str, True, None),
        "track": (str, True, None),
        "filename": (str, False, None),
        "sha256": (str, False, None),
    },
    "material_converted": {
        "file_id": (str, True, None),
        "format": (str, False, None),
        "status": (str, False, None),
        "stage": (str, False, None),
    },
    "material_removed": {
        "file_id": (str, True, None),
        "format": (str, False, None),
    },
    "material_adopted": {
        "file_id": (str, True, None),
        "proposal_id": (str, False, None),
    },
    # #623：一次抽取保存（含重抽覆盖的旧 raw 批次）。
    "extraction_saved": {
        "source_doc": (str, True, None),
        "count": (int, True, None),
        "extract_ids": (list, False, None),
        "superseded": (list, False, None),
        "material_ids": (list, False, None),
    },
    # #624：落账尾部评分完成。
    "scored": {
        "count": (int, True, None),
        "extract_ids": (list, False, None),
        "material_ids": (list, False, None),
        "missing_companion": (int, False, None),
    },
    # #624：重算确定性分 / 合成分 / 标签（含触发原因）。
    "rescored": {
        "reason": (str, True, None),
        "count": (int, True, None),
        "extract_ids": (list, False, None),
        "label_changes": (int, False, None),
    },
    # #624：人工处置与机器标签相左的改判留痕。
    "disposition_changed": {
        "extract_id": (str, True, None),
        "machine_label": (str, True, None),
        "human_disposition": (str, True, None),
        "action": (str, False, None),
        "reason": (str, False, None),
        "file_id": (str, False, None),
        "previous_status": (str, False, None),
        "new_status": (str, False, None),
    },
}

# 轮次是横切维度：所有既有事件都可选携带 round_id，不设必填以免旧调用方升级即失败。
for _schema in TRAINING_EVENT_SCHEMAS.values():
    _schema.setdefault("round_id", (str, False, None))
del _schema
