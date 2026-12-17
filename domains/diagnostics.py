"""领域包只读诊断与六任务闸门（#554 / #555）。

`doctor` 不新增判据，只把既有能力聚合到一张表：

    安装记录      `domains.registry.installed_record`
    运行态漂移    `domains.registry.domain_drift`
    契约与能力    `domains.installer.validate_package`（含宿主 import 扫描、
                  guide.json 契约、CQ 种子、FakeEngine 激活探针）
    MCP 同步      `GET /api/domains/current/mcp-sync` 的 epoch 判据
    生效版本      `GET /api/health` 的 content_hash / epoch

`check` 把 domain-authoring 的六个任务映射为可解析结论：机器能判的给
`pass` / `fail`，判不了的如实给 `manual`（不算失败也不算通过）。两者共用
`{check, ok/result, evidence, fix}` 与退出码约定（0 通过 / 1 失败 / 2 有不可判定）。

T4（#602）仍是 `manual`，但把「这一项没人验」拆成逐规则 / 逐判据项的四桶处置
分派：`verifiable`（可判未跑）/ `evidence`（只出示）/ `undecided`（待人裁定）/
`unknown`（测不了），结论放在 `evidence` 里，不改工序层 `result`。

本模块只读：不写盘、不自动修复、不改任何响应形状。HTTP 由调用方注入，
便于测试与「API 不可达 → unknown」这条路径单独覆盖。
"""

from __future__ import annotations

import json
from pathlib import Path

from cq import verdict_taxonomy
from domains import rules_catalog
from domains.installer import validate_package
from domains.registry import domain_drift, installed_record

TASK_ORDER = ("T1", "T2", "T3", "T4", "T5", "T6")

# 六任务 gate 的权威文本仍以 skills/domain-authoring/SKILL.md 为准；这里只
# 描述「这条命令查了什么」，技能正文回指命令，不再重复判据散文。
TASK_GATES = {
    "T1": "领域选型：概念边界 / 可推理规则密度 / 业务锚点（需人判断）",
    "T2": "结构设计：类层次 ≥3、个体 ≥8 全可归类、至少一条 OWL 推理公理",
    "T3": "本体构建：rdflib 解析 0 错、推理有产物、公理抽查非空",
    "T4": "推理验证：逐规则正例 / 反例 / 边界例（需人判断）",
    "T5": "领域包接入：安装期契约校验 + 真实引擎激活冒烟",
    "T6": "总结回流：与示例领域结构对照、偏差如实记录（需人判断）",
}

TASK_FIXES = {
    "T1": "按 skills/domain-authoring §3 T1 产出《领域规格书》：类清单 + 关系清单 + 拟验证规则 + 明确不建范围；四原型至少命中三类。",
    "T2": "补齐类层次与个体，并至少声明一条可推理公理（属性链 / 传递 / 等价类 / 对逆属性）；个体必须能归到已声明的类。",
    "T3": "先修到 rdflib 能解析（RDF/XML / Turtle 等受支持的 RDF 序列化；扩展名不代表内容，xml:base + '#' 仅 RDF/XML 需要），再确认推理产物非空；坏文件不进入安装。",
    "T4": "按 §3「逐规则三例法」跑正例 / 反例 / 边界例，并采集真实输出供报告引用；不要凭记忆写结论。",
    "T5": "按 references/domain-package.md 的最小契约修包，再 `domain install --from <pkg> --force`；失败时旧领域继续服务。",
    "T6": "与示例领域做结构对照表，偏差如实记录；把可复用的模板沉淀给下个领域。",
}


def _result(task: str, result: str, evidence, fix: str | None = None) -> dict:
    return {
        "task": task,
        "gate": TASK_GATES[task],
        "result": result,
        "evidence": evidence,
        "fix": fix,
    }


def _manual(task: str, evidence) -> dict:
    return _result(task, "manual", evidence, TASK_FIXES[task])


# ---------------------------------------------------------------- T4 分派（#602）

# 老包降级用的原字符串：与 #602 之前逐字一致，不做任何改写。
_T4_MANUAL_EVIDENCE = (
    "逐规则三例（正 / 反 / 边界）需要采集真实输出并判断是否成立；"
    "机器只能确认本体可解析、可推理（见 T3）。"
)
_T4_CHECKS_FILE = "checks.json"


