"""筛选任务级重试分类：区分瞬态故障、永久错误与退避计算。"""

from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from kombu.exceptions import OperationalError as KombuOperationalError
from redis.exceptions import RedisError
from sqlalchemy.exc import DBAPIError, OperationalError
from sqlalchemy.exc import TimeoutError as SQLAlchemyTimeoutError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.screening import ScreeningTask
from app.schemas.contracts import TaskStatus
from app.services.audit import record_audit_event


@dataclass(frozen=True)
class TaskFailure:
    """筛选任务失败的安全分类结果。"""

    error_code: str
    message: str
    retryable: bool


@dataclass(frozen=True)
class RetryDecision:
    """当前轮次是否重试，以及下一次重试的等待时间。"""

    should_retry: bool
    retryable: bool
    failure: TaskFailure
    current_retries: int
    max_retries: int
    countdown_seconds: float


def classify_task_exception(exc: Exception) -> TaskFailure:
    """只把明确的基础设施瞬态异常归为可重试故障。"""

    if isinstance(
        exc,
        (
            TimeoutError,
            ConnectionError,
            OperationalError,
            SQLAlchemyTimeoutError,
            RedisError,
            KombuOperationalError,
        ),
    ):
        return TaskFailure(
            error_code="transient_error",
            message="筛选任务遇到临时基础设施故障，已进入安全重试流程。",
            retryable=True,
        )
    if isinstance(exc, DBAPIError) and bool(getattr(exc, "connection_invalidated", False)):
        return TaskFailure(
            error_code="transient_error",
            message="数据库连接临时失效，任务已进入安全重试流程。",
            retryable=True,
        )
    if isinstance(exc, ValueError):
        return TaskFailure(
            error_code="invalid_arguments",
            message="筛选任务参数或关联数据无效，不自动重试，需人工核对。",
            retryable=False,
        )
    return TaskFailure(
        error_code="internal_error",
        message="筛选任务执行遇到内部错误，已安全停止并进入死信处理。",
        retryable=False,
    )


def compute_retry_countdown(
    retry_number: int,
    *,
    base_seconds: float | None = None,
    max_seconds: float | None = None,
    jitter_ratio: float | None = None,
    random_value: float | None = None,
) -> float:
    """按指数退避计算下一次重试等待时间，可选 ±抖动并受上限约束。"""

    base = settings.task_retry_backoff_seconds if base_seconds is None else base_seconds
    maximum = settings.task_retry_backoff_max_seconds if max_seconds is None else max_seconds
    ratio = settings.task_retry_jitter_ratio if jitter_ratio is None else jitter_ratio
    raw = max(0.0, float(base)) * (2 ** max(0, int(retry_number)))
    capped = min(max(0.0, float(maximum)), raw)
    if capped <= 0 or ratio <= 0:
        return round(capped, 3)
    sample = random.random() if random_value is None else min(1.0, max(0.0, random_value))
    factor = 1.0 + (sample * 2.0 - 1.0) * min(0.5, max(0.0, ratio))
    return round(max(0.0, capped * factor), 3)


def decide_task_retry(
    exc: Exception,
    *,
    current_retries: int,
    max_retries: int | None = None,
    enabled: bool | None = None,
) -> RetryDecision:
    """根据异常类型、已重试次数和策略决定是否自动重试。"""

    failure = classify_task_exception(exc)
    limit = settings.task_max_retries if max_retries is None else max(0, int(max_retries))
    retry_enabled = settings.task_retry_enabled if enabled is None else bool(enabled)
    retries = max(0, int(current_retries))
    should_retry = retry_enabled and failure.retryable and retries < limit
    countdown = compute_retry_countdown(retries) if should_retry else 0.0
    return RetryDecision(
        should_retry=should_retry,
        retryable=failure.retryable,
        failure=failure,
        current_retries=retries,
        max_retries=limit,
        countdown_seconds=countdown,
    )


def mark_task_retry_scheduled(
    db: Session,
    *,
    task_id: int,
    failure: TaskFailure,
    retry_count: int,
    max_retries: int,
    countdown_seconds: float,
    celery_task_id: str | None,
    trace_id: str | None,
) -> ScreeningTask | None:
    """把任务写回 queued 并记录下一次重试的审计状态。"""

    task = db.get(ScreeningTask, task_id)
    if task is None or task.status == TaskStatus.CANCELLED.value:
        return task
    next_retry_at = datetime.now(UTC) + timedelta(seconds=max(0.0, countdown_seconds))
    task.status = TaskStatus.QUEUED.value
    task.progress = 0.0
    task.retry_count = retry_count
    task.max_retries = max_retries
    task.last_error_code = failure.error_code
    task.next_retry_at = next_retry_at
    task.dead_lettered_at = None
    task.error_message = (
        f"任务执行临时失败，将在约 {countdown_seconds:g} 秒后进行"
        f"第 {retry_count}/{max_retries} 次自动重试。"
    )
    record_audit_event(
        db,
        actor_id=task.created_by,
        action="screening_task.retry_scheduled",
        entity_type="screening_task",
        entity_id=task.task_code,
        task_id=task.id,
        input_hash=task.input_hash,
        detail_json={
            "retry_count": retry_count,
            "max_retries": max_retries,
            "error_code": failure.error_code,
            "countdown_seconds": countdown_seconds,
            "celery_task_id": celery_task_id,
            "trace_id": trace_id,
        },
        model_version=task.model_version,
        prompt_version=task.prompt_version,
        rule_version=task.rule_version,
        commit=False,
    )
    db.commit()
    db.refresh(task)
    return task