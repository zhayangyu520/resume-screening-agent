from datetime import UTC, datetime

from fastapi import APIRouter

from app.core.config import settings

router = APIRouter(prefix="/health", tags=["health"])


@router.get("/live")
def live() -> dict[str, str]:
    return {"status": "ok", "service": "backend"}


@router.get("/ready")
def ready() -> dict[str, str]:
    return {
        "status": "ok",
        "environment": settings.environment,
        "llm_mode": settings.llm_mode,
        "time": datetime.now(UTC).isoformat(),
    }
