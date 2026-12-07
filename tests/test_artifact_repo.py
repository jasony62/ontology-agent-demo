"""独立产物仓（#501）：切片导出、manifest、断档标记与 subject 独立重放。"""

from __future__ import annotations

import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

import pytest

from api import workspaces
from cq import artifact_repo, cq_store, training_log, training_service
from ontology_plugin_sdk import process


@pytest.fixture()
def ws(monkeypatch, tmp_path):
    monkeypatch.setenv("ONTOLOGY_WORKSPACES_ROOT", str(tmp_path / "workspaces"))
    cq_store.save_set("agent_task", {
        "suite": "artifact",
        "version": 1,
        "cases": [{"id": "Q1", "cq": "本体里有哪些类？", "expected_type": "retrieval"}],
    })
    return "agent_task"


@pytest.fixture()
def onto(tmp_path):
    path = tmp_path / "onto.owl"
    path.write_text("<rdf:RDF/>\n", encoding="utf-8")
    return path


def _ask_content(decision_id: str = "d-1", round_id: str = "R01") -> dict:
    return {
        "decision_id": decision_id,
        "kind": "semantic",
        "question": "哪条路径更贴近业务？",
        "reason": "推荐路径与现有本体一致",
        "background": "需要人工确认口径",
        "round_id": round_id,
    }


def _write_round(ws: str, round_id: str = "R01") -> None:
    training_log.append_event(
        ws, "round_opened", {"round_id": round_id},
        actor_type="human", actor="web",
    )
    training_log.append_event(
        ws, "decision_asked", _ask_content("d-1", round_id),
        actor_type="agent", actor="mcp",
    )
    training_log.append_event(
        ws, "feedback_received", {
            "decision_id": "d-1",
            "feedback_text": "采纳推荐",
            "option": "A",
            "source": "direct",
            "conclusion": "adopt",
            "basis": "self",
            "authorized": True,
            "round_id": round_id,
        },
        actor_type="human", actor="web",
    )
    training_log.append_event(
        ws, "action_requested", {
            "action_id": "a-1",
            "action": "update_ontology",
            "decision_id": "d-1",
            "round_id": round_id,
        },
        actor_type="system", actor="cq",
    )
    training_log.append_event(
        ws, "action_completed", {
            "action_id": "a-1",
            "status": "done",
            "note": "已更新",
            "round_id": round_id,
        },
        actor_type="agent", actor="mcp",
    )
    training_log.append_event(
        ws, "regression_run", {
            "run_ref": "run-2",
            "total": 2,
            "pass": 2,
            "fail": 0,
            "cannot_tell": 0,
            "not_tested": 0,
            "round_id": round_id,
        },
        actor_type="human", actor="web",
    )
    training_log.append_event(
        ws, "round_closed", {"round_id": round_id, "outcome": "closed"},
        actor_type="human", actor="web",
    )


def _save_runs(ws: str, round_id: str = "R01") -> None:
    for index, passed in ((1, 1), (2, 2)):
        cq_store.save_run(ws, {
            "run_id": f"run-{index}",
            "ran_at": f"2026-12-0{index}T00:00:00+00:00",
            "round_id": round_id,
            "total": 2,
            "pass": passed,
            "fail": 2 - passed,
            "cannot_tell": 0,
            "not_tested": 0,
        })


def _raw_event(
    ws: str,
    seq: int,
    event: str,
    content: dict,
    *,
    timeline_id: str = "timeline-gap",
) -> None:
    line = {
        "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "event": event,
        "ontology_id": ws,
        "actor_type": "agent",
        "actor": "mcp",
        "content": content,
        "timeline_id": timeline_id,
        "seq": seq,
    }
    path = training_log.log_path(ws)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(line, ensure_ascii=False) + "\n")


