"""Authenticated, stateless Streamable HTTP adapter for the official MCP SDK."""
from contextlib import asynccontextmanager
from uuid import UUID

from fastapi import APIRouter, FastAPI, HTTPException, Request, Response
from mcp import types
from mcp.server.lowlevel import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.server.transport_security import TransportSecuritySettings
from starlette.types import Receive, Scope, Send

from ..api.accounts import Current, unauthorized
from ..core.database import settings

router = APIRouter(include_in_schema=False)
protocol = Server(settings.app_name, version="0.4.1")


def authenticated_user_id() -> UUID:
    """Only valid within an SDK handler; never derive identity from RPC parameters."""
    request = protocol.request_context.request
    subject = getattr(request.state, "mcp_subject", None) if request else None
    if not isinstance(subject, UUID):
        raise RuntimeError("Missing authenticated MCP request")
    return subject


@protocol.list_tools()
async def list_tools() -> list[types.Tool]:
    return []


@asynccontextmanager
async def lifespan(app: FastAPI):
    security = TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=settings.mcp_allowed_hosts,
        allowed_origins=settings.mcp_allowed_origins,
    )
    manager = StreamableHTTPSessionManager(
        app=protocol, stateless=True, json_response=True, security_settings=security,
    )
    async with manager.run():
        yield {"mcp_manager": manager}


class MCPResponse(Response):
    """Let the SDK own ASGI receive/send without a second router or body parser."""

    async def __call__(self, scope: Scope, receive: Receive, send: Send):
        manager: StreamableHTTPSessionManager = scope["state"]["mcp_manager"]
        await manager.handle_request(scope, receive, send)


@router.api_route("/mcp", methods=["POST", "GET", "DELETE", "HEAD", "PUT", "OPTIONS", "PATCH"])
async def endpoint(request: Request, user: Current):
    headers = request.headers
    if len(headers.getlist("authorization")) != 1:
        raise unauthorized()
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
    return MCPResponse()


@router.api_route("/mcp/", methods=["POST", "GET", "DELETE"])
async def reject_slash():
    # Do not redirect a credential-bearing request or change REST slash handling.
    raise HTTPException(404, "Use /mcp")
