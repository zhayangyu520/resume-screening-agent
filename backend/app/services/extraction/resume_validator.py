"""简历抽取校验器：校验 Schema、证据存在性、字段缺失和解析状态。

职责：简历抽取结果校验与规范化：字段、证据、安全审查和缺失项。
上游调用方：resume_extractor、screening_runner 和解析测试。
下游依赖：normalization、contracts.ResumeParsed、evidence_locator。
"""

from __future__ import annotations

from typing import Any

from app.schemas.contracts import (
    EducationItem,
    EvidenceRef,
    EvidenceSourceType,
    ExperienceItem,
    ParsedDocument,
    ParseStatus,
    ProjectItem,
    ResumeParsed,
)
from app.services.evidence_locator import locate_quote_in_document, make_evidence_ref

from .normalization import normalize_resume


class ResumeValidationError(ValueError):
    """简历结构或证据校验失败；调用方据此触发模型修复或人工复核。

    职责：ResumeValidationError 负责本模块相关数据或流程。
    上游调用方：
    services/extraction/resume_validator.py:_canonicalize_evidence, services/extraction/resume_v
    alidator.py:_canonicalize_resume, services/extraction/resume_validator.py:_prepare_payload
    下游依赖：ValueError 及本模块依赖。
    """

    def __init__(self, issues: list[str]) -> None:
        """执行 __init__ 相关逻辑。

        参数：
        - issues（list[str]）：issues 参数。
        返回：
        - None。
        【被谁调用】：
        services/agent.py:__init__, services/agent_confirmations.py:__init__, services/audit.py:
        __init__, services/auth.py:__init__, services/candidates.py:__init__, services/dead_lett
        ers.py:__init__
        【调用了谁】：__init__, join, super
        """
        self.issues = issues
        super().__init__("；".join(issues))


def _is_blank(value: object) -> bool:
    """执行 _is_blank 相关逻辑。

    参数：
    - value（object）：value 参数。
    返回：
    - bool。
    【被谁调用】：
    services/extraction/resume_validator.py:_compute_missing_fields, services/extraction/resume_
    validator.py:_has_education_content, services/extraction/resume_validator.py:_has_experience
    _content, services/extraction/resume_validator.py:_has_project_content
    【调用了谁】：isinstance, strip
    """
    return value is None or (isinstance(value, str) and not value.strip())


def _has_education_content(item: EducationItem) -> bool:
    """执行 _has_education_content 相关逻辑。

    参数：
    - item（EducationItem）：item 参数。
    返回：
    - bool。
    【被谁调用】：模块内部调用或测试/回调
    【调用了谁】：any, _is_blank
    """
    return any(
        not _is_blank(value)
        for value in (
            item.school,
            item.degree,
            item.major,
            item.start_date,
            item.end_date,
            item.graduation_year,
        )
    )


def _has_experience_content(item: ExperienceItem) -> bool:
    """执行 _has_experience_content 相关逻辑。

    参数：
    - item（ExperienceItem）：item 参数。
    返回：
    - bool。
    【被谁调用】：模块内部调用或测试/回调
    【调用了谁】：any, _is_blank
    """
    return any(
        not _is_blank(value)
        for value in (
            item.company,
            item.title,
            item.employment_type,
            item.start_date,
            item.end_date,
            *item.responsibilities,
            *item.achievements,
        )
    )


def _has_project_content(item: ProjectItem) -> bool:
    """执行 _has_project_content 相关逻辑。

    参数：
    - item（ProjectItem）：item 参数。
    返回：
    - bool。
    【被谁调用】：模块内部调用或测试/回调
    【调用了谁】：any, _is_blank
    """
    return any(
        not _is_blank(value)
        for value in (
            item.name,
            item.role,
            item.start_date,
            item.end_date,
            *item.tech_stack,
            *item.responsibilities,
            *item.achievements,
        )
    )


