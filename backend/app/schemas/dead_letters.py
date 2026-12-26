"""死信任务管理 API 的数据契约：状态、视图、分页和人工操作请求/响应。

职责：
- 统一约束管理员死信接口的输入字段和序列化字段；
- 通过视图模型限制对外暴露的现场信息，避免原始异常和敏感参数外泄；
- 为路由、服务层和前端提供稳定的字段名。

上游调用方：
- app.api.v1.routes.dead_letters：声明 response_model 和解析请求体；
- app.services.dead_letters：构造 DeadLetterTaskView 返回给路由。

下游依赖：
- app.schemas.contracts.APIModel：统一 Pydantic 配置；
- pydantic.Field：字段长度与默认值约束。
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import Field

from app.schemas.contracts import APIModel


class DeadLetterStatus(StrEnum):
    """死信任务的三种人工处理状态。

    职责：限制数据库状态值、服务层过滤参数和前端展示状态为同一组枚举。
    上游调用方：dead_letters 服务、dead_letters 路由和测试。
    下游依赖：Python StrEnum，无需数据库或网络依赖。
    """

    DEAD_LETTERED = "dead_lettered"
    REQUEUED = "requeued"
    DISCARDED = "discarded"


class DeadLetterTaskView(APIModel):
    """死信任务的安全 API 视图。

    职责：把死信记录整理成前端可展示的字段，只提供安全错误摘要，
    不直接暴露 ORM 主键、原始异常堆栈或可能含敏感路径的参数内容。
    上游调用方：dead_letter_to_view 构造；dead_letters 路由作为响应模型返回。
    下游依赖：APIModel、DeadLetterStatus、Pydantic 序列化。
    """

    # 对外使用 DLQ 编号和 TASK 编号，避免前端依赖数据库内部自增主键。
    dead_letter_id: str
    task_id: str | None = None
    celery_task_id: str | None = None
    task_name: str
    queue_name: str
    args: list[Any] = Field(default_factory=list)
    error_code: str
    # 只展示安全的错误码、异常类名和入库摘要，不展示 str(exc) 或堆栈。
    error_type: str
    error_message: str
    retry_count: int
    max_retries: int
    # trace_id 用于把管理员操作和 Worker 失败日志串起来，便于排查同一次执行。
    trace_id: str | None = None
    status: DeadLetterStatus
    handled_by: str | None = None
    handled_at: datetime | None = None
    handling_note: str | None = None
    created_at: datetime
    updated_at: datetime


class DeadLetterListPage(APIModel):
    """死信分页列表响应。

    职责：同时返回总数、当前页条目和分页元数据，前端据此渲染分页器。
    上游调用方：dead_letters.get_dead_letters 路由。
    下游依赖：DeadLetterTaskView、APIModel。
    """

    total: int
    items: list[DeadLetterTaskView]
    page: int = 1
    page_size: int = 20


class DeadLetterActionRequest(APIModel):
    """管理员重投或丢弃死信时可选提交的处理备注。

    职责：限制备注长度，避免超长文本污染审计详情或接口响应。
    上游调用方：dead_letters 路由解析请求体。
    下游依赖：Pydantic Field 的长度约束。
    """

    note: str | None = Field(default=None, max_length=500)


class DeadLetterActionResponse(APIModel):
    """死信重投或丢弃后的操作结果。

    职责：向前端确认目标死信、关联任务和新状态，并给出可展示的中文结果。
    上游调用方：dead_letters 路由构造并返回。
    下游依赖：DeadLetterStatus、APIModel。
    """

    dead_letter_id: str
    task_id: str | None = None
    status: DeadLetterStatus
    message: str