"""reasoner/proof 结构化证明导出：机器可读的推理依据（引擎级，与领域无关）。

覆盖四类 OWL 推理规则 + 规则层（SHACL SPARQLRule）+ 三种 mode
（asserted / derived / unproven）：
  - property_chain       ：owl:propertyChainAxiom 属性链（合成最小本体验证；
                            agent_task 的 can_execute 已迁规则层，#59）
  - transitive           ：owl:TransitiveProperty 传递闭包
  - class_membership     ：rdfs:subClassOf 类型判定
  - inverse_of           ：owl:inverseOf 逆属性（独立测试见 test_proof_inverse_of.py）
  - 规则层产物            ：#776 按 apply_rules 实际产出归因到规则文件/id，
                            并从规则 CONSTRUCT 的 WHERE 匹配边还原前提事实链
  - 字面量客体            ：布尔 / 数值 / 带类型 / N-Triples 记法等价解析（#776）

设计要点：诚实降级——推不出来的结论不伪造证明（unproven / 空公理）。
"""

import time
from pathlib import Path

from reasoner.engine import OntologyEngine
from reasoner.proof import build_proof, diff_materialized

# agent_task 默认本体（reasoner.engine.ONTO_PATH 按运行态配置解析）
from reasoner.engine import ONTO_PATH  # noqa: E402

# 最小属性链本体：worksFor ◦ employedBy ⊑ collaborates。
# agent_task 的 .owl 不再声明属性链公理（AND 覆盖语义迁到规则层 #59），
# property_chain 证明分支是引擎通用能力，用合成本体保持其测试覆盖。
CHAIN_OWL = """<?xml version="1.0" encoding="UTF-8"?>
<rdf:RDF
    xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
    xmlns:rdfs="http://www.w3.org/2000/01/rdf-schema#"
    xmlns:owl="http://www.w3.org/2002/07/owl#"
    xmlns="http://ex.org/chain#">
  <owl:Ontology rdf:about="http://ex.org/chain"/>
  <owl:Class rdf:about="http://ex.org/chain#Person"/>
  <owl:Class rdf:about="http://ex.org/chain#Company"/>
  <owl:ObjectProperty rdf:about="http://ex.org/chain#worksFor">
    <rdfs:domain rdf:resource="http://ex.org/chain#Person"/>
    <rdfs:range rdf:resource="http://ex.org/chain#Company"/>
  </owl:ObjectProperty>
  <owl:ObjectProperty rdf:about="http://ex.org/chain#employedBy">
    <owl:inverseOf rdf:resource="http://ex.org/chain#worksFor"/>
  </owl:ObjectProperty>
  <owl:ObjectProperty rdf:about="http://ex.org/chain#collaborates">
    <owl:propertyChainAxiom>
      <rdf:Description>
        <rdf:first rdf:resource="http://ex.org/chain#worksFor"/>
        <rdf:rest>
          <rdf:Description>
            <rdf:first rdf:resource="http://ex.org/chain#employedBy"/>
            <rdf:rest rdf:resource="http://www.w3.org/1999/02/22-rdf-syntax-ns#nil"/>
          </rdf:Description>
        </rdf:rest>
      </rdf:Description>
    </owl:propertyChainAxiom>
  </owl:ObjectProperty>
  <rdf:Description rdf:about="http://ex.org/chain#alice">
    <rdf:type rdf:resource="http://ex.org/chain#Person"/>
    <worksFor rdf:resource="http://ex.org/chain#acme"/>
  </rdf:Description>
  <rdf:Description rdf:about="http://ex.org/chain#bob">
    <rdf:type rdf:resource="http://ex.org/chain#Person"/>
    <worksFor rdf:resource="http://ex.org/chain#acme"/>
  </rdf:Description>
  <rdf:Description rdf:about="http://ex.org/chain#acme">
    <rdf:type rdf:resource="http://ex.org/chain#Company"/>
  </rdf:Description>
</rdf:RDF>
"""


def _engine():
    return OntologyEngine(ONTO_PATH)


def _chain_engine(tmp_path):
    path = tmp_path / "mini_chain.owl"
    path.write_text(CHAIN_OWL, encoding="utf-8")
    return OntologyEngine(str(path))


