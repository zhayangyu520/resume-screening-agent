from fastapi import APIRouter

from app.api.v1.routes import agent, candidates, files, health, jobs, tasks

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(jobs.router)
api_router.include_router(files.router)
api_router.include_router(tasks.router)
api_router.include_router(candidates.router)
api_router.include_router(agent.router)
