"""规则匹配与排序服务包。

本包实现 WP-05 的确定性业务核心：硬性条件过滤、技能三态匹配、评分与排序。
所有函数均为纯 Python，不调用 LLM、不访问数据库、不读取任何敏感字段。
"""

from app.services.rules.hard_filter import (
    HardFilterResult,
    evaluate_hard_conditions,
)
from app.services.rules.ranking import rank_candidates
from app.services.rules.scoring import WeightConfig, calculate_score
from app.services.rules.skill_matcher import match_skills

__all__ = [
    "HardFilterResult",
    "WeightConfig",
    "calculate_score",
    "evaluate_hard_conditions",
    "match_skills",
    "rank_candidates",
]
