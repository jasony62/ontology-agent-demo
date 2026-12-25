"""结构化证明导出（通用引擎层，与任何领域无关）。

对「物化推理结论」重建机器可读的 proof JSON：

    {mode, rule, axioms, premises, conclusion}

推理分支：
  - property_chain   (R1)：owl:propertyChainAxiom（如 has_capability ◦ required_by ⊑ can_execute）
  - transitive       (R3)：owl:TransitiveProperty（如 depends_on 传递闭包）
  - class_membership (R4)：rdfs:subClassOf 类型判定（如 DevAgent ⊑ Agent ⇒ dev_agent 为 Agent）
  - inverse_of       (prp-inv)：owl:inverseOf 逆属性（如 required_by ⇄ requires_capability）
  - 规则层产物       (#776)：SHACL SPARQLRule（rules/*.ttl）派生的三元组——按
    apply_rules 的实际产出归因到规则文件 / 规则 id，并从该规则 CONSTRUCT 的
    WHERE 匹配边还原前提事实链

mode 语义（诚实降级，绝不伪造证明）：
  - asserted：结论在本体直接断言图中（原始公理/事实），无前提
  - derived ：结论由推理产生，给出 rule + axioms + premises
  - unproven：结论在图中不存在（问了一个推不出来的三元组）

与中文叙事 explain() 的关系：explain 面向「人读」，本模块面向「机读」
（评测证据锚、可溯源审计、上层 agent 程序化消费），两者互补、各自保留。

用法：
    from reasoner.proof import build_proof, diff_materialized
    proof = build_proof(engine, "dev_agent", "can_execute", "t_login_dev")
"""

from __future__ import annotations

import json
import re
from collections import deque
from decimal import Decimal
from pathlib import Path

from rdflib import BNode, Graph, Literal, OWL, RDF, RDFS, URIRef, Variable, XSD

# 属性链路径判定与 proof 共用同一套判据（单一来源在 SDK）：宿主的证明解释与
# 领域的规则归属（R1/R2）各写一份迟早漂移，这里直接复用 SDK 的纯图函数。
from ontology_plugin_sdk import chain_properties as _chain_properties
from ontology_plugin_sdk import find_chain_path as _find_chain_path
from ontology_plugin_sdk.engine import local as local

from reasoner.engine import NameNotFound

__all__ = ["build_proof", "diff_materialized"]


_STD_SHORT = {
    "type": RDF.type,
    "subClassOf": RDFS.subClassOf,
    "subPropertyOf": RDFS.subPropertyOf,
    "label": RDFS.label,
    "comment": RDFS.comment,
    "domain": RDFS.domain,
    "range": RDFS.range,
    "Class": OWL.Class,
    "Thing": OWL.Thing,
    "Nothing": OWL.Nothing,
    "NamedIndividual": OWL.NamedIndividual,
    "Restriction": OWL.Restriction,
    "ObjectProperty": OWL.ObjectProperty,
    "DatatypeProperty": OWL.DatatypeProperty,
    "TransitiveProperty": OWL.TransitiveProperty,
    "equivalentClass": OWL.equivalentClass,
    "propertyChainAxiom": OWL.propertyChainAxiom,
    "disjointWith": OWL.disjointWith,
}

# #776：字面量客体解析（布尔 / 数值 / 带类型字面量 / N-Triples 记法）。
# 证明入参是 URL 查询参数，用户能自然写出 `true`、`true^^xsd:boolean`、
# `"true"^^xsd:boolean`、`"12"^^xsd:integer`、`2026-12-31` 等形式。
_XSD = str(XSD)
_KNOWN_PREFIXES = {
    "xsd": _XSD,
    "rdf": str(RDF),
    "rdfs": str(RDFS),
    "owl": str(OWL),
}
_BOOL_LEX = {"true": True, "false": False}
_INT_RE = re.compile(r"^[+-]?\d+$")
_DECIMAL_RE = re.compile(r"^[+-]?(?:\d+\.\d*|\.\d+)$")
_DOUBLE_RE = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)[eE][+-]?\d+$")
_QUOTED_RE = re.compile(
    r'^(["\'])(.*?)\1'
    r'(?:\^\^(<[^>]+>|[A-Za-z_][\w.-]*:[^\s]+)|@([A-Za-z][A-Za-z0-9-]*))?$',
    re.DOTALL,
)
_TYPED_BARE_RE = re.compile(
    r'^([^\s^]+)\^\^(<[^>]+>|[A-Za-z_][\w.-]*:[^\s]+)$'
)

