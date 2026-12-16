"""Markdown 解析适配器：保留标题、段落、列表和表格结构。"""

from __future__ import annotations

import re

import markdown as markdown_lib  # type: ignore[import-untyped]

from app.schemas.contracts import DocumentBlock, ParsedDocument, ParsedTable

from .base import DocumentAdapter, DocumentParseError, append_block

HEADING_PATTERN = re.compile(r"^\s{0,3}(#{1,6})\s+(.+?)\s*#*\s*$")
LIST_PATTERN = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+(.+)$")
TABLE_SEPARATOR_PATTERN = re.compile(r"^:?-{3,}:?$")


def _strip_table_edges(line: str) -> str:
    striped = line.strip()
    if striped.startswith("|"):
        striped = striped[1:]
    if striped.endswith("|"):
        striped = striped[:-1]
    return striped


def _split_table_row(line: str) -> list[str]:
    return [" ".join(cell.split()) for cell in _strip_table_edges(line).split("|")]


def _is_table_separator(line: str) -> bool:
    cells = _split_table_row(line)
    return len(cells) >= 2 and all(TABLE_SEPARATOR_PATTERN.fullmatch(cell) for cell in cells)


class MarkdownDocumentAdapter(DocumentAdapter):
    """Markdown 文档解析适配器。"""

    mime_type = "text/markdown"

    def parse(self, file_name: str, content: bytes, *, document_id: str) -> ParsedDocument:
        try:
            text = content.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise DocumentParseError(
                "markdown_decode_failed", "Markdown 文件必须使用 UTF-8 编码"
            ) from exc
        if "\x00" in text:
            raise DocumentParseError("markdown_decode_failed", "Markdown 文件包含非法二进制内容")
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        if not text.strip():
            raise DocumentParseError("empty_document", "Markdown 文件内容为空")

        try:
            markdown_lib.markdown(text, extensions=["tables"])
        except Exception as exc:
            raise DocumentParseError("markdown_decode_failed", "Markdown 文档转换失败") from exc

        blocks: list[DocumentBlock] = []
        tables: list[ParsedTable] = []
        warnings: list[str] = []
        lines = text.split("\n")
        paragraph_lines: list[str] = []
        cursor = 0
        block_no = 0

        def flush_paragraph() -> None:
            nonlocal cursor, block_no
            if not paragraph_lines:
                return
            paragraph = " ".join(line.strip() for line in paragraph_lines if line.strip())
            paragraph_lines.clear()
            if paragraph:
                block_no += 1
                cursor = append_block(
                    blocks, "paragraph", paragraph, paragraph_no=block_no, cursor=cursor
                )

        i = 0
        while i < len(lines):
            line = lines[i]
            stripped = line.strip()

            if not stripped:
                flush_paragraph()
                i += 1
                continue

            if stripped.startswith("```"):
                flush_paragraph()
                i += 1
                code_lines = []
                while i < len(lines) and not lines[i].strip().startswith("```"):
                    code_lines.append(lines[i])
                    i += 1
                if i >= len(lines):
                    warnings.append("markdown_unclosed_code_fence")
                else:
                    i += 1
                block_no += 1
                cursor = append_block(
                    blocks,
                    "code",
                    "\n".join(code_lines),
                    paragraph_no=block_no,
                    cursor=cursor,
                )
                continue

            if "|" in line and i + 1 < len(lines) and _is_table_separator(lines[i + 1]):
                flush_paragraph()
                rows = [_split_table_row(line)]
                i += 2
                while i < len(lines) and lines[i].strip() and "|" in lines[i]:
                    rows.append(_split_table_row(lines[i]))
                    i += 1
                rows = [row for row in rows if any(cell for cell in row)]
                if rows:
                    tables.append(ParsedTable(page_no=None, rows=rows))
                continue

            heading = HEADING_PATTERN.match(line)
            if heading:
                flush_paragraph()
                block_no += 1
                cursor = append_block(
                    blocks,
                    "heading",
                    heading.group(2),
                    paragraph_no=block_no,
                    cursor=cursor,
                )
                i += 1
                continue

            list_item = LIST_PATTERN.match(line)
            if list_item:
                flush_paragraph()
                block_no += 1
                cursor = append_block(
                    blocks,
                    "list_item",
                    list_item.group(1),
                    paragraph_no=block_no,
                    cursor=cursor,
                )
                i += 1
                continue

            paragraph_lines.append(line)
            i += 1

        flush_paragraph()
        if not blocks and not tables:
            raise DocumentParseError("empty_document", "Markdown 文件没有可解析内容")

        return ParsedDocument(
            document_id=document_id,
            file_name=file_name,
            mime_type=self.mime_type,
            blocks=blocks,
            tables=tables,
            warnings=warnings,
        )
