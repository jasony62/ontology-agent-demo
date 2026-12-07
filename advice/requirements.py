"""改进要求资产（#391 范围 5）：人的评价沉淀成智能体提建议时能读到的约束。

落点：`data/workspaces/<id>/ontology_improvement_requirements.json`，与建议
资产、本体共址。

和提示词的分工（容易混，刻意分开）：
    提示词 = 每次都这么写（领域模板 / 出厂口味）
    改进要求 = 这次别这样（人一次次评价沉淀出来的运营知识）

三类写入方：审核意见（`review`）、处置反馈（`feedback`）、手写（`manual`）。
按 `(source, source_id)` 去重：同一建议只保留最新一条；人改过的条目不
再被自动覆盖；人删掉自动条目时记抑制键，下次不再被收回来。

边界：负责「沉淀 + 注入 + 人可见」，并给每条要求一个**可选**机检描述（#509，
只收确定性形态）；扫描在建议校验时输出「疑似违反（请复核）」，不保证 LLM 遵守、
不拦截入库。归纳候选（#510）只出候选，合并必须由人确认。
"""

from __future__ import annotations

import json
import os
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path

from api import workspaces
from cq import prompts_store
from cq.requirements import (
    COMMON_ID,
    COMMON_SCOPE,
    DOMAIN_SCOPE,
    LOAD_LIMIT,
    SCOPES,
    candidate_groups,
    derive_check,
    normalize_check,
    rule_from_comment,
)

FILE_NAME = "ontology_improvement_requirements.json"
VERSION = 1
MAX_ITEMS = 100
MAX_TEXT = 500
MAX_RULE = 300
SOURCES = ("review", "feedback", "manual")

_SPACES = re.compile(r"\s+")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def path(ontology_id: str) -> Path:
    checked = prompts_store.validate_id(ontology_id)
    root = workspaces.root().resolve()
    target = (workspaces.workspace_dir(checked) / FILE_NAME).resolve()
    try:
        target.relative_to(root)
    except ValueError as exc:
        raise ValueError(f"改进要求路径越界：{target} 不在 {root} 之内") from exc
    return target


def common_path() -> Path:
    """通用改进要求的落点：与出题要求同级，独立于任何领域。"""
    root = workspaces.root().resolve()
    target = (workspaces.workspace_dir(COMMON_ID) / FILE_NAME).resolve()
    try:
        target.relative_to(root)
    except ValueError as exc:
        raise ValueError(f"通用改进要求路径越界：{target} 不在 {root} 之内") from exc
    return target


def _empty() -> dict:
    return {"version": VERSION, "updated_at": None, "items": [], "suppressed": []}


def _read(target: Path) -> dict:
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return _empty()
    if not isinstance(data, dict):
        return _empty()
    return {
        "version": VERSION,
        "updated_at": data.get("updated_at"),
        "items": [item for item in data.get("items", []) if isinstance(item, dict)],
        "suppressed": [str(key) for key in data.get("suppressed", []) if key],
    }


def _write(ontology_id: str, data: dict) -> None:
    _write_path(path(ontology_id), data)


def _write_path(target: Path, data: dict) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    data = {**data, "version": VERSION, "updated_at": _now()}
    tmp = target.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, target)


def _key(source: str, source_id: str | None) -> str:
    return f"{source}:{source_id or ''}"


def _effective_check(item: dict) -> dict | None:
    raw = item.get("check")
    if raw is not None:
        try:
            return normalize_check(raw)
        except ValueError:
            return None
    return derive_check(str(item.get("text") or ""), str(item.get("rule") or ""))


def _decorate(item: dict) -> dict:
    scope = str(item.get("scope") or DOMAIN_SCOPE)
    if scope not in SCOPES:
        scope = DOMAIN_SCOPE
    check = _effective_check(item)
    return {**item, "scope": scope, "check": check, "machine_checkable": check is not None}


