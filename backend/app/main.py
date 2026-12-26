"""FastAPI 应用入口：负责 CORS、生命周期初始化、MinIO bucket 创建和统一路由挂载。

职责：FastAPI 应用入口：生命周期、CORS、trace 中间件、路由挂载和根信息。
上游调用方：uvicorn/gunicorn 启动和所有 API 客户端。
下游依赖：FastAPI、路由、MinIO、LLM gateway、request_context。
"""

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
    """执行 lifespan 相关逻辑。

    参数：
    - _（FastAPI）：_ 参数。
    返回：
    - None/业务返回值。
    【被谁调用】：模块内部/入口调用
    【调用了谁】：ensure_bucket, warm_default_llm_client, build_default_llm_router
    """
    # 先确保 MinIO bucket 存在，再预热 LLM 客户端，让服务启动后第一批请求即可用。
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
    """优先取 X-Trace-ID，兼容 X-Request-ID；非法或空值自动生成。

    参数：
    - request（Request）：request 参数。
    返回：
    - str。
    【被谁调用】：main.py:trace_id_middleware
    【调用了谁】：strip, new_trace_id, get, all, len, isalnum
    """

    raw = request.headers.get("X-Trace-ID") or request.headers.get("X-Request-ID") or ""
    candidate = raw.strip()
    # 只接受长度受限且字符安全的客户端 trace_id，拒绝换行/注入类值，否则自动生成。
    if (
        candidate
        and len(candidate) <= 64
        and all(char.isalnum() or char in "-_." for char in candidate)
    ):
        return candidate
    return new_trace_id()


@app.middleware("http")
async def trace_id_middleware(request: Request, call_next):
    """执行 trace_id_middleware 相关逻辑。

    参数：
    - request（Request）：request 参数。
    - call_next（Any）：call_next 参数。
    返回：
    - None/业务返回值。
    【被谁调用】：模块内部/入口调用
    【调用了谁】：
    middleware, perf_counter, _resolve_trace_id, set_trace_id, set_request_id, max, reset_reques
    t_id, reset_trace_id, call_next
    """
    started_at = perf_counter()
    trace_id = _resolve_trace_id(request)
    trace_token = set_trace_id(trace_id)
    request_token = set_request_id(trace_id)
    # 请求处理完后把 trace/request id 和时间回写到响应头，方便前端排障和日志对齐。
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
    """返回应用名称、API 文档和健康检查地址。

    参数：无。
    【被谁调用】：模块内部/入口调用
    【调用了谁】：get
    """
    return {
        "name": settings.app_name,
        "docs": "/docs",
        "health": f"{settings.api_v1_prefix}/health/live",
    }
