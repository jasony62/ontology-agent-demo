"""引擎命名空间自动推导测试（v1.4.0 候选）。

背景：OntologyEngine 默认命名空间此前硬编码为 agent-task-ontology#，
导致 /api/ontology/load 加载自定义本体后，短名查询（individuals /
types_of / property_values）解析失败、全部返回空。

本测试验证：默认 NS 现按「xml:base 显式声明 > 图中 IRI 高频前缀 >
DEFAULT_NS 兜底」自动推导，且对默认本体零行为变化。
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from reasoner.engine import OntologyEngine, ONTO_PATH, DEFAULT_NS, resolve_ns, local  # noqa: E402

from _helpers import domain_module, make_adapter, submodule  # noqa: E402

# 带显式 xml:base 的迷你本体（复刻真实领域包的写法：
# xml:base 与实体相对引用 '#Term'，owl:Ontology rdf:about 同 base）
MINI_OWL_WITH_BASE = """<?xml version="1.0"?>
<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
         xmlns:rdfs="http://www.w3.org/2000/01/rdf-schema#"
         xmlns:owl="http://www.w3.org/2002/07/owl#"
         xml:base="http://ontology.localhost/mini-domain">
  <owl:Ontology rdf:about="http://ontology.localhost/mini-domain"/>
  <owl:Class rdf:about="#Operator"/>
  <owl:Class rdf:about="#Vehicle">
    <rdfs:subClassOf rdf:resource="#Device"/>
  </owl:Class>
  <owl:Class rdf:about="#Device"/>
  <owl:NamedIndividual rdf:about="#alice">
    <rdf:type rdf:resource="#Operator"/>
    <rdfs:label>操作员甲</rdfs:label>
  </owl:NamedIndividual>
</rdf:RDF>
"""

# 不带 xml:base 的迷你本体（实体全部使用完整 IRI，rdf:about 无 '# ' 相对引用）
MINI_OWL_FULL_IRI = """<?xml version="1.0"?>
<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
         xmlns:rdfs="http://www.w3.org/2000/01/rdf-schema#"
         xmlns:owl="http://www.w3.org/2002/07/owl#">
  <owl:Class rdf:about="http://ontology.localhost/full-iri-domain#Operator"/>
  <owl:NamedIndividual rdf:about="http://ontology.localhost/full-iri-domain#bob">
    <rdf:type rdf:resource="http://ontology.localhost/full-iri-domain#Operator"/>
  </owl:NamedIndividual>
</rdf:RDF>
"""

# 无 '#' 分隔、纯 '/' 形式 IRI 的迷你本体（RDF 1.1 风格常见写法）
MINI_OWL_SLASH_IRI = """<?xml version="1.0"?>
<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
         xmlns:rdfs="http://www.w3.org/2000/01/rdf-schema#"
         xmlns:owl="http://www.w3.org/2002/07/owl#">
  <owl:Class rdf:about="http://ontology.localhost/slash/Operator"/>
  <owl:NamedIndividual rdf:about="http://ontology.localhost/slash/alice">
    <rdf:type rdf:resource="http://ontology.localhost/slash/Operator"/>
  </owl:NamedIndividual>
</rdf:RDF>
"""


# #433：SHACL 形状带来的 sh: 术语数超过业务 TBox 术语数——旧实现按全图频率
# 会把默认 NS 判成 sh:#，保存时把业务实体写进元词表。
SHACL_HEAVY_TTL = """@prefix ex: <http://example.org/r30#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix sh: <http://www.w3.org/ns/shacl#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .

<http://example.org/r30#> a owl:Ontology .
ex:Contract a owl:Class ; rdfs:label "合同"@zh .
ex:Party a owl:Class ; rdfs:label "当事方"@zh .
ex:hasBuyer a owl:ObjectProperty ; rdfs:range ex:Party .
ex:hasParty a owl:ObjectProperty ; rdfs:range ex:Party .
ex:contract1 a ex:Contract ; ex:hasBuyer ex:party1 .
ex:party1 a ex:Party .
ex:PurchaseContractShape a sh:NodeShape ;
    sh:targetClass ex:Contract ;
    sh:targetClass ex:Party ;
    sh:property [
        sh:path ex:hasBuyer ;
        sh:minCount 1 ;
        sh:maxCount 1 ;
        sh:description "买方"@zh ;
        sh:datatype xsd:string ;
        sh:nodeKind sh:IRI ;
        sh:class ex:Party ;
        sh:qualifiedValueShape [ sh:class ex:Party ] ;
        sh:qualifiedMinCount 1
    ] .
