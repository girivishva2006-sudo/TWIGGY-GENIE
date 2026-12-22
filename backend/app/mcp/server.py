"""Authenticated, stateless Streamable HTTP adapter for the official MCP SDK."""
import json
from contextlib import asynccontextmanager
from uuid import UUID

from anyio import to_thread
from fastapi import APIRouter, FastAPI, HTTPException, Request, Response
from mcp import types
from mcp.server.lowlevel import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.server.transport_security import TransportSecuritySettings
from starlette.responses import JSONResponse
from starlette.types import Receive, Scope, Send

from ..api.accounts import DB, Current
from ..core.database import settings
from .tools import DEFINITIONS, execute, failure

MAX_RPC_BYTES = 64 * 1024

router = APIRouter(include_in_schema=False)
protocol = Server(settings.app_name, version="0.4.2")


def authenticated_user_id() -> UUID:
    """Only valid within an SDK handler; never derive identity from RPC parameters."""
    request = protocol.request_context.request
    subject = getattr(request.state, "mcp_subject", None) if request else None
    if not isinstance(subject, UUID):
        raise RuntimeError("Missing authenticated MCP request")
    return subject


@protocol.list_tools()
async def list_tools() -> list[types.Tool]:
    return DEFINITIONS


# Pydantic enforces the published inputs without echoing rejected values in SDK errors.
@protocol.call_tool(validate_input=False)
async def call_tool(name: str, arguments: dict) -> types.CallToolResult:
    try:
        subject = authenticated_user_id()
    except (LookupError, RuntimeError):
        return failure("unauthorized", "Authenticate again")
    return await to_thread.run_sync(execute, subject, name, arguments)


@asynccontextmanager
async def lifespan(app: FastAPI):
    security = TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=settings.mcp_allowed_hosts,
        allowed_origins=settings.mcp_allowed_origins,
    )
    manager = StreamableHTTPSessionManager(
        app=protocol, stateless=True, json_response=True, security_settings=security,
        max_request_body_size=MAX_RPC_BYTES,
    )
    async with manager.run():
        yield {"mcp_manager": manager}


def _unique_object(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("Duplicate JSON keys")
    return fields


def _validate_envelope(body: bytearray):
    # The SDK can reflect rejected inputs in validation errors and normalizes
    # null arguments to {}. Do not let ambiguous calls reach mutating handlers.
    raw = json.loads(body.decode("utf-8"), object_pairs_hook=_unique_object)
    message = types.JSONRPCMessage.model_validate(raw).root
    if getattr(message, "method", None) == "tools/call":
        if not isinstance(message, types.JSONRPCRequest) or message.model_extra:
            raise ValueError("Invalid tool request")
        params = types.CallToolRequestParams.model_validate(message.params)
        if params.model_extra or ("arguments" in params.model_fields_set and params.arguments is None):
            raise ValueError("Invalid tool parameters")


class MCPResponse(Response):
    """Bound the body before validation, then give the original bytes to the SDK."""

    async def __call__(self, scope: Scope, receive: Receive, send: Send):
        manager: StreamableHTTPSessionManager = scope["state"]["mcp_manager"]
        body = bytearray()
        async for chunk in Request(scope, receive).stream():
            if len(body) + len(chunk) > MAX_RPC_BYTES:
                return await Response(status_code=413)(scope, receive, send)
            body.extend(chunk)

        try:
            _validate_envelope(body)
        except (ValueError, RecursionError, OverflowError) as exc:
            parse_error = isinstance(exc, (json.JSONDecodeError, UnicodeDecodeError))
            error = {"code": -32700 if parse_error else -32600, "message": "Invalid MCP request"}
            response = JSONResponse({"jsonrpc": "2.0", "id": None, "error": error}, status_code=400)
            return await response(scope, receive, send)

        async def replay():
            nonlocal body
            if body is None:
                return await receive()
            data, body = bytes(body), None
            return {"type": "http.request", "body": data, "more_body": False}

        await manager.handle_request(scope, replay, send)


@router.api_route("/mcp", methods=["POST", "GET", "DELETE", "HEAD", "PUT", "OPTIONS", "PATCH"])
def endpoint(request: Request, user: Current, db: DB):
    headers = request.headers
    hosts = headers.getlist("host")
    if len(hosts) != 1 or hosts[0] not in settings.mcp_allowed_hosts:
        raise HTTPException(421, "Invalid Host")
    origins = headers.getlist("origin")
    if origins and (len(origins) != 1 or origins[0] not in settings.mcp_allowed_origins):
        raise HTTPException(403, "Invalid Origin")
    if request.method != "POST":
        # Stateless JSON transport has no standalone SSE stream or session to end.
        return Response(status_code=405, headers={"Allow": "POST"})
    request.state.mcp_subject = user.id
    # Release the authentication connection before the worker borrows its own.
    db.close()
    return MCPResponse()


@router.api_route("/mcp/", methods=["POST", "GET", "DELETE"])
async def reject_slash():
    # Do not redirect a credential-bearing request or change REST slash handling.
    raise HTTPException(404, "Use /mcp")
