"""复核与面试后端 API 测试。

覆盖复核队列、通用复核动作、unknown 确认、人工处置、面试题和评语草稿，
以及 401/403/404/409/422 与审计落库。
"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.security import create_access_token
from app.db.session import get_db
from app.main import app
from app.models import Base
from app.models.audit import AuditEvent
from app.models.job import Job, JobVersion
from app.models.resume import Resume, ResumeBatch, ResumeVersion, StoredFile
from app.models.review import InterviewQuestion, ReviewAction
from app.models.screening import Evidence, ScreeningResult, ScreeningTask
from app.models.user import User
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
    """直接签发访问令牌，避免测试里为每个用户重复做 bcrypt 哈希。"""

    token = create_access_token(user.id, user.username, user.role)
    return {"Authorization": f"Bearer {token}"}


def _add_result(
    db_session,
    task,
    recruiter_id,
    *,
    candidate_code,
    parse_status="success",
    missing_fields=None,
    eligibility="eligible",
    hard_conditions=None,
    human_disposition="unreviewed",
    parsed_json=None,
    evidence_quote=None,
):
    """在指定任务下新增一条候选人与筛选结果。"""

    stored_file = StoredFile(
        file_code=f"FILE-{candidate_code}",
        batch_id=task.resume_batch_id,
        original_name=f"{candidate_code}.pdf",
        object_key=f"resumes/{candidate_code}.pdf",
        sha256=(candidate_code + "0" * 64)[:64],
        size_bytes=1024,
        mime_type="application/pdf",
        upload_status="stored",
        uploaded_by=recruiter_id,
    )
    db_session.add(stored_file)
    db_session.flush()

    resume = Resume(
        candidate_code=candidate_code, batch_id=task.resume_batch_id, current_version_no=1
    )
    db_session.add(resume)
    db_session.flush()

    resume_version = ResumeVersion(
        resume_id=resume.id,
        version_no=1,
        source_file_id=stored_file.id,
        parsed_json=parsed_json if parsed_json is not None else {},
        parse_status=parse_status,
        missing_fields_json=missing_fields if missing_fields is not None else [],
        model_version="deepseek-chat",
        prompt_version="v1",
    )
    db_session.add(resume_version)
    db_session.flush()

    result = ScreeningResult(
        task_id=task.id,
        resume_version_id=resume_version.id,
        candidate_code=candidate_code,
        eligibility=eligibility,
        human_disposition=human_disposition,
        total_score=80.0,
        skill_score=80.0,
        experience_score=80.0,
        project_score=80.0,
        evidence_coverage=0.8,
        hard_conditions_json=hard_conditions if hard_conditions is not None else [],
    )
    db_session.add(result)
    db_session.flush()

    evidence_id = None
    if evidence_quote:
        evidence = Evidence(
            task_id=task.id,
            result_id=result.id,
            field_key="skills[0].name",
            quote=evidence_quote,
            page_no=1,
            paragraph_no=1,
            source_type="model",
        )
        db_session.add(evidence)
        db_session.flush()
        evidence_id = evidence.id

    db_session.commit()
    return result, evidence_id


def _seed_review_scenario(db_session, recruiter_id):
    job = Job(job_code="JOB-REVIEW-001", title="Java 后端工程师", created_by=recruiter_id)
    db_session.add(job)
    db_session.flush()

    job_version = JobVersion(
        job_id=job.id,
        version_no=1,
        jd_raw="本科，3 年经验，熟悉 Java、Spring Boot",
        parsed_jd_json={
            "job_id": "JOB-REVIEW-001",
            "version_no": 1,
            "title": "Java 后端工程师",
            "hard_conditions": [
                {
                    "rule_id": "edu-001",
                    "type": "education",
                    "operator": ">=",
                    "value": "本科",
                    "mandatory": True,
                    "evidence": [],
                },
                {
                    "rule_id": "exp-001",
                    "type": "experience",
                    "operator": ">=",
                    "value": 3,
                    "mandatory": True,
                    "evidence": [],
                },
            ],
            "skill_groups": [
                {
                    "group_id": "G1",
                    "operator": "all_of",
                    "skills": ["Java", "Spring Boot"],
                    "weight": 1.0,
                    "evidence": [],
                },
                {
                    "group_id": "PREF-1",
                    "operator": "any_of",
                    "skills": ["Docker"],
                    "weight": 0.0,
                    "evidence": [],
                },
            ],
            "soft_requirements": [],
            "missing_fields": [],
            "parse_status": "success",
            "evidence": [],
        },
        rule_version="rules-v1",
        is_active=True,
        created_by=recruiter_id,
    )
    batch = ResumeBatch(
        batch_code="BATCH-REVIEW-001", job_id=job.id, created_by=recruiter_id, status="created"
    )
    db_session.add_all([job_version, batch])
    db_session.flush()

    task = ScreeningTask(
        task_code="TASK-REVIEW-001",
        job_version_id=job_version.id,
        resume_batch_id=batch.id,
        status="completed",
        progress=1.0,
        model_version="deepseek-chat",
        prompt_version="v1",
        rule_version="rules-v1",
        weight_version="weights-v1",
        input_hash="r" * 64,
        idempotency_key="review-001",
        created_by=recruiter_id,
    )
    db_session.add(task)
    db_session.commit()

    eligible_parsed = {
        "preferred_city": "上海",
        "job_intent": "Java 后端开发",
        "education": [],
        "experiences": [],
        "projects": [{"name": "订单中台重构", "role": "后端", "tech_stack": ["Java"]}],
        "skills": [{"name": "Java", "context": "订单系统", "evidence": []}],
        "certificates": [],
        "missing_fields": [],
        "parse_status": "success",
        "name": "张三",
        "phone": "13800138000",
        "email": "zhangsan@example.com",
    }

    parse_failed, _ = _add_result(
        db_session, task, recruiter_id, candidate_code="CAND-PARSE-FAIL",
        parse_status="failed", eligibility="rejected",
    )
    unknown, _ = _add_result(
        db_session, task, recruiter_id, candidate_code="CAND-UNKNOWN",
        hard_conditions=[
            {
                "rule_id": "exp-001",
                "type": "experience",
                "result": "unknown",
                "expected": 3,
                "actual": None,
                "evidence_ids": [],
                "reason": "系统无法判断工作年限",
            }
        ],
    )
    missing, _ = _add_result(
        db_session, task, recruiter_id, candidate_code="CAND-MISSING",
        missing_fields=["education"],
    )
    conflict, _ = _add_result(
        db_session, task, recruiter_id, candidate_code="CAND-CONFLICT",
        eligibility="review_required",
        hard_conditions=[
            {"rule_id": "edu-001", "type": "education", "result": "pass", "reason": "学历满足"}
        ],
    )
    eligible, eligible_evidence = _add_result(
        db_session, task, recruiter_id, candidate_code="CAND-ELIGIBLE",
        parsed_json=eligible_parsed,
        hard_conditions=[
            {"rule_id": "edu-001", "type": "education", "result": "pass", "reason": "学历满足"}
        ],
        evidence_quote="使用 Java 开发订单系统",
    )

    return {
        "task": task,
        "job": job,
        "job_version": job_version,
        "results": {
            "parse_failed": parse_failed,
            "unknown": unknown,
            "missing": missing,
            "conflict": conflict,
            "eligible": eligible,
        },
        "eligible_evidence_id": eligible_evidence,
    }


@pytest.fixture()
def seeded(client, db_session):
    users: dict[str, User] = {}
    for username, role in [
        ("recruiter_review", UserRole.RECRUITER),
        ("reviewer_review", UserRole.REVIEWER),
        ("admin_review", UserRole.ADMIN),
    ]:
        user = User(username=username, password_hash="unused", role=role.value, is_active=True)
        db_session.add(user)
        db_session.flush()
        users[role.value] = user
    db_session.commit()

    data = _seed_review_scenario(db_session, users["recruiter"].id)
    data["headers"] = {
        "recruiter": _bearer(users["recruiter"]),
        "reviewer": _bearer(users["reviewer"]),
        "admin": _bearer(users["admin"]),
    }
    data["usernames"] = {
        "recruiter": "recruiter_review",
        "reviewer": "reviewer_review",
        "admin": "admin_review",
    }
    return data


# ==================== 7.1 复核队列 ====================
def test_review_queue_requires_auth(client: TestClient) -> None:
    assert client.get("/api/v1/review-queue").status_code == 401


def test_review_queue_lists_and_classifies(client: TestClient, seeded) -> None:
    response = client.get("/api/v1/review-queue", headers=seeded["headers"]["recruiter"])
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 4
    items = {item["candidate_code"]: item for item in body["items"]}

    assert items["CAND-PARSE-FAIL"]["anomaly_type"] == "parse_failed"
    assert items["CAND-PARSE-FAIL"]["priority"] == "high"
    assert items["CAND-UNKNOWN"]["anomaly_type"] == "hard_condition_unknown"
    assert items["CAND-UNKNOWN"]["priority"] == "high"
    assert items["CAND-MISSING"]["anomaly_type"] == "missing_field"
    assert items["CAND-MISSING"]["priority"] == "medium"
    assert items["CAND-CONFLICT"]["anomaly_type"] == "evidence_conflict"
    assert items["CAND-CONFLICT"]["priority"] == "medium"

    assert "CAND-ELIGIBLE" not in items

    item = items["CAND-UNKNOWN"]
    assert item["review_item_id"].startswith("REVIEW-")
    assert item["result_id"].startswith("RESULT-")
    assert item["task_code"] == "TASK-REVIEW-001"
    assert item["job_code"] == "JOB-REVIEW-001"
    assert item["owner"] == "recruiter_review"
    assert item["status"] == "open"


def test_review_queue_high_priority_first(client: TestClient, seeded) -> None:
    response = client.get("/api/v1/review-queue", headers=seeded["headers"]["recruiter"])
    priorities = [item["priority"] for item in response.json()["items"]]
    assert priorities == sorted(priorities, key=lambda p: {"high": 0, "medium": 1, "low": 2}[p])


def test_review_queue_filters(client: TestClient, seeded) -> None:
    headers = seeded["headers"]["recruiter"]

    by_task = client.get(
        "/api/v1/review-queue", headers=headers, params={"task_code": "TASK-REVIEW-001"}
    )
    assert by_task.json()["total"] == 4

    by_priority = client.get(
        "/api/v1/review-queue", headers=headers, params={"priority": "high"}
    )
    assert by_priority.json()["total"] == 2
    assert all(item["priority"] == "high" for item in by_priority.json()["items"])

    by_anomaly = client.get(
        "/api/v1/review-queue", headers=headers, params={"anomaly_type": "missing_field"}
    )
    assert by_anomaly.json()["total"] == 1
    assert by_anomaly.json()["items"][0]["candidate_code"] == "CAND-MISSING"

    missing_task = client.get(
        "/api/v1/review-queue", headers=headers, params={"task_code": "TASK-NOT-FOUND"}
    )
    assert missing_task.status_code == 404


def test_review_queue_pagination(client: TestClient, seeded) -> None:
    headers = seeded["headers"]["recruiter"]
    page1 = client.get(
        "/api/v1/review-queue", headers=headers, params={"page": 1, "page_size": 2}
    )
    page2 = client.get(
        "/api/v1/review-queue", headers=headers, params={"page": 2, "page_size": 2}
    )
    assert page1.json()["total"] == 4
    assert len(page1.json()["items"]) == 2
    assert len(page2.json()["items"]) == 2
    ids1 = {item["review_item_id"] for item in page1.json()["items"]}
    ids2 = {item["review_item_id"] for item in page2.json()["items"]}
    assert ids1.isdisjoint(ids2)


def test_review_queue_status_resolved(client: TestClient, seeded, db_session) -> None:
    result = seeded["results"]["unknown"]
    client.post(
        f"/api/v1/screening-results/RESULT-{result.id}/human-disposition",
        headers=seeded["headers"]["recruiter"],
        json={"disposition": "shortlisted", "reason": "通过人工复核"},
    )
    response = client.get(
        "/api/v1/review-queue",
        headers=seeded["headers"]["recruiter"],
        params={"status": "resolved"},
    )
    assert response.status_code == 200
    assert response.json()["total"] == 1
    assert response.json()["items"][0]["candidate_code"] == "CAND-UNKNOWN"


# ==================== 7.2 通用复核动作 ====================
def test_review_action_records_and_audits(client: TestClient, seeded, db_session) -> None:
    result = seeded["results"]["eligible"]
    response = client.post(
        "/api/v1/review-actions",
        headers=seeded["headers"]["recruiter"],
        json={"result_id": f"RESULT-{result.id}", "action_type": "note", "reason": "已查看"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["action_id"].startswith("ACTION-")
    assert body["action_type"] == "note"
    assert body["actor"] == "recruiter_review"

    events = list(
        db_session.scalars(select(AuditEvent).where(AuditEvent.action == "review.action_recorded"))
    )
    assert len(events) == 1
    assert events[0].entity_id == f"RESULT-{result.id}"


def test_review_action_requires_reason(client: TestClient, seeded) -> None:
    result = seeded["results"]["eligible"]
    response = client.post(
        "/api/v1/review-actions",
        headers=seeded["headers"]["recruiter"],
        json={"result_id": f"RESULT-{result.id}", "action_type": "note"},
    )
    assert response.status_code == 422


def test_review_action_missing_result_404(client: TestClient, seeded) -> None:
    response = client.post(
        "/api/v1/review-actions",
        headers=seeded["headers"]["recruiter"],
        json={"result_id": "RESULT-999999", "action_type": "note", "reason": "不存在"},
    )
    assert response.status_code == 404


def test_review_action_note_does_not_change_result(client: TestClient, seeded, db_session) -> None:
    result = seeded["results"]["eligible"]
    client.post(
        "/api/v1/review-actions",
        headers=seeded["headers"]["recruiter"],
        json={
            "result_id": f"RESULT-{result.id}",
            "action_type": "note",
            "new_value": {"human_disposition": "rejected_by_human"},
            "reason": "仅备注",
        },
    )
    refreshed = db_session.get(ScreeningResult, result.id)
    assert refreshed.human_disposition == "unreviewed"
    assert refreshed.eligibility == "eligible"


def test_review_action_human_disposition_updates_result(
    client: TestClient, seeded, db_session
) -> None:
    result = seeded["results"]["eligible"]
    response = client.post(
        "/api/v1/review-actions",
        headers=seeded["headers"]["recruiter"],
        json={
            "result_id": f"RESULT-{result.id}",
            "action_type": "human_disposition",
            "new_value": {"human_disposition": "shortlisted"},
            "reason": "匹配度高",
        },
    )
    assert response.status_code == 200
    refreshed = db_session.get(ScreeningResult, result.id)
    assert refreshed.human_disposition == "shortlisted"


# ==================== 7.3 unknown 确认 ====================
def test_resolve_unknown_pass_recomputes_eligible(client: TestClient, seeded, db_session) -> None:
    result = seeded["results"]["unknown"]
    response = client.post(
        f"/api/v1/screening-results/RESULT-{result.id}/resolve-unknown",
        headers=seeded["headers"]["recruiter"],
        json={"rule_id": "exp-001", "decision": "pass", "reason": "简历写有 3 年经验"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["decision"] == "pass"
    assert body["eligibility"] == "eligible"

    refreshed = db_session.get(ScreeningResult, result.id)
    assert refreshed.eligibility == "eligible"
    condition = next(
        item for item in refreshed.hard_conditions_json if item["rule_id"] == "exp-001"
    )
    assert condition["result"] == "pass"
    assert "原系统原因" in condition["reason"]
    assert "系统无法判断工作年限" in condition["reason"]


def test_resolve_unknown_fail_recomputes_rejected(client: TestClient, seeded, db_session) -> None:
    result = seeded["results"]["unknown"]
    response = client.post(
        f"/api/v1/screening-results/RESULT-{result.id}/resolve-unknown",
        headers=seeded["headers"]["recruiter"],
        json={"rule_id": "exp-001", "decision": "fail", "reason": "经验不足"},
    )
    assert response.json()["eligibility"] == "rejected"
    assert db_session.get(ScreeningResult, result.id).eligibility == "rejected"


def test_resolve_unknown_rule_not_found_404(client: TestClient, seeded) -> None:
    result = seeded["results"]["unknown"]
    response = client.post(
        f"/api/v1/screening-results/RESULT-{result.id}/resolve-unknown",
        headers=seeded["headers"]["recruiter"],
        json={"rule_id": "nope-001", "decision": "pass", "reason": "不存在"},
    )
    assert response.status_code == 404


def test_resolve_unknown_not_unknown_409(client: TestClient, seeded) -> None:
    result = seeded["results"]["eligible"]
    response = client.post(
        f"/api/v1/screening-results/RESULT-{result.id}/resolve-unknown",
        headers=seeded["headers"]["recruiter"],
        json={"rule_id": "edu-001", "decision": "pass", "reason": "不是 unknown"},
    )
    assert response.status_code == 409


def test_resolve_unknown_records_action_and_audit(client: TestClient, seeded, db_session) -> None:
    result = seeded["results"]["unknown"]
    client.post(
        f"/api/v1/screening-results/RESULT-{result.id}/resolve-unknown",
        headers=seeded["headers"]["recruiter"],
        json={"rule_id": "exp-001", "decision": "pass", "reason": "确认通过"},
    )
    actions = list(
        db_session.scalars(
            select(ReviewAction).where(ReviewAction.action_type == "resolve_unknown")
        )
    )
    assert len(actions) == 1
    events = list(
        db_session.scalars(select(AuditEvent).where(AuditEvent.action == "review.unknown_resolved"))
    )
    assert len(events) == 1


# ==================== 7.4 人工处置 ====================
def test_human_disposition_all_values(client: TestClient, seeded, db_session) -> None:
    result = seeded["results"]["eligible"]
    for disposition in ["unreviewed", "shortlisted", "on_hold", "rejected_by_human"]:
        response = client.post(
            f"/api/v1/screening-results/RESULT-{result.id}/human-disposition",
            headers=seeded["headers"]["recruiter"],
            json={"disposition": disposition, "reason": "人工复核"},
        )
        assert response.status_code == 200
        assert db_session.get(ScreeningResult, result.id).human_disposition == disposition


def test_human_disposition_invalid_422(client: TestClient, seeded) -> None:
    result = seeded["results"]["eligible"]
    response = client.post(
        f"/api/v1/screening-results/RESULT-{result.id}/human-disposition",
        headers=seeded["headers"]["recruiter"],
        json={"disposition": "approved", "reason": "非法值"},
    )
    assert response.status_code == 422


def test_human_disposition_missing_reason_422(client: TestClient, seeded) -> None:
    result = seeded["results"]["eligible"]
    response = client.post(
        f"/api/v1/screening-results/RESULT-{result.id}/human-disposition",
        headers=seeded["headers"]["recruiter"],
        json={"disposition": "shortlisted"},
    )
    assert response.status_code == 422


def test_human_disposition_not_change_eligibility(client: TestClient, seeded, db_session) -> None:
    result = seeded["results"]["eligible"]
    client.post(
        f"/api/v1/screening-results/RESULT-{result.id}/human-disposition",
        headers=seeded["headers"]["recruiter"],
        json={"disposition": "rejected_by_human", "reason": "人工否决"},
    )
    refreshed = db_session.get(ScreeningResult, result.id)
    assert refreshed.human_disposition == "rejected_by_human"
    assert refreshed.eligibility == "eligible"

    events = list(
        db_session.scalars(
            select(AuditEvent).where(AuditEvent.action == "review.human_disposition_updated")
        )
    )
    assert len(events) == 1


# ==================== 7.5 面试题 ====================
def test_generate_all_returns_count_drafts(client: TestClient, seeded, db_session) -> None:
    result = seeded["results"]["eligible"]
    response = client.post(
        "/api/v1/interview-questions",
        headers=seeded["headers"]["recruiter"],
        json={"result_id": f"RESULT-{result.id}", "mode": "generate_all", "count": 6},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["mode"] == "generate_all"
    assert len(body["items"]) == 6
    assert all(item["draft_status"] == "draft" for item in body["items"])
    assert all(item["question_id"].startswith("QUESTION-") for item in body["items"])

    rows = list(
        db_session.scalars(
            select(InterviewQuestion).where(InterviewQuestion.result_id == result.id)
        )
    )
    assert len(rows) == 6


def test_generate_types_and_no_sensitive(client: TestClient, seeded) -> None:
    result = seeded["results"]["eligible"]
    response = client.post(
        "/api/v1/interview-questions",
        headers=seeded["headers"]["recruiter"],
        json={"result_id": f"RESULT-{result.id}", "mode": "generate_all", "count": 6},
    )
    body = response.json()
    types = {item["question_type"] for item in body["items"]}
    assert types.issubset({"project", "skill", "scenario"})
    assert "project" in types
    text = response.text
    assert "张三" not in text
    assert "13800138000" not in text
    assert "zhangsan@example.com" not in text


def test_generate_project_uses_real_name(client: TestClient, seeded) -> None:
    result = seeded["results"]["eligible"]
    response = client.post(
        "/api/v1/interview-questions",
        headers=seeded["headers"]["recruiter"],
        json={"result_id": f"RESULT-{result.id}", "mode": "generate_all", "count": 6},
    )
    project_items = [
        item for item in response.json()["items"] if item["question_type"] == "project"
    ]
    assert project_items
    assert "订单中台重构" in project_items[0]["question"]


def test_generate_evidence_ids_real(client: TestClient, seeded) -> None:
    result = seeded["results"]["eligible"]
    real_evidence = f"EVID-{seeded['eligible_evidence_id']}"
    response = client.post(
        "/api/v1/interview-questions",
        headers=seeded["headers"]["recruiter"],
        json={"result_id": f"RESULT-{result.id}", "mode": "generate_all", "count": 2},
    )
    for item in response.json()["items"]:
        for evidence_id in item["evidence_ids"]:
            assert evidence_id == real_evidence


def test_regenerate_one(client: TestClient, seeded, db_session) -> None:
    result = seeded["results"]["eligible"]
    created = client.post(
        "/api/v1/interview-questions",
        headers=seeded["headers"]["recruiter"],
        json={"result_id": f"RESULT-{result.id}", "mode": "generate_all", "count": 6},
    ).json()
    question_id = created["items"][0]["question_id"]

    response = client.post(
        "/api/v1/interview-questions",
        headers=seeded["headers"]["recruiter"],
        json={
            "result_id": f"RESULT-{result.id}",
            "mode": "regenerate_one",
            "replace_question_id": question_id,
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["mode"] == "regenerate_one"
    assert len(body["items"]) == 1
    assert body["items"][0]["question_id"] == question_id
    assert body["items"][0]["draft_status"] == "draft"

    rows = list(
        db_session.scalars(
            select(InterviewQuestion).where(InterviewQuestion.result_id == result.id)
        )
    )
    assert len(rows) == 6


def test_regenerate_one_missing_404(client: TestClient, seeded) -> None:
    result = seeded["results"]["eligible"]
    response = client.post(
        "/api/v1/interview-questions",
        headers=seeded["headers"]["recruiter"],
        json={
            "result_id": f"RESULT-{result.id}",
            "mode": "regenerate_one",
            "replace_question_id": "QUESTION-999999",
        },
    )
    assert response.status_code == 404


def test_regenerate_one_wrong_result_404(client: TestClient, seeded) -> None:
    eligible = seeded["results"]["eligible"]
    other = seeded["results"]["conflict"]
    other_created = client.post(
        "/api/v1/interview-questions",
        headers=seeded["headers"]["recruiter"],
        json={"result_id": f"RESULT-{other.id}", "mode": "generate_all", "count": 1},
    ).json()
    other_question_id = other_created["items"][0]["question_id"]

    response = client.post(
        "/api/v1/interview-questions",
        headers=seeded["headers"]["recruiter"],
        json={
            "result_id": f"RESULT-{eligible.id}",
            "mode": "regenerate_one",
            "replace_question_id": other_question_id,
        },
    )
    assert response.status_code == 404


def test_regenerate_approved_409(client: TestClient, seeded) -> None:
    result = seeded["results"]["eligible"]
    created = client.post(
        "/api/v1/interview-questions",
        headers=seeded["headers"]["recruiter"],
        json={"result_id": f"RESULT-{result.id}", "mode": "generate_all", "count": 1},
    ).json()
    question_id = created["items"][0]["question_id"]

    approved = client.patch(
        f"/api/v1/interview-questions/{question_id}",
        headers=seeded["headers"]["reviewer"],
        json={"draft_status": "approved"},
    )
    assert approved.status_code == 200

    response = client.post(
        "/api/v1/interview-questions",
        headers=seeded["headers"]["recruiter"],
        json={
            "result_id": f"RESULT-{result.id}",
            "mode": "regenerate_one",
            "replace_question_id": question_id,
        },
    )
    assert response.status_code == 409


def test_recruiter_patch_approved_403(client: TestClient, seeded) -> None:
    result = seeded["results"]["eligible"]
    created = client.post(
        "/api/v1/interview-questions",
        headers=seeded["headers"]["recruiter"],
        json={"result_id": f"RESULT-{result.id}", "mode": "generate_all", "count": 1},
    ).json()
    question_id = created["items"][0]["question_id"]

    response = client.patch(
        f"/api/v1/interview-questions/{question_id}",
        headers=seeded["headers"]["recruiter"],
        json={"draft_status": "approved"},
    )
    assert response.status_code == 403


def test_reviewer_patch_approved_ok(client: TestClient, seeded, db_session) -> None:
    result = seeded["results"]["eligible"]
    created = client.post(
        "/api/v1/interview-questions",
        headers=seeded["headers"]["recruiter"],
        json={"result_id": f"RESULT-{result.id}", "mode": "generate_all", "count": 1},
    ).json()
    question_id = created["items"][0]["question_id"]

    response = client.patch(
        f"/api/v1/interview-questions/{question_id}",
        headers=seeded["headers"]["reviewer"],
        json={"draft_status": "returned", "answer_guidance": "补充追问"},
    )
    assert response.status_code == 200
    assert response.json()["draft_status"] == "returned"

    events = list(
        db_session.scalars(
            select(AuditEvent).where(AuditEvent.action == "review.interview_question_updated")
        )
    )
    assert len(events) == 1


# ==================== 7.6 评语 ====================
def test_create_comment(client: TestClient, seeded) -> None:
    result = seeded["results"]["eligible"]
    evidence_id = f"EVID-{seeded['eligible_evidence_id']}"
    response = client.post(
        "/api/v1/review-comments",
        headers=seeded["headers"]["recruiter"],
        json={
            "result_id": f"RESULT-{result.id}",
            "draft_text": "候选人在 Java 后端项目中有明确证据。",
            "evidence_ids": [evidence_id],
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["comment_id"].startswith("COMMENT-")
    assert body["status"] == "draft"
    assert body["reviewer"] is None
    assert body["evidence_ids"] == [evidence_id]


def test_create_comment_duplicate_409(client: TestClient, seeded) -> None:
    result = seeded["results"]["eligible"]
    payload = {"result_id": f"RESULT-{result.id}", "draft_text": "第一条评语"}
    first = client.post(
        "/api/v1/review-comments", headers=seeded["headers"]["recruiter"], json=payload
    )
    assert first.status_code == 200
    duplicate = client.post(
        "/api/v1/review-comments", headers=seeded["headers"]["recruiter"], json=payload
    )
    assert duplicate.status_code == 409


def test_create_comment_invalid_evidence_422(client: TestClient, seeded) -> None:
    result = seeded["results"]["eligible"]
    response = client.post(
        "/api/v1/review-comments",
        headers=seeded["headers"]["recruiter"],
        json={
            "result_id": f"RESULT-{result.id}",
            "draft_text": "评语",
            "evidence_ids": ["EVID-999999"],
        },
    )
    assert response.status_code == 422


def test_patch_comment_text(client: TestClient, seeded) -> None:
    result = seeded["results"]["eligible"]
    created = client.post(
        "/api/v1/review-comments",
        headers=seeded["headers"]["recruiter"],
        json={"result_id": f"RESULT-{result.id}", "draft_text": "初始评语"},
    ).json()

    response = client.patch(
        f"/api/v1/review-comments/{created['comment_id']}",
        headers=seeded["headers"]["recruiter"],
        json={"draft_text": "修改后的评语"},
    )
    assert response.status_code == 200
    assert response.json()["draft_text"] == "修改后的评语"


def test_recruiter_approve_comment_403(client: TestClient, seeded) -> None:
    result = seeded["results"]["eligible"]
    created = client.post(
        "/api/v1/review-comments",
        headers=seeded["headers"]["recruiter"],
        json={"result_id": f"RESULT-{result.id}", "draft_text": "待审核评语"},
    ).json()

    response = client.patch(
        f"/api/v1/review-comments/{created['comment_id']}",
        headers=seeded["headers"]["recruiter"],
        json={"status": "approved"},
    )
    assert response.status_code == 403


def test_reviewer_approve_comment_records_reviewer(client: TestClient, seeded, db_session) -> None:
    result = seeded["results"]["eligible"]
    created = client.post(
        "/api/v1/review-comments",
        headers=seeded["headers"]["recruiter"],
        json={"result_id": f"RESULT-{result.id}", "draft_text": "待审核评语"},
    ).json()

    response = client.patch(
        f"/api/v1/review-comments/{created['comment_id']}",
        headers=seeded["headers"]["reviewer"],
        json={"status": "approved"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "approved"
    assert body["reviewer"] == "reviewer_review"

    events = list(
        db_session.scalars(select(AuditEvent).where(AuditEvent.action == "review.comment_updated"))
    )
    assert len(events) == 1


# ==================== 7.7 权限 ====================
def test_review_endpoints_require_auth(client: TestClient, seeded) -> None:
    result = seeded["results"]["eligible"]
    assert client.post("/api/v1/review-actions", json={}).status_code == 401
    assert client.post(
        f"/api/v1/screening-results/RESULT-{result.id}/resolve-unknown", json={}
    ).status_code == 401
    assert client.post(
        f"/api/v1/screening-results/RESULT-{result.id}/human-disposition", json={}
    ).status_code == 401
    assert client.post("/api/v1/interview-questions", json={}).status_code == 401
    assert client.patch("/api/v1/interview-questions/QUESTION-1", json={}).status_code == 401
    assert client.post("/api/v1/review-comments", json={}).status_code == 401
    assert client.patch("/api/v1/review-comments/COMMENT-1", json={}).status_code == 401


def test_reviewer_and_admin_can_view_queue(client: TestClient, seeded) -> None:
    for role in ["reviewer", "admin"]:
        response = client.get("/api/v1/review-queue", headers=seeded["headers"][role])
        assert response.status_code == 200

# ==================== 7.8 技术负责人加固回归 ====================
def test_patch_interview_question_validates_evidence_ids(client: TestClient, seeded) -> None:
    result = seeded["results"]["eligible"]
    created = client.post(
        "/api/v1/interview-questions",
        headers=seeded["headers"]["recruiter"],
        json={"result_id": f"RESULT-{result.id}", "mode": "generate_all", "count": 1},
    ).json()
    question_id = created["items"][0]["question_id"]

    invalid = client.patch(
        f"/api/v1/interview-questions/{question_id}",
        headers=seeded["headers"]["recruiter"],
        json={"evidence_ids": ["EVID-999999"]},
    )
    assert invalid.status_code == 422
    assert "证据编号无效" in invalid.json()["detail"]

    valid_evidence = f"EVID-{seeded['eligible_evidence_id']}"
    valid = client.patch(
        f"/api/v1/interview-questions/{question_id}",
        headers=seeded["headers"]["recruiter"],
        json={"evidence_ids": [valid_evidence]},
    )
    assert valid.status_code == 200
    assert valid.json()["evidence_ids"] == [valid_evidence]


def test_patch_interview_question_validates_jd_requirement_ids(
    client: TestClient,
    seeded,
) -> None:
    result = seeded["results"]["eligible"]
    created = client.post(
        "/api/v1/interview-questions",
        headers=seeded["headers"]["recruiter"],
        json={"result_id": f"RESULT-{result.id}", "mode": "generate_all", "count": 1},
    ).json()
    question_id = created["items"][0]["question_id"]

    invalid = client.patch(
        f"/api/v1/interview-questions/{question_id}",
        headers=seeded["headers"]["recruiter"],
        json={"jd_requirement_ids": ["NOPE-001"]},
    )
    assert invalid.status_code == 422
    assert invalid.json()["detail"] == "JD 条件编号无效"

    valid = client.patch(
        f"/api/v1/interview-questions/{question_id}",
        headers=seeded["headers"]["recruiter"],
        json={"jd_requirement_ids": ["edu-001"]},
    )
    assert valid.status_code == 200
    assert valid.json()["jd_requirement_ids"] == ["edu-001"]


def test_recruiter_cannot_edit_approved_interview_question(
    client: TestClient,
    seeded,
) -> None:
    result = seeded["results"]["eligible"]
    created = client.post(
        "/api/v1/interview-questions",
        headers=seeded["headers"]["recruiter"],
        json={"result_id": f"RESULT-{result.id}", "mode": "generate_all", "count": 1},
    ).json()
    question_id = created["items"][0]["question_id"]

    approved = client.patch(
        f"/api/v1/interview-questions/{question_id}",
        headers=seeded["headers"]["reviewer"],
        json={"draft_status": "approved"},
    )
    assert approved.status_code == 200

    denied = client.patch(
        f"/api/v1/interview-questions/{question_id}",
        headers=seeded["headers"]["recruiter"],
        json={"question": "招聘人员不应修改已审批题目"},
    )
    assert denied.status_code == 403


def test_recruiter_cannot_edit_approved_comment(client: TestClient, seeded) -> None:
    result = seeded["results"]["eligible"]
    created = client.post(
        "/api/v1/review-comments",
        headers=seeded["headers"]["recruiter"],
        json={"result_id": f"RESULT-{result.id}", "draft_text": "待审批评语"},
    ).json()
    comment_id = created["comment_id"]

    approved = client.patch(
        f"/api/v1/review-comments/{comment_id}",
        headers=seeded["headers"]["reviewer"],
        json={"status": "approved"},
    )
    assert approved.status_code == 200

    denied = client.patch(
        f"/api/v1/review-comments/{comment_id}",
        headers=seeded["headers"]["recruiter"],
        json={"draft_text": "招聘人员不应修改已审批评语"},
    )
    assert denied.status_code == 403


def test_get_interview_questions_returns_saved_drafts(client: TestClient, seeded) -> None:
    """刷新/切换账号后应能读取已落库的面试题草稿。"""

    result_id = f"RESULT-{seeded['results']['eligible'].id}"
    created = client.post(
        "/api/v1/interview-questions",
        headers=seeded["headers"]["recruiter"],
        json={"result_id": result_id, "mode": "generate_all", "count": 2},
    )
    assert created.status_code == 200

    response = client.get(
        f"/api/v1/screening-results/{result_id}/interview-questions",
        headers=seeded["headers"]["reviewer"],
    )
    assert response.status_code == 200
    assert [item["question_id"] for item in response.json()] == [
        item["question_id"] for item in created.json()["items"]
    ]
    assert all(item["draft_status"] == "draft" for item in response.json())


def test_get_review_comment_returns_saved_draft_or_null(client: TestClient, seeded) -> None:
    """评语接口应支持空结果和已保存草稿恢复。"""

    result_id = f"RESULT-{seeded['results']['eligible'].id}"
    empty = client.get(
        f"/api/v1/screening-results/{result_id}/review-comment",
        headers=seeded["headers"]["reviewer"],
    )
    assert empty.status_code == 200
    assert empty.json() is None

    created = client.post(
        "/api/v1/review-comments",
        headers=seeded["headers"]["recruiter"],
        json={"result_id": result_id, "draft_text": "待审核评语", "evidence_ids": []},
    )
    assert created.status_code == 200
    restored = client.get(
        f"/api/v1/screening-results/{result_id}/review-comment",
        headers=seeded["headers"]["reviewer"],
    )
    assert restored.status_code == 200
    assert restored.json()["comment_id"] == created.json()["comment_id"]
    assert restored.json()["draft_text"] == "待审核评语"


def test_delete_draft_interview_question_and_reject_approved(
    client: TestClient,
    seeded,
    db_session,
) -> None:
    """草稿题目可真实删除并写审计；已审批题目不可删除，重复删除返回 404。"""

    result_id = f"RESULT-{seeded['results']['eligible'].id}"
    created = client.post(
        "/api/v1/interview-questions",
        headers=seeded["headers"]["recruiter"],
        json={"result_id": result_id, "mode": "generate_all", "count": 2},
    )
    assert created.status_code == 200
    first_id = created.json()["items"][0]["question_id"]
    second_id = created.json()["items"][1]["question_id"]

    approved = client.patch(
        f"/api/v1/interview-questions/{second_id}",
        headers=seeded["headers"]["reviewer"],
        json={"draft_status": "approved"},
    )
    assert approved.status_code == 200
    denied = client.delete(
        f"/api/v1/interview-questions/{second_id}",
        headers=seeded["headers"]["reviewer"],
    )
    assert denied.status_code == 409

    deleted = client.delete(
        f"/api/v1/interview-questions/{first_id}",
        headers=seeded["headers"]["recruiter"],
    )
    assert deleted.status_code == 204
    remaining = client.get(
        f"/api/v1/screening-results/{result_id}/interview-questions",
        headers=seeded["headers"]["reviewer"],
    )
    assert remaining.status_code == 200
    assert [item["question_id"] for item in remaining.json()] == [second_id]

    audit = db_session.scalar(
        select(AuditEvent).where(AuditEvent.action == "review.interview_question_deleted")
    )
    assert audit is not None
    assert audit.detail_json["question_id"] == first_id

    missing = client.delete(
        f"/api/v1/interview-questions/{first_id}",
        headers=seeded["headers"]["recruiter"],
    )
    assert missing.status_code == 404


def test_review_comment_returned_revision_resubmitted_and_approved(
    client: TestClient,
    seeded,
    db_session,
) -> None:
    """退回评语必须修订后重新提交为 draft，审核人才能再次通过。"""

    result_id = f"RESULT-{seeded['results']['eligible'].id}"
    evidence_id = f"EVID-{seeded['eligible_evidence_id']}"
    created = client.post(
        "/api/v1/review-comments",
        headers=seeded["headers"]["recruiter"],
        json={
            "result_id": result_id,
            "draft_text": "初始评语：具备 Java 后端能力",
            "evidence_ids": [evidence_id],
        },
    )
    assert created.status_code == 200
    comment_id = created.json()["comment_id"]

    returned = client.patch(
        f"/api/v1/review-comments/{comment_id}",
        headers=seeded["headers"]["reviewer"],
        json={"status": "returned"},
    )
    assert returned.status_code == 200
    assert returned.json()["status"] == "returned"
    assert returned.json()["reviewer"] == seeded["usernames"]["reviewer"]

    blocked_approve = client.patch(
        f"/api/v1/review-comments/{comment_id}",
        headers=seeded["headers"]["reviewer"],
        json={"status": "approved"},
    )
    assert blocked_approve.status_code == 409

    unchanged = client.patch(
        f"/api/v1/review-comments/{comment_id}",
        headers=seeded["headers"]["recruiter"],
        json={
            "draft_text": "初始评语：具备 Java 后端能力",
            "evidence_ids": [evidence_id],
            "status": "draft",
        },
    )
    assert unchanged.status_code == 422

    resubmitted = client.patch(
        f"/api/v1/review-comments/{comment_id}",
        headers=seeded["headers"]["recruiter"],
        json={
            "draft_text": "修订评语：具备 Java 后端能力，且有真实项目证据",
            "evidence_ids": [evidence_id],
            "status": "draft",
        },
    )
    assert resubmitted.status_code == 200
    assert resubmitted.json()["status"] == "draft"
    assert resubmitted.json()["reviewer"] is None

    approved = client.patch(
        f"/api/v1/review-comments/{comment_id}",
        headers=seeded["headers"]["reviewer"],
        json={"status": "approved"},
    )
    assert approved.status_code == 200
    assert approved.json()["status"] == "approved"
    assert approved.json()["reviewer"] == seeded["usernames"]["reviewer"]

    events = list(
        db_session.scalars(
            select(AuditEvent)
            .where(AuditEvent.action == "review.comment_updated")
            .order_by(AuditEvent.id.asc())
        )
    )
    assert any(
        item.detail_json.get("previous_status") == "returned"
        and item.detail_json.get("status") == "draft"
        for item in events
    )
