"""确定性评分：技能 50% + 经验 30% + 项目 20%，总分保留 2 位小数。

所有分数由代码按任务书第 7 节公式计算，LLM 不参与。任何正向得分都需要证据，
没有证据的项按 0 分处理（或标记待核验）。

职责：确定性评分：技能/经验/项目权重和证据约束。
上游调用方：rules.ranking、screening_runner 和评分测试。
下游依赖：hard_filter、skill_matcher、contracts。
"""

from __future__ import annotations

from dataclasses import dataclass

from app.schemas.contracts import (
    ParsedJD,
    RankingCandidateView,
    ScoreBreakdown,
    SkillMatchItem,
)
from app.services.rules.hard_filter import (
    _is_fulltime,
    merged_fulltime_months,
    parse_month,
)
from app.services.rules.skill_aliases import classify_alias, normalize_skill
from app.services.rules.skill_matcher import STATUS_COEFFICIENT, match_skills

# 没有明确年限要求时的默认参考月数（任务书 7.2）。
DEFAULT_REFERENCE_MONTHS = 36


@dataclass(frozen=True)
class WeightConfig:
    """评分权重配置，V1 固定为 skill=0.50 / experience=0.30 / project=0.20。

    职责：WeightConfig 负责本模块相关数据或流程。
    上游调用方：services/rules/scoring.py:calculate_score
    下游依赖：无基类 及本模块依赖。
    """

    skill: float = 0.50
    experience: float = 0.30
    project: float = 0.20


def _round2(value: float) -> float:
    """统一保留 2 位小数，避免浮点误差影响排序。

    参数：
    - value（float）：value 参数。
    返回：
    - float。
    【被谁调用】：
    services/rules/scoring.py:calculate_experience_score, services/rules/scoring.py:calculate_pr
    oject_score, services/rules/scoring.py:calculate_score, services/rules/scoring.py:calculate_
    skill_score
    【调用了谁】：round
    """
    return round(value + 0.0, 2)


def _required_reference_months(job: ParsedJD) -> int:
    """从 JD 硬性年限要求中取最大年限 * 12；无要求时用默认 36 个月。

    参数：
    - job（ParsedJD）：job 参数。
    返回：
    - int。
    【被谁调用】：services/rules/scoring.py:calculate_experience_score
    【调用了谁】：int, normalize_skill, isinstance, append, max, float
    """
    years: list[float] = []
    for rule in job.hard_conditions:
        kind = normalize_skill(rule.type)
        if not ("year" in kind or "experience" in kind or "年限" in kind or "工作" in kind):
            continue
        value = rule.value
        if isinstance(value, list):
            value = value[0] if value else None
        try:
            years.append(float(value))  # type: ignore[arg-type]
        except (TypeError, ValueError):
            continue
    if not years:
        return DEFAULT_REFERENCE_MONTHS
    return int(max(years) * 12)


def _jd_skill_names(job: ParsedJD) -> list[str]:
    """提取 JD 全部要求技能名（保留原始写法，去重）。

    参数：
    - job（ParsedJD）：job 参数。
    返回：
    - list[str]。
    【被谁调用】：
    services/rules/scoring.py:_relevant_fulltime_stats, services/rules/scoring.py:calculate_proj
    ect_score
    【调用了谁】：set, normalize_skill, add, append
    """
    names: list[str] = []
    seen: set[str] = set()
    for group in job.skill_groups:
        for skill in group.skills:
            key = normalize_skill(skill)
            if key and key not in seen:
                seen.add(key)
                names.append(skill)
    return names


def _text_hits_skill(text: str, skill: str) -> bool:
    """判断一段文本是否命中某技能：规范化相等/包含，或保守同族。

    参数：
    - text（str）：text 参数。
    - skill（str）：skill 参数。
    返回：
    - bool。
    【被谁调用】：
    services/rules/scoring.py:_relevant_fulltime_stats, services/rules/scoring.py:calculate_proj
    ect_score
    【调用了谁】：normalize_skill, classify_alias
    """
    t = normalize_skill(text)
    s = normalize_skill(skill)
    if not t or not s:
        return False
    return s in t or classify_alias(s, t)


def _relevant_fulltime_stats(
    candidate: RankingCandidateView, job: ParsedJD
) -> tuple[int, int, int]:
    """统计全职经历的"相关月数 / 相关次数 / 全职总次数"。

    相关性口径：经历标题、职责或成果文本命中 JD 标题关键词或任一要求技能。
    有日期缺失的经历不计入相关月数（无法可靠定长），但仍计入次数分母。

    参数：
    - candidate（RankingCandidateView）：candidate 参数。
    - job（ParsedJD）：job 参数。
    返回：
    - tuple[int, int, int]。
    【被谁调用】：services/rules/scoring.py:calculate_experience_score
    【调用了谁】：
    _jd_skill_names, merged_fulltime_months, min, normalize_skill, parse_month, split, _is_fullt
    ime, any, max, _text_hits_skill
    """
    jd_skills = _jd_skill_names(job)
    jd_title_tokens = [normalize_skill(t) for t in (job.title or "").split() if normalize_skill(t)]

    relevant_months = 0
    relevant_count = 0
    fulltime_count = 0

    for exp in candidate.experiences:
        if not _is_fulltime(exp.employment_type):
            continue
        fulltime_count += 1
        title = exp.title or ""
        texts = [title, *exp.responsibilities, *exp.achievements]
        is_relevant = any(
            _text_hits_skill(text, skill)
            for text in texts
            for skill in jd_skills
        ) or any(token in normalize_skill(title) for token in jd_title_tokens if token)
        if not is_relevant:
            continue
        relevant_count += 1
        start = parse_month(exp.start_date)
        end = parse_month(exp.end_date)
        if start is not None and end is not None:
            relevant_months += max(0, end - start + 1)

    # 相关月数上限为去重后的全职总月数，避免重叠经历被重复放大。
    total_months, _ = merged_fulltime_months(candidate)
    relevant_months = min(relevant_months, total_months)
    return relevant_months, relevant_count, fulltime_count


