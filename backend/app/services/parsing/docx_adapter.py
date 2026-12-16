"""DOCX 解析适配器：使用 python-docx 提取段落和表格。"""

from __future__ import annotations

from io import BytesIO
from zipfile import BadZipFile

from docx import Document as DocxDocument
from docx.opc.exceptions import PackageNotFoundError
from docx.oxml.table import CT_Tbl
from docx.oxml.text.paragraph import CT_P
from docx.table import Table
from docx.text.paragraph import Paragraph

from app.schemas.contracts import DocumentBlock, ParsedDocument, ParsedTable

from .base import DocumentAdapter, DocumentParseError, append_block, normalize_text


def _iter_document_blocks(document):
    """按正文顺序遍历段落和表格。"""

    for child in document.element.body.iterchildren():
        if isinstance(child, CT_P):
            yield Paragraph(child, document)
        elif isinstance(child, CT_Tbl):
            yield Table(child, document)


class DocxDocumentAdapter(DocumentAdapter):
    """DOCX 文档解析适配器。"""

    mime_type = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"

    def parse(self, file_name: str, content: bytes, *, document_id: str) -> ParsedDocument:
        try:
            document = DocxDocument(BytesIO(content))
        except (PackageNotFoundError, BadZipFile, KeyError, ValueError) as exc:
            raise DocumentParseError("corrupted_file", "DOCX 文件损坏或格式无效") from exc
        except Exception as exc:
            raise DocumentParseError("docx_parse_failed", "DOCX 文件解析失败") from exc

        blocks: list[DocumentBlock] = []
        tables: list[ParsedTable] = []
        cursor = 0
        paragraph_no = 0
        try:
            for item in _iter_document_blocks(document):
                if isinstance(item, Paragraph):
                    text = normalize_text(item.text)
                    if not text:
                        continue
                    paragraph_no += 1
                    cursor = append_block(
                        blocks,
                        "paragraph",
                        text,
                        paragraph_no=paragraph_no,
                        cursor=cursor,
                    )
                elif isinstance(item, Table):
                    rows = [[normalize_text(cell.text) for cell in row.cells] for row in item.rows]
                    rows = [row for row in rows if any(row)]
                    if rows:
                        tables.append(ParsedTable(page_no=None, rows=rows))
        except DocumentParseError:
            raise
        except Exception as exc:
            raise DocumentParseError("docx_parse_failed", "DOCX 文档内容解析失败") from exc

        if not blocks and not tables:
            raise DocumentParseError("empty_document", "DOCX 文件没有可解析内容")

        return ParsedDocument(
            document_id=document_id,
            file_name=file_name,
            mime_type=self.mime_type,
            blocks=blocks,
            tables=tables,
            warnings=[],
        )
