"""Agent 计划契约与统一错误安全边界测试。"""

from __future__ import annotations

import pytest
from pydantic import ValidationError
from sqlalchemy.exc import OperationalError

from app.agent.error_boundary import error_info_from_exception, user_message_for_error_code
from app.schemas.agent_plan import (
    AgentErrorInfo,
    AgentMode,
    AgentPlan,
    AgentPlanStep,
    PlanStatus,
    PlanStepStatus,
)
from app.schemas.contracts import AgentIntent, AgentMessageResponse


def test_agent_plan_contract_serializes_steps_and_statuses() -> None:
    plan = AgentPlan(
        plan_id="PLAN-001",
        original_message="查询任务并比较前两名",
        steps=[
            AgentPlanStep(
                step_id="s1",
                intent="query_rankings",
                tool_name="get_rankings",
                arguments={"task_id": "TASK-DEMO-001"},
            )
        ],
    )
    payload = plan.model_dump(mode="json")
    assert payload["mode"] == AgentMode.PLAN.value
    assert payload["status"] == PlanStatus.PENDING.value
    assert payload["steps"][0]["status"] == PlanStepStatus.PENDING.value
    assert payload["steps"][0]["depends_on"] == []
    assert payload["steps"][0]["requires_confirmation"] is False


def test_agent_plan_rejects_unknown_fields() -> None:
    with pytest.raises(ValidationError):
        AgentPlan(
            plan_id="PLAN-002",
            original_message="test",
            unexpected_field=True,
        )


def test_agent_message_response_keeps_single_mode_default() -> None:
    response = AgentMessageResponse(
        thread_id="THREAD-001",
        intent=AgentIntent.UNKNOWN,
        answer="无法处理",
    )
    assert response.mode == AgentMode.SINGLE
    assert response.plan is None
    assert response.plan_status is None
    assert response.trace_id is None


def test_error_boundary_maps_transient_errors_without_exposing_raw_text() -> None:
    exc = TimeoutError("connect timeout to internal host /app/secret")
    info = error_info_from_exception(exc, step_id="s1", trace_id="trace-001")
    assert info.error_code == "transient_error"
    assert info.retryable is True
    assert info.step_id == "s1"
    assert info.trace_id == "trace-001"
    assert "internal host" not in info.user_message
    assert "/app/secret" not in info.user_message


def test_error_boundary_maps_database_operational_error_as_transient() -> None:
    exc = OperationalError("SELECT secret FROM users", {}, Exception("connection lost"))
    info = error_info_from_exception(exc)
    assert info.error_code == "transient_error"
    assert info.retryable is True
    assert "SELECT" not in info.user_message


def test_error_boundary_hides_invalid_argument_details() -> None:
    exc = ValueError("bad column secret_token")
    info = error_info_from_exception(exc, step_id="s2")
    assert info.error_code == "invalid_arguments"
    assert info.retryable is False
    assert "bad column" not in info.user_message
    assert "secret_token" not in info.user_message
    assert "参数" in info.user_message


def test_error_boundary_maps_unknown_internal_exception_safely() -> None:
    exc = RuntimeError("Traceback (most recent call last): OperationalError /app/secret")
    info = error_info_from_exception(exc)
    assert info.error_code == "internal_error"
    assert info.retryable is False
    assert "Traceback" not in info.user_message
    assert "OperationalError" not in info.user_message
    assert "没有修改任何数据" in info.user_message


def test_error_info_known_codes_are_user_readable() -> None:
    info: AgentErrorInfo = error_info_from_exception(TimeoutError("timeout"))
    assert info.error_code == "transient_error"
    assert user_message_for_error_code("permission_denied") == "当前账号没有权限执行该操作。"
    assert "没有修改任何数据" in user_message_for_error_code("internal_error")
