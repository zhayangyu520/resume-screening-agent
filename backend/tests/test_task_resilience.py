"""筛选任务自动重试、退避、最大次数和死信记录测试。"""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from celery.exceptions import Retry
from sqlalchemy import create_engine, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import worker
from app.core.config import settings
from app.models import Base
from app.models.audit import AuditEvent
from app.models.job import Job, JobVersion
from app.models.resume import ResumeBatch
from app.models.screening import DeadLetterTask, ScreeningTask
from app.schemas.contracts import TaskStatus, UserRole
from app.services.auth import create_user
from app.services.dead_letters import record_dead_letter
from app.services.screening_tasks import task_to_response
from app.services.task_resilience import (
    TaskFailure,
    classify_task_exception,
    compute_retry_countdown,
    decide_task_retry,
)


def _db_session():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    return engine, TestingSession()


def _seed_task(db, *, status: str = TaskStatus.QUEUED.value, max_retries: int = 3):
    user = create_user(
        db,
        f"retry_user_{datetime.now(UTC).timestamp()}",
        "StrongPass123",
        UserRole.RECRUITER,
    )
    job = Job(
        job_code=f"JOB-RETRY-{int(datetime.now(UTC).timestamp() * 1000)}",
        title="重试测试岗位",
        created_by=user.id,
    )
    db.add(job)
    db.flush()
    job_version = JobVersion(
        job_id=job.id,
        version_no=1,
        jd_raw="本科，熟悉 Java",
        rule_version="rules-v1",
        is_active=True,
        created_by=user.id,
    )
    batch = ResumeBatch(
        batch_code=f"BATCH-RETRY-{int(datetime.now(UTC).timestamp() * 1000)}",
        job_id=job.id,
        created_by=user.id,
        status="created",
    )
    db.add_all([job_version, batch])
    db.flush()
    task = ScreeningTask(
        task_code=f"TASK-RETRY-{int(datetime.now(UTC).timestamp() * 1000)}",
        job_version_id=job_version.id,
        resume_batch_id=batch.id,
        status=status,
        progress=0.0,
        model_version="mock-model",
        prompt_version="resume-extract-v1",
        rule_version="rules-v1",
        weight_version="weights-v1",
        input_hash="a" * 64,
        idempotency_key=f"retry-idem-{datetime.now(UTC).timestamp()}",
        retry_count=0,
        max_retries=max_retries,
        created_by=user.id,
    )
    db.add(task)
    db.commit()
    db.refresh(task)
    return user, task


def test_task_exception_classification_and_retry_limits(monkeypatch) -> None:
    assert classify_task_exception(TimeoutError("timeout")).retryable is True
    db_error = OperationalError("SELECT 1", {}, Exception("db"))
    assert classify_task_exception(db_error).retryable is True
    assert classify_task_exception(ValueError("bad input")).error_code == "invalid_arguments"
    assert classify_task_exception(RuntimeError("secret")).retryable is False

    monkeypatch.setattr(settings, "task_retry_jitter_ratio", 0.0)
    first = decide_task_retry(
        TimeoutError("timeout"), current_retries=0, max_retries=3, enabled=True
    )
    assert first.should_retry is True
    assert first.countdown_seconds == 5.0

    last = decide_task_retry(
        TimeoutError("timeout"), current_retries=3, max_retries=3, enabled=True
    )
    assert last.should_retry is False
    assert last.countdown_seconds == 0.0


def test_compute_retry_countdown_is_exponential_capped_and_jittered() -> None:
    assert compute_retry_countdown(0, base_seconds=5, max_seconds=60, jitter_ratio=0) == 5.0
    assert compute_retry_countdown(1, base_seconds=5, max_seconds=60, jitter_ratio=0) == 10.0
    assert compute_retry_countdown(2, base_seconds=5, max_seconds=60, jitter_ratio=0) == 20.0
    assert compute_retry_countdown(3, base_seconds=5, max_seconds=60, jitter_ratio=0) == 40.0
    assert compute_retry_countdown(4, base_seconds=5, max_seconds=60, jitter_ratio=0) == 60.0
    assert compute_retry_countdown(
        0, base_seconds=5, max_seconds=60, jitter_ratio=0.2, random_value=0.0
    ) == 4.0
    assert compute_retry_countdown(
        0, base_seconds=5, max_seconds=60, jitter_ratio=0.2, random_value=1.0
    ) == 6.0


