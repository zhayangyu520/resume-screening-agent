"""审计事件统一记录和查询服务。

职责：
- 写入只追加的 AuditEvent，统一补齐 request_id/trace_id；
- 保存操作者、动作、任务、实体、输入/输出哈希和版本快照；
- 支持按任务、动作、实体和操作者筛选审计日志并分页；
- 支持 commit=False 与业务写入放在同一事务。

上游调用方：筛选、文件、岗位、复核、导出、认证等业务服务。
下游依赖：AuditEvent、ScreeningTask、User、request_context 和审计 Schema。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.request_context import get_request_id, get_trace_id
from app.models.audit import AuditEvent
from app.models.screening import ScreeningTask
from app.models.user import User
from app.schemas.audit import AuditEventResponse, AuditLogPage


class AuditServiceError(Exception):
    """审计查询业务异常，携带可映射为 HTTP 的状态码。

    职责：表达任务不存在等审计查询错误，避免审计服务直接依赖 FastAPI。
    上游调用方：audit 服务内部 raise；audit 路由捕获并转换为 HTTPException。
    下游依赖：无，仅保存 message 和 status_code。
    """

    def __init__(self, message: str, status_code: int = 400) -> None:
        """创建审计服务异常。

        参数：
        - message：可安全返回前端的错误说明；
        - status_code：建议的 HTTP 状态码，默认 400。

        返回：
        - None；异常实例由调用方抛出。

        【被谁调用】：audit 服务的业务校验分支。
        【调用了谁】：Exception.__init__。
        """
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def record_audit_event(
    db: Session,
    *,
    action: str,
    actor_id: int | None,
    entity_type: str | None = None,
    entity_id: str | None = None,
    task_id: int | None = None,
    input_hash: str | None = None,
    output_hash: str | None = None,
    detail_json: dict[str, Any] | None = None,
    model_version: str | None = None,
    prompt_version: str | None = None,
    rule_version: str | None = None,
    request_id: str | None = None,
    commit: bool = True,
) -> AuditEvent:
    """写入一条只追加审计事件，并按需与调用方事务一起提交。

    参数：
    - db：数据库 Session；
    - action：稳定的动作名称，例如 screening_task.created；
    - actor_id：操作者用户 ID，系统任务可为 None；
    - entity_type/entity_id：动作对象类型和业务编号；
    - task_id：关联筛选任务主键；
    - input_hash/output_hash：输入和输出内容哈希；
    - detail_json：脱敏后的动作详情；
    - model_version/prompt_version/rule_version：影响结果的口径版本；
    - request_id：可选追踪编号，未传时读取上下文；
    - commit：True 立即提交，False 只 flush 等待外层事务提交。

    返回：
    - AuditEvent：刚写入的审计 ORM 记录。

    【被谁调用】：所有需要记录审计的服务和路由。
    【调用了谁】：get_trace_id/get_request_id、AuditEvent、Session.add/flush/commit/refresh。
    """

    # 优先使用显式 request_id，其次 trace_id，最后退回当前请求上下文，保证审计能串联链路。
    resolved_trace_id = request_id or get_trace_id() or get_request_id()
    # 复制 detail 后再补 trace_id，避免直接修改调用方传入的字典。
    detail = dict(detail_json or {})
    if resolved_trace_id:
        detail.setdefault("trace_id", resolved_trace_id)

    event = AuditEvent(
        actor_id=actor_id,
        action=action,
        request_id=resolved_trace_id,
        task_id=task_id,
        entity_type=entity_type,
        entity_id=entity_id,
        input_hash=input_hash,
        output_hash=output_hash,
        detail_json=detail or None,
        model_version=model_version,
        prompt_version=prompt_version,
        rule_version=rule_version,
    )
    db.add(event)
    # commit=False 只 flush，让审计和业务写入处于同一事务；失败时一起回滚。
    if commit:
        db.commit()
        db.refresh(event)
    else:
        db.flush()
    return event


def list_audit_events(
    db: Session,
    *,
    task_code: str | None = None,
    action: str | None = None,
    entity_type: str | None = None,
    actor_id: int | None = None,
    page: int = 1,
    page_size: int = 50,
) -> AuditLogPage:
    """按过滤条件分页查询审计事件，并补齐用户名和任务编号。

    参数：
    - db：数据库 Session；
    - task_code：可选 TASK 编号过滤；
    - action：可选动作名过滤；
    - entity_type：可选实体类型过滤；
    - actor_id：可选操作者用户 ID；
    - page：页码，从 1 开始；
    - page_size：每页条数。

    返回：
    - AuditLogPage：总数、当前页脱敏审计事件和分页信息。

    【被谁调用】：audit 路由的 get_audit_logs。
    【调用了谁】：Session.scalar/scalars/get、AuditEventResponse、AuditLogPage。
    """

    # 所有过滤条件都只做等值筛选；任务编号先解析成主键，再做分页查询。
    conditions = []
    if task_code:
        task = db.scalar(select(ScreeningTask).where(ScreeningTask.task_code == task_code))
        if task is None:
            raise AuditServiceError("筛选任务不存在", 404)
        conditions.append(AuditEvent.task_id == task.id)
    if action:
        conditions.append(AuditEvent.action == action)
    if entity_type:
        conditions.append(AuditEvent.entity_type == entity_type)
    if actor_id is not None:
        conditions.append(AuditEvent.actor_id == actor_id)

    # 先统计总数再取当前页，按 id 倒序保证最新事件在前且结果稳定。
    total = int(db.scalar(select(func.count()).select_from(AuditEvent).where(*conditions)) or 0)
    events = list(
        db.scalars(
            select(AuditEvent)
            .where(*conditions)
            .order_by(AuditEvent.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    )
    items: list[AuditEventResponse] = []
    for event in events:
        # 审计查询时解析用户名和 TASK 编号，记录仍保留原始主键和脱敏详情。
        actor = db.get(User, event.actor_id) if event.actor_id is not None else None
        task = db.get(ScreeningTask, event.task_id) if event.task_id is not None else None
        items.append(
            AuditEventResponse(
                id=event.id,
                actor_id=event.actor_id,
                actor_username=actor.username if actor is not None else None,
                action=event.action,
                request_id=event.request_id,
                trace_id=event.request_id,
                task_id=event.task_id,
                task_code=task.task_code if task is not None else None,
                entity_type=event.entity_type,
                entity_id=event.entity_id,
                input_hash=event.input_hash,
                output_hash=event.output_hash,
                detail_json=event.detail_json,
                model_version=event.model_version,
                prompt_version=event.prompt_version,
                rule_version=event.rule_version,
                created_at=event.created_at,
            )
        )
    return AuditLogPage(total=total, items=items, page=page, page_size=page_size)
