"""简历文件上传、校验、去重和 MinIO 持久化服务。

职责：
- 校验文件名、大小、扩展名和文件内容签名；
- 计算 SHA256，在同一简历批次内做幂等去重；
- 将原始文件存入 MinIO，把元数据存入 MySQL；
- 读取文件时校验大小和哈希，并记录上传、重复检测和下载审计。

上游调用方：
- app.api.v1.routes.files：上传、下载和元数据查询接口；
- app.api.v1.routes.resume_batches：创建批次和列出批次文件；
- screening_runner 在解析阶段按文件元数据读取原始内容。

下游依赖：
- app.core.storage：MinIO 对象存在性检查、上传和读取；
- app.models.resume.ResumeBatch / StoredFile：批次和文件元数据表；
- app.models.job.Job：创建关联岗位批次前校验岗位存在；
- app.services.audit.record_audit_event：记录文件生命周期审计。
"""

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
    """文件服务业务异常，携带可直接映射为 HTTP 响应的状态码。

    职责：把上传校验、文件不存在、存储不可用和完整性错误从服务层传给路由层，
    避免服务层直接依赖 FastAPI。
    上游调用方：files 服务内部 raise；files / resume_batches 路由捕获并转为 HTTPException。
    下游依赖：无，只保存安全消息和 status_code。
    """

    def __init__(self, message: str, status_code: int = 400) -> None:
        """创建带有用户可读消息和 HTTP 状态码的文件服务异常。

        参数：
        - message：可安全返回给前端的中文错误信息；
        - status_code：建议的 HTTP 状态码，默认 400。

        返回：
        - None；异常实例由调用方抛出。

        【被谁调用】：files 服务中的参数校验、存储读取和保存失败分支。
        【调用了谁】：Exception.__init__ 保存原始异常文本。
        """
        # 路由层只需要读取 message 和 status_code，不应依赖底层异常对象的字符串形式。
        super().__init__(message)
        self.message = message
        self.status_code = status_code


@dataclass(slots=True)
class FileStoreResult:
    """封装一次文件保存操作的结果，供路由层组装上传响应。

    职责：同时返回文件元数据、所属批次和本次是否命中重复文件，
    避免调用方分别查询数据库判断 duplicate。
    上游调用方：files.store_resume_file 构造并返回。
    下游依赖：StoredFile 与 ResumeBatch 两个 ORM 对象。
    """

    stored_file: StoredFile
    batch: ResumeBatch
    duplicate: bool


def _validate_signature(extension: str, content: bytes) -> None:
    """按标准化扩展名校验文件内容，防止仅伪造后缀上传非法内容。

    参数：
    - extension：标准化扩展名，只取 pdf、docx、md；
    - content：上传文件的原始字节。

    返回：
    - None；校验失败时抛出带 415 状态码的 FileServiceError。

    【被谁调用】：files.validate_upload。
    【调用了谁】：ZipFile/BytesIO 检查 DOCX 内部结构；bytes.decode 检查 Markdown 编码。
    """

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
    """校验上传文件的非空、大小、扩展名和内容格式。

    参数：
    - file_name：浏览器提交的原始文件名；
    - content：上传文件字节，空字节数组会被拒绝。

    返回：
    - tuple[str, str, str]：标准化扩展名、文件类型和标准 MIME；
      当前实现中前两项都使用 pdf/docx/md 的规范值。

    【被谁调用】：files.store_resume_file 在计算摘要和写 MinIO 前调用。
    【调用了谁】：settings.max_upload_size_bytes、Path、_validate_signature、EXTENSION_META。
    """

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
    """创建一个简历上传批次，可选关联岗位。

    参数：
    - db：当前请求的 SQLAlchemy Session；
    - created_by：创建人用户 ID；
    - job_id：可选岗位主键，传入时必须存在。

    返回：
    - ResumeBatch：已持久化并刷新的批次记录，包含对外 batch_code。

    【被谁调用】：files.store_resume_file（未传批次时自动建批次）、resume_batches.add_batch。
    【调用了谁】：Session.get(Job)、Session.add/commit/refresh、record_audit_event。
    """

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
    """按数据库主键读取简历批次，不存在时抛出 404 业务异常。

    参数：
    - db：数据库 Session；
    - batch_id：resume_batches.id 主键。

    返回：
    - ResumeBatch：找到的批次 ORM 对象。

    【被谁调用】：files.store_resume_file、resume_batches.read_batch/read_batch_files。
    【调用了谁】：Session.get、FileServiceError。
    """

    batch = db.get(ResumeBatch, batch_id)
    if batch is None:
        raise FileServiceError("简历批次不存在", 404)
    return batch


def get_batch_by_code(db: Session, batch_code: str) -> ResumeBatch:
    """按对外业务编号查询简历批次，不存在时抛出 404 业务异常。

    参数：
    - db：数据库 Session；
    - batch_code：形如 BATCH-xxxxxxxxxxxx 的对外编号。

    返回：
    - ResumeBatch：匹配的批次 ORM 对象。

    【被谁调用】：需要按前端编号定位批次的接口或服务。
    【调用了谁】：Session.scalar、select、FileServiceError。
    """

    batch = db.scalar(select(ResumeBatch).where(ResumeBatch.batch_code == batch_code))
    if batch is None:
        raise FileServiceError("简历批次不存在", 404)
    return batch


