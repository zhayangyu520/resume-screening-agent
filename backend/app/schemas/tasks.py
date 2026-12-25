"""筛选任务列表 API Schema。"""

from __future__ import annotations

from datetime import datetime

from app.schemas.contracts import APIModel, TaskStatus


class ScreeningTaskListItem(APIModel):
    """任务列表摘要：只返回业务编码、快照版本和结果统计，不暴露内部主键。"""

    task_id: str
    status: TaskStatus
    progress: float
    job_code: str
    job_title: str
    job_version_no: int
    batch_code: str
    model_version: str
    prompt_version: str
    rule_version: str
    weight_version: str
    created_by: str
    result_count: int
    error_message: str | None = None
    retry_count: int = 0
    max_retries: int = 0
    last_error_code: str | None = None
    next_retry_at: datetime | None = None
    dead_lettered_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class ScreeningTaskListPage(APIModel):
    """筛选任务分页响应。"""

    total: int
    items: list[ScreeningTaskListItem]
    page: int = 1
    page_size: int = 20
