"""死信任务管理 API Schema。"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import Field

from app.schemas.contracts import APIModel


class DeadLetterStatus(StrEnum):
    """死信任务处理状态。"""

    DEAD_LETTERED = "dead_lettered"
    REQUEUED = "requeued"
    DISCARDED = "discarded"


class DeadLetterTaskView(APIModel):
    """死信任务的安全视图，不暴露原始异常文本和敏感参数。"""

    dead_letter_id: str
    task_id: str | None = None
    celery_task_id: str | None = None
    task_name: str
    queue_name: str
    args: list[Any] = Field(default_factory=list)
    error_code: str
    error_type: str
    error_message: str
    retry_count: int
    max_retries: int
    trace_id: str | None = None
    status: DeadLetterStatus
    handled_by: str | None = None
    handled_at: datetime | None = None
    handling_note: str | None = None
    created_at: datetime
    updated_at: datetime


class DeadLetterListPage(APIModel):
    """死信分页列表。"""

    total: int
    items: list[DeadLetterTaskView]
    page: int = 1
    page_size: int = 20


class DeadLetterActionRequest(APIModel):
    """死信人工处理备注。"""

    note: str | None = Field(default=None, max_length=500)


class DeadLetterActionResponse(APIModel):
    """死信重投或丢弃结果。"""

    dead_letter_id: str
    task_id: str | None = None
    status: DeadLetterStatus
    message: str