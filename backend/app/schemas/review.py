"""复核与面试后端 API 的请求/响应 Schema。

只定义 WP-09-B 需要的数据结构，不修改共享契约 contracts.py。
所有模型使用 APIModel（extra="forbid"），字段命名 snake_case。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import Field, field_validator, model_validator

from app.schemas.contracts import APIModel, HumanDisposition, ScreeningEligibility

# ==================== 枚举/字面量 ====================
AnomalyType = Literal[
    "parse_failed",
    "missing_field",
    "hard_condition_unknown",
    "evidence_conflict",
    "llm_schema_failed",
    "unsupported_file",
    "manual_override_review",
]

ReviewPriority = Literal["high", "medium", "low"]
ReviewQueueStatus = Literal["open", "in_review", "resolved"]
ReviewActionType = Literal[
    "human_disposition",
    "resolve_unknown",
    "field_correction",
    "request_review",
    "note",
]
InterviewQuestionType = Literal["project", "skill", "scenario"]
InterviewQuestionMode = Literal["generate_all", "regenerate_one"]
DraftStatus = Literal["draft", "approved", "returned"]

_HUMAN_DISPOSITION_VALUES = frozenset(HumanDisposition)


# ==================== 复核动作 ====================
class ReviewActionCreate(APIModel):
    """通用复核动作请求；action_type 决定是否改写筛选结果。"""

    result_id: str
    action_type: ReviewActionType
    old_value: dict[str, Any] | list[Any] | str | int | None = None
    new_value: dict[str, Any] | list[Any] | str | int | None = None
    reason: str = Field(min_length=1, max_length=1000)


class ReviewActionResponse(APIModel):
    """通用复核动作响应。"""

    action_id: str
    result_id: str
    action_type: str
    actor: str
    reason: str
    created_at: datetime


# ==================== unknown 确认 / 人工处置 ====================
class ResolveUnknownRequest(APIModel):
    """确认某条 unknown 硬性条件为 pass/fail。"""

    rule_id: str = Field(min_length=1, max_length=128)
    decision: Literal["pass", "fail"]
    reason: str = Field(min_length=1, max_length=1000)


class ResolveUnknownResponse(APIModel):
    """unknown 确认响应，含重算后的 eligibility。"""

    action_id: str
    result_id: str
    rule_id: str
    decision: Literal["pass", "fail"]
    eligibility: ScreeningEligibility
    created_at: datetime


class HumanDispositionRequest(APIModel):
    """人工处置请求。"""

    disposition: Literal["unreviewed", "shortlisted", "on_hold", "rejected_by_human"]
    reason: str = Field(min_length=1, max_length=1000)


class HumanDispositionResponse(APIModel):
    """人工处置响应。"""

    action_id: str
    result_id: str
    disposition: HumanDisposition
    actor: str
    reason: str
    created_at: datetime


# ==================== 字段人工补录 ====================
class FieldCorrectionRequest(APIModel):
    """对结构化简历字段做人工补录；写入新简历版本，不修改旧任务结果。"""

    field_path: str = Field(min_length=1, max_length=255)
    new_value: str | list[str]
    reason: str = Field(min_length=1, max_length=1000)
    expected_version_no: int = Field(ge=1)

    @field_validator("field_path", "reason")
    @classmethod
    def _strip_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("字段不能为空")
        return cleaned

    @field_validator("new_value")
    @classmethod
    def _strip_value(cls, value: str | list[str]) -> str | list[str]:
        if isinstance(value, str):
            cleaned = value.strip()
            if not cleaned:
                raise ValueError("补录值不能为空")
            return cleaned
        cleaned_items = [item.strip() for item in value]
        if not cleaned_items or any(not item for item in cleaned_items):
            raise ValueError("补录列表不能为空或包含空值")
        return cleaned_items


class FieldCorrectionResponse(APIModel):
    """字段补录结果：返回新版本、前后值、操作人和时间。"""

    action_id: str
    correction_id: str
    result_id: str
    field_path: str
    old_value: str | list[str] | None = None
    new_value: str | list[str]
    previous_version_no: int
    new_version_no: int
    actor: str
    reason: str
    created_at: datetime


class FieldCorrectionHistoryItem(APIModel):
    """字段补录历史项，供复核页面刷新后恢复展示。"""

    correction_id: str
    result_id: str
    field_path: str
    old_value: str | list[str] | None = None
    new_value: str | list[str]
    previous_version_no: int
    new_version_no: int
    actor: str
    reason: str
    created_at: datetime

# ==================== 复核队列 ====================
class ReviewQueueItem(APIModel):
    """复核队列单条记录。"""

    review_item_id: str
    task_code: str
    job_code: str
    candidate_code: str
    result_id: str
    anomaly_type: AnomalyType
    priority: ReviewPriority
    waiting_since: datetime
    owner: str
    status: ReviewQueueStatus


class ReviewQueuePage(APIModel):
    """复核队列分页响应。"""

    total: int
    items: list[ReviewQueueItem]
    page: int = 1
    page_size: int = 20


# ==================== 面试题 ====================
class InterviewQuestionCreateRequest(APIModel):
    """生成/重生成面试题请求。"""

    result_id: str
    mode: InterviewQuestionMode = "generate_all"
    count: int = Field(default=6, ge=1, le=10)
    replace_question_id: str | None = None


class InterviewQuestionResponse(APIModel):
    """单道面试题。"""

    question_id: str
    result_id: str
    question_type: InterviewQuestionType
    question: str
    assessment_points: list[str] = Field(default_factory=list)
    jd_requirement_ids: list[str] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)
    answer_guidance: str | None = None
    draft_status: DraftStatus


class InterviewQuestionCreateResponse(APIModel):
    """生成/重生成面试题响应。"""

    result_id: str
    mode: InterviewQuestionMode
    items: list[InterviewQuestionResponse]


class InterviewQuestionUpdateRequest(APIModel):
    """修改面试题请求；所有字段可选，但至少提供一个。"""

    question_type: InterviewQuestionType | None = None
    question: str | None = Field(default=None, min_length=1)
    assessment_points: list[str] | None = None
    jd_requirement_ids: list[str] | None = None
    evidence_ids: list[str] | None = None
    answer_guidance: str | None = None
    draft_status: DraftStatus | None = None

    @model_validator(mode="after")
    def _at_least_one(self) -> InterviewQuestionUpdateRequest:
        fields = (
            "question_type",
            "question",
            "assessment_points",
            "jd_requirement_ids",
            "evidence_ids",
            "answer_guidance",
            "draft_status",
        )
        if all(getattr(self, name) is None for name in fields):
            raise ValueError("至少提供一个要修改的字段")
        return self


# ==================== 评语草稿 ====================
class ReviewCommentCreateRequest(APIModel):
    """创建评语草稿请求。"""

    result_id: str
    draft_text: str = Field(min_length=1)
    evidence_ids: list[str] = Field(default_factory=list)


class ReviewCommentUpdateRequest(APIModel):
    """修改/审核评语请求；所有字段可选，但至少提供一个。"""

    draft_text: str | None = Field(default=None, min_length=1)
    evidence_ids: list[str] | None = None
    status: DraftStatus | None = None

    @model_validator(mode="after")
    def _at_least_one(self) -> ReviewCommentUpdateRequest:
        if self.draft_text is None and self.evidence_ids is None and self.status is None:
            raise ValueError("至少提供一个要修改的字段")
        return self


class ReviewCommentResponse(APIModel):
    """评语草稿响应；reviewer 为审核人用户名或 null。"""

    comment_id: str
    result_id: str
    draft_text: str
    evidence_ids: list[str] = Field(default_factory=list)
    status: DraftStatus
    reviewer: str | None = None
    created_at: datetime
    updated_at: datetime
