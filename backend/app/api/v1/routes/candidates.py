"""候选人详情接口：当前返回虚构候选人结果，后续接入权限和数据库查询。"""

from fastapi import APIRouter, HTTPException

from app.mock_data import SAMPLE_RESULT, SAMPLE_RESUME
from app.schemas.contracts import CandidateDetail

router = APIRouter(prefix="/candidates", tags=["candidates"])


@router.get("/{candidate_code}", response_model=CandidateDetail)
def get_candidate(candidate_code: str) -> CandidateDetail:
    """按候选人编号返回安全详情；未知编号返回 404。"""
    if candidate_code != SAMPLE_RESULT.candidate_code:
        raise HTTPException(status_code=404, detail="Candidate not found")
    return CandidateDetail(result=SAMPLE_RESULT, resume=SAMPLE_RESUME)
