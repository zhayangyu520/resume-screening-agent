"""Agent 事件服务：写入事件日志、按游标查询并生成 SSE 流。"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Callable
from time import monotonic

from fastapi import Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.request_context import get_trace_id
from app.db.session import SessionLocal
from app.models.agent import AgentEvent


def append_agent_event(
    db: Session,
    thread_id: int,
    event_type: str,
    payload: dict | None = None,
    *,
    commit: bool = False,
) -> AgentEvent:
    """追加一条 Agent 线程事件；同一事务内写入时保持 commit=False。"""

    event_payload = dict(payload or {})
    trace_id = get_trace_id()
    if trace_id:
        event_payload.setdefault("trace_id", trace_id)
    event = AgentEvent(
        thread_id=thread_id,
        event_type=event_type,
        payload_json=event_payload or None,
    )
    db.add(event)
    if commit:
        db.commit()
        db.refresh(event)
    else:
        db.flush()
    return event


def list_agent_events(
    db: Session,
    thread_id: int,
    *,
    after_id: int = 0,
    limit: int = 100,
) -> list[AgentEvent]:
    """按自增事件 ID 游标顺序返回事件。"""

    safe_limit = max(1, min(limit, 200))
    return list(
        db.scalars(
            select(AgentEvent)
            .where(AgentEvent.thread_id == thread_id, AgentEvent.id > after_id)
            .order_by(AgentEvent.id.asc())
            .limit(safe_limit)
        )
    )


def get_latest_event_id(db: Session, thread_id: int) -> int:
    """返回线程当前最新事件 ID；没有事件时返回 0。"""

    value = db.scalar(select(func.max(AgentEvent.id)).where(AgentEvent.thread_id == thread_id))
    return int(value or 0)


def format_sse_event(event: AgentEvent) -> str:
    """把事件转换为标准 SSE 帧。"""

    payload = json.dumps(
        event.payload_json or {},
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return f"id: {event.id}\nevent: {event.event_type}\ndata: {payload}\n\n"


async def stream_agent_events(
    thread_id: int,
    *,
    after_id: int,
    request: Request | None = None,
    poll_interval: float = 0.5,
    max_events: int | None = None,
    session_factory: Callable[[], Session] = SessionLocal,
) -> AsyncIterator[str]:
    """轮询事件表并以 SSE 帧输出；顺序由自增 ID 保证，可断线续传。"""

    last_id = after_id
    emitted = 0
    last_heartbeat = monotonic()

    while True:
        if request is not None and await request.is_disconnected():
            return

        with session_factory() as db:
            events = list_agent_events(db, thread_id, after_id=last_id, limit=100)
            frames = [(event.id, format_sse_event(event)) for event in events]

        if frames:
            for event_id, frame in frames:
                last_id = event_id
                emitted += 1
                yield frame
                if max_events is not None and emitted >= max_events:
                    return
            last_heartbeat = monotonic()
            continue

        await asyncio.sleep(poll_interval)
        if monotonic() - last_heartbeat >= 15:
            yield ": ping\n\n"
            last_heartbeat = monotonic()
