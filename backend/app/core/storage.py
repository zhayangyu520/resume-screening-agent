"""MinIO 对象存储封装：bucket 初始化、上传、查询、读取和删除。

职责：MinIO 对象存储封装：bucket 初始化、对象存在性、上传、读取和删除。
上游调用方：files 服务、worker、健康检查和应用启动。
下游依赖：MinIO SDK、settings、BytesIO。
"""

from __future__ import annotations

import time
from io import BytesIO

from minio import Minio
from minio.error import S3Error

from app.core.config import settings


def get_minio_client() -> Minio:
    """根据环境配置创建 MinIO 客户端。

    参数：无。
    返回：
    - Minio。
    【被谁调用】：
    core/storage.py:bucket_exists, core/storage.py:delete_object, core/storage.py:ensure_bucket,
    core/storage.py:object_exists, core/storage.py:read_bytes, core/storage.py:upload_bytes
    【调用了谁】：Minio
    """

    return Minio(
        settings.minio_endpoint,
        access_key=settings.minio_access_key,
        secret_key=settings.minio_secret_key,
        secure=settings.minio_secure,
    )


def ensure_bucket(retries: int = 20, delay_seconds: float = 2.0) -> None:
    """启动时重试确保对象存储 bucket 存在，避免依赖额外初始化容器。

    参数：
    - retries（int）：retries 参数。
    - delay_seconds（float）：delay_seconds 参数。
    返回：
    - None。
    【被谁调用】：main.py:lifespan
    【调用了谁】：get_minio_client, range, bucket_exists, make_bucket, sleep
    """

    client = get_minio_client()
    last_error: Exception | None = None
    # MinIO 容器可能比 API 晚就绪，启动阶段有限重试 bucket 初始化，而非直接让服务崩溃。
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
    """检查目标 bucket 是否存在，供健康检查或测试使用。

    参数：无。
    返回：
    - bool。
    【被谁调用】：core/storage.py:bucket_exists, core/storage.py:ensure_bucket
    【调用了谁】：bucket_exists, get_minio_client
    """

    try:
        return get_minio_client().bucket_exists(settings.minio_bucket)
    except S3Error:
        return False


def object_exists(object_key: str) -> bool:
    """检查对象是否存在；不存在返回 False，其他存储错误继续抛出。

    参数：
    - object_key（str）：object_key 参数。
    【被谁调用】：services/files.py:store_resume_file
    【调用了谁】：get_minio_client, stat_object
    """

    client = get_minio_client()
    try:
        client.stat_object(settings.minio_bucket, object_key)
        return True
    except S3Error as exc:
        if exc.code in {"NoSuchKey", "NoSuchObject"}:
            return False
        raise


def upload_bytes(object_key: str, data: bytes, content_type: str) -> None:
    """把字节内容写入 MinIO；对象 key 由调用方按内容哈希生成。

    参数：
    - object_key（str）：object_key 参数。
    - data（bytes）：data 参数。
    - content_type（str）：content_type 参数。
    返回：
    - None。
    【被谁调用】：services/files.py:store_resume_file
    【调用了谁】：get_minio_client, put_object, BytesIO, len
    """

    client = get_minio_client()
    client.put_object(
        settings.minio_bucket,
        object_key,
        BytesIO(data),
        length=len(data),
        content_type=content_type,
    )


def read_bytes(object_key: str) -> bytes:
    """从 MinIO 读取完整对象字节，并在读取后释放响应连接。

    参数：
    - object_key（str）：object_key 参数。
    返回：
    - bytes。
    【被谁调用】：services/files.py:read_stored_file
    【调用了谁】：get_minio_client, get_object, read, close, release_conn
    """

    client = get_minio_client()
    response = client.get_object(settings.minio_bucket, object_key)
    try:
        return response.read()
    finally:
        response.close()
        response.release_conn()


def delete_object(object_key: str) -> None:
    """删除指定对象；用于管理员清理或事务补偿。

    参数：
    - object_key（str）：object_key 参数。
    返回：
    - None。
    【被谁调用】：模块内部/入口调用
    【调用了谁】：remove_object, get_minio_client
    """

    get_minio_client().remove_object(settings.minio_bucket, object_key)
