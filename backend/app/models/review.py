"""人工复核、面试题和评语草稿 ORM 模型。"""

from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, Index, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, TimestampMixin


class ReviewAction(IdMixin, Base):
    """人工操作记录：字段修正、unknown 确认、人工处置和调整原因。"""

    __tablename__ = "review_actions"
    __table_args__ = (Index("ix_review_actions_result_created", "result_id", "created_at"),)

    result_id: Mapped[int] = mapped_column(
        ForeignKey("screening_results.id", ondelete="CASCADE"), index=True
    )
    actor_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    action_type: Mapped[str] = mapped_column(String(64), nullable=False)
    old_value_json: Mapped[dict | list | str | None] = mapped_column(JSON, nullable=True)
    new_value_json: Mapped[dict | list | str | None] = mapped_column(JSON, nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    confirmation_token: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class InterviewQuestion(IdMixin, TimestampMixin, Base):
    """面试题草稿：记录题型、考察点、关联 JD 条件和简历证据。"""

    __tablename__ = "interview_questions"

    result_id: Mapped[int] = mapped_column(
        ForeignKey("screening_results.id", ondelete="CASCADE"), index=True
    )
    question_type: Mapped[str] = mapped_column(String(32), nullable=False)
    question: Mapped[str] = mapped_column(Text, nullable=False)
    assessment_points_json: Mapped[list | None] = mapped_column(JSON, nullable=True)
    jd_requirement_ids_json: Mapped[list | None] = mapped_column(JSON, nullable=True)
    evidence_ids_json: Mapped[list | None] = mapped_column(JSON, nullable=True)
    answer_guidance: Mapped[str | None] = mapped_column(Text, nullable=True)
    draft_status: Mapped[str] = mapped_column(String(32), default="draft", nullable=False)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)


class ReviewComment(IdMixin, TimestampMixin, Base):
    """候选人评语草稿；必须由审核人员确认后才成为最终评语。"""

    __tablename__ = "review_comments"
    __table_args__ = (UniqueConstraint("result_id", name="uq_review_comments_result_id"),)

    result_id: Mapped[int] = mapped_column(
        ForeignKey("screening_results.id", ondelete="CASCADE"), index=True
    )
    draft_text: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_ids_json: Mapped[list | None] = mapped_column(JSON, nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="draft", nullable=False)
    reviewer_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
