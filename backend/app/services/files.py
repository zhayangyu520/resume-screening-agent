"""简历文件上传、校验、去重和 MinIO 持久化服务。"""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from uuid import uuid4
from zipfile import BadZipFile, ZipFile

from minio.error import S3Error
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.storage import object_exists, read_bytes, upload_bytes
from app.models.job import Job
from app.models.resume import ResumeBatch, StoredFile
from app.services.audit import record_audit_event

EXTENSION_META: dict[str, tuple[str, str]] = {
    ".pdf": ("pdf", "application/pdf"),
    ".docx": (
        "docx",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ),
    ".md": ("md", "text/markdown"),
    ".markdown": ("md", "text/markdown"),
}


class FileServiceError(Exception):
    """文件服务业务异常，携带 HTTP 状态码。"""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


@dataclass(slots=True)
class FileStoreResult:
    """内部上传结果，包含文件、批次和是否重复。"""

    stored_file: StoredFile
    batch: ResumeBatch
    duplicate: bool


def _validate_signature(extension: str, content: bytes) -> None:
    """根据扩展名验证文件内容签名，避免只伪造后缀上传非法内容。"""

    if extension == "pdf":
        if b"%PDF-" not in content[:1024]:
            raise FileServiceError("文件内容不是有效 PDF", 415)
    elif extension == "docx":
        try:
            with ZipFile(BytesIO(content)) as archive:
                if "word/document.xml" not in archive.namelist():
                    raise FileServiceError("文件不是有效 DOCX", 415)
        except BadZipFile as exc:
            raise FileServiceError("文件不是有效 DOCX", 415) from exc
    elif extension == "md":
        try:
            text = content.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise FileServiceError("Markdown 文件必须使用 UTF-8 编码", 415) from exc
        if "\x00" in text:
            raise FileServiceError("Markdown 文件包含非法二进制内容", 415)


def validate_upload(file_name: str, content: bytes) -> tuple[str, str, str]:
    """校验文件名、大小和内容签名，返回扩展名、标准化类型和 MIME。"""

    if not content:
        raise FileServiceError("文件内容为空", 400)
    if len(content) > settings.max_upload_size_bytes:
        raise FileServiceError("文件超过 20 MB 限制", 413)
    suffix = Path(file_name).suffix.lower()
    if suffix not in EXTENSION_META:
        raise FileServiceError("仅支持 PDF、DOCX、Markdown 文件", 415)
    normalized_ext, canonical_mime = EXTENSION_META[suffix]
    _validate_signature(normalized_ext, content)
    return normalized_ext, normalized_ext, canonical_mime


def create_batch(db: Session, created_by: int, job_id: int | None = None) -> ResumeBatch:
    """创建简历批次；如果指定岗位则先确认岗位存在。"""

    if job_id is not None and db.get(Job, job_id) is None:
        raise FileServiceError("岗位不存在", 404)
    batch = ResumeBatch(
        batch_code=f"BATCH-{uuid4().hex[:12].upper()}",
        job_id=job_id,
        created_by=created_by,
        status="created",
    )
    db.add(batch)
    db.commit()
    db.refresh(batch)
    record_audit_event(
        db,
        actor_id=created_by,
        action="resume_batch.created",
        entity_type="resume_batch",
        entity_id=batch.batch_code,
        detail_json={"job_id": batch.job_id},
    )
    return batch


def get_batch(db: Session, batch_id: int) -> ResumeBatch:
    """按主键查询简历批次。"""

    batch = db.get(ResumeBatch, batch_id)
    if batch is None:
        raise FileServiceError("简历批次不存在", 404)
    return batch


def get_batch_by_code(db: Session, batch_code: str) -> ResumeBatch:
    """按对外批次编号查询简历批次。"""

    batch = db.scalar(select(ResumeBatch).where(ResumeBatch.batch_code == batch_code))
    if batch is None:
        raise FileServiceError("简历批次不存在", 404)
    return batch


