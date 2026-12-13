"""过程内核：事件形状、三态转移、轮次结论派生与时间线断档检测。

这个模块只回答「过程记录长什么样、状态怎么变」——**零领域词汇、零 IO**：

  - 不 import 宿主（无文件 / 环境 / 数据库 / HTTP）；
  - 不出现某个领域的实体名、题号或存储路径；
  - 事件与领域实体的关联收敛为一个可选、不透明的 `subject_ref`。

调用方（框架或领域包）负责持久化、身份注入与业务枚举；内核只做纯函数：

    normalize_event(raw)                 旧信封 → 统一信封
    validate_event(kind, content, ...)   按形状与调用方词表校验
    transition_status(current, feedback) 决策三态转移（撤回优先）
    replay(events)                       事件流 → 决策 / 动作 / 迭代 / 熔断投影
    project_ledger(events)               未关项台账三视图（open / closed / 曾登记）
    already_registered(events, item_ref) 该 item_ref 是否曾登记（含已关闭）
    derive_round_outcome(open_items)     未关项 → closed / carried（推荐值）
    detect_timeline_gaps(events)         seq 连续 / 缺号 / 乱序
    mint_timeline_id() / next_envelope() 时间线标识与序号

兼容口径：旧信封用 `event` 作事件名、把 `event_id` / `round_id` 放进
`content`；`normalize_event` 同时接受两种写法，读路径不必改历史行。
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any, Iterable, Mapping, Sequence

__all__ = [
    "ACTION_STATUSES",
    "CRITERION_RESULTS",
    "CRITERION_UNKNOWN_DETAILS",
    "DEFAULT_ENUMS",
    "DECISION_BASES",
    "DECISION_CONCLUSIONS",
    "DECISION_STATUSES",
    "DERIVED_ROUND_OUTCOMES",
    "ENVELOPE_KEYS",
    "EVENT_SHAPES",
    "FEEDBACK_SOURCES",
    "LEGACY_KIND_KEY",
    "OPEN_ITEM_KINDS",
    "ROUND_OUTCOMES",
    "ProcessValidationError",
    "Vocabulary",
    "already_registered",
    "decision_status",
    "derive_round_outcome",
    "detect_timeline_gaps",
    "event_kind",
    "mint_timeline_id",
    "next_envelope",
    "normalize_event",
    "project_ledger",
    "replay",
    "transition_status",
    "validate_event",
]

# ---------------- 通用词表（七组） ----------------
#
# 这七组是过程模型自身的受控值：任何领域都共用同一套「采纳 / 驳回 / 暂缓」
# 之类语义。领域自己的枚举（决策类型、机器动作名）不在这里，由调用方通过
# `Vocabulary` 供给——内核只管「值必须在封闭清单里」，不管清单里有什么。

DECISION_CONCLUSIONS = ("adopt", "reject", "defer")
DECISION_BASES = ("self", "expert")
FEEDBACK_SOURCES = ("direct", "agent_relay")
ACTION_STATUSES = ("done", "failed", "cancelled")
ROUND_OUTCOMES = ("closed", "abandoned", "carried")
# #601：判据事件是**写入侧**枚举，七个值都继续接受；`evidence` / `undecided` 是
# 统一结论类型学新增的两种顶层结论，`deferred` / `unverified` / `not_applicable`
# 保留为 `unknown` 的子原因（读侧写进 `result_detail`）。旧值不删，存量事件不改写。
CRITERION_RESULTS = (
    "pass", "fail", "deferred", "unverified", "not_applicable",
    "evidence", "undecided",
)
# `unknown` 的三类子原因：做了但证不了 / 不适用 / 本轮不采集（#601）。
CRITERION_UNKNOWN_DETAILS = ("deferred", "unverified", "not_applicable")
OPEN_ITEM_KINDS = ("verification", "issue", "improvement")

DEFAULT_ENUMS: dict[str, tuple[str, ...]] = {
    "conclusion": DECISION_CONCLUSIONS,
    "basis": DECISION_BASES,
    "source": FEEDBACK_SOURCES,
    "action_status": ACTION_STATUSES,
    "round_outcome": ROUND_OUTCOMES,
    "criterion_result": CRITERION_RESULTS,
    "open_item_kind": OPEN_ITEM_KINDS,
}

# 决策状态：三态 + 撤回。撤回不是「第四种待决状态」，而是终态覆盖。
DECISION_STATUSES = ("pending", "followup", "resolved", "withdrawn")

# `derive_round_outcome` 只可能给出这两个值；`abandoned` 必须由人显式填写
# 在 `round_closed` 事件里，派生函数永不替人放弃一轮。
DERIVED_ROUND_OUTCOMES = ("closed", "carried")

# ---------------- 信封 ----------------
#
# 新信封（全部通用）：event_id / ts / kind / timeline_id / seq / round_id /
# subject_ref / actor_type / actor / content。旧信封用 `event` 作事件名，且
# 把 event_id、round_id 放在 content 里；normalize_event 负责双读。
LEGACY_KIND_KEY = "event"
ENVELOPE_KEYS = (
    "event_id",
    "ts",
    "kind",
    "timeline_id",
    "seq",
    "round_id",
    "subject_ref",
    "actor_type",
    "actor",
    "content",
)

# 每个字段：(类型, 是否必填, 允许值)；允许值为 None 表示由调用方词表补验。
# 与训练事件校验器相同的三元组形状，方便宿主直接复用校验语义。
FieldSpec = tuple[type, bool, tuple[str, ...] | None]

EVENT_SHAPES: dict[str, dict[str, FieldSpec]] = {
    # 决策家族：提问 → 反馈 → 撤回。
    "decision_asked": {
        "decision_id": (str, True, None),
        "kind": (str, True, None),
        "question": (str, True, None),
        "options": (list, False, None),
        "recommended": (str, False, None),
        "reason": (str, True, None),
        "background": (str, True, None),
        "context": (str, False, None),
    },
    "feedback_received": {
        "decision_id": (str, True, None),
        "feedback_text": (str, False, None),
        "option": (str, False, None),
        "follow_up_with": (str, False, None),
        "source": (str, True, FEEDBACK_SOURCES),
        "conclusion": (str, False, DECISION_CONCLUSIONS),
        "basis": (str, False, DECISION_BASES),
        "authorized": (bool, False, None),
        "superseded_by": (str, False, None),
    },
    "decision_withdrawn": {
        "decision_id": (str, True, None),
        "method": (str, True, None),
    },
    # 轮次边界。
    "round_opened": {
        "round_id": (str, True, None),
        "snapshot_ref": (str, False, None),
        "baseline": (str, False, None),
        "note": (str, False, None),
    },
    "round_closed": {
        "round_id": (str, True, None),
        "outcome": (str, True, ROUND_OUTCOMES),
        "next_round": (str, False, None),
        "note": (str, False, None),
    },
    # 跨轮未关项。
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
    # 验收判据 / 证据 / 闸门。
    "criterion_result": {
        "round_id": (str, True, None),
        "criterion": (str, True, None),
        "result": (str, True, CRITERION_RESULTS),
        # #601：`unknown` 的子原因（deferred / unverified / not_applicable），可选。
        "result_detail": (str, False, CRITERION_UNKNOWN_DETAILS),
        "evidence_ref": (str, False, None),
        "note": (str, False, None),
    },
    "evidence_recorded": {
        "evidence_ref": (str, True, None),
        "kind": (str, True, None),
        "summary": (str, False, None),
    },
    "gate_result": {
        "gate": (str, True, None),
        "status": (str, True, None),
        "evidence_ref": (str, False, None),
    },
    # 机器动作。
    "action_requested": {
        "action_id": (str, True, None),
        "action": (str, True, None),
        "decision_id": (str, False, None),
        "subject_ref": (str, False, None),
        "conclusion": (str, False, DECISION_CONCLUSIONS),
        "note": (str, False, None),
    },
    "action_completed": {
        "action_id": (str, True, None),
        "status": (str, True, ACTION_STATUSES),
        "note": (str, False, None),
    },
    # 迭代（翻译 → 应用 → 接受）。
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
    # 熔断与「本轮零建议」声明。
    "circuit_breaker": {
        "reason": (str, True, None),
        "decision_id": (str, False, None),
    },
    "advice_skipped": {
        "round_id": (str, True, None),
        "reason": (str, True, None),
        "evidence_ref": (str, False, None),
    },
}

# 轮次是横切维度：所有形状都允许可选 round_id（已在形状里写明的不重复）。
for _shape in EVENT_SHAPES.values():
    _shape.setdefault("round_id", (str, False, None))
del _shape

# 旧事件名 → 规范形状名。只保留读兼容，不写回历史。
KIND_ALIASES = {"decision_resolved_by_self": "decision_withdrawn"}


class ProcessValidationError(ValueError):
    """事件形状或枚举不合法。"""


@dataclass(frozen=True)
class Vocabulary:
    """调用方供给的领域枚举。

    内核不知道「这个领域有哪些决策类型 / 机器动作」，只负责拒绝清单外的值。
    空清单表示「不校验这一项」——内核无法替调用方发明封闭词表。
    """

    decision_kinds: Sequence[str] = ()
    action_names: Sequence[str] = ()

    def enum(self, name: str) -> tuple[str, ...]:
        if name == "decision_kind":
            return tuple(self.decision_kinds)
        if name == "action_name":
            return tuple(self.action_names)
        return DEFAULT_ENUMS.get(name, ())


DEFAULT_VOCABULARY = Vocabulary()


# ---------------- 信封与校验 ----------------


def event_kind(item: Mapping[str, Any]) -> str:
    """读事件名；新信封用 `kind`，旧信封用 `event`。"""
    return str(item.get("kind") or item.get(LEGACY_KIND_KEY) or "")


def normalize_event(raw: Mapping[str, Any]) -> dict:
    """旧 / 新信封统一成新信封；不改 content（历史字段原样保留）。

    `event_id` / `round_id` 若只在 content 里出现，同时提升到信封；content
    不动，读路径仍能拿到原值。未知事件名原样返回，由调用方决定忽略或报错。
    """
    if not isinstance(raw, Mapping):
        raise ProcessValidationError("事件必须是对象")
    content = raw.get("content")
    content = dict(content) if isinstance(content, Mapping) else {}
    kind = event_kind(raw)
    envelope = {
        "event_id": str(raw.get("event_id") or content.get("event_id") or ""),
        "ts": str(raw.get("ts") or ""),
        "kind": kind,
        "timeline_id": str(raw.get("timeline_id") or ""),
        "seq": raw.get("seq"),
        "round_id": str(raw.get("round_id") or content.get("round_id") or ""),
        "subject_ref": str(raw.get("subject_ref") or content.get("subject_ref") or ""),
        "actor_type": str(raw.get("actor_type") or ""),
        "actor": str(raw.get("actor") or ""),
        "content": content,
    }
    return envelope


def validate_event(
    kind: str | Mapping[str, Any],
    content: Mapping[str, Any] | None = None,
    *,
    vocabulary: Vocabulary | None = None,
) -> dict:
    """按形状与词表校验一条事件；返回补好默认值的 content。

    两种调用方式：
        validate_event("feedback_received", {...})
        validate_event({"kind": "feedback_received", "content": {...}})

    未知事件名、缺必填、类型不符、枚举越界、未声明字段都会抛
    `ProcessValidationError`；调用方转成自己的 400 / 审计错误即可。
    """
    vocabulary = vocabulary or DEFAULT_VOCABULARY
    if isinstance(kind, Mapping):
        raw = normalize_event(kind)
        name = raw["kind"]
        body = dict(raw["content"])
    else:
        name = str(kind or "")
        body = dict(content or {})
    canonical = KIND_ALIASES.get(name, name)
    shape = EVENT_SHAPES.get(canonical)
    if shape is None:
        raise ProcessValidationError(f"未知事件类型：{name!r}")
    allowed = set(shape) | {"event_id"}
    extra = set(body) - allowed
    if extra:
        raise ProcessValidationError(
            f"{canonical} 含未声明字段：{', '.join(sorted(extra))}"
        )
    for field, (expected, required, values) in shape.items():
        if field not in body:
            if required:
                raise ProcessValidationError(f"{canonical} 缺少必填字段 {field}")
            continue
        value = body[field]
        if expected is int:
            if not isinstance(value, int) or isinstance(value, bool):
                raise ProcessValidationError(f"{canonical}.{field} 必须是整数")
        elif expected is bool:
            if not isinstance(value, bool):
                raise ProcessValidationError(f"{canonical}.{field} 必须是布尔值")
        elif not isinstance(value, expected):
            raise ProcessValidationError(
                f"{canonical}.{field} 必须是 {expected.__name__}"
            )
        if values is not None and value not in values:
            raise ProcessValidationError(
                f"{canonical}.{field} 非法：{value!r}；"
                f"合法值：{' / '.join(values)}"
            )
        if expected is str and required and field != "option" and not value.strip():
            raise ProcessValidationError(f"{canonical}.{field} 不能为空")
    # 领域供给的动态枚举：只在调用方给了清单时校验。
    if canonical == "decision_asked" and body.get("kind"):
        kinds = vocabulary.enum("decision_kind")
        if kinds and body["kind"] not in kinds:
            raise ProcessValidationError(
                f"decision_asked.kind 非法：{body['kind']!r}；"
                f"合法值：{' / '.join(kinds)}"
            )
    if canonical == "action_requested" and body.get("action"):
        names = vocabulary.enum("action_name")
        if names and body["action"] not in names:
            raise ProcessValidationError(
                f"action_requested.action 非法：{body['action']!r}；"
                f"合法值：{' / '.join(names)}"
            )
    return body


# ---------------- 三态转移 ----------------


def transition_status(
    current: str = "pending",
    *,
    conclusion: str = "",
    authorized: bool | None = None,
    option: str = "",
    withdrawn: bool = False,
) -> str:
    """决策状态转移的唯一事实源（读路径与写路径都调它）。

    规则（不可配置，调用方不能换一套）：
      - 撤回覆盖一切 → withdrawn；
      - 暂缓 / 未授权 → followup（还没形成可执行结论）；
      - 采纳 / 驳回 → resolved；
      - 选了选项 → resolved（语义问题已回答）；
      - 只写文字、没有结论 → 仍是待决（pending）。

    `current` 只为调用方表达「从哪个状态来」；规则本身不依赖它——历史
    实现里「只写文字」会把 followup 拉回 pending，这里保持同一行为。
    """
    del current  # 规则是纯映射；保留参数是为了让转移调用点显式写出当前态
    if withdrawn:
        return "withdrawn"
    conclusion = str(conclusion or "")
    if conclusion == "defer" or authorized is False:
        return "followup"
    if conclusion in {"adopt", "reject"}:
        return "resolved"
    if str(option or "").strip():
        return "resolved"
    return "pending"


def decision_status(
    feedback: Mapping[str, Any],
    *,
    withdrawn: bool = False,
) -> str:
    """从一条反馈内容（或决策当前态）派生状态；`withdrawn` 优先。"""
    return transition_status(
        conclusion=str(feedback.get("conclusion") or ""),
        authorized=feedback.get("authorized"),
        option=str(feedback.get("option") or ""),
        withdrawn=withdrawn,
    )


# ---------------- 投影 ----------------


def replay(events: Iterable[Mapping[str, Any]]) -> dict:
    """把过程事件投影成决策 / 动作 / 迭代 / 熔断现场。

    只处理本模块认识的过程事件；其它事件（题集、回归、体验埋点等）跳过，
    因此可以直接喂整条历史事件流。返回结构与训练读时投影保持同形：

        decisions / feedback_count / structured_feedback_count /
        actions / iterations / circuit_breaker / breaker_answered
    """
    decisions: dict[str, dict] = {}
    feedback_count = 0
    structured_feedback_count = 0
    iterations: dict[str, dict] = {}
    actions: dict[str, dict] = {}
    breaker: dict | None = None
    breaker_answered = False

    for raw in events:
        if not isinstance(raw, Mapping):
            continue
        item = normalize_event(raw)
        name = KIND_ALIASES.get(item["kind"], item["kind"])
        content = item["content"]
        if not isinstance(content, dict):
            continue
        ts = item["ts"]
        if name == "decision_asked":
            decision_id = str(content.get("decision_id") or "")
            if not decision_id:
                continue
            decisions[decision_id] = {
                **content,
                "asked_at": ts,
                "feedback": [],
                "withdrawn": False,
                "status": "pending",
                "since": ts,
            }
        elif name == "feedback_received":
            feedback_count += 1
            if (
                content.get("conclusion")
                and content.get("basis")
                and content.get("authorized") is not None
            ):
                structured_feedback_count += 1
            decision_id = str(content.get("decision_id") or "")
            decision = decisions.get(decision_id)
            if decision is None:
                continue
            decision["feedback"].append({**content, "ts": ts})
            decision["latest_feedback"] = {**content, "ts": ts}
            decision["since"] = ts
            decision["status"] = decision_status(content)
        elif name == "decision_withdrawn":
            decision = decisions.get(str(content.get("decision_id") or ""))
            if decision is not None:
                decision["withdrawn"] = True
                decision["withdrawn_at"] = ts
                decision["since"] = ts
        elif name == "circuit_breaker":
            breaker = {**content, "ts": ts}
            breaker_answered = False
        elif name == "iteration_started":
            iteration = iterations.setdefault(
                str(content.get("iteration_id") or ""),
                {"iteration_id": content.get("iteration_id"), "started_at": ts},
            )
            iteration.update(content)
            iteration["status"] = "started"
        elif name == "iteration_applied":
            iteration = iterations.setdefault(
                str(content.get("iteration_id") or ""),
                {"iteration_id": content.get("iteration_id")},
            )
            iteration.update(content)
            iteration["status"] = "applied"
        elif name == "iteration_accepted":
            iteration = iterations.setdefault(
                str(content.get("iteration_id") or ""),
                {"iteration_id": content.get("iteration_id")},
            )
            iteration["status"] = "accepted"
        elif name == "action_requested":
            action_id = str(content.get("action_id") or "")
            if action_id:
                actions[action_id] = {
                    **content,
                    "status": "pending",
                    "requested_at": ts,
                }
        elif name == "action_completed":
            action_id = str(content.get("action_id") or "")
            if action_id and action_id in actions:
                actions[action_id].update({
                    "status": str(content.get("status") or "done"),
                    "completed_at": ts,
                    "completion_note": content.get("note") or "",
                })
        if name == "decision_asked" and breaker is not None:
            # 熔断后出现了提问事件（清空）
            breaker_answered = True

    # 状态收敛：撤回优先；否则按最新 feedback；没有 feedback 就是待决。
    for decision in decisions.values():
        if decision["withdrawn"]:
            decision["status"] = transition_status(withdrawn=True)
        elif decision.get("feedback"):
            decision["status"] = decision_status(decision["feedback"][-1])
        else:
            decision["status"] = "pending"

    return {
        "decisions": decisions,
        "feedback_count": feedback_count,
        "structured_feedback_count": structured_feedback_count,
        "actions": actions,
        "iterations": iterations,
        "circuit_breaker": breaker,
        "breaker_answered": breaker_answered,
    }


# ---------------- 未关项台账 ----------------


def _ledger_round_id(item: Mapping[str, Any], content: Mapping[str, Any]) -> str:
    """轮次归属：旧 / 新信封都可能把 round_id 放在 content 或信封上。"""
    return str(content.get("round_id") or item.get("round_id") or "")


def project_ledger(events: Iterable[Mapping[str, Any]]) -> dict:
    """把 `open_item_recorded` / `open_item_closed` 投影成台账三视图。

    返回三个以 `item_ref` 为键、按首次出现顺序排列的字典：

      - `open`：登记后尚未关闭的当前未关项（关闭后重新登记会回到这里）；
      - `closed`：已关闭项，带最近一次关闭的 `evidence_ref` / `resolution`；
      - `ever_registered`：曾登记全量，按 `item_ref` 去重，**含已关闭项**。

    这是 `derive_round_outcome` 的标准上游，也是写侧查重的单一事实源。
    内核只算视图，不做写门卫：拒绝动作由调用方（宿主）决定。
    """
    open_items: dict[str, dict] = {}
    closed_items: dict[str, dict] = {}
    ever_registered: dict[str, dict] = {}

    for raw in events:
        if not isinstance(raw, Mapping):
            continue
        item = normalize_event(raw)
        name = item["kind"]
        content = item["content"]
        if not isinstance(content, dict):
            continue
        item_ref = str(content.get("item_ref") or "").strip()
        if not item_ref:
            continue
        ts = item["ts"]
        round_id = _ledger_round_id(item, content)
        if name == "open_item_recorded":
            record = {
                **content,
                "item_ref": item_ref,
                "round_id": round_id,
                "recorded_at": ts,
            }
            # 后一次登记覆盖当前视图；曾登记全量保留第一次（同一 item_ref 只有一条）。
            open_items[item_ref] = record
            ever_registered.setdefault(item_ref, dict(record))
        elif name == "open_item_closed":
            record = {
                **ever_registered.get(item_ref, {}),
                **content,
                "item_ref": item_ref,
                "round_id": round_id,
                "closed_at": ts,
            }
            closed_items[item_ref] = record
            open_items.pop(item_ref, None)

    return {
        "open": open_items,
        "closed": closed_items,
        "ever_registered": ever_registered,
    }


def already_registered(events: Iterable[Mapping[str, Any]], item_ref: str) -> bool:
    """该 `item_ref` 是否曾登记过；口径是 `ever_registered`（含已关闭项）。

    只回答事实，不持有历史、不做写门卫、不抛业务错误。写路径要拒绝重复
    登记时，由调用方根据返回值自行抛错。
    """
    ref = str(item_ref or "").strip()
    if not ref:
        return False
    return ref in project_ledger(events)["ever_registered"]


# ---------------- 轮次结论与断档 ----------------


def _item_is_closed(item: Any) -> bool:
    """未关项是否已关闭；结构化记录与布尔值都接受。"""
    if isinstance(item, bool):
        return item
    if isinstance(item, Mapping):
        if item.get("closed") is True:
            return True
        if str(item.get("closed_at") or "").strip():
            return True
        return str(item.get("status") or "") in {"closed", "resolved", "done"}
    closed = getattr(item, "closed", None)
    if closed is True:
        return True
    if isinstance(closed, bool):
        return closed
    if str(getattr(item, "closed_at", "") or "").strip():
        return True
    return str(getattr(item, "status", "") or "") in {"closed", "resolved", "done"}


def derive_round_outcome(open_items: Iterable[Any]) -> str:
    """由未关项派生轮次结论：全部关闭 → closed，否则 carried。

    这是**推荐值**，不是事实：收轮事件仍由调用方填写 outcome，人可以偏离
    （例如显式放弃一轮）。`abandoned` 永不由本函数输出。
    """
    for item in open_items:
        if not _item_is_closed(item):
            return "carried"
    return "closed"


def detect_timeline_gaps(events: Iterable[Mapping[str, Any]]) -> dict:
    """检查 `seq` 连续性；返回缺号区间与乱序位置。

    只统计带整数 `seq` 的事件（旧行没有 seq，不能据此判定缺号）。
    `missing` 按事件出现顺序计算相邻两条之间缺失的序号；`out_of_order`
    记录后一条 seq 不大于前一条的位置。空流 / 单条流视为连续。
    """
    seen: list[tuple[int, int]] = []
    for index, item in enumerate(events):
        if not isinstance(item, Mapping):
            continue
        seq = item.get("seq")
        if isinstance(seq, int) and not isinstance(seq, bool):
            seen.append((index, seq))
    missing: list[dict] = []
    out_of_order: list[dict] = []
    for position in range(1, len(seen)):
        prev_index, prev_seq = seen[position - 1]
        index, seq = seen[position]
        if seq < prev_seq:
            out_of_order.append({
                "index": index,
                "seq": seq,
                "previous_index": prev_index,
                "previous_seq": prev_seq,
                "kind": "out_of_order",
            })
        elif seq > prev_seq + 1:
            missing.append({
                "after": prev_seq,
                "before": seq,
                "missing": list(range(prev_seq + 1, seq)),
            })
    return {
        "ok": not missing and not out_of_order,
        "count": len(seen),
        "missing": missing,
        "out_of_order": out_of_order,
    }


# ---------------- 时间线标识 ----------------


def mint_timeline_id() -> str:
    """铸造一个时间线标识（UUID hex）。纯函数，不读环境。"""
    return uuid.uuid4().hex


def next_envelope(previous_events: Iterable[Mapping[str, Any]]) -> dict:
    """按已有事件推导下一条信封的 timeline_id / seq。

    同一时间线内 seq 递增；空流（或旧流无 timeline_id）新铸一个标识并从 1
    开始。只读入参，不写任何存储。
    """
    timeline_id = ""
    max_seq = 0
    for item in previous_events:
        if not isinstance(item, Mapping):
            continue
        current = str(item.get("timeline_id") or "")
        seq = item.get("seq")
        if not timeline_id and current:
            timeline_id = current
        if (
            timeline_id
            and current == timeline_id
            and isinstance(seq, int)
            and not isinstance(seq, bool)
            and seq > max_seq
        ):
            max_seq = seq
    if not timeline_id:
        timeline_id = mint_timeline_id()
    return {"timeline_id": timeline_id, "seq": max_seq + 1}
