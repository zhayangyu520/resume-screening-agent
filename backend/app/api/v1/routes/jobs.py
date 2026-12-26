"""岗位、JD 版本和规则编辑接口，所有版本数据持久化到 MySQL。

职责：
- 提供岗位列表、创建和详情查询；
- 提供 JD 版本历史、新版本创建和规则编辑；
- 将 ORM 对象组装成 API 响应，并把服务层异常映射为 HTTP 错误；
- 写入接口只允许招聘人员和管理员，读取接口要求已登录。

上游调用方：FastAPI 注册 v1 路由；前端岗位管理、JD 详情和规则编辑页面。
下游依赖：get_current_user/require_roles、get_db、app.services.jobs、contracts/jd Schema。
"""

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
    """把岗位 ORM 对象转换为列表摘要响应。

    参数：
    - db：用于查询最新版本号和创建人显示名的 Session；
    - job：jobs 表中的 ORM 记录。

    返回：
    - JobSummary：岗位编号、标题、最新版本号、创建人和更新时间。

    【被谁调用】：_job_detail、list_job_records。
    【调用了谁】：get_latest_version_no、get_user_display_name、JobSummary。
    """

    return JobSummary(
        job_id=job.job_code,
        title=job.title,
        latest_version=get_latest_version_no(db, job.id),
        created_by=get_user_display_name(db, job.created_by),
        updated_at=job.updated_at,
    )


def _job_detail(db: Session, job: Job) -> JobDetail:
    """把岗位主记录及其最新 JD 解析结果转换为详情响应。

    参数：
    - db：数据库 Session；
    - job：岗位 ORM 对象。

    返回：
    - JobDetail：岗位摘要字段加最新 ParsedJD；没有解析快照时 parsed_jd 为 None。

    【被谁调用】：create_job_record、get_job_record。
    【调用了谁】：get_latest_version、ParsedJD.model_validate、_job_summary、JobDetail。
    """

    # 详情只展示最新版本的解析快照；具体任务仍会引用自己创建时的固定 job_version_id。
    latest = get_latest_version(db, job.id)
    parsed_jd = None
    if latest is not None and isinstance(latest.parsed_jd_json, dict):
        parsed_jd = ParsedJD.model_validate(latest.parsed_jd_json)
    summary = _job_summary(db, job)
    return JobDetail(**summary.model_dump(), parsed_jd=parsed_jd)


def _job_version_response(db: Session, job: Job, version: JobVersion) -> JobVersionResponse:
    """把单个 JD 版本 ORM 对象转换为版本响应。

    参数：
    - db：用于把创建人 ID 转成显示名的 Session；
    - job：该版本所属岗位；
    - version：job_versions 表中的版本记录。

    返回：
    - JobVersionResponse：版本号、原始 JD、解析结果、规则版本和 active 标记。

    【被谁调用】：list_job_version_records、create_job_version_record、update_job_rules_record。
    【调用了谁】：ParsedJD.model_validate、get_user_display_name、JobVersionResponse。
    """

    # 历史数据可能没有 parsed_jd_json，因此允许返回 null，而不是在查询接口抛 500。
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
    """返回当前 MySQL 中的岗位摘要列表。

    参数：
    - _：已认证用户依赖，列表查询不按当前用户过滤；
    - db：请求级数据库 Session。

    返回：
    - list[JobSummary]：按创建时间倒序的岗位摘要。

    【被谁调用】：前端调用 GET /api/v1/jobs 时执行。
    【调用了谁】：list_jobs、_job_summary。
    """

    return [_job_summary(db, job) for job in list_jobs(db)]


@router.post("", response_model=JobDetail, status_code=status.HTTP_201_CREATED)
def create_job_record(
    payload: JobCreate,
    current_user: CurrentUser = Depends(write_roles),
    db: Session = Depends(get_db),
) -> JobDetail:
    """创建岗位并同步生成、解析 JD 版本 1。

    参数：
    - payload：包含 title 和 jd_raw 的岗位创建请求；
    - current_user：通过 write_roles 鉴权的招聘人员或管理员；
    - db：请求级数据库 Session。

    返回：
    - JobDetail：新建岗位及其版本 1 的详情。

    【被谁调用】：前端调用 POST /api/v1/jobs 时执行。
    【调用了谁】：create_job、_job_detail。
    """

    # 创建岗位和版本 1 由服务层放在同一事务中完成，路由层不直接拼装 ORM。
    job, _ = create_job(db, title=payload.title, jd_raw=payload.jd_raw, created_by=current_user.id)
    return _job_detail(db, job)


@router.get("/{job_id}", response_model=JobDetail)
def get_job_record(
    job_id: str,
    _: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> JobDetail:
    """按业务 JOB 编号查询岗位详情。

    参数：
    - job_id：接口路径参数，语义是对外 job_code，而不是数据库自增 ID；
    - _：已认证用户依赖；
    - db：请求级数据库 Session。

    返回：
    - JobDetail：岗位摘要和最新 JD 解析快照。

    【被谁调用】：前端调用 GET /api/v1/jobs/{job_id} 时执行。
    【调用了谁】：get_job_by_code、_job_detail、HTTPException。
    """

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
    """查询一个岗位的全部 JD 版本历史。

    参数：
    - job_id：对外 JOB 编号；
    - _：已认证用户依赖；
    - db：请求级数据库 Session。

    返回：
    - list[JobVersionResponse]：按版本号倒序的 JD 版本列表。

    【被谁调用】：前端调用 GET /api/v1/jobs/{job_id}/versions 时执行。
    【调用了谁】：get_job_by_code、list_job_versions、_job_version_response、HTTPException。
    """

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
    """创建并解析新的 JD 版本，旧版本和历史任务保持不变。

    参数：
    - job_id：对外 JOB 编号；
    - payload：包含新 jd_raw 的版本创建请求；
    - current_user：招聘人员或管理员；
    - db：请求级数据库 Session。

    返回：
    - JobVersionResponse：新建的 JD 版本。

    【被谁调用】：前端调用 POST /api/v1/jobs/{job_id}/versions 时执行。
    【调用了谁】：create_job_version、_job_version_response、HTTPException。
    """

    # 服务层会校验岗位并保存新版本；旧版本仅切换 active，内容不被覆盖。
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
    """基于旧版本编辑规则，并生成新的不可变岗位版本。

    参数：
    - job_id：对外 JOB 编号；
    - version_no：本次编辑所基于的旧版本号；
    - payload：标题、硬条件、技能组、软要求和变更说明；
    - current_user：招聘人员或管理员；
    - db：请求级数据库 Session。

    返回：
    - JobRulesVersionResponse：新版本响应加机器可读 change_summary。

    【被谁调用】：前端调用 POST /api/v1/jobs/{job_id}/versions/{version_no}/rules 时执行。
    【调用了谁】：create_rule_version、_job_version_response、JobRulesVersionResponse、HTTPException。
    """

    # 规则修改返回差异摘要，前端可展示“哪些条件发生了变化”，历史任务仍指向旧版本。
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
