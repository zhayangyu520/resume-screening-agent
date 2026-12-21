"""自然语言对象引用解析测试：固定时区、任务排序和任务第一名。"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.models import Base
from app.models.agent import AgentThread
from app.models.job import Job, JobVersion
from app.models.resume import Resume, ResumeBatch, ResumeVersion, StoredFile
from app.models.screening import ScreeningResult, ScreeningTask
from app.schemas.contracts import AgentContext, AgentMessageRequest
from app.services.agent import _merge_context
from app.services.entity_resolver import resolve_entity_reference


def _add_task(
    db, *, code: str, created_at: datetime, batch_id: int, job_version_id: int, suffix: str
) -> ScreeningTask:
    task = ScreeningTask(
        task_code=code,
        job_version_id=job_version_id,
        resume_batch_id=batch_id,
        status="completed",
        progress=1.0,
        model_version="deepseek-chat",
        prompt_version="v1",
        rule_version="rules-v1",
        weight_version="weights-v1",
        input_hash="a" * 64,
        idempotency_key=f"entity-{suffix}",
        created_by=1,
        created_at=created_at,
    )
    db.add(task)
    return task


def _add_result(db, *, task: ScreeningTask, candidate_code: str) -> ScreeningResult:
    stored_file = StoredFile(
        file_code=f"FILE-{candidate_code}",
        batch_id=task.resume_batch_id,
        original_name=f"{candidate_code}.pdf",
        object_key=f"resumes/{candidate_code}.pdf",
        sha256="b" * 64,
        size_bytes=100,
        mime_type="application/pdf",
        upload_status="stored",
        uploaded_by=1,
    )
    db.add(stored_file)
    db.flush()
    resume = Resume(
        candidate_code=candidate_code, batch_id=task.resume_batch_id, current_version_no=1
    )
    db.add(resume)
    db.flush()
    version = ResumeVersion(
        resume_id=resume.id,
        version_no=1,
        source_file_id=stored_file.id,
        parsed_json={},
        parse_status="success",
        missing_fields_json=[],
        model_version="deepseek-chat",
        prompt_version="v1",
    )
    db.add(version)
    db.flush()
    result = ScreeningResult(
        task_id=task.id,
        resume_version_id=version.id,
        candidate_code=candidate_code,
        eligibility="eligible",
        human_disposition="unreviewed",
        total_score=92.0,
        skill_score=92.0,
        experience_score=92.0,
        project_score=92.0,
        evidence_coverage=0.8,
        ranking_reasons_json=["匹配"],
        skill_matches_json=[],
        hard_conditions_json=[],
    )
    db.add(result)
    db.flush()
    return result


def test_entity_resolver_temporal_ordering_and_invalid_references() -> None:
    """今天/昨天第一个任务、今天最后一个任务和最近任务必须按上海时区和创建顺序解析。"""

    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    db = SessionLocal()
    try:
        job = Job(job_code="JOB-ENTITY-001", title="测试岗位", created_by=1)
        db.add(job)
        db.flush()
        job_version = JobVersion(
            job_id=job.id,
            version_no=1,
            jd_raw="测试 JD",
            rule_version="rules-v1",
            is_active=True,
            created_by=1,
        )
        batch = ResumeBatch(
            batch_code="BATCH-ENTITY-001",
            job_id=job.id,
            created_by=1,
            status="created",
        )
        db.add_all([job_version, batch])
        db.flush()
        # 固定 now = 2026-12-21 08:30 Asia/Shanghai（UTC 00:30）
        now = datetime(2026, 12, 21, 0, 30, tzinfo=UTC)
        y_first = _add_task(
            db,
            code="TASK-Y-FIRST",
            created_at=datetime(2026, 12, 19, 16, 10),  # 上海 12-20 00:10
            batch_id=batch.id,
            job_version_id=job_version.id,
            suffix="y-first",
        )
        _add_task(
            db,
            code="TASK-Y-LAST",
            created_at=datetime(2026, 12, 20, 15, 50),  # 上海 12-20 23:50
            batch_id=batch.id,
            job_version_id=job_version.id,
            suffix="y-last",
        )
        _add_task(
            db,
            code="TASK-T-FIRST",
            created_at=datetime(2026, 12, 20, 16, 10),  # 上海 12-21 00:10
            batch_id=batch.id,
            job_version_id=job_version.id,
            suffix="t-first",
        )
        t_last = _add_task(
            db,
            code="TASK-T-LAST",
            created_at=datetime(2026, 12, 20, 23, 50),  # 上海 12-21 07:50
            batch_id=batch.id,
            job_version_id=job_version.id,
            suffix="t-last",
        )
        db.commit()

        resolved = resolve_entity_reference(db, "今天第一个任务", {}, now=now)
        assert resolved and resolved.task_code == "TASK-T-FIRST"
        resolved = resolve_entity_reference(db, "今天最后一个任务", {}, now=now)
        assert resolved and resolved.task_code == "TASK-T-LAST"
        resolved = resolve_entity_reference(db, "昨天第一个任务", {}, now=now)
        assert resolved and resolved.task_code == "TASK-Y-FIRST"
        resolved = resolve_entity_reference(db, "昨天最后一个任务", {}, now=now)
        assert resolved and resolved.task_code == "TASK-Y-LAST"
        resolved = resolve_entity_reference(db, "最近一个任务", {}, now=now)
        assert resolved and resolved.task_code == "TASK-T-LAST"
        candidate = resolve_entity_reference(db, "这个候选人", {"candidate_code": "CAND-X"})
        assert candidate and candidate.candidate_code == "CAND-X"
        assert resolve_entity_reference(db, "这个不存在引用", {}) is None

        result = _add_result(db, task=t_last, candidate_code="CAND-TOP-001")
        db.commit()
        resolved = resolve_entity_reference(
            db,
            "给这个任务筛选的第一名生成 6 道面试题",
            {"task_id": t_last.task_code},
            now=now,
        )
        assert resolved is not None
        assert resolved.kind == "result"
        assert resolved.task_code == t_last.task_code
        assert resolved.candidate_code == "CAND-TOP-001"
        assert resolved.result_id == f"RESULT-{result.id}"
        assert y_first.task_code == "TASK-Y-FIRST"
    finally:
        db.close()
        engine.dispose()

def test_merge_context_clears_old_result_when_switching_to_recent_task() -> None:
    """切换自然语言任务引用时，请求里残留的旧 RESULT 上下文不能继续带入图节点。"""

    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    db = SessionLocal()
    try:
        job = Job(job_code="JOB-ENTITY-CTX", title="上下文岗位", created_by=1)
        db.add(job)
        db.flush()
        job_version = JobVersion(
            job_id=job.id,
            version_no=1,
            jd_raw="测试 JD",
            rule_version="rules-v1",
            is_active=True,
            created_by=1,
        )
        batch = ResumeBatch(
            batch_code="BATCH-ENTITY-CTX",
            job_id=job.id,
            created_by=1,
            status="created",
        )
        db.add_all([job_version, batch])
        db.flush()
        task = _add_task(
            db,
            code="TASK-CTX-001",
            created_at=datetime(2026, 12, 20, 23, 50),
            batch_id=batch.id,
            job_version_id=job_version.id,
            suffix="ctx",
        )
        db.flush()
        result = _add_result(db, task=task, candidate_code="CAND-CTX-001")
        thread = AgentThread(
            thread_code="THREAD-ENTITY-CTX",
            user_id=1,
            job_id=job.id,
            task_id=task.id,
            candidate_code="CAND-CTX-001",
        )
        db.add(thread)
        db.commit()

        payload = AgentMessageRequest(
            message="最近一个任务",
            context=AgentContext(result_id=f"RESULT-{result.id}"),
        )
        context = _merge_context(db, thread, payload)
        assert context["task_id"] == "TASK-CTX-001"
        assert context["resolved_reference"] == "task"
        assert context["result_id"] is None
        assert context["candidate_code"] is None
        assert thread.candidate_code is None
    finally:
        db.close()
        engine.dispose()
