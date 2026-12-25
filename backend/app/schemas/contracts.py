"""项目共享契约：定义简历、JD、证据、排序安全视图、筛选结果、任务和 Agent 工具的数据结构。"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.agent_plan import AgentMode, AgentPlan, PlanStatus


# ==================== 基础模型 ====================
class APIModel(BaseModel):
    """共享 API 模型基类：禁止未声明字段进入业务对象。"""

    model_config = ConfigDict(extra="forbid", from_attributes=True)


# ==================== 状态与意图枚举 ====================
class FileType(StrEnum):
    """支持上传的简历文件类型。"""

    PDF = "pdf"
    DOCX = "docx"
    MARKDOWN = "markdown"


class ParseStatus(StrEnum):
    """文档解析状态：成功、部分成功、失败或需要人工复核。"""

    SUCCESS = "success"
    PARTIAL = "partial"
    FAILED = "failed"
    NEEDS_MANUAL_REVIEW = "needs_manual_review"


class ScreeningEligibility(StrEnum):
    """系统根据硬性条件给出的筛选状态。"""

    ELIGIBLE = "eligible"
    REVIEW_REQUIRED = "review_required"
    REJECTED = "rejected"


class HumanDisposition(StrEnum):
    """招聘人员针对系统结果做出的人工处置状态。"""

    UNREVIEWED = "unreviewed"
    SHORTLISTED = "shortlisted"
    ON_HOLD = "on_hold"
    REJECTED_BY_HUMAN = "rejected_by_human"


class TaskStatus(StrEnum):
    """一次筛选任务的生命周期状态。"""

    QUEUED = "queued"
    RUNNING = "running"
    WAITING_REVIEW = "waiting_review"
    COMPLETED = "completed"
    COMPLETED_WITH_ERRORS = "completed_with_errors"
    FAILED = "failed"
    CANCELLED = "cancelled"


class SkillMatchStatus(StrEnum):
    """技能匹配三态：直接命中、相近或缺失。"""

    DIRECT = "direct"
    ADJACENT = "adjacent"
    MISSING = "missing"


class EvidenceSourceType(StrEnum):
    """证据来源类型：模型抽取、人工确认或系统生成。"""

    MODEL = "model"
    HUMAN = "human"
    SYSTEM = "system"


class ToolStatus(StrEnum):
    """Agent 工具调用结果状态。"""

    SUCCESS = "success"
    FAILED = "failed"
    WAITING_CONFIRMATION = "waiting_confirmation"


class UserRole(StrEnum):
    """系统角色：招聘人员、审核人员和管理员。"""

    RECRUITER = "recruiter"
    REVIEWER = "reviewer"
    ADMIN = "admin"


class AgentIntent(StrEnum):
    """招聘 Copilot Agent 支持的业务意图。"""

    SEARCH_JOBS = "search_jobs"
    GET_JOB = "get_job"
    START_SCREENING = "start_screening"
    RESOLVE_UNKNOWN = "resolve_unknown"
    GET_TASK_STATUS = "get_task_status"
    QUERY_RANKINGS = "query_rankings"
    GET_CANDIDATE_DETAIL = "get_candidate_detail"
    EXPLAIN_CANDIDATE = "explain_candidate"
    COMPARE_CANDIDATES = "compare_candidates"
    GENERATE_INTERVIEW_QUESTIONS = "generate_interview_questions"
    GENERATE_COMMENT_DRAFT = "generate_comment_draft"
    GET_AUDIT_LOG = "get_audit_log"
    MANUAL_REORDER = "manual_reorder"
    UNKNOWN = "unknown"


# ==================== 文档解析与证据契约 ====================
class EvidenceRef(APIModel):
    """原文证据引用：把字段、结论或分数绑定到简历原文和位置。"""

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
    """文档中可用于字段抽取的文本块，保留页码和字符范围。"""

    block_type: str
    text: str
    page_no: int | None = None
    paragraph_no: int | None = None
    char_start: int | None = None
    char_end: int | None = None


class ParsedTable(APIModel):
    """文档表格的结构化表示。"""

    page_no: int | None = None
    rows: list[list[str]] = Field(default_factory=list)


class ParsedDocument(APIModel):
    """多格式文档解析后的统一中间结构。"""

    document_id: str
    file_name: str
    mime_type: str
    blocks: list[DocumentBlock] = Field(default_factory=list)
    tables: list[ParsedTable] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


# ==================== 简历结构化契约 ====================
class EducationItem(APIModel):
    """单条教育经历。"""

    school: str | None = None
    degree: str | None = None
    major: str | None = None
    start_date: str | None = None
    end_date: str | None = None
    graduation_year: int | None = None
    evidence: list[EvidenceRef] = Field(default_factory=list)


class ExperienceItem(APIModel):
    """单条工作或实习经历。"""

    company: str | None = None
    title: str | None = None
    employment_type: str | None = None
    start_date: str | None = None
    end_date: str | None = None
    responsibilities: list[str] = Field(default_factory=list)
    achievements: list[str] = Field(default_factory=list)
    evidence: list[EvidenceRef] = Field(default_factory=list)


class ProjectItem(APIModel):
    """单条项目经历。"""

    name: str | None = None
    role: str | None = None
    start_date: str | None = None
    end_date: str | None = None
    tech_stack: list[str] = Field(default_factory=list)
    responsibilities: list[str] = Field(default_factory=list)
    achievements: list[str] = Field(default_factory=list)
    evidence: list[EvidenceRef] = Field(default_factory=list)


class SkillItem(APIModel):
    """候选人的单项技能及其使用上下文和证据。"""

    name: str
    context: str | None = None
    evidence: list[EvidenceRef] = Field(default_factory=list)


class CertificateItem(APIModel):
    """候选人的证书信息。"""

    name: str
    issuer: str | None = None
    issued_at: str | None = None
    evidence: list[EvidenceRef] = Field(default_factory=list)


class ResumeParsed(APIModel):
    """简历能力数据结构：只包含与筛选相关的能力信息，不包含联系方式等敏感字段。"""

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


# ==================== JD 与硬性规则契约 ====================
class RuleCondition(APIModel):
    """JD 中一条可执行的硬性条件规则。"""

    rule_id: str
    type: str
    operator: str
    value: str | int | list[str] | None = None
    mandatory: bool = True
    evidence: list[EvidenceRef] = Field(default_factory=list)


class SkillRuleGroup(APIModel):
    """技能规则组：支持 all_of 与 any_of 组合。"""

    group_id: str
    operator: str = "all_of"
    skills: list[str] = Field(default_factory=list)
    weight: float = 1.0
    evidence: list[EvidenceRef] = Field(default_factory=list)


class ParsedJD(APIModel):
    """结构化岗位描述，包含硬性条件、技能组和软性要求。"""

    job_id: str
    version_no: int
    title: str | None = None
    hard_conditions: list[RuleCondition] = Field(default_factory=list)
    skill_groups: list[SkillRuleGroup] = Field(default_factory=list)
    soft_requirements: list[str] = Field(default_factory=list)
    missing_fields: list[str] = Field(default_factory=list)
    parse_status: ParseStatus
    evidence: list[EvidenceRef] = Field(default_factory=list)


# ==================== 排序安全视图（敏感字段隔离边界） ====================
class RankingCandidateView(APIModel):
    """排序专用安全视图：只允许候选人编号和能力字段，禁止任何敏感属性进入排序。"""

    candidate_code: str
    resume_version_id: str
    education: list[EducationItem] = Field(default_factory=list)
    experiences: list[ExperienceItem] = Field(default_factory=list)
    projects: list[ProjectItem] = Field(default_factory=list)
    skills: list[SkillItem] = Field(default_factory=list)
    certificates: list[CertificateItem] = Field(default_factory=list)


# ==================== 筛选结果与评分契约 ====================
class SkillMatchItem(APIModel):
    """单个技能的匹配结论、解释和证据编号。"""

    skill: str
    status: SkillMatchStatus
    evidence_ids: list[str] = Field(default_factory=list)
    explanation: str


class HardConditionResult(APIModel):
    """单个硬性条件的 pass/fail/unknown 结果。"""

    rule_id: str
    type: str
    result: str
    expected: str | int | list[str] | None = None
    actual: str | int | list[str] | None = None
    evidence_ids: list[str] = Field(default_factory=list)
    reason: str


class ScoreBreakdown(APIModel):
    """候选人分数拆解：技能 50%、经验 30%、项目 20%。"""

    skill_score: float = Field(ge=0, le=100)
    experience_score: float = Field(ge=0, le=100)
    project_score: float = Field(ge=0, le=100)
    skill_weight: float = 0.5
    experience_weight: float = 0.3
    project_weight: float = 0.2
    total_score: float = Field(ge=0, le=100)


class ScreeningResult(APIModel):
    """一名候选人的完整筛选结果，包括资格状态、分数、理由、证据和人工处置。"""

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


# ==================== 任务、岗位与 API 响应契约 ====================
class TaskSnapshot(APIModel):
    """筛选任务创建时冻结的版本快照，保证历史结果不可变。"""

    job_version_id: str
    resume_batch_id: str
    model_version: str
    prompt_version: str
    rule_version: str
    weight_version: str
    input_hash: str


class JobCreate(APIModel):
    """创建岗位的请求体。"""

    title: str = Field(min_length=1, max_length=200)
    jd_raw: str = Field(min_length=1)


class JobSummary(APIModel):
    """岗位列表摘要。"""

    job_id: str
    title: str
    latest_version: int
    created_by: str
    updated_at: datetime


class JobDetail(JobSummary):
    """岗位详情，包含最新结构化 JD。"""

    parsed_jd: ParsedJD | None = None


class ResumeBatchCreate(APIModel):
    """创建简历批次的请求。"""

    job_id: int | None = None


class ResumeBatchResponse(APIModel):
    """简历批次响应。"""

    id: int
    batch_code: str
    job_id: int | None = None
    created_by: int
    status: str


class FileUploadResponse(APIModel):
    """文件上传后的元数据响应；duplicate 表示同批次是否命中已有文件。"""

    file_id: str
    file_name: str
    batch_id: int
    batch_code: str
    object_key: str
    mime_type: str
    size_bytes: int
    sha256: str
    duplicate: bool = False
    uploaded_by: int
    status: str


class FileRecordResponse(APIModel):
    """文件元数据查询响应。"""

    file_code: str
    original_name: str
    batch_id: int | None = None
    object_key: str
    sha256: str
    size_bytes: int
    mime_type: str
    upload_status: str
    uploaded_by: int


class JobVersionCreate(APIModel):
    """为已有岗位创建新的 JD 版本。"""

    jd_raw: str = Field(min_length=1)


class JobVersionResponse(APIModel):
    """JD 版本响应，版本创建后历史任务继续引用旧版本。"""

    job_code: str
    version_no: int
    jd_raw: str
    parsed_jd: ParsedJD | None = None
    rule_version: str
    is_active: bool
    created_by: str
    created_at: datetime


class ScreeningTaskCreate(APIModel):
    """创建筛选任务的请求体：使用业务编码，不暴露数据库自增主键。"""

    job_code: str = Field(min_length=1)
    job_version_no: int = Field(ge=1)
    batch_code: str = Field(min_length=1)
    weight_profile_id: str = Field(min_length=1)
    idempotency_key: str = Field(min_length=8, max_length=64)


class TaskStatusResponse(APIModel):
    """筛选任务状态和进度响应。"""

    task_id: str
    job_code: str
    job_title: str
    job_version_no: int
    status: TaskStatus
    progress: float = Field(default=0.0, ge=0, le=1)
    snapshot: TaskSnapshot
    error_message: str | None = None
    retry_count: int = 0
    max_retries: int = 0
    last_error_code: str | None = None
    next_retry_at: datetime | None = None
    dead_lettered_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class ResultsPage(APIModel):
    """任务结果分页响应。"""

    task_id: str
    total: int
    items: list[ScreeningResult]
    page: int = 1
    page_size: int = 20


class CandidateDetail(APIModel):
    """候选人详情，组合筛选结果和结构化简历。"""

    result: ScreeningResult
    resume: ResumeParsed


# ==================== Agent 工具与消息契约 ====================
class ToolResult(APIModel):
    """Agent 工具统一返回结构。"""

    success: bool
    task_id: str | None = None
    status: ToolStatus
    data: dict[str, Any] | None = None
    evidence_ids: list[str] = Field(default_factory=list)
    audit_id: str | None = None
    requires_human_confirmation: bool = False
    error_code: str | None = None
    retry_count: int = Field(default=0, ge=0, le=2)
    message: str


class ToolDefinition(APIModel):
    """Agent 工具定义：名称、描述、读写属性和输入 Schema。"""

    name: str
    description: str
    read_only: bool
    requires_confirmation: bool
    input_schema: dict[str, Any]


class AgentContext(APIModel):
    """Agent 当前页面上下文；只允许业务编码和确认筛选所需参数。"""

    job_id: str | None = None
    task_id: str | None = None
    candidate_code: str | None = None
    result_id: str | None = Field(default=None, pattern=r"^RESULT-\d+$")
    batch_code: str | None = None
    job_version_no: int | None = Field(default=None, ge=1)
    weight_profile_id: str | None = Field(default=None, min_length=1, max_length=32)


class PendingConfirmation(APIModel):
    """写操作确认卡片信息；confirmation_token 只通过当前响应返回。"""

    action: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    summary: str
    impact: str
    reversible: bool = False
    confirmation_token: str | None = None
    expires_at: datetime | None = None
    plan_id: str | None = None
    step_id: str | None = None


class AgentMessageRequest(APIModel):
    """发送给 Agent 的消息请求。"""

    message: str = Field(min_length=1, max_length=8000)
    context: AgentContext = Field(default_factory=AgentContext)

    @field_validator("message")
    @classmethod
    def validate_non_blank_message(cls, value: str) -> str:
        """拒绝纯空白消息，并去除首尾无意义空白。"""

        cleaned = value.strip()
        if not cleaned:
            raise ValueError("消息不能为空白")
        return cleaned


class AgentMessageResponse(APIModel):
    """Agent 的结构化响应。"""

    thread_id: str
    intent: AgentIntent
    answer: str
    tool_name: str | None = None
    requires_confirmation: bool = False
    evidence_ids: list[str] = Field(default_factory=list)
    pending_confirmation: PendingConfirmation | None = None
    mode: AgentMode = AgentMode.SINGLE
    plan: AgentPlan | None = None
    plan_status: PlanStatus | None = None
    trace_id: str | None = None
    stop_reason: str | None = None


class ConfirmationCreateRequest(APIModel):
    """为已预览的写操作创建一次性确认令牌。"""

    thread_id: str = Field(min_length=1, max_length=64)
    action: str = Field(min_length=1, max_length=64)
    arguments: dict[str, Any] = Field(default_factory=dict)
    plan_id: str | None = Field(default=None, max_length=64)
    step_id: str | None = Field(default=None, max_length=32)


class ConfirmationIssueResponse(APIModel):
    """确认令牌响应，包含服务端规范化后的参数和过期时间。"""

    confirmation_token: str
    action: str
    arguments: dict[str, Any]
    summary: str
    impact: str
    reversible: bool
    expires_at: datetime


class ConfirmationExecuteRequest(APIModel):
    """确认执行请求；arguments 必须与创建令牌时的参数完全一致。"""

    arguments: dict[str, Any] = Field(default_factory=dict)


class ConfirmationExecuteResponse(APIModel):
    """确认执行结果。"""

    success: bool
    action: str
    task_id: str | None = None
    status: ToolStatus
    message: str
    data: dict[str, Any] | None = None


class AgentThreadContext(APIModel):
    """Agent 线程当前业务上下文。"""

    job_id: str | None = None
    task_id: str | None = None
    candidate_code: str | None = None
    result_id: str | None = None


class AgentMessageHistoryItem(APIModel):
    """会话历史中的一条脱敏消息。"""

    message_code: str
    role: str
    content: str
    intent: str | None = None
    tool_name: str | None = None
    created_at: datetime


class AgentToolInvocationHistoryItem(APIModel):
    """会话历史中的一次脱敏工具调用轨迹。"""

    invocation_code: str
    tool_name: str
    arguments_masked: dict[str, Any] | None = None
    result_masked: dict[str, Any] | None = None
    status: str
    duration_ms: int | None = None
    error_code: str | None = None
    created_at: datetime


class AgentConfirmationHistoryItem(APIModel):
    """最近一次写操作确认状态；不包含原始确认令牌。"""

    confirmation_id: str
    action: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    summary: str
    impact: str
    reversible: bool = False
    expires_at: datetime | None = None
    status: str
    plan_id: str | None = None
    step_id: str | None = None


class AgentThreadDetail(APIModel):
    """页面刷新后恢复 Agent 抽屉所需的线程、消息、工具和确认历史。"""

    thread_id: str
    status: str
    context: AgentThreadContext
    created_at: datetime
    updated_at: datetime
    latest_event_id: int = 0
    messages: list[AgentMessageHistoryItem] = Field(default_factory=list)
    tool_invocations: list[AgentToolInvocationHistoryItem] = Field(default_factory=list)
    latest_confirmation: AgentConfirmationHistoryItem | None = None
    latest_plan: AgentPlan | None = None


class ErrorDetail(APIModel):
    """统一错误详情。"""

    code: str
    message: str
    details: dict[str, Any] | None = None


class ErrorResponse(APIModel):
    """统一错误响应。"""

    error: ErrorDetail
