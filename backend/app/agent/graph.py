"""招聘 Copilot Agent 的 LangGraph 流程骨架：当前使用规则进行意图分类，后续接入真实模型。"""

from __future__ import annotations

from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from app.schemas.contracts import AgentIntent


class AgentGraphState(TypedDict, total=False):
    message: str
    context: dict[str, Any]
    intent: str
    tool_name: str | None
    step_count: int
    answer: str


def classify_intent(state: AgentGraphState) -> dict[str, Any]:
    """根据用户消息识别 Agent 意图并选择候选工具；当前为无模型依赖的规则骨架。"""
    message = state.get("message", "")
    if "筛选" in message or "简历" in message:
        intent = AgentIntent.START_SCREENING
        tool = "start_screening"
    elif "排名" in message or "前几" in message:
        intent = AgentIntent.QUERY_RANKINGS
        tool = "get_rankings"
    elif "为什么" in message or "解释" in message:
        intent = AgentIntent.EXPLAIN_CANDIDATE
        tool = "explain_candidate"
    elif "面试题" in message:
        intent = AgentIntent.GENERATE_INTERVIEW_QUESTIONS
        tool = "generate_interview_questions"
    elif "审计" in message:
        intent = AgentIntent.GET_AUDIT_LOG
        tool = "get_audit_log"
    else:
        intent = AgentIntent.UNKNOWN
        tool = None
    return {"intent": intent.value, "tool_name": tool, "step_count": state.get("step_count", 0) + 1}


def compose_answer(state: AgentGraphState) -> dict[str, Any]:
    """根据意图生成占位回答；真实业务服务接入后由工具结果组织答案。"""
    intent = state.get("intent", AgentIntent.UNKNOWN.value)
    if intent == AgentIntent.UNKNOWN.value:
        answer = "当前没有识别出可执行意图，请补充岗位、任务或候选人信息。"
    else:
        answer = f"已识别意图：{intent}；当前骨架未调用真实业务服务。"
    return {"answer": answer}


def build_agent_graph():
    """构建并编译 Agent 状态图，明确 classify_intent 到 compose_answer 的固定流向。"""
    graph = StateGraph(AgentGraphState)
    graph.add_node("classify_intent", classify_intent)
    graph.add_node("compose_answer", compose_answer)
    graph.add_edge(START, "classify_intent")
    graph.add_edge("classify_intent", "compose_answer")
    graph.add_edge("compose_answer", END)
    return graph.compile()


agent_graph = build_agent_graph()
