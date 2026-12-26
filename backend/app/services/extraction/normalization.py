"""简历字段归一化：学历枚举、YYYY-MM 日期、技能去重和时间排序。

职责：简历字段归一化：学历、日期、技能去重和时间排序。
上游调用方：extraction 工作流、resume_extractor 和 ResumeParsed 校验。
下游依赖：正则、contracts 数据模型。
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from app.schemas.contracts import (
    CertificateItem,
    EducationItem,
    ExperienceItem,
    ProjectItem,
    ResumeParsed,
    SkillItem,
)

DATE_PATTERN = re.compile(r"(\d{4})\s*[-/.年]\s*(\d{1,2})\s*月?")
PERIOD_PATTERN = re.compile(
    r"(\d{4}\s*[-/.年]\s*\d{1,2}\s*月?)\s*(?:至|到|—|–|~)\s*"
    r"(\d{4}\s*[-/.年]\s*\d{1,2}\s*月?)"
)

DEGREE_ALIASES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("博士", ("博士", "phd", "doctor")),
    ("硕士", ("硕士", "研究生", "master", "mba")),
    ("本科", ("本科", "学士", "bachelor")),
    ("大专", ("大专", "专科", "高职", "associate")),
    ("高中", ("高中", "中专", "职高")),
)


def normalize_date(value: str | None) -> str | None:
    """把常见日期格式统一为 YYYY-MM；无法确定月份时返回 None，不猜测。

    参数：
    - value（str | None）：value 参数。
    【被谁调用】：
    services/extraction/normalization.py:normalize_resume, services/extraction/normalization.py:
    parse_date_range
    【调用了谁】：search, strip, int, group, str
    """

    if not value:
        return None
    match = DATE_PATTERN.search(str(value).strip())
    if match is None:
        return None
    year, month = int(match.group(1)), int(match.group(2))
    if not 1 <= month <= 12:
        return None
    return f"{year:04d}-{month:02d}"


def parse_date_range(value: str | None) -> tuple[str | None, str | None]:
    """解析“YYYY-MM 至 YYYY-MM”等形式，返回规范化的起止年月。

    参数：
    - value（str | None）：value 参数。
    【被谁调用】：
    services/extraction/resume_extractor.py:_can_merge_experience_fragment, services/extraction/
    resume_extractor.py:_deterministic_extract, services/extraction/resume_extractor.py:_extract
    _from_experience_line
    【调用了谁】：search, str, normalize_date, group
    """

    if not value:
        return None, None
    match = PERIOD_PATTERN.search(str(value))
    if match is None:
        return None, None
    return normalize_date(match.group(1)), normalize_date(match.group(2))


def normalize_degree(value: str | None) -> str | None:
    """把常见学历表达归一化为受控中文枚举；未知时保留 None。

    参数：
    - value（str | None）：value 参数。
    返回：
    - str | None。
    【被谁调用】：
    services/extraction/normalization.py:normalize_resume, services/jd/jd_parser.py:_degree_level
    【调用了谁】：lower, any, strip, str
    """

    if not value:
        return None
    lowered = str(value).strip().lower()
    for canonical, aliases in DEGREE_ALIASES:
        if any(alias in lowered for alias in aliases):
            return canonical
    return None


def split_skills(value: str) -> list[str]:
    """按中英文常见分隔符拆分技能并去空。

    参数：
    - value（str）：value 参数。
    返回：
    - list[str]。
    【被谁调用】：
    services/extraction/resume_extractor.py:_deterministic_extract, services/jd/jd_parser.py:_de
    terministic_parse
    【调用了谁】：split, strip
    """

    raw = re.split(r"[、,，;；|]", value or "")
    return [part.strip(" \t\r\n。.") for part in raw if part.strip(" \t\r\n。.")]


def _dedupe_skills(skills: Iterable[SkillItem]) -> list[SkillItem]:
    """执行 _dedupe_skills 相关逻辑。

    参数：
    - skills（Iterable[SkillItem]）：skills 参数。
    返回：
    - list[SkillItem]。
    【被谁调用】：services/extraction/normalization.py:normalize_resume
    【调用了谁】：list, casefold, model_copy, values, setdefault, strip, append, join
    """
    merged: dict[str, SkillItem] = {}
    for skill in skills:
        key = skill.name.strip().casefold()
        if not key:
            continue
        if key not in merged:
            merged[key] = skill
            continue
        existing = merged[key]
        contexts = [value for value in (existing.context, skill.context) if value]
        seen_context: list[str] = []
        for context in contexts:
            if context not in seen_context:
                seen_context.append(context)
        evidence_map = {ev.evidence_id: ev for ev in existing.evidence}
        for ev in skill.evidence:
            evidence_map.setdefault(ev.evidence_id, ev)
        merged[key] = existing.model_copy(
            update={
                "context": "；".join(seen_context) or None,
                "evidence": list(evidence_map.values()),
            }
        )
    return list(merged.values())


def _dedupe_certificates(certificates: Iterable[CertificateItem]) -> list[CertificateItem]:
    """执行 _dedupe_certificates 相关逻辑。

    参数：
    - certificates（Iterable[CertificateItem]）：certificates 参数。
    返回：
    - list[CertificateItem]。
    【被谁调用】：services/extraction/normalization.py:normalize_resume
    【调用了谁】：list, casefold, values, strip
    """
    merged: dict[str, CertificateItem] = {}
    for certificate in certificates:
        key = certificate.name.strip().casefold()
        if key and key not in merged:
            merged[key] = certificate
    return list(merged.values())


def _sort_by_period(items: list[ExperienceItem] | list[ProjectItem]):
    """按开始日期倒序，日期缺失的条目放在最后并保持相对顺序。

    参数：
    - items（list[ExperienceItem] | list[ProjectItem]）：items 参数。
    返回：
    - None/业务返回值。
    【被谁调用】：services/extraction/normalization.py:normalize_resume
    【调用了谁】：sorted
    """

    return sorted(
        items,
        key=lambda item: (
            item.start_date is not None,
            item.start_date or "",
            item.end_date or "",
        ),
        reverse=True,
    )


def normalize_resume(resume: ResumeParsed) -> ResumeParsed:
    """执行确定性归一化；不调用 LLM，不计算任何筛选分数。

    参数：
    - resume（ResumeParsed）：resume 参数。
    返回：
    - ResumeParsed。
    【被谁调用】：services/extraction/resume_validator.py:_finalize
    【调用了谁】：
    model_copy, model_validate, model_dump, normalize_degree, normalize_date, list, _sort_by_per
    iod, _dedupe_skills, _dedupe_certificates, fromkeys, strip
    """

    education = [
        EducationItem.model_validate(
            {
                **item.model_dump(),
                "degree": normalize_degree(item.degree),
                "start_date": normalize_date(item.start_date),
                "end_date": normalize_date(item.end_date),
            }
        )
        for item in resume.education
    ]
    experiences = [
        ExperienceItem.model_validate(
            {
                **item.model_dump(),
                "start_date": normalize_date(item.start_date),
                "end_date": normalize_date(item.end_date),
            }
        )
        for item in resume.experiences
    ]
    projects = [
        ProjectItem.model_validate(
            {
                **item.model_dump(),
                "start_date": normalize_date(item.start_date),
                "end_date": normalize_date(item.end_date),
                "tech_stack": list(
                    dict.fromkeys(part.strip() for part in item.tech_stack if part.strip())
                ),
            }
        )
        for item in resume.projects
    ]
    return resume.model_copy(
        update={
            "education": education,
            "experiences": _sort_by_period(experiences),
            "projects": _sort_by_period(projects),
            "skills": _dedupe_skills(resume.skills),
            "certificates": _dedupe_certificates(resume.certificates),
        }
    )
