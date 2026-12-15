"""文件、简历批次、简历版本和敏感信息 ORM 模型。"""

from datetime import datetime

from sqlalchemy import (
    JSON,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, TimestampMixin


class ResumeBatch(IdMixin, TimestampMixin, Base):
    """一次简历上传批次，可关联岗位，也可独立上传。"""

    __tablename__ = "resume_batches"

    batch_code: Mapped[str] = mapped_column(String(36), unique=True, index=True, nullable=False)
    job_id: Mapped[int | None] = mapped_column(
        ForeignKey("jobs.id", ondelete="SET NULL"), nullable=True
    )
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="created", index=True, nullable=False)


class StoredFile(IdMixin, Base):
    """原始文件元数据；真实文件内容存放在 MinIO，不进入 MySQL。"""

    __tablename__ = "files"
    __table_args__ = (UniqueConstraint("batch_id", "sha256", name="uq_files_batch_sha256"),)

    file_code: Mapped[str] = mapped_column(String(36), unique=True, index=True, nullable=False)
    batch_id: Mapped[int | None] = mapped_column(
        ForeignKey("resume_batches.id", ondelete="SET NULL"), nullable=True
    )
    original_name: Mapped[str] = mapped_column(String(255), nullable=False)
    object_key: Mapped[str] = mapped_column(String(512), index=True, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    mime_type: Mapped[str] = mapped_column(String(128), nullable=False)
    upload_status: Mapped[str] = mapped_column(String(32), default="accepted", nullable=False)
    uploaded_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class Resume(IdMixin, TimestampMixin, Base):
    """候选人主记录，使用 candidate_code 作为对外标识。"""

    __tablename__ = "resumes"

    candidate_code: Mapped[str] = mapped_column(String(36), unique=True, index=True, nullable=False)
    batch_id: Mapped[int] = mapped_column(
        ForeignKey("resume_batches.id", ondelete="CASCADE"), index=True
    )
    current_version_no: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


class ResumeVersion(IdMixin, Base):
    """简历不可变版本：解析结果、缺失字段和模型版本都保存在这里。"""

    __tablename__ = "resume_versions"
    __table_args__ = (
        UniqueConstraint("resume_id", "version_no", name="uq_resume_versions_resume_version"),
    )

    resume_id: Mapped[int] = mapped_column(ForeignKey("resumes.id", ondelete="CASCADE"), index=True)
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    source_file_id: Mapped[int] = mapped_column(ForeignKey("files.id"), nullable=False)
    parsed_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    parse_status: Mapped[str] = mapped_column(
        String(32), default="pending", index=True, nullable=False
    )
    missing_fields_json: Mapped[list | None] = mapped_column(JSON, nullable=True)
    model_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    prompt_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class ResumeSensitive(TimestampMixin, Base):
    """简历敏感信息表：联系方式、性别、年龄和籍贯等加密存储，不参与排序。"""

    __tablename__ = "resume_sensitive"

    resume_id: Mapped[int] = mapped_column(
        ForeignKey("resumes.id", ondelete="CASCADE"), primary_key=True
    )
    name_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    phone_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    email_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    gender_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    age_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    native_place_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    photo_object_key: Mapped[str | None] = mapped_column(String(512), nullable=True)


class ResumeCorrection(IdMixin, Base):
    """人工修改简历字段的不可变记录，保留修改前后值、操作人和原因。"""

    __tablename__ = "resume_corrections"
    __table_args__ = (Index("ix_resume_corrections_resume_created", "resume_id", "created_at"),)

    resume_id: Mapped[int] = mapped_column(ForeignKey("resumes.id", ondelete="CASCADE"), index=True)
    resume_version_id: Mapped[int | None] = mapped_column(
        ForeignKey("resume_versions.id", ondelete="SET NULL"), nullable=True
    )
    field_path: Mapped[str] = mapped_column(String(255), nullable=False)
    old_value_json: Mapped[dict | list | str | None] = mapped_column(JSON, nullable=True)
    new_value_json: Mapped[dict | list | str | None] = mapped_column(JSON, nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    actor_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
