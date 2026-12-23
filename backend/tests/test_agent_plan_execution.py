"""只读多意图计划执行测试。"""

from __future__ import annotations

from types import SimpleNamespace

from app.agent import graph as graph_module
from app.core.config import settings
from app.schemas.contracts import ToolResult, ToolStatus


def _tool_success(tool_name: str, data: dict | None = None) -> ToolResult:
    return ToolResult(
        success=True,
        status=ToolStatus.SUCCESS,
        data=data or {},
        message=f"{tool_name} ok",
    )


def _invoke(
    monkeypatch,
    *,
    message: str,
    context: dict,
    fake_execute,
    user_role: str = "recruiter",
    allow_plan_writes: bool = False,
) -> tuple[dict, list[str]]:
    monkeypatch.setattr(settings, "agent_multi_intent_plan_enabled", True)
    monkeypatch.setattr(settings, "agent_plan_max_steps", 3)
    monkeypatch.setattr(settings, "agent_plan_writes_enabled", allow_plan_writes)
    monkeypatch.setattr(graph_module, "execute_read_tool", fake_execute)
    calls: list[str] = []

    def on_start(tool_name: str, arguments: dict) -> int:
        calls.append(tool_name)
        return len(calls)

    def on_complete(invocation_id: int, result: ToolResult, duration_ms: int) -> None:
        return None

    result = graph_module.agent_graph.invoke(
        {
            "message": message,
            "context": context,
            "step_count": 0,
            "tool_call_count": 0,
            "db": object(),
            "user": SimpleNamespace(role=user_role),
            "on_tool_start": on_start,
            "on_tool_complete": on_complete,
        }
    )
    return result, calls


def test_multi_intent_read_only_plan_executes_two_steps(monkeypatch) -> None:
    def fake_execute(db, user, tool_name, arguments):
        if tool_name == "get_task_status":
            return _tool_success(
                tool_name,
                {"task_id": "TASK-A", "status": "completed", "progress": 1.0},
            )
        if tool_name == "get_rankings":
            return _tool_success(tool_name, {"task_id": "TASK-A", "items": []})
        raise AssertionError(f"unexpected tool {tool_name}")

    result, calls = _invoke(
        monkeypatch,
        message="查看任务状态并查看排名",
        context={"task_id": "TASK-A"},
        fake_execute=fake_execute,
    )
    assert result["mode"] == "plan"
    assert result["plan_status"] == "completed"
    assert len(result["plan"]["steps"]) == 2
    assert calls == ["get_task_status", "get_rankings"]
    assert "只读计划完成" in result["answer"]


