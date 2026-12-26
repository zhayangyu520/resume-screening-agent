"""人工复核、面试题和评语草稿 ORM 模型。

职责：
- ReviewAction 保存每次人工动作的前后值、原因、操作人和确认令牌；
- InterviewQuestion 保存面试题草稿、考察点、关联 JD 条件和证据；
- ReviewComment 保存候选人唯一评语草稿及审核人、状态。
上游调用方：app.services.reviews 的复核、补录、面试题和评语服务。
下游依赖：screening_results/users 外键、Base/IdMixin/TimestampMixin 和 SQLAlchemy 约束。
"""

from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, Index, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, TimestampMixin


class ReviewAction(IdMixin, Base):
    """人工复核动作的不可变审计记录。

    职责：记录动作类型、前后值、原因、操作人和可选确认令牌；
    它补充 ResumeCorrection 等业务记录，为复核工作台提供时间线。
    上游调用方：app.services.reviews 的通用动作、条件确认、处置、补录和面试题服务。
    下游依赖：screening_results 与 users 外键。
    """

    __tablename__ = "review_actions"
    __table_args__ = (Index("ix_review_actions_result_created", "result_id", "created_at"),)

    result_id: Mapped[int] = mapped_column(
        ForeignKey("screening_results.id", ondelete="CASCADE"), index=True
    )
    actor_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    # action_type 取值由 Schema 限制；服务层根据它决定是否同步改写筛选结果。
    action_type: Mapped[str] = mapped_column(String(64), nullable=False)
    # 同时记录 old/new 值，避免只留最终状态而无法解释人工操作改了什么。
    old_value_json: Mapped[dict | list | str | None] = mapped_column(JSON, nullable=True)
    new_value_json: Mapped[dict | list | str | None] = mapped_column(JSON, nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    # 若动作来自 Agent 写操作确认，保存确认令牌的摘要/引用，便于审计链路关联。
    confirmation_token: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class InterviewQuestion(IdMixin, TimestampMixin, Base):
    """面试题草稿及其考察依据。

    职责：保存题型、题干、考察点、关联 JD 条件、证据编号和审批状态；
    approved/returned 状态代表审核人员的人工结论，不能被自动重生成覆盖。
    上游调用方：app.services.reviews 的面试题生成、修改、删除和查询服务。
    下游依赖：screening_results、users 外键和 JSON 评估字段。
    """

    __tablename__ = "interview_questions"

    result_id: Mapped[int] = mapped_column(
        ForeignKey("screening_results.id", ondelete="CASCADE"), index=True
    )
    # 题型为 project/skill/scenario；不同题型对应不同考察点模板。
    question_type: Mapped[str] = mapped_column(String(32), nullable=False)
    question: Mapped[str] = mapped_column(Text, nullable=False)
    assessment_points_json: Mapped[list | None] = mapped_column(JSON, nullable=True)
    # 保存 JD 条件编号和 EVID 证据编号，让每道题都能回答“为什么问这个”。
    jd_requirement_ids_json: Mapped[list | None] = mapped_column(JSON, nullable=True)
    evidence_ids_json: Mapped[list | None] = mapped_column(JSON, nullable=True)
    answer_guidance: Mapped[str | None] = mapped_column(Text, nullable=True)
    # draft 可再生成/删除；approved/returned 表示人工审核结论，删除和重生成受保护。
    draft_status: Mapped[str] = mapped_column(String(32), default="draft", nullable=False)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)


class ReviewComment(IdMixin, TimestampMixin, Base):
    """候选人唯一评语草稿及审核状态。

    职责：保存评语文本、引用证据、草稿/审批状态和审核人；
    通过 result_id 唯一约束保证一个筛选结果最多一条评语。
    上游调用方：app.services.reviews 的评语创建、读取和更新服务。
    下游依赖：screening_results、users 外键和唯一约束。
    """

    __tablename__ = "review_comments"
    __table_args__ = (UniqueConstraint("result_id", name="uq_review_comments_result_id"),)

    # 唯一约束放在 result_id 上：一个候选人结果只保存一份评语草稿，避免重复审核。
    result_id: Mapped[int] = mapped_column(
        ForeignKey("screening_results.id", ondelete="CASCADE"), index=True
    )
    draft_text: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_ids_json: Mapped[list | None] = mapped_column(JSON, nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="draft", nullable=False)
    # reviewer_id 记录最终审核人；退回后重新回到 draft 时由服务层清空。
    reviewer_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
