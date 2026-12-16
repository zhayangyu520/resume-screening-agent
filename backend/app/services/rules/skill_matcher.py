"""技能三态匹配：direct=1.0 / adjacent=0.6 / missing=0.0。

匹配只依据候选人结构化技能声明与证据，不调用 LLM、不做向量检索。
核心口径（任务书第 6 节）：
- 名称完全规范化相等 -> direct；
- 通过 skill_aliases 的保守同族关系 -> adjacent；
- 未命中 -> missing；
- direct/adjacent 必须有 EvidenceRef 证据，否则按 missing 处理并写明"待核验"；
- 仅表达"了解过/学习意愿"的上下文不算掌握。
"""

from __future__ import annotations

from app.schemas.contracts import (
    ParsedJD,
    RankingCandidateView,
    SkillMatchItem,
    SkillMatchStatus,
)
from app.services.rules.skill_aliases import classify_alias, normalize_skill

# 三态对应的匹配系数（供 scoring 复用）。
STATUS_COEFFICIENT = {
    SkillMatchStatus.DIRECT: 1.0,
    SkillMatchStatus.ADJACENT: 0.6,
    SkillMatchStatus.MISSING: 0.0,
}

_LEARNING_INTENT_KEYWORDS = (
    "了解过",
    "学过",
    "学习过",
    "接触过",
    "希望学习",
    "正在学习",
    "learning",
    "familiar with",
)

# 抽取器会把简历原文中的“相近技能”分区保留到 SkillItem.context。
# 如果只看技能名，TypeScript 等与 JD 同名的词会被误当成直接掌握；
# 因此规则层必须同时尊重这个来源标记。
_ADJACENT_CONTEXT_MARKERS = ("相近技能", "同族技能", "adjacent")


def is_adjacent_context(context: str | None) -> bool:
    """判断技能声明的上下文是否明确来自“相近技能”分区。"""
    text = (context or "").lower()
    return any(marker in text for marker in _ADJACENT_CONTEXT_MARKERS)


def _has_credible_evidence(item: object) -> bool:
    """判断一个技能声明是否带有可信证据（非空 evidence 且非纯学习意愿）。"""
    evidence = getattr(item, "evidence", None)
    if not evidence:
        return False
    context = getattr(item, "context", None) or ""
    if any(kw in context for kw in _LEARNING_INTENT_KEYWORDS):
        return False
    return True


def _evidence_ids(item: object) -> list[str]:
    """提取技能声明的证据编号。"""
    return [e.evidence_id for e in (getattr(item, "evidence", None) or [])]


def _match_one_skill(required: str, candidate: RankingCandidateView) -> SkillMatchItem:
    """对单个要求技能在候选人能力项中做三态匹配。

    扫描范围：结构化 skills、project.tech_stack、experience 的职责/技能文本
    （经历文本只提供上下文，仍要求有证据才能判 direct/adjacent）。
    """
    req = normalize_skill(required)

    # 收集候选人的技能声明：(名称, 上下文, 证据对象, 来源标签)
    declarations: list[tuple[str, str | None, object, str]] = []
    for skill in candidate.skills:
        declarations.append((skill.name, skill.context, skill, "技能"))
    for project in candidate.projects:
        for tech in project.tech_stack:
            declarations.append((tech, None, project, "项目"))
    for exp in candidate.experiences:
        # 经历中的技能文本来自职责/成果，作为弱声明；证据归属该经历。
        for text in [*exp.responsibilities, *exp.achievements]:
            declarations.append((text, None, exp, "经历"))

    direct_hits = [
        (name, ctx, obj, src)
        for name, ctx, obj, src in declarations
        if req and normalize_skill(name) == req and not is_adjacent_context(ctx)
    ]
    adjacent_hits = [
        (name, ctx, obj, src)
        for name, ctx, obj, src in declarations
        if req
        and (
            (normalize_skill(name) == req and is_adjacent_context(ctx))
            or (normalize_skill(name) != req and classify_alias(required, name))
        )
    ]

    # 证据充分的正向命中才算 direct/adjacent。
    credible_direct = [hit for hit in direct_hits if _has_credible_evidence(hit[2])]
    credible_adjacent = [hit for hit in adjacent_hits if _has_credible_evidence(hit[2])]

    if credible_direct:
        ids: list[str] = []
        for _, _, obj, _ in credible_direct:
            ids.extend(_evidence_ids(obj))
        return SkillMatchItem(
            skill=required,
            status=SkillMatchStatus.DIRECT,
            evidence_ids=list(dict.fromkeys(ids)),
            explanation=f"技能“{required}”直接命中，且有原文证据支撑。",
        )

    if credible_adjacent:
        ids = []
        for _, _, obj, _ in credible_adjacent:
            ids.extend(_evidence_ids(obj))
        return SkillMatchItem(
            skill=required,
            status=SkillMatchStatus.ADJACENT,
            evidence_ids=list(dict.fromkeys(ids)),
            explanation=f"技能“{required}”通过保守同族关系命中相近技能，且有原文证据支撑。",
        )

    if direct_hits or adjacent_hits:
        return SkillMatchItem(
            skill=required,
            status=SkillMatchStatus.MISSING,
            evidence_ids=[],
            explanation=f"技能“{required}”有声明但无证据（或仅表达学习意愿），有声明但无证据，待核验。",
        )

    return SkillMatchItem(
        skill=required,
        status=SkillMatchStatus.MISSING,
        evidence_ids=[],
        explanation=f"候选人能力信息中未命中技能“{required}”。",
    )


def match_skills(
    candidate: RankingCandidateView,
    job: ParsedJD,
) -> list[SkillMatchItem]:
    """对 JD 所有技能组中的技能去重后逐一匹配，返回三态结果列表。

    同一技能出现在多个组时只匹配一次，结果顺序按首次出现顺序保持稳定。
    """
    required: list[str] = []
    seen: set[str] = set()
    for group in job.skill_groups:
        for skill in group.skills:
            key = normalize_skill(skill)
            if key and key not in seen:
                seen.add(key)
                required.append(skill)

    return [_match_one_skill(skill, candidate) for skill in required]