def _clean_text(value) -> str:
    return _SPACES.sub(" ", str(value or "")).strip()[:MAX_TEXT]


def _clean_rule(value, text: str) -> str:
    rule = _SPACES.sub(" ", str(value or "")).strip()[:MAX_RULE]
    return rule or rule_from_comment(text)


def load(ontology_id: str) -> dict:
    return _read(path(ontology_id))


def items(ontology_id: str) -> list[dict]:
    return load(ontology_id)["items"]


def count(ontology_id: str) -> int:
    return len(items(ontology_id))


def rules(ontology_id: str) -> list[str]:
    return [str(item.get("rule") or item.get("text") or "") for item in items(ontology_id)]


def load_common() -> dict:
    try:
        return _read(common_path())
    except ValueError:
        return _empty()


def merged_items(ontology_id: str) -> list[dict]:
    """两级合并：领域级在前，通用级补足；同 id 时领域级覆盖通用级。"""
    domain = [
        _decorate({**item, "scope": DOMAIN_SCOPE})
        for item in load(ontology_id)["items"]
    ]
    domain_ids = {str(item.get("id") or "") for item in domain}
    common = [
        _decorate({**item, "scope": COMMON_SCOPE})
        for item in load_common()["items"]
        if str(item.get("id") or "") not in domain_ids
    ]
    return domain + common


def view(ontology_id: str) -> dict:
    data = load(ontology_id)
    values = merged_items(ontology_id)
    common_count = sum(1 for item in values if item.get("scope") == COMMON_SCOPE)
    return {
        "ontology_id": ontology_id,
        "source": "workspace" if path(ontology_id).is_file() else "empty",
        "updated_at": data["updated_at"],
        "count": len(values),
        "common_count": common_count,
        "domain_count": len(values) - common_count,
        "items": values,
    }


def guidance(ontology_id: str, *, limit: int = LOAD_LIMIT) -> dict:
    values = merged_items(ontology_id)
    try:
        limit = max(0, int(limit))
    except (TypeError, ValueError):
        limit = LOAD_LIMIT
    loaded = values[:limit] if limit else []
    return {
        "items": loaded,
        "total": len(values),
        "loaded": len(loaded),
        "limit": limit,
        "truncated": len(values) > len(loaded),
        "notice": (
            f"本次只加载前 {len(loaded)} 条要求，其余 {len(values) - len(loaded)} 条未加载"
            f"（上限 {limit} 条）；请先归纳合并。"
            if len(values) > len(loaded) else ""
        ),
    }


def induction_candidates(ontology_id: str, *, threshold: float = 0.45) -> dict:
    values = merged_items(ontology_id)
    groups = candidate_groups(values, threshold=threshold)
    return {
        "ontology_id": ontology_id,
        "threshold": threshold,
        "groups": groups,
        "total_candidates": sum(group["count"] for group in groups),
    }


def upsert(
    ontology_id: str,
    raw: dict,
    *,
    by: str = "agent/mcp",
) -> dict:
    """按 (source, source_id) 去重写入一条要求；返回落盘后的条目。"""
    text = _clean_text(raw.get("text"))
    if not text:
        raise ValueError("改进要求正文不能为空")
    source = str(raw.get("source") or "manual")
    if source not in SOURCES:
        raise ValueError(f"来源只接受 {' / '.join(SOURCES)}")
    source_id = str(raw.get("source_id") or "").strip() or None
    key = _key(source, source_id)
    data = load(ontology_id)
    if key in data["suppressed"]:
        return {"key": key, "suppressed": True, "items": data["items"]}
    for item in data["items"]:
        if _key(str(item.get("source")), item.get("source_id")) != key:
            continue
        if item.get("edited"):
            # 人改过的条目不被自动覆盖；原文不同则并列保留为手写补充
            if _clean_text(item.get("text")) == text:
                return item
            break
        item["text"] = text
        item["rule"] = _clean_rule(raw.get("rule"), text)
        item["updated_at"] = _now()
        item["updated_by"] = by
        _write(ontology_id, data)
        return item

    if len(data["items"]) >= MAX_ITEMS:
        raise ValueError(f"改进要求最多 {MAX_ITEMS} 条，请先归纳合并")
    item = {
        "id": uuid.uuid4().hex[:12],
        "text": text,
        "rule": _clean_rule(raw.get("rule"), text),
        "source": source,
        "source_id": source_id,
        "scope": DOMAIN_SCOPE,
        "check": normalize_check(raw.get("check")),
        "merged_from": [],
        "created_at": _now(),
        "updated_at": _now(),
        "created_by": by,
        "edited": False,
    }
    data["items"].append(item)
    _write(ontology_id, data)
    return item


