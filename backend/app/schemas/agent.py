from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints

from .accounts import Input


class ChatRequest(Input):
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


class ChatResponse(BaseModel):
    response: str
    traces: list[ToolTrace]
    results: list[dict]
    usage: Usage | None
    provider_requests: int
    latency_ms: int
    error: str | None = None
