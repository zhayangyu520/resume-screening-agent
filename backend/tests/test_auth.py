"""认证、令牌刷新和 RBAC 集成测试。"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.session import get_db
from app.main import app
from app.models import AuditEvent, Base, User
from app.schemas.contracts import UserRole
from app.services.auth import AuthServiceError, create_user, set_user_active, update_user_role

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
def test_admin_user_management_and_audit(client: TestClient, db_session) -> None:
    """管理员可查询、创建、改角色、停用用户，并产生对应审计。"""

    create_user(db_session, "admin_manage", PASSWORD, UserRole.ADMIN)
    admin_tokens = _login(client, "admin_manage")
    headers = {"Authorization": f"Bearer {admin_tokens['access_token']}"}

    listed = client.get("/api/v1/users", headers=headers)
    assert listed.status_code == 200
    assert {item["username"] for item in listed.json()} >= {"admin_manage"}

    created = client.post(
        "/api/v1/users",
        headers=headers,
        json={"username": "managed_user", "password": PASSWORD, "role": "reviewer"},
    )
    assert created.status_code == 201
    user_id = created.json()["id"]
    assert created.json()["role"] == "reviewer"
    assert created.json()["is_active"] is True

    role_changed = client.patch(
        f"/api/v1/users/{user_id}/role",
        headers=headers,
        json={"role": "recruiter"},
    )
    assert role_changed.status_code == 200
    assert role_changed.json()["role"] == "recruiter"

    disabled = client.patch(
        f"/api/v1/users/{user_id}/status",
        headers=headers,
        json={"is_active": False},
    )
    assert disabled.status_code == 200
    assert disabled.json()["is_active"] is False
    assert _login_status(client, "managed_user", PASSWORD) == 401

    db_session.expire_all()
    actions = set(db_session.scalars(select(AuditEvent.action)))
    assert {"user.created", "user.role_changed", "user.status_changed"}.issubset(actions)


def test_admin_cannot_demote_or_disable_self_or_last_admin(
    client: TestClient, db_session
) -> None:
    """管理员不能降级/停用自己，且服务层保证至少保留一个启用管理员。"""

    admin = create_user(db_session, "solo_admin", PASSWORD, UserRole.ADMIN)
    tokens = _login(client, "solo_admin")
    headers = {"Authorization": f"Bearer {tokens['access_token']}"}

    demote = client.patch(
        f"/api/v1/users/{admin.id}/role",
        headers=headers,
        json={"role": "recruiter"},
    )
    assert demote.status_code == 409
    assert demote.json()["detail"] == "不能降级当前登录管理员"

    disable = client.patch(
        f"/api/v1/users/{admin.id}/status",
        headers=headers,
        json={"is_active": False},
    )
    assert disable.status_code == 409
    assert disable.json()["detail"] == "不能停用当前登录管理员"

    db_session.expire_all()
    refreshed = db_session.get(User, admin.id)
    assert refreshed is not None
    assert refreshed.role == UserRole.ADMIN.value
    assert refreshed.is_active is True

    with pytest.raises(AuthServiceError) as role_error:
        update_user_role(db_session, admin.id, UserRole.RECRUITER)
    assert role_error.value.status_code == 409
    assert role_error.value.message == "至少保留一个启用的管理员账号"

    with pytest.raises(AuthServiceError) as status_error:
        set_user_active(db_session, admin.id, False)
    assert status_error.value.status_code == 409
    assert status_error.value.message == "至少保留一个启用的管理员账号"


def test_user_management_rejects_recruiter_and_reviewer(client: TestClient, db_session) -> None:
    """招聘人员和审核人员不能访问用户管理读接口和写接口。"""

    recruiter = create_user(db_session, "no_admin_recruiter", PASSWORD, UserRole.RECRUITER)
    reviewer = create_user(db_session, "no_admin_reviewer", PASSWORD, UserRole.REVIEWER)
    for username in (recruiter.username, reviewer.username):
        tokens = _login(client, username)
        headers = {"Authorization": f"Bearer {tokens['access_token']}"}
        assert client.get("/api/v1/users", headers=headers).status_code == 403
        assert (
            client.post(
                "/api/v1/users",
                headers=headers,
                json={"username": "blocked_user", "password": PASSWORD, "role": "reviewer"},
            ).status_code
            == 403
        )
        assert (
            client.patch(
                f"/api/v1/users/{recruiter.id}/role",
                headers=headers,
                json={"role": "admin"},
            ).status_code
            == 403
        )


def _login_status(client: TestClient, username: str, password: str) -> int:
    response = client.post("/api/v1/auth/login", json={"username": username, "password": password})
    return response.status_code
