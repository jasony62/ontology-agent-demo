"""CQ 自动出题器（通用实现，零 LLM 依赖）。

分工：框架不内置 LLM，承担「出题指令生成 + 出题质检」两工位——
  - guide_cq_generation：生成宿主 LLM 出题指令（含 schema 对照、题型与建议配比、
    措辞规则、输出格式），宿主据此产出 CQ 问题数组；
  - validate_cqs：服务端确定性质检（格式/查重/类型预标/覆盖度），返回 usable /
    revise / duplicate 三档，供挑题人（人或维护者）终审。

设计动机（报告行动 13）：CQ 已从「建模前界定范围」升级为「生成→验收集成的判卷
标尺」（CQ4OE 基准 ★），且 LLM 出题覆盖度弱于领域专家、出题质量成为新瓶颈
（arXiv 2604.16258 ★）——所以出完必须过 validate 质检，不是出完就用。

反例守护：predicted_type 是建议标注（规则式启发，非权威判定）；dedup 仅对
调用方给出的既有题库（bank_path 存在时）；服务端只做确定性质检，不替宿主
编造题目。

从 agent_task 上移时改掉的领域耦合：
  - prompts 由调用方传入（默认取框架中立模板）
  - 题库路径由调用方传入（原来是模块级常量，指向领域包内 cq_tests.json）
  - schema 导出由调用方传入回调（原来相对导入领域包的 cq_tbox）
"""

from __future__ import annotations

import json
import os
import re

# 规则式类型预标：关键词 → 题型（LLM-free 可复现；中文问句启发匹配）
TYPE_HINTS: list[tuple[str, str]] = [
    (r"几个|多少|共有|计数", "counting"),
    (r"为什么|如何|谁能|可以执行|能够|依赖|传递|冲突|禁止|合规|推导|由.*得来", "derived"),
    (r"不能|不可以|无法|不允许|哪些.*不", "negative"),
    (r"什么|哪些|是谁|是什么|哪", "retrieval"),
]

# 疑问句式判定（中文问号结尾 + 含疑问标记，二者居其一即视为问题句式）
QUESTION_END = re.compile(r"[？?]\s*$")
QUESTION_WORD = re.compile(r"哪些|什么|是谁|谁|几个|多少|能不能|可不可以|如何|怎样|怎么|是否")


def normalize(text: str) -> str:
    """题干归一化（查重用：去空白与全部中英文标点、全小写）。

    「仅空格/标点差异」即视为同题（如『…能力？』vs『…能力！』），对齐
    方案验收口径：题干相同或仅空格/标点差异 → duplicate。
    """
    t = re.sub(r"[\s\u3000，。！？；：、,.!?;:'\"（）()\[\]【】]+", "", text.strip())
    return t.lower()


def anchor_terms(cq: str, prompts: dict, extra_terms=None) -> list[str]:
    """从题干提取 schema 中的类/属性术语锚点（命中即算锚点，用于过宽题判定）。

    extra_terms 供调用方注入**运行时** schema 术语（如 `tbox.schema_map(engine)`
    的短名集合），与 prompts 里的手写表取并集。SDK 不自己算术语：gen 必须保持
    零 rdflib/owlrl 依赖，算术语是调用方（领域包）的事。
    """
    terms = set(prompts.get("schema_terms", {}).get("classes", []))
    terms |= set(prompts.get("schema_terms", {}).get("properties", []))
    terms |= set(extra_terms or ())
    return sorted(t for t in terms if t.lower() in cq.lower())


# 声明锚点黑名单：OWL/RDF/RDFS 元词与内置类的**短名**口径，与 tbox.META_PRED /
# tbox._META_NS 对齐。这里不能 import tbox（会把 rdflib/owlrl 拖进 gen），所以
# 以短名复述一遍；新增元词时两处一起改，tests/test_cq_anchor_source.py 守着。
_META_ANCHOR_TERMS = {
    "thing", "nothing", "type", "subclassof", "subpropertyof", "label", "comment",
    "domain", "range", "equivalentclass", "equivalentproperty", "disjointwith",
    "intersectionof", "unionof", "complementof", "oneof", "first", "rest",
    "somevaluesfrom", "allvaluesfrom", "hasvalue", "onproperty", "restriction",
    "inverseof", "propertychainaxiom", "sameas", "cardinality",
}

