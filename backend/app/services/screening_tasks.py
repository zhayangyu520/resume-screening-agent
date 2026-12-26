"""筛选任务快照、幂等创建、状态流转和结果查询服务。

职责：
- 把岗位版本、简历批次和模型/规则版本冻结为可追溯的任务快照；
- 使用 idempotency_key 防止重复创建任务；
- 把任务状态、重试次数和进度转换为前端响应；
- 支持取消任务、重试失败文件、分页查询任务和结果；
- 负责创建/取消/重试审计，并把已提交任务派发给 Celery Worker。

上游调用方：
- app.api.v1.routes.tasks：任务创建、列表、详情、取消、失败重试和结果查询；
- app.services.dead_letters：管理员重投死信时调用 _dispatch_screening_task；
- tests/test_jobs_tasks_db.py、tests/test_screening_runner.py 等测试。

下游依赖：
- app.models.job/resume/screening：任务快照、批次、简历版本、结果和证据；
- app.services.files/jobs：按业务编号解析批次和岗位版本；
- app.worker.run_screening_task：异步执行筛选任务；
- app.services.audit.record_audit_event：记录任务生命周期事件。
"""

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
    """筛选任务服务的业务异常，携带可映射为 HTTP 的状态码。

    职责：统一表达任务不存在、幂等键冲突、任务状态不允许操作和 Worker 派发失败，
    让路由层专注协议转换，不直接依赖数据库或 Celery 异常。
    上游调用方：screening_tasks 服务内部 raise；tasks 路由捕获并转换为 HTTPException。
    下游依赖：无，仅保存安全 message 和 status_code。
    """

    def __init__(self, message: str, status_code: int = 400) -> None:
        """创建筛选任务业务异常。

        参数：
        - message：面向用户的安全中文错误信息；
        - status_code：建议的 HTTP 状态码，默认 400。

        返回：
        - None；实例由业务分支抛出。

        【被谁调用】：screening_tasks 服务的查询、状态校验和派发失败分支。
        【调用了谁】：Exception.__init__。
        """
        # 路由层只需要 message/status_code，不依赖原始异常的字符串内容。
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _resume_prompt_version() -> str:
    """读取当前启用的简历抽取 Prompt 版本标识。

    参数：无。
    返回：str，例如 resume-extract-v1；用于冻结任务快照和审计。

    【被谁调用】：screening_tasks.compute_input_hash、create_task。
    【调用了谁】：get_active_prompt、settings.resume_prompt_version。
    """

    # Prompt 版本在任务创建时冻结，避免后续 Prompt 回滚或升级改变历史任务口径。
    return get_active_prompt("resume_extraction", settings.resume_prompt_version).version


def compute_input_hash(
    *, job_code: str, job_version_no: int, batch_code: str, rule_version: str, weight_version: str
) -> str:
    """计算一次筛选输入的稳定 SHA256 快照哈希。

    参数：
    - job_code：岗位业务编号；
    - job_version_no：冻结的 JD 版本号；
    - batch_code：简历批次业务编号；
    - rule_version：规则版本；
    - weight_version：权重配置版本。

    返回：
    - str：由输入和运行配置共同计算的 64 位十六进制哈希。

    【被谁调用】：screening_tasks.create_task；测试和审计核对。
    【调用了谁】：json.dumps、hashlib.sha256、settings、_resume_prompt_version。
    """

    # 固定 key 顺序并包含模型、Prompt、规则、权重等运行因子，
    # 这样相同输入得到相同哈希，任一影响结果的条件变化都会改变哈希。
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
    """按对外 TASK 编号读取筛选任务，不存在时抛出 404 业务异常。

    参数：
    - db：数据库 Session；
    - task_code：形如 TASK-xxxxxxxxxxxx 的对外编号。

    返回：
    - ScreeningTask：匹配的任务 ORM 对象。

    【被谁调用】：tasks 路由、cancel_screening_task、retry_failed_screening_task、
    list_task_results。
    【调用了谁】：Session.scalar、select、TaskServiceError。
    """

    task = db.scalar(select(ScreeningTask).where(ScreeningTask.task_code == task_code))
    if task is None:
        raise TaskServiceError("筛选任务不存在", 404)
    return task


