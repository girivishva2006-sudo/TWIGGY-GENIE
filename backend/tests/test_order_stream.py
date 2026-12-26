"""G3 order tracking SSE regression tests."""
import asyncio
import json
from datetime import timedelta

from sqlalchemy.orm import sessionmaker

from backend.app.api import order_stream as live
from .test_commerce import shop, data, auth, add, preview, key, PLACE


URL = "/api/orders/stream"


def create_order(shop):
    assert add(shop).is_success
    response = shop.post(PLACE, json=key(preview(shop)))
    assert response.status_code == 201
    return response.json()


def events(response):
    result = []
    for frame in response.text.split("\n\n"):
        if frame.startswith("event: "):
            name, payload = frame.splitlines()
            result.append((name[7:], json.loads(payload[6:])))
    return result


def test_authentication(client):
    assert client.get(URL).status_code == 401
    assert client.get(
        URL, headers={"Authorization": "Bearer invalid"}
    ).status_code == 401


def test_snapshot_and_isolation(shop, monkeypatch):
    order = create_order(shop)
    monkeypatch.setattr(live, "STREAM_SECONDS", 0.1)
    monkeypatch.setattr(live, "POLL_SECONDS", 0.2)

    response = shop.get(URL)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["x-accel-buffering"] == "no"
    assert "no-store" in response.headers["cache-control"]

    assert events(response) == [
        ("order_snapshot", [
            {"order_id": order["id"], "status": "PLACED"}
        ])
    ]

    assert events(shop.get(URL, headers=auth(shop))) == [
        ("order_snapshot", [])
    ]

    for private in ("confirmation_id", "address", "token", "fingerprint"):
        assert private not in response.text


def test_status_changes_without_duplicates(shop, engine, monkeypatch):
    monkeypatch.setattr(live, "POLL_SECONDS", 0)
    order = create_order(shop)
    owner = shop.get("/api/auth/me").json()["id"]
    from uuid import UUID

    token = shop.headers["Authorization"].split(" ", 1)[1]
    factory = sessionmaker(bind=engine, expire_on_commit=False)

    async def verify():
        stream = live.frames(factory, UUID(owner), token)
        try:
            initial = await anext(stream)
            assert "order_snapshot" in initial
            assert order["id"] in initial
            assert "PLACED" in initial
            assert (await anext(stream)).startswith(": heartbeat")

            shop.clock[0] += timedelta(minutes=1)
            accepted = await anext(stream)
            assert "order_status" in accepted
            assert "ACCEPTED" in accepted

            assert (await anext(stream)).startswith(": heartbeat")
            assert (await anext(stream)).startswith(": heartbeat")

            shop.clock[0] += timedelta(minutes=2)
            preparing = await anext(stream)
            assert "order_status" in preparing
            assert "PREPARING" in preparing

            assert (await anext(stream)).startswith(": heartbeat")
            shop.clock[0] += timedelta(days=1)
            delivered = await anext(stream)
            assert "order_status" in delivered
            assert "DELIVERED" in delivered
        finally:
            await stream.aclose()

    asyncio.run(verify())


def test_invalid_session_stops_stream():
    from uuid import uuid4

    async def verify():
        stream = live.frames(None, uuid4(), "invalid-token")
        try:
            assert "session_expired" in await anext(stream)
        finally:
            await stream.aclose()

    asyncio.run(verify())



def test_per_owner_connection_limit():
    import pytest
    from uuid import uuid4
    from fastapi import HTTPException

    owner = uuid4()
    live.acquire(owner)
    live.acquire(owner)

    try:
        with pytest.raises(HTTPException) as exc:
            live.acquire(owner)
        assert exc.value.status_code == 429
    finally:
        live.release(owner)
        live.release(owner)

    assert owner not in live._connections


def test_global_connection_limit(monkeypatch):
    import pytest
    from uuid import uuid4
    from fastapi import HTTPException

    monkeypatch.setattr(live, "MAX_STREAMS", 2)
    first, second, third = uuid4(), uuid4(), uuid4()

    live.acquire(first)
    live.acquire(second)

    try:
        with pytest.raises(HTTPException) as exc:
            live.acquire(third)
        assert exc.value.status_code == 429
    finally:
        live.release(first)
        live.release(second)

    live.acquire(third)
    live.release(third)
    assert third not in live._connections


def test_connection_released_after_stream(shop, monkeypatch):
    from uuid import UUID

    owner = UUID(shop.get("/api/auth/me").json()["id"])

    monkeypatch.setattr(live, "STREAM_SECONDS", 0.1)
    monkeypatch.setattr(live, "POLL_SECONDS", 0.2)

    for _ in range(3):
        assert shop.get(URL).status_code == 200
        assert owner not in live._connections



def test_abrupt_disconnect_releases_connection(monkeypatch):
    from uuid import uuid4

    owner = uuid4()

    monkeypatch.setattr(live, "snapshot", lambda *args: [])
    monkeypatch.setattr(live, "POLL_SECONDS", 10)

    async def verify():
        started = asyncio.Event()

        async def receive():
            await started.wait()
            return {"type": "http.disconnect"}

        async def send(message):
            if message["type"] == "http.response.body":
                started.set()

        response = live.order_stream(None, owner, "test-token")

        await asyncio.wait_for(
            response(
                {"type": "http", "asgi": {"spec_version": "2.4"}},
                receive,
                send,
            ),
            timeout=2,
        )

        assert owner not in live._connections

    asyncio.run(verify())


def test_stalled_send_releases_connection(monkeypatch):
    from uuid import uuid4

    owner = uuid4()

    monkeypatch.setattr(live, "SEND_TIMEOUT", 0.05)

    async def verify():
        async def receive():
            await asyncio.Event().wait()

        async def send(message):
            await asyncio.Event().wait()

        response = live.order_stream(None, owner, "test-token")

        await asyncio.wait_for(
            response(
                {"type": "http", "asgi": {"spec_version": "2.4"}},
                receive,
                send,
            ),
            timeout=2,
        )

        assert owner not in live._connections

    asyncio.run(verify())