def test_ranking_result_is_bound_to_compare_step(monkeypatch) -> None:
    seen_compare_arguments: dict = {}

    def fake_execute(db, user, tool_name, arguments):
        if tool_name == "get_rankings":
            return _tool_success(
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
            seen_compare_arguments.update(arguments)
            return _tool_success(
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
        message="查看排名并比较前两名",
        context={"task_id": "TASK-A"},
        fake_execute=fake_execute,
    )
    assert result["mode"] == "plan"
    assert result["plan_status"] == "completed"
    assert calls == ["get_rankings", "compare_candidates"]
    assert seen_compare_arguments["candidate_codes"] == ["CAND-A", "CAND-B"]


def test_multi_intent_plan_rejects_write_intent(monkeypatch) -> None:
    def fake_execute(db, user, tool_name, arguments):
        raise AssertionError("写意图混合请求不应执行只读或写工具")

    result, calls = _invoke(
        monkeypatch,
        message="查看任务状态并为第一名生成面试题",
        context={"task_id": "TASK-A"},
        fake_execute=fake_execute,
    )
    assert result["mode"] == "single"
    assert result["tool_name"] is None
    assert calls == []
    assert "多个操作" in result["answer"] or "澄清" in result["answer"]


def test_multi_intent_plan_is_disabled_by_default(monkeypatch) -> None:
    monkeypatch.setattr(settings, "agent_multi_intent_plan_enabled", False)
    calls: list[str] = []

    def fake_execute(db, user, tool_name, arguments):
        calls.append(tool_name)
        return _tool_success(tool_name)

    monkeypatch.setattr(graph_module, "execute_read_tool", fake_execute)
    result = graph_module.agent_graph.invoke(
        {
            "message": "查看任务状态并查看排名",
            "context": {"task_id": "TASK-A"},
            "step_count": 0,
            "tool_call_count": 0,
            "db": object(),
            "user": SimpleNamespace(role="recruiter"),
            "on_tool_start": lambda tool_name, arguments: 1,
            "on_tool_complete": lambda invocation_id, result, duration_ms: None,
        }
    )
    assert result["mode"] == "single"
    assert result["tool_name"] == "get_task_status"
    assert calls == ["get_task_status"]

def test_ranking_result_binds_second_candidate_to_explain(monkeypatch) -> None:
    seen_explain_arguments: dict = {}

    def fake_execute(db, user, tool_name, arguments):
        if tool_name == "get_rankings":
            return _tool_success(
                tool_name,
                {
                    "task_id": "TASK-A",
                    "items": [
                        {"candidate_code": "CAND-A"},
                        {"candidate_code": "CAND-B"},
                        {"candidate_code": "CAND-C"},
                    ],
                },
            )
        if tool_name == "explain_candidate":
            seen_explain_arguments.update(arguments)
            return _tool_success(tool_name, {"result": {"candidate_code": "CAND-B"}})
        raise AssertionError(f"unexpected tool {tool_name}")

    result, calls = _invoke(
        monkeypatch,
        message="查看排名并解释第二名",
        context={"task_id": "TASK-A"},
        fake_execute=fake_execute,
    )
    assert result["mode"] == "plan"
    assert result["plan_status"] == "completed"
    assert calls == ["get_rankings", "explain_candidate"]
    assert seen_explain_arguments["candidate_code"] == "CAND-B"
    explain_step = result["plan"]["steps"][1]
    assert explain_step["depends_on"] == [result["plan"]["steps"][0]["step_id"]]
    assert explain_step["bindings"]["candidate_code"].endswith("items[1].candidate_code")


def test_dependency_failure_skips_compare_step(monkeypatch) -> None:
    calls: list[str] = []

    def fake_execute(db, user, tool_name, arguments):
        calls.append(tool_name)
        return ToolResult(
            success=False,
            status=ToolStatus.FAILED,
            error_code="invalid_arguments",
            message="排名查询失败，但当前未修改任何数据。",
        )

    result, _ = _invoke(
        monkeypatch,
        message="查看排名并比较前两名",
        context={"task_id": "TASK-A"},
        fake_execute=fake_execute,
    )
    assert result["mode"] == "plan"
    assert result["plan_status"] == "failed"
    assert calls == ["get_rankings"]
    statuses = [step["status"] for step in result["plan"]["steps"]]
    assert statuses == ["failed", "skipped"]
    assert result["plan"]["stop_reason"] == "invalid_arguments"


def test_plan_validator_rejects_write_tool_and_cycle() -> None:
    from app.agent.plan_validator import validate_plan
    from app.schemas.agent_plan import AgentPlan, AgentPlanStep

    write_plan = AgentPlan(
        plan_id="PLAN-WRITE",
        original_message="写操作",
        steps=[
            AgentPlanStep(
                step_id="s1",
                intent="generate_interview_questions",
                tool_name="generate_interview_questions",
                arguments={"result_id": "RESULT-1"},
                requires_confirmation=True,
            )
        ],
    )
    write_result = validate_plan(write_plan)
    assert write_result.ok is False
    assert write_result.error_code == "invalid_arguments"

    cycle_plan = AgentPlan(
        plan_id="PLAN-CYCLE",
        original_message="循环",
        steps=[
            AgentPlanStep(
                step_id="s1",
                intent="get_task_status",
                tool_name="get_task_status",
                arguments={"task_id": "TASK-A"},
                depends_on=["s2"],
            ),
            AgentPlanStep(
                step_id="s2",
                intent="query_rankings",
                tool_name="get_rankings",
                arguments={"task_id": "TASK-A"},
                depends_on=["s1"],
            ),
        ],
    )
    cycle_result = validate_plan(cycle_plan)
    assert cycle_result.ok is False
    assert cycle_result.error_code == "invalid_arguments"

def test_plan_pauses_before_write_step_and_binds_result(monkeypatch) -> None:
    calls: list[str] = []

    def fake_execute(db, user, tool_name, arguments):
        calls.append(tool_name)
        if tool_name == "get_rankings":
            return _tool_success(
                tool_name,
                {
                    "task_id": "TASK-A",
                    "items": [
                        {"candidate_code": "CAND-A", "result_id": "RESULT-1"},
                        {"candidate_code": "CAND-B", "result_id": "RESULT-2"},
                    ],
                },
            )
        raise AssertionError(f"写工具不应在确认前执行：{tool_name}")

    result, _ = _invoke(
        monkeypatch,
        message="查看排名并为第一名生成面试题",
        context={"task_id": "TASK-A"},
        fake_execute=fake_execute,
        allow_plan_writes=True,
    )
    assert result["mode"] == "plan"
    assert result["plan_status"] == "waiting_confirmation"
    assert result["requires_confirmation"] is True
    assert result["tool_name"] == "generate_interview_questions"
    assert result["arguments"]["result_id"] == "RESULT-1"
    assert calls == ["get_rankings"]
    statuses = [step["status"] for step in result["plan"]["steps"]]
    assert statuses == ["success", "waiting_confirmation"]
    assert result["plan"]["steps"][1]["arguments"]["result_id"] == "RESULT-1"
    assert result["plan"]["steps"][1]["requires_confirmation"] is True


def test_plan_validator_allows_single_last_confirmed_write() -> None:
    from app.agent.plan_validator import validate_plan
    from app.schemas.agent_plan import AgentPlan, AgentPlanStep

    plan = AgentPlan(
        plan_id="PLAN-WRITE-OK",
        original_message="查排名后生成面试题",
        steps=[
            AgentPlanStep(
                step_id="s1",
                intent="query_rankings",
                tool_name="get_rankings",
                arguments={"task_id": "TASK-A"},
            ),
            AgentPlanStep(
                step_id="s2",
                intent="generate_interview_questions",
                tool_name="generate_interview_questions",
                arguments={"result_id": "$steps.s1.items[0].result_id"},
                depends_on=["s1"],
                requires_confirmation=True,
            ),
        ],
    )
    result = validate_plan(plan, allow_confirmable_writes=True)
    assert result.ok is True
    assert validate_plan(plan).ok is False
