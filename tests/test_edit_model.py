"""在线编辑本体定义（v1.4.0）测试：编辑模型提取 / 保存写回 / 下载。

覆盖：edit-model 提取（类/属性/个体断言）、model_to_rdf round-trip、
save 另存/覆盖两模式、「导入的本体」激活、文件名安全、download 防路径穿越。
"""

import os
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from rdflib import Graph, Literal, Namespace, RDF, RDFS, URIRef
from rdflib.compare import isomorphic

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import api.main as M  # noqa: E402
import reasoner.engine as E  # noqa: E402
from reasoner import pipeline_gate  # noqa: E402

client = TestClient(M.app)

EDIT_MODEL_SAMPLE = {
    "ontologyName": "edited",
    "namespace": "http://example.org/edited#",
    "classes": [
        {"id": "Person", "label": "人员", "parent": None, "description": ""},
        {"id": "Employee", "label": "员工", "parent": "Person", "description": "公司员工"},
    ],
    "objectProps": [
        {"id": "worksFor", "label": "任职于", "domain": "Employee", "range": "Person", "characteristics": []},
    ],
    "dataProps": [
        {"id": "salary", "label": "薪资", "domain": "Employee", "range": "integer"},
    ],
    "individuals": [
        {"id": "alice", "label": "爱丽丝", "types": ["Employee"],
         "assertions": [{"prop": "worksFor", "value": "Person", "isObject": True},
                        {"prop": "salary", "value": "12000", "isObject": False}]},
    ],
}


# ---------- 编辑模型提取 ----------

# #420：SHACL 形状 / SKOS 别名 / subPropertyOf 继承 range 的声明样本
DECLARATIONS_TTL = """@prefix ex: <http://example.org/decl#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix sh: <http://www.w3.org/ns/shacl#> .
@prefix skos: <http://www.w3.org/2004/02/skos/core#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .

<http://example.org/decl#> a owl:Ontology .
ex:Contract a owl:Class ; skos:altLabel "合同"@zh .
ex:Party a owl:Class .
ex:hasParty a owl:ObjectProperty ; rdfs:range ex:Party .
ex:hasBuyer a owl:ObjectProperty ; rdfs:subPropertyOf ex:hasParty ;
    skos:altLabel "甲方"@zh, "甲方"@en, "采购方"@zh, "需方"@zh .
ex:hasSigningDate a owl:DatatypeProperty ; rdfs:range xsd:date ; skos:altLabel "签署日"@zh .
ex:PurchaseContractShape a sh:NodeShape ; sh:targetClass ex:Contract ;
    sh:property [ sh:path ex:hasBuyer ; sh:minCount 1 ] ;
    sh:property [ sh:path ex:hasSigningDate ; sh:minCount 0 ] .
ex:InverseShape a sh:NodeShape ; sh:targetClass ex:Contract ;
    sh:property [ sh:path [ sh:inversePath ex:hasParty ] ; sh:minCount 1 ] .
ex:contract1 a ex:Contract ; skos:altLabel "合同一"@zh .
"""

# #434：多语言 rdfs:label 样本——无改动另存必须保留全部语言变体。
MULTILINGUAL_LABEL_TTL = """@prefix ex: <http://example.org/ls#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .

ex:AlarmEvent a owl:Class ;
    rdfs:label "告警事件"@zh , "AlarmEvent"@en , "Alarm"@en-gb .
ex:hasLevel a owl:DatatypeProperty ;
    rdfs:label "告警级别"@zh , "Level"@en .
ex:e1 a ex:AlarmEvent ;
    rdfs:label "事件一"@zh , "Event One"@en .
ex:OnlyEnglish a owl:Class ; rdfs:label "Only English"@en .
ex:Mixed a owl:Class ; rdfs:label "English"@en , "Plain" .
ex:Typed a owl:Class ; rdfs:label "Typed"^^xsd:string .
"""


# #433：SHACL 形状的术语数超过业务 TBox，导入后默认 NS 不能取成 sh:#。
SHACL_NAMESPACE_TTL = """@prefix ex: <http://example.org/r30#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix sh: <http://www.w3.org/ns/shacl#> .
@prefix skos: <http://www.w3.org/2004/02/skos/core#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .

<http://example.org/r30#> a owl:Ontology .
ex:Contract a owl:Class ; rdfs:label "合同"@zh ; skos:altLabel "契约"@zh , "Agreement"@en .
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


def _label_set(graph, node):
    return set(graph.objects(node, RDFS.label))


# #409：RDF/XML 常见写法——个体用 rdf:Description + 业务类 rdf:type，
# 不显式写 owl:NamedIndividual。编辑器必须与计数 / 图谱同一宽口径。
RDF_DESCRIPTION_OWL = """<?xml version="1.0"?>
<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
         xmlns:owl="http://www.w3.org/2002/07/owl#"
         xmlns:rdfs="http://www.w3.org/2000/01/rdf-schema#">
  <owl:Ontology rdf:about="http://example.org/repro#"/>
  <owl:Class rdf:about="http://example.org/repro#Person"/>
  <rdf:Description rdf:about="http://example.org/repro#alice">
    <rdf:type rdf:resource="http://example.org/repro#Person"/>
    <rdfs:label>Alice</rdfs:label>
  </rdf:Description>
  <rdf:Description rdf:about="http://example.org/repro#bob">
    <rdf:type rdf:resource="http://example.org/repro#Person"/>
    <rdfs:label>Bob</rdfs:label>
  </rdf:Description>
</rdf:RDF>
"""


def test_edit_model_default_structure():
    """默认本体可提取完整编辑模型（类/对象属性/数据属性/个体均非空）。"""
    r = client.get("/api/ontology/edit-model")
    assert r.status_code == 200
    d = r.json()
    assert d["classes"], "默认本体应包含类"
    assert d["objectProps"], "默认本体应包含对象属性"
    assert d["individuals"], "默认本体应包含个体"
    assert d["namespace"].endswith("#")
    ids = {c["id"] for c in d["classes"]}
    assert "Agent" in ids  # 领域核心类
    obj_ids = {p["id"] for p in d["objectProps"]}
    assert "has_capability" in obj_ids


def test_edit_model_class_parent():
    """类层次：至少一个类带直接父类，且父类 id 在类集合内。"""
    d = client.get("/api/ontology/edit-model").json()
    ids = {c["id"] for c in d["classes"]}
    with_parent = [c for c in d["classes"] if c.get("parent")]
    assert with_parent, "默认本体应存在 subClassOf 层次"
    for c in with_parent:
        assert c["parent"] in ids, f"{c['id']} 的父类 {c['parent']} 不在类集合"


def test_edit_model_individual_assertions():
    """个体：dev_agent 带类型断言与对象属性断言。"""
    d = client.get("/api/ontology/edit-model").json()
    by_id = {i["id"]: i for i in d["individuals"]}
    assert "dev_agent" in by_id
    ind = by_id["dev_agent"]
    assert ind["types"], "个体应有类型断言"
    props = {a["prop"] for a in ind["assertions"]}
    assert "has_capability" in props


def test_edit_model_covers_default_business_individuals():
    """默认本体的编辑器个体集合 = 计数 / 图谱同一宽口径（#409 回归护栏）。"""
    d = client.get("/api/ontology/edit-model").json()
    editor_ids = {i["id"] for i in d["individuals"]}
    assert editor_ids == set(M.ENGINE.individual_names())
    assert "dev_agent" in editor_ids


