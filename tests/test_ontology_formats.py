"""#405：`/api/ontology/load` 接受 Turtle / N-Triples / JSON-LD。

验收对应 issue §四：
  1. 传 .ttl 返回 200，`/api/ontology/source` 的 content 与原件逐字一致；
  2. 源码端点回传实际格式 / MIME / 扩展名（前端据此高亮与下载）；
  3. 同一本体以 Turtle 与 RDF/XML 上传，查询结果逐条相同；
  4. 非 XML 核心文件在 reload / 新引擎里仍能加载。
"""

import os
import sys

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from api.main import app  # noqa: E402
from reasoner.engine import OntologyEngine  # noqa: E402
from api import workspaces  # noqa: E402

client = TestClient(app)

TURTLE = """@prefix ex: <http://example.org/fmt#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .

<http://example.org/fmt#> a owl:Ontology .
ex:Person a owl:Class .
ex:name a owl:DatatypeProperty .
ex:knows a owl:ObjectProperty .

ex:alice a ex:Person ;
    ex:name "Alice" ;
    ex:knows ex:bob .

ex:bob a ex:Person ;
    ex:name "Bob" .
"""

RDFXML = """<?xml version="1.0"?>
<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
         xmlns:owl="http://www.w3.org/2002/07/owl#"
         xmlns:ex="http://example.org/fmt#">
  <owl:Ontology rdf:about="http://example.org/fmt#"/>
  <owl:Class rdf:about="http://example.org/fmt#Person"/>
  <owl:DatatypeProperty rdf:about="http://example.org/fmt#name"/>
  <owl:ObjectProperty rdf:about="http://example.org/fmt#knows"/>
  <owl:NamedIndividual rdf:about="http://example.org/fmt#alice">
    <rdf:type rdf:resource="http://example.org/fmt#Person"/>
    <ex:name>Alice</ex:name>
    <ex:knows rdf:resource="http://example.org/fmt#bob"/>
  </owl:NamedIndividual>
  <owl:NamedIndividual rdf:about="http://example.org/fmt#bob">
    <rdf:type rdf:resource="http://example.org/fmt#Person"/>
    <ex:name>Bob</ex:name>
  </owl:NamedIndividual>
</rdf:RDF>
"""

NTRIPLES = (
    '<http://example.org/nt#s> <http://example.org/nt#p> <http://example.org/nt#o> .\n'
    '<http://example.org/nt#s> <http://example.org/nt#label> "S" .\n'
)

QUERY = """
SELECT ?name WHERE {
  ?person a <http://example.org/fmt#Person> ;
          <http://example.org/fmt#name> ?name .
}
ORDER BY ?name
"""


def _upload(text: str, name: str):
    return client.post(
        "/api/ontology/load",
        files={"file": (name, text.encode("utf-8"), "text/plain")},
    )


def _names() -> list[str]:
    r = client.post("/api/query", json={"sparql": QUERY})
    assert r.status_code == 200, r.text
    return [row["name"] for row in r.json()["results"]]


def test_upload_turtle_roundtrip_and_source_meta(restore_engine):
    r = _upload(TURTLE, "people.ttl")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["format"] == "turtle"
    assert body["triples_before"] > 0

    src = client.get("/api/ontology/source")
    assert src.status_code == 200
    meta = src.json()
    # 原样回读：逐字一致，不重新序列化
    assert meta["content"] == TURTLE
    assert meta["format"] == "turtle"
    assert meta["media_type"] == "text/turtle"
    assert meta["extension"] == ".ttl"
    assert meta["display_name"].endswith(".ttl")


def test_upload_ntriples_keeps_declared_format(restore_engine):
    r = _upload(NTRIPLES, "tiny.nt")
    assert r.status_code == 200, r.text
    assert r.json()["format"] == "nt"
    meta = client.get("/api/ontology/source").json()
    assert meta["format"] == "nt"
    assert meta["media_type"] == "application/n-triples"
    assert meta["extension"] == ".nt"
    assert meta["content"] == NTRIPLES


def test_turtle_and_rdfxml_query_results_match(restore_engine):
    """同一本体两种写法：查询结果逐条相同（issue §四.4）。"""
    assert _upload(TURTLE, "people.ttl").status_code == 200
    turtle_names = _names()

    assert _upload(RDFXML, "people.owl").status_code == 200
    rdfxml_names = _names()

    assert turtle_names == rdfxml_names == ["Alice", "Bob"]


def test_reload_keeps_turtle_core_loadable(restore_engine):
    assert _upload(TURTLE, "people.ttl").status_code == 200
    r = client.post("/api/ontology/reload")
    assert r.status_code == 200, r.text
    assert _names() == ["Alice", "Bob"]


def test_new_engine_loads_turtle_core(restore_engine):
    """重启后按同一路径重建引擎：核心文件是 Turtle 也能加载（issue §四.5）。"""
    assert _upload(TURTLE, "people.ttl").status_code == 200
    current = workspaces.get_current()
    assert current and current.get("mode") == "imported"
    source = workspaces.source_path(current["current_id"])

    engine = OntologyEngine(str(source), extensions_dir=None)
    assert engine.source_format == "turtle"
    assert "alice" in engine.individual_names()
    assert engine.objects_of("alice", "name") == ["Alice"]


def test_reject_non_rdf_upload(restore_engine):
    r = _upload("hello, this is not RDF", "notes.txt")
    assert r.status_code == 400
    detail = r.json()["detail"]
    assert ".ttl" in detail and ".owl" in detail


def test_empty_upload_rejected(restore_engine):
    r = _upload("", "empty.ttl")
    assert r.status_code == 400
    assert "为空" in r.json()["detail"]
