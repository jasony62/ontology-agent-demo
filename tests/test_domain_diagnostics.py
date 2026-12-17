"""`domain doctor` / `domain check` / `domain scaffold`（#554 / #555 / #557）。

全部使用 tmp 运行态 root，不碰真实 `domains/`；HTTP 由桩函数注入，不启动服务。
"""

import argparse
import importlib.util
import json
import os
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

AGENT_TASK = ROOT / "examples" / "agent_task"
MINIMAL = ROOT / "examples" / "_minimal"


def _load_ctl():
    path = ROOT / "scripts" / "ontologyctl.py"
    spec = importlib.util.spec_from_file_location("ontologyctl_diag_under_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def ctl(tmp_path, monkeypatch):
    module = _load_ctl()
    monkeypatch.setattr(module, "PROJECT_ROOT", str(tmp_path))
    monkeypatch.delenv("ONTOLOGY_DOMAINS_ROOT", raising=False)
    monkeypatch.delenv("ONTOLOGY_DOMAIN", raising=False)
    return module


def _args(**kw):
    return argparse.Namespace(**kw)


def _install(src: Path, root: Path, name: str | None = None):
    from domains.installer import install

    return install(str(src), root=root, name=name)


def _healthy_http(name: str):
    def http(method, path, payload=None):
        if path == "/api/health":
            return {"status": 200, "body": {
                "domain": name, "epoch": f"{name}:abc", "content_hash": "abc",
                "system_version": "0.0.0", "loaded_at": "t", "drift": False,
            }}
        if path == "/api/domains/current/mcp-sync":
            return {"status": 200, "body": {
                "api_domain": name, "synced": True,
                "api_epoch": f"{name}:abc", "mcp_epoch": f"{name}:abc",
                "tools": 32, "reason": None,
            }}
        return {"status": 404, "body": {}}
    return http


def _offline_http(method, path, payload=None):
    return {"status": 0, "error": "connection refused"}


def _by_check(result: dict) -> dict:
    return {item["check"]: item for item in result["checks"]}


# ---------------------------------------------------------------- doctor


def test_doctor_passes_when_install_record_and_sync_agree(ctl, tmp_path, monkeypatch):
    runtime = tmp_path / "domains"
    _install(AGENT_TASK, runtime)
    monkeypatch.setattr(ctl, "_http", _healthy_http("agent_task"))

    result = ctl._domain_doctor(_args(pkg="agent_task", name=None, to=str(runtime)))

    checks = _by_check(result)
    assert result["exit_code"] == 0, json.dumps(result, ensure_ascii=False, indent=2)
    assert checks["install_record"]["ok"] == "pass"
    assert checks["drift"]["ok"] == "pass"
    assert checks["contract"]["ok"] == "pass"
    assert checks["mcp_sync"]["ok"] == "pass"
    assert checks["version"]["ok"] == "pass"
    assert checks["version"]["evidence"]["epoch"] == "agent_task:abc"


def test_doctor_flags_drift_after_installed_copy_changes(ctl, tmp_path, monkeypatch):
    runtime = tmp_path / "domains"
    _install(AGENT_TASK, runtime)
    monkeypatch.setattr(ctl, "_http", _healthy_http("agent_task"))
    config = runtime / "agent_task" / "config.json"
    config.write_text(config.read_text(encoding="utf-8") + "\n", encoding="utf-8")

    result = ctl._domain_doctor(_args(pkg="agent_task", name=None, to=str(runtime)))

    checks = _by_check(result)
    assert checks["drift"]["ok"] == "fail"
    assert checks["drift"]["evidence"]["drift"] is True
    assert result["exit_code"] == 1


def test_doctor_without_install_record_is_unknown_not_pass(ctl, tmp_path, monkeypatch):
    runtime = tmp_path / "domains"
    runtime.mkdir()
    shutil.copytree(AGENT_TASK, runtime / "agent_task",
                    ignore=shutil.ignore_patterns("__pycache__"))
    monkeypatch.setattr(ctl, "_http", _healthy_http("agent_task"))

    result = ctl._domain_doctor(_args(pkg="agent_task", name=None, to=str(runtime)))

    checks = _by_check(result)
    assert checks["install_record"]["ok"] == "unknown"
    assert checks["drift"]["ok"] == "unknown"
    assert checks["contract"]["ok"] == "pass"
    assert result["exit_code"] == 2


def test_doctor_api_unreachable_is_unknown_and_actionable(ctl, tmp_path, monkeypatch):
    runtime = tmp_path / "domains"
    _install(AGENT_TASK, runtime)
    monkeypatch.setattr(ctl, "_http", _offline_http)

    result = ctl._domain_doctor(_args(pkg="agent_task", name=None, to=str(runtime)))

    checks = _by_check(result)
    assert checks["mcp_sync"]["ok"] == "unknown"
    assert checks["version"]["ok"] == "unknown"
    assert checks["mcp_sync"]["next_command"] == "make run"
    assert result["exit_code"] == 2


def test_doctor_is_read_only(ctl, tmp_path, monkeypatch):
    from domains.registry import tree_hash

    runtime = tmp_path / "domains"
    _install(AGENT_TASK, runtime)
    monkeypatch.setattr(ctl, "_http", _healthy_http("agent_task"))
    pkg = runtime / "agent_task"
    before = tree_hash(pkg)

    ctl._domain_doctor(_args(pkg="agent_task", name=None, to=str(runtime)))

    assert tree_hash(pkg) == before


def test_doctor_unknown_domain_is_actionable(ctl, tmp_path):
    result = ctl._domain_doctor(_args(pkg="nope", name=None, to=str(tmp_path)))

    assert result["ok"] is False
    assert result["exit_code"] == 1
    assert "未安装" in result["error"]


# ---------------------------------------------------------------- check


def test_check_all_reports_six_tasks_without_aggregate_score(ctl):
    result = ctl._domain_check(_args(
        src=str(AGENT_TASK), name="agent_task", task=None, all=True, to=None,
    ))

    tasks = {item["task"]: item for item in result["tasks"]}
    assert list(tasks) == ["T1", "T2", "T3", "T4", "T5", "T6"]
    assert tasks["T2"]["result"] == "pass"
    assert tasks["T3"]["result"] == "pass"
    assert tasks["T5"]["result"] == "pass"
    assert tasks["T1"]["result"] == "manual"
    assert tasks["T4"]["result"] == "manual"
    assert tasks["T6"]["result"] == "manual"
    assert result["summary"] == {"ok": False, "pass": 3, "fail": 0, "manual": 3, "exit_code": 2}
    assert result["exit_code"] == 2


def test_check_single_task_still_returns_unified_shape(ctl):
    result = ctl._domain_check(_args(
        src=str(AGENT_TASK), name="agent_task", task=["T5"], all=False, to=None,
    ))

    assert [item["task"] for item in result["tasks"]] == ["T5"]
    entry = result["tasks"][0]
    assert set(entry) == {"task", "gate", "result", "evidence", "fix"}
    assert entry["result"] == "pass"


def test_check_fails_on_broken_ontology(ctl, tmp_path):
    broken = tmp_path / "broken_domain"
    shutil.copytree(AGENT_TASK, broken, ignore=shutil.ignore_patterns("__pycache__"))
    (broken / "agent_task_ontology.owl").write_text("<rdf:RDF><unclosed>", encoding="utf-8")

    result = ctl._domain_check(_args(
        src=str(broken), name="broken_domain", task=["T2", "T3"], all=False, to=None,
    ))

    tasks = {item["task"]: item for item in result["tasks"]}
    assert tasks["T2"]["result"] == "fail"
    assert tasks["T3"]["result"] == "fail"
    # 统一走 rdf_format.parse_graph 后报错带格式提示，不再是裸 SAX 异常。
    assert "无法解析本体文件" in tasks["T3"]["evidence"]["error"]
    assert result["exit_code"] == 1


def test_check_accepts_turtle_ontology_with_owl_suffix(ctl, tmp_path):
    """#616：诊断路径与引擎一致按内容识别格式。

    Turtle 语法存成 `.owl` 后缀：引擎能加载推理，T2/T3 也必须通过，
    且证据里的结构与物化计数与引擎路径一致。
    """
    from rdflib import Graph, OWL, RDF, RDFS
    from reasoner.engine import OntologyEngine

    pkg = tmp_path / "turtle_in_owl"
    shutil.copytree(AGENT_TASK, pkg, ignore=shutil.ignore_patterns("__pycache__"))
    onto = pkg / "agent_task_ontology.owl"
    source = Graph()
    source.parse(str(onto), format="xml")
    onto.write_text(source.serialize(format="turtle"), encoding="utf-8")

    result = ctl._domain_check(_args(
        src=str(pkg), name="turtle_in_owl", task=["T2", "T3"], all=False, to=None,
    ))

    tasks = {item["task"]: item for item in result["tasks"]}
    assert tasks["T2"]["result"] == "pass"
    t3 = tasks["T3"]
    assert t3["result"] == "pass"
    assert result["exit_code"] == 0

    engine = OntologyEngine(str(onto))
    evidence = t3["evidence"]
    classes = set(engine.raw.subjects(RDF.type, OWL.Class)) | set(
        engine.raw.objects(None, RDFS.subClassOf)
    )
    individuals = set(engine.raw.subjects(RDF.type, OWL.NamedIndividual))
    assert evidence["classes"] == len(classes)
    assert evidence["individuals"] == len(individuals)
    accounting = engine.triple_accounting()
    assert evidence["asserted"] == accounting["declared_file"]
    assert evidence["inferred"] == accounting["inferred"]
    assert accounting["asserted_in_graph"] + accounting["inferred"] == accounting["triples"]
    from domains.diagnostics import TASK_FIXES
    assert "Turtle" in TASK_FIXES["T3"]


def test_check_fails_when_contract_is_broken(ctl, tmp_path):
    broken = tmp_path / "broken_contract"
    shutil.copytree(AGENT_TASK, broken, ignore=shutil.ignore_patterns("__pycache__"))
    adapter = broken / "adapter.py"
    adapter.write_text(
        adapter.read_text(encoding="utf-8").replace(
            "def create_adapter_ctx", "def _gone_adapter"
        ),
        encoding="utf-8",
    )

    result = ctl._domain_check(_args(
        src=str(broken), name="broken_contract", task=["T5"], all=False, to=None,
    ))

    assert result["tasks"][0]["result"] == "fail"
    assert "create_adapter_ctx" in result["tasks"][0]["evidence"]["error"]


def test_check_runs_real_engine_smoke_only_for_installed_copy(ctl, tmp_path):
    runtime = tmp_path / "domains"
    _install(AGENT_TASK, runtime)

    installed = ctl._domain_check(_args(
        src=str(runtime / "agent_task"), name="agent_task", task=["T5"], all=False,
        to=str(runtime),
    ))
    assert installed["tasks"][0]["evidence"]["engine_activation"] == "pass"

    source = ctl._domain_check(_args(
        src=str(AGENT_TASK), name="agent_task", task=["T5"], all=False, to=str(runtime),
    ))
    assert source["tasks"][0]["evidence"]["engine_activation"].startswith("skipped")


def test_check_rejects_unknown_task(ctl):
    result = ctl._domain_check(_args(
        src=str(AGENT_TASK), name="agent_task", task=["T9"], all=False, to=None,
    ))

    assert result["ok"] is False
    assert "未知任务" in result["error"]


# ---------------------------------------------------------------- T4 分派（#602）


def _t4_entry(ctl, pkg: Path, name: str) -> dict:
    result = ctl._domain_check(_args(
        src=str(pkg), name=name, task=["T4"], all=False, to=None,
    ))
    return result["tasks"][0]


def test_check_t4_rule_dispatch_matches_coverage_matrix(ctl):
    from domains import rules_catalog

    entry = _t4_entry(ctl, AGENT_TASK, "agent_task")
    evidence = entry["evidence"]

    assert entry["result"] == "manual"
    assert list(entry) == ["task", "gate", "result", "evidence", "fix"]
    assert set(evidence) == {
        "summary", "by_rule", "by_case", "human_review", "old_shape_note",
    }
    assert set(evidence["summary"]) == {
        "verifiable", "evidence", "undecided", "unknown",
    }

    report = rules_catalog.coverage_rules(AGENT_TASK, domain="agent_task")
    matrix = {row["id"]: row for row in report["matrix"]}
    rows = {row["id"]: row for row in evidence["by_rule"]}
    assert list(rows) == list(matrix)
    for rid, row in matrix.items():
        item = rows[rid]
        if row["missing"]:
            assert item["verdict"] == "unknown" and item["detail"] == "missing_rule"
            continue
        if row["positive"] + row["negative"] + row["boundary"] == 0:
            assert item["verdict"] == "unknown" and item["detail"] == "no_case"
            continue
        assert item["verdict"] == "verifiable"
        assert ("no_negative" in item["gaps"]) == (row["negative"] == 0)
        assert ("no_boundary" in item["gaps"]) == (row["boundary"] == 0)

    assert rows["R2a"]["detail"] == "no_case"
    assert rows["R6a"]["detail"] == "no_case"
    assert "no_negative" in rows["R2"]["gaps"]


def test_check_t4_case_dispatch_and_fix_text(ctl):
    entry = _t4_entry(ctl, AGENT_TASK, "agent_task")
    evidence = entry["evidence"]

    # agent_task 20 题：13 道 set_exact + 7 道 bool，全部可判。
    assert evidence["summary"] == {
        "verifiable": 20, "evidence": 0, "undecided": 0, "unknown": 0,
    }
    assert len(evidence["by_case"]) == 20
    assert {item["expect_kind"] for item in evidence["by_case"]} == {
        "set_exact", "bool",
    }
    assert all(item["source"] == "cq_tests" for item in evidence["by_case"])
    assert all(item["run_via"] == "cq regression" for item in evidence["by_case"])
    assert evidence["human_review"] == []
    assert evidence["old_shape_note"] is None
    # CLI 文本出口：可判但未跑，不伪装成已解决。
    assert "可判 20（未跑）" in entry["fix"]


def test_check_t4_contract_checks_dispatch_counts(ctl, tmp_path):
    pkg = tmp_path / "checks_domain"
    shutil.copytree(AGENT_TASK, pkg, ignore=shutil.ignore_patterns("__pycache__"))
    checks = {"checks": [
        {"id": "C-01", "mode": "info", "expect": {"type": "set_exact", "values": []}},
        {"id": "C-02", "mode": "info"},
        {"id": "C-03", "mode": "info"},
        {"id": "C-04", "mode": "info"},
        {"id": "C-05", "mode": "decision"},
        {"id": "C-06", "expect": {"type": "max_rows", "value": 0}},
        {"id": "C-07", "expect": {"type": "max_rows", "value": 0}},
        {"id": "C-08", "expect": {"type": "max_rows", "value": 0}},
        {"id": "C-09", "expect": {"type": "max_rows", "value": 0}},
    ]}
    (pkg / "checks.json").write_text(
        json.dumps(checks, ensure_ascii=False), encoding="utf-8",
    )

    entry = _t4_entry(ctl, pkg, "checks_domain")
    evidence = entry["evidence"]
    dispatched = [item for item in evidence["by_case"] if item["source"] == "checks"]

    assert [item["id"] for item in dispatched] == [f"C-0{i}" for i in range(1, 10)]
    assert [item["verdict"] for item in dispatched].count("evidence") == 4
    assert [item["verdict"] for item in dispatched].count("undecided") == 1
    assert [item["verdict"] for item in dispatched].count("unknown") == 4
    assert [item["verdict"] for item in dispatched].count("verifiable") == 0
    assert all(
        item["detail"] == "unsupported_operator"
        for item in dispatched if item["verdict"] == "unknown"
    )
    assert evidence["human_review"] == ["C-05"]
    # 汇总 = 20 道题 + 9 条 checks；规则层不并进来。
    assert evidence["summary"] == {
        "verifiable": 20, "evidence": 4, "undecided": 1, "unknown": 4,
    }
    assert entry["result"] == "manual"
    assert "可判 20（未跑）" in entry["fix"]


def test_check_t4_unreadable_checks_do_not_abort(ctl, tmp_path):
    pkg = tmp_path / "bad_checks"
    shutil.copytree(AGENT_TASK, pkg, ignore=shutil.ignore_patterns("__pycache__"))
    (pkg / "checks.json").write_text("{not json", encoding="utf-8")

    entry = _t4_entry(ctl, pkg, "bad_checks")
    evidence = entry["evidence"]

    assert entry["result"] == "manual"
    assert evidence["summary"]["unknown"] == 1
    assert evidence["by_case"][-1]["id"] == "checks.json"
    assert evidence["by_case"][-1]["detail"] == "unreadable"


def test_check_t4_old_package_falls_back_to_string_evidence(ctl):
    from domains import diagnostics

    entry = _t4_entry(ctl, MINIMAL, "_minimal")

    # 老包：无 manifest、无 case_kind → evidence 退回原字符串，逐字兼容。
    assert entry["result"] == "manual"
    assert isinstance(entry["evidence"], str)
    assert entry["evidence"] == diagnostics._T4_MANUAL_EVIDENCE
    assert entry["fix"] == diagnostics.TASK_FIXES["T4"]
    assert "可判" not in entry["fix"]


# ---------------------------------------------------------------- scaffold


def test_scaffold_defaults_to_workspace_and_installs(ctl, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    result = ctl._domain_scaffold(_args(name="acme_demo", dir=None))

    assert result["ok"] is True, result
    target = tmp_path / "acme_demo"
    assert Path(result["path"]) == target
    assert result["next_command"] == "domain check --all"
    files = {path.name for path in target.iterdir()}
    assert {"__init__.py", "acme_demo.owl", "config.json", "guide.json",
            "cq_tests.json", "mcp.py"} <= files

    # 判据 2：生成物里不能出现样例领域的业务词 / 类名 / IRI
    blob = "\n".join(path.read_text(encoding="utf-8") for path in target.rglob("*") if path.is_file())
    assert "agent_task" not in blob
    assert "onto_playground" not in blob
    assert "can_execute" not in blob

    # 判据 1：不改任何文件即可安装
    runtime = tmp_path / "runtime"
    installed = _install(target, runtime)
    assert installed["name"] == "acme_demo"
    assert (runtime / "acme_demo" / "acme_demo.owl").is_file()

    # #666：骨架自带可加载的 graph_layout，新领域默认按类 / 个体两栏梳理
    from ontology_plugin_sdk import load_domain_config

    config = json.loads((target / "config.json").read_text(encoding="utf-8"))
    layout = config["graph_layout"]
    assert layout["default_view"] == "materialized"
    layers = layout["profiles"]["materialized"]["layers"]
    assert [layer["key"] for layer in layers] == ["class", "individual"]
    assert load_domain_config(target / "config.json").config.get("graph_layout") == layout


def test_scaffold_honours_dir_option(ctl, tmp_path):
    parent = tmp_path / "workspace"

    result = ctl._domain_scaffold(_args(name="acme_demo", dir=str(parent)))

    assert result["ok"] is True
    assert (parent / "acme_demo" / "__init__.py").is_file()


def test_scaffold_refuses_to_overwrite_existing_dir(ctl, tmp_path):
    parent = tmp_path / "workspace"
    (parent / "acme_demo").mkdir(parents=True)

    result = ctl._domain_scaffold(_args(name="acme_demo", dir=str(parent)))

    assert result["ok"] is False
    assert "目标已存在" in result["error"]


def test_scaffold_self_check_failure_leaves_no_half_package(ctl, tmp_path, monkeypatch):
    from domains import diagnostics

    monkeypatch.setattr(diagnostics, "scaffold_files", lambda name: {"guide.json": "{}"})

    result = ctl._domain_scaffold(_args(name="acme_demo", dir=str(tmp_path)))

    assert result["ok"] is False
    assert "自检失败" in result["error"]
    assert not (tmp_path / "acme_demo").exists()
    assert not list(tmp_path.glob(".scaffold-*"))
