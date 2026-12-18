"""管线质量门禁（reasoner/pipeline_gate.py）测试：G1-G4 fail-fast 过闸。

覆盖：
  - 正例：主键陷阱 G1 fail；矛盾公理 G2 fail 且后续 not_run、next=回 S2；
    SHACL 违规 G4 fail 且 violations 透传；现行真模型四闸全过（反例路径）
  - 反例（全绿对照）：agent_task 现行 TBox+ABox → 四闸全过、next=S4、degraded 有 G2 说明
  - 边界：gates=[] 全 skipped；冒烟集空 G3 skipped；Turtle 语法错 G0 fail-fast；
    单闸调试 gates=["G3"]；G2 降级 owlrl 显式标注
"""

import os

from reasoner.engine import ONTO_PATH, OntologyEngine
from reasoner import pipeline_gate

# 主键陷阱草稿（上游 §5.1 G1 关键动机）：数据属性上的 inverse functional 声明
PK_TRAP_TTL = """@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix ex: <http://example.org/o#> .
ex:task_id a owl:DatatypeProperty, owl:InverseFunctionalProperty .
ex:Task a owl:Class .
"""

# 矛盾公理草稿：A ⊑ B ∧ A disjointWith B（无 ABox，G2 纯逻辑矛盾）
CONFLICT_TTL = """@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix ex: <http://example.org/o#> .
ex:CertifiedAgent a owl:Class .
ex:ComplianceTask a owl:Class .
ex:CertifiedAgent rdfs:subClassOf ex:ComplianceTask ;
    owl:disjointWith ex:ComplianceTask .
ex:p a owl:ObjectProperty .
"""

# SHACL 违规素材：现行本体 + 一个缺 requires_capability 的 SimpleTask 个体
BAD_TASK_TTL = """@prefix demo: <http://ontology.localhost/agent-task#> .
demo:t_bad_task a demo:SimpleTask .
"""

# 个体级互斥素材：现行本体（已声明 SimpleTask ⊥ ComplexTask，#66）+ 一个
# 同时属于两个互斥类的个体
BAD_INDIVIDUAL_TTL = """@prefix demo: <http://ontology.localhost/agent-task#> .
demo:t_bad_split a demo:SimpleTask, demo:ComplexTask .
"""


def _current_ttl(with_bad_task: bool = False) -> str:
    """现行 agent_task 真实资产（原始断言图）作为过闸素材。"""
    e = OntologyEngine(ONTO_PATH)
    ttl = e.raw.serialize(format="turtle")
    if with_bad_task:
        ttl += "\n" + BAD_TASK_TTL
    return ttl


# ---------------- 正例 ----------------

def test_g1_pk_trap_fails_with_violation_report():
    """正例①：主键陷阱（数据属性 InverseFunctional）→ G1 fail，违规公理被报告。"""
    r = pipeline_gate.run_gates(PK_TRAP_TTL)
    g1 = r["gate_trace"][0]
    assert r["overall"] == "fail" and r["failed_at"] == "G1_dl_format"
    assert g1["status"] == "fail"
    assert any("InverseFunctional" in v for v in g1["evidence"]["violations"])
    assert "回 S2" in r["next"]
    assert r["gate_trace"][1]["status"] == "not_run"  # fail-fast


# 标准主键写法：owl:hasKey（前端序列化器产出的就是这个形状）。
# 与 PK_TRAP 对照：hasKey 是 OWL 2 DL 合法构造，不触发 G1「主键陷阱」。
HAS_KEY_TTL = """@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix ex: <http://example.org/o#> .
ex:Customer a owl:Class ;
    owl:hasKey ( ex:customer_customerId ) .
ex:customer_customerId a owl:DatatypeProperty .
"""


