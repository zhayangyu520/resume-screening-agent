from uuid import uuid4

from fastapi import APIRouter

from app.agent.graph import agent_graph
from app.schemas.contracts import AgentIntent, AgentMessageRequest, AgentMessageResponse

router = APIRouter(prefix="/agent", tags=["agent"])


@router.post("/threads", status_code=201)
def create_thread() -> dict[str, str]:
    return {"thread_id": f"THREAD-{uuid4().hex[:12].upper()}"}


@router.post("/threads/{thread_id}/messages", response_model=AgentMessageResponse)
def send_message(thread_id: str, payload: AgentMessageRequest) -> AgentMessageResponse:
    result = agent_graph.invoke(
        {
            "message": payload.message,
            "context": payload.context.model_dump(),
            "step_count": 0,
        }
    )
    intent_value = result.get("intent", AgentIntent.UNKNOWN.value)
    return AgentMessageResponse(
        thread_id=thread_id,
        intent=AgentIntent(intent_value),
        answer=result.get("answer", "当前无法处理该请求。"),
        tool_name=result.get("tool_name"),
        requires_confirmation=intent_value
        in {
            AgentIntent.START_SCREENING.value,
            AgentIntent.MANUAL_REORDER.value,
            AgentIntent.GENERATE_INTERVIEW_QUESTIONS.value,
            AgentIntent.GENERATE_COMMENT_DRAFT.value,
        },
    )
