from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class APIModel(BaseModel):
    model_config = ConfigDict(extra="forbid", from_attributes=True)


class FileType(StrEnum):
    PDF = "pdf"
    DOCX = "docx"
    MARKDOWN = "markdown"


class ParseStatus(StrEnum):
    SUCCESS = "success"
    PARTIAL = "partial"
    FAILED = "failed"
    NEEDS_MANUAL_REVIEW = "needs_manual_review"


class ScreeningEligibility(StrEnum):
    ELIGIBLE = "eligible"
    REVIEW_REQUIRED = "review_required"
    REJECTED = "rejected"


class HumanDisposition(StrEnum):
    UNREVIEWED = "unreviewed"
    SHORTLISTED = "shortlisted"
    ON_HOLD = "on_hold"
    REJECTED_BY_HUMAN = "rejected_by_human"


class TaskStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    WAITING_REVIEW = "waiting_review"
    COMPLETED = "completed"
    COMPLETED_WITH_ERRORS = "completed_with_errors"
    FAILED = "failed"
    CANCELLED = "cancelled"


class SkillMatchStatus(StrEnum):
    DIRECT = "direct"
    ADJACENT = "adjacent"
    MISSING = "missing"


class EvidenceSourceType(StrEnum):
    MODEL = "model"
    HUMAN = "human"
    SYSTEM = "system"


class ToolStatus(StrEnum):
    SUCCESS = "success"
    FAILED = "failed"
    WAITING_CONFIRMATION = "waiting_confirmation"


class AgentIntent(StrEnum):
    START_SCREENING = "start_screening"
    GET_TASK_STATUS = "get_task_status"
    QUERY_RANKINGS = "query_rankings"
    EXPLAIN_CANDIDATE = "explain_candidate"
    COMPARE_CANDIDATES = "compare_candidates"
    GENERATE_INTERVIEW_QUESTIONS = "generate_interview_questions"
    GENERATE_COMMENT_DRAFT = "generate_comment_draft"
    GET_AUDIT_LOG = "get_audit_log"
    MANUAL_REORDER = "manual_reorder"
    UNKNOWN = "unknown"


class EvidenceRef(APIModel):
    evidence_id: str
    field_path: str
    quote: str
    page_no: int | None = None
    paragraph_no: int | None = None
    char_start: int | None = None
    char_end: int | None = None
    source_file_hash: str | None = None
    source_type: EvidenceSourceType = EvidenceSourceType.MODEL


class DocumentBlock(APIModel):
    block_type: str
    text: str
    page_no: int | None = None
    paragraph_no: int | None = None
    char_start: int | None = None
    char_end: int | None = None


class ParsedTable(APIModel):
    page_no: int | None = None
    rows: list[list[str]] = Field(default_factory=list)


class ParsedDocument(APIModel):
    document_id: str
    file_name: str
    mime_type: str
    blocks: list[DocumentBlock] = Field(default_factory=list)
    tables: list[ParsedTable] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class EducationItem(APIModel):
    school: str | None = None
    degree: str | None = None
    major: str | None = None
    start_date: str | None = None
    end_date: str | None = None
    graduation_year: int | None = None
    evidence: list[EvidenceRef] = Field(default_factory=list)


class ExperienceItem(APIModel):
    company: str | None = None
    title: str | None = None
    employment_type: str | None = None
    start_date: str | None = None
    end_date: str | None = None
    responsibilities: list[str] = Field(default_factory=list)
    achievements: list[str] = Field(default_factory=list)
    evidence: list[EvidenceRef] = Field(default_factory=list)


class ProjectItem(APIModel):
    name: str | None = None
    role: str | None = None
    start_date: str | None = None
    end_date: str | None = None
    tech_stack: list[str] = Field(default_factory=list)
    responsibilities: list[str] = Field(default_factory=list)
    achievements: list[str] = Field(default_factory=list)
    evidence: list[EvidenceRef] = Field(default_factory=list)


class SkillItem(APIModel):
    name: str
    context: str | None = None
    evidence: list[EvidenceRef] = Field(default_factory=list)


class CertificateItem(APIModel):
    name: str
    issuer: str | None = None
    issued_at: str | None = None
    evidence: list[EvidenceRef] = Field(default_factory=list)


class ResumeParsed(APIModel):
    resume_version_id: str
    preferred_city: str | None = None
    job_intent: str | None = None
    education: list[EducationItem] = Field(default_factory=list)
    experiences: list[ExperienceItem] = Field(default_factory=list)
    projects: list[ProjectItem] = Field(default_factory=list)
    skills: list[SkillItem] = Field(default_factory=list)
    certificates: list[CertificateItem] = Field(default_factory=list)
    missing_fields: list[str] = Field(default_factory=list)
    parse_status: ParseStatus


class RuleCondition(APIModel):
    rule_id: str
    type: str
    operator: str
    value: str | int | list[str] | None = None
    mandatory: bool = True
    evidence: list[EvidenceRef] = Field(default_factory=list)


