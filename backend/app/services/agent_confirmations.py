"""Agent 写操作确认令牌：创建、参数绑定、权限校验和单次执行。"""

from __future__ import annotations

import json
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from time import perf_counter
from typing import Any
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent.tools import TOOLS_BY_NAME
from app.models.agent import (
    AgentEvent,
    AgentMessage,
    AgentThread,
    ConfirmationToken,
    ToolInvocation,
)
from app.models.job import Job
from app.models.review import ReviewComment
from app.models.screening import Evidence, ScreeningTask
from app.models.screening import ScreeningResult as ScreeningResultRow
from app.schemas.auth import CurrentUser
from app.schemas.contracts import (
    ConfirmationExecuteResponse,
    PendingConfirmation,
    ScreeningTaskCreate,
    ToolStatus,
    UserRole,
)
from app.schemas.review import (
    InterviewQuestionCreateRequest,
    ResolveUnknownRequest,
    ReviewCommentCreateRequest,
)
from app.services.agent_events import append_agent_event
from app.services.audit import record_audit_event
from app.services.files import FileServiceError, get_batch_by_code
from app.services.jobs import (
    JobServiceError,
    get_job_by_code,
    get_job_version,
    get_latest_version_no,
)
from app.services.reviews import (
    ReviewServiceError,
    create_interview_questions,
    create_review_comment,
    resolve_unknown_condition,
)
from app.services.screening_tasks import TaskServiceError, create_task, task_to_response

CONFIRMATION_TTL_SECONDS = 300
SUPPORTED_WRITE_ACTIONS = {
    "start_screening",
    "resolve_unknown",
    "generate_interview_questions",
    "generate_comment_draft",
}
ACTION_ALLOWED_ROLES: dict[str, set[UserRole]] = {
    "start_screening": {UserRole.RECRUITER, UserRole.ADMIN},
    "resolve_unknown": {UserRole.RECRUITER, UserRole.REVIEWER, UserRole.ADMIN},
    "generate_interview_questions": {
        UserRole.RECRUITER,
        UserRole.REVIEWER,
        UserRole.ADMIN,
    },
    "generate_comment_draft": {UserRole.RECRUITER, UserRole.REVIEWER, UserRole.ADMIN},
}
SAFE_ARGUMENT_KEYS = {
    "job_id",
    "job_code",
    "task_id",
    "candidate_code",
    "result_id",
    "rule_id",
    "decision",
    "reason",
    "mode",
    "count",
    "evidence_ids",
    "keyword",
    "limit",
    "page_size",
    "candidate_codes",
    "batch_code",
    "job_version_no",
    "weight_profile_id",
    "idempotency_key",
}


class AgentConfirmationError(Exception):
    """确认令牌或写操作业务异常，携带 HTTP 状态码。"""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


@dataclass(slots=True)
class IssuedConfirmation:
    """已创建但尚未返回给客户端的确认令牌信息。"""

    token: ConfirmationToken
    raw_token: str
    action: str
    arguments: dict[str, Any]
    summary: str
    impact: str
    reversible: bool


def mask_arguments(arguments: dict[str, Any]) -> dict[str, Any]:
    """只保留白名单工具参数，避免把任意消息内容写入调用或事件表。"""

    masked: dict[str, Any] = {}
    for key in SAFE_ARGUMENT_KEYS:
        if key not in arguments:
            continue
        value = arguments[key]
        if key in {"limit", "page_size", "job_version_no", "count"}:
            masked[key] = value
        elif key in {"candidate_codes", "evidence_ids"} and isinstance(value, list):
            masked[key] = [str(item)[:36] for item in value[:20]]
        elif key in {"keyword", "reason"}:
            masked[key] = str(value)[:200]
        else:
            masked[key] = str(value)[:64]
    return masked


