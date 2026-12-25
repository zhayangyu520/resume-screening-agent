"""Celery Worker 入口：筛选任务自动重试、最大次数和死信队列处理。"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Literal

from celery import Celery
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.request_context import (
    get_trace_id,
    new_trace_id,
    reset_request_id,
    reset_trace_id,
    set_request_id,
    set_trace_id,
)
from app.models.screening import ScreeningTask
from app.schemas.contracts import TaskStatus
from app.services.dead_letters import record_dead_letter
from app.services.task_resilience import (
    decide_task_retry,
    mark_task_retry_scheduled,
)

logger = logging.getLogger(__name__)

SCREENING_TASK_QUEUE = "screening"
SCREENING_TASK_NAME = "screening.run_task"

celery_app = Celery("resume_screening", broker=settings.redis_url, backend=settings.redis_url)
celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="Asia/Shanghai",
    enable_utc=True,
    task_track_started=True,
    task_default_queue=SCREENING_TASK_QUEUE,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
)


@dataclass(frozen=True)
class FailureOutcome:
    """Worker 异常处理的动作结果，便于测试而不依赖真实 Redis。"""

    action: Literal["retry", "dead_letter", "cancelled"]
    countdown_seconds: float = 0.0
    retry_count: int = 0
    max_retries: int = 0
    dead_letter_id: int | None = None
    dead_letter_created: bool = False
    task_code: str | None = None


def _task_args(task_id: int, retry_failed_only: bool) -> list[object]:
    return [task_id, True] if retry_failed_only else [task_id]


def handle_task_failure(
    db: Session,
    *,
    task_id: int,
    exc: Exception,
    current_retries: int,
    celery_task_id: str | None,
    trace_id: str | None,
    retry_failed_only: bool = False,
) -> FailureOutcome:
    """计算重试决策并持久化 queued 或 dead_letter 状态。"""

    task = db.get(ScreeningTask, task_id)
    if task is not None and task.status == TaskStatus.CANCELLED.value:
        return FailureOutcome(action="cancelled", task_code=task.task_code)

    effective_retries = max(
        max(0, int(current_retries)),
        int(task.retry_count or 0) if task is not None else 0,
    )
    max_retries = int(task.max_retries) if task is not None else settings.task_max_retries
    decision = decide_task_retry(
        exc,
        current_retries=effective_retries,
        max_retries=max_retries,
    )

    if decision.should_retry and task is not None:
        next_retry_count = effective_retries + 1
        scheduled = mark_task_retry_scheduled(
            db,
            task_id=task_id,
            failure=decision.failure,
            retry_count=next_retry_count,
            max_retries=decision.max_retries,
            countdown_seconds=decision.countdown_seconds,
            celery_task_id=celery_task_id,
            trace_id=trace_id,
        )
        if scheduled is not None and scheduled.status == TaskStatus.CANCELLED.value:
            return FailureOutcome(action="cancelled", task_code=scheduled.task_code)
        if scheduled is not None:
            return FailureOutcome(
                action="retry",
                countdown_seconds=decision.countdown_seconds,
                retry_count=next_retry_count,
                max_retries=decision.max_retries,
                task_code=scheduled.task_code,
            )

    dead_letter, created = record_dead_letter(
        db,
        task_id=task_id,
        task_name=SCREENING_TASK_NAME,
        queue_name=SCREENING_TASK_QUEUE,
        args=_task_args(task_id, retry_failed_only),
        kwargs={},
        exc=exc,
        failure=decision.failure,
        retry_count=effective_retries,
        max_retries=decision.max_retries,
        celery_task_id=celery_task_id,
        trace_id=trace_id,
    )
    return FailureOutcome(
        action="dead_letter",
        retry_count=effective_retries,
        max_retries=decision.max_retries,
        dead_letter_id=dead_letter.id,
        dead_letter_created=created,
        task_code=task.task_code if task is not None else dead_letter.task_code,
    )


def enqueue_dead_letter_notification(dead_letter_id: int, trace_id: str | None) -> bool:
    """向独立死信队列投递通知副本；发送失败不覆盖已持久化的死信记录。"""

    try:
        dead_letter_notification.apply_async(
            args=[dead_letter_id],
            queue=settings.task_dead_letter_queue,
            headers={"trace_id": trace_id} if trace_id else {},
        )
        return True
    except Exception:
        logger.exception(
            "dead letter notification dispatch failed dead_letter_id=%s trace_id=%s",
            dead_letter_id,
            trace_id,
        )
        return False


@celery_app.task(name="health.ping")
def ping() -> str:
    """最小健康任务：用于验证 Worker 能连接 Redis 并执行任务。"""

    return "pong"


@celery_app.task(name="screening.dead_letter")
def dead_letter_notification(dead_letter_id: int) -> dict:
    """死信队列中的运营通知任务；数据库记录仍是死信事实源。"""

    trace_id = get_trace_id() or new_trace_id()
    logger.warning(
        "dead letter message observed dead_letter_id=%s trace_id=%s",
        dead_letter_id,
        trace_id,
    )
    return {
        "dead_letter_id": dead_letter_id,
        "queue": settings.task_dead_letter_queue,
        "trace_id": trace_id,
    }


@celery_app.task(
    bind=True,
    name=SCREENING_TASK_NAME,
    acks_late=True,
    reject_on_worker_lost=True,
)
def run_screening_task(self, task_id: int, retry_failed_only: bool = False) -> dict:
    """Celery 入口：执行筛选任务，瞬态异常自动重试，终态失败进入死信。"""

    from app.db.session import SessionLocal
    from app.services.screening_runner import execute_screening_task

    headers = getattr(self.request, "headers", None) or {}
    raw_trace_id = headers.get("trace_id") or get_trace_id() or new_trace_id()
    trace_id = str(raw_trace_id).strip() or new_trace_id()
    trace_token = set_trace_id(trace_id)
    request_token = set_request_id(trace_id)
    celery_task_id = getattr(self.request, "id", None)
    current_retries = int(getattr(self.request, "retries", 0) or 0)

    db = SessionLocal()
    try:
        logger.info("screening.run_task started task_id=%s trace_id=%s", task_id, trace_id)
        # 仅为失败文件重试时显式传参；保持默认调用签名兼容已有测试替身和外部 monkeypatch。
        if retry_failed_only:
            summary = execute_screening_task(db, task_id, retry_failed_only=True)
        else:
            summary = execute_screening_task(db, task_id)
        logger.info(
            "screening.run_task finished task_id=%s status=%s trace_id=%s",
            task_id,
            summary.status,
            trace_id,
        )
        return {
            "task_code": summary.task_code,
            "status": summary.status,
            "total": summary.total,
            "completed": summary.completed,
            "failed": summary.failed,
            "result_count": summary.result_count,
            "duration_ms": summary.duration_ms,
            "resume_pipeline_ms": summary.resume_pipeline_ms,
            "rank_persist_ms": summary.rank_persist_ms,
            "trace_id": trace_id,
        }
    except Exception as exc:
        logger.exception("screening.run_task failed task_id=%s trace_id=%s", task_id, trace_id)
        try:
            outcome = handle_task_failure(
                db,
                task_id=task_id,
                exc=exc,
                current_retries=current_retries,
                celery_task_id=str(celery_task_id) if celery_task_id else None,
                trace_id=trace_id,
                retry_failed_only=retry_failed_only,
            )
        except Exception:
            logger.exception(
                "screening.run_task failed to persist failure state task_id=%s trace_id=%s",
                task_id,
                trace_id,
            )
            raise

        if outcome.action == "cancelled":
            return {
                "task_code": outcome.task_code,
                "status": TaskStatus.CANCELLED.value,
                "total": 0,
                "completed": 0,
                "failed": 0,
                "result_count": 0,
                "duration_ms": 0,
                "resume_pipeline_ms": 0,
                "rank_persist_ms": 0,
                "trace_id": trace_id,
            }
        if outcome.action == "retry":
            logger.warning(
                "screening.run_task retry scheduled task_id=%s retry=%s/%s "
                "countdown=%ss trace_id=%s",
                task_id,
                outcome.retry_count,
                outcome.max_retries,
                outcome.countdown_seconds,
                trace_id,
            )
            raise self.retry(
                exc=exc,
                countdown=outcome.countdown_seconds,
                max_retries=outcome.max_retries,
            ) from exc

        if outcome.dead_letter_created and outcome.dead_letter_id is not None:
            enqueue_dead_letter_notification(outcome.dead_letter_id, trace_id)
        logger.error(
            "screening.run_task dead-lettered task_id=%s dead_letter_id=%s trace_id=%s",
            task_id,
            outcome.dead_letter_id,
            trace_id,
        )
        raise
    finally:
        db.close()
        reset_request_id(request_token)
        reset_trace_id(trace_token)