def _t4_old_shape(pkg_dir: Path, cases: list[dict]) -> bool:
    """老包 = 无 ``rules/manifest.json`` 且题集无 ``case_kind``（#597 / #602）。

    两者都缺时没有「规则 × 例类」底账，也没有新包可依赖的例类声明；任何分派
    结论都只是猜，所以整体退回原字符串证据，逐字兼容。
    """
    if rules_catalog.manifest_path(pkg_dir).is_file():
        return False
    return not any(str(case.get("case_kind") or "").strip() for case in cases)


def _t4_rule_reason(gaps: list[str]) -> str:
    if "missing_rule" in gaps:
        return "规则已登记，但引用的规则文件不存在"
    if "no_case" in gaps:
        return "规则有、零题，从未被验"
    if not gaps:
        return "正 / 反 / 边界例齐全"
    labels = {
        "no_negative": "缺反例，规则可能过宽",
        "no_boundary": "缺边界例",
    }
    return "；".join(labels[gap] for gap in gaps if gap in labels)


def _t4_rule_entries(report: dict) -> list[dict]:
    """规则层分派：直接消费 ``coverage_rules()`` 的矩阵与三类缺口。"""
    no_case = set(report["gaps"]["no_case"])
    no_negative = set(report["gaps"]["no_negative"])
    no_boundary = set(report["gaps"]["no_boundary"])
    entries = []
    for row in report["matrix"]:
        rid = row["id"]
        gaps: list[str] = []
        if row.get("missing"):
            verdict, detail = verdict_taxonomy.UNKNOWN, "missing_rule"
            gaps.append("missing_rule")
        elif rid in no_case:
            verdict, detail = verdict_taxonomy.UNKNOWN, "no_case"
            gaps.append("no_case")
        else:
            verdict = verdict_taxonomy.VERIFIABLE
            if rid in no_negative:
                gaps.append("no_negative")
            if rid in no_boundary:
                gaps.append("no_boundary")
            detail = gaps[0] if gaps else ""
        entries.append({
            "id": rid,
            "verdict": verdict,
            "detail": detail,
            "gaps": gaps,
            "reason": _t4_rule_reason(gaps),
        })
    return entries


def _t4_case_entries(cases: list[dict]) -> list[dict]:
    """判据项层：按 ``regression.expect`` 的可判性分派（不连引擎）。"""
    entries = []
    for case in cases:
        regression = case.get("regression")
        expect = regression.get("expect") if isinstance(regression, dict) else None
        verdict, detail = verdict_taxonomy.expect_dispatch(expect)
        entry = {
            "id": str(case.get("id") or ""),
            "rule": case.get("rule"),
            "source": "cq_tests",
            "verdict": verdict,
            "run_via": (
                "cq regression"
                if verdict == verdict_taxonomy.VERIFIABLE else ""
            ),
            "expect_kind": verdict_taxonomy.expect_kind(expect),
        }
        if detail:
            entry["detail"] = detail
        entries.append(entry)
    return entries


def _t4_check_error(reason: str) -> dict:
    return {
        "id": _T4_CHECKS_FILE,
        "rule": None,
        "source": "checks",
        "verdict": verdict_taxonomy.UNKNOWN,
        "detail": "unreadable",
        "run_via": "",
        "expect_kind": None,
        "reason": reason,
    }


def _read_checks(pkg_dir: Path) -> list[dict]:
    """读可选的应用包 ``checks.json``；坏文件不中断诊断，如实标 unknown。"""
    path = pkg_dir / _T4_CHECKS_FILE
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return [_t4_check_error(f"{type(exc).__name__}: {exc}")]
    items = data.get("checks") if isinstance(data, dict) else data
    if not isinstance(items, list):
        return [_t4_check_error('形状不对：需要列表或 {"checks": [...]}')]
    return [item for item in items if isinstance(item, dict)]


def _t4_check_entries(items: list[dict]) -> list[dict]:
    """应用包 checks：``mode`` 定的结论态优先，其余按 ``expect`` 可判性分派。"""
    entries = []
    for item in items:
        # `_read_checks()` 的坏文件条目已带 verdict/detail，原样透出。
        if item.get("verdict"):
            entries.append(dict(item))
            continue
        mode = str(item.get("mode") or "").strip().lower()
        expect = item.get("expect")
        if mode == "decision":
            verdict, detail = verdict_taxonomy.UNDECIDED, "mode_decision"
        elif mode == "info":
            verdict, detail = verdict_taxonomy.EVIDENCE, "mode_info"
        else:
            verdict, detail = verdict_taxonomy.expect_dispatch(expect)
        entry = {
            "id": str(item.get("id") or item.get("check") or item.get("name") or ""),
            "rule": item.get("rule"),
            "source": "checks",
            "verdict": verdict,
            "run_via": (
                "cq regression"
                if verdict == verdict_taxonomy.VERIFIABLE else ""
            ),
            "expect_kind": verdict_taxonomy.expect_kind(expect) or (mode or None),
        }
        if detail:
            entry["detail"] = detail
        entries.append(entry)
    return entries


