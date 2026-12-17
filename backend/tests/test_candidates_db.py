"""候选人详情数据库查询、历史任务定位和敏感字段隔离测试。"""

import hashlib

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
from app.models.resume import Resume, ResumeBatch, ResumeVersion, StoredFile
from app.models.screening import Evidence, ScreeningResult, ScreeningTask
from app.models.user import User
from app.schemas.contracts import UserRole
from app.services.auth import create_user

PASSWORD = "StrongPass123"
CANDIDATE_CODE = "CAND-0001"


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
    create_user(db_session, "candidate_recruiter", PASSWORD, UserRole.RECRUITER)
    return _login(client, "candidate_recruiter")


def _seed_candidate_data(db_session, user_id: int) -> dict[str, str | int]:
    job = Job(job_code="JOB-CAND-001", title="Java 后端工程师", created_by=user_id)
    db_session.add(job)
    db_session.flush()

    job_version = JobVersion(
        job_id=job.id,
        version_no=1,
        jd_raw="本科，3 年经验，熟悉 Java、Spring Boot、MySQL",
        rule_version="rules-v1",
        is_active=True,
        created_by=user_id,
    )
    batch = ResumeBatch(
        batch_code="BATCH-CAND-001",
        job_id=job.id,
        created_by=user_id,
        status="created",
    )
    db_session.add_all([job_version, batch])
    db_session.flush()

    stored_file = StoredFile(
        file_code="FILE-CAND-001",
        batch_id=batch.id,
        original_name="candidate_0001.pdf",
        object_key="resumes/ff/candidate_0001.pdf",
        sha256="a" * 64,
        size_bytes=1024,
        mime_type="application/pdf",
        upload_status="stored",
        uploaded_by=user_id,
    )
    db_session.add(stored_file)
    db_session.flush()

    resume = Resume(candidate_code=CANDIDATE_CODE, batch_id=batch.id, current_version_no=1)
    db_session.add(resume)
    db_session.flush()

    parsed_json = {
        "resume_version_id": "ignored-client-id",
        "preferred_city": "上海",
        "job_intent": "Java 后端开发",
        "education": [],
        "experiences": [],
        "projects": [],
        "skills": [{"name": "Java", "context": "订单系统", "evidence": []}],
        "certificates": [],
        "missing_fields": [],
        "parse_status": "success",
        "name": "张三",
        "phone": "13800138000",
        "email": "zhangsan@example.com",
    }
    resume_version = ResumeVersion(
        resume_id=resume.id,
        version_no=1,
        source_file_id=stored_file.id,
        parsed_json=parsed_json,
        parse_status="success",
        missing_fields_json=[],
        model_version="deepseek-chat",
        prompt_version="v1",
    )
    db_session.add(resume_version)
    db_session.flush()

    historical_task = ScreeningTask(
        task_code="TASK-HIST-001",
        job_version_id=job_version.id,
        resume_batch_id=batch.id,
        status="completed",
        progress=1.0,
        model_version="deepseek-chat",
        prompt_version="v1",
        rule_version="rules-v1",
        weight_version="weights-v1",
        input_hash="b" * 64,
        idempotency_key="candidate-history-001",
        created_by=user_id,
    )
    latest_task = ScreeningTask(
        task_code="TASK-LATEST-002",
        job_version_id=job_version.id,
        resume_batch_id=batch.id,
        status="completed",
        progress=1.0,
        model_version="deepseek-chat",
        prompt_version="v1",
        rule_version="rules-v1",
        weight_version="weights-v1",
        input_hash="c" * 64,
        idempotency_key="candidate-latest-002",
        created_by=user_id,
    )
    db_session.add_all([historical_task, latest_task])
    db_session.flush()

    historical_result = ScreeningResult(
        task_id=historical_task.id,
        resume_version_id=resume_version.id,
        candidate_code=CANDIDATE_CODE,
        eligibility="eligible",
        human_disposition="unreviewed",
        total_score=61.0,
        skill_score=60.0,
        experience_score=62.0,
        project_score=61.0,
        evidence_coverage=0.7,
        ranking_reasons_json=["历史任务结果"],
        skill_matches_json=[
            {
                "skill": "Java",
                "status": "direct",
                "evidence_ids": [],
                "explanation": "历史任务直接命中",
            }
        ],
        hard_conditions_json=[
            {
                "rule_id": "edu-001",
                "type": "education",
                "result": "pass",
                "expected": "本科",
                "actual": "本科",
                "evidence_ids": [],
                "reason": "学历满足要求",
            }
        ],
        profile_summary="历史任务画像",
    )
    latest_result = ScreeningResult(
        task_id=latest_task.id,
        resume_version_id=resume_version.id,
        candidate_code=CANDIDATE_CODE,
        eligibility="eligible",
        human_disposition="unreviewed",
        total_score=92.5,
        skill_score=94.0,
        experience_score=90.0,
        project_score=92.0,
        evidence_coverage=0.95,
        ranking_reasons_json=["最新任务结果"],
        skill_matches_json=[
            {
                "skill": "Java",
                "status": "direct",
                "evidence_ids": [],
                "explanation": "最新任务直接命中",
            },
            {
                "skill": "MySQL",
                "status": "adjacent",
                "evidence_ids": [],
                "explanation": "存在数据库使用经历",
            },
        ],
        hard_conditions_json=[
            {
                "rule_id": "edu-001",
                "type": "education",
                "result": "pass",
                "expected": "本科",
                "actual": "本科",
                "evidence_ids": [],
                "reason": "学历满足要求",
            }
        ],
        profile_summary="最新任务画像",
    )
    db_session.add_all([historical_result, latest_result])
    db_session.flush()

    evidence = Evidence(
        task_id=latest_task.id,
        result_id=latest_result.id,
        field_key="skills[0].name",
        quote="使用 Java 开发订单系统",
        page_no=1,
        paragraph_no=2,
        source_file_hash="a" * 64,
        source_type="model",
    )
    db_session.add(evidence)
    db_session.commit()
    return {
        "task_historical": historical_task.task_code,
        "task_latest": latest_task.task_code,
        "job_version_id": job_version.id,
        "batch_id": batch.id,
        "stored_file_id": stored_file.id,
        "candidate_code": CANDIDATE_CODE,
    }


