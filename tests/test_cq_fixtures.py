"""CQ 运行时夹具（#606）：题集 fixtures 的校验、生成、注入时机与跨日行为。

覆盖：
  - `fixtures` 顶层字段校验（类型 / 未知字段 / 重复 id / 老包缺省）；
  - `valid_until_today` 按 UTC 当天生成证书 + 持有者三元组；
  - 注入必须发生在 owlrl 物化之前（否则 CertifiedAgent 推不出来）；
  - 夹具不写回 raw / 源文件，重载 / 重建仍按当天重新生成；
  - 回归结果只在真的注入时才带 `fixtures_applied`（老包逐字不变）；
  - 日期来自运行时：可控 clock 回拨一天 → 证书失效，T2-11 仍成立而
    R2a / R6a 三题同步变红。
"""

from __future__ import annotations

import json
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from rdflib import Literal, RDF
from rdflib.namespace import XSD

from cq import cq_fixtures, cq_runner, cq_store
from domains.registry import engine_for_domain
from reasoner.engine import OntologyEngine
from reasoner.rules import apply_rules

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "agent_task"
DEMO = "http://ontology.localhost/agent-task#"

FIXTURE = {
    "id": "edge_today",
    "kind": "valid_until_today",
    "holder": "edge_agent_today",
    "issued_by": "sec_team",
    "label": "当天到期合规认证（R2a 边界例载体）",
}


# ---------------------------------------------------------------- 纯函数

def test_validate_fixtures_accepts_contract_shape():
    assert cq_fixtures.validate_fixtures(None) == []
    assert cq_fixtures.validate_fixtures([]) == []
    got = cq_fixtures.validate_fixtures([FIXTURE])
    assert got == [{
        "id": "edge_today",
        "kind": "valid_until_today",
        "holder": "edge_agent_today",
        "issued_by": "sec_team",
        "label": "当天到期合规认证（R2a 边界例载体）",
    }]


@pytest.mark.parametrize("bad, message", [
    ({"id": "x"}, "fixtures 必须是数组"),
    ([{"id": "x", "kind": "valid_until_today"}], "缺少非空字段：holder"),
    ([{"id": "x", "kind": "no_such_kind", "holder": "a"}], "kind 非法"),
    ([{"id": "x", "kind": "valid_until_today", "holder": "a", "extra": 1}],
     "含未知字段：extra"),
    ([{"id": "x", "kind": "valid_until_today", "holder": "a"},
      {"id": "x", "kind": "valid_until_today", "holder": "b"}], "id 重复"),
])
def test_validate_fixtures_rejects_bad_shape(bad, message):
    with pytest.raises(ValueError, match=message):
        cq_fixtures.validate_fixtures(bad)


def test_today_utc_uses_clock_and_normalizes_to_utc():
    assert cq_fixtures.today_utc(lambda: datetime(2026, 12, 13, 23, 59, tzinfo=timezone.utc)) == "2026-12-13"
    # 东八区 12-14 00:30 = UTC 12-13 16:30，日期口径必须按 UTC 取。
    assert cq_fixtures.today_utc(
        lambda: datetime(2026, 12, 14, 0, 30, tzinfo=timezone(timedelta(hours=8)))
    ) == "2026-12-13"


def test_build_generates_certificate_and_holder_triples():
    from rdflib import Namespace
    from rdflib.namespace import RDFS

    ns = Namespace(DEMO)
    triples, applied = cq_fixtures.build(ns, [FIXTURE], today="2026-12-13")
    graph = set(triples)
    cert = ns["cert_edge_today"]
    assert (cert, RDF.type, ns["Certification"]) in graph
    assert (cert, ns["valid_until"], Literal("2026-12-13", datatype=XSD.date)) in graph
    assert (cert, ns["issued_by"], ns["sec_team"]) in graph
    assert (cert, RDFS.label, Literal(FIXTURE["label"])) in graph
    assert (ns["edge_agent_today"], ns["holds_certification"], cert) in graph
    assert applied == [{
        "id": "edge_today",
        "kind": "valid_until_today",
        "holder": "edge_agent_today",
        "certification": "cert_edge_today",
        "date": "2026-12-13",
    }]