def test_slice_structure_manifest_hashes_and_latest_regression(ws, onto):
    _write_round(ws)
    _save_runs(ws)

    result = artifact_repo.export_round(ws, "R01", onto_path=onto)
    repo = artifact_repo.repo_dir(ws)
    slice_dir = repo / "rounds" / "R01"

    assert (slice_dir / "events.jsonl").is_file()
    assert (slice_dir / "ontology.owl").read_bytes() == onto.read_bytes()
    assert (slice_dir / "cq_set.json").is_file()
    assert sorted(path.name for path in (slice_dir / "regression").iterdir()) == ["run-2.json"]

    slice_data = json.loads((slice_dir / "slice.json").read_text(encoding="utf-8"))
    assert slice_data["event_count"] == 7
    assert slice_data["seq_start"] == 1 and slice_data["seq_end"] == 7
    assert slice_data["timeline_id"]
    assert slice_data["hashes"]["events"].startswith("sha256:")
    assert slice_data["regression"]["run_id"] == "run-2"

    manifest = result["manifest"]
    round_entry = manifest["rounds"]["R01"]
    assert round_entry["last_seq"] == 7
    assert round_entry["hashes"]["events"] == slice_data["hashes"]["events"]
    timeline = manifest["timelines"][slice_data["timeline_id"]]
    assert timeline["last_seq"] == 7
    assert timeline["repo_event_count"] == 7
    assert timeline["ok"] is True
    assert manifest["subjects"]["d-1"]
    assert manifest["subjects"]["decision_id:d-1"]
    assert manifest["artifacts"]["rounds/R01/ontology.owl"]["sha256"].startswith("sha256:")


def test_manual_export_is_stable_and_has_no_duplicate_events(ws, onto):
    _write_round(ws)
    first = artifact_repo.export_round(ws, "R01", onto_path=onto)
    slice_path = artifact_repo.repo_dir(ws) / "rounds" / "R01"
    events_before = (slice_path / "events.jsonl").read_bytes()
    hashes_before = first["manifest"]["rounds"]["R01"]["hashes"]

    second = artifact_repo.export_round(ws, "R01", onto_path=onto)
    events_after = (slice_path / "events.jsonl").read_bytes()

    assert events_after == events_before
    assert second["manifest"]["rounds"]["R01"]["hashes"] == hashes_before
    locators = second["manifest"]["subjects"]["d-1"]
    assert len(locators) == 3
    assert len({item["event_id"] for item in locators}) == 3
    assert len(events_after.decode("utf-8").splitlines()) == 7


def test_round_closed_triggers_async_export_without_blocking_write(ws):
    training_log.append_event(
        ws, "round_opened", {"round_id": "R02"}, actor_type="human", actor="web",
    )
    result = training_service.training_write(
        ws, "round_closed", {"round_id": "R02", "outcome": "closed"},
        actor_type="human", actor="web",
    )
    artifact_repo.wait_for_exports(timeout=10)

    assert result["event"]["event"] == "round_closed"
    assert (artifact_repo.repo_dir(ws) / "rounds" / "R02" / "slice.json").is_file()
    assert artifact_repo.read_manifest(ws)["rounds"]["R02"]["trigger"] == "round_closed"


def test_export_failure_does_not_affect_round_close(ws, monkeypatch):
    def _boom(*_args, **_kwargs):
        raise RuntimeError("disk full")

    monkeypatch.setattr(artifact_repo, "export_round", _boom)
    training_log.append_event(
        ws, "round_opened", {"round_id": "R03"}, actor_type="human", actor="web",
    )
    result = training_service.training_write(
        ws, "round_closed", {"round_id": "R03", "outcome": "closed"},
        actor_type="human", actor="web",
    )
    artifact_repo.wait_for_exports(timeout=10)

    assert result["event"]["event"] == "round_closed"
    assert training_log.read_events(ws)[-1]["content"]["round_id"] == "R03"
    assert not (artifact_repo.repo_dir(ws) / "rounds" / "R03").exists()


