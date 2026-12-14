"""随仓库分发的示例领域包验收：可安装、只暴露唯一工厂、能真正加载推理。

`examples/` 是对外发布的模板，不是本机运行态副本。这里直接从仓库的 examples/
目录校验，避免「示例改坏了，但 tests/conftest 用的是运行态副本」这类盲区。
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from config.loader import DomainConfig
from domains import load_domain
from domains.installer import validate_package
from domains.registry import package_gate_assets
from reasoner.engine import OntologyEngine

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"
PACKAGES = ("agent_task", "_minimal", "onto_playground")


@pytest.mark.parametrize("name", PACKAGES)
def test_example_is_installable(name):
    """安装器的校验要对每个随仓库分发的示例都通过。"""
    info = validate_package(EXAMPLES / name)
    assert info["declared_name"]
    assert info["onto_file"]


@pytest.mark.parametrize("name", PACKAGES)
def test_example_ships_gate_assets(name):
    """#619：随仓库分发的示例都带 G3 冒烟断言集与 G4 形状，不再静默 skipped。"""
    assets = package_gate_assets(EXAMPLES / name)
    assert assets["complete"] is True, assets
    assert assets["warnings"] == []


@pytest.mark.parametrize("name", PACKAGES)
def test_example_exposes_only_ctx_factory(name):
    """唯一工厂：有 create_adapter_ctx，没有旧式 create_adapter。

    agent_task 的工厂定义在 adapter.py、由 __init__.py 导入，另两个包直接定义，
    所以定义与导入两处都要看。
    """
    tree = ast.parse((EXAMPLES / name / "__init__.py").read_text(encoding="utf-8"))
    defined = {
        n.name for n in tree.body
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    imported = {
        alias.name for n in tree.body if isinstance(n, ast.ImportFrom)
        for alias in n.names
    }
    exposed = defined | imported
    assert "create_adapter_ctx" in exposed
    assert "create_adapter" not in exposed


def test_onto_playground_loads_from_examples_and_reasons():
    """异构示例不依赖运行态副本：从 examples/ 直接加载即可跑通推理。"""
    pkg = EXAMPLES / "onto_playground"
    cfg = DomainConfig(
        root=EXAMPLES, default="onto_playground", watch_enabled=False,
        watch_interval=0.0, sources={}, servers={},
    )
    engine = OntologyEngine(str(pkg / "onto_playground.owl"))

    adapter = load_domain("onto_playground", engine, settings=cfg)

    assert adapter.NAME == "onto_playground"
    result = adapter.reachability("Capability")
    assert result["capability"] == "Capability"
    assert "channels" in result


def test_onto_playground_g3_real_and_g4_intentional_fail(monkeypatch):
    """#619：onto_playground 的 G3 由 skipped 变为 pass；G4 fail 是刻意保留的样例。"""
    from rdflib import Graph

    from domains import registry
    from reasoner import pipeline_gate

    pkg = EXAMPLES / "onto_playground"
    cfg = DomainConfig(
        root=EXAMPLES, default="onto_playground", watch_enabled=False,
        watch_interval=0.0, sources={}, servers={},
    )
    monkeypatch.setattr(registry, "get_config", lambda refresh=False: cfg)
    monkeypatch.setattr(pipeline_gate, "_domains_dir", lambda: str(EXAMPLES))

    g = Graph()
    g.parse(str(pkg / "onto_playground.owl"), format="xml")
    r = pipeline_gate.run_gates(
        g.serialize(format="turtle"), domain="onto_playground", fail_fast=False,
    )
    trace = {t["gate"]: t for t in r["gate_trace"]}

    assert trace["G1_dl_format"]["status"] == "pass"
    assert trace["G2_consistency"]["status"] == "pass"
    assert trace["G3_materialize_smoke"]["status"] == "pass"
    assert trace["G4_shacl_tests"]["status"] == "fail"
    assert r["overall"] == "fail" and r["failed_at"] == "G4_shacl_tests"

    assertions = {
        a["predicate"]: a
        for a in trace["G3_materialize_smoke"]["evidence"]["assertions"]
    }
    assert {"reachableVia", "declaredBy", "dependsOn"} <= set(assertions)
    assert all(a["ok"] for a in assertions.values())

    violations = trace["G4_shacl_tests"]["evidence"]["violations"]
    by_focus = {(v["focus_node"], v["path"]) for v in violations}
    assert ("experimental_capability", "hasLanding") in by_focus
    assert ("wip_bad_package", "declaresCapability") in by_focus
