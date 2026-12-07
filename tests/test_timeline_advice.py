"""建议事件并入按轮时间线（#513）：第五源 `advice`，读时合并、不双写。"""

from __future__ import annotations

import pytest

from advice import store
from cq import training_service
from cq.training_log import read_events
from ontology_plugin_sdk import process

WS = "agent_task"


@pytest.fixture()
def ws(monkeypatch, tmp_path):
    monkeypatch.setenv("ONTOLOGY_WORKSPACES_ROOT", str(tmp_path))
    return WS


def _create(title: str, *, round_id: str) -> dict:
    return store.create(
        WS,
        {
            "title": title,
            "category": "axiom",
            "diff": {"classes": [{"id": "X"}]},
            "source": [{"kind": "text", "ref": "测试"}],
            "why": "测试",
            "expected": "可机检",
            "risk": "低",
        },
        round_id=round_id,
    )["proposal"]


def _items(**kwargs) -> list[dict]:
    return training_service.timeline(WS, limit=1000, **kwargs)["items"]


def test_advice_events_are_in_timeline_as_fifth_source(ws):
    """验收 1 / 3：advice 条目出现且与其它源同构。"""
    _create("补公理", round_id="IR-20261207-01")
    items = [item for item in _items() if item["source"] == "advice"]
    assert items
    item = items[0]
    assert item["category"] == "advice"
    assert item["kind"] == "submit"
    assert item["ref"].startswith("P")
    assert item["summary"].startswith("提交建议：")
    assert item["actor_type"] == "agent"
    assert item["actor"]
    assert item["round_id"] == "IR-20261207-01"
    assert item["content"]["proposal_id"] == item["ref"]


def test_advice_events_filter_by_round(ws):
    """验收 2：按轮查只回本轮建议事件，未归属过滤不含带轮条目。"""
    _create("第一轮", round_id="IR-20261207-01")
    _create("第二轮", round_id="IR-20261207-02")
    _create("未归属", round_id="")

    first = _items(round_id="IR-20261207-01")
    assert [item["summary"] for item in first] == ["提交建议：第一轮"]

    unassigned = _items(round_id="__unassigned__")
    assert not any(item["round_id"] for item in unassigned)


def test_summary_never_falls_back_to_empty_placeholder(ws):
    """验收 4：每个建议动作都有中文摘要，不出现「记录：」空占位。"""
    proposal = _create("补公理", round_id="IR-20261207-01")
    store.create(
        WS,
        {
            "title": "第二条",
            "category": "terminology",
            "diff": {"classes": [{"id": "Y"}]},
            "source": [{"kind": "text", "ref": "测试"}],
        },
        round_id="IR-20261207-01",
    )
    data = store.read(WS)
    target = next(item for item in data["proposals"] if item["id"] == proposal["id"])
    target["events"].append({
        "action": "defer", "at": "2026-12-07T10:00:00+00:00",
        "actor_type": "human", "actor": "web", "note": "下次再看",
        "round_id": "IR-20261207-01",
    })
    store.write(WS, data)

    for item in _items(round_id="IR-20261207-01"):
        assert item["summary"]
        assert item["summary"] != "记录：" and not item["summary"].startswith("记录：")
    assert any("暂缓" in item["summary"] for item in _items(round_id="IR-20261207-01"))


def test_filters_keep_existing_semantics(ws):
    """验收 5：case_id 排除建议；kinds 只留指定动作；since 正确截断。"""
    _create("补公理", round_id="IR-20261207-01")
    # 题集题号过滤：建议不挂题，整类排除且不报错
    assert all(item["source"] != "advice" for item in _items(case_id="Q1"))
    # kinds 过滤：只留提交动作
    submits = _items(kinds=["submit"])
    assert submits and all(item["kind"] == "submit" for item in submits)
    # since 截断：未来时间没有条目
    assert _items(since="2999-01-01T00:00:00+00:00") == []


def test_advice_events_do_not_enter_training_log(ws):
    """边界：读时合并、不双写；断档检测只看训练事件。"""
    _create("补公理", round_id="IR-20261207-01")
    events = read_events(WS)
    assert not any(event.get("event") in {"submit", "defer"} for event in events)
    assert process.detect_timeline_gaps(events)["missing"] == []
    # 建议事件只出现在时间线视图里
    assert all(item["source"] == "advice" for item in _items())


# ---------------------------------------------------------------- #522 字段守护


def test_advice_item_shape_matches_training_item(ws):
    """#522 验收 11：advice 条目与训练条目字段集逐个一致，拦得住后续漂移。

    比的是「逐条对逐条」的 key 集合，不是两源的并集——并集会掩盖「某一条少
    字段」。训练条目加键而建议条目没加时，这里直接变红。
    """
    training_service.training_write(WS, "round_opened", {"round_id": "IR-20261207-01"})
    _create("补公理", round_id="IR-20261207-01")

    items = _items()
    training = [item for item in items if item["source"] == "training"]
    advice = [item for item in items if item["source"] == "advice"]
    assert training and advice

    for adv in advice:
        for item in training:
            assert set(adv) == set(item), (
                f"字段漂移：advice {sorted(adv)} vs training {sorted(item)}"
            )


def test_advice_shape_guard_rejects_any_missing_key(ws):
    """守护用例本身有效：从 advice 条目删掉任一键，字段集比对必须失败。"""
    training_service.training_write(WS, "round_opened", {"round_id": "IR-20261207-01"})
    _create("补公理", round_id="IR-20261207-01")

    items = _items()
    training = next(item for item in items if item["source"] == "training")
    advice = next(item for item in items if item["source"] == "advice")
    assert set(advice) == set(training)

    for key in sorted(training):
        drifted = {k: v for k, v in advice.items() if k != key}
        assert set(drifted) != set(training), f"删掉 {key} 后仍被判同构"

