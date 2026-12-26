"""筛选任务死信队列服务：保存失败任务，并支持管理员查询、重投和丢弃。

职责：
- 把 Celery 终态失败持久化为 dead_letter_tasks，保留安全错误摘要；
- 幂等处理同一 Celery 任务的重复失败上报；
- 将 ORM 记录转换为不暴露原始异常和敏感参数的 API 视图；
- 支持管理员人工重投或丢弃，并在派发失败时恢复原状态；
- 所有状态变化与审计记录放在同一数据库事务中。

上游调用方：
- app.worker.handle_task_failure：任务重试耗尽或不可重试时写入死信；
- app.api.v1.routes.dead_letters：管理员查询、重投和丢弃接口；
- tests/test_dead_letter_api.py 与 tests/test_task_resilience.py：测试替身和断言。

下游依赖：
- app.models.screening.DeadLetterTask / ScreeningTask：死信与筛选任务状态；
- app.models.user.User：解析处理人用户名；
- app.services.audit.record_audit_event：记录人工操作与自动失败审计；
- app.services.task_resilience.TaskFailure：复用安全错误码和提示；
- app.services.screening_tasks._dispatch_screening_task：人工重投时重新派发 Celery。
"""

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
    """死信任务业务层异常，携带可由路由层转换为 HTTP 的错误码。

    职责：把“死信不存在、状态冲突、重投派发失败”等业务结果从服务层传给路由层，
    避免服务层直接依赖 FastAPI，同时保留准确的状态码。
    上游调用方：dead_letters 服务内部 raise；dead_letters 路由捕获并转为 HTTPException。
    下游依赖：无，仅继承 Exception 并保存 message/status_code。
    """

    def __init__(self, message: str, status_code: int = 400) -> None:
        """创建带有用户可读消息和 HTTP 状态码的服务异常。

        参数：
        - message：面向调用方的安全中文错误信息；
        - status_code：建议返回的 HTTP 状态码，默认 400。

        返回：
        - None；异常实例由调用方抛出。

        【被谁调用】：dead_letters 服务中所有业务错误分支。
        【调用了谁】：Exception.__init__ 保存原始异常文本。
        """
        # 同时保存 message 和 status_code，路由层可在不泄露堆栈的前提下直接映射响应。
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _dead_letter_code(row_id: int) -> str:
    """把数据库主键格式化为对外展示的 DLQ 业务编号。

    参数：
    - row_id：dead_letter_tasks.id，正整数主键。

    返回：
    - str：形如 DLQ-123 的稳定业务编号；不直接暴露裸主键给前端。

    【被谁调用】：dead_letters 服务中的视图转换、审计和错误详情组装。
    【调用了谁】：无外部依赖，仅做字符串拼接。
    """
    # 统一加前缀，既方便前端区分任务编号，也避免把数据库主键直接当成接口参数。
    return f"{DEAD_LETTER_CODE_PREFIX}{row_id}"


def _parse_dead_letter_code(code: str) -> int:
    """校验并解析 DLQ 业务编号，返回对应的数据库主键。

    参数：
    - code：前端传入的死信编号，例如 DLQ-12；大小写前缀都可接受。

    返回：
    - int：dead_letter_tasks.id，且必须大于 0。

    【被谁调用】：dead_letters.get_dead_letter。
    【调用了谁】：str.upper/startswith、int；失败时抛出 DeadLetterServiceError。
    """
    # 先校验固定前缀，再解析数字；任何格式异常都统一返回 404，避免泄露内部解析细节。
    if not code.upper().startswith(DEAD_LETTER_CODE_PREFIX):
        raise DeadLetterServiceError("死信任务不存在", 404)
    raw = code[len(DEAD_LETTER_CODE_PREFIX) :]
    # 只接受十进制数字；非法字符串属于“对象不存在”，不是 500 内部错误。
    try:
        row_id = int(raw)
    except ValueError as exc:
        raise DeadLetterServiceError("死信任务不存在", 404) from exc
    # 主键必须为正数；负数或 0 不可能对应真实记录，提前拦截避免无意义查询。
    if row_id <= 0:
        raise DeadLetterServiceError("死信任务不存在", 404)
    return row_id


