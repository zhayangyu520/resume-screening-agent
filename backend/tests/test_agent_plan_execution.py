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
) -> tuple[dict, list[str]]:
    monkeypatch.setattr(settings, "agent_multi_intent_plan_enabled", True)
    monkeypatch.setattr(settings, "agent_plan_max_steps", 3)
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
