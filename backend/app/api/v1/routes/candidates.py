from fastapi import APIRouter, HTTPException

from app.mock_data import SAMPLE_RESULT, SAMPLE_RESUME
from app.schemas.contracts import CandidateDetail

router = APIRouter(prefix="/candidates", tags=["candidates"])


@router.get("/{candidate_code}", response_model=CandidateDetail)
def get_candidate(candidate_code: str) -> CandidateDetail:
    if candidate_code != SAMPLE_RESULT.candidate_code:
        raise HTTPException(status_code=404, detail="Candidate not found")
    return CandidateDetail(result=SAMPLE_RESULT, resume=SAMPLE_RESUME)