def test_missing_seq_is_marked_explicitly(ws, onto):
    _raw_event(ws, 1, "round_opened", {"round_id": "R01"})
    _raw_event(ws, 2, "decision_asked", _ask_content("d-1"))
    _raw_event(ws, 5, "round_closed", {"round_id": "R01", "outcome": "closed"})

    result = artifact_repo.export_round(ws, "R01", onto_path=onto)
    timeline = result["manifest"]["timelines"]["timeline-gap"]

    assert timeline["gaps"]["ok"] is False
    assert timeline["gaps"]["missing"][0]["missing"] == [3, 4]
    mark = next(item for item in timeline["marks"] if item["kind"] == "missing_seq")
    assert mark["missing"] == [3, 4]
    assert timeline["ok"] is False


def test_out_of_order_seq_is_marked_explicitly(ws, onto):
    _raw_event(ws, 1, "round_opened", {"round_id": "R01"})
    _raw_event(ws, 3, "decision_asked", _ask_content("d-1"))
    _raw_event(ws, 2, "round_closed", {"round_id": "R01", "outcome": "closed"})

    result = artifact_repo.export_round(ws, "R01", onto_path=onto)
    timeline = result["manifest"]["timelines"]["timeline-gap"]

    assert timeline["gaps"]["out_of_order"]
    assert any(item["kind"] == "out_of_order_seq" for item in timeline["marks"])


def test_runtime_cleared_keeps_watermark_and_marks(ws, onto):
    _raw_event(ws, 1, "round_opened", {"round_id": "R01"})
    _raw_event(ws, 2, "decision_asked", _ask_content("d-1"))
    _raw_event(ws, 5, "round_closed", {"round_id": "R01", "outcome": "closed"})
    before = artifact_repo.export_round(ws, "R01", onto_path=onto)["manifest"]
    last_seq = before["timelines"]["timeline-gap"]["last_seq"]

    shutil.rmtree(workspaces.workspace_dir(ws))
    after = artifact_repo.refresh_manifest(ws)

    timeline = after["timelines"]["timeline-gap"]
    assert timeline["last_seq"] == last_seq
    assert any(item["kind"] == "runtime_cleared" for item in timeline["marks"])
    assert any(item["kind"] == "missing_seq" for item in timeline["marks"])
    assert (artifact_repo.repo_dir(ws) / "rounds" / "R01" / "events.jsonl").is_file()


def test_repo_cleared_can_rebuild_from_runtime(ws, onto):
    _write_round(ws, "R01")
    _write_round(ws, "R02")
    artifact_repo.export_all(ws, onto_path=onto)
    assert set(artifact_repo.read_manifest(ws)["rounds"]) == {"R01", "R02"}

    shutil.rmtree(artifact_repo.repo_dir(ws))
    rebuilt = artifact_repo.export_all(ws, onto_path=onto)

    assert set(rebuilt["manifest"]["rounds"]) == {"R01", "R02"}
    assert (artifact_repo.repo_dir(ws) / "rounds" / "R01" / "events.jsonl").is_file()
    assert (artifact_repo.repo_dir(ws) / "rounds" / "R02" / "events.jsonl").is_file()


def test_subject_replay_is_independent_from_runtime(ws, onto):
    _write_round(ws)
    _save_runs(ws)
    artifact_repo.export_round(ws, "R01", onto_path=onto)

    verified = artifact_repo.verify_subject(ws, "d-1")
    assert verified["runtime_available"] is True
    assert verified["consistent"] is True
    assert verified["artifact"]["decisions"]["d-1"]["status"] == "resolved"
    assert verified["artifact"]["actions"]["a-1"]["status"] == "done"
    expected = verified["artifact"]

    # 清掉运行态后，仍能只从产物仓重放出同一份投影。
    shutil.rmtree(workspaces.workspace_dir(ws))
    replay = artifact_repo.replay_subject(ws, "d-1")

    assert replay["found"] is True
    assert replay["projection"] == expected
    regression = (artifact_repo.repo_dir(ws) / "rounds" / "R01" / "regression" / "run-2.json")
    assert json.loads(regression.read_text(encoding="utf-8"))["run_id"] == "run-2"