_SH = "http://www.w3.org/ns/shacl#"
_SH_SPARQL_RULE = URIRef(f"{_SH}SPARQLRule")
_SH_CONSTRUCT = URIRef(f"{_SH}construct")
_SH_DEACTIVATED = URIRef(f"{_SH}deactivated")


def _resolve_datatype(token: str) -> URIRef | None:
    if token.startswith("<") and token.endswith(">"):
        return URIRef(token[1:-1])
    if "://" in token:
        return URIRef(token)
    if ":" in token:
        prefix, local = token.split(":", 1)
        base = _KNOWN_PREFIXES.get(prefix)
        if base:
            return URIRef(base + local)
    return None


def _literal_terms(name) -> list | None:
    """把入参尝试解析为字面量候选；不像字面量返回 None。

    纯引号字符串同时给出普通字面量与布尔候选（`"true"` 与 `true` 等价），
    由调用方按「raw / g 里实际存在哪个」选定，避免把布尔客体误拼成 URI。
    """
    if isinstance(name, Literal):
        return [name]
    s = str(name).strip()
    if not s:
        return None
    if s in _BOOL_LEX:
        return [Literal(_BOOL_LEX[s])]
    if _INT_RE.match(s):
        return [Literal(int(s))]
    if _DECIMAL_RE.match(s):
        return [Literal(Decimal(s))]
    if _DOUBLE_RE.match(s):
        return [Literal(float(s))]

    quoted = _QUOTED_RE.match(s)
    if quoted:
        quote, lexical, datatype_tok, lang = quoted.groups()
        if lang:
            return [Literal(lexical, lang=lang)]
        if datatype_tok:
            datatype = _resolve_datatype(datatype_tok)
            if datatype is None:
                return None
            if datatype == XSD.boolean and lexical in _BOOL_LEX:
                return [Literal(_BOOL_LEX[lexical])]
            return [Literal(lexical, datatype=datatype)]
        candidates = [Literal(lexical)]
        if lexical in _BOOL_LEX:
            candidates.append(Literal(_BOOL_LEX[lexical]))
        return candidates

    typed = _TYPED_BARE_RE.match(s)
    if typed:
        lexical, datatype_tok = typed.groups()
        datatype = _resolve_datatype(datatype_tok)
        if datatype is None:
            return None
        if datatype == XSD.boolean and lexical in _BOOL_LEX:
            return [Literal(_BOOL_LEX[lexical])]
        return [Literal(lexical, datatype=datatype)]
    return None


def _uri(engine, name):
    """把短名或完整 IRI 解析为 URIRef（RDF/RDFS/OWL 基础词映射到标准词汇）。

    #120：业务短名交给引擎的三级解析（完整 IRI → 主命名空间 → 全图唯一
    后缀），IRI 带语义子目录（`/capability/x`）也能查对。解析不到时退回
    旧的 `NS[name]`（证明对不存在的三元组仍返回 unproven）；歧义向上抛，
    由 REST 层转 400。
    """
    if isinstance(name, (URIRef, Literal)):
        return name
    s = str(name)
    if s.startswith(("http://", "https://", "urn:")):
        return URIRef(s)
    if s in _STD_SHORT:
        return _STD_SHORT[s]
    try:
        return engine.resolve(s)
    except NameNotFound:
        return engine.NS[s]


def _object_terms(engine, name) -> list:
    """客体候选——#776：先按字面量语法解析（布尔 / 数值 / 带类型 / 引号 /
    N-Triples 记法），命中给出 1~2 个候选，并保留 IRI/短名候选兜底。

    让布尔客体 `true` 这类字面量不再被拼成 URI 而误判 unproven；同时
    短名恰好像字面量（如个体 `4`）时仍能按 URI 命中。
    """
    if isinstance(name, (URIRef, Literal)):
        return [name]
    terms = _literal_terms(name)
    return [*terms, _uri(engine, name)] if terms else [_uri(engine, name)]


