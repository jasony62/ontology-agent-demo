"""规则登记与覆盖对账（#590 / #593）。

规则散在三处：``rules/*.ttl``（SHACL 规则）、``.owl``（OWL 公理）、
``adapter.py``（运行时校验）。本模块把「这个领域到底有几条规则、每条在哪、
哪条从没被题集验过」变成可计算的事实：

* ``check_rules(pkg_dir)`` —— 核验包内 ``rules/manifest.json``：声明的规则与规则
  文件互相对齐、``ref`` 三形态落点存在、``produces`` 在本体里有定义且与规则文件
  CONSTRUCT 模板实际产出双向一致、``depends_on`` 引用存在且无环且顺序与文件名排序一致；
* ``coverage_rules(pkg_dir)`` —— 把题集 ``rule`` 归一化成规则 id，建「规则 × 例类」
  矩阵，输出两套覆盖口径与缺口。

纯只读核心（#593）：只接收包路径，不读 ``sys.argv``、不调用 ``emit``，CLI 只做薄
封装；安装器与发布模块可直接 import 复用，不必起子进程。不写 manifest（覆盖率
回写会改变 ``domain`` content_id），不导入领域模块（``adapter`` 用 AST 解析——
导入会连带构造引擎）。

题集可用 ``case_kind`` 显式声明例类（``positive`` / ``negative`` / ``boundary``）；
未声明时从 ``rule`` 文本提示与 ``expected_type`` / ``expect`` 推断正/反例。题集含
``case_kind`` 时边界例进入矩阵，输出不再带 ``boundary_inferrable``；老包（无该字段）
仍带 ``boundary_inferrable: false``——「测不了」不能被读成「确实是 0」（#597）。
"""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path
from typing import Iterable

MANIFEST_NAME = "manifest.json"
MANIFEST_VERSION = 1

HOMES = ("rules", "owl", "adapter")
STATUSES = ("active", "planned", "retired")
ID_PATTERN = re.compile(r"^R\d+[a-z]?$")
CASE_KINDS = ("positive", "negative", "boundary")

_SH = "http://www.w3.org/ns/shacl#"
_SH_SPARQL_RULE = f"{_SH}SPARQLRule"
_SH_CONSTRUCT = f"{_SH}construct"
_SH_DEACTIVATED = f"{_SH}deactivated"

_OWL_TYPES = {
    "owl:TransitiveProperty": "TransitiveProperty",
    "owl:FunctionalProperty": "FunctionalProperty",
    "owl:InverseFunctionalProperty": "InverseFunctionalProperty",
    "owl:SymmetricProperty": "SymmetricProperty",
    "owl:AsymmetricProperty": "AsymmetricProperty",
    "owl:ReflexiveProperty": "ReflexiveProperty",
    "owl:IrreflexiveProperty": "IrreflexiveProperty",
    "owl:ObjectProperty": "ObjectProperty",
    "owl:DatatypeProperty": "DatatypeProperty",
    "owl:AnnotationProperty": "AnnotationProperty",
}

_PROPERTY_TYPES = tuple(
    f"http://www.w3.org/2002/07/owl#{name}" for name in _OWL_TYPES.values()
)
_RDF_TYPE = "http://www.w3.org/1999/02/22-rdf-syntax-ns#type"


class ManifestError(ValueError):
    """manifest 缺失或结构非法（CLI 归到 INVALID_ARGUMENT）。"""


# ---------------------------------------------------------------- 基础读取


def manifest_path(pkg_dir: str | Path) -> Path:
    return Path(pkg_dir) / "rules" / MANIFEST_NAME


def discover_rule_files(pkg_dir: str | Path) -> list[Path]:
    """包内 ``rules/*.ttl``，按文件名排序（= 规则执行顺序）。"""
    rules_dir = Path(pkg_dir) / "rules"
    if not rules_dir.is_dir():
        return []
    return sorted(rules_dir.glob("*.ttl"))


