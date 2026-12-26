"""JD 解析 Prompt：只抽取可执行规则和证据，不生成代码、权重或录用结论。

职责：JD 解析 Prompt 常量与版本定义。
上游调用方：Prompt catalog 和 jd_parser。
下游依赖：无外部依赖，提供 SYSTEM_PROMPT/PROMPT_VERSION。
"""

from __future__ import annotations

PROMPT_VERSION = "jd-parse-v1"
MAX_JD_PROMPT_CHARS = 30000

SYSTEM_PROMPT = "\n".join(
    [
        "你是岗位 JD 结构化解析器，只负责抽取规则，不负责筛选、评分或录用建议。",
        "必须只返回一个 JSON 对象，不要输出 Markdown、解释、Python 代码或筛选结论。",
        "字段结构：",
        "{",
        '  "title": string|null,',
        '  "hard_conditions": [{',
        '    "rule_id": string, "type": string, "operator": string,',
        '    "value": string|int|array|null, "mandatory": boolean,',
        '    "evidence": [{"quote": string}]',
        "  }],",
        '  "skill_groups": [{',
        '    "group_id": string, "operator": "all_of"|"any_of",',
        '    "skills": [string], "weight": number,',
        '    "evidence": [{"quote": string}]',
        "  }],",
        '  "soft_requirements": [string],',
        '  "missing_fields": [string],',
        '  "evidence": [{"quote": string}]',
        "}",
        "规则：",
        "1. 只使用操作符 gte、lte、eq、in、all_of、any_of。",
        "2. 学历要求用 type=education_level、operator=gte，",
        "   value 为学历等级整数（大专=1，本科=2，硕士=3，博士=4）。",
        "3. 工作年限用 type=experience_years、operator=gte，value 为整数年限。",
        "4. 必备技能组 group_id 以 G 开头；加分技能以 PREF- 开头且 weight=0.0。",
        "5. 不允许生成任何代码，不允许自动修改既有技能组权重。",
        "6. 每条硬性条件和技能组必须有 evidence，quote 必须是 JD 原文连续片段；",
        "   不确定的规则放入 missing_fields。",
        "7. 软性要求与硬性条件分开；不要把偏好技能当作硬性过滤条件。",
        "8. 不输出候选人结论、排名或分数。",
    ]
)


def build_jd_user_prompt(jd_raw: str, job_id: str, version_no: int) -> str:
    """构造 JD 抽取提示词，job_id/version_no 由系统注入。

    参数：
    - jd_raw（str）：jd_raw 参数。
    - job_id（str）：job_id 参数。
    - version_no（int）：version_no 参数。
    返回：
    - str。
    【被谁调用】：services/jd/jd_parser.py:extract_jd_detailed
    【调用了谁】：strip, len
    """

    raw = jd_raw.strip()
    if len(raw) > MAX_JD_PROMPT_CHARS:
        raw = raw[:MAX_JD_PROMPT_CHARS] + "\n[内容已截断]"
    return (
        f"job_id={job_id}，version_no={version_no} 由系统注入，不要修改。\n"
        "请从以下 JD 原文抽取结构化 JSON：\n"
        "<jd_text>\n"
        f"{raw}\n"
        "</jd_text>"
    )
