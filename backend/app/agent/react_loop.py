"""有限 ReAct 只读开放式分析：在步数、工具次数、重复和无进展边界内循环。

职责：
- 判断消息是否适合进入只读 ReAct；
- mock 模式提供确定性决策器，real 模式用 LLM 决策；
- 每步只允许白名单只读工具，写工具只挂起并转人工确认；
- 记录观察摘要、证据、错误和事件，防止重复调用与无进展循环；
- 最终用确定性模板或 LLM 合成回答，并校验证据编号不越界。

上游调用方：graph run_react_node、ReAct 评测和测试。
下游依赖：tools、plan_validator、Prompt 注册表、LLM gateway、AgentPlan 和 ToolResult。
"""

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

# 只有带分析/评价/风险等开放式问题标记，且有具体业务对象时才进入有限 ReAct。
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
# ReAct 是只读分析路径；涉及写操作的表达不得把它当普通分析执行。
_REACT_WRITE_MARKERS = ("生成面试题", "生成评语", "创建任务", "修改规则", "调整顺序", "确认规则")


class ReactDecision(BaseModel):
    """有限 ReAct 单步结构化决策。

    职责：模型每步只能选择 call_tool 或 finish，并提交工具名、参数、原因和结束原因；
    extra=forbid 防止模型返回未声明字段。
    上游调用方：_make_llm_decider、_default_mock_decider、ReAct 测试。
    下游依赖：Pydantic BaseModel、ConfigDict、Field。
    """

    model_config = ConfigDict(extra="forbid")

    action: Literal["call_tool", "finish"]
    tool_name: str | None = None
    arguments: dict[str, Any] = Field(default_factory=dict)
    reason_summary: str = Field(default="", max_length=500)
    finish_reason: str | None = Field(default=None, max_length=500)


class ReactAnswer(BaseModel):
    """ReAct 最终回答结构。

    职责：保存回答正文、完成状态、证据编号和下一步建议；
    状态限制为 completed/partial/needs_clarification。
    上游调用方：_compose_answer、_deterministic_answer。
    下游依赖：Pydantic BaseModel、Field。
    """

    model_config = ConfigDict(extra="forbid")

    answer: str = Field(min_length=1, max_length=4000)
    status: Literal["completed", "partial", "needs_clarification"]
    evidence_ids: list[str] = Field(default_factory=list)
    next_actions: list[str] = Field(default_factory=list)


@dataclass(frozen=True)
class ReactObservation:
    """一次只读工具观察。

    职责：保存步骤、工具、成功标记、安全摘要、证据、错误码、重试次数和内部数据；
    提示词渲染只使用 prompt_payload 的脱敏截断版本。
    上游调用方：run_react_analysis。
    下游依赖：dataclass、field。
    """

    step_id: str
    tool_name: str
    success: bool
    summary: str
    evidence_ids: list[str] = field(default_factory=list)
    error_code: str | None = None
    retry_count: int = 0
    data: dict[str, Any] = field(default_factory=dict)

    def prompt_payload(self) -> dict[str, Any]:
        """返回给 LLM 的观察摘要，不含完整内部 data。

        参数：无。
        返回：dict[str, Any]：截断的 summary、证据编号和错误信息。

        【被谁调用】：_make_llm_decider、_compose_answer。
        【调用了谁】：字符串切片、列表切片。
        """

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
    """判断消息是否适合进入有限只读 ReAct 分支。

    参数：
    - message：用户消息；
    - context：业务上下文，可为空。

    返回：
    - bool：包含分析标记、不含写意图且存在业务对象时为 True。

    【被谁调用】：graph 路由分支和 ReAct 入口测试。
    【调用了谁】：REACT_ANALYSIS_MARKERS、_REACT_WRITE_MARKERS、context 字段。
    """

    text = message.strip()
    if not any(marker in text for marker in REACT_ANALYSIS_MARKERS):
        return False
    if any(marker in text for marker in _REACT_WRITE_MARKERS):
        return False
    context = context or {}
    return bool(context.get("task_id") or context.get("candidate_code") or context.get("job_id"))


def _safe_text(value: str, limit: int = 800) -> str:
    """遮蔽手机号和邮箱并截断文本，避免把完整敏感数据发给模型。

    参数：
    - value：原始文本；
    - limit：最大保留字符数，默认 800。

    返回：
    - str：脱敏并截断后的安全文本。

    【被谁调用】：LLM decider 和 _compose_answer。
    【调用了谁】：re.sub、字符串切片。
    """

    text = re.sub(r"1[3-9]\d{9}", "[手机号已脱敏]", value)
    text = re.sub(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}", "[邮箱已脱敏]", text)
    return text[:limit]


