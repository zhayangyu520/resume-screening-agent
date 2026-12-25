"""管理员死信队列 API 测试：权限、查询、重投、丢弃和派发失败回滚。"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.session import get_db
from app.main import app
from app.models import Base
from app.models.audit import AuditEvent
from app.models.job import Job, JobVersion
from app.models.resume import ResumeBatch
from app.models.screening import ScreeningTask
from app.schemas.contracts import TaskStatus, UserRole
from app.services.auth import create_user
from app.services.dead_letters import record_dead_letter
from app.services.screening_tasks import TaskServiceError
from app.services.task_resilience import TaskFailure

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


def _create_and_login(client: TestClient, db_session, username: str, role: UserRole):
    user = create_user(db_session, username, PASSWORD, role)
    response = client.post("/api/v1/auth/login", json={"username": username, "password": PASSWORD})
    assert response.status_code == 200
    return user, {"Authorization": f"Bearer {response.json()['access_token']}"}


def _seed_task(db_session, created_by: int, *, code: str = "TASK-DLQ-001"):
    job = Job(job_code=f"JOB-{code}", title="死信测试岗位", created_by=created_by)
    db_session.add(job)
    db_session.flush()
    job_version = JobVersion(
        job_id=job.id,
        version_no=1,
        jd_raw="本科，熟悉 Java",
        rule_version="rules-v1",
        is_active=True,
        created_by=created_by,
    )
    batch = ResumeBatch(
        batch_code=f"BATCH-{code}",
        job_id=job.id,
        created_by=created_by,
        status="created",
    )
    db_session.add_all([job_version, batch])
    db_session.flush()
    task = ScreeningTask(
        task_code=code,
        job_version_id=job_version.id,
        resume_batch_id=batch.id,
        status=TaskStatus.RUNNING.value,
        progress=0.5,
        model_version="mock-model",
        prompt_version="resume-extract-v1",
        rule_version="rules-v1",
        weight_version="weights-v1",
        input_hash="a" * 64,
        idempotency_key=f"idem-{code}",
        max_retries=3,
        created_by=created_by,
    )
    db_session.add(task)
    db_session.commit()
    db_session.refresh(task)
    return task


def _seed_dead_letter(db_session, task: ScreeningTask, *, celery_id: str = "celery-dlq-1"):
    failure = TaskFailure(
        error_code="transient_error",
        message="筛选任务遇到临时基础设施故障。",
        retryable=True,
    )
    row, _ = record_dead_letter(
        db_session,
        task_id=task.id,
        task_name="screening.run_task",
        queue_name="screening",
        args=[task.id],
        kwargs={},
        exc=TimeoutError("database timeout"),
        failure=failure,
        retry_count=3,
        max_retries=3,
        celery_task_id=celery_id,
        trace_id="TRC-DLQ-API",
    )
    return row


def test_admin_dead_letter_list_detail_and_permissions(
    client: TestClient,
    db_session,
) -> None:
    recruiter, recruiter_headers = _create_and_login(
        client, db_session, "dlq_recruiter", UserRole.RECRUITER
    )
    _admin, admin_headers = _create_and_login(client, db_session, "dlq_admin", UserRole.ADMIN)
    task = _seed_task(db_session, recruiter.id)
    row = _seed_dead_letter(db_session, task)

    listed = client.get("/api/v1/admin/dead-letters", headers=admin_headers)
    assert listed.status_code == 200
    body = listed.json()
    assert body["total"] == 1
    assert body["items"][0]["dead_letter_id"] == f"DLQ-{row.id}"
    assert body["items"][0]["task_id"] == task.task_code
    assert body["items"][0]["status"] == "dead_lettered"
    assert body["items"][0]["error_code"] == "transient_error"
    assert body["items"][0]["args"] == [task.id]

    detail = client.get(f"/api/v1/admin/dead-letters/DLQ-{row.id}", headers=admin_headers)
    assert detail.status_code == 200
    assert detail.json()["trace_id"] == "TRC-DLQ-API"

    denied = client.get("/api/v1/admin/dead-letters", headers=recruiter_headers)
    assert denied.status_code == 403


def test_admin_requeues_dead_letter_and_records_audit(
    client: TestClient,
    db_session,
) -> None:
    recruiter, _ = _create_and_login(client, db_session, "requeue_recruiter", UserRole.RECRUITER)
    admin, admin_headers = _create_and_login(client, db_session, "requeue_admin", UserRole.ADMIN)
    task = _seed_task(db_session, recruiter.id, code="TASK-DLQ-REQUEUE")
    row = _seed_dead_letter(db_session, task, celery_id="celery-requeue-1")

    response = client.post(
        f"/api/v1/admin/dead-letters/DLQ-{row.id}/requeue",
        headers=admin_headers,
        json={"note": "数据库恢复后重投"},
    )
    assert response.status_code == 200
    assert response.json()["status"] == "requeued"
    assert response.json()["task_id"] == task.task_code
    db_session.refresh(task)
    db_session.refresh(row)
    assert task.status == TaskStatus.QUEUED.value
    assert task.retry_count == 0
    assert task.dead_lettered_at is None
    assert row.status == "requeued"
    assert row.handled_by_user_id == admin.id
    assert row.handling_note == "数据库恢复后重投"
    event = db_session.scalar(
        select(AuditEvent).where(AuditEvent.action == "screening_task.dead_letter_requeued")
    )
    assert event is not None
    assert event.detail_json["dead_letter_id"] == f"DLQ-{row.id}"

    repeated = client.post(
        f"/api/v1/admin/dead-letters/DLQ-{row.id}/requeue",
        headers=admin_headers,
    )
    assert repeated.status_code == 409


def test_requeue_dispatch_failure_restores_dead_letter_state(
    client: TestClient,
    db_session,
    monkeypatch,
) -> None:
    recruiter, _ = _create_and_login(client, db_session, "fail_recruiter", UserRole.RECRUITER)
    _admin, admin_headers = _create_and_login(client, db_session, "fail_admin", UserRole.ADMIN)
    task = _seed_task(db_session, recruiter.id, code="TASK-DLQ-DISPATCH")
    row = _seed_dead_letter(db_session, task, celery_id="celery-dispatch-1")

    def fail_dispatch(*args, **kwargs):
        raise TaskServiceError("任务派发失败", 503)

    monkeypatch.setattr("app.services.screening_tasks._dispatch_screening_task", fail_dispatch)
    response = client.post(
        f"/api/v1/admin/dead-letters/DLQ-{row.id}/requeue",
        headers=admin_headers,
    )
    assert response.status_code == 503
    db_session.refresh(task)
    db_session.refresh(row)
    assert row.status == "dead_lettered"
    assert row.handled_by_user_id is None
    assert task.status == TaskStatus.FAILED.value
    assert task.dead_lettered_at is not None
    event = db_session.scalar(
        select(AuditEvent).where(AuditEvent.action == "screening_task.dead_letter_requeue_failed")
    )
    assert event is not None


def test_admin_discards_dead_letter_without_changing_failed_task(
    client: TestClient,
    db_session,
) -> None:
    recruiter, _ = _create_and_login(client, db_session, "discard_recruiter", UserRole.RECRUITER)
    admin, admin_headers = _create_and_login(client, db_session, "discard_admin", UserRole.ADMIN)
    task = _seed_task(db_session, recruiter.id, code="TASK-DLQ-DISCARD")
    row = _seed_dead_letter(db_session, task, celery_id="celery-discard-1")

    response = client.post(
        f"/api/v1/admin/dead-letters/DLQ-{row.id}/discard",
        headers=admin_headers,
        json={"note": "确认无需继续重试"},
    )
    assert response.status_code == 200
    assert response.json()["status"] == "discarded"
    db_session.refresh(task)
    db_session.refresh(row)
    assert row.status == "discarded"
    assert row.handled_by_user_id == admin.id
    assert task.status == TaskStatus.FAILED.value
    event = db_session.scalar(
        select(AuditEvent).where(AuditEvent.action == "screening_task.dead_letter_discarded")
    )
    assert event is not None
    repeat = client.post(
        f"/api/v1/admin/dead-letters/DLQ-{row.id}/discard",
        headers=admin_headers,
    )
    assert repeat.status_code == 409