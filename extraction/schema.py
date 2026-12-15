"""原料 schema 与校验（#623 E1，接口冻结件）。

七字段骨架属于框架，不可增删改：

    extract_id / category / source_doc / evidence / payload / provenance / status

`domains/<name>/extraction_spec.json` 可以新增领域 category，且必须自带
`payload_schema`；spec 不得覆盖内置四类，也不得声明任何骨架字段改动。
安装器在安装前调用 `validate_spec_file`，坏 spec 直接拒装（同 `_check_cq_tests`
先例）。

`evidence` 是防编造的硬闸：必填，且必须能在 `source_doc` 指向的资料正文中定位；
定位不到即拒收。`source_doc` 接受 `mat_0001:10-12` / `mat_0001#L10-L12` 字符串，
也接受 `{file_id, line_start, line_end}` 对象；缺省行号时由定位结果补齐。
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

SKELETON_FIELDS = (
    "extract_id",
    "category",
    "source_doc",
    "evidence",
    "payload",
    "provenance",
    "status",
)
BASE_CATEGORIES = ("rule", "process", "terminology", "caliber")
STATUSES = ("raw", "reviewed", "adopted", "discarded", "stale", "superseded")
# 原料草稿里唯一的非骨架顶层扩展位：评分派生缓存（#624，走 spec 契约声明）。
SCORING_FIELD = "scoring"
EXTENSION_FIELDS = (SCORING_FIELD,)
ALLOWED_TOP_KEYS = frozenset(SKELETON_FIELDS) | frozenset(EXTENSION_FIELDS)

SPEC_FILE = "extraction_spec.json"
FILE_ID_RE = re.compile(r"^mat_\d+$")
EXTRACT_ID_RE = re.compile(r"^ext_\d+$")
_SHA_LINE = re.compile(
    r"^(mat_\d+)(?:[:@#](?:L)?(\d+)(?:\s*[-~–]\s*L?(\d+))?)?$"
)

# 内置四类的 payload 子 schema（JSON Schema 子集：type / properties / required /
# items / enum / additionalProperties / minLength / minItems / minimum / maximum）。
BASE_PAYLOAD_SCHEMAS: dict[str, dict] = {
    "rule": {
        "type": "object",
        "required": ["condition", "action"],
        "properties": {
            "condition": {"type": "string", "minLength": 1, "description": "规则适用条件 / 触发前提。"},
            "action": {"type": "string", "minLength": 1, "description": "规则要求执行的动作 / 结论。"},
            "threshold": {"type": ["string", "number"], "description": "阈值（数值或描述性文本，可缺省）。"},
        },
        "additionalProperties": True,
    },
    "process": {
        "type": "object",
        "required": ["nodes", "transitions"],
        "properties": {
            "nodes": {
                "type": "array",
                "minItems": 1,
                "items": {"type": ["string", "object"]},
                "description": "流程节点列表；元素可为节点名或含 id/name 的对象。",
            },
            "transitions": {
                "type": "array",
                "items": {"type": ["string", "object"]},
                "description": "节点间流转关系列表。",
            },
        },
        "additionalProperties": True,
    },
    "terminology": {
        "type": "object",
        "required": ["term", "definition"],
        "properties": {
            "term": {"type": "string", "minLength": 1, "description": "术语名称。"},
            "definition": {"type": "string", "minLength": 1, "description": "术语定义。"},
            "hierarchy_hint": {"type": "string", "description": "上位 / 下位关系或分类提示（可缺省）。"},
        },
        "additionalProperties": True,
    },
    "caliber": {
        "type": "object",
        "required": ["field", "definition"],
        "properties": {
            "field": {"type": "string", "minLength": 1, "description": "口径字段名。"},
            "definition": {"type": "string", "minLength": 1, "description": "口径定义。"},
            "value_domain": {"type": ["string", "array"], "description": "取值范围 / 枚举（可缺省）。"},
        },
        "additionalProperties": True,
    },
}

_SCHEMA_TYPES = {
    "object", "array", "string", "number", "integer", "boolean", "null",
}


class ExtractionError(ValueError):
    """抽取业务错误（结构化：code / stage / extra），API 统一映射为 detail 对象。"""

    def __init__(self, code: str, message: str, *, stage: str = "", **extra):
        super().__init__(message)
        self.code = code
        self.stage = stage
        self.extra = extra

    def payload(self) -> dict:
        detail: dict[str, Any] = {"code": self.code, "message": str(self)}
        if self.stage:
            detail["stage"] = self.stage
        detail.update(self.extra)
        return detail


class ExtractionSpecError(ValueError):
    """领域 `extraction_spec.json` 不合法。"""


def default_spec() -> dict:
    """框架内置 spec：四类基础 category，无领域扩展。"""
    return {
        "version": 1,
        "description": "框架默认抽取分类：rule / process / terminology / caliber",
        "categories": {
            name: {
                "base": True,
                "label": name,
                "description": "",
                "payload_schema": BASE_PAYLOAD_SCHEMAS[name],
            }
            for name in BASE_CATEGORIES
        },
    }


def _type_ok(value: Any, expected: Any) -> bool:
    if isinstance(expected, list):
        return any(_type_ok(value, item) for item in expected)
    name = str(expected)
    if name == "object":
        return isinstance(value, dict)
    if name == "array":
        return isinstance(value, list)
    if name == "string":
        return isinstance(value, str)
    if name == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if name == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if name == "boolean":
        return isinstance(value, bool)
    if name == "null":
        return value is None
    return False


def _validate_schema_shape(schema: Any, path: str, errors: list[str]) -> None:
    """校验 payload_schema 自身是合法的受支持子集（防止坏 spec 安装成功）。"""
    if not isinstance(schema, dict):
        errors.append(f"{path} 必须是 JSON 对象")
        return
    schema_type = schema.get("type")
    if schema_type is not None:
        values = schema_type if isinstance(schema_type, list) else [schema_type]
        if not values or any(str(item) not in _SCHEMA_TYPES for item in values):
            errors.append(f"{path}.type 非法：{schema_type!r}")
    properties = schema.get("properties")
    if properties is not None:
        if not isinstance(properties, dict):
            errors.append(f"{path}.properties 必须是对象")
        else:
            for name, child in properties.items():
                if not isinstance(name, str) or not name.strip():
                    errors.append(f"{path}.properties 含非法字段名")
                    continue
                _validate_schema_shape(child, f"{path}.properties.{name}", errors)
    required = schema.get("required")
    if required is not None:
        if not isinstance(required, list) or any(not isinstance(x, str) or not x.strip() for x in required):
            errors.append(f"{path}.required 必须是非空字符串数组")
        elif isinstance(properties, dict):
            missing = [x for x in required if x not in properties]
            if missing:
                errors.append(f"{path}.required 指向未声明字段：{', '.join(missing)}")
    items = schema.get("items")
    if items is not None:
        _validate_schema_shape(items, f"{path}.items", errors)
    enum = schema.get("enum")
    if enum is not None and (not isinstance(enum, list) or not enum):
        errors.append(f"{path}.enum 必须是非空数组")
    additional = schema.get("additionalProperties")
    if additional is not None and not isinstance(additional, bool):
        errors.append(f"{path}.additionalProperties 必须是布尔值")
    for key in ("minLength", "minItems", "maxLength", "maxItems"):
        if key in schema and (
            not isinstance(schema[key], int) or isinstance(schema[key], bool) or schema[key] < 0
        ):
            errors.append(f"{path}.{key} 必须是非负整数")
    for key in ("minimum", "maximum"):
        if key in schema and (
            not isinstance(schema[key], (int, float)) or isinstance(schema[key], bool)
        ):
            errors.append(f"{path}.{key} 必须是数字")


def validate_spec(data: Any, *, source: str = SPEC_FILE) -> dict:
    """校验 `extraction_spec.json`，返回规范化 spec。

    规则：
      - 顶层只允许 `version` / `description` / `categories`；任何 `skeleton` /
        骨架字段改动尝试都在这里拒绝；
      - `categories` 只允许新增分类，不能覆盖内置四类；
      - 每个扩展分类必须自带非空 `payload_schema` 对象。
    """
    if not isinstance(data, dict):
        raise ExtractionSpecError(f"{source} 必须是 JSON 对象")
    allowed_top = {"version", "description", "categories"}
    extra = sorted(set(data) - allowed_top)
    if extra:
        if any("skeleton" in key or "field" in key for key in extra):
            raise ExtractionSpecError(
                f"{source} 不得声明或修改骨架字段（只允许 categories 新增分类）：{', '.join(extra)}"
            )
        raise ExtractionSpecError(f"{source} 含未声明顶层键：{', '.join(extra)}")
    version = data.get("version", 1)
    if isinstance(version, bool) or version != 1:
        raise ExtractionSpecError(f"{source}.version 仅支持 1，实际为 {version!r}")
    description = data.get("description", "")
    if description is not None and not isinstance(description, str):
        raise ExtractionSpecError(f"{source}.description 必须是字符串")
    categories_raw = data.get("categories")
    if categories_raw is None:
        categories_raw = {}
    if not isinstance(categories_raw, dict):
        raise ExtractionSpecError(f"{source}.categories 必须是对象")

    spec = default_spec()
    spec["description"] = description or spec["description"]
    for name, entry in categories_raw.items():
        if not isinstance(name, str) or not re.match(r"^[a-z][a-z0-9_-]{0,31}$", name):
            raise ExtractionSpecError(
                f"{source}.categories 分类名非法：{name!r}（小写字母开头，最长 32 位 [a-z0-9_-]）"
            )
        if name in BASE_CATEGORIES:
            raise ExtractionSpecError(
                f"{source} 不得覆盖内置 category：{name}；只能新增领域 category"
            )
        if name in SKELETON_FIELDS:
            raise ExtractionSpecError(
                f"{source} 不得把骨架字段 {name} 声明为 category"
            )
        if not isinstance(entry, dict):
            raise ExtractionSpecError(f"{source}.categories.{name} 必须是对象")
        extra_entry = sorted(set(entry) - {"label", "description", "payload_schema"})
        if extra_entry:
            raise ExtractionSpecError(
                f"{source}.categories.{name} 含未声明键：{', '.join(extra_entry)}"
            )
        payload_schema = entry.get("payload_schema")
        if not isinstance(payload_schema, dict) or not payload_schema:
            raise ExtractionSpecError(
                f"{source}.categories.{name} 必须自带非空 payload_schema 子 schema"
            )
        errors: list[str] = []
        _validate_schema_shape(payload_schema, f"{source}.categories.{name}.payload_schema", errors)
        if errors:
            raise ExtractionSpecError("；".join(errors))
        label = entry.get("label", name)
        desc = entry.get("description", "")
        if not isinstance(label, str) or not label.strip():
            raise ExtractionSpecError(f"{source}.categories.{name}.label 必须是非空字符串")
        if not isinstance(desc, str):
            raise ExtractionSpecError(f"{source}.categories.{name}.description 必须是字符串")
        spec["categories"][name] = {
            "base": False,
            "label": label,
            "description": desc,
            "payload_schema": payload_schema,
        }
    return spec


def spec_path(package_dir: str | Path | None) -> Path | None:
    if package_dir is None:
        return None
    return Path(package_dir) / SPEC_FILE


def validate_spec_file(package_dir: str | Path, *, source: str | None = None) -> dict:
    """安装期 / 运行时读包内 spec；坏 spec 抛 ExtractionSpecError。"""
    path = spec_path(package_dir)
    if path is None or not path.is_file():
        return default_spec()
    label = source or str(path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ExtractionSpecError(f"{label} 不是合法 JSON：{exc}") from exc
    return validate_spec(data, source=label)


def load_spec(package_dir: str | Path | None) -> dict:
    """读当前领域 spec；缺失返回默认四类，损坏抛 ExtractionError（规范化 HTTP 400）。"""
    try:
        return validate_spec_file(package_dir) if package_dir is not None else default_spec()
    except ExtractionSpecError as exc:
        raise ExtractionError(
            "EXTRACTION_SPEC_INVALID", f"领域抽取 spec 不合法：{exc}", stage="spec",
        ) from exc


def category_names(spec: dict | None = None) -> list[str]:
    active = spec or default_spec()
    return list(active.get("categories", {}).keys())


def payload_schemas(spec: dict | None = None) -> dict[str, dict]:
    active = spec or default_spec()
    return {
        name: dict(entry.get("payload_schema") or {})
        for name, entry in (active.get("categories") or {}).items()
    }


def schema_payload(spec: dict | None = None) -> dict:
    """给提示词 / MCP 工具 / 前端用的只读 schema 摘要（契约段）。"""
    active = spec or default_spec()
    categories = {}
    for name, entry in (active.get("categories") or {}).items():
        categories[name] = {
            "label": entry.get("label") or name,
            "description": entry.get("description") or "",
            "base": bool(entry.get("base")),
            "payload_schema": entry.get("payload_schema") or {},
        }
    return {
        "skeleton_fields": list(SKELETON_FIELDS),
        "base_categories": list(BASE_CATEGORIES),
        "categories": categories,
        "statuses": list(STATUSES),
        "source_doc_format": (
            "mat_xxxx + 行定位：如 mat_0001:10-14 或 "
            "{'file_id': 'mat_0001', 'line_start': 10, 'line_end': 14}"
        ),
        "evidence_rule": "evidence 必填，且必须能在对应资料正文中定位到原文；不可定位即拒收。",
        "provenance_fields": ["extractor", "time", "source_sha256"],
        "scoring_extension": (
            "顶层可选 scoring 为系统派生缓存（#624）；伴生层输入使用 companion："
            "{'generality': {'score': 0-100, 'basis': '引用原文'}, "
            "'determinacy': {'score': 0-100, 'basis': '引用原文'}}。"
        ),
    }


def _parse_lines(value: Any) -> tuple[int | None, int | None]:
    if value is None or value == "":
        return None, None
    if isinstance(value, int) and not isinstance(value, bool):
        return (value, value) if value >= 1 else (None, None)
    if isinstance(value, str):
        match = re.match(r"^\s*L?(\d+)(?:\s*[-~–]\s*L?(\d+))?\s*$", value)
        if match:
            start = int(match.group(1))
            end = int(match.group(2) or start)
            return start, end
    if isinstance(value, (list, tuple)) and len(value) == 2:
        start, end = value
        if isinstance(start, int) and isinstance(end, int) and start >= 1 and end >= start:
            return start, end
    raise ExtractionError(
        "INVALID_SOURCE_DOC",
        f"source_doc 行定位非法：{value!r}（应如 10-14 / L10-L14）",
        stage="schema",
    )


def parse_source_doc(value: Any) -> dict:
    """把 source_doc 规范化为 `{file_id, line_start, line_end}`（行号可缺省）。"""
    if isinstance(value, str):
        text = value.strip()
        match = _SHA_LINE.match(text)
        if not match:
            raise ExtractionError(
                "INVALID_SOURCE_DOC",
                f"source_doc 必须形如 mat_0001 或 mat_0001:10-12，实际为 {value!r}",
                stage="schema",
            )
        file_id = match.group(1)
        line_start = int(match.group(2)) if match.group(2) else None
        line_end = int(match.group(3)) if match.group(3) else line_start
        if line_start is not None and line_end is not None and line_end < line_start:
            raise ExtractionError(
                "INVALID_SOURCE_DOC",
                f"source_doc 结束行不能小于起始行：{value!r}",
                stage="schema",
            )
        return {"file_id": file_id, "line_start": line_start, "line_end": line_end}
    if isinstance(value, dict):
        file_id = str(
            value.get("file_id")
            or value.get("material_id")
            or value.get("mat_id")
            or value.get("id")
            or ""
        ).strip()
        if not file_id or not FILE_ID_RE.match(file_id):
            raise ExtractionError(
                "INVALID_SOURCE_DOC",
                f"source_doc.file_id 非法：{file_id or '（空）'}（应为 mat_xxxx）",
                stage="schema",
            )
        line_start = value.get("line_start")
        line_end = value.get("line_end")
        if line_start is None and line_end is None:
            line_value = value.get("lines", value.get("line"))
            if line_value is None and "locator" in value:
                line_value = value.get("locator")
            line_start, line_end = _parse_lines(line_value)
        else:
            start_ok = isinstance(line_start, int) and not isinstance(line_start, bool) and line_start >= 1
            if line_start is not None and not start_ok:
                raise ExtractionError(
                    "INVALID_SOURCE_DOC",
                    f"source_doc.line_start 非法：{line_start!r}",
                    stage="schema",
                )
            if line_end is None:
                line_end = line_start
            end_ok = isinstance(line_end, int) and not isinstance(line_end, bool) and line_end >= 1
            if line_end is not None and not end_ok:
                raise ExtractionError(
                    "INVALID_SOURCE_DOC",
                    f"source_doc.line_end 非法：{line_end!r}",
                    stage="schema",
                )
            if line_start is not None and line_end is not None and line_end < line_start:
                raise ExtractionError(
                    "INVALID_SOURCE_DOC",
                    f"source_doc 结束行不能小于起始行：{line_start}-{line_end}",
                    stage="schema",
                )
        return {
            "file_id": file_id,
            "line_start": line_start if isinstance(line_start, int) else None,
            "line_end": line_end if isinstance(line_end, int) else None,
        }
    raise ExtractionError(
        "INVALID_SOURCE_DOC",
        "source_doc 必须是 mat_xxxx 字符串或 {file_id, line_start, line_end} 对象",
        stage="schema",
    )


def source_file_id(source_doc: Any) -> str:
    """从字符串 / 对象 source_doc 取资料编号（宽松，不抛错，供查询过滤用）。"""
    if isinstance(source_doc, dict):
        value = source_doc.get("file_id") or source_doc.get("material_id") or ""
        return str(value).strip()
    text = str(source_doc or "").strip()
    if not text:
        return ""
    match = _SHA_LINE.match(text)
    if match:
        return match.group(1)
    return text.split(":", 1)[0].split("#", 1)[0].strip()


def normalize_evidence(value: Any) -> str:
    if isinstance(value, dict):
        value = value.get("quote") or value.get("text") or value.get("excerpt") or value.get("evidence")
    if not isinstance(value, str):
        raise ExtractionError(
            "INVALID_EVIDENCE",
            "evidence 必须是原文摘录字符串（或含 quote/text 的对象）",
            stage="schema",
        )
    quote = value.strip()
    if not quote:
        raise ExtractionError(
            "EVIDENCE_REQUIRED",
            "evidence 必填：原料必须给出原文摘录，没有 evidence 一律拒收。",
            stage="evidence",
        )
    return quote


def normalize_provenance(value: Any, *, default_extractor: str = "", default_time: str = "") -> dict:
    if value is None:
        value = {}
    if not isinstance(value, dict):
        raise ExtractionError(
            "INVALID_PROVENANCE",
            "provenance 必须是包含 extractor / time / source_sha256 的对象",
            stage="schema",
        )
    allowed = {"extractor", "time", "source_sha256", "sha256", "extracted_at"}
    extra = sorted(set(value) - allowed)
    if extra:
        raise ExtractionError(
            "INVALID_PROVENANCE",
            f"provenance 含未声明字段：{', '.join(extra)}",
            stage="schema",
        )
    extractor = str(value.get("extractor") or default_extractor or "").strip()
    if not extractor:
        raise ExtractionError(
            "INVALID_PROVENANCE",
            "provenance.extractor 必填：标明抽取者（智能体 / 工具名）。",
            stage="schema",
        )
    when = str(value.get("time") or value.get("extracted_at") or default_time or "").strip()
    if not when:
        raise ExtractionError(
            "INVALID_PROVENANCE",
            "provenance.time 必填：抽取时间（ISO 字符串）。",
            stage="schema",
        )
    digest = str(value.get("source_sha256") or value.get("sha256") or "").strip()
    if not digest:
        raise ExtractionError(
            "INVALID_PROVENANCE",
            "provenance.source_sha256 必填：抽取时源文件 sha256。",
            stage="schema",
        )
    return {"extractor": extractor, "time": when, "source_sha256": digest}


def _normalize_with_map(text: str) -> tuple[str, list[int]]:
    chars: list[str] = []
    lines: list[int] = []
    line = 1
    prev_space = False
    for ch in text:
        if ch.isspace():
            if ch == "\n":
                line += 1
            if chars and not prev_space:
                chars.append(" ")
                lines.append(max(1, line - (1 if ch == "\n" else 0)))
                prev_space = True
            continue
        chars.append(ch)
        lines.append(line)
        prev_space = False
    return "".join(chars), lines


def locate_evidence(content: str | None, evidence: str | None) -> dict:
    """判断 evidence 能否在资料正文中定位，返回定位行号。"""
    if not isinstance(content, str) or not isinstance(evidence, str) or not evidence.strip():
        return {"located": False, "line_start": None, "line_end": None}
    quote = evidence.strip()
    index = content.find(quote)
    if index >= 0:
        start = content.count("\n", 0, index) + 1
        end = content.count("\n", 0, index + len(quote)) + 1
        return {"located": True, "line_start": start, "line_end": max(start, end)}
    norm_content, line_map = _normalize_with_map(content)
    norm_quote, _quote_map = _normalize_with_map(quote)
    if norm_quote:
        pos = norm_content.find(norm_quote)
        if pos >= 0:
            start = line_map[pos]
            end = line_map[min(pos + len(norm_quote) - 1, len(line_map) - 1)]
            return {"located": True, "line_start": start, "line_end": max(start, end)}
    return {"located": False, "line_start": None, "line_end": None}


def _check_value(value: Any, schema: dict, path: str, errors: list[str]) -> None:
    if not isinstance(schema, dict):
        return
    if "type" in schema and not _type_ok(value, schema["type"]):
        expected = schema["type"]
        if isinstance(expected, list):
            label = " / ".join(str(x) for x in expected)
        else:
            label = str(expected)
        errors.append(f"{path} 类型错误：应为 {label}，实际为 {type(value).__name__}")
        return
    enum = schema.get("enum")
    if isinstance(enum, list) and value not in enum:
        errors.append(f"{path} 取值不在枚举内：{value!r}；允许：{enum}")
    if isinstance(value, str):
        if isinstance(schema.get("minLength"), int) and len(value.strip()) < schema["minLength"]:
            errors.append(f"{path} 不能为空" if schema["minLength"] == 1 else f"{path} 长度不足")
        if isinstance(schema.get("maxLength"), int) and len(value) > schema["maxLength"]:
            errors.append(f"{path} 超过长度上限 {schema['maxLength']}")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if isinstance(schema.get("minimum"), (int, float)) and value < schema["minimum"]:
            errors.append(f"{path} 不能小于 {schema['minimum']}")
        if isinstance(schema.get("maximum"), (int, float)) and value > schema["maximum"]:
            errors.append(f"{path} 不能大于 {schema['maximum']}")
    if isinstance(value, list):
        if isinstance(schema.get("minItems"), int) and len(value) < schema["minItems"]:
            errors.append(f"{path} 至少需要 {schema['minItems']} 项")
        if isinstance(schema.get("maxItems"), int) and len(value) > schema["maxItems"]:
            errors.append(f"{path} 最多 {schema['maxItems']} 项")
        item_schema = schema.get("items")
        if isinstance(item_schema, dict):
            for idx, item in enumerate(value):
                _check_value(item, item_schema, f"{path}[{idx}]", errors)
    if isinstance(value, dict):
        properties = schema.get("properties") if isinstance(schema.get("properties"), dict) else {}
        required = schema.get("required") if isinstance(schema.get("required"), list) else []
        for field in required:
            if field not in value:
                errors.append(f"{path}.{field} 缺少必填字段")
        if schema.get("additionalProperties") is False:
            extra = sorted(set(value) - set(properties))
            for field in extra:
                errors.append(f"{path}.{field} 是不允许的额外字段")
        for field, child in properties.items():
            if field in value and isinstance(child, dict):
                _check_value(value[field], child, f"{path}.{field}", errors)


def validate_payload(category: str, payload: Any, spec: dict | None = None) -> dict:
    active = spec or default_spec()
    categories = active.get("categories") or {}
    if category not in categories:
        raise ExtractionError(
            "INVALID_CATEGORY",
            f"category 非法：{category!r}；允许：{' / '.join(categories.keys())}",
            stage="schema",
            allowed=list(categories.keys()),
        )
    if not isinstance(payload, dict):
        raise ExtractionError(
            "INVALID_PAYLOAD",
            f"payload 必须是对象（{category} 的结构化字段）",
            stage="schema",
        )
    schema = (categories.get(category) or {}).get("payload_schema") or {}
    errors: list[str] = []
    _check_value(payload, schema, "payload", errors)
    if errors:
        raise ExtractionError(
            "INVALID_PAYLOAD",
            "payload 不符合分类子 schema：" + "；".join(errors[:5]),
            stage="schema",
            category=category,
            errors=errors,
        )
    return dict(payload)


def validate_extract(
    item: Any,
    spec: dict | None = None,
    *,
    content: str | None = None,
    require_located: bool = True,
) -> dict:
    """校验一条原料（七字段骨架 + 分类 payload + evidence 定位）。返回规范化副本。"""
    active = spec or default_spec()
    if not isinstance(item, dict):
        raise ExtractionError("EXTRACT_INVALID", "原料必须是 JSON 对象。", stage="schema")
    missing = [field for field in SKELETON_FIELDS if field not in item]
    if missing:
        raise ExtractionError(
            "EXTRACT_INVALID",
            f"原料缺少骨架字段：{', '.join(missing)}",
            stage="schema",
            missing=missing,
        )
    extra = sorted(set(item) - ALLOWED_TOP_KEYS)
    if extra:
        raise ExtractionError(
            "EXTRACT_INVALID",
            f"原料含骨架外顶层字段：{', '.join(extra)}；骨架字段不可增删改（仅允许派生 scoring 扩展位）。",
            stage="schema",
            extra=extra,
        )
    extract_id = str(item.get("extract_id") or "").strip()
    if not EXTRACT_ID_RE.match(extract_id):
        raise ExtractionError(
            "INVALID_EXTRACT_ID",
            f"extract_id 非法：{extract_id or '（空）'}（应形如 ext_0001）",
            stage="schema",
        )
    category = str(item.get("category") or "").strip()
    if category not in (active.get("categories") or {}):
        raise ExtractionError(
            "INVALID_CATEGORY",
            f"category 非法：{category or '（空）'}；允许：{' / '.join((active.get('categories') or {}).keys())}",
            stage="schema",
            allowed=list((active.get("categories") or {}).keys()),
        )
    source_doc = parse_source_doc(item.get("source_doc"))
    evidence = normalize_evidence(item.get("evidence"))
    payload = validate_payload(category, item.get("payload"), active)
    status = str(item.get("status") or "").strip()
    if status not in STATUSES:
        raise ExtractionError(
            "INVALID_STATUS",
            f"status 非法：{status or '（空）'}；允许：{' / '.join(STATUSES)}",
            stage="schema",
            allowed=list(STATUSES),
        )
    provenance = normalize_provenance(item.get("provenance"))
    if content is not None and require_located:
        located = locate_evidence(content, evidence)
        if not located["located"]:
            raise ExtractionError(
                "EVIDENCE_NOT_LOCATED",
                (
                    f"evidence 在资料 {source_doc['file_id']} 正文中无法定位，拒收："
                    f"{evidence[:40]}{'…' if len(evidence) > 40 else ''}"
                ),
                stage="evidence",
                file_id=source_doc["file_id"],
                evidence=evidence,
            )
        if source_doc.get("line_start") is None:
            source_doc["line_start"] = located["line_start"]
        if source_doc.get("line_end") is None:
            source_doc["line_end"] = located["line_end"]
    result = {
        "extract_id": extract_id,
        "category": category,
        "source_doc": source_doc,
        "evidence": evidence,
        "payload": payload,
        "provenance": provenance,
        "status": status,
    }
    if isinstance(item.get(SCORING_FIELD), dict):
        result[SCORING_FIELD] = dict(item[SCORING_FIELD])
    return result


__all__ = [
    "ALLOWED_TOP_KEYS",
    "BASE_CATEGORIES",
    "BASE_PAYLOAD_SCHEMAS",
    "EXTRACT_ID_RE",
    "ExtractionError",
    "ExtractionSpecError",
    "FILE_ID_RE",
    "SCORING_FIELD",
    "SKELETON_FIELDS",
    "SPEC_FILE",
    "STATUSES",
    "category_names",
    "default_spec",
    "load_spec",
    "locate_evidence",
    "normalize_evidence",
    "normalize_provenance",
    "parse_source_doc",
    "payload_schemas",
    "schema_payload",
    "source_file_id",
    "spec_path",
    "validate_extract",
    "validate_payload",
    "validate_spec",
    "validate_spec_file",
]
