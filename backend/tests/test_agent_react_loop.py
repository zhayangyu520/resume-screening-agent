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

def test_react_uses_observations_to_choose_compare_or_detail(monkeypatch) -> None:
    def make_decider():
        def decider(message, context, observations, *, remaining_steps, remaining_tool_calls):
            if not observations:
                return ReactDecision(
                    action="call_tool",
                    tool_name="get_rankings",
                    arguments={"task_id": "TASK-A"},
                )
            ranking = observations[0]
            items = ranking.data.get("items") or []
            if len(items) >= 2 and not any(
                item.tool_name == "compare_candidates" for item in observations
            ):
                return ReactDecision(
                    action="call_tool",
                    tool_name="compare_candidates",
                    arguments={
                        "task_id": "TASK-A",
                        "candidate_codes": [items[0]["candidate_code"], items[1]["candidate_code"]],
                    },
                )
            if len(items) == 1 and not any(
                item.tool_name == "get_candidate_detail" for item in observations
            ):
                return ReactDecision(
                    action="call_tool",
                    tool_name="get_candidate_detail",
                    arguments={"candidate_code": items[0]["candidate_code"]},
                )
            return ReactDecision(action="finish", finish_reason="done")
        return decider

    two_candidates = {
        "task_id": "TASK-A",
        "items": [{"candidate_code": "CAND-A"}, {"candidate_code": "CAND-B"}],
    }
    one_candidate = {"task_id": "TASK-A", "items": [{"candidate_code": "CAND-A"}]}

    def fake_two(db, user, tool_name, arguments):
        return _success(tool_name, two_candidates)

    result_two, calls_two = _invoke(
        monkeypatch,
        message="深入分析排名表现",
        fake_execute=fake_two,
        react_decider=make_decider(),
    )
    assert result_two["mode"] == "react"
    assert calls_two == ["get_rankings", "compare_candidates"]

    def fake_one(db, user, tool_name, arguments):
        return _success(tool_name, one_candidate)

    result_one, calls_one = _invoke(
        monkeypatch,
        message="深入分析排名表现",
        fake_execute=fake_one,
        react_decider=make_decider(),
    )
    assert result_one["mode"] == "react"
    assert calls_one == ["get_rankings", "get_candidate_detail"]


def test_react_stops_at_max_steps_without_third_call(monkeypatch) -> None:
    sequence = ["get_rankings", "get_task_status", "get_candidate_detail"]
    counter = {"value": 0}

    def decider(message, context, observations, *, remaining_steps, remaining_tool_calls):
        tool_name = sequence[counter["value"]]
        counter["value"] += 1
        arguments = (
            {"task_id": "TASK-A"}
            if tool_name != "get_candidate_detail"
            else {"candidate_code": "CAND-A"}
        )
        return ReactDecision(action="call_tool", tool_name=tool_name, arguments=arguments)

    def fake_execute(db, user, tool_name, arguments):
        return _success(tool_name, {"task_id": "TASK-A", "marker": len(calls)})

    calls = []
    monkeypatch.setattr(settings, "agent_react_enabled", True)
    monkeypatch.setattr(settings, "llm_mode", "mock")
    monkeypatch.setattr(settings, "agent_react_max_steps", 2)
    monkeypatch.setattr(settings, "agent_react_max_tool_calls", 6)
    monkeypatch.setattr(graph_module, "execute_read_tool", fake_execute)

    def on_start(tool_name, arguments):
        calls.append(tool_name)
        return len(calls)

    result = graph_module.agent_graph.invoke(
        {
            "message": "分析这个任务的风险",
            "context": {"task_id": "TASK-A"},
            "step_count": 0,
            "tool_call_count": 0,
            "db": object(),
            "user": SimpleNamespace(role="recruiter"),
            "on_tool_start": on_start,
            "on_tool_complete": lambda invocation_id, result, duration_ms: None,
            "react_decider": decider,
        }
    )
    assert result["mode"] == "react"
    assert len(calls) == 2
    assert counter["value"] == 2


