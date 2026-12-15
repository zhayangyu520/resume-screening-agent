"""岗位和 JD 版本 ORM 模型。"""

from datetime import datetime

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, TimestampMixin


class Job(IdMixin, TimestampMixin, Base):
    """岗位主记录；对外使用 job_code，内部使用自增主键。"""

    __tablename__ = "jobs"

    job_code: Mapped[str] = mapped_column(String(36), unique=True, index=True, nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)


class JobVersion(IdMixin, Base):
    """不可变 JD 版本：修改 JD 时新增版本，历史任务继续引用旧版本。"""

    __tablename__ = "job_versions"
    __table_args__ = (UniqueConstraint("job_id", "version_no", name="uq_job_versions_job_version"),)

    job_id: Mapped[int] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), index=True)
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    jd_raw: Mapped[str] = mapped_column(Text, nullable=False)
    parsed_jd_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    rule_version: Mapped[str] = mapped_column(String(32), default="rules-v1", nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