def calculate_skill_score(
    matches: list[SkillMatchItem],
    job: ParsedJD,
) -> float:
    """技能分：组内（all_of 取均值 / any_of 取最大）-> 按组权重加权 -> *100。

    参数：
    - matches（list[SkillMatchItem]）：matches 参数。
    - job（ParsedJD）：job 参数。
    返回：
    - float。
    【被谁调用】：services/rules/scoring.py:calculate_score
    【调用了谁】：_round2, normalize_skill, max, sum, len
    """
    if not job.skill_groups:
        return 0.0
    by_name = {normalize_skill(m.skill): m for m in matches}
    weighted_sum = 0.0
    weight_total = 0.0
    for group in job.skill_groups:
        coefficients = [
            STATUS_COEFFICIENT[by_name[normalize_skill(skill)].status]
            for skill in group.skills
            if normalize_skill(skill) in by_name
        ]
        if not coefficients:
            group_score = 0.0
        elif normalize_skill(group.operator) == "any_of" or group.operator == "any_of":
            group_score = max(coefficients)
        else:
            group_score = sum(coefficients) / len(coefficients)
        weight = group.weight if group.weight > 0 else 0.0
        weighted_sum += group_score * weight
        weight_total += weight
    if weight_total <= 0:
        return 0.0
    return _round2(weighted_sum / weight_total * 100)


def calculate_experience_score(candidate: RankingCandidateView, job: ParsedJD) -> float:
    """经验分：100 * (0.7 * 年限适配度 + 0.3 * 相关经历占比)。

    参数：
    - candidate（RankingCandidateView）：candidate 参数。
    - job（ParsedJD）：job 参数。
    返回：
    - float。
    【被谁调用】：services/rules/scoring.py:calculate_score
    【调用了谁】：
    merged_fulltime_months, _relevant_fulltime_stats, max, min, _round2, _required_reference_months
    """
    total_months, _ = merged_fulltime_months(candidate)
    if total_months == 0:
        return 0.0
    relevant_months, relevant_count, fulltime_count = _relevant_fulltime_stats(candidate, job)
    reference = max(1, _required_reference_months(job))
    fit = min(relevant_months / reference, 1.0)
    relevance = relevant_count / fulltime_count if fulltime_count else 0.0
    return _round2(100 * (0.7 * fit + 0.3 * relevance))


def calculate_project_score(candidate: RankingCandidateView, job: ParsedJD) -> float:
    """项目分：100 * 0.7 * 项目技能相关度均值 + 100 * 0.3 * 有证据项目占比。

    参数：
    - candidate（RankingCandidateView）：candidate 参数。
    - job（ParsedJD）：job 参数。
    返回：
    - float。
    【被谁调用】：services/rules/scoring.py:calculate_score
    【调用了谁】：_jd_skill_names, _round2, sum, append, len, any, _text_hits_skill
    """
    if not candidate.projects:
        return 0.0
    jd_skills = _jd_skill_names(job)
    if not jd_skills:
        # 无技能要求时，项目分只按证据占比给出，避免凭空造分。
        with_evidence = sum(1 for p in candidate.projects if p.evidence)
        return _round2(100 * 0.3 * (with_evidence / len(candidate.projects)))

    relevances: list[float] = []
    with_evidence = 0
    for project in candidate.projects:
        texts = [*project.tech_stack, *project.responsibilities, *project.achievements]
        hit_count = sum(
            1 for skill in jd_skills if any(_text_hits_skill(text, skill) for text in texts)
        )
        project_relevance = hit_count / len(jd_skills)
        # 没有证据的项目按 0 分处理并标记待核验（不因无证据获得正向技能分）。
        if not project.evidence:
            project_relevance = 0.0
        else:
            with_evidence += 1
        relevances.append(project_relevance)

    avg_relevance = sum(relevances) / len(relevances)
    evidence_ratio = with_evidence / len(candidate.projects)
    return _round2(100 * 0.7 * avg_relevance + 100 * 0.3 * evidence_ratio)


def calculate_score(
    candidate: RankingCandidateView,
    job: ParsedJD,
    weights: WeightConfig | None = None,
) -> ScoreBreakdown:
    """计算候选人总分拆解，权重默认 0.50/0.30/0.20。

    参数：
    - candidate（RankingCandidateView）：candidate 参数。
    - job（ParsedJD）：job 参数。
    - weights（WeightConfig | None）：weights 参数。
    返回：
    - ScoreBreakdown。
    【被谁调用】：services/rules/ranking.py:rank_candidates
    【调用了谁】：
    match_skills, calculate_skill_score, calculate_experience_score, calculate_project_score, Sc
    oreBreakdown, WeightConfig, _round2
    """
    w = weights or WeightConfig()
    matches = match_skills(candidate, job)
    skill_score = calculate_skill_score(matches, job)
    experience_score = calculate_experience_score(candidate, job)
    project_score = calculate_project_score(candidate, job)
    total = w.skill * skill_score + w.experience * experience_score + w.project * project_score
    return ScoreBreakdown(
        skill_score=skill_score,
        experience_score=experience_score,
        project_score=project_score,
        skill_weight=w.skill,
        experience_weight=w.experience,
        project_weight=w.project,
        total_score=_round2(total),
    )
