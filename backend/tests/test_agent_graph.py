"""验证 Agent Graph 能识别业务意图、拦截写操作并保持工具边界。"""

from app.agent.graph import agent_graph


def test_agent_graph_classifies_screening_intent() -> None:
    result = agent_graph.invoke({"message": "帮我筛选这批简历", "step_count": 0})
    assert result["intent"] == "start_screening"
    assert result["tool_name"] == "start_screening"


def test_agent_graph_write_tool_requires_confirmation() -> None:
    result = agent_graph.invoke({"message": "帮我筛选这批简历", "step_count": 0})
    assert result["requires_confirmation"] is True
    assert "确认" in result["answer"]
    assert result["evidence_ids"] == []


def test_agent_graph_classifies_readonly_intents() -> None:
    ranking = agent_graph.invoke({"message": "任务前 3 名是谁", "step_count": 0})
    assert ranking["intent"] == "query_rankings"
    assert ranking["tool_name"] == "get_rankings"
    assert ranking["arguments"]["limit"] == 3

    audit = agent_graph.invoke({"message": "查看审计记录", "step_count": 0})
    assert audit["intent"] == "get_audit_log"
    assert audit["tool_name"] == "get_audit_log"
