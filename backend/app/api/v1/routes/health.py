"""健康检查接口：用于容器探针和前端检查后端是否可用。

职责：健康检查接口：提供存活和就绪探针。
上游调用方：容器/前端/运维健康检查。
下游依赖：settings 和 FastAPI APIRouter。
"""

from datetime import UTC, datetime

from fastapi import APIRouter

from app.core.config import settings

router = APIRouter(prefix="/health", tags=["health"])


@router.get("/live")
def live() -> dict[str, str]:
    """存活探针：只判断后端进程是否可响应。

    参数：无。
    返回：
    - dict[str, str]。
    【被谁调用】：模块内部/入口调用
    【调用了谁】：get
    """
    return {"status": "ok", "service": "backend"}


@router.get("/ready")
def ready() -> dict[str, str]:
    """就绪探针：返回当前环境和 LLM 模式，供前端与容器检查。

    参数：无。
    【被谁调用】：模块内部/入口调用
    【调用了谁】：get, isoformat, now
    """
    return {
        "status": "ok",
        "environment": settings.environment,
        "llm_mode": settings.llm_mode,
        "time": datetime.now(UTC).isoformat(),
    }