# 声明锚点的本卷词表规模（对齐出题指令「提炼 6-8 个核心类与属性」）。
# 低于下限一律不采信：只声明一个「系统」就放过过宽题，等于没有检查。
_DECLARED_VOCAB_MIN = 6
_DECLARED_VOCAB_MAX = 8


def _declared_anchor_terms(raw, cq: str, prompts: dict) -> list[str]:
    """采信 LLM 在 CQ 条目里显式声明的锚点（R5 的最低规格）。

    只有 dict 入参才看得到 `anchor_terms`；`list[str]` 输入永远走 schema 锚点。
    逐项过滤：必须是长度 2-40 的非空字符串、真实出现在本题题干里、不是 OWL
    元词、不在领域停用词表（`prompts["declared_anchor_stopwords"]`）内。
    """
    if not isinstance(raw, dict):
        return []
    declared = raw.get("anchor_terms")
    if not isinstance(declared, list):
        return []
    stopwords = {str(w).strip().lower()
                 for w in prompts.get("declared_anchor_stopwords", []) if str(w).strip()}
    text = cq.lower()
    out: list[str] = []
    for term in declared:
        if not isinstance(term, str):
            continue
        term = term.strip()
        if not (2 <= len(term) <= 40):
            continue
        low = term.lower()
        if low in _META_ANCHOR_TERMS or low in stopwords:
            continue
        if low not in text:
            continue
        if term not in out:
            out.append(term)
    return out


def _declared_vocab_ok(items: list, prompts: dict) -> bool:
    """本卷声明词表规模是否达标（推荐规格的最后一道闸）。

    从本批次所有 dict 的合法声明项汇总成「本卷词表」，要求不同术语数落在
    6-8（对齐 `guide_cq_generation` 的「提炼 6-8 个核心类与属性」）。规模不足
    时整批声明一律不采信——单题自报一个词就能过检的闸门等于不存在。
    """
    vocab = set()
    for raw in items:
        if not isinstance(raw, dict):
            continue
        cq = str(raw.get("cq", raw)).strip()
        vocab |= set(_declared_anchor_terms(raw, cq, prompts))
    return _DECLARED_VOCAB_MIN <= len(vocab) <= _DECLARED_VOCAB_MAX


def predicted_type(cq: str) -> str:
    """规则式类型预标：按关键词命中次序给建议题型（retrieval 兜底）。"""
    for pattern, kind in TYPE_HINTS:
        if re.search(pattern, cq):
            return kind
    return "retrieval"


def is_question(cq: str) -> bool:
    """疑问句式判定：中文问号结尾 或 含疑问代词（二者满足其一即判疑问句式）。"""
    return bool(QUESTION_END.search(cq) or QUESTION_WORD.search(cq))


def _default_prompts() -> dict:
    from .prompts import load_prompts

    return load_prompts()


