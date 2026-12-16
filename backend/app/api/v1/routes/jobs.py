"""岗位与 JD 版本接口：全部基于 MySQL 持久化，规则修改创建新版本。"""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_roles
from app.db.session import get_db
from app.models.job import Job, JobVersion
from app.schemas.auth import CurrentUser
from app.schemas.contracts import (
    JobCreate,
    JobDetail,
    JobSummary,
    JobVersionCreate,
    JobVersionResponse,
    ParsedJD,
    UserRole,
)
from app.schemas.jd import JobRulesUpdateRequest, JobRulesVersionResponse
from app.services.jobs import (
    JobServiceError,
    create_job,
    create_job_version,
    create_rule_version,
    get_job_by_code,
    get_latest_version,
    get_latest_version_no,
    get_user_display_name,
    list_job_versions,
    list_jobs,
)

router = APIRouter(prefix="/jobs", tags=["jobs"])
write_roles = require_roles(UserRole.RECRUITER, UserRole.ADMIN)


def _job_summary(db: Session, job: Job) -> JobSummary:
    """把岗位 ORM 对象转换为摘要响应。"""

    return JobSummary(
        job_id=job.job_code,
        title=job.title,
        latest_version=get_latest_version_no(db, job.id),
        created_by=get_user_display_name(db, job.created_by),
        updated_at=job.updated_at,
    )


def _job_detail(db: Session, job: Job) -> JobDetail:
    """把岗位和最新 JD 版本转换为详情响应。"""

    latest = get_latest_version(db, job.id)
    parsed_jd = None
    if latest is not None and isinstance(latest.parsed_jd_json, dict):
        parsed_jd = ParsedJD.model_validate(latest.parsed_jd_json)
    summary = _job_summary(db, job)
    return JobDetail(**summary.model_dump(), parsed_jd=parsed_jd)


def _job_version_response(db: Session, job: Job, version: JobVersion) -> JobVersionResponse:
    """把 JD 版本 ORM 对象转换为响应。"""

    parsed_jd = None
    if isinstance(version.parsed_jd_json, dict):
        parsed_jd = ParsedJD.model_validate(version.parsed_jd_json)
    return JobVersionResponse(
        job_code=job.job_code,
        version_no=version.version_no,
        jd_raw=version.jd_raw,
        parsed_jd=parsed_jd,
        rule_version=version.rule_version,
        is_active=version.is_active,
        created_by=get_user_display_name(db, version.created_by),
        created_at=version.created_at,
    )


@router.get("", response_model=list[JobSummary])
def list_job_records(
    _: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[JobSummary]:
    """返回 MySQL 中的岗位列表。"""

    return [_job_summary(db, job) for job in list_jobs(db)]


@router.post("", response_model=JobDetail, status_code=status.HTTP_201_CREATED)
def create_job_record(
    payload: JobCreate,
    current_user: CurrentUser = Depends(write_roles),
    db: Session = Depends(get_db),
) -> JobDetail:
    """创建岗位并生成、解析版本 1 的 JD。"""

    job, _ = create_job(db, title=payload.title, jd_raw=payload.jd_raw, created_by=current_user.id)
    return _job_detail(db, job)


@router.get("/{job_id}", response_model=JobDetail)
def get_job_record(
    job_id: str,
    _: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> JobDetail:
    """按业务 job_code 查询岗位详情；路径参数名保持旧接口兼容。"""

    try:
        return _job_detail(db, get_job_by_code(db, job_id))
    except JobServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.get("/{job_id}/versions", response_model=list[JobVersionResponse])
def list_job_version_records(
    job_id: str,
    _: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[JobVersionResponse]:
    """查询岗位的全部 JD 版本。"""

    try:
        job = get_job_by_code(db, job_id)
        versions = list_job_versions(db, job_id)
    except JobServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return [_job_version_response(db, job, version) for version in versions]


@router.post("/{job_id}/versions", response_model=JobVersionResponse, status_code=201)
def create_job_version_record(
    job_id: str,
    payload: JobVersionCreate,
    current_user: CurrentUser = Depends(write_roles),
    db: Session = Depends(get_db),
) -> JobVersionResponse:
    """创建并解析新的 JD 版本；旧版本和历史任务保持不变。"""

    try:
        job, version = create_job_version(
            db, job_code=job_id, jd_raw=payload.jd_raw, created_by=current_user.id
        )
    except JobServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return _job_version_response(db, job, version)


@router.post(
    "/{job_id}/versions/{version_no}/rules",
    response_model=JobRulesVersionResponse,
    status_code=201,
)
def update_job_rules_record(
    job_id: str,
    version_no: int,
    payload: JobRulesUpdateRequest,
    current_user: CurrentUser = Depends(write_roles),
    db: Session = Depends(get_db),
) -> JobRulesVersionResponse:
    """修改规则配置并生成新版本；旧版本、旧任务快照不变。"""

    try:
        job, version, change_summary = create_rule_version(
            db,
            job_code=job_id,
            source_version_no=version_no,
            payload=payload,
            created_by=current_user.id,
        )
    except JobServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    response = _job_version_response(db, job, version)
    return JobRulesVersionResponse(**response.model_dump(), change_summary=change_summary)