def dead_letter_to_view(db: Session, row: DeadLetterTask) -> DeadLetterTaskView:
    """把死信 ORM 行转换成不暴露敏感信息的 API 视图。

    参数：
    - db：用于查询关联筛选任务和处理人用户名的 Session；
    - row：dead_letter_tasks 表中的 ORM 记录。

    返回：
    - DeadLetterTaskView：包含 DLQ 编号、关联任务编号、状态和人工处理信息的响应模型。

    【被谁调用】：dead_letters.list_dead_letters、get_dead_letter_endpoint。
    【调用了谁】：Session.get 查询 ScreeningTask/User；_dead_letter_code 生成编号。
    """
    # args_json 只用于恢复重投入口，不在这里拼接原始异常；错误文本只使用入库时的安全摘要。
    task = db.get(ScreeningTask, row.task_id) if row.task_id is not None else None
    handler = db.get(User, row.handled_by_user_id) if row.handled_by_user_id is not None else None
    # 将内部外键转换为业务编号和用户名，前端无需理解 ORM 主键或额外再查一次。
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
    """持久化一次终态失败，并同步把所属筛选任务标记为 failed。

    参数：
    - db：调用方持有的 SQLAlchemy Session；
    - task_id：screening_tasks 主键；
    - task_name：Celery 任务名，最长 64 字符；
    - queue_name：原任务所在队列，便于人工重投时找到入口；
    - args：重投时需要还原的位置参数；
    - kwargs：重投时需要还原的关键字参数；
    - exc：原始异常，仅保存异常类名，不保存完整堆栈；
    - failure：TaskFailure，提供安全错误码和提示；
    - retry_count：已经尝试过的自动重试次数；
    - max_retries：允许的最大自动重试次数；
    - celery_task_id：Celery 任务 ID，用于重复上报幂等；
    - trace_id：链路追踪编号。

    返回：
    - tuple[DeadLetterTask, bool]：死信记录及本次是否新建；重复上报返回
      (已有记录, False)。

    【被谁调用】：worker.handle_task_failure；相关单元测试。
    【调用了谁】：Session.scalar/Session.get、DeadLetterTask 构造、Session.flush、
    record_audit_event、Session.commit、Session.refresh。
    """
    # 同一个 Celery 任务可能因 Worker 重投或客户端重试再次上报失败；
    # 先按 celery_task_id 查最近记录，避免生成重复死信和重复审计。
    if celery_task_id:
        existing = db.scalar(
            select(DeadLetterTask)
            .where(DeadLetterTask.celery_task_id == celery_task_id)
            .order_by(DeadLetterTask.id.desc())
            .limit(1)
        )
        if existing is not None:
            return existing, False

    # 仍要读取筛选任务快照，用于外键关联、任务编号和审计上下文；
    # 任务已被清理时允许 task_id 为空，死信记录本身仍可保留现场信息。
    task = db.get(ScreeningTask, task_id)
    linked_task_id = task.id if task is not None else None
    now = datetime.now(UTC)
    # 区分“重试耗尽”和“本来就不该重试”，让管理员知道下一步应查基础设施还是修数据。
    if failure.retryable and max_retries > 0 and retry_count >= max_retries:
        safe_message = f"自动重试 {retry_count} 次后仍未成功，任务已进入死信队列。"
    else:
        safe_message = f"{failure.message} 任务已进入死信队列，需人工处理。"

    # 只记录异常类型和安全摘要；不把 str(exc) 写入数据库，避免 SQL、文件路径或密钥泄漏。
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
    # 先 flush 取得 row.id，后面的 DLQ-编号和审计 detail 才能引用新记录；
    # 这里暂不 commit，确保死信、任务状态和审计仍处于同一事务。
    db.add(row)
    db.flush()

    # 同步原筛选任务为 failed，并清空“等待重试时间”；
    # 这样任务列表与死信列表表达同一个事实：自动流程已结束，等待人工介入。
    if task is not None:
        task.status = TaskStatus.FAILED.value
        task.error_message = safe_message
        task.retry_count = max(0, int(retry_count))
        task.max_retries = max(0, int(max_retries))
        task.last_error_code = failure.error_code
        task.next_retry_at = None
        task.dead_lettered_at = now

    # 业务写入和 dead_lettered 审计使用同一事务；commit=False 由本函数最后统一提交。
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
    """按处理状态分页查询死信任务，并返回稳定的倒序列表。

    参数：
    - db：数据库 Session；
    - status：可选状态过滤值，必须属于 DeadLetterStatus；
    - page：页码，从 1 开始；
    - page_size：每页数量，默认 20。

    返回：
    - tuple[int, list[DeadLetterTaskView]]：总条数和当前页的脱敏视图列表。

    【被谁调用】：dead_letters 路由的 get_dead_letters 接口。
    【调用了谁】：DeadLetterStatus、Session.scalar、Session.scalars、dead_letter_to_view。
    """
    # 先校验状态枚举，非法值转成业务 422，而不是让数据库返回模糊错误。
    conditions = []
    if status:
        try:
            normalized = DeadLetterStatus(status).value
        except ValueError as exc:
            raise DeadLetterServiceError("死信状态不合法", 422) from exc
        conditions.append(DeadLetterTask.status == normalized)
    # 先统计总数，再查当前页；created_at 相同则用 id 倒序作为稳定排序，避免翻页重复/漏项。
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
    """根据 DLQ 业务编号读取一条死信记录，不存在时抛出 404 业务异常。

    参数：
    - db：数据库 Session；
    - dead_letter_code：对外展示的 DLQ-数字编号。

    返回：
    - DeadLetterTask：数据库中的死信 ORM 记录。

    【被谁调用】：dead_letters 路由的详情接口，以及 requeue/discard 服务。
    【调用了谁】：_parse_dead_letter_code、Session.get、DeadLetterServiceError。
    """
    # 先解析并校验格式，再按主键查询；所有“格式错误/记录不存在”统一走 404，避免枚举探测。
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
    """由管理员把死信任务重新投递到筛选队列，并在派发失败时恢复现场。

    参数：
    - db：数据库 Session；
    - dead_letter_code：对外 DLQ-数字编号；
    - actor_id：执行重投的管理员用户 ID；
    - note：可选人工处理备注，最长 500 字符。

    返回：
    - DeadLetterTask：已更新为 requeued 状态的死信记录。

    【被谁调用】：dead_letters 路由的 requeue_dead_letter_endpoint。
    【调用了谁】：get_dead_letter、Session.get、record_audit_event、_dispatch_screening_task、
    DeadLetterServiceError。
    """
    # 先检查状态，已重投/已丢弃的记录不允许重复操作，避免重复向队列投递。
    row = get_dead_letter(db, dead_letter_code)
    if row.status != DeadLetterStatus.DEAD_LETTERED.value:
        raise DeadLetterServiceError("该死信任务已处理，不能重复重投", 409)
    task = db.get(ScreeningTask, row.task_id) if row.task_id is not None else None
    if task is None:
        raise DeadLetterServiceError("死信关联的筛选任务不存在，无法重投", 409)

    # 保存原任务字段快照：如果 broker 派发失败，需要把状态精确恢复，不能留下假 queued。
    previous_error = task.error_message
    previous_retry_count = task.retry_count
    previous_max_retries = task.max_retries
    previous_last_error_code = task.last_error_code
    previous_dead_lettered_at = task.dead_lettered_at
    # args_json 的第二项为 True 时代表“只重试失败文件”，重投时原样恢复该语义。
    retry_failed_only = bool(len(row.args_json or []) >= 2 and row.args_json[1])
    now = datetime.now(UTC)

    # 先把死信和筛选任务状态改成 queued/requeued 并提交；
    # 只有状态已持久化后才派发消息，避免消息到达 Worker 时数据库还写着 failed。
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
    # 提交成功后再派发 Celery；若派发失败，下面的补偿逻辑会写回原状态并记录失败审计。
    db.commit()
    db.refresh(row)

    from app.services.screening_tasks import _dispatch_screening_task

    try:
        _dispatch_screening_task(task.id, retry_failed_only=retry_failed_only)
    except Exception as exc:
        # 派发失败不代表业务状态应保持 queued；恢复快照并记录 requeue_failed 审计，
        # 让管理员看到失败原因类型，同时可以再次安全重试。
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
    """标记一条死信不再处理，但保留原筛选任务的 failed 状态和审计记录。

    参数：
    - db：数据库 Session；
    - dead_letter_code：对外 DLQ-数字编号；
    - actor_id：执行丢弃的管理员用户 ID；
    - note：可选人工处理备注，最长 500 字符。

    返回：
    - DeadLetterTask：已更新为 discarded 状态的死信记录。

    【被谁调用】：dead_letters 路由的 discard_dead_letter_endpoint。
    【调用了谁】：get_dead_letter、Session.get、record_audit_event、Session.commit。
    """
    # 丢弃只改变“人工是否还要处理”的死信状态，不伪造筛选任务已经成功或取消。
    row = get_dead_letter(db, dead_letter_code)
    if row.status != DeadLetterStatus.DEAD_LETTERED.value:
        raise DeadLetterServiceError("该死信任务已处理，不能重复丢弃", 409)
    # 记录处理人、时间和备注，后续审计可以还原是谁在何时决定不再处理。
    row.status = DeadLetterStatus.DISCARDED.value
    row.handled_by_user_id = actor_id
    row.handled_at = datetime.now(UTC)
    row.handling_note = (note or "").strip()[:500] or None
    task = db.get(ScreeningTask, row.task_id) if row.task_id is not None else None
    # 即使原筛选任务已不存在，也必须保留 dead_letter_task 审计，避免人工操作无痕。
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