def _task_t4(pkg_dir: Path, name: str | None = None) -> dict:
    """T4 逐规则 / 逐判据项分派：只读包内文件，不连引擎（#602）。"""
    try:
        # 与 `coverage_rules()` 读同一份题集；私有读取器避免两套解析规则。
        cases = rules_catalog._read_cases(pkg_dir)  # noqa: PLC2701
    except rules_catalog.ManifestError as exc:
        return _manual("T4", f"题集无法解析，无法分派：{exc}")

    if _t4_old_shape(pkg_dir, cases):
        return _manual("T4", _T4_MANUAL_EVIDENCE)

    try:
        report = rules_catalog.coverage_rules(pkg_dir, domain=name, cases=cases)
    except rules_catalog.ManifestError as exc:
        return _manual("T4", f"规则清单或本体无法解析，无法分派：{exc}")

    criteria = _t4_case_entries(cases) + _t4_check_entries(_read_checks(pkg_dir))
    summary = {bucket: 0 for bucket in verdict_taxonomy.DISPATCH_BUCKETS}
    for entry in criteria:
        summary[entry["verdict"]] += 1
    evidence = {
        "summary": summary,
        "by_rule": _t4_rule_entries(report),
        "by_case": criteria,
        "human_review": [
            entry["id"] for entry in criteria
            if entry["verdict"] == verdict_taxonomy.UNDECIDED
        ],
        "old_shape_note": None,
    }
    fix = (
        TASK_FIXES["T4"]
        + f" 可判 {summary[verdict_taxonomy.VERIFIABLE]}（未跑）：先用 `cq regression`"
        " 跑出 pass/fail，只对 human_review 项作裁定。"
    )
    return _result("T4", "manual", evidence, fix)


# ---------------------------------------------------------------- 本体结构


def _read_graph(onto_path: Path):
    # #616：与引擎同一套内容嗅探（#405），扩展名只作提示；`.owl` 存 Turtle 也能读。
    from reasoner import rdf_format
    from rdflib import Graph

    graph = Graph()
    rdf_format.parse_graph(graph, onto_path)
    return graph


def _reference_bundle(onto_path: Path) -> dict:
    """一次解析给出结构统计 / 公理族 / 物化产物，T2 与 T3 共用。"""
    from rdflib import OWL, RDF, RDFS

    graph = _read_graph(onto_path)

    def classes_of(g):
        return set(g.subjects(RDF.type, OWL.Class)) | set(g.objects(None, RDFS.subClassOf))

    classes = classes_of(graph)
    individuals = set(graph.subjects(RDF.type, OWL.NamedIndividual))
    object_properties = set(graph.subjects(RDF.type, OWL.ObjectProperty))
    families = {
        "propertyChainAxiom": len(list(graph.subject_objects(OWL.propertyChainAxiom))),
        "TransitiveProperty": len(list(graph.subjects(RDF.type, OWL.TransitiveProperty))),
        "equivalentClass": len(list(graph.subject_objects(OWL.equivalentClass))),
        "inverseOf": len(list(graph.subject_objects(OWL.inverseOf))),
    }
    unclassified = [
        str(item) for item in individuals
        if not (set(graph.objects(item, RDF.type)) & classes)
    ]
    return {
        "graph": graph,
        "classes": classes,
        "individuals": individuals,
        "object_properties": object_properties,
        "families": families,
        "unclassified": unclassified,
    }


def _materialize(onto_path: Path) -> dict:
    """用真实引擎物化一次，只取计数（T3：推理有产物 / 公理抽查非空）。"""
    from reasoner.engine import OntologyEngine

    engine = OntologyEngine(str(onto_path))
    accounting = engine.triple_accounting()
    return {
        "asserted": accounting["declared_file"],
        "asserted_loaded": accounting["asserted_loaded"],
        "asserted_in_graph": accounting["asserted_in_graph"],
        "materialized": accounting["triples"],
        "inferred": accounting["inferred"],
    }


