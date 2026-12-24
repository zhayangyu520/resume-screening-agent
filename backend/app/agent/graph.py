"""招聘 Copilot Agent 的 LangGraph：意图识别、参数抽取、权限校验、工具执行和回答组织。"""

from __future__ import annotations

import re
import time
from time import perf_counter
from typing import Any, TypedDict, cast

from langgraph.graph import END, START, StateGraph

from app.agent.executors import execute_read_tool
from app.agent.intent_router import (
    IntentDecision,
    build_default_llm_router,
    infer_intent_from_context,
    infer_intent_from_history,
    is_blocked_direct_write,
    route_with_llm,
    semantic_route,
    strip_negated_clauses,
)
from app.agent.plan_validator import validate_plan
from app.agent.planner import (
    WRITE_INTENTS,
    build_plan,
    can_build_plan,
    can_build_read_only_plan,
    parse_intents,
)
from app.agent.prompts.registry import get_active_prompt
from app.agent.react_loop import is_open_analysis_message, run_react_analysis
from app.agent.tool_resilience import (
    classify_tool_exception,
    is_retryable_result,
    validation_error_code,
)
from app.agent.tools import TOOLS_BY_NAME
from app.core.config import settings
from app.schemas.agent_plan import AgentMode, AgentPlan, PlanStatus, PlanStepStatus
from app.schemas.contracts import AgentIntent, ToolResult, ToolStatus

MAX_DECISION_STEPS = 8
MAX_TOOL_CALLS = 12

JOB_CODE_PATTERN = re.compile(r"JOB-[A-Za-z0-9-]+")
BATCH_CODE_PATTERN = re.compile(r"BATCH-[A-Za-z0-9-]+")
TASK_CODE_PATTERN = re.compile(r"TASK-[A-Za-z0-9-]+")
CANDIDATE_CODE_PATTERN = re.compile(r"CAND-[A-Za-z0-9-]+")
RESULT_CODE_PATTERN = re.compile(r"RESULT-\d+")


class AgentGraphState(TypedDict, total=False):
    """Agent 单轮请求状态；数据库会话和当前用户只在进程内传递，不进入响应。"""

    message: str
    context: dict[str, Any]
    intent: str
    tool_name: str | None
    arguments: dict[str, Any]
    validation_error: str | None
    tool_result: dict[str, Any] | None
    answer: str
    evidence_ids: list[str]
    requires_confirmation: bool
    step_count: int
    tool_call_count: int
    tool_duration_ms: int | None
    db: Any
    user: Any
    on_tool_start: Any
    on_tool_complete: Any
    on_plan_event: Any
    tool_invocation_id: int | None
    conversation_history: list[dict[str, Any]]
    llm_router: Any
    routing_source: str
    routing_score: float
    routing_latency_ms: float
    routing_prompt_tokens: int
    routing_completion_tokens: int
    routing_total_tokens: int
    routing_model_calls: int
    routing_prompt_version: str
    mode: str
    detected_intents: list[str]
    plan: dict[str, Any] | None
    plan_status: str
    plan_id: str | None
    step_id: str | None
    step_results: dict[str, Any]
    stop_reason: str | None
    plan_answer_lines: list[str]
    pending_plan_step: dict[str, Any] | None
    react_decider: Any


def _codes(pattern: re.Pattern[str], message: str) -> list[str]:
    """提取消息中的业务编码并保序去重。"""

    codes: list[str] = []
    for match in pattern.findall(message):
        code = match.upper()
        if code not in codes:
            codes.append(code)
    return codes


_CN_DIGITS = {
    "零": 0,
    "〇": 0,
    "一": 1,
    "二": 2,
    "两": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
}
_CN_COUNT_TOKEN = r"[0-9]+|[零〇一二两三四五六七八九十]+"
_JOB_KEYWORD_STOPWORDS = {"岗位", "职位", "工作", "岗位信息", "职位信息", "在招", "招聘"}


def _parse_count_token(token: str) -> int | None:
    """解析阿拉伯数字或 0~99 的中文数量词，例如“五”“十五”“二十五”。"""

    cleaned = token.strip()
    if cleaned.isdigit():
        return int(cleaned)
    if "十" in cleaned:
        left, right = cleaned.split("十", 1)
        if len(left) > 1 or len(right) > 1:
            return None
        tens = 1 if not left else _CN_DIGITS.get(left)
        ones = 0 if not right else _CN_DIGITS.get(right)
        if tens is None or ones is None:
            return None
        return tens * 10 + ones
    if len(cleaned) == 1:
        return _CN_DIGITS.get(cleaned)
    return None


def _extract_limit(message: str) -> int | None:
    """从“前五名 / 8 套 / 3 条 / limit=3”等表达中提取返回数量。"""

    patterns = (
        rf"前\s*({_CN_COUNT_TOKEN})",
        rf"({_CN_COUNT_TOKEN})\s*(?:名|位|个|条|道|题|套)",
        rf"limit\s*[=:]\s*({_CN_COUNT_TOKEN})",
    )
    for pattern in patterns:
        match = re.search(pattern, message, flags=re.IGNORECASE)
        if not match:
            continue
        parsed = _parse_count_token(match.group(1))
        if parsed is not None:
            return max(1, min(50, parsed))
    return None


def _clean_job_keyword(raw: str) -> str | None:
    """清理岗位搜索关键词前后的口语填充词，只保留业务关键词。"""

    value = re.sub(r"\s+", " ", raw.strip())
    for _ in range(3):
        next_value = re.sub(
            r"^(?:一下|一个|一些|有关|相关|关于|和|跟|与)\s*",
            "",
            value,
        ).strip()
        if next_value == value:
            break
        value = next_value
    for _ in range(4):
        next_value = re.sub(r"(?:相关|有关|的|类|方向|类型|方面)$", "", value).strip()
        if next_value == value:
            break
        value = next_value
    value = re.sub(r"\s+", " ", value).strip()
    if not value or value in _JOB_KEYWORD_STOPWORDS:
        return None
    return value[:40]


def _extract_keyword(message: str) -> str | None:
    """从“搜索 Java 岗位”等短语中提取并清理岗位搜索关键词。"""

    patterns = (
        r"(?:搜索|查找|查|找)(?:一下)?\s*([A-Za-z0-9\u4e00-\u9fff+#._ -]{1,40}?)(?:岗位|职位)",
        r"(?:岗位|职位)(?:搜索|查找)?[：:]\s*([^\s，。]{1,40})",
    )
    for pattern in patterns:
        match = re.search(pattern, message)
        if match:
            keyword = _clean_job_keyword(match.group(1))
            if keyword:
                return keyword
    return None


def _extract_rule_id(message: str) -> str | None:
    """从自然语言中提取待确认规则编号，保留原始大小写。"""

    explicit = re.search(
        r"(?:规则|条件|rule_id)\s*[:：]?\s*([A-Za-z0-9][A-Za-z0-9_-]{0,63})",
        message,
        flags=re.IGNORECASE,
    )
    if explicit:
        return explicit.group(1)
    for match in re.finditer(
        r"(?<![A-Za-z0-9-])[A-Za-z][A-Za-z0-9]*(?:-[A-Za-z0-9]+)+(?![A-Za-z0-9-])",
        message,
    ):
        token = match.group(0)
        if token.upper().startswith(("JOB-", "TASK-", "CAND-", "BATCH-", "RESULT-")):
            continue
        return token
    short_rule = re.search(r"(?<![A-Za-z0-9-])R\d+(?![A-Za-z0-9-])", message, flags=re.IGNORECASE)
    return short_rule.group(0) if short_rule else None


