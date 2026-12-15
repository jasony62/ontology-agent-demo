"""原料评分与分流（#624）：确定性层 + 伴生层双层加权。

确定性层（纯函数、可复算、不调 LLM）：
  - D1 来源可靠性：资料 tags / format / track / uploaded_by + provenance；资料级
    预计算，原料按 source_doc 继承；
  - D2 业务关联度：与领域 OWL 类 / 属性名、CQ 关键词词表的重叠；
  - D3 知识增量性：与库内词汇近似比对并标置信度。

伴生层（抽取时智能体顺带产出、冻结在条目上）：
  - D4 通用性 / D5 确定性模糊度：分数 + 引用原文依据；服务端只解析、验依据
    可定位性与加权合并。缺失伴生分记「未评」，按剩余维度归一，标签强制
    「需人工判断」。

三级标签（推荐入库 / 需人工判断 / 不建议入库）只是预填排序分流，不是门禁；
权重与阈值走 框架默认 → 领域包 → 工作区 三层合并配置。
"""

from __future__ import annotations

import copy
import json
import re
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

from api import workspaces
from cq import cq_store
from cq.prompts_store import _deep_merge, validate_id
from extraction import schema as extraction_schema
from extraction.schema import SCORING_FIELD, ExtractionError, source_file_id

DEFAULT_FILE = Path(__file__).with_name("default_scoring.json")
DEFAULT_CONFIG: dict = json.loads(DEFAULT_FILE.read_text(encoding="utf-8"))
SCORING_FILE = "extraction_scoring.json"
# 领域包 / 工作区兼容别名（读时按顺序合并，写只写 canonical）
DOMAIN_CANDIDATES = ("extraction_scoring.json", "ontology_extraction_scoring.json")
MAX_BYTES = 128 * 1024
WEIGHT_KEYS = ("D1", "D2", "D3", "D4", "D5")


def default_config() -> dict:
    return json.loads(json.dumps(DEFAULT_CONFIG, ensure_ascii=False))