def guide_cq_generation(prompts: dict | None = None, engine=None, focus: str | None = None,
                        schema_map=None, requirements: list | None = None,
                        requirements_total: int | None = None,
                        requirements_limit: int | None = None) -> dict:
    """生成宿主 LLM 出题指令（含 schema 对照、题型、建议配比、措辞规则、输出格式）。

    focus 可选：提供全新领域描述时降级为 from_description 模式（无既有 schema 对照，
    指令从领域描述出发仍完整可用）；未提供时为 schema_anchored 模式（engine 提供时
    导出真实 schema 术语对照）。

    schema_map：可调用对象（engine -> {"classes":[{name,label}], "properties":[str]}）；
    缺省用同包 tbox.schema_map。

    requirements（#306）：人沉淀的出题要求，每条取 `rule` 注入「措辞规则」段，
    并把原文 / 规则一并回传，供工作台显示「本次加载了哪些要求」。注入不保证
    LLM 遵守：可机检条目由 validate_cqs 给出「疑似违反（请复核）」，不可机检
    条目如实标注，仍需人复核；告警不拦截入库。
    """
    prompts = prompts or _default_prompts()
    gen = prompts.get("cq_generation", {})
    loaded = [
        {
            "id": item.get("id"),
            "text": str(item.get("text") or "").strip(),
            "rule": str(item.get("rule") or "").strip(),
            "source": item.get("source"),
            "source_id": item.get("source_id"),
        }
        for item in (requirements or [])
        if isinstance(item, dict) and str(item.get("rule") or "").strip()
    ]

    if focus:  # 全新领域：focus 描述即锚点来源，不对照既有 schema
        schema_terms: dict = {}
        mode = "from_description"
    else:
        schema_terms = {}
        if engine is not None and hasattr(engine, "g"):
            if schema_map is None:
                from .tbox import schema_map as _sm  # 延迟导入：避免 import 期互相绑定

                schema_map = _sm
            sm = schema_map(engine)
            schema_terms = {
                "classes": [c["name"] for c in sm["classes"]],
                "properties": sm["properties"],
            }
        mode = ("schema_anchored"
                if schema_terms.get("classes") or schema_terms.get("properties")
                else "from_description")

    taxonomy_lines = "\n".join(f"  - {k}（{v}）" for k, v in gen["type_taxonomy"].items())
    mix_lines = "\n".join(f"  - {k}: {n} 题" for k, n in gen["suggested_mix"].items())
    rules = list(gen["phrasing_rules"]) + [item["rule"] for item in loaded]
    rules_lines = "\n".join(f"  - {r}" for r in rules)

    if mode == "schema_anchored":
        anchor_text = (
            "已有 schema 术语（题干必须至少用到其中 1 个）：\n"
            f"  - 类：{', '.join(schema_terms['classes'])}\n"
            f"  - 属性：{', '.join(schema_terms['properties'])}"
        )
    else:
        anchor_text = (
            f"全新领域（focus）：{focus or '未提供'}\n"
            "  无既有 schema 对照，请从领域描述出发提炼 6-8 个核心类与属性作为题干锚点，"
            "并在输出 JSON 的 anchor_terms 中显式声明。"
        )

    prompt = (
        f"你是在为『{prompts.get('description', '')}』出能力问题（CQ）。"
        f"请产出 {sum(gen['suggested_mix'].values())} 道\n"
        f"覆盖四类题型的 CQ（可直接用于本体能力评估）：\n\n"
        f"{anchor_text}\n\n"
        f"题型定义：\n{taxonomy_lines}\n\n"
        f"建议配比：\n{mix_lines}\n\n"
        f"措辞规则：\n{rules_lines}\n\n"
        f"输出格式：只输出 JSON 数组，元素为 {{'cq': 问题文本, 'expected_type': 题型, "
        f"'anchor_terms': [命中的类/属性短名]}}；严禁输出 JSON 以外的任何文字。"
    )

    return {
        "prompt": prompt,
        "schema_terms": schema_terms,
        "suggested_mix": gen["suggested_mix"],
        "mode": mode,
        # #306：加载了哪些出题要求（原文 + 规则），工作台据此显示可见提示。
        "requirements_loaded": loaded,
        "requirements_count": len(loaded),
        # #510：超限时如实说明「本次加载 N / 共 M」，不静默截断。
        "requirements_total": (requirements_total if requirements_total is not None
                               else len(loaded)),
        "requirements_limit": requirements_limit,
        "requirements_truncated": bool(
            requirements_total is not None and len(loaded) < requirements_total
        ),
        "requirements_notice": (
            f"本次只加载前 {len(loaded)} 条要求，其余 "
            f"{max(0, (requirements_total or 0) - len(loaded))} 条未加载"
            + (f"（上限 {requirements_limit} 条）" if requirements_limit else "")
            + "；请先归纳合并。"
            if requirements_total is not None and len(loaded) < requirements_total
            else ""
        ),
        "next_step": "将 LLM 输出的问题数组交给 validate_cqs 质检后再入题库",
    }


def _bank_case_items(bank) -> list | None:
    """把题库归一成 case 列表；形态无法识别时返回 None（调用方如实跳过）。

    题库两种法定形态：裸数组 `[{cq, id}, ...]`，以及带元信息的
    `{"suite": ..., "version": ..., "cases": [...]}`（仓库内 `cq_tests.json`
    用的就是后者）。只做形态识别，不改条目内容——条目可以是 dict / str。
    """
    if isinstance(bank, list):
        return bank
    if isinstance(bank, dict):
        cases = bank.get("cases")
        if isinstance(cases, list):
            return cases
    return None


