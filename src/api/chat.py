import json

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from src.agent.genie import run_genie_stream
from src.api.deps import get_current_token, get_current_user, get_db
from src.models import User
from src.schemas.chat import ChatRequest
from src.services import commerce

router = APIRouter(prefix="/api/chat", tags=["chat"])


@router.post("")
async def chat_stream(
    payload: ChatRequest,
    current_user: User = Depends(get_current_user),
    token: str = Depends(get_current_token),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    """SSE endpoint streaming Genie replies, tool-call traces, and live cart/order events."""
    usual_order = commerce.get_usual_order(db=db, user=current_user)

    async def event_generator():
        async for evt in run_genie_stream(
            user=current_user,
            jwt_token=token,
            message=payload.message,
            session_id=payload.session_id,
            usual_order=usual_order,
        ):
            data_json = json.dumps(evt.data, ensure_ascii=False)
            yield f"event: {evt.event}\ndata: {data_json}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
