"""Agent 工具错误分型与重试判定：只对只读工具的瞬态故障允许一次自动重试。"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.exc import (
    DBAPIError,
    OperationalError,
)
from sqlalchemy.exc import TimeoutError as SQLAlchemyTimeoutError

from app.schemas.contracts import ToolResult, ToolStatus

TRANSIENT_ERROR_CODES = frozenset(
    {"transient_error", "timeout", "rate_limited", "service_unavailable"}
)


@dataclass(frozen=True)
class ToolFailure:
    """工具异常或失败结果的统一分型。"""

    error_code: str
    message: str
    retryable: bool


def is_retryable_error_code(error_code: str | None) -> bool:
    """判断错误码是否属于可自动重试的瞬态故障。"""

    return bool(error_code and error_code in TRANSIENT_ERROR_CODES)


def is_retryable_result(result: ToolResult) -> bool:
    """只有失败且带瞬态错误码的只读结果才允许进入重试判断。"""

    return result.status == ToolStatus.FAILED and is_retryable_error_code(result.error_code)


def classify_tool_exception(exc: Exception) -> ToolFailure:
    """把异常分为瞬态、参数错误和未知内部错误，决定是否允许自动重试。"""

    if isinstance(
        exc,
        (TimeoutError, ConnectionError, OperationalError, SQLAlchemyTimeoutError),
    ):
        return ToolFailure(
            error_code="transient_error",
            message="工具执行遇到临时故障，请稍后重试。",
            retryable=True,
        )
    if isinstance(exc, DBAPIError) and bool(getattr(exc, "connection_invalidated", False)):
        return ToolFailure(
            error_code="transient_error",
            message="工具执行遇到临时故障，请稍后重试。",
            retryable=True,
        )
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
    """为参数校验、权限和预算拦截生成稳定的错误码。"""

    if "无权" in message:
        return "permission_denied"
    if "上限" in message or "次数超过" in message:
        return "budget_exceeded"
    if "缺少" in message or "参数" in message:
        return "invalid_arguments"
    return "validation_error"