"""Agent 只读业务工具执行器：只调用高层业务服务，不暴露数据库 CRUD。"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.job import Job
from app.schemas.auth import CurrentUser
from app.schemas.contracts import (
    JobDetail,
    ParsedJD,
    ToolResult,
    ToolStatus,
    UserRole,
)
from app.services.audit import AuditServiceError, list_audit_events
from app.services.candidates import CandidateServiceError, get_candidate_detail
from app.services.jobs import (
    JobServiceError,
    get_job_by_code,
    get_latest_version,
    get_latest_version_no,
    get_user_display_name,
)
from app.services.screening_tasks import (
    TaskServiceError,
    get_task_by_code,
    list_task_results,
    task_to_response,
)


def _success(
    data: dict[str, Any],
    message: str,
    *,
    task_id: str | None = None,
    evidence_ids: list[str] | None = None,
) -> ToolResult:
    """构造成功的 ToolResult。"""

    return ToolResult(
        success=True,
        task_id=task_id,
        status=ToolStatus.SUCCESS,
        data=data,
        evidence_ids=evidence_ids or [],
        message=message,
    )


def _failure(
    message: str,
    *,
    task_id: str | None = None,
    error_code: str = "business_error",
) -> ToolResult:
    """构造失败的 ToolResult。"""

    return ToolResult(
        success=False,
        task_id=task_id,
        status=ToolStatus.FAILED,
        data=None,
        evidence_ids=[],
        error_code=error_code,
        message=message,
    )


def _bounded_int(value: Any, default: int, *, minimum: int = 1, maximum: int = 50) -> int:
    """把工具参数限制在安全范围内，避免一次读取过多数据。"""

    try:
        number = int(value)
    except (TypeError, ValueError):
        number = default
    return max(minimum, min(maximum, number))


def _evidence_ids(items: list[Any]) -> list[str]:
    """去重聚合结果中的证据编号。"""

    seen: list[str] = []
    for item in items:
        for evidence in getattr(item, "evidence", []) or []:
            evidence_id = getattr(evidence, "evidence_id", None)
            if evidence_id and evidence_id not in seen:
                seen.append(evidence_id)
    return seen


def search_jobs(db: Session, args: dict[str, Any]) -> ToolResult:
    """按关键词搜索岗位摘要。"""

    keyword = str(args.get("keyword") or "").strip()
    limit = _bounded_int(args.get("limit"), 10, minimum=1, maximum=20)
    statement = select(Job).order_by(Job.created_at.desc(), Job.id.desc())
    if keyword:
        statement = statement.where(Job.title.ilike(f"%{keyword}%"))
    jobs = list(db.scalars(statement.limit(limit)))
    items = [
        {
            "job_id": job.job_code,
            "title": job.title,
            "latest_version": get_latest_version_no(db, job.id),
            "created_by": get_user_display_name(db, job.created_by),
            "updated_at": job.updated_at.isoformat() if job.updated_at else None,
        }
        for job in jobs
    ]
    message = (
        f"按关键词“{keyword}”找到 {len(items)} 个岗位。"
        if keyword
        else f"当前返回 {len(items)} 个岗位。"
    )
    return _success({"items": items, "total": len(items), "keyword": keyword or None}, message)


def get_job(db: Session, args: dict[str, Any]) -> ToolResult:
    """读取岗位详情和最新 JD 解析结果。"""

    job_code = str(args.get("job_id") or "").strip()
    if not job_code:
        return _failure("请提供岗位编号 JOB-xxxx。")
    job = get_job_by_code(db, job_code)
    latest = get_latest_version(db, job.id)
    parsed_jd = None
    if latest is not None and isinstance(latest.parsed_jd_json, dict):
        parsed_jd = ParsedJD.model_validate(latest.parsed_jd_json)
    detail = JobDetail(
        job_id=job.job_code,
        title=job.title,
        latest_version=get_latest_version_no(db, job.id),
        created_by=get_user_display_name(db, job.created_by),
        updated_at=job.updated_at,
        parsed_jd=parsed_jd,
    )
    return _success(
        detail.model_dump(mode="json"),
        f"岗位 {job.job_code}《{job.title}》当前最新版本为 v{detail.latest_version}。",
    )


def get_task_status(db: Session, args: dict[str, Any]) -> ToolResult:
    """读取筛选任务状态和版本快照。"""

    task_code = str(args.get("task_id") or "").strip()
    if not task_code:
        return _failure("请提供筛选任务编号 TASK-xxxx。")
    task = get_task_by_code(db, task_code)
    response = task_to_response(db, task)
    return _success(
        response.model_dump(mode="json"),
        f"任务 {task.task_code} 当前状态为 {response.status.value}，"
        f"进度 {response.progress * 100:.0f}%。",
        task_id=task.task_code,
    )


def get_rankings(db: Session, args: dict[str, Any]) -> ToolResult:
    """读取任务排名结果，默认限制返回数量。"""

    task_code = str(args.get("task_id") or "").strip()
    if not task_code:
        return _failure("请提供筛选任务编号 TASK-xxxx。")
    limit = _bounded_int(args.get("limit"), 10, minimum=1, maximum=50)
    response = list_task_results(db, task_code, page=1, page_size=limit)
    return _success(
        response.model_dump(mode="json"),
        f"任务 {task_code} 共 {response.total} 条结果，本次返回 {len(response.items)} 条。",
        task_id=task_code,
        evidence_ids=_evidence_ids(response.items),
    )


def get_candidate_detail_tool(db: Session, args: dict[str, Any]) -> ToolResult:
    """读取候选人安全详情并返回证据编号。"""

    candidate_code = str(args.get("candidate_code") or "").strip()
    if not candidate_code:
        return _failure("请提供候选人编号 CAND-xxxx。")
    task_code = str(args.get("task_id") or "").strip() or None
    detail = get_candidate_detail(db, candidate_code, task_code=task_code)
    score = detail.result.scores.total_score if detail.result.scores else None
    score_text = f"，总分 {score}" if score is not None else ""
    return _success(
        detail.model_dump(mode="json"),
        f"候选人 {candidate_code} 的系统状态为 {detail.result.eligibility.value}{score_text}。",
        task_id=detail.result.task_id,
        evidence_ids=_evidence_ids([detail.result]),
    )


def explain_candidate(db: Session, args: dict[str, Any]) -> ToolResult:
    """基于筛选结果、分数、理由和证据解释候选人。"""

    candidate_code = str(args.get("candidate_code") or "").strip()
    if not candidate_code:
        return _failure("请提供需要解释的候选人编号 CAND-xxxx。")
    task_code = str(args.get("task_id") or "").strip() or None
    detail = get_candidate_detail(db, candidate_code, task_code=task_code)
    result = detail.result
    reasons = "；".join(result.ranking_reasons[:3]) or "当前没有排序理由"
    score = result.scores.total_score if result.scores else None
    score_text = f"，总分 {score}" if score is not None else ""
    return _success(
        result.model_dump(mode="json"),
        f"候选人 {candidate_code} 的状态为 {result.eligibility.value}{score_text}。"
        f"主要依据：{reasons}。",
        task_id=result.task_id,
        evidence_ids=_evidence_ids([result]),
    )


def compare_candidates(db: Session, args: dict[str, Any]) -> ToolResult:
    """比较最多五位候选人的筛选结果；未提供编号时比较该任务前两名。"""

    task_code = str(args.get("task_id") or "").strip() or None
    raw_codes = args.get("candidate_codes") or []
    if isinstance(raw_codes, str):
        raw_codes = [raw_codes]
    candidate_codes = []
    for raw_code in raw_codes:
        code = str(raw_code).strip().upper()
        if code and code not in candidate_codes:
            candidate_codes.append(code)

    if not candidate_codes:
        if not task_code:
            return _failure("请提供任务编号，或至少两个候选人编号。")
        top_results = list_task_results(db, task_code, page=1, page_size=2)
        candidate_codes = [item.candidate_code for item in top_results.items]

    if len(candidate_codes) < 2:
        return _failure("至少需要两个候选人结果才能进行比较。")
    if len(candidate_codes) > 5:
        return _failure("一次最多比较 5 位候选人。")

    details = []
    errors: list[dict[str, str]] = []
    for code in candidate_codes:
        try:
            detail = get_candidate_detail(db, code, task_code=task_code)
        except CandidateServiceError as exc:
            errors.append({"candidate_code": code, "message": exc.message})
            continue
        details.append(detail)

    if not details:
        return _failure("没有找到可比较的候选人结果。")

    evidence_ids: list[str] = []
    for detail in details:
        for evidence_id in _evidence_ids([detail.result]):
            if evidence_id not in evidence_ids:
                evidence_ids.append(evidence_id)

    suffix = f"，{len(errors)} 位未找到结果" if errors else ""
    return _success(
        {
            "task_id": task_code,
            "items": [detail.model_dump(mode="json") for detail in details],
            "errors": errors,
        },
        f"已比较 {len(details)} 位候选人{suffix}。",
        task_id=task_code,
        evidence_ids=evidence_ids,
    )


def get_audit_log(db: Session, args: dict[str, Any], user: CurrentUser) -> ToolResult:
    """查询脱敏审计记录，只有 reviewer 和 admin 可以调用。"""

    if user.role not in {UserRole.REVIEWER, UserRole.ADMIN}:
        return _failure("当前角色无权查询审计日志。")
    task_code = str(args.get("task_id") or "").strip() or None
    page_size = _bounded_int(args.get("page_size"), 20, minimum=1, maximum=50)
    page = list_audit_events(db, task_code=task_code, page=1, page_size=page_size)
    return _success(
        page.model_dump(mode="json"),
        f"共查到 {page.total} 条审计记录。",
        task_id=task_code,
    )


def execute_read_tool(
    db: Session,
    user: CurrentUser,
    tool_name: str,
    arguments: dict[str, Any],
) -> ToolResult:
    """按工具名分发只读业务工具，并把已知业务异常转换为 ToolResult。"""

    handlers = {
        "search_jobs": lambda: search_jobs(db, arguments),
        "get_job": lambda: get_job(db, arguments),
        "get_task_status": lambda: get_task_status(db, arguments),
        "get_rankings": lambda: get_rankings(db, arguments),
        "get_candidate_detail": lambda: get_candidate_detail_tool(db, arguments),
        "explain_candidate": lambda: explain_candidate(db, arguments),
        "compare_candidates": lambda: compare_candidates(db, arguments),
        "get_audit_log": lambda: get_audit_log(db, arguments, user),
    }
    handler = handlers.get(tool_name)
    if handler is None:
        return _failure(f"不支持的只读工具：{tool_name}", error_code="unsupported_tool")
    try:
        return handler()
    except (JobServiceError, TaskServiceError, CandidateServiceError, AuditServiceError) as exc:
        return _failure(getattr(exc, "message", str(exc)))
    except ValueError as exc:
        return _failure(f"工具参数无效：{exc}", error_code="invalid_arguments")
