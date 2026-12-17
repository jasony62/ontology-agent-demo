"""领域包使用视角说明（#103）：guide.json 契约、加载期校验与唯一出口。

三条不可让步的性质在这里被钉住：
  1. 说明文件是**契约必填**：缺文件 / 缺槽位 / 格式号不认识都在构建新包阶段拒绝；
  2. 校验失败时旧运行态完全未被触碰（切换原子性）；
  3. `GET /api/domains/current/guide` 是前端唯一真源，`safe` 由框架按运行态判定，
     换包后声明、实测与对账一起换。
"""

from __future__ import annotations

import copy
import json
import shutil
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import api.main as M  # noqa: E402
from config import DomainConfig  # noqa: E402
from domains import DomainContractError, DomainManager  # noqa: E402
from ontology_plugin_sdk.protocol import (  # noqa: E402
    DomainGuideError,
    DomainGuideVersionError,
    validate_domain_guide,
)

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"

GOOD = {
    "guide_version": "1",
    "display_name": "探测领域",
    "summary": "一句话定位。",
    "scenarios": ["场景一"],
    "covers": ["覆盖一"],
    "not_covers": [],
    "capability_notes": {"capability_match": "谁能做"},
    "constraints": [],
    "examples": [{
        "id": "E-01",
        "question": "谁能做这个任务？",
        "capability": "capability_match",
        "params": {"task": "t1"},
        "answer_hint": "a1",
        "via": "R1",
    }],
    "integrations": ["REST"],
}


def _settings(root: Path) -> DomainConfig:
    return DomainConfig(
        root=root, default=None, watch_enabled=False,
        watch_interval=0.0, sources={}, servers={},
    )