def _premise_src(engine, s, p, o) -> str:
    """前提边来源：断言图（engine.raw，不含推理闭包）上有则 asserted，否则 derived。

    口径说明：derived 涵盖一切非断言产物（owlrl 物化 + 规则层 CONSTRUCT），
    与 `validate_shapes` 只校验 raw 的边界一致——判断"这条前提是不是人写进去的"，
    唯一可靠的对象是 raw，不是 g。
    """
    return "asserted" if (s, p, o) in engine.raw else "derived"


def _find_transitive_path(g: Graph, start, goal, pred) -> list | None:
    """BFS 找 start → goal 沿 pred 的最短直接边链 [start, ..., goal]（不含闭包结论边）。"""
    if start == goal:
        return [start]
    seen = {start}
    queue = deque([(start, [start])])
    while queue:
        cur, path = queue.popleft()
        for nxt in g.objects(cur, pred):
            if nxt in seen:
                continue
            np = path + [nxt]
            if nxt == goal:
                return np
            seen.add(nxt)
            queue.append((nxt, np))
    return None


def _subclass_path(g: Graph, start, goal) -> list | None:
    """BFS 找 start → goal 沿 rdfs:subClassOf 的路径 [start, ..., goal]。"""
    if start == goal:
        return [start]
    seen = {start}
    queue = deque([(start, [start])])
    while queue:
        cur, path = queue.popleft()
        for nxt in g.objects(cur, RDFS.subClassOf):
            if nxt in seen:
                continue
            np = path + [nxt]
            if nxt == goal:
                return np
            seen.add(nxt)
            queue.append((nxt, np))
    return None


def diff_materialized(g: Graph, raw: Graph) -> frozenset:
    """物化后新增三元组集合：set(g) − set(raw)。供 proof 与评测 harness 复用。"""
    return frozenset(set(g) - set(raw))


# ---------------- 规则层证明（#776） ----------------

_RULE_SPEC_CACHE: dict = {}
_MANIFEST_RULE_CACHE: dict = {}


def _manifest_rule_ids(path: Path) -> dict[str, list[str]]:
    """规则包 ``rules/manifest.json`` 的 ``ref → [rule id]`` 映射（只读、缓存）。"""
    manifest = path.parent / "manifest.json"
    try:
        st = manifest.stat()
    except OSError:
        return {}
    key = (str(manifest.resolve()), st.st_mtime_ns, st.st_size)
    cached = _MANIFEST_RULE_CACHE.get(key)
    if cached is not None:
        return cached
    mapping: dict[str, list[str]] = {}
    try:
        data = json.loads(manifest.read_text(encoding="utf-8"))
        for rule in data.get("rules", []):
            if not isinstance(rule, dict) or rule.get("home") != "rules":
                continue
            ref, rid = rule.get("ref"), rule.get("id")
            if isinstance(ref, str) and isinstance(rid, str):
                mapping.setdefault(ref, []).append(rid)
    except (OSError, json.JSONDecodeError, AttributeError):
        mapping = {}
    _MANIFEST_RULE_CACHE[key] = mapping
    return mapping


def _collect_bgp_triples(node, out: list) -> None:
    """收集顶层正向 BGP 三元组；Filter 的 expr（EXISTS/NOT EXISTS）不进入前提。"""
    if node is None:
        return
    name = getattr(node, "name", None)
    if name == "BGP":
        for triple in (node.get("triples") or []):
            if len(triple) == 3:
                out.append(tuple(triple))
        return
    if name in ("Project", "Extend", "Filter", "OrderBy", "Distinct", "Reduced",
                "Slice", "Graph", "ToMultiSet"):
        _collect_bgp_triples(node.get("p"), out)
        return
    if name in ("Join", "LeftJoin", "Union", "Minus"):
        _collect_bgp_triples(node.get("p1"), out)
        _collect_bgp_triples(node.get("p2"), out)
        return
    if name in ("GroupGraphPatternSub", "GroupOrUnionGraphPattern"):
        for part in (node.get("part") or []):
            _collect_bgp_triples(part, out)
        return
    if name == "TriplesBlock":
        for triple in (node.get("triples") or []):
            if len(triple) == 3:
                out.append(tuple(triple))