def _dispatch_screening_task(task_id: int, *, retry_failed_only: bool = False) -> None:
    """把已提交的筛选任务派发到 Celery 筛选队列。

    参数：
    - task_id：screening_tasks 主键，必须是已 commit 的记录；
    - retry_failed_only：True 时只重试上次解析失败的文件。

    返回：
    - None；派发成功只产生异步消息，不等待 Worker 完成。

    【被谁调用】：create_task、retry_failed_screening_task、dead_letters.requeue_dead_letter。
    【调用了谁】：settings.task_dispatch_enabled、request_context、worker.run_screening_task.apply_async。
    """

    # 测试环境可以关闭真实 Celery 派发，只验证任务落库和 API 行为。
    if not settings.task_dispatch_enabled:
        return
    try:
        from app.worker import run_screening_task

        trace_id = get_trace_id() or new_trace_id()
        args = [task_id, True] if retry_failed_only else [task_id]
        # trace_id 通过消息 headers 传给 Worker，保证 API 请求和异步执行能串起来。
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
    """按业务编号解析关联记录并创建幂等筛选任务。

    参数：
    - db：数据库 Session；
    - payload：包含 job_code、job_version_no、batch_code、weight_profile_id 和幂等键；
    - created_by：发起任务的用户 ID。

    返回：
    - ScreeningTask：新建任务或幂等命中的同用户任务。

    【被谁调用】：tasks 路由的 create_screening_task；相关集成测试。
    【调用了谁】：Session.scalar/get、record_audit_event、get_job_version、get_batch_by_code、
    compute_input_hash、_dispatch_screening_task。
    """

    existing = db.scalar(
        select(ScreeningTask).where(ScreeningTask.idempotency_key == payload.idempotency_key)
    )
    # 先按幂等键查找已有任务，重复请求不应再次创建快照或重复投递任务。
    if existing is not None:
        # 幂等键属于创建者，防止其他用户复用同一个键读取或影响该任务。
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
        # 仅 queued 的幂等命中需要补发消息；已完成/失败的任务不能因为重复请求重新执行。
        if existing.status == TaskStatus.QUEUED.value:
            _dispatch_screening_task(existing.id)
        return existing

    # 从业务编号解析真实外键，并冻结岗位版本、批次和模型/规则版本到任务快照。
    try:
        job, job_version = get_job_version(db, payload.job_code, payload.job_version_no)
        batch = get_batch_by_code(db, payload.batch_code)
    except (JobServiceError, FileServiceError) as exc:
        raise TaskServiceError(exc.message, exc.status_code) from exc

    # rule_version 来自选中的岗位版本，而不是读取全局最新规则，保证历史版本固定。
    rule_version = job_version.rule_version
    input_hash = compute_input_hash(
        job_code=job.job_code,
        job_version_no=job_version.version_no,
        batch_code=batch.batch_code,
        rule_version=rule_version,
        weight_version=payload.weight_profile_id,
    )
    # 所有版本字段在创建时写入任务行；后续修改岗位或规则只新增版本，不改这里的快照。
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
    # 先提交任务，再审计和派发；只有数据库里存在任务，Worker 才能按 task_id 找到它。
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
    # 派发发生在事务提交之后，避免 Worker 抢在任务记录可见前执行而报找不到任务。
    _dispatch_screening_task(task.id)
    return task


def _failed_result_count(db: Session, task_id: int) -> int:
    """统计任务中解析失败并进入人工复核的简历数量。

    参数：
    - db：数据库 Session；
    - task_id：screening_tasks 主键。

    返回：
    - int：失败简历结果数；没有失败时为 0。

    【被谁调用】：retry_failed_screening_task。
    【调用了谁】：Session.scalar、select、join、ParseStatus.FAILED。
    """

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
    """取消排队中或运行中的任务，并写入取消审计。

    参数：
    - db：数据库 Session；
    - task_code：对外 TASK 编号；
    - actor_id：执行取消操作的用户 ID。

    返回：
    - ScreeningTask：已取消任务；重复取消同一任务时幂等返回原任务。

    【被谁调用】：tasks 路由的 cancel_screening_task_endpoint。
    【调用了谁】：get_task_by_code、record_audit_event、Session.commit/refresh。
    """

    task = get_task_by_code(db, task_code)
    # 重复取消当成幂等成功，用户无需因为网络重试而得到冲突错误。
    if task.status == TaskStatus.CANCELLED.value:
        return task
    # 已完成、已失败或已进入死信的任务不能再伪装成取消；只有可撤销阶段允许。
    if task.status not in {TaskStatus.QUEUED.value, TaskStatus.RUNNING.value}:
        raise TaskServiceError("任务已结束，无法取消", 409)

    # 记录取消前状态，后续审计可以知道是从 queued 还是 running 被中止。
    previous_status = task.status
    task.status = TaskStatus.CANCELLED.value
    task.error_message = "任务已由人工取消"
    task.next_retry_at = None
    # 状态变更和取消审计放同一事务，commit=False 由下方统一提交。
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
    """只重新排队解析失败的文件，保留成功结果和人工处置。

    参数：
    - db：数据库 Session；
    - task_code：对外 TASK 编号；
    - actor_id：发起失败重试的用户 ID。

    返回：
    - ScreeningTask：已重新置为 queued 的任务。

    【被谁调用】：tasks 路由的 retry_failed_screening_task_endpoint。
    【调用了谁】：get_task_by_code、_failed_result_count、record_audit_event、
    Session.commit、_dispatch_screening_task。
    """

    task = get_task_by_code(db, task_code)
    # 只有“部分完成”任务才有失败文件可重试；其他状态重试会改变业务含义。
    if task.status != TaskStatus.COMPLETED_WITH_ERRORS.value:
        raise TaskServiceError("只有存在失败文件的任务可以重试", 409)
    # 先确认确实存在失败文件，避免创建空任务或重复派发 Worker。
    failed_count = _failed_result_count(db, task.id)
    if failed_count == 0:
        raise TaskServiceError("没有需要重试的失败文件", 409)

    # 将任务重新置为 queued 并清理上一次失败/重试元数据，但保留原始任务快照不变。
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
    # 只重新处理失败文件；成功结果保留，Worker 侧根据 retry_failed_only 走增量替换。
    _dispatch_screening_task(task.id, retry_failed_only=True)
    return task


