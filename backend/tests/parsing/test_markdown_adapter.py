"""Markdown 解析适配器测试：标题、段落、列表、表格与编码错误。"""

import pytest

from app.services.parsing import DocumentParseError, parse_document

MARKDOWN = """# 个人简历

Java 后端开发工程师

- 熟悉 Java
- 熟悉 MySQL

| 技能 | 年限 |
| --- | --- |
| Java | 3 年 |
"""


def test_markdown_structure_is_preserved() -> None:
    parsed = parse_document("resume.md", MARKDOWN.encode("utf-8"))

    assert parsed.mime_type == "text/markdown"
    assert any(
        block.block_type == "heading" and "个人简历" in block.text for block in parsed.blocks
    )
    assert any(
        block.block_type == "paragraph" and "Java 后端开发工程师" in block.text
        for block in parsed.blocks
    )
    assert sum(block.block_type == "list_item" for block in parsed.blocks) == 2
    assert parsed.tables
    assert parsed.tables[0].rows == [["技能", "年限"], ["Java", "3 年"]]
    assert all(
        block.char_start is not None
        and block.char_end is not None
        and block.char_end > block.char_start
        for block in parsed.blocks
    )


def test_markdown_invalid_utf8_returns_decode_error() -> None:
    with pytest.raises(DocumentParseError) as exc_info:
        parse_document("broken.md", b"\xff\xfe")
    assert exc_info.value.code == "markdown_decode_failed"