"""

# #433 边界：没有 TBox 声明、只有 SKOS 注解时，频率兜底也不能选 skos:#。
SKOS_HEAVY_TTL = """@prefix ex: <http://example.org/sk#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix skos: <http://www.w3.org/2004/02/skos/core#> .

ex:e1 a ex:Thing ;
    ex:name "甲" ;
    skos:altLabel "别名" ;
    skos:prefLabel "首选名" ;
    skos:definition "定义" ;
    skos:broader ex:e2 ;
    skos:narrower ex:e3 ;
    skos:related ex:e4 ;
    skos:exactMatch ex:e5 ;
    skos:closeMatch ex:e6 ;
    skos:note "注" ;
    skos:scopeNote "范围注" ;
    skos:historyNote "历史注" ;
    skos:editorialNote "编辑注" ;
    skos:changeNote "变更注" .
"""


def _write(tmp_path, content: str, name: str) -> str:
    p = tmp_path / name
    p.write_text(content, encoding="utf-8")
    return str(p)


# ---------- 自动推导（不传 ns） ----------

def test_ns_from_xml_base(tmp_path):
    """xml:base 显式声明优先：推导出 mini-domain NS。"""
    path = _write(tmp_path, MINI_OWL_WITH_BASE, "mini_base.owl")
    engine = OntologyEngine(path)
    assert str(engine.NS) == "http://ontology.localhost/mini-domain#"


def test_ns_from_iri_frequency(tmp_path):
    """无 xml:base 时按图中 IRI 高频前缀推导。"""
    path = _write(tmp_path, MINI_OWL_FULL_IRI, "mini_full.owl")
    engine = OntologyEngine(path)
    assert str(engine.NS) == "http://ontology.localhost/full-iri-domain#"


def test_ns_from_slash_iri(tmp_path):
    """纯 '/' 分隔 IRI（无 '#'）也能推导出正确 NS。"""
    path = _write(tmp_path, MINI_OWL_SLASH_IRI, "mini_slash.owl")
    engine = OntologyEngine(path)
    assert str(engine.NS) == "http://ontology.localhost/slash/"


def test_ns_tie_picks_lexicographically_smallest(tmp_path):
    """频率并列时取字典序最小前缀，避免 set 迭代顺序导致的不确定。"""
    tie_owl = """<?xml version="1.0"?>
<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
         xmlns:owl="http://www.w3.org/2002/07/owl#">
  <owl:Class rdf:about="http://a.example.org#A1"/>
  <owl:Class rdf:about="http://a.example.org#A2"/>
  <owl:Class rdf:about="http://b.example.org#B1"/>
  <owl:Class rdf:about="http://b.example.org#B2"/>
</rdf:RDF>
"""
    path = _write(tmp_path, tie_owl, "mini_tie.owl")
    engine = OntologyEngine(path)
    assert str(engine.NS) == "http://a.example.org#"


def test_ns_prefers_tbox_over_shacl_metadata(tmp_path):
    """#433：SHACL 术语多于业务术语时，默认 NS 仍取业务 TBox 所在前缀。"""
    path = _write(tmp_path, SHACL_HEAVY_TTL, "r30.ttl")
    engine = OntologyEngine(path)
    assert str(engine.NS) == "http://example.org/r30#"
    # 短名查询随 NS 绑定，不会解析到 sh: 命名空间
    assert engine.label("Contract") == "合同"
    assert engine.label("contract1") == "contract1"


def test_ns_frequency_fallback_excludes_skos_metadata(tmp_path):
    """#433 边界：无 TBox 时，频率兜底也不能把 SKOS 注解词表当默认 NS。"""
    path = _write(tmp_path, SKOS_HEAVY_TTL, "skos-heavy.ttl")
    engine = OntologyEngine(path)
    assert str(engine.NS) == "http://example.org/sk#"


