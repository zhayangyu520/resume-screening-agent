"""文件上传和元数据查询接口。"""

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.api.v1.downloads import attachment_response
from app.core.config import settings
from app.db.session import get_db
from app.schemas.auth import CurrentUser
from app.schemas.contracts import FileRecordResponse, FileUploadResponse
from app.services.files import (
    FileServiceError,
    get_file_by_code,
    read_stored_file,
    store_resume_file,
)

router = APIRouter(prefix="/files", tags=["files"])


@router.post("/upload", response_model=FileUploadResponse)
async def upload_file(
    file: UploadFile = File(...),
    batch_id: int | None = Form(default=None),
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> FileUploadResponse:
    """校验并上传简历文件到 MinIO，同时写入 files 表；同批次重复文件返回 duplicate=true。"""

    content = await file.read(settings.max_upload_size_bytes + 1)
    try:
        result = store_resume_file(
            db,
            file_name=file.filename or "unnamed",
            content=content,
            uploaded_by=current_user.id,
            batch_id=batch_id,
        )
    except FileServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    stored = result.stored_file
    return FileUploadResponse(
        file_id=stored.file_code,
        file_name=stored.original_name,
        batch_id=result.batch.id,
        batch_code=result.batch.batch_code,
        object_key=stored.object_key,
        mime_type=stored.mime_type,
        size_bytes=stored.size_bytes,
        sha256=stored.sha256,
        duplicate=result.duplicate,
        uploaded_by=stored.uploaded_by,
        status="duplicate" if result.duplicate else "stored",
    )


@router.get("/{file_code}/download")
def download_file(
    file_code: str,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    """下载原始简历文件；校验完整性并记录 file.downloaded 审计。"""

    try:
        stored, content = read_stored_file(db, file_code, actor_id=current_user.id)
    except FileServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return attachment_response(stored, content)


@router.get("/{file_code}", response_model=FileRecordResponse)
def get_file(
    file_code: str,
    _: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> FileRecordResponse:
    """查询文件元数据，不返回 MinIO 原始对象内容。"""

    try:
        stored = get_file_by_code(db, file_code)
    except FileServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return FileRecordResponse(
        file_code=stored.file_code,
        original_name=stored.original_name,
        batch_id=stored.batch_id,
        object_key=stored.object_key,
        sha256=stored.sha256,
        size_bytes=stored.size_bytes,
        mime_type=stored.mime_type,
        upload_status=stored.upload_status,
        uploaded_by=stored.uploaded_by,
    )
