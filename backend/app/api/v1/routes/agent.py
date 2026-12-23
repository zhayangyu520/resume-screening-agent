"""Agent HTTP 接口：会话、消息、SSE 事件和写操作确认令牌。"""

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
    """为当前登录用户创建新的 Agent 会话编号。"""

    thread = create_agent_thread(db, current_user.id)
    return {"thread_id": thread.thread_code}


@router.post("/threads/{thread_id}/messages", response_model=AgentMessageResponse)
def send_message(
    thread_id: str,
    payload: AgentMessageRequest,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AgentMessageResponse:
    """处理消息、工具、确认令牌、消息和事件落库。"""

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
    """恢复线程上下文、聊天消息、工具轨迹和最近确认状态。"""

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
    """以 SSE 推送线程事件；未带游标时从当前最新事件之后开始。"""

    try:
        thread = get_owned_agent_thread(db, thread_id, current_user.id)
    except AgentServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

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
    """为已预览的写操作创建一次性确认令牌。"""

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
    """校验确认令牌并执行对应写操作；令牌只能成功使用一次。"""

    try:
        return execute_confirmation(
            db,
            raw_token=token,
            arguments=payload.arguments,
            current_user=current_user,
        )
    except AgentConfirmationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