def test_ns_defaults_for_upstream_ontology():
    """回归保证：默认本体（agent_task）推导结果与原硬编码一致，零行为变化。"""
    engine = OntologyEngine(ONTO_PATH)
    assert str(engine.NS) == DEFAULT_NS


def test_resolve_ns_excludes_standard_vocabularies(tmp_path):
    """标准词汇（rdf/rdfs/owl）不计入频率统计。"""
    path = _write(tmp_path, MINI_OWL_FULL_IRI, "mini_vocab.owl")
    from rdflib import Graph
    g = Graph()
    g.parse(path, format="xml")
    ns = resolve_ns(path, g)
    assert ns == "http://ontology.localhost/full-iri-domain#"
    assert ns not in {
        "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
        "http://www.w3.org/2000/01/rdf-schema#",
        "http://www.w3.org/2002/07/owl#",
    }


# ---------- 短名查询修复（原缺陷的回归测试） ----------

def test_short_name_queries_work_after_load(tmp_path):
    """修复目标：加载自定义本体后，短名查询随 NS 自动绑定而可用。"""
    path = _write(tmp_path, MINI_OWL_WITH_BASE, "mini_query.owl")
    engine = OntologyEngine(path)
    # 修复前：NS 仍是 agent-task-ontology#，以下全部返回空
    assert engine.individuals("Operator") == ["alice"]
    assert "Operator" in engine.types_of("alice")
    assert engine.label(engine.NS["alice"]) == "操作员甲"


def test_short_name_queries_work_for_slash_iri(tmp_path):
    """修复扩展：'/' 分隔 IRI 的本体，短名查询同样可用。"""
    path = _write(tmp_path, MINI_OWL_SLASH_IRI, "mini_slash_query.owl")
    engine = OntologyEngine(path)
    assert engine.individuals("Operator") == ["alice"]
    assert "Operator" in engine.types_of("alice")


def test_sparql_and_individuals_consistent(tmp_path):
    """短名查询与 SPARQL 全 IRI 查询结论一致。"""
    path = _write(tmp_path, MINI_OWL_WITH_BASE, "mini_consistent.owl")
    engine = OntologyEngine(path)
    via_sparql = engine.query_sparql(
        "SELECT ?i WHERE { ?i a <http://ontology.localhost/mini-domain#Operator> }")
    via_short = engine.individuals("Operator")
    assert sorted(r["i"] for r in via_sparql) == via_short == ["alice"]


# ---------- 显式 ns 参数优先级 ----------

def test_explicit_ns_wins(tmp_path):
    """显式传入 ns 时优先于自动推导（保持既有参数语义）。"""
    path = _write(tmp_path, MINI_OWL_WITH_BASE, "mini_explicit.owl")
    engine = OntologyEngine(path, ns="http://example.org/explicit#")
    assert str(engine.NS) == "http://example.org/explicit#"


# ---------- 领域包协同（NS 兼容层仍可用） ----------

def test_domain_adapter_ns_binding_still_works(tmp_path):
    """领域包唯一工厂的条件绑定（engine.onto_path == ONTO_FILE 时改绑）
    与自动推导互不冲突：自动推导先行给出正确 NS，适配器不再需要改绑。"""
    path = _write(tmp_path, MINI_OWL_WITH_BASE, "mini_domain.owl")
    engine = OntologyEngine(path)
    _d = domain_module()
    # 传入非本领域的引擎：适配器不得改绑其 NS（上游既定行为）
    adapter = make_adapter(_d, engine, _d.DEFAULT_CONFIG)
    assert str(engine.NS) == "http://ontology.localhost/mini-domain#"