def _copy_example(root: Path, name: str, *, with_guide: bool = True) -> Path:
    dst = root / name
    shutil.copytree(
        EXAMPLES / name, dst,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    if not with_guide:
        (dst / "guide.json").unlink()
    return dst


# ---------------------------------------------------------------- SDK 校验


def test_valid_guide_is_normalized():
    guide = validate_domain_guide(GOOD)
    assert guide["guide_version"] == "1"
    assert guide["display_name"] == "探测领域"
    assert guide["examples"][0]["params"] == {"task": "t1"}


def test_missing_slot_is_rejected():
    broken = copy.deepcopy(GOOD)
    del broken["summary"]
    with pytest.raises(DomainGuideError, match="summary"):
        validate_domain_guide(broken)


def test_empty_is_allowed_but_missing_is_not():
    """`examples: []` 是正式状态；整个键缺失才是违约。"""
    assert validate_domain_guide({**GOOD, "examples": []})["examples"] == []
    broken = copy.deepcopy(GOOD)
    del broken["examples"]
    with pytest.raises(DomainGuideError, match="examples"):
        validate_domain_guide(broken)


def test_covers_must_have_at_least_one_item():
    with pytest.raises(DomainGuideError, match="covers"):
        validate_domain_guide({**GOOD, "covers": []})


def test_unknown_slot_and_safe_are_rejected():
    with pytest.raises(DomainGuideError, match="未知槽位"):
        validate_domain_guide({**GOOD, "safe": True})

    broken = copy.deepcopy(GOOD)
    broken["examples"][0]["safe"] = True
    with pytest.raises(DomainGuideError, match="safe"):
        validate_domain_guide(broken)


def test_paradigm_map_is_optional_but_validated():
    """可选槽位：不写不报错；写了就必须是四列齐全的非空数组（#111）。

    #538：`ontology_refs` / `kind` 也是可选键——出现时严格校验，写错直接拒绝；
    老包不带这两个键照样加载。
    """
    valid = copy.deepcopy(GOOD)
    valid["paradigm_map"] = [{
        "element": "任务",
        "in_ontology": "Task + composed_of",
        "where": "编排的对象",
        "yours": "工单、需求",
    }]
    guide = validate_domain_guide(valid)
    assert guide["paradigm_map"][0]["element"] == "任务"

    # #538：两个可选键合法时透传
    with_optional = copy.deepcopy(GOOD)
    with_optional["paradigm_map"] = [
        {
            "element": "任务",
            "in_ontology": "Task + composed_of",
            "where": "编排的对象",
            "yours": "工单、需求",
            "ontology_refs": ["Task", "composed_of"],
            "kind": "ontology",
        },
        {
            "element": "规则",
            "in_ontology": "rules/*.ttl + adapter.py",
            "where": "推导逻辑",
            "yours": "分派制度",
            "kind": "implementation",
        },
    ]
    rows = validate_domain_guide(with_optional)["paradigm_map"]
    assert rows[0]["ontology_refs"] == ["Task", "composed_of"]
    assert rows[0]["kind"] == "ontology"
    assert rows[1]["kind"] == "implementation"
    assert "ontology_refs" not in rows[1]

    assert "paradigm_map" not in validate_domain_guide(copy.deepcopy(GOOD))

    missing = copy.deepcopy(GOOD)
    missing["paradigm_map"] = [{"element": "任务"}]
    with pytest.raises(DomainGuideError, match="缺少必填字段"):
        validate_domain_guide(missing)

    empty = copy.deepcopy(GOOD)
    empty["paradigm_map"] = []
    with pytest.raises(DomainGuideError, match="空数组"):
        validate_domain_guide(empty)

    not_list = copy.deepcopy(GOOD)
    not_list["paradigm_map"] = {}
    with pytest.raises(DomainGuideError, match="对象数组"):
        validate_domain_guide(not_list)

    # #538 三态坏 fixture：refs 非数组 / 元素非字符串 / kind 非法
    bad_refs = copy.deepcopy(GOOD)
    bad_refs["paradigm_map"] = [{
        "element": "任务", "in_ontology": "Task", "where": "编排", "yours": "工单",
        "ontology_refs": "Task",
    }]
    with pytest.raises(DomainGuideError, match="ontology_refs"):
        validate_domain_guide(bad_refs)

    bad_ref_item = copy.deepcopy(GOOD)
    bad_ref_item["paradigm_map"] = [{
        "element": "任务", "in_ontology": "Task", "where": "编排", "yours": "工单",
        "ontology_refs": ["Task", 3],
    }]
    with pytest.raises(DomainGuideError, match="ontology_refs"):
        validate_domain_guide(bad_ref_item)

    bad_kind = copy.deepcopy(GOOD)
    bad_kind["paradigm_map"] = [{
        "element": "任务", "in_ontology": "Task", "where": "编排", "yours": "工单",
        "kind": "vocabulary",
    }]
    with pytest.raises(DomainGuideError, match="kind"):
        validate_domain_guide(bad_kind)


def test_group_is_optional_but_validated():
    """示例题分组：可选；出现时必须是非空字符串（#114）。"""
    base = copy.deepcopy(GOOD["examples"][0])
    base["group"] = "看一次编排"
    guide = validate_domain_guide({**copy.deepcopy(GOOD), "examples": [base]})
    assert guide["examples"][0]["group"] == "看一次编排"

    ungrouped = copy.deepcopy(GOOD["examples"][0])
    assert "group" not in validate_domain_guide(
        {**copy.deepcopy(GOOD), "examples": [ungrouped]}
    )["examples"][0]

    empty = copy.deepcopy(base)
    empty["group"] = "  "
    with pytest.raises(DomainGuideError, match="group"):
        validate_domain_guide({**copy.deepcopy(GOOD), "examples": [empty]})


def test_simulate_is_optional_but_validated():
    """只读推演：可选；出现时 edits 非空，op / kind / 主体谓词都要可审计（#115）。"""
    base = copy.deepcopy(GOOD["examples"][0])
    base["simulate"] = {
        "edits": [{
            "op": "set", "subject": "t_deploy",
            "predicate": "has_risk_level", "value": 3, "kind": "literal",
        }],
    }
    guide = validate_domain_guide({**copy.deepcopy(GOOD), "examples": [base]})
    assert guide["examples"][0]["simulate"]["edits"][0] == {
        "op": "set", "subject": "t_deploy",
        "predicate": "has_risk_level", "value": 3, "kind": "literal",
    }

    unset = copy.deepcopy(GOOD["examples"][0])
    assert "simulate" not in validate_domain_guide(
        {**copy.deepcopy(GOOD), "examples": [unset]}
    )["examples"][0]

    empty = copy.deepcopy(base)
    empty["simulate"]["edits"] = []
    with pytest.raises(DomainGuideError, match="非空数组"):
        validate_domain_guide({**copy.deepcopy(GOOD), "examples": [empty]})

    bad_op = copy.deepcopy(base)
    bad_op["simulate"]["edits"][0]["op"] = "replace"
    with pytest.raises(DomainGuideError, match="\\.op"):
        validate_domain_guide({**copy.deepcopy(GOOD), "examples": [bad_op]})

    missing = copy.deepcopy(base)
    del missing["simulate"]["edits"][0]["subject"]
    with pytest.raises(DomainGuideError, match="缺少必填键"):
        validate_domain_guide({**copy.deepcopy(GOOD), "examples": [missing]})


def test_predict_is_optional_but_validated():
    """预测配对题：可选；出现时 answer 必须落在 options 内（#111）。"""
    base = copy.deepcopy(GOOD["examples"][0])
    base["predict"] = {
        "prompt": "改动后还需要双人复核吗？",
        "options": ["需要", "不需要"],
        "answer": "不需要",
        "explain": "R6 只在风险 ≥ 4 时触发。",
    }
    guide = validate_domain_guide({**copy.deepcopy(GOOD), "examples": [base]})
    assert guide["examples"][0]["predict"]["answer"] == "不需要"

    bad_answer = copy.deepcopy(base)
    bad_answer["predict"]["answer"] = "不确定"
    with pytest.raises(DomainGuideError, match="必须是 options"):
        validate_domain_guide({**copy.deepcopy(GOOD), "examples": [bad_answer]})

    missing_key = copy.deepcopy(base)
    del missing_key["predict"]["explain"]
    with pytest.raises(DomainGuideError, match="缺少必填键"):
        validate_domain_guide({**copy.deepcopy(GOOD), "examples": [missing_key]})

    one_option = copy.deepcopy(base)
    one_option["predict"]["options"] = ["不需要"]
    one_option["predict"]["answer"] = "不需要"
    with pytest.raises(DomainGuideError, match="至少需要 2 条"):
        validate_domain_guide({**copy.deepcopy(GOOD), "examples": [one_option]})


def test_unknown_guide_version_is_a_distinct_error():
    with pytest.raises(DomainGuideVersionError) as exc:
        validate_domain_guide({**GOOD, "guide_version": "2"})
    assert "'2'" in str(exc.value) and "'1'" in str(exc.value)


# ---------------------------------------------------------------- 加载期校验


def test_missing_guide_file_fails_at_load(tmp_path):
    root = tmp_path / "domains"
    root.mkdir()
    _copy_example(root, "_minimal", with_guide=False)

    with pytest.raises(DomainContractError) as exc:
        DomainManager(_settings(root)).activate("_minimal")
    msg = str(exc.value)
    assert "_minimal" in msg
    assert "guide.json" in msg
    assert "补齐" in msg


def test_unknown_guide_version_message_differs_from_plugin_api(tmp_path):
    root = tmp_path / "domains"
    root.mkdir()
    pkg = _copy_example(root, "_minimal")
    data = json.loads((pkg / "guide.json").read_text(encoding="utf-8"))
    data["guide_version"] = "99"
    (pkg / "guide.json").write_text(json.dumps(data), encoding="utf-8")

    with pytest.raises(DomainContractError) as exc:
        DomainManager(_settings(root)).activate("_minimal")
    msg = str(exc.value)
    assert "guide_version" in msg and "'99'" in msg and "'1'" in msg
    assert "PLUGIN_API" in msg                    # 明确指路：这不是签名问题
    assert "升级" in msg or "退回" in msg


def test_missing_slot_fails_at_load(tmp_path):
    root = tmp_path / "domains"
    root.mkdir()
    pkg = _copy_example(root, "_minimal")
    data = json.loads((pkg / "guide.json").read_text(encoding="utf-8"))
    del data["display_name"]
    (pkg / "guide.json").write_text(json.dumps(data), encoding="utf-8")

    with pytest.raises(DomainContractError, match="display_name"):
        DomainManager(_settings(root)).activate("_minimal")


def test_eager_startup_rejects_default_package_without_guide(tmp_path):
    """启动期默认包不合格：没有"原包"可留，直接起不来。"""
    root = tmp_path / "domains"
    root.mkdir()
    _copy_example(root, "_minimal", with_guide=False)
    settings = DomainConfig(
        root=root, default="_minimal", watch_enabled=False,
        watch_interval=0.0, sources={}, servers={},
    )
    with pytest.raises(DomainContractError, match="guide.json"):
        DomainManager(settings, eager=True)


def test_switch_with_bad_guide_keeps_current_domain(tmp_path):
    root = tmp_path / "domains"
    root.mkdir()
    _copy_example(root, "agent_task")
    _copy_example(root, "onto_playground")
    mgr = DomainManager(_settings(root))
    mgr.activate("agent_task")
    before_adapter = mgr.adapter
    before_guide = mgr.current().guide
    assert before_guide["display_name"] == "智能体任务编排"

    (root / "onto_playground" / "guide.json").unlink()
    with pytest.raises(DomainContractError):
        mgr.activate("onto_playground")

    assert mgr.name == "agent_task"
    assert mgr.adapter is before_adapter
    assert mgr.current().guide["display_name"] == "智能体任务编排"


# ---------------------------------------------------------------- 标准出口


def test_guide_endpoint_returns_one_complete_response():
    from fastapi.testclient import TestClient

    r = TestClient(M.app).get("/api/domains/current/guide")
    assert r.status_code == 200
    body = r.json()

    assert body["domain"] == M.DOMAINS.name
    assert body["mode"] in {"domain", "generic"}
    assert body["loaded_at"]
    assert body["guide_version"] == "1"
    assert body["contract_ok"] is True
    assert body["profile"]["display_name"]
    assert body["profile"]["summary"]
    # #111：范式要素对照表随 profile 全量透传，四列齐全
    # #538：可选 ontology_refs / kind 也随行透传（示例包已补齐）
    assert len(body["profile"]["paradigm_map"]) == 8
    assert {"element", "in_ontology", "where", "yours"} <= set(
        body["profile"]["paradigm_map"][0]
    )
    # 第八行是规则实现，不是本体类
    assert body["profile"]["paradigm_map"][-1]["kind"] == "implementation"

    assert "capability_match" in body["runtime"]["query_kinds"]
    assert "assign" in body["runtime"]["apply_kinds"]
    assert "graph_export" in body["runtime"]["declared_capabilities"]
    assert body["runtime"]["ontology"].endswith(".owl")
    assert body["runtime"]["mcp"]["domain"] == body["domain"]
    # #398：界面给真端点，不再给 `/mcp` 兼容别名；CQ 工具走另一个端点
    assert body["runtime"]["mcp"]["url"].endswith("/mcp/ontology")
    assert body["runtime"]["mcp"]["cq_url"].endswith("/mcp/cq")
    assert body["runtime"]["mcp"]["port"] > 0
    assert "triples" in body["runtime"]["counts"]
    assert isinstance(body["runtime"]["individuals"], list)

    # #372：图谱个体节点数与领域页个体数同口径；游离个体是其中没有连线的那些。
    iso = body["runtime"]["isolated_individuals"]
    assert iso["count"] == len(iso["individuals"])
    assert all(item["name"] in body["runtime"]["individuals"] for item in iso["individuals"])
    graph_nodes = {
        node["id"]
        for node in M.ENGINE.materialized()["asserted"]["nodes"]
        if node["type"] == "individual"
    }
    assert len(graph_nodes) == body["runtime"]["counts"]["individuals"]

    # #121 R1/R2：同一响应里推理新增只有一个口径；类计数与 /api/classes 一致
    counts = body["runtime"]["counts"]
    inference = body["runtime"]["inference"]
    assert counts["inferred"] == inference["total"]
    assert (inference["reflexive"] + inference["meta"] + inference["business"]
            == inference["total"])
    assert counts["classes"] == len(
        TestClient(M.app).post("/api/classes").json()["classes"]
    )

    examples = {e["id"]: e for e in body["examples"]}
    assert examples["T2-01"]["safe"] is True
    assert examples["T2-01"]["endpoint"] == "POST /api/domains/current/capabilities/query"
    assert examples["T2-08"]["safe"] is False
    assert "修改本体" in examples["T2-08"]["reason"]
    # #111：预测配对题三组，answer 必须落在 options 内
    assert {"P1-01", "P2-01", "P3-01"} <= set(examples)
    for example_id in ("P1-01", "P2-01", "P3-01"):
        predict = examples[example_id]["predict"]
        assert predict["answer"] in predict["options"]
        assert predict["explain"]
    # #114：北极星入口与预测题分组，供前端置顶
    assert examples["T2-15"]["group"] == "看一次编排"
    assert examples["P1-01"]["group"] == "预测一次变化"
    # #115：预测题带只读推演编辑，显式落在断言谓词上
    assert examples["P1-01"]["simulate"]["edits"] == [{
        "op": "set", "subject": "t_deploy",
        "predicate": "has_risk_level", "value": 3, "kind": "literal",
    }]
    assert {"P4-01", "P4-02"} <= set(examples)
    assert examples["P4-02"]["simulate"]["edits"][0]["predicate"] == "requires_constraint"
    # 框架内置查询工具（query_sparql / property_values / ...）也可页内试跑：
    # 端点指向通用只读端点，题目不再「页内不可跑」（#109）
    assert examples["T2-05"]["safe"] is True
    assert examples["T2-05"]["endpoint"] == "POST /api/query"
    assert examples["T2-07"]["endpoint"] == "POST /api/property"
    assert examples["T2-11"]["endpoint"] == "POST /api/individuals"
    assert examples["T2-12"]["endpoint"] == "POST /api/types"

    reconcile = body["reconcile"]
    assert isinstance(reconcile["notes_without_capability"], list)
    assert isinstance(reconcile["capabilities_without_note"], list)
    assert {i["id"] for i in reconcile["unavailable_examples"]} <= set(examples)


def test_guide_runtime_exposes_domain_graph_layout():
    """#666：领域 config.json 的 graph_layout 原样透传到 runtime，前端据此配置布局。"""
    from fastapi.testclient import TestClient

    body = TestClient(M.app).get("/api/domains/current/guide").json()
    layout = body["runtime"]["graph_layout"]
    expected = json.loads(
        (EXAMPLES / "agent_task" / "config.json").read_text(encoding="utf-8")
    )["graph_layout"]
    assert layout == expected
    assert layout["default_view"] == "materialized"
    assert [layer["key"] for layer in layout["profiles"]["diff"]["layers"]] == [
        "agent", "task", "capability",
    ]


def test_guide_runtime_graph_layout_empty_in_generic_mode(monkeypatch):
    """#666：通用模式不沿用上一个领域包的 graph_layout。"""
    from fastapi.testclient import TestClient

    monkeypatch.setattr(M, "_in_domain_mode", lambda: False)
    body = TestClient(M.app).get("/api/domains/current/guide").json()
    assert body["mode"] == "generic"
    assert body["runtime"]["graph_layout"] == {}


def test_capability_slots_cover_declared_capabilities():
    """#139：02 区按槽位渲染——能力全集固定、题目挂在槽位下、状态与指引自洽。"""
    from fastapi.testclient import TestClient

    body = TestClient(M.app).get("/api/domains/current/guide").json()
    slots = body["capability_slots"]
    assert slots, "guide 响应必须给出能力槽位"
    capabilities = [slot["capability"] for slot in slots]
    assert len(capabilities) == len(set(capabilities))
    assert set(capabilities) >= set(body["runtime"]["declared_capabilities"])
    assert set(capabilities) >= set(body["profile"]["capability_notes"])

    # 每道题只挂在一个槽位下，且槽位里的题目与顶层 examples 同源
    assigned = [example["id"] for slot in slots for example in slot["examples"]]
    assert sorted(assigned) == sorted(example["id"] for example in body["examples"])

    for slot in slots:
        assert slot["state"] in M.CAPABILITY_SLOT_STATES
        if slot["state"] == "runnable":
            assert slot["reason"] is None
            assert slot["next_steps"] == []
        else:
            assert slot["reason"]
            assert slot["next_steps"]
            for step in slot["next_steps"]:
                assert set(step) >= {"action", "label"}
        if slot["state"] == "no_example":
            assert slot["examples"] == []


def test_slots_carry_origin_and_framework_capabilities_are_complete():
    """#521：槽位带来源；系统自带能力全量给出，不依赖题库是否引用。"""
    from fastapi.testclient import TestClient

    body = TestClient(M.app).get("/api/domains/current/guide").json()
    slots = {slot["capability"]: slot for slot in body["capability_slots"]}

    # 来源按能力名归属：合并后的只读表里有 orchestrate（领域处理器），
    # 它必须是 domain；只认框架表才不会把领域动作读成系统自带。
    assert M._origin("query_sparql") == "framework"
    assert M._origin("orchestrate") == "domain"
    assert M._origin("capability_match") == "domain"

    assert slots["query_sparql"]["origin"] == "framework"
    assert slots["property_values"]["origin"] == "framework"
    assert slots["individuals"]["origin"] == "framework"
    assert slots["types_of"]["origin"] == "framework"
    assert slots["capability_match"]["origin"] == "domain"
    assert slots["orchestrate"]["origin"] == "domain"

    # 02 区槽位成员集合不变（框架能力经示例题进槽位的老路径仍成立）。
    assert len(body["capability_slots"]) == 12

    # 框架能力清单由框架直接给出：7 项一个不少，含 0 题引用的 classes / infer / proof。
    generic = body["runtime"]["generic_capabilities"]
    assert [item["capability"] for item in generic] == list(M.GUIDE_GENERIC_ENDPOINTS)
    assert {item["capability"] for item in generic} == set(M.GUIDE_GENERIC_ENDPOINTS)
    for item in generic:
        assert item["state"] == "available"
        assert item["endpoint"] == M.GUIDE_GENERIC_ENDPOINTS[item["capability"]]
        assert isinstance(item["example_count"], int)
    zero = {
        item["capability"] for item in generic if item["example_count"] == 0
    }
    assert {"classes", "infer", "proof"} <= zero


def test_declared_but_unwired_capabilities_are_not_guessed_as_mcp():
    """#526：已声明但没注册处理器的能力，如实标「未接入调用通道」。

    旧文案猜「可能仅 MCP 暴露」，把用户引到 05 问却查不到任何工具名。现在
    只陈述框架能确定的事实（没有注册处理器），下一步指向 03 的声明清单。
    """
    from fastapi.testclient import TestClient

    body = TestClient(M.app).get("/api/domains/current/guide").json()
    slots = {slot["capability"]: slot for slot in body["capability_slots"]}
    runtime = body["runtime"]
    unwired = (
        set(runtime["declared_capabilities"])
        - set(runtime["query_kinds"])
        - set(runtime["apply_kinds"])
    )
    assert unwired == set(runtime["other_capabilities"])
    assert unwired, "agent_task 应当仍有未注册处理器的声明能力（回归样本）"

    for capability in unwired:
        slot = slots[capability]
        assert slot["state"] == "not_wired"
        assert "MCP" not in (slot["reason"] or "")
        assert "没有注册只读 / 变更处理器" in slot["reason"]
        # 下一步不再指向 05 问的 MCP 接入：那里没有这 5 项的答案。
        assert [step["action"] for step in slot["next_steps"]] == ["open_declaration"]

    assert "mcp_only" not in M.CAPABILITY_SLOT_STATES
    assert "not_wired" in M.CAPABILITY_SLOT_STATES
    assert "可能仅 MCP 暴露" not in json.dumps(body, ensure_ascii=False)


def test_unwired_example_reason_states_fact_not_mcp_guess():
    """#526：示例题侧同句文案也改成事实描述，不猜「仅 MCP」。"""
    out = M._guide_examples(
        {"examples": [{
            "id": "E-01", "question": "q", "capability": "graph_export",
            "params": {}, "answer_hint": "a", "via": "R",
        }]},
        [], [], domain_mode=True,
    )
    assert out[0]["safe"] is False
    assert "没有注册只读 / 变更处理器" in out[0]["reason"]
    assert "MCP" not in out[0]["reason"]


def test_generic_mode_slots_are_blocked_with_a_real_next_step():
    """通用模式：槽位不是静默消失，而是给出原因与一条可走通的动作。"""
    slots = M._capability_slots(
        {"capability_match": "谁能做"}, ["capability_match"], [],
        [], [], domain_mode=False, counts={"individuals": 0},
    )
    assert [slot["state"] for slot in slots] == ["blocked_generic"]
    assert "通用模式" in slots[0]["reason"]
    actions = [step["action"] for step in slots[0]["next_steps"]]
    assert "reload_domain" in actions


def test_no_example_slot_keeps_the_slot_and_explains_why():
    """能力可用但造不出题：槽位仍在，原因指向具体事实，下一步可操作（#139）。"""
    slots = M._capability_slots(
        {"individuals": "类个体列表"}, ["individuals"], [],
        ["classes"], [], domain_mode=True, counts={"individuals": 5},
    )
    assert len(slots) == 1
    slot = slots[0]
    assert slot["capability"] == "individuals"
    assert slot["state"] == "no_example"
    assert slot["examples"] == []
    assert "业务类下没有个体" in slot["reason"]
    actions = [step["action"] for step in slot["next_steps"]]
    assert actions == ["open_endpoint", "import_ontology"]


def test_examples_are_not_safe_in_generic_mode():
    """通用模式下领域端点整组不可用：示例题也不能提供页内试跑。"""
    from api.main import _guide_examples

    out = _guide_examples(
        {"examples": [{
            "id": "E-01", "question": "q", "capability": "capability_match",
            "params": {}, "answer_hint": "a", "via": "R1",
        }]},
        ["capability_match"], ["assign"], domain_mode=False,
    )
    assert out[0]["safe"] is False
    assert out[0]["endpoint"] is None
    assert "通用模式" in out[0]["reason"]


def test_every_guide_capability_is_known():
    """题库里的能力名必须落在领域声明或框架级通用只读端点内（#109）。

    此前 10 道约束 / 类别推理题引用了 property_values / query_sparql /
    types_of / individuals：既不在 CAPABILITIES，也没有任何端点，页面整组
    「不提供页内试跑」。这条契约把「声明了却跑不了」挡在测试期。
    """
    from fastapi.testclient import TestClient

    body = TestClient(M.app).get("/api/domains/current/guide").json()
    known = set(body["runtime"]["declared_capabilities"]) | set(M.GUIDE_GENERIC_ENDPOINTS)
    unknown = sorted({e["capability"] for e in body["examples"]} - known)
    assert unknown == []


def test_safe_examples_are_accepted_by_their_endpoint():
    """每道 safe 示例按自己的 endpoint + params 原样发一次，必须 200（#109）。

    这条测试覆盖的是「页面点得开」的最后一公里：能力名存在还不够，端点必须
    真的接受这份参数（能力查询包 {kind, params}，通用端点直接吃 params）。
    """
    from fastapi.testclient import TestClient

    client = TestClient(M.app)
    body = client.get("/api/domains/current/guide").json()
    checked = 0
    for example in body["examples"]:
        if not example["safe"]:
            continue
        method, path = example["endpoint"].split(" ", 1)
        assert method == "POST"
        payload = example["params"]
        if path == "/api/domains/current/capabilities/query":
            payload = {"kind": example["capability"], "params": payload}
        r = client.post(path, json=payload)
        assert r.status_code == 200, (example["id"], path, r.text)
        checked += 1
    assert checked >= 15


def test_unknown_capability_stays_unsafe_with_reason():
    """反面用例：既不在只读 / 变更清单、也不是通用端点的名字仍不可试跑。"""
    from api.main import _guide_examples

    out = _guide_examples(
        {"examples": [{
            "id": "E-01", "question": "q", "capability": "no_such_capability",
            "params": {}, "answer_hint": "a", "via": "R1",
        }]},
        ["capability_match"], ["assign"], domain_mode=True,
    )
    assert out[0]["safe"] is False
    assert out[0]["endpoint"] is None
    assert "不可用" in out[0]["reason"]


def test_guide_changes_whole_response_after_switch(tmp_path, monkeypatch):
    """换包后六问整体跟着换：声明、实测、对账来自同一份当前句柄。"""
    from fastapi.testclient import TestClient
    import reasoner.engine as E

    root = tmp_path / "domains"
    root.mkdir()
    _copy_example(root, "agent_task")
    _copy_example(root, "onto_playground")
    mgr = DomainManager(_settings(root))
    mgr.activate("agent_task")

    previous = M.DOMAINS
    monkeypatch.setattr(M, "DOMAINS", mgr)
    M._sync_runtime(force=True)
    try:
        client = TestClient(M.app)
        first = client.get("/api/domains/current/guide").json()
        assert first["domain"] == "agent_task"
        assert first["profile"]["display_name"] == "智能体任务编排"
        assert first["examples"]

        switched = client.post("/api/domains/onto_playground/activate")
        assert switched.status_code == 200

        second = client.get("/api/domains/current/guide").json()
        assert second["domain"] == "onto_playground"
        assert second["profile"]["display_name"] == "本体试炼场"
        assert len(second["examples"]) == 6 and second["examples"][0]["id"] == "OP-01"
        # 可选槽位：第二个领域也写了自己的对照表（#116）
        assert len(second["profile"]["paradigm_map"]) == 4
        assert second["runtime"]["query_kinds"] == [
            "activation_check", "compliance_check", "reachability",
        ]
        # 对账按新包内容计算：6 个能力都有说明，不沿用上一个包的结果
        assert second["reconcile"]["capabilities_without_note"] == []
    finally:
        monkeypatch.setattr(M, "DOMAINS", previous)
        M._sync_runtime(force=True)
        E._engine = previous.engine


def test_runtime_gates_grouped_by_actual_state():
    """#536 / #542：06 问「系统实测」按实际状态分组，不再有静态「未接入」。"""
    from fastapi.testclient import TestClient

    from advice import preflight

    body = TestClient(M.app).get("/api/domains/current/guide").json()
    gates = body["runtime"]["gates"]
    # agent_task 资产齐备：四道都可执行，既没有跳过也没有关闭。
    assert [gate["id"] for gate in gates["verified"]] == list(preflight.CONNECTED_GATES)
    assert gates["skipped"] == [] and gates["closed"] == []
    for gate in gates["verified"]:
        assert gate["name"] and gate["enabled"] is True


def test_runtime_gate_enabled_follows_pipeline_switch(monkeypatch):
    """#536：关闭 G1 后接口把它归到 closed，展示层不读硬编码。"""
    from fastapi.testclient import TestClient
    from reasoner import pipeline_gate

    monkeypatch.setattr(pipeline_gate, "_load_gates", lambda: {
        "gates": ["G1", "G2", "G3", "G4"],
        "G1_dl_format": {"enabled": False},
        "G2_consistency": {"enabled": True},
        "G3_materialize_smoke": {"enabled": True},
        "G4_shacl_tests": {"enabled": True},
    })
    gates = TestClient(M.app).get("/api/domains/current/guide").json()["runtime"]["gates"]
    assert [gate["id"] for gate in gates["closed"]] == ["G1"]
    verified = {gate["id"]: gate for gate in gates["verified"]}
    assert "G1" not in verified
    assert verified["G2"]["enabled"] is True
    assert gates["closed"][0]["name"] == "DL 格式"


def test_runtime_gates_skip_missing_assets():
    """#542：没有冒烟断言集 / 形状文件的领域 → G3/G4 进 skipped 并写明理由。

    直接以空领域资产查询（等价导入态 / 最小包），不依赖哪个包被安装。
    """
    from reasoner.pipeline_gate import gate_asset_status

    assets = gate_asset_status("")
    assert "导入态" in assets["G3"] and "导入态" in assets["G4"]
    # 有资产的包返回 None（会真正执行），缺资产的返回可读理由。
    assert gate_asset_status("agent_task") == {"G3": None, "G4": None}


def test_runtime_policy_lists_whitelist_and_channels():
    """#536：白名单行给出实际类 / 谓词名单与生效通道。"""
    from fastapi.testclient import TestClient

    body = TestClient(M.app).get("/api/domains/current/guide").json()
    policy = body["runtime"]["policy"]
    assert policy["available"] is True
    assert policy["classes"] == sorted(policy["classes"])
    assert policy["predicates"] == sorted(policy["predicates"])
    assert policy["classes"] and policy["predicates"]
    assert policy["channels"] == ["MCP 语义白名单工具"]
    assert policy["not_applied"] == ["REST /api/query", "界面 SPARQL 面板"]


def test_runtime_policy_unconfigured_domain_is_honest(tmp_path, monkeypatch):
    """#536：没有策略文件的包 → available=false，不报错、不显示空名单。"""
    from fastapi.testclient import TestClient

    # 指向一个空目录：任何领域都找不到 access_policy.json。
    monkeypatch.setattr(M._mcp_policy_module(), "_DOMAINS_DIR", str(tmp_path))
    response = TestClient(M.app).get("/api/domains/current/guide")
    assert response.status_code == 200
    policy = response.json()["runtime"]["policy"]
    assert policy["available"] is False
    assert policy["classes"] == [] and policy["predicates"] == []
    assert "error" not in policy
    assert policy["channels"] == ["MCP 语义白名单工具"]


def test_runtime_policy_broken_file_does_not_500(tmp_path, monkeypatch):
    """#536：策略文件损坏只影响白名单行，说明页仍可读。"""
    from fastapi.testclient import TestClient

    domain = M.DOMAINS.current().name
    package = tmp_path / domain
    package.mkdir()
    (package / "access_policy.json").write_text("{ not json", encoding="utf-8")
    monkeypatch.setattr(M._mcp_policy_module(), "_DOMAINS_DIR", str(tmp_path))

    response = TestClient(M.app).get("/api/domains/current/guide")
    assert response.status_code == 200
    policy = response.json()["runtime"]["policy"]
    assert policy["available"] is False
    assert "无法解析" in policy["error"]


# ---------------------------------------------------------------- #538 核对


def test_runtime_paradigm_check_verifies_agent_task_refs():
    """#538：01 问对照表的核对列——agent_task 八行一一对应，前七行全命中。"""
    from fastapi.testclient import TestClient

    body = TestClient(M.app).get("/api/domains/current/guide").json()
    rows = body["profile"]["paradigm_map"]
    checks = body["runtime"]["paradigm_check"]
    assert len(checks) == len(rows) == 8
    # 按 element 与声明行对齐，顺序也一致
    assert [check["element"] for check in checks] == [row["element"] for row in rows]
    for row, check in zip(rows, checks[:-1]):
        assert check["kind"] == "ontology"
        assert check["status"] == "verified", (row["element"], check)
        assert "missing" not in check
        # refs 与作者声明一一对应，帧内都是真名
        assert [ref["name"] for ref in check["refs"]] == row["ontology_refs"]
        assert all(ref["exists"] for ref in check["refs"])
        assert all(ref["as"] in {"class", "predicate"} for ref in check["refs"])
    # 第八行是规则实现层，不是本体类
    assert checks[-1]["kind"] == "implementation"
    assert checks[-1]["status"] == "implementation"
    assert checks[-1]["refs"] == []


def test_runtime_paradigm_check_onto_playground_refs(monkeypatch, tmp_path):
    """#538：第二个包也补齐了 refs，切换后核对结果跟着换。"""
    from fastapi.testclient import TestClient

    from tests.test_domain_guide import _copy_example, _settings

    root = tmp_path / "domains"
    root.mkdir()
    _copy_example(root, "agent_task")
    _copy_example(root, "onto_playground")
    mgr = DomainManager(_settings(root))
    mgr.activate("agent_task")

    previous = M.DOMAINS
    monkeypatch.setattr(M, "DOMAINS", mgr)
    M._sync_runtime(force=True)
    try:
        client = TestClient(M.app)
        assert client.post("/api/domains/onto_playground/activate").status_code == 200
        body = client.get("/api/domains/current/guide").json()
        rows = body["profile"]["paradigm_map"]
        checks = body["runtime"]["paradigm_check"]
        assert len(checks) == len(rows) == 4
        assert all(check["status"] == "verified" for check in checks)
        assert all([ref["name"] for ref in check["refs"]] == row["ontology_refs"]
                   for row, check in zip(rows, checks))
    finally:
        monkeypatch.setattr(M, "DOMAINS", previous)
        M._sync_runtime(force=True)
        M.ENGINE = previous.engine


class _FakeGraph:
    def __init__(self, predicates):
        self._predicates = predicates

    def predicates(self):
        return list(self._predicates)


class _FakeEngine:
    """只回答核对需要的两件事：类短名与图谓词（#538）。"""

    def __init__(self, classes, predicates):
        from rdflib import URIRef

        self._classes = classes
        self.g = _FakeGraph(URIRef(p) for p in predicates)

    def classes(self):
        return [{"name": name} for name in self._classes]


def test_paradigm_check_reports_mismatch_and_unverifiable():
    """#538：核对四种状态由后端判定；缺名进 missing，不猜自由文本。"""
    engine = _FakeEngine(["Task"], ["http://example.org/ns#composed_of"])
    profile = {"paradigm_map": [
        {
            "element": "任务", "in_ontology": "Task", "where": "w", "yours": "y",
            "ontology_refs": ["Task", "composed_of"],
        },
        {
            "element": "执行者", "in_ontology": "Agent", "where": "w", "yours": "y",
            "ontology_refs": ["Agent"],
        },
        {"element": "规则", "in_ontology": "rules", "where": "w", "yours": "y"},
        {
            "element": "工具", "in_ontology": "Tool", "where": "w", "yours": "y",
            "kind": "implementation",
        },
    ]}
    checks = M._paradigm_check(profile, engine)
    assert [check["status"] for check in checks] == [
        "verified", "mismatch", "unverifiable", "implementation",
    ]
    assert checks[1]["missing"] == ["Agent"]
    assert checks[1]["refs"] == [{"name": "Agent", "exists": False, "as": None}]
    assert checks[2]["refs"] == [] and checks[2]["kind"] == "ontology"


def test_paradigm_check_empty_when_no_map(monkeypatch):
    """#538：没有 paradigm_map（老包）→ 空数组，前端不显示核对列。"""
    engine = _FakeEngine(["Task"], [])
    assert M._paradigm_check({}, engine) == []
    assert M._paradigm_check({"paradigm_map": []}, engine) == []


# ---------------------------------------------------------------- #539 实体字段


def test_guide_entity_schema_matches_endpoint_writable():
    """#539：可写领域下，guide 与 /entities/schema 的字段口径完全一致。"""
    from fastapi.testclient import TestClient

    client = TestClient(M.app)
    guide = client.get("/api/domains/current/guide").json()["runtime"]["entity_schema"]
    endpoint = client.get("/api/domains/current/entities/schema").json()
    assert guide["creatable"] is True is endpoint["creatable"]
    assert guide["fields"] == endpoint["fields"]
    assert guide["class"] == endpoint["class"]
    assert guide["example_payload"] == endpoint["example_payload"]
    assert guide["create_endpoint"] == "POST /api/domains/current/entities"


def test_guide_entity_schema_readonly_when_create_not_declared(monkeypatch):
    """#539：声明了 schema 但没声明 create → 两个通道都说不可写，且不给字段表。"""
    from fastapi.testclient import TestClient

    monkeypatch.setattr(M.ADAPTER, "CAPABILITIES", ("graph_export",), raising=False)
    client = TestClient(M.app)
    guide = client.get("/api/domains/current/guide").json()["runtime"]["entity_schema"]
    endpoint = client.get("/api/domains/current/entities/schema").json()
    assert guide["creatable"] is False is endpoint["creatable"]
    assert guide["reason"]["code"] == endpoint["reason"]["code"] == "create_not_declared"
    assert "fields" not in guide
    assert guide["reason"]["why"]
    assert guide["available"]["write_paths"] == []
