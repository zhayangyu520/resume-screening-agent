"""Agent 统一错误安全边界：内部异常不直接暴露给 LLM 或用户。

职责：
- 把稳定错误码映射为面向用户的中文提示；
- 把 ToolFailure 或原始异常转换为 AgentErrorInfo；
- 统一补齐 step_id 和 trace_id，供前端轨迹和排障使用；
- 默认提示明确“当前没有修改任何数据”，避免用户误判副作用。

上游调用方：executors、graph、工具和计划执行失败处理。
下游依赖：tool_resilience、request_context、AgentErrorInfo。
"""

from __future__ import annotations

from app.agent.tool_resilience import classify_tool_exception
from app.core.request_context import get_trace_id
from app.schemas.agent_plan import AgentErrorInfo

# 所有用户可见错误都走固定安全文案，不直接把 str(exc)、SQL 或堆栈返回给前端。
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
    """把错误码转换为用户可读的脱敏提示。

    参数：
    - error_code：稳定错误码，可为空。

    返回：
    - str：映射后的中文提示；未知错误返回通用安全提示。

    【被谁调用】：error_info_from_failure、error_info_from_exception。
    【调用了谁】：ERROR_USER_MESSAGES。
    """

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
    """由已知错误码构造 AgentErrorInfo。

    参数：
    - error_code：稳定错误码；
    - retryable：是否可重试；
    - step_id：可选计划步骤编号；
    - trace_id：可选追踪编号，未传时读取上下文。

    返回：
    - AgentErrorInfo：包含用户提示、重试标记、步骤和 trace_id。

    【被谁调用】：executors、graph 的已知错误分支。
    【调用了谁】：user_message_for_error_code、get_trace_id、AgentErrorInfo。
    """

    # 已知错误码只需要补安全提示、重试性和追踪上下文。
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
    """由原始异常构造安全 AgentErrorInfo。

    参数：
    - exc：捕获到的原始异常；
    - step_id：可选计划步骤编号；
    - trace_id：可选追踪编号。

    返回：
    - AgentErrorInfo：错误码、脱敏提示、可重试标记和追踪信息。

    【被谁调用】：executors、graph 的异常兜底分支。
    【调用了谁】：classify_tool_exception、user_message_for_error_code、get_trace_id。
    """

    # 原始异常先分型，再用安全错误码映射用户提示，异常全文不会进入响应。
    failure = classify_tool_exception(exc)
    return AgentErrorInfo(
        error_code=failure.error_code,
        user_message=user_message_for_error_code(failure.error_code),
        retryable=failure.retryable,
        step_id=step_id,
        trace_id=trace_id or get_trace_id(),
    )