def _seed_unparsed_candidate(db_session) -> str:
    resume = Resume(
        candidate_code="CAND-PENDING-002",
        batch_id=db_session.scalar(select(ResumeBatch.id).limit(1)),
        current_version_no=1,
    )
    db_session.add(resume)
    db_session.flush()

    source_file_id = db_session.scalar(select(StoredFile.id).limit(1))
    pending_version = ResumeVersion(
        resume_id=resume.id,
        version_no=1,
        source_file_id=source_file_id,
        parsed_json=None,
        parse_status="pending",
        missing_fields_json=[],
    )
    db_session.add(pending_version)
    db_session.flush()

    task = db_session.scalar(select(ScreeningTask).limit(1))
    db_session.add(
        ScreeningResult(
            task_id=task.id,
            resume_version_id=pending_version.id,
            candidate_code=resume.candidate_code,
            eligibility="review_required",
            human_disposition="unreviewed",
            evidence_coverage=0.0,
        )
    )
    db_session.commit()
    return resume.candidate_code


def test_candidate_detail_reads_latest_mysql_result(
    client: TestClient,
    db_session,
    recruiter_headers,
) -> None:
    user_id = db_session.scalar(select(User.id).where(User.username == "candidate_recruiter"))
    seeded = _seed_candidate_data(db_session, user_id)

    assert client.get(f"/api/v1/candidates/{CANDIDATE_CODE}").status_code == 401

    response = client.get(
        f"/api/v1/candidates/{CANDIDATE_CODE}",
        headers=recruiter_headers,
    )
    assert response.status_code == 200
    body = response.json()
    assert body["result"]["task_id"] == seeded["task_latest"]
    assert body["result"]["scores"]["total_score"] == 92.5
    assert body["result"]["skill_matches"][0]["skill"] == "Java"
    assert body["result"]["skill_matches"][1]["skill"] == "MySQL"
    assert body["result"]["hard_conditions"][0]["rule_id"] == "edu-001"
    assert body["resume"]["resume_version_id"] == f"{CANDIDATE_CODE}:v1"
    assert body["resume"]["skills"][0]["name"] == "Java"
    assert "name" not in body["resume"]
    assert "phone" not in body["resume"]
    assert "email" not in body["resume"]
    assert "张三" not in response.text
    assert "13800138000" not in response.text
    assert "zhangsan@example.com" not in response.text


