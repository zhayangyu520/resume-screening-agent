"""健康检查接口：用于容器探针和前端检查后端是否可用。"""

from datetime import UTC, datetime

from fastapi import APIRouter

from app.core.config import settings

router = APIRouter(prefix="/health", tags=["health"])


@router.get("/live")
def live() -> dict[str, str]:
    """存活探针：只判断后端进程是否可响应。"""
    return {"status": "ok", "service": "backend"}


@router.get("/ready")
def ready() -> dict[str, str]:
    """就绪探针：返回当前环境和 LLM 模式，供前端与容器检查。"""
    return {
        "status": "ok",
        "environment": settings.environment,
        "llm_mode": settings.llm_mode,
        "time": datetime.now(UTC).isoformat(),
    }
