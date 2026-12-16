"""JD 校验器：Schema、操作符、证据、权重和缺失字段校验。"""

from __future__ import annotations

from hashlib import sha256
from typing import Any

from app.schemas.contracts import (
    EvidenceRef,
    EvidenceSourceType,
    ParsedJD,
    ParseStatus,
    RuleCondition,
    SkillRuleGroup,
)
from app.services.evidence_locator import locate_quote_in_text, make_evidence_ref

ALLOWED_OPERATORS = {"gte", "lte", "eq", "in", "all_of", "any_of"}
SCRIPT_PATTERNS = ("__import__", "eval(", "exec(", "import os", "subprocess", "os.system")


class JDValidationError(ValueError):
    """JD 规则结构或证据校验失败。"""

    def __init__(self, issues: list[str]) -> None:
        self.issues = issues
        super().__init__("；".join(issues))


def _source_hash(jd_raw: str) -> str:
    return sha256(jd_raw.encode("utf-8")).hexdigest()


def _prepare_evidence_list(raw_items: Any, field_path: str) -> list[dict[str, Any]]:
    if raw_items is None:
        return []
    if isinstance(raw_items, str):
        raw_items = [raw_items]
    if not isinstance(raw_items, list):
        raise JDValidationError([f"{field_path} 必须是数组"])
    prepared: list[dict[str, Any]] = []
    for index, raw_item in enumerate(raw_items):
        if isinstance(raw_item, str):
            evidence = {"quote": raw_item}
        elif isinstance(raw_item, dict):
            evidence = dict(raw_item)
        else:
            raise JDValidationError([f"{field_path}[{index}] 必须是对象或字符串"])
        evidence.setdefault("evidence_id", "PENDING")
        evidence.setdefault("field_path", field_path)
        evidence.setdefault("source_type", EvidenceSourceType.MODEL.value)
        prepared.append(evidence)
    return prepared


def _prepare_payload(data: dict[str, Any], job_id: str, version_no: int) -> dict[str, Any]:
    prepared = dict(data)
    prepared["job_id"] = job_id
    prepared["version_no"] = version_no
    prepared["parse_status"] = ParseStatus.PARTIAL.value
    hard_conditions = prepared.get("hard_conditions") or []
    skill_groups = prepared.get("skill_groups") or []
    if not isinstance(hard_conditions, list):
        raise JDValidationError(["hard_conditions 必须是数组"])
    if not isinstance(skill_groups, list):
        raise JDValidationError(["skill_groups 必须是数组"])
    prepared["hard_conditions"] = []
    for index, raw_rule in enumerate(hard_conditions):
        if not isinstance(raw_rule, dict):
            raise JDValidationError([f"hard_conditions[{index}] 必须是对象"])
        rule = dict(raw_rule)
        rule["evidence"] = _prepare_evidence_list(
            rule.get("evidence", []), f"hard_conditions[{index}].evidence"
        )
        prepared["hard_conditions"].append(rule)
    prepared["skill_groups"] = []
    for index, raw_group in enumerate(skill_groups):
        if not isinstance(raw_group, dict):
            raise JDValidationError([f"skill_groups[{index}] 必须是对象"])
        group = dict(raw_group)
        group["evidence"] = _prepare_evidence_list(
            group.get("evidence", []), f"skill_groups[{index}].evidence"
        )
        prepared["skill_groups"].append(group)
    prepared["soft_requirements"] = list(prepared.get("soft_requirements") or [])
    prepared["missing_fields"] = list(prepared.get("missing_fields") or [])
    prepared["evidence"] = _prepare_evidence_list(prepared.get("evidence", []), "evidence")
    return prepared


def _canonicalize_evidence(
    evidence: list[EvidenceRef],
    *,
    field_path: str,
    jd_raw: str,
    source_hash: str,
) -> list[EvidenceRef]:
    refs: list[EvidenceRef] = []
    seen: set[str] = set()
    issues: list[str] = []
    for index, item in enumerate(evidence):
        located = locate_quote_in_text(jd_raw, item.quote)
        if located is None:
            issues.append(f"{field_path}[{index}] 引用不存在：{item.quote[:80]}")
            continue
        ref = make_evidence_ref(
            field_path=field_path,
            located=located,
            source_file_hash=source_hash,
            source_type=EvidenceSourceType.MODEL,
        )
        if ref.evidence_id not in seen:
            refs.append(ref)
            seen.add(ref.evidence_id)
    if issues:
        raise JDValidationError(issues)
    return refs


def _validate_scripts(text: str, field_path: str) -> None:
    lowered = text.lower()
    if any(pattern in lowered for pattern in SCRIPT_PATTERNS):
        raise JDValidationError([f"{field_path} 包含可执行代码特征，禁止保存"])


def _compute_missing_fields(parsed: ParsedJD) -> list[str]:
    missing: list[str] = []
    if not parsed.title:
        missing.append("title")
    if not any(rule.type == "education_level" for rule in parsed.hard_conditions):
        missing.append("education")
    if not any(rule.type == "experience_years" for rule in parsed.hard_conditions):
        missing.append("experience_years")
    if not any(group.weight > 0 for group in parsed.skill_groups):
        missing.append("required_skills")
    return missing


