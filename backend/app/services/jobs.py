"""岗位与 JD 版本持久化服务：创建时解析 JD，修改时生成新的不可变版本。

职责：
- 管理岗位主记录和 JD/规则版本；
- 创建岗位时同步解析 JD 并保存版本 1；
- 修改 JD 或规则时关闭旧版本 active 标记并新增版本，不覆盖历史任务引用的内容；
- 计算规则变更摘要，并记录 job/version 审计事件。

上游调用方：
- app.api.v1.routes.jobs：岗位列表、创建、JD 版本和规则编辑接口；
- screening_tasks / screening_runner：按 job_version_id 读取任务对应的固定版本。

下游依赖：
- app.services.jd：JD 解析、规则校验和版本差异比较；
- app.models.job.Job / JobVersion：岗位和不可变版本表；
- app.models.user.User：把 created_by 转换为显示名；
- app.services.audit.record_audit_event：记录版本创建和规则修改审计。
"""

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
    """岗位和 JD 版本服务的业务异常，携带 HTTP 状态码。

    职责：把岗位不存在、版本不存在、解析结果损坏和规则校验失败等业务错误
    统一传给路由层，避免在服务层耦合 FastAPI。
    上游调用方：jobs 服务内部 raise；jobs 路由捕获并转换为 HTTPException。
    下游依赖：无，仅保存 message 与 status_code。
    """

    def __init__(self, message: str, status_code: int = 400) -> None:
        """创建岗位服务业务异常。

        参数：
        - message：可安全返回前端的错误说明；
        - status_code：建议的 HTTP 状态码，默认 400。

        返回：
        - None；异常实例由业务分支抛出。

        【被谁调用】：jobs 服务中岗位/版本查询和规则校验失败分支。
        【调用了谁】：Exception.__init__。
        """
        # 保留状态码和消息，路由层无需解析异常文本就能生成一致响应。
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def get_user_display_name(db: Session, user_id: int) -> str:
    """把用户主键转换为可展示的用户名，用户被删除时退回编号字符串。

    参数：
    - db：数据库 Session；
    - user_id：users.id 主键。

    返回：
    - str：用户存在时为 username，否则为字符串化的 user_id。

    【被谁调用】：jobs 路由的 _job_summary 和 _job_version_response。
    【调用了谁】：Session.get(User)。
    """

    user = db.get(User, user_id)
    return user.username if user is not None else str(user_id)


def list_jobs(db: Session) -> list[Job]:
    """按创建时间倒序返回岗位列表。

    参数：
    - db：数据库 Session。

    返回：
    - list[Job]：最新创建的岗位排在前面；无岗位时返回空列表。

    【被谁调用】：jobs 路由的 list_job_records。
    【调用了谁】：Session.scalars、select、order_by。
    """

    return list(db.scalars(select(Job).order_by(Job.created_at.desc(), Job.id.desc())))


def get_job_by_code(db: Session, job_code: str) -> Job:
    """按对外 JOB 编号查询岗位，不存在时抛出 404 业务异常。

    参数：
    - db：数据库 Session；
    - job_code：形如 JOB-xxxxxxxx 的对外编号。

    返回：
    - Job：匹配的岗位 ORM 对象。

    【被谁调用】：jobs 路由、get_job_version、list_job_versions、create_job_version。
    【调用了谁】：Session.scalar、select、JobServiceError。
    """

    job = db.scalar(select(Job).where(Job.job_code == job_code))
    if job is None:
        raise JobServiceError("岗位不存在", 404)
    return job


def get_latest_version_no(db: Session, job_id: int) -> int:
    """查询岗位当前最大的 JD 版本号。

    参数：
    - db：数据库 Session；
    - job_id：jobs.id 主键。

    返回：
    - int：最大 version_no；岗位尚无版本时返回 0。

    【被谁调用】：jobs 路由摘要、create_job_version、create_rule_version。
    【调用了谁】：Session.scalar、select(func.max(JobVersion.version_no))。
    """

    return int(
        db.scalar(select(func.max(JobVersion.version_no)).where(JobVersion.job_id == job_id)) or 0
    )


def get_latest_version(db: Session, job_id: int) -> JobVersion | None:
    """读取岗位版本号最大的 JD 版本。

    参数：
    - db：数据库 Session；
    - job_id：jobs.id 主键。

    返回：
    - JobVersion | None：最新版本；岗位没有版本时返回 None。

    【被谁调用】：jobs 路由的 _job_detail。
    【调用了谁】：Session.scalar、select、order_by、limit。
    """

    return db.scalar(
        select(JobVersion)
        .where(JobVersion.job_id == job_id)
        .order_by(JobVersion.version_no.desc())
        .limit(1)
    )


