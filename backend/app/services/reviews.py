"""复核与面试后端 API 的业务服务。

涵盖复核队列动态投影、通用复核动作、unknown 确认、人工处置、
面试题确定性生成与编辑、评语草稿创建与审核，以及对应的审计落库。

本模块不新增数据库表、不执行迁移、不调用真实 LLM、不读取 ResumeSensitive。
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
    """复核服务业务异常，携带 HTTP 状态码。"""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


_HUMAN_DISPOSITION_VALUES = {"unreviewed", "shortlisted", "on_hold", "rejected_by_human"}
_IN_REVIEW_ACTION_TYPES = {"resolve_unknown", "field_correction", "request_review", "note"}
_PRIORITY_RANK = {"high": 0, "medium": 1, "low": 2}


# ==================== 编号解析 ====================
def _parse_code_int(code: str, prefix: str, not_found_message: str) -> int:
    """把对外编号（如 RESULT-12）解析回数据库自增主键，失败返回 404。

    prefix 已包含连字符（如 "RESULT-"）。
    """

    try:
        if not isinstance(code, str) or not code.startswith(prefix):
            raise ValueError
        return int(code[len(prefix) :])
    except (ValueError, TypeError):
        raise ReviewServiceError(not_found_message, 404) from None


def _get_result_by_code(db: Session, code: str) -> ScreeningResultRow:
    result_id = _parse_code_int(code, "RESULT-", "候选人结果不存在")
    result = db.get(ScreeningResultRow, result_id)
    if result is None:
        raise ReviewServiceError("候选人结果不存在", 404)
    return result


def _resolve_evidence_ids(db: Session, result_id: int, evidence_ids: list[str]) -> list[int]:
    """校验证据编号都属于该结果且真实存在，否则 422。"""

    ids: list[int] = []
    for code in evidence_ids:
        try:
            if not isinstance(code, str) or not code.startswith("EVID-"):
                raise ValueError
            evidence_id = int(code[5:])
        except (ValueError, TypeError):
            raise ReviewServiceError("证据编号无效", 422) from None
        row = db.get(Evidence, evidence_id)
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
    """校验面试题关联的 JD 条件编号确实属于当前任务 JD。"""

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
    """按判断顺序推导队列异常类型和优先级；不进入队列返回 None。"""

    if resume_version is None:
        return None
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
    """推导队列项状态：resolved / in_review / open。"""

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
    """从现有表动态投影复核队列，过滤、排序后再分页。"""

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
    """记录一条复核动作；只有 human_disposition 会同步改写筛选结果。"""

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

    if payload.action_type == "human_disposition" and isinstance(payload.new_value, dict):
        disposition = payload.new_value.get("human_disposition")
        if disposition in _HUMAN_DISPOSITION_VALUES:
            result.human_disposition = disposition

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
    """把某条 unknown 硬性条件确认为 pass/fail，并重算 eligibility。"""

    result = _get_result_by_code(db, result_code)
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
    """更新人工处置状态，不改变系统原始 eligibility 和分数。"""

    result = _get_result_by_code(db, result_code)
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
_COLLECTION_ITEM_FIELDS: dict[str, set[str]] = {
    "education": {"school", "degree", "major", "start_date", "end_date"},
    "experiences": {"company", "title", "employment_type", "start_date", "end_date"},
    "projects": {"name", "role", "start_date", "end_date"},
    "skills": {"name", "context"},
    "certificates": {"name", "issuer", "issued_at"},
}
_SCALAR_CORRECTION_FIELDS = {"preferred_city", "job_intent"}
_COLLECTION_APPEND_FIELDS = {"skills", "certificates"}
_SENSITIVE_CORRECTION_TEXT = re.compile(
    r"(?:1[3-9]\d{9}|[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}|\b\d{17}[\dXx]\b)"
)


def _normalise_correction_path(field_path: str) -> str:
    """把缺失字段别名规范化为可安全写入的 ResumeParsed 路径。"""

    path = field_path.strip()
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
    """限制补录值长度并拒绝明显联系方式，避免敏感信息进入新版本。"""

    cleaned = value.strip()
    if not cleaned:
        raise ReviewServiceError("补录值不能为空", 422)
    if len(cleaned) > 500:
        raise ReviewServiceError("补录值过长", 422)
    if _SENSITIVE_CORRECTION_TEXT.search(cleaned):
        raise ReviewServiceError("补录值不能包含手机号、邮箱或证件号", 422)
    return cleaned


def _split_collection_values(value: str | list[str]) -> list[str]:
    """把技能/证书补录文本拆成去重后的名称列表。"""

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
    """把数据库 JSON 标量/列表转为稳定的前后值响应格式。"""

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
    """在解析结果副本上应用人工值，返回可审计的前值与实际写入的新值。"""

    if field_path in _SCALAR_CORRECTION_FIELDS:
        if not isinstance(new_value, str):
            raise ReviewServiceError("该字段只接受单个文本值", 422)
        cleaned = _validate_correction_scalar(new_value)
        old_value = parsed.get(field_path)
        if _plain_correction_value(old_value) == cleaned:
            raise ReviewServiceError("补录值与当前值相同，无需创建新版本", 409)
        parsed[field_path] = cleaned
        return _plain_correction_value(old_value), cleaned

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
    """补录成功后从缺失字段中移除对应项，保留其他仍缺失项。"""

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
    """根据补录后是否仍有缺失项推导新简历版本的解析状态。"""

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
    """人工补录字段并生成新简历版本；旧任务继续绑定旧版本和旧结果。"""

    result = _get_result_by_code(db, result_code)
    old_version = db.get(ResumeVersion, result.resume_version_id)
    if old_version is None:
        raise ReviewServiceError("简历版本不存在", 500)
    resume = db.get(Resume, old_version.resume_id)
    if resume is None:
        raise ReviewServiceError("候选人不存在", 500)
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
    """返回候选人简历的字段补录历史，供复核页面刷新后恢复前后值和版本。"""

    result = _get_result_by_code(db, result_code)
    version = db.get(ResumeVersion, result.resume_version_id)
    if version is None:
        raise ReviewServiceError("简历版本不存在", 500)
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
    """确定性模板生成题目，优先级 project > skill > scenario。"""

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

    selected = (project_questions + skill_questions + scenario_questions)[:count]
    index = 0
    while len(selected) < count:
        selected.append(scenario_questions[index % len(scenario_questions)])
        index += 1
    return selected


def _question_to_response(
    question: InterviewQuestion, result: ScreeningResultRow
) -> InterviewQuestionResponse:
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
    """读取某候选人结果已保存的面试题草稿，按创建顺序返回。"""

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
    """从简历版本和 JD 版本读取安全字段，供确定性模板生成题目。"""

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
    """生成一组草稿，或重生成指定单题。"""

    result = _get_result_by_code(db, payload.result_id)
    task = db.get(ScreeningTask, result.task_id)
    resume_version = db.get(ResumeVersion, result.resume_version_id)
    job_version = db.get(JobVersion, task.job_version_id) if task is not None else None
    job = db.get(Job, job_version.job_id) if job_version is not None else None

    projects, skills, jd_skill_groups, jd_title = _load_generation_inputs(
        resume_version, job_version, job
    )
    evidence_ids = _real_evidence_ids(db, result.id)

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
    """修改面试题草稿；审批状态仅 reviewer/admin 可设置。"""

    question_id = _parse_code_int(question_code, "QUESTION-", "面试题不存在")
    question = db.get(InterviewQuestion, question_id)
    if question is None:
        raise ReviewServiceError("面试题不存在", 404)
    result = db.get(ScreeningResultRow, question.result_id)
    if result is None:
        raise ReviewServiceError("候选人结果不存在", 404)

    if question.draft_status == "approved" and current_user.role not in (
        UserRole.REVIEWER,
        UserRole.ADMIN,
    ):
        raise ReviewServiceError("已审批的面试题不能由招聘人员修改", 403)
    if payload.jd_requirement_ids is not None:
        _validate_jd_requirement_ids(db, result, payload.jd_requirement_ids)
    if payload.evidence_ids is not None:
        _resolve_evidence_ids(db, result.id, payload.evidence_ids)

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
    """删除单道草稿面试题；已审批题目保留保护并写审计。"""

    question_id = _parse_code_int(question_code, "QUESTION-", "面试题不存在")
    question = db.get(InterviewQuestion, question_id)
    if question is None:
        raise ReviewServiceError("面试题不存在", 404)
    result = db.get(ScreeningResultRow, question.result_id)
    if result is None:
        raise ReviewServiceError("候选人结果不存在", 404)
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
    if user_id is None:
        return None
    user = db.get(User, user_id)
    return user.username if user is not None else None


def _comment_to_response(
    db: Session, comment: ReviewComment, result: ScreeningResultRow
) -> ReviewCommentResponse:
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
    """读取某候选人结果的评语草稿；不存在时返回 None。"""

    result = _get_result_by_code(db, result_code)
    comment = db.scalar(select(ReviewComment).where(ReviewComment.result_id == result.id))
    return _comment_to_response(db, comment, result) if comment is not None else None

def create_review_comment(
    db: Session,
    payload: ReviewCommentCreateRequest,
    current_user: CurrentUser,
) -> ReviewCommentResponse:
    """为一个结果创建唯一一条评语草稿。"""

    result = _get_result_by_code(db, payload.result_id)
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
    """修改或审核评语草稿；退回后必须修订并重新提交，才可再次审核。"""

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
    if approving and current_user.role not in (UserRole.REVIEWER, UserRole.ADMIN):
        raise ReviewServiceError("当前角色无权审批评语", 403)
    if approving and comment.status == "returned":
        raise ReviewServiceError("退回评语需修订并重新提交后才能再次审核", 409)
    if payload.status == "draft" and comment.status not in {"draft", "returned"}:
        raise ReviewServiceError("只有草稿或已退回评语可以重新提交审核", 409)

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
        if approving:
            comment.reviewer_id = current_user.id
        elif payload.status == "draft":
            # 退回修订重提后清除上次审核人，等待新一轮审核。
            comment.reviewer_id = None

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
