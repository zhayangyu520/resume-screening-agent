"""MinIO 存储封装：创建客户端、保证 bucket 存在并检查存储状态。"""

import time

from minio import Minio
from minio.error import S3Error

from app.core.config import settings


def get_minio_client() -> Minio:
    """根据环境配置创建 MinIO 客户端。"""
    return Minio(
        settings.minio_endpoint,
        access_key=settings.minio_access_key,
        secret_key=settings.minio_secret_key,
        secure=settings.minio_secure,
    )


def ensure_bucket(retries: int = 20, delay_seconds: float = 2.0) -> None:
    """启动时重试确保对象存储 bucket 存在，避免依赖额外初始化容器。"""
    client = get_minio_client()
    last_error: Exception | None = None
    for _ in range(retries):
        try:
            if not client.bucket_exists(settings.minio_bucket):
                client.make_bucket(settings.minio_bucket)
            return
        except Exception as exc:  # MinIO may still be starting.
            last_error = exc
            time.sleep(delay_seconds)
    if last_error is not None:
        raise last_error


def bucket_exists() -> bool:
    """检查目标 bucket 是否存在，供健康检查或测试使用。"""
    try:
        return get_minio_client().bucket_exists(settings.minio_bucket)
    except S3Error:
        return False