def _construct_to_select(text: str) -> str | None:
    """把规则 CONSTRUCT 查询改写成 SELECT *（WHERE 与 FILTER 原样保留）。"""
    match = re.search(r"\bCONSTRUCT\b", text, re.IGNORECASE)
    if not match:
        return None
    pos = match.end()
    while pos < len(text) and text[pos].isspace():
        pos += 1
    if pos < len(text) and text[pos] == "{":
        depth = 0
        end = None
        for i in range(pos, len(text)):
            if text[i] == "{":
                depth += 1
            elif text[i] == "}":
                depth -= 1
                if depth == 0:
                    end = i + 1
                    break
        if end is None:
            return None
        return text[:match.start()] + "SELECT * " + text[end:]
    rest = text[pos:]
    if re.match(r"WHERE\b", rest, re.IGNORECASE):
        return text[:match.start()] + "SELECT * " + text[pos:]
    return None


def _is_deactivated(value) -> bool:
    """`sh:deactivated` 是否显式为真（缺省 / false / 空值都不算停用）。"""
    if value is None:
        return False
    if isinstance(value, Literal):
        try:
            return value.toPython() is True or str(value).strip().lower() == "true"
        except Exception:  # noqa: BLE001
            return str(value).strip().lower() == "true"
    return str(value).strip().lower() == "true"


def _parse_rule_file(path: Path) -> list[dict]:
    """解析规则文件里的 SHACL SPARQLRule：CONSTRUCT 模板、SELECT 改写、顶层 BGP。"""
    try:
        graph = Graph()
        graph.parse(str(path), format="turtle")
    except Exception:  # noqa: BLE001 —— 坏文件留给规则执行报告，这里不炸证明
        return []
    try:
        from rdflib.plugins.sparql.algebra import translateQuery
        from rdflib.plugins.sparql.parser import parseQuery
    except Exception:  # noqa: BLE001
        return []

    specs: list[dict] = []
    for node in sorted(graph.subjects(RDF.type, _SH_SPARQL_RULE), key=str):
        if _is_deactivated(graph.value(node, _SH_DEACTIVATED)):
            continue
        for construct in graph.objects(node, _SH_CONSTRUCT):
            text = str(construct)
            try:
                query = translateQuery(parseQuery(text))
                template = [tuple(t) for t in (query.algebra.get("template") or [])]
            except Exception:  # noqa: BLE001 —— SPARQL 解析不了时跳过该规则
                continue
            if not template:
                continue
            bgp: list = []
            try:
                _collect_bgp_triples(query.algebra.get("p"), bgp)
            except Exception:  # noqa: BLE001
                bgp = []
            specs.append({
                "rule_node": str(node),
                "rule_local": local(node),
                "template": template,
                "bgp": bgp,
                "select": _construct_to_select(text),
            })
    return specs


def _rule_file_specs(path_str: str) -> list[dict]:
    path = Path(path_str)
    try:
        st = path.stat()
    except OSError:
        return []
    key = (str(path.resolve()), st.st_mtime_ns, st.st_size)
    cached = _RULE_SPEC_CACHE.get(key)
    if cached is not None:
        return cached
    specs = _parse_rule_file(path)
    if len(_RULE_SPEC_CACHE) > 128:
        _RULE_SPEC_CACHE.clear()
    _RULE_SPEC_CACHE[key] = specs
    return specs


def _term_matches(template_term, value) -> bool:
    if isinstance(template_term, Variable):
        return True
    if isinstance(template_term, (URIRef, Literal, BNode)):
        return template_term == value
    return False


def _template_seed(template, s, p, o) -> dict | None:
    """把结论三元组与 CONSTRUCT 模板对齐，返回模板变量绑定（WHERE 的种子）。"""
    bindings: dict = {}
    matched = False
    for triple in template:
        if len(triple) != 3:
            continue
        trial = dict(bindings)
        ok = True
        for term, value in zip(triple, (s, p, o)):
            if isinstance(term, Variable):
                name = str(term)
                if name in trial:
                    if trial[name] != value:
                        ok = False
                        break
                else:
                    trial[name] = value
            elif not _term_matches(term, value):
                ok = False
                break
        if ok:
            bindings = trial
            matched = True
    return bindings if matched else None


