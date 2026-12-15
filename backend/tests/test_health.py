"""验证健康检查接口可用，并确认岗位接口要求登录。"""

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_live_health() -> None:
    response = client.get("/api/v1/health/live")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_jobs_endpoint_requires_authentication() -> None:
    response = client.get("/api/v1/jobs")
    assert response.status_code == 401