def test_property_chain_returns_full_premises(tmp_path):
    """正例：property_chain 分支——合成属性链本体的证明含公理链与两条前提。

    （agent_task 的 can_execute 属性链已迁规则层 R1_capability_coverage，#59；
    本分支保留给仍用属性链的本体，这里以最小本体验证机制本身。）
    """
    e = _chain_engine(tmp_path)
    p = build_proof(e, "alice", "collaborates", "bob")
    assert p["mode"] == "derived"
    assert p["rule"] == "property_chain"
    assert len(p["axioms"]) == 1
    axiom = p["axioms"][0]
    assert axiom["type"] == "owl:propertyChainAxiom"
    assert axiom["chain"] == ["worksFor", "employedBy"]
    # 前提 = 两条事实边：worksFor（断言） + employedBy（逆属性派生，标注 source）
    assert p["premises"][0]["predicate"] == "worksFor"
    assert p["premises"][0]["object"] == "acme"
    assert p["premises"][1]["predicate"] == "employedBy"
    assert p["premises"][1]["object"] == "bob"
    assert p["premises"][0]["source"] == "asserted"
    assert p["conclusion"] == {"subject": "alice", "predicate": "collaborates",
                                "object": "bob"}


def _rules_engine():
    """真模型引擎 + 领域规则（apply_rules 同激活路径），用于规则层证明。"""
    from reasoner.rules import apply_rules

    from _helpers import domain_module

    e = _engine()
    rules_dir = Path(domain_module().__file__).parent / "rules"
    apply_rules(e, sorted(rules_dir.glob("*.ttl")))
    return e


def test_rule_layer_can_execute_has_rule_and_premises():
    """正例（#776）：规则层产出的 can_execute 归因到 R1 且前提链非空。

    修复前这里是「derived + rule=None + premises=[]」的空壳；现在应给出
    规则 id、规则文件与 WHERE 匹配到的断言边（dev_agent has_capability /
    t_login_dev requires_capability 同一能力）。
    """
    e = _rules_engine()
    p = build_proof(e, "dev_agent", "can_execute", "t_login_dev")
    assert p["mode"] == "derived"
    assert p["rule"] == "R1"
    assert p["axioms"] and p["axioms"][0]["type"] == "sh:SPARQLRule"
    assert p["axioms"][0]["file"] == "R1_capability_coverage.ttl"
    assert p["premises"], "规则层产物必须有前提边，不能是空壳"
    premise_triples = {
        (pm["subject"], pm["predicate"], pm["object"]) for pm in p["premises"]
    }
    assert ("dev_agent", "has_capability", "cap_coding") in premise_triples
    assert ("t_login_dev", "requires_capability", "cap_coding") in premise_triples
    assert all(pm["source"] == "asserted" for pm in p["premises"])


def test_rule_layer_boolean_literal_object_resolves():
    """正例（#776）：布尔客体 cert_valid(dev_agent, true) 不再误报 unproven。

    `true`、`true^^xsd:boolean`、`"true"^^xsd:boolean`、`"true"` 等价解析；
    rule=R2a，前提是认证有效期链（类型 + 持有认证 + 日期）。
    """
    e = _rules_engine()
    for obj in (
        "true",
        "true^^xsd:boolean",
        '"true"^^xsd:boolean',
        '"true"^^<http://www.w3.org/2001/XMLSchema#boolean>',
        '"true"',
    ):
        p = build_proof(e, "dev_agent", "cert_valid", obj)
        assert p["mode"] == "derived", obj
        assert p["rule"] == "R2a", obj
        assert p["premises"], obj
        assert p["conclusion"]["object"] == "true"
    # 反例：图里不存在的 false 仍如实 unproven，不伪造
    assert build_proof(e, "dev_agent", "cert_valid", "false")["mode"] == "unproven"


def test_numeric_and_typed_literal_objects():
    """正例（#776）：数值与带类型字面量按字面量客体解析，而不是拼成 URI。"""
    e = _rules_engine()
    for obj in ("4", "4^^xsd:integer", '"4"^^xsd:integer'):
        p = build_proof(e, "t_deploy", "has_risk_level", obj)
        assert p["mode"] == "asserted", obj
        assert p["conclusion"]["object"] == "4"