def test_works_without_git_and_ontology_snapshot_is_locked(ws, onto):
    _write_round(ws)
    result = artifact_repo.export_round(ws, "R01", onto_path=onto)
    repo = artifact_repo.repo_dir(ws)

    assert not (repo / ".git").exists()
    first_hash = result["manifest"]["rounds"]["R01"]["hashes"]["ontology"]

    # 本体随后变化，补导同一轮不覆盖已定稿的历史快照。
    onto.write_text("<rdf:RDF><!-- changed --></rdf:RDF>\n", encoding="utf-8")
    second = artifact_repo.export_round(ws, "R01", onto_path=onto)

    assert second["manifest"]["rounds"]["R01"]["hashes"]["ontology"] == first_hash
    assert (repo / "rounds" / "R01" / "ontology.owl").read_bytes().startswith(b"<rdf:RDF/>")


def test_copying_runtime_forks_timeline(ws):
    training_log.append_event(
        ws, "round_opened", {"round_id": "R01"}, actor_type="human", actor="web",
    )
    original = training_log.read_events(ws)[0]
    copy_id = "agent_task_copy"
    shutil.copytree(workspaces.workspace_dir(ws), workspaces.workspace_dir(copy_id))

    training_log.append_event(
        copy_id, "round_opened", {"round_id": "R01"},
        actor_type="human", actor="web",
    )
    copied = training_log.read_events(copy_id)

    assert len(copied) == 1
    assert copied[0]["timeline_id"] != original["timeline_id"]
    assert copied[0]["seq"] == 1
    # 旧行仍在同一份日志里，但不属于新身份，也不会被新时间线沿用。
    assert len(training_log.log_path(copy_id).read_text(encoding="utf-8").splitlines()) == 2

    training_log.append_event(
        ws, "round_opened", {"round_id": "R02"},
        actor_type="human", actor="web",
    )
    continued = training_log.read_events(ws)
    assert continued[-1]["timeline_id"] == original["timeline_id"]
    assert continued[-1]["seq"] == 2


def test_subject_refs_cover_decision_action_and_case():
    event = {
        "event": "action_requested",
        "content": {"decision_id": "d-1", "action_id": "a-1", "case_id": "Q1"},
    }
    refs = artifact_repo.event_subject_refs(event)
    assert "d-1" in refs and "decision_id:d-1" in refs
    assert "a-1" in refs and "action_id:a-1" in refs
    assert "Q1" in refs


def test_process_replay_shape_is_used(ws, onto):
    _write_round(ws)
    artifact_repo.export_round(ws, "R01", onto_path=onto)
    projection = artifact_repo.replay_subject(ws, "d-1")["projection"]
    assert set(projection) == {
        "decisions", "feedback_count", "structured_feedback_count",
        "actions", "iterations", "circuit_breaker", "breaker_answered",
    }
    assert projection["feedback_count"] == 1
    assert projection == process.replay(
        artifact_repo._select_related(
            artifact_repo._load_repo_events(ws), "d-1"
        )
    )


def test_manifest_path_keys_never_use_backslash(ws, onto):
    """#511 守卫：manifest 的全部路径键与 slice 字段必须是正斜杠口径。

    Windows 上 `str(relative_to)` 会产出反斜杠并持久化进 manifest，跨平台复制
    后按正斜杠取键直接 KeyError。这里把「全部键」作为断言，新增路径时复发即红。
    """
    _write_round(ws)
    artifact_repo.export_round(ws, "R01", onto_path=onto)

    manifest = artifact_repo.read_manifest(ws)
    assert manifest["artifacts"], "manifest 应记录产物哈希"
    assert all("\\" not in key for key in manifest["artifacts"])
    for round_id, entry in manifest["rounds"].items():
        assert "\\" not in str(entry.get("slice") or ""), round_id
        for key in entry.get("hashes") or {}:
            assert "\\" not in str(key)
