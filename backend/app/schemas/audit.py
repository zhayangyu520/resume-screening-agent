"""审计日志 API 数据契约。

职责：
- 定义单条审计事件的脱敏响应字段；
- 定义审计日志分页响应；
- 将数据库主键、业务编号和 trace_id 组合成前端可展示结构。

上游调用方：audit 服务 list_audit_events、audit 路由 response_model。
下游依赖：app.schemas.contracts.APIModel。
"""

from datetime import datetime

from app.schemas.contracts import APIModel


class AuditEventResponse(APIModel):
    """单条审计事件响应。

    职责：返回操作者、动作、任务/实体、哈希、脱敏详情和版本快照；
    detail_json 由调用方保证脱敏，schema 不负责还原原始敏感数据。
    上游调用方：list_audit_events。
    下游依赖：APIModel。
    """

    id: int
    actor_id: int | None = None
    actor_username: str | None = None
    action: str
    # request_id 与 trace_id 当前同值，保留两个字段以兼容旧前端和链路追踪语义。
    request_id: str | None = None
    trace_id: str | None = None
    task_id: int | None = None
    task_code: str | None = None
    entity_type: str | None = None
    entity_id: str | None = None
    input_hash: str | None = None
    output_hash: str | None = None
    # detail_json 必须是调用方已脱敏的审计上下文，不在此处保存简历正文或密钥。
    detail_json: dict | None = None
    model_version: str | None = None
    prompt_version: str | None = None
    rule_version: str | None = None
    created_at: datetime


class AuditLogPage(APIModel):
    """审计日志分页响应。

    职责：统一返回总数、当前页审计事件和分页参数。
    上游调用方：list_audit_events、audit 路由。
    下游依赖：APIModel、AuditEventResponse。
    """

    total: int
    items: list[AuditEventResponse]
    page: int = 1
    page_size: int = 50