def test_edit_model_includes_rdf_description_individuals(restore_engine):
    """#409：rdf:Description + 业务类 rdf:type 的个体也进编辑器。"""
    r = client.post(
        "/api/ontology/load",
        files={"file": ("repro.owl", RDF_DESCRIPTION_OWL.encode("utf-8"), "application/rdf+xml")},
    )
    assert r.status_code == 200, r.text
    assert r.json()["individuals"] == 2

    d = client.get("/api/ontology/edit-model").json()
    by_id = {i["id"]: i for i in d["individuals"]}
    assert set(by_id) == {"alice", "bob"}
    assert by_id["alice"]["types"] == ["Person"]
    assert by_id["alice"]["label"] == "Alice"
    assert by_id["bob"]["types"] == ["Person"]
    assert by_id["bob"]["label"] == "Bob"
    # 与计数 / 图谱同一口径：不会出现「领域页 2 个、编辑器 0 个」
    assert len(d["individuals"]) == M.ENGINE.individual_count()


def test_edit_model_rdf_description_roundtrip_is_lossless(restore_engine):
    """#409 验收 3：导入 → 另存新本体后，原个体三元组仍在。"""
    assert client.post(
        "/api/ontology/load",
        files={"file": ("repro.owl", RDF_DESCRIPTION_OWL.encode("utf-8"), "application/rdf+xml")},
    ).status_code == 200

    model = client.get("/api/ontology/edit-model").json()
    saved = client.post("/api/ontology/save", json={
        "model": model, "filename": "repro-edited.owl", "mode": "new",
    })
    assert saved.status_code == 200, saved.text

    content = client.get("/api/ontology/source").json()["content"]
    graph = Graph().parse(data=content, format="xml")
    alice = URIRef("http://example.org/repro#alice")
    bob = URIRef("http://example.org/repro#bob")
    person = URIRef("http://example.org/repro#Person")
    assert (alice, RDF.type, person) in graph
    assert (alice, RDFS.label, Literal("Alice")) in graph
    assert (bob, RDF.type, person) in graph
    assert (bob, RDFS.label, Literal("Bob")) in graph

    # 保存后编辑器仍能看到这两个个体
    again = client.get("/api/ontology/edit-model").json()
    assert {"alice", "bob"} <= {i["id"] for i in again["individuals"]}


def test_edit_model_declares_shapes_alt_labels_and_inherited_range(restore_engine):
    """#420 R1/R2/R3：shapes / altLabels / subPropertyOf 回填 range + parent。"""
    r = client.post(
        "/api/ontology/load",
        files={"file": ("decl.ttl", DECLARATIONS_TTL.encode("utf-8"), "text/turtle")},
    )
    assert r.status_code == 200, r.text
    d = client.get("/api/ontology/edit-model").json()

    classes = {c["id"]: c for c in d["classes"]}
    assert classes["Contract"]["altLabels"] == ["合同"]
    assert classes["Party"]["altLabels"] == []

    obj = {p["id"]: p for p in d["objectProps"]}
    assert obj["hasBuyer"]["range"] == "Party"
    assert obj["hasBuyer"]["parent"] == "hasParty"
    assert set(obj["hasBuyer"]["altLabels"]) == {"甲方", "采购方", "需方"}
    assert obj["hasParty"]["range"] == "Party"
    assert obj["hasParty"]["parent"] is None

    data = {p["id"]: p for p in d["dataProps"]}
    assert data["hasSigningDate"]["range"] == "date"
    assert data["hasSigningDate"]["parent"] is None
    assert data["hasSigningDate"]["altLabels"] == ["签署日"]

    individuals = {i["id"]: i for i in d["individuals"]}
    assert individuals["contract1"]["altLabels"] == ["合同一"]
    # 形状不是业务个体（局部过滤，不动全局个体口径）
    assert "PurchaseContractShape" not in individuals
    assert "InverseShape" not in individuals

    shapes = {s["shape"]: s for s in d["shapes"]}
    purchase = shapes["PurchaseContractShape"]
    assert purchase["targetClass"] == "Contract"
    props = {p["path"]: p for p in purchase["properties"]}
    assert props["hasBuyer"]["minCount"] == 1
    assert props["hasBuyer"]["maxCount"] is None
    assert props["hasSigningDate"]["minCount"] == 0
    # sh:path 是 inversePath 表达式 → 跳过，不猜路径
    assert shapes["InverseShape"]["properties"] == []


def test_edit_model_declaration_fields_are_always_present():
    """#420 验收 4：无 SHACL / 别名 / 父属性时，字段仍然恒在。"""
    d = client.get("/api/ontology/edit-model").json()
    assert d["shapes"] == []
    for item in d["classes"] + d["objectProps"] + d["dataProps"] + d["individuals"]:
        assert isinstance(item["altLabels"], list)
    for item in d["objectProps"] + d["dataProps"]:
        assert "parent" in item
    by_id = {p["id"]: p for p in d["objectProps"]}
    assert by_id["has_capability"]["parent"] is None


def test_edit_model_declaration_roundtrip_preserves_shacl_and_skos(restore_engine):
    """#420 验收 6：保存写回不动底图里的 SHACL / SKOS 声明。"""
    assert client.post(
        "/api/ontology/load",
        files={"file": ("decl.ttl", DECLARATIONS_TTL.encode("utf-8"), "text/turtle")},
    ).status_code == 200

    model = client.get("/api/ontology/edit-model").json()
    saved = client.post("/api/ontology/save", json={
        "model": model, "filename": "decl-edited.owl", "mode": "new",
    })
    assert saved.status_code == 200, saved.text

    content = client.get("/api/ontology/source").json()["content"]
    g = Graph().parse(data=content, format="xml")
    sh = Namespace("http://www.w3.org/ns/shacl#")
    skos = Namespace("http://www.w3.org/2004/02/skos/core#")
    ex = Namespace("http://example.org/decl#")

    assert (ex.PurchaseContractShape, RDF.type, sh.NodeShape) in g
    assert (ex.hasBuyer, RDFS.subPropertyOf, ex.hasParty) in g
    assert (ex.hasBuyer, skos.altLabel, Literal("甲方", lang="zh")) in g
    assert any(
        g.value(prop, sh.path) == ex.hasBuyer
        for prop in g.objects(ex.PurchaseContractShape, sh.property)
    )

    again = client.get("/api/ontology/edit-model").json()
    assert {s["shape"] for s in again["shapes"]} >= {"PurchaseContractShape", "InverseShape"}
    buyer = {p["id"]: p for p in again["objectProps"]}["hasBuyer"]
    assert buyer["range"] == "Party" and buyer["parent"] == "hasParty"


def test_edit_model_can_override_inherited_range(restore_engine):
    """继承来的 range 是只读视图；用户显式改成不同值时要写回。"""
    assert client.post(
        "/api/ontology/load",
        files={"file": ("decl.ttl", DECLARATIONS_TTL.encode("utf-8"), "text/turtle")},
    ).status_code == 200

    model = client.get("/api/ontology/edit-model").json()
    buyer = next(p for p in model["objectProps"] if p["id"] == "hasBuyer")
    assert buyer["range"] == "Party" and buyer["parent"] == "hasParty"
    buyer["range"] = "Contract"

    saved = client.post("/api/ontology/save", json={
        "model": model, "filename": "decl-override.owl", "mode": "new",
    })
    assert saved.status_code == 200, saved.text

    again = client.get("/api/ontology/edit-model").json()
    buyer = next(p for p in again["objectProps"] if p["id"] == "hasBuyer")
    assert buyer["range"] == "Contract"
    assert buyer["parent"] is None


