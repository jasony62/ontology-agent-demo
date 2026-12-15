"""资料格式嗅探与双轨转换（#622）。

- inline 轨（txt / md / sql / json）：raw 即产物，不转不改；
- convert 轨（docx / html / xlsx / csv / pdf）：转 Markdown。

不引入 markitdown：Office/HTML 用 mammoth / markdownify / openpyxl，
PDF 默认 pypdfium2，可通过配置项降级到 pypdf。pptx 一期非目标，直接拒收。
"""

from __future__ import annotations

import csv
import io
import json
import os
import re
from pathlib import Path
from typing import Any

# 扩展名 → 规范化格式名。只认白名单，其它扩展名一律 INVALID_ARGUMENT。
EXT_FORMATS: dict[str, str] = {
    ".txt": "txt",
    ".md": "md",
    ".markdown": "md",
    ".sql": "sql",
    ".json": "json",
    ".docx": "docx",
    ".html": "html",
    ".htm": "html",
    ".xlsx": "xlsx",
    ".csv": "csv",
    ".pdf": "pdf",
}

INLINE_FORMATS = ("txt", "md", "sql", "json")
CONVERT_FORMATS = ("docx", "html", "xlsx", "csv", "pdf")
SUPPORTED_FORMATS = INLINE_FORMATS + CONVERT_FORMATS

# 二进制容器格式的 magic bytes 前缀（扩展名与内容必须相容）。
_ZIP_MAGIC = b"PK\x03\x04"
_PDF_MAGIC = b"%PDF-"


class TransferError(ValueError):
    """转换失败，带失败环节定位。"""

    def __init__(self, message: str, *, stage: str = "convert"):
        super().__init__(message)
        self.stage = stage


def max_upload_bytes() -> int:
    """单文件大小上限（字节）；可用 `ONTOLOGY_MATERIALS_MAX_BYTES` 配置。"""
    raw = os.environ.get("ONTOLOGY_MATERIALS_MAX_BYTES", "").strip()
    if raw:
        try:
            value = int(raw)
            if value > 0:
                return value
        except ValueError:
            pass
    return 20 * 1024 * 1024


def _decode_text(data: bytes, *, stage: str = "decode") -> str:
    """按 UTF-8 / UTF-8 BOM 解码纯文本；失败时退回 gb18030（中文 CSV 常见）。"""
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            return data.decode("gb18030")
        except UnicodeDecodeError as exc:
            raise TransferError(f"文本无法按 UTF-8 / GB18030 解码：{exc}", stage=stage) from exc


def _looks_html(data: bytes) -> bool:
    head = data[:1024].lstrip().lower()
    return head.startswith(b"<!doctype html") or head.startswith(b"<html") or b"<body" in head


def sniff_format(filename: str, data: bytes) -> str:
    """扩展名 + magic bytes 联合识别格式；白名单外 / 损坏内容结构化拒收。

    返回规范化格式名（txt / md / sql / json / docx / html / xlsx / csv / pdf）。
    """
    if not data:
        raise TransferError("文件为空，无法登记为资料。", stage="sniff")
    suffix = Path(str(filename or "")).suffix.lower()
    fmt = EXT_FORMATS.get(suffix)
    if not fmt:
        raise TransferError(
            f"不支持的文件格式 {suffix or '（无扩展名）'}；资料白名单只接受 "
            f"{' / '.join(SUPPORTED_FORMATS)}。",
            stage="sniff",
        )
    if fmt == "docx":
        if not data.startswith(_ZIP_MAGIC):
            raise TransferError("docx 文件缺少 ZIP 容器签名（magic bytes 不匹配）。", stage="sniff")
        import zipfile

        try:
            with zipfile.ZipFile(io.BytesIO(data)) as zf:
                names = set(zf.namelist())
        except Exception as exc:  # noqa: BLE001
            raise TransferError(f"docx 不是有效的 ZIP 容器：{exc}", stage="sniff") from exc
        if "word/document.xml" not in names:
            raise TransferError("docx 缺少 word/document.xml，不是有效的 Word 文档。", stage="sniff")
    elif fmt == "xlsx":
        if not data.startswith(_ZIP_MAGIC):
            raise TransferError("xlsx 文件缺少 ZIP 容器签名（magic bytes 不匹配）。", stage="sniff")
        import zipfile

        try:
            with zipfile.ZipFile(io.BytesIO(data)) as zf:
                names = set(zf.namelist())
        except Exception as exc:  # noqa: BLE001
            raise TransferError(f"xlsx 不是有效的 ZIP 容器：{exc}", stage="sniff") from exc
        if "xl/workbook.xml" not in names:
            raise TransferError("xlsx 缺少 xl/workbook.xml，不是有效的工作簿。", stage="sniff")
    elif fmt == "pdf":
        if not data.startswith(_PDF_MAGIC):
            raise TransferError("pdf 文件缺少 %PDF- 签名（magic bytes 不匹配）。", stage="sniff")
    elif fmt == "html":
        text = _decode_text(data, stage="sniff")
        if not text.strip():
            raise TransferError("html 文件内容为空。", stage="sniff")
        if not _looks_html(data) and "<" not in text:
            raise TransferError("html 文件既没有 HTML 结构也没有标签。", stage="sniff")
    elif fmt in INLINE_FORMATS:
        text = _decode_text(data, stage="sniff")
        if not text.strip():
            raise TransferError(f"{fmt} 文件内容为空。", stage="sniff")
        if fmt == "json":
            try:
                json.loads(text)
            except ValueError as exc:
                raise TransferError(f"json 文件无法解析：{exc}", stage="sniff") from exc
    return fmt


