"""管理员死信队列接口：查询列表、查看详情、人工重投和丢弃。

职责：
- 暴露仅管理员可访问的 /api/v1/admin/dead-letters 路由；
- 把 HTTP 请求转换为对 dead_letters 服务层的调用；
- 将服务层业务异常转换为稳定的 HTTP 响应，不把原始异常栈返回给前端；
- 只负责协议适配，不直接操作 ORM 或 Celery。

上游调用方：
- FastAPI 应用在注册 v1 路由时加载本模块；
- 管理员的死信管理页面通过浏览器调用这些接口。

下游依赖：
- app.api.deps.require_roles：校验 admin 角色；
- app.db.session.get_db：提供请求级数据库 Session；
- app.services.dead_letters：查询、重投、丢弃和脱敏视图；
- app.schemas.dead_letters：请求和响应数据契约。
"""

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
    """把内部筛选任务主键转换为前端可读的 TASK 业务编号。

    参数：
    - db：当前请求使用的 SQLAlchemy Session；
    - task_id：screening_tasks 主键，允许为 None（死信可能未关联任务）。

    返回：
    - str | None：任务存在时返回 task_code，否则返回 None。

    【被谁调用】：requeue_dead_letter_endpoint、discard_dead_letter_endpoint。
    【调用了谁】：Session.get(ScreeningTask)。
    """
    # 响应中不直接暴露数据库自增主键；死信本身可能来自已被清理的任务，因此要容忍 None。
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
    """管理员按状态分页查询死信任务。

    参数：
    - status：可选死信状态过滤条件；
    - page：页码，至少为 1；
    - page_size：每页条数，限制在 1 到 100；
    - _：管理员鉴权依赖，当前路由不直接使用其字段；
    - db：请求级数据库 Session。

    返回：
    - DeadLetterListPage：总数、当前页记录和分页元数据。

    【被谁调用】：FastAPI 处理 GET /api/v1/admin/dead-letters 时调用。
    【调用了谁】：list_dead_letters；DeadLetterListPage 构造响应。
    """
    # 状态枚举在路由层先完成 FastAPI 校验，再传字符串给服务层，避免非法状态进入 SQL。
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
    """管理员把一条死信重新投递到筛选队列。

    参数：
    - dead_letter_id：对外 DLQ 编号；
    - payload：可选的人工处理备注；
    - current_user：通过 admin_only 鉴权后的管理员；
    - db：请求级数据库 Session。

    返回：
    - DeadLetterActionResponse：死信编号、关联任务编号、新状态和提示消息。

    【被谁调用】：FastAPI 处理 POST /api/v1/admin/dead-letters/{id}/requeue 时调用。
    【调用了谁】：requeue_dead_letter、_task_code、DeadLetterActionResponse。
    """
    try:
        # 重投会先落库再向 Redis 派发；服务层负责状态冲突和派发失败补偿，
        # 路由层只负责把业务异常翻译成对应的 HTTP 状态码。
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
    """管理员把一条死信标记为不再处理。

    参数：
    - dead_letter_id：对外 DLQ 编号；
    - payload：可选的人工处理备注；
    - current_user：通过 admin_only 鉴权后的管理员；
    - db：请求级数据库 Session。

    返回：
    - DeadLetterActionResponse：死信编号、关联任务编号、新状态和提示消息。

    【被谁调用】：FastAPI 处理 POST /api/v1/admin/dead-letters/{id}/discard 时调用。
    【调用了谁】：discard_dead_letter、_task_code、DeadLetterActionResponse。
    """
    try:
        # 丢弃只改变死信的处理状态，原筛选任务保持 failed，因此返回文案要明确这一点。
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
    """管理员查看一条死信的脱敏详情。

    参数：
    - dead_letter_id：对外 DLQ 编号；
    - _：管理员鉴权依赖；
    - db：请求级数据库 Session。

    返回：
    - DeadLetterTaskView：不包含原始异常堆栈和敏感参数的死信视图。

    【被谁调用】：FastAPI 处理 GET /api/v1/admin/dead-letters/{id} 时调用。
    【调用了谁】：get_dead_letter、dead_letter_to_view。
    """
    try:
        # 详情查询和列表共用脱敏视图，确保人工处理接口不会意外暴露边界外的异常文本。
        row = get_dead_letter(db, dead_letter_id)
    except DeadLetterServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return dead_letter_to_view(db, row)