def test_edit_model_props_domain_range():
    """对象属性含 domain/range（至少一处为已有类）。"""
    d = client.get("/api/ontology/edit-model").json()
    cls_ids = {c["id"] for c in d["classes"]}
    has_dr = [p for p in d["objectProps"] if p.get("domain") and p.get("range")]
    assert has_dr, "默认本体应存在带 domain/range 的对象属性"
    for p in has_dr:
        assert p["domain"] in cls_ids and p["range"] in cls_ids


# ---------- model_to_rdf round-trip ----------

def test_model_to_rdf_roundtrip():
    """编辑模型 → RDF/XML → 重新解析：预期三元组全部存在。"""
    xml = M.ENGINE.model_to_rdf(EDIT_MODEL_SAMPLE)
    assert "<rdf:RDF" in xml
    g = E.Graph()
    g.parse(data=xml, format="xml")
    ns = "http://example.org/edited#"
    assert (E.URIRef(ns + "Employee"), E.RDFS.subClassOf, E.URIRef(ns + "Person")) in g
    assert (E.URIRef(ns + "Employee"), E.RDF.type, E.OWL.Class) in g
    assert (E.URIRef(ns + "worksFor"), E.RDF.type, E.OWL.ObjectProperty) in g
    assert (E.URIRef(ns + "worksFor"), E.RDFS.domain, E.URIRef(ns + "Employee")) in g
    assert (E.URIRef(ns + "alice"), E.RDF.type, E.URIRef(ns + "Employee")) in g
    assert (E.URIRef(ns + "alice"), E.URIRef(ns + "salary"), E.Literal("12000")) in g
    assert (E.URIRef(ns + "alice"), E.URIRef(ns + "worksFor"), E.URIRef(ns + "Person")) in g


# ---------- 保存（另存 / 覆盖） ----------

def test_save_new_mode(restore_engine):
    """另存：文件落盘 data/workspaces/<id>/、引擎切换、物化刷新、新类生效。"""
    model = client.get("/api/ontology/edit-model").json()
    model["classes"].append({"id": "NewClass", "label": "新类", "parent": None, "description": ""})
    r = client.post("/api/ontology/save", json={
        "model": model, "filename": "my-edited.owl", "mode": "new",
    })
    assert r.status_code == 200
    d = r.json()
    assert d["status"] == "ok"
    assert d["mode"] == "new"
    assert d["path"].endswith("source.owl")
    assert d["workspace_id"]
    assert d["filename"].endswith(".owl")
    assert d["stats"]["triples_after"] >= d["stats"]["triples_before"]
    assert "materialized" in d and d["materialized"]["stats"]["triples_asserted"] > 0
    # 引擎已切换：edit-model 包含新类
    m2 = client.get("/api/ontology/edit-model").json()
    assert any(c["id"] == "NewClass" for c in m2["classes"])
    assert m2["ontologyName"] != "agent_task_ontology"


def test_save_new_activates_imported_domain(restore_engine):
    """另存后激活「导入的本体」：领域专属端点不提供，通用查询照常。"""
    model = client.get("/api/ontology/edit-model").json()
    r = client.post("/api/ontology/save", json={"model": model, "mode": "new"})
    assert r.status_code == 200
    assert client.get("/api/domains").json()["current"] == "imported"
    ont = client.get("/api/domains/current/ontology")
    assert ont.status_code == 400
    assert "未声明能力" in ont.json()["detail"]
    # 通用查询层仍指向新保存的本体
    assert client.get("/api/ontology/materialized").status_code == 200


def test_save_overwrite_keeps_domain(isolated_api):
    """覆盖当前领域本体：引擎仍指向同一文件、领域推理保留。

    在领域副本上跑（P3-5）：overwrite 是真的写盘，写运行态本体意味着
    测试中途失败就留下一个被改过的领域本体——比多复制一份包贵得多。
    """
    client = isolated_api.client
    onto_path = str(isolated_api.manager.current().onto_path)

    model = client.get("/api/ontology/edit-model").json()
    model["classes"][0]["label"] = "改过的类名"
    r = client.post("/api/ontology/save", json={"model": model, "mode": "overwrite"})
    assert r.status_code == 200
    assert r.json()["mode"] == "overwrite"
    assert isolated_api.module.ENGINE.onto_path == onto_path   # 覆盖的是当前领域本体
    ont = client.get("/api/domains/current/ontology")
    assert ont.status_code == 200                              # 领域能力保留
    m2 = client.get("/api/ontology/edit-model").json()
    assert any(c["label"] == "改过的类名" for c in m2["classes"])   # 编辑已生效


def test_save_rejects_empty_class_id(restore_engine):
    """非法编辑模型（空 id 类）→ 400。"""
    model = {"ontologyName": "x", "namespace": "http://example.org/x#",
             "classes": [{"id": "", "label": "无名"}],
             "objectProps": [], "dataProps": [], "individuals": []}
    r = client.post("/api/ontology/save", json={"model": model, "mode": "new"})
    assert r.status_code == 400
    assert "id" in r.json()["detail"] or "不能为空" in r.json()["detail"]


def test_save_filename_sanitized(restore_engine):
    """文件名穿越被阻止：只取 basename；磁盘固定写 source.owl。"""
    model = client.get("/api/ontology/edit-model").json()
    r = client.post("/api/ontology/save", json={
        "model": model, "filename": "../../etc/evil.owl", "mode": "new",
    })
    assert r.status_code == 200
    name = r.json()["filename"]
    assert ".." not in name and "/" not in name and name.endswith(".owl")
    assert r.json()["path"].endswith("source.owl")


# ---------- 下载（防路径穿越） ----------

def test_download_saved_file(restore_engine):
    """保存后可按 workspace_id 下载落盘 OWL 文件（#149）。"""
    model = client.get("/api/ontology/edit-model").json()
    r = client.post("/api/ontology/save", json={"model": model, "mode": "new"})
    assert r.status_code == 200
    workspace_id = r.json()["workspace_id"]
    dl = client.get(f"/api/ontology/download?workspace_id={workspace_id}")
    assert dl.status_code == 200
    assert "<rdf:RDF" in dl.text


def test_download_missing_file():
    r = client.get("/api/ontology/download?name=nope.owl")
    assert r.status_code == 404


def test_download_path_traversal():
    """路径穿越被拒绝：basename 化后文件不存在 → 404。"""
    r = client.get("/api/ontology/download?name=../../etc/passwd")
    assert r.status_code == 404


# ---------- issue 修复回归（2026-10-27 走查报告） ----------

def test_source_missing_file_returns_404(monkeypatch):
    """#19：本体文件缺失时 /api/ontology/source 返回 404 结构化中文，而非裸 500。"""
    import reasoner.engine as engine_mod

    class _FakeEngine:
        onto_path = "/tmp/definitely-not-exists.owl"

        def source_xml(self):
            raise FileNotFoundError()

    monkeypatch.setattr(M, "ENGINE", _FakeEngine())
    r = client.get("/api/ontology/source")
    assert r.status_code == 404
    assert "当前本体文件不存在" in r.json()["detail"]