def _prepare_payload(data: dict[str, Any], resume_version_id: str) -> dict[str, Any]:
    """兼容简化证据格式，并覆盖系统字段，避免模型控制版本号或解析状态。

    参数：
    - data（dict[str, Any]）：data 参数。
    - resume_version_id（str）：resume_version_id 参数。
    返回：
    - dict[str, Any]。
    【被谁调用】：
    services/extraction/resume_validator.py:validate_resume_staging, services/jd/jd_validator.py
    :validate_jd_staging
    【调用了谁】：dict, get, enumerate, isinstance, ResumeValidationError, append, setdefault
    """

    prepared = dict(data)
    prepared["resume_version_id"] = resume_version_id
    prepared["parse_status"] = ParseStatus.PARTIAL.value
    for field in ("education", "experiences", "projects", "skills", "certificates"):
        raw_items = prepared.get(field)
        if raw_items is None:
            prepared[field] = []
            continue
        if not isinstance(raw_items, list):
            raise ResumeValidationError([f"{field} 必须是数组"])
        normalized_items: list[Any] = []
        for index, raw_item in enumerate(raw_items):
            if not isinstance(raw_item, dict):
                raise ResumeValidationError([f"{field}[{index}] 必须是对象"])
            item = dict(raw_item)
            raw_evidence = item.get("evidence", [])
            if isinstance(raw_evidence, str):
                raw_evidence = [raw_evidence]
            if not isinstance(raw_evidence, list):
                raise ResumeValidationError([f"{field}[{index}].evidence 必须是数组"])
            evidence_items: list[dict[str, Any]] = []
            for evidence_index, raw_evidence_item in enumerate(raw_evidence):
                if isinstance(raw_evidence_item, str):
                    evidence = {"quote": raw_evidence_item}
                elif isinstance(raw_evidence_item, dict):
                    evidence = dict(raw_evidence_item)
                else:
                    raise ResumeValidationError(
                        [f"{field}[{index}].evidence[{evidence_index}] 必须是对象或字符串"]
                    )
                evidence.setdefault("evidence_id", "PENDING")
                evidence.setdefault("field_path", f"{field}[{index}]")
                evidence.setdefault("source_type", EvidenceSourceType.MODEL.value)
                evidence_items.append(evidence)
            item["evidence"] = evidence_items
            normalized_items.append(item)
        prepared[field] = normalized_items
    return prepared


def _canonicalize_evidence(
    evidence: list[EvidenceRef],
    *,
    field_path: str,
    document: ParsedDocument,
    source_type: EvidenceSourceType,
) -> list[EvidenceRef]:
    """执行 _canonicalize_evidence 相关逻辑。

    参数：
    - evidence（list[EvidenceRef]）：evidence 参数。
    - field_path（str）：field_path 参数。
    - document（ParsedDocument）：document 参数。
    - source_type（EvidenceSourceType）：source_type 参数。
    返回：
    - list[EvidenceRef]。
    【被谁调用】：
    services/extraction/resume_validator.py:_canonicalize_resume, services/extraction/resume_val
    idator.py:process_items, services/jd/jd_validator.py:_canonicalize_parsed
    【调用了谁】：
    set, enumerate, locate_quote_in_document, make_evidence_ref, ResumeValidationError, append, add
    """
    canonical: list[EvidenceRef] = []
    issues: list[str] = []
    seen_ids: set[str] = set()
    for index, item in enumerate(evidence):
        located = locate_quote_in_document(document, item.quote)
        if located is None:
            issues.append(f"{field_path}.evidence[{index}] 引用的原文不存在：{item.quote[:80]}")
            continue
        ref = make_evidence_ref(
            field_path=field_path,
            located=located,
            source_file_hash=document.document_id,
            source_type=source_type,
        )
        if ref.evidence_id not in seen_ids:
            canonical.append(ref)
            seen_ids.add(ref.evidence_id)
    if issues:
        raise ResumeValidationError(issues)
    return canonical


