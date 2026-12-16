"""候选人详情接口：从 MySQL 读取安全结果，不返回联系方式等敏感信息。"""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.session import get_db
from app.schemas.auth import CurrentUser
from app.schemas.contracts import CandidateDetail
from app.services.candidates import CandidateServiceError, get_candidate_detail

router = APIRouter(prefix="/candidates", tags=["candidates"])


@router.get("/{candidate_code}", response_model=CandidateDetail)
def get_candidate(
    candidate_code: str,
    task_code: str | None = Query(default=None),
    _: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CandidateDetail:
    """按候选人编号返回安全详情；可选 task_code 查看指定历史任务结果。"""

    try:
        return get_candidate_detail(db, candidate_code, task_code=task_code)
    except CandidateServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