def test_handle_task_failure_schedules_retry_and_updates_task(monkeypatch) -> None:
    engine, db = _db_session()
    try:
        _, task = _seed_task(db)
        monkeypatch.setattr(settings, "task_retry_jitter_ratio", 0.0)
        outcome = worker.handle_task_failure(
            db,
            task_id=task.id,
            exc=TimeoutError("temporary database failure"),
            current_retries=0,
            celery_task_id="celery-retry-1",
            trace_id="TRC-RETRY-001",
        )
        assert outcome.action == "retry"
        assert outcome.countdown_seconds == 5.0
        assert outcome.retry_count == 1
        assert outcome.max_retries == 3
        db.refresh(task)
        assert task.status == TaskStatus.QUEUED.value
        assert task.retry_count == 1
        assert task.last_error_code == "transient_error"
        assert task.next_retry_at is not None
        assert task.dead_lettered_at is None
        assert list(db.scalars(select(DeadLetterTask))) == []
        event = db.scalar(
            select(AuditEvent).where(AuditEvent.action == "screening_task.retry_scheduled")
        )
        assert event is not None
        assert event.detail_json["retry_count"] == 1
        assert event.detail_json["trace_id"] == "TRC-RETRY-001"
        assert task_to_response(db, task).retry_count == 1
    finally:
        db.close()
        engine.dispose()


def test_handle_task_failure_dead_letters_after_max_retries(monkeypatch) -> None:
    engine, db = _db_session()
    try:
        _, task = _seed_task(db)
        task.retry_count = 3
        db.commit()
        outcome = worker.handle_task_failure(
            db,
            task_id=task.id,
            exc=TimeoutError("SELECT secret FROM /app/private"),
            current_retries=3,
            celery_task_id="celery-final-1",
            trace_id="TRC-RETRY-003",
        )
        assert outcome.action == "dead_letter"
        assert outcome.retry_count == 3
        assert outcome.dead_letter_created is True
        db.refresh(task)
        assert task.status == TaskStatus.FAILED.value
        assert task.dead_lettered_at is not None
        row = db.scalar(select(DeadLetterTask))
        assert row is not None
        assert row.error_code == "transient_error"
        assert row.error_type == "TimeoutError"
        assert row.retry_count == 3
        assert "SELECT" not in row.error_message
        assert "/app/private" not in row.error_message
        assert "自动重试 3 次" in row.error_message
    finally:
        db.close()
        engine.dispose()


def test_handle_task_failure_nonretryable_goes_directly_to_dead_letter() -> None:
    engine, db = _db_session()
    try:
        _, task = _seed_task(db)
        outcome = worker.handle_task_failure(
            db,
            task_id=task.id,
            exc=ValueError("bad task /app/secret"),
            current_retries=0,
            celery_task_id="celery-invalid-1",
            trace_id="TRC-RETRY-INVALID",
        )
        assert outcome.action == "dead_letter"
        assert outcome.retry_count == 0
        row = db.scalar(select(DeadLetterTask))
        assert row is not None
        assert row.error_code == "invalid_arguments"
        assert "/app/secret" not in row.error_message
    finally:
        db.close()
        engine.dispose()


def test_handle_task_failure_does_not_retry_cancelled_task() -> None:
    engine, db = _db_session()
    try:
        _, task = _seed_task(db, status=TaskStatus.CANCELLED.value)
        outcome = worker.handle_task_failure(
            db,
            task_id=task.id,
            exc=TimeoutError("temporary failure"),
            current_retries=0,
            celery_task_id="celery-cancelled-1",
            trace_id="TRC-RETRY-CANCELLED",
        )
        assert outcome.action == "cancelled"
        assert list(db.scalars(select(DeadLetterTask))) == []
    finally:
        db.close()
        engine.dispose()


