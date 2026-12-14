"""验证共享 Schema 的序列化行为，并检查排序安全视图不包含敏感字段。"""

from app.schemas.contracts import RankingCandidateView


def test_ranking_view_excludes_sensitive_fields() -> None:
    fields = set(RankingCandidateView.model_fields)
    forbidden = {
        "name",
        "phone",
        "email",
        "gender",
        "age",
        "native_place",
        "photo",
        "contact",
        "address",
    }
    assert fields.isdisjoint(forbidden)
    assert "candidate_code" in fields


def test_ranking_view_round_trip() -> None:
    payload = {
        "candidate_code": "CAND-001",
        "resume_version_id": "RESUME-V-001",
        "education": [],
        "experiences": [],
        "projects": [],
        "skills": [],
        "certificates": [],
    }
    assert RankingCandidateView.model_validate(payload).candidate_code == "CAND-001"
