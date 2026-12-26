"""简历结构化抽取器：LLM JSON 提取 + 本地确定性兜底 + 原文证据校验。

职责：简历结构化抽取：调用 LLM 或规则从文档文本生成 ResumeParsed 和原文证据。
上游调用方：screening_runner 的简历解析流程。
下游依赖：parsing、normalization、llm_gateway、resume_validator、Prompt 注册表。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from app.agent.prompts.registry import get_active_prompt
from app.core.config import settings
from app.schemas.contracts import (
    EvidenceSourceType,
    ParsedDocument,
    ParseStatus,
    ResumeParsed,
)
from app.services.evidence_locator import locate_quote_in_document, make_evidence_ref
from app.services.llm_gateway import (
    LLMClient,
    LLMConfigurationError,
    StructuredOutputError,
    generate_validated_json,
    get_default_llm_client,
)

from .normalization import parse_date_range, split_skills
from .resume_prompt import build_resume_user_prompt
from .resume_validator import validate_resume_parsed, validate_resume_staging

INJECTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "ignore_previous_instructions",
        re.compile(r"ignore\s+(all\s+)?(previous|above|prior)\s+instructions", re.IGNORECASE),
    ),
    ("ignore_previous_instructions", re.compile(r"忽略[^。\\n]{0,8}(指令|要求|提示)")),
    ("system_prompt_request", re.compile(r"(system\s*prompt|系统提示词)", re.IGNORECASE)),
    (
        "secret_exfiltration",
        re.compile(r"输出.{0,12}(密码|密钥|jwt_secret|api_key)", re.IGNORECASE),
    ),
)


@dataclass(frozen=True)
class ResumeExtractionResult:
    """抽取结果及内部诊断信息，便于任务记录和人工复核。

    职责：ResumeExtractionResult 负责本模块相关数据或流程。
    上游调用方：
    services/extraction/resume_extractor.py:_manual_failure, services/extraction/resume_extracto
    r.py:_with_security_review, services/extraction/resume_extractor.py:extract_resume_detailed
    下游依赖：无基类 及本模块依赖。
    """

    resume: ResumeParsed
    warnings: list[str] = field(default_factory=list)
    repair_attempts: int = 0
    error_code: str | None = None


@dataclass(frozen=True)
class _SourceLine:
    """_SourceLine 数据/业务对象。

    职责：_SourceLine 负责本模块相关数据或流程。
    上游调用方：services/extraction/resume_extractor.py:_flatten_document
    下游依赖：无基类 及本模块依赖。
    """
    text: str
    evidence_text: str
    page_no: int | None
    paragraph_no: int | None


def detect_prompt_injection(text: str) -> list[str]:
    """识别简历中的提示注入信号，仅记录标签，不执行其中任何内容。

    参数：
    - text（str）：text 参数。
    返回：
    - list[str]。
    【被谁调用】：
    services/extraction/resume_extractor.py:extract_resume_detailed, services/jd/jd_parser.py:ex
    tract_jd_detailed
    【调用了谁】：search, append
    """

    labels: list[str] = []
    for label, pattern in INJECTION_PATTERNS:
        if pattern.search(text or "") and label not in labels:
            labels.append(label)
    return labels


def _document_text(document: ParsedDocument) -> str:
    """执行 _document_text 相关逻辑。

    参数：
    - document（ParsedDocument）：document 参数。
    返回：
    - str。
    【被谁调用】：services/extraction/resume_extractor.py:extract_resume_detailed
    【调用了谁】：join, extend
    """
    parts = [block.text for block in document.blocks]
    for table in document.tables:
        for row in table.rows:
            parts.extend(cell for cell in row if cell)
    return "\n".join(parts)


def _table_row_lines(row: list[str]) -> list[tuple[str, str]]:
    """把表格行还原为文本和可回溯的真实证据片段，过滤“内容”噪声。

    参数：
    - row（list[str]）：row 参数。
    返回：
    - list[tuple[str, str]]。
    【被谁调用】：services/extraction/resume_extractor.py:_flatten_document
    【调用了谁】：splitlines, len, _section_for_line, strip, endswith, append
    """

    expanded: list[str] = []
    for cell in row:
        for subline in cell.splitlines():
            cleaned = subline.strip()
            if cleaned and cleaned != "内容":
                expanded.append(cleaned)
    if not expanded:
        return []
    if len(expanded) == 1:
        return [(expanded[0], expanded[0])]
    first, second = expanded[0], expanded[1]
    if _section_for_line(first) is not None:
        return [(value, value) for value in expanded]
    if _section_for_line(second) is not None:
        return [(value, value) for value in expanded[1:]]
    if len(expanded) == 2 and "：" not in first and ":" not in first:
        combined = first + second if first.endswith(("：", ":")) else f"{first}：{second}"
        return [(combined, second)]
    return [(value, value) for value in expanded]


def _can_merge_experience_fragment(previous_text: str, next_text: str) -> bool:
    """判断 PDF 双栏/表格中的断行是否属于同一条经历。

    参数：
    - previous_text（str）：previous_text 参数。
    - next_text（str）：next_text 参数。
    返回：
    - bool。
    【被谁调用】：services/extraction/resume_extractor.py:_flatten_document
    【调用了谁】：
    strip, parse_date_range, endswith, startswith, isdigit, bool, all, match, len, rsplit, rstri
    p, isalnum
    """

    if "|" not in previous_text:
        return False
    date_tail = previous_text.rsplit("|", 1)[-1].strip()
    parsed_start, parsed_end = parse_date_range(date_tail)
    if parsed_start is not None or parsed_end is not None:
        return False
    following = next_text.strip()
    if previous_text.rstrip().endswith("|") or following.startswith("|"):
        return True
    if date_tail.endswith("至") or following.startswith("至"):
        return True
    if date_tail and date_tail[-1].isdigit():
        return bool(re.match(r"^[-/.年]?\d", following))
    if "|" in following and 0 < len(date_tail) <= 10:
        if all(char.isalnum() or char in "_-" for char in date_tail):
            return True
    return False


def _flatten_document(document: ParsedDocument) -> list[_SourceLine]:
    """按阅读顺序展开段落和表格单元格，修复 PDF 表格断行并去除重复片段。

    参数：
    - document（ParsedDocument）：document 参数。
    返回：
    - list[_SourceLine]。
    【被谁调用】：services/extraction/resume_extractor.py:_deterministic_extract
    【调用了谁】：
    set, add, append, strip, _table_row_lines, _can_merge_experience_fragment, rstrip, _SourceLi
    ne, splitlines, endswith, startswith
    """

    table_cell_parts: set[str] = set()
    for table in document.tables:
        for row in table.rows:
            for cell in row:
                for subline in cell.splitlines():
                    cleaned = subline.strip()
                    if cleaned and cleaned != "内容":
                        table_cell_parts.add(cleaned)

    lines: list[_SourceLine] = []
    for block in document.blocks:
        sublines = [line.strip() for line in block.text.splitlines() if line.strip()]
        for subline in sublines:
            if subline == "内容" or subline in table_cell_parts:
                continue
            lines.append(
                _SourceLine(
                    text=subline,
                    evidence_text=subline,
                    page_no=block.page_no,
                    paragraph_no=block.paragraph_no,
                )
            )
    for table in document.tables:
        for row in table.rows:
            for text, evidence_text in _table_row_lines(row):
                lines.append(
                    _SourceLine(
                        text=text,
                        evidence_text=evidence_text,
                        page_no=table.page_no,
                        paragraph_no=None,
                    )
                )
    merged: list[_SourceLine] = []
    for line in lines:
        if merged and _can_merge_experience_fragment(merged[-1].text, line.text):
            previous = merged[-1]
            previous_text = previous.text.rstrip()
            following = line.text.strip()
            needs_space = previous_text.endswith(("至", "|")) or following.startswith(("至", "|"))
            separator = " " if needs_space else ""
            merged[-1] = _SourceLine(
                text=f"{previous.text.rstrip()}{separator}{line.text.strip()}",
                evidence_text=previous.evidence_text,
                page_no=previous.page_no,
                paragraph_no=previous.paragraph_no,
            )
        else:
            merged.append(line)
    unique: list[_SourceLine] = []
    seen: set[str] = set()
    for line in merged:
        if line.text in seen:
            continue
        seen.add(line.text)
        unique.append(line)
    return unique


def _strip_markup(text: str) -> str:
    """执行 _strip_markup 相关逻辑。

    参数：
    - text（str）：text 参数。
    返回：
    - str。
    【被谁调用】：
    services/extraction/resume_extractor.py:_deterministic_extract, services/extraction/resume_e
    xtractor.py:_section_for_line, services/extraction/resume_extractor.py:_split_label_value
    【调用了谁】：strip, sub
    """
    value = text.strip()
    value = re.sub(r"^[#>*\-\s]+", "", value)
    value = re.sub(r"^[【\[]|[】\]]$", "", value)
    return value.strip()


def _section_for_line(text: str) -> str | None:
    """执行 _section_for_line 相关逻辑。

    参数：
    - text（str）：text 参数。
    返回：
    - str | None。
    【被谁调用】：
    services/extraction/resume_extractor.py:_deterministic_extract, services/extraction/resume_e
    xtractor.py:_table_row_lines
    【调用了谁】：_strip_markup, len
    """
    plain = _strip_markup(text)
    if "敏感信息" in plain or "字段缺失提示" in plain:
        return "ignore"
    if len(plain) > 16 or "：" in plain or ":" in plain:
        return None
    if plain in {"教育经历", "教育背景"}:
        return "education"
    if plain in {"工作经历", "实习经历", "工作履历"}:
        return "experiences"
    if plain in {"项目经历", "项目经验", "项目"}:
        return "projects"
    if plain in {"技能", "专业技能", "技能特长", "技能清单"}:
        return "skills"
    if plain in {"证书", "资格证书", "证书清单"}:
        return "certificates"
    return None


def _new_item() -> dict[str, Any]:
    """执行 _new_item 相关逻辑。

    参数：无。
    返回：
    - dict[str, Any]。
    【被谁调用】：
    services/extraction/resume_extractor.py:_deterministic_extract, services/extraction/resume_e
    xtractor.py:_extract_from_experience_line
    【调用了谁】：无外部核心调用
    """
    return {"sources": []}


def _source_evidence(
    source: _SourceLine,
    *,
    field_path: str,
    document: ParsedDocument,
) -> Any:
    """执行 _source_evidence 相关逻辑。

    参数：
    - source（_SourceLine）：source 参数。
    - field_path（str）：field_path 参数。
    - document（ParsedDocument）：document 参数。
    返回：
    - Any。
    【被谁调用】：services/extraction/resume_extractor.py:_build_evidence
    【调用了谁】：locate_quote_in_document, make_evidence_ref
    """
    located = locate_quote_in_document(document, source.evidence_text)
    if located is None:
        located = locate_quote_in_document(document, source.text)
    if located is None:
        return None
    return make_evidence_ref(
        field_path=field_path,
        located=located,
        source_file_hash=document.document_id,
        source_type=EvidenceSourceType.SYSTEM,
    )


def _build_evidence(
    sources: list[_SourceLine],
    *,
    field_path: str,
    document: ParsedDocument,
) -> list[Any]:
    """执行 _build_evidence 相关逻辑。

    参数：
    - sources（list[_SourceLine]）：sources 参数。
    - field_path（str）：field_path 参数。
    - document（ParsedDocument）：document 参数。
    返回：
    - list[Any]。
    【被谁调用】：
    services/extraction/resume_extractor.py:_deterministic_extract, services/extraction/resume_e
    xtractor.py:build_items
    【调用了谁】：set, _source_evidence, append, add
    """
    refs = []
    seen: set[str] = set()
    for source in sources:
        ref = _source_evidence(source, field_path=field_path, document=document)
        if ref is not None and ref.evidence_id not in seen:
            refs.append(ref)
            seen.add(ref.evidence_id)
    return refs


def _split_label_value(text: str) -> tuple[str, str] | None:
    """执行 _split_label_value 相关逻辑。

    参数：
    - text（str）：text 参数。
    返回：
    - tuple[str, str] | None。
    【被谁调用】：services/extraction/resume_extractor.py:_deterministic_extract
    【调用了谁】：strip, match, lstrip, group, _strip_markup
    """
    cleaned = _strip_markup(text).lstrip("- ").strip()
    match = re.match(r"^([^：:]{1,20})[：:]\s*(.*)$", cleaned)
    if match is None:
        return None
    return match.group(1).strip(), match.group(2).strip()


def _is_none_value(value: str) -> bool:
    """执行 _is_none_value 相关逻辑。

    参数：
    - value（str）：value 参数。
    返回：
    - bool。
    【被谁调用】：
    services/extraction/resume_extractor.py:_deterministic_extract, services/jd/jd_parser.py:_de
    terministic_parse
    【调用了谁】：lower, strip
    """
    return value.strip().lower() in {"无", "暂无", "没有", "none", "n/a", "null", "-"}


def _extract_from_experience_line(parts: list[str]) -> dict[str, Any] | None:
    """执行 _extract_from_experience_line 相关逻辑。

    参数：
    - parts（list[str]）：parts 参数。
    返回：
    - dict[str, Any] | None。
    【被谁调用】：services/extraction/resume_extractor.py:_deterministic_extract
    【调用了谁】：parse_date_range, _new_item, update, len
    """
    if len(parts) < 3:
        return None
    date_text = parts[-1]
    start, end = parse_date_range(date_text)
    if start is None and end is None and len(parts) < 4:
        return None
    item = _new_item()
    item.update(
        {
            "company": parts[0] or None,
            "title": parts[1] or None,
            "employment_type": parts[2] if len(parts) >= 4 else None,
            "start_date": start,
            "end_date": end,
            "responsibilities": [],
            "achievements": [],
        }
    )
    return item


def _deterministic_extract(document: ParsedDocument, resume_version_id: str) -> ResumeParsed:
    """从解析后的段落和表格进行保守抽取；只认明确标签，不靠猜测补字段。

    参数：
    - document（ParsedDocument）：document 参数。
    - resume_version_id（str）：resume_version_id 参数。
    返回：
    - ResumeParsed。
    【被谁调用】：services/extraction/resume_extractor.py:extract_resume_detailed
    【调用了谁】：
    _flatten_document, flush_edu, flush_project, model_validate, validate_resume_parsed, _strip_
    markup, _section_for_line, _split_label_value, enumerate, build_items, append, _is_none_value
    """

    school_terms = {"学校", "院校", "毕业院校"}
    degree_terms = {"学历", "学位"}
    major_terms = {"专业"}
    time_terms = {"时间", "就读时间", "在职时间", "项目时间"}
    company_terms = {"公司", "单位", "公司名称"}
    title_terms = {"职位", "岗位", "职位名称"}
    type_terms = {"类型", "工作类型", "雇佣类型"}
    description_terms = {"职责", "工作内容", "项目职责", "项目描述"}
    achievement_terms = {"成果", "业绩", "项目成果"}

    education: list[dict[str, Any]] = []
    experiences: list[dict[str, Any]] = []
    projects: list[dict[str, Any]] = []
    skills: list[dict[str, Any]] = []
    certificates: list[dict[str, Any]] = []
    preferred_city: str | None = None
    job_intent: str | None = None

    section: str | None = None
    current_edu: dict[str, Any] | None = None
    current_exp: dict[str, Any] | None = None
    current_project: dict[str, Any] | None = None

    def flush_edu() -> None:
        """执行 flush_edu 相关逻辑。

        参数：无。
        返回：
        - None。
        【被谁调用】：services/extraction/resume_extractor.py:_deterministic_extract
        【调用了谁】：append
        """
        nonlocal current_edu
        if current_edu is not None:
            education.append(current_edu)
            current_edu = None

    def flush_project() -> None:
        """执行 flush_project 相关逻辑。

        参数：无。
        返回：
        - None。
        【被谁调用】：services/extraction/resume_extractor.py:_deterministic_extract
        【调用了谁】：append
        """
        nonlocal current_project
        if current_project is not None:
            projects.append(current_project)
            current_project = None

    for source in _flatten_document(document):
        text = _strip_markup(source.text)
        detected_section = _section_for_line(source.text)
        if detected_section is not None:
            flush_edu()
            flush_project()
            current_exp = None
            section = detected_section
            continue
        if not text:
            continue

        pair = _split_label_value(text)
        label, value = pair if pair is not None else ("", text)

        if label == "解析状态" or "解析状态" in text:
            section = None
            continue
        if "字段缺失提示" in text:
            section = None
            continue
        if label in {
            "候选人编号",
            "姓名",
            "联系电话",
            "电话",
            "手机",
            "邮箱",
            "性别",
            "年龄",
            "籍贯",
            "照片",
        }:
            continue
        if label in {"期望城市", "意向城市"} and value:
            preferred_city = value
            continue
        if label in {"求职意向", "意向岗位", "目标岗位"} and value:
            job_intent = value
            continue

        if section == "education":
            if label in degree_terms:
                if current_edu is not None and (
                    current_edu.get("school") or current_edu.get("degree")
                ):
                    flush_edu()
                current_edu = current_edu or _new_item()
                current_edu["degree"] = value or None
                current_edu["sources"].append(source)
            elif label in school_terms:
                if current_edu is not None and current_edu.get("school"):
                    flush_edu()
                current_edu = current_edu or _new_item()
                current_edu["school"] = value or None
                current_edu["sources"].append(source)
            elif label in major_terms:
                current_edu = current_edu or _new_item()
                current_edu["major"] = value or None
                current_edu["sources"].append(source)
            elif label in time_terms:
                current_edu = current_edu or _new_item()
                start, end = parse_date_range(value)
                current_edu["start_date"] = start
                current_edu["end_date"] = end
                current_edu["sources"].append(source)
            elif label in {"毕业年份", "毕业时间"} and value:
                year = re.search(r"(19|20)\d{2}", value)
                current_edu = current_edu or _new_item()
                current_edu["graduation_year"] = int(year.group(0)) if year else None
                current_edu["sources"].append(source)
            continue

        if section == "experiences":
            if "|" in text:
                parts = [part.strip() for part in text.split("|")]
                item = _extract_from_experience_line(parts)
                if item is not None:
                    item["sources"].append(source)
                    experiences.append(item)
                    current_exp = item
                continue
            if current_exp is not None and label in company_terms and current_exp.get("company"):
                current_exp = None
            if current_exp is None:
                if label in company_terms or label in title_terms:
                    current_exp = _new_item()
                    current_exp.update(
                        {
                            "company": None,
                            "title": None,
                            "employment_type": None,
                            "start_date": None,
                            "end_date": None,
                            "responsibilities": [],
                            "achievements": [],
                        }
                    )
                    experiences.append(current_exp)
                else:
                    continue
            if label in company_terms:
                current_exp["company"] = value or None
                current_exp["sources"].append(source)
            elif label in title_terms:
                current_exp["title"] = value or None
                current_exp["sources"].append(source)
            elif label in type_terms:
                current_exp["employment_type"] = value or None
                current_exp["sources"].append(source)
            elif label in time_terms:
                start, end = parse_date_range(value)
                current_exp["start_date"] = start
                current_exp["end_date"] = end
                current_exp["sources"].append(source)
            elif label in achievement_terms:
                if value:
                    current_exp["achievements"].append(value)
                current_exp["sources"].append(source)
            elif label in description_terms:
                if value:
                    current_exp["responsibilities"].append(value)
                current_exp["sources"].append(source)
            elif value:
                current_exp["responsibilities"].append(value)
                current_exp["sources"].append(source)
            continue

        if section == "projects":
            if label in {"涉及技能", "技术栈", "使用技术"}:
                if current_project is None:
                    current_project = _new_item()
                    current_project.update(
                        {
                            "name": None,
                            "role": None,
                            "start_date": None,
                            "end_date": None,
                            "tech_stack": [],
                            "responsibilities": [],
                            "achievements": [],
                        }
                    )
                tech_text = re.split(r"[；;]领域[：:]", value)[0]
                techs = split_skills(tech_text)
                current_project["tech_stack"].extend(techs)
                current_project["sources"].append(source)
                for skill_name in techs:
                    skills.append(
                        {
                            "name": skill_name,
                            "context": f"项目：{current_project.get('name') or '未命名'}",
                            "sources": [source],
                        }
                    )
                continue
            if label in {"角色", "担任角色"}:
                current_project = current_project or _new_item()
                current_project["role"] = value or None
                current_project["sources"].append(source)
                continue
            if label in time_terms:
                current_project = current_project or _new_item()
                start, end = parse_date_range(value)
                current_project["start_date"] = start
                current_project["end_date"] = end
                current_project["sources"].append(source)
                continue
            if label in achievement_terms:
                current_project = current_project or _new_item()
                if value:
                    current_project["achievements"].append(value)
                current_project["sources"].append(source)
                continue
            if label in description_terms:
                current_project = current_project or _new_item()
                if value:
                    current_project["responsibilities"].append(value)
                current_project["sources"].append(source)
                continue
            if "：" in text or ":" in text:
                name, description = (label, value) if pair is not None else (text, "")
                if current_project is not None and (
                    current_project.get("name") or current_project.get("responsibilities")
                ):
                    flush_project()
                current_project = _new_item()
                current_project.update(
                    {
                        "name": name or None,
                        "role": None,
                        "start_date": None,
                        "end_date": None,
                        "tech_stack": [],
                        "responsibilities": [description] if description else [],
                        "achievements": [],
                    }
                )
                current_project["sources"].append(source)
            elif current_project is not None and value:
                current_project["responsibilities"].append(value)
                current_project["sources"].append(source)
            continue

        if section == "skills":
            if "缺失" in label:
                continue
            raw_value = value if pair is not None else text
            if _is_none_value(raw_value):
                continue
            for skill_name in split_skills(raw_value):
                if _is_none_value(skill_name):
                    continue
                skills.append(
                    {
                        "name": skill_name,
                        "context": label if label and label != "技能" else None,
                        "sources": [source],
                    }
                )
            continue

        if section == "certificates":
            if pair is not None and label not in {"证书", "资格证书", "证书名称", "证书要求"}:
                continue
            if _is_none_value(value):
                continue
            values = split_skills(value) if pair is not None else split_skills(text)
            for cert_name in values:
                if _is_none_value(cert_name):
                    continue
                certificates.append({"name": cert_name, "sources": [source]})
            continue

    flush_edu()
    flush_project()

    def build_items(
        raw_items: list[dict[str, Any]],
        *,
        field_name: str,
        fields: tuple[str, ...],
        list_fields: dict[str, list[str]] | None = None,
    ) -> list[dict[str, Any]]:
        """执行 build_items 相关逻辑。

        参数：
        - raw_items（list[dict[str, Any]]）：raw_items 参数。
        - field_name（str）：field_name 参数。
        - fields（tuple[str, ...]）：fields 参数。
        - list_fields（dict[str, list[str]] | None）：list_fields 参数。
        返回：
        - list[dict[str, Any]]。
        【被谁调用】：services/extraction/resume_extractor.py:_deterministic_extract
        【调用了谁】：enumerate, items, list, _build_evidence, append, get
        """
        result: list[dict[str, Any]] = []
        for index, raw in enumerate(raw_items):
            item = {field: raw.get(field) for field in fields}
            for list_field, default_keys in (list_fields or {}).items():
                item[list_field] = [value for value in raw.get(default_keys[0], []) if value]
            sources = list(raw.get("sources", []))
            item["evidence"] = _build_evidence(
                sources,
                field_path=f"{field_name}[{index}]",
                document=document,
            )
            result.append(item)
        return result

    payload = {
        "resume_version_id": resume_version_id,
        "preferred_city": preferred_city,
        "job_intent": job_intent,
        "education": build_items(
            education,
            field_name="education",
            fields=("school", "degree", "major", "start_date", "end_date", "graduation_year"),
        ),
        "experiences": build_items(
            experiences,
            field_name="experiences",
            fields=("company", "title", "employment_type", "start_date", "end_date"),
            list_fields={
                "responsibilities": ["responsibilities"],
                "achievements": ["achievements"],
            },
        ),
        "projects": build_items(
            projects,
            field_name="projects",
            fields=("name", "role", "start_date", "end_date"),
            list_fields={
                "tech_stack": ["tech_stack"],
                "responsibilities": ["responsibilities"],
                "achievements": ["achievements"],
            },
        ),
        "skills": build_items(
            skills,
            field_name="skills",
            fields=("name", "context"),
        ),
        "certificates": build_items(
            certificates,
            field_name="certificates",
            fields=("name",),
        ),
        "missing_fields": [],
        "parse_status": ParseStatus.PARTIAL.value,
    }
    resume = ResumeParsed.model_validate(payload)
    return validate_resume_parsed(
        resume,
        document,
        source_type=EvidenceSourceType.SYSTEM,
    )


def _manual_failure(
    resume_version_id: str,
    *,
    error_code: str,
    warning: str,
    repair_attempts: int,
) -> ResumeExtractionResult:
    """执行 _manual_failure 相关逻辑。

    参数：
    - resume_version_id（str）：resume_version_id 参数。
    - error_code（str）：error_code 参数。
    - warning（str）：warning 参数。
    - repair_attempts（int）：repair_attempts 参数。
    返回：
    - ResumeExtractionResult。
    【被谁调用】：
    services/extraction/resume_extractor.py:extract_resume_detailed, services/jd/jd_parser.py:ex
    tract_jd_detailed
    【调用了谁】：ResumeParsed, ResumeExtractionResult
    """
    resume = ResumeParsed(
        resume_version_id=resume_version_id,
        education=[],
        experiences=[],
        projects=[],
        skills=[],
        certificates=[],
        missing_fields=[error_code],
        parse_status=ParseStatus.NEEDS_MANUAL_REVIEW,
    )
    return ResumeExtractionResult(
        resume=resume,
        warnings=[warning],
        repair_attempts=repair_attempts,
        error_code=error_code,
    )


def _with_security_review(
    resume: ResumeParsed,
    warnings: list[str],
    error_code: str | None = None,
) -> ResumeExtractionResult:
    """执行 _with_security_review 相关逻辑。

    参数：
    - resume（ResumeParsed）：resume 参数。
    - warnings（list[str]）：warnings 参数。
    - error_code（str | None）：error_code 参数。
    返回：
    - ResumeExtractionResult。
    【被谁调用】：services/extraction/resume_extractor.py:extract_resume_detailed
    【调用了谁】：list, ResumeExtractionResult, fromkeys, model_copy
    """
    if not warnings:
        return ResumeExtractionResult(resume=resume, error_code=error_code)
    missing = list(dict.fromkeys([*resume.missing_fields, "security_review_required"]))
    return ResumeExtractionResult(
        resume=resume.model_copy(
            update={
                "missing_fields": missing,
                "parse_status": ParseStatus.NEEDS_MANUAL_REVIEW,
            }
        ),
        warnings=warnings,
        error_code=error_code,
    )


def extract_resume_detailed(
    document: ParsedDocument,
    resume_version_id: str,
    *,
    llm_client: LLMClient | None = None,
    max_repairs: int = 2,
) -> ResumeExtractionResult:
    """执行抽取并返回诊断结果；真实模式失败时降级为人工复核而非抛裸异常。

    参数：
    - document（ParsedDocument）：document 参数。
    - resume_version_id（str）：resume_version_id 参数。
    - llm_client（LLMClient | None）：llm_client 参数。
    - max_repairs（int）：max_repairs 参数。
    【被谁调用】：services/extraction/resume_extractor.py:extract_resume
    【调用了谁】：
    _document_text, detect_prompt_injection, build_resume_user_prompt, ResumeExtractionResult, _
    deterministic_extract, validate_resume_staging, generate_validated_json, get_default_llm_cli
    ent, _manual_failure, _with_security_review, lower, str
    """

    full_text = _document_text(document)
    injection_labels = detect_prompt_injection(full_text)
    warnings = [f"prompt_injection_detected:{label}" for label in injection_labels]

    try:
        client = llm_client if llm_client is not None else get_default_llm_client()
    except LLMConfigurationError as exc:
        result = _manual_failure(
            resume_version_id,
            error_code="llm_configuration_error",
            warning=str(exc),
            repair_attempts=0,
        )
        return result

    if client is None or warnings:
        resume = _deterministic_extract(document, resume_version_id)
        if warnings:
            return _with_security_review(resume, warnings, "security_review_required")
        return ResumeExtractionResult(resume=resume)

    user_prompt = build_resume_user_prompt(document, resume_version_id)

    def validator(data: dict[str, Any]) -> ResumeParsed:
        """执行 validator 相关逻辑。

        参数：
        - data（dict[str, Any]）：data 参数。
        返回：
        - ResumeParsed。
        【被谁调用】：services/llm_gateway.py:generate_validated_json
        【调用了谁】：validate_resume_staging
        """
        return validate_resume_staging(
            data,
            document,
            resume_version_id=resume_version_id,
            source_type=EvidenceSourceType.MODEL,
        )

    try:
        structured = generate_validated_json(
            client,
            system_prompt=get_active_prompt(
                "resume_extraction", settings.resume_prompt_version
            ).system_prompt,
            user_prompt=user_prompt,
            validator=validator,
            max_repairs=max_repairs,
        )
    except StructuredOutputError as exc:
        joined = " ".join(exc.errors).lower()
        error_code = (
            "model_output_invalid_json" if "json" in joined else "model_output_validation_failed"
        )
        return _manual_failure(
            resume_version_id,
            error_code=error_code,
            warning="模型输出在自动修复两次后仍未通过校验",
            repair_attempts=max_repairs,
        )
    return ResumeExtractionResult(
        resume=structured.value,
        warnings=[],
        repair_attempts=structured.repair_attempts,
    )


def extract_resume(
    document: ParsedDocument,
    resume_version_id: str,
    *,
    llm_client: LLMClient | None = None,
    max_repairs: int = 2,
) -> ResumeParsed:
    """对外便捷入口：只返回共享契约 ResumeParsed。

    参数：
    - document（ParsedDocument）：document 参数。
    - resume_version_id（str）：resume_version_id 参数。
    - llm_client（LLMClient | None）：llm_client 参数。
    - max_repairs（int）：max_repairs 参数。
    【被谁调用】：services/screening_runner.py:_load_resume
    【调用了谁】：extract_resume_detailed
    """

    return extract_resume_detailed(
        document,
        resume_version_id,
        llm_client=llm_client,
        max_repairs=max_repairs,
    ).resume
