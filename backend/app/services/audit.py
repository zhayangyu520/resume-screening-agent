"""审计事件统一记录和查询服务。"""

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
    """审计查询业务异常。"""

    def __init__(self, message: str, status_code: int = 400) -> None:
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
    """写入一条只追加审计事件；敏感信息由调用方先掩码或省略。"""

    resolved_trace_id = request_id or get_trace_id() or get_request_id()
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
    """按任务、动作、实体和操作者筛选并分页返回审计事件。"""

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