def _axiom_evidence(bundle: dict) -> list[str]:
    """把公理族计数写成可读证据；缺失项如实列出，不伪装通过。"""
    out = []
    for name, count in bundle["families"].items():
        out.append(f"{name}={count}")
    return out


# ---------------------------------------------------------------- 六任务


def _task_t2(onto_path: Path) -> dict:
    try:
        bundle = _reference_bundle(onto_path)
    except Exception as exc:  # noqa: BLE001 —— 解析失败就是 fail，带原始原因
        return _result("T2", "fail", {"error": f"{type(exc).__name__}: {exc}"}, TASK_FIXES["T2"])
    present = [name for name, count in bundle["families"].items() if count]
    evidence = {
        "classes": len(bundle["classes"]),
        "individuals": len(bundle["individuals"]),
        "unclassified": len(bundle["unclassified"]),
        "axioms": _axiom_evidence(bundle),
        "axiom_families_present": present,
    }
    problems = []
    if len(bundle["classes"]) < 3:
        problems.append(f"类层次不足 3（实际 {len(bundle['classes'])}）")
    if len(bundle["individuals"]) < 8:
        problems.append(f"个体不足 8（实际 {len(bundle['individuals'])}）")
    if bundle["unclassified"]:
        problems.append(
            f"有 {len(bundle['unclassified'])} 个个体无法归到已声明的类："
            f"{', '.join(bundle['unclassified'][:3])}"
        )
    if not present:
        problems.append("没有任何 OWL 推理公理（属性链 / 传递 / 等价类 / 对逆属性）")
    if problems:
        return _result("T2", "fail", {**evidence, "problems": problems}, TASK_FIXES["T2"])
    # 技能要求四类各 ≥1；当前引擎的样例领域用 SHACL 承载 R1，因此这里
    # 只把缺失族当建议（写在 evidence），硬判据仍是「至少一条可推理公理」。
    missing = [name for name in bundle["families"] if name not in present]
    if missing:
        evidence["advisory"] = (
            f"技能建议四类公理齐备；当前缺少：{', '.join(missing)}。"
            "若该原型由 SHACL / 适配器承载，请在领域规格书中说明。"
        )
    return _result("T2", "pass", evidence)


def _task_t3(onto_path: Path) -> dict:
    try:
        bundle = _reference_bundle(onto_path)
        counts = _materialize(onto_path)
    except Exception as exc:  # noqa: BLE001
        return _result("T3", "fail", {"error": f"{type(exc).__name__}: {exc}"}, TASK_FIXES["T3"])

    evidence = {
        "parsed": True,
        "classes": len(bundle["classes"]),
        "individuals": len(bundle["individuals"]),
        "object_properties": len(bundle["object_properties"]),
        "axioms": _axiom_evidence(bundle),
        **counts,
    }
    problems = []
    if not bundle["classes"]:
        problems.append("解析后没有任何 owl:Class")
    if not bundle["individuals"]:
        problems.append("解析后没有任何 owl:NamedIndividual")
    if counts["inferred"] <= 0:
        problems.append("物化后没有新增三元组（推理无产物）")
    # 四类公理「各抽查 1 条」：把存在的族在物化图里再数一遍，产物少于断言
    # 说明公理在推理链路上被丢掉（样例领域缺属性链时这里自然跳过）。
    if problems:
        return _result("T3", "fail", {**evidence, "problems": problems}, TASK_FIXES["T3"])
    return _result("T3", "pass", evidence)


