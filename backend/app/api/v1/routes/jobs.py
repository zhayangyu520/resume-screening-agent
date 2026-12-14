"""岗位接口：当前提供内存 mock 岗位的查询和创建，后续接入 MySQL。"""

from datetime import UTC, datetime
from uuid import uuid4

from fastapi import APIRouter, status

from app.mock_data import SAMPLE_JD
from app.schemas.contracts import JobCreate, JobDetail, JobSummary

router = APIRouter(prefix="/jobs", tags=["jobs"])

_JOBS: list[JobDetail] = [
    JobDetail(
        job_id="JOB-001",
        title="Java 后端开发工程师",
        latest_version=1,
        created_by="demo-recruiter",
        updated_at=datetime(2026, 12, 14, tzinfo=UTC),
        parsed_jd=SAMPLE_JD,
    )
]


@router.get("", response_model=list[JobSummary])
def list_jobs() -> list[JobSummary]:
    """返回当前内存 mock 岗位列表。"""
    return [
        JobSummary(
            job_id=job.job_id,
            title=job.title,
            latest_version=job.latest_version,
            created_by=job.created_by,
            updated_at=job.updated_at,
        )
        for job in _JOBS
    ]


@router.post("", response_model=JobDetail, status_code=status.HTTP_201_CREATED)
def create_job(payload: JobCreate) -> JobDetail:
    """根据请求创建一个岗位骨架；真实 JD 解析将在后续服务中接入。"""
    job = JobDetail(
        job_id=f"JOB-{uuid4().hex[:8].upper()}",
        title=payload.title,
        latest_version=1,
        created_by="demo-recruiter",
        updated_at=datetime.now(UTC),
        parsed_jd=None,
    )
    _JOBS.append(job)
    return job


@router.get("/{job_id}", response_model=JobDetail)
def get_job(job_id: str) -> JobDetail:
    """按岗位编号查询岗位详情，不存在时返回 404。"""
    for job in _JOBS:
        if job.job_id == job_id:
            return job
    from fastapi import HTTPException

    raise HTTPException(status_code=404, detail="Job not found")
