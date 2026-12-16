"""PDF 解析适配器测试：文本、双栏顺序、扫描件和损坏文件。"""

from io import BytesIO

import pymupdf
import pytest
from PIL import Image

from app.services.parsing import DocumentParseError, parse_document


def _make_pdf() -> bytes:
    document = pymupdf.open()
    page = document.new_page(width=595, height=842)
    page.insert_textbox(
        pymupdf.Rect(40, 80, 270, 160),
        "LEFT COLUMN\nJava backend experience",
        fontsize=11,
    )
    page.insert_textbox(
        pymupdf.Rect(320, 80, 560, 160),
        "RIGHT COLUMN\nSpring Boot skills",
        fontsize=11,
    )
    content = document.tobytes()
    document.close()
    return content


def test_pdf_text_blocks_preserve_page_and_column_order() -> None:
    parsed = parse_document("resume.pdf", _make_pdf())

    assert parsed.document_id.startswith("DOC-")
    assert parsed.mime_type == "application/pdf"
    assert parsed.blocks
    assert all(block.page_no == 1 for block in parsed.blocks)
    assert all(
        block.char_start is not None
        and block.char_end is not None
        and block.char_end > block.char_start
        for block in parsed.blocks
    )
    text = "\n".join(block.text for block in parsed.blocks)
    assert "LEFT COLUMN" in text
    assert "RIGHT COLUMN" in text
    assert text.index("LEFT COLUMN") < text.index("RIGHT COLUMN")


def test_pdf_scanned_without_text_is_rejected() -> None:
    image_buffer = BytesIO()
    Image.new("RGB", (64, 64), "white").save(image_buffer, format="PNG")

    document = pymupdf.open()
    page = document.new_page(width=200, height=200)
    page.insert_image(page.rect, stream=image_buffer.getvalue())
    content = document.tobytes()
    document.close()

    with pytest.raises(DocumentParseError) as exc_info:
        parse_document("scanned.pdf", content)
    assert exc_info.value.code == "unsupported_scanned_pdf"


def test_pdf_corrupted_file_returns_corrupted_file_error() -> None:
    with pytest.raises(DocumentParseError) as exc_info:
        parse_document("broken.pdf", b"%PDF-1.4\nthis is not a valid pdf")
    assert exc_info.value.code in {"corrupted_file", "pdf_text_extraction_failed"}
