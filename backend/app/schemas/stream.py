"""Public SSE payloads. No provider objects, tool inputs or private checkout state."""
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field

from .agent import Approval, ChatResponse, ToolTrace
from .commerce import Basket


class Started(BaseModel):
    type: Literal["conversation_started"] = "conversation_started"


class Status(BaseModel):
    type: Literal["status"] = "status"
    phase: Literal["processing", "generating", "saving"]


class ToolStarted(BaseModel):
    type: Literal["tool_started"] = "tool_started"
    tool: str


class ToolCompleted(BaseModel):
    type: Literal["tool_completed"] = "tool_completed"
    trace: ToolTrace


class CartUpdated(BaseModel):
    type: Literal["cart_updated"] = "cart_updated"
    cart: Basket


class ApprovalRequired(BaseModel):
    type: Literal["approval_required"] = "approval_required"
    approval: Approval


class ResponseDelta(BaseModel):
    type: Literal["response_delta"] = "response_delta"
    text: str


class Completed(BaseModel):
    type: Literal["completed"] = "completed"
    result: ChatResponse


class Error(BaseModel):
    type: Literal["error"] = "error"
    code: str
    result: ChatResponse | None = None


Payload = Annotated[Started | Status | ToolStarted | ToolCompleted | CartUpdated |
                    ApprovalRequired | ResponseDelta | Completed | Error, Field(discriminator="type")]


class StreamEvent(BaseModel):
    sequence: int = Field(ge=1)
    conversation_id: UUID
    data: Payload
