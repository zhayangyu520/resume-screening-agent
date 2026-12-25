"""筛选任务、筛选结果和原文证据 ORM 模型。"""

from datetime import datetime

from sqlalchemy import (
    JSON,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, TimestampMixin


class ScreeningTask(IdMixin, TimestampMixin, Base):
    """一次筛选任务的快照与生命周期，报告和审计都以任务为中心组织。"""

    __tablename__ = "screening_tasks"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_screening_tasks_idempotency_key"),
        Index("ix_screening_tasks_status_created", "status", "created_at"),
    )

    task_code: Mapped[str] = mapped_column(String(36), unique=True, index=True, nullable=False)
    job_version_id: Mapped[int] = mapped_column(ForeignKey("job_versions.id"), nullable=False)
    resume_batch_id: Mapped[int] = mapped_column(ForeignKey("resume_batches.id"), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="queued", index=True, nullable=False)
    progress: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    model_version: Mapped[str] = mapped_column(String(64), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(32), nullable=False)
    rule_version: Mapped[str] = mapped_column(String(32), nullable=False)
    weight_version: Mapped[str] = mapped_column(String(32), nullable=False)
    input_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(64), nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    retry_count: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    max_retries: Mapped[int] = mapped_column(
        Integer, default=3, server_default="3", nullable=False
    )
    last_error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    dead_lettered_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)


class ScreeningResult(IdMixin, TimestampMixin, Base):
    """单个候选人的筛选结果；系统原始状态与人工处置分开保存。"""

    __tablename__ = "screening_results"
    __table_args__ = (
        UniqueConstraint("task_id", "resume_version_id", name="uq_results_task_resume_version"),
        Index("ix_results_task_eligibility", "task_id", "eligibility"),
    )

    task_id: Mapped[int] = mapped_column(
        ForeignKey("screening_tasks.id", ondelete="CASCADE"), index=True
    )
    resume_version_id: Mapped[int] = mapped_column(ForeignKey("resume_versions.id"), nullable=False)
    candidate_code: Mapped[str] = mapped_column(String(36), index=True, nullable=False)
    eligibility: Mapped[str] = mapped_column(String(32), nullable=False)
    human_disposition: Mapped[str] = mapped_column(String(32), default="unreviewed", nullable=False)
    total_score: Mapped[float | None] = mapped_column(Numeric(5, 2), nullable=True)
    skill_score: Mapped[float | None] = mapped_column(Numeric(5, 2), nullable=True)
    experience_score: Mapped[float | None] = mapped_column(Numeric(5, 2), nullable=True)
    project_score: Mapped[float | None] = mapped_column(Numeric(5, 2), nullable=True)
    evidence_coverage: Mapped[float] = mapped_column(Numeric(4, 3), default=0.0, nullable=False)
    ranking_reasons_json: Mapped[list | None] = mapped_column(JSON, nullable=True)
    skill_matches_json: Mapped[list | None] = mapped_column(JSON, nullable=True)
    hard_conditions_json: Mapped[list | None] = mapped_column(JSON, nullable=True)
    profile_summary: Mapped[str | None] = mapped_column(Text, nullable=True)


class Evidence(IdMixin, Base):
    """原文证据表：把字段、分数和结论绑定到简历原文位置与文件哈希。"""

    __tablename__ = "evidence"
    __table_args__ = (Index("ix_evidence_result_field", "result_id", "field_key"),)

    task_id: Mapped[int] = mapped_column(
        ForeignKey("screening_tasks.id", ondelete="CASCADE"), index=True
    )
    result_id: Mapped[int | None] = mapped_column(
        ForeignKey("screening_results.id", ondelete="CASCADE"), nullable=True
    )
    field_key: Mapped[str] = mapped_column(String(255), nullable=False)
    quote: Mapped[str] = mapped_column(Text, nullable=False)
    page_no: Mapped[int | None] = mapped_column(Integer, nullable=True)
    paragraph_no: Mapped[int | None] = mapped_column(Integer, nullable=True)
    char_start: Mapped[int | None] = mapped_column(Integer, nullable=True)
    char_end: Mapped[int | None] = mapped_column(Integer, nullable=True)
    source_file_id: Mapped[int | None] = mapped_column(ForeignKey("files.id"), nullable=True)
    source_file_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source_type: Mapped[str] = mapped_column(String(32), default="model", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

class DeadLetterTask(IdMixin, TimestampMixin, Base):
    """Celery 自动重试耗尽或不可重试任务的持久化死信记录。"""

    __tablename__ = "dead_letter_tasks"
    __table_args__ = (
        Index("ix_dead_letter_tasks_status_created", "status", "created_at"),
    )

    task_id: Mapped[int | None] = mapped_column(
        ForeignKey("screening_tasks.id", ondelete="SET NULL"), index=True, nullable=True
    )
    task_code: Mapped[str | None] = mapped_column(String(36), index=True, nullable=True)
    celery_task_id: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)
    task_name: Mapped[str] = mapped_column(String(64), nullable=False)
    queue_name: Mapped[str] = mapped_column(String(64), nullable=False)
    args_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    kwargs_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    error_code: Mapped[str] = mapped_column(String(64), nullable=False)
    error_type: Mapped[str] = mapped_column(String(128), nullable=False)
    error_message: Mapped[str] = mapped_column(Text, nullable=False)
    retry_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    max_retries: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    trace_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="dead_lettered", nullable=False)
    handled_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    handled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    handling_note: Mapped[str | None] = mapped_column(Text, nullable=True)