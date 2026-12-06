"""SDK 过程内核（#496）：零领域词 / 三态转移 / 轮次结论 / 断档 / 存量重放。"""

from __future__ import annotations

import ast
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from ontology_plugin_sdk import process
from cq.training_state import project_training_state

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
    env = dict(os.environ)
    env["PYTHONPATH"] = str(SDK_SRC)
    result = subprocess.run(
        [sys.executable, "-c", code], cwd=str(tmp_path), env=env,
        capture_output=True, text=True,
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
