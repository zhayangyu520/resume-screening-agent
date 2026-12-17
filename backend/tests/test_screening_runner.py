"""筛选任务 Worker 执行器测试：完整链路、证据落库、幂等和失败降级。"""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import settings
from app.models import Base
from app.models.audit import AuditEvent
from app.models.job import Job, JobVersion
from app.models.resume import Resume, ResumeBatch, ResumeVersion, StoredFile
from app.models.screening import Evidence, ScreeningResult, ScreeningTask
from app.schemas.contracts import ScreeningTaskCreate, TaskStatus, UserRole
from app.services.auth import create_user
from app.services.jd import parse_jd
from app.services.screening_runner import execute_screening_task
from app.services.screening_tasks import (
    cancel_screening_task,
    create_task,
    list_task_results,
    retry_failed_screening_task,
)

JD_RAW = """# JD-WORKER：Java 后端开发工程师

- 学历要求：本科（等级 2）
- 工作年限：3 年（仅计全职）
- 必备技能组：
  - G1（all_of，权重 0.6）：Java、Spring Boot
  - G2（any_of，权重 0.4）：MySQL、PostgreSQL
- 加分技能：Kafka
- 证书要求：软件设计师
- 软性要求：
  - 具备排障能力
"""

STRONG_RESUME = """# 简历

## 教育经历

- 学历：本科
- 学校：测试大学
- 时间：2017-09 至 2021-06

## 工作经历

- 测试公司 | Java 后端工程师 | full_time | 2021-07 至 2024-06

## 项目经历

- 招聘系统：使用 Java、Spring Boot、MySQL 开发。
- 涉及技能：Java、Spring Boot、MySQL

## 技能

- 直接证据技能：Java、Spring Boot、MySQL

## 证书

- 软件设计师
"""

WEAK_RESUME = """# 简历

## 教育经历

- 学历：大专
- 学校：另一所大学
- 时间：2017-09 至 2021-06

## 技能

- 直接证据技能：Python
"""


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


def _seed(db_session, *, with_weak: bool = True):
    user = create_user(db_session, "runner_recruiter", "StrongPass123", UserRole.RECRUITER)
    job = Job(job_code="JOB-WORKER-001", title="Java 后端开发工程师", created_by=user.id)
    db_session.add(job)
    db_session.flush()
    parsed_jd = parse_jd(JD_RAW, job_id=job.job_code, version_no=1)
    job_version = JobVersion(
        job_id=job.id,
        version_no=1,
        jd_raw=JD_RAW,
        parsed_jd_json=parsed_jd.model_dump(mode="json"),
        rule_version="rules-v1",
        is_active=True,
        created_by=user.id,
    )
    batch = ResumeBatch(
        batch_code="BATCH-WORKER-001",
        job_id=job.id,
        created_by=user.id,
        status="created",
    )
    db_session.add_all([job_version, batch])
    db_session.flush()

    files = [
        StoredFile(
            file_code="FILE-WORKER-001",
            batch_id=batch.id,
            original_name="strong.md",
            object_key="resume-strong",
            sha256="a" * 64,
            size_bytes=len(STRONG_RESUME),
            mime_type="text/markdown",
            upload_status="stored",
            uploaded_by=user.id,
        )
    ]
    contents = {"resume-strong": STRONG_RESUME.encode("utf-8")}
    if with_weak:
        files.append(
            StoredFile(
                file_code="FILE-WORKER-002",
                batch_id=batch.id,
                original_name="weak.md",
                object_key="resume-weak",
                sha256="b" * 64,
                size_bytes=len(WEAK_RESUME),
                mime_type="text/markdown",
                upload_status="stored",
                uploaded_by=user.id,
            )
        )
        contents["resume-weak"] = WEAK_RESUME.encode("utf-8")
    db_session.add_all(files)
    db_session.commit()
    return user, job, job_version, batch, contents


def _new_task(db_session, user, job, batch) -> ScreeningTask:
    return create_task(
        db_session,
        ScreeningTaskCreate(
            job_code=job.job_code,
            job_version_no=1,
            batch_code=batch.batch_code,
            weight_profile_id="weights-v1",
            idempotency_key="idem-worker-run-0001",
        ),
        user.id,
    )


