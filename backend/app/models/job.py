"""岗位和 JD 版本 ORM 模型。

职责：
- Job 保存岗位主记录和对外 job_code；
- JobVersion 保存每次 JD/规则编辑的完整快照和 active 指针；
- 历史筛选任务通过 job_version_id 引用固定版本，避免后续编辑污染历史口径。

上游调用方：jobs 服务、screening_tasks 服务、筛选执行器和相关路由。
下游依赖：app.models.base.Base/IdMixin/TimestampMixin、users 外键和 SQLAlchemy 约束。
"""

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
    """岗位主记录，对外使用 job_code，内部使用自增主键。

    职责：保存岗位标题、业务编号和创建人；岗位本身不保存可变 JD 内容，
    JD 和规则全部放入 JobVersion，便于版本化和审计。
    上游调用方：jobs.create_job/list_jobs、resume_batches.create_batch 的岗位校验。
    下游依赖：users 外键、JobVersion 反向关联和 SQLAlchemy 基础 Mixin。
    """

    __tablename__ = "jobs"

    # job_code 是前端和审计使用的稳定业务编号；不直接让外部依赖数据库自增主键。
    job_code: Mapped[str] = mapped_column(String(36), unique=True, index=True, nullable=False)
    # 标题只描述岗位名称，具体 JD 和规则版本由 JobVersion 承载。
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)


class JobVersion(IdMixin, Base):
    """不可变 JD/规则版本快照：编辑时新增版本，历史任务继续引用旧版本。

    职责：保存某个版本的原始 JD、解析结果、规则版本号、创建人和 active 标记。
    上游调用方：jobs.create_job/create_job_version/create_rule_version、screening_runner。
    下游依赖：jobs 外键、users 外键，以及 screening_tasks 对 job_version 的引用。
    """

    __tablename__ = "job_versions"
    __table_args__ = (UniqueConstraint("job_id", "version_no", name="uq_job_versions_job_version"),)

    job_id: Mapped[int] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), index=True)
    # 同一岗位内 version_no 唯一；新版本号递增，历史任务按主键固定引用旧行。
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    # jd_raw 保留用户原始输入，不能用解析后的结构化结果替代原文。
    jd_raw: Mapped[str] = mapped_column(Text, nullable=False)
    # parsed_jd_json 是解析阶段的版本快照；解析不完整时可以为空或 partial。
    parsed_jd_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # rule_version 标记该版本采用的规则口径，方便审计和任务结果回查。
    rule_version: Mapped[str] = mapped_column(String(32), default="rules-v1", nullable=False)
    # is_active 只用于表示当前最新版本；历史版本仍保留完整内容，不删除也不覆盖。
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # 记录版本创建人及时间，规则变更责任可追溯。
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