def test_g1_accepts_owl_has_key():
    """owl:hasKey 是标准主键表达，G1 必须放行（唯一性靠 SHACL / 写入检查）。"""
    r = pipeline_gate.run_gates(HAS_KEY_TTL, gates=["G1"], domain="")
    g1 = r["gate_trace"][0]
    assert g1["status"] == "pass", g1


def test_g1_is_structural_only_and_never_degrades_to_owlready2():
    """#423：G1 只有结构断言版；不再出现「owlready2 判定失败」的永久降级行。"""
    r = pipeline_gate.run_gates(_current_ttl(), gates=["G1"], domain="agent_task")
    g1 = _gate_trace(r, "G1_dl_format")
    assert g1["status"] == "pass", g1
    assert g1["evidence"]["owl_full_check"] == "structural"
    assert not any(str(item).startswith("G1") for item in r["degraded"])


def test_g2_conflict_fails_and_later_gates_not_run():
    """正例②：矛盾公理草稿（⊑ ∧ disjointWith）→ G2 fail、evidence 含矛盾类对、
    G3/G4 标 not_run（fail-fast）、next=回 S2 修公理。"""
    r = pipeline_gate.run_gates(CONFLICT_TTL)
    assert r["overall"] == "fail" and r["failed_at"] == "G2_consistency"
    g2 = r["gate_trace"][1]
    assert g2["status"] == "fail"
    assert any("disjointWith" in c for c in g2["evidence"]["conflicts"])
    assert any("CertifiedAgent" in c for c in g2["evidence"]["conflicts"])
    assert [t["status"] for t in r["gate_trace"][2:]] == ["not_run", "not_run"]
    assert "回 S2" in r["next"]


def test_g2_catches_individual_in_disjoint_classes():
    """正例②续（#66）：个体同时属于互斥类（SimpleTask ∧ ComplexTask）→ G2 fail。

    OWL 2 RL 规则集没有个体级 disjoint 推理（owlrl 不会推出 rdf:type
    owl:Nothing），只查类级子类冲突的话，这类 ABox 冲突永远全绿——
    必须结构直查互斥对两边的类型集。违规个体在错误信息中被点名。
    """
    r = pipeline_gate.run_gates(_current_ttl() + "\n" + BAD_INDIVIDUAL_TTL, gates=["G2"])
    g2 = next(t for t in r["gate_trace"] if t["gate"] == "G2_consistency")
    assert g2["status"] == "fail"
    assert any("t_bad_split" in c and "disjointWith" in c
               for c in g2["evidence"]["conflicts"])


# ---------------- 坏 fixture（#69）：每个闸门都证明过自己会失败 ----------------

def _fixture(name: str) -> str:
    """读取 tests/fixtures/gates/ 下的坏 fixture（Turtle）。"""
    from pathlib import Path

    return (Path(__file__).parent / "fixtures" / "gates" / name).read_text(encoding="utf-8")


def _gate_trace(r, gate: str):
    return next(t for t in r["gate_trace"] if t["gate"] == gate)


def test_bad_fixture_g1_owlfull_reports_keyword():
    """G1 坏 fixture：主键陷阱（数据属性挂 InverseFunctional）→ G1 fail。

    错误信息含可辨认关键词（主键陷阱 / InverseFunctional / OWL-Full）——
    四闸都红时必须能判断是谁在报错，fixture 与关键词一一对应。
    """
    r = pipeline_gate.run_gates(_fixture("bad_owlfull.ttl"), gates=["G1"])
    assert r["failed_at"] == "G1_dl_format"
    g1 = _gate_trace(r, "G1_dl_format")
    assert g1["status"] == "fail"
    text = " ".join(g1["evidence"]["violations"])
    assert "主键陷阱" in text and "InverseFunctional" in text and "OWL-Full" in text


def test_bad_fixture_g2_inconsistent_reports_keyword():
    """G2 坏 fixture：个体同时属于互斥类 → G2 fail，违规个体被点名。"""
    r = pipeline_gate.run_gates(_fixture("bad_inconsistent.ttl"), gates=["G2"])
    assert r["failed_at"] == "G2_consistency"
    g2 = _gate_trace(r, "G2_consistency")
    assert g2["status"] == "fail"
    assert any("disjointWith" in c and "t_bad_split" in c
               for c in g2["evidence"]["conflicts"])


