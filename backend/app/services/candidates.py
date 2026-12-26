"""候选人详情服务：按筛选任务读取结果，并投影安全的简历字段。

职责：
- 根据 candidate_code 和可选 task_code 定位任务、结果、简历版本和候选人；
- 把数据库结果转换为统一 ScreeningResult 响应；
- 只输出 ResumeParsed 白名单字段，不读取或返回联系方式等敏感信息；
- 提供原始文件业务编号，供授权下载接口读取 MinIO 文件。

上游调用方：app.api.v1.routes.candidates。
下游依赖：models.resume/screening、result_to_schema、contracts.CandidateDetail。
"""

from __future__ import annotations

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.resume import Resume, ResumeVersion, StoredFile
from app.models.screening import ScreeningResult, ScreeningTask
from app.schemas.contracts import CandidateDetail, ParseStatus, ResumeParsed
from app.services.screening_tasks import result_to_schema


class CandidateServiceError(Exception):
    """候选人详情服务的业务异常，携带可映射为 HTTP 的状态码。

    职责：统一表达任务/候选人不存在、简历未解析完成、格式错误和关联不一致。
    上游调用方：candidates 服务内部 raise；candidates 路由捕获并转换。
    下游依赖：无，仅保存 message 和 status_code。
    """

    def __init__(self, message: str, status_code: int = 400) -> None:
        """创建候选人服务异常。

        参数：
        - message：可安全返回前端的中文提示；
        - status_code：建议的 HTTP 状态码，默认 400。

        返回：
        - None；异常实例由调用方抛出。

        【被谁调用】：candidates 服务所有业务校验失败分支。
        【调用了谁】：Exception.__init__。
        """
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _parse_status_from_version(
    resume_version: ResumeVersion,
    parsed_json: dict,
) -> ParseStatus:
    """从数据库版本或 JSON 中解析合法的简历解析状态。

    参数：
    - resume_version：简历版本 ORM 记录；
    - parsed_json：版本中的结构化 JSON。

    返回：
    - ParseStatus：合法枚举值；pending 或无法识别时抛出 409。

    【被谁调用】：_safe_resume_schema。
    【调用了谁】：ParseStatus、CandidateServiceError。
    """

    # 数据库字段优先、JSON 字段回退；兼容旧版本数据，同时拒绝 pending 等未完成状态。
    candidates = [resume_version.parse_status, parsed_json.get("parse_status")]
    for raw_status in candidates:
        if not raw_status:
            continue
        try:
            return ParseStatus(raw_status)
        except ValueError:
            continue
    raise CandidateServiceError("候选人简历尚未解析完成", 409)


def _safe_resume_schema(resume: Resume, resume_version: ResumeVersion) -> ResumeParsed:
    """把简历版本投影为只包含白名单字段的 ResumeParsed。

    参数：
    - resume：候选人主记录；
    - resume_version：待展示的简历版本。

    返回：
    - ResumeParsed：安全结构化简历；敏感字段不会被放入响应。

    【被谁调用】：get_candidate_detail。
    【调用了谁】：_parse_status_from_version、ResumeParsed.model_validate。
    """

    parsed_json = resume_version.parsed_json or {}
    if not isinstance(parsed_json, dict):
        raise CandidateServiceError("简历解析结果格式错误", 500)
    parse_status = _parse_status_from_version(resume_version, parsed_json)
    if resume_version.parsed_json is None and parse_status != ParseStatus.FAILED:
        raise CandidateServiceError("候选人简历尚未解析完成", 409)

    # 用 ResumeParsed 字段白名单过滤，确保敏感表字段或额外 JSON 键不会泄漏到响应。
    excluded = {"resume_version_id", "parse_status", "missing_fields"}
    allowed = set(ResumeParsed.model_fields) - excluded
    safe_data = {key: parsed_json[key] for key in allowed if key in parsed_json}
    safe_data["resume_version_id"] = f"{resume.candidate_code}:v{resume_version.version_no}"
    safe_data["parse_status"] = parse_status
    if resume_version.missing_fields_json is not None:
        safe_data["missing_fields"] = resume_version.missing_fields_json
    else:
        safe_data["missing_fields"] = parsed_json.get("missing_fields", [])
    try:
        return ResumeParsed.model_validate(safe_data)
    except ValidationError as exc:
        raise CandidateServiceError("简历解析结果格式错误", 500) from exc


