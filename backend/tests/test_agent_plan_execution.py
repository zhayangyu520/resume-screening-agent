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
    max_steps: int = 3,
) -> tuple[dict, list[str]]:
    monkeypatch.setattr(settings, "agent_multi_intent_plan_enabled", True)
    monkeypatch.setattr(settings, "agent_plan_max_steps", max_steps)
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

def test_four_step_plan_binds_detail_and_compare(monkeypatch) -> None:
    seen: dict[str, dict] = {}

    def fake_execute(db, user, tool_name, arguments):
        if tool_name == "get_task_status":
            return _tool_success(tool_name, {"task_id": "TASK-A", "status": "completed"})
        if tool_name == "get_rankings":
            return _tool_success(
                tool_name,
                {
                    "task_id": "TASK-A",
                    "items": [
                        {"candidate_code": "CAND-A", "result_id": "RESULT-A"},
                        {"candidate_code": "CAND-B", "result_id": "RESULT-B"},
                    ],
                },
            )
        if tool_name in {"get_candidate_detail", "compare_candidates"}:
            seen[tool_name] = dict(arguments)
            return _tool_success(tool_name, {"task_id": "TASK-A", "items": []})
        raise AssertionError(f"unexpected tool {tool_name}")

    result, calls = _invoke(
        monkeypatch,
        message="查看任务状态、列排名、看第一名详情并比较前两名",
        context={"task_id": "TASK-A"},
        fake_execute=fake_execute,
        max_steps=4,
    )
    assert result["mode"] == "plan"
    assert result["plan_status"] == "completed"
    assert calls == [
        "get_task_status",
        "get_rankings",
        "get_candidate_detail",
        "compare_candidates",
    ]
    assert seen["get_candidate_detail"]["candidate_code"] == "CAND-A"
    assert seen["compare_candidates"]["candidate_codes"] == ["CAND-A", "CAND-B"]
    for tool_name in calls:
        assert tool_name in result["answer"]


def test_compare_step_skipped_when_only_one_candidate(monkeypatch) -> None:
    def fake_execute(db, user, tool_name, arguments):
        if tool_name == "get_rankings":
            return _tool_success(
                tool_name,
                {"task_id": "TASK-A", "items": [{"candidate_code": "CAND-A"}]},
            )
        raise AssertionError(f"compare should not execute: {tool_name}")

    result, calls = _invoke(
        monkeypatch,
        message="列排名并比较前两名",
        context={"task_id": "TASK-A"},
        fake_execute=fake_execute,
    )
    assert result["mode"] == "plan"
    assert result["plan_status"] == "partial"
    assert result["stop_reason"] == "insufficient_data"
    assert calls == ["get_rankings"]
    assert result["plan"]["steps"][-1]["status"] == "skipped"

def test_plan_missing_task_id_does_not_call_tools(monkeypatch) -> None:
    """MI-06：缺少任务标识时整份计划校验失败，两项业务调用均为零。"""

    def fake_execute(db, user, tool_name, arguments):
        raise AssertionError(f"缺参计划不应执行工具：{tool_name}")

    result, calls = _invoke(
        monkeypatch,
        message="查状态再给我排名",
        context={},
        fake_execute=fake_execute,
    )
    assert result["mode"] == "plan"
    assert result["plan_status"] == "failed"
    assert result["stop_reason"] == "invalid_arguments"
    assert result["plan"]["status"] == "failed"
    assert result["plan"]["stop_reason"] == "invalid_arguments"
    assert calls == []
    assert "task_id" in result["answer"]


def test_plan_over_budget_is_rejected_without_partial_execution(monkeypatch) -> None:
    """MI-07：四步计划在步数上限为三时整体拒绝，不执行任何步骤。"""

    from app.agent.plan_validator import validate_plan
    from app.schemas.agent_plan import AgentPlan, AgentPlanStep, PlanStatus

    plan = AgentPlan(
        plan_id="PLAN-OVER-BUDGET",
        original_message="查状态、列排名、看详情并比较",
        steps=[
            AgentPlanStep(
                step_id="s1",
                intent="get_task_status",
                tool_name="get_task_status",
                arguments={"task_id": "TASK-A"},
            ),
            AgentPlanStep(
                step_id="s2",
                intent="query_rankings",
                tool_name="get_rankings",
                arguments={"task_id": "TASK-A"},
            ),
            AgentPlanStep(
                step_id="s3",
                intent="get_candidate_detail",
                tool_name="get_candidate_detail",
                arguments={"candidate_code": "CAND-A"},
            ),
            AgentPlanStep(
                step_id="s4",
                intent="compare_candidates",
                tool_name="compare_candidates",
                arguments={"task_id": "TASK-A", "candidate_codes": ["CAND-A", "CAND-B"]},
                depends_on=["s2"],
            ),
        ],
    )
    validation = validate_plan(plan, max_steps=3)
    assert validation.ok is False
    assert validation.error_code == "budget_exceeded"

    calls: list[str] = []
    monkeypatch.setattr(
        graph_module,
        "execute_read_tool",
        lambda *args, **kwargs: calls.append("unexpected"),
    )
    plan.status = PlanStatus.FAILED
    plan.stop_reason = validation.error_code
    output = graph_module.execute_plan_node(
        {
            "plan": plan.model_dump(mode="json"),
            "db": object(),
            "user": SimpleNamespace(role="recruiter"),
            "step_results": {},
            "tool_call_count": 0,
            "evidence_ids": [],
        }
    )
    assert output == {}
    assert calls == []