def dedup_against_items(items: list, bank_path: str | None = None) -> dict:
    """对既有题库查重；路径不存在或解析失败时如实跳过。

    items 可为 str 或 dict（含 cq 键）混合列表——与 validate_cqs 输入同型。
    题库支持裸数组与 `{suite, cases}` 两种形态；撞题记录指向题库既有 case id
    （id / case_id 字段，缺省 None）。
    """
    cqs = [str(x) if not isinstance(x, dict) else str(x.get("cq", x)) for x in items]
    against = os.path.basename(bank_path) if bank_path else "cq_tests.json"
    if not bank_path or not os.path.exists(bank_path):
        return {"against": against, "skipped": True, "duplicates": []}
    try:
        with open(bank_path, encoding="utf-8") as _f:
            bank = json.load(_f)
    except Exception:
        return {"against": against, "skipped": True,
                "duplicates": [], "error": "题库解析失败，已跳过查重"}
    cases = _bank_case_items(bank)
    if cases is None:
        return {"against": against, "skipped": True, "duplicates": [],
                "error": "题库形态无法识别（缺 cases 列表），已跳过查重"}
    norm_bank: dict[str, str | None] = {}
    for item in cases:
        if isinstance(item, dict):
            cq_text = str(item.get("cq", ""))
            case_id = item.get("id") or item.get("case_id")
        else:
            cq_text, case_id = str(item), None
        norm = normalize(cq_text)
        if norm:
            norm_bank.setdefault(norm, case_id)
    dup = []
    for i, cq in enumerate(cqs):
        n = normalize(cq)
        if n and n in norm_bank:
            dup.append({"cq": cq, "index": i, "against_id": norm_bank[n]})
    return {"against": against, "skipped": False, "duplicates": dup}


def check_requirements(cq: str, requirements: list | None) -> list[dict]:
    """按可机检描述扫描一条题干，返回「疑似违反」列表（可能为空）。

    只做确定性判定；没有 `check` 的条目直接跳过（不可机检，不参与也不会误报）。
    调用方负责把结果渲染成「疑似违反第 N 条（请复核）」，不得据此拦截入库。
    """
    text = str(cq or "")
    findings: list[dict] = []
    for index, item in enumerate(requirements or [], start=1):
        if not isinstance(item, dict):
            continue
        check = item.get("check")
        if not isinstance(check, dict):
            continue
        kind = str(check.get("kind") or "")
        reason = ""
        if kind in {"forbid_terms", "require_terms"}:
            terms = [str(term) for term in (check.get("terms") or []) if str(term)]
            if kind == "forbid_terms":
                hit = [term for term in terms if term in text]
                if hit:
                    reason = f"出现禁用词：{'、'.join(hit)}"
            else:
                missing = [term for term in terms if term not in text]
                if missing:
                    reason = f"缺少必需词：{'、'.join(missing)}"
        elif kind == "max_chars":
            try:
                limit = int(check.get("value"))
            except (TypeError, ValueError):
                limit = 0
            if limit and len(text) > limit:
                reason = f"题干 {len(text)} 字，超过上限 {limit} 字"
        elif kind == "must_end_with":
            ending = str(check.get("value") or "")
            if ending and not text.endswith(ending):
                reason = f"未以「{ending}」结尾"
        if not reason:
            continue
        findings.append({
            "index": index,
            "item_id": item.get("id"),
            "text": str(item.get("text") or "").strip(),
            "rule": str(item.get("rule") or "").strip(),
            "reason": reason,
            "message": f"疑似违反第 {index} 条要求（请复核）：{reason}",
        })
    return findings


