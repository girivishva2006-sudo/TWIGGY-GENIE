import re
from typing import Annotated
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import select

from ..agent.conversations import converse, delete_conversation, owned
from ..models.conversation import Conversation, Message
from ..agent.provider import Gemini, Provider
from ..core.database import settings
from ..core.rate_limit import limiter
from ..schemas.agent import ChatRequest, ChatResponse, ConversationHistory, ConversationSummary
from .accounts import DB, Current
from .stream import ChatStream

router = APIRouter(prefix="/api/agent", tags=["agent"])


def subject(user: Current, db: DB) -> UUID:
    # Don't hold a connection while waiting for a model or a tool worker.
    owner = user.id
    db.close()
    limiter.check("chat_user", str(owner), settings.chat_user_rpm)
    return owner


async def get_provider():
    key = settings.gemini_api_key
    model = settings.gemini_model
    if not key or not key.get_secret_value().strip() or not re.fullmatch(r"[A-Za-z0-9._-]+", model or ""):
        raise HTTPException(503, "Agent provider not configured")
    async with httpx.AsyncClient(headers={"x-goog-api-key": key.get_secret_value()},
                                 timeout=settings.agent_request_timeout, trust_env=False) as client:
        yield Gemini(client, model)


@router.post("/chat", response_model=ChatResponse)
async def chat(data: ChatRequest, response: Response, owner: Annotated[UUID, Depends(subject)],
               provider: Annotated[Provider, Depends(get_provider)]):
    result = await converse(owner, data, provider)
    response.headers["Cache-Control"] = "no-store"
    response.status_code = {
        "rate_limited": 429, "provider_timeout": 504, "turn_timeout": 504,
        "provider_unavailable": 503, "provider_error": 502,
    }.get(result.error, 200)
    return result


@router.post("/chat/stream", response_class=ChatStream, status_code=200,
             responses={200: {"content": {"text/event-stream": {}}}})
async def stream_chat(data: ChatRequest, owner: Annotated[UUID, Depends(subject)],
                      provider: Annotated[Provider, Depends(get_provider)]):
    return ChatStream(owner, data, provider)


Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0, le=1000000)]


@router.get("/conversations", response_model=list[ConversationSummary])
def conversations(user: Current, db: DB, response: Response, limit: Limit = 20, offset: Offset = 0):
    response.headers["Cache-Control"] = "no-store"
    return db.scalars(select(Conversation).where(Conversation.user_id == user.id)
                      .order_by(Conversation.updated_at.desc(), Conversation.id.desc())
                      .limit(limit).offset(offset)).all()


@router.get("/conversations/{conversation_id}", response_model=ConversationHistory)
def history(conversation_id: UUID, user: Current, db: DB, response: Response,
            limit: Limit = 50, offset: Offset = 0):
    response.headers["Cache-Control"] = "no-store"
    row = db.scalar(select(Conversation).where(*owned(user.id, conversation_id)))
    if not row:
        raise HTTPException(404, "Conversation not found")
    messages = db.scalars(select(Message).where(Message.conversation_id == row.id)
                          .order_by(Message.sequence).limit(limit).offset(offset)).all()
    return ConversationHistory.model_validate({
        **ConversationSummary.model_validate(row, from_attributes=True).model_dump(),
        "messages": messages,
    }, from_attributes=True)


@router.delete("/conversations/{conversation_id}", status_code=204)
def remove_conversation(conversation_id: UUID, user: Current, db: DB):
    delete_conversation(db, user.id, conversation_id)
