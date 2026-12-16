"""证据定位公共工具：把模型给出的短引用绑定回原文真实位置。"""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256

from app.schemas.contracts import EvidenceRef, EvidenceSourceType, ParsedDocument


@dataclass(frozen=True)
class LocatedQuote:
    """已校验的原文引用及其位置信息。"""

    quote: str
    page_no: int | None = None
    paragraph_no: int | None = None
    char_start: int | None = None
    char_end: int | None = None


def _clean_quote(quote: str) -> str:
    return " ".join(str(quote or "").split())


def _find_span(text: str, quote: str) -> tuple[int, str] | None:
    if not text or not quote:
        return None
    index = text.find(quote)
    if index >= 0:
        return index, text[index : index + len(quote)]
    lower_text = text.lower()
    lower_quote = quote.lower()
    index = lower_text.find(lower_quote)
    if index >= 0:
        actual = text[index : index + len(quote)]
        return index, actual
    return None


def locate_quote_in_text(text: str, quote: str) -> LocatedQuote | None:
    """在原始文本中定位引用，返回原文实际片段和字符范围。"""

    cleaned = _clean_quote(quote)
    if not cleaned:
        return None
    normalized_text = text.replace("\r\n", "\n").replace("\r", "\n")
    found = _find_span(normalized_text, cleaned)
    if found is None:
        return None
    index, actual = found
    return LocatedQuote(
        quote=actual,
        char_start=index,
        char_end=index + len(actual),
    )


def locate_quote_in_document(document: ParsedDocument, quote: str) -> LocatedQuote | None:
    """先在文本块、再在表格单元格中定位引用；不在原文时返回 None。"""

    cleaned = _clean_quote(quote)
    if not cleaned:
        return None
    for block in document.blocks:
        found = _find_span(block.text, cleaned)
        if found is not None:
            index, actual = found
            start = block.char_start + index if block.char_start is not None else None
            end = start + len(actual) if start is not None else None
            return LocatedQuote(
                quote=actual,
                page_no=block.page_no,
                paragraph_no=block.paragraph_no,
                char_start=start,
                char_end=end,
            )
    for table in document.tables:
        for row in table.rows:
            for cell in row:
                found = _find_span(cell, cleaned)
                if found is not None:
                    return LocatedQuote(
                        quote=found[1],
                        page_no=table.page_no,
                    )
            joined = " | ".join(cell for cell in row if cell)
            found = _find_span(joined, cleaned)
            if found is not None:
                return LocatedQuote(quote=found[1], page_no=table.page_no)
    return None


def make_evidence_ref(
    *,
    field_path: str,
    located: LocatedQuote,
    source_file_hash: str | None,
    source_type: EvidenceSourceType,
) -> EvidenceRef:
    """生成可追溯、可稳定复现的证据编号。"""

    basis = "|".join(
        [
            field_path,
            located.quote,
            str(located.page_no),
            str(located.paragraph_no),
            str(located.char_start),
        ]
    )
    evidence_id = f"EV-{sha256(basis.encode('utf-8')).hexdigest()[:12].upper()}"
    return EvidenceRef(
        evidence_id=evidence_id,
        field_path=field_path,
        quote=located.quote,
        page_no=located.page_no,
        paragraph_no=located.paragraph_no,
        char_start=located.char_start,
        char_end=located.char_end,
        source_file_hash=source_file_hash,
        source_type=source_type,
    )
