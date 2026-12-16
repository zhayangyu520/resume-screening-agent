"""请求上下文：保存当前 HTTP/任务上下文的 trace_id 和 request_id，供审计与日志关联。"""

from __future__ import annotations

from contextvars import ContextVar, Token
from uuid import uuid4

# request_id 作为兼容字段继续保留；新代码统一读取 trace_id。
_request_id: ContextVar[str] = ContextVar("request_id", default="")
_trace_id: ContextVar[str] = ContextVar("trace_id", default="")


def new_trace_id() -> str:
    """生成统一业务 trace_id：TRC-16位大写十六进制。"""

    return f"TRC-{uuid4().hex[:16].upper()}"


def set_trace_id(trace_id: str) -> Token[str]:
    """设置当前上下文 trace_id，并返回用于 reset 的 token。"""

    return _trace_id.set(trace_id)


def reset_trace_id(token: Token[str]) -> None:
    """恢复进入当前上下文之前的 trace_id，避免并发/嵌套串值。"""

    _trace_id.reset(token)


def get_trace_id() -> str | None:
    """获取当前 trace_id；不在请求/任务上下文时返回 None。"""

    return _trace_id.get() or _request_id.get() or None


def set_request_id(request_id: str) -> Token[str]:
    """设置兼容的 request_id 上下文。"""

    return _request_id.set(request_id)


def reset_request_id(token: Token[str]) -> None:
    """恢复进入当前上下文之前的 request_id，避免请求之间串值。"""

    _request_id.reset(token)


def get_request_id() -> str | None:
    """获取当前 request_id；不在请求上下文时返回 None。"""

    return _request_id.get() or _trace_id.get() or None
