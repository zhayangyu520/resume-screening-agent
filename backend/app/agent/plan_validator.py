"""计划校验器：工具白名单、权限、依赖、循环和步骤预算检查。"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from app.agent.tools import TOOLS_BY_NAME
from app.schemas.agent_plan import AgentPlan


@dataclass(frozen=True)
class PlanValidationResult:
    """计划校验结果。"""

    ok: bool
    reason: str | None = None
    error_code: str | None = None


def _role_value(user: Any) -> str | None:
    role = getattr(user, "role", None)
    return getattr(role, "value", role)


def _argument_signature(arguments: dict[str, Any]) -> str:
    """生成与键顺序无关的参数签名，用于识别完全相同的重复读取步骤。"""

    return json.dumps(
        arguments,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )


def _is_missing_argument(value: Any) -> bool:
    if value is None or value == "" or value == [] or value == {}:
        return True
    if isinstance(value, str) and value.startswith("$steps."):
        return False
    if isinstance(value, list):
        return any(_is_missing_argument(item) for item in value)
    return False


def _has_dependency_cycle(plan: AgentPlan) -> bool:
    graph = {step.step_id: list(step.depends_on) for step in plan.steps}
    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(node: str) -> bool:
        if node in visiting:
            return True
        if node in visited:
            return False
        visiting.add(node)
        for dependency in graph.get(node, []):
            if visit(dependency):
                return True
        visiting.remove(node)
        visited.add(node)
        return False

    return any(visit(node) for node in graph)


def validate_plan(
    plan: AgentPlan,
    *,
    user: Any = None,
    max_steps: int = 3,
    allow_confirmable_writes: bool = False,
) -> PlanValidationResult:
    """校验计划；默认只允许只读工具，开启后可允许末尾单个确认写步骤。"""

    if not plan.steps:
        return PlanValidationResult(False, "计划没有可执行步骤", "invalid_arguments")
    if len(plan.steps) > max_steps:
        return PlanValidationResult(False, "计划步骤超过上限", "budget_exceeded")

    step_ids = {step.step_id for step in plan.steps}
    if len(step_ids) != len(plan.steps):
        return PlanValidationResult(False, "计划步骤编号重复", "invalid_arguments")
    if _has_dependency_cycle(plan):
        return PlanValidationResult(False, "计划存在循环依赖", "invalid_arguments")

    write_indices: list[int] = []
    seen_reads: dict[tuple[str, str], str] = {}
    for index, step in enumerate(plan.steps):
        if any(dep not in step_ids for dep in step.depends_on):
            return PlanValidationResult(False, "计划依赖了不存在的步骤", "invalid_arguments")
        tool = TOOLS_BY_NAME.get(step.tool_name)
        if tool is None:
            return PlanValidationResult(False, f"未知工具：{step.tool_name}", "invalid_arguments")
        if not tool.read_only:
            if not allow_confirmable_writes or not step.requires_confirmation:
                return PlanValidationResult(False, "只读计划不允许写工具", "invalid_arguments")
            write_indices.append(index)
        if step.tool_name == "get_audit_log" and _role_value(user) not in {"reviewer", "admin"}:
            return PlanValidationResult(False, "当前角色无权查询审计日志", "permission_denied")
        required = tool.input_schema.get("required") or []
        missing = [
            field for field in required if _is_missing_argument(step.arguments.get(field))
        ]
        if missing:
            return PlanValidationResult(
                False, f"缺少必要参数：{', '.join(missing)}", "invalid_arguments"
            )
        if tool.read_only:
            signature = (step.tool_name, _argument_signature(step.arguments))
            previous_step_id = seen_reads.get(signature)
            if previous_step_id is not None:
                return PlanValidationResult(
                    False,
                    (
                        f"计划包含重复读取步骤：{previous_step_id} 与 {step.step_id} "
                        f"均调用 {step.tool_name}"
                    ),
                    "duplicate_step",
                )
            seen_reads[signature] = step.step_id
    if len(write_indices) > 1:
        return PlanValidationResult(False, "计划最多允许一个写步骤", "invalid_arguments")
    if write_indices and write_indices[0] != len(plan.steps) - 1:
        return PlanValidationResult(False, "写步骤必须位于计划末尾", "invalid_arguments")
    return PlanValidationResult(True)
