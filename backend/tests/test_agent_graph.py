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

def test_agent_graph_classifies_all_confirmed_write_actions() -> None:
    resolve = agent_graph.invoke(
        {"message": "确认规则 edu-001 满足，原因：已人工核验学历", "step_count": 0}
    )
    assert resolve["intent"] == "resolve_unknown"
    assert resolve["tool_name"] == "resolve_unknown"
    assert resolve["arguments"]["rule_id"] == "edu-001"
    assert resolve["arguments"]["decision"] == "pass"
    assert resolve["arguments"]["reason"] == "已人工核验学历"
    assert resolve["requires_confirmation"] is True

    questions = agent_graph.invoke({"message": "生成 8 道面试题", "step_count": 0})
    assert questions["intent"] == "generate_interview_questions"
    assert questions["tool_name"] == "generate_interview_questions"
    assert questions["arguments"]["mode"] == "generate_all"
    assert questions["arguments"]["count"] == 8
    assert questions["requires_confirmation"] is True

    resolved_with_result_code = agent_graph.invoke(
        {
            "message": "确认规则 edu-001 不满足，RESULT-42，原因：学历证书无法核验",
            "step_count": 0,
        }
    )
    assert resolved_with_result_code["arguments"]["result_id"] == "RESULT-42"
    assert resolved_with_result_code["arguments"]["decision"] == "fail"

    comment = agent_graph.invoke(
        {"message": "生成评语草稿：候选人项目经历与岗位匹配", "step_count": 0}
    )
    assert comment["intent"] == "generate_comment_draft"
    assert comment["tool_name"] == "generate_comment_draft"
    assert comment["arguments"]["draft_text"] == "候选人项目经历与岗位匹配"
    assert comment["requires_confirmation"] is True
