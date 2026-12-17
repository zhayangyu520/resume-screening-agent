"""任务结果导出测试：CSV、JSON、PDF、内容一致性、权限、状态守卫与审计。"""

from __future__ import annotations

import csv
import io
import json
from hashlib import sha256

import pymupdf
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.session import get_db
from app.main import app
from app.models import (
    AuditEvent,
    Base,
    Evidence,
    Job,
    JobVersion,
    Resume,
    ResumeBatch,
    ResumeSensitive,
    ResumeVersion,
    ScreeningResult,
    ScreeningTask,
    StoredFile,
)
from app.schemas.contracts import UserRole
from app.services.auth import create_user

PASSWORD = "StrongPass123"
SENSITIVE_VALUES = [
    "SENSITIVE_NAME_SENTINEL",
    "SENSITIVE_PHONE_SENTINEL",
    "SENSITIVE_EMAIL_SENTINEL",
]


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


def _login(client: TestClient) -> dict[str, str]:
    response = client.post(
        "/api/v1/auth/login",
        json={"username": "export_recruiter", "password": PASSWORD},
    )
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _seed_export_task(db_session):
    """构造已完成任务、两条结果、证据和敏感信息哨兵。"""

    user = create_user(db_session, "export_recruiter", PASSWORD, UserRole.RECRUITER)
    job = Job(job_code="JOB-EXPORT-001", title="导出验收岗位", created_by=user.id)
    db_session.add(job)
    db_session.flush()
    job_version = JobVersion(
        job_id=job.id,
        version_no=1,
        jd_raw="本科，3 年经验，熟悉 Java、MySQL",
        parsed_jd_json=None,
        rule_version="rules-v1",
        is_active=True,
        created_by=user.id,
    )
    batch = ResumeBatch(
        batch_code="BATCH-EXPORT-001",
        job_id=job.id,
        created_by=user.id,
        status="created",
    )
    db_session.add_all([job_version, batch])
    db_session.flush()

    files = [
        StoredFile(
            file_code="FILE-EXPORT-001",
            batch_id=batch.id,
            original_name="export_strong.md",
            object_key="export/strong",
            sha256="a" * 64,
            size_bytes=100,
            mime_type="text/markdown",
            upload_status="stored",
            uploaded_by=user.id,
        ),
        StoredFile(
            file_code="FILE-EXPORT-002",
            batch_id=batch.id,
            original_name="export_weak.md",
            object_key="export/weak",
            sha256="b" * 64,
            size_bytes=100,
            mime_type="text/markdown",
            upload_status="stored",
            uploaded_by=user.id,
        ),
    ]
    db_session.add_all(files)
    db_session.flush()

    resumes = [
        Resume(candidate_code="CAND-FILE-EXPORT-001", batch_id=batch.id, current_version_no=1),
        Resume(candidate_code="CAND-FILE-EXPORT-002", batch_id=batch.id, current_version_no=1),
    ]
    db_session.add_all(resumes)
    db_session.flush()
    versions = [
        ResumeVersion(
            resume_id=resumes[0].id,
            version_no=1,
            source_file_id=files[0].id,
            parsed_json={"skills": ["Java"]},
            parse_status="success",
            model_version="deepseek-chat",
            prompt_version="v1",
        ),
        ResumeVersion(
            resume_id=resumes[1].id,
            version_no=1,
            source_file_id=files[1].id,
            parsed_json={"skills": []},
            parse_status="partial",
            model_version="deepseek-chat",
            prompt_version="v1",
        ),
    ]
    db_session.add_all(versions)
    db_session.flush()
    db_session.add(
        ResumeSensitive(
            resume_id=resumes[0].id,
            name_encrypted=SENSITIVE_VALUES[0],
            phone_encrypted=SENSITIVE_VALUES[1],
            email_encrypted=SENSITIVE_VALUES[2],
        )
    )
    task = ScreeningTask(
        task_code="TASK-EXPORT-001",
        job_version_id=job_version.id,
        resume_batch_id=batch.id,
        status="completed",
        progress=1.0,
        model_version="deepseek-chat",
        prompt_version="v1",
        rule_version="rules-v1",
        weight_version="weights-v1",
        input_hash="c" * 64,
        idempotency_key="idem-export-001",
        created_by=user.id,
    )
    db_session.add(task)
    db_session.flush()
    strong_result = ScreeningResult(
        task_id=task.id,
        resume_version_id=versions[0].id,
        candidate_code=resumes[0].candidate_code,
        eligibility="eligible",
        human_disposition="shortlisted",
        total_score=93.0,
        skill_score=92.0,
        experience_score=95.0,
        project_score=91.0,
        evidence_coverage=0.75,
        ranking_reasons_json=["Java、MySQL直接命中", "项目证据充分"],
        skill_matches_json=[],
        hard_conditions_json=[],
        profile_summary="画像摘要：技能与项目均有证据",
    )
    weak_result = ScreeningResult(
        task_id=task.id,
        resume_version_id=versions[1].id,
        candidate_code=resumes[1].candidate_code,
        eligibility="rejected",
        human_disposition="rejected_by_human",
        total_score=45.0,
        skill_score=40.0,
        experience_score=50.0,
        project_score=45.0,
        evidence_coverage=0.25,
        ranking_reasons_json=["学历不匹配"],
        skill_matches_json=[],
        hard_conditions_json=[],
        profile_summary="画像摘要：基础字段完整",
    )
    db_session.add_all([strong_result, weak_result])
    db_session.flush()
    db_session.add(
        Evidence(
            task_id=task.id,
            result_id=strong_result.id,
            field_key="skills[0]",
            quote="Java、MySQL 直接证据",
            paragraph_no=6,
            source_file_id=files[0].id,
            source_file_hash="DOC-EXPORT-001",
            source_type="system",
        )
    )
    db_session.commit()
    return user, task