def test_dead_letter_record_is_idempotent_for_same_celery_task() -> None:
    engine, db = _db_session()
    try:
        _, task = _seed_task(db)
        failure = TaskFailure("transient_error", "临时故障", True)
        first, created_first = record_dead_letter(
            db,
            task_id=task.id,
            task_name="screening.run_task",
            queue_name="screening",
            args=[task.id],
            kwargs={},
            exc=TimeoutError("x"),
            failure=failure,
            retry_count=3,
            max_retries=3,
            celery_task_id="celery-idem-1",
            trace_id="TRC-IDEM",
        )
        second, created_second = record_dead_letter(
            db,
            task_id=task.id,
            task_name="screening.run_task",
            queue_name="screening",
            args=[task.id],
            kwargs={},
            exc=TimeoutError("x"),
            failure=failure,
            retry_count=3,
            max_retries=3,
            celery_task_id="celery-idem-1",
            trace_id="TRC-IDEM",
        )
        assert created_first is True
        assert created_second is False
        assert first.id == second.id
        assert len(list(db.scalars(select(DeadLetterTask)))) == 1
    finally:
        db.close()
        engine.dispose()


def test_dead_letter_notification_uses_dedicated_queue(monkeypatch) -> None:
    captured: dict = {}

    def fake_apply_async(*, args, queue, headers):
        captured.update({"args": args, "queue": queue, "headers": headers})

    monkeypatch.setattr(worker.dead_letter_notification, "apply_async", fake_apply_async)
    assert worker.enqueue_dead_letter_notification(42, "TRC-DLQ-001") is True
    assert captured == {
        "args": [42],
        "queue": settings.task_dead_letter_queue,
        "headers": {"trace_id": "TRC-DLQ-001"},
    }


def test_celery_configuration_uses_late_ack_and_rejects_worker_loss() -> None:
    assert worker.celery_app.conf.task_acks_late is True
    assert worker.celery_app.conf.task_reject_on_worker_lost is True
    assert worker.celery_app.conf.worker_prefetch_multiplier == 1
    assert worker.run_screening_task.acks_late is True
    assert worker.run_screening_task.reject_on_worker_lost is True

def test_run_screening_task_eager_retries_transient_failure(monkeypatch) -> None:
    engine, db = _db_session()
    try:
        _, task = _seed_task(db)
        calls: list[int] = []

        def fake_execute(db_arg, task_id, **kwargs):
            calls.append(task_id)
            row = db_arg.get(ScreeningTask, task_id)
            assert row is not None
            if len(calls) == 1:
                row.status = TaskStatus.FAILED.value
                row.error_message = "temporary failure"
                db_arg.commit()
                raise TimeoutError("temporary database failure")
            row.status = TaskStatus.COMPLETED.value
            row.progress = 1.0
            row.error_message = None
            db_arg.commit()
            return SimpleNamespace(
                task_code=row.task_code,
                status=row.status,
                total=1,
                completed=1,
                failed=0,
                result_count=1,
                duration_ms=1,
                resume_pipeline_ms=0,
                rank_persist_ms=0,
            )

        monkeypatch.setattr("app.db.session.SessionLocal", lambda: db)
        monkeypatch.setattr(
            "app.services.screening_runner.execute_screening_task", fake_execute
        )
        monkeypatch.setattr(settings, "task_max_retries", 3)
        monkeypatch.setattr(settings, "task_retry_jitter_ratio", 0.0)
        previous_eager = worker.celery_app.conf.task_always_eager
        previous_propagates = worker.celery_app.conf.task_eager_propagates
        worker.celery_app.conf.task_always_eager = True
        worker.celery_app.conf.task_eager_propagates = True
        try:
            with pytest.raises(Retry) as retry_info:
                worker.run_screening_task.apply(
                    args=[task.id], headers={"trace_id": "TRC-EAGER-RETRY"}
                )
            assert retry_info.value.when == 5.0
            db.expire_all()
            after_first = db.get(ScreeningTask, task.id)
            assert after_first is not None
            assert after_first.status == TaskStatus.QUEUED.value
            assert after_first.retry_count == 1
            assert after_first.next_retry_at is not None

            result = worker.run_screening_task.apply(
                args=[task.id],
                retries=1,
                headers={"trace_id": "TRC-EAGER-RETRY"},
            )
        finally:
            worker.celery_app.conf.task_always_eager = previous_eager
            worker.celery_app.conf.task_eager_propagates = previous_propagates

        assert result.successful()
        assert len(calls) == 2
        db.expire_all()
        refreshed = db.get(ScreeningTask, task.id)
        assert refreshed is not None
        assert refreshed.status == TaskStatus.COMPLETED.value
        assert refreshed.retry_count == 1
        retry_event = db.scalar(
            select(AuditEvent).where(AuditEvent.action == "screening_task.retry_scheduled")
        )
        assert retry_event is not None
    finally:
        db.close()
        engine.dispose()