def _status_for(parsed: ParsedJD, missing: list[str]) -> ParseStatus:
    if not parsed.hard_conditions and not parsed.skill_groups:
        return ParseStatus.FAILED
    return ParseStatus.PARTIAL if missing else ParseStatus.SUCCESS


def _normalize_parsed(parsed: ParsedJD) -> ParsedJD:
    hard_conditions: list[RuleCondition] = []
    seen_rule_ids: set[str] = set()
    for rule in parsed.hard_conditions:
        if not rule.rule_id or not rule.type:
            raise JDValidationError(["硬性条件必须包含 rule_id 和 type"])
        if rule.operator not in ALLOWED_OPERATORS:
            raise JDValidationError([f"{rule.rule_id} 使用了不支持的操作符：{rule.operator}"])
        if rule.value is None or rule.value == "" or rule.value == []:
            raise JDValidationError([f"{rule.rule_id} 缺少 value"])
        if rule.rule_id in seen_rule_ids:
            raise JDValidationError([f"规则编号重复：{rule.rule_id}"])
        if not rule.evidence:
            raise JDValidationError([f"{rule.rule_id} 缺少原文证据"])
        if isinstance(rule.value, str):
            _validate_scripts(rule.value, rule.rule_id)
        elif isinstance(rule.value, list):
            for value in rule.value:
                _validate_scripts(str(value), rule.rule_id)
        seen_rule_ids.add(rule.rule_id)
        hard_conditions.append(rule)

    skill_groups: list[SkillRuleGroup] = []
    seen_group_ids: set[str] = set()
    for group in parsed.skill_groups:
        if not group.group_id:
            raise JDValidationError(["技能组必须包含 group_id"])
        if group.operator not in {"all_of", "any_of"}:
            raise JDValidationError([f"{group.group_id} 的操作符必须是 all_of 或 any_of"])
        if not group.skills:
            raise JDValidationError([f"{group.group_id} 至少包含一项技能"])
        if not 0 <= group.weight <= 1:
            raise JDValidationError([f"{group.group_id} 权重必须在 0 到 1 之间"])
        if not group.evidence:
            raise JDValidationError([f"{group.group_id} 缺少原文证据"])
        if group.group_id in seen_group_ids:
            raise JDValidationError([f"技能组编号重复：{group.group_id}"])
        seen_group_ids.add(group.group_id)
        cleaned_skills = [skill.strip() for skill in group.skills if skill.strip()]
        for skill in cleaned_skills:
            _validate_scripts(skill, group.group_id)
        skill_groups.append(
            group.model_copy(update={"skills": list(dict.fromkeys(cleaned_skills))})
        )

    soft_requirements = list(
        dict.fromkeys(value.strip() for value in parsed.soft_requirements if value.strip())
    )
    return parsed.model_copy(
        update={
            "hard_conditions": hard_conditions,
            "skill_groups": skill_groups,
            "soft_requirements": soft_requirements,
        }
    )


def _canonicalize_parsed(parsed: ParsedJD, jd_raw: str) -> ParsedJD:
    source_hash = _source_hash(jd_raw)
    hard_conditions = []
    for index, rule in enumerate(parsed.hard_conditions):
        evidence = _canonicalize_evidence(
            rule.evidence,
            field_path=f"hard_conditions[{index}]",
            jd_raw=jd_raw,
            source_hash=source_hash,
        )
        hard_conditions.append(rule.model_copy(update={"evidence": evidence}))
    skill_groups = []
    for index, group in enumerate(parsed.skill_groups):
        evidence = _canonicalize_evidence(
            group.evidence,
            field_path=f"skill_groups[{index}]",
            jd_raw=jd_raw,
            source_hash=source_hash,
        )
        skill_groups.append(group.model_copy(update={"evidence": evidence}))
    top_evidence = (
        _canonicalize_evidence(
            parsed.evidence,
            field_path="evidence",
            jd_raw=jd_raw,
            source_hash=source_hash,
        )
        if parsed.evidence
        else []
    )
    return parsed.model_copy(
        update={
            "hard_conditions": hard_conditions,
            "skill_groups": skill_groups,
            "evidence": top_evidence,
        }
    )


def _finalize(parsed: ParsedJD) -> ParsedJD:
    normalized = _normalize_parsed(parsed)
    missing = _compute_missing_fields(normalized)
    status = _status_for(normalized, missing)
    return normalized.model_copy(update={"missing_fields": missing, "parse_status": status})


def validate_parsed_jd(parsed: ParsedJD, jd_raw: str) -> ParsedJD:
    """校验已构造的 ParsedJD，供规则编辑接口与本地解析器共用。"""

    canonical = _canonicalize_parsed(parsed, jd_raw)
    return _finalize(canonical)


def validate_jd_staging(
    data: dict[str, Any],
    jd_raw: str,
    *,
    job_id: str,
    version_no: int,
) -> ParsedJD:
    """校验模型 JSON -> ParsedJD。"""

    prepared = _prepare_payload(data, job_id, version_no)
    parsed = ParsedJD.model_validate(prepared)
    canonical = _canonicalize_parsed(parsed, jd_raw)
    return _finalize(canonical)
