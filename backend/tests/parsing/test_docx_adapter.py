"""DOCX 解析适配器测试：段落、表格和损坏文件。"""

from io import BytesIO

import pytest
from docx import Document as DocxDocument

from app.services.parsing import DocumentParseError, parse_document


def _make_docx() -> bytes:
    document = DocxDocument()
    document.add_paragraph("候选人简历")
    document.add_paragraph("使用 Java 和 Spring Boot 开发项目")
    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "技能"
    table.cell(0, 1).text = "年限"
    table.cell(1, 0).text = "Java"
    table.cell(1, 1).text = "3 年"
    document.add_paragraph("教育经历：本科")
    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def test_docx_paragraphs_and_tables_are_extracted() -> None:
    parsed = parse_document("resume.docx", _make_docx())

    assert (
        parsed.mime_type
        == "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    )
    assert [block.text for block in parsed.blocks] == [
        "候选人简历",
        "使用 Java 和 Spring Boot 开发项目",
        "教育经历：本科",
    ]
    assert parsed.tables
    assert parsed.tables[0].rows == [["技能", "年限"], ["Java", "3 年"]]
    assert parsed.blocks[0].char_start == 0
    assert parsed.blocks[0].char_end == len("候选人简历")


def test_corrupted_docx_returns_corrupted_file_error() -> None:
    with pytest.raises(DocumentParseError) as exc_info:
        parse_document("broken.docx", b"not a zip file")
    assert exc_info.value.code in {"corrupted_file", "docx_parse_failed"}
