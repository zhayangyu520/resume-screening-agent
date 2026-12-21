"""Agent 工具可靠性测试：瞬态重试、永久失败、预算保护和回调轨迹。"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from sqlalchemy.exc import OperationalError

from app.agent import graph as graph_module
from app.agent.tool_resilience import classify_tool_exception
from app.core.config import settings
from app.schemas.contracts import ToolResult, ToolStatus


def _success_result() -> ToolResult:
    return ToolResult(
        success=True,
        status=ToolStatus.SUCCESS,
        data={"items": [{"job_id": "JOB-001", "title": "Java 后端"}]},
        message="找到 1 个岗位。",
    )


def _transient_failure() -> ToolResult:
    return ToolResult(
        success=False,
        status=ToolStatus.FAILED,
        message="业务存储暂时不可用。",
        error_code="transient_error",
    )


@pytest.fixture(autouse=True)
def _fast_retry(monkeypatch):
    monkeypatch.setattr(settings, "agent_read_tool_retry_backoff_ms", 0)
    monkeypatch.setattr(settings, "agent_read_tool_max_retries", 1)


def _invoke(
    monkeypatch,
    fake_execute,
    *,
    message: str = "搜索 Java 岗位",
    initial_tool_call_count: int = 0,
    user_role: str = "recruiter",
) -> tuple[dict, list[str], list[ToolResult], int]:
    monkeypatch.setattr(graph_module, "execute_read_tool", fake_execute)
    calls: list[str] = []
    completes: list[ToolResult] = []

    def on_start(tool_name: str, arguments: dict) -> int:
        return len(calls) + 1

    def on_complete(invocation_id: int, result: ToolResult, duration_ms: int) -> None:
        completes.append(result)

    result = graph_module.agent_graph.invoke(
        {
            "message": message,
            "context": {},
            "step_count": 0,
            "tool_call_count": initial_tool_call_count,
            "db": object(),
            "user": SimpleNamespace(role=user_role),
            "on_tool_start": on_start,
            "on_tool_complete": on_complete,
        }
    )
    return result, calls, completes, len(calls)


def test_transient_exception_retries_once_and_records_two_attempts(monkeypatch) -> None:
    """只读工具首次超时后自动重试一次，并保留失败与成功两段轨迹。"""

    attempts: list[int] = []

    def fake_execute(db, user, tool_name, arguments):
        attempts.append(1)
        if len(attempts) == 1:
            raise TimeoutError("模拟超时")
        return _success_result()

    result, _, completes, _ = _invoke(monkeypatch, fake_execute)
    assert result["tool_result"]["success"] is True
    assert result["tool_result"]["retry_count"] == 1
    assert result["tool_call_count"] == 2
    assert len(completes) == 2
    assert completes[0].status == ToolStatus.FAILED
    assert completes[0].error_code == "transient_error"
    assert completes[1].status == ToolStatus.SUCCESS
    assert completes[1].retry_count == 1
    assert "自动重试 1 次后恢复" in result["answer"]


def test_transient_result_failure_retries_once(monkeypatch) -> None:
    """执行器返回 transient_error 结果时同样进入重试，而不是直接终止。"""

    attempts: list[int] = []

    def fake_execute(db, user, tool_name, arguments):
        attempts.append(1)
        if len(attempts) == 1:
            return _transient_failure()
        return _success_result()

    result, _, completes, _ = _invoke(monkeypatch, fake_execute)
    assert result["tool_result"]["success"] is True
    assert result["tool_result"]["retry_count"] == 1
    assert len(completes) == 2
    assert completes[0].error_code == "transient_error"
    assert completes[1].success is True


def test_transient_exception_exhausts_retry_and_returns_safe_message(monkeypatch) -> None:
    """连续瞬态失败只重试一次，最终明确提示失败和安全无副作用。"""

    def fake_execute(db, user, tool_name, arguments):
        raise TimeoutError("连续超时")

    result, _, completes, _ = _invoke(monkeypatch, fake_execute)
    payload = result["tool_result"]
    assert payload["success"] is False
    assert payload["error_code"] == "transient_error"
    assert payload["retry_count"] == 1
    assert result["tool_call_count"] == 2
    assert "自动重试 1 次仍未成功" in result["answer"]
    assert "未修改任何数据" in result["answer"]
    assert len(completes) == 2


def test_permanent_value_error_does_not_retry(monkeypatch) -> None:
    """参数语法错误不自动重试，直接返回 invalid_arguments。"""

    calls = 0

    def fake_execute(db, user, tool_name, arguments):
        nonlocal calls
        calls += 1
        raise ValueError("bad column")

    result, _, completes, _ = _invoke(monkeypatch, fake_execute)
    assert calls == 1
    assert result["tool_call_count"] == 1
    assert result["tool_result"]["error_code"] == "invalid_arguments"
    assert result["tool_result"]["retry_count"] == 0
    assert "工具参数无效" in result["answer"]
    assert "未修改任何数据" in result["answer"]
    assert len(completes) == 1


def test_internal_error_fails_safely_without_retry(monkeypatch) -> None:
    """未知内部异常不重试，返回稳定错误码和可读提示。"""

    calls = 0

    def fake_execute(db, user, tool_name, arguments):
        nonlocal calls
        calls += 1
        raise RuntimeError("unexpected")

    result, _, _, _ = _invoke(monkeypatch, fake_execute)
    assert calls == 1
    assert result["tool_result"]["error_code"] == "internal_error"
    assert result["tool_result"]["retry_count"] == 0
    assert "工具执行失败" in result["answer"]
    assert "未修改任何数据" in result["answer"]


def test_write_tool_never_retries_and_keeps_confirmation(monkeypatch) -> None:
    """写操作在确认前不会进入执行器，因此不可能自动重试。"""

    def fake_execute(db, user, tool_name, arguments):
        raise AssertionError("写工具不应进入只读执行器")

    result, _, completes, _ = _invoke(monkeypatch, fake_execute, message="帮我筛选这批简历")
    assert result["requires_confirmation"] is True
    assert result["tool_result"]["status"] == "waiting_confirmation"
    assert result["tool_result"]["retry_count"] == 0
    assert result["tool_call_count"] == 0
    assert len(completes) == 1


def test_tool_budget_blocks_retry_and_returns_budget_error(monkeypatch) -> None:
    """只剩一次工具调用预算时，首次瞬态失败后不再发起第二次调用。"""

    calls = 0

    def fake_execute(db, user, tool_name, arguments):
        nonlocal calls
        calls += 1
        raise TimeoutError("超时")

    result, _, completes, _ = _invoke(
        monkeypatch,
        fake_execute,
        initial_tool_call_count=11,
    )
    assert calls == 1
    assert result["tool_call_count"] == 12
    assert result["tool_result"]["error_code"] == "budget_exceeded"
    assert result["tool_result"]["retry_count"] == 0
    assert "上限" in result["answer"]
    assert "未修改任何数据" in result["answer"]
    assert len(completes) == 1


def test_disabled_retry_setting_returns_failure_without_second_attempt(monkeypatch) -> None:
    """策略配置为 0 次重试时，瞬态异常只执行一次。"""

    monkeypatch.setattr(settings, "agent_read_tool_max_retries", 0)
    calls = 0

    def fake_execute(db, user, tool_name, arguments):
        nonlocal calls
        calls += 1
        raise TimeoutError("超时")

    result, _, _, _ = _invoke(monkeypatch, fake_execute)
    assert calls == 1
    assert result["tool_result"]["retry_count"] == 0
    assert "当前未自动重试" in result["answer"]


def test_permission_validation_has_stable_error_code_and_no_retry(monkeypatch) -> None:
    """权限校验在工具执行前失败，不调用执行器也不重试。"""

    calls = 0

    def fake_execute(db, user, tool_name, arguments):
        nonlocal calls
        calls += 1
        return _success_result()

    result, _, completes, _ = _invoke(
        monkeypatch,
        fake_execute,
        message="查看操作日志",
        user_role="recruiter",
    )
    assert calls == 0
    assert result["tool_result"]["error_code"] == "permission_denied"
    assert result["tool_result"]["retry_count"] == 0
    assert "无权" in result["answer"]
    assert len(completes) == 1


def test_database_operational_error_is_classified_as_transient() -> None:
    """SQLAlchemy OperationalError 必须映射为可重试瞬态错误。"""

    failure = classify_tool_exception(
        OperationalError("SELECT 1", {}, Exception("connection lost"))
    )
    assert failure.error_code == "transient_error"
    assert failure.retryable is True