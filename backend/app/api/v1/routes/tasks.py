"""筛选任务接口：基于 MySQL 快照和结果表。"""

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_roles
from app.db.session import get_db
from app.schemas.auth import CurrentUser
from app.schemas.contracts import ResultsPage, ScreeningTaskCreate, TaskStatusResponse, UserRole
from app.schemas.tasks import ScreeningTaskListPage
from app.services.screening_tasks import (
    TaskServiceError,
    cancel_screening_task,
    create_task,
    get_task_by_code,
    list_task_results,
    list_tasks,
    retry_failed_screening_task,
    task_to_response,
)

router = APIRouter(prefix="/screening-tasks", tags=["screening-tasks"])
write_roles = require_roles(UserRole.RECRUITER, UserRole.ADMIN)


@router.get("", response_model=ScreeningTaskListPage)
def list_screening_tasks(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    _: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ScreeningTaskListPage:
    """按创建时间倒序返回真实任务列表，供工作台和结果入口使用。"""

    return list_tasks(db, page=page, page_size=page_size)


@router.post("", response_model=TaskStatusResponse, status_code=status.HTTP_202_ACCEPTED)
def create_screening_task(
    payload: ScreeningTaskCreate,
    current_user: CurrentUser = Depends(write_roles),
    db: Session = Depends(get_db),
) -> TaskStatusResponse:
    """按 job_code、版本号、batch_code 创建幂等筛选任务并冻结快照。"""

    try:
        task = create_task(db, payload, current_user.id)
    except TaskServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return task_to_response(db, task)


@router.post("/{task_id}/cancel", response_model=TaskStatusResponse)
def cancel_screening_task_endpoint(
    task_id: str,
    current_user: CurrentUser = Depends(write_roles),
    db: Session = Depends(get_db),
) -> TaskStatusResponse:
    """取消排队中或运行中的筛选任务，并写审计事件。"""

    try:
        task = cancel_screening_task(db, task_id, current_user.id)
    except TaskServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return task_to_response(db, task)


@router.post("/{task_id}/retry-failed", response_model=TaskStatusResponse)
def retry_failed_screening_task_endpoint(
    task_id: str,
    current_user: CurrentUser = Depends(write_roles),
    db: Session = Depends(get_db),
) -> TaskStatusResponse:
    """仅重新排队解析失败的文件；成功结果保持不变。"""

    try:
        task = retry_failed_screening_task(db, task_id, current_user.id)
    except TaskServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return task_to_response(db, task)


@router.get("/{task_id}", response_model=TaskStatusResponse)
def get_screening_task(
    task_id: str,
    _: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TaskStatusResponse:
    """按 task_code 查询筛选任务状态和快照。"""

    try:
        return task_to_response(db, get_task_by_code(db, task_id))
    except TaskServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.get("/{task_id}/results", response_model=ResultsPage)
def get_screening_results(
    task_id: str,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    _: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ResultsPage:
    """分页查询任务结果；无结果时返回空列表。"""

    try:
        return list_task_results(db, task_id, page=page, page_size=page_size)
    except TaskServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
