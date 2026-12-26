"""Agent 计划、步骤状态和安全错误共享契约。

职责：定义 single/plan/react 模式、计划/步骤状态、步骤依赖绑定和脱敏 AgentErrorInfo。
上游调用方：planner、plan_validator、graph、react_loop、agent_confirmations 和前端。
下游依赖：Pydantic BaseModel/ConfigDict/Field，StrEnum。
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class AgentModel(BaseModel):
    """Agent 计划契约基类。

    职责：统一 extra=forbid 和 from_attributes=True，禁止未知字段污染计划对象。
    上游调用方：计划/步骤/错误模型的父类。
    下游依赖：ConfigDict。
    """

    model_config = ConfigDict(extra="forbid", from_attributes=True)


class AgentMode(StrEnum):
    """Agent 当前执行模式枚举：single、plan、react。

    职责：标识单工具、Plan 和有限 ReAct 三种执行路径。
    上游调用方：graph、plan 响应、前端模式展示。
    下游依赖：StrEnum。
    """

    SINGLE = "single"
    PLAN = "plan"
    REACT = "react"


class PlanStatus(StrEnum):
    """计划整体生命周期状态枚举。

    职责：统一 pending/running/waiting_confirmation/completed/partial/failed/cancelled。
    上游调用方：graph、React、确认服务。
    下游依赖：StrEnum。
    """

    PENDING = "pending"
    RUNNING = "running"
    WAITING_CONFIRMATION = "waiting_confirmation"
    COMPLETED = "completed"
    PARTIAL = "partial"
    FAILED = "failed"
    CANCELLED = "cancelled"


class PlanStepStatus(StrEnum):
    """单个计划步骤执行状态枚举。

    职责：统一步骤 pending/running/success/failed/skipped/waiting_confirmation 状态。
    上游调用方：graph、React、事件轨迹。
    下游依赖：StrEnum。
    """

    PENDING = "pending"
    RUNNING = "running"
    SUCCESS = "success"
    FAILED = "failed"
    SKIPPED = "skipped"
    WAITING_CONFIRMATION = "waiting_confirmation"


class AgentPlanStep(AgentModel):
    """计划中的一个结构化工具步骤。

    职责：保存步骤 ID、意图、工具、参数、依赖、绑定、确认标记、状态、错误、摘要、证据和耗时。
    上游调用方：planner.build_plan、graph、React。
    下游依赖：AgentModel、PlanStepStatus、Field。
    """

    step_id: str
    intent: str
    tool_name: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    # 记录步骤依赖和动态参数绑定（如 $steps.s1.items[0]...），由执行器解析上游结果。
    depends_on: list[str] = Field(default_factory=list)
    bindings: dict[str, str] = Field(default_factory=dict)
    # 写步骤必须 requires_confirmation=true，执行器在真正执行前挂起等待人工确认。
    requires_confirmation: bool = False
    status: PlanStepStatus = PlanStepStatus.PENDING
    error_code: str | None = None
    result_summary: str | None = None
    evidence_ids: list[str] = Field(default_factory=list)
    duration_ms: int | None = Field(default=None, ge=0)
    # 只读工具最多自动重试 2 次，避免外部故障无限放大调用。
    retry_count: int = Field(default=0, ge=0, le=2)


class AgentPlan(AgentModel):
    """一次多意图或复杂任务的执行计划。

    职责：保存计划 ID、模式、原始消息、步骤列表、状态、停止原因和证据编号。
    上游调用方：planner、graph、confirmations、Agent 详情。
    下游依赖：AgentModel、AgentPlanStep、AgentMode、PlanStatus。
    """

    plan_id: str
    # mode 区分 plan 与 react；original_message 保留用户原始请求用于回答和审计。
    mode: AgentMode = AgentMode.PLAN
    original_message: str
    steps: list[AgentPlanStep] = Field(default_factory=list)
    # stop_reason 记录 failed/partial/waiting_confirmation 等停止或挂起原因。
    status: PlanStatus = PlanStatus.PENDING
    stop_reason: str | None = None
    evidence_ids: list[str] = Field(default_factory=list)


class AgentErrorInfo(AgentModel):
    """面向调用方的安全错误信息。

    职责：返回稳定 error_code、安全 user_message、retryable、step_id 和 trace_id；
    不包含堆栈或内部异常全文。
    上游调用方：error_boundary、graph 和 React 失败结果。
    下游依赖：AgentModel。
    """

    error_code: str
    user_message: str
    retryable: bool = False
    step_id: str | None = None
    # trace_id 让前端错误提示、后端日志和审计事件能关联到同一次请求。
    trace_id: str | None = None
