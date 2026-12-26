"""文件、简历批次、简历版本、敏感信息和人工修正记录 ORM 模型。

职责：
- ResumeBatch 管理一次上传或筛选使用的简历集合；
- StoredFile 保存 MinIO 原始文件的元数据；
- Resume 和 ResumeVersion 分离候选人与不可变解析版本；
- ResumeSensitive 存放加密敏感字段，ResumeCorrection 保存人工修正审计。

上游调用方：files 服务、screening_runner、人工复核与候选人详情接口。
下游依赖：app.models.base、jobs/resume_batches/files/users 外键和 SQLAlchemy 约束。
"""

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
    """一次简历上传批次，可关联岗位，也可独立上传。

    职责：把同一批上传文件归组，并用 batch_code 提供稳定对外标识。
    上游调用方：files.create_batch、resume_batches 路由和筛选任务创建流程。
    下游依赖：jobs 外键、users 外键以及 StoredFile/Resume 的 batch_id。
    """

    __tablename__ = "resume_batches"

    # batch_code 是前端和审计使用的业务编号，避免暴露自增主键。
    batch_code: Mapped[str] = mapped_column(String(36), unique=True, index=True, nullable=False)
    # 批次可先上传再绑定岗位；岗位被删除时保留批次和文件历史。
    job_id: Mapped[int | None] = mapped_column(
        ForeignKey("jobs.id", ondelete="SET NULL"), nullable=True
    )
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="created", index=True, nullable=False)


class StoredFile(IdMixin, Base):
    """原始文件元数据，真实内容存 MinIO，不进入 MySQL。

    职责：保存 FILE 编号、批次、对象键、SHA256、大小、MIME 和上传状态；
    同一批次内通过 (batch_id, sha256) 唯一约束阻止重复文件。
    上游调用方：files.store_resume_file/get_file_by_code、下载和解析流程。
    下游依赖：resume_batches、users 外键及 MinIO object_key 约定。
    """

    __tablename__ = "files"
    __table_args__ = (UniqueConstraint("batch_id", "sha256", name="uq_files_batch_sha256"),)

    # 对外用 FILE 编号定位文件；数据库自增 id 仅用于内部关联。
    file_code: Mapped[str] = mapped_column(String(36), unique=True, index=True, nullable=False)
    batch_id: Mapped[int | None] = mapped_column(
        ForeignKey("resume_batches.id", ondelete="SET NULL"), nullable=True
    )
    original_name: Mapped[str] = mapped_column(String(255), nullable=False)
    # object_key 指向 MinIO 中的内容寻址对象；数据库只存元数据，不放二进制文件。
    object_key: Mapped[str] = mapped_column(String(512), index=True, nullable=False)
    # SHA256 同时用于同批次去重和读取后的完整性校验。
    sha256: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    mime_type: Mapped[str] = mapped_column(String(128), nullable=False)
    upload_status: Mapped[str] = mapped_column(String(32), default="accepted", nullable=False)
    uploaded_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class Resume(IdMixin, TimestampMixin, Base):
    """候选人主记录，使用 candidate_code 作为对外标识。

    职责：把候选人与所属批次、当前版本关联，具体内容放在不可变 ResumeVersion。
    上游调用方：简历解析流程、候选人查询和筛选结果关联。
    下游依赖：resume_batches 外键、ResumeVersion 和 ResumeSensitive 一对多/一对一关系。
    """

    __tablename__ = "resumes"

    candidate_code: Mapped[str] = mapped_column(String(36), unique=True, index=True, nullable=False)
    batch_id: Mapped[int] = mapped_column(
        ForeignKey("resume_batches.id", ondelete="CASCADE"), index=True
    )
    current_version_no: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


class ResumeVersion(IdMixin, Base):
    """简历不可变版本，保存解析结果、缺失字段和模型版本。

    职责：每次重新解析或人工修正生成新版本，历史筛选任务通过 resume_version_id 固定引用。
    上游调用方：screening_runner 的解析与落库、人工字段补录和候选人详情接口。
    下游依赖：resumes/files 外键、ResumeCorrection 的版本引用。
    """

    __tablename__ = "resume_versions"
    __table_args__ = (
        UniqueConstraint("resume_id", "version_no", name="uq_resume_versions_resume_version"),
    )

    resume_id: Mapped[int] = mapped_column(ForeignKey("resumes.id", ondelete="CASCADE"), index=True)
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    # 版本必须能追溯到具体上传文件，便于用原文证据解释抽取结果。
    source_file_id: Mapped[int] = mapped_column(ForeignKey("files.id"), nullable=False)
    # parsed_json 保存结构化简历快照；同一简历的不同版本互不覆盖。
    parsed_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # parse_status 区分待解析、部分解析和成功，前端据此提示缺失字段和人工补录。
    parse_status: Mapped[str] = mapped_column(
        String(32), default="pending", index=True, nullable=False
    )
    # 缺失字段单独保存，避免把“解析失败”和“字段值确实为空”混为一谈。
    missing_fields_json: Mapped[list | None] = mapped_column(JSON, nullable=True)
    # 记录解析模型和 Prompt 版本，答辩/审计时可回溯结果由哪套策略产生。
    model_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    prompt_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class ResumeSensitive(TimestampMixin, Base):
    """保存加密后的联系方式、性别、年龄和籍贯等敏感信息。

    职责：将敏感字段与普通解析结果隔离，排序和评分不应读取这些字段；
    真实明文只在授权接口中按需解密，避免进入模型评分证据。
    上游调用方：简历解析落库和授权候选人详情接口。
    下游依赖：resumes 一对一外键，以及应用层加密/解密工具。
    """

    __tablename__ = "resume_sensitive"

    resume_id: Mapped[int] = mapped_column(
        ForeignKey("resumes.id", ondelete="CASCADE"), primary_key=True
    )
    # *_encrypted 字段只保存密文；不要在日志、审计或普通列表响应中打印明文。
    name_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    phone_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    email_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    gender_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    age_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    native_place_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    photo_object_key: Mapped[str | None] = mapped_column(String(512), nullable=True)


class ResumeCorrection(IdMixin, Base):
    """人工修改简历字段的不可变记录。

    职责：保留修改前后值、操作人、原因和关联版本，支持人工补录审计与结果追溯。
    上游调用方：人工复核和字段修正服务。
    下游依赖：resumes、resume_versions、users 外键。
    """

    __tablename__ = "resume_corrections"
    __table_args__ = (Index("ix_resume_corrections_resume_created", "resume_id", "created_at"),)

    resume_id: Mapped[int] = mapped_column(ForeignKey("resumes.id", ondelete="CASCADE"), index=True)
    resume_version_id: Mapped[int | None] = mapped_column(
        ForeignKey("resume_versions.id", ondelete="SET NULL"), nullable=True
    )
    field_path: Mapped[str] = mapped_column(String(255), nullable=False)
    # 同时保存旧值和新值，确保任何人工修改都可以还原依据，而不是只留最终结果。
    old_value_json: Mapped[dict | list | str | None] = mapped_column(JSON, nullable=True)
    new_value_json: Mapped[dict | list | str | None] = mapped_column(JSON, nullable=True)
    # 原因字段用于解释为什么修改；它是审核证据，而不是可选的日志文本。
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    actor_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