def test_status_mode_default():
    """#20：默认本体时 status.mode = default（领域推理可用）。"""
    r = client.get("/api/ontology/status")
    assert r.status_code == 200
    assert r.json()["mode"] == "default"


def test_status_mode_imported_after_save_new(restore_engine):
    """#119：另存新本体后 status.mode = imported，前端据此显示「导入的本体」。"""
    model = client.get("/api/ontology/edit-model").json()
    r = client.post("/api/ontology/save", json={"model": model, "mode": "new"})
    assert r.status_code == 200
    st = client.get("/api/ontology/status")
    assert st.status_code == 200
    assert st.json()["mode"] == "imported"


# ---------- #108：无损往返 + 写盘前备份 ----------

@pytest.fixture(autouse=True)
def _backup_in_tmp(tmp_path, monkeypatch):
    """本模块的保存用例都别往仓库 backups/ 里堆文件。"""
    monkeypatch.setattr(M, "BACKUP_DIR", tmp_path / "backups")


# issue 的验收对象是随仓库分发的示例本体，不随运行态默认领域变化
AGENT_TASK_ONTO = (
    Path(__file__).resolve().parent.parent / "examples" / "agent_task" / "agent_task_ontology.owl"
)


MINI_ONTO = """<?xml version="1.0"?>
<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
         xmlns:rdfs="http://www.w3.org/2000/01/rdf-schema#"
         xmlns:owl="http://www.w3.org/2002/07/owl#"
         xmlns:xsd="http://www.w3.org/2001/XMLSchema#"
         xml:base="http://mini.local/onto"
         xmlns="http://mini.local/onto#">
  <owl:Ontology rdf:about="http://mini.local/onto"/>
  <owl:Class rdf:about="#A">
    <rdfs:label rdf:datatype="http://www.w3.org/2001/XMLSchema#string">A 类</rdfs:label>
  </owl:Class>
  <owl:Class rdf:about="#B">
    <rdfs:subClassOf rdf:resource="#A"/>
    <owl:disjointWith rdf:resource="#C"/>
  </owl:Class>
  <owl:Class rdf:about="#C"/>
  <owl:ObjectProperty rdf:about="#p">
    <rdfs:domain rdf:resource="#A"/>
    <rdfs:range rdf:resource="#B"/>
    <owl:inverseOf rdf:resource="#q"/>
    <rdfs:comment rdf:datatype="http://www.w3.org/2001/XMLSchema#string">p 的注释</rdfs:comment>
  </owl:ObjectProperty>
  <owl:ObjectProperty rdf:about="#q"/>
  <owl:DatatypeProperty rdf:about="#age">
    <rdfs:domain rdf:resource="#A"/>
    <rdfs:range rdf:resource="http://www.w3.org/2001/XMLSchema#integer"/>
  </owl:DatatypeProperty>
  <owl:NamedIndividual rdf:about="#x">
    <rdf:type rdf:resource="#B"/>
    <p rdf:resource="#y"/>
    <age rdf:datatype="http://www.w3.org/2001/XMLSchema#integer">30</age>
    <rdfs:comment rdf:datatype="http://www.w3.org/2001/XMLSchema#string">个体注释</rdfs:comment>
  </owl:NamedIndividual>
  <owl:NamedIndividual rdf:about="#y">
    <rdf:type rdf:resource="#B"/>
  </owl:NamedIndividual>
</rdf:RDF>
"""


def test_model_to_rdf_lossless_roundtrip(tmp_path):
    """#108：打开后什么都不改直接保存，断言 / 公理 / 注释 / 物化统计全部不变。"""
    eng = E.OntologyEngine(str(AGENT_TASK_ONTO))
    xml = eng.model_to_rdf(eng.edit_model())
    g2 = E.Graph()
    g2.parse(data=xml, format="xml")

    assert len(g2) == len(eng.raw), "断言三元组数应逐条不变"
    for name, pred, count in (
        ("owl:disjointWith", E.OWL.disjointWith, 8),
        ("owl:inverseOf", E.OWL.inverseOf, 1),
        ("owl:equivalentClass", E.OWL.equivalentClass, 2),
    ):
        assert len(list(eng.raw.triples((None, pred, None)))) == count
        assert len(list(g2.triples((None, pred, None)))) == count, f"{name} 在往返后丢失"

    # 属性 / 类 / 个体的注释逐条保留（字面量连同 datatype 一起比较）
    assert set(g2.triples((None, E.RDFS.comment, None))) == \
        set(eng.raw.triples((None, E.RDFS.comment, None)))
    # 本体头保留
    assert len(list(g2.triples((None, E.RDF.type, E.OWL.Ontology)))) == 1
    # 显式 xsd:string 字面量没有被降级成裸字面量（「变形」会破坏逐条比对）
    assert any(o.datatype is not None for o in g2.objects(None, E.RDFS.label))

    rt = tmp_path / "roundtrip.owl"
    rt.write_text(xml, encoding="utf-8")
    reloaded = E.OntologyEngine(str(rt))
    assert reloaded.materialized()["stats"] == eng.materialized()["stats"]
    # 验收 #1：required_by 的推理边仍是 8 条
    assert len(list(reloaded.g.subject_objects(eng.NS["required_by"]))) == 8


def test_model_to_rdf_lossless_on_foreign_ontology(tmp_path):
    """最小非 agent_task 本体：无匿名节点，可以逐条相等比较（防测试只对当前领域成立）。"""
    src = tmp_path / "mini.owl"
    src.write_text(MINI_ONTO, encoding="utf-8")
    eng = E.OntologyEngine(str(src))
    xml = eng.model_to_rdf(eng.edit_model())
    g2 = E.Graph()
    g2.parse(data=xml, format="xml")

    assert set(g2) == set(eng.raw)
    ns = "http://mini.local/onto#"
    assert (E.URIRef(ns + "B"), E.OWL.disjointWith, E.URIRef(ns + "C")) in g2
    assert (E.URIRef(ns + "p"), E.RDFS.comment,
            E.Literal("p 的注释", datatype=E.URIRef("http://www.w3.org/2001/XMLSchema#string"))) in g2
    # 原本没有 label 的实体不会凭空长出 label（编辑模型 label 留空即不写）
    assert not list(g2.objects(E.URIRef(ns + "C"), E.RDFS.label))


def test_edit_model_exposes_all_label_variants(tmp_path):
    """#434：edit_model 的单值 label 之外，labels 给出全量语言变体。"""
    src = tmp_path / "labels.ttl"
    src.write_text(MULTILINGUAL_LABEL_TTL, encoding="utf-8")
    eng = E.OntologyEngine(str(src))
    model = eng.edit_model()

    classes = {c["id"]: c for c in model["classes"]}
    assert classes["AlarmEvent"]["label"] == "告警事件"
    assert classes["AlarmEvent"]["labels"] == [
        {"value": "AlarmEvent", "lang": "en"},
        {"value": "Alarm", "lang": "en-gb"},
        {"value": "告警事件", "lang": "zh"},
    ]
    assert classes["Mixed"]["labels"] == [
        {"value": "Plain", "lang": None},
        {"value": "English", "lang": "en"},
    ]
    assert classes["Typed"]["labels"] == [
        {"value": "Typed", "lang": None, "datatype": "http://www.w3.org/2001/XMLSchema#string"},
    ]
    assert {p["id"]: p for p in model["dataProps"]}["hasLevel"]["labels"] == [
        {"value": "Level", "lang": "en"},
        {"value": "告警级别", "lang": "zh"},
    ]
    assert {i["id"]: i for i in model["individuals"]}["e1"]["labels"] == [
        {"value": "Event One", "lang": "en"},
        {"value": "事件一", "lang": "zh"},
    ]