def get_job_version(db: Session, job_code: str, version_no: int) -> tuple[Job, JobVersion]:
    """按岗位业务编号和版本号读取指定 JD 版本。

    参数：
    - db：数据库 Session；
    - job_code：岗位对外编号；
    - version_no：要读取的版本序号，从 1 开始。

    返回：
    - tuple[Job, JobVersion]：岗位主记录及匹配的版本记录。

    【被谁调用】：create_rule_version、需要按版本读取 JD 的服务。
    【调用了谁】：get_job_by_code、Session.scalar、select、JobServiceError。
    """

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
    """按版本号倒序返回岗位的全部 JD 版本。

    参数：
    - db：数据库 Session；
    - job_code：岗位对外编号，必须先存在。

    返回：
    - list[JobVersion]：新版本在前；没有版本时返回空列表。

    【被谁调用】：jobs 路由的 list_job_version_records。
    【调用了谁】：get_job_by_code、Session.scalars、select、order_by。
    """

    job = get_job_by_code(db, job_code)
    return list(
        db.scalars(
            select(JobVersion)
            .where(JobVersion.job_id == job.id)
            .order_by(JobVersion.version_no.desc())
        )
    )


def create_job(db: Session, *, title: str, jd_raw: str, created_by: int) -> tuple[Job, JobVersion]:
    """创建岗位并同步生成、解析 JD 版本 1。

    参数：
    - db：数据库 Session；
    - title：岗位名称；
    - jd_raw：用户提交的原始 JD 文本；
    - created_by：创建人用户 ID。

    返回：
    - tuple[Job, JobVersion]：新建岗位及版本 1 的 ORM 记录。

    【被谁调用】：jobs 路由的 create_job_record。
    【调用了谁】：parse_jd、Session.add/flush/commit/refresh、record_audit_event。
    """

    # 先生成对外 job_code，再解析 JD，使解析结果中的 job_id 与新岗位业务编号一致。
    job_code = f"JOB-{uuid4().hex[:8].upper()}"
    parsed = parse_jd(jd_raw, job_id=job_code, version_no=1)
    job = Job(
        job_code=job_code,
        title=title,
        created_by=created_by,
    )
    # flush 只取得 job.id，不提前提交；岗位和版本 1 需要在同一事务中一起成功。
    db.add(job)
    db.flush()
    # 版本 1 保存原始 JD、解析快照、规则版本和创建人，后续任务将引用该固定版本。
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
    """为已有岗位创建并解析新的 JD 版本。

    参数：
    - db：数据库 Session；
    - job_code：岗位对外编号；
    - jd_raw：新的原始 JD 文本；
    - created_by：新版本创建人用户 ID。

    返回：
    - tuple[Job, JobVersion]：岗位主记录及刚创建的新版本。

    【被谁调用】：jobs 路由的 create_job_version_record。
    【调用了谁】：get_job_by_code、get_latest_version_no、parse_jd、
    Session.execute/update、Session.add/commit/refresh、record_audit_event。
    """

    job = get_job_by_code(db, job_code)
    # 版本号由数据库当前最大值递增，而不是通过修改旧版本文本“原地更新”。
    # 解析失败也会被 parse_jd 转成待复核状态，仍保留为可追溯的版本快照。
    next_version_no = get_latest_version_no(db, job.id) + 1
    parsed = parse_jd(jd_raw, job_id=job.job_code, version_no=next_version_no)
    # 旧版本的 jd_raw/parsed_jd_json/rule_version 内容不修改，只切换 is_active 标记；
    # 历史筛选任务仍通过 job_version_id 引用旧行，不受新版本影响。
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
    """在已解析 JD 基础上编辑规则，并生成一个新的不可变岗位版本。

    参数：
    - db：数据库 Session；
    - job_code：岗位对外编号；
    - source_version_no：本次规则编辑基于哪个旧版本；
    - payload：前端提交的标题、硬条件、技能组、软要求和变更说明；
    - created_by：执行规则编辑的用户 ID。

    返回：
    - tuple[Job, JobVersion, dict]：岗位、新版本和机器可读的变更摘要。

    【被谁调用】：jobs 路由的 update_job_rules_record。
    【调用了谁】：get_job_version、ParsedJD.model_validate/parse_jd、validate_parsed_jd、
    diff_parsed_jd、Session.execute/update、Session.add/commit/refresh、record_audit_event。
    """

    job, source_version = get_job_version(db, job_code, source_version_no)
    # 优先使用旧版本已保存的解析快照；只有历史数据缺少 JSON 时才回退重新解析原始 JD。
    # 这样规则编辑不依赖 LLM 再次调用，也能保持与旧版本口径一致。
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

    # 新建版本号总是取当前最大值 +1，防止两个编辑请求覆盖同一个版本内容。
    next_version_no = get_latest_version_no(db, job.id) + 1
    # 从源版本继承证据和未修改内容，只把请求中明确提交的规则字段替换进来；
    # 新版本先标为 partial，等待校验和人工确认，而不是伪造完整解析状态。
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
    # 规则必须在写库前通过业务校验，失败时返回 422，旧版本保持完全不变。
    try:
        validated = validate_parsed_jd(updated, source_version.jd_raw)
    except JDValidationError as exc:
        raise JobServiceError(f"JD 规则校验失败：{exc}", 422) from exc

    # 计算变更摘要便于前端展示和审计追踪；用户可再附带一条可读说明。
    change_summary = diff_parsed_jd(source_parsed, validated)
    if payload.change_summary:
        change_summary["message"] = payload.change_summary

    # 只切换旧版本的 active 指针，新版本保存完整规则快照；历史任务继续引用源版本。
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
