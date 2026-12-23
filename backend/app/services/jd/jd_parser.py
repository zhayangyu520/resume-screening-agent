"""JD 解析器：真实模式调用模型，mock 模式解析常见中文 JD 结构。"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.agent.prompts.registry import get_active_prompt
from app.core.config import settings
from app.schemas.contracts import (
    EvidenceRef,
    EvidenceSourceType,
    ParsedDocument,
    ParsedJD,
    ParseStatus,
    RuleCondition,
    SkillRuleGroup,
)
from app.services.extraction.normalization import normalize_degree, split_skills
from app.services.extraction.resume_extractor import detect_prompt_injection
from app.services.llm_gateway import (
    LLMClient,
    LLMConfigurationError,
    StructuredOutputError,
    generate_validated_json,
    get_default_llm_client,
)

from .jd_prompt import build_jd_user_prompt
from .jd_validator import validate_jd_staging, validate_parsed_jd

DEGREE_LEVELS = {"高中": 0, "大专": 1, "本科": 2, "硕士": 3, "博士": 4}
GROUP_PATTERN = re.compile(r"^([A-Za-z][A-Za-z0-9_-]*)\s*[（(]([^）)]+)[）)]\s*[：:]\s*(.+)$")


@dataclass(frozen=True)
class JDExtractionResult:
    """JD 解析结果和诊断信息。"""

    parsed: ParsedJD
    warnings: list[str] = field(default_factory=list)
    repair_attempts: int = 0
    error_code: str | None = None


def _placeholder_evidence(quote: str) -> EvidenceRef:
    return EvidenceRef(
        evidence_id="PENDING",
        field_path="pending",
        quote=quote,
        source_type=EvidenceSourceType.MODEL,
    )


def _flatten_raw(value: str | ParsedDocument) -> str:
    if isinstance(value, str):
        return value.replace("\r\n", "\n").replace("\r", "\n")
    parts = [block.text for block in value.blocks]
    for table in value.tables:
        for row in table.rows:
            parts.extend(cell for cell in row if cell)
    return "\n".join(parts)


def _extract_title(lines: list[str]) -> str | None:
    for raw_line in lines:
        stripped = raw_line.strip()
        if stripped.startswith("#"):
            title_text = stripped.lstrip("#").strip()
            if not title_text:
                continue
            if "：" in title_text or ":" in title_text:
                title_text = re.split(r"[：:]", title_text)[-1].strip()
            return title_text or None
    for raw_line in lines:
        stripped = raw_line.strip()
        if stripped and not stripped.startswith((">", "-", "```")):
            return stripped.lstrip("#").strip() or None
    return None


def _degree_level(text: str) -> int | None:
    explicit = re.search(r"等级\s*(\d)", text)
    if explicit:
        return int(explicit.group(1))
    degree = normalize_degree(text)
    return DEGREE_LEVELS.get(degree) if degree else None


def _is_none_value(value: str) -> bool:
    return value.strip().lower() in {"无", "暂无", "没有", "none", "n/a", "-"}


def _deterministic_parse(
    jd_raw: str,
    *,
    job_id: str,
    version_no: int,
) -> ParsedJD:
    """解析常见中文 JD；只在原文出现明确要求时创建规则，不确定项留空。"""

    lines = _flatten_raw(jd_raw).splitlines()
    title = _extract_title(lines)
    parsed_title_line = lines[0].strip() if lines else ""

    hard_conditions: list[RuleCondition] = []
    skill_groups: list[SkillRuleGroup] = []
    soft_requirements: list[str] = []
    top_evidence: list[EvidenceRef] = []
    rule_counter = 0
    pref_counter = 0

    def add_rule(rule_type: str, operator: str, value: object, quote: str) -> None:
        nonlocal rule_counter
        rule_counter += 1
        hard_conditions.append(
            RuleCondition(
                rule_id=f"R{rule_counter}",
                type=rule_type,
                operator=operator,
                value=value,  # type: ignore[arg-type]
                mandatory=True,
                evidence=[_placeholder_evidence(quote)],
            )
        )

    def add_group(
        group_id: str, operator: str, skills: list[str], weight: float, quote: str
    ) -> None:
        if not skills:
            return
        skill_groups.append(
            SkillRuleGroup(
                group_id=group_id,
                operator=operator,
                skills=skills,
                weight=weight,
                evidence=[_placeholder_evidence(quote)],
            )
        )

    if parsed_title_line:
        top_evidence.append(_placeholder_evidence(parsed_title_line))

    group_mode: str | None = "required"
    soft_active = False
    for raw_line in lines:
        line = raw_line.replace("\t", "    ")
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("## 结构化规则") or stripped.startswith("```"):
            break
        if stripped.startswith("#"):
            continue
        if stripped.startswith(">"):
            continue
        indent = len(line) - len(line.lstrip(" "))
        is_bullet = stripped.startswith("- ") or stripped.startswith("* ")

        if is_bullet and indent <= 1:
            content = re.sub(r"^[-*]\s+", "", stripped).strip()
            soft_active = False
            group_mode = None
            if "学历要求" in content or "学历：" in content:
                level = _degree_level(content)
                if level is not None:
                    add_rule("education_level", "gte", level, content)
                else:
                    top_evidence.append(_placeholder_evidence(content))
            elif "工作年限" in content or "经验要求" in content:
                match = re.search(r"(\d+)\s*年", content)
                if match:
                    add_rule("experience_years", "gte", int(match.group(1)), content)
            elif content.startswith("必备技能"):
                group_mode = "required"
            elif content.startswith(("加分技能", "加分项")):
                value = re.split(r"[：:]", content, maxsplit=1)[-1]
                pref_counter += 1
                add_group(f"PREF-{pref_counter}", "any_of", split_skills(value), 0.0, content)
            elif content.startswith("证书要求"):
                value = re.split(r"[：:]", content, maxsplit=1)[-1].strip()
                if value and not _is_none_value(value):
                    add_rule("certificate", "any_of", split_skills(value), content)
            elif content.startswith("软性要求"):
                value = (
                    re.split(r"[：:]", content, maxsplit=1)[-1].strip()
                    if "：" in content or ":" in content
                    else ""
                )
                if value:
                    soft_requirements.append(value)
                    top_evidence.append(_placeholder_evidence(content))
                soft_active = True
            continue

        if is_bullet and indent > 1 and soft_active:
            value = re.sub(r"^[-*]\s+", "", stripped).strip()
            if value:
                soft_requirements.append(value)
                top_evidence.append(_placeholder_evidence(value))
            continue

        if is_bullet and indent > 1 and group_mode == "required":
            content = re.sub(r"^[-*]\s+", "", stripped).strip()
            match = GROUP_PATTERN.match(content)
            if match:
                group_id, meta, skills_text = match.groups()
                operator_match = re.search(r"all_of|any_of", meta)
                weight_match = re.search(r"权重\s*([0-9]+(?:\.[0-9]+)?)", meta)
                if operator_match:
                    weight = float(weight_match.group(1)) if weight_match else 1.0
                    add_group(
                        group_id,
                        operator_match.group(0),
                        split_skills(skills_text),
                        weight,
                        content,
                    )
            continue

    # 非列表型 JD 的保守兜底：只匹配明确中文表达。
    non_structured = []
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("## 结构化规则") or stripped.startswith("```"):
            break
        if stripped and not stripped.startswith(">"):
            non_structured.append(stripped)

    if not any(rule.type == "education_level" for rule in hard_conditions):
        for line in non_structured:
            if any(term in line for term in ("学历", "本科", "硕士", "博士", "大专")):
                level = _degree_level(line)
                if level is not None:
                    add_rule("education_level", "gte", level, line)
                    break
    if not any(rule.type == "experience_years" for rule in hard_conditions):
        for line in non_structured:
            match = re.search(r"(\d+)\s*年(?:以上)?(?:工作)?经验", line)
            if match:
                add_rule("experience_years", "gte", int(match.group(1)), line)
                break
    if not any(group.weight > 0 for group in skill_groups):
        for line in non_structured:
            match = re.search(r"(?:必备技能|技能要求)[：:]\s*(.+)", line)
            if match:
                add_group("G1", "all_of", split_skills(match.group(1)), 1.0, line)
                break
    if not any(group.group_id.startswith("PREF-") for group in skill_groups):
        for line in non_structured:
            match = re.search(r"(?:加分技能|加分项)[：:]\s*(.+)", line)
            if match and not _is_none_value(match.group(1)):
                pref_counter += 1
                add_group(
                    f"PREF-{pref_counter}",
                    "any_of",
                    split_skills(match.group(1)),
                    0.0,
                    line,
                )
                break

    parsed = ParsedJD(
        job_id=job_id,
        version_no=version_no,
        title=title,
        hard_conditions=hard_conditions,
        skill_groups=skill_groups,
        soft_requirements=list(dict.fromkeys(soft_requirements)),
        missing_fields=[],
        parse_status=ParseStatus.PARTIAL,
        evidence=top_evidence,
    )
    return validate_parsed_jd(parsed, jd_raw)


def _manual_failure(
    *,
    job_id: str,
    version_no: int,
    error_code: str,
    warning: str,
    repair_attempts: int,
) -> JDExtractionResult:
    parsed = ParsedJD(
        job_id=job_id,
        version_no=version_no,
        title=None,
        hard_conditions=[],
        skill_groups=[],
        soft_requirements=[],
        missing_fields=[error_code],
        parse_status=ParseStatus.NEEDS_MANUAL_REVIEW,
    )
    return JDExtractionResult(
        parsed=parsed,
        warnings=[warning],
        repair_attempts=repair_attempts,
        error_code=error_code,
    )


def extract_jd_detailed(
    jd_raw: str | ParsedDocument,
    *,
    job_id: str,
    version_no: int,
    llm_client: LLMClient | None = None,
    max_repairs: int = 2,
) -> JDExtractionResult:
    """解析 JD 并返回诊断信息；失败时降级为 needs_manual_review。"""

    raw = _flatten_raw(jd_raw)
    injection_labels = detect_prompt_injection(raw)
    warnings = [f"prompt_injection_detected:{label}" for label in injection_labels]

    try:
        client = llm_client if llm_client is not None else get_default_llm_client()
    except LLMConfigurationError as exc:
        return _manual_failure(
            job_id=job_id,
            version_no=version_no,
            error_code="llm_configuration_error",
            warning=str(exc),
            repair_attempts=0,
        )

    if client is None or warnings:
        parsed = _deterministic_parse(raw, job_id=job_id, version_no=version_no)
        if warnings:
            parsed = parsed.model_copy(
                update={
                    "missing_fields": list(
                        dict.fromkeys([*parsed.missing_fields, "security_review_required"])
                    ),
                    "parse_status": ParseStatus.NEEDS_MANUAL_REVIEW,
                }
            )
            return JDExtractionResult(
                parsed=parsed,
                warnings=warnings,
                error_code="security_review_required",
            )
        return JDExtractionResult(parsed=parsed)

    def validator(data: dict) -> ParsedJD:
        return validate_jd_staging(data, raw, job_id=job_id, version_no=version_no)

    try:
        structured = generate_validated_json(
            client,
            system_prompt=get_active_prompt(
                "jd_parse", settings.jd_prompt_version
            ).system_prompt,
            user_prompt=build_jd_user_prompt(raw, job_id, version_no),
            validator=validator,
            max_repairs=max_repairs,
        )
    except StructuredOutputError as exc:
        joined = " ".join(exc.errors).lower()
        error_code = (
            "model_output_invalid_json" if "json" in joined else "model_output_validation_failed"
        )
        return _manual_failure(
            job_id=job_id,
            version_no=version_no,
            error_code=error_code,
            warning="JD 模型输出在自动修复两次后仍未通过校验",
            repair_attempts=max_repairs,
        )
    return JDExtractionResult(
        parsed=structured.value,
        warnings=[],
        repair_attempts=structured.repair_attempts,
    )


def parse_jd(
    jd_raw: str | ParsedDocument,
    *,
    job_id: str,
    version_no: int,
    llm_client: LLMClient | None = None,
    max_repairs: int = 2,
) -> ParsedJD:
    """对外便捷入口：返回共享契约 ParsedJD。"""

    return extract_jd_detailed(
        jd_raw,
        job_id=job_id,
        version_no=version_no,
        llm_client=llm_client,
        max_repairs=max_repairs,
    ).parsed
