"""复核与面试 API 请求/响应数据契约。

职责：
- 定义复核动作、unknown 确认、人工处置、字段补录、面试题和评语的请求/响应；
- 用 Literal、Field 和 validator 限制枚举值、长度和非空输入；
- 为路由、服务层和前端提供统一的字段命名与状态口径。

上游调用方：app.api.v1.routes.reviews、app.services.reviews 和前端复核页面。
下游依赖：app.schemas.contracts.APIModel、HumanDisposition、ScreeningEligibility 和 Pydantic。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import Field, field_validator, model_validator

from app.schemas.contracts import APIModel, HumanDisposition, ScreeningEligibility

# ==================== 枚举/字面量 ====================
# 队列异常类型是前后端共同约定的有限枚举，新增类型必须同步服务层分类器和前端展示。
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

# 只允许共享 HumanDisposition 枚举中的值进入人工处置接口。
_HUMAN_DISPOSITION_VALUES = frozenset(HumanDisposition)


# ==================== 复核动作 ====================
class ReviewActionCreate(APIModel):
    """通用复核动作创建请求。

    职责：接收结果编号、动作类型、前后值和非空原因；
    服务层根据 action_type 决定是否同步修改筛选结果。
    上游调用方：reviews 路由 create_review_action。
    下游依赖：APIModel、ReviewActionType、Pydantic Field。
    """

    # result_id 是 RESULT 业务编号；action_type 决定服务层是否改写 human_disposition。
    result_id: str
    action_type: ReviewActionType
    old_value: dict[str, Any] | list[Any] | str | int | None = None
    new_value: dict[str, Any] | list[Any] | str | int | None = None
    # 所有人工动作必须有可审计的原因，并限制长度避免超长文本污染审计详情。
    reason: str = Field(min_length=1, max_length=1000)


class ReviewActionResponse(APIModel):
    """通用复核动作响应。

    职责：返回动作业务编号、结果编号、动作类型、操作人、原因和时间。
    上游调用方：reviews.record_review_action。
    下游依赖：APIModel。
    """

    action_id: str
    result_id: str
    action_type: str
    actor: str
    reason: str
    created_at: datetime


# ==================== unknown 确认 / 人工处置 ====================
class ResolveUnknownRequest(APIModel):
    """unknown 硬性条件人工确认请求。

    职责：要求提交规则编号、pass/fail 决策和非空原因。
    上游调用方：reviews 路由 resolve_unknown。
    下游依赖：APIModel、Pydantic Field。
    """

    rule_id: str = Field(min_length=1, max_length=128)
    # unknown 确认只允许明确通过或失败，不能提交第三个模糊状态。
    decision: Literal["pass", "fail"]
    reason: str = Field(min_length=1, max_length=1000)


class ResolveUnknownResponse(APIModel):
    """unknown 确认成功后的响应。

    职责：返回动作编号、规则编号、决策和重算后的 eligibility。
    上游调用方：reviews.resolve_unknown_condition。
    下游依赖：APIModel、ScreeningEligibility。
    """

    action_id: str
    result_id: str
    rule_id: str
    decision: Literal["pass", "fail"]
    eligibility: ScreeningEligibility
    created_at: datetime


class HumanDispositionRequest(APIModel):
    """人工处置请求。

    职责：限制人工处置只能取 unreviewed/shortlisted/on_hold/rejected_by_human。
    上游调用方：reviews 路由 human_disposition。
    下游依赖：APIModel、Pydantic Field。
    """

    # 人工处置枚举与数据库 human_disposition 字段保持一致。
    disposition: Literal["unreviewed", "shortlisted", "on_hold", "rejected_by_human"]
    reason: str = Field(min_length=1, max_length=1000)


class HumanDispositionResponse(APIModel):
    """人工处置响应。

    职责：返回动作编号、结果编号、处置状态、操作人、原因和时间。
    上游调用方：reviews.set_human_disposition。
    下游依赖：APIModel、HumanDisposition。
    """

    action_id: str
    result_id: str
    disposition: HumanDisposition
    actor: str
    reason: str
    created_at: datetime


# ==================== 字段人工补录 ====================
class FieldCorrectionRequest(APIModel):
    """简历字段补录请求。

    职责：提交字段路径、新值、原因和期望版本号，并清洗空字符串；
    期望版本号用于拒绝并发覆盖。
    上游调用方：reviews 路由 create_field_correction。
    下游依赖：APIModel、Field、field_validator。
    """

    field_path: str = Field(min_length=1, max_length=255)
    new_value: str | list[str]
    reason: str = Field(min_length=1, max_length=1000)
    # 期望版本号用于乐观并发控制：页面看到的版本已过期时服务层返回 409。
    expected_version_no: int = Field(ge=1)

    @field_validator("field_path", "reason")
    @classmethod
    def _strip_text(cls, value: str) -> str:
        """清洗字段路径和原因的空白，并拒绝空值。

        参数：
        - value：字段路径或原因文本。

        返回：
        - str：去除首尾空白后的文本。

        【被谁调用】：Pydantic 在构造 FieldCorrectionRequest 时自动调用。
        【调用了谁】：str.strip、ValueError。
        """
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("字段不能为空")
        return cleaned

    @field_validator("new_value")
    @classmethod
    def _strip_value(cls, value: str | list[str]) -> str | list[str]:
        """清洗补录新值，拒绝空字符串或含空项的列表。

        参数：
        - value：单个文本或文本列表。

        返回：
        - str | list[str]：清洗后的补录值。

        【被谁调用】：Pydantic 在构造 FieldCorrectionRequest 时自动调用。
        【调用了谁】：str.strip、list 推导、ValueError。
        """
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
    """字段补录成功响应。

    职责：返回动作编号、修正编号、字段路径、前后值、版本变化和操作人。
    上游调用方：reviews.correct_resume_field。
    下游依赖：APIModel。
    """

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
    """字段补录历史单条记录。

    职责：供复核页面刷新后恢复字段、前后值、版本、原因和操作人。
    上游调用方：reviews.list_field_corrections。
    下游依赖：APIModel。
    """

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
    """复核队列单条记录。

    职责：描述候选人的异常类型、优先级、等待时间、负责人和队列状态。
    上游调用方：reviews.list_review_queue。
    下游依赖：APIModel 和复核队列 Literal 类型。
    """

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
    """复核队列分页响应。

    职责：返回总数、当前页队列项和分页参数。
    上游调用方：reviews.list_review_queue。
    下游依赖：APIModel、ReviewQueueItem。
    """

    total: int
    items: list[ReviewQueueItem]
    page: int = 1
    page_size: int = 20


# ==================== 面试题 ====================
class InterviewQuestionCreateRequest(APIModel):
    """面试题生成/重生成请求。

    职责：限制模式为 generate_all/regenerate_one，数量为 1 到 10。
    上游调用方：reviews 路由 create_questions。
    下游依赖：APIModel、Pydantic Field。
    """

    result_id: str
    # generate_all 一次生成一组题目；regenerate_one 必须同时提供 replace_question_id。
    mode: InterviewQuestionMode = "generate_all"
    # 限制单次生成数量，避免一次请求写入过多草稿或消耗过多后续审核时间。
    count: int = Field(default=6, ge=1, le=10)
    replace_question_id: str | None = None


class InterviewQuestionResponse(APIModel):
    """单道面试题响应。

    职责：返回题型、题干、考察点、JD 条件、证据和审批状态。
    上游调用方：reviews._question_to_response。
    下游依赖：APIModel。
    """

    question_id: str
    result_id: str
    question_type: InterviewQuestionType
    question: str
    # 题目附带考察点、JD 条件和 EVID 证据，确保面试官知道为什么问以及依据是什么。
    assessment_points: list[str] = Field(default_factory=list)
    jd_requirement_ids: list[str] = Field(default_factory=list)
    # 评语必须引用当前结果证据，服务层会校验 EVID 存在且归属一致。
    evidence_ids: list[str] = Field(default_factory=list)
    answer_guidance: str | None = None
    # draft 可重新生成/删除；approved/returned 是人工审核结论，受服务层保护。
    draft_status: DraftStatus


class InterviewQuestionCreateResponse(APIModel):
    """面试题生成/重生成响应。

    职责：返回结果编号、生成模式和本次生成/替换的题目列表。
    上游调用方：reviews.create_interview_questions。
    下游依赖：APIModel、InterviewQuestionResponse。
    """

    result_id: str
    mode: InterviewQuestionMode
    items: list[InterviewQuestionResponse]


class InterviewQuestionUpdateRequest(APIModel):
    """面试题修改请求。

    职责：所有字段可选，但至少提交一个字段；服务层再按角色判断审批权限。
    上游调用方：reviews 路由 update_question。
    下游依赖：APIModel、Field、model_validator。
    """

    # 修改请求允许只提交需要变更的字段，但要经过下方 model_validator 至少一项校验。
    question_type: InterviewQuestionType | None = None
    question: str | None = Field(default=None, min_length=1)
    assessment_points: list[str] | None = None
    jd_requirement_ids: list[str] | None = None
    evidence_ids: list[str] | None = None
    answer_guidance: str | None = None
    draft_status: DraftStatus | None = None

    @model_validator(mode="after")
    def _at_least_one(self) -> InterviewQuestionUpdateRequest:
        """校验面试题修改至少包含一个有效字段。

        参数：无；读取当前模型实例字段。

        返回：
        - InterviewQuestionUpdateRequest：校验通过时返回 self。

        【被谁调用】：Pydantic 模型校验后自动调用。
        【调用了谁】：getattr、all、ValueError。
        """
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
    """创建评语草稿请求。

    职责：要求结果编号、非空评语文本和证据编号列表。
    上游调用方：reviews 路由 create_comment。
    下游依赖：APIModel、Field。
    """

    result_id: str
    draft_text: str = Field(min_length=1)
    evidence_ids: list[str] = Field(default_factory=list)


class ReviewCommentUpdateRequest(APIModel):
    """修改或审核评语请求。

    职责：评语文本、证据、状态均可选，但至少提交一个字段。
    上游调用方：reviews 路由 update_comment。
    下游依赖：APIModel、model_validator。
    """

    draft_text: str | None = Field(default=None, min_length=1)
    evidence_ids: list[str] | None = None
    status: DraftStatus | None = None

    @model_validator(mode="after")
    def _at_least_one(self) -> ReviewCommentUpdateRequest:
        """校验评语修改至少包含文本、证据或状态之一。

        参数：无；读取当前模型实例字段。

        返回：
        - ReviewCommentUpdateRequest：校验通过时返回 self。

        【被谁调用】：Pydantic 模型校验后自动调用。
        【调用了谁】：None 判断、ValueError。
        """
        if self.draft_text is None and self.evidence_ids is None and self.status is None:
            raise ValueError("至少提供一个要修改的字段")
        return self


class ReviewCommentResponse(APIModel):
    """评语草稿响应。

    职责：返回评语编号、文本、证据、审核状态、审核人和时间。
    上游调用方：reviews._comment_to_response。
    下游依赖：APIModel。
    """

    comment_id: str
    result_id: str
    draft_text: str
    evidence_ids: list[str] = Field(default_factory=list)
    status: DraftStatus
    reviewer: str | None = None
    created_at: datetime
    updated_at: datetime