# ---------------------------------------------------------------- 存储层

def test_store_preserves_fixtures_and_old_payload_still_passes(tmp_path, monkeypatch):
    monkeypatch.setenv("ONTOLOGY_WORKSPACES_ROOT", str(tmp_path / "workspaces"))
    seed_old = {"suite": "t", "cases": [{
        "id": "T2-11", "cq": "题干", "expected_type": "retrieval",
        "regression": {"query": "ASK { ?s ?p ?o }", "expect": True},
    }]}
    # 老包没有 fixtures：校验通过，返回结果里也不凭空出现该字段。
    old = cq_store.validate_set_payload(seed_old)
    assert "fixtures" not in old
    saved = cq_store.save_set("fixture_domain", seed_old, action="seed")
    assert "fixtures" not in saved
    assert "fixtures" not in cq_store.get_set("fixture_domain")

    with_fixtures = {**seed_old, "fixtures": [FIXTURE]}
    validated = cq_store.validate_set_payload(with_fixtures)
    assert validated["fixtures"] == [cq_fixtures.validate_fixtures([FIXTURE])[0]]
    saved = cq_store.save_set("fixture_domain", with_fixtures, action="import")
    assert saved["fixtures"] == validated["fixtures"]
    assert cq_store.get_set("fixture_domain")["fixtures"] == validated["fixtures"]

    # 单题增删改不传 fixtures → 沿用磁盘上的声明，不被静默丢掉。
    cq_store.save_set("fixture_domain", seed_old, action="save")
    assert cq_store.get_set("fixture_domain")["fixtures"] == validated["fixtures"]


def test_store_rejects_bad_fixtures(tmp_path, monkeypatch):
    monkeypatch.setenv("ONTOLOGY_WORKSPACES_ROOT", str(tmp_path / "workspaces"))
    payload = {"suite": "t", "cases": [], "fixtures": [{"id": "", "kind": "valid_until_today", "holder": "a"}]}
    with pytest.raises(ValueError, match="缺少非空字段：id"):
        cq_store.validate_set_payload(payload)


def test_seed_with_fixtures_carries_through_get_set(tmp_path, monkeypatch):
    monkeypatch.setenv("ONTOLOGY_WORKSPACES_ROOT", str(tmp_path / "workspaces"))
    seed = tmp_path / "cq_tests.json"
    seed.write_text(json.dumps({"suite": "t", "cases": [], "fixtures": [FIXTURE]}), encoding="utf-8")
    seeded = cq_store.get_set("fixture_domain", seed_path=seed)
    assert seeded["fixtures"] == [cq_fixtures.validate_fixtures([FIXTURE])[0]]
    # 播种已落盘：再读不依赖种子文件。
    seed.unlink()
    assert cq_store.get_set("fixture_domain")["fixtures"] == seeded["fixtures"]


# ---------------------------------------------------------------- 种子一致性（#750）

