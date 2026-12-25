"""筛选任务快照、幂等创建和结果查询服务。"""

from __future__ import annotations

import json
from hashlib import sha256
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agent.prompts.registry import get_active_prompt
from app.core.config import settings
from app.core.request_context import get_trace_id, new_trace_id
from app.models.job import Job, JobVersion
from app.models.resume import ResumeBatch, ResumeVersion
from app.models.screening import Evidence, ScreeningTask
from app.models.screening import ScreeningResult as ScreeningResultRow
from app.models.user import User
from app.schemas.contracts import (
    EvidenceRef,
    EvidenceSourceType,
    HardConditionResult,
    HumanDisposition,
    ParseStatus,
    ResultsPage,
    ScoreBreakdown,
    ScreeningEligibility,
    ScreeningResult,
    ScreeningTaskCreate,
    SkillMatchItem,
    TaskSnapshot,
    TaskStatus,
    TaskStatusResponse,
)
from app.schemas.tasks import ScreeningTaskListItem, ScreeningTaskListPage
from app.services.audit import record_audit_event
from app.services.files import FileServiceError, get_batch_by_code
from app.services.jobs import JobServiceError, get_job_version


class TaskServiceError(Exception):
    """筛选任务服务业务异常。"""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _resume_prompt_version() -> str:
    """返回当前配置选中的简历抽取 Prompt 版本。"""

    return get_active_prompt("resume_extraction", settings.resume_prompt_version).version


def compute_input_hash(
    *, job_code: str, job_version_no: int, batch_code: str, rule_version: str, weight_version: str
) -> str:
    """计算任务输入快照哈希，用于审计和判断相同输入。"""

    raw = json.dumps(
        {
            "job_code": job_code,
            "job_version_no": job_version_no,
            "batch_code": batch_code,
            "model_version": settings.llm_model,
            "prompt_version": _resume_prompt_version(),
            "rule_version": rule_version,
            "weight_version": weight_version,
        },
        ensure_ascii=False,
        sort_keys=True,
    )
    return sha256(raw.encode("utf-8")).hexdigest()


def get_task_by_code(db: Session, task_code: str) -> ScreeningTask:
    """按对外 task_code 查询任务，不存在时返回 404。"""

    task = db.scalar(select(ScreeningTask).where(ScreeningTask.task_code == task_code))
    if task is None:
        raise TaskServiceError("筛选任务不存在", 404)
    return task


def _dispatch_screening_task(task_id: int, *, retry_failed_only: bool = False) -> None:
    """把已持久化的任务派发给 Celery Worker；测试环境由配置关闭。"""

    if not settings.task_dispatch_enabled:
        return
    try:
        from app.worker import run_screening_task

        trace_id = get_trace_id() or new_trace_id()
        args = [task_id, True] if retry_failed_only else [task_id]
        run_screening_task.apply_async(
            args=args,
            headers={"trace_id": trace_id},
        )
    except Exception as exc:
        message = (
            "失败文件重试已入队但派发 Worker 失败，请稍后重试"
            if retry_failed_only
            else "任务已创建但派发 Worker 失败，请稍后使用相同幂等键重试"
        )
        raise TaskServiceError(message, 503) from exc


def create_task(db: Session, payload: ScreeningTaskCreate, created_by: int) -> ScreeningTask:
    """按业务编码解析外键并创建幂等筛选任务。"""

    existing = db.scalar(
        select(ScreeningTask).where(ScreeningTask.idempotency_key == payload.idempotency_key)
    )
    if existing is not None:
        if existing.created_by != created_by:
            raise TaskServiceError("幂等键已被其他用户使用", 409)
        record_audit_event(
            db,
            actor_id=created_by,
            action="screening_task.idempotent_hit",
            entity_type="screening_task",
            entity_id=existing.task_code,
            task_id=existing.id,
            input_hash=existing.input_hash,
            detail_json={"idempotency_key": payload.idempotency_key},
            model_version=existing.model_version,
            prompt_version=existing.prompt_version,
            rule_version=existing.rule_version,
        )
        if existing.status == TaskStatus.QUEUED.value:
            _dispatch_screening_task(existing.id)
        return existing

    try:
        job, job_version = get_job_version(db, payload.job_code, payload.job_version_no)
        batch = get_batch_by_code(db, payload.batch_code)
    except (JobServiceError, FileServiceError) as exc:
        raise TaskServiceError(exc.message, exc.status_code) from exc

    rule_version = job_version.rule_version
    input_hash = compute_input_hash(
        job_code=job.job_code,
        job_version_no=job_version.version_no,
        batch_code=batch.batch_code,
        rule_version=rule_version,
        weight_version=payload.weight_profile_id,
    )
    task = ScreeningTask(
        task_code=f"TASK-{uuid4().hex[:12].upper()}",
        job_version_id=job_version.id,
        resume_batch_id=batch.id,
        status=TaskStatus.QUEUED.value,
        progress=0.0,
        model_version=settings.llm_model,
        prompt_version=_resume_prompt_version(),
        rule_version=rule_version,
        weight_version=payload.weight_profile_id,
        input_hash=input_hash,
        idempotency_key=payload.idempotency_key,
        retry_count=0,
        max_retries=settings.task_max_retries,
        created_by=created_by,
    )
    db.add(task)
    db.commit()
    db.refresh(task)
    record_audit_event(
        db,
        actor_id=created_by,
        action="screening_task.created",
        entity_type="screening_task",
        entity_id=task.task_code,
        task_id=task.id,
        input_hash=task.input_hash,
        detail_json={
            "job_code": job.job_code,
            "job_version_no": job_version.version_no,
            "batch_code": batch.batch_code,
            "weight_version": task.weight_version,
        },
        model_version=task.model_version,
        prompt_version=task.prompt_version,
        rule_version=task.rule_version,
    )
    _dispatch_screening_task(task.id)
    return task