def _resolve_candidate_context(
    db: Session,
    candidate_code: str,
    *,
    task_code: str | None = None,
) -> tuple[ScreeningTask, ScreeningResult, ResumeVersion, Resume]:
    """定位候选人、任务、筛选结果和简历版本的完整上下文。

    参数：
    - db：数据库 Session；
    - candidate_code：候选人业务编号；
    - task_code：可选历史任务编号；为空时取最近一次结果。

    返回：
    - tuple[ScreeningTask, ScreeningResult, ResumeVersion, Resume]：关联对象。

    【被谁调用】：get_candidate_detail、get_candidate_source_file_code。
    【调用了谁】：Session.scalar/get、CandidateServiceError。
    """

    # 指定任务时必须确认任务存在且候选人属于该任务，防止跨任务读取错误结果。
    if task_code:
        task = db.scalar(select(ScreeningTask).where(ScreeningTask.task_code == task_code))
        if task is None:
            raise CandidateServiceError("筛选任务不存在", 404)
        result_row = db.scalar(
            select(ScreeningResult).where(
                ScreeningResult.task_id == task.id,
                ScreeningResult.candidate_code == candidate_code,
            )
        )
        if result_row is None:
            raise CandidateServiceError("候选人结果不存在", 404)
    # 未指定任务时取最近创建的结果；同一候选人可能在多个历史任务中出现。
    else:
        result_row = db.scalar(
            select(ScreeningResult)
            .where(ScreeningResult.candidate_code == candidate_code)
            .order_by(ScreeningResult.created_at.desc(), ScreeningResult.id.desc())
            .limit(1)
        )
        if result_row is None:
            raise CandidateServiceError("候选人结果不存在", 404)
        task = db.get(ScreeningTask, result_row.task_id)
        if task is None:
            raise CandidateServiceError("筛选任务不存在", 404)

    resume_version = db.get(ResumeVersion, result_row.resume_version_id)
    if resume_version is None:
        raise CandidateServiceError("简历版本不存在", 500)
    resume = db.get(Resume, resume_version.resume_id)
    if resume is None:
        raise CandidateServiceError("候选人不存在", 500)
    if resume.candidate_code != candidate_code:
        raise CandidateServiceError("候选人结果关联不一致", 500)
    return task, result_row, resume_version, resume


def get_candidate_detail(
    db: Session,
    candidate_code: str,
    *,
    task_code: str | None = None,
) -> CandidateDetail:
    """读取候选人的筛选结果和安全简历详情。

    参数：
    - db：数据库 Session；
    - candidate_code：候选人业务编号；
    - task_code：可选任务编号，用于回看指定历史任务。

    返回：
    - CandidateDetail：结构化结果和安全 ResumeParsed。

    【被谁调用】：candidates 路由的 get_candidate。
    【调用了谁】：_resolve_candidate_context、_safe_resume_schema、result_to_schema。
    """

    task, result_row, resume_version, resume = _resolve_candidate_context(
        db,
        candidate_code,
        task_code=task_code,
    )
    return CandidateDetail(
        result=result_to_schema(db, task.task_code, result_row),
        resume=_safe_resume_schema(resume, resume_version),
    )


def get_candidate_source_file_code(
    db: Session,
    candidate_code: str,
    *,
    task_code: str | None = None,
) -> str:
    """获取候选人指定简历版本对应的原始文件业务编号。

    参数：
    - db：数据库 Session；
    - candidate_code：候选人业务编号；
    - task_code：可选任务编号。

    返回：
    - str：FILE 编号，供下载接口读取 MinIO 对象。

    【被谁调用】：candidates 路由的 download_candidate_source_file。
    【调用了谁】：_resolve_candidate_context、Session.get(StoredFile)。
    """

    _, _, resume_version, _ = _resolve_candidate_context(
        db,
        candidate_code,
        task_code=task_code,
    )
    # 只返回文件业务编号，真实 MinIO object_key 仍由文件服务在授权下载时解析。
    stored_file = db.get(StoredFile, resume_version.source_file_id)
    if stored_file is None:
        raise CandidateServiceError("原始文件不存在", 404)
    return stored_file.file_code
