"""Celery Worker 入口：健康检查和筛选任务执行。"""

from celery import Celery

from app.core.config import settings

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


@celery_app.task(name="screening.run_task")
def run_screening_task(task_id: int) -> dict:
    """Celery 入口：执行筛选任务并在独立数据库会话中落库。"""

    from app.db.session import SessionLocal
    from app.services.screening_runner import execute_screening_task

    db = SessionLocal()
    try:
        summary = execute_screening_task(db, task_id)
        return {
            "task_code": summary.task_code,
            "status": summary.status,
            "total": summary.total,
            "completed": summary.completed,
            "failed": summary.failed,
            "result_count": summary.result_count,
        }
    finally:
        db.close()
