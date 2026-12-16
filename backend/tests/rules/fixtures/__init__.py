"""规则单测的构造辅助函数，集中生成契约对象，避免测试样板代码重复。"""

from __future__ import annotations

from app.schemas.contracts import (
    CertificateItem,
    EducationItem,
    EvidenceRef,
    ExperienceItem,
    ParsedJD,
    ParseStatus,
    ProjectItem,
    RankingCandidateView,
    RuleCondition,
    SkillItem,
    SkillRuleGroup,
)


def evidence(evidence_id: str, quote: str = "简历原文片段") -> EvidenceRef:
    """构造一条原文证据。"""
    return EvidenceRef(evidence_id=evidence_id, field_path="skills[0]", quote=quote)


def education(degree: str | None, ev: EvidenceRef | None = None) -> EducationItem:
    """构造教育经历。"""
    return EducationItem(degree=degree, evidence=[ev] if ev else [])


def experience(
    title: str | None,
    start: str | None,
    end: str | None,
    *,
    employment_type: str | None = "full_time",
    responsibilities: list[str] | None = None,
    achievements: list[str] | None = None,
    ev: EvidenceRef | None = None,
) -> ExperienceItem:
    """构造工作/实习经历。"""
    return ExperienceItem(
        title=title,
        employment_type=employment_type,
        start_date=start,
        end_date=end,
        responsibilities=responsibilities or [],
        achievements=achievements or [],
        evidence=[ev] if ev else [],
    )


def project(
    tech_stack: list[str] | None = None,
    *,
    responsibilities: list[str] | None = None,
    achievements: list[str] | None = None,
    ev: EvidenceRef | None = None,
) -> ProjectItem:
    """构造项目经历。"""
    return ProjectItem(
        tech_stack=tech_stack or [],
        responsibilities=responsibilities or [],
        achievements=achievements or [],
        evidence=[ev] if ev else [],
    )


def skill(name: str, *, context: str | None = None, ev: EvidenceRef | None = None) -> SkillItem:
    """构造技能声明。"""
    return SkillItem(name=name, context=context, evidence=[ev] if ev else [])


def certificate(name: str, ev: EvidenceRef | None = None) -> CertificateItem:
    """构造证书。"""
    return CertificateItem(name=name, evidence=[ev] if ev else [])


def candidate(
    code: str,
    *,
    education_items: list[EducationItem] | None = None,
    experiences: list[ExperienceItem] | None = None,
    projects: list[ProjectItem] | None = None,
    skills: list[SkillItem] | None = None,
    certificates: list[CertificateItem] | None = None,
) -> RankingCandidateView:
    """构造排序安全视图（不含任何敏感字段）。"""
    return RankingCandidateView(
        candidate_code=code,
        resume_version_id=f"RV-{code}",
        education=education_items or [],
        experiences=experiences or [],
        projects=projects or [],
        skills=skills or [],
        certificates=certificates or [],
    )


def rule(
    rule_id: str,
    rule_type: str,
    operator: str,
    value: str | int | list[str] | None,
    *,
    mandatory: bool = True,
    ev: EvidenceRef | None = None,
) -> RuleCondition:
    """构造硬性条件规则。"""
    return RuleCondition(
        rule_id=rule_id,
        type=rule_type,
        operator=operator,
        value=value,
        mandatory=mandatory,
        evidence=[ev] if ev else [],
    )


def group(
    group_id: str,
    skills: list[str],
    *,
    operator: str = "all_of",
    weight: float = 1.0,
) -> SkillRuleGroup:
    """构造技能规则组。"""
    return SkillRuleGroup(group_id=group_id, operator=operator, skills=skills, weight=weight)


def job(
    job_id: str = "JOB-1",
    *,
    title: str = "Java 后端工程师",
    hard: list[RuleCondition] | None = None,
    groups: list[SkillRuleGroup] | None = None,
    version_no: int = 1,
) -> ParsedJD:
    """构造结构化 JD。"""
    return ParsedJD(
        job_id=job_id,
        version_no=version_no,
        title=title,
        hard_conditions=hard or [],
        skill_groups=groups or [],
        parse_status=ParseStatus.SUCCESS,
    )
