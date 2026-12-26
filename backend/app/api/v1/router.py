"""API v1 总路由：聚合健康检查、岗位、文件、任务、候选人和 Agent 路由。

职责：API v1 路由聚合入口：挂载认证、用户、任务、复核、审计和 Agent 路由。
上游调用方：main.FastAPI 应用。
下游依赖：各 v1 路由模块。
"""

from fastapi import APIRouter

from app.api.v1.routes import (
    agent,
    audit,
    auth,
    candidates,
    dead_letters,
    files,
    health,
    jobs,
    resume_batches,
    reviews,
    tasks,
    users,
)

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(users.router)
api_router.include_router(audit.router)
api_router.include_router(dead_letters.router)
api_router.include_router(jobs.router)
api_router.include_router(files.router)
api_router.include_router(resume_batches.router)
api_router.include_router(tasks.router)
api_router.include_router(candidates.router)
api_router.include_router(reviews.router)
api_router.include_router(agent.router)