def _canonicalize_resume(
    resume: ResumeParsed,
    document: ParsedDocument,
    *,
    source_type: EvidenceSourceType,
) -> ResumeParsed:
    """执行 _canonicalize_resume 相关逻辑。

    参数：
    - resume（ResumeParsed）：resume 参数。
    - document（ParsedDocument）：document 参数。
    - source_type（EvidenceSourceType）：source_type 参数。
    返回：
    - ResumeParsed。
    【被谁调用】：
    services/extraction/resume_validator.py:validate_resume_parsed, services/extraction/resume_v
    alidator.py:validate_resume_staging
    【调用了谁】：
    process_items, model_copy, enumerate, ResumeValidationError, has_content, append, bool, _can
    onicalize_evidence, extend, strip
    """
    issues: list[str] = []

    def process_items(
        field_name: str,
        items: list[Any],
        has_content: Any,
    ) -> list[Any]:
        """执行 process_items 相关逻辑。

        参数：
        - field_name（str）：field_name 参数。
        - items（list[Any]）：items 参数。
        - has_content（Any）：has_content 参数。
        返回：
        - list[Any]。
        【被谁调用】：services/extraction/resume_validator.py:_canonicalize_resume
        【调用了谁】：enumerate, has_content, append, _canonicalize_evidence, model_copy, extend
        """
        processed: list[Any] = []
        for index, item in enumerate(items):
            field_path = f"{field_name}[{index}]"
            meaningful = has_content(item)
            if meaningful and not item.evidence:
                issues.append(f"{field_path} 缺少原文证据")
                processed.append(item)
                continue
            if not meaningful and not item.evidence:
                processed.append(item)
                continue
            try:
                canonical_evidence = _canonicalize_evidence(
                    item.evidence,
                    field_path=field_path,
                    document=document,
                    source_type=source_type,
                )
            except ResumeValidationError as exc:
                issues.extend(exc.issues)
                processed.append(item)
                continue
            processed.append(item.model_copy(update={"evidence": canonical_evidence}))
        return processed

    education = process_items("education", resume.education, _has_education_content)
    experiences = process_items("experiences", resume.experiences, _has_experience_content)
    projects = process_items("projects", resume.projects, _has_project_content)
    skills = process_items(
        "skills", resume.skills, lambda item: bool(item.name and item.name.strip())
    )
    certificates = process_items(
        "certificates", resume.certificates, lambda item: bool(item.name and item.name.strip())
    )

    if issues:
        raise ResumeValidationError(issues)
    return resume.model_copy(
        update={
            "education": education,
            "experiences": experiences,
            "projects": projects,
            "skills": skills,
            "certificates": certificates,
        }
    )


def _compute_missing_fields(resume: ResumeParsed) -> list[str]:
    """只报告能力抽取关键缺失，不把证书“无”误判为解析失败。

    参数：
    - resume（ResumeParsed）：resume 参数。
    返回：
    - list[str]。
    【被谁调用】：
    services/extraction/resume_validator.py:_finalize, services/jd/jd_validator.py:_finalize
    【调用了谁】：enumerate, list, append, _is_blank, fromkeys
    """

    missing: list[str] = []
    if not resume.education:
        missing.append("education")
    for index, edu_item in enumerate(resume.education):
        if _is_blank(edu_item.school):
            missing.append(f"education[{index}].school")
        if _is_blank(edu_item.degree):
            missing.append(f"education[{index}].degree")
    if not resume.experiences:
        missing.append("experiences")
    for index, exp_item in enumerate(resume.experiences):
        if _is_blank(exp_item.company):
            missing.append(f"experiences[{index}].company")
        if _is_blank(exp_item.title):
            missing.append(f"experiences[{index}].title")
        # 工作开始日期是计算全职年限的必要字段；缺失时保留可抽取内容，
        # 但把解析状态降为 partial，避免把“日期没抽出来”误报为完整成功。
        if _is_blank(exp_item.start_date):
            missing.append(f"experiences[{index}].start_date")
    if not resume.projects:
        missing.append("projects")
    for index, proj_item in enumerate(resume.projects):
        if _is_blank(proj_item.name):
            missing.append(f"projects[{index}].name")
    if not resume.skills:
        missing.append("skills")
    if not resume.certificates:
        missing.append("certificates")
    return list(dict.fromkeys(missing))


