"""硬性条件过滤单测：学历/年限/证书/必备技能三态与总体资格判定。"""

from __future__ import annotations

from app.schemas.contracts import ScreeningEligibility
from app.services.rules.hard_filter import (
    FAIL,
    PASS,
    UNKNOWN,
    evaluate_hard_conditions,
    merged_fulltime_months,
)
from tests.rules.fixtures import (
    candidate,
    certificate,
    education,
    evidence,
    experience,
    group,
    job,
    rule,
    skill,
)


def _only(result, rule_id):
    return next(c for c in result.conditions if c.rule_id == rule_id)


def test_education_pass_fail_unknown():
    jd = job(hard=[rule("edu", "education", "gte", "本科")])
    # pass：本科(2) >= 本科(2)
    passed = evaluate_hard_conditions(
        candidate("C1", education_items=[education("本科")]), jd
    )
    assert _only(passed, "edu").result == PASS
    # fail：大专(1) < 本科(2)
    failed = evaluate_hard_conditions(
        candidate("C2", education_items=[education("大专")]), jd
    )
    assert _only(failed, "edu").result == FAIL
    # unknown：学历缺失
    unknown = evaluate_hard_conditions(candidate("C3"), jd)
    assert _only(unknown, "edu").result == UNKNOWN


def test_education_unmappable_requirement_is_unknown():
    jd = job(hard=[rule("edu", "education", "gte", "不清楚")])
    result = evaluate_hard_conditions(
        candidate("C1", education_items=[education("本科")]), jd
    )
    assert _only(result, "edu").result == UNKNOWN


def test_experience_pass_fail_unknown():
    jd = job(hard=[rule("exp", "experience_years", "gte", 3)])
    exp = experience("Java 工程师", "2020-01", "2023-01")
    # pass：3 年
    passed = evaluate_hard_conditions(candidate("C1", experiences=[exp]), jd)
    assert _only(passed, "exp").result == PASS
    # fail：1 年
    short = experience("Java 工程师", "2022-01", "2023-01")
    failed = evaluate_hard_conditions(candidate("C2", experiences=[short]), jd)
    assert _only(failed, "exp").result == FAIL
    # unknown：日期缺失
    incomplete = experience("Java 工程师", "2020-01", None)
    unknown = evaluate_hard_conditions(candidate("C3", experiences=[incomplete]), jd)
    assert _only(unknown, "exp").result == UNKNOWN


def test_internship_not_counted():
    jd = job(hard=[rule("exp", "experience_years", "gte", 2)])
    intern = experience("实习", "2020-01", "2023-01", employment_type="intern")
    result = evaluate_hard_conditions(candidate("C1", experiences=[intern]), jd)
    assert _only(result, "exp").result == FAIL
    assert merged_fulltime_months(candidate("C1", experiences=[intern]))[0] == 0


def test_overlapping_fulltime_dedup():
    e1 = experience("A", "2020-01", "2021-12")
    e2 = experience("B", "2021-06", "2022-05")
    # 重叠区间 2021-06..2021-12 只算一次 -> 29 个月（2020-01..2022-05）
    months, has_missing = merged_fulltime_months(candidate("C1", experiences=[e1, e2]))
    assert has_missing is False
    assert months == 29


def test_certificate_three_states():
    jd = job(hard=[rule("cert", "certificate", "contains", "软考中级")])
    # unknown：空证书列表
    assert _only(evaluate_hard_conditions(candidate("C1"), jd), "cert").result == UNKNOWN
    # fail：有证书但不匹配
    other = candidate("C2", certificates=[certificate("PMP")])
    assert _only(evaluate_hard_conditions(other, jd), "cert").result == FAIL
    # pass：命中
    matched = candidate("C3", certificates=[certificate("软考中级证书", evidence("E1"))])
    assert _only(evaluate_hard_conditions(matched, jd), "cert").result == PASS


def test_required_skill_three_states():
    jd = job(hard=[rule("skill", "skill", "any_of", "Java")])
    # pass：direct + 证据
    direct = candidate("C1", skills=[skill("Java", ev=evidence("E1"))])
    assert _only(evaluate_hard_conditions(direct, jd), "skill").result == PASS
    # unknown：有声明无证据
    declared = candidate("C2", skills=[skill("Java")])
    assert _only(evaluate_hard_conditions(declared, jd), "skill").result == UNKNOWN
    # fail：有结构化能力但缺失技能
    missing = candidate("C3", skills=[skill("Python", ev=evidence("E2"))])
    assert _only(evaluate_hard_conditions(missing, jd), "skill").result == FAIL
    # unknown：全部能力为空
    assert _only(evaluate_hard_conditions(candidate("C4"), jd), "skill").result == UNKNOWN


def test_eligibility_rejected_review_and_eligible():
    edu_rule = rule("edu", "education", "gte", "本科")
    exp_rule = rule("exp", "experience_years", "gte", 2)
    # fail -> rejected
    jd = job(hard=[edu_rule, exp_rule])
    low = candidate("C1", education_items=[education("大专")],
                    experiences=[experience("Java", "2020-01", "2022-01")])
    assert evaluate_hard_conditions(low, jd).eligibility == ScreeningEligibility.REJECTED
    # unknown（全职经历日期缺失）-> review_required
    incomplete_exp = candidate(
        "C2",
        education_items=[education("本科")],
        experiences=[experience("Java", "2020-01", None)],
    )
    review_result = evaluate_hard_conditions(incomplete_exp, jd)
    assert review_result.eligibility == ScreeningEligibility.REVIEW_REQUIRED
    # all pass -> eligible
    good = candidate(
        "C3",
        education_items=[education("本科")],
        experiences=[experience("Java", "2020-01", "2022-01")],
    )
    assert evaluate_hard_conditions(good, jd).eligibility == ScreeningEligibility.ELIGIBLE


def test_non_mandatory_fail_does_not_reject():
    jd = job(hard=[rule("cert", "certificate", "contains", "软考", mandatory=False)])
    result = evaluate_hard_conditions(candidate("C1"), jd)
    assert result.eligibility == ScreeningEligibility.ELIGIBLE
    assert "非必填" in _only(result, "cert").reason


def test_learning_intent_not_treated_as_skill_pass():
    jd = job(hard=[rule("skill", "skill", "any_of", "Java")])
    weak = candidate("C1", skills=[skill("Java", context="了解过", ev=evidence("E1"))])
    assert _only(evaluate_hard_conditions(weak, jd), "skill").result == UNKNOWN


def test_explicit_adjacent_context_makes_all_of_group_unknown():
    """G1 全部必备技能中有一项仅标为相近技能时，all_of 结果应为 unknown。"""
    jd = job(groups=[group("g1", ["React", "TypeScript"])])
    cand = candidate(
        "C1",
        skills=[
            skill("React", context="直接证据技能", ev=evidence("E1")),
            skill("TypeScript", context="相近技能", ev=evidence("E2")),
        ],
    )
    result = evaluate_hard_conditions(cand, jd)
    condition = next(c for c in result.conditions if c.rule_id == "SKILL-GROUP-g1")
    assert condition.result == UNKNOWN


def test_missing_date_on_internship_stays_unknown_not_fail():
    """实习不计全职，但日期缺失时仍应保守返回 unknown，避免误淘汰。"""
    jd = job(hard=[rule("exp", "experience_years", "gte", 1)])
    incomplete_intern = experience("实习", None, None, employment_type="internship")
    result = evaluate_hard_conditions(candidate("C1", experiences=[incomplete_intern]), jd)
    assert _only(result, "exp").result == UNKNOWN