def update(ontology_id: str, item_id: str, patch: dict, *, by: str = "human/web") -> dict:
    data = load(ontology_id)
    for item in data["items"]:
        if str(item.get("id")) != str(item_id):
            continue
        if "text" in patch:
            text = _clean_text(patch.get("text"))
            if not text:
                raise ValueError("改进要求正文不能为空")
            item["text"] = text
            if "rule" not in patch:
                item["rule"] = rule_from_comment(text)
        if "rule" in patch:
            item["rule"] = _clean_rule(patch.get("rule"), item.get("text") or "")
        item["edited"] = True
        item["updated_at"] = _now()
        item["updated_by"] = by
        _write(ontology_id, data)
        return item
    raise ValueError(f"改进要求不存在：{item_id}")


def remove(ontology_id: str, item_id: str) -> dict:
    """删除条目并记抑制键：自动收集下次不会把它收回来。"""
    data = load(ontology_id)
    kept, removed = [], None
    for item in data["items"]:
        if str(item.get("id")) == str(item_id):
            removed = item
            continue
        kept.append(item)
    if removed is None:
        raise ValueError(f"改进要求不存在：{item_id}")
    key = _key(str(removed.get("source")), removed.get("source_id"))
    if key not in data["suppressed"]:
        data["suppressed"].append(key)
    data["items"] = kept
    _write(ontology_id, data)
    return removed


def replace(ontology_id: str, raw_items: list, *, by: str = "human/web") -> list[dict]:
    """整份保存（前端配置面板）；按 scope 拆分写入通用 / 领域两份资产。"""
    if not isinstance(raw_items, list):
        raise ValueError("要求条目必须是数组")
    existing = {str(item.get("id")): item for item in merged_items(ontology_id)}
    buckets: dict[str, list[dict]] = {DOMAIN_SCOPE: [], COMMON_SCOPE: []}
    seen: set[str] = set()
    for raw in raw_items:
        if not isinstance(raw, dict):
            raise ValueError("要求条目必须是对象")
        text = _clean_text(raw.get("text"))
        if not text:
            continue
        source = str(raw.get("source") or "manual")
        if source not in SOURCES:
            raise ValueError(f"来源只接受 {' / '.join(SOURCES)}")
        source_id = str(raw.get("source_id") or "").strip() or None
        key = _key(source, source_id)
        if key in seen:
            continue
        seen.add(key)
        previous = existing.get(str(raw.get("id") or ""))
        scope = str(raw.get("scope") or (previous or {}).get("scope") or DOMAIN_SCOPE)
        if scope not in SCOPES:
            raise ValueError(f"未知适用范围：{scope!r}；允许：{' / '.join(SCOPES)}")
        base = previous or {
            "id": uuid.uuid4().hex[:12],
            "created_at": _now(),
            "created_by": by,
        }
        buckets[scope].append({
            **base,
            "text": text,
            "rule": _clean_rule(raw.get("rule"), text),
            "source": source,
            "source_id": source_id,
            "scope": scope,
            "check": normalize_check(raw.get("check", (previous or {}).get("check"))),
            "merged_from": raw.get("merged_from", (previous or {}).get("merged_from")) or [],
            "edited": True if previous is None else bool(previous.get("edited")) or True,
            "updated_at": _now(),
            "updated_by": by,
        })
    for scope, values in buckets.items():
        if len(values) > MAX_ITEMS:
            raise ValueError(f"改进要求最多 {MAX_ITEMS} 条，请先归纳合并")
        data = load_common() if scope == COMMON_SCOPE else load(ontology_id)
        data["items"] = values
        target = common_path() if scope == COMMON_SCOPE else path(ontology_id)
        _write_path(target, data)
    return merged_items(ontology_id)


