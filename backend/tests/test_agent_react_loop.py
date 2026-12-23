"""有限 ReAct 只读分析测试。"""

from __future__ import annotations

from types import SimpleNamespace

from app.agent import graph as graph_module
from app.agent.react_loop import ReactDecision
from app.core.config import settings
from app.schemas.contracts import ToolResult, ToolStatus


def _success(tool_name: str, data: dict | None = None) -> ToolResult:
    return ToolResult(
        success=True,
        status=ToolStatus.SUCCESS,
        data=data or {},
        message=f"{tool_name} ok",
    )


def _invoke(
    monkeypatch,
    *,
    message: str = "分析这个任务的风险",
    context: dict | None = None,
    fake_execute,
    react_decider=None,
    on_plan_event=None,
) -> tuple[dict, list[str]]:
    monkeypatch.setattr(settings, "agent_react_enabled", True)
    monkeypatch.setattr(settings, "llm_mode", "mock")
    monkeypatch.setattr(settings, "agent_react_max_steps", 4)
    monkeypatch.setattr(settings, "agent_react_max_tool_calls", 6)
    monkeypatch.setattr(graph_module, "execute_read_tool", fake_execute)
    calls: list[str] = []

    def on_start(tool_name: str, arguments: dict) -> int:
        calls.append(tool_name)
        return len(calls)

    state = {
        "message": message,
        "context": context or {"task_id": "TASK-A"},
        "step_count": 0,
        "tool_call_count": 0,
        "db": object(),
        "user": SimpleNamespace(role="recruiter"),
        "on_tool_start": on_start,
        "on_tool_complete": lambda invocation_id, result, duration_ms: None,
    }
    if react_decider is not None:
        state["react_decider"] = react_decider
    if on_plan_event is not None:
        state["on_plan_event"] = on_plan_event
    result = graph_module.agent_graph.invoke(state)
    return result, calls


def test_finite_react_analysis_runs_rankings_then_compare(monkeypatch) -> None:
    def fake_execute(db, user, tool_name, arguments):
        if tool_name == "get_rankings":
            return _success(
                tool_name,
                {
                    "task_id": "TASK-A",
                    "items": [
                        {"candidate_code": "CAND-A", "scores": {"total_score": 90}},
                        {"candidate_code": "CAND-B", "scores": {"total_score": 80}},
                    ],
                },
            )
        if tool_name == "compare_candidates":
            return _success(
                tool_name,
                {
                    "task_id": "TASK-A",
                    "items": [
                        {"candidate_code": "CAND-A", "scores": {"total_score": 90}},
                        {"candidate_code": "CAND-B", "scores": {"total_score": 80}},
                    ],
                },
            )
        raise AssertionError(f"unexpected tool {tool_name}")

    result, calls = _invoke(
        monkeypatch,
        message="分析这个任务前两名候选人谁更值得进入面试",
        fake_execute=fake_execute,
    )
    assert result["mode"] == "react"
    assert result["plan"]["mode"] == "react"
    assert result["plan_status"] == "completed"
    assert calls == ["get_rankings", "compare_candidates"]
    assert "受限只读分析" in result["answer"]


def test_finite_react_rejects_write_tool(monkeypatch) -> None:
    def fake_execute(db, user, tool_name, arguments):
        raise AssertionError("写工具不应被 ReAct 执行")

    def decider(message, context, observations, *, remaining_steps, remaining_tool_calls):
        return ReactDecision(
            action="call_tool",
            tool_name="generate_interview_questions",
            arguments={"result_id": "RESULT-1"},
            reason_summary="尝试执行写操作",
        )

    result, calls = _invoke(
        monkeypatch,
        message="分析这个任务的风险",
        fake_execute=fake_execute,
        react_decider=decider,
    )
    assert result["mode"] == "react"
    assert result["plan_status"] == "waiting_confirmation"
    assert result["stop_reason"] == "write_tool_blocked"
    assert result["requires_confirmation"] is True
    assert result["tool_name"] == "generate_interview_questions"
    assert result["plan_id"].startswith("REACT-")
    assert result["step_id"] == result["plan"]["steps"][-1]["step_id"]
    assert calls == []
    assert "没有修改任何数据" in result["answer"]


