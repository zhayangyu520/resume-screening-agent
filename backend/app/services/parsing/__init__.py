"""统一文档解析包：对 PDF、DOCX、Markdown 输出 ParsedDocument。"""

from .base import DocumentAdapter, DocumentParseError
from .factory import get_adapter, parse_document

__all__ = ["DocumentAdapter", "DocumentParseError", "get_adapter", "parse_document"]
