"""筛选链路的核心 ORM 模型：任务、候选人结果、证据与死信记录。

职责：
- 定义 screening_tasks 的任务快照、状态和自动重试字段；
- 定义 screening_results 的候选人评分、排名理由和人工处置字段；
- 定义 evidence 的原文证据位置，保证结论可追溯；
- 定义 dead_letter_tasks 的终态失败现场，供管理员重投或丢弃。

上游调用方：
- app.services 下的筛选执行器、筛选任务服务和死信服务；
- app.api.v1.routes 下的任务、结果、死信和管理接口；
- Alembic 迁移通过表名和字段名创建对应数据库结构。

下游依赖：
- app.models.base.Base / IdMixin / TimestampMixin：统一表基础和主键时间戳；
- SQLAlchemy mapped_column 与数据库约束：把业务约束落实到表结构。
"""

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
    """一次筛选任务的不可变输入快照和可变执行生命周期。

    职责：记录 JD/规则/模型版本、输入幂等键、当前状态和自动重试进度；
    历史版本字段保证后续修改岗位或规则不会改变旧任务的结果口径。
    上游调用方：screening_tasks 服务、screening_runner、dead_letters 服务和测试。
    下游依赖：job_versions、resume_batches、users 外键及 screening_results/evidence。
    """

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
    # 自动重试进度：retry_count 记录已安排的重试次数，max_retries 保存任务创建时的预算；
    # 显式保存预算可避免修改全局配置后改变正在执行任务的策略。
    retry_count: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    max_retries: Mapped[int] = mapped_column(
        Integer, default=3, server_default="3", nullable=False
    )
    # 错误码和下一次重试时间供前端展示“等待重试”，不把完整异常堆栈暴露给用户；
    # dead_lettered_at 表示任务已经进入终态死信，后续自动流程不会再重试。
    last_error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    dead_lettered_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)


class ScreeningResult(IdMixin, TimestampMixin, Base):
    """单个候选人的筛选结果，系统原始状态与人工处置分开保存。

    职责：保存规则/模型生成的资格判断、分项分数和排名理由；
    人工审核只修改 human_disposition，不覆盖原始算法结果，便于追溯。
    上游调用方：screening_runner 落库、结果查询路由、人工复核服务和测试。
    下游依赖：screening_tasks、resume_versions 外键及 evidence 原文证据。
    """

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
    """原文证据表：把字段、分数和结论绑定到简历原文位置与文件哈希。

    职责：记录引用片段、页码、段落、字符区间和源文件哈希，回答“为什么这样判断”；
    证据独立于结果行保存，便于多字段、多结论共用同一套可追溯依据。
    上游调用方：screening_runner 写入证据；结果详情和导出接口读取。
    下游依赖：screening_tasks、screening_results、files 外键和原文解析结果。
    """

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
    """Celery 自动重试耗尽或不可重试任务的持久化死信记录。

    职责：保存任务名、队列、参数快照、安全错误摘要、重试次数和人工处理状态；
    它是死信的数据库事实源，独立通知队列只用于告警观察。
    上游调用方：dead_letters 服务写入、查询和更新；死信管理路由读取。
    下游依赖：screening_tasks 与 users 外键；Celery 重投参数约定。
    """

    __tablename__ = "dead_letter_tasks"
    __table_args__ = (
        Index("ix_dead_letter_tasks_status_created", "status", "created_at"),
    )

    # task_id 允许为空：原任务被清理后仍保留死信现场；task_code 保存对外任务编号快照。
    task_id: Mapped[int | None] = mapped_column(
        ForeignKey("screening_tasks.id", ondelete="SET NULL"), index=True, nullable=True
    )
    task_code: Mapped[str | None] = mapped_column(String(36), index=True, nullable=True)
    # Celery ID 用于重复上报幂等；任务名、队列和参数快照用于管理员人工重投。
    celery_task_id: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)
    task_name: Mapped[str] = mapped_column(String(64), nullable=False)
    queue_name: Mapped[str] = mapped_column(String(64), nullable=False)
    args_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    kwargs_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    # error_code/error_type/error_message 是脱敏后的排障摘要，禁止写入原始异常堆栈。
    error_code: Mapped[str] = mapped_column(String(64), nullable=False)
    error_type: Mapped[str] = mapped_column(String(128), nullable=False)
    error_message: Mapped[str] = mapped_column(Text, nullable=False)
    retry_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    max_retries: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    # trace_id 关联 API、Worker 和人工处理审计；status 表示 dead_lettered/requeued/discarded。
    trace_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="dead_lettered", nullable=False)
    # 人工处理字段记录“谁在何时因为什么处理了死信”，用户删除后审计仍可保留。
    handled_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    handled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    handling_note: Mapped[str | None] = mapped_column(Text, nullable=True)