def test_bad_fixture_g3_smoke_reports_keyword():
    """G3 坏 fixture：闭包退化为 1 条依赖 → G3 fail，unmet 点名谓词与期望。"""
    r = pipeline_gate.run_gates(_fixture("bad_smoke.ttl"), gates=["G3"])
    assert r["failed_at"] == "G3_materialize_smoke"
    g3 = _gate_trace(r, "G3_materialize_smoke")
    assert g3["status"] == "fail"
    unmet = " ".join(g3["evidence"]["unmet"])
    assert "required_by" in unmet and "depends_on" in unmet


def test_bad_fixture_g4_shacl_reports_keyword():
    """G4 坏 fixture：Agent 无能力 + 风险 99 → G4 fail，违规逐条点名。

    fixture 内自带 G3 冒烟的最小饱料（required_by ≥ 1、depends_on ≥ 2），
    fail-fast 才能走到 G4，违规精确归因到本闸。
    """
    r = pipeline_gate.run_gates(_fixture("bad_shacl.ttl"))
    assert r["failed_at"] == "G4_shacl_tests"
    g4 = _gate_trace(r, "G4_shacl_tests")
    assert g4["status"] == "fail"
    by = {(v["focus_node"], v["path"]): v["constraint"].lower()
          for v in g4["evidence"]["violations"]}
    assert ("bad_agent", "has_capability") in by
    assert "mincount" in by[("bad_agent", "has_capability")]
    assert ("t_bad_risk", "has_risk_level") in by
    assert "maxinclusive" in by[("t_bad_risk", "has_risk_level")]


def test_fixtures_stop_firing_when_gate_disabled(monkeypatch):
    """验收③·测试本身有效性的反向验证：把 G2 改坏（恒 pass）→
    bad_inconsistent 不再被拦、overall=pass。

    fixture 的红依赖闸门健在：若有人注释掉 G2 的检查，上面的
    test_bad_fixture_g2_* 必然转红——测试与闸门互相咬合，不是摆设。
    """
    monkeypatch.setitem(
        pipeline_gate._CHECKERS, "G2",
        lambda g, domain, degraded: {"gate": "G2_consistency", "status": "pass",
                                     "evidence": {"conflicts": []}},
    )
    r = pipeline_gate.run_gates(_fixture("bad_inconsistent.ttl"), gates=["G2"])
    assert r["overall"] == "pass", "闸门被改坏后坏数据仍被拦，说明反向验证失效"


def test_raw_declares_business_disjoint_with():
    """现行本体（#66）：raw 断言图声明业务类互斥 ≥ 4 对，G2 才有东西可拦。

    此前 raw 里 owl:disjointWith 为 0 条（物化图里的 3 条全是 owlrl 给
    XSD 内建类型补的，与业务无关），G2 的互斥检查对 agent_task 是装饰。
    """
    from rdflib import OWL, RDF

    e = OntologyEngine(ONTO_PATH)
    pairs = [frozenset((s, o)) for s, _, o in e.raw.triples((None, OWL.disjointWith, None))]
    assert len(pairs) >= 4
    # 都是业务类：两端在本体里声明为 owl:Class，且不是 XSD / owl 内建
    builtins = {OWL.Thing, OWL.Nothing, OWL.Class}
    for pair in pairs:
        for cls in pair:
            assert (cls, RDF.type, OWL.Class) in e.raw, f"{cls} 不是本体声明的类"
            assert cls not in builtins