def _extract_decision(message: str) -> str | None:
    """从“满足/不满足”等短语提取 unknown 条件确认结论。"""

    lower = message.lower()
    if any(token in message for token in ("不满足", "不符合", "不通过", "未通过")):
        return "fail"
    if re.search(r"\bfail\b", lower):
        return "fail"
    if any(token in message for token in ("满足", "符合", "通过")):
        return "pass"
    if re.search(r"\bpass\b", lower):
        return "pass"
    return None


def _extract_reason(message: str) -> str | None:
    """提取“原因：/理由：/依据：”后的说明文本。"""

    match = re.search(
        r"(?:原因|理由|依据|reason)\s*[:：]\s*(.+)$",
        message,
        flags=re.IGNORECASE | re.S,
    )
    if not match:
        return None
    cleaned = match.group(1).strip()
    return cleaned[:1000] if cleaned else None


def _extract_comment_text(message: str) -> str | None:
    """提取用户明确提供的评语草稿正文，避免把整段对话当作评语。"""

    match = re.search(
        r"(?:评语|评语草稿|评语内容|draft_text)\s*[:：]\s*(.+)$",
        message,
        flags=re.IGNORECASE | re.S,
    )
    if not match:
        return None
    cleaned = match.group(1).strip()
    return cleaned[:1000] if cleaned else None


INTENT_TOOL_MAP: dict[AgentIntent, str | None] = {
    AgentIntent.SEARCH_JOBS: "search_jobs",
    AgentIntent.GET_JOB: "get_job",
    AgentIntent.GET_TASK_STATUS: "get_task_status",
    AgentIntent.QUERY_RANKINGS: "get_rankings",
    AgentIntent.GET_CANDIDATE_DETAIL: "get_candidate_detail",
    AgentIntent.EXPLAIN_CANDIDATE: "explain_candidate",
    AgentIntent.COMPARE_CANDIDATES: "compare_candidates",
    AgentIntent.START_SCREENING: "start_screening",
    AgentIntent.RESOLVE_UNKNOWN: "resolve_unknown",
    AgentIntent.MANUAL_REORDER: "manual_reorder",
    AgentIntent.GENERATE_INTERVIEW_QUESTIONS: "generate_interview_questions",
    AgentIntent.GENERATE_COMMENT_DRAFT: "generate_comment_draft",
    AgentIntent.GET_AUDIT_LOG: "get_audit_log",
    AgentIntent.UNKNOWN: None,
}

_CN_RANK_NUMBER = r"[0-9零〇一二两三四五六七八九十]+"