def test_all_rule_layer_derived_triples_have_provenance():
    """全量回归（#776）：规则层 43 条产出逐条给出规则归因 + 非空前提。

    走运行态构造助手（含题集 fixtures 的 `edge_agent_today`），与激活流水线
    同源：规则层派生 43 条（六个谓词），其中三个布尔谓词的 10 条全部
    derived + rule + premises 非空。
    """
    from collections import Counter

    from domains.registry import engine_for_domain
    from reasoner.rules import apply_rules

    from _helpers import domain_module

    mod = domain_module()
    package = Path(mod.__file__).parent
    rules_dir = package / "rules"
    e = engine_for_domain(mod.NAME, package_dir=package)
    owlrl_derived = set(diff_materialized(e.g, e.raw))
    report = apply_rules(e, sorted(rules_dir.glob("*.ttl")))
    rule_derived = set(diff_materialized(e.g, e.raw)) - owlrl_derived
    assert report["total_derived"] == len(rule_derived) == 43
    by_predicate = Counter(str(p).rsplit("#", 1)[-1] for _, p, _ in rule_derived)
    assert by_predicate == {
        "can_execute": 10,
        "can_review": 15,
        "can_own": 8,
        "cert_valid": 5,
        "needs_second_review": 3,
        "needs_manual_review": 2,
    }

    def short(term):
        if hasattr(term, "datatype"):
            return str(term)
        return str(term).rsplit("#", 1)[-1]

    boolean_predicates = {"cert_valid", "needs_second_review", "needs_manual_review"}
    bool_count = 0
    seen_rules: set[str] = set()
    for s, p, o in sorted(rule_derived, key=lambda t: tuple(map(str, t))):
        proof = build_proof(e, short(s), short(p), short(o))
        assert proof["mode"] == "derived", (short(s), short(p), short(o))
        assert proof["rule"], (short(s), short(p), short(o))
        assert proof["premises"], (short(s), short(p), short(o))
        seen_rules.add(proof["rule"])
        if short(p) in boolean_predicates:
            bool_count += 1
            assert proof["rule"] in {"R2a", "R5", "R6"}
            assert short(o) == "true"
            assert proof["conclusion"]["object"] == "true"
    assert bool_count == 10
    assert seen_rules == {"R1", "R2", "R2a", "R2b", "R5", "R6", "R6a"}


def test_rule_layer_does_not_claim_absent_triple():
    """反例（#776）：规则层存在时，图中不存在的结论仍如实 unproven。"""
    e = _rules_engine()
    p = build_proof(e, "t_full_stack", "depends_on", "t_login_dev")
    assert p["mode"] == "unproven"
    assert p["rule"] is None and p["axioms"] == [] and p["premises"] == []


def test_negative_unproven_is_empty_safe():
    """反例①：问一个不存在的结论 → mode=unproven，空安全，不伪造。"""
    p = build_proof(_engine(), "dev_agent", "can_execute", "t_ghost_task")
    assert p["mode"] == "unproven"
    assert p["rule"] is None
    assert p["premises"] == []
    assert p["axioms"] == []


def test_asserted_conclusion_has_no_fabricated_axioms():
    """反例②：本体直接断言的三元组 → mode=asserted，无公理/前提，不伪造证明。

    （#64 起能力以实例引用：dev_agent 的能力边指向 cap_coding。）
    """
    p = build_proof(_engine(), "dev_agent", "has_capability", "cap_coding")
    assert p["mode"] == "asserted"
    assert p["premises"] == []
    assert p["axioms"] == []


def test_rule3_transitive_returns_fact_edge_chain():
    """边界①：R3 传递闭包——premises 是原始直接依赖边链，而非闭包结论本身。"""
    p = build_proof(_engine(), "t_deploy", "depends_on", "t_req")
    assert p["mode"] == "derived"
    assert p["rule"] == "transitive"
    assert p["axioms"][0]["type"] == "owl:TransitiveProperty"
    # 前提全是原始直接边（asserted），且不含「闭包结论本身」那条边
    assert all(prem["source"] == "asserted" for prem in p["premises"])
    assert len(p["premises"]) >= 2
    assert ("t_deploy", "depends_on", "t_req") not in {
        (prem["subject"], prem["predicate"], prem["object"]) for prem in p["premises"]
    }


def test_rule4_class_membership_subclass_basis():
    """边界②：R4 类归属——dev_agent type Agent 由 (type DevAgent) + (DevAgent ⊑ Agent) 支撑。"""
    p = build_proof(_engine(), "dev_agent", "type", "Agent")
    assert p["mode"] == "derived"
    assert p["rule"] == "class_membership"
    subs = [(prem["predicate"], prem["object"]) for prem in p["premises"]]
    assert ("type", "DevAgent") in subs
    assert ("subClassOf", "Agent") in subs


def test_diff_materialized_returns_only_new_triples():
    """边界③：物化 diff 只含推理新增三元组，供 proof 与评测 harness 复用。"""
    e = _engine()
    d = diff_materialized(e.g, e.raw)
    assert isinstance(d, frozenset)
    assert len(d) > 0
    # 断言边不属于新增（已在原始断言图中）
    assert (e.NS.dev_agent, e.NS.has_capability, e.NS.Coding) not in d


def test_proof_construction_fast_enough():
    """边界④：agent_task 体量下 proof 构造在百毫秒量级内。"""
    e = _engine()
    start = time.perf_counter()
    build_proof(e, "dev_agent", "can_execute", "t_login_dev")
    build_proof(e, "t_deploy", "depends_on", "t_req")
    build_proof(e, "dev_agent", "type", "Agent")
    elapsed = time.perf_counter() - start
    assert elapsed < 1.0