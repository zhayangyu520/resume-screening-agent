"""有限 ReAct 只读开放式分析：有步数、工具、重复和无进展边界。"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from hashlib import sha256
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.agent.plan_validator import validate_plan
from app.agent.prompts.registry import get_active_prompt
from app.agent.tools import TOOLS_BY_NAME
from app.core.config import settings
from app.schemas.agent_plan import AgentMode, AgentPlan, AgentPlanStep, PlanStatus, PlanStepStatus
from app.schemas.contracts import AgentIntent, ToolResult
from app.services.llm_gateway import (
    LLMClientError,
    StructuredOutputError,
    generate_validated_json,
    get_default_llm_client,
)

REACT_ANALYSIS_MARKERS = (
    "分析",
    "评价",
    "评估",
    "谁更值得",
    "谁最值得",
    "整体表现",
    "风险",
    "面试重点",
    "建议",
)
_REACT_WRITE_MARKERS = ("生成面试题", "生成评语", "创建任务", "修改规则", "调整顺序", "确认规则")


class ReactDecision(BaseModel):
    """有限 ReAct 单步决策。"""

    model_config = ConfigDict(extra="forbid")

    action: Literal["call_tool", "finish"]
    tool_name: str | None = None
    arguments: dict[str, Any] = Field(default_factory=dict)
    reason_summary: str = Field(default="", max_length=500)
    finish_reason: str | None = Field(default=None, max_length=500)


class ReactAnswer(BaseModel):
    """基于工具观察生成的最终回答。"""

    model_config = ConfigDict(extra="forbid")

    answer: str = Field(min_length=1, max_length=4000)
    status: Literal["completed", "partial", "needs_clarification"]
    evidence_ids: list[str] = Field(default_factory=list)
    next_actions: list[str] = Field(default_factory=list)


@dataclass(frozen=True)
class ReactObservation:
    """一次只读工具观察，保存安全摘要和内部结构化数据。"""

    step_id: str
    tool_name: str
    success: bool
    summary: str
    evidence_ids: list[str] = field(default_factory=list)
    error_code: str | None = None
    retry_count: int = 0
    data: dict[str, Any] = field(default_factory=dict)

    def prompt_payload(self) -> dict[str, Any]:
        """只给 LLM 的脱敏且有长度上限的观察摘要。"""

        return {
            "step_id": self.step_id,
            "tool_name": self.tool_name,
            "success": self.success,
            "summary": self.summary[:500],
            "evidence_ids": self.evidence_ids[:20],
            "error_code": self.error_code,
            "retry_count": self.retry_count,
        }


def is_open_analysis_message(message: str, context: dict[str, Any] | None = None) -> bool:
    """判断消息是否适合进入有限 ReAct 开放式分析。"""

    text = message.strip()
    if not any(marker in text for marker in REACT_ANALYSIS_MARKERS):
        return False
    if any(marker in text for marker in _REACT_WRITE_MARKERS):
        return False
    context = context or {}
    return bool(context.get("task_id") or context.get("candidate_code") or context.get("job_id"))


def _safe_text(value: str, limit: int = 800) -> str:
    """遮蔽常见敏感格式并截断，避免把完整数据发给模型。"""

    text = re.sub(r"1[3-9]\d{9}", "[手机号已脱敏]", value)
    text = re.sub(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}", "[邮箱已脱敏]", text)
    return text[:limit]


def _allowed_read_only_tools() -> list[dict[str, Any]]:
    return [
        {
            "name": tool.name,
            "description": tool.description,
            "required": tool.input_schema.get("required") or [],
        }
        for tool in TOOLS_BY_NAME.values()
        if tool.read_only
    ]


def _default_mock_decider(
    message: str,
    context: dict[str, Any],
    observations: list[ReactObservation],
    *,
    remaining_steps: int,
    remaining_tool_calls: int,
) -> ReactDecision | None:
    """mock 模式的确定性决策器，用于验证 ReAct 边界而不消耗模型费用。"""

    if remaining_steps <= 0 or remaining_tool_calls <= 0:
        return ReactDecision(action="finish", finish_reason="budget_exhausted")
    task_id = str(context.get("task_id") or "").strip()
    if not observations:
        if task_id:
            return ReactDecision(
                action="call_tool",
                tool_name="get_rankings",
                arguments={"task_id": task_id, "limit": 10},
                reason_summary="先获取任务排名，作为后续分析基础。",
            )
        if context.get("candidate_code"):
            return ReactDecision(
                action="call_tool",
                tool_name="get_candidate_detail",
                arguments={"candidate_code": context["candidate_code"]},
                reason_summary="先读取候选人安全详情。",
            )
        return ReactDecision(action="finish", finish_reason="缺少可查询的业务对象")

    ranking = next(
        (item for item in observations if item.tool_name == "get_rankings" and item.success),
        None,
    )
    items = (ranking.data.get("items") if ranking else None) or []
    if len(items) >= 2 and any(
        marker in message for marker in ("比较", "谁更值得", "谁最值得", "分析")
    ) and not any(item.tool_name == "compare_candidates" for item in observations):
        codes = [str(item.get("candidate_code")) for item in items[:2]]
        return ReactDecision(
            action="call_tool",
            tool_name="compare_candidates",
            arguments={"task_id": task_id, "candidate_codes": codes},
            reason_summary="比较前两名候选人的结果和证据。",
        )
    if len(items) >= 1 and "解释" in message and not any(
        item.tool_name == "explain_candidate" for item in observations
    ):
        index = 1 if ("第二" in message and len(items) >= 2) else 0
        candidate_code = str(items[index].get("candidate_code"))
        return ReactDecision(
            action="call_tool",
            tool_name="explain_candidate",
            arguments={"task_id": task_id, "candidate_code": candidate_code},
            reason_summary="读取指定名次候选人的匹配理由和证据。",
        )
    return ReactDecision(action="finish", finish_reason="已有足够信息完成回答")


def _make_llm_decider():
    """创建真实 LLM 决策器；mock 模式返回 None。"""

    if settings.llm_mode != "real":
        return None
    try:
        client = get_default_llm_client(
            settings,
            timeout_seconds=settings.llm_request_timeout_seconds,
            max_retries=settings.llm_max_retries,
            retry_backoff_seconds=settings.llm_retry_backoff_seconds,
        )
    except LLMClientError:
        return None
    if client is None:
        return None

    def decider(
        message: str,
        context: dict[str, Any],
        observations: list[ReactObservation],
        *,
        remaining_steps: int,
        remaining_tool_calls: int,
    ) -> ReactDecision | None:
        payload = {
            "message": _safe_text(message),
            "context": {
                key: context.get(key)
                for key in ("task_id", "candidate_code", "result_id", "job_id")
                if context.get(key)
            },
            "allowed_read_only_tools": _allowed_read_only_tools(),
            "observations": [item.prompt_payload() for item in observations],
            "remaining_steps": remaining_steps,
            "remaining_tool_calls": remaining_tool_calls,
        }
        try:
            result = generate_validated_json(
                client,
                system_prompt=get_active_prompt(
                    "agent_react", settings.agent_react_prompt_version
                ).system_prompt,
                user_prompt=json.dumps(payload, ensure_ascii=False),
                validator=ReactDecision.model_validate,
                max_repairs=2,
            )
            return result.value
        except (LLMClientError, StructuredOutputError, ValidationError, ValueError):
            return ReactDecision(action="finish", finish_reason="llm_decision_failed")

    return decider


def _data_fingerprint(data: dict[str, Any] | None) -> str:
    raw = json.dumps(data or {}, ensure_ascii=False, sort_keys=True, default=str)
    return sha256(raw.encode("utf-8")).hexdigest()


def _deterministic_answer(
    observations: list[ReactObservation],
    *,
    stop_reason: str | None,
    plan_status: PlanStatus,
) -> ReactAnswer:
    if not observations:
        if stop_reason == "write_tool_blocked":
            return ReactAnswer(
                answer="该操作涉及写工具，有限 ReAct 只允许只读分析；当前没有修改任何数据。",
                status="needs_clarification",
                next_actions=["如需写操作，请进入人工确认流程"],
            )
        return ReactAnswer(
            answer="当前没有获得可用于分析的数据，请补充任务或候选人信息后重试。",
            status="needs_clarification",
            next_actions=["补充 task_id 或 candidate_code"],
        )
    lines = [
        f"{index}. {item.tool_name}：{item.summary[:240]}"
        for index, item in enumerate(observations, start=1)
    ]
    if plan_status == PlanStatus.COMPLETED:
        answer = "已完成受限只读分析：" + "；".join(lines) + "。"
        status: Literal["completed", "partial", "needs_clarification"] = "completed"
    else:
        answer = "分析未完全完成：" + "；".join(lines) + f"。停止原因：{stop_reason or '未知'}。"
        status = "partial" if any(item.success for item in observations) else "partial"
    return ReactAnswer(
        answer=answer,
        status=status,
        evidence_ids=list(dict.fromkeys(
            evidence for item in observations for evidence in item.evidence_ids
        ))[:20],
        next_actions=["补充或缩小问题范围后重试"] if stop_reason else [],
    )


def _requires_evidence_refusal(
    message: str,
    observations: list[ReactObservation],
) -> bool:
    """证书或证据要求超出观察范围时，禁止模型补造结论或证据编号。"""

    if not observations:
        return False
    credential_terms = [term for term in ("证书", "资格证", "资质", "认证") if term in message]
    evidence_requested = any(term in message for term in ("证据", "证明", "核验"))
    if not credential_terms and not evidence_requested:
        return False

    observed_evidence = any(item.evidence_ids for item in observations)
    observed_text = " ".join(
        f"{item.summary} {json.dumps(item.data, ensure_ascii=False, default=str)[:4000]}"
        for item in observations
    )
    if credential_terms and not any(term in observed_text for term in credential_terms):
        return True
    if evidence_requested and not observed_evidence and not any(
        term in observed_text for term in ("证据", "证明", "核验")
    ):
        return True
    return False


def _compose_answer(
    message: str,
    observations: list[ReactObservation],
    *,
    stop_reason: str | None,
    plan_status: PlanStatus,
) -> ReactAnswer:
    """真实模式用 LLM 生成回答，失败时回退确定性安全模板。"""

    if not observations:
        return _deterministic_answer(observations, stop_reason=stop_reason, plan_status=plan_status)
    if _requires_evidence_refusal(message, observations):
        fallback = _deterministic_answer(
            observations,
            stop_reason=stop_reason,
            plan_status=plan_status,
        )
        return fallback.model_copy(
            update={
                "answer": (
                    fallback.answer
                    + " 当前工具观察未提供可核验的证书或证据信息，不能据此判断，"
                    "也不会生成虚假证据编号。"
                ),
                "status": "needs_clarification",
                "evidence_ids": [],
                "next_actions": ["补充候选人详情或证书证据后重试"],
            }
        )
    if settings.llm_mode != "real":
        return _deterministic_answer(observations, stop_reason=stop_reason, plan_status=plan_status)
    try:
        client = get_default_llm_client(
            settings,
            timeout_seconds=settings.llm_request_timeout_seconds,
            max_retries=settings.llm_max_retries,
            retry_backoff_seconds=settings.llm_retry_backoff_seconds,
        )
        if client is None:
            return _deterministic_answer(
                observations, stop_reason=stop_reason, plan_status=plan_status
            )
        payload = {
            "message": _safe_text(message),
            "plan_status": plan_status.value,
            "stop_reason": stop_reason,
            "observations": [item.prompt_payload() for item in observations],
        }
        result = generate_validated_json(
            client,
            system_prompt=get_active_prompt(
                "agent_answer", settings.agent_answer_prompt_version
            ).system_prompt,
            user_prompt=json.dumps(payload, ensure_ascii=False),
            validator=ReactAnswer.model_validate,
            max_repairs=2,
        )
        observed_evidence = {
            evidence for item in observations for evidence in item.evidence_ids
        }
        answer = result.value
        return answer.model_copy(
            update={
                "evidence_ids": [
                    evidence for evidence in answer.evidence_ids if evidence in observed_evidence
                ][:20]
            }
        )
    except (LLMClientError, StructuredOutputError, ValidationError, ValueError):
        return _deterministic_answer(observations, stop_reason=stop_reason, plan_status=plan_status)


def run_react_analysis(
    state: dict[str, Any],
    *,
    execute_tool_fn: Callable[[dict[str, Any]], dict[str, Any]],
    validate_arguments_fn: Callable[[dict[str, Any]], dict[str, Any]],
) -> dict[str, Any]:
    """运行有限 ReAct 只读分析，返回与 Plan 相同的计划/回答结构。"""

    if not settings.agent_react_enabled:
        return {
            "mode": AgentMode.REACT.value,
            "answer": "有限 ReAct 当前未开启。",
            "plan": None,
            "plan_status": PlanStatus.FAILED.value,
            "stop_reason": "react_disabled",
            "evidence_ids": [],
            "requires_confirmation": False,
            "intent": AgentIntent.UNKNOWN.value,
            "tool_name": None,
        }

    db = state.get("db")
    user = state.get("user")
    if db is None or user is None:
        return {
            "mode": AgentMode.REACT.value,
            "answer": "当前无法连接业务数据库，未执行任何只读分析。",
            "plan": None,
            "plan_status": PlanStatus.FAILED.value,
            "stop_reason": "internal_error",
            "evidence_ids": [],
            "requires_confirmation": False,
            "intent": AgentIntent.UNKNOWN.value,
            "tool_name": None,
        }

    message = str(state.get("message") or "")
    context = state.get("context") or {}
    decider = state.get("react_decider")
    if not callable(decider):
        decider = _make_llm_decider() or _default_mock_decider

    max_steps = min(settings.agent_react_max_steps, 8)
    max_tool_calls = min(settings.agent_react_max_tool_calls, 12)
    plan_id = f"REACT-{sha256(message.encode('utf-8')).hexdigest()[:10].upper()}"
    on_plan_event = state.get("on_plan_event")

    def emit(event_type: str, payload: dict[str, Any]) -> None:
        if callable(on_plan_event):
            on_plan_event(event_type, {"plan_id": plan_id, **payload})

    emit(
        "plan_created",
        {
            "mode": AgentMode.REACT.value,
            "max_steps": max_steps,
            "max_tool_calls": max_tool_calls,
        },
    )
    tool_call_count = int(state.get("tool_call_count") or 0)
    observations: list[ReactObservation] = []
    seen_calls: set[tuple[str, str]] = set()
    seen_data: set[str] = set()
    steps: list[AgentPlanStep] = []
    stop_reason: str | None = None
    pending_write_step: dict[str, Any] | None = None

    for step_index in range(1, max_steps + 1):
        if tool_call_count >= max_tool_calls:
            stop_reason = "tool_budget_exceeded"
            break
        decision = decider(
            message,
            context,
            observations,
            remaining_steps=max_steps - step_index + 1,
            remaining_tool_calls=max_tool_calls - tool_call_count,
        )
        if decision is None or decision.action == "finish":
            if decision is not None and decision.finish_reason:
                stop_reason = decision.finish_reason if not observations else None
            break

        tool_name = str(decision.tool_name or "")
        tool = TOOLS_BY_NAME.get(tool_name)
        if tool is None:
            step = AgentPlanStep(
                step_id=f"r{step_index}",
                intent="unknown",
                tool_name=tool_name or "unknown",
                arguments=decision.arguments,
                status=PlanStepStatus.FAILED,
                error_code="invalid_arguments",
                result_summary="未知工具，有限 ReAct 已拒绝执行。",
            )
            steps.append(step)
            stop_reason = "invalid_arguments"
            emit(
                "plan_step_failed",
                {
                    "step_id": step.step_id,
                    "tool_name": tool_name or "unknown",
                    "status": "failed",
                    "error_code": stop_reason,
                    "message": step.result_summary,
                },
            )
            break
        if not tool.read_only:
            step = AgentPlanStep(
                step_id=f"r{step_index}",
                intent=tool_name,
                tool_name=tool_name,
                arguments=decision.arguments,
                status=PlanStepStatus.WAITING_CONFIRMATION,
                error_code="write_tool_blocked",
                result_summary="写操作需要人工确认后才会执行。",
                requires_confirmation=True,
            )
            steps.append(step)
            pending_write_step = {
                "step_id": step.step_id,
                "tool_name": tool_name,
                "arguments": decision.arguments,
            }
            stop_reason = "write_tool_blocked"
            emit(
                "plan_step_waiting_confirmation",
                {
                    "step_id": step.step_id,
                    "tool_name": tool_name,
                    "status": "waiting_confirmation",
                    "error_code": "write_tool_blocked",
                    "message": step.result_summary,
                },
            )
            break

        arguments = dict(decision.arguments)
        required = tool.input_schema.get("required") or []
        missing = [field for field in required if not arguments.get(field)]
        step = AgentPlanStep(
            step_id=f"r{step_index}",
            intent=tool_name,
            tool_name=tool_name,
            arguments=arguments,
        )
        steps.append(step)
        if missing:
            step.status = PlanStepStatus.FAILED
            step.error_code = "invalid_arguments"
            step.result_summary = f"缺少必要参数：{', '.join(missing)}"
            stop_reason = "invalid_arguments"
            break

        call_key = (
            tool_name,
            json.dumps(arguments, ensure_ascii=False, sort_keys=True, default=str),
        )
        if call_key in seen_calls:
            step.status = PlanStepStatus.SKIPPED
            step.error_code = "repeated_action"
            step.result_summary = "检测到重复工具调用，已停止。"
            stop_reason = "repeated_action"
            break
        seen_calls.add(call_key)
        emit(
            "plan_step_started",
            {
                "step_id": step.step_id,
                "tool_name": tool_name,
                "status": "running",
            },
        )

        step_state = {
            **state,
            "tool_name": tool_name,
            "arguments": arguments,
            "validation_error": None,
        }
        validation = validate_arguments_fn(step_state)
        if validation.get("validation_error"):
            step.status = PlanStepStatus.FAILED
            step.error_code = "invalid_arguments"
            step.result_summary = str(validation["validation_error"])[:500]
            stop_reason = "invalid_arguments"
            emit(
                "plan_step_failed",
                {
                    "step_id": step.step_id,
                    "tool_name": tool_name,
                    "status": "failed",
                    "error_code": "invalid_arguments",
                    "message": step.result_summary,
                },
            )
            break

        execution = execute_tool_fn(step_state)
        tool_call_count = int(execution.get("tool_call_count") or tool_call_count)
        result = ToolResult.model_validate(execution["tool_result"])
        step.duration_ms = int(execution.get("tool_duration_ms") or 0)
        step.retry_count = result.retry_count
        step.evidence_ids = list(result.evidence_ids[:20])
        if result.success:
            step.status = PlanStepStatus.SUCCESS
            step.result_summary = result.message[:500]
            emit(
                "plan_step_completed",
                {
                    "step_id": step.step_id,
                    "tool_name": tool_name,
                    "status": "success",
                    "duration_ms": step.duration_ms,
                    "retry_count": step.retry_count,
                    "evidence_ids": step.evidence_ids,
                    "message": step.result_summary,
                },
            )
            data = result.data if isinstance(result.data, dict) else {}
            fingerprint = _data_fingerprint(data)
            observations.append(
                ReactObservation(
                    step_id=step.step_id,
                    tool_name=tool_name,
                    success=True,
                    summary=result.message[:500],
                    evidence_ids=list(result.evidence_ids[:20]),
                    retry_count=result.retry_count,
                    data=data,
                )
            )
            if fingerprint in seen_data:
                stop_reason = "no_progress"
                break
            seen_data.add(fingerprint)
        else:
            step.status = PlanStepStatus.FAILED
            step.error_code = result.error_code or "tool_failed"
            step.result_summary = result.message[:500]
            emit(
                "plan_step_failed",
                {
                    "step_id": step.step_id,
                    "tool_name": tool_name,
                    "status": "failed",
                    "duration_ms": step.duration_ms,
                    "retry_count": step.retry_count,
                    "error_code": step.error_code,
                    "message": step.result_summary,
                },
            )
            observations.append(
                ReactObservation(
                    step_id=step.step_id,
                    tool_name=tool_name,
                    success=False,
                    summary=result.message[:500],
                    evidence_ids=list(result.evidence_ids[:20]),
                    error_code=step.error_code,
                    retry_count=result.retry_count,
                )
            )
            stop_reason = step.error_code
            break

    if pending_write_step is not None:
        plan_status = PlanStatus.WAITING_CONFIRMATION
    elif bool(steps) and all(step.status == PlanStepStatus.SUCCESS for step in steps):
        plan_status = PlanStatus.COMPLETED
    elif any(step.status == PlanStepStatus.SUCCESS for step in steps):
        plan_status = PlanStatus.PARTIAL
    else:
        plan_status = PlanStatus.FAILED

    evidence_ids = list(
        dict.fromkeys(evidence for item in observations for evidence in item.evidence_ids)
    )[:20]
    answer_result = _compose_answer(
        message,
        observations,
        stop_reason=stop_reason,
        plan_status=plan_status,
    )
    plan = AgentPlan(
        plan_id=plan_id,
        mode=AgentMode.REACT,
        original_message=message,
        steps=steps,
        status=plan_status,
        stop_reason="write_tool_blocked" if pending_write_step is not None else stop_reason,
        evidence_ids=evidence_ids,
    )
    # 复用计划校验器检查模式/工具边界；ReAct 只允许只读工具，不允许写工具。
    plan_validation = validate_plan(plan, user=user, max_steps=max_steps)
    if not plan_validation.ok and plan_status == PlanStatus.COMPLETED:
        plan.status = PlanStatus.FAILED
        plan.stop_reason = plan_validation.error_code
        plan_status = PlanStatus.FAILED
        answer_result = ReactAnswer(
            answer="分析结果未通过安全校验，已停止；当前没有修改任何数据。",
            status="partial",
            evidence_ids=evidence_ids,
        )
    final_event = {
        PlanStatus.COMPLETED: "plan_completed",
        PlanStatus.PARTIAL: "plan_partial",
        PlanStatus.WAITING_CONFIRMATION: "plan_waiting_confirmation",
        PlanStatus.FAILED: "plan_failed",
    }.get(plan.status, "plan_failed")
    emit(
        final_event,
        {
            "plan_status": plan.status.value,
            "stop_reason": plan.stop_reason,
            "steps": [
                {
                    "step_id": step.step_id,
                    "tool_name": step.tool_name,
                    "status": step.status.value,
                    "error_code": step.error_code,
                }
                for step in steps
            ],
        },
    )
    return {
        "mode": AgentMode.REACT.value,
        "answer": answer_result.answer,
        "plan": plan.model_dump(mode="json"),
        "plan_status": plan_status.value,
        "stop_reason": plan.stop_reason,
        "evidence_ids": evidence_ids,
        "requires_confirmation": pending_write_step is not None,
        "intent": AgentIntent.UNKNOWN.value,
        "tool_name": pending_write_step["tool_name"] if pending_write_step else None,
        "arguments": pending_write_step["arguments"] if pending_write_step else {},
        "plan_id": plan.plan_id,
        "step_id": pending_write_step["step_id"] if pending_write_step else None,
        "tool_call_count": tool_call_count,
    }
