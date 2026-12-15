"""认证、令牌刷新和 RBAC 集成测试。"""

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


@pytest.fixture()
def db_session():
    """为每个测试创建独立的内存 SQLite 数据库。"""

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
    """覆盖数据库依赖并返回不触发 MinIO 生命周期的测试客户端。"""

    def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    test_client = TestClient(app)
    try:
        yield test_client
    finally:
        app.dependency_overrides.clear()


def _login(client: TestClient, username: str, password: str = PASSWORD) -> dict:
    response = client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert response.status_code == 200
    return response.json()


def test_login_and_current_user(client: TestClient, db_session) -> None:
    create_user(db_session, "recruiter1", PASSWORD, UserRole.RECRUITER)
    tokens = _login(client, "recruiter1")
    assert tokens["role"] == "recruiter"
    assert tokens["token_type"] == "bearer"
    response = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {tokens['access_token']}"},
    )
    assert response.status_code == 200
    assert response.json()["username"] == "recruiter1"


def test_wrong_password_and_missing_token(client: TestClient, db_session) -> None:
    create_user(db_session, "recruiter2", PASSWORD, UserRole.RECRUITER)
    response = client.post(
        "/api/v1/auth/login",
        json={"username": "recruiter2", "password": "WrongPass123"},
    )
    assert response.status_code == 401
    assert client.get("/api/v1/auth/me").status_code == 401


def test_refresh_token_and_access_refresh_isolation(client: TestClient, db_session) -> None:
    create_user(db_session, "reviewer1", PASSWORD, UserRole.REVIEWER)
    tokens = _login(client, "reviewer1")
    refreshed = client.post("/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert refreshed.status_code == 200
    assert refreshed.json()["role"] == "reviewer"

    wrong_type = client.post("/api/v1/auth/refresh", json={"refresh_token": tokens["access_token"]})
    assert wrong_type.status_code == 401


def test_rbac_admin_only_user_management(client: TestClient, db_session) -> None:
    create_user(db_session, "recruiter3", PASSWORD, UserRole.RECRUITER)
    create_user(db_session, "admin1", PASSWORD, UserRole.ADMIN)
    recruiter = _login(client, "recruiter3")
    admin = _login(client, "admin1")
    recruiter_headers = {"Authorization": f"Bearer {recruiter['access_token']}"}
    admin_headers = {"Authorization": f"Bearer {admin['access_token']}"}

    assert client.get("/api/v1/users", headers=recruiter_headers).status_code == 403
    assert client.get("/api/v1/users", headers=admin_headers).status_code == 200

    created = client.post(
        "/api/v1/users",
        headers=admin_headers,
        json={"username": "newuser", "password": PASSWORD, "role": "reviewer"},
    )
    assert created.status_code == 201
    assert created.json()["role"] == "reviewer"


def test_disabled_user_cannot_login(client: TestClient, db_session) -> None:
    user = create_user(db_session, "disabled1", PASSWORD, UserRole.RECRUITER)
    user.is_active = False
    db_session.commit()
    response = client.post(
        "/api/v1/auth/login", json={"username": "disabled1", "password": PASSWORD}
    )
    assert response.status_code == 401
