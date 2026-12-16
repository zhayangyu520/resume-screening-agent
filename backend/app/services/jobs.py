"""岗位与 JD 版本持久化服务：创建即解析，规则修改生成不可变新版本。"""

from __future__ import annotations

from uuid import uuid4

from pydantic import ValidationError
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.models.job import Job, JobVersion
from app.models.user import User
from app.schemas.contracts import ParsedJD, ParseStatus
from app.schemas.jd import JobRulesUpdateRequest
from app.services.audit import record_audit_event
from app.services.jd import JDValidationError, diff_parsed_jd, parse_jd, validate_parsed_jd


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
    """创建岗位并同步解析版本 1；解析失败时保留人工复核状态。"""

    job_code = f"JOB-{uuid4().hex[:8].upper()}"
    parsed = parse_jd(jd_raw, job_id=job_code, version_no=1)
    job = Job(
        job_code=job_code,
        title=title,
        created_by=created_by,
    )
    db.add(job)
    db.flush()
    version = JobVersion(
        job_id=job.id,
        version_no=1,
        jd_raw=jd_raw,
        parsed_jd_json=parsed.model_dump(mode="json"),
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
        detail_json={
            "title": title,
            "version_no": version.version_no,
            "parse_status": parsed.parse_status.value,
        },
    )
    return job, version


def create_job_version(
    db: Session,
    *,
    job_code: str,
    jd_raw: str,
    created_by: int,
) -> tuple[Job, JobVersion]:
    """为已有岗位创建并解析新 JD 版本；旧版本和历史任务不受影响。"""

    job = get_job_by_code(db, job_code)
    next_version_no = get_latest_version_no(db, job.id) + 1
    parsed = parse_jd(jd_raw, job_id=job.job_code, version_no=next_version_no)
    db.execute(update(JobVersion).where(JobVersion.job_id == job.id).values(is_active=False))
    version = JobVersion(
        job_id=job.id,
        version_no=next_version_no,
        jd_raw=jd_raw,
        parsed_jd_json=parsed.model_dump(mode="json"),
        rule_version=f"rules-v{next_version_no}",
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
        detail_json={
            "job_code": job.job_code,
            "version_no": version.version_no,
            "parse_status": parsed.parse_status.value,
        },
    )
    return job, version


def create_rule_version(
    db: Session,
    *,
    job_code: str,
    source_version_no: int,
    payload: JobRulesUpdateRequest,
    created_by: int,
) -> tuple[Job, JobVersion, dict]:
    """规则编辑不覆盖旧版本，而是校验后生成新的不可变 job_version。"""

    job, source_version = get_job_version(db, job_code, source_version_no)
    if isinstance(source_version.parsed_jd_json, dict):
        try:
            source_parsed = ParsedJD.model_validate(source_version.parsed_jd_json)
        except ValidationError as exc:
            raise JobServiceError("已有 JD 解析结果格式错误", 500) from exc
    else:
        source_parsed = parse_jd(
            source_version.jd_raw,
            job_id=job.job_code,
            version_no=source_version.version_no,
        )

    next_version_no = get_latest_version_no(db, job.id) + 1
    updated = ParsedJD(
        job_id=job.job_code,
        version_no=next_version_no,
        title=payload.title if payload.title is not None else source_parsed.title,
        hard_conditions=payload.hard_conditions,
        skill_groups=payload.skill_groups,
        soft_requirements=payload.soft_requirements,
        missing_fields=[],
        parse_status=ParseStatus.PARTIAL,
        evidence=source_parsed.evidence,
    )
    try:
        validated = validate_parsed_jd(updated, source_version.jd_raw)
    except JDValidationError as exc:
        raise JobServiceError(f"JD 规则校验失败：{exc}", 422) from exc

    change_summary = diff_parsed_jd(source_parsed, validated)
    if payload.change_summary:
        change_summary["message"] = payload.change_summary

    db.execute(update(JobVersion).where(JobVersion.job_id == job.id).values(is_active=False))
    version = JobVersion(
        job_id=job.id,
        version_no=next_version_no,
        jd_raw=source_version.jd_raw,
        parsed_jd_json=validated.model_dump(mode="json"),
        rule_version=f"rules-v{next_version_no}",
        is_active=True,
        created_by=created_by,
    )
    db.add(version)
    db.commit()
    db.refresh(version)
    record_audit_event(
        db,
        actor_id=created_by,
        action="job.rules_updated",
        entity_type="job_version",
        entity_id=f"{job.job_code}:v{version.version_no}",
        detail_json={
            "job_code": job.job_code,
            "source_version_no": source_version_no,
            "version_no": version.version_no,
            "change_summary": change_summary,
        },
    )
    return job, version, change_summary
