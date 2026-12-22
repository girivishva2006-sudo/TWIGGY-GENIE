from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field, StringConstraints

from .accounts import Input
from .commerce import Basket, Delivery


class ChatRequest(Input):
    conversation_id: UUID | None = None
    message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]


class ToolTrace(BaseModel):
    tool: str
    ok: bool
    code: str | None = None
    latency_ms: int


class Usage(BaseModel):
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0


class PreviewRestaurant(BaseModel):
    id: str
    name: str
    city: str


class ApprovalPreview(Basket):
    restaurant: PreviewRestaurant
    delivery: Delivery
    eta_minutes: int
    warnings: list[str]
    max_total: int | None
    expires_at: datetime
    requires_high_confirmation: bool


class Approval(BaseModel):
    stage: Literal["awaiting_approval", "awaiting_high_value", "completed", "rejected",
                   "expired", "invalidated"]
    required_action: Literal["confirm", "confirm_and_override_budget", "confirm_high_value"] | None = None
    preview: ApprovalPreview | None = None
    order_id: UUID | None = None


class ChatResponse(BaseModel):
    approval: Approval | None = None
    conversation_id: UUID
    response: str
    traces: list[ToolTrace]
    results: list[dict]
    usage: Usage | None
    provider_requests: int
    latency_ms: int
    error: str | None = None


class ConversationSummary(BaseModel):
    id: UUID
    title: str
    created_at: datetime
    updated_at: datetime


class MessageOut(BaseModel):
    sequence: int
    role: Literal["user", "assistant"]
    content: str
    created_at: datetime


class ConversationHistory(ConversationSummary):
    messages: list[MessageOut]