def test_exports_three_formats_match_results_and_audit(client: TestClient, db_session) -> None:
    """CSV/JSON/PDF 均返回可解析内容，导出动作写审计且不含敏感字段。"""

    user, task = _seed_export_task(db_session)
    headers = _login(client)
    trace_csv = "TRC-EXPORT00000001"
    trace_json = "TRC-EXPORT00000002"
    trace_pdf = "TRC-EXPORT00000003"

    csv_response = client.get(
        f"/api/v1/screening-tasks/{task.task_code}/export.csv",
        headers={**headers, "X-Trace-ID": trace_csv},
    )
    assert csv_response.status_code == 200
    assert csv_response.headers["content-type"].startswith("text/csv")
    assert csv_response.headers["content-disposition"] == (
        'attachment; filename="screening_TASK-EXPORT-001_results.csv"'
    )
    assert csv_response.headers["cache-control"] == "no-store"
    assert csv_response.headers["x-content-type-options"] == "nosniff"
    assert csv_response.headers["x-trace-id"] == trace_csv
    assert csv_response.content.startswith(b"\xef\xbb\xbf")
    csv_rows = list(csv.DictReader(io.StringIO(csv_response.content.decode("utf-8-sig"))))
    assert len(csv_rows) == 2
    assert [row["candidate_code"] for row in csv_rows] == [
        "CAND-FILE-EXPORT-001",
        "CAND-FILE-EXPORT-002",
    ]
    assert csv_rows[0]["task_id"] == "TASK-EXPORT-001"
    assert csv_rows[0]["job_version_id"] == "JOB-EXPORT-001:v1"
    assert csv_rows[0]["batch_code"] == "BATCH-EXPORT-001"
    assert csv_rows[0]["model_version"] == "deepseek-chat"
    assert csv_rows[0]["weight_version"] == "weights-v1"
    assert csv_rows[0]["exported_by"] == "export_recruiter"
    assert csv_rows[0]["rank_no"] == "1"
    assert csv_rows[0]["total_score"] == "93.00"
    assert csv_rows[0]["skill_score"] == "92.00"
    assert csv_rows[0]["skill_weight"] == "0.50"
    assert csv_rows[0]["evidence_count"] == "1"
    assert csv_rows[0]["evidence_ids"].startswith("EVID-")
    assert csv_rows[0]["eligibility_label"] == "主排序"
    assert csv_rows[0]["human_disposition_label"] == "已入围"
    assert csv_rows[1]["eligibility_label"] == "不匹配"
    assert csv_rows[1]["human_disposition_label"] == "人工拒绝"
    csv_text = csv_response.content.decode("utf-8-sig")
    assert all(value not in csv_text for value in SENSITIVE_VALUES)

    json_response = client.get(
        f"/api/v1/screening-tasks/{task.task_code}/export.json",
        headers={**headers, "X-Trace-ID": trace_json},
    )
    assert json_response.status_code == 200
    assert json_response.headers["content-type"].startswith("application/json")
    payload = json.loads(json_response.content.decode("utf-8"))
    assert payload["export_version"] == "v1"
    assert payload["exported_by"]["username"] == "export_recruiter"
    assert payload["task"]["task_id"] == "TASK-EXPORT-001"
    assert payload["task"]["status"] == "completed"
    assert payload["task"]["job_title"] == "导出验收岗位"
    assert payload["task"]["snapshot"]["job_version_id"] == "JOB-EXPORT-001:v1"
    assert payload["task"]["snapshot"]["weight_version"] == "weights-v1"
    assert payload["result_count"] == 2
    assert payload["items"][0]["rank_no"] == 1
    assert payload["items"][0]["scores"]["total_score"] == 93.0
    assert payload["items"][0]["evidence"][0]["evidence_id"].startswith("EVID-")
    assert payload["items"][1]["human_disposition"] == "rejected_by_human"
    json_text = json_response.content.decode("utf-8")
    assert all(value not in json_text for value in SENSITIVE_VALUES)

    pdf_response = client.get(
        f"/api/v1/screening-tasks/{task.task_code}/report.pdf",
        headers={**headers, "X-Trace-ID": trace_pdf},
    )
    assert pdf_response.status_code == 200
    assert pdf_response.headers["content-type"] == "application/pdf"
    assert pdf_response.headers["content-disposition"] == (
        'attachment; filename="screening_TASK-EXPORT-001_report.pdf"'
    )
    assert pdf_response.content.startswith(b"%PDF")
    pdf_document = pymupdf.open(stream=pdf_response.content, filetype="pdf")
    try:
        assert pdf_document.page_count >= 1
        pdf_text = "\n".join(page.get_text() for page in pdf_document)
    finally:
        pdf_document.close()
    assert "智能简历筛选报告" in pdf_text
    assert "TASK-EXPORT-001" in pdf_text
    assert "CAND-FILE-EXPORT-001" in pdf_text
    assert "Java、MySQL直接命中" in pdf_text
    assert "export_recruiter" in pdf_text
    assert all(value not in pdf_text for value in SENSITIVE_VALUES)

    events = list(
        db_session.scalars(
            select(AuditEvent)
            .where(AuditEvent.action == "screening_task.exported")
            .order_by(AuditEvent.id)
        )
    )
    assert len(events) == 3
    assert [event.detail_json["format"] for event in events] == ["csv", "json", "pdf"]
    assert all(event.actor_id == user.id for event in events)
    assert all(event.entity_id == task.task_code for event in events)
    assert all(event.input_hash == task.input_hash for event in events)
    assert events[0].request_id == trace_csv
    assert events[1].request_id == trace_json
    assert events[2].request_id == trace_pdf
    assert events[0].output_hash == sha256(csv_response.content).hexdigest()
    assert events[1].output_hash == sha256(json_response.content).hexdigest()
    assert events[2].output_hash == sha256(pdf_response.content).hexdigest()
    assert [event.detail_json["row_count"] for event in events] == [2, 2, 2]


