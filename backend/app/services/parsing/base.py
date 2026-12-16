"""文档解析公共接口、错误类型和文本块辅助工具。"""

from __future__ import annotations

from abc import ABC, abstractmethod
from hashlib import sha256

from app.schemas.contracts import DocumentBlock, ParsedDocument

MAX_PARSE_BYTES = 20 * 1024 * 1024
ERROR_STATUS_CODES: dict[str, int] = {
    "unsupported_file_type": 415,
    "file_too_large": 413,
    "empty_document": 400,
    "corrupted_file": 422,
    "unsupported_scanned_pdf": 422,
    "pdf_text_extraction_failed": 422,
    "docx_parse_failed": 422,
    "markdown_decode_failed": 422,
}


class DocumentParseError(Exception):
    """文档解析业务异常，包含稳定错误码和用户可读说明。"""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = ERROR_STATUS_CODES.get(code, 422)


class DocumentAdapter(ABC):
    """文档格式适配器统一接口。"""

    mime_type: str

    @abstractmethod
    def parse(self, file_name: str, content: bytes, *, document_id: str) -> ParsedDocument:
        """把指定格式的字节内容转换成 ParsedDocument。"""


def normalize_text(text: str) -> str:
    """规范换行、空白和段内空格，同时保留段落分隔。"""

    normalized = text.replace("\r\n", "\n").replace("\r", "\n").replace("\u00a0", " ")
    lines = [" ".join(line.split()) for line in normalized.split("\n")]
    return "\n".join(line for line in lines if line).strip()


def append_block(
    blocks: list[DocumentBlock],
    block_type: str,
    text: str,
    *,
    cursor: int,
    page_no: int | None = None,
    paragraph_no: int | None = None,
) -> int:
    """追加一个非空文本块，并返回下一个字符起点。"""

    cleaned = normalize_text(text)
    if not cleaned:
        return cursor
    start = cursor
    end = start + len(cleaned)
    blocks.append(
        DocumentBlock(
            block_type=block_type,
            text=cleaned,
            page_no=page_no,
            paragraph_no=paragraph_no,
            char_start=start,
            char_end=end,
        )
    )
    return end + 2


def document_id_from_content(content: bytes) -> str:
    """使用内容 SHA256 生成稳定业务文档编号，不依赖数据库自增 ID。"""

    return f"DOC-{sha256(content).hexdigest()[:12].upper()}"
