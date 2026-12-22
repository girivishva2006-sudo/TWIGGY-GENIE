import re
from typing import Annotated
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, Response

from ..agent.graph import run_turn
from ..agent.provider import Gemini, Provider
from ..core.database import settings
from ..schemas.agent import ChatRequest, ChatResponse
from .accounts import DB, Current

router = APIRouter(prefix="/api/agent", tags=["agent"])


def subject(user: Current, db: DB) -> UUID:
    # Don't hold a connection while waiting for a model or a tool worker.
    owner = user.id
    db.close()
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
    result = await run_turn(owner, data.message, provider)
    response.headers["Cache-Control"] = "no-store"
    response.status_code = {
        "rate_limited": 429, "provider_timeout": 504, "turn_timeout": 504,
        "provider_unavailable": 503, "provider_error": 502,
    }.get(result.error, 200)
    return result