def _compute_parse_status(resume: ResumeParsed, missing_fields: list[str]) -> ParseStatus:
    """根据关键能力字段完整性计算解析状态。

    `partial` 不仅代表教育/技能为空，也代表工作开始日期缺失：这类记录仍可保留
    用于人工补录，但不能在年限判断中被当作完整数据直接得出“不满足”。

    参数：
    - resume（ResumeParsed）：resume 参数。
    - missing_fields（list[str]）：missing_fields 参数。
    返回：
    - ParseStatus。
    【被谁调用】：services/extraction/resume_validator.py:_finalize
    【调用了谁】：any, startswith, endswith
    """
    if not resume.education and not resume.skills:
        return ParseStatus.FAILED
    has_missing_experience_date = any(
        field.startswith("experiences[") and field.endswith(".start_date")
        for field in missing_fields
    )
    if "education" in missing_fields or "skills" in missing_fields or has_missing_experience_date:
        return ParseStatus.PARTIAL
    return ParseStatus.SUCCESS


def _finalize(resume: ResumeParsed) -> ResumeParsed:
    """执行 _finalize 相关逻辑。

    参数：
    - resume（ResumeParsed）：resume 参数。
    返回：
    - ResumeParsed。
    【被谁调用】：
    services/extraction/resume_validator.py:validate_resume_parsed, services/extraction/resume_v
    alidator.py:validate_resume_staging, services/jd/jd_validator.py:validate_jd_staging, servic
    es/jd/jd_validator.py:validate_parsed_jd
    【调用了谁】：normalize_resume, _compute_missing_fields, _compute_parse_status, model_copy
    """
    normalized = normalize_resume(resume)
    missing_fields = _compute_missing_fields(normalized)
    status = _compute_parse_status(normalized, missing_fields)
    return normalized.model_copy(update={"missing_fields": missing_fields, "parse_status": status})


def validate_resume_parsed(
    resume: ResumeParsed,
    document: ParsedDocument,
    *,
    source_type: EvidenceSourceType = EvidenceSourceType.MODEL,
) -> ResumeParsed:
    """校验已构造的 ResumeParsed 并把全部证据统一为规范化位置引用。

    参数：
    - resume（ResumeParsed）：resume 参数。
    - document（ParsedDocument）：document 参数。
    - source_type（EvidenceSourceType）：source_type 参数。
    返回：
    - ResumeParsed。
    【被谁调用】：services/extraction/resume_extractor.py:_deterministic_extract
    【调用了谁】：_canonicalize_resume, _finalize
    """

    canonical = _canonicalize_resume(resume, document, source_type=source_type)
    return _finalize(canonical)


def validate_resume_staging(
    data: dict[str, Any],
    document: ParsedDocument,
    *,
    resume_version_id: str,
    source_type: EvidenceSourceType = EvidenceSourceType.MODEL,
) -> ResumeParsed:
    """校验模型 JSON -> ResumeParsed，并完成证据、缺失字段和状态计算。

    参数：
    - data（dict[str, Any]）：data 参数。
    - document（ParsedDocument）：document 参数。
    - resume_version_id（str）：resume_version_id 参数。
    - source_type（EvidenceSourceType）：source_type 参数。
    返回：
    - ResumeParsed。
    【被谁调用】：
    services/extraction/resume_extractor.py:extract_resume_detailed, services/extraction/resume_
    extractor.py:validator
    【调用了谁】：_prepare_payload, model_validate, _canonicalize_resume, _finalize
    """

    prepared = _prepare_payload(data, resume_version_id)
    resume = ResumeParsed.model_validate(prepared)
    canonical = _canonicalize_resume(resume, document, source_type=source_type)
    return _finalize(canonical)
