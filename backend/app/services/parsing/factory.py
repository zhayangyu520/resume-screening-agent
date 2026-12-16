"""文档解析工厂：按文件扩展名选择适配器并执行统一校验。"""

from __future__ import annotations

from pathlib import Path

from app.schemas.contracts import ParsedDocument

from .base import (
    MAX_PARSE_BYTES,
    DocumentAdapter,
    DocumentParseError,
    document_id_from_content,
)
from .docx_adapter import DocxDocumentAdapter
from .markdown_adapter import MarkdownDocumentAdapter
from .pdf_adapter import PdfDocumentAdapter

_ADAPTERS: dict[str, type[DocumentAdapter]] = {
    ".pdf": PdfDocumentAdapter,
    ".docx": DocxDocumentAdapter,
    ".md": MarkdownDocumentAdapter,
    ".markdown": MarkdownDocumentAdapter,
}


def get_adapter(file_name: str) -> DocumentAdapter:
    """根据扩展名返回适配器；未知扩展名返回 unsupported_file_type。"""

    suffix = Path(file_name).suffix.lower()
    adapter_cls = _ADAPTERS.get(suffix)
    if adapter_cls is None:
        raise DocumentParseError("unsupported_file_type", "仅支持 PDF、DOCX、Markdown 文件")
    return adapter_cls()


def parse_document(
    file_name: str,
    content: bytes,
    *,
    document_id: str | None = None,
) -> ParsedDocument:
    """统一入口：校验空文件、大小和格式，并调用对应适配器。"""

    if not content:
        raise DocumentParseError("empty_document", "文件内容为空")
    if len(content) > MAX_PARSE_BYTES:
        raise DocumentParseError("file_too_large", "文件超过 20 MB 限制")

    adapter = get_adapter(file_name)
    safe_file_name = Path(file_name).name or "unnamed"
    resolved_id = document_id or document_id_from_content(content)
    return adapter.parse(safe_file_name, content, document_id=resolved_id)
