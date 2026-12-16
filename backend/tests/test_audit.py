"""审计请求 ID、关键操作落库和查询权限测试。"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.session import get_db
from app.main import app
from app.models import AuditEvent, Base
from app.schemas.contracts import UserRole
from app.services.auth import create_user

PASSWORD = "StrongPass123"
PDF_BYTES = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n%%EOF\n"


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
    return user, {"Authorization": f"Bearer {response.json()['access_token']}"}, response


def test_login_audit_and_request_id(client: TestClient, db_session) -> None:
    user, _, response = _create_and_login(client, db_session, "audit_recruiter", UserRole.RECRUITER)
    trace_id = response.headers.get("x-trace-id")
    request_id = response.headers.get("x-request-id")
    assert trace_id is not None
    assert trace_id.startswith("TRC-")
    assert request_id == trace_id

    events = list(
        db_session.scalars(
            select(AuditEvent).where(
                AuditEvent.actor_id == user.id,
                AuditEvent.action == "auth.login_success",
            )
        )
    )
    assert len(events) == 1
    assert events[0].request_id == trace_id
    assert events[0].detail_json["trace_id"] == trace_id

    failed = client.post(
        "/api/v1/auth/login",
        json={"username": "audit_recruiter", "password": "WrongPassword"},
    )
    assert failed.status_code == 401
    failed_event = db_session.scalar(
        select(AuditEvent).where(AuditEvent.action == "auth.login_failed")
    )
    assert failed_event is not None
    assert failed_event.actor_id is None


def test_audit_logs_cover_key_business_actions(client: TestClient, db_session, monkeypatch) -> None:
    recruiter, recruiter_headers, _ = _create_and_login(
        client, db_session, "audit_rec", UserRole.RECRUITER
    )
    admin, admin_headers, _ = _create_and_login(client, db_session, "audit_admin", UserRole.ADMIN)
    _, reviewer_headers, _ = _create_and_login(
        client, db_session, "audit_reviewer", UserRole.REVIEWER
    )

    monkeypatch.setattr("app.services.files.object_exists", lambda key: False)
    monkeypatch.setattr("app.services.files.upload_bytes", lambda key, data, mime: None)

    created_user = client.post(
        "/api/v1/users",
        headers=admin_headers,
        json={"username": "created_by_admin", "password": PASSWORD, "role": "reviewer"},
    )
    assert created_user.status_code == 201

    job = client.post(
        "/api/v1/jobs",
        headers=recruiter_headers,
        json={"title": "审计岗位", "jd_raw": "本科，2 年经验"},
    )
    assert job.status_code == 201
    job_code = job.json()["job_id"]

    batch = client.post("/api/v1/resume-batches", headers=recruiter_headers, json={})
    assert batch.status_code == 201
    batch_code = batch.json()["batch_code"]

    uploaded = client.post(
        "/api/v1/files/upload",
        headers=recruiter_headers,
        files={"file": ("resume.pdf", PDF_BYTES, "application/pdf")},
        data={"batch_id": str(batch.json()["id"])},
    )
    assert uploaded.status_code == 200

    task_payload = {
        "job_code": job_code,
        "job_version_no": 1,
        "batch_code": batch_code,
        "weight_profile_id": "weights-v1",
        "idempotency_key": "audit-task-idem-001",
    }
    task = client.post("/api/v1/screening-tasks", headers=recruiter_headers, json=task_payload)
    assert task.status_code == 202
    task_code = task.json()["task_id"]
    repeated = client.post("/api/v1/screening-tasks", headers=recruiter_headers, json=task_payload)
    assert repeated.status_code == 202
    assert repeated.json()["task_id"] == task_code

    assert client.get("/api/v1/audit-logs").status_code == 401
    assert client.get("/api/v1/audit-logs", headers=recruiter_headers).status_code == 403
    assert client.get("/api/v1/audit-logs", headers=reviewer_headers).status_code == 200

    response = client.get("/api/v1/audit-logs", headers=admin_headers, params={"page_size": 200})
    assert response.status_code == 200
    actions = {item["action"] for item in response.json()["items"]}
    assert {
        "auth.login_success",
        "user.created",
        "job.created",
        "resume_batch.created",
        "file.uploaded",
        "screening_task.created",
        "screening_task.idempotent_hit",
    }.issubset(actions)

    user_event = next(item for item in response.json()["items"] if item["action"] == "user.created")
    assert user_event["actor_username"] == "audit_admin"
    assert user_event["entity_id"] != str(admin.id)

    task_events = client.get(
        "/api/v1/audit-logs",
        headers=admin_headers,
        params={"task_code": task_code, "page_size": 100},
    )
    assert task_events.status_code == 200
    task_actions = {item["action"] for item in task_events.json()["items"]}
    assert task_actions == {
        "screening_task.created",
        "screening_task.idempotent_hit",
    }
    assert all(item["task_code"] == task_code for item in task_events.json()["items"])

    failed_filter = client.get(
        "/api/v1/audit-logs", headers=admin_headers, params={"task_code": "TASK-NOT-FOUND"}
    )
    assert failed_filter.status_code == 404

    login_events = client.get(
        "/api/v1/audit-logs",
        headers=admin_headers,
        params={"action": "auth.login_success", "actor_id": recruiter.id},
    )
    assert login_events.status_code == 200
    assert login_events.json()["total"] == 1
