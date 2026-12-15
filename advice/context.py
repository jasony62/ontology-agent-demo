"""建议上下文与回执（#391 / #392）：REST 与 MCP 共用的一份只读视图。

`context()` 是智能体「提建议前该看到什么」的唯一装配点：体检三数（与领域页
同一函数 `reasoner.health.ontology_health`）、改进要求、提示词、可引用 IRI
摘要、待审编号。它**只读**：不调用 `infer()`（会 `expand(self.g)`），不写任何
资产，也不碰活图。

`resume()` 是「提完之后人怎么处置的」回执：按 `since` 拉增量事件与新增要求，
供下一轮提议对齐，而不是让智能体重新猜一遍。
"""

from __future__ import annotations

from pathlib import Path

from cq import cq_store

from advice import diff as diff_mod
from advice import prompts_store, requirements, store
from reasoner.health import ontology_health


def identity(domain_name: str) -> str:
    """建议资产的本体标识：导入态用当前工作区 id，安装领域用领域名（同 CQ）。"""
    ontology_id, _seed = cq_store.identity_for(domain_name, None)
    return ontology_id


def _referenceables(engine, limit: int = 20) -> dict:
    """可引用 IRI 摘要：只给短名与数量，不塞整份编辑模型。"""
    model = engine.edit_model()
    classes = [str(item.get("id")) for item in model.get("classes", []) if item.get("id")]
    object_props = [str(item.get("id")) for item in model.get("objectProps", []) if item.get("id")]
    data_props = [str(item.get("id")) for item in model.get("dataProps", []) if item.get("id")]
    individuals = [str(item.get("id")) for item in model.get("individuals", []) if item.get("id")]
    return {
        "counts": {
            "classes": len(classes),
            "object_props": len(object_props),
            "data_props": len(data_props),
            "individuals": len(individuals),
        },
        "classes": sorted(classes)[:limit],
        "properties": sorted(object_props + data_props)[:limit],
        "individuals": sorted(individuals)[:limit],
        "truncated": any(
            len(items) > limit
            for items in (classes, object_props, data_props, individuals)
        ),
    }


def _current_round(ontology_id: str) -> str:
    """当前打开的图谱改进轮（#544）；延迟 import 避免与时间线互相 import。"""
    try:
        from cq import training_service

        return training_service.current_advice_round(ontology_id)
    except Exception:  # noqa: BLE001 —— 轮次是增强信息，读不到就留空
        return ""


def _materials_context(engine, limit: int = 20) -> dict:
    """资料概况 + 清单摘要（#622）：空资料区如实返回「暂无素材」。只读。"""
    onto = str(getattr(engine, "onto_path", "") or "")
    package_dir = Path(onto).resolve().parent if onto else None
    items: list[dict] = []
    count = 0
    error = ""
    if package_dir is not None:
        try:
            from materials import store as materials_store

            data = materials_store.list_materials(package_dir)
            count = int(data.get("count") or 0)
            items = [
                {
                    "file_id": item.get("file_id"),
                    "filename": item.get("filename"),
                    "format": item.get("format"),
                    "track": item.get("track"),
                    "convert_status": item.get("convert_status"),
                    "chars": item.get("chars"),
                    "tags": item.get("tags") or [],
                    "referenced_by": item.get("referenced_by") or [],
                }
                for item in (data.get("materials") or [])[:limit]
            ]
        except Exception as exc:  # noqa: BLE001 —— 资料区块是增强信息，读不到不拖垮上下文
            error = str(exc)
    summary = "暂无素材" if count == 0 else f"共 {count} 份素材"
    block = {
        "count": count,
        "summary": summary,
        "items": items,
        "truncated": count > len(items),
        "hint": (
            "用 materials_list / materials_search / materials_read 查看资料；"
            "提交建议时在 source 中用 {kind:'material', ref:'mat_0001'} 引用素材，"
            "审核人可在建议详情一键打开资料。"
        ),
    }
    if error:
        block["error"] = error
    return block


def _reviewed_extracts(engine, ontology_id: str, limit: int = 50) -> dict:
    """人审通过的原料清单（#623 E6）：只在存在 reviewed 原料时注入，只读不刷新状态。"""
    onto = str(getattr(engine, "onto_path", "") or "")
    package_dir = Path(onto).resolve().parent if onto else None
    items: list[dict] = []
    total = 0
    error = ""
    try:
        from extraction import store as extraction_store
        from extraction.schema import source_file_id

        data = extraction_store.list_extracts(
            ontology_id, package_dir=package_dir, status="reviewed", refresh=False,
        )
        total = int(data.get("count") or 0)
        for row in (data.get("extracts") or [])[:limit]:
            payload = row.get("payload") if isinstance(row.get("payload"), dict) else {}
            items.append({
                "extract_id": row.get("extract_id"),
                "category": row.get("category"),
                "source_doc": row.get("source_doc"),
                "material_id": source_file_id(row.get("source_doc")),
                "evidence": row.get("evidence"),
                "payload": payload,
            })
    except Exception as exc:  # noqa: BLE001 —— 原料清单是增强信息，读不到不拖垮上下文
        error = str(exc)
    if total == 0:
        block = {
            "count": 0,
            "summary": "暂无已审核原料",
            "items": [],
            "truncated": False,
            "usable": False,
            "hint": (
                "人审通过（reviewed）的原料会出现在这里；建议从原料构造而非凭空推断，"
                "并在 source 中引用对应资料（mat_xxxx）。"
            ),
        }
    else:
        block = {
            "count": total,
            "summary": f"共 {total} 条已审核原料可用",
            "items": items,
            "truncated": total > len(items),
            "usable": True,
            "hint": (
                "从下列已审核原料构造改进建议（不要自动跳过人审环节）；"
                "提交建议时在 source 中引用原料来源资料 {kind:'material', ref:'mat_xxxx'}，"
                "让建议可追溯到原文。"
            ),
        }
    if error:
        block["error"] = error
    return block