def test_model_to_rdf_preserves_all_label_variants_when_unchanged(tmp_path):
    """#434 验收 1/3：无改动另存逐条保留双语 / 三语 / 单语 / 无语言 / datatype。"""
    src = tmp_path / "labels.ttl"
    src.write_text(MULTILINGUAL_LABEL_TTL, encoding="utf-8")
    eng = E.OntologyEngine(str(src))
    xml = eng.model_to_rdf(eng.edit_model())
    g2 = E.Graph()
    g2.parse(data=xml, format="xml")

    ns = "http://example.org/ls#"
    for name in ("AlarmEvent", "hasLevel", "e1", "OnlyEnglish", "Mixed", "Typed"):
        node = E.URIRef(ns + name)
        assert _label_set(g2, node) == _label_set(eng.raw, node), name


def test_model_to_rdf_foreign_namespace_keeps_label_variants(tmp_path):
    """#434：另存为另一个命名空间时，labels 仍携带全部语言变体。"""
    src = tmp_path / "labels.ttl"
    src.write_text(MULTILINGUAL_LABEL_TTL, encoding="utf-8")
    eng = E.OntologyEngine(str(src))
    model = eng.edit_model()
    model["namespace"] = "http://example.org/new#"

    g2 = E.Graph()
    g2.parse(data=eng.model_to_rdf(model), format="xml")
    node = E.URIRef("http://example.org/new#AlarmEvent")
    assert _label_set(g2, node) == {
        E.Literal("告警事件", lang="zh"),
        E.Literal("AlarmEvent", lang="en"),
        E.Literal("Alarm", lang="en-gb"),
    }


def test_model_to_rdf_changing_zh_keeps_other_languages(tmp_path):
    """#434 验收 2：只改 @zh 时，@en / en-gb 原样保留。"""
    src = tmp_path / "labels.ttl"
    src.write_text(MULTILINGUAL_LABEL_TTL, encoding="utf-8")
    eng = E.OntologyEngine(str(src))
    model = eng.edit_model()
    for cls in model["classes"]:
        if cls["id"] == "AlarmEvent":
            cls["label"] = "告警事件（改）"

    g2 = E.Graph()
    g2.parse(data=eng.model_to_rdf(model), format="xml")
    node = E.URIRef("http://example.org/ls#AlarmEvent")
    assert _label_set(g2, node) == {
        E.Literal("告警事件（改）", lang="zh"),
        E.Literal("AlarmEvent", lang="en"),
        E.Literal("Alarm", lang="en-gb"),
    }


def test_import_shacl_heavy_keeps_business_namespace(restore_engine):
    """#433：SHACL 术语多于业务术语时，namespace / 保存都落在业务前缀。"""
    assert client.post(
        "/api/ontology/load",
        files={"file": ("r30.ttl", SHACL_NAMESPACE_TTL.encode("utf-8"), "text/turtle")},
    ).status_code == 200

    model = client.get("/api/ontology/edit-model").json()
    assert model["namespace"] == "http://example.org/r30#"
    saved = client.post("/api/ontology/save", json={
        "model": model, "filename": "r30-saved.owl", "mode": "new",
    })
    assert saved.status_code == 200, saved.text

    content = client.get("/api/ontology/source").json()["content"]
    graph = Graph().parse(data=content, format="xml")
    ex = Namespace("http://example.org/r30#")
    sh = Namespace("http://www.w3.org/ns/shacl#")

    # 业务类 / 属性仍在 ex:，没有被迁进 sh:
    assert (ex.Contract, RDF.type, E.OWL.Class) in graph
    assert (ex.hasBuyer, RDF.type, E.OWL.ObjectProperty) in graph
    assert not list(graph.triples((sh.Contract, None, None)))
    assert not list(graph.triples((sh.hasBuyer, None, None)))
    # 原 SKOS 别名与 SHACL 声明原样保留
    assert (ex.Contract, E.SKOS.altLabel, Literal("契约", lang="zh")) in graph
    assert (ex.Contract, E.SKOS.altLabel, Literal("Agreement", lang="en")) in graph
    assert (ex.PurchaseContractShape, RDF.type, sh.NodeShape) in graph
    assert (ex.PurchaseContractShape, sh.targetClass, ex.Contract) in graph


def test_import_multilingual_labels_save_is_lossless(restore_engine):
    """#434 验收 1：真实 HTTP load → 不修改 → save，保存文件保留全部语言。"""
    assert client.post(
        "/api/ontology/load",
        files={"file": ("labels.ttl", MULTILINGUAL_LABEL_TTL.encode("utf-8"), "text/turtle")},
    ).status_code == 200

    model = client.get("/api/ontology/edit-model").json()
    assert model["namespace"] == "http://example.org/ls#"
    saved = client.post("/api/ontology/save", json={
        "model": model, "filename": "labels-saved.owl", "mode": "new",
    })
    assert saved.status_code == 200, saved.text

    content = client.get("/api/ontology/source").json()["content"]
    graph = Graph().parse(data=content, format="xml")
    ns = "http://example.org/ls#"
    assert _label_set(graph, URIRef(ns + "AlarmEvent")) == {
        Literal("告警事件", lang="zh"),
        Literal("AlarmEvent", lang="en"),
        Literal("Alarm", lang="en-gb"),
    }
    assert _label_set(graph, URIRef(ns + "hasLevel")) == {
        Literal("告警级别", lang="zh"),
        Literal("Level", lang="en"),
    }
    assert _label_set(graph, URIRef(ns + "e1")) == {
        Literal("事件一", lang="zh"),
        Literal("Event One", lang="en"),
    }
    assert _label_set(graph, URIRef(ns + "Mixed")) == {
        Literal("English", lang="en"),
        Literal("Plain"),
    }


def test_import_multilingual_labels_edit_zh_keeps_en(restore_engine):
    """#434 验收 2：真实 HTTP 只改 @zh，@en / en-gb 不丢。"""
    assert client.post(
        "/api/ontology/load",
        files={"file": ("labels.ttl", MULTILINGUAL_LABEL_TTL.encode("utf-8"), "text/turtle")},
    ).status_code == 200

    model = client.get("/api/ontology/edit-model").json()
    for cls in model["classes"]:
        if cls["id"] == "AlarmEvent":
            cls["label"] = "告警事件（改）"
    assert client.post("/api/ontology/save", json={
        "model": model, "filename": "labels-edited.owl", "mode": "new",
    }).status_code == 200

    content = client.get("/api/ontology/source").json()["content"]
    graph = Graph().parse(data=content, format="xml")
    node = URIRef("http://example.org/ls#AlarmEvent")
    assert _label_set(graph, node) == {
        Literal("告警事件（改）", lang="zh"),
        Literal("AlarmEvent", lang="en"),
        Literal("Alarm", lang="en-gb"),
    }


def test_model_to_rdf_foreign_namespace_starts_empty():
    """另存为另一个命名空间的新本体时，不继承当前断言图。"""
    xml = M.ENGINE.model_to_rdf(EDIT_MODEL_SAMPLE)
    g = E.Graph()
    g.parse(data=xml, format="xml")
    assert not any("agent-task" in str(s) for s, _, _ in g)


