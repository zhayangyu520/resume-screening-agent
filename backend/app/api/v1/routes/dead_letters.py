"""管理员死信队列接口：查询、人工重投和丢弃。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.api.deps import require_roles
from app.db.session import get_db
from app.models.screening import ScreeningTask
from app.schemas.auth import CurrentUser
from app.schemas.contracts import UserRole
from app.schemas.dead_letters import (
    DeadLetterActionRequest,
    DeadLetterActionResponse,
    DeadLetterListPage,
    DeadLetterStatus,
    DeadLetterTaskView,
)
from app.services.dead_letters import (
    DeadLetterServiceError,
    dead_letter_to_view,
    discard_dead_letter,
    get_dead_letter,
    list_dead_letters,
    requeue_dead_letter,
)

router = APIRouter(prefix="/admin/dead-letters", tags=["admin-dead-letters"])
admin_only = require_roles(UserRole.ADMIN)


def _task_code(db: Session, task_id: int | None) -> str | None:
    if task_id is None:
        return None
    task = db.get(ScreeningTask, task_id)
    return task.task_code if task is not None else None


@router.get("", response_model=DeadLetterListPage)
def get_dead_letters(
    status: DeadLetterStatus | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    _: CurrentUser = Depends(admin_only),
    db: Session = Depends(get_db),
) -> DeadLetterListPage:
    """管理员分页查询死信任务。"""

    total, items = list_dead_letters(
        db,
        status=status.value if status is not None else None,
        page=page,
        page_size=page_size,
    )
    return DeadLetterListPage(total=total, items=items, page=page, page_size=page_size)


@router.post("/{dead_letter_id}/requeue", response_model=DeadLetterActionResponse)
def requeue_dead_letter_endpoint(
    dead_letter_id: str,
    payload: DeadLetterActionRequest | None = None,
    current_user: CurrentUser = Depends(admin_only),
    db: Session = Depends(get_db),
) -> DeadLetterActionResponse:
    """管理员把死信任务重新投递到筛选队列。"""

    try:
        row = requeue_dead_letter(
            db,
            dead_letter_id,
            current_user.id,
            note=payload.note if payload is not None else None,
        )
    except DeadLetterServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return DeadLetterActionResponse(
        dead_letter_id=dead_letter_id,
        task_id=_task_code(db, row.task_id),
        status=DeadLetterStatus(row.status),
        message="死信任务已重新投递到筛选队列",
    )


@router.post("/{dead_letter_id}/discard", response_model=DeadLetterActionResponse)
def discard_dead_letter_endpoint(
    dead_letter_id: str,
    payload: DeadLetterActionRequest | None = None,
    current_user: CurrentUser = Depends(admin_only),
    db: Session = Depends(get_db),
) -> DeadLetterActionResponse:
    """管理员标记死信任务不再处理。"""

    try:
        row = discard_dead_letter(
            db,
            dead_letter_id,
            current_user.id,
            note=payload.note if payload is not None else None,
        )
    except DeadLetterServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return DeadLetterActionResponse(
        dead_letter_id=dead_letter_id,
        task_id=_task_code(db, row.task_id),
        status=DeadLetterStatus(row.status),
        message="死信任务已丢弃，原筛选任务保持失败状态",
    )


@router.get("/{dead_letter_id}", response_model=DeadLetterTaskView)
def get_dead_letter_endpoint(
    dead_letter_id: str,
    _: CurrentUser = Depends(admin_only),
    db: Session = Depends(get_db),
) -> DeadLetterTaskView:
    """管理员查看单条死信详情。"""

    try:
        row = get_dead_letter(db, dead_letter_id)
    except DeadLetterServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return dead_letter_to_view(db, row)