def _intent_scores(
    message: str,
    lower: str,
    context: dict[str, Any],
) -> dict[AgentIntent, int]:
    """按业务证据给各意图累计分数，避免规则顺序改变造成误判。"""

    scores: dict[AgentIntent, int] = {intent: 0 for intent in INTENT_TOOL_MAP}

    def add(intent: AgentIntent, points: int) -> None:
        scores[intent] += points

    upper = message.upper()
    has_job_word = "岗位" in message or "职位" in message
    has_job_code = bool(JOB_CODE_PATTERN.search(message))
    has_task_code = bool(TASK_CODE_PATTERN.search(message))
    has_candidate_code = bool(CANDIDATE_CODE_PATTERN.search(message))
    rule_id = _extract_rule_id(message)
    decision = _extract_decision(message)
    explain_markers = ("为什么", "解释", "原因", "依据", "没通过", "被淘汰")
    search_verbs = ("搜索", "查找", "找", "列出", "有哪些", "在招", "统计")
    write_content_intent = any(
        keyword in message for keyword in ("评语", "评价草稿", "评语草稿", "面试题", "面试问题")
    )

    # 写操作：以业务对象和明确动作词判断，不直接执行。
    if any(keyword in message for keyword in ("面试题", "面试问题")):
        add(AgentIntent.GENERATE_INTERVIEW_QUESTIONS, 14)
    if any(keyword in message for keyword in ("评语", "评价草稿", "评语草稿")):
        add(AgentIntent.GENERATE_COMMENT_DRAFT, 14)
    unknown_marker = any(
        keyword in lower
        for keyword in ("unknown", "待核验", "确认规则", "确认条件", "条件确认")
    )
    if decision and (unknown_marker or rule_id):
        add(AgentIntent.RESOLVE_UNKNOWN, 12)
    if any(
        keyword in message
        for keyword in ("调整顺序", "重新排序", "手动排序", "拖动排序", "排序调整")
    ):
        add(AgentIntent.MANUAL_REORDER, 12)
    if any(
        keyword in message
        for keyword in ("审计", "操作记录", "操作日志", "变更记录", "操作审计")
    ):
        add(AgentIntent.GET_AUDIT_LOG, 12)
    if any(keyword in message for keyword in ("对比", "比较", "做个对比", "PK")):
        add(AgentIntent.COMPARE_CANDIDATES, 12)
    if any(keyword in message for keyword in explain_markers):
        add(AgentIntent.EXPLAIN_CANDIDATE, 10)

    # 排名：识别“排名/前N/分数最高/从高到低”，岗位搜索里的前N不做排名。
    ranking_markers = (
        "排名", "排序结果", "候选人列表", "前几", "分数最高", "最高分", "从高到低", "按总分"
    )
    if any(keyword in message for keyword in ranking_markers):
        add(AgentIntent.QUERY_RANKINGS, 10)
    if re.search(rf"前\s*{_CN_RANK_NUMBER}", message):
        add(AgentIntent.QUERY_RANKINGS, 8)
    if has_job_word and any(keyword in message for keyword in search_verbs):
        scores[AgentIntent.QUERY_RANKINGS] -= 8

    # 候选人详情：候选人 + 信息/资料/详情；解释类优先不被详情覆盖。
    if not any(keyword in message for keyword in explain_markers) and any(
        keyword in message
        for keyword in ("候选人详情", "候选人信息", "查看候选人", "看看候选人", "当前候选人")
    ):
        add(AgentIntent.GET_CANDIDATE_DETAIL, 10)
    if "候选人" in message and any(keyword in message for keyword in ("资料", "信息", "详情")):
        if not any(keyword in message for keyword in explain_markers):
            add(AgentIntent.GET_CANDIDATE_DETAIL, 10)
    if has_candidate_code and any(
        keyword in message for keyword in ("资料", "信息", "详情", "看看", "查看", "评分")
    ):
        if not any(keyword in message for keyword in explain_markers):
            add(AgentIntent.GET_CANDIDATE_DETAIL, 8)
    if not any(keyword in message for keyword in explain_markers) and re.search(
        rf"(?:第\s*{_CN_RANK_NUMBER}\s*名|前\s*{_CN_RANK_NUMBER}\s*名).{{0,12}}(?:详情|信息|资料|简历)",
        message,
    ):
        add(AgentIntent.GET_CANDIDATE_DETAIL, 10)

    # 任务状态：明确任务编号或任务/进度/状态表达。
    task_markers = (
        "任务状态", "筛选进度", "任务进度", "跑完", "到哪一步", "处理完",
        "什么状态", "什么情况", "目前是什么状态", "现在是什么状态",
        "查状态", "看状态",
    )
    if any(keyword in message for keyword in task_markers):
        add(AgentIntent.GET_TASK_STATUS, 10)
    if has_task_code and any(
        keyword in message for keyword in ("状态", "进度", "到哪", "多久", "跑完", "处理完", "情况")
    ):
        add(AgentIntent.GET_TASK_STATUS, 10)
    if "任务" in message and any(
        keyword in message for keyword in ("进度", "状态", "情况", "怎么样", "如何", "跑")
    ):
        add(AgentIntent.GET_TASK_STATUS, 9)

    # 岗位详情：显式 JOB 编号、JD 要求、岗位介绍等；写正文中的“岗位要求”不抢评语意图。
    if not write_content_intent:
        if any(
            keyword in upper
            for keyword in ("JD详情", "JD 详情", "JD内容", "JD 内容", "JD信息", "JD 信息")
        ):
            add(AgentIntent.GET_JOB, 12)
        if any(
            keyword in message
            for keyword in ("岗位详情", "职位详情", "岗位介绍", "职位介绍", "岗位要求", "职位要求")
        ):
            add(AgentIntent.GET_JOB, 12)
        if has_job_code and (has_job_word or "JD" in upper or any(
            keyword in message for keyword in ("做什么", "要求", "介绍")
        )):
            add(AgentIntent.GET_JOB, 12)
        if context.get("job_id") and any(
            keyword in message
            for keyword in ("详情", "信息", "介绍", "要求", "做什么", "怎么样", "如何")
        ):
            add(AgentIntent.GET_JOB, 9)
        if re.search(r"(岗位|职位).{0,12}(做什么|要求|介绍|详情|信息|怎么样|如何)", message):
            add(AgentIntent.GET_JOB, 10)

    # 岗位搜索：有岗位关键词 + 搜索/列表动作。
    if has_job_word and any(keyword in message for keyword in search_verbs):
        add(AgentIntent.SEARCH_JOBS, 10)
    if any(
        keyword in message
        for keyword in ("岗位列表", "职位列表", "有哪些岗位", "有哪些在招", "在招职位")
    ):
        add(AgentIntent.SEARCH_JOBS, 12)
    if has_job_code and any(keyword in message for keyword in search_verbs):
        add(AgentIntent.SEARCH_JOBS, 10)
    if has_job_word and not context.get("job_id") and scores[AgentIntent.GET_JOB] < 8:
        add(AgentIntent.SEARCH_JOBS, 5)

    # 写操作 start_screening：筛一下/筛简历也应识别；但不要抢走筛选进度。
    if re.search(r"筛一下|筛简历|筛选", message):
        points = 4 if any(keyword in message for keyword in ("筛选进度", "筛选结果")) else 10
        add(AgentIntent.START_SCREENING, points)
    if re.search(r"(开始|发起|创建).{0,8}筛选", message):
        add(AgentIntent.START_SCREENING, 10)

    # 指代消解：只在明确“继续/刚才/然后呢”等追问语时使用上下文。
    if max(scores.values()) < 6:
        follow_up = any(
            keyword in message for keyword in ("继续", "刚才", "然后呢", "上一个", "下一步")
        )
        if follow_up:
            candidate_focus = "候选人" in message and context.get("candidate_code")
            task_focus = ("任务" in message or any(
                keyword in message for keyword in ("进度", "状态", "情况")
            )) and context.get("task_id")
            job_focus = ("岗位" in message or "职位" in message) and context.get("job_id")
            if candidate_focus:
                add(AgentIntent.GET_CANDIDATE_DETAIL, 8)
            elif task_focus:
                add(AgentIntent.GET_TASK_STATUS, 8)
            elif job_focus:
                add(AgentIntent.GET_JOB, 8)
            else:
                objects = [
                    key for key in ("task_id", "candidate_code", "job_id") if context.get(key)
                ]
                if len(objects) == 1:
                    if context.get("task_id"):
                        add(AgentIntent.GET_TASK_STATUS, 6)
                    elif context.get("candidate_code"):
                        add(AgentIntent.GET_CANDIDATE_DETAIL, 6)
                    elif context.get("job_id"):
                        add(AgentIntent.GET_JOB, 6)

    if max(scores.values()) < 6 and context.get("resolved_reference"):
        reference_kind = context.get("resolved_reference")
        if reference_kind == "task":
            add(AgentIntent.GET_TASK_STATUS, 6)
        elif reference_kind in {"candidate", "result"}:
            add(AgentIntent.GET_CANDIDATE_DETAIL, 6)
    return scores