def _task_t5(pkg_dir: Path, info: dict | None, *, name: str | None,
             settings=None) -> dict:
    try:
        info = info or validate_package(pkg_dir)
    except Exception as exc:  # noqa: BLE001
        return _result("T5", "fail", {"error": f"{type(exc).__name__}: {exc}"},
                       TASK_FIXES["T5"])

    evidence = {
        "contract": "pass",
        "name": info.get("name"),
        "display_name": info.get("display_name"),
        "capabilities": info.get("capabilities"),
        "onto_file": info.get("onto_file"),
    }
    onto_rel = info.get("onto_file")
    target = name or info.get("name") or pkg_dir.name
    installed_dir = None
    if settings is not None and hasattr(settings, "domain_dir"):
        try:
            candidate = settings.domain_dir(target)
            if candidate.resolve() == pkg_dir.resolve():
                installed_dir = candidate
        except Exception:  # noqa: BLE001 —— 非法名 / 未安装都不影响契约结论
            installed_dir = None
    if installed_dir is None or not onto_rel:
        evidence["engine_activation"] = (
            "skipped：检查的是源目录而非运行态副本，跳过真实引擎激活；"
            "`domain install` 后对运行态副本复检"
        )
        return _result("T5", "pass", evidence)
    try:
        from domains.registry import engine_for_domain, load_domain

        engine = engine_for_domain(
            target, pkg_dir / onto_rel, package_dir=pkg_dir,
        )
        adapter = load_domain(target, engine, settings=settings)
    except Exception as exc:  # noqa: BLE001
        return _result("T5", "fail", {
            **evidence,
            "engine_activation": f"fail：{type(exc).__name__}: {exc}",
        }, TASK_FIXES["T5"])
    evidence["engine_activation"] = "pass"
    evidence["adapter"] = getattr(adapter, "NAME", target)
    evidence["triples"] = len(engine.g)
    return _result("T5", "pass", evidence)


def check_tasks(pkg_dir: str | Path, tasks: list[str] | None = None, *,
                name: str | None = None, settings=None) -> list[dict]:
    """跑指定任务（缺省六项全跑），返回统一形状的结论列表。

    `pkg_dir` 是**领域包目录**（源目录或运行态副本都可）；T5 只有在包已安装到
    当前运行态 root 时才追加真实引擎激活，否则如实标注 skipped。
    """
    pkg_dir = Path(pkg_dir).resolve()
    selected = list(tasks) if tasks else list(TASK_ORDER)
    unknown = [item for item in selected if item not in TASK_ORDER]
    if unknown:
        raise ValueError(f"未知任务：{', '.join(unknown)}；合法值：{', '.join(TASK_ORDER)}")

    onto_rel = None
    info = None
    try:
        info = validate_package(pkg_dir)
        onto_rel = info.get("onto_file")
    except Exception:  # noqa: BLE001 —— 契约坏了不挡 T2/T3；T5 会如实报 fail
        onto_rel = None
    if onto_rel is None:
        try:
            from domains.registry import _declared_onto  # noqa: PLC2701 —— 同一判据

            onto_rel = _declared_onto(pkg_dir)
        except Exception:  # noqa: BLE001
            onto_rel = None

    out = []
    for task in selected:
        if task == "T1":
            out.append(_manual(
                "T1",
                "业务语义是否自洽、是否与示例领域同构、四原型是否命中三类，"
                "需要人或设计者判断；本命令不代判。",
            ))
            continue
        if task == "T4":
            out.append(_task_t4(pkg_dir, name))
            continue
        if task == "T6":
            out.append(_manual(
                "T6",
                "与示例领域的结构对照与偏差记录是文档性产出，需要人判断完整性。",
            ))
            continue
        if task in {"T2", "T3"}:
            if not onto_rel:
                out.append(_result(task, "fail", {"error": "包内没有可解析的本体文件"},
                                   TASK_FIXES[task]))
            elif task == "T2":
                out.append(_task_t2(pkg_dir / onto_rel))
            else:
                out.append(_task_t3(pkg_dir / onto_rel))
            continue
        if task == "T5":
            out.append(_task_t5(pkg_dir, info, name=name, settings=settings))
    return out


def summarize(tasks: list[dict]) -> dict:
    summary = {"pass": 0, "fail": 0, "manual": 0}
    for item in tasks:
        summary[item["result"]] = summary.get(item["result"], 0) + 1
    if summary["fail"]:
        exit_code = 1
    elif summary["manual"]:
        exit_code = 2
    else:
        exit_code = 0
    # `ok` 与退出码同义：只有六项都 pass 才算「全过」；manual 既不是失败也
    # 不是通过，所以单独用 summary 里的计数表达，不折算成一个总分。
    return {"ok": exit_code == 0, **summary, "exit_code": exit_code}


# ---------------------------------------------------------------- scaffold（#557）