def test_model_to_rdf_removes_deleted_entities(tmp_path):
    """表单里删掉的实体不会因为「合并底图」在保存后复活。"""
    src = tmp_path / "mini.owl"
    src.write_text(MINI_ONTO, encoding="utf-8")
    eng = E.OntologyEngine(str(src))
    model = eng.edit_model()
    model["classes"] = [c for c in model["classes"] if c["id"] != "C"]

    g = E.Graph()
    g.parse(data=eng.model_to_rdf(model), format="xml")
    ns = "http://mini.local/onto#"
    assert not list(g.triples((E.URIRef(ns + "C"), None, None)))
    assert (E.URIRef(ns + "B"), E.RDF.type, E.OWL.Class) in g


def test_model_to_rdf_applies_edits(tmp_path):
    """合并底图不等于「只读」：表单里改过的值要真正生效。"""
    src = tmp_path / "mini.owl"
    src.write_text(MINI_ONTO, encoding="utf-8")
    eng = E.OntologyEngine(str(src))
    model = eng.edit_model()
    model["classes"] = [
        dict(c, label="B 类（改）") if c["id"] == "B" else c for c in model["classes"]
    ]
    for ind in model["individuals"]:
        if ind["id"] == "x":
            ind["assertions"] = [
                dict(a, value="31") if a["prop"] == "age" else a for a in ind["assertions"]
            ]

    g = E.Graph()
    g.parse(data=eng.model_to_rdf(model), format="xml")
    ns = "http://mini.local/onto#"
    assert E.Literal("B 类（改）") in set(g.objects(E.URIRef(ns + "B"), E.RDFS.label))
    values = {str(o) for o in g.objects(E.URIRef(ns + "x"), E.URIRef(ns + "age"))}
    assert values == {"31"}


def test_save_overwrite_unchanged_is_lossless(isolated_api):
    """验收 #1：领域本体不改直接覆盖保存，重推理结果与保存前完全一致。"""
    client = isolated_api.client
    before = isolated_api.manager.current().engine.materialized()["stats"]

    model = client.get("/api/ontology/edit-model").json()
    r = client.post("/api/ontology/save", json={"model": model, "mode": "overwrite"})
    assert r.status_code == 200
    assert r.json()["backup"], "覆盖保存应留下备份路径"

    eng = isolated_api.manager.current().engine
    assert eng.materialized()["stats"] == before
    assert len(list(eng.g.subject_objects(eng.NS["required_by"]))) == 8


def test_save_overwrite_creates_backup(isolated_api, tmp_path):
    """写盘前备份：backups/<timestamp>/<原文件名> 与原文件逐字节一致。"""
    client = isolated_api.client
    onto_path = Path(isolated_api.manager.current().onto_path)
    before = onto_path.read_bytes()

    model = client.get("/api/ontology/edit-model").json()
    model["classes"][0]["label"] = "改过的类名"
    r = client.post("/api/ontology/save", json={"model": model, "mode": "overwrite"})
    assert r.status_code == 200

    backups = list((tmp_path / "backups").glob("*/*.owl"))
    assert len(backups) == 1
    assert backups[0].read_bytes() == before
    assert Path(r.json()["backup"]) == backups[0]


def test_save_overwrite_restores_backup_on_rebuild_failure(isolated_api, monkeypatch, tmp_path):
    """重建失败：从备份恢复原文件，而不是删掉唯一副本。"""
    client = isolated_api.client
    onto_path = Path(isolated_api.manager.current().onto_path)
    before = onto_path.read_bytes()

    def boom(*args, **kwargs):
        raise RuntimeError("重建失败（模拟）")

    monkeypatch.setattr(M, "engine_for_domain", boom)
    model = client.get("/api/ontology/edit-model").json()
    model["classes"][0]["label"] = "改坏"
    r = client.post("/api/ontology/save", json={"model": model, "mode": "overwrite"})

    assert r.status_code == 400
    assert "从备份恢复" in r.json()["detail"]
    assert onto_path.read_bytes() == before
    backups = list((tmp_path / "backups").glob("*/*.owl"))
    assert len(backups) == 1 and backups[0].read_bytes() == before


def test_backup_retention_keeps_recent(tmp_path, monkeypatch):
    """备份只保留最近 N 份，且不碰 backups/domains 这类非时间戳目录。"""
    monkeypatch.setattr(M, "BACKUP_KEEP", 3)
    (tmp_path / "backups" / "domains").mkdir(parents=True)
    target = tmp_path / "onto.owl"
    target.write_text("<rdf:RDF/>", encoding="utf-8")

    for _ in range(5):
        assert M._backup_ontology(target) is not None

    stamps = sorted(p.name for p in (tmp_path / "backups").iterdir()
                    if p.is_dir() and M._BACKUP_STAMP.match(p.name))
    assert len(stamps) == 3
    assert (tmp_path / "backups" / "domains").is_dir()


# ---------- #112：disjointWith 可见 / 可改 / 冲突可视 ----------

BNODE_DISJOINT_TTL = """@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix ex: <http://example.org/bnode#> .

ex:A a owl:Class .
ex:B a owl:Class ;
    owl:disjointWith ex:A, [ a owl:Class ] .
"""


def test_edit_model_exposes_named_disjoints():
    """编辑模型新增 disjoints：只收具名对，按方向逐条保留（#112）。"""
    d = client.get("/api/ontology/edit-model").json()
    pairs = {(x["a"], x["b"]) for x in d["disjoints"]}
    # 本体里 Agent / Capability / Task 是双向声明，必须原样保留两个方向
    assert ("Agent", "Capability") in pairs
    assert ("Capability", "Agent") in pairs
    assert len(d["disjoints"]) == 8, "应由底图的 8 条具名互斥三元组逐条提取"


def test_model_to_rdf_disjoints_roundtrip_isomorphic():
    """不改 disjoints 直接保存：整图与断言图同构（BNode 树一并保留）。"""
    eng = E.OntologyEngine(str(AGENT_TASK_ONTO))
    g2 = E.Graph()
    g2.parse(data=eng.model_to_rdf(eng.edit_model()), format="xml")
    assert isomorphic(eng.raw, g2)


def test_model_to_rdf_replaces_only_named_disjoint_pairs(tmp_path):
    """改互斥只覆盖 owl:disjointWith 的具名对；其余公理一条不少（#112 验收）。"""
    eng = E.OntologyEngine(str(AGENT_TASK_ONTO))
    model = eng.edit_model()
    model["disjoints"] = [
        p for p in model["disjoints"]
        if {p["a"], p["b"]} != {"Agent", "Capability"}
    ]
    model["disjoints"].append({"a": "DevAgent", "b": "Agent"})

    g2 = E.Graph()
    g2.parse(data=eng.model_to_rdf(model), format="xml")
    ns = str(eng.NS)
    assert (E.URIRef(ns + "DevAgent"), E.OWL.disjointWith, E.URIRef(ns + "Agent")) in g2
    assert not list(g2.triples((E.URIRef(ns + "Agent"), E.OWL.disjointWith,
                                E.URIRef(ns + "Capability"))))
    assert not list(g2.triples((E.URIRef(ns + "Capability"), E.OWL.disjointWith,
                                E.URIRef(ns + "Agent"))))
    assert len(list(g2.triples((None, E.OWL.disjointWith, None)))) == 7
    # 未被本次编辑触及的公理 / 注释保持原样
    assert len(list(g2.triples((None, E.OWL.inverseOf, None)))) == 1
    assert len(list(g2.triples((None, E.OWL.equivalentClass, None)))) == 2
    assert set(g2.triples((None, E.RDFS.comment, None))) == \
        set(eng.raw.triples((None, E.RDFS.comment, None)))


