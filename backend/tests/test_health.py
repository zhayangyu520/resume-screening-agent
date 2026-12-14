"""验证健康检查接口和岗位 mock 接口可用。"""

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_live_health() -> None:
    response = client.get("/api/v1/health/live")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_jobs_mock_endpoint() -> None:
    response = client.get("/api/v1/jobs")
    assert response.status_code == 200
    assert response.json()[0]["job_id"] == "JOB-001"
