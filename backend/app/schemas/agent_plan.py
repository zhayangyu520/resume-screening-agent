"""Agent 计划、步骤状态和安全错误共享契约。"""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class AgentModel(BaseModel):
    """Agent 计划契约基类：禁止未声明字段进入计划对象。"""

    model_config = ConfigDict(extra="forbid", from_attributes=True)


class AgentMode(StrEnum):
    """Agent 当前执行模式。"""

    SINGLE = "single"
    PLAN = "plan"
    REACT = "react"


class PlanStatus(StrEnum):
    """整个计划的生命周期状态。"""

    PENDING = "pending"
    RUNNING = "running"
    WAITING_CONFIRMATION = "waiting_confirmation"
    COMPLETED = "completed"
    PARTIAL = "partial"
    FAILED = "failed"
    CANCELLED = "cancelled"


class PlanStepStatus(StrEnum):
    """单个计划步骤的执行状态。"""

    PENDING = "pending"
    RUNNING = "running"
    SUCCESS = "success"
    FAILED = "failed"
    SKIPPED = "skipped"
    WAITING_CONFIRMATION = "waiting_confirmation"


class AgentPlanStep(AgentModel):
    """计划中的一个结构化工具步骤。"""

    step_id: str
    intent: str
    tool_name: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    depends_on: list[str] = Field(default_factory=list)
    bindings: dict[str, str] = Field(default_factory=dict)
    requires_confirmation: bool = False
    status: PlanStepStatus = PlanStepStatus.PENDING
    error_code: str | None = None
    result_summary: str | None = None
    evidence_ids: list[str] = Field(default_factory=list)
    duration_ms: int | None = Field(default=None, ge=0)
    retry_count: int = Field(default=0, ge=0, le=2)


class AgentPlan(AgentModel):
    """一次多意图或复杂任务的执行计划。"""

    plan_id: str
    mode: AgentMode = AgentMode.PLAN
    original_message: str
    steps: list[AgentPlanStep] = Field(default_factory=list)
    status: PlanStatus = PlanStatus.PENDING
    stop_reason: str | None = None
    evidence_ids: list[str] = Field(default_factory=list)


class AgentErrorInfo(AgentModel):
    """面向调用方的安全错误信息，不包含原始堆栈或内部异常文本。"""

    error_code: str
    user_message: str
    retryable: bool = False
    step_id: str | None = None
    trace_id: str | None = None
