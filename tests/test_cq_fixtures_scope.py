"""#608：夹具载体的两处收尾。

- A：静态领域「保存覆盖」后重建引擎必须重新注入题集 `fixtures`，
  否则保存一次边界例载体就消失；
- B：夹具个体是测试载体，不参与业务个体口径（计数 / 图谱 / health.agents），
  与编辑模型（断言图口径）保持一致。

这些用例都需要一个**声明了 fixtures** 的领域包：CI 的干净 root 没有夹具，
所以测试自己在临时副本里加，不依赖本机运行态。
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from rdflib import Graph

import api.main as M
from _helpers import domain_module
from cq import cq_fixtures
from domains.registry import engine_for_domain
from reasoner.engine import OntologyEngine
from reasoner.rules import apply_rules

ROOT = Path(__file__).resolve().parents[1]
MOD = domain_module()
EXAMPLE = ROOT / "examples" / MOD.NAME

FIXTURE = {
    "id": "edge_today",
    "kind": "valid_until_today",
    "holder": "edge_agent_today",
    "issued_by": "sec_team",
    "label": "当天到期合规认证（R2a 边界例载体）",
}


def _add_fixtures(seed: Path) -> None:
    data = json.loads(seed.read_text(encoding="utf-8"))
    data["fixtures"] = [FIXTURE]
    seed.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _copy_package(root: Path, *, fixtures: bool = True) -> Path:
    pkg = root / MOD.NAME
    shutil.copytree(EXAMPLE, pkg, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    seed = pkg / "cq_tests.json"
    if fixtures:
        _add_fixtures(seed)
    else:
        # 老包（无 fixtures）场景：临时副本移除示例种子里已带的夹具声明。
        data = json.loads(seed.read_text(encoding="utf-8"))
        data.pop("fixtures", None)
        seed.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return pkg


def _engine(pkg: Path) -> OntologyEngine:
    engine = engine_for_domain(MOD.NAME, package_dir=pkg)
    apply_rules(engine, sorted((pkg / "rules").glob("*.ttl")))
    return engine


# ---------------------------------------------------------------- B：业务口径

def test_fixture_individuals_are_not_business_individuals(tmp_path):
    engine = _engine(_copy_package(tmp_path))
    ns = engine.NS
    assert engine.fixtures_applied, "夹具应已注入"

    fixture_ids = {"edge_agent_today", "cert_edge_today"}
    names = set(engine.individual_names())
    assert not (fixture_ids & names)
    # 夹具确实在物化图里（参与推理），只是不进业务口径。
    assert (ns["edge_agent_today"], None, None) in engine.g
    assert (ns["cert_edge_today"], None, None) in engine.g

    # 编辑模型（断言图口径）与计数 / 名称口径完全一致。
    editor_ids = {item["id"] for item in engine.edit_model()["individuals"]}
    assert editor_ids == names
    assert engine.individual_count() == len(editor_ids)


def test_fixture_individuals_excluded_from_class_queries(tmp_path):
    engine = _engine(_copy_package(tmp_path))
    ns = engine.NS
    # 夹具参与了 OWL 等价类推导……
    assert (ns["edge_agent_today"], None, ns["CertifiedAgent"]) in engine.g
    # ……但领域适配器的类查询（agents / 图谱分组）看不到它。
    assert "edge_agent_today" not in engine.individuals_of("Agent")
    assert "edge_agent_today" not in engine.individuals_of("CertifiedAgent")
    assert "cert_edge_today" not in engine.individuals_of("Certification")


def test_fixture_reusing_existing_holder_keeps_business_individual(tmp_path):
    """夹具复用既有实体作 holder 时，它仍是用户写的业务个体，不能被抹掉。"""
    pkg = _copy_package(tmp_path)
    seed = pkg / "cq_tests.json"
    data = json.loads(seed.read_text(encoding="utf-8"))
    data["fixtures"][0]["holder"] = "dev_agent"
    seed.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    engine = _engine(pkg)
    assert "dev_agent" in engine.individual_names()
    assert "dev_agent" in engine.individuals_of("Agent")
    # 新增的证书个体仍按夹具口径排除。
    assert "cert_edge_today" not in engine.individual_names()


def test_package_without_fixtures_scope_unchanged(tmp_path):
    pkg = _copy_package(tmp_path, fixtures=False)
    engine = _engine(pkg)
    plain = OntologyEngine(str(pkg / Path(MOD.ONTO_FILE).name))
    apply_rules(plain, sorted((pkg / "rules").glob("*.ttl")))

    assert engine.fixtures_applied == []
    assert engine.individual_names() == plain.individual_names()
    assert engine.individual_count() == plain.individual_count()


def test_graph_data_excludes_fixture_nodes_and_edges(tmp_path):
    """图谱 / 增量图的节点与边都不出现夹具载体（#608 第三处出口）。"""
    engine = _engine(_copy_package(tmp_path))
    fixture_ids = {"edge_agent_today", "cert_edge_today"}
    materialized = engine.materialized()

    for view in ("asserted", "inferred"):
        node_ids = {node["id"] for node in materialized[view]["nodes"]}
        assert not (fixture_ids & node_ids), (view, node_ids & fixture_ids)
        for edge in materialized[view]["edges"]:
            assert edge["source"] not in fixture_ids, (view, edge)
            assert edge["target"] not in fixture_ids, (view, edge)

    asserted_individuals = {
        node["id"] for node in materialized["asserted"]["nodes"]
        if node["type"] == "individual"
    }
    assert asserted_individuals == set(engine.individual_names())
    assert len(asserted_individuals) == engine.individual_count()


