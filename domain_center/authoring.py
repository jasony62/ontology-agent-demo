"""Authoring 读面：契约 / 最小模板 / 兼容矩阵（#679 / #682 / #684 复用）。

P0 只做契约校验；这里不输出 T1–T6 gate 命令，也不冒充 `ready` 结论。
"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

CONTRACT = {
    "contract_version": "1",
    "plugin_api": "2",
    "sdk_package": "ontology-plugin-sdk",
    "allowed_imports": ["ontology_plugin_sdk", "rdflib", "Python 标准库"],
    "required_exports": [
        {"name": "NAME", "kind": "str", "description": "领域唯一标识（合法 Python 标识符）"},
        {"name": "DESCRIPTION", "kind": "str", "description": "一句话说明领域回答什么问题"},
        {"name": "create_adapter_ctx", "kind": "callable(ctx) -> adapter", "description": "唯一工厂；配置从 ctx.path 读取"},
        {"name": "ONTO_FILE", "kind": "str", "description": "包内本体文件相对路径（不允许越出包根）"},
        {"name": "GUIDE_FILE", "kind": "str", "description": "说明文件路径，默认 guide.json；加载 / 安装期校验"},
    ],
    "optional_exports": [
        "VERSION", "PLUGIN_API", "DISPLAY_NAME", "CAPABILITIES", "QUERY_HANDLERS",
        "APPLY_HANDLERS", "ENTITY_SCHEMA", "SHAPES_FILE", "GRAPH_LAYOUT",
    ],
    "guide_required_slots": [
        "guide_version", "display_name", "summary", "scenarios", "covers",
        "not_covers", "capability_notes", "constraints", "examples", "integrations",
    ],
    "forbidden": [
        "import api / reasoner / domains / cq / materials / extraction 等宿主模块",
        "ONTO_FILE / GUIDE_FILE 越出包根或指向符号链接",
        "同一能力同时注册进 QUERY_HANDLERS 与 APPLY_HANDLERS",
        "CAPABILITIES 声明但无落点（契约方法 / 处理器 / 同名可调用属性）",
        "zip 含绝对路径 / .. / 符号链接",
    ],
    "validation_scope": "P0 只做契约校验（installable / fix）；T1–T6 六任务 gate 与 ready 判定属 P1。",
    "dev_prompt": (
        "你正在开发一个外部领域包。若已收到某个项目的任务包，以任务包中的目标、资料与锁定项为准；"
        "系统 Web 端不提供在线 IDE，只修改任务包给出的文件。\n"
        "契约：__init__.py 导出 NAME / DESCRIPTION / ONTO_FILE / GUIDE_FILE / create_adapter_ctx(ctx)，"
        "PLUGIN_API=\"2\"；只能 import ontology_plugin_sdk、标准库与 rdflib；guide.json 必填槽位齐全。\n"
        "交付：把包根目录打成 zip（顶层不要多余嵌套，不含 __pycache__/、.git/、符号链接），"
        "用 MCP 工具 domain_project_artifact_submit 提交（必须带 idempotency_key），"
        "调用 domain_project_validate 查看契约校验结果并按 fixes 修改；"
        "不要尝试安装 / 发布 / 审核——这些只能由人在系统中批准。\n"
        "P0 只做契约校验，不提供 T1–T6 gate。"
    ),
}

COMPAT = {
    "p0_scope": "P0 只做契约校验",
    "plugin_api": "2",
    "guide_versions": ["1"],
    "sdk_package": "ontology-plugin-sdk",
    "python": ">=3.10",
    "matrix": [
        {
            "component": "领域包契约",
            "supported": "PLUGIN_API = 2（主版本匹配）",
            "required": "NAME / DESCRIPTION / create_adapter_ctx / ONTO_FILE / GUIDE_FILE",
            "notes": "缺失或主版本不匹配在安装前拒绝",
        },
        {
            "component": "guide.json",
            "supported": "guide_version = 1",
            "required": "10 个必填槽位；空槽位写 [] / {}",
            "notes": "可选槽位 paradigm_map / predict / group / simulate 出现时必须合法",
        },
        {
            "component": "导入边界",
            "supported": "仅 ontology_plugin_sdk / 标准库 / rdflib",
            "required": "静态扫描禁止宿主模块 import",
            "notes": "forbidden_host_imports 在 validate / install 同源拦截",
        },
        {
            "component": "本体与形状",
            "supported": "ONTO_FILE（必需）/ SHAPES_FILE（可选）",
            "required": "解析路径落在包内",
            "notes": "路径穿越与符号链接在解压和安装期拒绝",
        },
        {
            "component": "校验范围",
            "supported": "契约校验 installable / fix",
            "required": "无",
            "notes": "T1–T6 六任务 gate 属 P1，P0 不输出 gate 命令或 ready 结论",
        },
    ],
}


def _minimal_files() -> dict[str, str]:
    from domains.diagnostics import scaffold_files

    # 下载模板用合法包名 minimal，避免下划线开头被 installed() 跳过。
    return scaffold_files("minimal")


def templates_payload() -> dict:
    files = _minimal_files()
    return {
        "templates": [
            {
                "id": "_minimal",
                "name": "最小领域包模板",
                "description": "1 个类 + 2 个属性 + 2 个个体 + graph_export 默认实现；可直接 zip 上传校验。",
                "files": sorted(files.keys()),
                "download_url": "/api/authoring/templates/_minimal",
            }
        ],
        "_minimal": {
            "id": "_minimal",
            "name": "最小领域包模板",
            "files": files,
        },
    }


def template_zip(name: str = "_minimal") -> bytes:
    if name not in {"_minimal", "minimal"}:
        raise KeyError(name)
    files = _minimal_files()
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        for rel, content in sorted(files.items()):
            zf.writestr(rel, content)
    return buffer.getvalue()


EVIDENCE_SCHEMA = {
    "kind": "material",
    "material_id": "mat_0001",
    "sha256": "<hex>",
    "locator": "第 3 节 / 表 2 / 第 12 段",
    "quote": "原文摘录",
}


def _feedback_lines(feedback: dict) -> list[str]:
    """#713：把上一轮人工审核与机器校验结论分开写成 Markdown 列表。"""
    seq = feedback.get("artifact_seq")
    decision = str(feedback.get("decision") or "").strip()
    decision_label = {"return": "退回", "reject": "拒绝"}.get(decision, decision or "审核")
    comment = str(feedback.get("comment") or "").strip()
    validation = feedback.get("validation") if isinstance(feedback.get("validation"), dict) else {}
    errors = feedback.get("errors")
    if not isinstance(errors, list):
        errors = validation.get("errors") if isinstance(validation.get("errors"), list) else []
    fixes = feedback.get("fixes")
    if not isinstance(fixes, list):
        fixes = validation.get("fixes") if isinstance(validation.get("fixes"), list) else []
    lines = [f"## 上一轮反馈（来自 #{seq} 产物）"]
    lines.append(f"- 人工审核 · {decision_label}：{comment or '（未填写意见）'}")
    if errors:
        lines.append(f"- 契约校验 · 不通过：{'；'.join(str(item) for item in errors)}")
    elif validation and validation.get("ok") is False:
        lines.append(f"- 契约校验 · 不通过：{validation.get('status') or 'fix'}")
    if fixes:
        lines.append(f"- 修复建议：{'；'.join(str(item) for item in fixes)}")
    return lines