def _now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _num(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _clamp(value: float, low: float = 0.0, high: float = 100.0) -> float:
    return max(low, min(high, value))


def validate_config(config: Any) -> dict:
    """校验并规范化评分配置（缺失段回落默认，权重 / 阈值严格校验）。"""
    if not isinstance(config, dict):
        raise ExtractionError("INVALID_SCORING_CONFIG", "评分配置必须是 JSON 对象。", stage="scoring")
    merged = _deep_merge(default_config(), config)
    weights = merged.get("weights")
    if not isinstance(weights, dict):
        raise ExtractionError("INVALID_SCORING_CONFIG", "weights 必须是对象（D1–D5）。", stage="scoring")
    out_weights: dict[str, float] = {}
    for key in WEIGHT_KEYS:
        value = weights.get(key)
        if not _num(value) or value < 0:
            raise ExtractionError(
                "INVALID_SCORING_CONFIG",
                f"weights.{key} 必须是非负数字，实际为 {value!r}",
                stage="scoring",
            )
        out_weights[key] = float(value)
    if sum(out_weights.values()) <= 0:
        raise ExtractionError("INVALID_SCORING_CONFIG", "weights 总和必须大于 0。", stage="scoring")
    thresholds = merged.get("thresholds")
    if not isinstance(thresholds, dict):
        raise ExtractionError("INVALID_SCORING_CONFIG", "thresholds 必须是对象（recommend / manual）。", stage="scoring")
    for key in ("recommend", "manual"):
        if not _num(thresholds.get(key)):
            raise ExtractionError(
                "INVALID_SCORING_CONFIG", f"thresholds.{key} 必须是数字。", stage="scoring",
            )
    manual = float(thresholds["manual"])
    recommend = float(thresholds["recommend"])
    if not (0 <= manual <= recommend <= 100):
        raise ExtractionError(
            "INVALID_SCORING_CONFIG",
            f"阈值必须满足 0 ≤ manual ≤ recommend ≤ 100，实际 manual={manual} recommend={recommend}",
            stage="scoring",
        )
    labels = merged.get("labels")
    if not isinstance(labels, dict):
        raise ExtractionError("INVALID_SCORING_CONFIG", "labels 必须是对象。", stage="scoring")
    for key in ("recommend", "manual", "discourage"):
        if not isinstance(labels.get(key), str) or not labels[key].strip():
            raise ExtractionError(
                "INVALID_SCORING_CONFIG", f"labels.{key} 必须是非空字符串。", stage="scoring",
            )
    merged["weights"] = out_weights
    merged["thresholds"] = {"recommend": recommend, "manual": manual}
    return merged


def config_path(ontology_id: str) -> Path:
    checked = validate_id(ontology_id)
    root = workspaces.root().resolve()
    target = (workspaces.workspace_dir(checked) / SCORING_FILE).resolve()
    try:
        target.relative_to(root)
    except ValueError as exc:
        raise ValueError(f"评分配置路径越界：{target} 不在 {root} 之内") from exc
    return target


def domain_paths(ontology_id: str) -> list[Path]:
    try:
        from config import load_config

        directory = load_config().domain_dir(ontology_id)
    except Exception:  # noqa: BLE001
        return []
    if not Path(directory).is_dir():
        return []
    return [Path(directory) / name for name in DOMAIN_CANDIDATES if (Path(directory) / name).is_file()]


def _read_json(path: Path) -> dict:
    if path.stat().st_size > MAX_BYTES:
        raise ValueError(f"评分配置过大（上限 {MAX_BYTES} 字节）：{path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"评分配置无法解析：{path}（{exc}）") from exc
    if not isinstance(data, dict):
        raise ValueError(f"评分配置必须是 JSON 对象：{path}")
    return data


def seed_config(ontology_id: str) -> dict:
    base = default_config()
    for candidate in domain_paths(ontology_id):
        try:
            base = _deep_merge(base, _read_json(candidate))
        except ValueError:
            continue
    return base


def load_config(ontology_id: str, config: dict | None = None) -> dict:
    """生效配置：若传入 config 则作为工作区草稿覆盖；否则读工作区文件。"""
    if isinstance(config, dict):
        return validate_config(_deep_merge(seed_config(ontology_id), config))
    path = config_path(ontology_id)
    if path.is_file():
        try:
            return validate_config(_deep_merge(seed_config(ontology_id), _read_json(path)))
        except (ValueError, ExtractionError):
            return validate_config(seed_config(ontology_id))
    return validate_config(seed_config(ontology_id))


# 别名
load = load_config


def source(ontology_id: str) -> str:
    if config_path(ontology_id).is_file():
        return "workspace"
    if domain_paths(ontology_id):
        return "domain"
    return "default"


def save_config(ontology_id: str, config: dict) -> dict:
    """保存评分草稿到工作区；只写工作区覆盖，不动领域包。"""
    if not isinstance(config, dict):
        raise ExtractionError("INVALID_SCORING_CONFIG", "评分配置必须是 JSON 对象。", stage="scoring")
    validated = load_config(ontology_id, config)
    target = config_path(ontology_id)
    target.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(validated, ensure_ascii=False, indent=2) + "\n"
    if len(text.encode("utf-8")) > MAX_BYTES:
        raise ExtractionError("INVALID_SCORING_CONFIG", f"评分配置过大（上限 {MAX_BYTES} 字节）。", stage="scoring")
    tmp = target.with_suffix(".json.tmp")
    try:
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(target)
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
    return load_config(ontology_id)


save = save_config


def reset_config(ontology_id: str) -> dict:
    config_path(ontology_id).unlink(missing_ok=True)
    return load_config(ontology_id)


reset = reset_config


# ---------------------------------------------------------------- 词表 / 资料预计算


def _terms_from_text(text: str, *, min_len: int = 2) -> list[str]:
    """把一段文本切成可做词法重叠的词项：中文 2-4 字片段 + 英文/数字词。"""
    out: list[str] = []
    raw = str(text or "")
    for chunk in re.findall(r"[\u4e00-\u9fff]+", raw):
        if len(chunk) >= min_len:
            out.append(chunk)
            for size in (2, 3, 4):
                if len(chunk) >= size and size != len(chunk):
                    for idx in range(0, len(chunk) - size + 1):
                        piece = chunk[idx:idx + size]
                        if len(piece) >= min_len:
                            out.append(piece)
    for token in re.findall(r"[A-Za-z][A-Za-z0-9_]{1,}", raw):
        low = token.lower()
        if len(low) >= min_len:
            out.append(low)
    return out


def collect_vocabulary(
    engine: Any = None,
    package_dir: str | Path | None = None,
    spec: dict | None = None,
) -> list[str]:
    """收集领域词表：OWL 类 / 属性短名与 label + CQ 题面关键词。只读。"""
    terms: set[str] = set()
    # 1) 引擎编辑模型（优先，不碰活图：只读已有结构）
    if engine is not None:
        try:
            model = engine.edit_model()
        except Exception:  # noqa: BLE001
            model = None
        if isinstance(model, dict):
            for bucket in ("classes", "objectProps", "dataProps", "individuals"):
                for item in model.get(bucket) or []:
                    if not isinstance(item, dict):
                        continue
                    for key in ("id", "label", "description"):
                        value = str(item.get(key) or "").strip()
                        if value:
                            terms.add(value)
                            terms.update(_terms_from_text(value))
    # 2) 包内 OWL 文件（无引擎时兜底）
    if package_dir is not None and engine is None:
        try:
            from rdflib import OWL, RDF, RDFS

            from reasoner.engine import OntologyEngine

            pkg = Path(package_dir)
            owls = sorted(pkg.glob("*.owl"))
            if len(owls) == 1:
                graph = OntologyEngine(onto_path=str(owls[0]), extensions_dir=None).g
            else:
                graph = None
            if graph is not None:
                for cls in graph.subjects(RDF.type, OWL.Class):
                    local = str(cls).rsplit("#", 1)[-1].rsplit("/", 1)[-1]
                    terms.add(local)
                    terms.update(_terms_from_text(local))
                    for label in graph.objects(cls, RDFS.label):
                        terms.add(str(label))
                        terms.update(_terms_from_text(str(label)))
                for prop_type in (OWL.ObjectProperty, OWL.DatatypeProperty):
                    for prop in graph.subjects(RDF.type, prop_type):
                        local = str(prop).rsplit("#", 1)[-1].rsplit("/", 1)[-1]
                        terms.add(local)
                        terms.update(_terms_from_text(local))
                        for label in graph.objects(prop, RDFS.label):
                            terms.add(str(label))
                            terms.update(_terms_from_text(str(label)))
        except Exception:  # noqa: BLE001 —— 词表是增强信息
            pass
    # 3) CQ 题面关键词
    if package_dir is not None:
        cq_path = Path(package_dir) / "cq_tests.json"
        if cq_path.is_file():
            try:
                raw = json.loads(cq_path.read_text(encoding="utf-8"))
                for case in raw.get("cases") or []:
                    if not isinstance(case, dict):
                        continue
                    for field in ("cq", "description", "rule", "assertion_summary"):
                        value = case.get(field)
                        if isinstance(value, str) and value.strip():
                            terms.update(_terms_from_text(value))
                    exp = case.get("expected")
                    if isinstance(exp, dict):
                        for value in exp.values():
                            if isinstance(value, str):
                                terms.update(_terms_from_text(value))
            except Exception:  # noqa: BLE001
                pass
    if spec:
        for name, entry in (spec.get("categories") or {}).items():
            if isinstance(entry, dict):
                for key in ("label", "description"):
                    value = str(entry.get(key) or "").strip()
                    if value:
                        terms.update(_terms_from_text(value))
    return sorted({term.strip() for term in terms if str(term).strip() and len(str(term).strip()) >= 2})


def _material_for(package_dir: str | Path | None, file_id: str) -> dict | None:
    if package_dir is None or not file_id:
        return None
    try:
        from materials import store as materials_store

        data = materials_store.load_registry(package_dir)
        _idx, item = materials_store.find_material(data, file_id)
        return dict(item)
    except Exception:  # noqa: BLE001
        return None


def material_reliability(material: dict | None, config: dict | None = None, *, provenance: dict | None = None) -> dict:
    """D1 来源可靠性：资料级预计算（tags / format / track / uploaded_by + provenance）。"""
    cfg = (config or default_config()).get("source_reliability") or {}
    base = float(cfg.get("base", 40))
    score = base
    factors: dict[str, Any] = {"base": base}
    material = material or {}
    fmt = str(material.get("format") or "").lower()
    format_scores = cfg.get("format_scores") or {}
    fmt_score = float(format_scores.get(fmt, 0))
    score += fmt_score
    factors["format"] = {"value": fmt, "score": fmt_score}
    track = str(material.get("track") or "").lower()
    track_scores = cfg.get("track_scores") or {}
    track_score = float(track_scores.get(track, 0))
    score += track_score
    factors["track"] = {"value": track, "score": track_score}
    tags = [str(tag) for tag in (material.get("tags") or [])]
    pos_map = cfg.get("positive_tags") or {}
    neg_map = cfg.get("negative_tags") or {}
    tag_delta = 0.0
    tag_items: list[dict] = []
    for tag in tags:
        delta = float(pos_map.get(tag, 0)) + float(neg_map.get(tag, 0))
        if delta:
            tag_delta += delta
            tag_items.append({"tag": tag, "score": delta})
    cap = float(cfg.get("tag_cap", 30))
    tag_delta = max(-cap, min(cap, tag_delta))
    score += tag_delta
    factors["tags"] = tag_items
    factors["tag_total"] = tag_delta
    uploaded_by = str(material.get("uploaded_by") or "").strip()
    if uploaded_by:
        score += 5
        factors["uploaded_by"] = {"value": uploaded_by, "score": 5}
    if material.get("filename"):
        bonus = float(cfg.get("has_filename_score", 5))
        score += bonus
        factors["filename"] = bonus
    sha_bonus = float(cfg.get("provenance_sha_score", 5))
    if provenance and str(provenance.get("source_sha256") or "").strip():
        score += sha_bonus
        factors["provenance"] = {"source_sha256": True, "score": sha_bonus}
    final = round(_clamp(score), 2)
    basis_parts = []
    if material.get("file_id"):
        basis_parts.append(f"来源 {material.get('file_id')}")
    if fmt:
        basis_parts.append(f"format={fmt}({fmt_score:+g})")
    if track:
        basis_parts.append(f"track={track}({track_score:+g})")
    if tags:
        basis_parts.append(f"tags={','.join(tags)}({tag_delta:+g})")
    if uploaded_by:
        basis_parts.append(f"uploaded_by={uploaded_by}(+5)")
    basis = "；".join(basis_parts) if basis_parts else "来源资料元信息不可用，按基础分计。"
    return {
        "score": final,
        "basis": basis,
        "factors": factors,
        "confidence": 1.0,
        "source": "material",
        "inherited": True,
    }


def score_d1(extract: dict, *, material: dict | None = None, config: dict | None = None) -> dict:
    provenance = extract.get("provenance") if isinstance(extract.get("provenance"), dict) else {}
    return material_reliability(material, config, provenance=provenance)


score_source_reliability = score_d1


def precompute_material_scores(
    package_dir: str | Path | None,
    config: dict | None = None,
) -> dict[str, dict]:
    """资料级预计算（每个资料只算一次，原料按 source_doc 继承）。"""
    cfg = config or default_config()
    out: dict[str, dict] = {}
    if package_dir is None:
        return out
    try:
        from materials import store as materials_store

        data = materials_store.load_registry(package_dir)
    except Exception:  # noqa: BLE001
        return out
    for item in data.get("materials") or []:
        fid = str(item.get("file_id") or "")
        if fid:
            # provenance 的 sha 加分放在原料继承时按条判断，这里先算资料本体分
            base = material_reliability(item, cfg, provenance=None)
            out[fid] = {
                **base,
                "material_sha256": str(item.get("sha256") or ""),
                "material": dict(item),
            }
    return out


def _flatten_payload(payload: Any) -> str:
    if isinstance(payload, str):
        return payload
    if isinstance(payload, (int, float, bool)) or payload is None:
        return str(payload or "")
    if isinstance(payload, list):
        return " ".join(_flatten_payload(item) for item in payload)
    if isinstance(payload, dict):
        return " ".join(_flatten_payload(value) for value in payload.values())
    return str(payload)


def score_d2(
    extract: dict,
    vocabulary: list[str] | set[str] | tuple[str, ...] | None = None,
    config: dict | None = None,
) -> dict:
    """D2 业务关联度：原料文本与领域词表的词法重叠。"""
    cfg = (config or default_config()).get("business_relevance") or {}
    base = float(cfg.get("base", 20))
    per_hit = float(cfg.get("per_hit", 15))
    max_hits = int(cfg.get("max_hits", 5))
    min_len = int(cfg.get("min_term_length", 2))
    text = " ".join([
        str(extract.get("evidence") or ""),
        _flatten_payload(extract.get("payload")),
    ]).lower()
    terms = [str(term).lower() for term in (vocabulary or []) if str(term).strip()]
    hits: list[str] = []
    seen: set[str] = set()
    for term in sorted(set(terms)):
        if len(term) < min_len or term in seen:
            continue
        if term in text:
            hits.append(term)
            seen.add(term)
        if len(hits) >= max_hits:
            break
    score = _clamp(base + len(hits) * per_hit)
    basis = (
        f"命中领域词 {len(hits)} 个：{'、'.join(hits[:max_hits])}"
        if hits else "未命中领域词表，按基础分计。"
    )
    return {
        "score": round(score, 2),
        "basis": basis,
        "confidence": 1.0,
        "factors": {"base": base, "per_hit": per_hit, "hits": hits, "max_hits": max_hits},
    }


score_business_relevance = score_d2


def _extract_focus_text(extract: dict) -> str:
    payload = extract.get("payload") if isinstance(extract.get("payload"), dict) else {}
    category = str(extract.get("category") or "")
    if category == "terminology":
        return str(payload.get("term") or payload.get("definition") or "")
    if category == "caliber":
        return str(payload.get("field") or payload.get("definition") or "")
    if category == "rule":
        return " ".join(str(payload.get(key) or "") for key in ("condition", "action", "threshold"))
    if category == "process":
        return " ".join([_flatten_payload(payload.get("nodes")), _flatten_payload(payload.get("transitions"))])
    return _flatten_payload(payload)


def score_d3(
    extract: dict,
    vocabulary: list[str] | set[str] | tuple[str, ...] | None = None,
    config: dict | None = None,
    *,
    existing_terms: list[str] | set[str] | tuple[str, ...] | None = None,
) -> dict:
    """D3 知识增量性：与库内 / 已有词汇近似比对并标置信度。"""
    cfg = (config or default_config()).get("incrementality") or {}
    target = _extract_focus_text(extract).strip().lower()
    candidates = sorted({
        str(term).strip().lower()
        for term in (*(list(vocabulary or [])), *(list(existing_terms or [])))
        if str(term).strip()
    })
    if not target or not candidates:
        score = float(cfg.get("novel_score", 90))
        return {
            "score": round(_clamp(score), 2),
            "basis": "缺少可比对词表或目标文本，按全新知识计。" if target else "目标文本为空，按全新知识计。",
            "confidence": float(cfg.get("novel_confidence", 0.85)),
            "factors": {"matched": None, "similarity": 0.0, "candidates": len(candidates)},
        }
    best_term = ""
    best_ratio = 0.0
    for term in candidates:
        if term == target:
            best_term, best_ratio = term, 1.0
            break
        # 短词只做精确匹配，长词做近似比对，避免单字噪声
        if len(term) < 2:
            continue
        ratio = SequenceMatcher(None, target, term).ratio()
        if ratio > best_ratio:
            best_ratio, best_term = ratio, term
    exact = best_ratio >= 1.0
    if exact:
        score = float(cfg.get("exact_score", 5))
        confidence = float(cfg.get("exact_confidence", 1.0))
        basis = f"与库内条目「{best_term}」完全重复。"
    elif best_ratio >= float(cfg.get("high_similarity", 0.85)):
        score = float(cfg.get("high_score", 30))
        confidence = float(cfg.get("high_confidence", 0.75))
        basis = f"与库内条目「{best_term}」高度近似（相似度 {best_ratio:.2f}），可能重复。"
    elif best_ratio >= float(cfg.get("medium_similarity", 0.65)):
        score = float(cfg.get("medium_score", 55))
        confidence = float(cfg.get("medium_confidence", 0.55))
        basis = f"与库内条目「{best_term}」存在一定重叠（相似度 {best_ratio:.2f}）。"
    else:
        score = float(cfg.get("novel_score", 90))
        confidence = float(cfg.get("novel_confidence", 0.85))
        basis = (
            f"未发现与库内词汇的明显重复（最高相似度 {best_ratio:.2f}）。"
            if best_term else "未发现与库内词汇的明显重复。"
        )
    return {
        "score": round(_clamp(score), 2),
        "basis": basis,
        "confidence": round(confidence, 2),
        "factors": {
            "matched": best_term or None,
            "similarity": round(best_ratio, 4),
            "exact": exact,
            "candidates": len(candidates),
        },
    }


score_incrementality = score_d3


# ---------------------------------------------------------------- 伴生层 / 合成 / 标签


def _companion_entry(value: Any, *, label: str, content: str | None = None) -> dict:
    if isinstance(value, dict):
        score = value.get("score", value.get(label))
        basis = value.get("basis") or value.get("evidence") or value.get("quote") or ""
        basis_located = value.get("basis_located")
        frozen = bool(value.get("frozen"))
    else:
        score = value
        basis = ""
        basis_located = None
        frozen = False
    if score is None or score == "":
        return {
            "score": None,
            "basis": str(basis or ""),
            "basis_located": None,
            "frozen": frozen,
            "display": "未评",
        }
    if not _num(score) or not (0 <= float(score) <= 100):
        raise ExtractionError(
            "INVALID_COMPANION",
            f"伴生分 {label} 必须是 0–100 的数字，实际为 {score!r}",
            stage="scoring",
        )
    basis_text = str(basis or "").strip()
    if basis_located is None:
        if content is not None and basis_text:
            basis_located = bool(extraction_schema.locate_evidence(content, basis_text).get("located"))
        else:
            basis_located = None if content is None else False
    return {
        "score": round(float(score), 2),
        "basis": basis_text,
        "basis_located": basis_located,
        "frozen": bool(frozen or True),
    }


def _extract_companion(extract: dict, content: str | None = None) -> tuple[dict, dict, dict]:
    """从 scoring 扩展位（或已冻结结构）读取 D4 / D5 伴生层。"""
    scoring = extract.get(SCORING_FIELD) if isinstance(extract.get(SCORING_FIELD), dict) else {}
    raw: dict[str, Any] = {}
    for key in ("companion", "companion_scores"):
        if isinstance(scoring.get(key), dict):
            raw.update(scoring[key])
    for key in ("D4", "generality"):
        if key in raw:
            raw.setdefault("generality", raw[key])
        if key in scoring:
            raw.setdefault("generality", scoring[key])
    for key in ("D5", "determinacy"):
        if key in raw:
            raw.setdefault("determinacy", raw[key])
        if key in scoring:
            raw.setdefault("determinacy", scoring[key])
    # 顶层兼容（store 已搬入 scoring，但直接调用 score_extract 时也接受）
    for key in ("companion", "companion_scores"):
        if isinstance(extract.get(key), dict):
            for sub in ("generality", "determinacy", "D4", "D5"):
                if sub in extract[key] and sub not in raw:
                    raw[sub] = extract[key][sub]
    if "generality" not in raw and "D4" in raw:
        raw["generality"] = raw["D4"]
    if "determinacy" not in raw and "D5" in raw:
        raw["determinacy"] = raw["D5"]
    gen = _companion_entry(raw.get("generality", raw.get("D4")), label="generality", content=content)
    det = _companion_entry(raw.get("determinacy", raw.get("D5")), label="determinacy", content=content)
    companion: dict[str, Any] = {
        "generality": gen,
        "determinacy": det,
        "D4": gen,
        "D5": det,
        "missing": bool(gen["score"] is None or det["score"] is None),
    }
    missing = [name for name, entry in (("D4", gen), ("D5", det)) if entry["score"] is None]
    return companion, gen, det


def compute_composite(
    dimensions: dict[str, float | None],
    weights: dict[str, float],
    *,
    missing_companion: bool = False,
) -> dict:
    """按剩余维度归一加权；缺伴生分强制「需人工判断」。"""
    present = {key: float(dimensions[key]) for key in WEIGHT_KEYS if dimensions.get(key) is not None}
    total_weight = sum(float(weights.get(key, 0)) for key in present)
    if total_weight <= 0:
        composite = 0.0
    else:
        composite = sum(
            float(present[key]) * float(weights.get(key, 0)) for key in present
        ) / total_weight
    return {
        "composite": round(composite, 2),
        "available_dimensions": list(present.keys()),
        "effective_weights": {
            key: round(float(weights.get(key, 0)) / total_weight, 4) if total_weight > 0 else 0.0
            for key in present
        },
        "missing_companion": bool(missing_companion),
    }


def classify_label(composite: float, thresholds: dict, labels: dict, *, missing_companion: bool = False) -> tuple[str, str]:
    if missing_companion:
        return "manual", str(labels.get("manual") or "需人工判断")
    recommend = float(thresholds.get("recommend", 75))
    manual = float(thresholds.get("manual", 45))
    if composite >= recommend:
        return "recommend", str(labels.get("recommend") or "推荐入库")
    if composite >= manual:
        return "manual", str(labels.get("manual") or "需人工判断")
    return "discourage", str(labels.get("discourage") or "不建议入库")


def _preserved_human_fields(existing: dict | None) -> dict:
    if not isinstance(existing, dict):
        return {}
    keep = {}
    for key in (
        "human_disposition", "human_reason", "human_updated_at",
        "disposition_changed", "disposition_changed_at", "status_before_superseded",
    ):
        if key in existing:
            keep[key] = existing[key]
    return keep


def score_extract(
    extract: dict,
    *,
    config: dict | None = None,
    vocabulary: list[str] | None = None,
    material_cache: dict[str, dict] | None = None,
    package_dir: str | Path | None = None,
    content: str | None = None,
    existing_terms: list[str] | None = None,
) -> dict:
    """给单条原料计算 scoring 扩展位（纯计算，不改原对象）。"""
    active = validate_config(config or default_config())
    material_cache = material_cache or {}
    file_id = source_file_id(extract.get("source_doc"))
    material = None
    if package_dir is not None:
        material = _material_for(package_dir, file_id)
    cached = material_cache.get(file_id) if isinstance(material_cache, dict) else None
    prov = extract.get("provenance") if isinstance(extract.get("provenance"), dict) else {}
    sha_bonus = float((active.get("source_reliability") or {}).get("provenance_sha_score", 5))
    if (
        isinstance(cached, dict)
        and "score" in cached
        and (
            material is None
            or cached.get("material_sha256") == str(material.get("sha256") or "")
        )
    ):
        # 资料级预计算继承：同一资料只算一次，原料按 source_doc 复用结果；
        # 仅 provenance.source_sha256 的加分按条叠加。
        d1 = copy.deepcopy(cached)
        d1.pop("material_sha256", None)
        d1.pop("material", None)
        if prov.get("source_sha256") and sha_bonus:
            d1["score"] = round(_clamp(float(d1["score"]) + sha_bonus), 2)
            factors = d1.setdefault("factors", {})
            factors["provenance"] = {"source_sha256": True, "score": sha_bonus}
            d1["basis"] = str(d1.get("basis") or "") + f"；provenance.source_sha256(+{sha_bonus:g})"
        d1["inherited"] = True
    else:
        d1 = material_reliability(material, active, provenance=prov)
    d2 = score_d2(extract, vocabulary or [], active)
    d3 = score_d3(extract, vocabulary or [], active, existing_terms=existing_terms)
    if content is None and package_dir is not None:
        content_ctx = _content_for(package_dir, file_id)
        content = content_ctx
    companion, gen, det = _extract_companion(extract, content)
    missing_companion = bool(gen["score"] is None or det["score"] is None)
    dimensions: dict[str, float | None] = {
        "D1": d1["score"],
        "D2": d2["score"],
        "D3": d3["score"],
        "D4": gen["score"],
        "D5": det["score"],
    }
    weights = active["weights"]
    thresholds = active["thresholds"]
    labels = active["labels"]
    comp = compute_composite(dimensions, weights, missing_companion=missing_companion)
    label_key, label = classify_label(
        comp["composite"], thresholds, labels, missing_companion=missing_companion,
    )
    existing_scoring = extract.get(SCORING_FIELD) if isinstance(extract.get(SCORING_FIELD), dict) else {}
    human = _preserved_human_fields(existing_scoring)
    scoring = {
        "deterministic": {"D1": d1, "D2": d2, "D3": d3},
        "D1": d1["score"],
        "D2": d2["score"],
        "D3": d3["score"],
        "D4": gen["score"],
        "D5": det["score"],
        "companion": companion,
        "missing_companion": missing_companion,
        "missing_dimensions": [key for key in WEIGHT_KEYS if dimensions.get(key) is None],
        "dimensions": dimensions,
        "weights": dict(weights),
        "thresholds": dict(thresholds),
        "composite": comp["composite"],
        "available_dimensions": comp["available_dimensions"],
        "effective_weights": comp["effective_weights"],
        "label": label,
        "label_key": label_key,
        "machine_label": label,
        "machine_label_key": label_key,
        "forced_manual": missing_companion,
        "scored_at": _now(),
        **human,
    }
    return scoring


def _content_for(package_dir: str | Path | None, file_id: str) -> str | None:
    if package_dir is None or not file_id:
        return None
    try:
        from materials import store as materials_store

        return str(materials_store.read_material(package_dir, file_id).get("content") or "")
    except Exception:  # noqa: BLE001
        return None


def score_batch(
    ontology_id: str,
    extracts: list[dict],
    *,
    package_dir: str | Path | None = None,
    spec: dict | None = None,
    engine: Any = None,
    vocabulary: list[str] | None = None,
    config: dict | None = None,
    existing_terms: list[str] | None = None,
    actor_type: str = "agent",
    actor: str = "mcp",
    emit_event: bool = False,
    event_name: str = "scored",
) -> list[dict]:
    """批量评分：确定性层预计算 + 伴生层冻结；返回带 scoring 的副本。"""
    active = config if isinstance(config, dict) else load_config(ontology_id)
    active = validate_config(active)
    vocab = vocabulary if vocabulary is not None else collect_vocabulary(engine, package_dir, spec)
    material_cache = precompute_material_scores(package_dir, active)
    extra_terms = list(existing_terms or [])
    if not extra_terms:
        try:
            from extraction import store as store_mod

            for item in store_mod.read(ontology_id).get("extracts") or []:
                focus = _extract_focus_text(item)
                if focus:
                    extra_terms.append(focus)
        except Exception:  # noqa: BLE001
            extra_terms = []
    # 资料正文缓存（basis_located 与 D3 都可能用到）
    content_cache: dict[str, str | None] = {}
    out: list[dict] = []
    for extract in extracts:
        if not isinstance(extract, dict):
            continue
        item = copy.deepcopy(extract)
        file_id = source_file_id(item.get("source_doc"))
        if file_id not in content_cache:
            content_cache[file_id] = _content_for(package_dir, file_id)
        scoring = score_extract(
            item,
            config=active,
            vocabulary=vocab,
            material_cache=material_cache,
            package_dir=package_dir,
            content=content_cache.get(file_id),
            existing_terms=extra_terms,
        )
        item[SCORING_FIELD] = scoring
        out.append(item)
    if emit_event and ontology_id:
        try:
            from extraction import store as store_mod

            store_mod._record_event(
                ontology_id, event_name, {
                    "count": len(out),
                    "extract_ids": [str(item.get("extract_id") or "") for item in out],
                    "material_ids": sorted({
                        source_file_id(item.get("source_doc")) for item in out
                    } - {""}),
                    "missing_companion": sum(
                        1 for item in out if (item.get(SCORING_FIELD) or {}).get("missing_companion")
                    ),
                },
                actor_type=actor_type, actor=actor,
            )
        except Exception:  # noqa: BLE001
            pass
    return out


def rescore(
    ontology_id: str,
    *,
    package_dir: str | Path | None = None,
    spec: dict | None = None,
    engine: Any = None,
    vocabulary: list[str] | None = None,
    config: dict | None = None,
    reason: str = "manual",
    actor_type: str = "human",
    actor: str = "web",
    extract_ids: list[str] | None = None,
) -> dict:
    """重算确定性维度 / 合成分 / 标签；不覆盖人审状态与伴生分冻结依据。"""
    from extraction import store as store_mod

    reason_text = str(reason or "manual").strip() or "manual"
    active = config if isinstance(config, dict) else load_config(ontology_id)
    active = validate_config(active)
    vocab = vocabulary if vocabulary is not None else collect_vocabulary(engine, package_dir, spec)
    with store_mod._workspace_lock(ontology_id):
        data = store_mod.read(ontology_id)
        selected_ids = {str(eid) for eid in (extract_ids or []) if str(eid).strip()}
        targets = [
            item for item in data["extracts"]
            if not selected_ids or str(item.get("extract_id") or "") in selected_ids
        ]
        if selected_ids:
            found = {str(item.get("extract_id") or "") for item in targets}
            missing = sorted(selected_ids - found)
            if missing:
                raise ExtractionError(
                    "NOT_FOUND", f"原料不存在：{', '.join(missing)}", stage="rescore", missing=missing,
                )
        before_labels = {
            str(item.get("extract_id") or ""): (
                (item.get(SCORING_FIELD) if isinstance(item.get(SCORING_FIELD), dict) else {})
            ).get("label_key") or ((item.get(SCORING_FIELD) if isinstance(item.get(SCORING_FIELD), dict) else {}).get("label"))
            for item in targets
        }
        # 用目标条目当前 scoring.companion（冻结）重新评分，确定性层刷新
        scored_list = score_batch(
            ontology_id, targets,
            package_dir=package_dir, spec=spec, engine=engine,
            vocabulary=vocab, config=active, emit_event=False,
        )
        scored_by_id = {str(item.get("extract_id") or ""): item for item in scored_list}
        label_changes = 0
        for idx, item in enumerate(data["extracts"]):
            eid = str(item.get("extract_id") or "")
            if eid not in scored_by_id:
                continue
            fresh = scored_by_id[eid]
            scoring = fresh.get(SCORING_FIELD) if isinstance(fresh.get(SCORING_FIELD), dict) else {}
            # 人审状态与人工处置字段照旧，只刷派生缓存
            status = str(item.get("status") or "")
            previous_scoring = item.get(SCORING_FIELD) if isinstance(item.get(SCORING_FIELD), dict) else {}
            for key in (
                "human_disposition", "human_reason", "human_updated_at",
                "disposition_changed", "disposition_changed_at", "status_before_superseded",
            ):
                if key in previous_scoring and key not in scoring:
                    scoring[key] = previous_scoring[key]
            scoring["rescore_reason"] = reason_text
            scoring["rescored_at"] = _now()
            new_item = {**fresh, SCORING_FIELD: scoring}
            new_item["status"] = status
            data["extracts"][idx] = new_item
            after_key = scoring.get("label_key") or scoring.get("label")
            if before_labels.get(eid) != after_key:
                label_changes += 1
        saved = store_mod.write(ontology_id, data)
        changed_count = len(targets)
        event = store_mod._record_event(
            ontology_id, "rescored", {
                "reason": reason_text,
                "count": changed_count,
                "extract_ids": [str(item.get("extract_id") or "") for item in targets],
                "label_changes": label_changes,
            },
            actor_type=actor_type, actor=actor,
        )
        rescored_extracts = [
            store_mod._view(item, package_dir)
            for item in saved["extracts"]
            if not selected_ids or str(item.get("extract_id") or "") in selected_ids
        ]
        return {
            "ontology_id": ontology_id,
            "reason": reason_text,
            "count": changed_count,
            "label_changes": label_changes,
            "extracts": rescored_extracts,
            "updated_at": saved["updated_at"],
            "event_id": (event or {}).get("content", {}).get("event_id"),
        }


def preview(
    ontology_id: str,
    config: dict | None = None,
    items: list[dict] | None = None,
    *,
    package_dir: str | Path | None = None,
    spec: dict | None = None,
    engine: Any = None,
    vocabulary: list[str] | None = None,
) -> dict:
    """对样例条目按草稿 / 生效权重重算展示（不落盘）。"""
    active = load_config(ontology_id, config) if isinstance(config, dict) else load_config(ontology_id)
    vocab = vocabulary if vocabulary is not None else collect_vocabulary(engine, package_dir, spec)
    material_cache = precompute_material_scores(package_dir, active)
    samples = [item for item in (items or []) if isinstance(item, dict)]
    from extraction import store as store_mod

    if not samples:
        samples = store_mod.read(ontology_id)["extracts"][:20]
    content_cache: dict[str, str | None] = {}
    scored: list[dict] = []
    for raw in samples:
        item = copy.deepcopy(raw)
        file_id = source_file_id(item.get("source_doc"))
        if file_id not in content_cache:
            content_cache[file_id] = _content_for(package_dir, file_id)
        scoring = score_extract(
            item,
            config=active,
            vocabulary=vocab,
            material_cache=material_cache,
            package_dir=package_dir,
            content=content_cache.get(file_id),
        )
        existing_scoring = item.get(SCORING_FIELD) if isinstance(item.get(SCORING_FIELD), dict) else {}
        for key in (
            "human_disposition", "human_reason", "human_updated_at",
            "disposition_changed", "disposition_changed_at",
        ):
            if key in existing_scoring:
                scoring[key] = existing_scoring[key]
        item[SCORING_FIELD] = scoring
        item["label"] = scoring.get("label")
        item["composite"] = scoring.get("composite")
        scored.append(item)
    scored.sort(key=lambda row: -(
        float((row.get(SCORING_FIELD) or {}).get("composite") or 0)
    ))
    label_counts: dict[str, int] = {}
    for row in scored:
        lab = str((row.get(SCORING_FIELD) or {}).get("label") or "未评")
        label_counts[lab] = label_counts.get(lab, 0) + 1
    return {
        "ontology_id": ontology_id,
        "source": source(ontology_id) if config is None else "draft",
        "config": active,
        "count": len(scored),
        "items": scored,
        "extracts": scored,
        "label_counts": label_counts,
    }


score_preview = preview


__all__ = [
    "DEFAULT_CONFIG",
    "DOMAIN_CANDIDATES",
    "SCORING_FILE",
    "WEIGHT_KEYS",
    "classify_label",
    "collect_vocabulary",
    "compute_composite",
    "default_config",
    "load",
    "load_config",
    "material_reliability",
    "precompute_material_scores",
    "preview",
    "rescore",
    "reset",
    "reset_config",
    "save",
    "save_config",
    "score_batch",
    "score_business_relevance",
    "score_d1",
    "score_d2",
    "score_d3",
    "score_extract",
    "score_incrementality",
    "score_preview",
    "score_source_reliability",
    "source",
    "validate_config",
]
