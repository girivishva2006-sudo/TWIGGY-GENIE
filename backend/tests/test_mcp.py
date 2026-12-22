import asyncio
import secrets
from concurrent.futures import ThreadPoolExecutor
from time import time
from uuid import uuid4

import jwt
from mcp import types

from backend.app.core.database import settings
from backend.app.mcp.server import authenticated_user_id, protocol
from .test_accounts import PROFILE, bearer, evaluation

HEADERS = {"Host": "localhost:8000", "Accept": "application/json, text/event-stream"}
INIT = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
    "protocolVersion": "2025-06-18", "capabilities": {},
    "clientInfo": {"name": "test", "version": "1"},
}}
LIST = {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}


def post(client, auth, body=INIT, **headers):
    return client.post("/mcp", json=body, headers={**HEADERS, **auth, **headers},
                       follow_redirects=False)


def test_eval_handshake_and_tools(client):
    auth = evaluation(client)
    response = post(client, auth, origin="http://localhost:8000")
    assert response.status_code == 200 and "mcp-session-id" not in response.headers
    result = response.json()["result"]
    assert result["protocolVersion"] == "2025-06-18"
    assert "tools" in result["capabilities"]
    version = {"MCP-Protocol-Version": result["protocolVersion"]}
    assert post(client, auth, {"jsonrpc": "2.0", "method": "notifications/initialized"},
                **version).status_code == 202
    assert post(client, auth, LIST, **version).json()["result"]["tools"] == []
    assert post(client, {}, LIST).status_code == 401


def test_regular_login(client):
    credentials = {"email": "mcp@example.com", "password": secrets.token_urlsafe()}
    assert client.post("/api/auth/signup", json=dict(PROFILE, name="Test", **credentials)).status_code == 201
    auth = bearer(client.post("/api/auth/login", json=credentials))
    assert post(client, auth).status_code == 200
    assert post(client, auth, LIST).json()["result"]["tools"] == []


def test_auth_failures(client):
    auth = evaluation(client)
    subject = client.get("/api/auth/me", headers=auth).json()["id"]
    now = int(time())
    claims = {"sub": subject, "iat": now - 120, "exp": now + 60}
    key = settings.jwt_secret.get_secret_value()
    for token in [jwt.encode(dict(claims, exp=now - 1), key),
                  jwt.encode(dict(claims, sub=str(uuid4())), key),
                  jwt.encode(claims, secrets.token_urlsafe(48)), "invalid", ""]:
        response = post(client, {"Authorization": "Bearer " + token})
        assert response.status_code == 401 and response.headers["www-authenticate"] == "Bearer"
    assert post(client, {"Authorization": "Basic invalid"}).status_code == 401
    for method in ("GET", "POST", "DELETE"):
        assert client.request(method, "/mcp", headers=HEADERS).status_code == 401


def test_origin_and_path(client):
    auth = evaluation(client)
    for origin in ("null", "https://untrusted.example", "http://localhost:8000.evil"):
        assert post(client, auth, origin=origin).status_code == 403
    assert post(client, auth, Host="other.example").status_code == 421
    for path in ("/mcp/", "/mcp/mcp"):
        assert client.post(path, headers={**HEADERS, **auth}, json=INIT,
                           follow_redirects=False).status_code == 404
    for method in ("GET", "DELETE"):
        assert client.request(method, "/mcp", headers={**HEADERS, **auth}).status_code == 405


def test_concurrent_identity(client, monkeypatch):
    # Observe the real SDK handler without registering a test tool or returning identities.
    identities = [evaluation(client), evaluation(client)]
    expected = {n: client.get("/api/auth/me", headers=h).json()["id"]
                for n, h in enumerate(identities, 1)}
    assert len(set(expected.values())) == 2
    seen = {}
    both = asyncio.Event()
    original = protocol.request_handlers[types.ListToolsRequest]

    async def observe(req):
        rpc_id = protocol.request_context.request_id
        before = authenticated_user_id()
        seen[rpc_id] = str(before)
        if len(seen) == 2:
            both.set()
        await asyncio.wait_for(both.wait(), timeout=5)
        assert authenticated_user_id() == before
        return await original(req)

    monkeypatch.setitem(protocol.request_handlers, types.ListToolsRequest, observe)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = [pool.submit(post, client, h, dict(LIST, id=n, params={"user_id": str(uuid4())}))
                   for n, h in enumerate(identities, 1)]
        for result in results:
            assert result.result().json()["result"]["tools"] == []
    assert seen == expected
