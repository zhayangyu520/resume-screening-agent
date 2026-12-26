"""简历批次创建与查询接口。

职责：
- 创建可选关联岗位的简历上传批次；
- 查询批次基本信息及批次下的文件元数据；
- 把批次服务的业务异常映射为 HTTP 响应。

上游调用方：FastAPI 路由注册；前端批次管理、上传批量简历页面。
下游依赖：get_current_user 鉴权、get_db、app.services.files、contracts 响应模型。
"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.session import get_db
from app.schemas.auth import CurrentUser
from app.schemas.contracts import FileRecordResponse, ResumeBatchCreate, ResumeBatchResponse
from app.services.files import FileServiceError, create_batch, get_batch, list_batch_files

router = APIRouter(prefix="/resume-batches", tags=["resume-batches"])


def _to_response(batch) -> ResumeBatchResponse:
    """把 ResumeBatch ORM 对象转换为 API 响应模型。

    参数：
    - batch：resume_batches 表中的 ORM 实例。

    返回：
    - ResumeBatchResponse：只包含批次对外字段的响应模型。

    【被谁调用】：add_batch、read_batch。
    【调用了谁】：ResumeBatchResponse 构造。
    """

    # 统一在这里做 ORM 到响应模型的字段映射，避免不同路由返回字段不一致。
    return ResumeBatchResponse(
        id=batch.id,
        batch_code=batch.batch_code,
        job_id=batch.job_id,
        created_by=batch.created_by,
        status=batch.status,
    )


@router.post("", response_model=ResumeBatchResponse, status_code=201)
def add_batch(
    payload: ResumeBatchCreate,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ResumeBatchResponse:
    """创建简历批次，可选绑定一个岗位。

    参数：
    - payload：包含 job_id（可为 None）的批次创建请求；
    - current_user：当前登录用户，写入 created_by；
    - db：请求级数据库 Session。

    返回：
    - ResumeBatchResponse：已创建的批次摘要。

    【被谁调用】：前端调用 POST /api/v1/resume-batches 时执行。
    【调用了谁】：create_batch、_to_response、HTTPException。
    """

    # 服务层负责确认岗位存在并写批次审计，路由层只转换错误与响应格式。
    try:
        batch = create_batch(db, current_user.id, payload.job_id)
    except FileServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return _to_response(batch)


@router.get("/{batch_id}", response_model=ResumeBatchResponse)
def read_batch(
    batch_id: int,
    _: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ResumeBatchResponse:
    """按数据库主键查询批次基本信息。

    参数：
    - batch_id：resume_batches.id 主键；
    - _：已认证用户依赖；
    - db：请求级数据库 Session。

    返回：
    - ResumeBatchResponse：批次摘要。

    【被谁调用】：前端调用 GET /api/v1/resume-batches/{batch_id} 时执行。
    【调用了谁】：get_batch、_to_response、HTTPException。
    """

    try:
        return _to_response(get_batch(db, batch_id))
    except FileServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.get("/{batch_id}/files", response_model=list[FileRecordResponse])
def read_batch_files(
    batch_id: int,
    _: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[FileRecordResponse]:
    """查询一个批次下的全部文件元数据。

    参数：
    - batch_id：resume_batches.id 主键；
    - _：已认证用户依赖；
    - db：请求级数据库 Session。

    返回：
    - list[FileRecordResponse]：批次文件列表，按数据库主键升序。

    【被谁调用】：前端调用 GET /api/v1/resume-batches/{batch_id}/files 时执行。
    【调用了谁】：get_batch、list_batch_files、FileRecordResponse。
    """

    # 先确认批次存在，再读取其文件，避免不存在的批次被误当作空列表。
    try:
        batch = get_batch(db, batch_id)
    except FileServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    # 只暴露元数据，不返回 MinIO 内容；前端可按需再调用独立下载接口。
    return [
        FileRecordResponse(
            file_code=item.file_code,
            original_name=item.original_name,
            batch_id=item.batch_id,
            object_key=item.object_key,
            sha256=item.sha256,
            size_bytes=item.size_bytes,
            mime_type=item.mime_type,
            upload_status=item.upload_status,
            uploaded_by=item.uploaded_by,
        )
        for item in list_batch_files(db, batch.id)
    ]