def test_g4_shacl_violation_passthrough():
    """正例③：SHACL 违规草稿（现行本体 + 违规个体）→ G4 fail 且 violations 完整透传。"""
    r = pipeline_gate.run_gates(_current_ttl(with_bad_task=True))
    assert r["overall"] == "fail" and r["failed_at"] == "G4_shacl_tests"
    g4 = r["gate_trace"][3]
    assert g4["status"] == "fail"
    assert g4["evidence"]["conforms"] is False
    focus = {v["focus_node"] for v in g4["evidence"]["violations"]}
    assert "t_bad_task" in focus  # 违规个体被定位
    assert any(v["path"] == "requires_capability" for v in g4["evidence"]["violations"])
    assert "missing_shape_references" not in g4["evidence"]


# ---------------- #643：SHACL 形状引用校验 ----------------

SHAPES_MISSING_CLASS = """@prefix sh: <http://www.w3.org/ns/shacl#> .
@prefix demo: <http://ontology.localhost/agent-task#> .
demo:RiskLevelShape a sh:NodeShape ;
  sh:targetClass demo:TaskX ;
  sh:property [ sh:path demo:has_risk_level ; sh:maxInclusive 5 ] .
"""

SHAPES_MISSING_PROP_AND_CLASS = """@prefix sh: <http://www.w3.org/ns/shacl#> .
@prefix demo: <http://ontology.localhost/agent-task#> .
demo:TaskShape a sh:NodeShape ;
  sh:targetClass demo:Task ;
  sh:property [
    sh:path demo:no_such_prop ;
    sh:minCount 1 ;
    sh:class demo:NoSuchClass ;
  ] .
"""


def _g4_with_shapes(tmp_path, monkeypatch, shapes_text: str) -> dict:
    shapes = tmp_path / "shapes.ttl"
    shapes.write_text(shapes_text, encoding="utf-8")
    monkeypatch.setattr(
        pipeline_gate, "_resolve_shapes", lambda shapes_file, domain: str(shapes),
    )
    r = pipeline_gate.run_gates(_current_ttl(), gates=["G4"], domain="agent_task")
    return next(t for t in r["gate_trace"] if t["gate"] == "G4_shacl_tests")


def test_g4_fails_and_names_missing_target_class(tmp_path, monkeypatch):
    """反例：targetClass 指向未定义类 → G4 fail 并点名缺失的类（不再静默通过）。"""
    g4 = _g4_with_shapes(tmp_path, monkeypatch, SHAPES_MISSING_CLASS)
    assert g4["status"] == "fail"
    refs = g4["evidence"]["missing_shape_references"]
    assert [(x["kind"], x["predicate"], x["reference"]) for x in refs] == [
        ("类", "sh:targetClass", "TaskX"),
    ]
    assert refs[0]["shape"] == "RiskLevelShape"
    assert "未定义" in g4["evidence"]["reason"]


def test_g4_names_missing_shape_path_and_class(tmp_path, monkeypatch):
    """反例：sh:path / sh:class 指向未定义属性 / 类同样被点名。"""
    g4 = _g4_with_shapes(tmp_path, monkeypatch, SHAPES_MISSING_PROP_AND_CLASS)
    assert g4["status"] == "fail"
    refs = g4["evidence"]["missing_shape_references"]
    found = {(x["kind"], x["predicate"], x["reference"]) for x in refs}
    assert ("属性", "sh:path", "no_such_prop") in found
    assert ("类", "sh:class", "NoSuchClass") in found
    # 匿名属性形状的归属回指到 NodeShape 名
    assert all(x["shape"] == "TaskShape" for x in refs)


def test_g4_skips_honestly_for_empty_shapes_file(tmp_path, monkeypatch):
    """边界：空形状文件没有可执行目标形状 → skipped（不是「全部通过」）。"""
    g4 = _g4_with_shapes(tmp_path, monkeypatch, "")
    assert g4["status"] == "skipped"
    assert "如实跳过" in g4["evidence"]["reason"]