def _build_rule_premises(engine, patterns, bindings: dict, conclusion_triple) -> list[dict]:
    """按绑定实例化顶层正向 BGP，产出前提边（来源用 raw 判定）。"""
    premises: list[dict] = []
    seen: set = set()
    for pattern in patterns:
        terms = []
        ok = True
        for term in pattern:
            if isinstance(term, Variable):
                name = str(term)
                if name not in bindings:
                    ok = False
                    break
                terms.append(bindings[name])
            elif isinstance(term, (URIRef, Literal, BNode)):
                terms.append(term)
            else:  # Path 等非三元组模式不作为前提边
                ok = False
                break
        if not ok or len(terms) != 3:
            continue
        triple = (terms[0], terms[1], terms[2])
        if triple == conclusion_triple or triple in seen:
            continue
        if triple in engine.g:
            seen.add(triple)
            premises.append({
                "subject": local(triple[0]),
                "predicate": local(triple[1]),
                "object": local(triple[2]),
                "source": _premise_src(engine, *triple),
            })
    return premises


def _rule_id_for(path: Path, spec: dict) -> str:
    ids = _manifest_rule_ids(path).get(path.name, [])
    local_name = spec.get("rule_local") or ""
    if ids:
        matches = [rid for rid in ids if local_name == rid or local_name.startswith(rid)]
        if matches:
            return max(matches, key=len)
        if len(ids) == 1:
            return ids[0]
    match = re.match(r"^(R\d+[a-z]?)", local_name)
    return match.group(1) if match else (local_name or path.stem)


def _rule_layer_proof(engine, triple, s, p, o, conclusion) -> dict | None:
    """规则层产物归因：apply_rules 记录的三元组→文件映射 + 规则 WHERE 前提。"""
    trace = getattr(engine, "_rule_trace", None)
    derived_map = trace.get("derived") if isinstance(trace, dict) else {}
    if not isinstance(derived_map, dict):
        derived_map = {}
    attributed = derived_map.get(triple)
    if attributed:
        candidate_paths = [str(attributed)]
        trusted = True
    else:
        raw_paths: list = []
        for source in (
            trace.get("paths") if isinstance(trace, dict) else None,
            getattr(engine, "_rule_paths", None),
        ):
            for item in source or []:
                if str(item) not in raw_paths:
                    raw_paths.append(str(item))
        candidate_paths = raw_paths
        trusted = False
    if not candidate_paths:
        return None

    for path_str in candidate_paths:
        path = Path(path_str)
        for spec in _rule_file_specs(path_str):
            seed = _template_seed(spec["template"], s, p, o)
            if seed is None:
                continue
            bindings: dict | None = None
            if spec.get("select"):
                try:
                    result = engine.g.query(spec["select"], initBindings=dict(seed))
                    for row in result:
                        row_bindings = {
                            str(k): v for k, v in row.asdict().items() if v is not None
                        }
                        bindings = {**seed, **row_bindings}
                        break
                except Exception:  # noqa: BLE001 —— SPARQL 求值失败走降级
                    bindings = None
            if bindings is None:
                if not trusted:
                    continue
                bindings = dict(seed)
            premises = _build_rule_premises(engine, spec["bgp"], bindings, triple)
            return {
                "mode": "derived",
                "rule": _rule_id_for(path, spec),
                "axioms": [{
                    "iri": spec["rule_node"],
                    "type": "sh:SPARQLRule",
                    "file": path.name,
                }],
                "premises": premises,
                "conclusion": conclusion,
            }
    return None