def test_seed_fixtures_consistency_guard_on_save_and_import(tmp_path, monkeypatch):
    monkeypatch.setenv("ONTOLOGY_WORKSPACES_ROOT", str(tmp_path / "workspaces"))
    seed = tmp_path / "cq_tests.json"
    seed.write_text(json.dumps({
        "suite": "t", "cases": [{
            "id": "Q1", "cq": "题干", "expected_type": "retrieval",
            "regression": {"query": "ASK { ?s ?p ?o }", "expect": True},
        }], "fixtures": [FIXTURE],
    }, ensure_ascii=False), encoding="utf-8")
    base = {"suite": "t", "cases": [{
        "id": "Q1", "cq": "题干", "expected_type": "retrieval",
        "regression": {"query": "ASK { ?s ?p ?o }", "expect": True},
    }]}
    other = {**FIXTURE, "holder": "dev_agent"}
    mismatch = {**base, "fixtures": [other]}

    # 显式不一致：保存 / 导入都拒
    with pytest.raises(ValueError, match="与领域包种子不一致"):
        cq_store.save_set("seed_guard", mismatch, seed_path=seed)
    with pytest.raises(ValueError, match="与领域包种子不一致"):
        cq_store.import_set(
            "seed_guard", json.dumps(mismatch).encode("utf-8"), seed_path=seed,
        )
    # 导入整集缺少 fixtures（而种子声明了）：同样拒，避免夹具声明被静默清空
    with pytest.raises(ValueError, match="与领域包种子不一致"):
        cq_store.import_set(
            "seed_guard", json.dumps(base).encode("utf-8"), seed_path=seed,
        )
    # 一致：允许保存；保存时未写 fixtures 的旧题集以种子补齐（迁移）
    saved = cq_store.save_set("seed_guard", base, seed_path=seed)
    assert saved["fixtures"] == cq_fixtures.validate_fixtures([FIXTURE])
    matched = {**base, "fixtures": [FIXTURE]}
    imported = cq_store.import_set(
        "seed_guard", json.dumps(matched).encode("utf-8"), seed_path=seed,
    )
    assert imported["fixtures"] == cq_fixtures.validate_fixtures([FIXTURE])
    # 老包（种子无 fixtures）保持现状：无夹具仍可保存/导入
    plain_seed = tmp_path / "plain_cq_tests.json"
    plain_seed.write_text(json.dumps(base, ensure_ascii=False), encoding="utf-8")
    old = cq_store.save_set("old_guard", base, seed_path=plain_seed)
    assert "fixtures" not in old


# ---------------------------------------------------------------- 引擎注入