def test_model_to_rdf_preserves_bnode_disjoint_axioms(tmp_path):
    """BNode 参与的匿名互斥公理不建模，显式清空具名对时也必须保留。"""
    src = tmp_path / "bnode.owl"
    seeded = E.Graph()
    seeded.parse(data=BNODE_DISJOINT_TTL, format="turtle")
    src.write_text(seeded.serialize(format="xml"), encoding="utf-8")
    eng = E.OntologyEngine(str(src))
    model = eng.edit_model()
    assert model["disjoints"] == [{"a": "B", "b": "A"}]

    model["disjoints"] = []
    g2 = E.Graph()
    g2.parse(data=eng.model_to_rdf(model), format="xml")
    triples = list(g2.triples((None, E.OWL.disjointWith, None)))
    assert len(triples) == 1, "具名对被清空，匿名互斥公理应保留"
    assert isinstance(triples[0][2], E.BNode)


def test_model_to_rdf_prunes_disjoints_when_class_deleted():
    """删除类时一并裁掉以它为端点的互斥公理，并留下可提示的痕迹。"""
    eng = E.OntologyEngine(str(AGENT_TASK_ONTO))
    model = eng.edit_model()
    model["classes"] = [c for c in model["classes"] if c["id"] != "TestAgent"]
    # 故意保留陈旧 disjoints，模拟客户端没有同步清理
    assert any({p["a"], p["b"]} == {"DevAgent", "TestAgent"} for p in model["disjoints"])

    g2 = E.Graph()
    g2.parse(data=eng.model_to_rdf(model), format="xml")
    ns = str(eng.NS)
    assert not list(g2.triples((E.URIRef(ns + "TestAgent"), None, None)))
    assert not list(g2.triples((None, E.OWL.disjointWith, E.URIRef(ns + "TestAgent"))))
    assert eng.last_dropped_axioms == [
        {"predicate": "owl:disjointWith", "a": "DevAgent", "b": "TestAgent"},
    ]


def test_model_to_rdf_rejects_self_disjoint():
    eng = E.OntologyEngine(str(AGENT_TASK_ONTO))
    model = eng.edit_model()
    model["disjoints"].append({"a": "Agent", "b": "Agent"})
    with pytest.raises(ValueError, match="同一个类"):
        eng.model_to_rdf(model)


def _g2_of(xml: str) -> dict:
    g = E.Graph()
    g.parse(data=xml, format="xml")
    report = pipeline_gate.run_gates(
        g.serialize(format="turtle"), gates=["G2"], domain="",
    )
    return next(t for t in report["gate_trace"] if t["gate"] == "G2_consistency")


def test_gate_reports_named_class_conflict_after_adding_disjoint():
    """加一对互斥 → 保存后 G2 报出具名冲突（含两个类名），删掉后冲突消失。"""
    eng = E.OntologyEngine(str(AGENT_TASK_ONTO))
    model = eng.edit_model()
    # 用「子类 ⊑ 父类」的互斥对：JuniorDevAgent ⊑ Agent（经物化间接推出）
    model["disjoints"].append({"a": "JuniorDevAgent", "b": "Agent"})

    g2 = _g2_of(eng.model_to_rdf(model))
    assert g2["status"] == "fail"
    conflict = next(c for c in g2["evidence"]["conflicts"] if "disjointWith" in c)
    assert "JuniorDevAgent" in conflict and "Agent" in conflict

    # 撤回该改动 → 同一个闸门不再报告
    model["disjoints"] = [p for p in model["disjoints"]
                          if {p["a"], p["b"]} != {"JuniorDevAgent", "Agent"}]
    g2_after = _g2_of(eng.model_to_rdf(model))
    assert g2_after["status"] == "pass", g2_after["evidence"]


def test_gate_reports_named_individual_conflict_for_disjoint_pair():
    """用户视角示例：Agent / Capability 互斥，但 dev_agent 同时是两者。"""
    eng = E.OntologyEngine(str(AGENT_TASK_ONTO))
    model = eng.edit_model()
    for ind in model["individuals"]:
        if ind["id"] == "dev_agent":
            ind["types"].append("Capability")

    g2 = _g2_of(eng.model_to_rdf(model))
    assert g2["status"] == "fail"
    conflict = next(c for c in g2["evidence"]["conflicts"] if "dev_agent" in c)
    assert "Agent" in conflict and "Capability" in conflict


def test_save_reports_dropped_axioms(isolated_api):
    """保存回执带 dropped_axioms：删除类后前端可提示裁掉了几条公理（#112）。"""
    client = isolated_api.client
    model = client.get("/api/ontology/edit-model").json()
    model["classes"] = [c for c in model["classes"] if c["id"] != "TestAgent"]

    r = client.post("/api/ontology/save", json={"model": model, "mode": "overwrite"})
    assert r.status_code == 200, r.text
    assert r.json()["dropped_axioms"] == [
        {"predicate": "owl:disjointWith", "a": "DevAgent", "b": "TestAgent"},
    ]


# ---------- #117 阶段 2：inverseOf 可编辑 ----------

def test_edit_model_reports_logical_inverse_pairs():
    """两向声明合并成一条逻辑公理：两个属性彼此指向，不重复成两条。"""
    d = client.get("/api/ontology/edit-model").json()
    props = {p["id"]: p for p in d["objectProps"]}
    assert props["requires_capability"]["inverseOf"] == "required_by"
    assert props["required_by"]["inverseOf"] == "requires_capability"
    # 只有一对逻�辑逆属性（不是两条独立声明）
    pairs = {
        frozenset((p["id"], p["inverseOf"]))
        for p in d["objectProps"] if p.get("inverseOf")
    }
    assert pairs == {frozenset(("requires_capability", "required_by"))}


def test_model_to_rdf_canonicalizes_double_inverse_to_one_direction():
    """存量双写 → 写回单写；required_by 的 8 条推理边不变。"""
    eng = E.OntologyEngine(str(AGENT_TASK_ONTO))
    ns = eng.NS
    eng.raw.add((ns["required_by"], E.OWL.inverseOf, ns["requires_capability"]))
    assert len(list(eng.raw.triples((None, E.OWL.inverseOf, None)))) == 2

    xml = eng.model_to_rdf(eng.edit_model())
    g2 = E.Graph()
    g2.parse(data=xml, format="xml")
    assert len(list(g2.triples((None, E.OWL.inverseOf, None)))) == 1
    reloaded = E.OntologyEngine(str(_write_xml(g2)))
    assert len(list(reloaded.g.subject_objects(ns["required_by"]))) == 8


