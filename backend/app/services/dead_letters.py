"""筛选任务死信队列服务：持久化、查询、人工重投与丢弃。"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.screening import DeadLetterTask, ScreeningTask
from app.models.user import User
from app.schemas.contracts import TaskStatus
from app.schemas.dead_letters import DeadLetterStatus, DeadLetterTaskView
from app.services.audit import record_audit_event
from app.services.task_resilience import TaskFailure

DEAD_LETTER_CODE_PREFIX = "DLQ-"


class DeadLetterServiceError(Exception):
    """死信任务业务异常，携带 HTTP 状态码。"""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _dead_letter_code(row_id: int) -> str:
    return f"{DEAD_LETTER_CODE_PREFIX}{row_id}"


def _parse_dead_letter_code(code: str) -> int:
    if not code.upper().startswith(DEAD_LETTER_CODE_PREFIX):
        raise DeadLetterServiceError("死信任务不存在", 404)
    raw = code[len(DEAD_LETTER_CODE_PREFIX) :]
    try:
        row_id = int(raw)
    except ValueError as exc:
        raise DeadLetterServiceError("死信任务不存在", 404) from exc
    if row_id <= 0:
        raise DeadLetterServiceError("死信任务不存在", 404)
    return row_id


def dead_letter_to_view(db: Session, row: DeadLetterTask) -> DeadLetterTaskView:
    """把死信 ORM 行转换为脱敏 API 视图。"""

    task = db.get(ScreeningTask, row.task_id) if row.task_id is not None else None
    handler = db.get(User, row.handled_by_user_id) if row.handled_by_user_id is not None else None
    return DeadLetterTaskView(
        dead_letter_id=_dead_letter_code(row.id),
        task_id=task.task_code if task is not None else row.task_code,
        celery_task_id=row.celery_task_id,
        task_name=row.task_name,
        queue_name=row.queue_name,
        args=list(row.args_json or []),
        error_code=row.error_code,
        error_type=row.error_type,
        error_message=row.error_message,
        retry_count=row.retry_count,
        max_retries=row.max_retries,
        trace_id=row.trace_id,
        status=DeadLetterStatus(row.status),
        handled_by=handler.username if handler is not None else None,
        handled_at=row.handled_at,
        handling_note=row.handling_note,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def record_dead_letter(
    db: Session,
    *,
    task_id: int,
    task_name: str,
    queue_name: str,
    args: list[Any],
    kwargs: dict[str, Any],
    exc: Exception,
    failure: TaskFailure,
    retry_count: int,
    max_retries: int,
    celery_task_id: str | None = None,
    trace_id: str | None = None,
) -> tuple[DeadLetterTask, bool]:
    """持久化终态失败；相同 Celery 任务重复上报时幂等返回已有记录。"""

    if celery_task_id:
        existing = db.scalar(
            select(DeadLetterTask)
            .where(DeadLetterTask.celery_task_id == celery_task_id)
            .order_by(DeadLetterTask.id.desc())
            .limit(1)
        )
        if existing is not None:
            return existing, False

    task = db.get(ScreeningTask, task_id)
    linked_task_id = task.id if task is not None else None
    now = datetime.now(UTC)
    if failure.retryable and max_retries > 0 and retry_count >= max_retries:
        safe_message = f"自动重试 {retry_count} 次后仍未成功，任务已进入死信队列。"
    else:
        safe_message = f"{failure.message} 任务已进入死信队列，需人工处理。"

    row = DeadLetterTask(
        task_id=linked_task_id,
        task_code=task.task_code if task is not None else None,
        celery_task_id=celery_task_id,
        task_name=task_name[:64],
        queue_name=queue_name[:64],
        args_json=list(args),
        kwargs_json=dict(kwargs),
        error_code=failure.error_code,
        error_type=type(exc).__name__[:128],
        error_message=safe_message,
        retry_count=max(0, int(retry_count)),
        max_retries=max(0, int(max_retries)),
        trace_id=trace_id,
        status=DeadLetterStatus.DEAD_LETTERED.value,
    )
    db.add(row)
    db.flush()

    if task is not None:
        task.status = TaskStatus.FAILED.value
        task.error_message = safe_message
        task.retry_count = max(0, int(retry_count))
        task.max_retries = max(0, int(max_retries))
        task.last_error_code = failure.error_code
        task.next_retry_at = None
        task.dead_lettered_at = now

    record_audit_event(
        db,
        actor_id=task.created_by if task is not None else None,
        action="screening_task.dead_lettered",
        entity_type="screening_task" if task is not None else "dead_letter_task",
        entity_id=task.task_code if task is not None else _dead_letter_code(row.id),
        task_id=linked_task_id,
        input_hash=task.input_hash if task is not None else None,
        detail_json={
            "dead_letter_id": _dead_letter_code(row.id),
            "celery_task_id": celery_task_id,
            "queue_name": queue_name,
            "error_code": failure.error_code,
            "retry_count": row.retry_count,
            "max_retries": row.max_retries,
            "trace_id": trace_id,
        },
        model_version=task.model_version if task is not None else None,
        prompt_version=task.prompt_version if task is not None else None,
        rule_version=task.rule_version if task is not None else None,
        commit=False,
    )
    db.commit()
    db.refresh(row)
    return row, True


def list_dead_letters(
    db: Session,
    *,
    status: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> tuple[int, list[DeadLetterTaskView]]:
    """分页查询死信任务。"""

    conditions = []
    if status:
        try:
            normalized = DeadLetterStatus(status).value
        except ValueError as exc:
            raise DeadLetterServiceError("死信状态不合法", 422) from exc
        conditions.append(DeadLetterTask.status == normalized)
    total = int(
        db.scalar(select(func.count()).select_from(DeadLetterTask).where(*conditions)) or 0
    )
    rows = list(
        db.scalars(
            select(DeadLetterTask)
            .where(*conditions)
            .order_by(DeadLetterTask.created_at.desc(), DeadLetterTask.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    )
    return total, [dead_letter_to_view(db, row) for row in rows]


def get_dead_letter(db: Session, dead_letter_code: str) -> DeadLetterTask:
    row = db.get(DeadLetterTask, _parse_dead_letter_code(dead_letter_code))
    if row is None:
        raise DeadLetterServiceError("死信任务不存在", 404)
    return row


def requeue_dead_letter(
    db: Session,
    dead_letter_code: str,
    actor_id: int,
    *,
    note: str | None = None,
) -> DeadLetterTask:
    """由管理员把死信任务重新投递到原筛选队列；派发失败时回滚状态。"""

    row = get_dead_letter(db, dead_letter_code)
    if row.status != DeadLetterStatus.DEAD_LETTERED.value:
        raise DeadLetterServiceError("该死信任务已处理，不能重复重投", 409)
    task = db.get(ScreeningTask, row.task_id) if row.task_id is not None else None
    if task is None:
        raise DeadLetterServiceError("死信关联的筛选任务不存在，无法重投", 409)

    previous_error = task.error_message
    previous_retry_count = task.retry_count
    previous_max_retries = task.max_retries
    previous_last_error_code = task.last_error_code
    previous_dead_lettered_at = task.dead_lettered_at
    retry_failed_only = bool(len(row.args_json or []) >= 2 and row.args_json[1])
    now = datetime.now(UTC)

    row.status = DeadLetterStatus.REQUEUED.value
    row.handled_by_user_id = actor_id
    row.handled_at = now
    row.handling_note = (note or "").strip()[:500] or None
    task.status = TaskStatus.QUEUED.value
    task.progress = 0.0
    task.error_message = None
    task.retry_count = 0
    task.max_retries = settings.task_max_retries
    task.last_error_code = None
    task.next_retry_at = None
    task.dead_lettered_at = None
    record_audit_event(
        db,
        actor_id=actor_id,
        action="screening_task.dead_letter_requeued",
        entity_type="screening_task",
        entity_id=task.task_code,
        task_id=task.id,
        input_hash=task.input_hash,
        detail_json={
            "dead_letter_id": _dead_letter_code(row.id),
            "retry_failed_only": retry_failed_only,
        },
        model_version=task.model_version,
        prompt_version=task.prompt_version,
        rule_version=task.rule_version,
        commit=False,
    )
    db.commit()
    db.refresh(row)

    from app.services.screening_tasks import _dispatch_screening_task

    try:
        _dispatch_screening_task(task.id, retry_failed_only=retry_failed_only)
    except Exception as exc:
        failed_row = db.get(DeadLetterTask, row.id)
        failed_task = db.get(ScreeningTask, task.id)
        if failed_row is not None:
            failed_row.status = DeadLetterStatus.DEAD_LETTERED.value
            failed_row.handled_by_user_id = None
            failed_row.handled_at = None
            failed_row.handling_note = None
        if failed_task is not None:
            failed_task.status = TaskStatus.FAILED.value
            failed_task.error_message = previous_error
            failed_task.retry_count = previous_retry_count
            failed_task.max_retries = previous_max_retries
            failed_task.last_error_code = previous_last_error_code
            failed_task.next_retry_at = None
            failed_task.dead_lettered_at = previous_dead_lettered_at
            record_audit_event(
                db,
                actor_id=actor_id,
                action="screening_task.dead_letter_requeue_failed",
                entity_type="screening_task",
                entity_id=failed_task.task_code,
                task_id=failed_task.id,
                input_hash=failed_task.input_hash,
                detail_json={
                    "dead_letter_id": (
                        _dead_letter_code(failed_row.id)
                        if failed_row is not None
                        else dead_letter_code
                    ),
                    "error_type": type(exc).__name__,
                },
                model_version=failed_task.model_version,
                prompt_version=failed_task.prompt_version,
                rule_version=failed_task.rule_version,
                commit=False,
            )
        db.commit()
        raise DeadLetterServiceError(
            "死信任务重投派发失败，已恢复死信状态，请稍后重试", 503
        ) from exc
    db.refresh(row)
    return row


def discard_dead_letter(
    db: Session,
    dead_letter_code: str,
    actor_id: int,
    *,
    note: str | None = None,
) -> DeadLetterTask:
    """标记死信任务不再处理；原筛选任务保持 failed，保留审计。"""

    row = get_dead_letter(db, dead_letter_code)
    if row.status != DeadLetterStatus.DEAD_LETTERED.value:
        raise DeadLetterServiceError("该死信任务已处理，不能重复丢弃", 409)
    row.status = DeadLetterStatus.DISCARDED.value
    row.handled_by_user_id = actor_id
    row.handled_at = datetime.now(UTC)
    row.handling_note = (note or "").strip()[:500] or None
    task = db.get(ScreeningTask, row.task_id) if row.task_id is not None else None
    record_audit_event(
        db,
        actor_id=actor_id,
        action="screening_task.dead_letter_discarded",
        entity_type="screening_task" if task is not None else "dead_letter_task",
        entity_id=task.task_code if task is not None else _dead_letter_code(row.id),
        task_id=task.id if task is not None else None,
        input_hash=task.input_hash if task is not None else None,
        detail_json={
            "dead_letter_id": _dead_letter_code(row.id),
            "error_code": row.error_code,
            "retry_count": row.retry_count,
        },
        model_version=task.model_version if task is not None else None,
        prompt_version=task.prompt_version if task is not None else None,
        rule_version=task.rule_version if task is not None else None,
        commit=False,
    )
    db.commit()
    db.refresh(row)
    return row
