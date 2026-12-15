"""岗位与 JD 版本持久化服务。"""

from __future__ import annotations

from uuid import uuid4

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.models.job import Job, JobVersion
from app.models.user import User
from app.services.audit import record_audit_event


class JobServiceError(Exception):
    """岗位服务业务异常。"""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def get_user_display_name(db: Session, user_id: int) -> str:
    """获取创建人显示名；用户不存在时退回编号字符串。"""

    user = db.get(User, user_id)
    return user.username if user is not None else str(user_id)


def list_jobs(db: Session) -> list[Job]:
    """按创建时间倒序返回全部岗位。"""

    return list(db.scalars(select(Job).order_by(Job.created_at.desc(), Job.id.desc())))


def get_job_by_code(db: Session, job_code: str) -> Job:
    """按对外 job_code 查询岗位，不存在时抛出 404 业务异常。"""

    job = db.scalar(select(Job).where(Job.job_code == job_code))
    if job is None:
        raise JobServiceError("岗位不存在", 404)
    return job


def get_latest_version_no(db: Session, job_id: int) -> int:
    """返回岗位最新 JD 版本号；无版本时返回 0。"""

    return int(
        db.scalar(select(func.max(JobVersion.version_no)).where(JobVersion.job_id == job_id)) or 0
    )


def get_latest_version(db: Session, job_id: int) -> JobVersion | None:
    """返回岗位最新 JD 版本。"""

    return db.scalar(
        select(JobVersion)
        .where(JobVersion.job_id == job_id)
        .order_by(JobVersion.version_no.desc())
        .limit(1)
    )


def get_job_version(db: Session, job_code: str, version_no: int) -> tuple[Job, JobVersion]:
    """按岗位编码和版本号查询 JD 版本。"""

    job = get_job_by_code(db, job_code)
    version = db.scalar(
        select(JobVersion).where(
            JobVersion.job_id == job.id,
            JobVersion.version_no == version_no,
        )
    )
    if version is None:
        raise JobServiceError("JD 版本不存在", 404)
    return job, version


def list_job_versions(db: Session, job_code: str) -> list[JobVersion]:
    """返回岗位的全部 JD 版本，按版本号倒序。"""

    job = get_job_by_code(db, job_code)
    return list(
        db.scalars(
            select(JobVersion)
            .where(JobVersion.job_id == job.id)
            .order_by(JobVersion.version_no.desc())
        )
    )


def create_job(db: Session, *, title: str, jd_raw: str, created_by: int) -> tuple[Job, JobVersion]:
    """创建岗位并同时生成版本 1 的 JD。"""

    job = Job(
        job_code=f"JOB-{uuid4().hex[:8].upper()}",
        title=title,
        created_by=created_by,
    )
    db.add(job)
    db.flush()
    version = JobVersion(
        job_id=job.id,
        version_no=1,
        jd_raw=jd_raw,
        parsed_jd_json=None,
        rule_version="rules-v1",
        is_active=True,
        created_by=created_by,
    )
    db.add(version)
    db.commit()
    db.refresh(job)
    db.refresh(version)
    record_audit_event(
        db,
        actor_id=created_by,
        action="job.created",
        entity_type="job",
        entity_id=job.job_code,
        detail_json={"title": title, "version_no": version.version_no},
    )
    return job, version


def create_job_version(
    db: Session,
    *,
    job_code: str,
    jd_raw: str,
    created_by: int,
) -> tuple[Job, JobVersion]:
    """为已有岗位创建新 JD 版本；旧版本保留，历史任务不受影响。"""

    job = get_job_by_code(db, job_code)
    next_version_no = get_latest_version_no(db, job.id) + 1
    db.execute(update(JobVersion).where(JobVersion.job_id == job.id).values(is_active=False))
    version = JobVersion(
        job_id=job.id,
        version_no=next_version_no,
        jd_raw=jd_raw,
        parsed_jd_json=None,
        rule_version="rules-v1",
        is_active=True,
        created_by=created_by,
    )
    db.add(version)
    db.commit()
    db.refresh(version)
    record_audit_event(
        db,
        actor_id=created_by,
        action="job.version_created",
        entity_type="job_version",
        entity_id=f"{job.job_code}:v{version.version_no}",
        detail_json={"job_code": job.job_code, "version_no": version.version_no},
    )
    return job, version