def validate_cqs(cqs: list, prompts: dict | None = None,
                 bank_path: str | None = None, extra_terms=None,
                 allow_declared_anchors: bool = False,
                 requirements: list | None = None) -> dict:
    """服务端确定性质检：格式 / 查重 / 类型预标 / 覆盖度报告。

    返回三档标注（usable / revise / duplicate）与覆盖度统计。predicted_type 为
    建议标注（非权威判定，终审是挑题的人）。

    extra_terms：调用方注入的运行时 schema 术语（`set[str]`），与 prompts 手写表
    并集后参与过宽题判定；不传时行为与旧版逐字节一致。

    allow_declared_anchors：为 True 时采信 dict 条目里的 `anchor_terms` 声明
    （`focus` 模式的出题产物）。声明项受题干匹配 / 元词黑名单 / 领域停用词表 /
    本卷词表规模（6-8）四重约束，且只影响「过宽题」判定。

    requirements（#509）：人沉淀的出题要求。只消费条目里可选的 `check` 机检
    描述，逐题把「疑似违反」放进 `warnings`；不改变 `status` / `usable` 判定，
    也不拦截入库。不传时返回结构与改造前逐字节一致。
    """
    if prompts is None:
        prompts = _default_prompts()
    gen = prompts.get("cq_generation", {})

    if not cqs:
        return {
            "total": 0, "usable": 0, "revise": 0, "duplicate": 0,
            "results": [], "coverage": {},
            "error": "空 CQ 列表：请先出题再质检（先调 guide_cq_generation 拿指令）。",
        }

    items = cqs if isinstance(cqs, list) else list(cqs)
    dedup = dedup_against_items(items, bank_path)
    dup_norm = {normalize(d["cq"]) for d in dedup["duplicates"]}

    declared_enabled = bool(allow_declared_anchors) and _declared_vocab_ok(items, prompts)

    results = []
    seen: dict[str, int] = {}  # 本次输入内的同义去重（normalized -> index）
    for i, raw in enumerate(items):
        cq = str(raw) if not isinstance(raw, dict) else str(raw.get("cq", raw))
        cq = cq.strip()
        if not cq:
            results.append({"cq": cq, "status": "revise", "reason": "空题干"})
            continue
        anchor = anchor_terms(cq, prompts, extra_terms)
        declared = (_declared_anchor_terms(raw, cq, prompts)
                    if declared_enabled else [])
        norm = normalize(cq)

        # 内部重复 / 题库撞题
        if norm in seen:
            results.append({"cq": cq, "status": "duplicate",
                            "reason": f"与本次输入第 {seen[norm]+1} 题重复"})
            continue
        if norm in dup_norm:
            dup_id = next((d.get("against_id") for d in dedup["duplicates"]
                           if normalize(d["cq"]) == norm), None)
            results.append({"cq": cq, "status": "duplicate",
                            "reason": "与既有题库撞题", "against_id": dup_id})
            continue

        # 句式 / 过宽
        if not is_question(cq):
            results.append({"cq": cq, "status": "revise", "reason": "非问题句式：应为疑问句"})
            continue
        if not anchor and not declared:
            results.append({"cq": cq, "status": "revise", "reason": "过宽题：无 schema 术语锚点"})
            continue

        record = {"cq": cq, "status": "usable",
                  "predicted_type": predicted_type(cq),
                  "anchor_terms": sorted(set(anchor) | set(declared))}
        if declared:
            # 审计线索：本题至少有一个锚点是 LLM 声明、非 schema 命中。
            record["anchor_source"] = "mixed" if anchor else "declared"
        results.append(record)
        seen.setdefault(norm, len(results) - 1)

    usable = [r for r in results if r["status"] == "usable"]
    revise = [r for r in results if r["status"] == "revise"]
    dup_list = [r for r in results if r["status"] == "duplicate"]

    # #509：只在调用方传了 requirements 时补 warnings，旧调用方响应逐字节不变。
    if requirements is not None:
        for record in results:
            findings = check_requirements(str(record.get("cq") or ""), requirements)
            record["warnings"] = [finding["message"] for finding in findings]
            if findings:
                record["requirement_warnings"] = findings

    # 覆盖度：按 usable 题目的 predicted_type 统计 + 缺口提醒
    coverage = {}
    if usable:
        dist = {}
        for r in usable:
            dist[r["predicted_type"]] = dist.get(r["predicted_type"], 0) + 1
        coverage = {"by_type": dist, "total": len(usable)}
        gaps = []
        for kind, want in gen.get("suggested_mix", {}).items():
            got = dist.get(kind, 0)
            if got < want:
                gaps.append(f"{kind} 偏少（建议 {want}，现有 {got}）")
        coverage["gaps"] = gaps if gaps else []

    return {
        "total": len(results),
        "usable": len(usable),
        "revise": len(revise),
        "duplicate": len(dup_list),
        "results": results,
        "coverage": coverage,
        "dedup": dedup,
    }
