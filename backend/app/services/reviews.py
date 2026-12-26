"""人工复核与面试业务服务：队列投影、复核动作、字段补录、面试题和评语草稿。

职责：
- 根据现有结果动态推导复核队列、异常类型、优先级和队列状态；
- 记录人工处置、unknown 条件确认和字段补录，并保留前后值审计；
- 管理面试题草稿的生成、编辑、审批和删除；
- 管理唯一评语草稿的创建、修订和审核；
- 所有写操作与审计在同一事务中提交，不读取 ResumeSensitive 敏感表。

上游调用方：
- app.api.v1.routes.reviews：复核与面试接口；
- app.services.agent_confirmations 等确认流程在写操作后调用本模块。

下游依赖：
- app.models.review/screening/resume/job：复核动作、题目、评语和业务快照；
- app.schemas.review：请求与响应数据契约；
- app.services.audit.record_audit_event：记录人工操作审计。
"""

from __future__ import annotations

import copy
import re
from typing import Any, cast

from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.job import Job, JobVersion
from app.models.resume import Resume, ResumeCorrection, ResumeVersion
from app.models.review import InterviewQuestion, ReviewAction, ReviewComment
from app.models.screening import Evidence, ScreeningTask
from app.models.screening import ScreeningResult as ScreeningResultRow
from app.models.user import User
from app.schemas.auth import CurrentUser
from app.schemas.contracts import (
    HumanDisposition,
    ParseStatus,
    ResumeParsed,
    ScreeningEligibility,
    UserRole,
)
from app.schemas.review import (
    AnomalyType,
    DraftStatus,
    FieldCorrectionHistoryItem,
    FieldCorrectionRequest,
    FieldCorrectionResponse,
    HumanDispositionRequest,
    HumanDispositionResponse,
    InterviewQuestionCreateRequest,
    InterviewQuestionCreateResponse,
    InterviewQuestionResponse,
    InterviewQuestionType,
    InterviewQuestionUpdateRequest,
    ResolveUnknownRequest,
    ResolveUnknownResponse,
    ReviewActionCreate,
    ReviewActionResponse,
    ReviewCommentCreateRequest,
    ReviewCommentResponse,
    ReviewCommentUpdateRequest,
    ReviewPriority,
    ReviewQueueItem,
    ReviewQueuePage,
    ReviewQueueStatus,
)
from app.services.audit import record_audit_event


class ReviewServiceError(Exception):
    """复核与面试服务的业务异常，携带可映射为 HTTP 的状态码。

    职责：统一表达编号无效、结果不存在、状态冲突和角色无权操作等业务错误，
    让路由层不直接依赖数据库或底层异常。
    上游调用方：reviews 服务内部 raise；reviews 路由捕获并转换为 HTTPException。
    下游依赖：无，仅保存安全 message 和 status_code。
    """

    def __init__(self, message: str, status_code: int = 400) -> None:
        """创建复核服务异常实例。

        参数：
        - message：可安全返回前端的中文错误说明；
        - status_code：建议的 HTTP 状态码，默认 400。

        返回：
        - None；异常实例由调用方抛出。

        【被谁调用】：reviews 服务中所有业务校验失败分支。
        【调用了谁】：Exception.__init__。
        """
        super().__init__(message)
        self.message = message
        self.status_code = status_code


# 人工处置只允许这四种值；它与系统 eligibility 分开，不能由任意字符串覆盖。
_HUMAN_DISPOSITION_VALUES = {"unreviewed", "shortlisted", "on_hold", "rejected_by_human"}
# 只要存在过这些复核动作，队列项就从 open 变成 in_review，提示有人已经介入但尚未处置。
_IN_REVIEW_ACTION_TYPES = {"resolve_unknown", "field_correction", "request_review", "note"}
# 用整数 rank 做升序排序，保证 high 永远排在 medium/low 前面。
_PRIORITY_RANK = {"high": 0, "medium": 1, "low": 2}


# ==================== 编号解析 ====================
def _parse_code_int(code: str, prefix: str, not_found_message: str) -> int:
    """把 RESULT/QUESTION/COMMENT 等对外编号解析为数据库主键。

    参数：
    - code：前端传入的业务编号；
    - prefix：固定前缀，包含连字符，例如 RESULT-；
    - not_found_message：格式错误时返回给用户的安全错误信息。

    返回：
    - int：编号中的正整数主键。

    【被谁调用】：_get_result_by_code、面试题和评语相关服务函数。
    【调用了谁】：str.startswith、int、ReviewServiceError。
    """

    try:
        # 编号必须严格带固定前缀；禁止把负数、裸数字或其他资源编号混入解析。
        if not isinstance(code, str) or not code.startswith(prefix):
            raise ValueError
        return int(code[len(prefix) :])
    except (ValueError, TypeError):
        raise ReviewServiceError(not_found_message, 404) from None


def _get_result_by_code(db: Session, code: str) -> ScreeningResultRow:
    """按 RESULT 编号读取筛选结果，不存在时抛出 404。

    参数：
    - db：数据库 Session；
    - code：对外 RESULT 编号。

    返回：
    - ScreeningResultRow：对应的筛选结果 ORM 记录。

    【被谁调用】：队列、复核动作、处置、补录、面试题和评语服务。
    【调用了谁】：_parse_code_int、Session.get、ReviewServiceError。
    """
    result_id = _parse_code_int(code, "RESULT-", "候选人结果不存在")
    result = db.get(ScreeningResultRow, result_id)
    if result is None:
        raise ReviewServiceError("候选人结果不存在", 404)
    return result


def _resolve_evidence_ids(db: Session, result_id: int, evidence_ids: list[str]) -> list[int]:
    """校验所有 EVID 编号存在且确实属于指定筛选结果。

    参数：
    - db：数据库 Session；
    - result_id：当前筛选结果主键；
    - evidence_ids：前端提交的 EVID 编号列表。

    返回：
    - list[int]：校验通过后的 evidence 主键列表。

    【被谁调用】：面试题创建/修改、评语创建/修改等需要证据的流程。
    【调用了谁】：Session.get、ReviewServiceError。
    """

    ids: list[int] = []
    for code in evidence_ids:
        try:
            if not isinstance(code, str) or not code.startswith("EVID-"):
                raise ValueError
            evidence_id = int(code[5:])
        except (ValueError, TypeError):
            raise ReviewServiceError("证据编号无效", 422) from None
        row = db.get(Evidence, evidence_id)
        # 证据不仅要存在，还必须属于当前结果，防止用户拿别的候选人证据“串证”。
        if row is None or row.result_id != result_id:
            raise ReviewServiceError("证据编号无效", 422)
        ids.append(evidence_id)
    return ids


# ==================== 复核队列动态推导 ====================
def _validate_jd_requirement_ids(
    db: Session,
    result: ScreeningResultRow,
    requirement_ids: list[str],
) -> None:
    """校验面试题引用的 JD 条件编号属于该任务冻结的岗位版本。

    参数：
    - db：数据库 Session；
    - result：候选人筛选结果；
    - requirement_ids：硬性条件 rule_id 或技能组 group_id 列表。

    返回：
    - None；任一编号不在当前岗位版本时抛出 422。

    【被谁调用】：create_interview_questions、update_interview_question。
    【调用了谁】：Session.get、JobVersion.parsed_jd_json、ReviewServiceError。
    """

    if not requirement_ids:
        return
    task = db.get(ScreeningTask, result.task_id)
    job_version = db.get(JobVersion, task.job_version_id) if task is not None else None
    parsed = job_version.parsed_jd_json if job_version is not None else None
    if not isinstance(parsed, dict):
        raise ReviewServiceError("JD 条件编号无效", 422)
    allowed: set[str] = set()
    for item in parsed.get("hard_conditions") or []:
        if isinstance(item, dict) and isinstance(item.get("rule_id"), str):
            allowed.add(item["rule_id"])
    for group in parsed.get("skill_groups") or []:
        if isinstance(group, dict) and isinstance(group.get("group_id"), str):
            allowed.add(group["group_id"])
    if any(requirement_id not in allowed for requirement_id in requirement_ids):
        raise ReviewServiceError("JD 条件编号无效", 422)

