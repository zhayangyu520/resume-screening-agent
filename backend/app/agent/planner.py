"""只读多意图计划生成器：把已识别的多个只读意图转换为受控计划。"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any
from uuid import uuid4

from app.schemas.agent_plan import AgentPlan, AgentPlanStep
from app.schemas.contracts import AgentIntent

READ_ONLY_INTENT_TOOLS: dict[AgentIntent, str] = {
    AgentIntent.SEARCH_JOBS: "search_jobs",
    AgentIntent.GET_JOB: "get_job",
    AgentIntent.GET_TASK_STATUS: "get_task_status",
    AgentIntent.QUERY_RANKINGS: "get_rankings",
    AgentIntent.GET_CANDIDATE_DETAIL: "get_candidate_detail",
    AgentIntent.EXPLAIN_CANDIDATE: "explain_candidate",
    AgentIntent.COMPARE_CANDIDATES: "compare_candidates",
    AgentIntent.GET_AUDIT_LOG: "get_audit_log",
}

WRITE_INTENTS: frozenset[AgentIntent] = frozenset(
    {
        AgentIntent.START_SCREENING,
        AgentIntent.RESOLVE_UNKNOWN,
        AgentIntent.MANUAL_REORDER,
        AgentIntent.GENERATE_INTERVIEW_QUESTIONS,
        AgentIntent.GENERATE_COMMENT_DRAFT,
    }
)

_INTENT_ORDER: dict[AgentIntent, int] = {
    AgentIntent.GET_TASK_STATUS: 10,
    AgentIntent.QUERY_RANKINGS: 20,
    AgentIntent.GET_CANDIDATE_DETAIL: 30,
    AgentIntent.COMPARE_CANDIDATES: 40,
    AgentIntent.EXPLAIN_CANDIDATE: 50,
    AgentIntent.SEARCH_JOBS: 60,
    AgentIntent.GET_JOB: 70,
    AgentIntent.GET_AUDIT_LOG: 80,
}


def parse_intents(values: Iterable[str]) -> list[AgentIntent]:
    """把字符串意图转换为 AgentIntent，并保持去重顺序。"""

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
    """只有全部为只读意图且至少有 2 个不同意图时才生成只读计划。"""

    values = list(intents)
    return len(values) >= 2 and all(intent in READ_ONLY_INTENT_TOOLS for intent in values)


def build_read_only_plan(
    message: str,
    context: dict[str, Any],
    detected_intents: Iterable[AgentIntent],
    argument_extractor: Callable[[str], dict[str, Any]],
    *,
    max_steps: int = 3,
) -> AgentPlan | None:
    """根据已识别只读意图生成顺序计划，并为后续步骤补充结构化绑定。"""

    intents = list(dict.fromkeys(detected_intents))
    if not can_build_read_only_plan(intents) or len(intents) > max_steps:
        return None
    ordered = sorted(intents, key=lambda intent: _INTENT_ORDER.get(intent, 99))
    steps: list[AgentPlanStep] = []
    rank_step_id: str | None = None

    for index, intent in enumerate(ordered, start=1):
        tool_name = READ_ONLY_INTENT_TOOLS[intent]
        arguments = dict(argument_extractor(tool_name) or {})
        depends_on: list[str] = []
        bindings: dict[str, str] = {}

        if tool_name == "compare_candidates" and rank_step_id:
            first_ref = f"$steps.{rank_step_id}.items[0].candidate_code"
            second_ref = f"$steps.{rank_step_id}.items[1].candidate_code"
            arguments.setdefault("candidate_codes", [first_ref, second_ref])
            bindings = {"candidate_codes[0]": first_ref, "candidate_codes[1]": second_ref}
            depends_on = [rank_step_id]
        if tool_name == "explain_candidate" and rank_step_id:
            if not arguments.get("candidate_code") and not arguments.get("result_id"):
                target_index = 1 if "第二" in message else 0
                target_ref = f"$steps.{rank_step_id}.items[{target_index}].candidate_code"
                arguments["candidate_code"] = target_ref
                bindings = {"candidate_code": target_ref}
                depends_on = [rank_step_id]

        step_id = f"s{index}"
        steps.append(
            AgentPlanStep(
                step_id=step_id,
                intent=intent.value,
                tool_name=tool_name,
                arguments=arguments,
                depends_on=depends_on,
                bindings=bindings,
            )
        )
        if tool_name == "get_rankings":
            rank_step_id = step_id

    return AgentPlan(
        plan_id=f"PLAN-{uuid4().hex[:12].upper()}",
        original_message=message,
        steps=steps,
    )
