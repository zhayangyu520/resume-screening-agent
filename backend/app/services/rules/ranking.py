"""候选人排序与结果构造。

根据硬性条件状态决定是否计分，构造 ScreeningResult，并按任务书 8.2 的确定性同分规则排序：
1. total_score 降序；2. evidence_coverage 降序；3. experience_score 降序；4. candidate_code 升序。
禁止使用姓名、性别、年龄、籍贯、照片、联系方式；输入 RankingCandidateView 本身不含这些字段。

职责：候选人多维评分排序：组合硬过滤、技能、经验和项目分。
上游调用方：screening_runner 的 rank_candidates 和规则测试。
下游依赖：hard_filter、scoring、contracts。
"""

from __future__ import annotations

from app.schemas.contracts import (
    EvidenceRef,
    HumanDisposition,
    ParsedJD,
    RankingCandidateView,
    ScreeningEligibility,
    ScreeningResult,
    SkillMatchItem,
)
from app.services.rules.hard_filter import evaluate_hard_conditions
from app.services.rules.scoring import WeightConfig, calculate_score
from app.services.rules.skill_matcher import match_skills


def calculate_evidence_coverage(
    hard_conditions: list,
    skill_matches: list[SkillMatchItem],
) -> float:
    """证据覆盖率 = 至少有一条 evidence_id 的判断项数 / 判断项总数。

    参数：
    - hard_conditions（list）：hard_conditions 参数。
    - skill_matches（list[SkillMatchItem]）：skill_matches 参数。
    返回：
    - float。
    【被谁调用】：services/rules/ranking.py:rank_candidates
    【调用了谁】：sum, min, max, getattr, len
    """
    items = [*hard_conditions, *skill_matches]
    if not items:
        return 0.0
    covered = sum(1 for item in items if getattr(item, "evidence_ids", None))
    return min(1.0, max(0.0, covered / len(items)))


def _collect_evidence(candidate: RankingCandidateView) -> list[EvidenceRef]:
    """汇总候选人教育/经历/项目/技能/证书中引用到的唯一 EvidenceRef（按 evidence_id 去重）。

    参数：
    - candidate（RankingCandidateView）：candidate 参数。
    返回：
    - list[EvidenceRef]。
    【被谁调用】：services/rules/ranking.py:rank_candidates
    【调用了谁】：set, getattr, add, append
    """
    seen: set[str] = set()
    unique: list[EvidenceRef] = []
    items_with_evidence = [
        *candidate.education,
        *candidate.experiences,
        *candidate.projects,
        *candidate.skills,
        *candidate.certificates,
    ]
    for item in items_with_evidence:
        for evidence in getattr(item, "evidence", []):
            if evidence.evidence_id not in seen:
                seen.add(evidence.evidence_id)
                unique.append(evidence)
    return unique


def _ranking_reasons(
    eligibility: ScreeningEligibility,
    skill_matches: list[SkillMatchItem],
    hard_conditions: list,
) -> list[str]:
    """生成简短、确定性的中文排序理由，不含任何敏感属性。

    参数：
    - eligibility（ScreeningEligibility）：eligibility 参数。
    - skill_matches（list[SkillMatchItem]）：skill_matches 参数。
    - hard_conditions（list）：hard_conditions 参数。
    返回：
    - list[str]。
    【被谁调用】：services/rules/ranking.py:rank_candidates
    【调用了谁】：lower, append, str, join
    """
    reasons: list[str] = []
    for condition in hard_conditions:
        condition_type = str(condition.type).lower()
        if "education" in condition_type or "学历" in condition_type:
            if condition.result == "pass":
                reasons.append("学历满足要求")
            elif condition.result == "unknown":
                reasons.append("学历待核验")
            else:
                reasons.append("学历不满足要求")
        if condition.result == "fail":
            reasons.append(f"{condition.rule_id}未达标")
    direct = [m.skill for m in skill_matches if m.status == "direct"]
    if direct:
        reasons.append(f"{'、'.join(direct[:3])}直接命中")
    adjacent = [m.skill for m in skill_matches if m.status == "adjacent"]
    if adjacent:
        reasons.append(f"{'、'.join(adjacent[:3])}相近命中")
    if not reasons:
        verdict = (
            "硬性条件全部通过" if eligibility == ScreeningEligibility.ELIGIBLE else "需人工复核"
        )
        reasons.append(verdict)
    return reasons[:5]


