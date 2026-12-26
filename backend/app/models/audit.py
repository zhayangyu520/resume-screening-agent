"""全流程审计事件 ORM 模型。

职责：只追加保存操作者、动作、追踪编号、任务/实体、哈希、脱敏详情和版本；
审计表不保存简历正文或敏感明文。
上游调用方：app.services.audit.record_audit_event。
下游依赖：users 外键、Base/IdMixin、SQLAlchemy JSON/Index。
"""

from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, Index, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin


class AuditEvent(IdMixin, Base):
    """只追加的审计事件记录。

    职责：记录动作发生者、动作名、请求/trace 编号、任务和实体的关联信息；
    input_hash/output_hash 让导出和结果写入可以校验内容是否一致。
    上游调用方：audit.record_audit_event。
    下游依赖：users 外键、任务主键逻辑关联和 task_id/created_at 索引。
    """

    __tablename__ = "audit_events"
    __table_args__ = (Index("ix_audit_events_task_created", "task_id", "created_at"),)

    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    action: Mapped[str] = mapped_column(String(128), nullable=False)
    # request_id 建索引用于按请求/trace 反查同一次 API 或 Worker 的全链路事件。
    request_id: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)
    # task_id 逻辑关联筛选任务，便于按任务过滤；模型不设置级联删除以保留历史审计。
    task_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    entity_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    entity_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # 输入/输出哈希用于校验同一业务对象的版本和导出内容是否发生漂移。
    input_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    output_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # 只保存脱敏摘要；审计表是业务事实记录，不应包含敏感明文。
    detail_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    model_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    prompt_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    rule_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