# 与 agent_task 语义同构的自定义本体（无 xml:base，走 IRI 高频前缀推导；
# 含 R1 推理所需公理：can_execute 属性链 + required_by 逆属性）
MINI_OWL_AGENT_TASK = """<?xml version="1.0"?>
<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
         xmlns:rdfs="http://www.w3.org/2000/01/rdf-schema#"
         xmlns:owl="http://www.w3.org/2002/07/owl#"
         xmlns="http://ontology.localhost/auto-agent#">
  <owl:Class rdf:about="http://ontology.localhost/auto-agent#Task"/>
  <owl:Class rdf:about="http://ontology.localhost/auto-agent#SimpleTask">
    <rdfs:subClassOf rdf:resource="http://ontology.localhost/auto-agent#Task"/>
  </owl:Class>
  <owl:Class rdf:about="http://ontology.localhost/auto-agent#Agent"/>
  <owl:Class rdf:about="http://ontology.localhost/auto-agent#DevAgent">
    <rdfs:subClassOf rdf:resource="http://ontology.localhost/auto-agent#Agent"/>
  </owl:Class>
  <owl:Class rdf:about="http://ontology.localhost/auto-agent#Capability"/>
  <owl:Class rdf:about="http://ontology.localhost/auto-agent#Coding">
    <rdfs:subClassOf rdf:resource="http://ontology.localhost/auto-agent#Capability"/>
  </owl:Class>
  <owl:ObjectProperty rdf:about="http://ontology.localhost/auto-agent#has_capability"/>
  <owl:ObjectProperty rdf:about="http://ontology.localhost/auto-agent#requires_capability"/>
  <owl:ObjectProperty rdf:about="http://ontology.localhost/auto-agent#required_by">
    <owl:inverseOf rdf:resource="http://ontology.localhost/auto-agent#requires_capability"/>
  </owl:ObjectProperty>
  <owl:ObjectProperty rdf:about="http://ontology.localhost/auto-agent#can_execute">
    <owl:propertyChainAxiom rdf:parseType="Collection">
      <rdf:Description rdf:about="http://ontology.localhost/auto-agent#has_capability"/>
      <rdf:Description rdf:about="http://ontology.localhost/auto-agent#required_by"/>
    </owl:propertyChainAxiom>
  </owl:ObjectProperty>
  <owl:NamedIndividual rdf:about="http://ontology.localhost/auto-agent#t_front">
    <rdf:type rdf:resource="http://ontology.localhost/auto-agent#SimpleTask"/>
    <rdf:type rdf:resource="http://ontology.localhost/auto-agent#Task"/>
    <requires_capability rdf:resource="http://ontology.localhost/auto-agent#Coding"/>
  </owl:NamedIndividual>
  <owl:NamedIndividual rdf:about="http://ontology.localhost/auto-agent#dev_agent">
    <rdf:type rdf:resource="http://ontology.localhost/auto-agent#DevAgent"/>
    <rdf:type rdf:resource="http://ontology.localhost/auto-agent#Agent"/>
    <has_capability rdf:resource="http://ontology.localhost/auto-agent#Coding"/>
  </owl:NamedIndividual>
</rdf:RDF>
"""


def test_adapter_real_query_with_auto_ns(tmp_path):
    """issue #2 第 2 项：适配器在自定义本体 + 自动推导 NS 下执行真实查询，
    而非仅断言 NS 值未被改绑。

    R1 链路在自定义 NS 下完整跑通：has_capability ◦ required_by ⊑ can_execute，
    capability_match 返回匹配 agent；consistency 可运行且无冲突。
    """
    path = _write(tmp_path, MINI_OWL_AGENT_TASK, "mini_auto_adapter.owl")
    engine = OntologyEngine(path)
    assert str(engine.NS) == "http://ontology.localhost/auto-agent#"

    _d = domain_module()

    adapter = make_adapter(_d, engine, _d.DEFAULT_CONFIG)

    # 真实查询 1：capability_match（依赖属性链推理，NS 绑定错误会全空/报错）
    m = adapter.capability_match(engine.NS["t_front"], with_derivation=False)
    agents = [x["agent"] for x in m["matches"]]
    assert agents == ["dev_agent"], agents
    assert m["matches"][0]["shared_capabilities"] == ["Coding"]

    # 真实查询 2：consistency（适配器内部图查询与自动推导 NS 一致）
    c = adapter.consistency(with_derivation=False)
    assert c["conflicts"] == []
    assert local(engine.NS["t_front"]) in [local(t) for t in adapter.tasks()]
