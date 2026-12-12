"""#546：OWL/XML 导入必须明确拒绝，不能按 RDF/XML 静默解析。

验收：
  1. 声明-only OWL/XML 上传返回 400，提示含「OWL/XML」与「RDF/XML / Turtle」；
  2. 含公理 OWL/XML 同样 400，不再出现「Repeat node-elements」；
  3. RDF/XML / Turtle / N-Triples / N3 / JSON-LD 不被误判（含根节点写法）；
  4. 拒绝发生在建工作区之前，不留下半截导入态。
"""

from __future__ import annotations

import os
import sys

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from api import workspaces  # noqa: E402
from api.main import app  # noqa: E402
from reasoner import rdf_format  # noqa: E402
from reasoner.engine import OntologyEngine  # noqa: E402

client = TestClient(app)

OWLXML_DECLARATIONS = """<?xml version="1.0"?>
<Ontology xmlns="http://www.w3.org/2002/07/owl#" ontologyIRI="http://example.org/r34x">
  <Declaration><Class IRI="#Contract"/></Declaration>
  <Declaration><Class IRI="#Party"/></Declaration>
  <Declaration><NamedIndividual IRI="#c1"/></Declaration>
</Ontology>
"""

OWLXML_AXIOMS = """<?xml version="1.0"?>
<Ontology xmlns="http://www.w3.org/2002/07/owl#" ontologyIRI="http://example.org/r34x">
  <Declaration><Class IRI="#Contract"/></Declaration>
  <Declaration><NamedIndividual IRI="#c1"/></Declaration>
  <SubClassOf><Class IRI="#Contract"/><Class IRI="#Party"/></SubClassOf>
  <ClassAssertion><Class IRI="#Contract"/><NamedIndividual IRI="#c1"/></ClassAssertion>
</Ontology>
"""

OWLXML_PREFIXED = """<?xml version="1.0"?>
<!-- Protégé 另存为 OWL/XML；根元素用前缀写法 -->
<owl:Ontology xmlns:owl="http://www.w3.org/2002/07/owl#" ontologyIRI="http://example.org/x">
  <owl:Declaration><owl:Class IRI="#A"/></owl:Declaration>
</owl:Ontology>
"""

RDFXML_SINGLE_NODE = """<?xml version="1.0"?>
<owl:Ontology xmlns:owl="http://www.w3.org/2002/07/owl#"
              xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
              rdf:about="http://example.org/fmt#"/>
"""

TURTLE = """@prefix owl: <http://www.w3.org/2002/07/owl#> .
<http://example.org/fmt#> a owl:Ontology .
"""

NTRIPLES = '<http://example.org/s> <http://example.org/p> <http://example.org/o> .\n'

JSONLD = '{"@id": "http://example.org/fmt#", "@type": "http://www.w3.org/2002/07/owl#Ontology"}'


def _upload(text: str, name: str):
    return client.post(
        "/api/ontology/load",
        files={"file": (name, text.encode("utf-8"), "text/plain")},
    )


@pytest.mark.parametrize("filename", ["protege.owl", "protege.owx", "protege.xml"])
def test_declaration_only_owl_xml_is_rejected(restore_engine, filename):
    r = _upload(OWLXML_DECLARATIONS, filename)
    assert r.status_code == 400, r.text
    detail = r.json()["detail"]
    assert "OWL/XML" in detail
    assert "RDF/XML / Turtle" in detail
    assert filename in detail


@pytest.mark.parametrize("filename", ["protege.owl", "protege.owx"])
def test_owl_xml_with_axioms_is_rejected_without_parser_noise(restore_engine, filename):
    r = _upload(OWLXML_AXIOMS, filename)
    assert r.status_code == 400, r.text
    detail = r.json()["detail"]
    assert "OWL/XML" in detail
    assert "RDF/XML / Turtle" in detail
    # 修复前这里会是 rdflib 的 RDF/XML 解析错误，文案把原因指向「文件坏了」。
    assert "Repeat node-elements" not in detail


def test_rejected_upload_does_not_create_workspace(restore_engine):
    before = workspaces.get_current()
    r = _upload(OWLXML_DECLARATIONS, "protege.owl")
    assert r.status_code == 400
    assert workspaces.get_current() == before


def test_engine_rejects_owl_xml_core_with_clear_message(tmp_path):
    """reload / 重启路径同样不能把 OWL/XML 当 RDF/XML 读。"""
    path = tmp_path / "source.owl"
    path.write_text(OWLXML_AXIOMS, encoding="utf-8")
    with pytest.raises(ValueError) as excinfo:
        OntologyEngine(str(path), extensions_dir=None)
    message = str(excinfo.value)
    assert "OWL/XML" in message
    assert "RDF/XML / Turtle" in message
    assert "Repeat node-elements" not in message


@pytest.mark.parametrize(
    "text",
    [OWLXML_DECLARATIONS, OWLXML_AXIOMS, OWLXML_PREFIXED],
)
def test_is_owl_xml_recognizes_the_root_element(text):
    assert rdf_format.is_owl_xml(text) is True
    body = text.split("?>", 1)[1]
    assert rdf_format.is_owl_xml("\ufeff \n<!-- c -->\n" + body) is True


@pytest.mark.parametrize("text", [RDFXML_SINGLE_NODE, TURTLE, NTRIPLES, JSONLD, ""])
def test_is_owl_xml_does_not_misclassify_supported_formats(text):
    assert rdf_format.is_owl_xml(text) is False
    assert rdf_format.owl_xml_message(text) == ""