def test_candidate_detail_supports_historical_task(
    client: TestClient,
    db_session,
    recruiter_headers,
) -> None:
    user_id = db_session.scalar(select(User.id).where(User.username == "candidate_recruiter"))
    seeded = _seed_candidate_data(db_session, user_id)

    latest = client.get(
        f"/api/v1/candidates/{CANDIDATE_CODE}",
        headers=recruiter_headers,
    )
    assert latest.status_code == 200
    assert latest.json()["result"]["task_id"] == seeded["task_latest"]

    historical = client.get(
        f"/api/v1/candidates/{CANDIDATE_CODE}",
        headers=recruiter_headers,
        params={"task_code": seeded["task_historical"]},
    )
    assert historical.status_code == 200
    body = historical.json()
    assert body["result"]["task_id"] == seeded["task_historical"]
    assert body["result"]["scores"]["total_score"] == 61.0
    assert body["result"]["skill_matches"][0]["explanation"] == "历史任务直接命中"


def test_candidate_detail_returns_404_for_missing_data(
    client: TestClient,
    db_session,
    recruiter_headers,
) -> None:
    user_id = db_session.scalar(select(User.id).where(User.username == "candidate_recruiter"))
    _seed_candidate_data(db_session, user_id)

    missing_candidate = client.get(
        "/api/v1/candidates/CAND-NOT-FOUND",
        headers=recruiter_headers,
    )
    assert missing_candidate.status_code == 404
    assert missing_candidate.json()["detail"] == "候选人结果不存在"

    missing_task = client.get(
        f"/api/v1/candidates/{CANDIDATE_CODE}",
        headers=recruiter_headers,
        params={"task_code": "TASK-NOT-FOUND"},
    )
    assert missing_task.status_code == 404
    assert missing_task.json()["detail"] == "筛选任务不存在"


def test_candidate_detail_returns_409_when_resume_pending(
    client: TestClient,
    db_session,
    recruiter_headers,
) -> None:
    user_id = db_session.scalar(select(User.id).where(User.username == "candidate_recruiter"))
    _seed_candidate_data(db_session, user_id)
    pending_code = _seed_unparsed_candidate(db_session)

    response = client.get(
        f"/api/v1/candidates/{pending_code}",
        headers=recruiter_headers,
    )
    assert response.status_code == 409
    assert response.json()["detail"] == "候选人简历尚未解析完成"


def test_candidate_source_file_download_returns_original_bytes(
    client: TestClient,
    db_session,
    recruiter_headers,
    monkeypatch,
) -> None:
    """候选人详情可按 task_code 下载对应原始文件，且不暴露内部对象路径。"""

    user_id = db_session.scalar(select(User.id).where(User.username == "candidate_recruiter"))
    seeded = _seed_candidate_data(db_session, user_id)
    original = b"%PDF-1.4\noriginal source\n%%EOF\n"
    stored = db_session.get(StoredFile, seeded["stored_file_id"])
    stored.sha256 = hashlib.sha256(original).hexdigest()
    stored.size_bytes = len(original)
    db_session.commit()
    monkeypatch.setattr("app.services.files.read_bytes", lambda _key: original)

    response = client.get(
        f"/api/v1/candidates/{CANDIDATE_CODE}/source-file",
        headers=recruiter_headers,
        params={"task_code": seeded["task_historical"]},
    )
    assert response.status_code == 200
    assert response.content == original
    assert response.headers["content-type"].startswith("application/pdf")
    assert "attachment" in response.headers["content-disposition"]
    assert "candidate_0001.pdf" in response.headers["content-disposition"]
    assert "resumes/ff/" not in response.text
    event = db_session.scalar(select(AuditEvent).where(AuditEvent.action == "file.downloaded"))
    assert event is not None
    assert event.entity_id == "FILE-CAND-001"
