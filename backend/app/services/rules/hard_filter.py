"""硬性条件过滤：学历、工作年限、必备技能与证书的 pass/fail/unknown 判定。

本模块是纯 Python 实现，不调用 LLM、不访问数据库。判定所需的全部信息来自
RankingCandidateView（排序安全视图，已剔除姓名/电话/性别等敏感字段）与 ParsedJD。

总体判定口径（见任务书 5.1）：
- 任一 mandatory 条件 fail      -> rejected
- 否则任一 mandatory 条件 unknown -> review_required
- 否则                            -> eligible
非 mandatory 条件只作为提示项，不影响 eligibility。

职责：硬性条件过滤：年限、学历、证书/技能等确定性判断。
上游调用方：rules.scoring、ranking 和规则测试。
下游依赖：contracts 规则模型、normalization/skill aliases。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from app.schemas.contracts import (
    HardConditionResult,
    ParsedJD,
    RankingCandidateView,
    RuleCondition,
    ScreeningEligibility,
    SkillMatchItem,
    SkillMatchStatus,
    SkillRuleGroup,
)
from app.services.rules.skill_aliases import classify_alias, normalize_skill
from app.services.rules.skill_matcher import is_adjacent_context, match_skills

# 三态结果字面量（契约中 HardConditionResult.result 为 str 字段）。
PASS = "pass"
FAIL = "fail"
UNKNOWN = "unknown"

# 受控学历等级（项目统一口径，见 WP-01 标注规范）：大专=1、本科=2、硕士=3、博士=4。
# 高中/中专/职高使用 0，保证它们低于大专要求；长词优先，避免“硕士研究生”被提前截短。
_EDUCATION_LEVELS: tuple[tuple[tuple[str, ...], int], ...] = (
    (("博士", "phd", "doctor", "博士后"), 4),
    (("硕士", "研究生", "master", "mba"), 3),
    (("本科", "学士", "bachelor", "大学"), 2),
    (("大专", "专科", "技校", "associate", "college"), 1),
    (("高中", "中专", "中职", "职高", "high school"), 0),
)

# 不计入工作年限的雇佣类型（实习等）。None/空值视为全职，除非显式声明为实习。
# 注意：这里统一用 normalize_skill 归一化后的形式（下划线/连字符 -> 空格）。
_NON_FULLTIME_TYPES = frozenset(
    {
        "intern",
        "internship",
        "internships",
        "实习",
        "实习生",
        "part time",
        "parttime",
        "兼职",
        "临时",
        "temporary",
    }
)

# 表示"至今/在职"的日期文本。今天的任务书未注入 reference_date，无法可靠计算
# 在职时长，按"日期缺失"处理并返回 unknown，避免高估年限。
_ONGOING_MARKERS = frozenset({"至今", "现在", "present", "now", "current", "今", "至今在职"})

# 用 (?!\d) 而非 \b：中文"月"在 Unicode 下属于单词字符，\b 会误判。
_MONTH_RE = re.compile(r"^\s*(\d{4})\s*[-/年.]\s*(\d{1,2})(?!\d)")


@dataclass(frozen=True)
class HardFilterResult:
    """硬性条件过滤结果：总体资格状态 + 每条条件的独立结论。

    职责：HardFilterResult 负责本模块相关数据或流程。
    上游调用方：services/rules/hard_filter.py:evaluate_hard_conditions
    下游依赖：无基类 及本模块依赖。
    """

    eligibility: ScreeningEligibility
    conditions: list[HardConditionResult] = field(default_factory=list)


def education_level(degree: str | None) -> int | None:
    """把学历文本映射到项目统一等级 0-4；无法映射返回 None。

    参数：
    - degree（str | None）：degree 参数。
    【被谁调用】：
    services/rules/hard_filter.py:_education_result, services/rules/hard_filter.py:_required_edu
    cation_level
    【调用了谁】：lower, any, strip
    """
    if not degree:
        return None
    text = degree.strip().lower()
    for keywords, level in _EDUCATION_LEVELS:
        if any(kw in text for kw in keywords):
            return level
    return None


def parse_month(value: str | None) -> int | None:
    """把 'YYYY-MM'/'YYYY/MM'/'YYYY年MM月' 解析为可比较的月份序号；失败返回 None。

    月份序号 = 年 * 12 + (月 - 1)，便于区间合并与去重。

    参数：
    - value（str | None）：value 参数。
    【被谁调用】：
    services/rules/hard_filter.py:fulltime_intervals, services/rules/scoring.py:_relevant_fullti
    me_stats
    【调用了谁】：lower, any, match, int, strip, group
    """
    if not value:
        return None
    text = value.strip().lower()
    if any(marker in text for marker in _ONGOING_MARKERS):
        return None
    match = _MONTH_RE.match(value)
    if not match:
        return None
    year, month = int(match.group(1)), int(match.group(2))
    if not (1 <= month <= 12) or year < 1900:
        return None
    return year * 12 + (month - 1)


def _is_fulltime(employment_type: str | None) -> bool:
    """判断是否计入全职年限：显式实习/兼职等排除，其余按全职处理。

    参数：
    - employment_type（str | None）：employment_type 参数。
    返回：
    - bool。
    【被谁调用】：
    services/rules/hard_filter.py:fulltime_intervals, services/rules/scoring.py:_relevant_fullti
    me_stats
    【调用了谁】：normalize_skill
    """
    if employment_type is None:
        return True
    return normalize_skill(employment_type) not in _NON_FULLTIME_TYPES


def fulltime_intervals(
    candidate: RankingCandidateView,
) -> tuple[list[tuple[int, int]], bool]:
    """计算全职经历的月份区间并合并重叠部分。

    Returns:
        (合并后的 [(start, end), ...] 区间列表, 是否存在日期缺失标志)。
        区间端点均为含端点的月份序号。全职日期缺失，或非全职经历开始日期缺失时，
        第二个返回值为 True，调用方应据此保守返回 unknown。

    参数：
    - candidate（RankingCandidateView）：candidate 参数。
    【被谁调用】：services/rules/hard_filter.py:merged_fulltime_months
    【调用了谁】：sort, parse_month, append, _is_fulltime, max
    """
    raw: list[tuple[int, int]] = []
    has_missing = False
    for exp in candidate.experiences:
        start = parse_month(exp.start_date)
        end = parse_month(exp.end_date)
        if not _is_fulltime(exp.employment_type):
            # 实习/兼职虽不计入全职年限，但开始日期也缺失时属于解析不完整；
            # 此时不能把 0 年当作确定事实，应保守返回 unknown 交人工确认。
            if start is None:
                has_missing = True
            continue
        if start is None or end is None:
            has_missing = True
            continue
        if end < start:
            start, end = end, start
        raw.append((start, end))

    raw.sort()
    merged: list[tuple[int, int]] = []
    for start, end in raw:
        if merged and start <= merged[-1][1] + 1:
            prev_start, prev_end = merged[-1]
            merged[-1] = (prev_start, max(prev_end, end))
        else:
            merged.append((start, end))
    return merged, has_missing


def merged_fulltime_months(candidate: RankingCandidateView) -> tuple[int, bool]:
    """返回全职去重后的总月数，以及是否存在日期缺失。

    参数：
    - candidate（RankingCandidateView）：candidate 参数。
    【被谁调用】：
    services/rules/hard_filter.py:_experience_result, services/rules/scoring.py:_relevant_fullti
    me_stats, services/rules/scoring.py:calculate_experience_score
    【调用了谁】：fulltime_intervals, sum
    """
    intervals, has_missing = fulltime_intervals(candidate)
    months = sum(end - start + 1 for start, end in intervals)
    return months, has_missing


def _as_text(value: str | int | list[str] | None) -> str:
    """把规则 value 归一为可比较文本；列表取首个元素。

    参数：
    - value（str | int | list[str] | None）：value 参数。
    返回：
    - str。
    【被谁调用】：
    services/rules/hard_filter.py:_certificate_result, services/rules/hard_filter.py:_experience
    _result, services/rules/hard_filter.py:_skill_result
    【调用了谁】：isinstance, str
    """
    if isinstance(value, list):
        return str(value[0]) if value else ""
    if value is None:
        return ""
    return str(value)


def _compare_number(actual: float, expected: float, operator: str) -> bool | None:
    """按 operator 比较数值；不支持的 operator 返回 None（判 unknown）。

    参数：
    - actual（float）：actual 参数。
    - expected（float）：expected 参数。
    - operator（str）：operator 参数。
    【被谁调用】：
    services/rules/hard_filter.py:_education_result, services/rules/hard_filter.py:_experience_r
    esult
    【调用了谁】：lower, strip, abs
    """
    op = operator.strip().lower()
    if op in {"gte", ">=", "ge"}:
        return actual >= expected
    if op in {"lte", "<=", "le"}:
        return actual <= expected
    if op in {"eq", "==", "="}:
        return abs(actual - expected) < 1e-6
    if op in {"gt", ">"}:
        return actual > expected
    if op in {"lt", "<"}:
        return actual < expected
    return None


def _required_education_level(value: str | int | list[str] | None) -> int | None:
    """兼容 WP-04 的整数等级和人工规则的学历文本。

    参数：
    - value（str | int | list[str] | None）：value 参数。
    返回：
    - int | None。
    【被谁调用】：services/rules/hard_filter.py:_education_result
    【调用了谁】：isinstance, strip, isdigit, education_level, int
    """

    if isinstance(value, int):
        return value
    if isinstance(value, list):
        value = value[0] if value else None
    if isinstance(value, str):
        stripped = value.strip()
        if stripped.isdigit():
            return int(stripped)
        return education_level(stripped)
    return None


def _education_result(
    candidate: RankingCandidateView, rule: RuleCondition
) -> tuple[str, str | int | list[str] | None, str | int | list[str] | None, list[str], str]:
    """学历条件判定，返回 (result, expected, actual, evidence_ids, reason)。

    参数：
    - candidate（RankingCandidateView）：candidate 参数。
    - rule（RuleCondition）：rule 参数。
    【被谁调用】：services/rules/hard_filter.py:evaluate_hard_conditions
    【调用了谁】：_required_education_level, max, extend, _compare_number, education_level, float
    """
    required = _required_education_level(rule.value)
    evidence_ids: list[str] = []
    if required is None:
        return (
            UNKNOWN,
            rule.value,
            None,
            evidence_ids,
            "要求学历无法映射到受控等级，待人工确认。",
        )

    levels = [education_level(edu.degree) for edu in candidate.education]
    known = [lv for lv in levels if lv is not None]
    if not known:
        return (
            UNKNOWN,
            rule.value,
            None,
            evidence_ids,
            "候选人学历信息缺失或无法识别，待人工确认。",
        )
    actual_level = max(known)
    evidence_ids.extend(
        e.evidence_id for edu in candidate.education for e in edu.evidence if edu.degree
    )
    comparison = _compare_number(float(actual_level), float(required), rule.operator)
    if comparison is None:
        return (
            UNKNOWN,
            rule.value,
            actual_level,
            evidence_ids,
            f"不支持的比较符：{rule.operator}。",
        )
    if comparison:
        return (PASS, rule.value, actual_level, evidence_ids, f"学历等级 {actual_level} 满足要求。")
    return (FAIL, rule.value, actual_level, evidence_ids, f"学历等级 {actual_level} 低于要求。")


def _experience_result(
    candidate: RankingCandidateView, rule: RuleCondition
) -> tuple[str, str | int | list[str] | None, str | int | list[str] | None, list[str], str]:
    """工作年限条件判定（单位：年，只计全职、重叠去重）。

    参数：
    - candidate（RankingCandidateView）：candidate 参数。
    - rule（RuleCondition）：rule 参数。
    返回：
    - tuple[str, str | int | list[str] | None, str | int | list[str] | None, list[str], str]。
    【被谁调用】：services/rules/hard_filter.py:evaluate_hard_conditions
    【调用了谁】：merged_fulltime_months, _as_text, extend, _compare_number, float
    """
    evidence_ids: list[str] = []
    months, has_missing = merged_fulltime_months(candidate)
    if has_missing:
        return (
            UNKNOWN,
            rule.value,
            months,
            evidence_ids,
            "存在起止日期缺失的全职经历，年限无法准确计算，待人工确认。",
        )
    raw_expected = _as_text(rule.value)
    try:
        required_years = float(raw_expected)
    except (TypeError, ValueError):
        return (UNKNOWN, rule.value, months, evidence_ids, "年限要求不是可解析的数字，待人工确认。")

    actual_years = months / 12.0
    evidence_ids.extend(e.evidence_id for exp in candidate.experiences for e in exp.evidence)
    comparison = _compare_number(actual_years, required_years, rule.operator)
    if comparison is None:
        return (
            UNKNOWN,
            rule.value,
            f"{actual_years:.2f}",
            evidence_ids,
            f"不支持的比较符：{rule.operator}。",
        )
    if comparison:
        return (
            PASS,
            rule.value,
            f"{actual_years:.2f}",
            evidence_ids,
            f"全职年限 {actual_years:.2f} 年满足要求。",
        )
    return (
        FAIL,
        rule.value,
        f"{actual_years:.2f}",
        evidence_ids,
        f"全职年限 {actual_years:.2f} 年不满足要求。",
    )


def _certificate_result(
    candidate: RankingCandidateView, rule: RuleCondition
) -> tuple[str, str | int | list[str] | None, str | int | list[str] | None, list[str], str]:
    """证书条件判定：空列表 unknown，明确不匹配 fail，命中 pass。

    参数：
    - candidate（RankingCandidateView）：candidate 参数。
    - rule（RuleCondition）：rule 参数。
    返回：
    - tuple[str, str | int | list[str] | None, str | int | list[str] | None, list[str], str]。
    【被谁调用】：services/rules/hard_filter.py:evaluate_hard_conditions
    【调用了谁】：extend, join, isinstance, normalize_skill, len, sorted, _as_text, any, set
    """
    evidence_ids: list[str] = []
    required_names = rule.value if isinstance(rule.value, list) else [_as_text(rule.value)]
    required_names = [n for n in (normalize_skill(x) for x in required_names) if n]
    if not required_names:
        return (UNKNOWN, rule.value, None, evidence_ids, "证书要求为空或无法解析，待人工确认。")

    if not candidate.certificates:
        return (
            UNKNOWN,
            rule.value,
            [],
            evidence_ids,
            "简历未提供证书信息，不因信息缺失淘汰，待人工确认。",
        )

    actual_names = [normalize_skill(c.name) for c in candidate.certificates]
    evidence_ids.extend(e.evidence_id for c in candidate.certificates for e in c.evidence)
    matched = [
        req
        for req in required_names
        if any(req in actual or actual in req for actual in actual_names if actual)
    ]
    if len(matched) == len(required_names):
        return (
            PASS,
            rule.value,
            actual_names,
            evidence_ids,
            f"命中要求证书：{'、'.join(matched)}。",
        )
    missing_names = "、".join(sorted(set(required_names) - set(matched)))
    return (
        FAIL,
        rule.value,
        actual_names,
        evidence_ids,
        f"未提供要求证书：{missing_names}。",
    )


def _learning_intent(text: str | None) -> bool:
    """判断技能上下文是否仅表达学习意愿/了解过，不能视为掌握。

    参数：
    - text（str | None）：text 参数。
    返回：
    - bool。
    【被谁调用】：services/rules/hard_filter.py:_skill_result
    【调用了谁】：any
    """
    if not text:
        return False
    keywords = (
        "了解过",
        "学过",
        "学习过",
        "接触过",
        "希望学习",
        "正在学习",
        "learning",
        "familiar with",
    )
    return any(kw in text for kw in keywords)


def _skill_result(
    candidate: RankingCandidateView, rule: RuleCondition
) -> tuple[str, str | int | list[str] | None, str | int | list[str] | None, list[str], str]:
    """必备技能硬性条件判定。

    证据充分性优先于名称命中：仅声明无证据 -> unknown；有结构化能力但缺失该技能 -> fail；
    全部能力列表为空（疑似解析不完整）-> unknown。

    参数：
    - candidate（RankingCandidateView）：candidate 参数。
    - rule（RuleCondition）：rule 参数。
    返回：
    - tuple[str, str | int | list[str] | None, str | int | list[str] | None, list[str], str]。
    【被谁调用】：services/rules/hard_filter.py:evaluate_hard_conditions
    【调用了谁】：
    bool, extend, set, isinstance, _as_text, append, join, strip, getattr, normalize_skill, is_a
    djacent_context, classify_alias
    """
    evidence_ids: list[str] = []
    required_names = rule.value if isinstance(rule.value, list) else [_as_text(rule.value)]
    required_names = [n for n in (x.strip() for x in required_names if isinstance(x, str)) if n]
    if not required_names:
        return (UNKNOWN, rule.value, None, evidence_ids, "必备技能要求为空或无法解析，待人工确认。")

    has_any_ability = bool(
        candidate.skills or candidate.projects or candidate.experiences or candidate.education
    )
    if not has_any_ability:
        return (
            UNKNOWN,
            rule.value,
            [],
            evidence_ids,
            "候选人能力信息全部为空，疑似解析不完整，待人工确认。",
        )

    declared: list[tuple[str, Any]] = [(s.name, s) for s in candidate.skills]
    declared.extend(
        (tech, project) for project in candidate.projects for tech in project.tech_stack
    )
    # 经历中的职责文本不视为"技能声明"，只作为上下文，避免把一句话当成掌握证据。

    conclusions: list[str] = []
    overall = PASS
    seen_evidence: set[str] = set(evidence_ids)

    for req in required_names:
        direct_hits = [
            item
            for name, item in declared
            if normalize_skill(name) == normalize_skill(req)
            and not is_adjacent_context(getattr(item, "context", None))
        ]
        adjacent_hits = [
            item
            for name, item in declared
            if (
                (
                    normalize_skill(name) == normalize_skill(req)
                    and is_adjacent_context(getattr(item, "context", None))
                )
                or (classify_alias(req, name) and normalize_skill(name) != normalize_skill(req))
            )
        ]
        hits = direct_hits or adjacent_hits
        credible = [
            item
            for item in hits
            if getattr(item, "evidence", None)
            and not _learning_intent(getattr(item, "context", None))
        ]
        if credible:
            for item in credible:
                for e in item.evidence:
                    if e.evidence_id not in seen_evidence:
                        seen_evidence.add(e.evidence_id)
                        evidence_ids.append(e.evidence_id)
            conclusions.append(f"{req}命中且有证据")
            continue
        if hits:
            conclusions.append(f"{req}有声明但证据不足")
            overall = UNKNOWN if overall != FAIL else overall
        else:
            conclusions.append(f"{req}未命中")
            overall = FAIL

    return (
        overall,
        rule.value,
        [name for name, _ in declared],
        evidence_ids,
        "；".join(conclusions) + "。",
    )


def _condition_kind(rule_type: str) -> str:
    """把 RuleCondition.type 归一为四类之一；未知类型返回 'other'。

    参数：
    - rule_type（str）：rule_type 参数。
    【被谁调用】：services/rules/hard_filter.py:evaluate_hard_conditions
    【调用了谁】：normalize_skill
    """
    kind = normalize_skill(rule_type)
    if "education" in kind or "degree" in kind or "学历" in kind:
        return "education"
    if "experience" in kind or "year" in kind or "年限" in kind or "工作" in kind:
        return "experience"
    if "certificate" in kind or "cert" in kind or "证书" in kind:
        return "certificate"
    if "skill" in kind or "技能" in kind:
        return "skill"
    return "other"


def _declared_skill_names(candidate: RankingCandidateView) -> set[str]:
    """收集候选人显式声明的技能名（只用于区分“没写”与“写了但无证据”）。

    参数：
    - candidate（RankingCandidateView）：candidate 参数。
    返回：
    - set[str]。
    【被谁调用】：services/rules/hard_filter.py:evaluate_hard_conditions
    【调用了谁】：normalize_skill
    """

    names = {normalize_skill(skill.name) for skill in candidate.skills if skill.name}
    because = {
        normalize_skill(tech)
        for project in candidate.projects
        for tech in project.tech_stack
        if tech
    }
    experience_texts = {
        normalize_skill(text)
        for exp in candidate.experiences
        for text in [*exp.responsibilities, *exp.achievements]
        if text
    }
    return {name for name in names | because | experience_texts if name}


def _skill_group_result(
    candidate: RankingCandidateView,
    group: SkillRuleGroup,
    matches_by_skill: dict[str, SkillMatchItem],
    declared_names: set[str],
) -> HardConditionResult:
    """把 WP-04 的必备技能组 G* 转成一条可审计的硬性条件结果。

    参数：
    - candidate（RankingCandidateView）：candidate 参数。
    - group（SkillRuleGroup）：group 参数。
    - matches_by_skill（dict[str, SkillMatchItem]）：matches_by_skill 参数。
    - declared_names（set[str]）：declared_names 参数。
    返回：
    - HardConditionResult。
    【被谁调用】：services/rules/hard_filter.py:evaluate_hard_conditions
    【调用了谁】：
    list, bool, HardConditionResult, normalize_skill, fromkeys, lower, strip, zip, len, str, join
    """

    required_skills = [skill for skill in group.skills if skill.strip()]
    required_keys = [normalize_skill(skill) for skill in required_skills]
    matches = [matches_by_skill[key] for key in required_keys if key in matches_by_skill]
    evidence_ids = list(
        dict.fromkeys(
            evidence_id
            for match in matches
            if match.status in {SkillMatchStatus.DIRECT, SkillMatchStatus.ADJACENT}
            for evidence_id in match.evidence_ids
        )
    )

    has_any_ability = bool(
        candidate.skills or candidate.projects or candidate.experiences or candidate.education
    )
    if not has_any_ability:
        return HardConditionResult(
            rule_id=f"SKILL-GROUP-{group.group_id}",
            type="skill_group",
            result=UNKNOWN,
            expected=required_skills,
            actual=[],
            evidence_ids=evidence_ids,
            reason="候选人能力信息为空，必备技能组无法判定，待人工复核。",
        )

    direct_keys = {
        normalize_skill(match.skill) for match in matches if match.status == SkillMatchStatus.DIRECT
    }
    adjacent_keys = {
        normalize_skill(match.skill)
        for match in matches
        if match.status == SkillMatchStatus.ADJACENT
    }
    direct_names = [
        skill
        for skill, key in zip(required_skills, required_keys, strict=False)
        if key in direct_keys
    ]
    adjacent_names = [
        skill
        for skill, key in zip(required_skills, required_keys, strict=False)
        if key in adjacent_keys
    ]
    unverified = [
        skill
        for skill, key in zip(required_skills, required_keys, strict=False)
        if key in declared_names and key not in direct_keys and key not in adjacent_keys
    ]
    absent = [
        skill
        for skill, key in zip(required_skills, required_keys, strict=False)
        if key not in declared_names and key not in direct_keys and key not in adjacent_keys
    ]

    is_all_of = str(group.operator).strip().lower() != "any_of"
    if is_all_of:
        if len(direct_names) == len(required_skills):
            result = PASS
            reason = f"技能组 {group.group_id} 全部必备技能直接命中且有证据。"
        elif absent:
            result = FAIL
            reason = f"技能组 {group.group_id} 缺少必备技能：{'、'.join(absent)}。"
        elif adjacent_names or unverified:
            result = UNKNOWN
            reason = f"技能组 {group.group_id} 存在相近技能或缺少证据，待人工复核。"
        else:
            result = FAIL
            reason = f"技能组 {group.group_id} 未满足全部必备技能。"
    else:
        if direct_names:
            result = PASS
            reason = f"技能组 {group.group_id} 至少一项直接命中且有证据。"
        elif adjacent_names or unverified:
            result = UNKNOWN
            reason = f"技能组 {group.group_id} 仅相近命中或缺少证据，待人工复核。"
        else:
            result = FAIL
            reason = f"技能组 {group.group_id} 未命中任何必备技能。"

    return HardConditionResult(
        rule_id=f"SKILL-GROUP-{group.group_id}",
        type="skill_group",
        result=result,
        expected=required_skills,
        actual=[*direct_names, *adjacent_names],
        evidence_ids=evidence_ids,
        reason=reason,
    )


def evaluate_hard_conditions(
    candidate: RankingCandidateView,
    job: ParsedJD,
) -> HardFilterResult:
    """对候选人逐条评估 JD 硬性条件，并汇总总体资格状态。

    非 mandatory 条件只生成提示性结果，不参与 eligibility 判定。

    参数：
    - candidate（RankingCandidateView）：candidate 参数。
    - job（ParsedJD）：job 参数。
    返回：
    - HardFilterResult。
    【被谁调用】：services/rules/ranking.py:rank_candidates
    【调用了谁】：
    HardFilterResult, _condition_kind, append, _declared_skill_names, _education_result, HardCon
    ditionResult, normalize_skill, _skill_group_result, _experience_result, match_skills, _certi
    ficate_result, list
    """
    results: list[HardConditionResult] = []
    mandatory_states: list[str] = []

    for rule in job.hard_conditions:
        kind = _condition_kind(rule.type)
        if kind == "education":
            outcome = _education_result(candidate, rule)
        elif kind == "experience":
            outcome = _experience_result(candidate, rule)
        elif kind == "certificate":
            outcome = _certificate_result(candidate, rule)
        elif kind == "skill":
            outcome = _skill_result(candidate, rule)
        else:
            outcome = (
                UNKNOWN,
                rule.value,
                None,
                [e.evidence_id for e in rule.evidence],
                f"未知硬性条件类型：{rule.type}，待人工确认。",
            )

        result, expected, actual, evidence_ids, reason = outcome
        if not rule.mandatory:
            reason = f"[非必填，仅提示] {reason}"
        else:
            mandatory_states.append(result)

        results.append(
            HardConditionResult(
                rule_id=rule.rule_id,
                type=rule.type,
                result=result,
                expected=expected,
                actual=actual,
                evidence_ids=list(dict.fromkeys(evidence_ids)),
                reason=reason,
            )
        )

    required_groups = [
        group
        for group in job.skill_groups
        if group.weight > 0 and not group.group_id.upper().startswith("PREF-")
    ]
    if required_groups:
        matches_by_skill = {
            normalize_skill(match.skill): match for match in match_skills(candidate, job)
        }
        declared_names = _declared_skill_names(candidate)
        for group in required_groups:
            group_result = _skill_group_result(
                candidate,
                group,
                matches_by_skill,
                declared_names,
            )
            results.append(group_result)
            if group_result.result == FAIL:
                mandatory_states.append(FAIL)
            elif group_result.result == UNKNOWN:
                mandatory_states.append(UNKNOWN)

    if FAIL in mandatory_states:
        eligibility = ScreeningEligibility.REJECTED
    elif UNKNOWN in mandatory_states:
        eligibility = ScreeningEligibility.REVIEW_REQUIRED
    else:
        eligibility = ScreeningEligibility.ELIGIBLE
    return HardFilterResult(eligibility=eligibility, conditions=results)
