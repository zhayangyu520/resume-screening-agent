"""WP-04 API 测试：规则编辑生成新版本，旧版本和旧任务快照不变。"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.session import get_db
from app.main import app
from app.models import Base
from app.schemas.contracts import UserRole
from app.services.auth import create_user

PASSWORD = "StrongPass123"
RAW_JD = """# JD JD-01：Java 后端开发工程师

- 学历要求：本科（等级 2）
- 工作年限：3 年
- 必备技能组：
  - G1（all_of，权重 0.6）：Java、Spring Boot
  - G2（any_of，权重 0.4）：MySQL、PostgreSQL
- 加分技能：Kafka
- 证书要求：软件设计师
- 软性要求：
  - 具备可解释的排障思路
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


@pytest.fixture()
def recruiter_headers(client: TestClient, db_session) -> dict[str, str]:
    create_user(db_session, "recruiter_rules", PASSWORD, UserRole.RECRUITER)
    response = client.post(
        "/api/v1/auth/login",
        json={"username": "recruiter_rules", "password": PASSWORD},
    )
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def test_rule_edit_creates_new_version_and_keeps_old_snapshot(
    client: TestClient,
    recruiter_headers: dict[str, str],
) -> None:
    created = client.post(
        "/api/v1/jobs",
        headers=recruiter_headers,
        json={"title": "Java 后端开发工程师", "jd_raw": RAW_JD},
    )
    assert created.status_code == 201
    job = created.json()
    job_id = job["job_id"]
    parsed_v1 = job["parsed_jd"]
    assert parsed_v1 is not None
    assert parsed_v1["version_no"] == 1

    batch = client.post("/api/v1/resume-batches", headers=recruiter_headers, json={})
    assert batch.status_code == 201
    task = client.post(
        "/api/v1/screening-tasks",
        headers=recruiter_headers,
        json={
            "job_code": job_id,
            "job_version_no": 1,
            "batch_code": batch.json()["batch_code"],
            "weight_profile_id": "weights-v1",
            "idempotency_key": "idem-rule-version-0001",
        },
    )
    assert task.status_code == 202
    task_id = task.json()["task_id"]
    assert task.json()["snapshot"]["job_version_id"] == f"{job_id}:v1"

    updated_groups = [dict(group) for group in parsed_v1["skill_groups"]]
    updated_groups[0]["weight"] = 0.5
    edit_response = client.post(
        f"/api/v1/jobs/{job_id}/versions/1/rules",
        headers=recruiter_headers,
        json={
            "title": parsed_v1["title"],
            "hard_conditions": parsed_v1["hard_conditions"],
            "skill_groups": updated_groups,
            "soft_requirements": [*parsed_v1["soft_requirements"], "能独立定位线上问题"],
            "change_summary": "调整 G1 权重并补充软性要求",
        },
    )
    assert edit_response.status_code == 201
    edited = edit_response.json()
    assert edited["version_no"] == 2
    assert edited["is_active"] is True
    assert edited["parsed_jd"]["version_no"] == 2
    assert edited["change_summary"]["total_changes"] >= 2
    assert "skill_groups:G1" in edited["change_summary"]["modified"]

    versions = client.get(f"/api/v1/jobs/{job_id}/versions", headers=recruiter_headers)
    assert versions.status_code == 200
    by_version = {item["version_no"]: item for item in versions.json()}
    assert by_version[1]["is_active"] is False
    assert by_version[1]["parsed_jd"] == parsed_v1
    assert by_version[2]["is_active"] is True

    old_task = client.get(f"/api/v1/screening-tasks/{task_id}", headers=recruiter_headers)
    assert old_task.status_code == 200
    assert old_task.json()["snapshot"]["job_version_id"] == f"{job_id}:v1"


def test_rule_edit_without_evidence_is_rejected(
    client: TestClient,
    recruiter_headers: dict[str, str],
) -> None:
    created = client.post(
        "/api/v1/jobs",
        headers=recruiter_headers,
        json={"title": "Java 后端开发工程师", "jd_raw": RAW_JD},
    )
    job_id = created.json()["job_id"]
    response = client.post(
        f"/api/v1/jobs/{job_id}/versions/1/rules",
        headers=recruiter_headers,
        json={
            "title": "Java 后端开发工程师",
            "hard_conditions": [
                {
                    "rule_id": "R1",
                    "type": "education_level",
                    "operator": "gte",
                    "value": 2,
                    "mandatory": True,
                    "evidence": [],
                }
            ],
            "skill_groups": [],
            "soft_requirements": [],
        },
    )
    assert response.status_code == 422
    assert "缺少原文证据" in response.json()["detail"]
