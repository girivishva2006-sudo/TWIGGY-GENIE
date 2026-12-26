"""Authenticated, bounded SSE updates for simulated orders."""
import asyncio
import json
from time import monotonic
from threading import Lock

import anyio
from fastapi import HTTPException
from starlette.responses import StreamingResponse

from ..core.security import token_subject
from ..models.user import User
from ..services import orders

POLL_SECONDS = 10
STREAM_SECONDS = 60

MAX_STREAMS = 20
MAX_PER_OWNER = 2
SEND_TIMEOUT = 15

_connections = {}
_connection_lock = Lock()


def acquire(owner):
    with _connection_lock:
        if (sum(_connections.values()) >= MAX_STREAMS or
                _connections.get(owner, 0) >= MAX_PER_OWNER):
            raise HTTPException(
                429, "Too many tracking connections",
                headers={"Retry-After": "10"},
            )
        _connections[owner] = _connections.get(owner, 0) + 1


def release(owner):
    with _connection_lock:
        count = _connections.get(owner, 0)
        if count <= 1:
            _connections.pop(owner, None)
        else:
            _connections[owner] = count - 1



def snapshot(factory, owner, token):
    try:
        if token_subject(token) != owner:
            return None
    except Exception:
        return None

    with factory() as db:
        user = db.get(User, owner)
        if user is None:
            return None

        return orders.tracking_snapshot(db, user)


def frame(event, data):
    return (
        f"event: {event}\n"
        f"data: {json.dumps(data, separators=(',', ':'))}\n\n"
    )


async def frames(factory, owner, token):
    deadline = monotonic() + STREAM_SECONDS
    previous = None

    while monotonic() < deadline:
        try:
            rows = await anyio.to_thread.run_sync(
                snapshot, factory, owner, token
            )
        except Exception:
            yield frame("tracking_error", {"code": "storage_unavailable"})
            return

        if rows is None:
            yield frame("session_expired", {})
            return

        current = {row["order_id"]: row["status"] for row in rows}

        if previous is None:
            yield frame("order_snapshot", rows)
        else:
            for row in rows:
                if previous.get(row["order_id"]) != row["status"]:
                    yield frame("order_status", row)

        previous = current
        yield ": heartbeat\n\n"
        await asyncio.sleep(POLL_SECONDS)


class OrderStream(StreamingResponse):
    async def __call__(self, scope, receive, send):
        acquire(self.owner)
        try:
            async with anyio.create_task_group() as group:
                async def watch():
                    await self.listen_for_disconnect(receive)
                    group.cancel_scope.cancel()

                async def send_bounded(message):
                    with anyio.fail_after(SEND_TIMEOUT):
                        await send(message)

                group.start_soon(watch)
                try:
                    await self.stream_response(send_bounded)
                except (TimeoutError, OSError):
                    pass
                finally:
                    group.cancel_scope.cancel()
        finally:
            release(self.owner)


def order_stream(factory, owner, token):
    response = OrderStream(
        frames(factory, owner, token),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-store, no-transform",
            "X-Accel-Buffering": "no",
            "X-Content-Type-Options": "nosniff",
        },
    )
    response.owner = owner
    return response
