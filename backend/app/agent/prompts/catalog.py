"""内置 Prompt 目录注册。

职责：
- 汇总简历抽取、JD 解析、Agent Router、Planner、ReAct、Answer 的 PromptSpec；
- 延迟注册到全局 Prompt 注册表；
- 重复调用保持幂等，供应用启动和各读取入口复用。

上游调用方：registry.get_active_prompt、应用启动和测试。
下游依赖：各 Prompt 定义模块、resume/JD prompt 常量和 register_prompt。
"""

from __future__ import annotations

from app.agent.prompts.agent_answer_prompt import PROMPT_SPEC as AGENT_ANSWER_PROMPT
from app.agent.prompts.agent_planner_prompt import PROMPT_SPEC as AGENT_PLANNER_PROMPT
from app.agent.prompts.agent_react_prompt import PROMPT_SPEC as AGENT_REACT_PROMPT
from app.agent.prompts.agent_router_prompt import PROMPT_SPEC as AGENT_ROUTER_PROMPT
from app.agent.prompts.registry import PromptSpec, register_prompt
from app.services.extraction.resume_prompt import PROMPT_VERSION as RESUME_PROMPT_VERSION
from app.services.extraction.resume_prompt import SYSTEM_PROMPT as RESUME_SYSTEM_PROMPT
from app.services.jd.jd_prompt import PROMPT_VERSION as JD_PROMPT_VERSION
from app.services.jd.jd_prompt import SYSTEM_PROMPT as JD_SYSTEM_PROMPT

RESUME_PROMPT_SPEC = PromptSpec(
    prompt_id="resume_extraction",
    version=RESUME_PROMPT_VERSION,
    task_type="resume_extraction",
    system_prompt=RESUME_SYSTEM_PROMPT,
    output_schema_version="resume-parsed-v1",
    description="简历结构化抽取 Prompt。",
)

JD_PROMPT_SPEC = PromptSpec(
    prompt_id="jd_parse",
    version=JD_PROMPT_VERSION,
    task_type="jd_parse",
    system_prompt=JD_SYSTEM_PROMPT,
    output_schema_version="parsed-jd-v1",
    description="JD 解析与规则抽取 Prompt。",
)


def register_default_prompts() -> list[PromptSpec]:
    """注册全部内置 Prompt，重复调用保持幂等。

    参数：无。
    返回：list[PromptSpec]：注册后的内置 Prompt 列表。

    【被谁调用】：registry.get_active_prompt、启动初始化和测试。
    【调用了谁】：register_prompt。
    """

    specs = [
        RESUME_PROMPT_SPEC,
        JD_PROMPT_SPEC,
        AGENT_ROUTER_PROMPT,
        AGENT_PLANNER_PROMPT,
        AGENT_REACT_PROMPT,
        AGENT_ANSWER_PROMPT,
    ]
    # 每次注册都走幂等校验；Prompt 列表集中在目录中，便于版本审计和新增/回滚管理。
    return [register_prompt(spec) for spec in specs]
