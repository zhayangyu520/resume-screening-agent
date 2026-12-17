"""Celery Worker 入口：健康检查和筛选任务执行。"""

from __future__ import annotations

import logging

from celery import Celery

from app.core.config import settings
from app.core.request_context import (
    get_trace_id,
    new_trace_id,
    reset_request_id,
    reset_trace_id,
    set_request_id,
    set_trace_id,
)

logger = logging.getLogger(__name__)

celery_app = Celery("resume_screening", broker=settings.redis_url, backend=settings.redis_url)
celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="Asia/Shanghai",
    enable_utc=True,
    task_track_started=True,
    task_default_queue="screening",
)


@celery_app.task(name="health.ping")
def ping() -> str:
    """最小健康任务：用于验证 Worker 能连接 Redis 并执行任务。"""

    return "pong"


@celery_app.task(bind=True, name="screening.run_task")
def run_screening_task(self, task_id: int, retry_failed_only: bool = False) -> dict:
    """Celery 入口：执行筛选任务并在独立数据库会话中落库。"""

    from app.db.session import SessionLocal
    from app.services.screening_runner import execute_screening_task

    headers = getattr(self.request, "headers", None) or {}
    raw_trace_id = headers.get("trace_id") or get_trace_id() or new_trace_id()
    trace_id = str(raw_trace_id).strip() or new_trace_id()
    trace_token = set_trace_id(trace_id)
    request_token = set_request_id(trace_id)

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
    except Exception:
        logger.exception("screening.run_task failed task_id=%s trace_id=%s", task_id, trace_id)
        raise
    finally:
        db.close()
        reset_request_id(request_token)
        reset_trace_id(trace_token)

