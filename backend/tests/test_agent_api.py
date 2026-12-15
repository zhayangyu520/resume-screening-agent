"""Agent 会话、MySQL 只读工具、权限和轨迹落库测试。"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.session import get_db
from app.main import app
from app.models import Base
from app.models.agent import AgentMessage, AgentThread, ToolInvocation
from app.models.audit import AuditEvent
from app.models.job import Job, JobVersion
from app.models.resume import Resume, ResumeBatch, ResumeVersion, StoredFile
from app.models.screening import Evidence, ScreeningResult, ScreeningTask
from app.models.user import User
from app.schemas.contracts import UserRole
from app.services.auth import create_user

PASSWORD = "StrongPass123"
CANDIDATE_CODE = "CAND-AGENT-001"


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
    create_user(db_session, "agent_recruiter", PASSWORD, UserRole.RECRUITER)
    return _login(client, "agent_recruiter")


@pytest.fixture()
def reviewer_headers(client: TestClient, db_session) -> dict[str, str]:
    create_user(db_session, "agent_reviewer", PASSWORD, UserRole.REVIEWER)
    return _login(client, "agent_reviewer")


def _seed_agent_data(db_session) -> dict[str, str | int]:
    recruiter = db_session.scalar(select(User).where(User.username == "agent_recruiter"))
    job = Job(job_code="JOB-AGENT-001", title="Java 后端工程师", created_by=recruiter.id)
    db_session.add(job)
    db_session.flush()

    job_version = JobVersion(
        job_id=job.id,
        version_no=1,
        jd_raw="本科，3 年经验，熟悉 Java 和 Spring Boot",
        rule_version="rules-v1",
        is_active=True,
        created_by=recruiter.id,
    )
    batch = ResumeBatch(
        batch_code="BATCH-AGENT-001",
        job_id=job.id,
        created_by=recruiter.id,
        status="created",
    )
    db_session.add_all([job_version, batch])
    db_session.flush()

    stored_file = StoredFile(
        file_code="FILE-AGENT-001",
        batch_id=batch.id,
        original_name="agent_candidate.pdf",
        object_key="resumes/aa/agent_candidate.pdf",
        sha256="a" * 64,
        size_bytes=1024,
        mime_type="application/pdf",
        upload_status="stored",
        uploaded_by=recruiter.id,
    )
    db_session.add(stored_file)
    db_session.flush()

    resume = Resume(candidate_code=CANDIDATE_CODE, batch_id=batch.id, current_version_no=1)
    db_session.add(resume)
    db_session.flush()

    resume_version = ResumeVersion(
        resume_id=resume.id,
        version_no=1,
        source_file_id=stored_file.id,
        parsed_json={
            "preferred_city": "上海",
            "job_intent": "Java 后端",
            "education": [],
            "experiences": [],
            "projects": [],
            "skills": [{"name": "Java", "context": "项目", "evidence": []}],
            "certificates": [],
            "missing_fields": [],
            "parse_status": "success",
            "name": "虚构敏感姓名",
            "phone": "13900002222",
        },
        parse_status="success",
        missing_fields_json=[],
    )
    db_session.add(resume_version)
    db_session.flush()

    task = ScreeningTask(
        task_code="TASK-AGENT-001",
        job_version_id=job_version.id,
        resume_batch_id=batch.id,
        status="completed",
        progress=1.0,
        model_version="deepseek-chat",
        prompt_version="v1",
        rule_version="rules-v1",
        weight_version="weights-v1",
        input_hash="b" * 64,
        idempotency_key="agent-task-001",
        created_by=recruiter.id,
    )
    db_session.add(task)
    db_session.flush()

    result = ScreeningResult(
        task_id=task.id,
        resume_version_id=resume_version.id,
        candidate_code=CANDIDATE_CODE,
        eligibility="eligible",
        human_disposition="unreviewed",
        total_score=91.5,
        skill_score=92.0,
        experience_score=90.0,
        project_score=92.0,
        evidence_coverage=0.9,
        ranking_reasons_json=["Java 与 Spring Boot 直接命中", "项目经历与岗位方向高度相关"],
        skill_matches_json=[
            {
                "skill": "Java",
                "status": "direct",
                "evidence_ids": [],
                "explanation": "简历明确使用 Java",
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
                "reason": "满足学历要求",
            }
        ],
        profile_summary="具备 Java 后端项目经历。",
    )
    db_session.add(result)
    db_session.flush()

    db_session.add(
        Evidence(
            task_id=task.id,
            result_id=result.id,
            field_key="skills[0].name",
            quote="使用 Java 和 Spring Boot 开发项目",
            source_file_hash="a" * 64,
            source_type="model",
        )
    )
    db_session.commit()
    return {
        "job_code": job.job_code,
        "task_code": task.task_code,
        "candidate_code": CANDIDATE_CODE,
    }


def _create_thread(client: TestClient, headers: dict[str, str]) -> str:
    response = client.post("/api/v1/agent/threads", headers=headers)
    assert response.status_code == 201
    return response.json()["thread_id"]


def test_agent_thread_authentication_ownership_and_persistence(
    client: TestClient,
    db_session,
    recruiter_headers,
    reviewer_headers,
) -> None:
    assert client.post("/api/v1/agent/threads").status_code == 401
    thread_id = _create_thread(client, recruiter_headers)
    assert thread_id.startswith("THREAD-")

    thread = db_session.scalar(select(AgentThread).where(AgentThread.thread_code == thread_id))
    assert thread is not None
    assert thread.user_id is not None

    payload = {"message": "你好", "context": {}}
    assert (
        client.post(f"/api/v1/agent/threads/{thread_id}/messages", json=payload).status_code == 401
    )
    assert (
        client.post(
            f"/api/v1/agent/threads/{thread_id}/messages",
            headers=reviewer_headers,
            json=payload,
        ).status_code
        == 404
    )
    assert (
        client.post(
            "/api/v1/agent/threads/THREAD-NOT-FOUND/messages",
            headers=recruiter_headers,
            json=payload,
        ).status_code
        == 404
    )


def test_agent_readonly_tools_use_mysql_and_keep_context(
    client: TestClient,
    db_session,
    recruiter_headers,
) -> None:
    seeded = _seed_agent_data(db_session)
    thread_id = _create_thread(client, recruiter_headers)
    context = {
        "job_id": seeded["job_code"],
        "task_id": seeded["task_code"],
        "candidate_code": seeded["candidate_code"],
    }

    ranking = client.post(
        f"/api/v1/agent/threads/{thread_id}/messages",
        headers=recruiter_headers,
        json={"message": "这个任务前 3 名是谁", "context": context},
    )
    assert ranking.status_code == 200
    ranking_body = ranking.json()
    assert ranking_body["intent"] == "query_rankings"
    assert ranking_body["tool_name"] == "get_rankings"
    assert ranking_body["requires_confirmation"] is False
    assert ranking_body["evidence_ids"]
    assert seeded["candidate_code"] in ranking_body["answer"]

    status = client.post(
        f"/api/v1/agent/threads/{thread_id}/messages",
        headers=recruiter_headers,
        json={"message": "这个任务进度怎么样", "context": {}},
    )
    assert status.status_code == 200
    status_body = status.json()
    assert status_body["intent"] == "get_task_status"
    assert status_body["tool_name"] == "get_task_status"
    assert "completed" in status_body["answer"]
    assert "100" in status_body["answer"]

    explain = client.post(
        f"/api/v1/agent/threads/{thread_id}/messages",
        headers=recruiter_headers,
        json={"message": "为什么推荐这个候选人", "context": {}},
    )
    assert explain.status_code == 200
    explain_body = explain.json()
    assert explain_body["intent"] == "explain_candidate"
    assert explain_body["tool_name"] == "explain_candidate"
    assert "Java" in explain_body["answer"] or "91.5" in explain_body["answer"]

    detail = client.post(
        f"/api/v1/agent/threads/{thread_id}/messages",
        headers=recruiter_headers,
        json={"message": "查看候选人详情", "context": {}},
    )
    assert detail.status_code == 200
    assert detail.json()["intent"] == "get_candidate_detail"
    assert detail.json()["tool_name"] == "get_candidate_detail"
    assert "虚构敏感姓名" not in detail.text
    assert "13900002222" not in detail.text

    search = client.post(
        f"/api/v1/agent/threads/{thread_id}/messages",
        headers=recruiter_headers,
        json={"message": "搜索 Java 岗位", "context": {}},
    )
    assert search.status_code == 200
    assert search.json()["intent"] == "search_jobs"
    assert search.json()["tool_name"] == "search_jobs"
    assert "Java 后端工程师" in search.json()["answer"]

    thread = db_session.scalar(select(AgentThread).where(AgentThread.thread_code == thread_id))
    assert thread is not None
    assert thread.task_id is not None
    assert thread.candidate_code == CANDIDATE_CODE
    assert len(list(db_session.scalars(select(AgentMessage)))) == 10
    assert len(list(db_session.scalars(select(ToolInvocation)))) == 5
    audit_events = list(
        db_session.scalars(select(AuditEvent).where(AuditEvent.action == "agent.tool_invoked"))
    )
    assert len(audit_events) == 5


def test_agent_write_intent_never_executes_without_confirmation(
    client: TestClient,
    db_session,
    recruiter_headers,
) -> None:
    seeded = _seed_agent_data(db_session)
    thread_id = _create_thread(client, recruiter_headers)
    before = len(list(db_session.scalars(select(ScreeningTask))))

    response = client.post(
        f"/api/v1/agent/threads/{thread_id}/messages",
        headers=recruiter_headers,
        json={
            "message": "帮我筛选这批简历",
            "context": {"job_id": seeded["job_code"], "task_id": seeded["task_code"]},
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["intent"] == "start_screening"
    assert body["tool_name"] == "start_screening"
    assert body["requires_confirmation"] is True
    assert "确认" in body["answer"]
    assert len(list(db_session.scalars(select(ScreeningTask)))) == before

    invocation = db_session.scalar(
        select(ToolInvocation).order_by(ToolInvocation.id.desc()).limit(1)
    )
    assert invocation is not None
    assert invocation.status == "waiting_confirmation"
    assert invocation.error_code is None


def test_agent_audit_tool_enforces_role_permissions(
    client: TestClient,
    db_session,
    recruiter_headers,
    reviewer_headers,
) -> None:
    _seed_agent_data(db_session)

    recruiter_thread = _create_thread(client, recruiter_headers)
    denied = client.post(
        f"/api/v1/agent/threads/{recruiter_thread}/messages",
        headers=recruiter_headers,
        json={"message": "查看审计记录", "context": {}},
    )
    assert denied.status_code == 200
    assert denied.json()["tool_name"] == "get_audit_log"
    assert "无权" in denied.json()["answer"]

    reviewer_thread = _create_thread(client, reviewer_headers)
    allowed = client.post(
        f"/api/v1/agent/threads/{reviewer_thread}/messages",
        headers=reviewer_headers,
        json={"message": "查看审计记录", "context": {}},
    )
    assert allowed.status_code == 200
    assert allowed.json()["tool_name"] == "get_audit_log"
    assert "审计记录" in allowed.json()["answer"]
    assert "无权" not in allowed.json()["answer"]
