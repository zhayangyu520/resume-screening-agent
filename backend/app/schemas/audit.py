"""审计日志 API Schema。"""

from datetime import datetime

from app.schemas.contracts import APIModel


class AuditEventResponse(APIModel):
    """单条审计事件响应，只返回脱敏详情，不返回原始敏感数据。"""

    id: int
    actor_id: int | None = None
    actor_username: str | None = None
    action: str
    request_id: str | None = None
    trace_id: str | None = None
    task_id: int | None = None
    task_code: str | None = None
    entity_type: str | None = None
    entity_id: str | None = None
    input_hash: str | None = None
    output_hash: str | None = None
    detail_json: dict | None = None
    model_version: str | None = None
    prompt_version: str | None = None
    rule_version: str | None = None
    created_at: datetime


class AuditLogPage(APIModel):
    """审计日志分页响应。"""

    total: int
    items: list[AuditEventResponse]
    page: int = 1
    page_size: int = 50
