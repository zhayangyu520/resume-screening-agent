"""Agent 自然语言对象引用解析：把“今天第一个任务”等表达解析成业务编码。"""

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
    """自然语言引用解析结果；kind 为 task/result/candidate 之一。"""

    kind: str
    task_code: str | None = None
    candidate_code: str | None = None
    result_id: str | None = None
    source: str = ""


def _as_utc(value: datetime) -> datetime:
    """把无时区时间按 UTC 解释，并返回带时区的 UTC 时间。"""

    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _utc_naive(value: datetime) -> datetime:
    """数据库 MySQL DateTime 保存无时区 UTC，比较前统一成 naive UTC。"""

    return _as_utc(value).replace(tzinfo=None)


def _day_bounds(now: datetime, day_offset: int) -> tuple[datetime, datetime]:
    """返回相对上海本地日期偏移 day_offset 的 UTC naive 起止边界。"""

    local_now = _as_utc(now).astimezone(SHANGHAI_TZ)
    target_day = local_now.date() + timedelta(days=day_offset)
    start_local = datetime.combine(target_day, time.min).replace(tzinfo=SHANGHAI_TZ)
    end_local = start_local + timedelta(days=1)
    return _utc_naive(start_local), _utc_naive(end_local)


def _has_first_ordinal(message: str) -> bool:
    return any(keyword in message for keyword in ("第一个", "首个", "最早一个", "最早任务"))


def _has_last_ordinal(message: str) -> bool:
    return any(keyword in message for keyword in ("最后一个", "最新一个", "最新任务"))


def _is_recent_task_reference(message: str) -> bool:
    return "任务" in message and any(
        keyword in message for keyword in ("最近一个任务", "最近的任务", "最近的任务", "最新任务")
    )


def _task_query(
    db: Session,
    *,
    start: datetime | None,
    end: datetime | None,
    now_utc: datetime,
    descending: bool,
) -> ScreeningTask | None:
    """在指定 UTC 边界内按创建时间取最早或最新的任务。"""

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
    """解析今天/昨天第一个/最后一个任务，以及最近一个任务。"""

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
    """把任务业务编码解析为任务；不存在或格式错误返回 None。"""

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
    """按时间引用、显式编码、当前上下文的优先级解析任务。"""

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
    """把 RESULT-xx 解析为数据库结果，非法或不存在返回 None。"""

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
    """解析自然语言业务对象引用；无法确定时返回 None 交给后续澄清。"""

    current_utc = _as_utc(now) if now is not None else datetime.now(UTC)
    task, task_source = _resolve_task_reference(db, message, context, current_utc)

    # “给这个任务筛选的第一名……”：先解析任务，再取该任务后端排序的第一条结果。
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