def _md_escape_cell(value: Any) -> str:
    text = "" if value is None else str(value)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("|", "\\|").replace("\n", "<br>")
    return text.strip()


def _rows_to_markdown(rows: list[list[Any]]) -> str:
    rows = [row for row in rows if any(str(cell or "").strip() for cell in row)]
    if not rows:
        return ""
    width = max(len(row) for row in rows)
    normalized = [list(row) + [""] * (width - len(row)) for row in rows]
    header = normalized[0]
    lines = [
        "| " + " | ".join(_md_escape_cell(cell) for cell in header) + " |",
        "| " + " | ".join("---" for _ in range(width)) + " |",
    ]
    for row in normalized[1:]:
        lines.append("| " + " | ".join(_md_escape_cell(cell) for cell in row) + " |")
    return "\n".join(lines)


def _convert_docx(data: bytes) -> str:
    try:
        import mammoth
    except Exception as exc:  # noqa: BLE001
        raise TransferError(f"docx 转换依赖不可用：{exc}", stage="docx") from exc
    try:
        result = mammoth.convert_to_markdown(io.BytesIO(data))
    except Exception as exc:  # noqa: BLE001
        raise TransferError(f"docx 转换失败：{exc}", stage="docx") from exc
    text = str(getattr(result, "value", result) or "").strip()
    return text + ("\n" if text else "")


def _convert_html(data: bytes) -> str:
    try:
        from bs4 import BeautifulSoup
        from markdownify import markdownify as md
    except Exception as exc:  # noqa: BLE001
        raise TransferError(f"html 转换依赖不可用：{exc}", stage="html") from exc
    try:
        html = _decode_text(data, stage="html")
        soup = BeautifulSoup(html, "html.parser")
        for tag in soup(["script", "style", "noscript"]):
            tag.decompose()
        text = md(str(soup), heading_style="ATX").strip()
    except TransferError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise TransferError(f"html 转换失败：{exc}", stage="html") from exc
    return text + ("\n" if text else "")


def _convert_xlsx(data: bytes) -> str:
    try:
        import openpyxl
    except Exception as exc:  # noqa: BLE001
        raise TransferError(f"xlsx 转换依赖不可用：{exc}", stage="xlsx") from exc
    try:
        wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as exc:  # noqa: BLE001
        raise TransferError(f"xlsx 工作簿无法打开：{exc}", stage="xlsx") from exc
    chunks: list[str] = []
    try:
        sheets = list(wb.worksheets)
        for sheet in sheets:
            rows = [list(row) for row in sheet.iter_rows(values_only=True)]
            table = _rows_to_markdown(rows)
            if not table:
                continue
            if len(sheets) > 1:
                chunks.append(f"## {sheet.title}\n\n{table}")
            else:
                chunks.append(table)
    except Exception as exc:  # noqa: BLE001
        raise TransferError(f"xlsx 读取工作表失败：{exc}", stage="xlsx") from exc
    finally:
        try:
            wb.close()
        except Exception:  # noqa: BLE001
            pass
    text = "\n\n".join(chunks).strip()
    return text + ("\n" if text else "")


def _convert_csv(data: bytes) -> str:
    try:
        text = _decode_text(data, stage="csv")
        rows = list(csv.reader(io.StringIO(text)))
        table = _rows_to_markdown(rows)
    except TransferError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise TransferError(f"csv 转换失败：{exc}", stage="csv") from exc
    table = table.strip()
    return table + ("\n" if table else "")