def _extracts_prompt_section(block: dict) -> str:
    """把可用原料清单拼成提示词段（带 mat 引用指引）。"""
    if not block.get("usable"):
        return ""
    import json as _json

    lines = [
        "## 九、可用原料清单（已审核 reviewed，从原料构造建议）",
        "以下原料已通过人工审核，请据此构造建议，并在 source 中引用其来源资料"
        "（kind:'material', ref:'mat_xxxx'）；不要脱离原料与原文编造依据。",
    ]
    for item in block.get("items") or []:
        lines.append(
            f"- {item.get('extract_id')} [{item.get('category')}] "
            f"来源 {item.get('material_id') or item.get('source_doc')}："
            f"{item.get('evidence')}；payload={_json.dumps(item.get('payload') or {}, ensure_ascii=False)}"
        )
    return "\n".join(lines)


def context(engine, examples: list[dict], domain_name: str) -> dict:
    """组装智能体提建议前的只读上下文。"""
    ontology_id = identity(domain_name)
    health = ontology_health(engine, examples)
    guidance = requirements.guidance(ontology_id)
    rules = [
        str(item.get("rule") or item.get("text") or "")
        for item in guidance["items"]
    ]
    config = prompts_store.load(ontology_id)
    prompt = prompts_store.build_prompt(
        config, rules, shape_note="字段清单以 ontology_advice_shape 的返回为准，不要凭记忆写字段名。"
    )
    extracts_block = _reviewed_extracts(engine, ontology_id)
    extracts_section = _extracts_prompt_section(extracts_block)
    if extracts_section:
        prompt = prompt + "\n\n" + extracts_section
    data = store.read(ontology_id)
    pending = [
        str(item.get("id")) for item in data.get("proposals", [])
        if str(item.get("review")) == "pending"
    ]
    return {
        "ontology_id": ontology_id,
        "domain": domain_name,
        "health": health,
        "requirements": {
            "count": len(rules),
            "total": guidance["total"],
            "items": guidance["items"],
            "rules": rules,
            "truncated": guidance["truncated"],
            "notice": guidance["notice"],
            "source": "workspace" if requirements.path(ontology_id).is_file() else "empty",
        },
        "prompts_loaded": {
            "source": prompts_store.source(ontology_id),
            "keys": sorted((config.get("advice_generation") or {}).keys()),
            "requirement_count": len(rules),
            "prompt_chars": len(prompt),
        },
        "prompt": prompt,
        "shape": diff_mod.shape_payload(engine),
        "referenceable": _referenceables(engine),
        "materials": _materials_context(engine),
        "extracts": extracts_block,
        "pending": {"count": len(pending), "ids": pending},
        # #544：智能体上下文仍只看待响应请求；但输出统一为任务单结构。
        "requests": [
            store.request_view(item) for item in data.get("requests", [])
            if str(item.get("status")) == "pending"
        ],
        "current_round": _current_round(ontology_id),
        "round_policy": (
            "建议自动挂到当前打开的改进轮；无开轮时轮号为空串，不影响提交；"
            "开轮与收轮由人决定。"
        ),
        "counts": store.view(ontology_id)["counts"],
        "updated_at": data.get("updated_at"),
    }


def resume(ontology_id: str, since: str = "") -> dict:
    """处置回执：事件与要求增量；`since` 是上一次拿到的 `updated_at`。"""
    since = str(since or "").strip()
    data = store.read(ontology_id)
    events: list[dict] = []
    for item in data.get("proposals", []):
        for event in item.get("events", []) or []:
            at = str(event.get("at") or "")
            if since and at <= since:
                continue
            events.append({
                "proposal_id": item.get("id"),
                "title": item.get("title"),
                "review": item.get("review"),
                "status": item.get("status"),
                **event,
            })
    events.sort(key=lambda item: str(item.get("at") or ""))
    items = requirements.items(ontology_id)
    if since:
        items = [item for item in items if str(item.get("updated_at") or "") > since]
    return {
        "ontology_id": ontology_id,
        "since": since or None,
        "events": events,
        "requirements": items,
        "counts": store.view(ontology_id)["counts"],
        "updated_at": data.get("updated_at"),
    }


__all__ = ["context", "identity", "resume"]