def _graph_signature(view: dict) -> tuple:
    return (
        {(node["id"], node["type"]) for node in view["nodes"]},
        {edge["id"] for edge in view["edges"]},
    )


def test_graph_data_unchanged_without_fixtures(tmp_path):
    """没有 fixtures 的老包：图谱输出与直接构造的引擎逐项一致。"""
    pkg = _copy_package(tmp_path, fixtures=False)
    engine = _engine(pkg)
    plain = OntologyEngine(str(pkg / Path(MOD.ONTO_FILE).name))
    apply_rules(plain, sorted((pkg / "rules").glob("*.ttl")))

    for view in ("asserted", "inferred"):
        assert _graph_signature(engine.materialized()[view]) == _graph_signature(
            plain.materialized()[view]
        )


# ---------------------------------------------------------------- A：保存覆盖

def test_save_overwrite_keeps_fixtures(isolated_api):
    """覆盖保存后重建仍带当天夹具，物化统计与保存前一致。"""
    pkg = isolated_api.package
    _add_fixtures(pkg / "cq_tests.json")
    isolated_api.manager.reload()

    engine = isolated_api.manager.current().engine
    assert engine.fixtures_applied, "重载后应注入夹具"
    before = engine.materialized()["stats"]

    client = isolated_api.client
    model = client.get("/api/ontology/edit-model").json()
    response = client.post("/api/ontology/save", json={"model": model, "mode": "overwrite"})
    assert response.status_code == 200, response.text

    rebuilt = isolated_api.manager.current().engine
    assert rebuilt.fixtures_applied, "保存覆盖后不应丢掉夹具"
    assert rebuilt.fixtures_applied[0]["date"] == cq_fixtures.today_utc()
    assert rebuilt.materialized()["stats"] == before

    # 夹具仍只进内存图：保存后的本体文件不含夹具个体。
    saved = Graph()
    saved.parse(rebuilt.onto_path)
    ns = rebuilt.NS
    assert not list(saved.triples((ns["cert_edge_today"], None, None)))
    assert not list(saved.triples((ns["edge_agent_today"], None, None)))


def test_health_and_ontology_ignore_fixture_carriers(isolated_api):
    """health.agents / 图谱个体不因夹具载体 +1，与编辑模型同口径。"""
    client = isolated_api.client
    baseline_health = client.get("/api/health").json()
    baseline_graph = client.get("/api/domains/current/ontology").json()
    baseline_count = M.DOMAINS.current().engine.individual_count()

    pkg = isolated_api.package
    _add_fixtures(pkg / "cq_tests.json")
    isolated_api.manager.reload()

    engine = isolated_api.manager.current().engine
    assert engine.fixtures_applied
    assert engine.individual_count() == baseline_count

    health = client.get("/api/health").json()
    graph = client.get("/api/domains/current/ontology").json()
    assert health["agents"] == baseline_health["agents"]
    assert (
        {item["name"] for item in graph["individuals"]}
        == {item["name"] for item in baseline_graph["individuals"]}
    )
    assert "edge_agent_today" not in {item["name"] for item in graph["individuals"]}

    editor_ids = {item["id"] for item in client.get("/api/ontology/edit-model").json()["individuals"]}
    assert editor_ids == set(engine.individual_names())
