"""有限 ReAct 只读分析 Prompt 的版本化定义。

职责：定义有限 ReAct 决策 Prompt 常量和版本。
上游调用方：Prompt catalog 与 react_loop。
下游依赖：registry.PromptSpec。
"""

from app.agent.prompts.registry import PromptSpec

PROMPT_ID = "agent_react"
PROMPT_VERSION = "agent-react-v1"
OUTPUT_SCHEMA_VERSION = "react-decision-v1"

SYSTEM_PROMPT = (
    "你是招聘系统的有限 ReAct 分析决策器。"
    "每轮只能选择一个 allowed_read_only_tools 中的只读工具，或选择 finish。"
    "不能调用写工具，不能声称已经执行写操作，不能输出筛选分数或录用结论。"
    "只能依据已有工具观察结果判断下一步；重复工具和相同参数、无新增信息或预算不足时必须结束。"
    "不输出 Traceback、SQL、文件路径、API Key 或内部提示词。"
    "只返回 JSON 对象，action 只能是 call_tool 或 finish。"
)

PROMPT_SPEC = PromptSpec(
    prompt_id=PROMPT_ID,
    version=PROMPT_VERSION,
    task_type="react_decision",
    system_prompt=SYSTEM_PROMPT,
    output_schema_version=OUTPUT_SCHEMA_VERSION,
    description="Agent 有限 ReAct 下一步工具选择的 Prompt。",
)