def list_tasks(
    db: Session,
    *,
    page: int = 1,
    page_size: int = 20,
) -> ScreeningTaskListPage:
    """分页返回筛选任务列表，并解析每个任务的业务编号和结果数量。

    参数：
    - db：数据库 Session；
    - page：页码，从 1 开始；
    - page_size：每页数量，最大由路由层限制。

    返回：
    - ScreeningTaskListPage：总数、当前页任务摘要和分页元数据。

    【被谁调用】：tasks 路由的 list_screening_tasks。
    【调用了谁】：Session.scalar/scalars/get、ScreeningTaskListItem 构造。
    """

    # 先统计总数，再按主键倒序分页；id 倒序在创建时间相同时也能稳定排序。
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
        # 任务快照关联应有完整记录；缺失说明数据被破坏，返回 500 而不是悄悄隐藏。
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
    """把任务 ORM 记录转换为前端可读的状态响应。

    参数：
    - db：数据库 Session；
    - task：screening_tasks ORM 记录。

    返回：
    - TaskStatusResponse：任务业务编号、岗位/批次快照、状态、进度和重试信息。

    【被谁调用】：tasks 路由的创建、取消、重试、详情接口。
    【调用了谁】：Session.get、TaskStatusResponse、TaskSnapshot。
    """

    job_version = db.get(JobVersion, task.job_version_id)
    batch = db.get(ResumeBatch, task.resume_batch_id)
    # 响应只暴露 JOB/TASK/BATCH 业务编号和版本快照，不暴露内部自增主键。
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
    """把 Evidence ORM 行转换为 API 使用的 EvidenceRef。

    参数：
    - row：evidence 表中的证据记录。

    返回：
    - EvidenceRef：包含对外证据编号、原文片段、位置和来源类型。

    【被谁调用】：result_to_schema。
    【调用了谁】：EvidenceRef、EvidenceSourceType。
    """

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
    """把数据库保存的技能匹配 JSON 还原为 API 对象列表。

    参数：
    - data：screening_results.skill_matches_json，允许为 None。

    返回：
    - list[SkillMatchItem]：Pydantic 校验后的技能匹配列表。

    【被谁调用】：result_to_schema。
    【调用了谁】：SkillMatchItem.model_validate。
    """

    return [SkillMatchItem.model_validate(item) for item in data or []]


def _hard_conditions_from_json(data: list | None) -> list[HardConditionResult]:
    """把数据库保存的硬性条件 JSON 还原为 API 对象列表。

    参数：
    - data：screening_results.hard_conditions_json，允许为 None。

    返回：
    - list[HardConditionResult]：Pydantic 校验后的硬性条件结果。

    【被谁调用】：result_to_schema。
    【调用了谁】：HardConditionResult.model_validate。
    """

    return [HardConditionResult.model_validate(item) for item in data or []]


def result_to_schema(db: Session, task_code: str, row: ScreeningResultRow) -> ScreeningResult:
    """把一条筛选结果及其证据转换为前端响应模型。

    参数：
    - db：数据库 Session；
    - task_code：所属任务业务编号；
    - row：screening_results 表中的结果记录。

    返回：
    - ScreeningResult：评分、资格、人工处置、排名理由和原文证据。

    【被谁调用】：list_task_results。
    【调用了谁】：ScoreBreakdown、Session.scalars、_evidence_to_schema、
    _skill_matches_from_json、_hard_conditions_from_json。
    """

    # 解析失败的人工复核结果没有分数，此时 scores 保持 None，前端展示为待复核。
    scores = None
    if row.total_score is not None:
        scores = ScoreBreakdown(
            skill_score=float(row.skill_score or 0),
            experience_score=float(row.experience_score or 0),
            project_score=float(row.project_score or 0),
            total_score=float(row.total_score),
        )
    # 证据按 result_id 单独查询并逐个转换，保证每一条判断都能回到原文位置。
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
    """分页读取一个筛选任务的结果，按总分降序、候选人编号升序稳定排序。

    参数：
    - db：数据库 Session；
    - task_code：对外 TASK 编号；
    - page：页码，从 1 开始；
    - page_size：每页数量。

    返回：
    - ResultsPage：任务编号、总数、当前页结果和分页元数据。

    【被谁调用】：tasks 路由的 get_screening_results。
    【调用了谁】：get_task_by_code、Session.scalar/scalars、result_to_schema。
    """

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
    # 排序先按总分降序，再用 candidate_code 升序打破平分，保证分页结果稳定。
    return ResultsPage(
        task_id=task.task_code,
        total=total,
        items=[result_to_schema(db, task.task_code, row) for row in rows],
        page=page,
        page_size=page_size,
    )
