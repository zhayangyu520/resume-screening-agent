"""Agent 自然语言对象引用解析：把“今天第一个任务”“给这个任务筛选的第一名”解析成业务编码。

职责：解析相对日期和最早/最新任务，优先使用显式编码，再回退上下文；解析 RESULT/候选人指代；
无法确定时返回 None 交给澄清。
上游调用方：services.agent._merge_context、Agent 会话测试。
下游依赖：ScreeningTask/ScreeningResult、screening_tasks 服务、zoneinfo 时区。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta, timezone, tzinfo
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.screening import ScreeningResult, ScreeningTask
from app.services.screening_tasks import (
    TaskServiceError,
    get_task_by_code,
    list_task_results,
)

try:
    SHANGHAI_TZ: tzinfo = ZoneInfo("Asia/Shanghai")
except ZoneInfoNotFoundError:  # 容器缺少 tzdata 时使用固定的中国标准时间。
    SHANGHAI_TZ = timezone(timedelta(hours=8))

TASK_CODE_PATTERN = re.compile(r"TASK-[A-Za-z0-9-]+")
TOP_RESULT_PATTERN = re.compile(r"(?:任务.{0,16})?(?:筛选|排名)(?:的)?第[一1]名")


@dataclass(frozen=True)
class ResolvedReference:
    """自然语言引用解析结果。

    职责：表示解析出的 task/result/candidate、任务编号、结果编号、候选人和解析来源。
    上游调用方：resolve_entity_reference。
    下游依赖：无，纯不可变数据对象。
    """

    kind: str
    task_code: str | None = None
    candidate_code: str | None = None
    result_id: str | None = None
    source: str = ""


def _as_utc(value: datetime) -> datetime:
    """把 naive 时间按 UTC 解释并转换为带时区 UTC 时间。

    参数：- value：datetime。
    返回：UTC aware datetime。
    【被谁调用】：_utc_naive、_day_bounds、resolve_entity_reference。【调用了谁】：
    replace/astimezone。
    """

    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _utc_naive(value: datetime) -> datetime:
    """把 datetime 转为 MySQL DateTime 比较使用的 naive UTC。

    参数：- value：datetime。
    返回：naive UTC datetime。
    【被谁调用】：_day_bounds、_resolve_temporal_task。【调用了谁】：_as_utc、replace。
    """

    return _as_utc(value).replace(tzinfo=None)


def _day_bounds(now: datetime, day_offset: int) -> tuple[datetime, datetime]:
    """计算上海本地某一天对应的 UTC naive 起止边界。

    参数：- now：当前时间；- day_offset：0 为今天，-1 为昨天。
    返回：tuple[start, end]：UTC naive 左闭右开区间。
    【被谁调用】：_resolve_temporal_task。【调用了谁】：astimezone、datetime.combine、timedelta。
    """

    # “今天/昨天”按上海时区解释，再转换为数据库存储使用的 UTC naive 边界。
    local_now = _as_utc(now).astimezone(SHANGHAI_TZ)
    target_day = local_now.date() + timedelta(days=day_offset)
    start_local = datetime.combine(target_day, time.min).replace(tzinfo=SHANGHAI_TZ)
    end_local = start_local + timedelta(days=1)
    return _utc_naive(start_local), _utc_naive(end_local)


def _has_first_ordinal(message: str) -> bool:
    """判断消息是否包含“第一个/最早”序数表达。

    参数：- message：用户消息。
    返回：bool。
    【被谁调用】：_resolve_temporal_task。【调用了谁】：字符串包含判断。
    """
    return any(keyword in message for keyword in ("第一个", "首个", "最早一个", "最早任务"))


def _has_last_ordinal(message: str) -> bool:
    """判断消息是否包含“最后一个/最新”序数表达。

    参数：- message：用户消息。
    返回：bool。
    【被谁调用】：_resolve_temporal_task。【调用了谁】：字符串包含判断。
    """
    return any(keyword in message for keyword in ("最后一个", "最新一个", "最新任务"))


def _is_recent_task_reference(message: str) -> bool:
    """判断消息是否在说最近/最新任务。

    参数：- message：用户消息。
    返回：bool。
    【被谁调用】：_resolve_temporal_task。【调用了谁】：关键词包含判断。
    """
    return any(
        keyword in message
        for keyword in (
            "最近一个任务", "最近一个筛选任务", "最近的任务", "最新任务", "最新一个筛选任务",
        )
    )


def _task_query(
    db: Session,
    *,
    start: datetime | None,
    end: datetime | None,
    now_utc: datetime,
    descending: bool,
) -> ScreeningTask | None:
    """在时间边界内按创建时间取最早或最新的任务。

    参数：- db：数据库 Session；- start/end：UTC naive 时间边界；- now_utc：当前时间；
    - descending：是否最新优先。
    返回：ScreeningTask | None。
    【被谁调用】：_resolve_temporal_task。【调用了谁】：select、where、order_by、Session.scalar。
    """

    statement = select(ScreeningTask).where(ScreeningTask.created_at <= now_utc)
    if start is not None:
        statement = statement.where(ScreeningTask.created_at >= start)
    if end is not None:
        statement = statement.where(ScreeningTask.created_at < end)
    if descending:
        statement = statement.order_by(ScreeningTask.created_at.desc(), ScreeningTask.id.desc())
    else:
        statement = statement.order_by(ScreeningTask.created_at.asc(), ScreeningTask.id.asc())
    return db.scalar(statement.limit(1))


def _resolve_temporal_task(
    db: Session,
    message: str,
    now: datetime,
) -> tuple[ScreeningTask | None, str | None]:
    """解析今天/昨天第一个/最后一个任务及最近任务。

    参数：- db：数据库 Session；- message：用户消息；- now：当前时间。
    返回：tuple[ScreeningTask | None, str | None]：任务和来源标签。
    【被谁调用】：_resolve_task_reference。【调用了谁】：_is_recent_task_reference、_day_bounds、
    _has_first/last_ordinal、_task_query。
    """

    now_utc = _utc_naive(now)
    if _is_recent_task_reference(message):
        return _task_query(
            db,
            start=None,
            end=None,
            now_utc=now_utc,
            descending=True,
        ), "latest_task"

    if not any(keyword in message for keyword in ("今天", "昨天", "昨日")):
        return None, None
    is_today = "今天" in message
    day_offset = 0 if is_today else -1
    start, end = _day_bounds(now, day_offset)
    if _has_last_ordinal(message):
        task = _task_query(db, start=start, end=end, now_utc=now_utc, descending=True)
        return task, "today_last_task" if is_today else "yesterday_last_task"
    if _has_first_ordinal(message):
        task = _task_query(db, start=start, end=end, now_utc=now_utc, descending=False)
        return task, "today_first_task" if is_today else "yesterday_first_task"
    return None, None


def _task_from_code(db: Session, task_code: str | None) -> ScreeningTask | None:
    """把 TASK 业务编号解析为任务，失败返回 None。

    参数：- db：数据库 Session；- task_code：任务编号。
    返回：ScreeningTask | None。
    【被谁调用】：_resolve_task_reference。【调用了谁】：get_task_by_code、TaskServiceError。
    """

    if not task_code:
        return None
    try:
        return get_task_by_code(db, task_code.upper())
    except TaskServiceError:
        return None


def _resolve_task_reference(
    db: Session,
    message: str,
    context: dict[str, Any],
    now: datetime,
) -> tuple[ScreeningTask | None, str | None]:
    """按时间引用、显式 TASK 编码、上下文任务优先级解析任务。

    参数：- db：数据库 Session；- message：消息；- context：当前上下文；- now：当前时间。
    返回：tuple[ScreeningTask | None, str | None]：任务和来源。
    【被谁调用】：resolve_entity_reference。【调用了谁】：_resolve_temporal_task、
    TASK_CODE_PATTERN、_task_from_code。
    """

    temporal_task, temporal_source = _resolve_temporal_task(db, message, now)
    if temporal_task is not None:
        return temporal_task, temporal_source
    explicit_code = TASK_CODE_PATTERN.search(message)
    if explicit_code:
        task = _task_from_code(db, explicit_code.group(0))
        if task is not None:
            return task, "explicit_task_code"
    if "任务" in message and context.get("task_id"):
        task = _task_from_code(db, str(context["task_id"]))
        if task is not None:
            return task, "context_task"
    return None, None


def _result_from_code(db: Session, result_code: str | None) -> ScreeningResult | None:
    """把 RESULT-xx 编号解析为筛选结果记录。

    参数：- db：数据库 Session；- result_code：结果业务编号。
    返回：ScreeningResult | None。
    【被谁调用】：resolve_entity_reference。【调用了谁】：int、Session.get。
    """

    if not result_code or not result_code.upper().startswith("RESULT-"):
        return None
    try:
        result_id = int(result_code.split("-", 1)[1])
    except (IndexError, ValueError):
        return None
    return db.get(ScreeningResult, result_id)


def resolve_entity_reference(
    db: Session,
    message: str,
    context: dict[str, Any],
    *,
    now: datetime | None = None,
) -> ResolvedReference | None:
    """解析消息中的任务、结果或候选人引用，无法确定时返回 None。

    参数：- db：数据库 Session；- message：用户消息；- context：业务上下文；- now：可选当前时间。
    返回：ResolvedReference | None：解析出的对象引用或 None。
    【被谁调用】：agent._merge_context。【调用了谁】：_resolve_task_reference、list_task_results、
    _result_from_code、Session.get。
    """

    current_utc = _as_utc(now) if now is not None else datetime.now(UTC)
    task, task_source = _resolve_task_reference(db, message, context, current_utc)

    # “给这个任务筛选的第一名……”：先解析任务，再取该任务后端排序的第一条结果。
    # “筛选的第一名”必须先解析出任务，再按结果页相同排名取第一条，避免把序号当候选编号。
    if TOP_RESULT_PATTERN.search(message):
        if task is None:
            return None
        try:
            page = list_task_results(db, task.task_code, page=1, page_size=1)
        except TaskServiceError:
            return None
        if not page.items:
            return ResolvedReference(kind="task", task_code=task.task_code, source="task_top_empty")
        first = page.items[0]
        return ResolvedReference(
            kind="result",
            task_code=task.task_code,
            candidate_code=first.candidate_code,
            result_id=first.result_id,
            source="task_top_ranked_result",
        )

    if task is not None and any(
        keyword in message for keyword in ("任务", "今天", "昨天", "昨日", "最近")
    ):
        return ResolvedReference(
            kind="task", task_code=task.task_code, source=task_source or "task"
        )

    candidate_words = ("这个候选人", "当前候选人", "该候选人")
    if any(keyword in message for keyword in candidate_words) and context.get(
        "candidate_code"
    ):
        return ResolvedReference(
            kind="candidate",
            task_code=str(context.get("task_id") or "") or None,
            candidate_code=str(context["candidate_code"]),
            source="context_candidate",
        )

    if any(keyword in message for keyword in ("这个结果", "当前结果", "该结果")):
        result = _result_from_code(db, str(context.get("result_id") or "") or None)
        if result is not None:
            task_row = db.get(ScreeningTask, result.task_id)
            return ResolvedReference(
                kind="result",
                task_code=task_row.task_code if task_row is not None else None,
                candidate_code=result.candidate_code,
                result_id=f"RESULT-{result.id}",
                source="context_result",
            )
    return None

