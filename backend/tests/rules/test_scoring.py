"""评分模块单测：技能组 all_of/any_of、50/30/20 总分、经验与项目分、空数据处理。"""

from __future__ import annotations

from app.services.rules.scoring import (
    WeightConfig,
    calculate_experience_score,
    calculate_project_score,
    calculate_score,
    calculate_skill_score,
)
from app.services.rules.skill_matcher import match_skills
from tests.rules.fixtures import (
    candidate,
    evidence,
    experience,
    group,
    job,
    project,
    rule,
    skill,
)


def test_all_of_uses_average():
    jd = job(groups=[group("g1", ["Java", "Python"], operator="all_of")])
    cand = candidate(
        "C1",
        skills=[skill("Java", ev=evidence("E1")), skill("Python")],
    )
    # Java direct=1.0, Python 无证据 missing=0 -> 平均 0.5 -> 50
    assert calculate_skill_score(match_skills(cand, jd), jd) == 50.0


def test_any_of_uses_max():
    jd = job(groups=[group("g1", ["Java", "Python"], operator="any_of")])
    cand = candidate(
        "C1",
        skills=[skill("Java", ev=evidence("E1")), skill("Python")],
    )
    # max(1.0, 0) = 1.0 -> 100
    assert calculate_skill_score(match_skills(cand, jd), jd) == 100.0


def test_weighted_skill_score():
    jd = job(
        groups=[
            group("g1", ["Java"], weight=3.0),
            group("g2", ["Python"], weight=1.0),
        ]
    )
    cand = candidate("C1", skills=[skill("Java", ev=evidence("E1"))])
    # (1.0*3 + 0*1) / 4 = 0.75 -> 75
    assert calculate_skill_score(match_skills(cand, jd), jd) == 75.0


def test_no_skill_groups_score_zero():
    assert calculate_skill_score([], job()) == 0.0


def test_experience_score_fit_and_relevance():
    jd = job(
        hard=[rule("exp", "experience_years", "gte", 2)],
        groups=[group("g1", ["Java"])],
    )
    cand = candidate(
        "C1",
        experiences=[
            experience("Java 工程师", "2020-01", "2022-01", responsibilities=["Java 开发"])
        ],
    )
    # 24/24 fit=1.0, relevance=1.0 -> 100
    assert calculate_experience_score(cand, jd) == 100.0


def test_no_fulltime_experience_score_zero():
    jd = job(groups=[group("g1", ["Java"])])
    assert calculate_experience_score(candidate("C1"), jd) == 0.0
    intern = candidate(
        "C2",
        experiences=[experience("实习", "2020-01", "2022-01", employment_type="intern")],
    )
    assert calculate_experience_score(intern, jd) == 0.0


def test_project_score_requires_evidence():
    jd = job(groups=[group("g1", ["Java"])])
    no_ev = candidate("C1", projects=[project(tech_stack=["Java"])])
    # 无证据 -> 技能相关度按 0，证据占比 0
    assert calculate_project_score(no_ev, jd) == 0.0
    with_ev = candidate("C2", projects=[project(tech_stack=["Java"], ev=evidence("E1"))])
    # 0.7*1.0 + 0.3*1.0 = 100
    assert calculate_project_score(with_ev, jd) == 100.0


def test_total_score_weights_50_30_20():
    jd = job(
        hard=[rule("exp", "experience_years", "gte", 2)],
        groups=[group("g1", ["Java"])],
    )
    cand = candidate(
        "C1",
        experiences=[
            experience("Java 工程师", "2020-01", "2022-01", responsibilities=["Java 开发"])
        ],
        skills=[skill("Java", ev=evidence("E1"))],
        projects=[project(tech_stack=["Java"], ev=evidence("E2"))],
    )
    score = calculate_score(cand, jd)
    assert score.skill_score == 100.0
    assert score.experience_score == 100.0
    assert score.project_score == 100.0
    assert score.total_score == 100.0
    assert (score.skill_weight, score.experience_weight, score.project_weight) == (0.5, 0.3, 0.2)


def test_custom_weights_change_total():
    jd = job(groups=[group("g1", ["Java"])])
    cand = candidate("C1", skills=[skill("Java", ev=evidence("E1"))])
    score = calculate_score(cand, jd, weights=WeightConfig(skill=1.0, experience=0.0, project=0.0))
    assert score.total_score == 100.0


def test_empty_candidate_does_not_crash():
    jd = job(
        hard=[rule("edu", "education", "gte", "本科")],
        groups=[group("g1", ["Java"])],
    )
    score = calculate_score(candidate("C1"), jd)
    assert score.total_score == 0.0
    assert 0 <= score.total_score <= 100
