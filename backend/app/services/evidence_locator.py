"""证据定位工具：把模型给出的短引用绑定回简历原文的真实位置。

职责：
- 清洗模型返回的引用文本并去除多余空白；
- 在纯文本、文本块和表格中查找引用，优先精确匹配、再大小写不敏感匹配；
- 计算页码、段落和字符区间，生成可追溯且稳定的 EvidenceRef 编号。

上游调用方：app.services.rules、app.services.extraction、结果证据构造流程和测试。
下游依赖：app.schemas.contracts.ParsedDocument/EvidenceRef/EvidenceSourceType、hashlib。
"""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256

from app.schemas.contracts import EvidenceRef, EvidenceSourceType, ParsedDocument


@dataclass(frozen=True)
class LocatedQuote:
    """保存一次已校验原文引用及可定位位置。

    职责：作为定位函数的中间结果，携带实际原文片段、页码、段落和字符起止；
    不可变对象避免调用方意外修改证据位置。
    上游调用方：locate_quote_in_text、locate_quote_in_document。
    下游依赖：make_evidence_ref 和 EvidenceRef 构造。
    """

    quote: str
    page_no: int | None = None
    paragraph_no: int | None = None
    char_start: int | None = None
    char_end: int | None = None


def _clean_quote(quote: str) -> str:
    """清洗引用文本中的换行、制表符和连续空白，便于在原文中匹配。

    参数：
    - quote：模型或调用方给出的原始引用字符串，允许为 None 或空字符串。

    返回：
    - str：空白折叠后的引用；空引用返回空字符串。

    【被谁调用】：locate_quote_in_text、locate_quote_in_document。
    【调用了谁】：str、split/join。
    """
    # 模型经常把原文换行输出成空格或相反，统一折叠空白能减少无意义的定位失败。
    return " ".join(str(quote or "").split())


def _find_span(text: str, quote: str) -> tuple[int, str] | None:
    """在一段文本中查找引用，优先精确匹配，再尝试大小写不敏感匹配。

    参数：
    - text：待搜索的原文片段；
    - quote：已经清洗过的引用文本。

    返回：
    - tuple[int, str] | None：命中时返回 (起始下标, 原文实际片段)，否则 None。

    【被谁调用】：locate_quote_in_text、locate_quote_in_document。
    【调用了谁】：str.find、str.lower。
    """
    # 空文本或空引用不可能形成有效证据，直接返回失败，避免把无关位置当成命中。
    if not text or not quote:
        return None
    # 第一次精确匹配保证证据保留原文大小写和字符；找不到时才做大小写不敏感匹配。
    index = text.find(quote)
    if index >= 0:
        return index, text[index : index + len(quote)]
    # 模型可能改变英文技能大小写，但证据仍应返回原文中的 actual 片段，而不是模型文本。
    lower_text = text.lower()
    lower_quote = quote.lower()
    index = lower_text.find(lower_quote)
    if index >= 0:
        actual = text[index : index + len(quote)]
        return index, actual
    return None


def locate_quote_in_text(text: str, quote: str) -> LocatedQuote | None:
    """在纯文本中定位引用并返回原文片段和字符范围。

    参数：
    - text：原始文本，可能包含 CRLF 或 CR 换行；
    - quote：待定位的短引用。

    返回：
    - LocatedQuote | None：命中时包含实际片段和 char_start/char_end，否则 None。

    【被谁调用】：文本证据构造和证据定位单元测试。
    【调用了谁】：_clean_quote、_find_span、LocatedQuote。
    """

    cleaned = _clean_quote(quote)
    if not cleaned:
        return None
    # 不同解析器可能保留 CRLF 或 CR；先统一成 LF，字符位置才与解析后的文本一致。
    normalized_text = text.replace("\r\n", "\n").replace("\r", "\n")
    found = _find_span(normalized_text, cleaned)
    if found is None:
        return None
    # 返回 actual 而不是 cleaned quote，确保证据引用与原文完全一致。
    index, actual = found
    return LocatedQuote(
        quote=actual,
        char_start=index,
        char_end=index + len(actual),
    )


def locate_quote_in_document(document: ParsedDocument, quote: str) -> LocatedQuote | None:
    """在解析文档的文本块和表格中定位引用。

    参数：
    - document：parse_document 生成的 ParsedDocument，包含 blocks 和 tables；
    - quote：模型返回的短引用。

    返回：
    - LocatedQuote | None：命中时返回原文位置；不在原文中时返回 None。

    【被谁调用】：extraction/rules 生成证据时。
    【调用了谁】：_clean_quote、_find_span、LocatedQuote。
    """

    cleaned = _clean_quote(quote)
    if not cleaned:
        return None
    # 先查普通文本块，因为其 page_no/paragraph_no/char_start 信息最完整，便于精确回溯。
    for block in document.blocks:
        found = _find_span(block.text, cleaned)
        if found is not None:
            index, actual = found
            # 把块内偏移转换成整篇文档偏移；块本身缺少起点时保留 None，绝不算错位置。
            start = block.char_start + index if block.char_start is not None else None
            end = start + len(actual) if start is not None else None
            return LocatedQuote(
                quote=actual,
                page_no=block.page_no,
                paragraph_no=block.paragraph_no,
                char_start=start,
                char_end=end,
            )
    # 文本块未命中时再查表格：先查单个单元格，再查整行拼接，支持跨单元格引用。
    for table in document.tables:
        for row in table.rows:
            for cell in row:
                found = _find_span(cell, cleaned)
                if found is not None:
                    return LocatedQuote(
                        quote=found[1],
                        page_no=table.page_no,
                    )
            # 行级搜索用 " | " 模拟表格视觉分隔，模型引用跨列内容时仍能找到原文。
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
    """根据字段和原文位置生成可稳定复现的证据引用对象。

    参数：
    - field_path：证据对应的字段路径，例如 skills 或 hard_conditions；
    - located：已定位的原文引用及位置；
    - source_file_hash：来源文件 SHA256，可为空；
    - source_type：证据来源类型，区分模型抽取和规则计算。

    返回：
    - EvidenceRef：包含确定性证据编号、引用文本和位置元数据。

    【被谁调用】：规则/抽取证据落库前的转换流程。
    【调用了谁】：hashlib.sha256、EvidenceRef 构造。
    """

    # 编号只由字段、引用和位置决定：同一份原文同一位置重复执行时得到同一 EV 编号，
    # 便于结果回放、去重和跨任务对比。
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
