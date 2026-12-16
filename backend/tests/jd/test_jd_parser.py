"""WP-04 JD 解析与规则校验测试。"""

from __future__ import annotations

import json

import pytest

from app.schemas.contracts import EvidenceSourceType, ParseStatus
from app.services.jd import (
    JDValidationError,
    extract_jd_detailed,
    parse_jd,
    validate_parsed_jd,
)

SAMPLE_JD = """# JD JD-01：Java 后端开发工程师

> 虚构岗位，仅用于课程项目测试。

- 学历要求：本科（等级 2）
- 工作年限：3 年（仅计全职）
- 必备技能组：
  - G1（all_of，权重 0.6）：Java、Spring Boot
  - G2（any_of，权重 0.4）：MySQL、PostgreSQL
- 加分技能：Kafka、Kubernetes
- 证书要求：软件设计师
- 软性要求：
  - 具备可解释的排障思路
  - 能够书写清晰的接口文档
- 可触发 unknown 的场景：
  - 教育字段为空时学历为 unknown

## 结构化规则（供评测与规则模块读取）

```json
{"title": "不应被 mock 解析依赖"}
```
"""


class FakeLLM:
    def __init__(self, responses: list[str]) -> None:
        self.responses = responses
        self.calls = 0

    def complete_json(self, *, system_prompt: str, user_prompt: str) -> str:
        self.calls += 1
        return self.responses[min(self.calls - 1, len(self.responses) - 1)]


def test_typical_jd_extracts_hard_soft_and_skill_groups() -> None:
    parsed = parse_jd(SAMPLE_JD, job_id="JD-01", version_no=1)

    assert parsed.title == "Java 后端开发工程师"
    assert parsed.parse_status == ParseStatus.SUCCESS
    assert parsed.missing_fields == []

    rules = {rule.type: rule for rule in parsed.hard_conditions}
    assert rules["education_level"].value == 2
    assert rules["education_level"].operator == "gte"
    assert rules["experience_years"].value == 3
    assert rules["certificate"].value == ["软件设计师"]

    groups = {group.group_id: group for group in parsed.skill_groups}
    assert groups["G1"].operator == "all_of"
    assert groups["G1"].skills == ["Java", "Spring Boot"]
    assert groups["G1"].weight == pytest.approx(0.6)
    assert groups["G2"].operator == "any_of"
    assert groups["PREF-1"].weight == 0.0
    assert groups["PREF-1"].skills == ["Kafka", "Kubernetes"]
    assert parsed.soft_requirements == ["具备可解释的排障思路", "能够书写清晰的接口文档"]

    for rule in parsed.hard_conditions:
        assert rule.evidence
        assert rule.evidence[0].quote in SAMPLE_JD
        assert rule.evidence[0].char_start is not None
        assert rule.evidence[0].char_end is not None
        assert rule.evidence[0].field_path.startswith("hard_conditions[")
    for group in parsed.skill_groups:
        assert group.evidence
        assert group.evidence[0].quote in SAMPLE_JD


def test_five_sample_jds_parse_successfully() -> None:
    samples = [
        ("Java 后端开发工程师", "本科（等级 2）", 3, "G1", "all_of", "Java、Spring Boot"),
        ("前端开发工程师", "本科（等级 2）", 1, "G1", "all_of", "React、TypeScript"),
        ("数据分析师", "硕士（等级 3）", 3, "G1", "all_of", "SQL、Python"),
        ("AI 应用开发工程师", "硕士（等级 3）", 1, "G1", "all_of", "Python、LangGraph"),
        ("产品运营专员", "大专（等级 1）", 1, "G1", "any_of", "活动策划、用户运营"),
    ]
    for index, (title, degree, years, group_id, operator, skills) in enumerate(samples, start=1):
        raw = f"""# JD-{index:02d}：{title}

- 学历要求：{degree}
- 工作年限：{years} 年
- 必备技能组：
  - {group_id}（{operator}，权重 1.0）：{skills}
- 软性要求：
  - 沟通清晰
"""
        parsed = parse_jd(raw, job_id=f"JD-{index:02d}", version_no=1)
        assert parsed.title == title
        assert parsed.parse_status == ParseStatus.SUCCESS
        assert parsed.hard_conditions
        assert parsed.skill_groups