def list_batch_files(db: Session, batch_id: int) -> list[StoredFile]:
    """返回一个批次下的全部文件元数据。"""

    return list(
        db.scalars(
            select(StoredFile).where(StoredFile.batch_id == batch_id).order_by(StoredFile.id)
        )
    )


def get_file_by_code(db: Session, file_code: str) -> StoredFile:
    """按对外文件编号查询文件元数据。"""

    stored_file = db.scalar(select(StoredFile).where(StoredFile.file_code == file_code))
    if stored_file is None:
        raise FileServiceError("文件不存在", 404)
    return stored_file


def store_resume_file(
    db: Session,
    *,
    file_name: str,
    content: bytes,
    uploaded_by: int,
    batch_id: int | None = None,
) -> FileStoreResult:
    """保存简历文件：校验、去重、写 MinIO、写 files 表并返回结果。"""

    normalized_ext, _, canonical_mime = validate_upload(file_name, content)
    digest = sha256(content).hexdigest()
    batch = create_batch(db, uploaded_by) if batch_id is None else get_batch(db, batch_id)

    existing = db.scalar(
        select(StoredFile).where(
            StoredFile.batch_id == batch.id,
            StoredFile.sha256 == digest,
        )
    )
    object_key = f"resumes/{digest[:2]}/{digest}.{normalized_ext}"
    if existing is not None:
        if not object_exists(existing.object_key):
            upload_bytes(existing.object_key, content, canonical_mime)
        record_audit_event(
            db,
            actor_id=uploaded_by,
            action="file.duplicate_detected",
            entity_type="file",
            entity_id=existing.file_code,
            detail_json={
                "batch_code": batch.batch_code,
                "sha256": digest,
                "size_bytes": len(content),
            },
        )
        return FileStoreResult(stored_file=existing, batch=batch, duplicate=True)

    if not object_exists(object_key):
        upload_bytes(object_key, content, canonical_mime)

    stored_file = StoredFile(
        file_code=f"FILE-{uuid4().hex[:12].upper()}",
        batch_id=batch.id,
        original_name=Path(file_name).name,
        object_key=object_key,
        sha256=digest,
        size_bytes=len(content),
        mime_type=canonical_mime,
        upload_status="stored",
        uploaded_by=uploaded_by,
    )
    db.add(stored_file)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = db.scalar(
            select(StoredFile).where(
                StoredFile.batch_id == batch.id,
                StoredFile.sha256 == digest,
            )
        )
        if existing is not None:
            return FileStoreResult(stored_file=existing, batch=batch, duplicate=True)
        raise FileServiceError("保存文件记录失败", 500) from None
    db.refresh(stored_file)
    record_audit_event(
        db,
        actor_id=uploaded_by,
        action="file.uploaded",
        entity_type="file",
        entity_id=stored_file.file_code,
        input_hash=digest,
        detail_json={
            "batch_code": batch.batch_code,
            "mime_type": canonical_mime,
            "size_bytes": len(content),
            "object_key": object_key,
        },
    )
    return FileStoreResult(stored_file=stored_file, batch=batch, duplicate=False)

def read_stored_file(
    db: Session,
    file_code: str,
    *,
    actor_id: int,
):
    """读取原始文件字节，校验大小/SHA256，并记录下载审计。"""

    stored = get_file_by_code(db, file_code)
    try:
        content = read_bytes(stored.object_key)
    except S3Error as exc:
        if exc.code in {"NoSuchKey", "NoSuchObject"}:
            raise FileServiceError("原始文件不存在", 404) from exc
        raise FileServiceError("原始文件存储暂不可用", 503) from exc
    if len(content) != stored.size_bytes:
        raise FileServiceError("原始文件完整性校验失败", 500)
    if sha256(content).hexdigest() != stored.sha256:
        raise FileServiceError("原始文件完整性校验失败", 500)
    record_audit_event(
        db,
        actor_id=actor_id,
        action="file.downloaded",
        entity_type="file",
        entity_id=stored.file_code,
        input_hash=stored.sha256,
        detail_json={
            "batch_id": stored.batch_id,
            "size_bytes": len(content),
            "mime_type": stored.mime_type,
        },
    )
    return stored, content
