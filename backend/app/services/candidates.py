"""候选人详情服务：按筛选任务读取数据库结果并投影安全简历字段。"""

from __future__ import annotations

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.resume import Resume, ResumeVersion, StoredFile
from app.models.screening import ScreeningResult, ScreeningTask
from app.schemas.contracts import CandidateDetail, ParseStatus, ResumeParsed
from app.services.screening_tasks import result_to_schema


class CandidateServiceError(Exception):
    """候选人详情业务异常，携带 HTTP 状态码。"""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _parse_status_from_version(
    resume_version: ResumeVersion,
    parsed_json: dict,
) -> ParseStatus:
    """读取数据库或 JSON 中的解析状态；pending 等未完成状态返回 409。"""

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
    """只保留 ResumeParsed 白名单字段，禁止姓名、联系方式等敏感字段进入响应。"""

    parsed_json = resume_version.parsed_json or {}
    if not isinstance(parsed_json, dict):
        raise CandidateServiceError("简历解析结果格式错误", 500)
    parse_status = _parse_status_from_version(resume_version, parsed_json)
    if resume_version.parsed_json is None and parse_status != ParseStatus.FAILED:
        raise CandidateServiceError("候选人简历尚未解析完成", 409)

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
    """定位候选人、任务、结果和简历版本；不存在或关联异常时抛出明确错误。"""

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
    """查询候选人的筛选结果和安全简历详情，可按 task_code 回看历史任务。"""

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
    """返回候选人当前/指定任务简历版本对应的原始文件业务编号。"""

    _, _, resume_version, _ = _resolve_candidate_context(
        db,
        candidate_code,
        task_code=task_code,
    )
    stored_file = db.get(StoredFile, resume_version.source_file_id)
    if stored_file is None:
        raise CandidateServiceError("原始文件不存在", 404)
    return stored_file.file_code