def merge(
    ontology_id: str,
    item_ids: list[str],
    *,
    text: str,
    rule: str | None = None,
    by: str = "human/web",
) -> dict:
    """人确认后把多条改进要求合并成一条，并保留 `merged_from` 溯源。"""
    ids = [str(value) for value in item_ids or [] if str(value)]
    if len(ids) < 2:
        raise ValueError("合并至少需要两条要求")
    domain = load(ontology_id)
    common = load_common()
    hits = [
        item for item in domain["items"] + common["items"]
        if str(item.get("id")) in ids
    ]
    if len(hits) != len(ids):
        raise ValueError("有要求不存在或已删除，请刷新后重试")
    scopes = {str(item.get("scope") or DOMAIN_SCOPE) for item in hits}
    if len(scopes) != 1:
        raise ValueError("只能合并同一适用范围的要求")
    scope = next(iter(scopes))
    merged_text = _clean_text(text)
    merged = {
        "id": uuid.uuid4().hex[:12],
        "text": merged_text,
        "rule": _clean_rule(rule, merged_text),
        "source": "manual",
        "source_id": None,
        "scope": scope,
        "check": normalize_check(_merge_check(hits)),
        "merged_from": [
            {
                "id": item.get("id"),
                "text": item.get("text"),
                "rule": item.get("rule"),
                "source": item.get("source"),
                "source_id": item.get("source_id"),
            }
            for item in hits
        ],
        "created_at": _now(),
        "updated_at": _now(),
        "created_by": by,
        "edited": True,
    }
    target = common if scope == COMMON_SCOPE else domain
    target["items"] = [item for item in target["items"] if str(item.get("id")) not in ids]
    for item in hits:
        key = _key(str(item.get("source")), item.get("source_id"))
        if key not in target["suppressed"]:
            target["suppressed"].append(key)
    target["items"].append(merged)
    _write_path(common_path() if scope == COMMON_SCOPE else path(ontology_id), target)
    return _decorate(merged)


def _merge_check(hits: list[dict]) -> dict | None:
    checks = [_effective_check(item) for item in hits]
    if not checks or any(check is None for check in checks):
        return None
    if {check["kind"] for check in checks} == {"forbid_terms"}:
        terms: list[str] = []
        for check in checks:
            terms.extend(check.get("terms") or [])
        return {"kind": "forbid_terms", "terms": list(dict.fromkeys(terms))}
    return None


def collect_review(
    ontology_id: str,
    proposal_id: str,
    text: str,
    *,
    by: str = "human/web",
) -> dict | None:
    """审核意见 → 要求（source=review，按建议编号去重）。"""
    if not _clean_text(text):
        return None
    return upsert(
        ontology_id,
        {"text": text, "source": "review", "source_id": proposal_id},
        by=by,
    )


__all__ = [
    "COMMON_SCOPE",
    "DOMAIN_SCOPE",
    "LOAD_LIMIT",
    "SOURCES",
    "collect_review",
    "common_path",
    "count",
    "guidance",
    "induction_candidates",
    "items",
    "load",
    "load_common",
    "merge",
    "merged_items",
    "path",
    "remove",
    "replace",
    "rules",
    "update",
    "upsert",
    "view",
]
