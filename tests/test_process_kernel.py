"""SDK 过程内核（#496）：零领域词 / 三态转移 / 轮次结论 / 断档 / 存量重放。"""

from __future__ import annotations

import ast
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from ontology_plugin_sdk import process
from cq.training_state import project_training_state
from _helpers import py_subprocess_env

REPO = Path(__file__).resolve().parent.parent
FIXTURES = Path(__file__).resolve().parent / "fixtures"
SDK_SRC = REPO / "packages" / "ontology-plugin-sdk" / "src"


def test_kernel_has_no_domain_vocabulary_or_io():
    """判据 1：模块内没有领域词，也不做任何文件 / 环境 IO。"""
    source = Path(process.__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)
    imports: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imports.add((node.module or "").split(".")[0])
    assert imports <= {"__future__", "uuid", "dataclasses", "typing"}, imports
    for word in ("workspaces", "agent_task", "os.environ", "pathlib"):
        assert word not in source
    assert not re.search(r"\bcq\b", source)  # 防止误把领域包名写进内核
    assert not any(
        token in source
        for token in ("open(", "Path(", "requests.", "urllib.")
    )


def test_kernel_imports_with_heterogeneous_domain_name(tmp_path):
    """判据 1：换个异构领域名做 import 冒烟，不需要宿主。"""
    code = (
        "import sys\n"
        "from ontology_plugin_sdk import process\n"
        "assert process.transition_status(conclusion='defer') == 'followup'\n"
        "assert not [m for m in sys.modules if m == 'reasoner' or m.startswith('reasoner.')]\n"
    )
    env = py_subprocess_env(PYTHONPATH=SDK_SRC)
    result = subprocess.run(
        [sys.executable, "-c", code], cwd=str(tmp_path), env=env,
        capture_output=True, text=True, encoding="utf-8",
    )
    assert result.returncode == 0, result.stderr


def test_three_state_transition_matches_existing_rules():
    """判据 3：defer / 未授权 → followup，adopt / reject / 选项 → resolved，撤回优先。"""
    assert process.transition_status(conclusion="defer") == "followup"
    assert process.transition_status(authorized=False) == "followup"
    assert process.transition_status(conclusion="adopt") == "resolved"
    assert process.transition_status(conclusion="reject") == "resolved"
    assert process.transition_status(option="改问法") == "resolved"
    assert process.transition_status() == "pending"
    assert process.transition_status(
        conclusion="adopt", withdrawn=True,
    ) == "withdrawn"
    # #488 复验：暂缓 → 再接受 → resolved（后一条反馈覆盖前一条）。
    assert process.decision_status({"conclusion": "defer"}) == "followup"
    assert process.decision_status({"option": "保留", "authorized": True}) == "resolved"
    # #479/#487：一次未授权 → followup。
    assert process.decision_status({"authorized": False}) == "followup"


def test_derive_round_outcome_only_closed_or_carried():
    """判据 4：派生只给 closed / carried；abandoned 必须由人显式填写。"""
    assert process.derive_round_outcome([]) == "closed"
    assert process.derive_round_outcome([
        {"item_ref": "a", "closed": True},
        {"item_ref": "b", "status": "resolved"},
    ]) == "closed"
    assert process.derive_round_outcome([
        {"item_ref": "a", "closed": True},
        {"item_ref": "b", "status": "verification"},
    ]) == "carried"
    assert process.derive_round_outcome([True, True]) == "closed"
    assert process.derive_round_outcome([True, False]) == "carried"
    assert process.derive_round_outcome([
        {"item_ref": "x", "status": "abandoned"},
    ]) == "carried"
    assert process.derive_round_outcome([]) in process.DERIVED_ROUND_OUTCOMES


def _item_recorded(item_ref: str, round_id: str, title: str = "未关项") -> dict:
    return {
        "ts": "2026-12-06T00:00:00+00:00",
        "event": "open_item_recorded",
        "content": {
            "title": title,
            "kind": "verification",
            "item_ref": item_ref,
            "round_id": round_id,
        },
    }