def classify_intent(state: AgentGraphState) -> dict[str, Any]:
    """三层意图路由 + 否定清洗 + 多轮历史 + 混合意图保护。"""

    started = perf_counter()
    message = str(state.get("message") or "").strip()
    context = state.get("context") or {}
    conversation_history = state.get("conversation_history") or []
    rule_message = strip_negated_clauses(message)
    scores = _intent_scores(rule_message or message, (rule_message or message).lower(), context)
    best_intent = max(scores, key=lambda intent: scores[intent])
    best_score = scores[best_intent]
    strong_intents = sorted(
        (
            (score, intent)
            for intent, score in scores.items()
            if intent != AgentIntent.UNKNOWN and score >= 6
        ),
        reverse=True,
    )
    legacy_mixed_markers = ("先", "再", "然后", "同时", "顺便", "另外")
    plan_markers = (*legacy_mixed_markers, "并且", "并", "以及", "和", "与")
    legacy_mixed = (
        len(strong_intents) >= 2
        and strong_intents[0][0] - strong_intents[1][0] <= 2
        and any(marker in message for marker in legacy_mixed_markers)
    )
    plan_intents = parse_intents(intent.value for _, intent in strong_intents)
    plan_connected = len(plan_intents) >= 2 and any(marker in message for marker in plan_markers)
    has_write_intent = any(intent in WRITE_INTENTS for intent in plan_intents)
    plan_candidate = (
        settings.agent_multi_intent_plan_enabled
        and plan_connected
        and len(plan_intents) <= settings.agent_plan_max_steps
        and (
            can_build_read_only_plan(plan_intents)
            or (
                settings.agent_plan_writes_enabled
                and can_build_plan(plan_intents, allow_confirmable_writes=True)
            )
        )
    )
    write_intent_mixed = (
        settings.agent_multi_intent_plan_enabled
        and plan_connected
        and has_write_intent
        and not plan_candidate
    )
    react_mode = (
        settings.agent_react_enabled
        and not has_write_intent
        and is_open_analysis_message(message, context)
    )
    is_mixed = legacy_mixed or plan_candidate or write_intent_mixed
    plan_mode = False
    planned_intents: list[str] = []

    decision: IntentDecision | None = None
    is_generic_continuation = message.strip() in {
        "继续",
        "继续吧",
        "然后呢",
        "然后",
        "下一步",
        "接着",
    }
    if react_mode:
        decision = IntentDecision(intent=AgentIntent.UNKNOWN, source="react_candidate")
    elif is_mixed:
        decision = IntentDecision(intent=AgentIntent.UNKNOWN, source="mixed_intent")
        if plan_candidate:
            plan_mode = True
            planned_intents = [intent.value for intent in plan_intents]
    elif conversation_history and is_generic_continuation:
        decision = infer_intent_from_history(message, conversation_history, context)
    if decision is None:
        if best_score >= 6:
            decision = IntentDecision(
                intent=best_intent,
                source="rule",
                score=float(best_score),
                confidence=min(1.0, best_score / 12.0),
            )
        elif is_blocked_direct_write(message):
            decision = IntentDecision(intent=AgentIntent.UNKNOWN, source="guardrail")
        else:
            decision = infer_intent_from_context(message, context)
            if decision is None and conversation_history:
                decision = infer_intent_from_history(
                    message,
                    conversation_history,
                    context,
                )
            if decision is None and settings.agent_semantic_routing_enabled:
                decision = semantic_route(
                    rule_message or message,
                    threshold=settings.agent_semantic_threshold,
                    margin=settings.agent_semantic_margin,
                    unknown_threshold=settings.agent_semantic_unknown_threshold,
                )
            if decision is None and settings.agent_llm_routing_enabled:
                router = state.get("llm_router")
                if not callable(router):
                    router = build_default_llm_router(settings)
                if callable(router):
                    llm_context = dict(context)
                    if conversation_history:
                        llm_context["_conversation_history"] = conversation_history[-6:]
                    decision = route_with_llm(
                        router,
                        message,
                        llm_context,
                        confidence_threshold=settings.agent_llm_confidence_threshold,
                    )


    if decision is None:
        decision = IntentDecision(intent=AgentIntent.UNKNOWN, source="unknown")
    latency_ms = round((perf_counter() - started) * 1000, 4)
    active_router_prompt = get_active_prompt(
        "agent_router", settings.agent_router_prompt_version
    )
    return {
        "intent": decision.intent.value,
        "tool_name": INTENT_TOOL_MAP[decision.intent],
        "routing_source": decision.source,
        "routing_score": round(float(decision.score), 6),
        "routing_latency_ms": latency_ms,
        "routing_prompt_tokens": decision.prompt_tokens,
        "routing_completion_tokens": decision.completion_tokens,
        "routing_total_tokens": decision.total_tokens,
        "routing_model_calls": decision.model_calls,
        "routing_prompt_version": active_router_prompt.version,
        "mode": (
            AgentMode.REACT.value
            if react_mode
            else AgentMode.PLAN.value
            if plan_mode
            else AgentMode.SINGLE.value
        ),
        "detected_intents": planned_intents,
        "step_count": int(state.get("step_count") or 0) + 1,
    }


def extract_arguments(state: AgentGraphState) -> dict[str, Any]:
    """从当前消息和线程上下文中抽取工具参数。"""

    tool_name = state.get("tool_name")
    message = str(state.get("message") or "")
    context = state.get("context") or {}

    job_codes = _codes(JOB_CODE_PATTERN, message)
    task_codes = _codes(TASK_CODE_PATTERN, message)
    candidate_codes = _codes(CANDIDATE_CODE_PATTERN, message)
    result_codes = _codes(RESULT_CODE_PATTERN, message)
    context_result = str(context.get("result_id") or "").strip().upper() or None
    result_id = (result_codes[0] if result_codes else None) or context_result
    batch_codes = _codes(BATCH_CODE_PATTERN, message)

    job_id = (job_codes[0] if job_codes else None) or context.get("job_id")
    task_id = (task_codes[0] if task_codes else None) or context.get("task_id")
    candidate_code = (candidate_codes[0] if candidate_codes else None) or context.get(
        "candidate_code"
    )
    batch_code = (batch_codes[0] if batch_codes else None) or context.get("batch_code")
    job_version_no = context.get("job_version_no")
    if job_version_no is None:
        version_match = re.search(r"(?:v|第)\s*(\d+)\s*版?", message, flags=re.IGNORECASE)
        if version_match:
            job_version_no = int(version_match.group(1))
    weight_profile_id = context.get("weight_profile_id")

    arguments: dict[str, Any] = {}
    if tool_name == "search_jobs":
        limit = _extract_limit(message)
        keyword = _extract_keyword(message)
        if keyword:
            arguments["keyword"] = keyword
        if limit is not None:
            arguments["limit"] = min(limit, 20)
    elif tool_name == "get_job":
        if job_id:
            arguments["job_id"] = job_id
    elif tool_name in {"get_task_status", "get_rankings"}:
        if task_id:
            arguments["task_id"] = task_id
        if tool_name == "get_rankings":
            arguments["limit"] = _extract_limit(message) or 10
    elif tool_name in {"get_candidate_detail", "explain_candidate"}:
        if candidate_code:
            arguments["candidate_code"] = candidate_code
        if task_id:
            arguments["task_id"] = task_id
    elif tool_name == "compare_candidates":
        if candidate_codes:
            arguments["candidate_codes"] = candidate_codes[:5]
        if task_id:
            arguments["task_id"] = task_id
    elif tool_name == "get_audit_log":
        if task_id:
            arguments["task_id"] = task_id
        limit = _extract_limit(message)
        if limit is not None:
            arguments["page_size"] = min(limit, 50)
    elif tool_name == "start_screening":
        if job_id:
            arguments["job_code"] = job_id
        if batch_code:
            arguments["batch_code"] = str(batch_code).upper()
        if job_version_no is not None:
            arguments["job_version_no"] = int(job_version_no)
        if weight_profile_id:
            arguments["weight_profile_id"] = str(weight_profile_id)
    elif tool_name in {
        "resolve_unknown",
        "manual_reorder",
        "generate_interview_questions",
        "generate_comment_draft",
    }:
        if result_id:
            arguments["result_id"] = result_id
        if job_id:
            arguments["job_id"] = job_id
        if task_id:
            arguments["task_id"] = task_id
        if candidate_code:
            arguments["candidate_code"] = candidate_code
        if tool_name == "resolve_unknown":
            rule_id = _extract_rule_id(message)
            decision = _extract_decision(message)
            reason = _extract_reason(message)
            if rule_id:
                arguments["rule_id"] = rule_id
            if decision:
                arguments["decision"] = decision
            if reason:
                arguments["reason"] = reason
        elif tool_name == "generate_interview_questions":
            # “第一名/第二名”是对象引用，不是题目数量，先移除再解析数量。
            count_source = re.sub(r"第[一二三四五六七八九十\d]+名", "", message)
            count = _extract_limit(count_source) or 6
            arguments["mode"] = "generate_all"
            arguments["count"] = max(1, min(10, count))
        elif tool_name == "generate_comment_draft":
            draft_text = _extract_comment_text(message)
            if draft_text:
                arguments["draft_text"] = draft_text

    return {
        "arguments": arguments,
        "step_count": int(state.get("step_count") or 0) + 1,
    }


