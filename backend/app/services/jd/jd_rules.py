"""JD 规则编辑辅助：变更摘要和版本对比，不涉及数据库。"""

from __future__ import annotations

from typing import Any

from app.schemas.contracts import ParsedJD, RuleCondition, SkillRuleGroup


def _rule_signature(rule: RuleCondition) -> dict[str, Any]:
    return {
        "type": rule.type,
        "operator": rule.operator,
        "value": rule.value,
        "mandatory": rule.mandatory,
    }


def _group_signature(group: SkillRuleGroup) -> dict[str, Any]:
    return {
        "operator": group.operator,
        "skills": group.skills,
        "weight": group.weight,
    }


def diff_parsed_jd(old: ParsedJD, new: ParsedJD) -> dict[str, Any]:
    """生成规则修改摘要：新增/删除/修改的规则和技能组。"""

    added: list[str] = []
    removed: list[str] = []
    modified: list[str] = []

    if old.title != new.title:
        modified.append("title")

    old_rules = {rule.rule_id: rule for rule in old.hard_conditions}
    new_rules = {rule.rule_id: rule for rule in new.hard_conditions}
    for rule_id in sorted(set(old_rules) | set(new_rules)):
        if rule_id not in old_rules:
            added.append(f"hard_conditions:{rule_id}")
        elif rule_id not in new_rules:
            removed.append(f"hard_conditions:{rule_id}")
        elif _rule_signature(old_rules[rule_id]) != _rule_signature(new_rules[rule_id]):
            modified.append(f"hard_conditions:{rule_id}")

    old_groups = {group.group_id: group for group in old.skill_groups}
    new_groups = {group.group_id: group for group in new.skill_groups}
    for group_id in sorted(set(old_groups) | set(new_groups)):
        if group_id not in old_groups:
            added.append(f"skill_groups:{group_id}")
        elif group_id not in new_groups:
            removed.append(f"skill_groups:{group_id}")
        elif _group_signature(old_groups[group_id]) != _group_signature(new_groups[group_id]):
            modified.append(f"skill_groups:{group_id}")

    if old.soft_requirements != new.soft_requirements:
        modified.append("soft_requirements")

    total_changes = len(added) + len(removed) + len(modified)
    summary = (
        f"新增 {len(added)} 项，修改 {len(modified)} 项，删除 {len(removed)} 项"
        if total_changes
        else "规则未发生变化"
    )
    return {
        "summary": summary,
        "added": added,
        "removed": removed,
        "modified": modified,
        "total_changes": total_changes,
    }