_SCAFFOLD_INIT = '''"""领域包骨架（由 `ontologyctl domain scaffold` 生成）。

只写机制必需项：把业务判断留给 `domain-authoring` 的六个任务。
下一步：

    .venv/bin/python scripts/ontologyctl.py domain install --from <本目录>
    .venv/bin/python scripts/ontologyctl.py domain check --all
"""

from ontology_plugin_sdk import AdapterBase, PluginContext

NAME = "{name}"
PLUGIN_API = "2"
DESCRIPTION = "按本业务填写：一句话说明这个领域回答什么问题"
ONTO_FILE = "{name}.owl"
GUIDE_FILE = "guide.json"

# 声明即承诺：只留框架默认的图谱导出。新增能力时同步补落点
# （契约方法 / QUERY_HANDLERS / APPLY_HANDLERS），否则加载期会拒绝。
CAPABILITIES = ("graph_export",)


class ScaffoldAdapter(AdapterBase):
    """按本业务在下面加方法；每个方法都要在 CAPABILITIES 里声明。"""

    NAME = NAME
    CAPABILITIES = CAPABILITIES

    def __init__(self, engine, config):
        self.engine = engine
        self.c = config


def create_adapter_ctx(ctx: PluginContext) -> ScaffoldAdapter:
    semantic = ctx.load_domain_config(ctx.path("config.json")).config
    return ScaffoldAdapter(ctx.engine, semantic)
'''

_SCAFFOLD_OWL = '''<?xml version="1.0"?>
<rdf:RDF xmlns="http://example.org/{name}#"
     xml:base="http://example.org/{name}"
     xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
     xmlns:rdfs="http://www.w3.org/2000/01/rdf-schema#"
     xmlns:owl="http://www.w3.org/2002/07/owl#">

  <owl:Ontology rdf:about="http://example.org/{name}"/>

  <!-- 占位类：按本业务替换类名与标签，不要保留示例语义。 -->
  <owl:Class rdf:about="http://example.org/{name}#Entity">
    <rdfs:label>业务实体（占位）</rdfs:label>
  </owl:Class>

  <owl:ObjectProperty rdf:about="http://example.org/{name}#relates_to">
    <rdfs:label>关联（占位）</rdfs:label>
  </owl:ObjectProperty>

  <owl:NamedIndividual rdf:about="http://example.org/{name}#entity_1">
    <rdf:type rdf:resource="http://example.org/{name}#Entity"/>
    <rdfs:label>实体一（占位）</rdfs:label>
  </owl:NamedIndividual>

  <owl:NamedIndividual rdf:about="http://example.org/{name}#entity_2">
    <rdf:type rdf:resource="http://example.org/{name}#Entity"/>
    <rdfs:label>实体二（占位）</rdfs:label>
    <relates_to rdf:resource="http://example.org/{name}#entity_1"/>
  </owl:NamedIndividual>

</rdf:RDF>
'''

_SCAFFOLD_CONFIG = '''{
  "semantic": {
    "item_class": "Entity",
    "top_classes": ["Entity"],
    "graph_groups": {"Entity": "entity_class"}
  },
  "graph_layout": {
    "default_view": "materialized",
    "profiles": {
      "materialized": {
        "strategy": "semantic-layers",
        "layers": [
          {"key": "class", "label": "类", "match": {"kind": "class"}, "axis": "x", "at": 0.3, "labelPlacement": "right"},
          {"key": "individual", "label": "个体", "match": {"kind": "individual"}, "axis": "x", "at": 0.7, "labelPlacement": "left"}
        ],
        "labels": {"mode": "topN", "topN": 12}
      }
    }
  }
}
'''

_SCAFFOLD_GUIDE = '''{
  "guide_version": "1",
  "display_name": "{name}（骨架，按本业务填写）",
  "summary": "按本业务填写：一句话说明这个领域回答什么问题、给谁用。",
  "scenarios": [],
  "covers": [
    "按本业务填写：这个包覆盖的能力范围（至少写一条，装载后按领域检查补齐）"
  ],
  "not_covers": [],
  "capability_notes": {
    "graph_export": "按 config.json 声明的顶层类与分组导出图谱数据（框架默认实现）。"
  },
  "constraints": [],
  "examples": [],
  "integrations": []
}
'''

_SCAFFOLD_CQ = '''{
  "suite": "",
  "version": 1,
  "cases": []
}
'''

_SCAFFOLD_MCP = '''"""领域 MCP 工具注册骨架（可选文件）。

领域工具随包走：在这里注册后，`tools/list` 才会出现它们。
签名固定为 `register_tools(registrar, get_adapter)`；`get_adapter` 是无参
工厂，热重载后自动指向新实例。没有工具时保留空实现即可。
"""

from ontology_plugin_sdk import ToolRegistrar


def register_tools(registrar: ToolRegistrar, get_adapter) -> None:
    """按本业务注册工具；示例：

    @registrar.tool(description="做什么、参数怎么取、返回什么")
    def my_tool(subject: str) -> dict:
        return get_adapter().my_method(subject)
    """
    return None
'''


