"""#431：多语言 `rdfs:label` 按语言优先级取值，不再依赖图插入序。

`Graph.value()` 返回迭代序首个宾语：同一 IRI 上先写 @en 就取 en、先写 @zh
就取 zh；raw 与物化图插入序不同、重建图后顺序变化，都会让同一调用翻转。
本文件锁住三件事：

1. 优先级 zh 系 > en > 无语言标签；
2. 语言标签大小写不敏感（`zh-cn` / `zh-CN` 都算中文）；
3. `label()`、`edit_model()` 与规则清单对同一 IRI 给出一致结果，reparse /
   rebuild 前后不翻转。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from rdflib import Literal, URIRef  # noqa: E402

from reasoner.engine import OntologyEngine, pick_label  # noqa: E402
from reasoner.rules import list_rules  # noqa: E402

PREFIX = """@prefix ex: <http://example.org/label#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix sh: <http://www.w3.org/ns/shacl#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
"""


def _engine(tmp_path: Path, body: str) -> OntologyEngine:
    tmp_path.mkdir(parents=True, exist_ok=True)
    path = tmp_path / "labels.ttl"
    path.write_text(PREFIX + body, encoding="utf-8")
    return OntologyEngine(str(path))


def _two_label_body(zh_first: bool) -> str:
    labels = ['  rdfs:label "告警事件"@zh , "AlarmEvent"@en .']
    if not zh_first:
        labels = ['  rdfs:label "AlarmEvent"@en , "告警事件"@zh .']
    return "ex:AlarmEvent a owl:Class ;\n" + labels[0] + "\n"


def test_zh_wins_regardless_of_file_order(tmp_path):
    iri = URIRef("http://example.org/label#AlarmEvent")
    for zh_first in (True, False):
        engine = _engine(tmp_path / str(zh_first), _two_label_body(zh_first))
        assert engine.label(iri) == "告警事件"
        assert engine.label("AlarmEvent") == "告警事件"


def test_language_tag_is_case_insensitive(tmp_path):
    engine = _engine(
        tmp_path,
        'ex:AlarmEvent a owl:Class ;\n'
        '  rdfs:label "AlarmEvent"@en , "告警事件"@zh-cn .\n',
    )
    assert engine.label("AlarmEvent") == "告警事件"

    engine2 = _engine(
        tmp_path / "upper",
        'ex:AlarmEvent a owl:Class ;\n'
        '  rdfs:label "AlarmEvent"@en , "告警事件"@zh-Hans-CN .\n',
    )
    assert engine2.label("AlarmEvent") == "告警事件"


def test_en_preferred_over_untagged(tmp_path):
    engine = _engine(
        tmp_path,
        'ex:AlarmEvent a owl:Class ;\n'
        '  rdfs:label "无语言标签" , "English"@en .\n',
    )
    assert engine.label("AlarmEvent") == "English"

    engine2 = _engine(
        tmp_path / "plain",
        'ex:AlarmEvent a owl:Class ;\n  rdfs:label "无语言标签" .\n',
    )
    assert engine2.label("AlarmEvent") == "无语言标签"


def test_missing_label_keeps_existing_fallbacks(tmp_path):
    engine = _engine(tmp_path, "ex:NoLabel a owl:Class .\n")
    assert engine.label("NoLabel") == "NoLabel"
    # edit_model 的 label 只取真实 label：缺失留空，不能凭空补一条（#108）
    labels = {item["id"]: item["label"] for item in engine.edit_model()["classes"]}
    assert labels["NoLabel"] == ""


def test_label_edit_model_and_rebuild_stay_consistent(tmp_path):
    engine = _engine(tmp_path, _two_label_body(zh_first=False))
    iri = URIRef("http://example.org/label#AlarmEvent")

    def snapshot() -> tuple[str, str]:
        model = {item["id"]: item["label"] for item in engine.edit_model()["classes"]}
        return engine.label(iri), model["AlarmEvent"]

    assert snapshot() == ("告警事件", "告警事件")
    engine.reparse()
    assert snapshot() == ("告警事件", "告警事件")
    engine.rebuild_graph()
    assert snapshot() == ("告警事件", "告警事件")
    # raw 与物化 g 必须给同一个答案
    assert pick_label(engine.raw, iri) == pick_label(engine.g, iri) == Literal("告警事件", lang="zh")


def test_rule_catalog_uses_language_priority(tmp_path):
    rule = tmp_path / "rules.ttl"
    rule.write_text(
        PREFIX
        + 'ex:Rule a sh:SPARQLRule ;\n'
        '  rdfs:label "English rule"@en , "中文规则"@zh ;\n'
        '  sh:construct "CONSTRUCT { ?s ?p ?o } WHERE { ?s ?p ?o }" .\n',
        encoding="utf-8",
    )
    report = list_rules([rule])
    assert report["count"] == 1
    assert report["files"][0]["rules"][0]["label"] == "中文规则"
