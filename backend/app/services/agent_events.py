"""Agent 事件服务：写入事件日志、按游标查询并生成 SSE 流。

职责：把工具/计划/消息事件持久化为只追加日志；支持按自增 ID 断线续传和 SSE 帧输出。
上游调用方：agent 服务、确认服务、routes.agent SSE 接口。
下游依赖：AgentEvent、数据库 SessionLocal、FastAPI Request 和 asyncio。
"""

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
    """追加一条 Agent 线程事件，并自动补 trace_id。

    参数：- db：数据库 Session；- thread_id：线程主键；- event_type：事件名；- payload：
    事件内容；- commit：是否立即提交。
    返回：AgentEvent：已添加事件。
    【被谁调用】：agent 服务、确认服务、计划回调。【调用了谁】：get_trace_id、AgentEvent、
    Session.add/flush/commit。
    """

    # 事件 payload 复制后补 trace_id，避免修改调用方字典并保证日志可串联。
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
    """按 after_id 游标顺序读取事件，limit 限制在 1 到 200。

    参数：- db：数据库 Session；- thread_id：线程主键；- after_id：最后已消费事件 ID；- limit：
    最大条数。
    返回：list[AgentEvent]：按 ID 升序的事件。
    【被谁调用】：stream_agent_events、API 查询。【调用了谁】：Session.scalars、select、limit。
    """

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
    """返回线程当前最大事件 ID。

    参数：- db：数据库 Session；- thread_id：线程主键。
    返回：int：最大事件 ID；没有事件返回 0。
    【被谁调用】：stream_thread_events、get_agent_thread_detail。【调用了谁】：Session.scalar、
    func.max。
    """

    value = db.scalar(select(func.max(AgentEvent.id)).where(AgentEvent.thread_id == thread_id))
    return int(value or 0)


def format_sse_event(event: AgentEvent) -> str:
    """把 AgentEvent 转换为标准 SSE 数据帧。

    参数：- event：事件 ORM 对象。
    返回：str：包含 id、event、data 和空行的 SSE 帧。
    【被谁调用】：stream_agent_events。【调用了谁】：json.dumps。
    """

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
    """轮询事件表并以异步 SSE 帧持续输出，支持断线续传和心跳。

    参数：- thread_id：线程主键；- after_id：起始事件 ID；- request：用于检测断开的请求；
    - poll_interval：轮询间隔；
    - max_events：最大发送条数；- session_factory：Session 工厂。
    返回：AsyncIterator[str]：SSE 字符串流。
    【被谁调用】：routes.agent.stream_thread_events。【调用了谁】：list_agent_events、
    format_sse_event、
    request.is_disconnected、asyncio.sleep。
    """

    # SSE 以自增事件 ID 作为游标：客户端断线重连后从 after_id 继续，不重复推送旧事件。
    last_id = after_id
    emitted = 0
    last_heartbeat = monotonic()

    while True:
        # 浏览器关闭或取消连接后及时退出循环，释放后台轮询协程。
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

        # 没有新事件时短暂休眠；保持连接活跃但避免忙轮询数据库。
        await asyncio.sleep(poll_interval)
        # 约 15 秒发送 SSE 注释心跳，防止代理或浏览器因长时间静默断开连接。
        if monotonic() - last_heartbeat >= 15:
            yield ": ping\n\n"
            last_heartbeat = monotonic()
