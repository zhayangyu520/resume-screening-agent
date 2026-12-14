"""筛选任务接口：当前提供内存 mock 任务创建、状态查询和结果查询。"""

from datetime import UTC, datetime
from uuid import uuid4

from fastapi import APIRouter, HTTPException, status

from app.mock_data import SAMPLE_RESULT, SAMPLE_SNAPSHOT
from app.schemas.contracts import ResultsPage, ScreeningTaskCreate, TaskStatus, TaskStatusResponse

router = APIRouter(prefix="/screening-tasks", tags=["screening-tasks"])

_TASKS: dict[str, TaskStatusResponse] = {
    "TASK-20261214-001": TaskStatusResponse(
        task_id="TASK-20261214-001",
        status=TaskStatus.COMPLETED,
        progress=1.0,
        snapshot=SAMPLE_SNAPSHOT,
        created_at=datetime(2026, 12, 14, 1, 0, tzinfo=UTC),
        updated_at=datetime(2026, 12, 14, 1, 5, tzinfo=UTC),
    )
}


@router.post("", response_model=TaskStatusResponse, status_code=status.HTTP_202_ACCEPTED)
def create_task(payload: ScreeningTaskCreate) -> TaskStatusResponse:
    """创建筛选任务骨架并返回排队状态；后续由 Celery Worker 执行真实流程。"""
    now = datetime.now(UTC)
    task_id = f"TASK-{uuid4().hex[:12].upper()}"
    snapshot = SAMPLE_SNAPSHOT.model_copy(
        update={
            "job_version_id": payload.job_version_id,
            "resume_batch_id": payload.resume_batch_id,
        }
    )
    task = TaskStatusResponse(
        task_id=task_id,
        status=TaskStatus.QUEUED,
        progress=0.0,
        snapshot=snapshot,
        created_at=now,
        updated_at=now,
    )
    _TASKS[task_id] = task
    return task


@router.get("/{task_id}", response_model=TaskStatusResponse)
def get_task(task_id: str) -> TaskStatusResponse:
    """按任务编号返回任务状态和版本快照。"""
    if task_id not in _TASKS:
        raise HTTPException(status_code=404, detail="Task not found")
    return _TASKS[task_id]


@router.get("/{task_id}/results", response_model=ResultsPage)
def get_results(task_id: str) -> ResultsPage:
    """返回指定任务的候选人筛选结果，当前使用 mock 结果。"""
    if task_id not in _TASKS:
        raise HTTPException(status_code=404, detail="Task not found")
    return ResultsPage(
        task_id=task_id, total=1, items=[SAMPLE_RESULT.model_copy(update={"task_id": task_id})]
    )
