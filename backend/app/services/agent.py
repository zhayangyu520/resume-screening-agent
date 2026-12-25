"""Agent 会话服务：持久化线程、消息、工具轨迹、确认令牌和事件日志。"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent.graph import agent_graph
from app.core.request_context import get_trace_id
from app.models.agent import (
    AgentEvent,
    AgentMessage,
    AgentThread,
    ConfirmationToken,
    ToolInvocation,
)
from app.models.job import Job
from app.models.screening import ScreeningResult, ScreeningTask
from app.schemas.agent_plan import AgentMode, AgentPlan, PlanStatus
from app.schemas.auth import CurrentUser
from app.schemas.contracts import (
    AgentConfirmationHistoryItem,
    AgentIntent,
    AgentMessageHistoryItem,
    AgentMessageRequest,
    AgentMessageResponse,
    AgentThreadContext,
    AgentThreadDetail,
    AgentToolInvocationHistoryItem,
    PendingConfirmation,
    ToolResult,
    ToolStatus,
)
from app.services.agent_confirmations import (
    SUPPORTED_WRITE_ACTIONS,
    AgentConfirmationError,
    build_pending_confirmation,
    create_confirmation,
    mask_arguments,
    mask_tool_result,
)
from app.services.agent_events import append_agent_event, get_latest_event_id
from app.services.audit import record_audit_event
from app.services.entity_resolver import resolve_entity_reference

JOB_CODE_PATTERN = re.compile(r"JOB-[A-Za-z0-9-]+")
TASK_CODE_PATTERN = re.compile(r"TASK-[A-Za-z0-9-]+")
CANDIDATE_CODE_PATTERN = re.compile(r"CAND-[A-Za-z0-9-]+")
BATCH_CODE_PATTERN = re.compile(r"BATCH-[A-Za-z0-9-]+")
RESULT_CODE_PATTERN = re.compile(r"RESULT-\d+")


class AgentServiceError(Exception):
    """Agent 会话业务异常，携带 HTTP 状态码。"""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _first_code(pattern: re.Pattern[str], text: str) -> str | None:
    match = pattern.search(text)
    return match.group(0).upper() if match else None


def create_agent_thread(db: Session, user_id: int) -> AgentThread:
    """为当前用户创建一个新的持久化 Agent 会话。"""

    thread = AgentThread(
        thread_code=f"THREAD-{uuid4().hex[:12].upper()}",
        user_id=user_id,
        status="active",
    )
    db.add(thread)
    db.commit()
    db.refresh(thread)
    return thread


def get_owned_agent_thread(db: Session, thread_code: str, user_id: int) -> AgentThread:
    """按业务编码和用户归属查询线程；不向其他用户泄露线程是否存在。"""

    thread = db.scalar(
        select(AgentThread).where(
            AgentThread.thread_code == thread_code,
            AgentThread.user_id == user_id,
        )
    )
    if thread is None:
        raise AgentServiceError("Agent 会话不存在", 404)
    return thread


def _result_primary_key(code: str | None) -> int | None:
    """把 RESULT-xx 业务编码解析为数据库主键，非法值返回 None 交给后续校验。"""

    if not code or not code.upper().startswith("RESULT-"):
        return None
    try:
        value = int(code.split("-", 1)[1])
    except (IndexError, ValueError):
        return None
    return value if value > 0 else None


def _merge_context(
    db: Session,
    thread: AgentThread,
    payload: AgentMessageRequest,
) -> dict[str, Any]:
    """合并消息、请求上下文和线程历史上下文，并把持久化字段写回线程。"""

    message = payload.message
    request_context = payload.context

    message_job = _first_code(JOB_CODE_PATTERN, message)
    message_task_codes = list(
        dict.fromkeys(match.upper() for match in TASK_CODE_PATTERN.findall(message))
    )
    message_task = message_task_codes[0] if len(message_task_codes) == 1 else None
    message_candidate = _first_code(CANDIDATE_CODE_PATTERN, message)
    message_batch = _first_code(BATCH_CODE_PATTERN, message)
    message_result = _first_code(RESULT_CODE_PATTERN, message)
    request_job = request_context.job_id.upper() if request_context.job_id else None
    request_task = request_context.task_id.upper() if request_context.task_id else None
    request_candidate = (
        request_context.candidate_code.upper() if request_context.candidate_code else None
    )
    request_result = request_context.result_id.upper() if request_context.result_id else None

    job_code = message_job or request_job
    task_code = message_task or request_task
    candidate_code = message_candidate or request_candidate
    result_code = message_result or request_result

    # RESULT-xx 是唯一业务结果标识：只要出现就优先用结果反查任务和候选人，
    # 避免旧页面上下文继续污染确认卡片和后续对话。
    if result_code:
        result_id = _result_primary_key(result_code)
        result = db.get(ScreeningResult, result_id) if result_id is not None else None
        if result is not None:
            result_code = f"RESULT-{result.id}"
            task_code = ""
            matched_task = db.get(ScreeningTask, result.task_id)
            if matched_task is not None:
                task_code = matched_task.task_code
                thread.task_id = matched_task.id
            candidate_code = result.candidate_code
            thread.candidate_code = candidate_code

    # 线程已有上下文也交给自然语言解析器，支持“这个任务筛选的第一名”跨轮指代。
    resolver_task_code = task_code
    if not resolver_task_code and thread.task_id is not None:
        thread_task = db.get(ScreeningTask, thread.task_id)
        resolver_task_code = thread_task.task_code if thread_task is not None else None
    resolver_candidate_code = candidate_code or thread.candidate_code
    resolver_result_code = result_code
    if not resolver_result_code and thread.task_id is not None and thread.candidate_code:
        thread_result = db.scalar(
            select(ScreeningResult)
            .where(
                ScreeningResult.task_id == thread.task_id,
                ScreeningResult.candidate_code == thread.candidate_code,
            )
            .order_by(ScreeningResult.id.desc())
            .limit(1)
        )
        if thread_result is not None:
            resolver_result_code = f"RESULT-{thread_result.id}"
    resolution = resolve_entity_reference(
        db,
        message,
        {
            "task_id": resolver_task_code,
            "candidate_code": resolver_candidate_code,
            "result_id": resolver_result_code,
        },
    )
    resolved_reference = resolution.kind if resolution is not None else None
    if resolution is not None:
        if resolution.task_code:
            task_code = resolution.task_code
        if resolution.result_id:
            result_code = resolution.result_id
        if resolution.candidate_code:
            candidate_code = resolution.candidate_code
        elif resolution.kind == "task":
            # 任务类引用不再保留上一轮结果；只有“这个任务”的上下文指代保留当前候选人。
            result_code = None
            is_same_context_task = (
                resolution.source == "context_task"
                and resolution.task_code == resolver_task_code
            )
            if not is_same_context_task:
                candidate_code = None
                thread.candidate_code = None

    if job_code:
        job = db.scalar(select(Job).where(Job.job_code == job_code))
        if job is not None:
            thread.job_id = job.id
    elif thread.job_id:
        job = db.get(Job, thread.job_id)
        job_code = job.job_code if job is not None else None

    if task_code:
        task = db.scalar(select(ScreeningTask).where(ScreeningTask.task_code == task_code))
        if task is not None:
            thread.task_id = task.id
    elif thread.task_id:
        task = db.get(ScreeningTask, thread.task_id)
        task_code = task.task_code if task is not None else None

    if candidate_code:
        thread.candidate_code = candidate_code
    else:
        candidate_code = thread.candidate_code

    return {
        "job_id": job_code,
        "task_id": task_code,
        "candidate_code": candidate_code,
        "result_id": result_code,
        "resolved_reference": resolved_reference,
        "batch_code": message_batch or request_context.batch_code,
        "job_version_no": request_context.job_version_no,
        "weight_profile_id": request_context.weight_profile_id,
    }


def _ambiguous_history_task_codes(
    db: Session,
    *,
    payload: AgentMessageRequest,
    conversation_history: list[dict[str, Any]],
) -> list[str]:
    """当前句只说“那个任务”且历史出现多个任务时，拒绝擅自沿用首个任务。"""

    message = payload.message
    if payload.context.task_id or _first_code(TASK_CODE_PATTERN, message):
        return []
    vague_markers = ("那个任务", "这个任务", "该任务")
    temporal_markers = ("今天", "昨天", "昨日", "最近", "第一个", "最后一个")
    if not any(marker in message for marker in vague_markers):
        return []
    if any(marker in message for marker in temporal_markers):
        return []

    codes: list[str] = []
    for item in conversation_history:
        for match in TASK_CODE_PATTERN.findall(str(item.get("content") or "")):
            code = match.upper()
            if code not in codes:
                codes.append(code)
    if len(codes) < 2:
        return []

    existing = set(
        db.scalars(select(ScreeningTask.task_code).where(ScreeningTask.task_code.in_(codes)))
    )
    return [code for code in codes if code in existing]


def _mark_confirmation_unavailable(
    db: Session,
    thread_id: int,
    graph_result: dict[str, Any],
    message: str,
) -> None:
    """写意图无法生成确认令牌时，把工具轨迹和 SSE 事件标记为失败。"""

    invocation_id = graph_result.get("tool_invocation_id")
    if isinstance(invocation_id, int):
        invocation = db.get(ToolInvocation, invocation_id)
        if invocation is not None:
            invocation.status = ToolStatus.FAILED.value
            invocation.error_code = "confirmation_unavailable"
            # 页面刷新后从持久化轨迹恢复，必须保存真正的业务失败原因，
            # 不能继续显示执行器原始的“等待人工确认”通用提示。
            masked_result = dict(invocation.result_masked_json or {})
            masked_result.update(
                {
                    "success": False,
                    "status": ToolStatus.FAILED.value,
                    "error_code": "confirmation_unavailable",
                    "retry_count": 0,
                    "message": message[:500],
                }
            )
            invocation.result_masked_json = masked_result
    append_agent_event(
        db,
        thread_id,
        "tool_failed",
        {
            "invocation_id": invocation_id,
            "tool_name": graph_result.get("tool_name"),
            "status": ToolStatus.FAILED.value,
            "message": message[:500],
        },
        commit=False,
    )


def process_agent_message(
    db: Session,
    *,
    thread_code: str,
    payload: AgentMessageRequest,
    current_user: CurrentUser,
) -> AgentMessageResponse:
    """处理一轮 Agent 对话：意图、工具、确认令牌、事件和消息落库。"""

    thread = get_owned_agent_thread(db, thread_code, current_user.id)
    history_rows = list(
        db.scalars(
            select(AgentMessage)
            .where(AgentMessage.thread_id == thread.id)
            .order_by(AgentMessage.id.desc())
            .limit(6)
        )
    )
    conversation_history = [
        {
            "role": row.role,
            "content": row.content[:300],
            "intent": row.intent,
            "tool_name": row.tool_name,
        }
        for row in reversed(history_rows)
    ]
    context = _merge_context(db, thread, payload)
    ambiguous_task_codes = _ambiguous_history_task_codes(
        db,
        payload=payload,
        conversation_history=conversation_history,
    )
    if ambiguous_task_codes:
        context["task_id"] = None
        context["ambiguous_task_codes"] = ambiguous_task_codes

    db.add(AgentMessage(thread_id=thread.id, role="user", content=payload.message))
    db.flush()

    def on_tool_start(tool_name: str, arguments: dict[str, Any]) -> int:
        """执行前写入 running 工具调用和 tool_started 事件。"""

        masked_args = mask_arguments(arguments)
        invocation = ToolInvocation(
            thread_id=thread.id,
            tool_name=tool_name,
            arguments_masked_json=masked_args,
            status="running",
        )
        db.add(invocation)
        db.flush()
        append_agent_event(
            db,
            thread.id,
            "tool_started",
            {
                "invocation_id": invocation.id,
                "tool_name": tool_name,
                "arguments": masked_args,
            },
            commit=False,
        )
        db.commit()
        db.refresh(invocation)
        return invocation.id

    def on_tool_complete(invocation_id: int, result: ToolResult, duration_ms: int) -> None:
        """执行后更新工具调用，写入完成/失败事件和审计。"""

        invocation = db.get(ToolInvocation, invocation_id)
        if invocation is None:
            return
        status_value = result.status.value
        invocation.status = status_value
        invocation.duration_ms = duration_ms
        invocation.result_masked_json = mask_tool_result(result.model_dump(mode="json"))
        invocation.error_code = (
            None
            if result.status == ToolStatus.WAITING_CONFIRMATION or result.success
            else (result.error_code or "tool_failed")
        )
        if result.status == ToolStatus.SUCCESS:
            append_agent_event(
                db,
                thread.id,
                "tool_completed",
                {
                    "invocation_id": invocation_id,
                    "tool_name": invocation.tool_name,
                    "status": status_value,
                    "duration_ms": duration_ms,
                    "task_id": result.task_id,
                    "evidence_ids": result.evidence_ids[:20],
                    "retry_count": result.retry_count,
                    "message": result.message[:500],
                },
                commit=False,
            )
        elif result.status == ToolStatus.FAILED:
            append_agent_event(
                db,
                thread.id,
                "tool_failed",
                {
                    "invocation_id": invocation_id,
                    "tool_name": invocation.tool_name,
                    "status": status_value,
                    "duration_ms": duration_ms,
                    "error_code": invocation.error_code,
                    "retry_count": result.retry_count,
                    "message": result.message[:500],
                },
                commit=False,
            )
        record_audit_event(
            db,
            actor_id=current_user.id,
            action="agent.tool_invoked",
            entity_type="agent_thread",
            entity_id=thread.thread_code,
            detail_json={
                "tool_name": invocation.tool_name,
                "status": status_value,
                "duration_ms": duration_ms,
                "error_code": invocation.error_code,
                "retry_count": result.retry_count,
            },
            commit=False,
        )
        db.commit()

    def on_plan_event(event_type: str, payload: dict[str, Any]) -> None:
        """将计划/步骤事件追加到同一线程时间线，供前端和 SSE 展示。"""

        append_agent_event(db, thread.id, event_type, payload, commit=False)

    graph_result = agent_graph.invoke(
        {
            "message": payload.message,
            "context": context,
            "conversation_history": conversation_history,
            "step_count": 0,
            "tool_call_count": 0,
            "db": db,
            "user": current_user,
            "on_tool_start": on_tool_start,
            "on_tool_complete": on_tool_complete,
            "on_plan_event": on_plan_event,
        }
    )

    intent_value = str(graph_result.get("intent") or AgentIntent.UNKNOWN.value)
    try:
        intent = AgentIntent(intent_value)
    except ValueError:
        intent = AgentIntent.UNKNOWN
        intent_value = intent.value

    tool_name = graph_result.get("tool_name")
    arguments = graph_result.get("arguments") or {}
    answer = str(graph_result.get("answer") or "当前无法处理该请求。")
    requires_confirmation = bool(graph_result.get("requires_confirmation", False))
    evidence_ids = list(graph_result.get("evidence_ids") or [])
    mode_value = graph_result.get("mode") or AgentMode.SINGLE.value
    try:
        mode = AgentMode(mode_value)
    except ValueError:
        mode = AgentMode.SINGLE
    raw_plan = graph_result.get("plan")
    plan = raw_plan if isinstance(raw_plan, AgentPlan) else None
    if isinstance(raw_plan, dict):
        try:
            plan = AgentPlan.model_validate(raw_plan)
        except ValidationError:
            plan = None
    plan_status_value = graph_result.get("plan_status")
    try:
        plan_status = PlanStatus(plan_status_value) if plan_status_value else None
    except ValueError:
        plan_status = None
    pending_confirmation: PendingConfirmation | None = None
    confirmation_id: str | None = None

    if requires_confirmation and tool_name:
        if tool_name not in SUPPORTED_WRITE_ACTIONS:
            answer = (
                f"工具 {tool_name} 属于写操作，需要人工确认，但执行器尚未接入；"
                "当前没有修改任何数据。"
            )
            _mark_confirmation_unavailable(db, thread.id, graph_result, answer)
        else:
            try:
                issued = create_confirmation(
                    db,
                    thread=thread,
                    current_user=current_user,
                    action=tool_name,
                    arguments=arguments,
                    plan_id=graph_result.get("plan_id"),
                    step_id=graph_result.get("step_id"),
                    commit=False,
                )
                pending_confirmation = build_pending_confirmation(issued)
                confirmation_id = f"CONF-{issued.token.id}"
                answer = (
                    f"工具 {tool_name} 需要人工确认：{issued.summary} "
                    "确认令牌有效期 5 分钟，确认后才会执行；当前没有修改业务数据。"
                )
            except AgentConfirmationError as exc:
                # 403 是角色边界，不向用户暴露内部确认令牌术语。
                if exc.status_code == 403:
                    answer = exc.message
                    requires_confirmation = False
                else:
                    answer = (
                        f"该写操作需要人工确认，但{exc.message} 当前未执行，未修改任何数据。"
                    )
                _mark_confirmation_unavailable(db, thread.id, graph_result, answer)

    assistant_message = AgentMessage(
        thread_id=thread.id,
        role="assistant",
        content=answer,
        intent=intent_value,
        tool_name=tool_name,
    )
    db.add(assistant_message)
    db.flush()

    confirmation_event = None
    if pending_confirmation is not None:
        confirmation_event = {
            "confirmation_id": confirmation_id,
            "action": pending_confirmation.action,
            "arguments": pending_confirmation.arguments,
            "expires_at": (
                pending_confirmation.expires_at.isoformat()
                if pending_confirmation.expires_at is not None
                else None
            ),
            "summary": pending_confirmation.summary,
            "impact": pending_confirmation.impact,
            "reversible": pending_confirmation.reversible,
        }
    append_agent_event(
        db,
        thread.id,
        "agent_message",
        {
            "message_id": assistant_message.id,
            "role": "assistant",
            "content": answer,
            "intent": intent_value,
            "tool_name": tool_name,
            "routing_source": graph_result.get("routing_source"),
            "routing_score": graph_result.get("routing_score"),
            "routing_latency_ms": graph_result.get("routing_latency_ms"),
            "routing_prompt_tokens": graph_result.get("routing_prompt_tokens"),
            "routing_completion_tokens": graph_result.get("routing_completion_tokens"),
            "routing_total_tokens": graph_result.get("routing_total_tokens"),
            "routing_model_calls": graph_result.get("routing_model_calls"),
            "routing_prompt_version": graph_result.get("routing_prompt_version"),
            "mode": mode.value,
            "plan_status": plan_status.value if plan_status is not None else None,
            "plan_id": graph_result.get("plan_id"),
            "step_id": graph_result.get("step_id"),
            "stop_reason": graph_result.get("stop_reason"),
            "requires_confirmation": requires_confirmation,
            "evidence_ids": evidence_ids,
            "confirmation": confirmation_event,
            "plan": plan.model_dump(mode="json") if plan is not None else None,
        },
        commit=False,
    )
    db.commit()

    return AgentMessageResponse(
        thread_id=thread.thread_code,
        intent=intent,
        answer=answer,
        tool_name=tool_name,
        requires_confirmation=requires_confirmation,
        evidence_ids=evidence_ids,
        pending_confirmation=pending_confirmation,
        mode=mode,
        plan=plan,
        plan_status=plan_status,
        trace_id=get_trace_id(),
        stop_reason=graph_result.get("stop_reason"),
    )


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _latest_confirmation(
    db: Session,
    thread: AgentThread,
) -> AgentConfirmationHistoryItem | None:
    """读取最近一次 confirmation_required 事件并还原确认状态。"""

    event = db.scalar(
        select(AgentEvent)
        .where(
            AgentEvent.thread_id == thread.id,
            AgentEvent.event_type == "confirmation_required",
        )
        .order_by(AgentEvent.id.desc())
        .limit(1)
    )
    if event is None or not isinstance(event.payload_json, dict):
        return None
    payload = event.payload_json
    confirmation_id = str(payload.get("confirmation_id") or "")
    if not confirmation_id.startswith("CONF-"):
        return None
    try:
        token_id = int(confirmation_id.split("-", 1)[1])
    except ValueError:
        return None
    token = db.get(ConfirmationToken, token_id)
    if token is None or token.thread_id != thread.id:
        return None
    if token.used_at is not None:
        status = "used"
    elif _as_utc(token.expires_at) <= datetime.now(UTC):
        status = "expired"
    else:
        status = "pending"
    raw_arguments = payload.get("arguments")
    return AgentConfirmationHistoryItem(
        confirmation_id=confirmation_id,
        action=str(payload.get("action") or token.action),
        arguments=raw_arguments if isinstance(raw_arguments, dict) else {},
        summary=str(payload.get("summary") or ""),
        impact=str(payload.get("impact") or ""),
        reversible=bool(payload.get("reversible", False)),
        expires_at=token.expires_at,
        status=status,
        plan_id=str(payload.get("plan_id") or token.plan_id or "") or None,
        step_id=str(payload.get("step_id") or token.step_id or "") or None,
    )



def _latest_plan(db: Session, thread: AgentThread) -> AgentPlan | None:
    """读取线程最近一条含计划快照的事件，用于页面刷新后恢复计划展示。"""

    events = list(
        db.scalars(
            select(AgentEvent)
            .where(
                AgentEvent.thread_id == thread.id,
                AgentEvent.event_type.in_(
                    (
                        "agent_message",
                        "plan_completed",
                        "plan_partial",
                        "plan_failed",
                        "plan_waiting_confirmation",
                    )
                ),
            )
            .order_by(AgentEvent.id.desc())
            .limit(100)
        )
    )
    for event in events:
        payload = event.payload_json if isinstance(event.payload_json, dict) else {}
        raw_plan = payload.get("plan")
        if isinstance(raw_plan, dict):
            try:
                return AgentPlan.model_validate(raw_plan)
            except ValueError:
                continue
    return None

def get_agent_thread_detail(
    db: Session,
    thread_code: str,
    user_id: int,
    *,
    message_limit: int = 50,
    tool_limit: int = 50,
) -> AgentThreadDetail:
    """返回页面刷新后恢复 Agent 抽屉所需的线程上下文、消息和工具轨迹。"""

    thread = get_owned_agent_thread(db, thread_code, user_id)
    job = db.get(Job, thread.job_id) if thread.job_id is not None else None
    task = db.get(ScreeningTask, thread.task_id) if thread.task_id is not None else None
    result_code: str | None = None
    if thread.task_id is not None and thread.candidate_code:
        result_row = db.scalar(
            select(ScreeningResult)
            .where(
                ScreeningResult.task_id == thread.task_id,
                ScreeningResult.candidate_code == thread.candidate_code,
            )
            .order_by(ScreeningResult.id.desc())
            .limit(1)
        )
        if result_row is not None:
            result_code = f"RESULT-{result_row.id}"
    safe_message_limit = max(1, min(message_limit, 200))
    safe_tool_limit = max(1, min(tool_limit, 200))

    messages = list(
        db.scalars(
            select(AgentMessage)
            .where(AgentMessage.thread_id == thread.id)
            .order_by(AgentMessage.id.desc())
            .limit(safe_message_limit)
        )
    )
    messages.reverse()
    invocations = list(
        db.scalars(
            select(ToolInvocation)
            .where(ToolInvocation.thread_id == thread.id)
            .order_by(ToolInvocation.id.desc())
            .limit(safe_tool_limit)
        )
    )
    invocations.reverse()

    return AgentThreadDetail(
        thread_id=thread.thread_code,
        status=thread.status,
        context=AgentThreadContext(
            job_id=job.job_code if job is not None else None,
            task_id=task.task_code if task is not None else None,
            candidate_code=thread.candidate_code,
            result_id=result_code,
        ),
        created_at=thread.created_at,
        updated_at=thread.updated_at,
        latest_event_id=get_latest_event_id(db, thread.id),
        messages=[
            AgentMessageHistoryItem(
                message_code=f"MSG-{message.id}",
                role=message.role,
                content=message.content,
                intent=message.intent,
                tool_name=message.tool_name,
                created_at=message.created_at,
            )
            for message in messages
        ],
        tool_invocations=[
            AgentToolInvocationHistoryItem(
                invocation_code=f"TOOL-{invocation.id}",
                tool_name=invocation.tool_name,
                arguments_masked=invocation.arguments_masked_json,
                result_masked=invocation.result_masked_json,
                status=invocation.status,
                duration_ms=invocation.duration_ms,
                error_code=invocation.error_code,
                created_at=invocation.created_at,
            )
            for invocation in invocations
        ],
        latest_confirmation=_latest_confirmation(db, thread),
        latest_plan=_latest_plan(db, thread),
    )