def validate_arguments(state: AgentGraphState) -> dict[str, Any]:
    """校验工具是否存在、必填参数、权限和循环预算。"""

    tool_name = state.get("tool_name")
    if not tool_name:
        return {"validation_error": None}

    tool = TOOLS_BY_NAME.get(tool_name)
    if tool is None:
        return {"validation_error": f"未知工具：{tool_name}"}

    step_count = int(state.get("step_count") or 0)
    if step_count > MAX_DECISION_STEPS:
        return {"validation_error": "Agent 决策步数超过上限，请缩小问题范围。"}

    tool_call_count = int(state.get("tool_call_count") or 0)
    if tool_call_count >= MAX_TOOL_CALLS:
        return {"validation_error": "单会话工具调用次数超过上限。"}

    arguments = state.get("arguments") or {}
    required = tool.input_schema.get("required") or []
    missing = [field for field in required if not arguments.get(field)]
    if missing:
        return {"validation_error": f"缺少必要参数：{', '.join(missing)}。"}

    if tool_name == "get_audit_log":
        user = state.get("user")
        role = getattr(user, "role", None)
        role_value = getattr(role, "value", role)
        if role_value not in {"reviewer", "admin"}:
            return {"validation_error": "当前角色无权查询审计日志。"}

    return {"validation_error": None}


def _exhausted_transient_message(retry_count: int) -> str:
    """生成瞬态故障最终失败提示，明确重试次数与无副作用。"""

    if retry_count > 0:
        return (
            f"工具执行遇到临时故障，已自动重试 {retry_count} 次仍未成功，"
            "请稍后重试；当前未修改任何数据。"
        )
    return "工具执行遇到临时故障，当前未自动重试，请稍后重试；当前未修改任何数据。"


def execute_tool(state: AgentGraphState) -> dict[str, Any]:
    """执行只读工具并按瞬态故障策略有限重试；写工具仍需人工确认。"""

    tool_name = state.get("tool_name")
    if not tool_name:
        return {}

    arguments = state.get("arguments") or {}
    task_id = str(arguments.get("task_id") or "") or None
    current_tool_call_count = int(state.get("tool_call_count") or 0)
    on_start = state.get("on_tool_start")
    on_complete = state.get("on_tool_complete")

    def start_attempt() -> int | None:
        if callable(on_start):
            return on_start(tool_name, arguments)
        return None

    def finish_attempt(
        invocation_id: int | None,
        result: ToolResult,
        duration_ms: int,
    ) -> None:
        if invocation_id is not None and callable(on_complete):
            on_complete(invocation_id, result, duration_ms)

    def build_response(
        result: ToolResult,
        duration_ms: int,
        invocation_id: int | None,
    ) -> dict[str, Any]:
        return {
            "tool_result": result.model_dump(mode="json"),
            "tool_call_count": current_tool_call_count,
            "tool_duration_ms": duration_ms,
            "tool_invocation_id": invocation_id,
        }

    validation_error = state.get("validation_error")
    if validation_error:
        result = ToolResult(
            success=False,
            task_id=task_id,
            status=ToolStatus.FAILED,
            error_code=validation_error_code(validation_error),
            message=validation_error,
        )
        invocation_id = start_attempt()
        finish_attempt(invocation_id, result, 0)
        return build_response(result, 0, invocation_id)

    tool = TOOLS_BY_NAME.get(tool_name)
    if tool is not None and not tool.read_only:
        result = ToolResult(
            success=False,
            task_id=task_id,
            status=ToolStatus.WAITING_CONFIRMATION,
            requires_human_confirmation=True,
            message="该操作属于写操作，需要人工明确确认后才会执行；当前没有修改任何数据。",
        )
        invocation_id = start_attempt()
        finish_attempt(invocation_id, result, 0)
        return build_response(result, 0, invocation_id)

    db = state.get("db")
    user = state.get("user")
    if db is None or user is None:
        result = ToolResult(
            success=False,
            task_id=task_id,
            status=ToolStatus.FAILED,
            error_code="internal_error",
            message="当前 Agent 未连接业务数据库，无法执行查询工具；当前未修改任何数据。",
        )
        invocation_id = start_attempt()
        finish_attempt(invocation_id, result, 0)
        return build_response(result, 0, invocation_id)

    max_retries = max(0, min(2, int(settings.agent_read_tool_max_retries)))
    backoff_ms = max(0, min(1000, int(settings.agent_read_tool_retry_backoff_ms)))
    backoff_seconds = backoff_ms / 1000.0
    retries_done = 0
    total_duration_ms = 0
    attempt_invocation_id: int | None = None
    attempt_result: ToolResult | None = None

    while True:
        current_tool_call_count += 1
        attempt_invocation_id = start_attempt()
        started = perf_counter()
        try:
            attempt_result = execute_read_tool(db, user, tool_name, arguments)
        except Exception as exc:
            failure = classify_tool_exception(exc)
            attempt_result = ToolResult(
                success=False,
                task_id=task_id,
                status=ToolStatus.FAILED,
                error_code=failure.error_code,
                message=failure.message,
            )
        duration_ms = int((perf_counter() - started) * 1000)
        total_duration_ms += duration_ms
        attempt_result = attempt_result.model_copy(update={"retry_count": retries_done})

        if not attempt_result.success and is_retryable_result(attempt_result):
            if retries_done >= max_retries:
                attempt_result = attempt_result.model_copy(
                    update={"message": _exhausted_transient_message(retries_done)}
                )
                finish_attempt(attempt_invocation_id, attempt_result, duration_ms)
                break
            if current_tool_call_count >= MAX_TOOL_CALLS:
                attempt_result = attempt_result.model_copy(
                    update={
                        "error_code": "budget_exceeded",
                        "message": (
                            "工具执行遇到临时故障，但单会话工具调用次数达到上限，"
                            "未继续自动重试；当前未修改任何数据。"
                        ),
                    }
                )
                finish_attempt(attempt_invocation_id, attempt_result, duration_ms)
                break
            finish_attempt(attempt_invocation_id, attempt_result, duration_ms)
            retries_done += 1
            rollback = getattr(db, "rollback", None)
            if callable(rollback):
                try:
                    rollback()
                except Exception:
                    pass
            if backoff_seconds > 0:
                time.sleep(backoff_seconds)
            continue

        if not attempt_result.success and "未修改任何数据" not in attempt_result.message:
            attempt_result = attempt_result.model_copy(
                update={"message": f"{attempt_result.message} 当前未修改任何数据。"}
            )
        finish_attempt(attempt_invocation_id, attempt_result, duration_ms)
        break

    if attempt_result is None:
        attempt_result = ToolResult(
            success=False,
            task_id=task_id,
            status=ToolStatus.FAILED,
            error_code="internal_error",
            message="工具执行未产生结果，已安全停止；当前未修改任何数据。",
        )
    return build_response(attempt_result, total_duration_ms, attempt_invocation_id)


def _format_number(value: Any, digits: int = 1) -> str:
    """格式化分数或进度，避免回答中出现 None。"""

    try:
        return f"{float(value):.{digits}f}"
    except (TypeError, ValueError):
        return "未知"


