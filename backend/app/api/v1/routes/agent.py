"""Agent HTTP 接口：线程、消息、SSE 事件和写操作确认令牌。

职责：创建/查询会话、发送消息、读取线程详情、流式推送事件、签发和执行确认令牌；统一鉴权和异常映射。
上游调用方：FastAPI 注册 /api/v1/agent 路由；前端 AgentDrawer/确认卡片。
下游依赖：get_current_user、get_db、services.agent、services.agent_events、
services.agent_confirmations。
"""

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.session import get_db
from app.schemas.auth import CurrentUser
from app.schemas.contracts import (
    AgentMessageRequest,
    AgentMessageResponse,
    AgentThreadDetail,
    ConfirmationCreateRequest,
    ConfirmationExecuteRequest,
    ConfirmationExecuteResponse,
    ConfirmationIssueResponse,
)
from app.services.agent import (
    AgentServiceError,
    create_agent_thread,
    get_agent_thread_detail,
    get_owned_agent_thread,
    process_agent_message,
)
from app.services.agent_confirmations import (
    AgentConfirmationError,
    create_confirmation,
    execute_confirmation,
)
from app.services.agent_events import get_latest_event_id, stream_agent_events

router = APIRouter(prefix="/agent", tags=["agent"])


@router.post("/threads", status_code=status.HTTP_201_CREATED)
def create_thread(
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    """为当前登录用户创建 Agent 会话并返回 thread_id。

    参数：- current_user：当前用户；- db：数据库 Session。
    返回：dict：thread_id 业务编号。
    【被谁调用】：前端 POST /agent/threads。【调用了谁】：create_agent_thread。
    """

    thread = create_agent_thread(db, current_user.id)
    return {"thread_id": thread.thread_code}


@router.post("/threads/{thread_id}/messages", response_model=AgentMessageResponse)
def send_message(
    thread_id: str,
    payload: AgentMessageRequest,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AgentMessageResponse:
    """向指定 Agent 线程发送一条消息并返回本轮结果。

    参数：- thread_id：THREAD 编号；- payload：消息和上下文；- current_user：当前用户；- db：
    数据库 Session。
    返回：AgentMessageResponse：回答、工具、计划和待确认信息。
    【被谁调用】：前端 POST /agent/threads/{id}/messages。【调用了谁】：process_agent_message、
    HTTPException。
    """

    try:
        return process_agent_message(
            db,
            thread_code=thread_id,
            payload=payload,
            current_user=current_user,
        )
    except AgentServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.get("/threads/{thread_id}", response_model=AgentThreadDetail)
def get_thread_detail(
    thread_id: str,
    message_limit: int = Query(default=50, ge=1, le=200),
    tool_limit: int = Query(default=50, ge=1, le=200),
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AgentThreadDetail:
    """读取线程上下文、消息、工具轨迹、确认和最近计划。

    参数：- thread_id：线程编号；- message_limit/tool_limit：历史限制；- current_user：
    当前用户；- db：数据库 Session。
    返回：AgentThreadDetail：刷新页面后的完整会话状态。
    【被谁调用】：前端 GET /agent/threads/{id}。【调用了谁】：get_agent_thread_detail、
    HTTPException。
    """

    try:
        return get_agent_thread_detail(
            db,
            thread_id,
            current_user.id,
            message_limit=message_limit,
            tool_limit=tool_limit,
        )
    except AgentServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.get("/threads/{thread_id}/events")
async def stream_thread_events(
    thread_id: str,
    request: Request,
    last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
    after_id: int | None = Query(default=None, ge=0),
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    """以 SSE 推送线程事件，并按 Last-Event-ID/after_id 断线续传。

    参数：- thread_id：线程编号；- request：当前请求；- last_event_id：SSE 游标头；- after_id：
    查询游标；
    - current_user/db：鉴权和数据库。
    返回：StreamingResponse：text/event-stream 响应。
    【被谁调用】：前端 GET /agent/threads/{id}/events。【调用了谁】：get_owned_agent_thread、
    get_latest_event_id、
    stream_agent_events。
    """

    try:
        thread = get_owned_agent_thread(db, thread_id, current_user.id)
    except AgentServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    # 优先使用显式 after_id，其次 Last-Event-ID 请求头；都没有时只订阅后续新事件。
    if after_id is not None:
        start_id = after_id
    elif last_event_id:
        try:
            start_id = int(last_event_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="Last-Event-ID 无效") from exc
        if start_id < 0:
            raise HTTPException(status_code=400, detail="Last-Event-ID 无效")
    else:
        start_id = get_latest_event_id(db, thread.id)

    # 关闭代理缓冲/缓存，让 ASGI 服务器把每个 SSE 帧实时发给浏览器。
    return StreamingResponse(
        stream_agent_events(thread.id, after_id=start_id, request=request),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/confirmations", response_model=ConfirmationIssueResponse)
def create_confirmation_endpoint(
    payload: ConfirmationCreateRequest,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ConfirmationIssueResponse:
    """为已预览的写操作签发一次性人工确认令牌。

    参数：- payload：线程、动作、参数和计划步骤；- current_user：当前用户；- db：数据库 Session。
    返回：ConfirmationIssueResponse：令牌、影响、可逆性和过期时间。
    【被谁调用】：前端 POST /agent/confirmations。【调用了谁】：get_owned_agent_thread、
    create_confirmation、
    HTTPException。
    """

    try:
        thread = get_owned_agent_thread(db, payload.thread_id, current_user.id)
        issued = create_confirmation(
            db,
            thread=thread,
            current_user=current_user,
            action=payload.action,
            arguments=payload.arguments,
            plan_id=payload.plan_id,
            step_id=payload.step_id,
            commit=True,
        )
    except (AgentServiceError, AgentConfirmationError) as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    # 确认令牌明文只在签发响应中返回一次，数据库只保存哈希/引用和过期时间。
    return ConfirmationIssueResponse(
        confirmation_token=issued.raw_token,
        action=issued.action,
        arguments=issued.arguments,
        summary=issued.summary,
        impact=issued.impact,
        reversible=issued.reversible,
        expires_at=issued.token.expires_at,
    )


@router.post(
    "/confirmations/{token}/execute",
    response_model=ConfirmationExecuteResponse,
)
def execute_confirmation_endpoint(
    token: str,
    payload: ConfirmationExecuteRequest,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ConfirmationExecuteResponse:
    """校验确认令牌并执行对应写操作，令牌只能成功使用一次。

    参数：- token：确认令牌；- payload：用户确认后的参数；- current_user：当前用户；- db：
    数据库 Session。
    返回：ConfirmationExecuteResponse：执行结果。
    【被谁调用】：前端 POST /agent/confirmations/{token}/execute。【调用了谁】：
    execute_confirmation、HTTPException。
    """

    try:
        return execute_confirmation(
            db,
            raw_token=token,
            arguments=payload.arguments,
            current_user=current_user,
        )
    except AgentConfirmationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
