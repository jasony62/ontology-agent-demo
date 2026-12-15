"""领域资料只读 MCP 工具面（#622）：list / read / search。

与 advice_tools 同层：框架级、不依赖领域包，但资料资产落在当前安装领域的
`domains/<name>/materials/`。三个工具一律只读；上传 / 删除 / 转换 / 改标签
仅允许人经 Web / CLI / REST 操作。

所有响应（包括错误）都带 `domain` 与 `epoch`：智能体可据此判断自己缓存的
资料是否属于切换前的领域，避免把旧领域的素材当成本轮建模依据。
"""

from __future__ import annotations

from pathlib import Path

from materials import store as materials_store


def _error(code: str, message: str, *, ctx: dict, **extra) -> dict:
    detail: dict = {"code": code, "message": message}
    return {
        "ok": False,
        "error": detail,
        "domain": ctx.get("domain") or "",
        "epoch": ctx.get("epoch") or "",
        **extra,
    }


def _package_dir(ctx: dict) -> Path | None:
    raw = str(ctx.get("package_dir") or "").strip()
    if not raw:
        return None
    return Path(raw)


def register_tools(server, get_materials_context) -> None:
    """注册三个只读资料工具；`get_materials_context()` → {domain, epoch, package_dir}。"""

    def ctx() -> dict:
        data = get_materials_context() or {}
        return {
            "domain": str(data.get("domain") or ""),
            "epoch": str(data.get("epoch") or ""),
            "package_dir": data.get("package_dir"),
        }

    @server.tool(description=(
        "资料清单（只读）：列出当前领域的资料台账（file_id / format / track / "
        "convert_status / chars / tags / referenced_by），可按 format / track / tag / status 过滤；"
        "响应带 domain 与 epoch，领域切换后旧 epoch 的资料不可直接引用。"))
    def materials_list(
        format: str = "",
        track: str = "",
        tag: str = "",
        status: str = "",
    ) -> dict:
        c = ctx()
        package = _package_dir(c)
        if package is None:
            return {
                "ok": True,
                "domain": c["domain"],
                "epoch": c["epoch"],
                "available": False,
                "count": 0,
                "total": 0,
                "materials": [],
                "note": "当前是导入的本体，没有领域资料区。",
            }
        try:
            data = materials_store.list_materials(
                package, format=format, track=track, tag=tag, status=status,
            )
        except materials_store.MaterialError as exc:
            return _error(exc.code, str(exc), ctx=c, **exc.extra)
        except Exception as exc:  # noqa: BLE001
            return _error("materials_list_failed", str(exc), ctx=c)
        return {"ok": True, "domain": c["domain"], "epoch": c["epoch"], **data}

    @server.tool(description=(
        "读资料正文（只读）：convert 轨默认返回 Markdown 产物，format=raw 读原始件；"
        "inline 轨返回与原件逐字一致的文本。响应含 chars / source / content 以及 "
        "domain 与 epoch（与调用时领域不符则不要引用）。"))
    def materials_read(file_id: str, format: str = "") -> dict:
        c = ctx()
        package = _package_dir(c)
        if package is None:
            return _error("materials_unavailable", "当前是导入的本体，没有领域资料区。", ctx=c)
        try:
            data = materials_store.read_material(package, file_id, format=format)
        except materials_store.MaterialError as exc:
            return _error(exc.code, str(exc), ctx=c, **exc.extra)
        except Exception as exc:  # noqa: BLE001
            return _error("materials_read_failed", str(exc), ctx=c)
        return {"ok": True, "domain": c["domain"], "epoch": c["epoch"], **data}

    @server.tool(description=(
        "检索资料（只读）：关键词级匹配编号 / 文件名 / 标签 / 正文，返回命中片段与位置；"
        "响应带 domain 与 epoch。建议先 search 收敛，再用 materials_read 读全文。"))
    def materials_search(
        q: str = "",
        limit: int = 20,
        format: str = "",
        track: str = "",
    ) -> dict:
        c = ctx()
        package = _package_dir(c)
        if package is None:
            return _error("materials_unavailable", "当前是导入的本体，没有领域资料区。", ctx=c)
        try:
            data = materials_store.search_materials(
                package, q, limit=limit, format=format, track=track,
            )
        except materials_store.MaterialError as exc:
            return _error(exc.code, str(exc), ctx=c, **exc.extra)
        except Exception as exc:  # noqa: BLE001
            return _error("materials_search_failed", str(exc), ctx=c)
        return {"ok": True, "domain": c["domain"], "epoch": c["epoch"], **data}


__all__ = ["register_tools"]
