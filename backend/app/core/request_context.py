"""请求上下文：保存当前 HTTP/Worker 上下文的 trace_id 和兼容 request_id。

职责：为跨服务日志、审计、Celery headers 和 SSE 提供统一追踪标识，并用 ContextVar 隔离并发请求。
上游调用方：FastAPI 中间件、worker、审计、Agent、工具和错误边界。
下游依赖：contextvars.ContextVar、uuid4。
"""

from __future__ import annotations

from contextvars import ContextVar, Token
from uuid import uuid4

# request_id 作为兼容字段继续保留；新代码统一读取 trace_id。
# ContextVar 按请求/协程隔离，避免并发请求之间共享 trace_id 导致日志串线。
_request_id: ContextVar[str] = ContextVar("request_id", default="")
_trace_id: ContextVar[str] = ContextVar("trace_id", default="")


def new_trace_id() -> str:
    """生成统一业务 trace_id：TRC-16 位大写十六进制。

    参数：无。
    返回：str。
    【被谁调用】：请求入口和后台任务缺少 trace_id 时。【调用了谁】：uuid4().hex。
    """

    return f"TRC-{uuid4().hex[:16].upper()}"


def set_trace_id(trace_id: str) -> Token[str]:
    """设置当前上下文 trace_id 并返回 reset token。

    参数：- trace_id：追踪编号。
    返回：Token[str]：用于 reset 的上下文令牌。
    【被谁调用】：FastAPI 中间件、worker 启动。【调用了谁】：ContextVar.set。
    """

    return _trace_id.set(trace_id)


def reset_trace_id(token: Token[str]) -> None:
    """恢复之前上下文 trace_id，防止并发或嵌套请求串值。

    参数：- token：set_trace_id 返回的令牌。
    返回：None。
    【被谁调用】：中间件/worker finally。【调用了谁】：ContextVar.reset。
    """

    _trace_id.reset(token)


def get_trace_id() -> str | None:
    """读取当前 trace_id，缺失时兼容读取 request_id。

    参数：无。
    返回：str | None：当前追踪编号。
    【被谁调用】：日志、审计、错误边界、Agent 和 Worker。【调用了谁】：ContextVar.get。
    """

    # trace_id 是统一字段；request_id 仅作为旧调用点兼容回退。
    return _trace_id.get() or _request_id.get() or None


def set_request_id(request_id: str) -> Token[str]:
    """设置兼容 request_id 上下文并返回 reset token。

    参数：- request_id：请求编号。
    返回：Token[str]。
    【被谁调用】：旧中间件/Worker 兼容入口。【调用了谁】：ContextVar.set。
    """

    return _request_id.set(request_id)


def reset_request_id(token: Token[str]) -> None:
    """恢复之前 request_id 上下文。

    参数：- token：set_request_id 返回的令牌。
    返回：None。
    【被谁调用】：中间件/worker finally。【调用了谁】：ContextVar.reset。
    """

    _request_id.reset(token)


def get_request_id() -> str | None:
    """读取当前 request_id，缺失时兼容读取 trace_id。

    参数：无。
    返回：str | None。
    【被谁调用】：旧日志、审计和静态调用点。【调用了谁】：ContextVar.get。
    """

    return _request_id.get() or _trace_id.get() or None