def build_proof(engine, subject, predicate, obj) -> dict:
    """给定结论三元组（subject/predicate/obj 短名或 IRI），返回结构化证明 JSON。

    engine 需暴露 g（推理后图）、raw（原始断言图）、NS（默认命名空间）。
    返回 {mode, rule, axioms, premises, conclusion}。
    """
    s = _uri(engine, subject)
    p = _uri(engine, predicate)
    o_candidates = _object_terms(engine, obj)
    o = o_candidates[0]
    triple = (s, p, o)
    # 客体有多个字面量候选（如 "true" → 普通字符串 / 布尔）时按图里实际存在选定
    if len(o_candidates) > 1 and not (
        triple in engine.raw or triple in engine.g
    ):
        for candidate in o_candidates[1:]:
            if (s, p, candidate) in engine.raw or (s, p, candidate) in engine.g:
                o = candidate
                triple = (s, p, o)
                break
    conclusion = {"subject": local(s), "predicate": local(p), "object": local(o)}

    # 1) 本体直接断言：无推理依据，不伪造公理
    if triple in engine.raw:
        return {"mode": "asserted", "rule": None, "axioms": [], "premises": [],
                "conclusion": conclusion}

    # 2) 推理产生：按规则反查公理与前提
    if triple in engine.g:
        # 2a) R1 属性链
        for pc in engine.g.objects(p, OWL.propertyChainAxiom):
            chain = _chain_properties(engine.g, pc)
            if not chain:
                continue
            path = _find_chain_path(engine.g, s, o, chain)
            if path is None:
                continue
            premises = [
                {"subject": local(path[i]), "predicate": local(chain[i]),
                 "object": local(path[i + 1]),
                 "source": _premise_src(engine, path[i], chain[i], path[i + 1])}
                for i in range(len(chain))
            ]
            return {"mode": "derived", "rule": "property_chain",
                    "axioms": [{"iri": str(p), "type": "owl:propertyChainAxiom",
                                "chain": [local(x) for x in chain]}],
                    "premises": premises, "conclusion": conclusion}

        # 2b) R3 传递闭包
        if (p, RDF.type, OWL.TransitiveProperty) in engine.raw:
            path = _find_transitive_path(engine.raw, s, o, p)
            if path is not None and len(path) > 1:
                premises = [
                    {"subject": local(path[i]), "predicate": local(p),
                     "object": local(path[i + 1]), "source": "asserted"}
                    for i in range(len(path) - 1)
                ]
                return {"mode": "derived", "rule": "transitive",
                        "axioms": [{"iri": str(p), "type": "owl:TransitiveProperty"}],
                        "premises": premises, "conclusion": conclusion}

        # 2c) R4 类归属类型判定（rdf:type 结论）
        if p == RDF.type:
            for d in engine.raw.objects(s, RDF.type):
                if not isinstance(d, URIRef) or d == OWL.NamedIndividual:
                    continue
                sub_path = _subclass_path(engine.raw, d, o)
                if sub_path is None:
                    continue
                premises = [{"subject": local(s), "predicate": "type",
                             "object": local(d), "source": "asserted"}]
                for i in range(len(sub_path) - 1):
                    premises.append({
                        "subject": local(sub_path[i]), "predicate": "subClassOf",
                        "object": local(sub_path[i + 1]), "source": "asserted",
                    })
                return {"mode": "derived", "rule": "class_membership",
                        "axioms": [{"iri": str(o), "type": "rdfs:subClassOf"}],
                        "premises": premises, "conclusion": conclusion}

        # 2d) prp-inv：p 的逆属性
        # OWL 允许只声明单向（如 requires_capability owl:inverseOf required_by），
        # 因此两个方向都要查：objects() 查「p 声明了谁的逆」，subjects() 查「谁声明了是 p 的逆」。
        # 只查 objects() 在双向声明的本体上恰好能跑通，换单向声明的本体就静默失效
        # （表现为某些边点开没有依据，且无任何报错）。
        inverses = set(engine.g.objects(p, OWL.inverseOf)) | set(
            engine.g.subjects(OWL.inverseOf, p)
        )
        for inv in inverses:
            # 前提判定用 raw（原始断言图）而非 g：保证「前提是断言」，避免拿推理
            # 结果去证明推理结果。取舍：若逆属性前提本身是推出来的，这里查不到
            # （当前数据无此情形），该边会落到 2e 的诚实降级分支。
            if (o, inv, s) in engine.raw:
                return {
                    "mode": "derived",
                    "rule": "inverse_of",
                    "axioms": [{"iri": str(p), "type": "owl:inverseOf",
                                "inverse": local(inv)}],
                    "premises": [{"subject": local(o), "predicate": local(inv),
                                  "object": local(s), "source": "asserted"}],
                    "conclusion": conclusion,
                }

        # 2e) 规则层产物（SHACL SPARQLRule）：按实际产出归因规则并还原 WHERE 前提
        rule_proof = _rule_layer_proof(engine, triple, s, p, o, conclusion)
        if rule_proof is not None:
            return rule_proof

        # 2f) 推理产生但规则未识别：诚实降级，不给部分证明当完整
        return {"mode": "derived", "rule": None, "axioms": [], "premises": [],
                "conclusion": conclusion}

    # 3) 图中不存在：unproven
    return {"mode": "unproven", "rule": None, "axioms": [], "premises": [],
            "conclusion": conclusion}
