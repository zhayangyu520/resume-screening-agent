"""Markdown 解析适配器：保留标题、列表、代码块和表格结构。

职责：按 UTF-8 解码 Markdown，识别代码块/表格/标题/列表/段落并输出 ParsedDocument。
上游调用方：parsing.factory。下游依赖：Markdown 库、正则和 base 文本块工具。
"""

from __future__ import annotations

import re

import markdown as markdown_lib  # type: ignore[import-untyped]

from app.schemas.contracts import DocumentBlock, ParsedDocument, ParsedTable

from .base import DocumentAdapter, DocumentParseError, append_block

HEADING_PATTERN = re.compile(r"^\s{0,3}(#{1,6})\s+(.+?)\s*#*\s*$")
LIST_PATTERN = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+(.+)$")
TABLE_SEPARATOR_PATTERN = re.compile(r"^:?-{3,}:?$")


def _strip_table_edges(line: str) -> str:
    """去除 Markdown 表格行首尾的竖线。

    参数：- line：表格行。返回：str。
    【被谁调用】：_split_table_row。 【调用了谁】：str.strip。
    """
    striped = line.strip()
    if striped.startswith("|"):
        striped = striped[1:]
    if striped.endswith("|"):
        striped = striped[:-1]
    return striped


def _split_table_row(line: str) -> list[str]:
    """按竖线切分 Markdown 表格行并清理单元格空白。

    参数：- line：表格行。返回：list[str]。
    【被谁调用】：_is_table_separator、MarkdownDocumentAdapter.parse。 【调用了谁】：
    _strip_table_edges。
    """
    return [" ".join(cell.split()) for cell in _strip_table_edges(line).split("|")]


def _is_table_separator(line: str) -> bool:
    """判断一行是否是 Markdown 表格分隔线。

    参数：- line：当前行。返回：bool。
    【被谁调用】：MarkdownDocumentAdapter.parse。 【调用了谁】：_split_table_row、
    TABLE_SEPARATOR_PATTERN。
    """
    cells = _split_table_row(line)
    return len(cells) >= 2 and all(TABLE_SEPARATOR_PATTERN.fullmatch(cell) for cell in cells)


class MarkdownDocumentAdapter(DocumentAdapter):
    """Markdown 文档解析适配器。

    职责：解析块级 Markdown 结构并输出 ParsedDocument，不执行 HTML 渲染。
    上游调用方：parsing.factory。下游依赖：markdown、正则和 base 工具。
    """

    mime_type = "text/markdown"

    def parse(self, file_name: str, content: bytes, *, document_id: str) -> ParsedDocument:
        """解析 Markdown 字节并输出块和表格。

        参数：- file_name：安全文件名；- content：Markdown 字节；- document_id：稳定编号。返回：
        ParsedDocument。
        【被谁调用】：parse_document。 【调用了谁】：decode、markdown、_split_table_row、
        append_block。
        """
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

        # 先验证 Markdown 库可处理该文本，再自行按块解析，保留可定位的段落/表格结构。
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
            """把连续普通文本行合并为一个段落块。

            参数：无。返回：None；更新闭包中的 cursor/block_no。
            【被谁调用】：MarkdownDocumentAdapter.parse。 【调用了谁】：append_block。
            """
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
                # 未闭合代码围栏不静默丢失内容，保留 warning 并继续处理已有代码块。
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