def test_worker_executes_full_pipeline_and_persists_evidence_text(db_session) -> None:
    user, job, _, batch, contents = _seed(db_session)
    task = _new_task(db_session, user, job, batch)

    summary = execute_screening_task(db_session, task.id, file_reader=contents.__getitem__)

    db_session.refresh(task)
    assert summary.status == TaskStatus.COMPLETED.value
    assert summary.total == 2
    assert summary.completed == 2
    assert summary.failed == 0
    assert summary.result_count == 2
    assert task.status == TaskStatus.COMPLETED.value
    assert task.progress == 1.0
    assert summary.duration_ms >= 0
    assert summary.resume_pipeline_ms >= 0
    assert summary.rank_persist_ms >= 0

    resumes = list(db_session.scalars(select(Resume)))
    versions = list(db_session.scalars(select(ResumeVersion)))
    results = list(db_session.scalars(select(ScreeningResult)))
    assert len(resumes) == 2
    assert len(versions) == 2
    assert len(results) == 2
    assert all(version.parsed_json is not None for version in versions)
    assert all(version.parse_status == "success" for version in versions)

    page = list_task_results(db_session, task.task_code)
    assert [item.candidate_code for item in page.items] == [
        "CAND-FILE-WORKER-001",
        "CAND-FILE-WORKER-002",
    ]
    top = page.items[0]
    assert top.eligibility.value == "eligible"
    assert top.scores is not None and top.scores.total_score > 0
    assert top.evidence
    evidence_ids = {item.evidence_id for item in top.evidence}
    condition_ids = {
        evidence_id for condition in top.hard_conditions for evidence_id in condition.evidence_ids
    }
    match_ids = {evidence_id for match in top.skill_matches for evidence_id in match.evidence_ids}
    assert condition_ids <= evidence_ids
    assert match_ids <= evidence_ids
    assert all(evidence_id.startswith("EVID-") for evidence_id in condition_ids | match_ids)
    weak = page.items[1]
    assert weak.eligibility.value == "rejected"
    assert weak.scores is None

    evidence_count = db_session.scalar(select(func.count()).select_from(Evidence))
    result_count = db_session.scalar(select(func.count()).select_from(ScreeningResult))
    rerun = execute_screening_task(db_session, task.id, file_reader=contents.__getitem__)
    assert rerun.status == TaskStatus.COMPLETED.value
    assert db_session.scalar(select(func.count()).select_from(Evidence)) == evidence_count
    assert db_session.scalar(select(func.count()).select_from(ScreeningResult)) == result_count


def test_worker_marks_single_resume_failure_and_completes_with_errors(db_session) -> None:
    user, job, _, batch, contents = _seed(db_session, with_weak=True)
    contents["resume-weak"] = b"%PDF-1.4 not a real pdf"
    task = _new_task(db_session, user, job, batch)

    summary = execute_screening_task(db_session, task.id, file_reader=contents.__getitem__)

    db_session.refresh(task)
    assert summary.status == TaskStatus.COMPLETED_WITH_ERRORS.value
    assert summary.failed == 1
    assert task.status == TaskStatus.COMPLETED_WITH_ERRORS.value
    page = list_task_results(db_session, task.task_code)
    failed_item = next(item for item in page.items if item.candidate_code == "CAND-FILE-WORKER-002")
    assert failed_item.eligibility.value == "review_required"
    assert failed_item.scores is None
    assert "简历解析失败" in failed_item.ranking_reasons[0]
    completed_audit = db_session.scalar(
        select(AuditEvent).where(
            AuditEvent.task_id == task.id,
            AuditEvent.action == "screening_task.completed_with_errors",
        )
    )
    assert completed_audit is not None
    assert completed_audit.detail_json["duration_ms"] >= 0