def _pdf_backend() -> str:
    """PDF 后端配置：环境变量或 config/domain.json 的 materials.pdf_engine。

    取值 auto（默认，优先 pypdfium2、失败降级 pypdf）/ pypdfium2 / pypdf。
    """
    value = (
        os.environ.get("ONTOLOGY_MATERIALS_PDF_ENGINE")
        or os.environ.get("ONTOLOGY_PDF_BACKEND")
        or ""
    ).strip().lower()
    if value in {"pypdf", "pypdfium2", "auto"}:
        return value
    try:
        import json as _json

        cfg_file = Path(__file__).resolve().parents[1] / "config" / "domain.json"
        if cfg_file.is_file():
            data = _json.loads(cfg_file.read_text(encoding="utf-8"))
            materials_cfg = data.get("materials") if isinstance(data, dict) else None
            if isinstance(materials_cfg, dict):
                item = str(materials_cfg.get("pdf_engine") or "").strip().lower()
                if item in {"pypdf", "pypdfium2", "auto"}:
                    return item
    except Exception:  # noqa: BLE001
        pass
    return "auto"


def _convert_pdf_pypdfium2(data: bytes) -> str:
    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument(data)
    try:
        parts: list[str] = []
        for index in range(len(pdf)):
            page = pdf[index]
            textpage = page.get_textpage()
            try:
                text = textpage.get_text_range() or ""
            finally:
                try:
                    textpage.close()
                except Exception:  # noqa: BLE001
                    pass
                try:
                    page.close()
                except Exception:  # noqa: BLE001
                    pass
            parts.append(text.strip())
        return "\n\n".join(part for part in parts if part)
    finally:
        try:
            pdf.close()
        except Exception:  # noqa: BLE001
            pass


def _convert_pdf_pypdf(data: bytes) -> str:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    parts: list[str] = []
    for page in reader.pages:
        try:
            text = page.extract_text() or ""
        except Exception:  # noqa: BLE001
            text = ""
        parts.append(text.strip())
    return "\n\n".join(part for part in parts if part)


def _convert_pdf(data: bytes) -> str:
    backend = _pdf_backend()
    errors: list[str] = []
    if backend in {"pypdfium2", "auto"}:
        try:
            text = _convert_pdf_pypdfium2(data).strip()
            return text + ("\n" if text else "")
        except Exception as exc:  # noqa: BLE001
            errors.append(f"pypdfium2: {exc}")
            if backend == "pypdfium2":
                # 显式指定 pypdfium2 时不静默降级，但给出明确失败环节。
                raise TransferError(f"pdf 转换失败（pypdfium2）：{exc}", stage="pdf") from exc
    try:
        text = _convert_pdf_pypdf(data).strip()
        return text + ("\n" if text else "")
    except Exception as exc:  # noqa: BLE001
        errors.append(f"pypdf: {exc}")
        raise TransferError("pdf 转换失败：" + "；".join(errors), stage="pdf") from exc


def convert_bytes(fmt: str, data: bytes, filename: str = "") -> str:
    """把 convert 轨原始字节转成 Markdown；失败抛 TransferError（含 stage）。"""
    if fmt == "docx":
        return _convert_docx(data)
    if fmt == "html":
        return _convert_html(data)
    if fmt == "xlsx":
        return _convert_xlsx(data)
    if fmt == "csv":
        return _convert_csv(data)
    if fmt == "pdf":
        return _convert_pdf(data)
    raise TransferError(f"格式 {fmt!r} 不支持转换。", stage="convert")


def decode_inline(fmt: str, data: bytes) -> str:
    """inline 轨原样解码：返回与原件逐字一致的文本（不做 Markdown 改写）。

    与嗅探用的 `_decode_text` 不同：这里不剥 UTF-8 BOM（`utf-8-sig` 会吞掉
    文件首字符，违反「逐字一致」）；仍保留 GB18030 兜底以读中文文本。
    """
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        try:
            return data.decode("gb18030")
        except UnicodeDecodeError as exc:
            raise TransferError(f"文本无法按 UTF-8 / GB18030 解码：{exc}", stage="decode") from exc


def convert_to_markdown(fmt: str, data: bytes, filename: str = "") -> str:
    """统一转换入口（供 store / 测试使用）。"""
    text = convert_bytes(fmt, data, filename)
    if not text.strip():
        raise TransferError(f"{fmt} 转换产物为空（未提取到可读文本）。", stage=fmt)
    return text


__all__ = [
    "CONVERT_FORMATS",
    "EXT_FORMATS",
    "INLINE_FORMATS",
    "SUPPORTED_FORMATS",
    "TransferError",
    "convert_bytes",
    "convert_to_markdown",
    "decode_inline",
    "max_upload_bytes",
    "sniff_format",
]
