"""保守的技能别名与同族关系词典，仅用于技能三态中的 adjacent 判定。

设计原则：
- 只收录业界公认、含义明确的同义/同族关系，绝不把"相关技术"泛化为"近似技能"；
- 例如 Java 与 Python 不是 adjacent，Spring Boot 与 Spring Cloud 才算同族；
- 不引入向量检索、模糊字符串相似度或 LLM，全部为静态确定性映射；

判定函数 :func:`classify_alias` 只回答"两个规范化技能名是否构成保守同族关系"，
证据是否充分由 skill_matcher 单独负责，避免别名逻辑越权决定掌握程度。

职责：技能别名归一化：把不同写法映射到同一技能族。
上游调用方：skill_matcher、scoring 和 hard_filter。
下游依赖：无外部服务，仅规则数据。
"""

from __future__ import annotations

# 技能名规范化：统一大小写、去除首尾空白、压缩中间空白与常见分隔符。
# 为什么：简历与 JD 的写法差异（"Spring Boot" / "springboot"）不应影响同族判定，
# 但规范化只做无损的格式归一，不做词干化或近义词猜测。
_SEPARATORS = str.maketrans({"_": " ", "-": " ", "/": " "})


def normalize_skill(name: str) -> str:
    """把技能名归一为可比较的小写形式，仅做无损格式清理。

    参数：
    - name（str）：name 参数。
    返回：
    - str。
    【被谁调用】：
    services/rules/hard_filter.py:_certificate_result, services/rules/hard_filter.py:_condition_
    kind, services/rules/hard_filter.py:_declared_skill_names, services/rules/hard_filter.py:_is
    _fulltime, services/rules/hard_filter.py:_skill_group_result, services/rules/hard_filter.py:
    _skill_result
    【调用了谁】：join, split, translate, lower, strip
    """
    return " ".join(name.strip().lower().translate(_SEPARATORS).split())


# 保守同族词典：key 为一个规范技能名，value 为与之明确同义/同族的名称集合。
# 关系是对称的：A 与 B 同族，则 B 与 A 也同族（见 _FAMILY_INDEX）。
_SKILL_FAMILIES: dict[str, frozenset[str]] = {
    "javascript": frozenset({"js", "ecmascript", "es6"}),
    "typescript": frozenset({"ts"}),
    "python": frozenset({"python3", "py3"}),
    "java": frozenset({"core java", "java se", "j2ee", "java ee"}),
    "spring boot": frozenset({"springboot", "spring-boot"}),
    "spring cloud": frozenset({"springcloud", "spring-cloud"}),
    "mysql": frozenset({"mariadb", "mysql 8", "mysql8"}),
    "postgresql": frozenset({"postgres", "pgsql", "pg"}),
    "redis": frozenset({"redis cache"}),
    "docker": frozenset({"docker engine"}),
    "kubernetes": frozenset({"k8s", "k8s 集群"}),
    "react": frozenset({"react.js", "reactjs", "react js"}),
    "vue": frozenset({"vue.js", "vuejs", "vue3", "vue 3"}),
    "angular": frozenset({"angularjs"}),
    "html": frozenset({"html5"}),
    "css": frozenset({"css3"}),
    "pandas": frozenset({"python pandas"}),
    "pytorch": frozenset({"torch"}),
    "tensorflow": frozenset({"tf"}),
    "sql": frozenset({"结构化查询语言"}),
    "git": frozenset({"github", "gitlab"}),
}


def _build_family_index() -> dict[str, frozenset[str]]:
    """构建"规范名 -> 同族名集合（含自身）"索引。

    把 key 与所有别名都映射到同一个集合，使任一成员都能查到整个同族群，
    从而保证 adjacent 判定对称、可重复。

    参数：无。
    返回：
    - dict[str, frozenset[str]]。
    【被谁调用】：模块内部调用或测试/回调
    【调用了谁】：items, frozenset, normalize_skill, update, setdefault, set
    """
    index: dict[str, set[str]] = {}
    for canonical, aliases in _SKILL_FAMILIES.items():
        family = {normalize_skill(canonical), *(normalize_skill(a) for a in aliases)}
        for member in family:
            index.setdefault(member, set()).update(family)
    return {member: frozenset(members) for member, members in index.items()}


_FAMILY_INDEX = _build_family_index()


def classify_alias(required: str, declared: str) -> bool:
    """判断两个技能名是否构成保守同族关系（即 adjacent 的候选条件）。

    Args:
        required: JD 要求的技能名。
        declared: 候选人声明的技能名。

    Returns:
        True 表示两者规范化后同属一个明确同族群；否则 False。
        注意本函数不判断是否 direct（名称完全相同由调用方负责），
        也不判断证据充分性，仅回答"是否保守同义/同族"。

    参数：
    - required（str）：required 参数。
    - declared（str）：declared 参数。
    返回：
    - bool。
    【被谁调用】：
    services/rules/hard_filter.py:_skill_result, services/rules/scoring.py:_text_hits_skill, ser
    vices/rules/skill_matcher.py:_match_one_skill
    【调用了谁】：normalize_skill, get, bool
    """
    req = normalize_skill(required)
    dec = normalize_skill(declared)
    if not req or not dec:
        return False
    # 完全相同由调用方按 direct 处理，这里只回答同族关系，故显式排除。
    if req == dec:
        return False
    family = _FAMILY_INDEX.get(req)
    return bool(family and dec in family)