def _failed_result_count(db: Session, task_id: int) -> int:
    """统计任务中解析失败并进入人工复核的结果数。"""

    return int(
        db.scalar(
            select(func.count())
            .select_from(ScreeningResultRow)
            .join(ResumeVersion, ResumeVersion.id == ScreeningResultRow.resume_version_id)
            .where(
                ScreeningResultRow.task_id == task_id,
                ResumeVersion.parse_status == ParseStatus.FAILED.value,
            )
        )
        or 0
    )


def cancel_screening_task(db: Session, task_code: str, actor_id: int) -> ScreeningTask:
    """取消排队中或运行中的任务；已取消任务幂等返回。"""

    task = get_task_by_code(db, task_code)
    if task.status == TaskStatus.CANCELLED.value:
        return task
    if task.status not in {TaskStatus.QUEUED.value, TaskStatus.RUNNING.value}:
        raise TaskServiceError("任务已结束，无法取消", 409)

    previous_status = task.status
    task.status = TaskStatus.CANCELLED.value
    task.error_message = "任务已由人工取消"
    task.next_retry_at = None
    record_audit_event(
        db,
        actor_id=actor_id,
        action="screening_task.cancelled",
        entity_type="screening_task",
        entity_id=task.task_code,
        task_id=task.id,
        input_hash=task.input_hash,
        detail_json={"previous_status": previous_status},
        model_version=task.model_version,
        prompt_version=task.prompt_version,
        rule_version=task.rule_version,
        commit=False,
    )
    db.commit()
    db.refresh(task)
    return task


def retry_failed_screening_task(db: Session, task_code: str, actor_id: int) -> ScreeningTask:
    """仅重新排队解析失败的文件；成功结果和人工处置保持不变。"""

    task = get_task_by_code(db, task_code)
    if task.status != TaskStatus.COMPLETED_WITH_ERRORS.value:
        raise TaskServiceError("只有存在失败文件的任务可以重试", 409)
    failed_count = _failed_result_count(db, task.id)
    if failed_count == 0:
        raise TaskServiceError("没有需要重试的失败文件", 409)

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
        action="screening_task.retry_requested",
        entity_type="screening_task",
        entity_id=task.task_code,
        task_id=task.id,
        input_hash=task.input_hash,
        detail_json={"failed_files": failed_count},
        model_version=task.model_version,
        prompt_version=task.prompt_version,
        rule_version=task.rule_version,
        commit=False,
    )
    db.commit()
    db.refresh(task)
    _dispatch_screening_task(task.id, retry_failed_only=True)
    return task