def _profile_summary(candidate: RankingCandidateView) -> str:
    """确定性摘要：只描述能力结构，不含姓名/联系方式等敏感字段。

    参数：
    - candidate（RankingCandidateView）：candidate 参数。
    返回：
    - str。
    【被谁调用】：services/rules/ranking.py:rank_candidates
    【调用了谁】：join, len
    """
    parts = [
        f"学历条目{len(candidate.education)}",
        f"全职/经历条目{len(candidate.experiences)}",
        f"项目{len(candidate.projects)}",
        f"技能声明{len(candidate.skills)}",
    ]
    return "；".join(parts)


def rank_candidates(
    candidates: list[RankingCandidateView],
    job: ParsedJD,
    *,
    weights: WeightConfig | None = None,
    task_id: str = "TASK-PENDING",
) -> list[ScreeningResult]:
    """对每个候选人计算筛选结果并按确定性同分规则排序。

    rejected 候选人 scores=None，仅保留硬性条件与拒绝原因；eligible 与
    review_required 候选人填充完整分数拆解。result_id 使用稳定临时编号，
    不访问数据库，由后续工作包映射到持久化结果。

    参数：
    - candidates（list[RankingCandidateView]）：candidates 参数。
    - job（ParsedJD）：job 参数。
    - weights（WeightConfig | None）：weights 参数。
    - task_id（str）：task_id 参数。
    返回：
    - list[ScreeningResult]。
    【被谁调用】：services/screening_runner.py:execute_screening_task
    【调用了谁】：
    sorted, evaluate_hard_conditions, match_skills, calculate_evidence_coverage, append, calcula
    te_score, ScreeningResult, round, _ranking_reasons, _profile_summary, _collect_evidence
    """
    results: list[ScreeningResult] = []
    for candidate in candidates:
        hard = evaluate_hard_conditions(candidate, job)
        skill_matches = match_skills(candidate, job)
        scores = (
            None
            if hard.eligibility == ScreeningEligibility.REJECTED
            else calculate_score(candidate, job, weights)
        )
        coverage = calculate_evidence_coverage(hard.conditions, skill_matches)
        results.append(
            ScreeningResult(
                result_id=f"RESULT-{candidate.candidate_code}-{job.job_id}-v{job.version_no}",
                task_id=task_id,
                candidate_code=candidate.candidate_code,
                eligibility=hard.eligibility,
                human_disposition=HumanDisposition.UNREVIEWED,
                scores=scores,
                evidence_coverage=round(coverage, 2),
                skill_matches=skill_matches,
                hard_conditions=hard.conditions,
                ranking_reasons=_ranking_reasons(hard.eligibility, skill_matches, hard.conditions),
                profile_summary=_profile_summary(candidate),
                evidence=_collect_evidence(candidate),
            )
        )

    def sort_key(result: ScreeningResult) -> tuple[float, float, float, str]:
        """执行 sort_key 相关逻辑。

        参数：
        - result（ScreeningResult）：result 参数。
        返回：
        - tuple[float, float, float, str]。
        【被谁调用】：模块内部调用或测试/回调
        【调用了谁】：无外部核心调用
        """
        total = result.scores.total_score if result.scores else -1.0
        exp = result.scores.experience_score if result.scores else -1.0
        # 用负数实现降序，candidate_code 本身升序。
        return (-total, -result.evidence_coverage, -exp, result.candidate_code)

    return sorted(results, key=sort_key)
