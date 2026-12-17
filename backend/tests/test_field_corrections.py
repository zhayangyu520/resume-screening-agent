"""字段人工补录测试：新简历版本、旧任务不变、修正历史、复核动作与审计。"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.security import create_access_token
from app.db.session import get_db
from app.main import app
from app.models import (
    AuditEvent,
    Base,
    Job,
    JobVersion,
    Resume,
    ResumeBatch,
    ResumeCorrection,
    ResumeVersion,
    ReviewAction,
    ScreeningResult,
    ScreeningTask,
    StoredFile,
    User,
)
from app.schemas.contracts import UserRole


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


def _bearer(user: User) -> dict[str, str]:
    token = create_access_token(user.id, user.username, user.role)
    return {"Authorization": f"Bearer {token}"}


def _seed(db_session):
    recruiter = User(
        username="correction_recruiter", password_hash="unused", role=UserRole.RECRUITER.value
    )
    reviewer = User(
        username="correction_reviewer", password_hash="unused", role=UserRole.REVIEWER.value
    )
    db_session.add_all([recruiter, reviewer])
    db_session.flush()

    job = Job(job_code="JOB-CORRECTION-001", title="字段补录验收岗位", created_by=recruiter.id)
    db_session.add(job)
    db_session.flush()
    job_version = JobVersion(
        job_id=job.id,
        version_no=1,
        jd_raw="本科，3 年经验，熟悉 Java",
        parsed_jd_json=None,
        rule_version="rules-v1",
        is_active=True,
        created_by=recruiter.id,
    )
    batch = ResumeBatch(
        batch_code="BATCH-CORRECTION-001",
        job_id=job.id,
        created_by=recruiter.id,
        status="created",
    )
    db_session.add_all([job_version, batch])
    db_session.flush()
    stored_file = StoredFile(
        file_code="FILE-CORRECTION-001",
        batch_id=batch.id,
        original_name="correction.md",
        object_key="correction/source",
        sha256="a" * 64,
        size_bytes=128,
        mime_type="text/markdown",
        upload_status="stored",
        uploaded_by=recruiter.id,
    )
    db_session.add(stored_file)
    db_session.flush()
    resume = Resume(
        candidate_code="CAND-FILE-CORRECTION-001",
        batch_id=batch.id,
        current_version_no=1,
    )
    db_session.add(resume)
    db_session.flush()
    parsed = {
        "resume_version_id": "CAND-FILE-CORRECTION-001:v1",
        "preferred_city": None,
        "job_intent": "Java 后端开发",
        "education": [
            {
                "school": "测试大学",
                "degree": None,
                "major": "计算机科学",
                "start_date": "2017-09",
                "end_date": "2021-06",
                "graduation_year": None,
                "evidence": [],
            }
        ],
        "experiences": [],
        "projects": [],
        "skills": [{"name": "Java", "context": "课程项目", "evidence": []}],
        "certificates": [],
        "missing_fields": ["education.degree", "certificates"],
        "parse_status": "partial",
    }
    old_version = ResumeVersion(
        resume_id=resume.id,
        version_no=1,
        source_file_id=stored_file.id,
        parsed_json=parsed,
        parse_status="partial",
        missing_fields_json=["education.degree", "certificates"],
        model_version="deepseek-chat",
        prompt_version="v1",
    )
    db_session.add(old_version)
    db_session.flush()
    task = ScreeningTask(
        task_code="TASK-CORRECTION-001",
        job_version_id=job_version.id,
        resume_batch_id=batch.id,
        status="completed",
        progress=1.0,
        model_version="deepseek-chat",
        prompt_version="v1",
        rule_version="rules-v1",
        weight_version="weights-v1",
        input_hash="e" * 64,
        idempotency_key="idem-correction-001",
        created_by=recruiter.id,
    )
    db_session.add(task)
    db_session.flush()
    result = ScreeningResult(
        task_id=task.id,
        resume_version_id=old_version.id,
        candidate_code=resume.candidate_code,
        eligibility="review_required",
        human_disposition="unreviewed",
        total_score=None,
        skill_score=None,
        experience_score=None,
        project_score=None,
        evidence_coverage=0.0,
        ranking_reasons_json=["学历缺失，需人工核验"],
        skill_matches_json=[],
        hard_conditions_json=[],
        profile_summary=None,
    )
    db_session.add(result)
    db_session.commit()
    return {
        "recruiter": recruiter,
        "reviewer": reviewer,
        "resume": resume,
        "old_version": old_version,
        "task": task,
        "result": result,
        "headers": _bearer(reviewer),
    }


def test_field_correction_creates_new_version_and_preserves_old_task(
    client: TestClient, db_session
) -> None:
    """补录学历后生成 v2，旧结果仍绑定 v1，并落地修正记录、复核动作和审计。"""

    seeded = _seed(db_session)
    result_id = f"RESULT-{seeded['result'].id}"
    old_version_id = seeded["old_version"].id
    old_parsed = dict(seeded["old_version"].parsed_json)
    trace_id = "TRC-CORRECTION0001"

    response = client.post(
        f"/api/v1/screening-results/{result_id}/field-corrections",
        headers={**seeded["headers"], "X-Trace-ID": trace_id},
        json={
            "field_path": "education.degree",
            "new_value": "本科",
            "reason": "人工核对毕业证书后补录",
            "expected_version_no": 1,
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["result_id"] == result_id
    assert body["field_path"] == "education.degree"
    assert body["old_value"] is None
    assert body["new_value"] == "本科"
    assert body["previous_version_no"] == 1
    assert body["new_version_no"] == 2
    assert body["actor"] == "correction_reviewer"
    assert body["reason"] == "人工核对毕业证书后补录"
    assert body["correction_id"].startswith("CORR-")
    assert body["action_id"].startswith("ACTION-")

    db_session.expire_all()
    old_version = db_session.get(ResumeVersion, old_version_id)
    assert old_version is not None
    assert old_version.parsed_json == old_parsed
    assert old_version.parse_status == "partial"
    assert old_version.missing_fields_json == ["education.degree", "certificates"]

    new_version = db_session.scalar(
        select(ResumeVersion).where(
            ResumeVersion.resume_id == seeded["resume"].id,
            ResumeVersion.version_no == 2,
        )
    )
    assert new_version is not None
    assert new_version.parsed_json["education"][0]["degree"] == "本科"
    assert new_version.parsed_json["missing_fields"] == ["certificates"]
    assert new_version.parse_status == "partial"
    assert db_session.get(Resume, seeded["resume"].id).current_version_no == 2

    result_row = db_session.get(ScreeningResult, seeded["result"].id)
    assert result_row is not None
    assert result_row.resume_version_id == old_version_id
    assert result_row.eligibility == "review_required"
    assert result_row.human_disposition == "unreviewed"

    correction = db_session.scalar(select(ResumeCorrection))
    assert correction is not None
    assert correction.resume_id == seeded["resume"].id
    assert correction.resume_version_id == old_version_id
    assert correction.field_path == "education.degree"
    assert correction.old_value_json is None
    assert correction.new_value_json == "本科"
    assert correction.reason == "人工核对毕业证书后补录"
    assert correction.actor_id == seeded["reviewer"].id

    action = db_session.scalar(
        select(ReviewAction).where(ReviewAction.action_type == "field_correction")
    )
    assert action is not None
    assert action.old_value_json["resume_version_no"] == 1
    assert action.new_value_json["resume_version_no"] == 2
    assert action.reason == "人工核对毕业证书后补录"

    audit = db_session.scalar(
        select(AuditEvent).where(AuditEvent.action == "resume.field_corrected")
    )
    assert audit is not None
    assert audit.entity_id == seeded["resume"].candidate_code
    assert audit.task_id == seeded["task"].id
    assert audit.request_id == trace_id
    assert audit.detail_json["field_path"] == "education.degree"
    assert audit.detail_json["previous_version_no"] == 1
    assert audit.detail_json["new_version_no"] == 2
    assert "本科" not in str(audit.detail_json)
    assert "毕业证书" not in str(audit.detail_json)

    history = client.get(
        f"/api/v1/screening-results/{result_id}/field-corrections",
        headers=seeded["headers"],
    )
    assert history.status_code == 200
    items = history.json()
    assert len(items) == 1
    assert items[0]["correction_id"] == body["correction_id"]
    assert items[0]["old_value"] is None
    assert items[0]["new_value"] == "本科"
    assert items[0]["previous_version_no"] == 1
    assert items[0]["new_version_no"] == 2
    assert items[0]["actor"] == "correction_reviewer"
    assert items[0]["reason"] == "人工核对毕业证书后补录"
    assert items[0]["created_at"]

    queue = client.get(
        "/api/v1/review-queue",
        params={"task_code": seeded["task"].task_code, "anomaly_type": "missing_field"},
        headers=seeded["headers"],
    )
    assert queue.status_code == 200
    assert queue.json()["items"][0]["status"] == "in_review"


def test_field_correction_collection_and_error_guards(client: TestClient, db_session) -> None:
    """技能/证书列表补录支持系统分隔文本；未登录、旧版本、敏感值和非法路径被拒。"""

    seeded = _seed(db_session)
    result_id = f"RESULT-{seeded['result'].id}"
    headers = seeded["headers"]

    unauth = client.post(
        f"/api/v1/screening-results/{result_id}/field-corrections",
        json={
            "field_path": "certificates",
            "new_value": ["PMP"],
            "reason": "补录证书",
            "expected_version_no": 1,
        },
    )
    assert unauth.status_code == 401

    sensitive = client.post(
        f"/api/v1/screening-results/{result_id}/field-corrections",
        headers=headers,
        json={
            "field_path": "preferred_city",
            "new_value": "13800138000",
            "reason": "测试敏感值",
            "expected_version_no": 1,
        },
    )
    assert sensitive.status_code == 422
    assert "敏感" in sensitive.json()["detail"] or "手机号" in sensitive.json()["detail"]

    unsupported = client.post(
        f"/api/v1/screening-results/{result_id}/field-corrections",
        headers=headers,
        json={
            "field_path": "name",
            "new_value": "张三",
            "reason": "非法字段",
            "expected_version_no": 1,
        },
    )
    assert unsupported.status_code == 422

    no_change = client.post(
        f"/api/v1/screening-results/{result_id}/field-corrections",
        headers=headers,
        json={
            "field_path": "education.school",
            "new_value": "测试大学",
            "reason": "重复值",
            "expected_version_no": 1,
        },
    )
    assert no_change.status_code == 409

    certificates = client.post(
        f"/api/v1/screening-results/{result_id}/field-corrections",
        headers=headers,
        json={
            "field_path": "certificates",
            "new_value": ["PMP", "系统架构设计师"],
            "reason": "补录证书名称",
            "expected_version_no": 1,
        },
    )
    assert certificates.status_code == 200
    assert certificates.json()["old_value"] == []
    assert certificates.json()["new_value"] == ["PMP", "系统架构设计师"]
    assert certificates.json()["new_version_no"] == 2

    stale = client.post(
        f"/api/v1/screening-results/{result_id}/field-corrections",
        headers=headers,
        json={
            "field_path": "preferred_city",
            "new_value": "上海",
            "reason": "旧版本提交",
            "expected_version_no": 1,
        },
    )
    assert stale.status_code == 409
    assert stale.json()["detail"] == "简历已有更新版本，请刷新后再提交"

def test_subfield_correction_clears_bare_collection_missing_marker(
    client: TestClient, db_session
) -> None:
    """真实缺失字段包含整项 education 时，补录 education.degree 应清除该标记。"""

    seeded = _seed(db_session)
    old_version = db_session.get(ResumeVersion, seeded["old_version"].id)
    assert old_version is not None
    parsed = dict(old_version.parsed_json or {})
    parsed["education"] = []
    old_version.parsed_json = parsed
    old_version.missing_fields_json = ["education", "certificates"]
    db_session.commit()

    result_id = f"RESULT-{seeded['result'].id}"
    response = client.post(
        f"/api/v1/screening-results/{result_id}/field-corrections",
        headers=seeded["headers"],
        json={
            "field_path": "education.degree",
            "new_value": "本科",
            "reason": "补录空教育经历中的学历",
            "expected_version_no": 1,
        },
    )
    assert response.status_code == 200
    assert response.json()["new_version_no"] == 2
    new_version = db_session.scalar(
        select(ResumeVersion).where(
            ResumeVersion.resume_id == seeded["resume"].id,
            ResumeVersion.version_no == 2,
        )
    )
    assert new_version is not None
    assert new_version.missing_fields_json == ["certificates"]
    assert new_version.parsed_json["education"][0]["degree"] == "本科"
