"""筛选任务列表 API 数据契约。

职责：
- 定义任务列表的摘要字段，只返回业务编号、版本快照、状态和结果统计；
- 用分页对象统一返回总数、当前页条目和分页元数据；
- 为工作台、结果页和 Agent 工具提供稳定的任务列表结构。

上游调用方：app.services.screening_tasks.list_tasks、app.api.v1.routes.tasks。
下游依赖：app.schemas.contracts.APIModel、TaskStatus。
"""

from __future__ import annotations

from datetime import datetime

from app.schemas.contracts import APIModel, TaskStatus


class ScreeningTaskListItem(APIModel):
    """筛选任务列表摘要。

    职责：把任务、岗位、批次和重试状态压缩成一行列表数据，方便工作台展示；
    对外只暴露 TASK/JOB/BATCH 业务编号，不暴露数据库自增主键。
    上游调用方：screening_tasks.list_tasks 构造。
    下游依赖：APIModel、TaskStatus。
    """

    # task_id 是对外 TASK 编号；status/progress 驱动列表中的状态标签和进度条。
    task_id: str
    status: TaskStatus
    progress: float
    job_code: str
    job_title: str
    job_version_no: int
    batch_code: str
    # 四个版本字段是任务冻结快照：历史任务不会因后续 Prompt/规则升级而改变。
    model_version: str
    prompt_version: str
    rule_version: str
    weight_version: str
    created_by: str
    # result_count 是该任务已经落库的候选人数；error_message 是安全摘要，不是原始堆栈。
    result_count: int
    error_message: str | None = None
    # 重试字段用于展示自动重试进度、下一次等待时间和是否已经进入死信。
    retry_count: int = 0
    max_retries: int = 0
    last_error_code: str | None = None
    next_retry_at: datetime | None = None
    dead_lettered_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class ScreeningTaskListPage(APIModel):
    """筛选任务分页响应。

    职责：统一返回总数、当前页任务摘要和分页参数；
    前端无需再单独请求总数即可渲染分页器。
    上游调用方：screening_tasks.list_tasks。
    下游依赖：ScreeningTaskListItem、APIModel。
    """

    total: int
    items: list[ScreeningTaskListItem]
    # page/page_size 原样回显，便于前端确认服务端实际使用的分页口径。
    page: int = 1
    page_size: int = 20