def _compose_success_answer(tool_name: str, result: ToolResult) -> str:
    """把结构化 ToolResult 转成可读的中文回答，不暴露完整敏感数据。"""

    data: dict[str, Any] = result.data if isinstance(result.data, dict) else {}
    if tool_name == "get_task_status":
        progress_value = data.get("progress")
        progress_text = (
            f"{float(progress_value) * 100:.0f}"
            if isinstance(progress_value, (int, float, str))
            else "未知"
        )
        return (
            f"任务 {data.get('task_id', '')} 当前状态为 {data.get('status', '未知')}，"
            f"进度 {progress_text}%。"
        )
    if tool_name == "get_rankings":
        items = data.get("items") or []
        if not items:
            return f"任务 {data.get('task_id', '')} 暂无筛选结果。"
        lines = []
        for index, item in enumerate(items[:5], start=1):
            scores = item.get("scores") or {}
            lines.append(
                f"{index}. {item.get('candidate_code', '未知候选人')}"
                f"（{_format_number(scores.get('total_score'))} 分，"
                f"{item.get('eligibility', '未知状态')}）"
            )
        return f"任务 {data.get('task_id', '')} 的结果：" + "；".join(lines) + "。"
    if tool_name in {"get_candidate_detail", "explain_candidate"}:
        raw_result = data.get("result")
        result_data: dict[str, Any] = raw_result if isinstance(raw_result, dict) else data
        code = result_data.get("candidate_code", "未知候选人")
        eligibility = result_data.get("eligibility", "未知状态")
        scores = result_data.get("scores") or {}
        total = _format_number(scores.get("total_score"))
        if tool_name == "explain_candidate":
            reasons = "；".join(result_data.get("ranking_reasons") or [])
            if reasons:
                return (
                    f"候选人 {code} 当前状态为 {eligibility}，总分 {total}。主要依据：{reasons}。"
                )
        return f"候选人 {code} 当前状态为 {eligibility}，总分 {total}。"
    if tool_name == "compare_candidates":
        items = data.get("items") or []
        lines = []
        for item in items[:5]:
            result_data = item.get("result") if isinstance(item.get("result"), dict) else item
            scores = result_data.get("scores") or {}
            lines.append(
                f"{result_data.get('candidate_code', '未知候选人')}"
                f"（{_format_number(scores.get('total_score'))} 分，"
                f"{result_data.get('eligibility', '未知状态')}）"
            )
        return "候选人对比结果：" + "；".join(lines) + "。"
    if tool_name == "search_jobs":
        items = data.get("items") or []
        if not items:
            return "当前没有找到匹配岗位。"
        return (
            "岗位列表："
            + "；".join(
                f"{item.get('job_id', '')}《{item.get('title', '')}》" for item in items[:5]
            )
            + "。"
        )
    if tool_name == "get_job":
        return (
            f"岗位 {data.get('job_id', '')}《{data.get('title', '')}》"
            f"当前最新版本为 v{data.get('latest_version', 0)}。"
        )
    if tool_name == "get_audit_log":
        items = data.get("items") or []
        actions = "、".join(str(item.get("action", "")) for item in items[:5])
        suffix = f"，最近动作：{actions}。" if actions else "。"
        return f"共查到 {data.get('total', 0)} 条审计记录{suffix}"
    return result.message


def _lookup_step_path(root: Any, path: str) -> Any:
    """按简单 JSON 路径读取步骤结果，例如 items[0].candidate_code。"""

    current = root
    for token in path.split("."):
        if not token:
            continue
        if "[" in token and token.endswith("]"):
            name, index_text = token[:-1].split("[", 1)
            if name:
                current = current.get(name) if isinstance(current, dict) else None
            if not isinstance(current, list):
                return None
            try:
                index = int(index_text)
            except ValueError:
                return None
            if index < 0 or index >= len(current):
                return None
            current = current[index]
        else:
            current = current.get(token) if isinstance(current, dict) else None
        if current is None:
            return None
    return current


def _has_unresolved_plan_value(value: Any) -> bool:
    """检查绑定路径是否未解析成功，避免把 None 或占位符传给工具。"""

    if value is None:
        return True
    if isinstance(value, str) and value.startswith("$steps."):
        return True
    if isinstance(value, list):
        return any(_has_unresolved_plan_value(item) for item in value)
    if isinstance(value, dict):
        return any(_has_unresolved_plan_value(item) for item in value.values())
    return False


def _resolve_plan_value(value: Any, step_results: dict[str, Any]) -> Any:
    """递归解析 $steps.s1.items[0].candidate_code 形式的计划参数。"""

    if isinstance(value, str) and value.startswith("$steps."):
        parts = value.split(".", 2)
        if len(parts) != 3:
            return value
        _, step_id, path = parts
        return _lookup_step_path(step_results.get(step_id), path)
    if isinstance(value, list):
        return [_resolve_plan_value(item, step_results) for item in value]
    if isinstance(value, dict):
        return {key: _resolve_plan_value(item, step_results) for key, item in value.items()}
    return value



def _emit_plan_event(state: AgentGraphState, event_type: str, payload: dict[str, Any]) -> None:
    """调用服务层事件回调；图单元测试没有回调时保持无副作用。"""

    callback = state.get("on_plan_event")
    if callable(callback):
        callback(event_type, payload)


def build_plan_node(state: AgentGraphState) -> dict[str, Any]:
    """把多意图识别结果转换为只读计划并进行校验。"""

    message = str(state.get("message") or "")
    context = state.get("context") or {}
    ambiguous_task_codes = [
        str(code) for code in (context.get("ambiguous_task_codes") or []) if str(code).strip()
    ]
    if ambiguous_task_codes:
        options = "、".join(ambiguous_task_codes[:5])
        return {
            "plan": None,
            "plan_status": PlanStatus.FAILED.value,
            "stop_reason": "ambiguous_reference",
            "answer": f"检测到多个可选任务（{options}），请明确选择任务编号后再查询。",
        }
    intents = parse_intents(state.get("detected_intents") or [])

    def extract_for_tool(tool_name: str) -> dict[str, Any]:
        args_state = cast(
            AgentGraphState,
            {
                **state,
                "tool_name": tool_name,
                "step_count": 0,
                "arguments": {},
            },
        )
        result = extract_arguments(args_state)
        return result.get("arguments") or {}

    plan = build_plan(
        message,
        context,
        intents,
        extract_for_tool,
        max_steps=settings.agent_plan_max_steps,
        allow_confirmable_writes=settings.agent_plan_writes_enabled,
    )
    if plan is None:
        return {
            "plan": None,
            "plan_status": PlanStatus.FAILED.value,
            "stop_reason": "plan_unavailable",
            "answer": "当前无法自动拆解该多步请求，请明确每一步操作。",
        }
    validation = validate_plan(
        plan,
        user=state.get("user"),
        max_steps=settings.agent_plan_max_steps,
        allow_confirmable_writes=settings.agent_plan_writes_enabled,
    )
    if not validation.ok:
        plan.status = PlanStatus.FAILED
        plan.stop_reason = validation.error_code
        return {
            "plan": plan.model_dump(mode="json"),
            "plan_status": plan.status.value,
            "stop_reason": validation.error_code,
            "answer": validation.reason or "计划校验失败。",
        }
    plan.status = PlanStatus.RUNNING
    plan_payload = plan.model_dump(mode="json")
    _emit_plan_event(
        state,
        "plan_created",
        {
            "plan_id": plan.plan_id,
            "mode": AgentMode.PLAN.value,
            "steps": [
                {
                    "step_id": step.step_id,
                    "tool_name": step.tool_name,
                    "depends_on": step.depends_on,
                    "requires_confirmation": step.requires_confirmation,
                }
                for step in plan.steps
            ],
        },
    )
    return {"plan": plan_payload, "plan_status": plan.status.value}


