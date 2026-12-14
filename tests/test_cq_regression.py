"""CQ 回归套件测试（框架级 `cq/cq_runner.py` + 预置题库，#179）。

覆盖：
  - 正例：当前包的题库在当前模型上全部通过；题库只用 `regression{query, expect}`
  - 反例：合成最小领域里删一条物化推理边 → 依赖它的 CQ 精准变红，其余保持绿
  - 边界：旧平铺 tool/params 题标 not_tested；空集返回 0 而不是假成功
  - 同型：cq 字段可直接喂 TBox 建模工位
"""

import json
from pathlib import Path

from reasoner.engine import OntologyEngine
from reasoner.rules import apply_rules

from _helpers import domain_module, submodule  # noqa: E402

mod = domain_module()
cq_mod = submodule(mod, "cq")
BANK = Path(mod.__file__).parent / "cq_tests.json"

# #612：框架级精度用例的合成最小领域——不引用任何真实领域包的实体 / 题号。
MINI = Path(__file__).resolve().parent / "fixtures" / "regression_mini"


def _bank() -> dict:
    return json.loads(BANK.read_text(encoding="utf-8"))


def _mini_bank() -> dict:
    return json.loads((MINI / "cq_tests.json").read_text(encoding="utf-8"))


def _mini_engine() -> OntologyEngine:
    """合成最小领域的引擎（含 R1 规则推出的 can_execute）。"""
    from domains.registry import engine_for_domain

    engine = engine_for_domain(onto_path=MINI / "mini.owl", package_dir=MINI)
    apply_rules(engine, sorted((MINI / "rules").glob("*.ttl")))
    return engine


def _engine() -> OntologyEngine:
    """独立 engine（反例不污染真实本体，每用例全新实例）。

    #606：走统一构造助手，题集 `fixtures` 在物化前注入；没有 fixtures 的
    老包结果与改动前一致。
    """
    from domains.registry import engine_for_domain

    package = Path(mod.__file__).parent
    engine = engine_for_domain(
        mod.NAME if hasattr(mod, "NAME") else package.name,
        mod.ONTO_FILE,
        package_dir=package,
    )
    rules_dir = package / "rules"
    apply_rules(engine, sorted(rules_dir.glob("*.ttl")))
    return engine


# ---------------- 正例 ----------------

def test_bank_uses_single_sparql_format():
    """#179：题库不再有 tool/params/平铺 query/expect，也不再有死字段。"""
    bank = _bank()
    assert bank["suite"] == "agent_task_cq_regression"
    # #612：题库非空是附带防护；规模不是契约，不把演示数据的题数写死。
    assert len(bank["cases"]) > 0
    for case in bank["cases"]:
        assert "regression" in case and set(case["regression"]) == {"query", "expect"}
        assert not {"tool", "params", "query", "expect", "anchor_terms",
                    "priority", "note"} & set(case)
        assert case["regression"]["query"].strip()
        assert case["expected_type"] in {"retrieval", "derived", "counting", "negative", "unknown"}
        assert case["status"] in {"draft", "active", "archived", "unset"}


def test_full_bank_passes_on_current_model():
    """正例①：预置题库全过（当前全量模型），无失败项。"""
    from cq import cq_runner

    bank = _bank()
    r = cq_runner.run_suite(_engine(), bank["cases"], bank["suite"])
    # #612：题数交给「跑的就是题库全部题目」表达，不再写死演示数据的规模。
    assert r["total"] == len(bank["cases"])
    assert r["pass"] == r["total"], [c for c in r["cases"] if c["state"] != "pass"]
    assert r["fail"] == 0 and r["cannot_tell"] == 0 and r["not_tested"] == 0
    assert r["coverage_real"] == 1.0


def test_expect_types_are_contract_values():
    """#181：题库里的 expect.type 全部在契约枚举内，没有旧工具判分残留。"""
    from cq.constants import REGRESSION_EXPECT_TYPES

    for case in _bank()["cases"]:
        expect = case["regression"]["expect"]
        if isinstance(expect, bool):
            continue
        assert expect["type"] in REGRESSION_EXPECT_TYPES, case["id"]


# ---------------- 反例（退化精准变红） ----------------

def test_removed_inference_edge_flags_only_dependent_cq():
    """反例：删一条物化推理边（agent_ok can_execute task_a）→
    恰好依赖它的 T-MINI-01 变红（含对照与 hint），其余保持绿
    （失效检测精准不误伤）。

    用合成最小领域（`tests/fixtures/regression_mini`）：这里验的是框架回归
    执行器的精度，与具体领域包无关；不引用任何真实包的名字 / 题号，换包后
    仍能守护该能力。具体领域的退化链由 `test_full_bank_passes_on_current_model`
    守着。

    说明：owlrl 物化单调，删断言后旧结论仍残留于 g（真正的断言删除需重载本体），
    故直接删物化边模拟「推理结论退化」——这正是运行期回归层要抓的退化形态。
    """
    from cq import cq_runner

    engine = _mini_engine()
    engine.remove_triples("agent_ok", "can_execute", "task_a")
    bank = _mini_bank()
    r = cq_runner.run_suite(engine, bank["cases"], bank["suite"])
    failures = [c for c in r["cases"] if c["state"] == "fail"]
    assert [c["id"] for c in failures] == ["T-MINI-01"], failures
    f = failures[0]
    assert f["detail"]["actual"] == []
    assert f["detail"]["expect"] == ["agent_ok"]
    assert "R1" in f["hint"] and "退化" in f["hint"]
    assert r["pass"] == r["total"] - 1


# ---------------- 边界例 ----------------

def test_old_flat_tool_case_is_not_tested():
    """#179：旧平铺 tool/params 不再执行，如实标 not_tested（不伪造通过）。"""
    from cq import cq_runner

    case = {
        "id": "OLD-1", "cq": "旧格式题",
        "tool": "capability_match", "params": {"task": "t_login_dev"},
        "expect": {"type": "set_exact", "pick": "matches.agent", "set": []},
    }
    result = cq_runner.run_case(_engine(), case)
    assert result["state"] == "not_tested"
    assert "regression" in result["detail"]["reason"]


def test_empty_cases_is_honest_zero():
    from cq import cq_runner

    r = cq_runner.run_suite(_engine(), [], "empty")
    assert r["total"] == 0 and r["pass"] == 0 and r["coverage_real"] == 0.0


def test_cq_field_same_shape_as_guide_tbox_input():
    """边界④：cq 字段与 guide_tbox_draft 输入同型——题库问题文本可直接喂建模工位。"""
    bank = _bank()
    cqs = [c["cq"] for c in bank["cases"]]
    # #612：题面非空是附带防护；题数规模不是契约。
    assert len(cqs) > 0
    r = cq_mod.guide_tbox_draft(OntologyEngine(mod.ONTO_FILE), cqs)
    assert isinstance(r, dict) and "prompt" in r
    assert len(r.get("schema_map", {}).get("classes", [])) > 0