def _item_closed(item_ref: str, round_id: str, evidence: str = "证据 §1") -> dict:
    return {
        "ts": "2026-12-07T00:00:00+00:00",
        "event": "open_item_closed",
        "content": {
            "item_ref": item_ref,
            "evidence_ref": evidence,
            "resolution": "已处理",
            "round_id": round_id,
        },
    }


def test_project_ledger_three_views_and_cross_round_pairing():
    """验收 2：跨轮登记 / 关闭后，open 空、closed 带证据、ever_registered 仍在。"""
    events = [_item_recorded("#476", "R30"), _item_closed("#476", "R31")]
    ledger = process.project_ledger(events)

    assert ledger["open"] == {}
    closed = ledger["closed"]["#476"]
    assert closed["evidence_ref"] == "证据 §1"
    assert closed["resolution"] == "已处理"
    assert closed["round_id"] == "R31"
    assert list(ledger["ever_registered"]) == ["#476"]
    assert ledger["ever_registered"]["#476"]["round_id"] == "R30"

    pending = process.project_ledger([_item_recorded("#477", "R32")])
    assert list(pending["open"]) == ["#477"]
    assert pending["closed"] == {}
    assert pending["ever_registered"]["#477"]["round_id"] == "R32"


def test_project_ledger_re_registration_reopens_but_keeps_one_registration():
    """验收 2：关闭后重新登记 → 回到 open，ever_registered 仍只有一条。"""
    events = [
        _item_recorded("#476", "R30"),
        _item_closed("#476", "R31"),
        _item_recorded("#476", "R32", title="再次登记"),
    ]
    ledger = process.project_ledger(events)

    assert list(ledger["open"]) == ["#476"]
    assert ledger["open"]["#476"]["title"] == "再次登记"
    assert list(ledger["ever_registered"]) == ["#476"]
    assert ledger["ever_registered"]["#476"]["round_id"] == "R30"
    # 历史关闭记录不丢，仍可作为「曾关闭」证据查询。
    assert ledger["closed"]["#476"]["evidence_ref"] == "证据 §1"


def test_already_registered_counts_closed_items():
    """验收 3：已关闭的同一 item_ref 仍算曾登记（R09 反例）。"""
    events = [_item_recorded("#476", "R30"), _item_closed("#476", "R31")]
    assert process.already_registered(events, "#476") is True
    assert process.already_registered(events, "#999") is False
    assert process.already_registered(events, "") is False


def test_derive_round_outcome_consumes_ledger_open_view():
    """验收 6：派生入参走台账 open 视图，结果与旧入参逐字段一致。"""
    carried_events = [
        _item_recorded("#1", "R30"), _item_closed("#1", "R31"),
        _item_recorded("#2", "R32"),
    ]
    ledger = process.project_ledger(carried_events)
    legacy_open = [
        {"item_ref": "#1", "closed": True},
        {"item_ref": "#2", "status": "verification"},
    ]
    assert (
        process.derive_round_outcome(ledger["open"].values())
        == process.derive_round_outcome(legacy_open)
        == "carried"
    )

    closed_events = [_item_recorded("#1", "R30"), _item_closed("#1", "R31")]
    ledger = process.project_ledger(closed_events)
    assert (
        process.derive_round_outcome(ledger["open"].values())
        == process.derive_round_outcome([{"item_ref": "#1", "closed": True}])
        == "closed"
    )
    assert process.derive_round_outcome(
        process.project_ledger(carried_events)["open"].values()
    ) in process.DERIVED_ROUND_OUTCOMES