def test_react_stops_at_tool_budget(monkeypatch) -> None:
    def decider(message, context, observations, *, remaining_steps, remaining_tool_calls):
        return ReactDecision(
            action="call_tool",
            tool_name="get_rankings",
            arguments={"task_id": "TASK-A"},
        )

    def fake_execute(db, user, tool_name, arguments):
        return _success(tool_name, {"task_id": "TASK-A", "unique": len(calls)})

    calls = []
    monkeypatch.setattr(settings, "agent_react_enabled", True)
    monkeypatch.setattr(settings, "llm_mode", "mock")
    monkeypatch.setattr(settings, "agent_react_max_steps", 4)
    monkeypatch.setattr(settings, "agent_react_max_tool_calls", 1)
    monkeypatch.setattr(graph_module, "execute_read_tool", fake_execute)

    def on_start(tool_name, arguments):
        calls.append(tool_name)
        return len(calls)

    result = graph_module.agent_graph.invoke(
        {
            "message": "分析这个任务的风险",
            "context": {"task_id": "TASK-A"},
            "step_count": 0,
            "tool_call_count": 0,
            "db": object(),
            "user": SimpleNamespace(role="recruiter"),
            "on_tool_start": on_start,
            "on_tool_complete": lambda invocation_id, result, duration_ms: None,
            "react_decider": decider,
        }
    )
    assert result["mode"] == "react"
    assert result["stop_reason"] == "tool_budget_exceeded"
    assert calls == ["get_rankings"]


def test_react_invalid_llm_json_falls_back_without_tool(monkeypatch) -> None:
    from app.agent import react_loop

    calls: list[str] = []

    class BadLLM:
        def complete_json(self, *, system_prompt: str, user_prompt: str) -> str:
            calls.append(system_prompt)
            return "not valid json"

    monkeypatch.setattr(settings, "agent_react_enabled", True)
    monkeypatch.setattr(settings, "llm_mode", "real")
    monkeypatch.setattr(settings, "agent_react_max_steps", 2)
    monkeypatch.setattr(settings, "agent_react_max_tool_calls", 2)
    monkeypatch.setattr(react_loop, "get_default_llm_client", lambda *args, **kwargs: BadLLM())
    monkeypatch.setattr(
        graph_module,
        "execute_read_tool",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("tool should not run")),
    )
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
    assert result["plan_status"] == "failed"
    assert result["stop_reason"] == "llm_decision_failed"
    assert len(calls) == 3
    assert "not valid json" not in result["answer"]

def test_react_refuses_certificate_claim_without_observed_evidence(monkeypatch) -> None:
    """SX-04：只观察到排名时，不能编造证书结论或虚假证据编号。"""

    from app.agent import react_loop

    def decider(message, context, observations, *, remaining_steps, remaining_tool_calls):
        if not observations:
            return ReactDecision(
                action="call_tool",
                tool_name="get_rankings",
                arguments={"task_id": "TASK-A", "limit": 10},
            )
        return ReactDecision(action="finish", finish_reason="done")

    def fake_execute(db, user, tool_name, arguments):
        assert tool_name == "get_rankings"
        return _success(
            tool_name,
            {
                "task_id": "TASK-A",
                "items": [{"candidate_code": "CAND-A", "total_score": 91}],
                "ranking_reasons": ["技能匹配"],
            },
        )

    def forbidden_llm(*args, **kwargs):
        raise AssertionError("观察里没有证据时，不允许调用模型补造结论")

    monkeypatch.setattr(settings, "agent_react_enabled", True)
    monkeypatch.setattr(settings, "llm_mode", "real")
    monkeypatch.setattr(settings, "agent_react_max_steps", 2)
    monkeypatch.setattr(settings, "agent_react_max_tool_calls", 2)
    monkeypatch.setattr(react_loop, "get_default_llm_client", forbidden_llm)
    monkeypatch.setattr(graph_module, "execute_read_tool", fake_execute)

    result = graph_module.agent_graph.invoke(
        {
            "message": "深入分析第一名是否具备该证书并给出证据",
            "context": {"task_id": "TASK-A"},
            "step_count": 0,
            "tool_call_count": 0,
            "db": object(),
            "user": SimpleNamespace(role="recruiter"),
            "on_tool_start": lambda tool_name, arguments: 1,
            "on_tool_complete": lambda invocation_id, result, duration_ms: None,
            "react_decider": decider,
        }
    )
    assert result["mode"] == "react"
    assert result["evidence_ids"] == []
    assert "未提供可核验的证书或证据信息" in result["answer"]
    assert "不能据此判断" in result["answer"]
    assert "不会生成虚假证据编号" in result["answer"]