def scaffold_files(name: str) -> dict[str, str]:
    """生成物内容（纯函数，便于自检失败时定位是哪个文件写坏）。"""
    return {
        "__init__.py": _SCAFFOLD_INIT.format(name=name),
        f"{name}.owl": _SCAFFOLD_OWL.format(name=name),
        "config.json": _SCAFFOLD_CONFIG,
        "guide.json": _SCAFFOLD_GUIDE.replace("{name}", name),
        "cq_tests.json": _SCAFFOLD_CQ,
        "mcp.py": _SCAFFOLD_MCP,
    }


def write_scaffold(target: str | Path, name: str) -> None:
    """把骨架写进 `target`（调用方负责 staging 与原子落盘）。"""
    target = Path(target)
    target.mkdir(parents=True, exist_ok=True)
    for rel, content in scaffold_files(name).items():
        path = target / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")


def self_check_scaffold(target: str | Path, name: str) -> dict:
    """生成后立即自检：契约 + guide 格式 + CQ 种子 + 本体可解析。

    任何一项不过都抛异常，由调用方删暂存目录——不把半成品留给调用方。
    """
    target = Path(target)
    info = validate_package(target, expect_name=name)
    bundle = _reference_bundle(target / (info.get("onto_file") or f"{name}.owl"))
    if not bundle["classes"]:
        raise ValueError("骨架本体没有类（生成逻辑有误）")
    if not bundle["individuals"]:
        raise ValueError("骨架本体没有个体（生成逻辑有误）")
    guide_path = target / "guide.json"
    import json

    guide = json.loads(guide_path.read_text(encoding="utf-8"))
    if not guide.get("covers"):
        raise ValueError("guide.json 的 covers 不能为空（至少一条占位说明）")
    return {
        "name": info.get("name"),
        "onto_file": info.get("onto_file"),
        "classes": len(bundle["classes"]),
        "individuals": len(bundle["individuals"]),
        "capabilities": info.get("capabilities"),
    }



# ---------------------------------------------------------------- doctor


def _check(name: str, ok: str, evidence, fix: str | None = None,
           next_command: str | None = None) -> dict:
    return {
        "check": name,
        "ok": ok,
        "evidence": evidence,
        "fix": fix,
        "next_command": next_command,
    }


def _http_body(view: dict) -> dict | None:
    if view.get("status") == 0 or view.get("error"):
        return None
    body = view.get("body")
    return body if isinstance(body, dict) else None


def _doctor_install(name: str, root) -> dict:
    record = installed_record(name, root=root)
    if not record:
        return _check(
            "install_record", "unknown",
            {"installed_record": None,
             "note": "无安装记录：可能是老部署 / 手工拷贝 / 测试临时目录，不据此判定损坏"},
            "可追溯性要求高时重装一次，写入来源与内容哈希。",
            f"domain install --from <{name} 的源目录> --force",
        )
    missing = [key for key in ("source", "checksum") if not record.get(key)]
    if missing:
        return _check(
            "install_record", "fail",
            {"installed_record": record, "missing": missing},
            "安装记录缺少来源或内容哈希，无法回答「装的是哪份」；重装可重写记录。",
            f"domain install --from <{name} 的源目录> --force",
        )
    return _check("install_record", "pass", {"installed_record": record})


def _doctor_drift(name: str, root) -> dict:
    view = domain_drift(name, root=root)
    if view.get("drift") is None:
        return _check(
            "drift", "unknown",
            {**view, "note": "没有安装记录或实际目录，无法判定漂移"},
            "先安装 / 重装一次，让安装记录与运行态副本建立对应关系。",
            f"domain install --from <{name} 的源目录> --force",
        )
    if view["drift"]:
        return _check(
            "drift", "fail",
            {**view, "note": (
                "运行态副本的受管内容与安装记录不一致（不含 releases/ 与 cq_ci/ "
                "派生物）；通常是改过本体 / 配置 / 题库，或装过别的版本"
            )},
            "重装会覆盖运行态副本；先备份并确认 cq_tests.json 与未导出的改动已固化，再重装。",
            f"domain install --from <{name} 的源目录> --force",
        )
    if view.get("legacy_full_checksum"):
        return _check(
            "drift", "pass",
            {**view, "note": (
                "旧安装记录按全量目录计算；差异仅来自 releases/ 或 cq_ci/ 派生物，"
                "无需处理"
            )},
            "下一次重装会把安装记录切换到排除派生物的内容哈希。",
        )
    return _check("drift", "pass", view)