def _classify_result(
    result: ScreeningResultRow,
    resume_version: ResumeVersion | None,
) -> tuple[AnomalyType, ReviewPriority] | None:
    """判断一条筛选结果是否需要进入复核队列以及异常优先级。

    参数：
    - result：筛选结果 ORM 记录；
    - resume_version：对应简历版本，缺失时视为无法复核。

    返回：
    - tuple[AnomalyType, ReviewPriority] | None：需要复核时返回异常类型和优先级。

    【被谁调用】：list_review_queue。
    【调用了谁】：ParseStatus、ScreeningEligibility 和 ORM 字段读取。
    """

    if resume_version is None:
        return None
    # 异常分类有优先级：解析失败最高，其次 unknown 硬条件，再其次缺失字段和证据冲突。
    if resume_version.parse_status == ParseStatus.FAILED.value:
        return "parse_failed", "high"

    hard_conditions = result.hard_conditions_json or []
    if any(
        isinstance(item, dict) and item.get("result") == "unknown" for item in hard_conditions
    ):
        return "hard_condition_unknown", "high"

    missing_fields = resume_version.missing_fields_json or []
    if resume_version.parse_status == ParseStatus.NEEDS_MANUAL_REVIEW.value or missing_fields:
        return "missing_field", "medium"

    if result.eligibility == ScreeningEligibility.REVIEW_REQUIRED.value:
        return "evidence_conflict", "medium"

    return None


def _derive_status(result: ScreeningResultRow, actions: list[ReviewAction]) -> ReviewQueueStatus:
    """根据人工处置和已有复核动作推导队列项状态。

    参数：
    - result：筛选结果 ORM 记录；
    - actions：该结果的历史 ReviewAction 列表。

    返回：
    - ReviewQueueStatus：resolved、in_review 或 open。

    【被谁调用】：list_review_queue。
    【调用了谁】：HumanDisposition、_IN_REVIEW_ACTION_TYPES。
    """

    if result.human_disposition != HumanDisposition.UNREVIEWED.value:
        return "resolved"
    if any(action.action_type in _IN_REVIEW_ACTION_TYPES for action in actions):
        return "in_review"
    return "open"


