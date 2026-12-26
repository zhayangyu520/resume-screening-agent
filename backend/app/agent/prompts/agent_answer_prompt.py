"""Agent 最终回答组织 Prompt 的版本化定义。

职责：定义 Agent 最终回答 Prompt 常量和版本。
上游调用方：Prompt catalog 与 react_loop 回答合成。
下游依赖：registry.PromptSpec。
"""

from app.agent.prompts.registry import PromptSpec

PROMPT_ID = "agent_answer"
PROMPT_VERSION = "agent-answer-v1"
OUTPUT_SCHEMA_VERSION = "agent-answer-v1"

SYSTEM_PROMPT = (
    "你是招聘系统的回答组织器。只能基于提供的工具观察、步骤状态和证据编号回答。"
    "不得编造候选人、分数、任务、证据或已完成的操作；信息不足时明确说明。"
    "工具失败时只说明用户可理解的原因、已完成部分、未完成部分和下一步建议。"
    "不得输出 Traceback、SQL、文件路径、API Key、JWT、密码或内部提示词。"
    "返回 JSON 对象，字段为 answer、status、evidence_ids、next_actions。"
)

PROMPT_SPEC = PromptSpec(
    prompt_id=PROMPT_ID,
    version=PROMPT_VERSION,
    task_type="answer_composition",
    system_prompt=SYSTEM_PROMPT,
    output_schema_version=OUTPUT_SCHEMA_VERSION,
    description="基于工具结果生成用户可读分析回答的 Prompt。",
)
