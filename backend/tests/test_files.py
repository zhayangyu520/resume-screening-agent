"""MinIO 文件上传和 files 表持久化测试。"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.session import get_db
from app.main import app
from app.models import Base
from app.models.audit import AuditEvent
from app.models.resume import StoredFile
from app.schemas.contracts import UserRole
from app.services.auth import create_user

PASSWORD = "StrongPass123"
PDF_BYTES = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n%%EOF\n"


@pytest.fixture()
def db_session():
    """每个测试使用独立内存数据库。"""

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
    """覆盖数据库依赖并返回测试客户端。"""

    def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    test_client = TestClient(app)
    try:
        yield test_client
    finally:
        app.dependency_overrides.clear()


@pytest.fixture()
def auth_headers(client: TestClient, db_session) -> dict[str, str]:
    """创建招聘人员并返回 Bearer 认证头。"""

    create_user(db_session, "uploader", PASSWORD, UserRole.RECRUITER)
    response = client.post(
        "/api/v1/auth/login", json={"username": "uploader", "password": PASSWORD}
    )
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


@pytest.fixture()
def fake_minio(monkeypatch):
    """用内存集合模拟 MinIO，避免测试依赖外部服务。"""

    objects: set[str] = set()
    uploads: list[str] = []

    def fake_exists(object_key: str) -> bool:
        return object_key in objects

    def fake_upload(object_key: str, data: bytes, content_type: str) -> None:
        assert data
        assert content_type
        objects.add(object_key)
        uploads.append(object_key)

    monkeypatch.setattr("app.services.files.object_exists", fake_exists)
    monkeypatch.setattr("app.services.files.upload_bytes", fake_upload)
    return objects, uploads


def _upload_pdf(client: TestClient, headers: dict[str, str], batch_id: int | None = None):
    data = {"batch_id": str(batch_id)} if batch_id is not None else {}
    return client.post(
        "/api/v1/files/upload",
        headers=headers,
        files={"file": ("resume.pdf", PDF_BYTES, "application/pdf")},
        data=data,
    )


def test_upload_pdf_creates_batch_and_file(
    client: TestClient, db_session, auth_headers, fake_minio
) -> None:
    objects, uploads = fake_minio
    response = _upload_pdf(client, auth_headers)
    assert response.status_code == 200
    body = response.json()
    assert body["duplicate"] is False
    assert body["status"] == "stored"
    assert body["batch_code"].startswith("BATCH-")
    assert len(objects) == 1
    assert len(uploads) == 1
    assert db_session.scalar(select(StoredFile)) is not None


def test_duplicate_same_batch_not_reuploaded(
    client: TestClient, db_session, auth_headers, fake_minio
) -> None:
    _, uploads = fake_minio
    first = _upload_pdf(client, auth_headers)
    batch_id = first.json()["batch_id"]
    second = _upload_pdf(client, auth_headers, batch_id=batch_id)
    assert second.status_code == 200
    assert second.json()["duplicate"] is True
    assert second.json()["file_id"] == first.json()["file_id"]
    assert len(uploads) == 1
    assert len(list(db_session.scalars(select(StoredFile)))) == 1


def test_cross_batch_reuses_object(
    client: TestClient, db_session, auth_headers, fake_minio
) -> None:
    _, uploads = fake_minio
    first = _upload_pdf(client, auth_headers)
    second = _upload_pdf(client, auth_headers)
    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json()["batch_id"] != second.json()["batch_id"]
    assert first.json()["file_id"] != second.json()["file_id"]
    assert first.json()["object_key"] == second.json()["object_key"]
    assert len(uploads) == 1
    assert len(list(db_session.scalars(select(StoredFile)))) == 2


def test_invalid_pdf_and_empty_file_rejected(client: TestClient, auth_headers, fake_minio) -> None:
    invalid = client.post(
        "/api/v1/files/upload",
        headers=auth_headers,
        files={"file": ("fake.pdf", b"not a pdf", "application/pdf")},
    )
    assert invalid.status_code == 415
    empty = client.post(
        "/api/v1/files/upload",
        headers=auth_headers,
        files={"file": ("empty.pdf", b"", "application/pdf")},
    )
    assert empty.status_code == 400


def test_upload_requires_auth_and_metadata_can_be_read(
    client: TestClient, auth_headers, fake_minio
) -> None:
    anonymous = client.post(
        "/api/v1/files/upload",
        files={"file": ("resume.pdf", PDF_BYTES, "application/pdf")},
    )
    assert anonymous.status_code == 401

    uploaded = _upload_pdf(client, auth_headers)
    metadata = client.get(f"/api/v1/files/{uploaded.json()['file_id']}", headers=auth_headers)
    assert metadata.status_code == 200
    assert metadata.json()["sha256"] == uploaded.json()["sha256"]


def test_download_file_returns_exact_bytes_and_audits(
    client: TestClient, db_session, auth_headers, fake_minio, monkeypatch
) -> None:
    """原始文件下载应校验字节、返回附件响应并记录 file.downloaded 审计。"""

    uploaded = _upload_pdf(client, auth_headers)
    monkeypatch.setattr("app.services.files.read_bytes", lambda _key: PDF_BYTES)

    response = client.get(
        f"/api/v1/files/{uploaded.json()['file_id']}/download",
        headers=auth_headers,
    )
    assert response.status_code == 200
    assert response.content == PDF_BYTES
    assert response.headers["content-type"].startswith("application/pdf")
    assert "attachment" in response.headers["content-disposition"]
    assert "resume.pdf" in response.headers["content-disposition"]
    assert response.headers["x-content-type-options"] == "nosniff"

    events = list(
        db_session.scalars(select(AuditEvent).where(AuditEvent.action == "file.downloaded"))
    )
    assert len(events) == 1
    assert events[0].entity_id == uploaded.json()["file_id"]


def test_download_file_requires_auth_and_missing_file_is_404(
    client: TestClient, auth_headers
) -> None:
    anonymous = client.get("/api/v1/files/FILE-NOT-FOUND/download")
    assert anonymous.status_code == 401
    missing = client.get("/api/v1/files/FILE-NOT-FOUND/download", headers=auth_headers)
    assert missing.status_code == 404
