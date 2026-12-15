"""语义抽取 MCP 工具面（#623 E4/E5 + #624）：`ontology_extract` / `extraction_save`。

挂 `/mcp/ontology`，工具名以 `extraction_` / `ontology_extract` 对齐
`cq_` / `ontology_advice_` 先例，共 2 个工具：

- `ontology_extract`（只读）：组装「提示词 + 资料正文 + schema + 只读评分配置」
  输入包，**送弹药不跑模型**；响应带 domain / epoch（对齐 #622 材料工具纪律）；
- `extraction_save`（写草稿）：校验七字段骨架、evidence 原文定位、payload 子
  schema 后写入 `extraction_drafts.json`；重抽同源旧 raw/stale 标 superseded，
  尾部调用 `score_batch` 冻结伴生分并生成标签；写 `extraction_saved` / `scored`
  事件并透传 actor。

提示词与评分权重的写操作（PUT / DELETE）只允许人经 REST / CLI 操作，MCP
只读组装。
"""

from __future__ import annotations

import re
from pathlib import Path

from extraction import prompts_store, schema as extraction_schema, scoring as scoring_mod, store as extraction_store
from extraction.schema import ExtractionError

_ACTOR = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
_ACTOR_HINT = "actor 只接受小写字母开头、最长 32 位的 [a-z0-9_-]（如 guanjia / chutiguan）"


def _error(code: str, message: str, *, ctx: dict, **extra) -> dict:
    return {
        "ok": False,
        "error": {"code": code, "message": message},
        "domain": ctx.get("domain") or "",
        "epoch": ctx.get("epoch") or "",
        **extra,
    }


def _actor_name(actor: str) -> tuple[str, dict | None]:
    value = str(actor or "").strip()
    if not value:
        return "mcp", None
    if not _ACTOR.match(value):
        return "", _error("invalid_actor", _ACTOR_HINT, ctx={})
    return value, None


def _package_dir(ctx: dict) -> Path | None:
    raw = str(ctx.get("package_dir") or "").strip()
    if not raw:
        return None
    return Path(raw)


def register_tools(server, get_extraction_context) -> None:
    """注册两个抽取工具；`get_extraction_context()` → {domain, epoch, package_dir, ontology_id, engine}。"""

    def ctx() -> dict:
        data = get_extraction_context() or {}
        return {
            "domain": str(data.get("domain") or ""),
            "epoch": str(data.get("epoch") or ""),
            "package_dir": data.get("package_dir"),
            "ontology_id": str(data.get("ontology_id") or data.get("domain") or ""),
            "engine": data.get("engine"),
        }

    @server.tool(description=(
        "抽取输入包（只读）：返回组装好的 {prompt, materials, schema} 与只读 scoring 配置，"
        "响应带 domain 与 epoch；可指定 material_ids / categories 收窄范围。"
        "本工具只送弹药不跑模型——抽取在你这一侧完成，结果交给 extraction_save 保存。"))
    def ontology_extract(
        material_ids: list | None = None,
        categories: list | None = None,
    ) -> dict:
        c = ctx()
        package = _package_dir(c)
        ontology_id = c["ontology_id"]
        if not ontology_id:
            return _error("extraction_unavailable", "缺少当前本体标识，无法组装抽取输入包。", ctx=c)
        try:
            spec = extraction_schema.load_spec(package)
            ids = [str(item).strip() for item in (material_ids or []) if str(item).strip()]
            if not ids and package is not None:
                try:
                    from materials import store as materials_store

                    listed = materials_store.list_materials(package)
                    ids = [
                        str(item.get("file_id") or "")
                        for item in (listed.get("materials") or [])
                        if item.get("file_id")
                    ]
                except Exception:  # noqa: BLE001 —— 资料清单读不到时按空资料返回
                    ids = []
            cats = [str(item).strip() for item in (categories or []) if str(item).strip()]
            bundle = prompts_store.assemble(
                ontology_id,
                package_dir=package,
                spec=spec,
                material_ids=ids,
                categories=cats,
            )
            try:
                scoring_config = scoring_mod.load_config(ontology_id)
                scoring_source = scoring_mod.source(ontology_id)
            except Exception:  # noqa: BLE001 —— 评分配置只读展示，坏了不影响抽取包
                scoring_config = scoring_mod.default_config()
                scoring_source = "default"
            return {
                "ok": True,
                "domain": c["domain"],
                "epoch": c["epoch"],
                "prompt": bundle["prompt"],
                "materials": bundle["materials"],
                "schema": bundle["schema"],
                "categories": bundle["categories"],
                "material_count": bundle["material_count"],
                "prompt_source": bundle["source"],
                "scoring": {"config": scoring_config, "source": scoring_source},
                "scoring_config": scoring_config,
                "scoring_readonly": True,
            }
        except ExtractionError as exc:
            return _error(exc.code, str(exc), ctx=c, **exc.extra)
        except Exception as exc:  # noqa: BLE001
            return _error("ontology_extract_failed", str(exc), ctx=c)

    @server.tool(description=(
        "保存抽取原料（写草稿）：每条原料走七字段骨架（extract_id / category / "
        "source_doc / evidence / payload / provenance / status），evidence 必须是资料原文摘录"
        "（不可定位直接拒收）；同资料重抽时旧 raw/stale 标 superseded、reviewed 保留。"
        "尾部自动评分并生成三级预填标签；写 extraction_saved / scored 事件并透传 actor。"))
    def extraction_save(
        extracts: list | dict,
        actor: str = "",
    ) -> dict:
        c = ctx()
        actor_name, actor_error = _actor_name(actor)
        if actor_error:
            actor_error["domain"] = c["domain"]
            actor_error["epoch"] = c["epoch"]
            return actor_error
        package = _package_dir(c)
        ontology_id = c["ontology_id"]
        if not ontology_id:
            return _error("extraction_unavailable", "缺少当前本体标识，无法保存原料。", ctx=c)
        if package is None:
            return _error("extraction_unavailable", "当前是导入的本体，没有领域资料区，无法保存原料。", ctx=c)
        try:
            spec = extraction_schema.load_spec(package)
            result = extraction_store.save_batch(
                ontology_id,
                extracts,
                package_dir=package,
                spec=spec,
                engine=c.get("engine"),
                actor_type="agent",
                actor=actor_name,
            )
        except ExtractionError as exc:
            return _error(exc.code, str(exc), ctx=c, **exc.extra)
        except Exception as exc:  # noqa: BLE001
            return _error("extraction_save_failed", str(exc), ctx=c)
        return {
            "ok": True,
            "domain": c["domain"],
            "epoch": c["epoch"],
            "actor": actor_name,
            **result,
        }


__all__ = ["register_tools"]
