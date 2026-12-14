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
    if task_id not in _TASKS:
        raise HTTPException(status_code=404, detail="Task not found")
    return _TASKS[task_id]


@router.get("/{task_id}/results", response_model=ResultsPage)
def get_results(task_id: str) -> ResultsPage:
    if task_id not in _TASKS:
        raise HTTPException(status_code=404, detail="Task not found")
    return ResultsPage(
        task_id=task_id, total=1, items=[SAMPLE_RESULT.model_copy(update={"task_id": task_id})]
    )
