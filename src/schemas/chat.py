from typing import Any, Literal

from pydantic import BaseModel, Field

ToolCallStatus = Literal["started", "success", "error", "blocked"]
SSEEventType = Literal[
    "token",
    "tool_call",
    "tool_result",
    "cart_update",
    "order_update",
    "done",
    "error",
]


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    session_id: str = Field(default="default", min_length=1, max_length=128)


class ToolCallTrace(BaseModel):
    tool: str
    args: dict[str, Any] = Field(default_factory=dict)
    result_summary: str = ""
    status: ToolCallStatus = "success"


class ChatSSEEvent(BaseModel):
    event: SSEEventType
    data: dict[str, Any] = Field(default_factory=dict)