def test_detect_timeline_gaps_continuous_missing_and_out_of_order():
    """判据 5：seq 连续 / 缺号 / 乱序三种输入。"""
    continuous = process.detect_timeline_gaps([
        {"seq": 1}, {"seq": 2}, {"seq": 3},
    ])
    assert continuous["ok"] is True
    assert continuous["missing"] == []
    assert continuous["out_of_order"] == []

    missing = process.detect_timeline_gaps([
        {"seq": 1}, {"seq": 2}, {"seq": 5},
    ])
    assert missing["ok"] is False
    assert missing["missing"] == [{"after": 2, "before": 5, "missing": [3, 4]}]

    out_of_order = process.detect_timeline_gaps([
        {"seq": 1}, {"seq": 4}, {"seq": 3},
    ])
    assert out_of_order["ok"] is False
    assert out_of_order["out_of_order"][0]["seq"] == 3
    assert out_of_order["out_of_order"][0]["previous_seq"] == 4


def test_validation_rejects_unknown_kind_and_configured_action():
    """判据 6：未知事件 / 未知动作名报校验错误；领域供给词表后放行。"""
    with pytest.raises(process.ProcessValidationError, match="未知事件类型"):
        process.validate_event("no_such_event", {})

    vocab = process.Vocabulary(
        decision_kinds=("term", "scope"),
        action_names=("revise_case",),
    )
    content = process.validate_event(
        "action_requested",
        {"action_id": "a1", "action": "revise_case"},
        vocabulary=vocab,
    )
    assert content["action"] == "revise_case"
    with pytest.raises(process.ProcessValidationError, match="action"):
        process.validate_event(
            "action_requested",
            {"action_id": "a1", "action": "delete_everything"},
            vocabulary=vocab,
        )
    with pytest.raises(process.ProcessValidationError, match="kind"):
        process.validate_event(
            "decision_asked",
            {
                "decision_id": "d1", "kind": "unknown", "question": "?",
                "reason": "r", "background": "b",
            },
            vocabulary=vocab,
        )
    # 缺必填 / 未声明字段同样拒绝。
    with pytest.raises(process.ProcessValidationError, match="缺少必填字段"):
        process.validate_event("feedback_received", {"decision_id": "d1"})
    with pytest.raises(process.ProcessValidationError, match="未声明字段"):
        process.validate_event(
            "feedback_received",
            {"decision_id": "d1", "source": "direct", "bogus": 1},
        )


def test_envelope_alias_and_next_seq():
    """旧 / 新信封双读；seq 从同一条时间线递增。"""
    legacy = process.normalize_event({
        "ts": "2026-11-20T01:00:00+00:00",
        "event": "decision_asked",
        "actor_type": "system",
        "actor": "engine",
        "content": {"decision_id": "d1", "event_id": "e1", "round_id": "R1"},
    })
    assert legacy["kind"] == "decision_asked"
    assert legacy["event_id"] == "e1"
    assert legacy["round_id"] == "R1"
    first = process.next_envelope([])
    assert first["seq"] == 1 and first["timeline_id"]
    second = process.next_envelope([{**first}, {"timeline_id": first["timeline_id"], "seq": 2}])
    assert second["timeline_id"] == first["timeline_id"]
    assert second["seq"] == 3
    # 旧事件没有 envelope：新铸时间线，从 1 开始。
    legacy_next = process.next_envelope([{"event": "decision_asked", "seq": 9}])
    assert legacy_next["seq"] == 1
    assert legacy_next["timeline_id"] != first["timeline_id"]


def test_legacy_replay_matches_frozen_projection():
    """判据 7：R05–R11 形状的真实事件流重放，投影与改造前逐字节一致。"""
    events = json.loads((FIXTURES / "training_legacy_events.json").read_text(encoding="utf-8"))
    golden = json.loads(
        (FIXTURES / "training_legacy_projection.json").read_text(encoding="utf-8")
    )
    got = project_training_state(events, now="2026-12-06T00:00:00+00:00")
    assert got == golden
    replayed = process.replay(events)
    assert replayed["decisions"] == golden["decisions"]
    assert replayed["actions"] == golden["actions"]
    assert list(replayed["iterations"].values()) == golden["iterations"]
    assert replayed["feedback_count"] == golden["counts"]["feedback"]
    assert replayed["structured_feedback_count"] == golden["counts"]["structured_feedback"]
