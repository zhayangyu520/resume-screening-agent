"""验证 Agent Graph 能识别筛选意图并选择 start_screening 工具。"""

from app.agent.graph import agent_graph


def test_agent_graph_classifies_screening_intent() -> None:
    result = agent_graph.invoke({"message": "帮我筛选这批简历", "step_count": 0})
    assert result["intent"] == "start_screening"
    assert result["tool_name"] == "start_screening"
