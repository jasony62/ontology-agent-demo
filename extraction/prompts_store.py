"""抽取提示词资产的工作区存储（#623 E2）：三层合并 + 只读契约段。

读取优先级（后者覆盖前者，逐字段深合并）：

    框架默认 `extraction/default_prompts.json`
    → 领域包 `<domains root>/<name>/extraction_prompts.json`
    → 工作区 `data/workspaces/<id>/extraction_prompts.json`

可编辑（「怎么抽」）：`version` / `description` / `category_prompts` /
`scoring_guide` / `rules`。只读（「schema / 契约」）：`schema` / `contract` /
`output_format`——由 `extraction/schema.py` 与领域 `extraction_spec.json`
实时派生；PUT 若提交只读段且与派生结果不一致，直接拒绝（HTTP 400）。

写操作只碰工作区文件；`reset()` 删除它，回落到领域包 / 框架默认。
提示词只影响抽取内容的口径，不改变校验权：原料能否落盘仍由
`extraction.schema.validate_extract` 与 `evidence` 定位硬闸决定。
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

from api import workspaces
from config import load_config
from cq.prompts_store import _deep_merge, validate_id
from extraction import schema as extraction_schema
from extraction.schema import ExtractionError, default_spec, schema_payload

PROMPTS_FILE = "extraction_prompts.json"
DEFAULT_FILE = Path(__file__).with_name("default_prompts.json")
MAX_BYTES = 256 * 1024
# 领域包兼容别名（读取按顺序合并；写只写 canonical）
DOMAIN_CANDIDATES = (PROMPTS_FILE, "ontology_extraction_prompts.json")

EDITABLE_KEYS = ("version", "description", "category_prompts", "scoring_guide", "rules")
READONLY_KEYS = ("schema", "contract", "output_format")
ALLOWED_KEYS = frozenset(EDITABLE_KEYS) | frozenset(READONLY_KEYS)

DEFAULT_CONFIG: dict = json.loads(DEFAULT_FILE.read_text(encoding="utf-8"))


def default_config() -> dict:
    return copy.deepcopy(DEFAULT_CONFIG)


def _default_contract() -> dict:
    return copy.deepcopy(DEFAULT_CONFIG.get("contract") or {})


def _default_output_format(spec: dict | None = None) -> str:
    text = str(DEFAULT_CONFIG.get("output_format") or "")
    if spec:
        names = " / ".join((spec.get("categories") or {}).keys())
        if names and "rule" in text:
            text += f"\n当前可用 category（含领域扩展）：{names}。"
    return text


def readonly_sections(spec: dict | None = None) -> dict:
    """由框架 schema + 领域 spec 派生只读段（schema / contract / output_format）。"""
    active = spec or default_spec()
    return {
        "schema": schema_payload(active),
        "contract": _default_contract(),
        "output_format": _default_output_format(active),
    }


def prompts_path(workspace_id: str) -> Path:
    validate_id(workspace_id)
    root = workspaces.root().resolve()
    target = (workspaces.workspace_dir(workspace_id) / PROMPTS_FILE).resolve()
    try:
        target.relative_to(root)
    except ValueError as exc:
        raise ValueError(f"抽取提示词路径越界：{target} 不在 {root} 之内") from exc
    return target


def package_paths(workspace_id: str) -> list[Path]:
    try:
        directory = load_config().domain_dir(workspace_id)
    except Exception:  # noqa: BLE001 —— 配置异常不阻断读配置
        return []
    if not Path(directory).is_dir():
        return []
    return [
        Path(directory) / name
        for name in DOMAIN_CANDIDATES
        if (Path(directory) / name).is_file()
    ]


def package_path(workspace_id: str) -> Path | None:
    paths = package_paths(workspace_id)
    return paths[-1] if paths else None


def _read_json(path: Path) -> dict:
    if path.stat().st_size > MAX_BYTES:
        raise ValueError(f"抽取提示词配置过大（上限 {MAX_BYTES} 字节）：{path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"抽取提示词配置无法解析：{path}（{exc}）") from exc
    if not isinstance(data, dict):
        raise ValueError(f"抽取提示词配置必须是 JSON 对象：{path}")
    return data


def _editable_slice(raw: dict) -> dict:
    return {key: copy.deepcopy(value) for key, value in raw.items() if key in EDITABLE_KEYS}


def seed_config(workspace_id: str) -> dict:
    base = default_config()
    for candidate in package_paths(workspace_id):
        try:
            base = _deep_merge(base, _editable_slice(_read_json(candidate)))
        except ValueError:
            continue
    return base


def validate_prompt_config(
    config: Any,
    *,
    spec: dict | None = None,
    base: dict | None = None,
    reject_readonly_mismatch: bool = True,
) -> dict:
    """校验提示词配置：可编辑键合法、只读段与派生结果一致。"""
    if not isinstance(config, dict):
        raise ExtractionError("INVALID_PROMPT_CONFIG", "提示词配置必须是 JSON 对象。", stage="prompts")
    canonical = readonly_sections(spec)
    unknown = sorted(set(config) - ALLOWED_KEYS)
    if unknown:
        raise ExtractionError(
            "INVALID_PROMPT_CONFIG",
            f"提示词配置含未声明键：{', '.join(unknown)}；"
            f"可编辑字段：{', '.join(EDITABLE_KEYS)}；只读字段：{', '.join(READONLY_KEYS)}",
            stage="prompts",
            unknown=unknown,
        )
    if reject_readonly_mismatch:
        for key in READONLY_KEYS:
            if key in config and config.get(key) != canonical[key]:
                raise ExtractionError(
                    "READONLY_PROMPT_FIELD",
                    f"{key} 是只读契约段（由框架 schema / 领域 extraction_spec.json 派生），不可编辑；"
                    "请只修改 version / description / category_prompts / scoring_guide / rules。",
                    stage="prompts",
                    field=key,
                )
    merged = _deep_merge(base if isinstance(base, dict) else default_config(), _editable_slice(config))
    editable = _editable_slice(merged)
    _check_editable(editable)
    result = copy.deepcopy(editable)
    result.update(canonical)
    return result


def _check_editable(editable: dict) -> None:
    version = editable.get("version", 1)
    if isinstance(version, bool) or not isinstance(version, (int, str)):
        raise ExtractionError(
            "INVALID_PROMPT_CONFIG", "version 必须是数字或字符串。", stage="prompts",
        )
    description = editable.get("description", "")
    if description is not None and not isinstance(description, str):
        raise ExtractionError(
            "INVALID_PROMPT_CONFIG", "description 必须是字符串。", stage="prompts",
        )
    category_prompts = editable.get("category_prompts")
    if category_prompts is not None:
        if not isinstance(category_prompts, dict):
            raise ExtractionError(
                "INVALID_PROMPT_CONFIG", "category_prompts 必须是「分类 → 抽取要求」对象。",
                stage="prompts",
            )
        for name, text in category_prompts.items():
            if not isinstance(name, str) or not name.strip():
                raise ExtractionError(
                    "INVALID_PROMPT_CONFIG", "category_prompts 含非法分类名。", stage="prompts",
                )
            if not isinstance(text, str):
                raise ExtractionError(
                    "INVALID_PROMPT_CONFIG",
                    f"category_prompts.{name} 必须是字符串。",
                    stage="prompts",
                )
    guide = editable.get("scoring_guide")
    if guide is not None and not isinstance(guide, (dict, str)):
        raise ExtractionError(
            "INVALID_PROMPT_CONFIG", "scoring_guide 必须是对象或字符串。", stage="prompts",
        )
    rules = editable.get("rules")
    if rules is not None:
        if not isinstance(rules, list) or any(not isinstance(item, str) for item in rules):
            raise ExtractionError(
                "INVALID_PROMPT_CONFIG", "rules 必须是字符串数组。", stage="prompts",
            )


def load(workspace_id: str, spec: dict | None = None) -> dict:
    """三层合并后的生效提示词配置（含只读派生段）。"""
    active_spec = spec or default_spec()
    base = seed_config(workspace_id)
    path = prompts_path(workspace_id)
    if path.is_file():
        try:
            base = _deep_merge(base, _editable_slice(_read_json(path)))
        except ValueError:
            pass
    try:
        return validate_prompt_config(
            base, spec=active_spec, base=default_config(), reject_readonly_mismatch=False,
        )
    except ExtractionError:
        return validate_prompt_config(
            default_config(), spec=active_spec, base=default_config(), reject_readonly_mismatch=False,
        )


def source(workspace_id: str) -> str:
    if prompts_path(workspace_id).is_file():
        return "workspace"
    if package_paths(workspace_id):
        return "domain"
    return "default"


def save(
    workspace_id: str,
    config: dict,
    *,
    spec: dict | None = None,
) -> dict:
    """保存工作区提示词覆盖（只写可编辑段），返回生效配置。"""
    active_spec = spec or default_spec()
    validated = validate_prompt_config(
        config, spec=active_spec, base=seed_config(workspace_id), reject_readonly_mismatch=True,
    )
    editable = _editable_slice(validated)
    target = prompts_path(workspace_id)
    target.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(editable, ensure_ascii=False, indent=2) + "\n"
    if len(text.encode("utf-8")) > MAX_BYTES:
        raise ExtractionError(
            "INVALID_PROMPT_CONFIG",
            f"抽取提示词配置过大（上限 {MAX_BYTES} 字节）。",
            stage="prompts",
        )
    tmp = target.with_suffix(".json.tmp")
    try:
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(target)
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
    return load(workspace_id, active_spec)


def reset(workspace_id: str, *, spec: dict | None = None) -> dict:
    prompts_path(workspace_id).unlink(missing_ok=True)
    return load(workspace_id, spec or default_spec())


# ---------------------------------------------------------------- 资料片段 / 提示词拼装


def _numbered_lines(content: str) -> str:
    lines = content.splitlines() or [""]
    width = max(3, len(str(len(lines))))
    return "\n".join(f"{idx:>{width}} | {line}" for idx, line in enumerate(lines, start=1))


def material_fragments(
    package_dir: str | Path | None,
    material_ids: list[str] | str | None = None,
    *,
    max_total_chars: int = 120_000,
) -> list[dict]:
    """读取待抽取资料的正文片段（带行号、sha256、台账元信息）；只读。"""
    if package_dir is None:
        return []
    try:
        from materials import store as materials_store
    except Exception:  # noqa: BLE001
        return []
    if isinstance(material_ids, str):
        wanted = [part.strip() for part in material_ids.split(",") if part.strip()]
    else:
        wanted = [str(item).strip() for item in (material_ids or []) if str(item).strip()]
    items: list[dict] = []
    remaining = max(1000, int(max_total_chars))
    for file_id in wanted:
        if remaining <= 0:
            break
        try:
            material = dict(materials_store.read_material(package_dir, file_id))
        except Exception:  # noqa: BLE001 —— 缺失资料由调用方决定如何报错 / 跳过
            continue
        meta = dict(material.get("material") or {})
        content = str(material.get("content") or "")
        if len(content) > remaining:
            content = content[:remaining]
        remaining -= len(content)
        items.append({
            "file_id": file_id,
            "filename": meta.get("filename") or "",
            "format": meta.get("format") or "",
            "track": meta.get("track") or "",
            "convert_status": meta.get("convert_status") or "",
            "chars": len(content),
            "tags": list(meta.get("tags") or []),
            "sha256": str(meta.get("sha256") or ""),
            "line_count": len(content.splitlines()),
            "content": content,
            "numbered_content": _numbered_lines(content),
        })
    return items


def _guide_lines(guide: Any) -> list[str]:
    lines: list[str] = []
    if isinstance(guide, str):
        text = guide.strip()
        return [text] if text else []
    if isinstance(guide, dict):
        for key, value in guide.items():
            text = str(value or "").strip()
            if text:
                lines.append(f"- {key}：{text}")
    return lines


def build_prompt(
    config: dict,
    spec: dict | None = None,
    *,
    materials: list[dict] | None = None,
    categories: list[str] | None = None,
) -> str:
    """拼装可直接喂给智能体的抽取提示词（可编辑段 + 只读契约段 + 资料片段）。"""
    active_spec = spec or default_spec()
    parts: list[str] = []
    description = str(config.get("description") or "").strip()
    if description:
        parts.append(description)
    parts.append(
        "你是本体建模的资料抽取助手。请严格按下面的原料七字段骨架，从资料原文中抽取"
        "业务规则、流程、术语与口径；每条 evidence 必须是资料原文摘录，不可定位的条目一律不要输出。"
    )
    category_prompts = config.get("category_prompts") if isinstance(config.get("category_prompts"), dict) else {}
    if category_prompts:
        rows = []
        spec_cats = active_spec.get("categories") or {}
        for name, text in category_prompts.items():
            label = str((spec_cats.get(name) or {}).get("label") or name)
            rows.append(f"- {name}（{label}）：{str(text).strip()}")
        parts.append("## 一、分类抽取要求\n" + "\n".join(rows))
    guide = _guide_lines(config.get("scoring_guide"))
    if guide:
        parts.append("## 二、伴生评分指南（D4 通用性 / D5 确定性模糊度）\n" + "\n".join(guide))
    rules = [str(line).strip() for line in (config.get("rules") or []) if str(line).strip()]
    if rules:
        parts.append("## 三、抽取规则\n" + "\n".join(f"- {line}" for line in rules))
    schema_text = json.dumps(config.get("schema") or schema_payload(active_spec), ensure_ascii=False, indent=2)
    contract_text = json.dumps(config.get("contract") or _default_contract(), ensure_ascii=False, indent=2)
    parts.append(
        "## 四、原料 schema 与契约（只读，不可改）\n"
        f"{schema_text}\n\n附：抽取契约\n{contract_text}"
    )
    if categories:
        wanted = [str(name).strip() for name in categories if str(name).strip()]
        if wanted:
            parts.append("## 五、本次只抽这些分类\n" + "、".join(wanted))
    output_format = str(config.get("output_format") or "").strip()
    if output_format:
        parts.append("## 六、输出与保存\n" + output_format)
    if materials:
        chunks: list[str] = []
        for item in materials:
            header = (
                f"### {item.get('file_id')} {item.get('filename') or ''} "
                f"(sha256={item.get('sha256') or ''}, lines={item.get('line_count') or 0})"
            )
            chunks.append(header + "\n```text\n" + str(item.get("numbered_content") or "") + "\n```")
        parts.append(
            "## 七、待抽取资料（行号为原文行号，source_doc 写 mat_xxxx:起始-结束）\n"
            + "\n\n".join(chunks)
        )
    return "\n\n".join(parts)


def preview(
    workspace_id: str,
    config: dict | None = None,
    *,
    material_ids: list[str] | str | None = None,
    package_dir: str | Path | None = None,
    spec: dict | None = None,
) -> dict:
    """只读预览：用草稿配置 / 生效配置拼装提示词并附资料片段，不落盘。"""
    active_spec = spec or extraction_schema.load_spec(package_dir)
    if isinstance(config, dict):
        active = validate_prompt_config(
            config, spec=active_spec, base=seed_config(workspace_id), reject_readonly_mismatch=True,
        )
        config_source = "draft"
    else:
        active = load(workspace_id, active_spec)
        config_source = source(workspace_id)
    materials = material_fragments(package_dir, material_ids) if package_dir is not None else []
    prompt = build_prompt(active, active_spec, materials=materials)
    return {
        "ontology_id": workspace_id,
        "source": config_source,
        "prompt": prompt,
        "prompt_chars": len(prompt),
        "config": active,
        "materials": materials,
        "material_count": len(materials),
        "schema": active.get("schema"),
    }


def assemble(
    ontology_id: str,
    *,
    package_dir: str | Path | None = None,
    spec: dict | None = None,
    material_ids: list[str] | str | None = None,
    categories: list[str] | None = None,
    config: dict | None = None,
) -> dict:
    """组装「提示词 + 资料 + schema」输入包（MCP `ontology_extract` 与 REST 共用）。"""
    active_spec = spec or extraction_schema.load_spec(package_dir)
    if isinstance(config, dict):
        active = validate_prompt_config(
            config, spec=active_spec, base=seed_config(ontology_id), reject_readonly_mismatch=True,
        )
    else:
        active = load(ontology_id, active_spec)
    materials = material_fragments(package_dir, material_ids) if package_dir is not None else []
    prompt = build_prompt(active, active_spec, materials=materials, categories=categories)
    return {
        "ontology_id": ontology_id,
        "source": source(ontology_id),
        "prompt": prompt,
        "materials": materials,
        "material_count": len(materials),
        "schema": schema_payload(active_spec),
        "categories": list((active_spec.get("categories") or {}).keys()),
        "prompt_config": active,
    }


__all__ = [
    "ALLOWED_KEYS",
    "DEFAULT_CONFIG",
    "DOMAIN_CANDIDATES",
    "EDITABLE_KEYS",
    "PROMPTS_FILE",
    "READONLY_KEYS",
    "assemble",
    "build_prompt",
    "default_config",
    "load",
    "material_fragments",
    "package_path",
    "package_paths",
    "preview",
    "prompts_path",
    "readonly_sections",
    "reset",
    "save",
    "seed_config",
    "source",
    "validate_prompt_config",
]
