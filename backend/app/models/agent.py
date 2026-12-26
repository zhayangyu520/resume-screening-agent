"""Agent 会话、消息、工具调用和确认令牌 ORM 模型。

职责：保存线程上下文、消息历史、脱敏工具轨迹、一次性确认令牌和线程事件日志；不保存简历正文、
敏感明文或原始确认令牌。
上游调用方：services.agent、agent_events、agent_confirmations、agent 路由。
下游依赖：users/jobs/screening_tasks/agent_threads 外键和 SQLAlchemy Index/UniqueConstraint。
"""

from datetime import datetime

from sqlalchemy import (
    JSON,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, TimestampMixin


class AgentThread(IdMixin, TimestampMixin, Base):
    """一次招聘 Copilot 对话线程。

    职责：记录所属用户、可绑定岗位/任务/候选人、线程状态和创建时间；查询必须同时校验 user_id。
    上游调用方：agent.create/get_owned_agent_thread。
    下游依赖：
    users/jobs/screening_tasks 外键和 AgentMessage/ToolInvocation/ConfirmationToken/AgentEvent。
    """

    __tablename__ = "agent_threads"

    # 对外只暴露 THREAD 业务编号；数据库自增主键仅用于内部关联。
    thread_code: Mapped[str] = mapped_column(String(36), unique=True, index=True, nullable=False)
    # user_id 是线程归属边界，所有线程查询都必须同时按当前用户过滤。
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    job_id: Mapped[int | None] = mapped_column(
        ForeignKey("jobs.id", ondelete="SET NULL"), nullable=True
    )
    task_id: Mapped[int | None] = mapped_column(
        ForeignKey("screening_tasks.id", ondelete="SET NULL"), nullable=True
    )
    # 线程可携带当前候选人/结果上下文，供“这个候选人”等跨轮指代解析使用。
    candidate_code: Mapped[str | None] = mapped_column(String(36), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="active", nullable=False)


class AgentMessage(IdMixin, Base):
    """Agent 对话消息持久化记录。

    职责：保存 user/assistant 消息内容、意图和工具名，用于审计和页面恢复；不等同于长期记忆。
    上游调用方：agent.process_agent_message、agent_confirmations。
    下游依赖：agent_threads 外键。
    """

    __tablename__ = "agent_messages"

    thread_id: Mapped[int] = mapped_column(
        ForeignKey("agent_threads.id", ondelete="CASCADE"), index=True
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    # 消息内容用于页面恢复与审计，不直接作为长期记忆；上下文读取会限制最近条数并截断。
    content: Mapped[str] = mapped_column(Text, nullable=False)
    intent: Mapped[str | None] = mapped_column(String(64), nullable=True)
    tool_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class ToolInvocation(IdMixin, Base):
    """每次 Agent 工具调用的安全轨迹。

    职责：保存脱敏参数、结果摘要、状态、耗时和错误码；列表按 thread_id+created_at 建立索引。
    上游调用方：agent 的 on_tool_start/on_tool_complete、确认执行。
    下游依赖：agent_threads 外键和 Index。
    """

    __tablename__ = "tool_invocations"
    __table_args__ = (Index("ix_tool_invocations_thread_created", "thread_id", "created_at"),)

    thread_id: Mapped[int] = mapped_column(
        ForeignKey("agent_threads.id", ondelete="CASCADE"), index=True
    )
    tool_name: Mapped[str] = mapped_column(String(64), nullable=False)
    # 只保存白名单遮蔽后的参数和结果摘要，禁止把完整简历或敏感字段写入轨迹。
    arguments_masked_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    result_masked_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class ConfirmationToken(IdMixin, Base):
    """写操作确认令牌持久化记录。

    职责：数据库只保存 token_hash、用户/线程、计划和步骤绑定、动作、参数哈希、过期和 used_at；
    原始令牌不落库。
    上游调用方：agent_confirmations.issue_confirmation/execute_confirmation。
    下游依赖：users/agent_threads 外键、token_hash 唯一约束。
    """

    __tablename__ = "confirmation_tokens"
    __table_args__ = (UniqueConstraint("token_hash", name="uq_confirmation_tokens_token_hash"),)

    # 数据库只保存原始确认令牌的 SHA256，泄露数据库也无法直接重放原始令牌。
    token_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    thread_id: Mapped[int | None] = mapped_column(
        ForeignKey("agent_threads.id", ondelete="SET NULL"), nullable=True
    )
    plan_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    step_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    # 参数哈希绑定确认内容，执行时参数不一致会被拒绝。
    arguments_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    # expires_at 限制令牌有效窗口；used_at 标记一次性消费，成功执行后不可再次使用。
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class AgentEvent(IdMixin, Base):
    """Agent 线程事件日志。

    职责：只追加保存事件类型和 JSON 载荷，支持 SSE 有序推送、断线续传和页面恢复；
    按 thread_id+id 建索引。
    上游调用方：agent_events.append_agent_event。
    下游依赖：agent_threads 外键和 Index。
    """

    __tablename__ = "agent_events"
    __table_args__ = (Index("ix_agent_events_thread_id_id", "thread_id", "id"),)

    thread_id: Mapped[int] = mapped_column(
        ForeignKey("agent_threads.id", ondelete="CASCADE"), nullable=False
    )
    # 事件类型驱动前端进度、工具状态和计划步骤展示；payload 为脱敏 JSON。
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    payload_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
