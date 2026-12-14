"""文件上传接口：校验文件类型与大小，并计算 SHA256；后续接入 MinIO 持久化。"""

from hashlib import sha256
from uuid import uuid4

from fastapi import APIRouter, File, HTTPException, UploadFile

from app.core.config import settings
from app.schemas.contracts import FileUploadResponse

router = APIRouter(prefix="/files", tags=["files"])

ALLOWED_TYPES = {
    "application/pdf": "pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "docx",
    "text/markdown": "markdown",
    "text/plain": "markdown",
}


@router.post("/upload", response_model=FileUploadResponse)
async def upload_file(file: UploadFile = File(...)) -> FileUploadResponse:
    """接收简历文件，校验 20 MB 限制和 MIME 类型，并返回 SHA256 元数据。"""
    content = await file.read()
    if len(content) > settings.max_upload_size_bytes:
        raise HTTPException(status_code=413, detail="File too large")
    if file.content_type not in ALLOWED_TYPES:
        raise HTTPException(status_code=415, detail="Unsupported file type")
    return FileUploadResponse(
        file_id=f"FILE-{uuid4().hex[:8].upper()}",
        file_name=file.filename or "unnamed",
        mime_type=file.content_type or "application/octet-stream",
        size_bytes=len(content),
        sha256=sha256(content).hexdigest(),
        status="accepted_for_processing",
    )