def onto_path(pkg_dir: str | Path) -> Path | None:
    """包内核心本体：``config.json`` 的 ``onto_file`` → 唯一 ``*.owl``。"""
    pkg_dir = Path(pkg_dir)
    cfg = pkg_dir / "config.json"
    if cfg.is_file():
        try:
            data = json.loads(cfg.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            data = {}
        declared = data.get("onto_file") if isinstance(data, dict) else None
        if declared:
            path = pkg_dir / str(declared)
            if path.is_file():
                return path
    owls = sorted(p for p in pkg_dir.glob("*.owl") if not p.name.startswith("."))
    return owls[0] if len(owls) == 1 else None


def _read_cases(pkg_dir: str | Path) -> list[dict]:
    path = Path(pkg_dir) / "cq_tests.json"
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ManifestError(f"cq_tests.json 无法解析：{type(exc).__name__}: {exc}") from exc
    cases = data.get("cases") if isinstance(data, dict) else None
    return [c for c in (cases or []) if isinstance(c, dict)]


def _has_manifest(pkg_dir: str | Path) -> bool:
    return manifest_path(pkg_dir).is_file()


def load_manifest(pkg_dir: str | Path) -> dict:
    """读并做结构校验；缺失/非法抛 ``ManifestError``。"""
    path = manifest_path(pkg_dir)
    if not path.is_file():
        raise ManifestError(f"包内无 manifest：{path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ManifestError(f"manifest 无法解析：{type(exc).__name__}: {exc}") from exc
    if not isinstance(data, dict):
        raise ManifestError("manifest 顶层必须是对象")
    version = data.get("manifest_version")
    if version != MANIFEST_VERSION:
        raise ManifestError(
            f"manifest_version 应为 {MANIFEST_VERSION}，实际为 {version!r}"
        )
    rules = data.get("rules")
    if not isinstance(rules, list):
        raise ManifestError("manifest.rules 必须是数组")

    seen: set[str] = set()
    for index, rule in enumerate(rules):
        where = f"rules[{index}]"
        if not isinstance(rule, dict):
            raise ManifestError(f"{where} 必须是对象")
        rid = rule.get("id")
        if not isinstance(rid, str) or not ID_PATTERN.match(rid):
            raise ManifestError(f"{where}.id 不合法：{rid!r}（应形如 R1 / R2a）")
        if rid in seen:
            raise ManifestError(f"{where}.id 重复：{rid}")
        seen.add(rid)
        if not isinstance(rule.get("title"), str) or not rule["title"].strip():
            raise ManifestError(f"{where}.title 不能为空")
        home = rule.get("home")
        if home not in HOMES:
            raise ManifestError(
                f"{where}.home 应为 {' / '.join(HOMES)}，实际为 {home!r}"
            )
        ref = rule.get("ref")
        if not isinstance(ref, str) or not ref.strip():
            raise ManifestError(f"{where}.ref 不能为空")
        produces = rule.get("produces")
        if not isinstance(produces, list) or not all(isinstance(p, str) for p in produces):
            raise ManifestError(f"{where}.produces 必须是字符串数组")
        deps = rule.get("depends_on")
        if not isinstance(deps, list) or not all(isinstance(d, str) for d in deps):
            raise ManifestError(f"{where}.depends_on 必须是字符串数组")
        status = rule.get("status")
        if status not in STATUSES:
            raise ManifestError(
                f"{where}.status 应为 {' / '.join(STATUSES)}，实际为 {status!r}"
            )
    return data


# ---------------------------------------------------------------- 落点核验


def _local(name: str) -> str:
    return str(name).rsplit("#", 1)[-1].rsplit("/", 1)[-1]


def _prefixed_local(name: str) -> str:
    """``demo:can_execute`` → ``can_execute``（也接受裸短名）。"""
    text = str(name).strip()
    if ":" in text:
        return text.rsplit(":", 1)[-1]
    return _local(text)


def _load_onto_graph(pkg_dir: Path):
    path = onto_path(pkg_dir)
    if path is None:
        return None
    try:
        from rdflib import Graph

        graph = Graph()
        graph.parse(str(path))
    except Exception as exc:  # noqa: BLE001 —— 本体坏了由调用方转成 diff
        raise ManifestError(f"本体无法解析：{path}：{type(exc).__name__}: {exc}") from exc
    return graph


def _rule_file_symbols(path: Path, rid: str) -> bool | None:
    """规则文件里是否有短名以 ``rid`` 开头的 ``sh:SPARQLRule``。

    返回 ``True`` / ``False``；文件无法解析时返回 ``None``。
    """
    try:
        from rdflib import Graph, URIRef

        graph = Graph()
        graph.parse(str(path), format="turtle")
    except Exception:  # noqa: BLE001 —— 解析失败 = 落点不成立
        return None
    rule_type = URIRef(_SH_SPARQL_RULE)
    for subject in graph.subjects(predicate=URIRef(_RDF_TYPE), object=rule_type):
        if _local(subject).startswith(rid):
            return True
    return False


def _check_rules_ref(pkg_dir: Path, rule: dict) -> str | None:
    ref = str(rule["ref"]).strip()
    path = pkg_dir / "rules" / ref
    if not path.is_file():
        return f"规则文件不存在：rules/{ref}"
    found = _rule_file_symbols(path, str(rule["id"]))
    if found is None:
        return f"规则文件无法解析：rules/{ref}"
    if not found:
        return f"rules/{ref} 中没有短名以 {rule['id']} 开头的 sh:SPARQLRule"
    return None


def _check_owl_ref(graph, rule: dict) -> str | None:
    ref = str(rule["ref"]).strip()
    predicate_part, sep, type_part = ref.partition("#")
    if not sep or not predicate_part or not type_part:
        return f"owl 的 ref 应形如 `谓词#公理类型`，实际为 {ref!r}"
    type_local = _OWL_TYPES.get(type_part)
    if type_local is None:
        known = " / ".join(_OWL_TYPES)
        return f"不认识的公理类型 {type_part!r}；可用：{known}"
    if graph is None:
        return "包内找不到可解析的核心本体"
    from rdflib import URIRef

    predicate_local = _prefixed_local(predicate_part)
    type_iri = URIRef(f"http://www.w3.org/2002/07/owl#{type_local}")
    for subject in graph.subjects(predicate=URIRef(_RDF_TYPE), object=type_iri):
        if _local(subject) == predicate_local:
            return None
    return f"本体中没有 `{predicate_local}` 的 {type_part} 声明"


def _check_adapter_ref(pkg_dir: Path, rule: dict) -> str | None:
    ref = str(rule["ref"]).strip()
    class_name, sep, method = ref.partition(".")
    if not sep or not class_name or not method:
        return f"adapter 的 ref 应形如 `类.符号`，实际为 {ref!r}"
    path = pkg_dir / "adapter.py"
    if not path.is_file():
        return "包内没有 adapter.py"
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError) as exc:
        return f"adapter.py 无法解析：{type(exc).__name__}: {exc}"
    for node in ast.walk(tree):
        if not isinstance(node, ast.ClassDef) or node.name != class_name:
            continue
        for item in node.body:
            if (
                isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
                and item.name == method
            ):
                return None
        return f"AST 中未找到符号：{class_name}.{method}"
    return f"AST 中未找到符号：{class_name}.{method}"


def _is_deactivated(value) -> bool:
    """`sh:deactivated` 是否显式为真（缺省 / false 都不算停用）。"""
    if value is None:
        return False
    text = str(value).strip().lower()
    return text == "true" or text == "1"


def _construct_predicates(path: Path) -> tuple[dict[str, str], bool]:
    """解析规则文件内所有生效 ``sh:SPARQLRule`` 的 CONSTRUCT 模板谓词。

    返回 ``({本地名: 展示名}, 是否完整可判定)``；展示名用规则文件的命名空间
    前缀压缩（如 ``demo:can_review``）。文件无法解析、模板含变量谓词等无法
    静态判定的情形标 ``complete=False``，调用方跳过该文件的 ``produces`` 对账，
    宁可少报也不误报（运行态仍有 pyshacl 执行与报告兜底）。
    """
    try:
        from rdflib import Graph, Literal, URIRef, Variable
        from rdflib.plugins.sparql.algebra import translateQuery
        from rdflib.plugins.sparql.parser import parseQuery
    except Exception:  # noqa: BLE001 —— rdflib 不可用时保持旧校验
        return {}, False
    try:
        graph = Graph()
        graph.parse(str(path), format="turtle")
    except Exception:  # noqa: BLE001 —— 坏文件由 bad_ref 报告
        return {}, False

    produced: dict[str, str] = {}
    complete = True
    rule_type = URIRef(_SH_SPARQL_RULE)
    construct_pred = URIRef(_SH_CONSTRUCT)
    deactivated_pred = URIRef(_SH_DEACTIVATED)
    for node in graph.subjects(predicate=URIRef(_RDF_TYPE), object=rule_type):
        if _is_deactivated(graph.value(node, deactivated_pred)):
            continue
        constructs = list(graph.objects(node, construct_pred))
        for construct in constructs:
            if not isinstance(construct, Literal):
                complete = False
                continue
            text = str(construct)
            try:
                query = translateQuery(parseQuery(text))
                template = query.algebra.get("template") or []
            except Exception:  # noqa: BLE001
                complete = False
                continue
            if not template:
                complete = False
                continue
            for triple in template:
                if len(triple) != 3:
                    complete = False
                    continue
                predicate = triple[1]
                if isinstance(predicate, URIRef):
                    local_name = _local(predicate)
                    produced.setdefault(
                        local_name, graph.namespace_manager.normalizeUri(predicate),
                    )
                elif isinstance(predicate, Variable):
                    complete = False
                else:
                    complete = False
    return produced, complete


def _check_produces(graph, rule: dict) -> list[str]:
    if not rule["produces"]:
        return []
    if graph is None:
        return ["包内找不到可解析的核心本体"]
    declared = set()
    from rdflib import URIRef

    for type_iri in _PROPERTY_TYPES:
        for subject in graph.subjects(predicate=URIRef(_RDF_TYPE), object=URIRef(type_iri)):
            declared.add(_local(subject))
    problems = []
    for produced in rule["produces"]:
        local = _prefixed_local(produced)
        if local not in declared:
            problems.append(f"本体中没有谓词定义：{produced}")
    return problems


# ---------------------------------------------------------------- 依赖顺序


def _order_key(rule: dict) -> tuple[int, str]:
    """执行顺序：owl 公理（物化）→ rules 文件（文件名排序）→ adapter 校验。"""
    home = rule.get("home")
    if home == "owl":
        return (0, "")
    if home == "rules":
        return (1, str(rule.get("ref") or ""))
    return (2, str(rule.get("id") or ""))


def _find_cycle(rules_by_id: dict[str, dict]) -> list[str] | None:
    """返回第一条环路径（``[R2, R5, R2]``），无环返回 None。"""
    state: dict[str, int] = {}   # 0 未访问 / 1 在栈 / 2 已完成
    stack: list[str] = []

    def visit(rid: str) -> list[str] | None:
        state[rid] = 1
        stack.append(rid)
        for dep in rules_by_id[rid]["depends_on"]:
            if dep not in rules_by_id:
                continue
            mark = state.get(dep, 0)
            if mark == 1:
                start = stack.index(dep)
                return stack[start:] + [dep]
            if mark == 0:
                found = visit(dep)
                if found:
                    return found
        stack.pop()
        state[rid] = 2
        return None

    for rid in rules_by_id:
        if state.get(rid, 0) == 0:
            found = visit(rid)
            if found:
                return found
    return None


# ---------------------------------------------------------------- 四查


def _missing_manifest_entry(path: Path) -> dict:
    stem = path.stem
    prefix = stem.split("_", 1)[0]
    rid = prefix if ID_PATTERN.match(prefix) else stem
    return {
        "kind": "missing_in_manifest",
        "rule": rid,
        "detail": f"{path.name} 未登记",
    }


def check_rules(pkg_dir: str | Path, *, domain: str | None = None,
                cases: Iterable[dict] | None = None) -> dict:
    """四查：声明 vs 文件、``ref`` 落点、``produces`` 定义、依赖顺序。"""
    pkg_dir = Path(pkg_dir).resolve()
    base = {
        "ok": True,
        "domain": domain,
        "package": str(pkg_dir),
        "manifest": {
            "path": str(manifest_path(pkg_dir)),
            "present": _has_manifest(pkg_dir),
            "version": None,
        },
        "counts": {"declared": 0, "files": len(discover_rule_files(pkg_dir)),
                   "cases_refs": 0},
        "diffs": [],
    }
    case_list = list(cases) if cases is not None else _read_cases(pkg_dir)
    base["counts"]["cases_refs"] = len(
        {str(c.get("rule")) for c in case_list if c.get("rule") not in (None, "")}
    )
    if not _has_manifest(pkg_dir):
        base["diffs"].append({
            "kind": "missing_manifest",
            "rule": None,
            "detail": "包内无 manifest（rules/manifest.json）",
        })
        base["ok"] = False
        return base

    data = load_manifest(pkg_dir)
    base["manifest"]["version"] = data.get("manifest_version")
    rules = data["rules"]
    base["counts"]["declared"] = len(rules)

    try:
        graph = _load_onto_graph(pkg_dir)
    except ManifestError as exc:
        base["diffs"].append({"kind": "bad_manifest", "rule": None, "detail": str(exc)})
        base["ok"] = False
        return base

    diffs: list[dict] = []
    files = discover_rule_files(pkg_dir)
    declared_files = {
        str(rule["ref"]).strip()
        for rule in rules
        if rule["home"] == "rules"
    }
    for path in files:
        if path.name not in declared_files:
            diffs.append(_missing_manifest_entry(path))

    rules_by_id = {rule["id"]: rule for rule in rules}
    construct_cache: dict[str, tuple[dict[str, str], bool]] = {}
    for rule in rules:
        rid = rule["id"]
        # planned = 「该有规则还没写」：允许落点暂缺，只查依赖。
        if rule.get("status") != "planned":
            if rule["home"] == "rules":
                problem = _check_rules_ref(pkg_dir, rule)
            elif rule["home"] == "owl":
                problem = _check_owl_ref(graph, rule)
            else:
                problem = _check_adapter_ref(pkg_dir, rule)
            if problem:
                diffs.append({"kind": "bad_ref", "rule": rid, "detail": problem})
            for problem in _check_produces(graph, rule):
                diffs.append({"kind": "bad_produces", "rule": rid, "detail": problem})
            # #777：登记 vs 实现对账——只对 home=rules 的生效规则做文件级
            # CONSTRUCT 模板与 manifest.produces 双向比对（owl / adapter 的
            # 产出不在规则文件里，planned 继续放行）。
            if rule["home"] == "rules":
                ref = str(rule["ref"]).strip()
                rule_path = pkg_dir / "rules" / ref
                if ref not in construct_cache:
                    construct_cache[ref] = _construct_predicates(rule_path)
                actual, complete = construct_cache[ref]
                if complete and rule_path.is_file():
                    declared = {
                        _prefixed_local(name): str(name)
                        for name in rule["produces"]
                    }
                    for local_name, original in declared.items():
                        if local_name not in actual:
                            diffs.append({
                                "kind": "declared_not_produced",
                                "rule": rid,
                                "detail": (
                                    f"manifest 声明产出 {original}，但 rules/{ref} "
                                    f"的 CONSTRUCT 模板未产出该谓词"
                                ),
                            })
                    for local_name, display in sorted(actual.items()):
                        if local_name not in declared:
                            diffs.append({
                                "kind": "undeclared_produces",
                                "rule": rid,
                                "detail": (
                                    f"rules/{ref} 实际产出未登记的谓词 {display}"
                                ),
                            })
        for dep in rule["depends_on"]:
            if dep not in rules_by_id:
                diffs.append({
                    "kind": "unknown_dependency",
                    "rule": rid,
                    "detail": f"{rid} 依赖未登记的规则 {dep}",
                })
            elif _order_key(rules_by_id[dep]) >= _order_key(rule):
                diffs.append({
                    "kind": "order",
                    "rule": rid,
                    "detail": f"{rid} 依赖 {dep}，但 {dep} 的执行顺序不早于 {rid}",
                })

    cycle = _find_cycle(rules_by_id)
    if cycle:
        diffs.append({
            "kind": "cycle",
            "rule": cycle[0],
            "path": cycle,
            "detail": "依赖成环：" + " → ".join(cycle),
        })

    base["diffs"] = diffs
    base["ok"] = not diffs
    return base


# ---------------------------------------------------------------- 覆盖对账


def normalize_rule(raw, ids: Iterable[str]) -> tuple[str | None, str | None, str]:
    """把题集 ``rule`` 自由文本归一到规则 id。

    返回 ``(id, kind_hint, rest)``；全不命中时 ``id`` 为 ``None``。
    前缀命中多条（``R2`` 与 ``R2a``）取最长匹配。
    """
    text = str(raw or "").strip()
    if not text:
        return None, None, ""
    candidates = [rid for rid in ids if text == rid or text.startswith(rid)]
    if not candidates:
        return None, None, text
    matched = max(candidates, key=len)
    rest = text[len(matched):].strip()
    hint = None
    lowered = rest.lower()
    if any(word in rest for word in ("反例", "负例")) or "negative" in lowered:
        hint = "negative"
    elif any(word in rest for word in ("正例",)) or "positive" in lowered:
        hint = "positive"
    elif any(word in rest for word in ("边界",)) or "boundary" in lowered:
        hint = "boundary"
    return matched, hint, rest


def infer_case_kind(case: dict, hint: str | None = None) -> str:
    """推断例类：positive / negative / boundary / unknown。

    优先级（#597）：题集显式 ``case_kind`` → ``rule`` 文本提示 → ``expected_type``
    / ``regression.expect`` 推断。显式值非法时按「没写」处理，继续回退推断——
    写入侧已在 ``cq_store`` 拦非法值，这里不再重复报错。
    """
    declared = str(case.get("case_kind") or "").strip()
    if declared in CASE_KINDS:
        return declared
    if hint in CASE_KINDS:
        return hint
    expect = (case.get("regression") or {}).get("expect")
    if case.get("expected_type") == "negative":
        return "negative"
    if expect is False:
        return "negative"
    if expect is True:
        return "positive"
    if isinstance(expect, dict):
        values = expect.get("values")
        if isinstance(values, list):
            return "positive" if values else "negative"
    return "unknown"


def _matrix_rows(rules: list[dict], case_list: list[dict],
                 ids: list[str]) -> tuple[list[dict], list[dict], list[dict]]:
    rows = {
        rule["id"]: {
            "id": rule["id"],
            "title": rule.get("title", ""),
            "home": rule.get("home"),
            "status": rule.get("status"),
            "missing": False,
            "positive": 0,
            "negative": 0,
            "boundary": 0,
        }
        for rule in rules
    }
    normalized: list[dict] = []
    unclassified: list[dict] = []
    for case in case_list:
        raw = case.get("rule")
        if raw in (None, ""):
            continue
        rid, hint, rest = normalize_rule(raw, ids)
        if rid is None:
            unclassified.append({"case": case.get("id"), "raw": raw})
            continue
        if str(raw).strip() != rid:
            normalized.append({
                "case": case.get("id"),
                "raw": raw,
                "id": rid,
                "kind": hint,
            })
        row = rows.get(rid)
        if row is None:
            unclassified.append({"case": case.get("id"), "raw": raw})
            continue
        kind = infer_case_kind(case, hint)
        if kind in CASE_KINDS:
            row[kind] += 1
    return list(rows.values()), normalized, unclassified


def _ratio(covered: int, total: int) -> float:
    return round(covered / total, 3) if total else 0.0


def coverage_rules(pkg_dir: str | Path, *, domain: str | None = None,
                   cases: Iterable[dict] | None = None) -> dict:
    """规则 × 例类矩阵、两套覆盖口径与缺口；manifest 不一致时降级为可跑。"""
    pkg_dir = Path(pkg_dir).resolve()
    case_list = list(cases) if cases is not None else _read_cases(pkg_dir)
    report = check_rules(pkg_dir, domain=domain, cases=case_list)
    missing_manifest = not report["manifest"]["present"]

    if missing_manifest:
        rules = []
        for path in discover_rule_files(pkg_dir):
            prefix = path.stem.split("_", 1)[0]
            rid = prefix if ID_PATTERN.match(prefix) else path.stem
            rules.append({
                "id": rid,
                "title": "",
                "home": "rules",
                "ref": path.name,
                "produces": [],
                "depends_on": [],
                "status": "active",
                "_synthetic": True,
            })
    else:
        rules = load_manifest(pkg_dir)["rules"]

    ids = [rule["id"] for rule in rules]
    matrix, normalized, unclassified = _matrix_rows(rules, case_list, ids)

    for row, rule in zip(matrix, rules):
        if rule.get("home") == "rules":
            ref = str(rule.get("ref") or "")
            if not (pkg_dir / "rules" / ref).is_file():
                row["missing"] = True

    total = len(matrix)
    any_positive = sum(1 for row in matrix if row["positive"] > 0)
    all_three = sum(
        1 for row in matrix
        if row["positive"] > 0 and row["negative"] > 0 and row["boundary"] > 0
    )
    gaps = {
        "no_case": [
            row["id"] for row in matrix
            if row["positive"] + row["negative"] + row["boundary"] == 0
        ],
        "no_negative": [
            row["id"] for row in matrix
            if row["positive"] + row["negative"] + row["boundary"] > 0
            and row["negative"] == 0
        ],
        "no_boundary": [
            row["id"] for row in matrix if row["boundary"] == 0
        ],
    }
    payload = {
        "ok": True,
        "domain": domain,
        "package": str(pkg_dir),
        "manifest_inconsistent": not report["ok"],
        "coverage": {
            "any_positive": {
                "covered": any_positive,
                "total": total,
                "ratio": _ratio(any_positive, total),
            },
            "all_three": {
                "covered": all_three,
                "total": total,
                "ratio": _ratio(all_three, total),
            },
        },
        "matrix": matrix,
        "gaps": gaps,
        "normalized": normalized,
        "unclassified": unclassified,
    }
    # #597：题集显式声明过 case_kind 时，边界例已可读，不再保留「测不了」标记；
    # 老包（无该字段）保持原输出，逐字兼容。
    if not any(str(case.get("case_kind") or "").strip() for case in case_list):
        payload["boundary_inferrable"] = False
    return payload


__all__ = [
    "MANIFEST_NAME",
    "MANIFEST_VERSION",
    "CASE_KINDS",
    "ManifestError",
    "manifest_path",
    "discover_rule_files",
    "onto_path",
    "load_manifest",
    "normalize_rule",
    "infer_case_kind",
    "check_rules",
    "coverage_rules",
    # #590 旧名保留，避免已发布调用方断掉。
    "check",
    "coverage",
]


# 兼容 #590 已落地的调用名；新代码请用 check_rules / coverage_rules。
check = check_rules
coverage = coverage_rules
