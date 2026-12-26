"""文档解析工厂：按扩展名选择适配器并执行统一校验。

职责：限制空文件和 20MB 大小，拒绝未知类型，生成稳定文档编号并委派解析。
上游调用方：screening_runner、上传后解析流程。下游依赖：base 接口和 PDF/DOCX/Markdown 适配器。
"""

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
    """按文件扩展名返回对应解析适配器。

    参数：- file_name：文件名。返回：DocumentAdapter。
    【被谁调用】：parse_document。 【调用了谁】：Path.suffix、_ADAPTERS。
    """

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
    """统一解析入口：校验空文件/大小/扩展名并调用适配器。

    参数：- file_name：文件名；- content：原始字节；- document_id：可选编号。
    返回：ParsedDocument。
    【被谁调用】：screening_runner、解析测试。 【调用了谁】：MAX_PARSE_BYTES、get_adapter、
    document_id_from_content。
    """

    if not content:
        raise DocumentParseError("empty_document", "文件内容为空")
    if len(content) > MAX_PARSE_BYTES:
        raise DocumentParseError("file_too_large", "文件超过 20 MB 限制")

    # 只用安全的 basename 传给适配器，避免用户文件名带路径影响解析和日志。
    adapter = get_adapter(file_name)
    safe_file_name = Path(file_name).name or "unnamed"
    resolved_id = document_id or document_id_from_content(content)
    return adapter.parse(safe_file_name, content, document_id=resolved_id)