class SkillRuleGroup(APIModel):
    group_id: str
    operator: str = "all_of"
    skills: list[str] = Field(default_factory=list)
    weight: float = 1.0
    evidence: list[EvidenceRef] = Field(default_factory=list)


class ParsedJD(APIModel):
    job_id: str
    version_no: int
    title: str | None = None
    hard_conditions: list[RuleCondition] = Field(default_factory=list)
    skill_groups: list[SkillRuleGroup] = Field(default_factory=list)
    soft_requirements: list[str] = Field(default_factory=list)
    missing_fields: list[str] = Field(default_factory=list)
    parse_status: ParseStatus
    evidence: list[EvidenceRef] = Field(default_factory=list)


class RankingCandidateView(APIModel):
    candidate_code: str
    resume_version_id: str
    education: list[EducationItem] = Field(default_factory=list)
    experiences: list[ExperienceItem] = Field(default_factory=list)
    projects: list[ProjectItem] = Field(default_factory=list)
    skills: list[SkillItem] = Field(default_factory=list)
    certificates: list[CertificateItem] = Field(default_factory=list)


class SkillMatchItem(APIModel):
    skill: str
    status: SkillMatchStatus
    evidence_ids: list[str] = Field(default_factory=list)
    explanation: str


class HardConditionResult(APIModel):
    rule_id: str
    type: str
    result: str
    expected: str | int | list[str] | None = None
    actual: str | int | list[str] | None = None
    evidence_ids: list[str] = Field(default_factory=list)
    reason: str


class ScoreBreakdown(APIModel):
    skill_score: float = Field(ge=0, le=100)
    experience_score: float = Field(ge=0, le=100)
    project_score: float = Field(ge=0, le=100)
    skill_weight: float = 0.5
    experience_weight: float = 0.3
    project_weight: float = 0.2
    total_score: float = Field(ge=0, le=100)


class ScreeningResult(APIModel):
    result_id: str
    task_id: str
    candidate_code: str
    eligibility: ScreeningEligibility
    human_disposition: HumanDisposition = HumanDisposition.UNREVIEWED
    scores: ScoreBreakdown | None = None
    evidence_coverage: float = Field(default=0.0, ge=0, le=1)
    skill_matches: list[SkillMatchItem] = Field(default_factory=list)
    hard_conditions: list[HardConditionResult] = Field(default_factory=list)
    ranking_reasons: list[str] = Field(default_factory=list)
    profile_summary: str | None = None
    evidence: list[EvidenceRef] = Field(default_factory=list)


class TaskSnapshot(APIModel):
    job_version_id: str
    resume_batch_id: str
    model_version: str
    prompt_version: str
    rule_version: str
    weight_version: str
    input_hash: str


class JobCreate(APIModel):
    title: str = Field(min_length=1, max_length=200)
    jd_raw: str = Field(min_length=1)


class JobSummary(APIModel):
    job_id: str
    title: str
    latest_version: int
    created_by: str
    updated_at: datetime


class JobDetail(JobSummary):
    parsed_jd: ParsedJD | None = None


class FileUploadResponse(APIModel):
    file_id: str
    file_name: str
    mime_type: str
    size_bytes: int
    sha256: str
    status: str


class ScreeningTaskCreate(APIModel):
    job_id: str
    job_version_id: str
    resume_batch_id: str
    weight_profile_id: str
    idempotency_key: str


class TaskStatusResponse(APIModel):
    task_id: str
    status: TaskStatus
    progress: float = Field(default=0.0, ge=0, le=1)
    snapshot: TaskSnapshot
    error_message: str | None = None
    created_at: datetime
    updated_at: datetime


class ResultsPage(APIModel):
    task_id: str
    total: int
    items: list[ScreeningResult]
    page: int = 1
    page_size: int = 20


class CandidateDetail(APIModel):
    result: ScreeningResult
    resume: ResumeParsed


class ToolResult(APIModel):
    success: bool
    task_id: str | None = None
    status: ToolStatus
    data: dict[str, Any] | None = None
    evidence_ids: list[str] = Field(default_factory=list)
    audit_id: str | None = None
    requires_human_confirmation: bool = False
    message: str


class ToolDefinition(APIModel):
    name: str
    description: str
    read_only: bool
    requires_confirmation: bool
    input_schema: dict[str, Any]


class AgentContext(APIModel):
    job_id: str | None = None
    task_id: str | None = None
    candidate_code: str | None = None


class AgentMessageRequest(APIModel):
    message: str = Field(min_length=1, max_length=8000)
    context: AgentContext = Field(default_factory=AgentContext)


class AgentMessageResponse(APIModel):
    thread_id: str
    intent: AgentIntent
    answer: str
    tool_name: str | None = None
    requires_confirmation: bool = False
    evidence_ids: list[str] = Field(default_factory=list)


class ErrorDetail(APIModel):
    code: str
    message: str
    details: dict[str, Any] | None = None


class ErrorResponse(APIModel):
    error: ErrorDetail
