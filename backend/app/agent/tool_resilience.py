"""Agent 工具错误分型与重试判定：只对只读工具的瞬态故障允许有限自动重试。

职责：
- 判断错误码/工具结果是否属于可重试的瞬态故障；
- 把异常分类为 transient_error、invalid_arguments 或 internal_error；
- 把参数校验、权限和预算拦截转换为稳定错误码；
- 只读工具由上层决定是否重试一次，写操作绝不自动重试。

上游调用方：app.agent.executors、graph 和工具容错测试。
下游依赖：SQLAlchemy 异常类型、ToolResult、ToolStatus。
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.exc import (
    DBAPIError,
    OperationalError,
)
from sqlalchemy.exc import TimeoutError as SQLAlchemyTimeoutError

from app.schemas.contracts import ToolResult, ToolStatus

# 只有这些明确可恢复的基础设施/限流错误允许只读工具自动重试一次。
TRANSIENT_ERROR_CODES = frozenset(
    {"transient_error", "timeout", "rate_limited", "service_unavailable"}
)


@dataclass(frozen=True)
class ToolFailure:
    """一次工具异常的安全分类结果。

    职责：同时保存稳定 error_code、用户安全 message 和 retryable 标记；
    不可变对象避免调用方修改分类结果。
    上游调用方：classify_tool_exception。
    下游依赖：无，纯数据对象。
    """

    error_code: str
    message: str
    retryable: bool


def is_retryable_error_code(error_code: str | None) -> bool:
    """判断错误码是否属于瞬态故障集合。

    参数：
    - error_code：工具错误码，可为空。

    返回：
    - bool：属于 timeout/transient/rate_limited/service_unavailable 时返回 True。

    【被谁调用】：is_retryable_result。
    【调用了谁】：TRANSIENT_ERROR_CODES。
    """

    return bool(error_code and error_code in TRANSIENT_ERROR_CODES)


def is_retryable_result(result: ToolResult) -> bool:
    """判断一个 ToolResult 是否满足只读重试条件。

    参数：
    - result：工具执行结果。

    返回：
    - bool：状态为 FAILED 且错误码属于瞬态故障时返回 True。

    【被谁调用】：executors 的只读工具重试循环。
    【调用了谁】：ToolStatus、is_retryable_error_code。
    """

    return result.status == ToolStatus.FAILED and is_retryable_error_code(result.error_code)


def classify_tool_exception(exc: Exception) -> ToolFailure:
    """把原始异常转换为可重试或不可重试的 ToolFailure。

    参数：
    - exc：工具执行捕获到的异常对象。

    返回：
    - ToolFailure：安全错误码、提示和 retryable 标记。

    【被谁调用】：error_boundary.error_info_from_exception、工具容错测试。
    【调用了谁】：isinstance、DBAPIError.connection_invalidated。
    """

    if isinstance(
        exc,
        (TimeoutError, ConnectionError, OperationalError, SQLAlchemyTimeoutError),
    ):
        return ToolFailure(
            error_code="transient_error",
            message="工具执行遇到临时故障，请稍后重试。",
            retryable=True,
        )
    # DBAPIError 范围很宽，只有连接失效才是瞬态；SQL 语法/约束错误重试也不会成功。
    if isinstance(exc, DBAPIError) and bool(getattr(exc, "connection_invalidated", False)):
        return ToolFailure(
            error_code="transient_error",
            message="工具执行遇到临时故障，请稍后重试。",
            retryable=True,
        )
    # 参数错误属于确定性失败，应让上层提示用户修正，而不是自动重试。
    if isinstance(exc, ValueError):
        return ToolFailure(
            error_code="invalid_arguments",
            message="工具参数无效，请检查输入后重试。",
            retryable=False,
        )
    return ToolFailure(
        error_code="internal_error",
        message="工具执行失败，已安全停止，请稍后重试。",
        retryable=False,
    )


def validation_error_code(message: str) -> str:
    """根据校验/权限/预算错误消息生成稳定错误码。

    参数：
    - message：校验器返回的中文错误消息。

    返回：
    - str：permission_denied、budget_exceeded、invalid_arguments 或 validation_error。

    【被谁调用】：工具参数校验和预算拦截流程。
    【调用了谁】：字符串包含判断。
    """

    # 通过中文错误消息的特征提取稳定错误码，避免把校验器长文本直接暴露给模型。
    if "无权" in message:
        return "permission_denied"
    if "上限" in message or "次数超过" in message:
        return "budget_exceeded"
    if "缺少" in message or "参数" in message:
        return "invalid_arguments"
    return "validation_error"
