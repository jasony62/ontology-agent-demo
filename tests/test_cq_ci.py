"""#562：cq-test 固定落点、逐条执行留痕与纳入率。"""

from __future__ import annotations

from cq import ci, guardrails


def _payload(cases):
    return {
        "suite": "t",
        "version": 1,
        "content_version": 3,
        "cases": cases,
    }


def test_export_only_keeps_cases_with_sparql_assertions(tmp_path):
    payload = ci.export_payload(_payload([
        {
            "id": "Q1", "cq": "有断言",
            "regression": {"query": "ASK {}", "expect": True},
        },
        {"id": "Q2", "cq": "只有领域工具"},
    ]))
    assert [case["id"] for case in payload["cases"]] == ["Q1"]
    assert payload["content_version"] == 3
    assert payload["schema_version"] == 1
    target = tmp_path / "pkg"
    written = ci.export_to_package(target, _payload([
        {"id": "Q1", "cq": "有断言", "regression": {"query": "ASK {}", "expect": True}},
    ]))
    assert (target / ci.CI_DIR / ci.CI_FILE).is_file()
    assert written["payload"]["cases"][0]["id"] == "Q1"


def test_run_and_rate_use_exported_cases_only(tmp_path):
    class Engine:
        def g(self):
            return None

    payload = ci.export_payload(_payload([
        {
            "id": "Q1", "cq": "有断言",
            "regression": {"query": "ASK { ?s ?p ?o }", "expect": True},
        },
    ]))
    # 用真实引擎跑，保证结果是确定性执行而非伪造。
    from reasoner.engine import OntologyEngine

    onto = tmp_path / "onto.owl"
    onto.write_text(
        "<?xml version=\"1.0\"?><rdf:RDF "
        "xmlns:rdf=\"http://www.w3.org/1999/02/22-rdf-syntax-ns#\" "
        "xmlns:rdfs=\"http://www.w3.org/2000/01/rdf-schema#\">"
        "<rdf:Description rdf:about=\"urn:a\"><rdfs:label>A</rdfs:label>"
        "</rdf:Description></rdf:RDF>",
        encoding="utf-8",
    )
    engine = OntologyEngine(str(onto))
    run = ci.run_payload(engine, payload)
    assert run["total_exported"] == 1
    assert run["passed"] == 1
    assert run["pass_rate"] == 1.0
    path = ci.write_run(tmp_path / "ws", run)
    assert path.is_file()

    latest = ci.latest_run(tmp_path / "ws")
    rate = ci.rate_from_run(latest)
    assert rate["available"] is True
    assert rate["rate"] == 1.0
    assert rate["counts"]["total_exported"] == 1


def test_no_run_means_unavailable_not_zero(tmp_path):
    rate = ci.rate_from_run(None)
    assert rate["available"] is False
    assert rate["rate"] is None
    snapshot = guardrails.snapshot_from_files(tmp_path / "empty")
    assert snapshot["cq_test_ci_rate"]["available"] is False
    assert snapshot["cq_test_ci_rate"]["rate"] is None