def test_g4_skips_honestly_for_property_shapes_without_node_shape(tmp_path, monkeypatch):
    """边界：只有 property shape、无 node shape / target → skipped。"""
    text = """@prefix sh: <http://www.w3.org/ns/shacl#> .
@prefix demo: <http://ontology.localhost/agent-task#> .
demo:SomeProp a sh:PropertyShape ;
  sh:path demo:has_risk_level ;
  sh:minCount 1 .
"""
    g4 = _g4_with_shapes(tmp_path, monkeypatch, text)
    assert g4["status"] == "skipped"
    assert "如实跳过" in g4["evidence"]["reason"]


# ---------------- 反例（全绿对照：真模型过闸） ----------------

def test_current_ontology_passes_all_gates():
    """反例（全绿）：agent_task 现行 TBox+ABox → 四闸全过、next=S4、degraded 含 G2 说明。"""
    r = pipeline_gate.run_gates(_current_ttl())
    assert r["overall"] == "pass" and r["failed_at"] is None
    assert r["next"] == "S4 查询暴露（四道闸门全部通过）"
    assert {t["gate"]: t["status"] for t in r["gate_trace"]} == {
        "G1_dl_format": "pass",
        "G2_consistency": "pass",
        "G3_materialize_smoke": "pass",
        "G4_shacl_tests": "pass",
    }
    # G2 降级路线显式标注（HermiT 未启用，owlrl + 结构检查）
    assert any("G2" in d and ("owlrl" in d or "HermiT" in d) for d in r["degraded"])
    # G3 冒烟断言逐条给出物化计数（can_execute ≥ 1）
    g3 = r["gate_trace"][2]
    assert all(a["ok"] for a in g3["evidence"]["assertions"])


# ---------------- 边界 ----------------

def test_fail_fast_false_runs_later_gates_after_failure():
    """#542：预检要逐闸对比基线，既有的 G2 失败不能把 G4 的新违规藏起来。"""
    ttl = _current_ttl(with_bad_task=True) + "\n" + BAD_INDIVIDUAL_TTL
    r = pipeline_gate.run_gates(ttl, domain="agent_task", fail_fast=False)
    statuses = {t["gate"]: t["status"] for t in r["gate_trace"]}
    assert r["failed_at"] == "G2_consistency"
    assert statuses == {
        "G1_dl_format": "pass",
        "G2_consistency": "fail",
        "G3_materialize_smoke": "pass",
        "G4_shacl_tests": "fail",
    }
    # 默认仍是 fail-fast：同一份素材只跑到第一处失败。
    default = pipeline_gate.run_gates(ttl, domain="agent_task")
    assert [t["status"] for t in default["gate_trace"][2:]] == ["not_run", "not_run"]


def test_empty_gates_list_all_skipped():
    """边界①：gates=[] → 全部闸门 skipped 透传（向后兼容，非假通过）。"""
    r = pipeline_gate.run_gates(_current_ttl(), gates=[])
    statuses = {t["gate"]: t["status"] for t in r["gate_trace"]}
    assert set(statuses.values()) == {"skipped"}
    assert r["overall"] == "pass"  # 无 fail 即整体不做否定，但全部 skipped 如实呈现


def test_g2_degraded_mode_explicitly_marked():
    """边界②：G2 一致性走 owlrl 降级路线 → mode=degraded 显式标注（不冒充 HermiT）。"""
    r = pipeline_gate.run_gates(CONFLICT_TTL, gates=["G2"])
    g2 = next(t for t in r["gate_trace"] if t["gate"] == "G2_consistency")
    assert g2["evidence"]["mode"].startswith("degraded")


def test_g3_skipped_when_smoke_assertions_empty(monkeypatch):
    """边界③：冒烟断言集为空 → G3 skipped 并提示补充断言（非假通过）。"""
    monkeypatch.setattr(pipeline_gate, "_load_smoke", lambda domain: {})
    r = pipeline_gate.run_gates(_current_ttl(), gates=["G3"])
    g3 = next(t for t in r["gate_trace"] if t["gate"] == "G3_materialize_smoke")
    assert g3["status"] == "skipped"
    assert "补充" in g3["evidence"]["reason"]