def _allowed_read_only_tools() -> list[dict[str, Any]]:
    """列出可提供给 LLM 的只读工具及必需参数。

    参数：无。
    返回：list[dict[str, Any]]：name、description、required 的轻量工具清单。

    【被谁调用】：_make_llm_decider 构造模型输入。
    【调用了谁】：TOOLS_BY_NAME、tool.read_only。
    """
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
    """mock 模式的确定性 ReAct 决策器。

    参数：
    - message：用户消息；
    - context：业务上下文；
    - observations：已有观察；
    - remaining_steps/remaining_tool_calls：剩余预算。

    返回：
    - ReactDecision | None：下一步调用或结束决策。

    【被谁调用】：run_react_analysis 的默认 decider。
    【调用了谁】：ReactDecision、get_rankings、get_candidate_detail、compare/explain 逻辑。
    """

    # 两个预算任一耗尽都必须结束，防止循环无限请求模型或工具。
    if remaining_steps <= 0 or remaining_tool_calls <= 0:
        return ReactDecision(action="finish", finish_reason="budget_exhausted")
    task_id = str(context.get("task_id") or "").strip()
    # 首步只选择与当前业务对象匹配的只读入口，不直接访问敏感表或写工具。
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
    """创建 real 模式下的 LLM ReAct 决策器。

    参数：无；读取 settings.llm_mode 和模型配置。
    返回：Callable | None：real 模式返回 decider，mock 或客户端不可用返回 None。

    【被谁调用】：run_react_analysis。
    【调用了谁】：get_default_llm_client、generate_validated_json、get_active_prompt、_safe_text。
    """

    # mock 模式完全不构造真实 LLM，保证测试快且零费用。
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
        """调用 LLM 生成下一步 ReactDecision。

        参数：
        - message/context/observations：当前分析状态；
        - remaining_steps/remaining_tool_calls：剩余预算。

        返回：
        - ReactDecision | None：模型决策；解析失败时返回 finish(llm_decision_failed)。

        【被谁调用】：run_react_analysis。
        【调用了谁】：_safe_text、_allowed_read_only_tools、JSON 序列化、generate_validated_json。
        """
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
    """对观察数据生成稳定指纹，用于识别“没有新信息”的循环。

    参数：
    - data：工具返回的结构化数据，可为 None。

    返回：
    - str：排序 JSON 后的 SHA256 指纹。

    【被谁调用】：run_react_analysis。
    【调用了谁】：json.dumps、sha256。
    """
    raw = json.dumps(data or {}, ensure_ascii=False, sort_keys=True, default=str)
    return sha256(raw.encode("utf-8")).hexdigest()


def _deterministic_answer(
    observations: list[ReactObservation],
    *,
    stop_reason: str | None,
    plan_status: PlanStatus,
) -> ReactAnswer:
    """在无观察、mock 或 LLM 失败时生成确定性安全回答。

    参数：
    - observations：本次所有观察；
    - stop_reason：停止原因；
    - plan_status：计划最终状态。

    返回：
    - ReactAnswer：completed/partial/needs_clarification 回答和证据编号。

    【被谁调用】：_compose_answer、run_react_analysis。
    【调用了谁】：ReactAnswer、观察摘要拼接、证据去重。
    """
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
    """判断用户要求的证书/证据是否超出工具观察范围。

    参数：
    - message：用户消息；
    - observations：只读工具观察。

    返回：
    - bool：要求证书或证据但观察中没有对应信息时返回 True。

    【被谁调用】：_compose_answer。
    【调用了谁】：观察 data/summary、证据编号检查。
    """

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
    """合成 ReAct 最终回答，并对证据范围和模型异常做安全兜底。

    参数：
    - message：用户问题；
    - observations：工具观察；
    - stop_reason：停止原因；
    - plan_status：计划状态。

    返回：
    - ReactAnswer：LLM 回答或确定性降级回答。

    【被谁调用】：run_react_analysis。
    【调用了谁】：_deterministic_answer、_requires_evidence_refusal、get_default_llm_client、
    generate_validated_json、ReactAnswer.model_validate。
    """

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
    """执行有限 ReAct 只读分析主循环。

    参数：
    - state：包含 message/context/db/user/计数器/回调的图状态；
    - execute_tool_fn：工具执行函数；
    - validate_arguments_fn：参数校验函数。

    返回：
    - dict[str, Any]：answer、plan、plan_status、stop_reason、evidence_ids 和确认交接字段。

    【被谁调用】：graph run_react_node、ReAct 单元测试和评测。
    【调用了谁】：react_decider、execute_tool_fn、validate_arguments_fn、validate_plan、事件回调。
    """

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
        """把 ReAct 计划事件转发给图层的 on_plan_event 回调。

        参数：
        - event_type：事件类型；
        - payload：事件内容。

        返回：
        - None；若 state 提供 callable 回调则调用它。

        【被谁调用】：run_react_analysis 各执行阶段。
        【调用了谁】：state["on_plan_event"]。
        """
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

    # 主循环每一步都重新读取剩余预算；即使模型反复要求调用也不能突破上限。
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
        # ReAct 永远不执行写工具：只记录挂起步骤，交由 confirmations 流程生成确认令牌。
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
        # 工具名 + 排序后的参数必须唯一，重复调用直接停止，防止模型陷入循环。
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
        # 每次工具调用前复用统一参数校验器，确保工具白名单和参数边界一致。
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
            # 成功但返回完全相同数据说明没有进展，继续循环只会消耗预算和延迟。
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

    # 写步骤被拦截时计划进入 waiting_confirmation，而不是 completed。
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
    # 最终再用统一计划校验器检查工具和模式边界，防止 ReAct 生成非法步骤。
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
