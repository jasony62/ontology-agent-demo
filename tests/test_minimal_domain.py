"""零复制验收：examples/_minimal 不依赖 agent_task 的任何一行。

这批 P1 的验收指标是"新领域要写多少东西才能跑"，不是"从领域搬走多少行"。
_minimal 的答案：1 个 owl + 4 行 config + 一个只继承不实现的适配器，
外加 G3/G4 最小门禁素材（gates_smoke.json / shapes/minimal.ttl）。
本文件跑通它，并顺带验证三件事：
  1. 框架默认实现（graph_export / explain）在没有领域代码时也成立；
  2. CAPABILITIES 声明之外的方法，端点门禁判定为"不支持"而不是崩；
  3. 契约校验不会误伤只实现部分能力的领域。
"""

import ast
import json
import logging
import os
import shutil
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from config.loader import DomainConfig  # noqa: E402
from domains import load_domain, load_domain_module  # noqa: E402
from domains.registry import package_gate_assets  # noqa: E402
from reasoner.engine import OntologyEngine  # noqa: E402
from reasoner.protocol import supports  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
PKG_NAME = "_minimal"          # 下划线前缀：不参与 installed() 默认发现
SRC = ROOT / "examples" / PKG_NAME


@pytest.fixture(scope="module")
def runtime(tmp_path_factory):
    """把 _minimal 装进一个独立 root，得到配置 + 引擎 + 适配器。"""
    root = tmp_path_factory.mktemp("domains") / "root"
    shutil.copytree(SRC, root / PKG_NAME,
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    cfg = DomainConfig(root=root, default=PKG_NAME, watch_enabled=False,
                       watch_interval=0.0, sources={}, servers={})
    module = load_domain_module(PKG_NAME, settings=cfg)
    onto = Path(module.__file__).parent / module.ONTO_FILE
    engine = OntologyEngine(str(onto))
    return cfg, engine, module


def test_package_is_self_contained():
    """零复制：顶层文件集固定，且代码里没有一处引用 agent_task。"""
    files = {p.name for p in SRC.iterdir() if p.is_file()}
    assert files == {
        "__init__.py", "config.json", "minimal.owl", "guide.json",
        "gates_smoke.json",
    }
    assert (SRC / "shapes" / "minimal.ttl").is_file()
    assets = package_gate_assets(SRC)
    assert assets["complete"] is True
    assert assets["warnings"] == []

    tree = ast.parse((SRC / "__init__.py").read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
        elif isinstance(node, ast.Import):
            imported.update(a.name for a in node.names)
    assert not [m for m in imported if "agent_task" in m]


def test_loads_without_business_methods(runtime):
    cfg, engine, _ = runtime
    adapter = load_domain(PKG_NAME, engine, settings=cfg)

    assert adapter.NAME == "minimal"
    assert adapter.CAPABILITIES == ("graph_export",)
    assert not hasattr(adapter, "capability_match"), "零业务方法的领域就是没有业务方法"


def test_default_graph_export_works_without_domain_code(runtime):
    cfg, engine, _ = runtime
    adapter = load_domain(PKG_NAME, engine, settings=cfg)
    out = adapter.graph_export()

    assert [c["name"] for c in out["classes"]] == ["Item"]
    assert sorted(i["name"] for i in out["individuals"]) == ["item1", "item2", "item3"]
    assert {i["group"] for i in out["individuals"]} == {"Item"}
    # relates_to 是断言边；related_by 是逆属性公理物化出的推理边（#619）。
    assert sorted(
        (e["source"], e["target"], e["property"]) for e in out["edges"]
    ) == sorted([
        ("item1", "item2", "relates_to"),
        ("item2", "item1", "related_by"),
    ])


def test_default_explain_is_empty_but_present(runtime):
    cfg, engine, _ = runtime
    adapter = load_domain(PKG_NAME, engine, settings=cfg)

    assert adapter.explain() == {"query_kind": None, "derivation": []}


def test_capability_gate_matches_declaration(runtime):
    cfg, engine, _ = runtime
    adapter = load_domain(PKG_NAME, engine, settings=cfg)

    assert supports(adapter, "graph_export") is True
    assert supports(adapter, "capability_match") is False, "未声明 → 视为不提供，不是崩溃"
    assert supports(adapter, "explain") is False, "基类有实现但没声明，端点仍按未提供处理"


def test_underscore_prefix_keeps_it_out_of_default_discovery(runtime):
    """`_` 开头不进 installed()，不会与部署领域抢"唯一领域自动选用"。"""
    cfg, _, _ = runtime
    assert cfg.installed() == [], "带下划线的目录不应被当作已安装领域"


# ---------------- 门禁素材（#619） ----------------

def _minimal_ttl() -> str:
    from rdflib import Graph

    g = Graph()
    g.parse(str(SRC / "minimal.owl"), format="xml")
    return g.serialize(format="turtle")


def _isolated_cfg(tmp_path, *, with_assets=True):
    root = tmp_path / "root"
    pkg = root / PKG_NAME
    shutil.copytree(SRC, pkg, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    if not with_assets:
        (pkg / "gates_smoke.json").unlink()
        shutil.rmtree(pkg / "shapes")
    cfg = DomainConfig(root=root, default=PKG_NAME, watch_enabled=False,
                       watch_interval=0.0, sources={}, servers={})
    return cfg, pkg


def _patch_gate_roots(monkeypatch, cfg):
    from domains import registry
    from reasoner import pipeline_gate

    monkeypatch.setattr(registry, "get_config", lambda refresh=False: cfg)
    monkeypatch.setattr(pipeline_gate, "_domains_dir", lambda: str(cfg.root))


def test_minimal_passes_all_four_gates(tmp_path, monkeypatch):
    """模板自带 G3/G4 素材：四闸全部真实执行且通过，不出现因缺素材 skipped。"""
    from reasoner import pipeline_gate

    cfg, _ = _isolated_cfg(tmp_path)
    _patch_gate_roots(monkeypatch, cfg)
    r = pipeline_gate.run_gates(_minimal_ttl(), domain=PKG_NAME, fail_fast=False)

    statuses = {t["gate"]: t["status"] for t in r["gate_trace"]}
    assert statuses == {
        "G1_dl_format": "pass",
        "G2_consistency": "pass",
        "G3_materialize_smoke": "pass",
        "G4_shacl_tests": "pass",
    }
    assert r["overall"] == "pass"
    g3 = next(t for t in r["gate_trace"] if t["gate"] == "G3_materialize_smoke")
    assertion = g3["evidence"]["assertions"][0]
    assert assertion["predicate"] == "related_by"
    assert assertion["materialized"] >= 1


def test_minimal_g3_raises_threshold_reproduces_fail(tmp_path, monkeypatch):
    """断言阈值调高 → G3 fail 并点名 related_by，证明断言不是恒真的摆设。"""
    from reasoner import pipeline_gate

    cfg, pkg = _isolated_cfg(tmp_path)
    smoke_path = pkg / "gates_smoke.json"
    data = json.loads(smoke_path.read_text(encoding="utf-8"))
    data["expected_derived"][0]["min_count"] = 2
    smoke_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    _patch_gate_roots(monkeypatch, cfg)

    r = pipeline_gate.run_gates(_minimal_ttl(), gates=["G3"], domain=PKG_NAME)
    assert r["overall"] == "fail"
    assert r["failed_at"] == "G3_materialize_smoke"
    g3 = next(t for t in r["gate_trace"] if t["gate"] == "G3_materialize_smoke")
    assert any("related_by" in item for item in g3["evidence"]["unmet"])


def test_minimal_g4_shape_can_fail(tmp_path, monkeypatch):
    """删掉一个体的 rdfs:label → G4 失败并定位到该个体，形状能失败而非恒通过。"""
    from rdflib import RDFS, Graph, URIRef
    from reasoner import pipeline_gate

    cfg, _ = _isolated_cfg(tmp_path)
    _patch_gate_roots(monkeypatch, cfg)
    g = Graph()
    g.parse(str(SRC / "minimal.owl"), format="xml")
    item1 = URIRef("http://example.org/minimal#item1")
    g.remove((item1, RDFS.label, None))

    r = pipeline_gate.run_gates(
        g.serialize(format="turtle"), gates=["G4"], domain=PKG_NAME,
    )
    assert r["overall"] == "fail"
    assert r["failed_at"] == "G4_shacl_tests"
    g4 = next(t for t in r["gate_trace"] if t["gate"] == "G4_shacl_tests")
    violations = g4["evidence"]["violations"]
    assert any(v["focus_node"] == "item1" and v["path"] == "label"
               and "mincount" in v["constraint"].lower() for v in violations)


def test_load_warns_nonblocking_when_gate_assets_missing(tmp_path, caplog):
    """加载缺素材的包：logger 警告可见但不阻断加载（非 warnings.warn）。"""
    cfg, pkg = _isolated_cfg(tmp_path, with_assets=False)
    engine = OntologyEngine(str(pkg / "minimal.owl"))
    root_pkg = cfg.root / "gateprobe"
    shutil.copytree(pkg, root_pkg)

    with caplog.at_level(logging.WARNING, logger="domains.registry"):
        adapter = load_domain("gateprobe", engine, settings=cfg)

    assert adapter.NAME == "minimal"
    messages = "\n".join(
        r.getMessage() for r in caplog.records
        if r.name == "domains.registry" and r.levelno == logging.WARNING
    )
    assert "G3 断言集" in messages
    assert "G4 形状" in messages
    assert "相关闸门将跳过" in messages
