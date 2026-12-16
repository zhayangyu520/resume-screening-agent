"""简历抽取校验器：校验 Schema、证据存在性、字段缺失和解析状态。"""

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
    """简历结构或证据校验失败；调用方据此触发模型修复或人工复核。"""

    def __init__(self, issues: list[str]) -> None:
        self.issues = issues
        super().__init__("；".join(issues))


def _is_blank(value: object) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _has_education_content(item: EducationItem) -> bool:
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
    """兼容简化证据格式，并覆盖系统字段，避免模型控制版本号或解析状态。"""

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
    issues: list[str] = []

    def process_items(
        field_name: str,
        items: list[Any],
        has_content: Any,
    ) -> list[Any]:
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
    """只报告能力抽取关键缺失，不把证书“无”误判为解析失败。"""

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
    """校验已构造的 ResumeParsed 并把全部证据统一为规范化位置引用。"""

    canonical = _canonicalize_resume(resume, document, source_type=source_type)
    return _finalize(canonical)


def validate_resume_staging(
    data: dict[str, Any],
    document: ParsedDocument,
    *,
    resume_version_id: str,
    source_type: EvidenceSourceType = EvidenceSourceType.MODEL,
) -> ResumeParsed:
    """校验模型 JSON -> ResumeParsed，并完成证据、缺失字段和状态计算。"""

    prepared = _prepare_payload(data, resume_version_id)
    resume = ResumeParsed.model_validate(prepared)
    canonical = _canonicalize_resume(resume, document, source_type=source_type)
    return _finalize(canonical)
