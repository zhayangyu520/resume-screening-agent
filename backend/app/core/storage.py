import time

from minio import Minio
from minio.error import S3Error

from app.core.config import settings


def get_minio_client() -> Minio:
    return Minio(
        settings.minio_endpoint,
        access_key=settings.minio_access_key,
        secret_key=settings.minio_secret_key,
        secure=settings.minio_secure,
    )


def ensure_bucket(retries: int = 20, delay_seconds: float = 2.0) -> None:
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
    try:
        return get_minio_client().bucket_exists(settings.minio_bucket)
    except S3Error:
        return False