def list_tasks(
    db: Session,
    *,
    page: int = 1,
    page_size: int = 20,
) -> ScreeningTaskListPage:
    """返回真实筛选任务列表，按创建时间倒序；不暴露内部自增主键。"""

    total = int(db.scalar(select(func.count()).select_from(ScreeningTask)) or 0)
    tasks = list(
        db.scalars(
            select(ScreeningTask)
            .order_by(ScreeningTask.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    )
    items: list[ScreeningTaskListItem] = []
    for task in tasks:
        job_version = db.get(JobVersion, task.job_version_id)
        batch = db.get(ResumeBatch, task.resume_batch_id)
        job = db.get(Job, job_version.job_id) if job_version is not None else None
        creator = db.get(User, task.created_by)
        if job_version is None or batch is None or job is None:
            raise TaskServiceError("任务关联数据不完整", 500)
        result_count = int(
            db.scalar(
                select(func.count())
                .select_from(ScreeningResultRow)
                .where(ScreeningResultRow.task_id == task.id)
            )
            or 0
        )
        items.append(
            ScreeningTaskListItem(
                task_id=task.task_code,
                status=TaskStatus(task.status),
                progress=float(task.progress),
                job_code=job.job_code,
                job_title=job.title,
                job_version_no=job_version.version_no,
                batch_code=batch.batch_code,
                model_version=task.model_version,
                prompt_version=task.prompt_version,
                rule_version=task.rule_version,
                weight_version=task.weight_version,
                created_by=creator.username if creator is not None else str(task.created_by),
                result_count=result_count,
                error_message=task.error_message,
                retry_count=task.retry_count,
                max_retries=task.max_retries,
                last_error_code=task.last_error_code,
                next_retry_at=task.next_retry_at,
                dead_lettered_at=task.dead_lettered_at,
                created_at=task.created_at,
                updated_at=task.updated_at,
            )
        )
    return ScreeningTaskListPage(total=total, items=items, page=page, page_size=page_size)


def task_to_response(db: Session, task: ScreeningTask) -> TaskStatusResponse:
    """把 ORM 任务转换为 API 响应，并把内部外键编码为业务标识。"""

    job_version = db.get(JobVersion, task.job_version_id)
    batch = db.get(ResumeBatch, task.resume_batch_id)
    job = db.get(Job, job_version.job_id) if job_version is not None else None
    if job_version is None or batch is None or job is None:
        raise TaskServiceError("任务关联数据不完整", 500)
    return TaskStatusResponse(
        task_id=task.task_code,
        job_code=job.job_code,
        job_title=job.title,
        job_version_no=job_version.version_no,
        status=TaskStatus(task.status),
        progress=float(task.progress),
        snapshot=TaskSnapshot(
            job_version_id=f"{job.job_code}:v{job_version.version_no}",
            resume_batch_id=batch.batch_code,
            model_version=task.model_version,
            prompt_version=task.prompt_version,
            rule_version=task.rule_version,
            weight_version=task.weight_version,
            input_hash=task.input_hash,
        ),
        error_message=task.error_message,
        retry_count=task.retry_count,
        max_retries=task.max_retries,
        last_error_code=task.last_error_code,
        next_retry_at=task.next_retry_at,
        dead_lettered_at=task.dead_lettered_at,
        created_at=task.created_at,
        updated_at=task.updated_at,
    )


def _evidence_to_schema(row: Evidence) -> EvidenceRef:
    """把数据库证据转换为共享 EvidenceRef。"""

    return EvidenceRef(
        evidence_id=f"EVID-{row.id}",
        field_path=row.field_key,
        quote=row.quote,
        page_no=row.page_no,
        paragraph_no=row.paragraph_no,
        char_start=row.char_start,
        char_end=row.char_end,
        source_file_hash=row.source_file_hash,
        source_type=EvidenceSourceType(row.source_type),
    )


def _skill_matches_from_json(data: list | None) -> list[SkillMatchItem]:
    """把数据库 JSON 明细还原为技能匹配对象。"""

    return [SkillMatchItem.model_validate(item) for item in data or []]


def _hard_conditions_from_json(data: list | None) -> list[HardConditionResult]:
    """把数据库 JSON 明细还原为硬性条件结果。"""

    return [HardConditionResult.model_validate(item) for item in data or []]


def result_to_schema(db: Session, task_code: str, row: ScreeningResultRow) -> ScreeningResult:
    """把数据库筛选结果转换为 API 响应。"""

    scores = None
    if row.total_score is not None:
        scores = ScoreBreakdown(
            skill_score=float(row.skill_score or 0),
            experience_score=float(row.experience_score or 0),
            project_score=float(row.project_score or 0),
            total_score=float(row.total_score),
        )
    evidence_rows = list(db.scalars(select(Evidence).where(Evidence.result_id == row.id)))
    return ScreeningResult(
        result_id=f"RESULT-{row.id}",
        task_id=task_code,
        candidate_code=row.candidate_code,
        eligibility=ScreeningEligibility(row.eligibility),
        human_disposition=HumanDisposition(row.human_disposition),
        scores=scores,
        evidence_coverage=float(row.evidence_coverage),
        skill_matches=_skill_matches_from_json(row.skill_matches_json),
        hard_conditions=_hard_conditions_from_json(row.hard_conditions_json),
        ranking_reasons=row.ranking_reasons_json or [],
        profile_summary=row.profile_summary,
        evidence=[_evidence_to_schema(item) for item in evidence_rows],
    )


def list_task_results(
    db: Session,
    task_code: str,
    *,
    page: int = 1,
    page_size: int = 20,
) -> ResultsPage:
    """分页返回筛选任务结果；默认按总分降序。"""

    task = get_task_by_code(db, task_code)
    total = int(
        db.scalar(
            select(func.count())
            .select_from(ScreeningResultRow)
            .where(ScreeningResultRow.task_id == task.id)
        )
        or 0
    )
    rows = list(
        db.scalars(
            select(ScreeningResultRow)
            .where(ScreeningResultRow.task_id == task.id)
            .order_by(
                ScreeningResultRow.total_score.desc(), ScreeningResultRow.candidate_code.asc()
            )
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    )
    return ResultsPage(
        task_id=task.task_code,
        total=total,
        items=[result_to_schema(db, task.task_code, row) for row in rows],
        page=page,
        page_size=page_size,
    )