def build_task_packet(
    project: dict,
    brief: dict,
    materials: list[dict] | None = None,
    feedback: dict | None = None,
) -> dict:
    brief_refs: list[str] = []
    for ref in brief.get("materials") or []:
        if isinstance(ref, dict):
            mid = str(ref.get("material_id") or "").strip()
        else:
            mid = str(ref).strip()
        if mid:
            brief_refs.append(mid)
    material_items: list[dict] = []
    for index, raw in enumerate(materials or []):
        if not isinstance(raw, dict):
            continue
        mid = str(raw.get("material_id") or raw.get("file_id") or "").strip()
        if not mid:
            continue
        material_items.append({
            "order": index + 1,
            "material_id": mid,
            "filename": raw.get("filename") or mid,
            "sha256": raw.get("sha256"),
            "format": raw.get("format"),
            "tags": list(raw.get("tags") or []),
            "snapshot_path": raw.get("snapshot_path"),
            "origin": raw.get("origin") or {"kind": "upload"},
            "referenced_in_brief": (not brief_refs) or (mid in brief_refs),
        })
    feedback_data = feedback if isinstance(feedback, dict) and feedback else None
    packet = {
        "project_id": project.get("id"),
        "name": project.get("name"),
        "package_name": project.get("package_name") or "",
        "dev_agent": project.get("dev_agent") or "",
        "brief": brief,
        "materials": material_items,
        "materials_policy": brief.get("materials_policy") or {"require_citations": False, "allow_supplement": True},
        "evidence_schema": EVIDENCE_SCHEMA,
        "source_kind": (project.get("source_ref") or {}).get("kind") or "managed",
        "template": "_minimal",
        "contract": {
            "plugin_api": CONTRACT["plugin_api"],
            "required_exports": CONTRACT["required_exports"],
            "guide_required_slots": CONTRACT["guide_required_slots"],
            "forbidden": CONTRACT["forbidden"],
            "validation_scope": CONTRACT["validation_scope"],
        },
        "dev_prompt": CONTRACT["dev_prompt"],
        "deliverable": {
            "format": "zip",
            "submission": "domain_project_artifact_submit（带 idempotency_key）",
            "validation": "domain_project_validate（P0 只做契约校验）",
            "materials": "系统提交 artifact 时会把项目 input/materials/ 快照打入 package.zip（materials/ + materials_manifest.json）；不要手工改资料指纹。",
        },
        "generated_at": __import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat(timespec="seconds"),
    }
    # #716：任务包的开发提示绑定到本项目，与开发规范里的通用契约提示区分开。
    project_id = str(project.get("id") or "").strip() or "—"
    project_name = str(project.get("name") or "").strip() or "（未命名项目）"
    package_name = str(project.get("package_name") or "").strip() or "（待填写）"
    bound_dev_prompt = (
        f"你正在为项目 {project_id}（{project_name}，建议包名 {package_name}）开发领域包。"
        "先调用 domain_project_context 读取本项目的目标、资料、任务包与锁定项；"
        "本任务包内容与项目资料优先于通用约定。\n"
        f"{CONTRACT['dev_prompt']}"
    )
    packet["dev_prompt"] = bound_dev_prompt
    if feedback_data:
        packet["feedback"] = feedback_data
    lines = [
        f"# 任务包：{project.get('name')}",
        "",
        f"- 项目：`{project.get('id')}`",
        f"- 建议包名：`{project.get('package_name') or '（待填写）'}`",
        f"- 来源：`{packet['source_kind']}`",
        "",
        "## Brief",
        f"- 目标：{brief.get('goal') or '（待填写）'}",
        f"- 范围：{'；'.join(brief.get('scope') or []) or '—'}",
        f"- 不做：{'；'.join(brief.get('non_goals') or []) or '—'}",
        f"- CQ：{'；'.join(brief.get('cqs') or []) or '—'}",
        f"- 术语：{'；'.join(brief.get('terms') or []) or '—'}",
    ]
    # #700：规则依据允许逐行列表；值含换行时输出为「- 规则来源：」+ 逐行缩进列表，
    # 单行值时保持原有单行输出。
    rules_source = str(brief.get("rules_source") or "").strip()
    if "\n" in rules_source:
        lines.append("- 规则来源：")
        for item in (row.strip() for row in rules_source.splitlines()):
            if item:
                lines.append(f"  - {item}")
    else:
        lines.append(f"- 规则来源：{rules_source or '—'}")
    lines.extend([
        f"- 验收：{'；'.join(brief.get('acceptance') or []) or '—'}",
        "",
        "## 资料清单（建模结论必须能追溯到资料）",
    ])
    if material_items:
        for item in material_items:
            ref_mark = "（brief 引用）" if item["referenced_in_brief"] else "（补充资料）"
            lines.append(
                f"{item['order']}. `{item['material_id']}` {item['filename']} · {item['format']} · "
                f"sha256 `{str(item['sha256'] or '—')[:16]}…` · 路径 `{item['snapshot_path']}` {ref_mark}"
            )
    else:
        lines.append("- 暂无项目资料；上传或从当前领域引用资料后会出现在这里与 artifact 快照中。")
    lines.extend([
        "",
        "## 资料策略与证据",
        f"- 策略：require_citations={str(bool((packet['materials_policy'] or {}).get('require_citations'))).lower()}，"
        f"allow_supplement={str(bool((packet['materials_policy'] or {}).get('allow_supplement', True))).lower()}",
        "- 证据必须使用固定格式（kind=material，含 material_id / sha256 / locator / quote）：",
        "```json",
        __import__("json").dumps(EVIDENCE_SCHEMA, ensure_ascii=False, indent=2),
        "```",
        "- 建模结论必须能追溯到资料；运行态后续上传只标记 runtime-only，不会自动进入已发布 release。",
        "",
        "## 契约与交付",
        f"- PLUGIN_API：`{CONTRACT['plugin_api']}`；模板：`_minimal`",
        f"- {CONTRACT['validation_scope']}",
        "- 交付 zip 顶层直接是包根，不含 `__pycache__/`、`.git/`、符号链接。",
        "- 用 MCP `domain_project_artifact_submit` 提交（必须带 `idempotency_key`），"
        "`domain_project_validate` 查看契约校验与 `fixes`；系统会附带项目资料快照。",
    ])
    if feedback_data:
        lines.extend(["", *_feedback_lines(feedback_data)])
    lines.extend([
        "",
        "## 开发提示",
        bound_dev_prompt,
    ])
    packet["markdown"] = "\n".join(lines)
    return packet


__all__ = ["COMPAT", "CONTRACT", "EVIDENCE_SCHEMA", "build_task_packet", "template_zip", "templates_payload"]
