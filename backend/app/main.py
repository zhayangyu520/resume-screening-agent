"""FastAPI 应用入口：负责 CORS、生命周期初始化、MinIO bucket 创建和统一路由挂载。"""

from contextlib import asynccontextmanager
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.router import api_router
from app.core.config import settings
from app.core.request_context import reset_request_id, set_request_id
from app.core.storage import ensure_bucket


@asynccontextmanager
async def lifespan(_: FastAPI):
    ensure_bucket()
    yield


app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    description="Agent-based resume screening and recruiting assistant API",
    lifespan=lifespan,
)


def _new_request_id() -> str:
    return f"REQ-{uuid4().hex[:12].upper()}"


@app.middleware("http")
async def request_id_middleware(request: Request, call_next):
    request_id = request.headers.get("X-Request-ID") or _new_request_id()
    token = set_request_id(request_id)
    try:
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        return response
    finally:
        reset_request_id(token)


app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router, prefix=settings.api_v1_prefix)


@app.get("/")
def root() -> dict[str, str]:
    """返回应用名称、API 文档和健康检查地址。"""
    return {
        "name": settings.app_name,
        "docs": "/docs",
        "health": f"{settings.api_v1_prefix}/health/live",
    }
