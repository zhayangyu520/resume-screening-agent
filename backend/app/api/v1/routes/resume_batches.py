"""简历批次创建和查询接口。"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.session import get_db
from app.schemas.auth import CurrentUser
from app.schemas.contracts import FileRecordResponse, ResumeBatchCreate, ResumeBatchResponse
from app.services.files import FileServiceError, create_batch, get_batch, list_batch_files

router = APIRouter(prefix="/resume-batches", tags=["resume-batches"])


def _to_response(batch) -> ResumeBatchResponse:
    """把 ORM 批次对象转换为 API 响应。"""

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
    """创建简历批次，可关联一个岗位。"""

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
    """查询批次基本信息。"""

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
    """查询批次下的全部文件元数据。"""

    try:
        batch = get_batch(db, batch_id)
    except FileServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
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