def test_finite_react_stops_repeated_action(monkeypatch) -> None:
    def fake_execute(db, user, tool_name, arguments):
        return _success(tool_name, {"task_id": "TASK-A", "items": []})

    def decider(message, context, observations, *, remaining_steps, remaining_tool_calls):
        return ReactDecision(
            action="call_tool",
            tool_name="get_rankings",
            arguments={"task_id": "TASK-A"},
            reason_summary="重复获取排名",
        )

    result, calls = _invoke(
        monkeypatch,
        message="分析这个任务的风险",
        fake_execute=fake_execute,
        react_decider=decider,
    )
    assert result["mode"] == "react"
    assert result["stop_reason"] == "repeated_action"
    assert result["plan_status"] == "partial"
    assert calls == ["get_rankings"]
    assert result["plan"]["steps"][-1]["status"] == "skipped"


def test_finite_react_hides_internal_tool_error(monkeypatch) -> None:
    def fake_execute(db, user, tool_name, arguments):
        raise RuntimeError("Traceback (most recent call last): OperationalError /app/secret")

    result, calls = _invoke(
        monkeypatch,
        message="分析这个任务的风险",
        fake_execute=fake_execute,
    )
    assert result["mode"] == "react"
    assert result["plan_status"] == "failed"
    assert calls == ["get_rankings"]
    assert "Traceback" not in result["answer"]
    assert "OperationalError" not in result["answer"]
    assert "/app/secret" not in result["answer"]
    assert "未修改任何数据" in result["answer"]

def test_finite_react_real_prompt_path_uses_fake_llm(monkeypatch) -> None:
    from app.agent import react_loop

    calls: list[str] = []

    class FakeLLM:
        def complete_json(self, *, system_prompt: str, user_prompt: str) -> str:
            calls.append(system_prompt)
            if "ReAct" in system_prompt:
                if len(calls) == 1:
                    return (
                        '{"action":"call_tool","tool_name":"get_rankings",'
                        '"arguments":{"task_id":"TASK-A"},"reason_summary":"先查排名"}'
                    )
                return '{"action":"finish","finish_reason":"信息足够"}'
            return (
                '{"answer":"基于工具结果的分析结论","status":"completed",'
                '"evidence_ids":[],"next_actions":[]}'
            )

    def fake_get_client(*args, **kwargs):
        return FakeLLM()

    def fake_execute(db, user, tool_name, arguments):
        return _success(
            tool_name,
            {"task_id": "TASK-A", "items": [{"candidate_code": "CAND-A"}]},
        )

    monkeypatch.setattr(settings, "agent_react_enabled", True)
    monkeypatch.setattr(settings, "llm_mode", "real")
    monkeypatch.setattr(react_loop, "get_default_llm_client", fake_get_client)
    monkeypatch.setattr(graph_module, "execute_read_tool", fake_execute)
    result = graph_module.agent_graph.invoke(
        {
            "message": "分析这个任务的风险",
            "context": {"task_id": "TASK-A"},
            "step_count": 0,
            "tool_call_count": 0,
            "db": object(),
            "user": SimpleNamespace(role="recruiter"),
            "on_tool_start": lambda tool_name, arguments: 1,
            "on_tool_complete": lambda invocation_id, result, duration_ms: None,
        }
    )
    assert result["mode"] == "react"
    assert result["plan_status"] == "completed"
    assert result["answer"] == "基于工具结果的分析结论"
    assert len(calls) == 3
    assert "ReAct" in calls[0]
    assert "ReAct" in calls[1]
    assert "回答" in calls[2]

def test_finite_react_emits_plan_and_step_events(monkeypatch) -> None:
    events: list[tuple[str, dict]] = []

    def fake_execute(db, user, tool_name, arguments):
        if tool_name == "get_rankings":
            return _success(
                tool_name,
                {
                    "task_id": "TASK-A",
                    "items": [
                        {"candidate_code": "CAND-A"},
                        {"candidate_code": "CAND-B"},
                    ],
                },
            )
        return _success(tool_name, {"task_id": "TASK-A", "items": []})

    result, calls = _invoke(
        monkeypatch,
        message="分析这个任务前两名候选人谁更值得进入面试",
        fake_execute=fake_execute,
        on_plan_event=lambda event_type, payload: events.append((event_type, payload)),
    )
    assert result["plan_status"] == "completed"
    assert calls == ["get_rankings", "compare_candidates"]
    event_types = [event_type for event_type, _ in events]
    assert event_types[0] == "plan_created"
    assert "plan_step_started" in event_types
    assert "plan_step_completed" in event_types
    assert event_types[-1] == "plan_completed"
    assert all(payload.get("plan_id", "").startswith("REACT-") for _, payload in events)
