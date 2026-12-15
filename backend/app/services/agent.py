"""Agent 会话服务：持久化线程、消息和工具调用，并编排 LangGraph 执行。"""

from __future__ import annotations

import re
from typing import Any
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent.graph import agent_graph
from app.models.agent import AgentMessage, AgentThread, ToolInvocation
from app.models.job import Job
from app.models.screening import ScreeningTask
from app.schemas.auth import CurrentUser
from app.schemas.contracts import (
    AgentIntent,
    AgentMessageRequest,
    AgentMessageResponse,
    ToolStatus,
)
from app.services.audit import record_audit_event

JOB_CODE_PATTERN = re.compile(r"JOB-[A-Za-z0-9-]+")
TASK_CODE_PATTERN = re.compile(r"TASK-[A-Za-z0-9-]+")
CANDIDATE_CODE_PATTERN = re.compile(r"CAND-[A-Za-z0-9-]+")
SAFE_ARGUMENT_KEYS = {"job_id", "task_id", "candidate_code", "keyword", "limit", "candidate_codes"}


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


def _get_owned_thread(db: Session, thread_code: str, user_id: int) -> AgentThread:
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


def _merge_context(
    db: Session,
    thread: AgentThread,
    payload: AgentMessageRequest,
) -> dict[str, str | None]:
    """合并消息、请求上下文和线程历史上下文，并把有效编码写回线程。"""

    message = payload.message
    request_context = payload.context

    message_job = _first_code(JOB_CODE_PATTERN, message)
    message_task = _first_code(TASK_CODE_PATTERN, message)
    message_candidate = _first_code(CANDIDATE_CODE_PATTERN, message)
    request_job = request_context.job_id.upper() if request_context.job_id else None
    request_task = request_context.task_id.upper() if request_context.task_id else None
    request_candidate = (
        request_context.candidate_code.upper() if request_context.candidate_code else None
    )

    job_code = message_job or request_job
    task_code = message_task or request_task
    candidate_code = message_candidate or request_candidate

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
    }


def _masked_arguments(arguments: dict[str, Any]) -> dict[str, Any]:
    """只保留白名单工具参数，避免把任意消息内容写入工具调用表。"""

    masked: dict[str, Any] = {}
    for key in SAFE_ARGUMENT_KEYS:
        if key not in arguments:
            continue
        value = arguments[key]
        if key == "keyword":
            masked[key] = str(value)[:200]
        elif key == "candidate_codes" and isinstance(value, list):
            masked[key] = [str(item)[:36] for item in value[:5]]
        elif key == "limit":
            masked[key] = value
        else:
            masked[key] = str(value)[:64]
    return masked


def _masked_result(tool_result: dict[str, Any] | None) -> dict[str, Any] | None:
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


def process_agent_message(
    db: Session,
    *,
    thread_code: str,
    payload: AgentMessageRequest,
    current_user: CurrentUser,
) -> AgentMessageResponse:
    """处理一轮 Agent 对话：上下文合并、图执行、轨迹落库和响应组织。"""

    thread = _get_owned_thread(db, thread_code, current_user.id)
    context = _merge_context(db, thread, payload)

    db.add(AgentMessage(thread_id=thread.id, role="user", content=payload.message))
    db.flush()

    graph_result = agent_graph.invoke(
        {
            "message": payload.message,
            "context": context,
            "step_count": 0,
            "tool_call_count": 0,
            "db": db,
            "user": current_user,
        }
    )

    intent_value = str(graph_result.get("intent") or AgentIntent.UNKNOWN.value)
    try:
        intent = AgentIntent(intent_value)
    except ValueError:
        intent = AgentIntent.UNKNOWN
        intent_value = intent.value

    tool_name = graph_result.get("tool_name")
    tool_result = graph_result.get("tool_result")
    arguments = graph_result.get("arguments") or {}
    answer = str(graph_result.get("answer") or "当前无法处理该请求。")
    requires_confirmation = bool(graph_result.get("requires_confirmation", False))
    evidence_ids = list(graph_result.get("evidence_ids") or [])

    if tool_name:
        status_value = (
            str(tool_result.get("status"))
            if isinstance(tool_result, dict) and tool_result.get("status")
            else ToolStatus.FAILED.value
        )
        is_success = isinstance(tool_result, dict) and bool(tool_result.get("success"))
        if status_value == ToolStatus.WAITING_CONFIRMATION.value:
            error_code = None
        elif not is_success:
            error_code = "tool_failed"
        else:
            error_code = None

        db.add(
            ToolInvocation(
                thread_id=thread.id,
                tool_name=tool_name,
                arguments_masked_json=_masked_arguments(arguments),
                result_masked_json=_masked_result(tool_result),
                status=status_value,
                duration_ms=graph_result.get("tool_duration_ms"),
                error_code=error_code,
            )
        )
        record_audit_event(
            db,
            actor_id=current_user.id,
            action="agent.tool_invoked",
            entity_type="agent_thread",
            entity_id=thread.thread_code,
            detail_json={
                "tool_name": tool_name,
                "status": status_value,
                "duration_ms": graph_result.get("tool_duration_ms"),
            },
            commit=False,
        )

    db.add(
        AgentMessage(
            thread_id=thread.id,
            role="assistant",
            content=answer,
            intent=intent_value,
            tool_name=tool_name,
        )
    )
    db.commit()

    return AgentMessageResponse(
        thread_id=thread.thread_code,
        intent=intent,
        answer=answer,
        tool_name=tool_name,
        requires_confirmation=requires_confirmation,
        evidence_ids=evidence_ids,
    )
