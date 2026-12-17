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

def test_agent_graph_disambiguates_job_search_and_context_focus() -> None:
    """岗位搜索带数量时不能误判为排名；同时有任务和候选人上下文时按消息焦点消歧。"""

    search = agent_graph.invoke({"message": "搜索 Python 岗位前 3 名", "step_count": 0})
    assert search["intent"] == "search_jobs"
    assert search["tool_name"] == "search_jobs"
    assert search["arguments"]["keyword"] == "Python"
    assert search["arguments"]["limit"] == 3

    context = {"task_id": "TASK-A", "candidate_code": "CAND-A"}
    for message in ("继续查看这个候选人", "刚才的候选人"):
        follow_up = agent_graph.invoke(
            {"message": message, "context": context, "step_count": 0}
        )
        assert follow_up["intent"] == "get_candidate_detail"
        assert follow_up["tool_name"] == "get_candidate_detail"

def test_agent_graph_reads_result_id_from_context_for_write_arguments() -> None:
    """消息没有重复写 RESULT 时，上下文中选中的结果仍应进入写工具参数。"""

    result = agent_graph.invoke(
        {
            "message": "生成 6 道面试题",
            "context": {"result_id": "RESULT-42"},
            "step_count": 0,
        }
    )
    assert result["tool_name"] == "generate_interview_questions"
    assert result["arguments"]["result_id"] == "RESULT-42"
    assert result["arguments"]["count"] == 6
