"""轻量 trace_id 全链路测试：HTTP、审计、Agent 事件、Celery headers 和 Worker 上下文。"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.request_context import (
    get_request_id,
    get_trace_id,
    reset_request_id,
    reset_trace_id,
    set_request_id,
    set_trace_id,
)
from app.db.session import get_db
from app.main import app
from app.models import AuditEvent, Base
from app.models.agent import AgentThread
from app.schemas.contracts import UserRole
from app.services.agent_events import append_agent_event
from app.services.audit import record_audit_event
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


def test_x_trace_id_propagates_to_response_and_login_audit(
    client: TestClient,
    db_session,
) -> None:
    user = create_user(db_session, "trace_audit_user", PASSWORD, UserRole.RECRUITER)
    trace_id = "TRC-CUSTOM00000001"
    response = client.post(
        "/api/v1/auth/login",
        headers={"X-Trace-ID": trace_id},
        json={"username": "trace_audit_user", "password": PASSWORD},
    )

    assert response.status_code == 200
    assert response.headers["x-trace-id"] == trace_id
    assert response.headers["x-request-id"] == trace_id

    event = db_session.scalar(
        select(AuditEvent).where(
            AuditEvent.actor_id == user.id,
            AuditEvent.action == "auth.login_success",
        )
    )
    assert event is not None
    assert event.request_id == trace_id
    assert event.detail_json["trace_id"] == trace_id


def test_x_request_id_is_backward_compatible_and_missing_header_generates_trace(
    client: TestClient,
    db_session,
) -> None:
    create_user(db_session, "legacy_trace_user", PASSWORD, UserRole.RECRUITER)
    legacy = client.post(
        "/api/v1/auth/login",
        headers={"X-Request-ID": "REQ-LEGACY-0001"},
        json={"username": "legacy_trace_user", "password": PASSWORD},
    )
    assert legacy.status_code == 200
    assert legacy.headers["x-trace-id"] == "REQ-LEGACY-0001"
    assert legacy.headers["x-request-id"] == "REQ-LEGACY-0001"

    generated = client.get("/api/v1/health/live")
    assert generated.status_code == 200
    trace_id = generated.headers["x-trace-id"]
    assert trace_id.startswith("TRC-")
    assert len(trace_id) == 20
    assert generated.headers["x-request-id"] == trace_id
    assert float(generated.headers["x-process-time-ms"]) >= 0


def test_audit_and_agent_events_use_current_trace_id(db_session) -> None:
    user = create_user(db_session, "trace_event_user", PASSWORD, UserRole.REVIEWER)
    thread = AgentThread(
        thread_code="THREAD-TRACE-001",
        user_id=user.id,
        status="active",
    )
    db_session.add(thread)
    db_session.commit()
    db_session.refresh(thread)

    trace_id = "TRC-AGENT000000001"
    trace_token = set_trace_id(trace_id)
    request_token = set_request_id(trace_id)
    try:
        event = append_agent_event(
            db_session,
            thread.id,
            "tool_started",
            {"tool_name": "get_job"},
            commit=True,
        )
        audit = record_audit_event(
            db_session,
            actor_id=user.id,
            action="agent.tool_invoked",
            entity_type="agent_thread",
            entity_id=thread.thread_code,
            detail_json={"duration_ms": 12},
        )
    finally:
        reset_request_id(request_token)
        reset_trace_id(trace_token)

    db_session.refresh(event)
    assert event.payload_json["trace_id"] == trace_id
    assert audit.request_id == trace_id
    assert audit.detail_json["trace_id"] == trace_id
    assert get_trace_id() is None
    assert get_request_id() is None


def test_trace_context_reset_does_not_leak_to_next_scope() -> None:
    token = set_trace_id("TRC-SCOPE000000001")
    assert get_trace_id() == "TRC-SCOPE000000001"
    reset_trace_id(token)
    assert get_trace_id() is None


def test_worker_task_reads_trace_id_from_celery_headers(monkeypatch) -> None:
    import app.db.session as session_module
    import app.services.screening_runner as runner_module
    from app import worker
    from app.services.screening_runner import ScreeningRunSummary

    captured: dict = {}

    class FakeSession:
        def close(self) -> None:
            captured["closed"] = True

    def fake_execute(db, task_id: int) -> ScreeningRunSummary:
        captured["task_id"] = task_id
        captured["trace_id"] = get_trace_id()
        captured["request_id"] = get_request_id()
        return ScreeningRunSummary(
            task_code="TASK-TRACE-001",
            status="completed",
            total=1,
            completed=1,
            failed=0,
            result_count=1,
        )

    monkeypatch.setattr(session_module, "SessionLocal", lambda: FakeSession())
    monkeypatch.setattr(runner_module, "execute_screening_task", fake_execute)

    trace_id = "TRC-WORKER00000001"
    result = worker.run_screening_task.apply(
        args=[123],
        headers={"trace_id": trace_id},
    ).get()

    assert captured == {
        "task_id": 123,
        "trace_id": trace_id,
        "request_id": trace_id,
        "closed": True,
    }
    assert result["trace_id"] == trace_id
    assert result["duration_ms"] == 0
    assert get_trace_id() is None
    assert get_request_id() is None
