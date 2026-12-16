"""排序与结果构造单测：同分规则、证据覆盖率、敏感字段隔离与拒绝结果。"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.schemas.contracts import (
    HumanDisposition,
    RankingCandidateView,
    RuleCondition,
    ScreeningEligibility,
)
from app.services.rules.ranking import calculate_evidence_coverage, rank_candidates
from tests.rules.fixtures import candidate, education, evidence, experience, group, job, skill


def _strong_candidate(code):
    return candidate(
        code,
        education_items=[education("本科", evidence("E1"))],
        experiences=[
            experience(
                "Java 工程师", "2020-01", "2022-01",
                responsibilities=["Java 开发"], ev=evidence("E2"),
            )
        ],
        skills=[skill("Java", ev=evidence("E3"))],
    )


def test_rank_candidates_constructs_result_and_sorts():
    jd = job(
        hard=[RuleCondition(rule_id="edu", type="education", operator="gte", value="本科")],
        groups=[group("g1", ["Java"])],
    )
    results = rank_candidates([_strong_candidate("C1")], jd)
    assert len(results) == 1
    r = results[0]
    assert r.eligibility == ScreeningEligibility.ELIGIBLE
    assert r.human_disposition == HumanDisposition.UNREVIEWED
    assert r.scores is not None
    assert r.result_id.startswith("RESULT-C1-")
    assert r.task_id == "TASK-PENDING"
    assert r.ranking_reasons
    assert len(r.evidence) == 3


def test_rejected_has_no_scores():
    jd = job(
        hard=[RuleCondition(rule_id="edu", type="education", operator="gte", value="博士")],
        groups=[group("g1", ["Java"])],
    )
    results = rank_candidates([_strong_candidate("C1")], jd)
    r = results[0]
    assert r.eligibility == ScreeningEligibility.REJECTED
    assert r.scores is None
    assert r.hard_conditions[0].result == "fail"
    assert r.ranking_reasons


def test_tie_break_candidate_code_ascending():
    jd = job(groups=[group("g1", ["Java"])])
    results = rank_candidates(
        [_strong_candidate("C3"), _strong_candidate("C1"), _strong_candidate("C2")], jd
    )
    codes = [r.candidate_code for r in results]
    assert codes == ["C1", "C2", "C3"]


def test_tie_break_evidence_coverage_descending():
    jd = job(groups=[group("g1", ["Java"])])
    low = candidate("C1", skills=[skill("Java")])  # 有声明无证据 -> 覆盖低
    high = candidate("C2", skills=[skill("Java", ev=evidence("E1"))])
    results = rank_candidates([low, high], jd)
    assert [r.candidate_code for r in results] == ["C2", "C1"]


def test_tie_break_experience_score_descending():
    from app.schemas.contracts import RuleCondition
    from app.services.rules.scoring import WeightConfig

    jd = job(
        hard=[RuleCondition(rule_id="exp", type="experience_years", operator="gte", value=1)],
        groups=[group("g1", ["Java"])],
    )
    # 权重把经验分从总分中剔除，使两人 total/coverage 完全相同，
    # 只靠第三排序键 experience_score 决定先后（相关性低者经验分更低）。
    all_relevant = candidate(
        "C1",
        experiences=[experience("Java 工程师", "2020-01", "2022-01", responsibilities=["Java"])],
        skills=[skill("Java", ev=evidence("E1"))],
    )
    partly_relevant = candidate(
        "C2",
        experiences=[
            experience("Java 工程师", "2020-01", "2022-01", responsibilities=["Java"]),
            experience("销售", "2019-01", "2020-01", responsibilities=["客户沟通"]),
        ],
        skills=[skill("Java", ev=evidence("E1"))],
    )
    results = rank_candidates(
        [partly_relevant, all_relevant],
        jd,
        weights=WeightConfig(skill=1.0, experience=0.0, project=0.0),
    )
    assert [r.candidate_code for r in results] == ["C1", "C2"]
    assert results[0].scores.total_score == results[1].scores.total_score
    assert results[0].evidence_coverage == results[1].evidence_coverage
    assert results[0].scores.experience_score > results[1].scores.experience_score


def test_evidence_coverage_no_items_zero():
    assert calculate_evidence_coverage([], []) == 0.0


def test_sensitive_fields_cannot_enter_ranking_view():
    forbidden = {
        "name": "张三", "phone": "13800000000", "email": "a@b.com",
        "gender": "男", "age": 30, "native_place": "某地", "photo": "x",
    }
    with pytest.raises(ValidationError):
        RankingCandidateView(candidate_code="C1", resume_version_id="R1", **forbidden)
    # 安全视图字段集合本身不含敏感字段
    assert set(RankingCandidateView.model_fields).isdisjoint(forbidden.keys())


def test_empty_candidate_rank_does_not_crash():
    jd = job(groups=[group("g1", ["Java"])])
    results = rank_candidates([candidate("EMPTY")], jd)
    assert len(results) == 1
    assert results[0].scores is not None
    assert results[0].evidence_coverage == 0.0