def execute_plan_node(state: AgentGraphState) -> dict[str, Any]:
    """串行执行只读计划步骤，保存步骤结果和安全回答摘要。"""

    raw_plan = state.get("plan")
    if not isinstance(raw_plan, dict):
        return {}
    plan = AgentPlan.model_validate(raw_plan)
    if plan.status == PlanStatus.FAILED:
        return {}
    step_results = dict(state.get("step_results") or {})
    tool_call_count = int(state.get("tool_call_count") or 0)
    evidence_ids = list(state.get("evidence_ids") or [])
    answer_lines: list[str] = []
    stop_reason: str | None = None

    for index, step in enumerate(plan.steps, start=1):
        if step.status in {PlanStepStatus.SKIPPED, PlanStepStatus.SUCCESS}:
            continue
        resolved_arguments = _resolve_plan_value(step.arguments, step_results)
        step.arguments = resolved_arguments
        step.status = PlanStepStatus.RUNNING
        _emit_plan_event(
            state,
            "plan_step_started",
            {
                "plan_id": plan.plan_id,
                "step_id": step.step_id,
                "tool_name": step.tool_name,
                "status": "running",
            },
        )
        if _has_unresolved_plan_value(resolved_arguments):
            step.status = PlanStepStatus.SKIPPED
            step.error_code = "insufficient_data"
            step.result_summary = "上游结果不足，无法执行该步骤。"
            step_results[step.step_id] = {}
            answer_lines.append(f"{index}. {step.tool_name}：上游结果不足，已跳过。")
            _emit_plan_event(
                state,
                "plan_step_failed",
                {
                    "plan_id": plan.plan_id,
                    "step_id": step.step_id,
                    "tool_name": step.tool_name,
                    "status": "skipped",
                    "error_code": step.error_code,
                    "message": step.result_summary,
                },
            )
            stop_reason = step.error_code
            for later in plan.steps[index:]:
                if later.status == PlanStepStatus.PENDING:
                    later.status = PlanStepStatus.SKIPPED
            break
        step_state = cast(
            AgentGraphState,
            {
                **state,
                "tool_name": step.tool_name,
                "arguments": resolved_arguments,
                "validation_error": None,
                "tool_call_count": tool_call_count,
            },
        )
        validation = validate_arguments(step_state)
        validation_error = validation.get("validation_error")
        if validation_error:
            step.status = PlanStepStatus.FAILED
            step.error_code = validation_error_code(str(validation_error))
            step.result_summary = str(validation_error)
            step_results[step.step_id] = {}
            answer_lines.append(f"{index}. {step.tool_name}：{validation_error}")
            _emit_plan_event(
                state,
                "plan_step_failed",
                {
                    "plan_id": plan.plan_id,
                    "step_id": step.step_id,
                    "tool_name": step.tool_name,
                    "status": "failed",
                    "error_code": step.error_code,
                    "message": str(validation_error)[:500],
                },
            )
            stop_reason = step.error_code
            for later in plan.steps[index:]:
                if later.status == PlanStepStatus.PENDING:
                    later.status = PlanStepStatus.SKIPPED
            break

        tool = TOOLS_BY_NAME.get(step.tool_name)
        if tool is not None and not tool.read_only:
            step.status = PlanStepStatus.WAITING_CONFIRMATION
            plan.status = PlanStatus.WAITING_CONFIRMATION
            plan.stop_reason = "confirmation_required"
            pending_step = {
                "step_id": step.step_id,
                "tool_name": step.tool_name,
                "arguments": resolved_arguments,
            }
            _emit_plan_event(
                state,
                "plan_step_waiting_confirmation",
                {
                    "plan_id": plan.plan_id,
                    "step_id": step.step_id,
                    "tool_name": step.tool_name,
                    "status": "waiting_confirmation",
                },
            )
            _emit_plan_event(
                state,
                "plan_waiting_confirmation",
                {
                    "plan_id": plan.plan_id,
                    "step_id": step.step_id,
                    "tool_name": step.tool_name,
                    "status": "waiting_confirmation",
                },
            )
            return {
                "plan": plan.model_dump(mode="json"),
                "plan_status": plan.status.value,
                "pending_plan_step": pending_step,
                "step_results": step_results,
                "tool_call_count": tool_call_count,
                "evidence_ids": list(dict.fromkeys(evidence_ids))[:20],
                "plan_answer_lines": answer_lines,
                "stop_reason": plan.stop_reason,
            }

        execution = execute_tool(
            cast(AgentGraphState, {**step_state, "validation_error": None})
        )
        tool_call_count = int(execution.get("tool_call_count") or tool_call_count)
        result = ToolResult.model_validate(execution["tool_result"])
        step.duration_ms = int(execution.get("tool_duration_ms") or 0)
        step.retry_count = result.retry_count
        step.evidence_ids = list(result.evidence_ids[:20])
        evidence_ids.extend(result.evidence_ids)
        if result.success:
            step.status = PlanStepStatus.SUCCESS
            step.result_summary = _compose_success_answer(step.tool_name, result)[:500]
            step_results[step.step_id] = result.data or {}
            answer_lines.append(f"{index}. {step.tool_name}：{step.result_summary}")
            _emit_plan_event(
                state,
                "plan_step_completed",
                {
                    "plan_id": plan.plan_id,
                    "step_id": step.step_id,
                    "tool_name": step.tool_name,
                    "status": "success",
                    "duration_ms": step.duration_ms,
                    "retry_count": step.retry_count,
                    "evidence_ids": step.evidence_ids,
                    "message": step.result_summary,
                },
            )
            continue

        step.status = PlanStepStatus.FAILED
        step.error_code = result.error_code or "tool_failed"
        step.result_summary = result.message[:500]
        step_results[step.step_id] = result.data or {}
        answer_lines.append(f"{index}. {step.tool_name}：{result.message}")
        _emit_plan_event(
            state,
            "plan_step_failed",
            {
                "plan_id": plan.plan_id,
                "step_id": step.step_id,
                "tool_name": step.tool_name,
                "status": "failed",
                "duration_ms": step.duration_ms,
                "retry_count": step.retry_count,
                "error_code": step.error_code,
                "message": step.result_summary,
            },
        )
        stop_reason = step.error_code
        for later in plan.steps[index:]:
            if later.status == PlanStepStatus.PENDING:
                later.status = PlanStepStatus.SKIPPED
        break

    successful = any(step.status == PlanStepStatus.SUCCESS for step in plan.steps)
    if stop_reason is None:
        plan.status = PlanStatus.COMPLETED
    elif successful:
        plan.status = PlanStatus.PARTIAL
    else:
        plan.status = PlanStatus.FAILED
    plan.stop_reason = stop_reason
    plan.evidence_ids = list(dict.fromkeys(evidence_ids))[:20]
    event_type = {
        PlanStatus.COMPLETED: "plan_completed",
        PlanStatus.PARTIAL: "plan_partial",
        PlanStatus.FAILED: "plan_failed",
    }.get(plan.status, "plan_failed")
    _emit_plan_event(
        state,
        event_type,
        {
            "plan_id": plan.plan_id,
            "plan_status": plan.status.value,
            "stop_reason": plan.stop_reason,
            "steps": [
                {
                    "step_id": step.step_id,
                    "tool_name": step.tool_name,
                    "status": step.status.value,
                    "error_code": step.error_code,
                }
                for step in plan.steps
            ],
        },
    )
    return {
        "plan": plan.model_dump(mode="json"),
        "plan_status": plan.status.value,
        "step_results": step_results,
        "tool_call_count": tool_call_count,
        "evidence_ids": plan.evidence_ids,
        "plan_answer_lines": answer_lines,
        "stop_reason": stop_reason,
    }