def list_review_queue(
    db: Session,
    *,
    task_code: str | None = None,
    status: str | None = None,
    priority: str | None = None,
    anomaly_type: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> ReviewQueuePage:
    """从现有业务表动态投影复核队列，并执行过滤、排序和分页。

    参数：
    - db：数据库 Session；
    - task_code：可选 TASK 编号过滤；
    - status：可选队列状态过滤；
    - priority：可选优先级过滤；
    - anomaly_type：可选异常类型过滤；
    - page：页码，从 1 开始；
    - page_size：每页条数。

    返回：
    - ReviewQueuePage：复核队列总数、当前页条目和分页元数据。

    【被谁调用】：reviews 路由的 get_review_queue。
    【调用了谁】：_classify_result、_derive_status、各业务表批量查询、ReviewQueueItem。
    """

    # 队列不是新表，而是从结果、简历版本、岗位版本和复核动作动态投影；
    # 先按任务过滤，减少后续批量加载的集合规模。
    task_ids: set[int] | None = None
    if task_code:
        task = db.scalar(select(ScreeningTask).where(ScreeningTask.task_code == task_code))
        if task is None:
            raise ReviewServiceError("筛选任务不存在", 404)
        task_ids = {task.id}

    stmt = select(ScreeningResultRow)
    if task_ids is not None:
        stmt = stmt.where(ScreeningResultRow.task_id.in_(task_ids))
    results = list(db.scalars(stmt))
    if not results:
        return ReviewQueuePage(total=0, items=[], page=page, page_size=page_size)

    result_ids = [row.id for row in results]
    task_id_set = {row.task_id for row in results}
    resume_version_id_set = {row.resume_version_id for row in results}

    # 把关联记录一次性批量读入内存，避免在循环里逐条查询造成 N+1 数据库访问。
    tasks = {
        row.id: row
        for row in db.scalars(select(ScreeningTask).where(ScreeningTask.id.in_(task_id_set)))
    }
    resume_versions = {
        row.id: row
        for row in db.scalars(
            select(ResumeVersion).where(ResumeVersion.id.in_(resume_version_id_set))
        )
    }

    job_version_id_set = {row.job_version_id for row in tasks.values()}
    job_versions = {
        row.id: row
        for row in db.scalars(select(JobVersion).where(JobVersion.id.in_(job_version_id_set)))
    }
    job_id_set = {row.job_id for row in job_versions.values()}
    jobs = {row.id: row for row in db.scalars(select(Job).where(Job.id.in_(job_id_set)))}

    creator_id_set = {row.created_by for row in tasks.values()}
    users = {row.id: row for row in db.scalars(select(User).where(User.id.in_(creator_id_set)))}

    actions = list(db.scalars(select(ReviewAction).where(ReviewAction.result_id.in_(result_ids))))
    actions_by_result: dict[int, list[ReviewAction]] = {}
    for action in actions:
        actions_by_result.setdefault(action.result_id, []).append(action)

    items: list[ReviewQueueItem] = []
    for row in results:
        task = tasks.get(row.task_id)
        resume_version = resume_versions.get(row.resume_version_id)
        if task is None:
            continue
        classification = _classify_result(row, resume_version)
        if classification is None:
            continue
        anomaly, prio = classification

        job_version = job_versions.get(task.job_version_id)
        if job_version is None:
            continue
        job = jobs.get(job_version.job_id)
        if job is None:
            continue

        owner = users.get(task.created_by)
        items.append(
            ReviewQueueItem(
                review_item_id=f"REVIEW-{row.id:06d}",
                task_code=task.task_code,
                job_code=job.job_code,
                candidate_code=row.candidate_code,
                result_id=f"RESULT-{row.id}",
                anomaly_type=anomaly,
                priority=prio,
                waiting_since=row.created_at,
                owner=owner.username if owner is not None else "unassigned",
                status=_derive_status(row, actions_by_result.get(row.id, [])),
            )
        )

    if anomaly_type:
        items = [item for item in items if item.anomaly_type == anomaly_type]
    if priority:
        items = [item for item in items if item.priority == priority]
    if status:
        items = [item for item in items if item.status == status]

    # 排序顺序固定为：优先级 -> 等待时间 -> 业务编号，保证同名条件下列表稳定可复现。
    items.sort(
        key=lambda item: (
            _PRIORITY_RANK[item.priority],
            item.waiting_since,
            item.review_item_id,
        )
    )

    total = len(items)
    start = (page - 1) * page_size
    return ReviewQueuePage(
        total=total,
        items=items[start : start + page_size],
        page=page,
        page_size=page_size,
    )


# ==================== 通用复核动作 ====================
def record_review_action(
    db: Session,
    payload: ReviewActionCreate,
    current_user: CurrentUser,
) -> ReviewActionResponse:
    """记录一条通用复核动作；只有 human_disposition 会同步改写结果。

    参数：
    - db：数据库 Session；
    - payload：动作类型、前后值、原因等请求数据；
    - current_user：当前登录用户。

    返回：
    - ReviewActionResponse：已落库动作的业务编号和展示信息。

    【被谁调用】：reviews 路由的 create_review_action。
    【调用了谁】：_get_result_by_code、ReviewAction、record_audit_event、Session.commit。
    """

    result = _get_result_by_code(db, payload.result_id)
    action = ReviewAction(
        result_id=result.id,
        actor_id=current_user.id,
        action_type=payload.action_type,
        old_value_json=payload.old_value,
        new_value_json=payload.new_value,
        reason=payload.reason,
    )
    db.add(action)
    db.flush()

    # 通用动作默认只留痕；只有明确提交 human_disposition 时才同步修改结果，
    # 防止 note 或 request_review 被误认为改写了系统结论。
    if payload.action_type == "human_disposition" and isinstance(payload.new_value, dict):
        disposition = payload.new_value.get("human_disposition")
        if disposition in _HUMAN_DISPOSITION_VALUES:
            result.human_disposition = disposition

    # 复核动作和审计在同一事务提交，commit=False 由下方统一提交。
    record_audit_event(
        db,
        action="review.action_recorded",
        actor_id=current_user.id,
        entity_type="screening_result",
        entity_id=f"RESULT-{result.id}",
        task_id=result.task_id,
        detail_json={
            "action_type": payload.action_type,
            "result_id": f"RESULT-{result.id}",
        },
        commit=False,
    )
    db.commit()
    db.refresh(action)
    return ReviewActionResponse(
        action_id=f"ACTION-{action.id}",
        result_id=f"RESULT-{result.id}",
        action_type=action.action_type,
        actor=current_user.username,
        reason=action.reason or "",
        created_at=action.created_at,
    )


# ==================== unknown 条件确认 ====================
def resolve_unknown_condition(
    db: Session,
    result_code: str,
    payload: ResolveUnknownRequest,
    current_user: CurrentUser,
) -> ResolveUnknownResponse:
    """把一条 unknown 硬性条件人工确认为 pass/fail 并重算 eligibility。

    参数：
    - db：数据库 Session；
    - result_code：RESULT 业务编号；
    - payload：规则编号、确认结果和原因；
    - current_user：执行确认的用户。

    返回：
    - ResolveUnknownResponse：动作编号、确认结果和重算后的资格状态。

    【被谁调用】：reviews 路由的 resolve_unknown。
    【调用了谁】：_get_result_by_code、ReviewAction、record_audit_event、Session.commit。
    """

    result = _get_result_by_code(db, result_code)
    # 使用深拷贝修改 JSON，避免直接改动 ORM 引用的旧列表导致异常回滚时状态不一致。
    hard_conditions = copy.deepcopy(list(result.hard_conditions_json or []))

    target_index: int | None = None
    target: dict | None = None
    for index, item in enumerate(hard_conditions):
        if isinstance(item, dict) and item.get("rule_id") == payload.rule_id:
            target_index = index
            target = item
            break

    if target_index is None or target is None:
        raise ReviewServiceError("规则不存在", 404)
    if target.get("result") != "unknown":
        raise ReviewServiceError("条件当前不是 unknown", 409)

    old_result = target.get("result")
    original_reason = target.get("reason") or ""
    new_reason = (
        f"人工确认({payload.reason})；原系统原因：{original_reason}"
        if original_reason
        else f"人工确认({payload.reason})"
    )
    target["result"] = payload.decision
    target["reason"] = new_reason
    hard_conditions[target_index] = target
    result.hard_conditions_json = hard_conditions

    condition_results = [
        item.get("result") for item in hard_conditions if isinstance(item, dict)
    ]
    # 资格重算按“任一失败 -> rejected；仍有 unknown -> review_required；否则 eligible”，
    # 防止人工确认后仍保留过期的资格结论。
    if "fail" in condition_results:
        new_eligibility = ScreeningEligibility.REJECTED.value
    elif "unknown" in condition_results:
        new_eligibility = ScreeningEligibility.REVIEW_REQUIRED.value
    else:
        new_eligibility = ScreeningEligibility.ELIGIBLE.value
    result.eligibility = new_eligibility

    action = ReviewAction(
        result_id=result.id,
        actor_id=current_user.id,
        action_type="resolve_unknown",
        old_value_json={"rule_id": payload.rule_id, "result": old_result},
        new_value_json={"rule_id": payload.rule_id, "result": payload.decision},
        reason=payload.reason,
    )
    db.add(action)
    db.flush()

    # 复核动作、结果更新和审计放同一事务，避免只改了一半。
    record_audit_event(
        db,
        action="review.unknown_resolved",
        actor_id=current_user.id,
        entity_type="screening_result",
        entity_id=f"RESULT-{result.id}",
        task_id=result.task_id,
        detail_json={
            "rule_id": payload.rule_id,
            "decision": payload.decision,
            "eligibility": new_eligibility,
        },
        commit=False,
    )
    db.commit()
    db.refresh(action)
    return ResolveUnknownResponse(
        action_id=f"ACTION-{action.id}",
        result_id=f"RESULT-{result.id}",
        rule_id=payload.rule_id,
        decision=payload.decision,
        eligibility=ScreeningEligibility(new_eligibility),
        created_at=action.created_at,
    )


# ==================== 人工处置 ====================
def set_human_disposition(
    db: Session,
    result_code: str,
    payload: HumanDispositionRequest,
    current_user: CurrentUser,
) -> HumanDispositionResponse:
    """更新人工处置状态，不改变系统原始 eligibility 和分数。

    参数：
    - db：数据库 Session；
    - result_code：RESULT 业务编号；
    - payload：人工处置状态和原因；
    - current_user：执行处置的用户。

    返回：
    - HumanDispositionResponse：动作编号、处置结果、操作人和时间。

    【被谁调用】：reviews 路由的 human_disposition。
    【调用了谁】：_get_result_by_code、ReviewAction、record_audit_event、Session.commit。
    """

    result = _get_result_by_code(db, result_code)
    # 人工处置是业务判断，和系统自动 eligibility 分开保存，保留原始算法结论供回看。
    old_disposition = result.human_disposition
    result.human_disposition = payload.disposition

    action = ReviewAction(
        result_id=result.id,
        actor_id=current_user.id,
        action_type="human_disposition",
        old_value_json={"human_disposition": old_disposition},
        new_value_json={"human_disposition": payload.disposition},
        reason=payload.reason,
    )
    db.add(action)
    db.flush()

    record_audit_event(
        db,
        action="review.human_disposition_updated",
        actor_id=current_user.id,
        entity_type="screening_result",
        entity_id=f"RESULT-{result.id}",
        task_id=result.task_id,
        detail_json={
            "disposition": payload.disposition,
            "previous": old_disposition,
        },
        commit=False,
    )
    db.commit()
    db.refresh(action)
    return HumanDispositionResponse(
        action_id=f"ACTION-{action.id}",
        result_id=f"RESULT-{result.id}",
        disposition=HumanDisposition(payload.disposition),
        actor=current_user.username,
        reason=payload.reason,
        created_at=action.created_at,
    )


# ==================== 字段人工补录 ====================
# 字段补录采用白名单，只允许修改结构化简历中的有限字段，避免任意路径写入敏感数据。
_COLLECTION_ITEM_FIELDS: dict[str, set[str]] = {
    "education": {"school", "degree", "major", "start_date", "end_date"},
    "experiences": {"company", "title", "employment_type", "start_date", "end_date"},
    "projects": {"name", "role", "start_date", "end_date"},
    "skills": {"name", "context"},
    "certificates": {"name", "issuer", "issued_at"},
}
_SCALAR_CORRECTION_FIELDS = {"preferred_city", "job_intent"}
_COLLECTION_APPEND_FIELDS = {"skills", "certificates"}
# 补录值不能夹带手机号、邮箱或身份证号；这些信息属于敏感表，不应进入普通解析 JSON。
_SENSITIVE_CORRECTION_TEXT = re.compile(
    r"(?:1[3-9]\d{9}|[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}|\b\d{17}[\dXx]\b)"
)


def _normalise_correction_path(field_path: str) -> str:
    """把缺失字段别名规范化为可安全写入 ResumeParsed 的路径。

    参数：
    - field_path：前端提交的字段路径或别名。

    返回：
    - str：标准化后的字段路径；不支持的路径抛出 422。

    【被谁调用】：correct_resume_field。
    【调用了谁】：re.fullmatch、_COLLECTION_ITEM_FIELDS、ReviewServiceError。
    """

    path = field_path.strip()
    # 兼容旧前端或模型给出的 resume./employment. 别名，统一映射到 ResumeParsed 路径。
    if path.startswith("resume."):
        path = path[len("resume.") :]
    if path.startswith("employment."):
        path = "experiences." + path[len("employment.") :]
    if path in _SCALAR_CORRECTION_FIELDS or path in _COLLECTION_APPEND_FIELDS:
        return path
    match = re.fullmatch(
        r"(education|experiences|projects|skills|certificates)(?:\[(\d+)\])?\.([a-z_]+)",
        path,
    )
    if match is None:
        raise ReviewServiceError("不支持的字段路径", 422)
    collection, _, field_name = match.groups()
    if field_name not in _COLLECTION_ITEM_FIELDS[collection]:
        raise ReviewServiceError("不支持的字段路径", 422)
    if match.group(2) is not None:
        return f"{collection}[{int(match.group(2))}].{field_name}"
    return f"{collection}.{field_name}"


def _validate_correction_scalar(value: str) -> str:
    """校验单个补录文本的长度和敏感信息边界。

    参数：
    - value：原始文本值。

    返回：
    - str：去除首尾空白后的安全文本。

    【被谁调用】：_split_collection_values、_apply_field_correction。
    【调用了谁】：_SENSITIVE_CORRECTION_TEXT、ReviewServiceError。
    """

    cleaned = value.strip()
    if not cleaned:
        raise ReviewServiceError("补录值不能为空", 422)
    if len(cleaned) > 500:
        raise ReviewServiceError("补录值过长", 422)
    # 先做正则拦截再做长度/空值校验后的写入，确保联系方式不会随人工补录进入主表。
    if _SENSITIVE_CORRECTION_TEXT.search(cleaned):
        raise ReviewServiceError("补录值不能包含手机号、邮箱或证件号", 422)
    return cleaned


def _split_collection_values(value: str | list[str]) -> list[str]:
    """把技能或证书补录文本拆成去重后的名称列表。

    参数：
    - value：单个字符串或字符串列表。

    返回：
    - list[str]：按分隔符拆分并忽略大小写重复后的名称列表。

    【被谁调用】：_apply_field_correction 的追加集合分支。
    【调用了谁】：_validate_correction_scalar、re.split、set。
    """

    raw_items = [value] if isinstance(value, str) else value
    values: list[str] = []
    seen: set[str] = set()
    for raw_item in raw_items:
        for part in re.split(r"[、,，;；\n]+", raw_item):
            cleaned = _validate_correction_scalar(part)
            key = cleaned.casefold()
            if key not in seen:
                seen.add(key)
                values.append(cleaned)
    if not values:
        raise ReviewServiceError("补录值不能为空", 422)
    if len(values) > 50:
        raise ReviewServiceError("一次补录的列表项过多", 422)
    return values


def _plain_correction_value(value: Any) -> str | list[str] | None:
    """把数据库中的前后值整理为响应使用的普通标量或列表。

    参数：
    - value：数据库 JSON 或标量值。

    返回：
    - str | list[str] | None：可用于历史展示和响应序列化的值。

    【被谁调用】：_apply_field_correction、list_field_corrections。
    【调用了谁】：无外部依赖。
    """

    if value is None or isinstance(value, str):
        return value
    if isinstance(value, list):
        return [str(item) for item in value]
    return str(value)


def _apply_field_correction(
    parsed: dict[str, Any],
    field_path: str,
    new_value: str | list[str],
) -> tuple[str | list[str] | None, str | list[str]]:
    """将一次补录应用到一个深拷贝的 ResumeParsed 字典。

    参数：
    - parsed：可修改的简历解析字典副本；
    - field_path：标准化字段路径；
    - new_value：补录文本或文本列表。

    返回：
    - tuple[旧值, 新值]：实际写入前后的值。

    【被谁调用】：correct_resume_field。
    【调用了谁】：_validate_correction_scalar、_split_collection_values、re.fullmatch。
    """

    if field_path in _SCALAR_CORRECTION_FIELDS:
        if not isinstance(new_value, str):
            raise ReviewServiceError("该字段只接受单个文本值", 422)
        cleaned = _validate_correction_scalar(new_value)
        old_value = parsed.get(field_path)
        if _plain_correction_value(old_value) == cleaned:
            raise ReviewServiceError("补录值与当前值相同，无需创建新版本", 409)
        parsed[field_path] = cleaned
        return _plain_correction_value(old_value), cleaned

    # 技能和证书允许按名称追加；已有名称按 casefold 去重，避免大小写差异产生重复项。
    if field_path in _COLLECTION_APPEND_FIELDS:
        items = list(parsed.get(field_path) or [])
        names: list[str] = []
        for item in items:
            if not isinstance(item, dict):
                raise ReviewServiceError("原简历列表格式异常", 500)
            name = item.get("name")
            if isinstance(name, str) and name.strip():
                names.append(name.strip())
        existing = {name.casefold() for name in names}
        added: list[str] = []
        for name in _split_collection_values(new_value):
            key = name.casefold()
            if key not in existing:
                existing.add(key)
                added.append(name)
        if not added:
            raise ReviewServiceError("补录值与当前值相同，无需创建新版本", 409)
        for name in added:
            new_item: dict[str, Any] = {"name": name, "evidence": []}
            if field_path == "skills":
                new_item["context"] = "人工补录"
            else:
                new_item.update({"issuer": None, "issued_at": None})
            items.append(new_item)
        parsed[field_path] = items
        return names, [*names, *added]

    match = re.fullmatch(
        r"(education|experiences|projects|skills|certificates)(?:\[(\d+)\])?\.([a-z_]+)",
        field_path,
    )
    if match is None:
        raise ReviewServiceError("不支持的字段路径", 422)
    collection, raw_index, field_name = match.groups()
    if field_name not in _COLLECTION_ITEM_FIELDS[collection]:
        raise ReviewServiceError("不支持的字段路径", 422)
    if not isinstance(new_value, str):
        raise ReviewServiceError("该字段只接受单个文本值", 422)
    cleaned = _validate_correction_scalar(new_value)

    items = list(parsed.get(collection) or [])
    target_index = int(raw_index) if raw_index is not None else 0
    if raw_index is not None:
        if target_index >= len(items):
            raise ReviewServiceError("目标字段下标不存在", 422)
        target = items[target_index]
    elif items:
        target = items[0]
    else:
        if collection in _COLLECTION_APPEND_FIELDS and field_name != "name":
            raise ReviewServiceError("该列表为空，请先补录名称", 422)
        target = {}
        items.append(target)
        target_index = 0
    if not isinstance(target, dict):
        raise ReviewServiceError("原简历列表格式异常", 500)

    old_value = target.get(field_name)
    # 值没有变化就不创建新版本，避免产生无意义的版本膨胀和审计噪声。
    if _plain_correction_value(old_value) == cleaned:
        raise ReviewServiceError("补录值与当前值相同，无需创建新版本", 409)
    target[field_name] = cleaned
    items[target_index] = target
    parsed[collection] = items
    return _plain_correction_value(old_value), cleaned


def _remaining_missing_fields(
    missing_fields: list[str],
    requested_path: str,
    normalised_path: str,
) -> list[str]:
    """从缺失字段列表中移除本次补录已解决的别名。

    参数：
    - missing_fields：旧版本的缺失字段列表；
    - requested_path：用户提交的原始路径；
    - normalised_path：标准化后的字段路径。

    返回：
    - list[str]：仍需要人工补录的字段列表。

    【被谁调用】：correct_resume_field。
    【调用了谁】：re.fullmatch、set/list 操作。
    """

    keys = {requested_path.strip(), normalised_path}
    match = re.fullmatch(
        r"(education|experiences|projects|skills|certificates)(?:\[(\d+)\])?\.([a-z_]+)",
        normalised_path,
    )
    if match is not None:
        collection, _, field_name = match.groups()
        keys.add(collection)
        keys.add(f"{collection}.{field_name}")
        if collection == "experiences":
            keys.add(f"employment.{field_name}")
    return [str(item).strip() for item in missing_fields if str(item).strip() not in keys]


def _version_status_after_correction(old_status: str, missing_fields: list[str]) -> str:
    """根据补录后是否还有缺失字段推导新版本解析状态。

    参数：
    - old_status：旧版本的 parse_status；
    - missing_fields：补录后的缺失字段列表。

    返回：
    - str：success、needs_manual_review 或 partial。

    【被谁调用】：correct_resume_field。
    【调用了谁】：ParseStatus。
    """

    if not missing_fields:
        return ParseStatus.SUCCESS.value
    if old_status == ParseStatus.NEEDS_MANUAL_REVIEW.value:
        return ParseStatus.NEEDS_MANUAL_REVIEW.value
    return ParseStatus.PARTIAL.value


def correct_resume_field(
    db: Session,
    result_code: str,
    payload: FieldCorrectionRequest,
    current_user: CurrentUser,
) -> FieldCorrectionResponse:
    """人工补录简历字段并生成新的不可变简历版本。

    参数：
    - db：数据库 Session；
    - result_code：RESULT 业务编号；
    - payload：字段路径、新值、原因和期望版本号；
    - current_user：执行补录的用户。

    返回：
    - FieldCorrectionResponse：新版本、前后值、操作人和时间。

    【被谁调用】：reviews 路由的 create_field_correction。
    【调用了谁】：_get_result_by_code、_apply_field_correction、_remaining_missing_fields、
    ResumeVersion、ResumeCorrection、ReviewAction、record_audit_event、Session.commit。
    """

    result = _get_result_by_code(db, result_code)
    old_version = db.get(ResumeVersion, result.resume_version_id)
    if old_version is None:
        raise ReviewServiceError("简历版本不存在", 500)
    resume = db.get(Resume, old_version.resume_id)
    if resume is None:
        raise ReviewServiceError("候选人不存在", 500)
    # 乐观版本校验：页面看到的版本必须仍是当前版本，防止两个审核人并发覆盖。
    if payload.expected_version_no != old_version.version_no:
        raise ReviewServiceError("简历版本已变化，请刷新后再提交", 409)
    if resume.current_version_no != old_version.version_no:
        raise ReviewServiceError("简历已有更新版本，请刷新后再提交", 409)
    if not isinstance(old_version.parsed_json, dict) or old_version.parse_status in {
        ParseStatus.FAILED.value,
        "pending",
    }:
        raise ReviewServiceError("解析失败简历没有可修订的结构化字段", 409)

    requested_path = payload.field_path.strip()
    field_path = _normalise_correction_path(requested_path)
    # 只在深拷贝上应用补录，旧版本的 parsed_json 保持原样；后面通过新增 ResumeVersion 留痕。
    parsed = copy.deepcopy(old_version.parsed_json)
    old_value, applied_value = _apply_field_correction(parsed, field_path, payload.new_value)

    old_missing_raw = old_version.missing_fields_json or parsed.get("missing_fields") or []
    old_missing = (
        [str(item).strip() for item in old_missing_raw if str(item).strip()]
        if isinstance(old_missing_raw, list)
        else []
    )
    new_missing = _remaining_missing_fields(old_missing, requested_path, field_path)
    new_status = _version_status_after_correction(old_version.parse_status, new_missing)

    max_version_no = int(
        db.scalar(
            select(func.max(ResumeVersion.version_no)).where(
                ResumeVersion.resume_id == resume.id
            )
        )
        or 0
    )
    next_version_no = max(max_version_no, old_version.version_no) + 1
    parsed["resume_version_id"] = f"{resume.candidate_code}:v{next_version_no}"
    parsed["parse_status"] = new_status
    parsed["missing_fields"] = new_missing
    try:
        ResumeParsed.model_validate(parsed)
    except ValidationError as exc:
        raise ReviewServiceError("补录后的简历字段不合法", 422) from exc

    # 补录结果写入新版本，而不是原地改旧版本；原筛选结果仍指向旧 resume_version_id。
    new_version = ResumeVersion(
        resume_id=resume.id,
        version_no=next_version_no,
        source_file_id=old_version.source_file_id,
        parsed_json=parsed,
        parse_status=new_status,
        missing_fields_json=new_missing,
        model_version=old_version.model_version,
        prompt_version=old_version.prompt_version,
    )
    db.add(new_version)
    db.flush()

    correction = ResumeCorrection(
        resume_id=resume.id,
        resume_version_id=old_version.id,
        field_path=field_path,
        old_value_json=old_value,
        new_value_json=applied_value,
        reason=payload.reason,
        actor_id=current_user.id,
    )
    db.add(correction)
    db.flush()

    action = ReviewAction(
        result_id=result.id,
        actor_id=current_user.id,
        action_type="field_correction",
        old_value_json={
            "field_path": field_path,
            "value": old_value,
            "resume_version_no": old_version.version_no,
        },
        new_value_json={
            "field_path": field_path,
            "value": applied_value,
            "resume_version_no": next_version_no,
        },
        reason=payload.reason,
    )
    db.add(action)
    db.flush()
    resume.current_version_no = next_version_no

    # 补录记录、复核动作、候选人当前版本指针和审计一起提交，保证链条完整。
    task = db.get(ScreeningTask, result.task_id)
    record_audit_event(
        db,
        action="resume.field_corrected",
        actor_id=current_user.id,
        entity_type="resume",
        entity_id=resume.candidate_code,
        task_id=result.task_id,
        detail_json={
            "field_path": field_path,
            "correction_id": f"CORR-{correction.id}",
            "previous_version_no": old_version.version_no,
            "new_version_no": next_version_no,
        },
        model_version=old_version.model_version,
        prompt_version=old_version.prompt_version,
        rule_version=task.rule_version if task is not None else None,
        commit=False,
    )
    db.commit()
    db.refresh(correction)
    db.refresh(action)
    return FieldCorrectionResponse(
        action_id=f"ACTION-{action.id}",
        correction_id=f"CORR-{correction.id}",
        result_id=f"RESULT-{result.id}",
        field_path=field_path,
        old_value=old_value,
        new_value=applied_value,
        previous_version_no=old_version.version_no,
        new_version_no=next_version_no,
        actor=current_user.username,
        reason=payload.reason,
        created_at=correction.created_at,
    )


def list_field_corrections(
    db: Session,
    result_code: str,
) -> list[FieldCorrectionHistoryItem]:
    """读取候选人简历的字段补录历史。

    参数：
    - db：数据库 Session；
    - result_code：RESULT 业务编号。

    返回：
    - list[FieldCorrectionHistoryItem]：按时间顺序排列的补录记录。

    【被谁调用】：reviews 路由的 get_field_corrections。
    【调用了谁】：_get_result_by_code、Session.scalars、User、FieldCorrectionHistoryItem。
    """

    result = _get_result_by_code(db, result_code)
    version = db.get(ResumeVersion, result.resume_version_id)
    if version is None:
        raise ReviewServiceError("简历版本不存在", 500)
    # 补录历史按主键升序返回，页面刷新后能还原每次修改的时间顺序。
    corrections = list(
        db.scalars(
            select(ResumeCorrection)
            .where(ResumeCorrection.resume_id == version.resume_id)
            .order_by(ResumeCorrection.id.asc())
        )
    )
    history: list[FieldCorrectionHistoryItem] = []
    for correction in corrections:
        source_version = db.get(ResumeVersion, correction.resume_version_id)
        previous_no = source_version.version_no if source_version is not None else 1
        actor = db.get(User, correction.actor_id)
        history.append(
            FieldCorrectionHistoryItem(
                correction_id=f"CORR-{correction.id}",
                result_id=f"RESULT-{result.id}",
                field_path=correction.field_path,
                old_value=_plain_correction_value(correction.old_value_json),
                new_value=_plain_correction_value(correction.new_value_json) or "",
                previous_version_no=previous_no,
                new_version_no=previous_no + 1,
                actor=actor.username if actor is not None else str(correction.actor_id),
                reason=correction.reason or "",
                created_at=correction.created_at,
            )
        )
    return history

# ==================== 面试题 ====================
def _real_evidence_ids(db: Session, result_id: int) -> list[str]:
    """读取某条筛选结果当前的数据库证据编号。

    参数：
    - db：数据库 Session；
    - result_id：筛选结果主键。

    返回：
    - list[str]：形如 EVID-12 的真实证据编号列表。

    【被谁调用】：create_interview_questions。
    【调用了谁】：Session.scalars、Evidence。
    """
    rows = list(db.scalars(select(Evidence).where(Evidence.result_id == result_id)))
    return [f"EVID-{row.id}" for row in rows]


def _build_interview_questions(
    projects: list,
    skills: list,
    jd_skill_groups: list,
    jd_title: str | None,
    evidence_ids: list[str],
    count: int,
) -> list[dict]:
    """按确定性模板生成面试题草稿，优先级为项目 > 技能 > 场景。

    参数：
    - projects：候选人项目列表；
    - skills：候选人技能列表；
    - jd_skill_groups：岗位技能组配置；
    - jd_title：岗位标题；
    - evidence_ids：可用证据编号；
    - count：需要生成的题目数量。

    返回：
    - list[dict]：包含题型、题干、考察点、关联条件和证据的题目字典。

    【被谁调用】：create_interview_questions。
    【调用了谁】：list/dict 推导，不调用真实 LLM。
    """

    # 面试题采用确定性模板而非真实 LLM：相同简历/岗位输入得到稳定题目，便于测试和回放。
    project_names = [
        item.get("name") for item in projects if isinstance(item, dict) and item.get("name")
    ]

    jd_skills: list[str] = []
    for group in jd_skill_groups or []:
        if not isinstance(group, dict):
            continue
        try:
            weight = float(group.get("weight") or 0)
        except (TypeError, ValueError):
            weight = 0
        if weight > 0:
            jd_skills.extend(
                [skill for skill in (group.get("skills") or []) if skill]
            )
    candidate_skills = [
        item.get("name") for item in skills if isinstance(item, dict) and item.get("name")
    ]
    preferred_skills = jd_skills or candidate_skills
    title = jd_title or "该岗位"

    project_questions = [
        {
            "question_type": "project",
            "question": (
                f"请结合你在「{name}」项目中的工作，介绍你负责的模块、"
                "遇到的关键难点以及你的具体贡献。"
            ),
            "assessment_points": ["项目真实性", "技术深度", "问题分析"],
            "jd_requirement_ids": [],
            "evidence_ids": list(evidence_ids),
            "answer_guidance": "关注候选人是否说明自己负责的部分，而不是泛泛背诵项目背景。",
        }
        for name in project_names
    ]
    skill_questions = [
        {
            "question_type": "skill",
            "question": (
                f"请结合一个真实场景，说明你使用 {name} 解决过的具体问题，"
                "以及当时的取舍和结果。"
            ),
            "assessment_points": ["技能真实性", "问题分析", "落地能力"],
            "jd_requirement_ids": [],
            "evidence_ids": list(evidence_ids),
            "answer_guidance": "要求候选人说明具体场景和取舍，避免只背概念。",
        }
        for name in preferred_skills
    ]
    scenario_templates = [
        f"假设你进入「{title}」相关团队，上线后遇到核心功能偶发故障，请说明你的定位和解决思路。",
        f"在「{title}」工作中，需求与实现成本出现冲突时，你会如何和产品、同事沟通并推进？",
        f"针对「{title}」岗位，如果接手一个没有文档的旧系统，你会如何快速上手并保证质量？",
        f"假设「{title}」业务量快速增长，现有系统出现性能瓶颈，你会从哪些方面排查和优化？",
        f"在「{title}」团队中，如果发现同事的方案有明显缺陷，你会如何提出并推动改进？",
        f"针对「{title}」岗位的交付节奏，你如何在保证质量的前提下应对短期高压需求？",
    ]
    scenario_questions = [
        {
            "question_type": "scenario",
            "question": template,
            "assessment_points": ["问题定位", "沟通协作", "工程意识"],
            "jd_requirement_ids": [],
            "evidence_ids": list(evidence_ids),
            "answer_guidance": "关注候选人的思路是否清晰、是否有可执行的落地步骤。",
        }
        for template in scenario_templates
    ]

    # 先取项目题，再取技能题，最后用场景题补齐；题目不足时循环复用场景模板。
    selected = (project_questions + skill_questions + scenario_questions)[:count]
    index = 0
    while len(selected) < count:
        selected.append(scenario_questions[index % len(scenario_questions)])
        index += 1
    return selected


def _question_to_response(
    question: InterviewQuestion, result: ScreeningResultRow
) -> InterviewQuestionResponse:
    """把 InterviewQuestion ORM 行转换为 API 响应。

    参数：
    - question：面试题 ORM 记录；
    - result：所属筛选结果，用于业务编号上下文。

    返回：
    - InterviewQuestionResponse：题目、考察点、JD 条件、证据和草稿状态。

    【被谁调用】：list/create/update_interview_question。
    【调用了谁】：InterviewQuestionResponse。
    """
    return InterviewQuestionResponse(
        question_id=f"QUESTION-{question.id}",
        result_id=f"RESULT-{question.result_id}",
        question_type=cast(InterviewQuestionType, question.question_type),
        question=question.question,
        assessment_points=question.assessment_points_json or [],
        jd_requirement_ids=question.jd_requirement_ids_json or [],
        evidence_ids=question.evidence_ids_json or [],
        answer_guidance=question.answer_guidance,
        draft_status=cast(DraftStatus, question.draft_status),
    )



def list_interview_questions(
    db: Session,
    result_code: str,
) -> list[InterviewQuestionResponse]:
    """按创建顺序读取某候选人结果已保存的面试题。

    参数：
    - db：数据库 Session；
    - result_code：RESULT 业务编号。

    返回：
    - list[InterviewQuestionResponse]：已保存的题目列表。

    【被谁调用】：reviews 路由的 get_interview_questions。
    【调用了谁】：_get_result_by_code、Session.scalars、_question_to_response。
    """

    result = _get_result_by_code(db, result_code)
    rows = list(
        db.scalars(
            select(InterviewQuestion)
            .where(InterviewQuestion.result_id == result.id)
            .order_by(InterviewQuestion.id.asc())
        )
    )
    return [_question_to_response(row, result) for row in rows]

def _load_generation_inputs(
    resume_version: ResumeVersion | None,
    job_version: JobVersion | None,
    job: Job | None,
) -> tuple[list, list, list, str | None]:
    """从简历版本和 JD 版本读取生成面试题所需的安全字段。

    参数：
    - resume_version：简历版本，可为空；
    - job_version：岗位 JD 版本，可为空；
    - job：岗位主记录，可为空。

    返回：
    - tuple[list, list, list, str | None]：项目、技能、JD 技能组和岗位标题。

    【被谁调用】：create_interview_questions。
    【调用了谁】：ResumeVersion/JobVersion/Job 的 JSON 字段读取。
    """

    parsed_resume = (resume_version.parsed_json if resume_version else None) or {}
    parsed_jd = (job_version.parsed_jd_json if job_version else None) or {}
    projects = parsed_resume.get("projects") or []
    skills = parsed_resume.get("skills") or []
    jd_skill_groups = parsed_jd.get("skill_groups") or []
    jd_title = parsed_jd.get("title") or (job.title if job else None)
    return projects, skills, jd_skill_groups, jd_title


def create_interview_questions(
    db: Session,
    payload: InterviewQuestionCreateRequest,
    current_user: CurrentUser,
) -> InterviewQuestionCreateResponse:
    """生成一组面试题草稿，或重生成指定单道未审批题目。

    参数：
    - db：数据库 Session；
    - payload：结果编号、生成模式、数量和替换题编号；
    - current_user：执行生成的用户。

    返回：
    - InterviewQuestionCreateResponse：生成或重生成后的题目列表。

    【被谁调用】：reviews 路由的 create_questions。
    【调用了谁】：_get_result_by_code、_load_generation_inputs、_build_interview_questions、
    InterviewQuestion、record_audit_event、Session.commit。
    """

    result = _get_result_by_code(db, payload.result_id)
    task = db.get(ScreeningTask, result.task_id)
    resume_version = db.get(ResumeVersion, result.resume_version_id)
    job_version = db.get(JobVersion, task.job_version_id) if task is not None else None
    job = db.get(Job, job_version.job_id) if job_version is not None else None

    projects, skills, jd_skill_groups, jd_title = _load_generation_inputs(
        resume_version, job_version, job
    )
    evidence_ids = _real_evidence_ids(db, result.id)

    # generate_all 只替换 draft 题目，已审批题目保留；重新生成单题也不允许覆盖 approved。
    if payload.mode == "generate_all":
        drafts = list(
            db.scalars(
                select(InterviewQuestion).where(
                    InterviewQuestion.result_id == result.id,
                    InterviewQuestion.draft_status == "draft",
                )
            )
        )
        for draft in drafts:
            db.delete(draft)

        created: list[InterviewQuestion] = []
        for item in _build_interview_questions(
            projects, skills, jd_skill_groups, jd_title, evidence_ids, payload.count
        ):
            question = InterviewQuestion(
                result_id=result.id,
                question_type=item["question_type"],
                question=item["question"],
                assessment_points_json=item["assessment_points"],
                jd_requirement_ids_json=item["jd_requirement_ids"],
                evidence_ids_json=item["evidence_ids"],
                answer_guidance=item["answer_guidance"],
                draft_status="draft",
                created_by=current_user.id,
            )
            db.add(question)
            created.append(question)

        db.flush()
        record_audit_event(
            db,
            action="review.interview_questions_generated",
            actor_id=current_user.id,
            entity_type="screening_result",
            entity_id=f"RESULT-{result.id}",
            task_id=result.task_id,
            detail_json={"mode": "generate_all", "count": payload.count},
            commit=False,
        )
        db.commit()
        for question in created:
            db.refresh(question)
        return InterviewQuestionCreateResponse(
            result_id=f"RESULT-{result.id}",
            mode=payload.mode,
            items=[_question_to_response(question, result) for question in created],
        )

    # regenerate_one
    if not payload.replace_question_id:
        raise ReviewServiceError("regenerate_one 必须提供 replace_question_id", 422)
    question_id = _parse_code_int(payload.replace_question_id, "QUESTION-", "面试题不存在")
    existing = db.get(InterviewQuestion, question_id)
    if existing is None or existing.result_id != result.id:
        raise ReviewServiceError("面试题不存在", 404)
    # 已审批题目属于人工确认结果，不能被再次生成覆盖，需先走独立修改/退回流程。
    if existing.draft_status == "approved":
        raise ReviewServiceError("已审批的面试题不能重生成", 409)

    replacement = _build_interview_questions(
        projects, skills, jd_skill_groups, jd_title, evidence_ids, 1
    )[0]
    existing.question_type = replacement["question_type"]
    existing.question = replacement["question"]
    existing.assessment_points_json = replacement["assessment_points"]
    existing.jd_requirement_ids_json = replacement["jd_requirement_ids"]
    existing.evidence_ids_json = replacement["evidence_ids"]
    existing.answer_guidance = replacement["answer_guidance"]
    existing.draft_status = "draft"

    record_audit_event(
        db,
        action="review.interview_questions_generated",
        actor_id=current_user.id,
        entity_type="interview_question",
        entity_id=f"QUESTION-{existing.id}",
        task_id=result.task_id,
        detail_json={"mode": "regenerate_one", "question_id": f"QUESTION-{existing.id}"},
        commit=False,
    )
    db.commit()
    db.refresh(existing)
    return InterviewQuestionCreateResponse(
        result_id=f"RESULT-{result.id}",
        mode=payload.mode,
        items=[_question_to_response(existing, result)],
    )


def update_interview_question(
    db: Session,
    question_code: str,
    payload: InterviewQuestionUpdateRequest,
    current_user: CurrentUser,
) -> InterviewQuestionResponse:
    """修改面试题草稿，并限制审批状态的修改角色。

    参数：
    - db：数据库 Session；
    - question_code：QUESTION 业务编号；
    - payload：要修改的题目字段；
    - current_user：当前用户，用于角色判断。

    返回：
    - InterviewQuestionResponse：更新后的题目。

    【被谁调用】：reviews 路由的 update_question。
    【调用了谁】：_parse_code_int、_validate_jd_requirement_ids、_resolve_evidence_ids、
    record_audit_event、Session.commit。
    """

    question_id = _parse_code_int(question_code, "QUESTION-", "面试题不存在")
    question = db.get(InterviewQuestion, question_id)
    if question is None:
        raise ReviewServiceError("面试题不存在", 404)
    result = db.get(ScreeningResultRow, question.result_id)
    if result is None:
        raise ReviewServiceError("候选人结果不存在", 404)

    # 审批后的题目修改权限只给 reviewer/admin；招聘人员可以创建草稿但不能改已审批内容。
    if question.draft_status == "approved" and current_user.role not in (
        UserRole.REVIEWER,
        UserRole.ADMIN,
    ):
        raise ReviewServiceError("已审批的面试题不能由招聘人员修改", 403)
    if payload.jd_requirement_ids is not None:
        _validate_jd_requirement_ids(db, result, payload.jd_requirement_ids)
    if payload.evidence_ids is not None:
        _resolve_evidence_ids(db, result.id, payload.evidence_ids)

    # 草稿状态中的 approved/returned 是审批动作，必须再次校验角色，不能只靠前端菜单隐藏。
    if payload.draft_status in ("approved", "returned") and current_user.role not in (
        UserRole.REVIEWER,
        UserRole.ADMIN,
    ):
        raise ReviewServiceError("当前角色无权审批面试题", 403)

    changed: list[str] = []
    if payload.question_type is not None:
        question.question_type = payload.question_type
        changed.append("question_type")
    if payload.question is not None:
        question.question = payload.question
        changed.append("question")
    if payload.assessment_points is not None:
        question.assessment_points_json = payload.assessment_points
        changed.append("assessment_points")
    if payload.jd_requirement_ids is not None:
        question.jd_requirement_ids_json = payload.jd_requirement_ids
        changed.append("jd_requirement_ids")
    if payload.evidence_ids is not None:
        question.evidence_ids_json = payload.evidence_ids
        changed.append("evidence_ids")
    if payload.answer_guidance is not None:
        question.answer_guidance = payload.answer_guidance
        changed.append("answer_guidance")
    if payload.draft_status is not None:
        question.draft_status = payload.draft_status
        changed.append("draft_status")

    # 记录本次修改字段清单，便于审核追溯；最终状态和审计同一事务提交。
    record_audit_event(
        db,
        action="review.interview_question_updated",
        actor_id=current_user.id,
        entity_type="interview_question",
        entity_id=f"QUESTION-{question.id}",
        task_id=result.task_id,
        detail_json={"question_id": f"QUESTION-{question.id}", "fields": changed},
        commit=False,
    )
    db.commit()
    db.refresh(question)
    return _question_to_response(question, result)


def delete_interview_question(
    db: Session,
    question_code: str,
    current_user: CurrentUser,
) -> None:
    """删除尚未审批的面试题草稿并记录删除审计。

    参数：
    - db：数据库 Session；
    - question_code：QUESTION 业务编号；
    - current_user：执行删除的用户。

    返回：
    - None；删除完成后由路由返回 204。

    【被谁调用】：reviews 路由的 delete_question。
    【调用了谁】：_parse_code_int、record_audit_event、Session.delete/commit。
    """

    question_id = _parse_code_int(question_code, "QUESTION-", "面试题不存在")
    question = db.get(InterviewQuestion, question_id)
    if question is None:
        raise ReviewServiceError("面试题不存在", 404)
    result = db.get(ScreeningResultRow, question.result_id)
    if result is None:
        raise ReviewServiceError("候选人结果不存在", 404)
    # 只有草稿允许直接删除；已审批或已退回题目保留，避免删除人工确认过的内容。
    if question.draft_status != "draft":
        raise ReviewServiceError("已审批或已退回的面试题不能直接删除", 409)

    record_audit_event(
        db,
        action="review.interview_question_deleted",
        actor_id=current_user.id,
        entity_type="interview_question",
        entity_id=f"QUESTION-{question.id}",
        task_id=result.task_id,
        detail_json={
            "question_id": f"QUESTION-{question.id}",
            "result_id": f"RESULT-{result.id}",
            "question_type": question.question_type,
        },
        commit=False,
    )
    db.delete(question)
    db.commit()


# ==================== 评语草稿 ====================
def _username_by_id(db: Session, user_id: int | None) -> str | None:
    """按用户主键读取用户名，用户不存在或为空时返回 None。

    参数：
    - db：数据库 Session；
    - user_id：可选的用户主键。

    返回：
    - str | None：用户名；无法解析时返回 None。

    【被谁调用】：_comment_to_response。
    【调用了谁】：Session.get(User)。
    """
    if user_id is None:
        return None
    user = db.get(User, user_id)
    return user.username if user is not None else None


def _comment_to_response(
    db: Session, comment: ReviewComment, result: ScreeningResultRow
) -> ReviewCommentResponse:
    """把 ReviewComment ORM 行转换为评语响应。

    参数：
    - db：数据库 Session；
    - comment：评语草稿记录；
    - result：所属筛选结果。

    返回：
    - ReviewCommentResponse：评语文本、证据、状态、审核人和时间。

    【被谁调用】：get/create/update_review_comment。
    【调用了谁】：_username_by_id、ReviewCommentResponse。
    """
    return ReviewCommentResponse(
        comment_id=f"COMMENT-{comment.id}",
        result_id=f"RESULT-{comment.result_id}",
        draft_text=comment.draft_text,
        evidence_ids=comment.evidence_ids_json or [],
        status=cast(DraftStatus, comment.status),
        reviewer=_username_by_id(db, comment.reviewer_id),
        created_at=comment.created_at,
        updated_at=comment.updated_at,
    )



def get_review_comment(
    db: Session,
    result_code: str,
) -> ReviewCommentResponse | None:
    """读取一个筛选结果当前的评语草稿，不存在时返回 None。

    参数：
    - db：数据库 Session；
    - result_code：RESULT 业务编号。

    返回：
    - ReviewCommentResponse | None：当前评语，未创建时返回 None。

    【被谁调用】：reviews 路由的 read_review_comment。
    【调用了谁】：_get_result_by_code、Session.scalar、_comment_to_response。
    """

    result = _get_result_by_code(db, result_code)
    comment = db.scalar(select(ReviewComment).where(ReviewComment.result_id == result.id))
    return _comment_to_response(db, comment, result) if comment is not None else None

def create_review_comment(
    db: Session,
    payload: ReviewCommentCreateRequest,
    current_user: CurrentUser,
) -> ReviewCommentResponse:
    """为一个筛选结果创建唯一的评语草稿。

    参数：
    - db：数据库 Session；
    - payload：结果编号、评语文本和证据编号；
    - current_user：创建评语的用户。

    返回：
    - ReviewCommentResponse：新建的评语草稿。

    【被谁调用】：reviews 路由的 create_comment。
    【调用了谁】：_get_result_by_code、_resolve_evidence_ids、ReviewComment、record_audit_event。
    """

    result = _get_result_by_code(db, payload.result_id)
    # 每个筛选结果最多一条评语，数据库唯一约束和这里的前置查询共同保证幂等边界。
    existing = db.scalar(select(ReviewComment).where(ReviewComment.result_id == result.id))
    if existing is not None:
        raise ReviewServiceError("该候选人已存在评语", 409)
    _resolve_evidence_ids(db, result.id, payload.evidence_ids)

    comment = ReviewComment(
        result_id=result.id,
        draft_text=payload.draft_text,
        evidence_ids_json=payload.evidence_ids,
        status="draft",
        reviewer_id=None,
    )
    db.add(comment)
    db.flush()

    record_audit_event(
        db,
        action="review.comment_draft_created",
        actor_id=current_user.id,
        entity_type="review_comment",
        entity_id=f"COMMENT-{comment.id}",
        task_id=result.task_id,
        detail_json={"result_id": f"RESULT-{result.id}"},
        commit=False,
    )
    db.commit()
    db.refresh(comment)
    return _comment_to_response(db, comment, result)


def update_review_comment(
    db: Session,
    comment_code: str,
    payload: ReviewCommentUpdateRequest,
    current_user: CurrentUser,
) -> ReviewCommentResponse:
    """修改或审核评语草稿，并执行角色和状态流转校验。

    参数：
    - db：数据库 Session；
    - comment_code：COMMENT 业务编号；
    - payload：评语文本、证据或状态修改；
    - current_user：当前用户，用于审批权限判断。

    返回：
    - ReviewCommentResponse：更新后的评语草稿。

    【被谁调用】：reviews 路由的 update_comment。
    【调用了谁】：_parse_code_int、_resolve_evidence_ids、record_audit_event、Session.commit。
    """

    comment_id = _parse_code_int(comment_code, "COMMENT-", "评语不存在")
    comment = db.get(ReviewComment, comment_id)
    if comment is None:
        raise ReviewServiceError("评语不存在", 404)
    result = db.get(ScreeningResultRow, comment.result_id)
    if result is None:
        raise ReviewServiceError("候选人结果不存在", 404)

    previous_status = comment.status
    if comment.status == "approved" and current_user.role not in (
        UserRole.REVIEWER,
        UserRole.ADMIN,
    ):
        raise ReviewServiceError("已审批的评语不能由招聘人员修改", 403)

    approving = payload.status in ("approved", "returned")
    # 评语审批只能由审核人员或管理员完成，招聘人员只能编辑草稿。
    if approving and current_user.role not in (UserRole.REVIEWER, UserRole.ADMIN):
        raise ReviewServiceError("当前角色无权审批评语", 403)
    # 被退回的评语必须先修改并重新提交为 draft，不能原样反复审批。
    if approving and comment.status == "returned":
        raise ReviewServiceError("退回评语需修订并重新提交后才能再次审核", 409)
    if payload.status == "draft" and comment.status not in {"draft", "returned"}:
        raise ReviewServiceError("只有草稿或已退回评语可以重新提交审核", 409)

    # 对退回评语重新提交时强制要求文本或证据发生真实变化，防止“点一下重提”绕过审核。
    if payload.status == "draft" and comment.status == "returned":
        next_text = payload.draft_text if payload.draft_text is not None else comment.draft_text
        next_evidence = (
            payload.evidence_ids
            if payload.evidence_ids is not None
            else (comment.evidence_ids_json or [])
        )
        if (
            next_text.strip() == comment.draft_text.strip()
            and next_evidence == (comment.evidence_ids_json or [])
        ):
            raise ReviewServiceError("退回评语修订后才能重新提交", 422)

    changed: list[str] = []
    if payload.draft_text is not None:
        comment.draft_text = payload.draft_text
        changed.append("draft_text")
    if payload.evidence_ids is not None:
        _resolve_evidence_ids(db, comment.result_id, payload.evidence_ids)
        comment.evidence_ids_json = payload.evidence_ids
        changed.append("evidence_ids")
    if payload.status is not None:
        comment.status = payload.status
        changed.append("status")
        # approved/returned 记录当前审核人；重新回到 draft 时清空审核人，等待下一轮审核。
        if approving:
            comment.reviewer_id = current_user.id
        elif payload.status == "draft":
            # 退回修订重提后清除上次审核人，等待新一轮审核。
            comment.reviewer_id = None

    # 评语状态、审核人和审计在同一事务提交，面试/复核页面刷新后能复现完整流转。
    record_audit_event(
        db,
        action="review.comment_updated",
        actor_id=current_user.id,
        entity_type="review_comment",
        entity_id=f"COMMENT-{comment.id}",
        task_id=result.task_id,
        detail_json={
            "comment_id": f"COMMENT-{comment.id}",
            "previous_status": previous_status,
            "status": comment.status,
            "fields": changed,
        },
        commit=False,
    )
    db.commit()
    db.refresh(comment)
    return _comment_to_response(db, comment, result)
