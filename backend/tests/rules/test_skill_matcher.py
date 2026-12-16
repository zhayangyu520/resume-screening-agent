"""技能三态匹配单测：direct/adjacent/missing、证据要求与同族关系。"""

from __future__ import annotations

from app.schemas.contracts import SkillMatchStatus
from app.services.rules.skill_aliases import classify_alias, normalize_skill
from app.services.rules.skill_matcher import STATUS_COEFFICIENT, match_skills
from tests.rules.fixtures import candidate, evidence, group, job, project, skill


def _first(matches, skill_name):
    return next(m for m in matches if m.skill == skill_name)


def test_direct_requires_evidence():
    jd = job(groups=[group("g1", ["Java"])])
    with_ev = candidate("C1", skills=[skill("Java", ev=evidence("E1"))])
    assert _first(match_skills(with_ev, jd), "Java").status == SkillMatchStatus.DIRECT
    no_ev = candidate("C2", skills=[skill("Java")])
    item = _first(match_skills(no_ev, jd), "Java")
    assert item.status == SkillMatchStatus.MISSING
    assert "待核验" in item.explanation


def test_adjacent_via_conservative_alias_with_evidence():
    jd = job(groups=[group("g1", ["JavaScript"])])
    # js 是 javascript 的保守同族，且有证据 -> adjacent
    cand = candidate("C1", skills=[skill("js", ev=evidence("E1"))])
    item = _first(match_skills(cand, jd), "JavaScript")
    assert item.status == SkillMatchStatus.ADJACENT
    assert item.evidence_ids == ["E1"]


def test_unrelated_skill_is_missing():
    assert classify_alias("Java", "Python") is False
    jd = job(groups=[group("g1", ["Java"])])
    cand = candidate("C1", skills=[skill("Python", ev=evidence("E1"))])
    assert _first(match_skills(cand, jd), "Java").status == SkillMatchStatus.MISSING


def test_learning_intent_is_missing():
    jd = job(groups=[group("g1", ["Java"])])
    cand = candidate("C1", skills=[skill("Java", context="了解过", ev=evidence("E1"))])
    item = _first(match_skills(cand, jd), "Java")
    assert item.status == SkillMatchStatus.MISSING
    assert "学习意愿" in item.explanation


def test_project_tech_stack_can_be_direct():
    jd = job(groups=[group("g1", ["Python"])])
    cand = candidate("C1", projects=[project(tech_stack=["python"], ev=evidence("E2"))])
    assert _first(match_skills(cand, jd), "Python").status == SkillMatchStatus.DIRECT


def test_dedup_across_groups_and_coefficients():
    jd = job(groups=[group("g1", ["Java"]), group("g2", ["Java"])])
    matches = match_skills(candidate("C1"), jd)
    assert len(matches) == 1
    assert STATUS_COEFFICIENT[SkillMatchStatus.DIRECT] == 1.0
    assert STATUS_COEFFICIENT[SkillMatchStatus.ADJACENT] == 0.6
    assert STATUS_COEFFICIENT[SkillMatchStatus.MISSING] == 0.0


def test_normalize_skill_is_stable():
    assert normalize_skill("  Spring_Boot ") == "spring boot"
    assert normalize_skill("spring-boot") == normalize_skill("Spring Boot")


def test_explicit_adjacent_context_is_not_treated_as_direct():
    """抽取器标为“相近技能”的同名技能只能判 adjacent，不能误判 direct。"""
    jd = job(groups=[group("g1", ["TypeScript"])])
    cand = candidate(
        "C1",
        skills=[skill("TypeScript", context="相近技能", ev=evidence("E1"))],
    )
    item = _first(match_skills(cand, jd), "TypeScript")
    assert item.status == SkillMatchStatus.ADJACENT
    assert item.evidence_ids == ["E1"]
