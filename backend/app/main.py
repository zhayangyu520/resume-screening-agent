"""FastAPI 应用入口：负责 CORS、生命周期初始化、MinIO bucket 创建和统一路由挂载。"""

from contextlib import asynccontextmanager
from time import perf_counter

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from app.agent.intent_router import build_default_llm_router
from app.api.v1.router import api_router
from app.core.config import settings
from app.core.request_context import (
    new_trace_id,
    reset_request_id,
    reset_trace_id,
    set_request_id,
    set_trace_id,
)
from app.core.storage import ensure_bucket
from app.services.llm_gateway import warm_default_llm_client


@asynccontextmanager
async def lifespan(_: FastAPI):
    ensure_bucket()
    warm_default_llm_client()
    build_default_llm_router(settings)
    yield


app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    description="Agent-based resume screening and recruiting assistant API",
    lifespan=lifespan,
)


def _resolve_trace_id(request: Request) -> str:
    """优先取 X-Trace-ID，兼容 X-Request-ID；非法或空值自动生成。"""

    raw = request.headers.get("X-Trace-ID") or request.headers.get("X-Request-ID") or ""
    candidate = raw.strip()
    if (
        candidate
        and len(candidate) <= 64
        and all(char.isalnum() or char in "-_." for char in candidate)
    ):
        return candidate
    return new_trace_id()


@app.middleware("http")
async def trace_id_middleware(request: Request, call_next):
    started_at = perf_counter()
    trace_id = _resolve_trace_id(request)
    trace_token = set_trace_id(trace_id)
    request_token = set_request_id(trace_id)
    try:
        response = await call_next(request)
        elapsed_ms = max(0.0, (perf_counter() - started_at) * 1000)
        response.headers["X-Process-Time-Ms"] = f"{elapsed_ms:.2f}"
        response.headers["X-Trace-ID"] = trace_id
        response.headers["X-Request-ID"] = trace_id
        return response
    finally:
        reset_request_id(request_token)
        reset_trace_id(trace_token)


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
