"""只读多意图计划生成器：把多个已识别意图编排为受控顺序计划。

职责：
- 把 AgentIntent 映射到高层业务工具；
- 判断多意图是否可组成计划，并限制步骤数和写操作数量；
- 按业务依赖排序步骤，为“第一名/第二名”等结果建立动态绑定；
- 写步骤只能位于末尾并标记 requires_confirmation=true。

上游调用方：graph 多意图 Plan 分支、Agent 计划测试和评测。
下游依赖：AgentIntent、AgentPlan/AgentPlanStep、工具映射和参数提取器。
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any
from uuid import uuid4

from app.schemas.agent_plan import AgentPlan, AgentPlanStep
from app.schemas.contracts import AgentIntent

# 意图到工具的固定映射是 Planner 的工具白名单，未知意图不会生成可执行步骤。
READ_ONLY_INTENT_TOOLS: dict[AgentIntent, str] = {
    AgentIntent.SEARCH_JOBS: "search_jobs",
    AgentIntent.GET_JOB: "get_job",
    AgentIntent.LIST_RECENT_TASKS: "list_recent_tasks",
    AgentIntent.GET_TASK_STATUS: "get_task_status",
    AgentIntent.QUERY_RANKINGS: "get_rankings",
    AgentIntent.GET_CANDIDATE_DETAIL: "get_candidate_detail",
    AgentIntent.EXPLAIN_CANDIDATE: "explain_candidate",
    AgentIntent.COMPARE_CANDIDATES: "compare_candidates",
    AgentIntent.GET_AUDIT_LOG: "get_audit_log",
}

CONFIRMABLE_WRITE_INTENT_TOOLS: dict[AgentIntent, str] = {
    AgentIntent.START_SCREENING: "start_screening",
    AgentIntent.RESOLVE_UNKNOWN: "resolve_unknown",
    AgentIntent.GENERATE_INTERVIEW_QUESTIONS: "generate_interview_questions",
    AgentIntent.GENERATE_COMMENT_DRAFT: "generate_comment_draft",
}

# 写意图集合用于标记 requires_confirmation，并限制计划最多出现一个写步骤。
WRITE_INTENTS: frozenset[AgentIntent] = frozenset(
    {
        AgentIntent.START_SCREENING,
        AgentIntent.RESOLVE_UNKNOWN,
        AgentIntent.MANUAL_REORDER,
        AgentIntent.GENERATE_INTERVIEW_QUESTIONS,
        AgentIntent.GENERATE_COMMENT_DRAFT,
    }
)

# 计划按业务依赖预排序：先查任务/排名，再查候选人，最后才允许发起写操作。
_INTENT_ORDER: dict[AgentIntent, int] = {
    AgentIntent.LIST_RECENT_TASKS: 5,
    AgentIntent.GET_TASK_STATUS: 10,
    AgentIntent.QUERY_RANKINGS: 20,
    AgentIntent.GET_CANDIDATE_DETAIL: 30,
    AgentIntent.COMPARE_CANDIDATES: 40,
    AgentIntent.EXPLAIN_CANDIDATE: 50,
    AgentIntent.SEARCH_JOBS: 60,
    AgentIntent.GET_JOB: 70,
    AgentIntent.GET_AUDIT_LOG: 80,
    AgentIntent.START_SCREENING: 90,
    AgentIntent.RESOLVE_UNKNOWN: 91,
    AgentIntent.GENERATE_INTERVIEW_QUESTIONS: 92,
    AgentIntent.GENERATE_COMMENT_DRAFT: 93,
}


def parse_intents(values: Iterable[str]) -> list[AgentIntent]:
    """把字符串列表转换为 AgentIntent 并保持顺序去重。

    参数：
    - values：原始意图字符串可迭代对象。

    返回：
    - list[AgentIntent]：忽略未知值后的合法去重意图。

    【被谁调用】：API 输入解析、测试和计划构建。
    【调用了谁】：AgentIntent、list 去重判断。
    """

    result: list[AgentIntent] = []
    for value in values:
        try:
            intent = AgentIntent(str(value))
        except ValueError:
            continue
        if intent not in result:
            result.append(intent)
    return result


def can_build_read_only_plan(intents: Iterable[AgentIntent]) -> bool:
    """判断意图集合是否可组成只读多步骤计划。

    参数：
    - intents：候选意图集合。

    返回：
    - bool：至少 2 个且全部属于只读工具映射时为 True。

    【被谁调用】：can_build_plan。
    【调用了谁】：READ_ONLY_INTENT_TOOLS。
    """

    values = list(intents)
    return len(values) >= 2 and all(intent in READ_ONLY_INTENT_TOOLS for intent in values)


def can_build_plan(
    intents: Iterable[AgentIntent], *, allow_confirmable_writes: bool = False
) -> bool:
    """判断意图集合能否组成受控计划。

    参数：
    - intents：候选意图集合；
    - allow_confirmable_writes：是否允许一个可确认的末尾写步骤。

    返回：
    - bool：步骤数、工具类型和写操作数量均满足约束时为 True。

    【被谁调用】：build_plan。
    【调用了谁】：can_build_read_only_plan、READ_ONLY_INTENT_TOOLS、CONFIRMABLE_WRITE_INTENT_TOOLS、WRITE_INTENTS。
    """

    values = list(intents)
    if len(values) < 2:
        return False
    if not allow_confirmable_writes:
        return can_build_read_only_plan(values)
    if any(
        intent not in READ_ONLY_INTENT_TOOLS and intent not in CONFIRMABLE_WRITE_INTENT_TOOLS
        for intent in values
    ):
        return False
    return sum(1 for intent in values if intent in WRITE_INTENTS) <= 1


def build_plan(
    message: str,
    context: dict[str, Any],
    detected_intents: Iterable[AgentIntent],
    argument_extractor: Callable[[str], dict[str, Any]],
    *,
    max_steps: int = 3,
    allow_confirmable_writes: bool = False,
) -> AgentPlan | None:
    """构建受控顺序计划并绑定排名结果的动态引用。

    参数：
    - message：原始用户消息，用于识别“第一/第二”等目标；
    - context：会话业务上下文；
    - detected_intents：已识别意图；
    - argument_extractor：按工具名提取基础参数的函数；
    - max_steps：最大计划步骤数；
    - allow_confirmable_writes：是否允许末尾单个写步骤。

    返回：
    - AgentPlan | None：满足约束时返回计划，否则 None。

    【被谁调用】：graph 多意图节点、build_read_only_plan。
    【调用了谁】：can_build_plan、_INTENT_ORDER、argument_extractor、AgentPlanStep、AgentPlan。
    """

    intents = list(dict.fromkeys(detected_intents))
    if not can_build_plan(intents, allow_confirmable_writes=allow_confirmable_writes):
        return None
    if len(intents) > max_steps:
        return None
    # 固定排序避免用户语序不同导致执行顺序变化；排序后的写意图自然落在末尾。
    ordered = sorted(intents, key=lambda intent: _INTENT_ORDER.get(intent, 99))
    steps: list[AgentPlanStep] = []
    rank_step_id: str | None = None

    for index, intent in enumerate(ordered, start=1):
        tool_name = READ_ONLY_INTENT_TOOLS.get(intent) or CONFIRMABLE_WRITE_INTENT_TOOLS[intent]
        arguments = dict(argument_extractor(tool_name) or {})
        depends_on: list[str] = []
        bindings: dict[str, str] = {}

        # 后续步骤引用排名输出的动态路径，绑定表达式在运行时由执行器解析。
        if tool_name == "compare_candidates" and rank_step_id:
            first_ref = f"$steps.{rank_step_id}.items[0].candidate_code"
            second_ref = f"$steps.{rank_step_id}.items[1].candidate_code"
            arguments.setdefault("candidate_codes", [first_ref, second_ref])
            bindings = {"candidate_codes[0]": first_ref, "candidate_codes[1]": second_ref}
            depends_on = [rank_step_id]
        if tool_name == "get_candidate_detail" and rank_step_id:
            if not arguments.get("candidate_code"):
                target_index = 1 if "第二" in message else 0
                target_ref = f"$steps.{rank_step_id}.items[{target_index}].candidate_code"
                arguments["candidate_code"] = target_ref
                bindings = {"candidate_code": target_ref}
                depends_on = [rank_step_id]
        if tool_name == "explain_candidate" and rank_step_id:
            if not arguments.get("candidate_code") and not arguments.get("result_id"):
                target_index = 1 if "第二" in message else 0
                target_ref = f"$steps.{rank_step_id}.items[{target_index}].candidate_code"
                arguments["candidate_code"] = target_ref
                bindings = {"candidate_code": target_ref}
                depends_on = [rank_step_id]
        if tool_name == "generate_interview_questions" and rank_step_id:
            mentions_rank = "第一" in message or "第二" in message
            if mentions_rank or not arguments.get("result_id"):
                target_index = 1 if "第二" in message else 0
                target_ref = f"$steps.{rank_step_id}.items[{target_index}].result_id"
                arguments["result_id"] = target_ref
                bindings = {"result_id": target_ref}
                depends_on = [rank_step_id]
        if tool_name == "generate_comment_draft" and rank_step_id:
            mentions_rank = "第一" in message or "第二" in message
            if mentions_rank or not arguments.get("result_id"):
                target_index = 1 if "第二" in message else 0
                result_ref = f"$steps.{rank_step_id}.items[{target_index}].result_id"
                candidate_ref = (
                    f"$steps.{rank_step_id}.items[{target_index}].candidate_code"
                )
                arguments["result_id"] = result_ref
                arguments["candidate_code"] = candidate_ref
                bindings = {
                    "result_id": result_ref,
                    "candidate_code": candidate_ref,
                }
                depends_on = [rank_step_id]

        # 步骤 ID 使用 s1/s2/... 作为计划内稳定引用，依赖和绑定都指向它。
        step_id = f"s{index}"
        is_write = intent in WRITE_INTENTS
        steps.append(
            AgentPlanStep(
                step_id=step_id,
                intent=intent.value,
                tool_name=tool_name,
                arguments=arguments,
                depends_on=depends_on,
                bindings=bindings,
                requires_confirmation=is_write,
            )
        )
        # 记录排名步骤 ID，供后续详情/解释/对比/写草稿步骤建立依赖。
        if tool_name == "get_rankings":
            rank_step_id = step_id

    return AgentPlan(
        plan_id=f"PLAN-{uuid4().hex[:12].upper()}",
        original_message=message,
        steps=steps,
    )


def build_read_only_plan(
    message: str,
    context: dict[str, Any],
    detected_intents: Iterable[AgentIntent],
    argument_extractor: Callable[[str], dict[str, Any]],
    *,
    max_steps: int = 3,
) -> AgentPlan | None:
    """兼容旧调用方的只读计划构建入口。

    参数：
    - message：原始消息；
    - context：业务上下文；
    - detected_intents：意图列表；
    - argument_extractor：参数提取器；
    - max_steps：最大步骤数。

    返回：
    - AgentPlan | None：只读计划或 None。

    【被谁调用】：旧版 graph/测试入口。
    【调用了谁】：build_plan(allow_confirmable_writes=False)。
    """

    return build_plan(
        message,
        context,
        detected_intents,
        argument_extractor,
        max_steps=max_steps,
        allow_confirmable_writes=False,
    )
