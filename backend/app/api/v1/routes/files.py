"""文件上传、下载和元数据查询接口。

职责：
- 接收浏览器上传的简历文件并调用文件服务完成校验、去重和持久化；
- 提供受认证保护的文件下载和元数据查询；
- 将服务层业务异常转换为稳定的 HTTP 状态码，不暴露 MinIO 细节。

上游调用方：FastAPI 在注册 v1 路由时加载；前端上传页和文件详情页调用。
下游依赖：get_current_user 鉴权、get_db、app.services.files、attachment_response。
"""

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
    """上传一份简历文件，并返回文件、批次和重复检测结果。

    参数：
    - file：FastAPI 解析的 UploadFile，包含文件名和请求体；
    - batch_id：可选已有批次主键，None 时由服务层自动创建批次；
    - current_user：当前登录用户，上传人 ID 写入业务记录；
    - db：请求级数据库 Session。

    返回：
    - FileUploadResponse：FILE 编号、批次编号、对象键、哈希、大小和 duplicate 状态。

    【被谁调用】：前端上传页调用 POST /api/v1/files/upload 时由 FastAPI 执行。
    【调用了谁】：UploadFile.read、store_resume_file、HTTPException、FileUploadResponse。
    """

    # 多读 1 字节用于识别“刚好超过上限”的文件，同时限制内存读取量，避免超大文件拖垮进程。
    content = await file.read(settings.max_upload_size_bytes + 1)
    # 服务层负责业务校验和存储；路由层只把 FileServiceError 映射成对应 HTTP 状态码。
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
    # duplicate=true 表示同批次已有相同 SHA256；status 字段用于前端直接展示去重结果。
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
    """下载原始简历文件，校验完整性并记录下载审计。

    参数：
    - file_code：对外 FILE 编号；
    - current_user：当前登录用户，作为下载审计的操作人；
    - db：请求级数据库 Session。

    返回：
    - Response：带附件响应头的原始文件内容。

    【被谁调用】：前端或 API 客户端请求 GET /api/v1/files/{file_code}/download 时执行。
    【调用了谁】：read_stored_file、HTTPException、attachment_response。
    """

    # 文件读取失败或完整性校验失败不能返回半截内容，因此统一先转成 HTTP 错误。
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
    """查询文件元数据，不返回 MinIO 原始对象内容。

    参数：
    - file_code：对外 FILE 编号；
    - _：已认证用户依赖，当前路由不需要读取用户字段；
    - db：请求级数据库 Session。

    返回：
    - FileRecordResponse：文件名、批次、对象键、哈希、大小和上传状态。

    【被谁调用】：前端文件详情或解析状态页面调用 GET /api/v1/files/{file_code}。
    【调用了谁】：get_file_by_code、HTTPException、FileRecordResponse。
    """

    # 元数据查询只读 MySQL，不触发 MinIO 下载，避免列表页产生额外对象存储流量。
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
