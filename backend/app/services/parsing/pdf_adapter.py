"""PDF 解析适配器：PyMuPDF 提取文本与版面，pdfplumber 提取表格。"""

from __future__ import annotations

from io import BytesIO

import pdfplumber
import pymupdf

from app.schemas.contracts import DocumentBlock, ParsedDocument, ParsedTable

from .base import DocumentAdapter, DocumentParseError, append_block, normalize_text


def _order_page_blocks(
    blocks: list[tuple[float, float, float, float, str]],
    page_width: float,
) -> list[tuple[float, float, float, float, str]]:
    """按单栏或双栏阅读顺序排列同一页的文本块。"""

    if len(blocks) <= 1:
        return blocks

    full_width: list[tuple[float, float, float, float, str]] = []
    narrow: list[tuple[float, float, float, float, str]] = []
    for block in blocks:
        width = block[2] - block[0]
        if width >= page_width * 0.55:
            full_width.append(block)
        else:
            narrow.append(block)

    midpoint = page_width / 2
    left = [block for block in narrow if (block[0] + block[2]) / 2 < midpoint]
    right = [block for block in narrow if (block[0] + block[2]) / 2 >= midpoint]
    separated = (
        bool(left)
        and bool(right)
        and max(block[2] for block in left) <= min(block[0] for block in right) + 20
    )

    def vertical_key(block: tuple[float, float, float, float, str]) -> tuple[float, float]:
        return (round(block[1], 1), round(block[0], 1))

    if separated and (len(left) >= 1 and len(right) >= 1):
        return (
            sorted(full_width, key=vertical_key)
            + sorted(left, key=vertical_key)
            + sorted(right, key=vertical_key)
        )
    return sorted(blocks, key=vertical_key)


def _normalize_cell(value: object) -> str:
    """把 pdfplumber 单元格规范为单行文本。"""

    return " ".join(str(value or "").split())


class PdfDocumentAdapter(DocumentAdapter):
    """PDF 文档解析适配器。"""

    mime_type = "application/pdf"

    def parse(self, file_name: str, content: bytes, *, document_id: str) -> ParsedDocument:
        try:
            document = pymupdf.open(stream=content, filetype="pdf")
            needs_pass = document.needs_pass
            page_count = document.page_count
        except Exception as exc:
            raise DocumentParseError("corrupted_file", "PDF 文件损坏或无法打开") from exc

        if needs_pass:
            document.close()
            raise DocumentParseError("pdf_text_extraction_failed", "PDF 已加密，无法解析文本")
        if page_count == 0:
            document.close()
            raise DocumentParseError("corrupted_file", "PDF 文件没有可用页面")

        blocks: list[DocumentBlock] = []
        cursor = 0
        image_count = 0
        try:
            for page_index in range(1, page_count + 1):
                page = document.load_page(page_index - 1)
                image_count += len(page.get_images(full=True))
                raw_blocks = []
                for raw in page.get_text("blocks", sort=False):
                    if len(raw) < 7 or raw[6] != 0:
                        continue
                    x0, y0, x1, y1 = (float(raw[0]), float(raw[1]), float(raw[2]), float(raw[3]))
                    text = normalize_text(str(raw[4]))
                    if text:
                        raw_blocks.append((x0, y0, x1, y1, text))
                ordered = _order_page_blocks(raw_blocks, float(page.rect.width))
                for paragraph_no, (_, _, _, _, text) in enumerate(ordered, start=1):
                    cursor = append_block(
                        blocks,
                        "paragraph",
                        text,
                        page_no=page_index,
                        paragraph_no=paragraph_no,
                        cursor=cursor,
                    )
        except Exception as exc:
            raise DocumentParseError("pdf_text_extraction_failed", "PDF 文本提取失败") from exc
        finally:
            document.close()

        if not blocks:
            if image_count > 0:
                raise DocumentParseError(
                    "unsupported_scanned_pdf",
                    "PDF 可能是扫描件，当前版本不支持 OCR",
                )
            raise DocumentParseError("pdf_text_extraction_failed", "PDF 中没有可提取的文本")

        tables: list[ParsedTable] = []
        warnings: list[str] = []
        try:
            with pdfplumber.open(BytesIO(content)) as pdf:
                for page_index, page in enumerate(pdf.pages, start=1):
                    try:
                        raw_tables = page.extract_tables() or []
                    except Exception:
                        warnings.append(f"pdf_table_extraction_failed_page_{page_index}")
                        continue
                    for raw_table in raw_tables:
                        rows = [[_normalize_cell(cell) for cell in row] for row in raw_table]
                        rows = [row for row in rows if any(row)]
                        if rows:
                            tables.append(ParsedTable(page_no=page_index, rows=rows))
        except Exception:
            warnings.append("pdf_table_extraction_failed")

        return ParsedDocument(
            document_id=document_id,
            file_name=file_name,
            mime_type=self.mime_type,
            blocks=blocks,
            tables=tables,
            warnings=warnings,
        )