def mask_tool_result(tool_result: dict[str, Any] | None) -> dict[str, Any] | None:
    """保存工具结果摘要和证据编号，不把完整简历或审计详情复制进调用表。"""

    if not isinstance(tool_result, dict):
        return None
    data = tool_result.get("data")
    data_keys = sorted(data.keys()) if isinstance(data, dict) else []
    evidence_ids = tool_result.get("evidence_ids") or []
    return {
        "success": bool(tool_result.get("success")),
        "status": tool_result.get("status"),
        "task_id": tool_result.get("task_id"),
        "error_code": tool_result.get("error_code"),
        "retry_count": int(tool_result.get("retry_count") or 0),
        "message": str(tool_result.get("message") or "")[:500],
        "evidence_ids": list(evidence_ids)[:20],
        "data_keys": data_keys,
    }


def _canonical_hash(arguments: dict[str, Any]) -> str:
    """对规范化参数计算稳定 SHA256，用作确认令牌参数绑定。"""

    raw = json.dumps(
        arguments,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return sha256(raw.encode("utf-8")).hexdigest()


def _token_hash(token: str) -> str:
    return sha256(token.encode("utf-8")).hexdigest()


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _normalize_start_screening_arguments(
    db: Session,
    thread: AgentThread,
    arguments: dict[str, Any],
) -> dict[str, Any]:
    """规范化 start_screening 参数并验证岗位、版本和批次存在。"""

    raw_job = str(arguments.get("job_code") or arguments.get("job_id") or "").strip().upper()
    if not raw_job and thread.job_id:
        job_record = db.get(Job, thread.job_id)
        raw_job = job_record.job_code if job_record is not None else ""
    if not raw_job:
        raise AgentConfirmationError("缺少岗位编号 JOB-xxxx。", 422)

    try:
        job = get_job_by_code(db, raw_job)
    except JobServiceError as exc:
        raise AgentConfirmationError(exc.message, exc.status_code) from exc

    raw_version = arguments.get("job_version_no")
    if raw_version in (None, ""):
        job_version_no = get_latest_version_no(db, job.id)
    else:
        if isinstance(raw_version, bool) or not isinstance(raw_version, (int, str)):
            raise AgentConfirmationError("job_version_no 必须是正整数。", 422)
        try:
            job_version_no = int(raw_version)
        except (TypeError, ValueError) as exc:
            raise AgentConfirmationError("job_version_no 必须是正整数。", 422) from exc
    if job_version_no < 1:
        raise AgentConfirmationError("job_version_no 必须是正整数。", 422)
    if job_version_no == 0:
        raise AgentConfirmationError("岗位还没有可用 JD 版本。", 404)
    try:
        get_job_version(db, job.job_code, job_version_no)
    except JobServiceError as exc:
        raise AgentConfirmationError(exc.message, exc.status_code) from exc

    raw_batch = str(arguments.get("batch_code") or "").strip().upper()
    if not raw_batch:
        raise AgentConfirmationError("缺少批次编号 BATCH-xxxx。", 422)
    try:
        batch = get_batch_by_code(db, raw_batch)
    except FileServiceError as exc:
        raise AgentConfirmationError(exc.message, exc.status_code) from exc

    weight_profile_id = str(arguments.get("weight_profile_id") or "weights-v1").strip()
    if not weight_profile_id:
        weight_profile_id = "weights-v1"
    weight_profile_id = weight_profile_id[:32]

    idempotency_key = str(arguments.get("idempotency_key") or f"agent-{uuid4().hex[:16]}").strip()
    if len(idempotency_key) < 8:
        raise AgentConfirmationError("idempotency_key 至少需要 8 个字符。", 422)
    idempotency_key = idempotency_key[:64]

    return {
        "job_code": job.job_code,
        "job_version_no": job_version_no,
        "batch_code": batch.batch_code,
        "weight_profile_id": weight_profile_id,
        "idempotency_key": idempotency_key,
    }


def _ensure_action_role(action: str, current_user: CurrentUser) -> None:
    """校验当前角色是否有权创建或执行指定 Agent 写操作。"""

    allowed = ACTION_ALLOWED_ROLES.get(action)
    if allowed is None:
        raise AgentConfirmationError("该写操作尚未接入执行器，暂不能确认执行。", 409)
    if current_user.role not in allowed:
        role_value = getattr(current_user.role, "value", current_user.role)
        role_name = {
            "recruiter": "招聘人员",
            "reviewer": "审核人员",
            "admin": "管理员",
        }.get(str(role_value), str(role_value))
        message = (
            f"当前账号是{role_name}，不能创建筛选任务。"
            "请切换为招聘人员或管理员账号，选择岗位和批次后重新发起筛选。"
            if action == "start_screening"
            else f"当前账号是{role_name}，无权执行该写操作。"
        )
        raise AgentConfirmationError(message, 403)


def _parse_positive_int(value: Any, *, field_name: str) -> int:
    """把可空的正整数工具参数转换为 int，非法值返回 422。"""

    if isinstance(value, bool) or not isinstance(value, (int, str)):
        raise AgentConfirmationError(f"{field_name} 必须是正整数。", 422)
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise AgentConfirmationError(f"{field_name} 必须是正整数。", 422) from exc
    if parsed < 1:
        raise AgentConfirmationError(f"{field_name} 必须是正整数。", 422)
    return parsed


def _result_code_to_id(code: str) -> int:
    """把 RESULT-xx 转换为数据库主键，格式非法返回 422。"""

    if not code.upper().startswith("RESULT-"):
        raise AgentConfirmationError("结果编号格式无效，应为 RESULT-xx。", 422)
    try:
        result_id = int(code.split("-", 1)[1])
    except (IndexError, ValueError) as exc:
        raise AgentConfirmationError("结果编号格式无效，应为 RESULT-xx。", 422) from exc
    if result_id < 1:
        raise AgentConfirmationError("结果编号格式无效，应为 RESULT-xx。", 422)
    return result_id


def _resolve_target_result(
    db: Session,
    thread: AgentThread,
    arguments: dict[str, Any],
) -> tuple[ScreeningResultRow, ScreeningTask]:
    """解析 Agent 动作目标结果；优先使用 result_id，其次使用任务+候选人上下文。"""

    raw_result = str(arguments.get("result_id") or "").strip()
    raw_task = str(arguments.get("task_id") or arguments.get("task_code") or "").strip().upper()
    raw_candidate = str(arguments.get("candidate_code") or "").strip().upper()

    if raw_result:
        result = db.get(ScreeningResultRow, _result_code_to_id(raw_result))
        if result is None:
            raise AgentConfirmationError("候选人结果不存在。", 404)
        matched_task = db.get(ScreeningTask, result.task_id)
        if matched_task is None:
            raise AgentConfirmationError("筛选任务不存在。", 500)
        # result_id 已唯一指向结果，忽略历史上下文中可能残留的旧任务/候选人编码。
        return result, matched_task

    task: ScreeningTask | None
    if raw_task:
        task = db.scalar(select(ScreeningTask).where(ScreeningTask.task_code == raw_task))
        if task is None:
            raise AgentConfirmationError("筛选任务不存在。", 404)
    elif thread.task_id is not None:
        task = db.get(ScreeningTask, thread.task_id)
    else:
        task = None
    if task is None:
        raise AgentConfirmationError("缺少任务编号 TASK-xxxx。", 422)

    candidate_code = raw_candidate or str(thread.candidate_code or "").strip().upper()
    if not candidate_code:
        raise AgentConfirmationError("缺少候选人编号 CAND-xxxx。", 422)
    result = db.scalar(
        select(ScreeningResultRow).where(
            ScreeningResultRow.task_id == task.id,
            ScreeningResultRow.candidate_code == candidate_code,
        )
    )
    if result is None:
        raise AgentConfirmationError("候选人结果不存在。", 404)
    return result, task


def _normalize_resolve_unknown_arguments(
    db: Session,
    thread: AgentThread,
    arguments: dict[str, Any],
) -> dict[str, Any]:
    """规范化 unknown 条件确认动作并校验规则当前确实处于 unknown。"""

    result, task = _resolve_target_result(db, thread, arguments)
    raw_rule = str(arguments.get("rule_id") or "").strip()
    if not raw_rule:
        raise AgentConfirmationError("缺少规则编号 rule_id。", 422)
    decision = str(arguments.get("decision") or "").strip().lower()
    if decision not in {"pass", "fail"}:
        raise AgentConfirmationError("decision 只能是 pass 或 fail。", 422)
    reason = str(arguments.get("reason") or "经 Agent 预览并由人工确认").strip()
    if not reason or len(reason) > 1000:
        raise AgentConfirmationError("reason 不能为空且不能超过 1000 个字符。", 422)

    actual_rule_id: str | None = None
    actual_result: str | None = None
    for item in result.hard_conditions_json or []:
        if not isinstance(item, dict):
            continue
        rule_id = item.get("rule_id")
        if isinstance(rule_id, str) and rule_id.casefold() == raw_rule.casefold():
            actual_rule_id = rule_id
            actual_result = str(item.get("result") or "")
            break
    if actual_rule_id is None:
        raise AgentConfirmationError("规则不存在。", 404)
    if actual_result != "unknown":
        raise AgentConfirmationError("条件当前不是 unknown，不能重复确认。", 409)

    return {
        "result_id": f"RESULT-{result.id}",
        "task_id": task.task_code,
        "candidate_code": result.candidate_code,
        "rule_id": actual_rule_id,
        "decision": decision,
        "reason": reason,
    }


def _normalize_generate_interview_arguments(
    db: Session,
    thread: AgentThread,
    arguments: dict[str, Any],
) -> dict[str, Any]:
    """规范化面试题生成动作；Agent 仅支持为指定结果生成草稿组。"""

    result, task = _resolve_target_result(db, thread, arguments)
    mode = str(arguments.get("mode") or "generate_all").strip()
    if mode != "generate_all":
        raise AgentConfirmationError("Agent 当前仅支持生成整组面试题草稿。", 422)
    raw_count = arguments.get("count")
    count = 6 if raw_count in (None, "") else _parse_positive_int(raw_count, field_name="count")
    if count > 10:
        raise AgentConfirmationError("count 不能超过 10。", 422)
    return {
        "result_id": f"RESULT-{result.id}",
        "task_id": task.task_code,
        "candidate_code": result.candidate_code,
        "mode": "generate_all",
        "count": count,
    }


def _normalize_generate_comment_arguments(
    db: Session,
    thread: AgentThread,
    arguments: dict[str, Any],
) -> dict[str, Any]:
    """规范化评语草稿生成动作，自动绑定真实证据并拒绝重复评语。"""

    result, task = _resolve_target_result(db, thread, arguments)
    existing = db.scalar(select(ReviewComment).where(ReviewComment.result_id == result.id))
    if existing is not None:
        raise AgentConfirmationError("该候选人已存在评语，不能重复创建。", 409)
    evidence_rows = list(
        db.scalars(
            select(Evidence)
            .where(Evidence.result_id == result.id)
            .order_by(Evidence.id)
            .limit(5)
        )
    )
    if not evidence_rows:
        raise AgentConfirmationError("该结果没有可引用的原文证据，无法生成评语草稿。", 409)
    evidence_ids = [f"EVID-{row.id}" for row in evidence_rows]

    raw_text = str(arguments.get("draft_text") or "").strip()
    if raw_text:
        if len(raw_text) > 1000:
            raise AgentConfirmationError("评语草稿不能超过 1000 个字符。", 422)
        draft_text = raw_text
    else:
        reasons = [
            str(item).strip()
            for item in (result.ranking_reasons_json or [])
            if str(item).strip()
        ]
        reason_text = "；".join(reasons[:3]) or "系统未记录排序理由"
        draft_text = (
            f"候选人 {result.candidate_code} 的系统筛选状态为 {result.eligibility}；"
            f"主要依据：{reason_text}。"
        )
    return {
        "result_id": f"RESULT-{result.id}",
        "task_id": task.task_code,
        "candidate_code": result.candidate_code,
        "draft_text": draft_text,
        "evidence_ids": evidence_ids,
    }


def _normalize_action_arguments(
    db: Session,
    thread: AgentThread,
    action: str,
    arguments: dict[str, Any],
) -> dict[str, Any]:
    """按动作分派参数规范化和业务前置校验。"""

    if action == "start_screening":
        return _normalize_start_screening_arguments(db, thread, arguments)
    if action == "resolve_unknown":
        return _normalize_resolve_unknown_arguments(db, thread, arguments)
    if action == "generate_interview_questions":
        return _normalize_generate_interview_arguments(db, thread, arguments)
    if action == "generate_comment_draft":
        return _normalize_generate_comment_arguments(db, thread, arguments)
    raise AgentConfirmationError("该写操作尚未接入执行器，暂不能确认执行。", 409)

def _describe_action(action: str, arguments: dict[str, Any]) -> tuple[str, str, bool]:
    """返回确认卡片所需的动作摘要、影响范围和是否可撤销。"""

    if action == "start_screening":
        summary = (
            f"为岗位 {arguments['job_code']} v{arguments['job_version_no']} "
            f"创建筛选任务，批次 {arguments['batch_code']}，"
            f"权重配置 {arguments['weight_profile_id']}。"
        )
        impact = "将新增一条 queued 筛选任务并写入任务快照；后续由 Worker 执行解析和筛选。"
        return summary, impact, False
    if action == "resolve_unknown":
        conclusion = "满足要求" if arguments["decision"] == "pass" else "不满足要求"
        summary = (
            f"将候选人 {arguments['candidate_code']}（{arguments['result_id']}）的规则 "
            f"{arguments['rule_id']} 确认为“{conclusion}”。"
        )
        impact = "将更新该硬性条件并重算 eligibility，写入复核动作和审计；不会修改其他候选人。"
        return summary, impact, False
    if action == "generate_interview_questions":
        summary = (
            f"为候选人 {arguments['candidate_code']}（{arguments['result_id']}）"
            f"生成 {arguments['count']} 道面试题草稿。"
        )
        impact = "将新增或替换该结果的草稿面试题并写入审计；不会发送给候选人。"
        return summary, impact, False
    if action == "generate_comment_draft":
        preview = arguments["draft_text"][:80]
        suffix = "…" if len(arguments["draft_text"]) > 80 else ""
        summary = f"为候选人 {arguments['candidate_code']} 创建评语草稿：{preview}{suffix}"
        impact = "将新增一条 draft 评语草稿并关联真实证据；不会发送给候选人，也不触发录用。"
        return summary, impact, False
    return f"执行写操作 {action}", "该操作将修改业务数据。", False


def issue_confirmation(
    db: Session,
    *,
    thread: AgentThread,
    current_user: CurrentUser,
    action: str,
    arguments: dict[str, Any],
    plan_id: str | None = None,
    step_id: str | None = None,
) -> IssuedConfirmation:
    """创建 5 分钟有效、单次使用、参数哈希绑定的写操作确认令牌。"""

    tool = TOOLS_BY_NAME.get(action)
    if tool is None or tool.read_only:
        raise AgentConfirmationError("该动作不是需要人工确认的写操作。", 400)
    if action not in SUPPORTED_WRITE_ACTIONS:
        raise AgentConfirmationError("该写操作尚未接入执行器，暂不能确认执行。", 409)
    _ensure_action_role(action, current_user)

    normalized = _normalize_action_arguments(db, thread, action, arguments)
    raw_token = f"CONF-{secrets.token_urlsafe(32)}"
    expires_at = datetime.now(UTC) + timedelta(seconds=CONFIRMATION_TTL_SECONDS)
    token = ConfirmationToken(
        token_hash=_token_hash(raw_token),
        user_id=current_user.id,
        thread_id=thread.id,
        plan_id=plan_id,
        step_id=step_id,
        action=action,
        arguments_hash=_canonical_hash(normalized),
        expires_at=expires_at,
    )
    db.add(token)
    db.flush()

    summary, impact, reversible = _describe_action(action, normalized)
    return IssuedConfirmation(
        token=token,
        raw_token=raw_token,
        action=action,
        arguments=normalized,
        summary=summary,
        impact=impact,
        reversible=reversible,
    )


def build_pending_confirmation(issued: IssuedConfirmation) -> PendingConfirmation:
    """构造返回给 Agent UI 的确认卡片信息。"""

    return PendingConfirmation(
        action=issued.action,
        arguments=issued.arguments,
        summary=issued.summary,
        impact=issued.impact,
        reversible=issued.reversible,
        confirmation_token=issued.raw_token,
        expires_at=issued.token.expires_at,
        plan_id=issued.token.plan_id,
        step_id=issued.token.step_id,
    )


def confirmation_public_payload(issued: IssuedConfirmation) -> dict[str, Any]:
    """构造 SSE / 事件日志载荷，不包含原始确认令牌。"""

    return {
        "confirmation_id": f"CONF-{issued.token.id}",
        "action": issued.action,
        "arguments": issued.arguments,
        "expires_at": issued.token.expires_at.isoformat(),
        "summary": issued.summary,
        "impact": issued.impact,
        "reversible": issued.reversible,
        "plan_id": issued.token.plan_id,
        "step_id": issued.token.step_id,
    }


def create_confirmation(
    db: Session,
    *,
    thread: AgentThread,
    current_user: CurrentUser,
    action: str,
    arguments: dict[str, Any],
    plan_id: str | None = None,
    step_id: str | None = None,
    commit: bool = False,
) -> IssuedConfirmation:
    """创建确认令牌，并写入 confirmation_required 事件和审计。"""

    issued = issue_confirmation(
        db,
        thread=thread,
        current_user=current_user,
        action=action,
        arguments=arguments,
        plan_id=plan_id,
        step_id=step_id,
    )
    append_agent_event(
        db,
        thread.id,
        "confirmation_required",
        confirmation_public_payload(issued),
        commit=False,
    )
    record_audit_event(
        db,
        actor_id=current_user.id,
        action="agent.confirmation.created",
        entity_type="agent_thread",
        entity_id=thread.thread_code,
        detail_json={
            "confirmation_id": f"CONF-{issued.token.id}",
            "action": issued.action,
            "plan_id": issued.token.plan_id,
            "step_id": issued.token.step_id,
            "expires_at": issued.token.expires_at.isoformat(),
        },
        commit=False,
    )
    if commit:
        db.commit()
    return issued


def _execute_confirmed_action(
    db: Session,
    *,
    thread: AgentThread,
    action: str,
    normalized: dict[str, Any],
    current_user: CurrentUser,
) -> tuple[int | None, str | None, str, dict[str, Any]]:
    """在确认令牌校验通过后执行具体写动作，返回任务、消息和响应数据。"""

    if action == "start_screening":
        task = create_task(db, ScreeningTaskCreate(**normalized), current_user.id)
        task_response = task_to_response(db, task)
        message = (
            f"已确认并创建筛选任务 {task.task_code}，"
            f"当前状态为 {task_response.status.value}。"
        )
        return task.id, task.task_code, message, task_response.model_dump(mode="json")

    result, task = _resolve_target_result(db, thread, normalized)
    if action == "resolve_unknown":
        resolved = resolve_unknown_condition(
            db,
            normalized["result_id"],
            ResolveUnknownRequest(
                rule_id=normalized["rule_id"],
                decision=normalized["decision"],
                reason=normalized["reason"],
            ),
            current_user,
        )
        message = (
            f"已将 {resolved.result_id} 的规则 {resolved.rule_id} 确认为 {resolved.decision}，"
            f"当前系统状态为 {resolved.eligibility.value}。"
        )
        return task.id, task.task_code, message, resolved.model_dump(mode="json")

    if action == "generate_interview_questions":
        questions_response = create_interview_questions(
            db,
            InterviewQuestionCreateRequest(
                result_id=normalized["result_id"],
                mode="generate_all",
                count=normalized["count"],
            ),
            current_user,
        )
        message = (
            f"已为 {questions_response.result_id} 生成 "
            f"{len(questions_response.items)} 道面试题草稿。"
        )
        return task.id, task.task_code, message, questions_response.model_dump(mode="json")

    if action == "generate_comment_draft":
        comment_response = create_review_comment(
            db,
            ReviewCommentCreateRequest(
                result_id=normalized["result_id"],
                draft_text=normalized["draft_text"],
                evidence_ids=normalized["evidence_ids"],
            ),
            current_user,
        )
        message = (
            f"已为 {comment_response.result_id} 创建评语草稿 {comment_response.comment_id}，"
            f"状态为 {comment_response.status}。"
        )
        return task.id, task.task_code, message, comment_response.model_dump(mode="json")

    raise AgentConfirmationError("该写操作尚未接入执行器。", 409)



def _complete_plan_after_confirmation(
    db: Session,
    *,
    thread_id: int,
    token: ConfirmationToken,
    message: str,
) -> dict[str, Any] | None:
    """确认执行后把对应计划步骤和计划状态落为完成，并追加恢复事件。"""

    if not token.plan_id:
        return None
    events = list(
        db.scalars(
            select(AgentEvent)
            .where(
                AgentEvent.thread_id == thread_id,
                AgentEvent.event_type == "agent_message",
            )
            .order_by(AgentEvent.id.desc())
            .limit(20)
        )
    )
    plan: dict[str, Any] | None = None
    for event in events:
        payload = event.payload_json if isinstance(event.payload_json, dict) else {}
        candidate = payload.get("plan")
        if isinstance(candidate, dict) and candidate.get("plan_id") == token.plan_id:
            plan = dict(candidate)
            break
    if plan is None:
        return None
    steps = plan.get("steps")
    if isinstance(steps, list):
        for step in steps:
            if isinstance(step, dict) and step.get("step_id") == token.step_id:
                step["status"] = "success"
                step["result_summary"] = message[:500]
    plan["status"] = "completed"
    plan["stop_reason"] = None
    append_agent_event(
        db,
        thread_id,
        "plan_completed",
        {
            "plan_id": token.plan_id,
            "step_id": token.step_id,
            "plan_status": "completed",
            "confirmation_id": f"CONF-{token.id}",
            "plan": plan,
        },
        commit=False,
    )
    return plan

def execute_confirmation(
    db: Session,
    *,
    raw_token: str,
    arguments: dict[str, Any],
    current_user: CurrentUser,
) -> ConfirmationExecuteResponse:
    """校验一次性确认令牌并执行对应 Agent 写操作。"""

    token = db.scalar(
        select(ConfirmationToken)
        .where(ConfirmationToken.token_hash == _token_hash(raw_token))
        .with_for_update()
    )
    if token is None or token.user_id != current_user.id:
        raise AgentConfirmationError("确认令牌无效。", 404)
    if token.used_at is not None:
        raise AgentConfirmationError("确认令牌已使用。", 409)
    if _as_utc(token.expires_at) <= datetime.now(UTC):
        raise AgentConfirmationError("确认令牌已过期，请重新发起确认。", 409)
    if _canonical_hash(arguments) != token.arguments_hash:
        raise AgentConfirmationError("确认参数与令牌不一致。", 409)
    if token.action not in SUPPORTED_WRITE_ACTIONS:
        raise AgentConfirmationError("该写操作尚未接入执行器。", 409)
    _ensure_action_role(token.action, current_user)

    thread = db.get(AgentThread, token.thread_id) if token.thread_id is not None else None
    if thread is None or thread.user_id != current_user.id:
        raise AgentConfirmationError("Agent 会话不存在。", 404)

    normalized = _normalize_action_arguments(db, thread, token.action, arguments)
    if _canonical_hash(normalized) != token.arguments_hash:
        raise AgentConfirmationError("确认参数与令牌不一致。", 409)

    token.used_at = datetime.now(UTC)
    db.flush()

    started = perf_counter()
    try:
        task_id, task_code, message, data = _execute_confirmed_action(
            db,
            thread=thread,
            action=token.action,
            normalized=normalized,
            current_user=current_user,
        )
    except (TaskServiceError, ReviewServiceError) as exc:
        db.rollback()
        raise AgentConfirmationError(exc.message, exc.status_code) from exc
    duration_ms = int((perf_counter() - started) * 1000)
    plan_id = token.plan_id
    step_id = token.step_id
    completed_plan = _complete_plan_after_confirmation(
        db,
        thread_id=thread.id,
        token=token,
        message=message,
    )
    if plan_id:
        prefix = f"计划 {plan_id}"
        if step_id:
            prefix += f" 步骤 {step_id}"
        message = f"{prefix}：{message}"
        data = dict(data)
        data["plan_id"] = plan_id
        data["step_id"] = step_id
        if completed_plan is not None:
            data["plan_status"] = "completed"
            data["plan"] = completed_plan

    invocation = ToolInvocation(
        thread_id=thread.id,
        tool_name=token.action,
        arguments_masked_json=mask_arguments(normalized),
        result_masked_json={
            "success": True,
            "status": ToolStatus.SUCCESS.value,
            "task_id": task_code,
            "message": message,
            "data_keys": sorted(data.keys()),
        },
        status=ToolStatus.SUCCESS.value,
        duration_ms=duration_ms,
        error_code=None,
    )
    db.add(invocation)
    db.flush()
    append_agent_event(
        db,
        thread.id,
        "tool_completed",
        {
            "invocation_id": invocation.id,
            "tool_name": token.action,
            "status": ToolStatus.SUCCESS.value,
            "task_id": task_code,
            "duration_ms": duration_ms,
            "confirmed": True,
            "message": message,
        },
        commit=False,
    )
    assistant_message = AgentMessage(
        thread_id=thread.id,
        role="assistant",
        content=message,
        intent=token.action,
        tool_name=token.action,
    )
    db.add(assistant_message)
    db.flush()
    append_agent_event(
        db,
        thread.id,
        "agent_message",
        {
            "message_id": assistant_message.id,
            "role": "assistant",
            "content": message,
            "intent": token.action,
            "tool_name": token.action,
            "requires_confirmation": False,
            "evidence_ids": [],
            "confirmation_id": f"CONF-{token.id}",
        },
        commit=False,
    )
    record_audit_event(
        db,
        actor_id=current_user.id,
        action="agent.confirmation.used",
        entity_type="agent_thread",
        entity_id=thread.thread_code,
        task_id=task_id,
        detail_json={
            "confirmation_id": f"CONF-{token.id}",
            "action": token.action,
            "plan_id": token.plan_id,
            "step_id": token.step_id,
            "task_code": task_code,
            "target_id": normalized.get("result_id"),
        },
        commit=False,
    )
    record_audit_event(
        db,
        actor_id=current_user.id,
        action="agent.tool_invoked",
        entity_type="agent_thread",
        entity_id=thread.thread_code,
        task_id=task_id,
        detail_json={
            "tool_name": token.action,
            "status": ToolStatus.SUCCESS.value,
            "duration_ms": duration_ms,
            "confirmed": True,
        },
        commit=False,
    )
    db.commit()

    return ConfirmationExecuteResponse(
        success=True,
        action=token.action,
        task_id=task_code,
        status=ToolStatus.SUCCESS,
        message=message,
        data=data,
    )