def test_model_to_rdf_removes_inverse_and_reports_impact():
    """删逆属性 → 回执报影响的推理结论数；撤回后 required_by 回到 8。"""
    eng = E.OntologyEngine(str(AGENT_TASK_ONTO))
    ns = eng.NS
    model = eng.edit_model()
    for p in model["objectProps"]:
        p["inverseOf"] = None

    xml = eng.model_to_rdf(model)
    assert eng.last_inverse_impact["removed_pairs"] == [
        {"a": "required_by", "b": "requires_capability"},
    ]
    assert eng.last_inverse_impact["inferred_triples"] == 8
    g2 = E.Graph()
    g2.parse(data=xml, format="xml")
    assert not list(g2.triples((None, E.OWL.inverseOf, None)))
    removed = E.OntologyEngine(str(_write_xml(g2)))
    assert len(list(removed.g.subject_objects(ns["required_by"]))) == 0

    # 撤回：重新挂上逆属性，推理边回到 8
    model2 = removed.edit_model()
    for p in model2["objectProps"]:
        if p["id"] == "requires_capability":
            p["inverseOf"] = "required_by"
        elif p["id"] == "required_by":
            p["inverseOf"] = "requires_capability"
    g3 = E.Graph()
    g3.parse(data=removed.model_to_rdf(model2), format="xml")
    restored = E.OntologyEngine(str(_write_xml(g3)))
    assert len(list(restored.g.subject_objects(ns["required_by"]))) == 8


INVERSE_MINI = """<?xml version="1.0"?>
<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
         xmlns:rdfs="http://www.w3.org/2000/01/rdf-schema#"
         xmlns:owl="http://www.w3.org/2002/07/owl#"
         xml:base="http://mini.local/inverse">
  <owl:Class rdf:about="#Person"/>
  <owl:ObjectProperty rdf:about="#mentor"/>
  <owl:ObjectProperty rdf:about="#mentee"/>
  <owl:NamedIndividual rdf:about="#alice">
    <rdf:type rdf:resource="#Person"/>
    <mentor rdf:resource="#bob"/>
  </owl:NamedIndividual>
  <owl:NamedIndividual rdf:about="#bob">
    <rdf:type rdf:resource="#Person"/>
  </owl:NamedIndividual>
</rdf:RDF>
"""


def test_model_to_rdf_adds_new_inverse_and_materializes_reverse_edge(tmp_path):
    """新增逆属性 → 物化后反向边出现。"""
    src = tmp_path / "inverse.owl"
    src.write_text(INVERSE_MINI, encoding="utf-8")
    eng = E.OntologyEngine(str(src))
    model = eng.edit_model()
    by_id = {p["id"]: p for p in model["objectProps"]}
    by_id["mentor"]["inverseOf"] = "mentee"
    by_id["mentee"]["inverseOf"] = "mentor"

    g2 = E.Graph()
    g2.parse(data=eng.model_to_rdf(model), format="xml")
    reloaded = E.OntologyEngine(str(_write_xml(g2)))
    ns = reloaded.NS
    assert (ns["alice"], ns["mentor"], ns["bob"]) in reloaded.g
    assert (ns["bob"], ns["mentee"], ns["alice"]) in reloaded.g


def _write_xml(g) -> Path:
    """测试用：把图写进临时文件，供 OntologyEngine 重新加载。"""
    import tempfile
    fd, name = tempfile.mkstemp(suffix=".owl")
    os.close(fd)
    path = Path(name)
    g.serialize(destination=str(path), format="xml")
    return path


# ---------- #117 阶段 3：模板定义类 ----------

def test_edit_model_extracts_template_defined_classes():
    """只提取 X ≡ A ⊓ ∃p.C 这一种模板，且从断言图读（不是物化后的自反等价）。"""
    d = client.get("/api/ontology/edit-model").json()
    by_name = {x["name"]: x for x in d["definedClasses"]}
    assert by_name["CertifiedAgent"] == {
        "name": "CertifiedAgent", "baseClass": "Agent",
        "property": "holds_certification", "valueClass": "Certification",
    }
    assert by_name["ComplianceTask"] == {
        "name": "ComplianceTask", "baseClass": "Task",
        "property": "requires_constraint", "valueClass": "ComplianceRequirement",
    }
    assert len(d["definedClasses"]) == 2, "物化图里的自反等价不应混进来"


def test_defined_class_template_create_classifies_individuals(tmp_path):
    """新建 SeniorAgent ≡ Agent ⊓ ∃holds_certification.Certification → 持证个体归入。"""
    eng = E.OntologyEngine(str(AGENT_TASK_ONTO))
    model = eng.edit_model()
    model["classes"].append({
        "id": "SeniorAgent", "label": "资深智能体", "parent": "Agent", "description": "",
    })
    model["definedClasses"].append({
        "name": "SeniorAgent", "baseClass": "Agent",
        "property": "holds_certification", "valueClass": "Certification",
    })

    g2 = E.Graph()
    g2.parse(data=eng.model_to_rdf(model), format="xml")
    reloaded = E.OntologyEngine(str(_write_xml(g2)))
    ns = reloaded.NS
    assert (ns["dev_agent"], E.RDF.type, ns["SeniorAgent"]) in reloaded.g
    assert (ns["junior_dev"], E.RDF.type, ns["SeniorAgent"]) not in reloaded.g


def test_defined_class_template_delete_reclaims_bnode_tree(tmp_path):
    """删除定义只回收等价公理与 BNode 子树，类保留、个体不再归入。"""
    eng = E.OntologyEngine(str(AGENT_TASK_ONTO))
    model = eng.edit_model()
    model["definedClasses"] = [
        d for d in model["definedClasses"] if d["name"] != "CertifiedAgent"
    ]

    g2 = E.Graph()
    g2.parse(data=eng.model_to_rdf(model), format="xml")
    ns = str(eng.NS)
    # 只剩 ComplianceTask 一条模板等价公理
    assert len(list(g2.triples((None, E.OWL.equivalentClass, None)))) == 1
    reloaded = E.OntologyEngine(str(_write_xml(g2)))
    assert (reloaded.NS["dev_agent"], E.RDF.type, reloaded.NS["CertifiedAgent"]) not in reloaded.g
    assert (reloaded.NS["CertifiedAgent"], E.RDF.type, E.OWL.Class) in reloaded.g
    # 定义树里不再有 holds_certification 的 someValuesFrom 残留
    assert not any(
        str(o).endswith("#Certification")
        for o in g2.objects(None, E.OWL.someValuesFrom)
    )


def test_save_reports_inverse_impact_and_restore(isolated_api):
    """API 保存回执报影响面；撤回逆属性后 required_by 回到 8（#117 验收 1/2）。"""
    client = isolated_api.client
    model = client.get("/api/ontology/edit-model").json()
    for p in model["objectProps"]:
        p["inverseOf"] = None

    r = client.post("/api/ontology/save", json={"model": model, "mode": "overwrite"})
    assert r.status_code == 200, r.text
    impact = r.json()["inverse_impact"]
    assert impact["inferred_triples"] == 8
    assert impact["removed_pairs"] == [{"a": "required_by", "b": "requires_capability"}]
    engine = isolated_api.manager.current().engine
    ns = engine.NS
    assert len(list(engine.g.subject_objects(ns["required_by"]))) == 0

    # 撤回：重新挂上逆属性
    model2 = client.get("/api/ontology/edit-model").json()
    for p in model2["objectProps"]:
        if p["id"] == "requires_capability":
            p["inverseOf"] = "required_by"
        elif p["id"] == "required_by":
            p["inverseOf"] = "requires_capability"
    r2 = client.post("/api/ontology/save", json={"model": model2, "mode": "overwrite"})
    assert r2.status_code == 200, r2.text
    engine2 = isolated_api.manager.current().engine
    assert len(list(engine2.g.subject_objects(ns["required_by"]))) == 8