def _copy_package(tmp_path: Path, *, fixtures=FIXTURE) -> Path:
    pkg = tmp_path / "agent_task"
    shutil.copytree(EXAMPLE, pkg, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    seed = pkg / "cq_tests.json"
    data = json.loads(seed.read_text(encoding="utf-8"))
    if fixtures is None:
        # 老包（无 fixtures）场景：即使示例种子已带夹具，也在临时副本里移除。
        data.pop("fixtures", None)
    else:
        data["fixtures"] = fixtures if isinstance(fixtures, list) else [fixtures]
    seed.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return pkg


def _engine(pkg: Path, *, clock=None):
    engine = engine_for_domain(
        "agent_task", pkg / "agent_task_ontology.owl",
        package_dir=pkg, clock=clock,
    )
    apply_rules(engine, sorted((pkg / "rules").glob("*.ttl")))
    return engine


def _clock(day):
    return lambda: day


def test_fixture_is_injected_before_materialization(tmp_path):
    pkg = _copy_package(tmp_path)
    engine = _engine(pkg)
    ns = engine.NS
    cert = ns["cert_edge_today"]
    assert engine.fixtures_applied == [{
        "id": "edge_today",
        "kind": "valid_until_today",
        "holder": "edge_agent_today",
        "certification": "cert_edge_today",
        "date": cq_fixtures.today_utc(),
    }]
    # 证书 / 持有关系进图，但 raw 快照不含夹具（保存 / 导出包不会写回）。
    assert (cert, RDF.type, ns["Certification"]) in engine.g
    assert (ns["edge_agent_today"], ns["holds_certification"], cert) in engine.g
    assert (cert, None, None) not in engine.raw
    # 物化把 holds_certification 的 rdfs:domain 推成 Agent，CertifiedAgent 靠
    # owlrl 等价类推出——这正是「注入必须在物化前」的直接证据。
    assert (ns["edge_agent_today"], RDF.type, ns["Agent"]) in engine.g
    assert (ns["edge_agent_today"], RDF.type, ns["CertifiedAgent"]) in engine.g
    # 规则层（R2a）也看到了当天证书。
    assert (ns["edge_agent_today"], ns["cert_valid"], Literal(True)) in engine.g


def test_reload_and_rebuild_keep_fixtures_without_touching_raw(tmp_path):
    pkg = _copy_package(tmp_path)
    engine = _engine(pkg)
    cert = engine.NS["cert_edge_today"]

    engine.rebuild_graph()
    assert (cert, None, None) in engine.g
    assert (cert, None, None) not in engine.raw
    assert engine.fixtures_applied

    # reload 从源文件重建：夹具按当天重新生成，raw 仍然干净。
    result = engine.reload()
    assert result["status"] == "ok"
    assert (cert, None, None) in engine.g
    assert (cert, None, None) not in engine.raw


def test_engine_without_fixtures_is_unchanged(tmp_path):
    pkg = _copy_package(tmp_path, fixtures=None)
    engine = _engine(pkg)
    assert engine.fixtures_applied == []
    assert not list(engine.g.triples((engine.NS["cert_edge_today"], None, None)))
    # 老包：与直接构造的引擎结果一致（同一份本体 + 同一组规则）。
    plain = OntologyEngine(str(pkg / "agent_task_ontology.owl"))
    apply_rules(plain, sorted((pkg / "rules").glob("*.ttl")))
    old = cq_runner.run_suite(plain, _bank_cases(pkg), "t")
    new = cq_runner.run_suite(engine, _bank_cases(pkg), "t")
    old.pop("ran_at")
    new.pop("ran_at")
    assert new == old
    assert "fixtures_applied" not in new


def test_run_suite_exposes_fixtures_applied_only_when_injected(tmp_path):
    pkg = _copy_package(tmp_path)
    engine = _engine(pkg)
    case = {"id": "x", "cq": "x", "expected_type": "derived",
            "regression": {"query": "ASK { ?s ?p ?o }", "expect": True}}
    run = cq_runner.run_suite(engine, [case], "t")
    assert run["fixtures_applied"] == engine.fixtures_applied
    assert run["pass"] == 1

    plain = _engine(_copy_package(tmp_path / "plain", fixtures=None))
    run = cq_runner.run_suite(plain, [case], "t")
    assert "fixtures_applied" not in run


# ---------------------------------------------------------------- 跨日联动

def _bank_cases(pkg: Path) -> list[dict]:
    return json.loads((pkg / "cq_tests.json").read_text(encoding="utf-8"))["cases"]


def _linked_cases() -> list[dict]:
    """题集里的 5 条补例（T2-11 同批联动）：依当天证书的 R2a/R6a 边界题与负例。"""
    return [
        {
            "id": "T2-21", "cq": "哪些智能体持有未过期认证（cert_valid）？",
            "expected_type": "derived", "rule": "R2a",
            "regression": {
                "query": f"SELECT ?a WHERE {{ ?a <{DEMO}cert_valid> true }}",
                "expect": {"type": "set_exact", "values": sorted(
                    ["deploy_agent", "dev_agent", "edge_agent_today", "req_agent", "test_agent"]
                )},
            },
        },
        {
            "id": "T2-22", "cq": "未持证的初级研发会被误判为有效认证吗？",
            "expected_type": "negative", "rule": "R2a",
            "regression": {
                "query": f"ASK {{ <{DEMO}junior_dev> <{DEMO}cert_valid> true }}",
                "expect": False,
            },
        },
        {
            "id": "T2-23", "cq": "当天到期的认证边界：edge_agent_today 是否有效？",
            "expected_type": "derived", "rule": "R2a", "case_kind": "boundary",
            "regression": {
                "query": f"ASK {{ <{DEMO}edge_agent_today> <{DEMO}cert_valid> true }}",
                "expect": True,
            },
        },
        {
            "id": "T2-24", "cq": "敏感数据报表开发任务谁有复核资格（can_review）？",
            "expected_type": "derived", "rule": "R6a",
            "regression": {
                "query": (
                    f"SELECT ?a WHERE {{ ?a <{DEMO}can_review> "
                    f"<{DEMO}t_compliance_dev> }}"
                ),
                "expect": {"type": "set_exact", "values": sorted(
                    ["deploy_agent", "dev_agent", "edge_agent_today", "req_agent", "test_agent"]
                )},
            },
        },
        {
            "id": "T2-25", "cq": "未持证的初级研发能复核高风险任务吗？",
            "expected_type": "negative", "rule": "R6a",
            "regression": {
                "query": f"ASK {{ <{DEMO}junior_dev> <{DEMO}can_review> ?t }}",
                "expect": False,
            },
        },
    ]


def _bank_with_linked(pkg: Path) -> list[dict]:
    cases = _bank_cases(pkg)
    for case in cases:
        if case.get("id") == "T2-11":
            case["regression"]["expect"]["values"] = sorted(
                ["deploy_agent", "dev_agent", "edge_agent_today", "req_agent", "test_agent"]
            )
    by_id = {case.get("id") for case in cases}
    cases.extend(case for case in _linked_cases() if case["id"] not in by_id)
    return cases


def _states(run: dict) -> dict[str, str]:
    return {case["id"]: case["state"] for case in run["cases"]}


def test_any_day_passes_and_clock_back_one_day_flips_only_date_bound_cases(tmp_path):
    # #750：直接使用领域包种子副本（不额外注入 fixtures），验证种子是唯一来源。
    pkg = tmp_path / "agent_task"
    shutil.copytree(EXAMPLE, pkg, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    assert cq_fixtures.read_fixtures(pkg / "cq_tests.json") == cq_fixtures.validate_fixtures([FIXTURE])
    bank = _bank_with_linked(pkg)
    assert len(bank) == 25

    today = datetime.now(timezone.utc)
    tomorrow = today + timedelta(days=1)
    yesterday = today - timedelta(days=1)

    engine_today = _engine(pkg, clock=_clock(today))
    assert engine_today.fixtures_applied, "领域包种子声明应注入运行时夹具"
    assert engine_today.fixtures_applied[0]["date"] == cq_fixtures.today_utc(_clock(today))
    run_today = cq_runner.run_suite(engine_today, bank, "t")
    assert run_today["total"] == 25
    assert run_today["pass"] == 25, [
        case for case in run_today["cases"] if case["state"] != "pass"
    ]
    assert run_today["fixtures_applied"] == engine_today.fixtures_applied
    by_id = {case["id"]: case for case in run_today["cases"]}
    assert "edge_agent_today" in by_id["T2-11"]["detail"]["actual"]
    assert "edge_agent_today" in by_id["T2-21"]["detail"]["actual"]
    assert by_id["T2-23"]["detail"]["actual"] is True
    assert "edge_agent_today" in by_id["T2-24"]["detail"]["actual"]

    # 时钟前进一天：夹具自己也前进，仍全部通过——证明预期没绑死在某个日期。
    run_tomorrow = cq_runner.run_suite(_engine(pkg, clock=_clock(tomorrow)), bank, "t")
    assert run_tomorrow["pass"] == 25

    # 回拨一天：证书按昨天生成 → 当天边界失效。T2-11 是 OWL 等价类（只看
    # 有没有认证），仍然通过；恰是当天到期的 T2-21 / T2-23 / T2-24 变红。
    run_yesterday = cq_runner.run_suite(_engine(pkg, clock=_clock(yesterday)), bank, "t")
    states = _states(run_yesterday)
    assert states["T2-11"] == "pass"
    for case_id in ("T2-21", "T2-23", "T2-24"):
        assert states[case_id] == "fail", (case_id, states[case_id])
    assert states["T2-22"] == "pass"
    assert states["T2-25"] == "pass"
    assert run_yesterday["fail"] == 3
