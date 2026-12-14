"""Celery Worker 入口：连接 Redis，并注册基础健康检查任务。"""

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
)


@celery_app.task(name="health.ping")
def ping() -> str:
    """最小健康任务：用于验证 Worker 能连接 Redis 并执行任务。"""
    return "pong"