def test_missing_requirements_are_marked_not_guessed() -> None:
    raw = """# 数据分析师

- 必备技能组：
  - G1（all_of，权重 1.0）：SQL、Python
"""
    parsed = parse_jd(raw, job_id="JD-MISSING", version_no=1)

    assert parsed.missing_fields == ["education", "experience_years"]
    assert parsed.parse_status == ParseStatus.PARTIAL
    assert not any(rule.type == "education_level" for rule in parsed.hard_conditions)


def test_validator_rejects_unsupported_operator_and_missing_evidence() -> None:
    base = parse_jd(SAMPLE_JD, job_id="JD-01", version_no=1)

    bad_operator = base.model_copy(
        update={
            "hard_conditions": [
                base.hard_conditions[0].model_copy(update={"operator": "exec"}),
                *base.hard_conditions[1:],
            ]
        }
    )
    with pytest.raises(JDValidationError):
        validate_parsed_jd(bad_operator, SAMPLE_JD)

    missing_evidence = base.model_copy(
        update={
            "hard_conditions": [
                base.hard_conditions[0].model_copy(update={"evidence": []}),
                *base.hard_conditions[1:],
            ]
        }
    )
    with pytest.raises(JDValidationError):
        validate_parsed_jd(missing_evidence, SAMPLE_JD)


def test_validator_rejects_code_like_values() -> None:
    base = parse_jd(SAMPLE_JD, job_id="JD-01", version_no=1)
    bad = base.model_copy(
        update={
            "hard_conditions": [
                base.hard_conditions[0].model_copy(
                    update={"value": "__import__('os').system('x')"}
                ),
                *base.hard_conditions[1:],
            ]
        }
    )
    with pytest.raises(JDValidationError) as exc_info:
        validate_parsed_jd(bad, SAMPLE_JD)
    assert any("可执行代码" in issue for issue in exc_info.value.issues)


def test_validator_rejects_nonexistent_evidence_quote() -> None:
    base = parse_jd(SAMPLE_JD, job_id="JD-01", version_no=1)
    bad_evidence = (
        base.hard_conditions[0].evidence[0].model_copy(update={"quote": "JD 原文绝对不存在"})
    )
    bad = base.model_copy(
        update={
            "hard_conditions": [
                base.hard_conditions[0].model_copy(update={"evidence": [bad_evidence]}),
                *base.hard_conditions[1:],
            ]
        }
    )
    with pytest.raises(JDValidationError):
        validate_parsed_jd(bad, SAMPLE_JD)


def test_invalid_llm_json_repairs_twice_then_manual_review() -> None:
    client = FakeLLM(["not json", "still not json", "{bad"])
    result = extract_jd_detailed(
        SAMPLE_JD,
        job_id="JD-01",
        version_no=1,
        llm_client=client,
        max_repairs=2,
    )
    assert client.calls == 3
    assert result.parsed.parse_status == ParseStatus.NEEDS_MANUAL_REVIEW
    assert result.error_code == "model_output_invalid_json"


def test_valid_llm_json_canonicalizes_rule_evidence() -> None:
    payload = {
        "title": "Java 后端开发工程师",
        "hard_conditions": [
            {
                "rule_id": "R1",
                "type": "education_level",
                "operator": "gte",
                "value": 2,
                "mandatory": True,
                "evidence": [{"quote": "学历要求：本科（等级 2）"}],
            },
            {
                "rule_id": "R2",
                "type": "experience_years",
                "operator": "gte",
                "value": 3,
                "mandatory": True,
                "evidence": [{"quote": "工作年限：3 年（仅计全职）"}],
            },
        ],
        "skill_groups": [
            {
                "group_id": "G1",
                "operator": "all_of",
                "skills": ["Java", "Spring Boot"],
                "weight": 1.0,
                "evidence": [{"quote": "G1（all_of，权重 0.6）：Java、Spring Boot"}],
            }
        ],
        "soft_requirements": ["具备可解释的排障思路"],
        "evidence": [],
    }
    client = FakeLLM([f"```json\n{json.dumps(payload, ensure_ascii=False)}\n```"])
    result = extract_jd_detailed(
        SAMPLE_JD,
        job_id="JD-01",
        version_no=1,
        llm_client=client,
    )

    assert result.parsed.parse_status == ParseStatus.SUCCESS
    evidence = result.parsed.skill_groups[0].evidence[0]
    assert evidence.quote in SAMPLE_JD
    assert evidence.evidence_id.startswith("EV-")
    assert evidence.source_type == EvidenceSourceType.MODEL
