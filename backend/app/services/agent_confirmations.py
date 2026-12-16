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
from app.models.agent import AgentMessage, AgentThread, ConfirmationToken, ToolInvocation
from app.models.job import Job
from app.schemas.auth import CurrentUser
from app.schemas.contracts import (
    ConfirmationExecuteResponse,
    PendingConfirmation,
    ScreeningTaskCreate,
    ToolStatus,
    UserRole,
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
from app.services.screening_tasks import TaskServiceError, create_task, task_to_response

CONFIRMATION_TTL_SECONDS = 300
SUPPORTED_WRITE_ACTIONS = {"start_screening"}
SAFE_ARGUMENT_KEYS = {
    "job_id",
    "job_code",
    "task_id",
    "candidate_code",
    "keyword",
    "limit",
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
        if key in {"limit", "job_version_no"}:
            masked[key] = value
        elif key == "candidate_codes" and isinstance(value, list):
            masked[key] = [str(item)[:36] for item in value[:5]]
        elif key == "keyword":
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
    return f"执行写操作 {action}", "该操作将修改业务数据。", False


def issue_confirmation(
    db: Session,
    *,
    thread: AgentThread,
    current_user: CurrentUser,
    action: str,
    arguments: dict[str, Any],
) -> IssuedConfirmation:
    """创建 5 分钟有效、单次使用、参数哈希绑定的写操作确认令牌。"""

    tool = TOOLS_BY_NAME.get(action)
    if tool is None or tool.read_only:
        raise AgentConfirmationError("该动作不是需要人工确认的写操作。", 400)
    if action not in SUPPORTED_WRITE_ACTIONS:
        raise AgentConfirmationError("该写操作尚未接入执行器，暂不能确认执行。", 409)
    if current_user.role not in {UserRole.RECRUITER, UserRole.ADMIN}:
        raise AgentConfirmationError("当前角色无权创建筛选任务。", 403)

    normalized = _normalize_start_screening_arguments(db, thread, arguments)
    raw_token = f"CONF-{secrets.token_urlsafe(32)}"
    expires_at = datetime.now(UTC) + timedelta(seconds=CONFIRMATION_TTL_SECONDS)
    token = ConfirmationToken(
        token_hash=_token_hash(raw_token),
        user_id=current_user.id,
        thread_id=thread.id,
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
    }


def create_confirmation(
    db: Session,
    *,
    thread: AgentThread,
    current_user: CurrentUser,
    action: str,
    arguments: dict[str, Any],
    commit: bool = False,
) -> IssuedConfirmation:
    """创建确认令牌，并写入 confirmation_required 事件和审计。"""

    issued = issue_confirmation(
        db,
        thread=thread,
        current_user=current_user,
        action=action,
        arguments=arguments,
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
            "expires_at": issued.token.expires_at.isoformat(),
        },
        commit=False,
    )
    if commit:
        db.commit()
    return issued


def execute_confirmation(
    db: Session,
    *,
    raw_token: str,
    arguments: dict[str, Any],
    current_user: CurrentUser,
) -> ConfirmationExecuteResponse:
    """校验一次性确认令牌并执行 start_screening。"""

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
    if current_user.role not in {UserRole.RECRUITER, UserRole.ADMIN}:
        raise AgentConfirmationError("当前角色无权创建筛选任务。", 403)

    thread = db.get(AgentThread, token.thread_id) if token.thread_id is not None else None
    if thread is None or thread.user_id != current_user.id:
        raise AgentConfirmationError("Agent 会话不存在。", 404)

    normalized = _normalize_start_screening_arguments(db, thread, arguments)
    if _canonical_hash(normalized) != token.arguments_hash:
        raise AgentConfirmationError("确认参数与令牌不一致。", 409)

    token.used_at = datetime.now(UTC)
    db.flush()

    started = perf_counter()
    try:
        task = create_task(db, ScreeningTaskCreate(**normalized), current_user.id)
    except TaskServiceError as exc:
        db.rollback()
        raise AgentConfirmationError(exc.message, exc.status_code) from exc
    duration_ms = int((perf_counter() - started) * 1000)
    task_response = task_to_response(db, task)
    message = f"已确认并创建筛选任务 {task.task_code}，当前状态为 {task_response.status.value}。"

    invocation = ToolInvocation(
        thread_id=thread.id,
        tool_name=token.action,
        arguments_masked_json=mask_arguments(normalized),
        result_masked_json={
            "success": True,
            "status": ToolStatus.SUCCESS.value,
            "task_id": task.task_code,
            "message": message,
            "data_keys": ["snapshot", "status", "task_id"],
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
            "task_id": task.task_code,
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
        intent="start_screening",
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
            "intent": "start_screening",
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
        task_id=task.id,
        detail_json={
            "confirmation_id": f"CONF-{token.id}",
            "action": token.action,
            "task_code": task.task_code,
        },
        commit=False,
    )
    record_audit_event(
        db,
        actor_id=current_user.id,
        action="agent.tool_invoked",
        entity_type="agent_thread",
        entity_id=thread.thread_code,
        task_id=task.id,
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
        task_id=task.task_code,
        status=ToolStatus.SUCCESS,
        message=message,
        data=task_response.model_dump(mode="json"),
    )
