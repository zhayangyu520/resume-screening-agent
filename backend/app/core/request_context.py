"""请求上下文：保存当前 HTTP 请求的 request_id，供审计和日志关联。"""

from contextvars import ContextVar, Token

_request_id: ContextVar[str] = ContextVar("request_id", default="")


def set_request_id(request_id: str) -> Token[str]:
    """设置当前异步请求上下文中的 request_id。"""

    return _request_id.set(request_id)


def reset_request_id(token: Token[str]) -> None:
    """恢复进入中间件之前的上下文，避免请求之间串值。"""

    _request_id.reset(token)


def get_request_id() -> str | None:
    """获取当前请求 ID；不在 HTTP 请求内时返回 None。"""

    return _request_id.get() or None