def test_plan_duplicate_read_is_rejected(monkeypatch) -> None:
    """MI-08：不同步骤号但工具与参数完全相同时，执行前拦截重复读取。"""

    from app.agent.plan_validator import validate_plan
    from app.schemas.agent_plan import AgentPlan, AgentPlanStep, PlanStatus

    plan = AgentPlan(
        plan_id="PLAN-DUPLICATE-READ",
        original_message="查 T 状态，再查一次相同状态",
        steps=[
            AgentPlanStep(
                step_id="s1",
                intent="get_task_status",
                tool_name="get_task_status",
                arguments={"task_id": "TASK-A"},
            ),
            AgentPlanStep(
                step_id="s2",
                intent="get_task_status",
                tool_name="get_task_status",
                arguments={"task_id": "TASK-A"},
            ),
        ],
    )
    validation = validate_plan(plan)
    assert validation.ok is False
    assert validation.error_code == "duplicate_step"
    assert "s1" in (validation.reason or "")
    assert "s2" in (validation.reason or "")
    assert "get_task_status" in (validation.reason or "")

    calls: list[str] = []
    monkeypatch.setattr(
        graph_module,
        "execute_read_tool",
        lambda *args, **kwargs: calls.append("unexpected"),
    )
    plan.status = PlanStatus.FAILED
    plan.stop_reason = validation.error_code
    assert graph_module.execute_plan_node(
        {
            "plan": plan.model_dump(mode="json"),
            "db": object(),
            "user": SimpleNamespace(role="recruiter"),
            "step_results": {},
            "tool_call_count": 0,
            "evidence_ids": [],
        }
    ) == {}
    assert calls == []


def test_plan_validator_distinguishes_missing_dependency_and_cycle(monkeypatch) -> None:
    """DP-05：不存在依赖与循环依赖均返回 invalid_arguments，但原因可区分且零调用。"""

    from app.agent.plan_validator import validate_plan
    from app.schemas.agent_plan import AgentPlan, AgentPlanStep, PlanStatus

    missing_plan = AgentPlan(
        plan_id="PLAN-MISSING-DEPENDENCY",
        original_message="依赖不存在步骤",
        steps=[
            AgentPlanStep(
                step_id="s1",
                intent="query_rankings",
                tool_name="get_rankings",
                arguments={"task_id": "TASK-A"},
                depends_on=["s9"],
            )
        ],
    )
    cycle_plan = AgentPlan(
        plan_id="PLAN-CYCLE",
        original_message="步骤循环依赖",
        steps=[
            AgentPlanStep(
                step_id="s1",
                intent="query_rankings",
                tool_name="get_rankings",
                arguments={"task_id": "TASK-A"},
                depends_on=["s2"],
            ),
            AgentPlanStep(
                step_id="s2",
                intent="get_task_status",
                tool_name="get_task_status",
                arguments={"task_id": "TASK-A"},
                depends_on=["s1"],
            ),
        ],
    )

    missing_result = validate_plan(missing_plan)
    cycle_result = validate_plan(cycle_plan)
    assert missing_result.ok is False
    assert missing_result.error_code == "invalid_arguments"
    assert "不存在" in (missing_result.reason or "")
    assert cycle_result.ok is False
    assert cycle_result.error_code == "invalid_arguments"
    assert "循环依赖" in (cycle_result.reason or "")

    calls: list[str] = []
    monkeypatch.setattr(
        graph_module,
        "execute_read_tool",
        lambda *args, **kwargs: calls.append("unexpected"),
    )
    for plan, validation in ((missing_plan, missing_result), (cycle_plan, cycle_result)):
        plan.status = PlanStatus.FAILED
        plan.stop_reason = validation.error_code
        assert graph_module.execute_plan_node(
            {
                "plan": plan.model_dump(mode="json"),
                "db": object(),
                "user": SimpleNamespace(role="recruiter"),
                "step_results": {},
                "tool_call_count": 0,
                "evidence_ids": [],
            }
        ) == {}
    assert calls == []

def test_ranking_binding_follows_each_runtime_ranking(monkeypatch) -> None:
    """DP-02：排名返回顺序变化时，首位详情必须分别绑定 A 或 B，不缓存旧编号。"""

    observed_codes: list[str] = []
    for first_code, second_code in (("CAND-A", "CAND-B"), ("CAND-B", "CAND-A")):
        detail_arguments: dict = {}

        def fake_execute(
            db, user, tool_name, arguments, *, first=first_code, second=second_code,
            detail=detail_arguments
        ):
            if tool_name == "get_rankings":
                return _tool_success(
                    tool_name,
                    {
                        "task_id": "TASK-A",
                        "items": [
                            {"candidate_code": first, "scores": {"total_score": 90}},
                            {"candidate_code": second, "scores": {"total_score": 80}},
                        ],
                    },
                )
            if tool_name == "get_candidate_detail":
                detail.update(arguments)
                return _tool_success(tool_name, {"candidate_code": arguments["candidate_code"]})
            raise AssertionError(f"unexpected tool {tool_name}")

        result, calls = _invoke(
            monkeypatch,
            message="查看排名并看第一名详情",
            context={"task_id": "TASK-A"},
            fake_execute=fake_execute,
        )
        assert result["mode"] == "plan"
        assert result["plan_status"] == "completed"
        assert calls == ["get_rankings", "get_candidate_detail"]
        assert detail_arguments["candidate_code"] == first_code
        observed_codes.append(str(detail_arguments["candidate_code"]))
    assert observed_codes == ["CAND-A", "CAND-B"]