def test_syntax_error_fails_fast_at_parse():
    """边界④：草稿 Turtle 语法错 → G0 前置解析 fail-fast 带错误信息，闸门全部 not_run。"""
    r = pipeline_gate.run_gates("not a turtle @@@ triple")
    assert r["overall"] == "fail" and r["failed_at"] == "G0_parse"
    assert "语法解析失败" in r["error"]
    assert all(t["status"] == "not_run" for t in r["gate_trace"])


def test_single_gate_debug_mode():
    """边界⑤：gates=['G3'] 单闸调试 → 只跑 G3，其余 skipped。"""
    r = pipeline_gate.run_gates(_current_ttl(), gates=["G3"])
    statuses = {t["gate"]: t["status"] for t in r["gate_trace"]}
    assert statuses["G3_materialize_smoke"] == "pass"
    assert {k: v for k, v in statuses.items() if k != "G3_materialize_smoke"} == {
        "G1_dl_format": "skipped",
        "G2_consistency": "skipped",
        "G4_shacl_tests": "skipped",
    }


# ---------------- P3-1/2：形状文件随领域包走 ----------------

def test_gates_config_uses_domain_sentinel():
    """gates.json 不再写死仓库内路径，而是让 G4 按领域解析。"""
    assert pipeline_gate._load_gates()["G4_shacl_tests"]["shapes_file"] == "@domain"


def test_shapes_resolved_from_domain_package():
    """@domain 哨兵 → 解析到领域包内的形状文件（安装到任意 root 都成立）。"""
    from domains import package_shapes_path

    expected = package_shapes_path("agent_task")
    assert expected and os.path.isfile(expected)
    # 只断言"在领域包的 shapes/ 下"：包在哪由运行态配置决定（仓库 examples/、
    # 运行态 domains/、CI 的临时 root 都合法）
    assert expected.replace("\\", "/").endswith("agent_task/shapes/agent_task.ttl")
    assert pipeline_gate._resolve_shapes("@domain", "agent_task") == expected


def test_shapes_relative_path_still_supported():
    """兼容旧配置：相对路径按仓库根解析（但已不是默认）。"""
    resolved = pipeline_gate._resolve_shapes("pipeline/gates.json", "agent_task")
    assert resolved == os.path.join(pipeline_gate._REPO_ROOT, "pipeline/gates.json")


def test_g4_skips_honestly_when_domain_has_no_shapes():
    """领域没提供形状文件 → G4 如实 skipped，而不是去仓库里捡一个别人的。"""
    r = pipeline_gate.run_gates(_current_ttl(), gates=["G4"], domain="")
    g4 = next(t for t in r["gate_trace"] if t["gate"] == "G4_shacl_tests")
    assert g4["status"] == "skipped"
    assert "如实跳过" in g4["evidence"]["reason"]


def test_inverse_axiom_impact_counts_only_inferred_edges():
    """删除逆属性对 → 只统计会消失的推理边，不把断言边算进去（#117）。"""
    from rdflib import Graph, URIRef

    p = URIRef("http://example.org/o#requires")
    q = URIRef("http://example.org/o#required_by")
    a = URIRef("http://example.org/o#t1")
    b = URIRef("http://example.org/o#t2")
    asserted = Graph()
    asserted.add((a, p, b))
    materialized = Graph()
    materialized += asserted
    materialized.add((b, q, a))       # owlrl 由 inverseOf 派生
    materialized.add((a, p, b))       # 重复断言（不应重复计数）

    impact = pipeline_gate.inverse_axiom_impact(
        materialized, asserted, {frozenset((p, q))},
    )
    assert impact["inferred_triples"] == 1
    assert impact["removed_pairs"] == [{"a": "required_by", "b": "requires"}]
