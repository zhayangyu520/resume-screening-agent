"""文档解析公共接口、错误类型和文本块辅助工具。

职责：定义解析错误、适配器抽象和统一文本块布局，保证不同格式输出同一 ParsedDocument 结构。
上游调用方：parsing.factory、各格式适配器、screening_runner。
下游依赖：contracts.DocumentBlock/ParsedDocument、hashlib。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from hashlib import sha256

from app.schemas.contracts import DocumentBlock, ParsedDocument

# 与上传服务保持同一 20MB 上限，防止绕过上传层后直接大文件解析。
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
    """文档解析业务异常，包含稳定错误码和用户可读说明。

    职责：将格式/空文件/损坏文件等错误映射为 HTTP 状态码。
    上游调用方：适配器与 factory 抛出，路由/任务层转换。下游依赖：Exception、ERROR_STATUS_CODES。
    """

    def __init__(self, code: str, message: str) -> None:
        """创建解析错误。

        参数：- code：稳定错误码；- message：安全错误说明。返回：None。
        【被谁调用】：解析适配器。 【调用了谁】：Exception.__init__、ERROR_STATUS_CODES。
        """
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = ERROR_STATUS_CODES.get(code, 422)


class DocumentAdapter(ABC):
    """文档格式适配器统一接口。

    职责：规定所有 PDF/DOCX/Markdown 适配器提供统一 parse 方法。
    上游调用方：parsing.factory 和多态调用。下游依赖：ABC、ParsedDocument。
    """

    mime_type: str

    @abstractmethod
    def parse(self, file_name: str, content: bytes, *, document_id: str) -> ParsedDocument:
        """把指定格式字节解析为 ParsedDocument。

        参数：- file_name：安全文件名；- content：原始字节；- document_id：稳定文档编号。
        返回：ParsedDocument。
        【被谁调用】：parse_document。 【调用了谁】：具体适配器实现。
        """


def normalize_text(text: str) -> str:
    """规范换行、空白和段内空格，同时保留段落分隔。

    参数：- text：原始文本。返回：str：统一空白后的文本。
    【被谁调用】：append_block 和各适配器。 【调用了谁】：replace、split、join。
    """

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
    """追加一个非空文本块并返回下一个字符起点。

    参数：- blocks：结果块列表；- block_type/text；- cursor/page_no/paragraph_no：位置上下文。
    返回：int：更新后的游标。
    【被谁调用】：PDF/DOCX/Markdown 适配器。 【调用了谁】：normalize_text、DocumentBlock。
    """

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
    # 为下一块保留两个字符的分隔偏移，使字符区间与后续重建/引用定位保持一致。
    return end + 2


def document_id_from_content(content: bytes) -> str:
    """使用内容 SHA256 生成稳定文档编号。

    参数：- content：原始字节。返回：str：DOC-12 位大写十六进制。
    【被谁调用】：parse_document。 【调用了谁】：sha256。
    """

    return f"DOC-{sha256(content).hexdigest()[:12].upper()}"
