"""岗位、JD 版本、筛选任务持久化和幂等测试。"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import settings
from app.db.session import get_db
from app.main import app
from app.models import Base
from app.models.job import Job, JobVersion
from app.models.screening import ScreeningTask
from app.schemas.contracts import UserRole
from app.services.auth import create_user

PASSWORD = "StrongPass123"


@pytest.fixture()
def db_session():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    session = TestingSession()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(engine)
        engine.dispose()


@pytest.fixture()
def client(db_session):
    def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    test_client = TestClient(app)
    try:
        yield test_client
    finally:
        app.dependency_overrides.clear()


def _login(client: TestClient, username: str) -> dict[str, str]:
    response = client.post("/api/v1/auth/login", json={"username": username, "password": PASSWORD})
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


@pytest.fixture()
def recruiter_headers(client: TestClient, db_session) -> dict[str, str]:
    create_user(db_session, "recruiter_wp", PASSWORD, UserRole.RECRUITER)
    return _login(client, "recruiter_wp")


@pytest.fixture()
def reviewer_headers(client: TestClient, db_session) -> dict[str, str]:
    create_user(db_session, "reviewer_wp", PASSWORD, UserRole.REVIEWER)
    return _login(client, "reviewer_wp")


def _create_job(client: TestClient, headers: dict[str, str]) -> dict:
    response = client.post(
        "/api/v1/jobs",
        headers=headers,
        json={"title": "Java 后端工程师", "jd_raw": "本科，3 年经验，熟悉 Java"},
    )
    assert response.status_code == 201
    return response.json()


def test_create_job_and_versions(client: TestClient, db_session, recruiter_headers) -> None:
    job = _create_job(client, recruiter_headers)
    job_code = job["job_id"]
    assert job_code.startswith("JOB-")
    assert job["latest_version"] == 1

    second = client.post(
        f"/api/v1/jobs/{job_code}/versions",
        headers=recruiter_headers,
        json={"jd_raw": "硕士，5 年经验，熟悉 Java 和 MySQL"},
    )
    assert second.status_code == 201
    assert second.json()["version_no"] == 2
    assert second.json()["is_active"] is True

    versions = client.get(f"/api/v1/jobs/{job_code}/versions", headers=recruiter_headers)
    assert versions.status_code == 200
    assert len(versions.json()) == 2
    assert {item["version_no"]: item["is_active"] for item in versions.json()} == {
        1: False,
        2: True,
    }
    assert len(list(db_session.scalars(select(Job)))) == 1
    assert len(list(db_session.scalars(select(JobVersion)))) == 2


def test_job_permissions(client: TestClient, recruiter_headers, reviewer_headers) -> None:
    assert client.get("/api/v1/jobs").status_code == 401
    assert client.get("/api/v1/jobs", headers=reviewer_headers).status_code == 200
    denied = client.post(
        "/api/v1/jobs",
        headers=reviewer_headers,
        json={"title": "无权限岗位", "jd_raw": "测试"},
    )
    assert denied.status_code == 403


def test_task_creation_snapshot_and_idempotency(
    client: TestClient, db_session, recruiter_headers
) -> None:
    job = _create_job(client, recruiter_headers)
    batch = client.post("/api/v1/resume-batches", headers=recruiter_headers, json={})
    assert batch.status_code == 201
    batch_code = batch.json()["batch_code"]
    payload = {
        "job_code": job["job_id"],
        "job_version_no": 1,
        "batch_code": batch_code,
        "weight_profile_id": "weights-v1",
        "idempotency_key": "idem-task-create-0001",
    }
    first = client.post("/api/v1/screening-tasks", headers=recruiter_headers, json=payload)
    assert first.status_code == 202
    body = first.json()
    assert body["status"] == "queued"
    assert body["task_id"].startswith("TASK-")
    assert body["snapshot"]["job_version_id"] == f"{job['job_id']}:v1"
    assert body["snapshot"]["resume_batch_id"] == batch_code
    assert body["snapshot"]["model_version"] == settings.llm_model
    assert body["snapshot"]["prompt_version"] == "resume-extract-v1"
    assert body["snapshot"]["weight_version"] == "weights-v1"

    duplicate = client.post("/api/v1/screening-tasks", headers=recruiter_headers, json=payload)
    assert duplicate.status_code == 202
    assert duplicate.json()["task_id"] == body["task_id"]
    assert len(list(db_session.scalars(select(ScreeningTask)))) == 1

    fetched = client.get(f"/api/v1/screening-tasks/{body['task_id']}", headers=recruiter_headers)
    assert fetched.status_code == 200
    assert fetched.json()["task_id"] == body["task_id"]
    assert fetched.json()["job_code"] == job["job_id"]
    assert fetched.json()["job_title"] == job["title"]
    assert fetched.json()["job_version_no"] == 1

    results = client.get(
        f"/api/v1/screening-tasks/{body['task_id']}/results", headers=recruiter_headers
    )
    assert results.status_code == 200
    assert results.json()["total"] == 0
    assert results.json()["items"] == []


def test_task_rejects_missing_version_or_batch(client: TestClient, recruiter_headers) -> None:
    job = _create_job(client, recruiter_headers)
    missing_version = client.post(
        "/api/v1/screening-tasks",
        headers=recruiter_headers,
        json={
            "job_code": job["job_id"],
            "job_version_no": 99,
            "batch_code": "BATCH-NOT-EXIST",
            "weight_profile_id": "weights-v1",
            "idempotency_key": "idem-task-invalid-001",
        },
    )
    assert missing_version.status_code == 404


def test_list_tasks_returns_real_snapshot_summary(client: TestClient, recruiter_headers) -> None:
    """任务列表接口应返回真实任务、岗位版本、批次和结果数量。"""

    job = _create_job(client, recruiter_headers)
    batch = client.post("/api/v1/resume-batches", headers=recruiter_headers, json={})
    assert batch.status_code == 201
    created = client.post(
        "/api/v1/screening-tasks",
        headers=recruiter_headers,
        json={
            "job_code": job["job_id"],
            "job_version_no": 1,
            "batch_code": batch.json()["batch_code"],
            "weight_profile_id": "weights-v1",
            "idempotency_key": "idem-task-list-0001",
        },
    )
    assert created.status_code == 202
    response = client.get("/api/v1/screening-tasks", headers=recruiter_headers)
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 1
    assert body["items"][0]["task_id"] == created.json()["task_id"]
    assert body["items"][0]["job_code"] == job["job_id"]
    assert body["items"][0]["job_version_no"] == 1
    assert body["items"][0]["batch_code"] == batch.json()["batch_code"]
    assert body["items"][0]["result_count"] == 0


def test_cancel_task_endpoint_and_retry_state_guard(client: TestClient, recruiter_headers) -> None:
    """取消接口对排队任务生效，非失败任务不能触发失败重试。"""

    job = _create_job(client, recruiter_headers)
    batch = client.post("/api/v1/resume-batches", headers=recruiter_headers, json={})
    created = client.post(
        "/api/v1/screening-tasks",
        headers=recruiter_headers,
        json={
            "job_code": job["job_id"],
            "job_version_no": 1,
            "batch_code": batch.json()["batch_code"],
            "weight_profile_id": "weights-v1",
            "idempotency_key": "idem-task-cancel-0001",
        },
    )
    assert created.status_code == 202
    task_id = created.json()["task_id"]

    retry_guard = client.post(
        f"/api/v1/screening-tasks/{task_id}/retry-failed",
        headers=recruiter_headers,
    )
    assert retry_guard.status_code == 409

    cancelled = client.post(
        f"/api/v1/screening-tasks/{task_id}/cancel",
        headers=recruiter_headers,
    )
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"
    again = client.post(
        f"/api/v1/screening-tasks/{task_id}/cancel",
        headers=recruiter_headers,
    )
    assert again.status_code == 200
    assert again.json()["status"] == "cancelled"
