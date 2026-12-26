"""计划校验器：检查工具白名单、权限、依赖、循环、重复读取和步骤预算。

职责：
- 在计划执行前拒绝空计划、超步数、重复步骤 ID 和循环依赖；
- 只允许白名单只读工具；开关开启时最多允许末尾一个确认写步骤；
- 检查 audit 工具角色、必需参数、重复只读调用和未知依赖；
- 返回稳定 error_code，供错误边界和前端轨迹展示。

上游调用方：graph 计划节点、executors、计划执行测试。
下游依赖：AgentPlan、tools.TOOLS_BY_NAME、用户角色。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from app.agent.tools import TOOLS_BY_NAME
from app.schemas.agent_plan import AgentPlan


@dataclass(frozen=True)
class PlanValidationResult:
    """计划校验结果。

    职责：隔离校验器与执行器，用 ok/reason/error_code 表达是否可执行。
    上游调用方：validate_plan 返回给 graph/executors。
    下游依赖：无，纯不可变数据对象。
    """

    ok: bool
    reason: str | None = None
    error_code: str | None = None


def _role_value(user: Any) -> str | None:
    """把用户对象或枚举转换为字符串角色值。

    参数：
    - user：当前用户对象，role 可为 UserRole 枚举或字符串。

    返回：
    - str | None：角色字符串；缺失时为 None。

    【被谁调用】：validate_plan 的 audit 权限检查。
    【调用了谁】：getattr、UserRole.value。
    """
    role = getattr(user, "role", None)
    return getattr(role, "value", role)


def _argument_signature(arguments: dict[str, Any]) -> str:
    """生成与字典键顺序无关的稳定参数签名，用于只读重复调用去重。

    参数：
    - arguments：步骤参数字典。

    返回：
    - str：排序后的紧凑 JSON 签名字符串。

    【被谁调用】：validate_plan。
    【调用了谁】：json.dumps(sort_keys=True, default=str)。
    """

    # sort_keys 保证同一组参数无论键顺序如何都得到同一签名，用于识别重复只读调用。
    return json.dumps(
        arguments,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )


def _is_missing_argument(value: Any) -> bool:
    """判断参数是否为空，同时允许 $steps 动态引用。

    参数：
    - value：参数值。

    返回：
    - bool：None、空串、空列表、空字典或列表内含缺失项时返回 True。

    【被谁调用】：validate_plan 的 required 参数检查。
    【调用了谁】：字符串/列表递归判断。
    """
    if value is None or value == "" or value == [] or value == {}:
        return True
    # 动态依赖引用尚未解析时不是“缺失参数”，执行器会在依赖步骤完成后绑定真实值。
    if isinstance(value, str) and value.startswith("$steps."):
        return False
    if isinstance(value, list):
        return any(_is_missing_argument(item) for item in value)
    return False


def _has_dependency_cycle(plan: AgentPlan) -> bool:
    """用深度优先遍历检测计划依赖图中的环。

    参数：
    - plan：待校验计划。

    返回：
    - bool：存在依赖环时返回 True。

    【被谁调用】：validate_plan。
    【调用了谁】：构建依赖图、嵌套 visit 函数。
    """
    graph = {step.step_id: list(step.depends_on) for step in plan.steps}
    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(node: str) -> bool:
        """DFS 访问单个步骤节点并检测回边。

        参数：
        - node：当前步骤 ID。

        返回：
        - bool：遇到 visiting 节点时表示存在环。

        【被谁调用】：_has_dependency_cycle 的深度优先遍历。
        【调用了谁】：递归 visit、graph.get。
        """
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
    """执行计划结构与安全约束的完整校验。

    参数：
    - plan：待执行 AgentPlan；
    - user：当前用户，用于 audit 工具权限检查；
    - max_steps：最大步骤数，默认 3；
    - allow_confirmable_writes：是否允许末尾一个确认写步骤。

    返回：
    - PlanValidationResult：ok=True 或带 reason/error_code 的拒绝结果。

    【被谁调用】：graph 计划执行前、计划执行测试。
    【调用了谁】：_has_dependency_cycle、TOOLS_BY_NAME、_role_value、
    _is_missing_argument、_argument_signature。
    """

    # 先检查结构预算，再检查工具/权限/参数；快速失败且返回稳定 error_code。
    if not plan.steps:
        return PlanValidationResult(False, "计划没有可执行步骤", "invalid_arguments")
    if len(plan.steps) > max_steps:
        return PlanValidationResult(False, "计划步骤超过上限", "budget_exceeded")

    step_ids = {step.step_id for step in plan.steps}
    # 步骤 ID 唯一是可绑定依赖和回放事件的前提。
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
        # 写工具必须同时满足：计划允许写、步骤标记确认、且最终最多一个写步骤位于末尾。
        if not tool.read_only:
            if not allow_confirmable_writes or not step.requires_confirmation:
                return PlanValidationResult(False, "只读计划不允许写工具", "invalid_arguments")
            write_indices.append(index)
        # 审计日志权限在计划层也检查一次，避免 Agent 绕过路由直接调用审计工具。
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
        # 相同的只读工具 + 相同参数只应执行一次，防止多意图拆解产生重复查询和预算浪费。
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
    # 写操作只能挂起在最后，确认后完成该步骤；不能让后续自动步骤在确认前继续执行。
    if write_indices and write_indices[0] != len(plan.steps) - 1:
        return PlanValidationResult(False, "写步骤必须位于计划末尾", "invalid_arguments")
    return PlanValidationResult(True)
