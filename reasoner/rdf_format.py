"""RDF 文本格式识别与解析（#405）。

为什么需要它：导入副本统一存成 `source.owl`（`workspaces.SOURCE_FILE`），
扩展名不再代表内容。核心文件解析若继续硬编码 RDF/XML，Turtle 传进来就会
「上传成功、加载 500」。这里按**内容**嗅探格式，扩展名只作提示；解析失败
时再按其余格式兜底，避免把「前缀写法少见」误判成「文件坏了」。

边界：
  - 只承诺 rdflib 本地可解析的子集；JSON-LD 不解析远程 `@context`。
  - 格式名统一用 rdflib 的 `format` 参数值（xml / turtle / nt / n3 / json-ld），
    对外文案与 MIME 见 `FORMATS`。
"""

from __future__ import annotations

import re
from pathlib import Path

from rdflib import Graph

# rdflib format → 对外文案 / MIME / 默认扩展名
FORMATS: dict[str, dict[str, str]] = {
    "xml": {"label": "RDF/XML", "media_type": "application/rdf+xml", "extension": ".owl"},
    "turtle": {"label": "Turtle", "media_type": "text/turtle", "extension": ".ttl"},
    "nt": {"label": "N-Triples", "media_type": "application/n-triples", "extension": ".nt"},
    "n3": {"label": "Notation3", "media_type": "text/n3", "extension": ".n3"},
    "json-ld": {"label": "JSON-LD", "media_type": "application/ld+json", "extension": ".jsonld"},
}

# 上传白名单：扩展名只是提示，真正的判据是内容（见 detect_format）
SUFFIX_FORMATS: dict[str, str] = {
    ".owl": "xml",
    ".rdf": "xml",
    ".xml": "xml",
    ".ttl": "turtle",
    ".nt": "nt",
    ".n3": "n3",
    ".jsonld": "json-ld",
    ".json": "json-ld",
}

SUPPORTED_SUFFIXES: tuple[str, ...] = tuple(SUFFIX_FORMATS)

# 兜底尝试顺序：嗅探失败或猜错时按这个顺序再试
_FALLBACKS: tuple[str, ...] = ("xml", "turtle", "nt", "n3", "json-ld")

# 只有 # 注释，不参与格式判断
_COMMENT_LINE = re.compile(r"^\s*#")


def supported_label() -> str:
    """给用户看的格式清单（错误文案与上传说明共用）。"""
    return " / ".join(SUPPORTED_SUFFIXES)


def _strip_leading_noise(text: str, limit: int = 8192) -> str:
    """去掉 BOM / 空白 / 行注释，只看第一段有意义的文本。"""
    head = text.lstrip("\ufeff \t\r\n")
    lines: list[str] = []
    for line in head.splitlines():
        if _COMMENT_LINE.match(line):
            continue
        lines.append(line)
        if sum(len(item) + 1 for item in lines) >= limit:
            break
    return "\n".join(lines).lstrip()


# N-Triples 的一行：三个 term + 句点。term 覆盖 IRI / 空白节点 / 字面量 / 数字 / 布尔。
_NT_TERM = (
    r'(?:<[^>]*>|_:[A-Za-z][\w-]*|'
    r'"(?:[^"\\]|\\.)*"(?:@[A-Za-z-]+|\^\^<[^>]*>)?|'
    r'[+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?|true|false)'
)
_NT_LINE = re.compile(rf"^\s*{_NT_TERM}\s+{_NT_TERM}\s+{_NT_TERM}\s*\.\s*$")


def _looks_like_ntriples(head: str) -> bool:
    """整段都是「term term term .」→ N-Triples。

    Turtle 也允许这种纯 IRI 写法，所以这不是语法判定，只是把用户声明的
    `.nt` 认回来——否则统一存成 `source.owl` 后 MIME 会被说成 Turtle。
    """
    lines = [line for line in head.splitlines() if line.strip()]
    return bool(lines) and all(_NT_LINE.match(line) for line in lines)


def sniff_format(text: str) -> str | None:
    """按内容判断格式；判断不了返回 None（交给扩展名 / 兜底）。

    只看开头一小段：本体文件通常以声明或前缀开头，全文扫描既慢又没必要。
    """
    if not text or not text.strip():
        return None
    raw_head = text.lstrip("\ufeff \t\r\n")[:8192]
    if raw_head.startswith("<?xml") or "<rdf:RDF" in raw_head or "<RDF" in raw_head:
        return "xml"
    head = _strip_leading_noise(text)
    if not head:
        return None
    if head.startswith(("{", "[")):
        return "json-ld"
    if head.startswith(("@prefix", "@base")):
        return "turtle"
    if re.match(r"(?i)(prefix|base)\b", head):
        return "turtle"
    if _looks_like_ntriples(head):
        return "nt"
    # Turtle 的三元组：<s> <p> ... 或 :s :p ...
    if re.match(r"(?i)(?:<[^>\s]+>|@?[A-Za-z][\w.-]*:[^\s]*|:[\w.-]+)\s+", head):
        return "turtle"
    return None


def detect_format(text: str, filename: str | None = None) -> str:
    """内容优先、扩展名兜底；都判断不了时保持旧的 RDF/XML 默认。"""
    sniffed = sniff_format(text)
    suffix_format = SUFFIX_FORMATS.get(Path(filename or "").suffix.lower())
    # N-Triples / N3 都是 Turtle 的子集，嗅探只能给出 turtle；此时尊重用户
    # 声明的后缀，MIME / 扩展名才不会把 .nt 说成 .ttl。
    if sniffed == "turtle" and suffix_format in ("nt", "n3"):
        return suffix_format
    if sniffed:
        return sniffed
    return suffix_format or "xml"


def looks_like_rdf(data: bytes) -> bool:
    """上传前的内容嗅探：扩展名不认识时，至少别把纯文本当本体收下。"""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return sniff_format(text) is not None


def read_text(path: str | Path) -> str:
    return Path(path).read_text(encoding="utf-8", errors="replace")


def detect_file_format(path: str | Path, filename: str | None = None) -> str:
    return detect_format(read_text(path), filename or Path(path).name)


def parse_graph(
    g: Graph,
    path: str | Path,
    filename: str | None = None,
    *,
    text: str | None = None,
    fmt: str | None = None,
) -> str:
    """把文件解析进 `g`，返回实际使用的 rdflib format。

    先按嗅探结果解析；失败再按其余格式兜底。每个候选都先解析到临时图，
    成功后才并入 `g`——否则一次失败解析可能留下半截三元组，比直接报错更难查。
    """
    text = read_text(path) if text is None else text
    path = Path(path)
    detected = fmt or detect_format(text, filename or path.name)
    public_id = path.resolve().as_uri()
    candidates = [detected, *[item for item in _FALLBACKS if item != detected]]
    errors: list[tuple[str, Exception]] = []
    for candidate in candidates:
        tmp = Graph()
        try:
            tmp.parse(data=text, format=candidate, publicID=public_id)
        except Exception as exc:  # noqa: BLE001 - 逐个格式试，最后统一报错
            errors.append((candidate, exc))
            continue
        for triple in tmp:
            g.add(triple)
        return candidate
    first_fmt, first_exc = errors[0]
    label = FORMATS.get(first_fmt, {}).get("label", first_fmt)
    raise ValueError(
        f"无法解析本体文件 {path.name}（按 {label} 读取失败）：{first_exc}"
    ) from first_exc


def format_meta(fmt: str) -> dict[str, str]:
    """格式的对外元数据；未知格式按 RDF/XML 兜底（不会 500）。"""
    return dict(FORMATS.get(fmt, FORMATS["xml"]))
