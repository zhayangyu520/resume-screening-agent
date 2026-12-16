"""文档解析工厂测试：格式校验、空文件、大小限制和稳定文档编号。"""

import pytest

from app.services.parsing import DocumentParseError, get_adapter, parse_document
from app.services.parsing.docx_adapter import DocxDocumentAdapter
from app.services.parsing.markdown_adapter import MarkdownDocumentAdapter
from app.services.parsing.pdf_adapter import PdfDocumentAdapter


def test_get_adapter_by_extension() -> None:
    assert isinstance(get_adapter("a.pdf"), PdfDocumentAdapter)
    assert isinstance(get_adapter("a.docx"), DocxDocumentAdapter)
    assert isinstance(get_adapter("a.md"), MarkdownDocumentAdapter)
    assert isinstance(get_adapter("a.markdown"), MarkdownDocumentAdapter)


def test_factory_rejects_empty_file() -> None:
    with pytest.raises(DocumentParseError) as exc_info:
        parse_document("empty.md", b"")
    assert exc_info.value.code == "empty_document"


def test_factory_rejects_unsupported_extension() -> None:
    with pytest.raises(DocumentParseError) as exc_info:
        parse_document("resume.txt", b"plain text")
    assert exc_info.value.code == "unsupported_file_type"


def test_factory_rejects_file_over_limit() -> None:
    content = b"x" * (20 * 1024 * 1024 + 1)
    with pytest.raises(DocumentParseError) as exc_info:
        parse_document("huge.md", content)
    assert exc_info.value.code == "file_too_large"


def test_document_id_is_deterministic_for_same_content() -> None:
    content = b"# Test\n\nJava"
    first = parse_document("one.md", content)
    second = parse_document("two.md", content)
    assert first.document_id == second.document_id
    assert first.document_id.startswith("DOC-")