def list_batch_files(db: Session, batch_id: int) -> list[StoredFile]:
    """按主键顺序返回一个批次下的全部文件元数据。

    参数：
    - db：数据库 Session；
    - batch_id：resume_batches.id 主键。

    返回：
    - list[StoredFile]：该批次下的文件记录列表，空批次返回空列表。

    【被谁调用】：resume_batches.read_batch_files。
    【调用了谁】：Session.scalars、select、order_by。
    """

    return list(
        db.scalars(
            select(StoredFile).where(StoredFile.batch_id == batch_id).order_by(StoredFile.id)
        )
    )


def get_file_by_code(db: Session, file_code: str) -> StoredFile:
    """按对外 FILE 编号查询文件元数据，不存在时抛出 404 业务异常。

    参数：
    - db：数据库 Session；
    - file_code：形如 FILE-xxxxxxxxxxxx 的对外文件编号。

    返回：
    - StoredFile：文件元数据 ORM 对象。

    【被谁调用】：files.read_stored_file、files 路由的 get_file。
    【调用了谁】：Session.scalar、select、FileServiceError。
    """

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
    """保存一份简历文件，并返回文件、批次及是否重复的结果。

    功能：先校验文件和计算 SHA256，再在同一批次内做内容去重；
    新文件写入 MinIO 与 files 表，重复文件复用已有元数据并补写缺失对象。

    参数：
    - db：当前请求或任务使用的数据库 Session；
    - file_name：上传时的原始文件名；
    - content：文件原始字节；
    - uploaded_by：上传人用户 ID；
    - batch_id：可选已有批次主键，None 时为本次上传自动创建批次。

    返回：
    - FileStoreResult：包含 StoredFile、ResumeBatch 和 duplicate 标记。

    【被谁调用】：files 路由的 upload_file；测试和其他导入流程。
    【调用了谁】：validate_upload、hashlib.sha256、create_batch/get_batch、
    object_exists/upload_bytes、Session.add/commit/rollback、record_audit_event。
    """

    # 第一步：先做纯内存校验和内容指纹计算，非法文件不会触发任何 MinIO/数据库副作用。
    normalized_ext, _, canonical_mime = validate_upload(file_name, content)
    digest = sha256(content).hexdigest()
    batch = create_batch(db, uploaded_by) if batch_id is None else get_batch(db, batch_id)

    # 第二步：同批次内以 SHA256 作为内容身份；同一批次的重复简历不应生成多条业务记录。
    # 数据库唯一约束是最终防线，这里的查询用于走快速幂等分支。
    existing = db.scalar(
        select(StoredFile).where(
            StoredFile.batch_id == batch.id,
            StoredFile.sha256 == digest,
        )
    )
    # 第三步：对象键采用“摘要前两位分桶/完整摘要.扩展名”，内容相同可复用同一对象，
    # 分桶还能避免 MinIO 单个前缀下对象过多。
    object_key = f"resumes/{digest[:2]}/{digest}.{normalized_ext}"
    # 第四步：命中重复时不重复建文件记录；如果对象存储里缺失，则用本次字节修复，
    # 并记录 duplicate_detected 审计，便于追踪重复上传行为。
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

    # 第五步：对象存储按内容键天然幂等，存在时不再重复上传，节省带宽和存储。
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
    # 第六步：先写 files 元数据。并发上传同一内容时可能同时到达这里，
    # 唯一约束会拦住后到者，因此用 IntegrityError 补偿为“返回已有记录”。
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
    # 第七步：数据库记录已提交后再写 file.uploaded 审计，审计记录中的 file_code 才可追溯。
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
    """读取原始文件字节，校验大小与 SHA256，并记录下载审计。

    参数：
    - db：数据库 Session；
    - file_code：对外 FILE 编号；
    - actor_id：发起下载的用户 ID。

    返回：
    - tuple[StoredFile, bytes]：文件元数据和通过完整性校验的原始字节。

    【被谁调用】：files 路由的 download_file；后续需要原文解析的流程。
    【调用了谁】：get_file_by_code、app.core.storage.read_bytes、hashlib.sha256、
    record_audit_event。
    """

    stored = get_file_by_code(db, file_code)
    # 第一步：从 MinIO 读取对象；区分“对象不存在”和“存储服务暂时不可用”，
    # 前者是 404，后者是可恢复的基础设施故障 503。
    try:
        content = read_bytes(stored.object_key)
    except S3Error as exc:
        if exc.code in {"NoSuchKey", "NoSuchObject"}:
            raise FileServiceError("原始文件不存在", 404) from exc
        raise FileServiceError("原始文件存储暂不可用", 503) from exc
    # 第二步：同时校验长度和 SHA256，防止 MinIO 返回截断、错误对象或被篡改的内容。
    if len(content) != stored.size_bytes:
        raise FileServiceError("原始文件完整性校验失败", 500)
    if sha256(content).hexdigest() != stored.sha256:
        raise FileServiceError("原始文件完整性校验失败", 500)
    # 第三步：只有完整性校验通过后才返回内容，并记录下载审计，避免把坏文件交给解析器。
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