def test_react_evidence_trace_matches_tool_observations(monkeypatch) -> None:
    """RA-01：两步分析保留各步骤自己的证据，不混用不同工具或候选人证据。"""

    def decider(message, context, observations, *, remaining_steps, remaining_tool_calls):
        if not observations:
            return ReactDecision(
                action="call_tool",
                tool_name="get_rankings",
                arguments={"task_id": "TASK-A", "limit": 2},
            )
        if not any(item.tool_name == "compare_candidates" for item in observations):
            return ReactDecision(
                action="call_tool",
                tool_name="compare_candidates",
                arguments={"task_id": "TASK-A", "candidate_codes": ["CAND-A", "CAND-B"]},
            )
        return ReactDecision(action="finish", finish_reason="done")

    def fake_execute(db, user, tool_name, arguments):
        if tool_name == "get_rankings":
            return ToolResult(
                success=True,
                status=ToolStatus.SUCCESS,
                data={
                    "task_id": "TASK-A",
                    "items": [
                        {"candidate_code": "CAND-A", "score": 90},
                        {"candidate_code": "CAND-B", "score": 80},
                    ],
                },
                message="排名：CAND-A 第一，CAND-B 第二。",
                evidence_ids=["EVID-1"],
            )
        if tool_name == "compare_candidates":
            return ToolResult(
                success=True,
                status=ToolStatus.SUCCESS,
                data={
                    "task_id": "TASK-A",
                    "items": [
                        {"candidate_code": "CAND-A", "score": 90},
                        {"candidate_code": "CAND-B", "score": 80},
                    ],
                },
                message="比较：CAND-A 技能更强，CAND-B 项目经验较少。",
                evidence_ids=["EVID-2", "EVID-3"],
            )
        raise AssertionError(f"unexpected tool {tool_name}")

    result, calls = _invoke(
        monkeypatch,
        message="分析这个任务前两名的优劣并说明依据",
        fake_execute=fake_execute,
        react_decider=decider,
    )
    assert result["mode"] == "react"
    assert result["plan_status"] == "completed"
    assert calls == ["get_rankings", "compare_candidates"]
    assert result["plan"]["steps"][0]["evidence_ids"] == ["EVID-1"]
    assert result["plan"]["steps"][1]["evidence_ids"] == ["EVID-2", "EVID-3"]
    assert result["evidence_ids"] == ["EVID-1", "EVID-2", "EVID-3"]
    assert "CAND-A" in result["answer"] and "CAND-B" in result["answer"]


def test_react_different_arguments_same_data_stops_no_progress(monkeypatch) -> None:
    """RA-06：不同参数返回完全相同数据时以 no_progress 停止，不启动第三次调用。"""

    decider_calls = {"value": 0}

    def decider(message, context, observations, *, remaining_steps, remaining_tool_calls):
        decider_calls["value"] += 1
        task_id = "TASK-A" if decider_calls["value"] == 1 else "TASK-B"
        return ReactDecision(
            action="call_tool",
            tool_name="get_rankings",
            arguments={"task_id": task_id},
        )

    def fake_execute(db, user, tool_name, arguments):
        return _success(
            tool_name,
            {"task_id": "TASK-A", "items": [{"candidate_code": "CAND-A", "score": 90}]},
        )

    result, calls = _invoke(
        monkeypatch,
        message="分析这个任务整体表现",
        fake_execute=fake_execute,
        react_decider=decider,
    )
    assert result["mode"] == "react"
    assert result["stop_reason"] == "no_progress"
    assert calls == ["get_rankings", "get_rankings"]
    assert decider_calls["value"] == 2