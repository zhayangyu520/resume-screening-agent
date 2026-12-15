"""Agent HTTP 接口：登录用户创建持久化会话并发送消息。"""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.session import get_db
from app.schemas.auth import CurrentUser
from app.schemas.contracts import AgentMessageRequest, AgentMessageResponse
from app.services.agent import (
    AgentServiceError,
    create_agent_thread,
    process_agent_message,
)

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
    """把自然语言消息和页面上下文送入 Agent Graph，并保存消息和工具调用轨迹。"""

    try:
        return process_agent_message(
            db,
            thread_code=thread_id,
            payload=payload,
            current_user=current_user,
        )
    except AgentServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