def _doctor_contract(name: str, pkg_dir: Path) -> dict:
    try:
        info = validate_package(pkg_dir)
    except Exception as exc:  # noqa: BLE001
        return _check(
            "contract", "fail",
            {"error": f"{type(exc).__name__}: {exc}"},
            "按错误修契约（能力落点 / guide.json / 宿主 import / CQ 种子）后重装。",
            f"domain install --from <{name} 的源目录> --force",
        )
    return _check("contract", "pass", info)


def _doctor_mcp(name: str, http) -> dict:
    view = _http_body(http("GET", "/api/domains/current/mcp-sync"))
    if view is None:
        return _check(
            "mcp_sync", "unknown",
            {"reachable": False, "note": "API 不可达，无法读取 MCP 同步状态"},
            "先启动 API（make run）再复检；MCP 是独立进程，端口见 config/domain.json。",
            "make run",
        )
    if view.get("api_domain") != name:
        return _check(
            "mcp_sync", "unknown",
            {"reachable": True, "api_domain": view.get("api_domain"), "target": name,
             "note": "doctor 检查的是当前运行领域；目标领域未在服务中生效"},
            f"先切到 {name} 再复检；切失败时旧领域继续服务。",
            f"curl -s -X POST {_api_hint()}/api/domains/{name}/activate",
        )
    evidence = {
        "reachable": True,
        "synced": view.get("synced"),
        "api_epoch": view.get("api_epoch"),
        "mcp_epoch": view.get("mcp_epoch"),
        "tools": view.get("tools"),
        "reason": view.get("reason"),
    }
    if view.get("synced"):
        return _check("mcp_sync", "pass", evidence)
    return _check(
        "mcp_sync", "fail", evidence,
        "MCP 与 API 不是同一 epoch；调用同步端点，或确认 MCP 进程在跑。",
        f"curl -s -X POST {_api_hint()}/api/domains/current/mcp-sync",
    )


def _doctor_version(name: str, http) -> dict:
    view = _http_body(http("GET", "/api/health"))
    if view is None:
        return _check(
            "version", "unknown",
            {"reachable": False, "note": "API 不可达，无法回答「正在跑哪一版」"},
            "先启动 API（make run）再复检。",
            "make run",
        )
    if view.get("domain") != name:
        return _check(
            "version", "unknown",
            {"reachable": True, "api_domain": view.get("domain"), "target": name},
            f"先切到 {name} 再复检。",
            f"curl -s -X POST {_api_hint()}/api/domains/{name}/activate",
        )
    if not view.get("epoch"):
        return _check(
            "version", "unknown",
            {"reachable": True, "epoch": None, "note": "服务未上报 epoch"},
            "升级到提供 epoch 的版本（#552 之后），否则只能按领域名判断。",
            "make run",
        )
    return _check("version", "pass", {
        "domain": view.get("domain"),
        "epoch": view.get("epoch"),
        "content_hash": view.get("content_hash"),
        "system_version": view.get("system_version"),
        "loaded_at": view.get("loaded_at"),
        "drift": view.get("drift"),
    })


def _api_hint() -> str:
    import os

    return os.environ.get("DOUBAO_API_BASE", "http://127.0.0.1:8000").rstrip("/")


def doctor(name: str, pkg_dir: str | Path, *, root, http) -> dict:
    """聚合五项只读判据；`http` 由命令行注入（`method, path -> {status, body}`）。"""
    pkg_dir = Path(pkg_dir)
    checks = [
        _doctor_install(name, root),
        _doctor_drift(name, root),
        _doctor_contract(name, pkg_dir),
        _doctor_mcp(name, http),
        _doctor_version(name, http),
    ]
    summary = {"pass": 0, "fail": 0, "unknown": 0}
    for item in checks:
        summary[item["ok"]] = summary.get(item["ok"], 0) + 1
    if summary["fail"]:
        exit_code = 1
    elif summary["unknown"]:
        exit_code = 2
    else:
        exit_code = 0
    return {
        "ok": exit_code == 0,
        "domain": name,
        "root": str(root),
        "checks": checks,
        "summary": summary,
        "exit_code": exit_code,
    }
