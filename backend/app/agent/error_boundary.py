"""Agent 统一错误安全边界：内部异常不直接暴露给 LLM 或用户。"""

from __future__ import annotations

from app.agent.tool_resilience import classify_tool_exception
from app.core.request_context import get_trace_id
from app.schemas.agent_plan import AgentErrorInfo

ERROR_USER_MESSAGES: dict[str, str] = {
    "transient_error": "查询服务暂时不稳定，请稍后重试。",
    "timeout": "查询服务暂时超时，请稍后重试。",
    "rate_limited": "当前请求较多，请稍后重试。",
    "service_unavailable": "查询服务暂时不可用，请稍后重试。",
    "invalid_arguments": "请求参数不正确，请补充或修正后重试。",
    "permission_denied": "当前账号没有权限执行该操作。",
    "budget_exceeded": "本次查询步骤过多，已停止，请缩小问题范围。",
    "duplicate_step": "计划包含重复的只读步骤，已停止执行。",
    "internal_error": "工具暂时无法完成，已安全停止；当前没有修改任何数据。",
    "validation_error": "本次请求未通过校验，请检查输入后重试。",
    "not_found": "没有找到对应的业务对象。",
    "confirmation_unavailable": "该操作暂时无法进入人工确认流程，当前没有修改任何数据。",
}


def user_message_for_error_code(error_code: str | None) -> str:
    """把稳定错误码转换为面向用户的脱敏提示。"""

    if error_code and error_code in ERROR_USER_MESSAGES:
        return ERROR_USER_MESSAGES[error_code]
    return "工具暂时无法完成，已安全停止；当前没有修改任何数据。"


def error_info_from_failure(
    error_code: str,
    *,
    retryable: bool = False,
    step_id: str | None = None,
    trace_id: str | None = None,
) -> AgentErrorInfo:
    """把已知错误码转换为安全错误结构。"""

    return AgentErrorInfo(
        error_code=error_code,
        user_message=user_message_for_error_code(error_code),
        retryable=retryable,
        step_id=step_id,
        trace_id=trace_id or get_trace_id(),
    )


def error_info_from_exception(
    exc: Exception,
    *,
    step_id: str | None = None,
    trace_id: str | None = None,
) -> AgentErrorInfo:
    """把底层异常转换为可安全返回的错误结构。"""

    failure = classify_tool_exception(exc)
    return AgentErrorInfo(
        error_code=failure.error_code,
        user_message=user_message_for_error_code(failure.error_code),
        retryable=failure.retryable,
        step_id=step_id,
        trace_id=trace_id or get_trace_id(),
    )