def test_export_requires_login_allows_partial_and_rejects_incomplete(
    client: TestClient, db_session
) -> None:
    """未登录拒绝；运行中任务拒绝导出；部分成功任务允许导出；不存在返回 404。"""

    _, task = _seed_export_task(db_session)
    unauth = client.get(f"/api/v1/screening-tasks/{task.task_code}/export.json")
    assert unauth.status_code == 401

    headers = _login(client)
    task.status = "running"
    db_session.commit()
    running = client.get(
        f"/api/v1/screening-tasks/{task.task_code}/export.csv",
        headers=headers,
    )
    assert running.status_code == 409
    assert running.json()["detail"] == "只有已完成的任务可以导出结果"
    assert db_session.scalar(select(func.count()).select_from(AuditEvent).where(
        AuditEvent.action == "screening_task.exported"
    )) == 0

    task.status = "completed_with_errors"
    db_session.commit()
    partial = client.get(
        f"/api/v1/screening-tasks/{task.task_code}/export.json",
        headers=headers,
    )
    assert partial.status_code == 200
    assert partial.json()["task"]["status"] == "completed_with_errors"

    missing = client.get(
        "/api/v1/screening-tasks/TASK-NOT-FOUND/report.pdf",
        headers=headers,
    )
    assert missing.status_code == 404
    assert missing.json()["detail"] == "筛选任务不存在"