def test_create_task_dispatches_to_celery_when_enabled(db_session, monkeypatch) -> None:
    from app import worker
    from app.core.request_context import get_trace_id, reset_trace_id, set_trace_id

    user, job, _, batch, _ = _seed(db_session)
    dispatched: list[dict] = []

    def capture_apply_async(*, args, headers):
        dispatched.append({"args": args, "headers": headers})

    monkeypatch.setattr(settings, "task_dispatch_enabled", True)
    monkeypatch.setattr(worker.run_screening_task, "apply_async", capture_apply_async)
    trace_id = "TRC-DISPATCH000001"
    token = set_trace_id(trace_id)
    try:
        task = _new_task(db_session, user, job, batch)
    finally:
        reset_trace_id(token)
    assert dispatched == [{"args": [task.id], "headers": {"trace_id": trace_id}}]
    assert get_trace_id() is None
    assert worker.run_screening_task.name == "screening.run_task"


def test_cancelled_task_is_idempotent_and_worker_does_not_persist_results(db_session) -> None:
    """取消后可重复调用；Worker 看到 cancelled 任务不再执行/写结果。"""

    user, job, _, batch, contents = _seed(db_session)
    task = _new_task(db_session, user, job, batch)

    first = cancel_screening_task(db_session, task.task_code, user.id)
    second = cancel_screening_task(db_session, task.task_code, user.id)
    assert first.status == TaskStatus.CANCELLED.value
    assert second.status == TaskStatus.CANCELLED.value

    summary = execute_screening_task(db_session, task.id, file_reader=contents.__getitem__)
    assert summary.status == TaskStatus.CANCELLED.value
    assert summary.result_count == 0
    assert db_session.scalar(select(func.count()).select_from(ScreeningResult)) == 0


def test_retry_failed_files_preserves_successful_results_and_dispatches_flag(
    db_session, monkeypatch
) -> None:
    """重试只重跑失败文件，成功结果 ID 和人工处置保持不变。"""

    from app import worker

    user, job, _, batch, contents = _seed(db_session, with_weak=True)
    contents["resume-weak"] = b"%PDF-1.4 not a real pdf"
    task = _new_task(db_session, user, job, batch)
    first = execute_screening_task(db_session, task.id, file_reader=contents.__getitem__)
    assert first.status == TaskStatus.COMPLETED_WITH_ERRORS.value

    success_before = db_session.scalar(
        select(ScreeningResult).where(
            ScreeningResult.task_id == task.id,
            ScreeningResult.candidate_code == "CAND-FILE-WORKER-001",
        )
    )
    assert success_before is not None
    success_before.human_disposition = "shortlisted"
    db_session.commit()
    success_id_before = success_before.id

    dispatched: list[dict] = []
    monkeypatch.setattr(settings, "task_dispatch_enabled", True)
    monkeypatch.setattr(
        worker.run_screening_task,
        "apply_async",
        lambda *, args, headers: dispatched.append({"args": args, "headers": headers}),
    )
    queued = retry_failed_screening_task(db_session, task.task_code, user.id)
    assert queued.status == TaskStatus.QUEUED.value
    assert dispatched and dispatched[0]["args"] == [task.id, True]
    assert (
        db_session.scalar(
            select(AuditEvent).where(AuditEvent.action == "screening_task.retry_requested")
        )
        is not None
    )

    contents["resume-weak"] = WEAK_RESUME.encode("utf-8")
    second = execute_screening_task(
        db_session,
        task.id,
        file_reader=contents.__getitem__,
        retry_failed_only=True,
    )
    assert second.status == TaskStatus.COMPLETED.value
    assert db_session.scalar(select(func.count()).select_from(ScreeningResult)) == 2
    success_after = db_session.get(ScreeningResult, success_id_before)
    assert success_after is not None
    assert success_after.human_disposition == "shortlisted"
    failed_after = db_session.scalar(
        select(func.count())
        .select_from(ScreeningResult)
        .join(ResumeVersion, ResumeVersion.id == ScreeningResult.resume_version_id)
        .where(
            ScreeningResult.task_id == task.id,
            ResumeVersion.parse_status == "failed",
        )
    )
    assert failed_after == 0
    assert (
        db_session.scalar(select(AuditEvent).where(AuditEvent.action == "screening_task.completed"))
        is not None
    )
