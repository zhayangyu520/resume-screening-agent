"""跨工作包集成测试：WP-02 解析 -> WP-03 抽取 -> WP-04 JD 解析 -> WP-05 硬性过滤/排序。"""

from __future__ import annotations

import json

from app.schemas.contracts import RankingCandidateView, ScreeningEligibility
from app.services.extraction import extract_resume
from app.services.jd import parse_jd
from app.services.parsing import parse_document
from app.services.rules import evaluate_hard_conditions, rank_candidates
from app.services.rules.hard_filter import FAIL, PASS, education_level

JD_RAW = """# JD-E2E：Java 后端开发工程师

- 学历要求：本科（等级 2）
- 工作年限：3 年（仅计全职）
- 必备技能组：
  - G1（all_of，权重 0.6）：Java、Spring Boot
  - G2（any_of，权重 0.4）：MySQL、PostgreSQL
- 加分技能：Kafka
- 证书要求：软件设计师
- 软性要求：
  - 具备可解释的排障思路
"""

RESUME_TEXT = """# 虚构简历

## 教育经历

- 学历：本科
- 学校：测试大学（虚构）
- 专业：计算机科学
- 时间：2017-09 至 2021-06

## 工作经历

- 测试公司（虚构） | Java 后端工程师 | full_time | 2021-07 至 2024-06

## 项目经历

- 招聘系统：使用 Java、Spring Boot、MySQL 完成候选人筛选服务。
- 涉及技能：Java、Spring Boot、MySQL

## 技能

- 直接证据技能：Java、Spring Boot、MySQL

## 证书

- 软件设计师
"""


def _resume():
    document = parse_document("integration.md", RESUME_TEXT.encode("utf-8"))
    return extract_resume(document, "RV-INTEGRATION")


def _view(code: str = "CAND-INT-001") -> RankingCandidateView:
    resume = _resume()
    return RankingCandidateView(
        candidate_code=code,
        resume_version_id=resume.resume_version_id,
        education=resume.education,
        experiences=resume.experiences,
        projects=resume.projects,
        skills=resume.skills,
        certificates=resume.certificates,
    )


def test_degree_level_contract_aligned_between_wp04_and_wp05() -> None:
    parsed_jd = parse_jd(JD_RAW, job_id="JD-E2E", version_no=1)
    education_rule = next(
        rule for rule in parsed_jd.hard_conditions if rule.type == "education_level"
    )
    assert education_rule.value == 2
    assert education_level("大专") == 1
    assert education_level("本科") == 2
    assert education_level("硕士") == 3
    assert education_level("博士") == 4


def test_wp04_integer_education_rule_is_evaluated_by_wp05() -> None:
    parsed_jd = parse_jd(JD_RAW, job_id="JD-E2E", version_no=1)
    result = evaluate_hard_conditions(_view(), parsed_jd)
    education_result = next(item for item in result.conditions if item.type == "education_level")
    assert education_result.result == PASS

    low_degree_resume = _resume().model_copy(
        update={
            "education": [
                _resume().education[0].model_copy(update={"degree": "大专"}),
            ]
        }
    )
    low_view = RankingCandidateView(
        candidate_code="CAND-LOW",
        resume_version_id=low_degree_resume.resume_version_id,
        education=low_degree_resume.education,
        experiences=low_degree_resume.experiences,
        projects=low_degree_resume.projects,
        skills=low_degree_resume.skills,
        certificates=low_degree_resume.certificates,
    )
    low_result = evaluate_hard_conditions(low_view, parsed_jd)
    low_education = next(item for item in low_result.conditions if item.type == "education_level")
    assert low_education.result == FAIL


def test_required_skill_groups_affect_eligibility_but_preferred_group_does_not() -> None:
    parsed_jd = parse_jd(JD_RAW, job_id="JD-E2E", version_no=1)
    resume = _resume()
    only_java = RankingCandidateView(
        candidate_code="CAND-JAVA-ONLY",
        resume_version_id=resume.resume_version_id,
        education=resume.education,
        experiences=resume.experiences,
        projects=[],
        skills=[skill for skill in resume.skills if skill.name == "Java"],
        certificates=resume.certificates,
    )
    rejected = evaluate_hard_conditions(only_java, parsed_jd)
    assert rejected.eligibility == ScreeningEligibility.REJECTED
    g1_condition = next(item for item in rejected.conditions if item.rule_id == "SKILL-GROUP-G1")
    assert g1_condition.result == FAIL

    # 候选人不含 PREF-1 的 Kafka，但应仍满足全部必备组，加分项不能造成淘汰。
    eligible = evaluate_hard_conditions(_view(), parsed_jd)
    assert eligible.eligibility == ScreeningEligibility.ELIGIBLE
    assert not any("PREF" in item.rule_id for item in eligible.conditions)


def test_full_pipeline_from_markdown_to_ranking_result() -> None:
    parsed_jd = parse_jd(JD_RAW, job_id="JD-E2E", version_no=1)
    view = _view()
    results = rank_candidates([view], parsed_jd, task_id="TASK-E2E-001")
    assert len(results) == 1
    result = results[0]
    assert result.eligibility == ScreeningEligibility.ELIGIBLE
    assert result.scores is not None
    assert result.scores.total_score > 0
    assert result.evidence_coverage > 0
    direct_names = {item.skill for item in result.skill_matches if item.status == "direct"}
    assert {"Java", "Spring Boot", "MySQL"} <= direct_names
    serialized = json.dumps(result.model_dump(mode="json"), ensure_ascii=False)
    # 教育原文证据用于可解释审计，允许保留；敏感属性字段不得出现在排序结果中。
    assert "测试大学" in serialized
    assert "姓名" not in serialized
    for forbidden_key in ("phone", "email", "gender", "age", "native_place"):
        assert f'"{forbidden_key}"' not in serialized