def compose_plan_answer_node(state: AgentGraphState) -> dict[str, Any]:
    """把计划步骤状态汇总为用户可读回答。"""

    raw_plan = state.get("plan")
    if not isinstance(raw_plan, dict):
        answer = str(state.get("answer") or "当前无法自动拆解该多步请求，请明确每一步操作。")
        return {
            "answer": answer,
            "mode": AgentMode.PLAN.value,
            "plan": None,
            "plan_status": PlanStatus.FAILED.value,
            "stop_reason": state.get("stop_reason") or "plan_unavailable",
            "evidence_ids": [],
            "requires_confirmation": False,
            "intent": AgentIntent.UNKNOWN.value,
            "tool_name": None,
        }
    plan = AgentPlan.model_validate(raw_plan)
    lines = list(state.get("plan_answer_lines") or [])
    if plan.status == PlanStatus.WAITING_CONFIRMATION:
        pending = state.get("pending_plan_step") or {}
        tool_name = str(pending.get("tool_name") or "")
        step_id = str(pending.get("step_id") or "")
        prefix = "；".join(lines) + "；" if lines else ""
        answer = (
            f"{prefix}计划步骤 {step_id}（{tool_name}）需要人工确认；"
            "当前没有修改任何数据。"
        )
        return {
            "answer": answer,
            "mode": AgentMode.PLAN.value,
            "plan": plan.model_dump(mode="json"),
            "plan_status": plan.status.value,
            "stop_reason": plan.stop_reason,
            "evidence_ids": plan.evidence_ids,
            "requires_confirmation": True,
            "intent": AgentIntent.UNKNOWN.value,
            "tool_name": tool_name,
            "arguments": pending.get("arguments") or {},
            "plan_id": plan.plan_id,
            "step_id": step_id,
        }
    if plan.status == PlanStatus.COMPLETED:
        answer = "已按只读计划完成：" + "；".join(lines) + "。"
    elif lines:
        answer = "只读计划部分完成：" + "；".join(lines) + "。"
    else:
        answer = str(state.get("answer") or "只读计划未能执行，请补充必要参数后重试。")
    return {
        "answer": answer,
        "mode": AgentMode.PLAN.value,
        "plan": plan.model_dump(mode="json"),
        "plan_status": plan.status.value,
        "stop_reason": plan.stop_reason,
        "evidence_ids": plan.evidence_ids,
        "requires_confirmation": False,
        "intent": AgentIntent.UNKNOWN.value,
        "tool_name": None,
        "plan_id": plan.plan_id,
        "step_id": None,
    }


def run_react_node(state: AgentGraphState) -> dict[str, Any]:
    """图节点包装：复用现有工具执行器运行有限 ReAct 只读分析。"""

    return run_react_analysis(
        cast(dict[str, Any], state),
        execute_tool_fn=lambda step_state: execute_tool(
            cast(AgentGraphState, step_state)
        ),
        validate_arguments_fn=lambda step_state: validate_arguments(
            cast(AgentGraphState, step_state)
        ),
    )


def _route_after_classify(state: AgentGraphState) -> str:
    """根据分类结果选择单意图、只读计划或有限 ReAct 路径。"""

    if state.get("mode") == AgentMode.PLAN.value:
        return "plan"
    if state.get("mode") == AgentMode.REACT.value:
        return "react"
    return "single"


def compose_answer(state: AgentGraphState) -> dict[str, Any]:
    """根据工具结果生成面向用户的回答。"""

    intent_value = state.get("intent", AgentIntent.UNKNOWN.value)
    tool_name = state.get("tool_name")
    tool_result_data = state.get("tool_result")
    if not tool_name or tool_result_data is None:
        if intent_value == AgentIntent.UNKNOWN.value:
            routing_source = state.get("routing_source")
            if routing_source == "mixed_intent":
                answer = (
                    "当前请求包含多个操作，每轮只能执行一个工具。"
                    "请明确先查看排名、解释候选人还是生成草稿。"
                )
            elif routing_source == "write_followup_guard":
                answer = (
                    "上一步是写操作，继续不会自动重复提交。"
                    "请在确认卡片中明确确认，或重新说明新的操作。"
                )
            else:
                answer = "当前没有识别出可执行意图，请补充岗位、任务或候选人编号。"
        else:
            answer = "当前没有生成有效工具结果，请补充必要参数后重试。"
        return {
            "answer": answer,
            "evidence_ids": [],
            "requires_confirmation": False,
        }

    result = ToolResult.model_validate(tool_result_data)
    if result.requires_human_confirmation:
        answer = (
            f"工具 {tool_name} 属于写操作，需要人工明确确认后才会执行；"
            "当前没有创建任务、调整排序或保存任何草稿。"
        )
    elif result.success:
        answer = _compose_success_answer(tool_name, result)
        if result.retry_count > 0:
            answer += f" 工具曾临时失败，已自动重试 {result.retry_count} 次后恢复。"
        if result.evidence_ids and "证据" not in answer:
            answer += f" 已关联 {len(result.evidence_ids)} 条原文证据。"
    else:
        answer = result.message

    return {
        "answer": answer,
        "evidence_ids": result.evidence_ids,
        "requires_confirmation": result.requires_human_confirmation,
    }


def build_agent_graph():
    """构建并编译 Agent 主图，保持固定节点顺序和可解释的边界。"""

    graph = StateGraph(AgentGraphState)
    graph.add_node("classify_intent", classify_intent)
    graph.add_node("extract_arguments", extract_arguments)
    graph.add_node("validate_arguments", validate_arguments)
    graph.add_node("execute_tool", execute_tool)
    graph.add_node("build_plan", build_plan_node)
    graph.add_node("execute_plan", execute_plan_node)
    graph.add_node("compose_plan_answer", compose_plan_answer_node)
    graph.add_node("run_react", run_react_node)
    graph.add_node("compose_answer", compose_answer)
    graph.add_edge(START, "classify_intent")
    graph.add_conditional_edges(
        "classify_intent",
        _route_after_classify,
        {"single": "extract_arguments", "plan": "build_plan", "react": "run_react"},
    )
    graph.add_edge("extract_arguments", "validate_arguments")
    graph.add_edge("validate_arguments", "execute_tool")
    graph.add_edge("execute_tool", "compose_answer")
    graph.add_edge("build_plan", "execute_plan")
    graph.add_edge("execute_plan", "compose_plan_answer")
    graph.add_edge("compose_answer", END)
    graph.add_edge("compose_plan_answer", END)
    graph.add_edge("run_react", END)
    return graph.compile()


agent_graph = build_agent_graph()
