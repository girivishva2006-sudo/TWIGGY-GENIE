"""POST SSE transport; the conversation service remains the only turn runner."""
import asyncio
import json
from uuid import UUID

import anyio
from fastapi import HTTPException
from sqlalchemy.exc import SQLAlchemyError
from starlette.responses import StreamingResponse

from ..agent.conversations import converse, release_stream, reserve_stream
from ..agent.memory import visible
from ..agent.progress import Progress
from ..core.database import settings
from ..schemas.stream import (
    ApprovalRequired, Completed, Error, ResponseDelta, Started, Status, StreamEvent,
)

HEARTBEAT = 10
SEND_TIMEOUT = 15


def _safe_fields(value, field=None):
    # All results are already projected by the registry or the approval handler.
    # Keep public resource IDs, but redact credential-like catalog/address text.
    if isinstance(value, list):
        return [_safe_fields(item) for item in value]
    if isinstance(value, dict):
        return {k: _safe_fields(v, k) for k, v in value.items()
                if k not in {"confirmation_id", "description", "fingerprint"}}
    if isinstance(value, str):
        if field in {"id", "order_id"} and len(value) == 36:
            return str(UUID(value))
        return visible(value)
    return value


def _public_response(result):
    # Redact before splitting, not per delta. Preserve server-issued order IDs.
    check = result.response
    for entry in result.results:
        if entry["tool"] in ("place_order", "track_order", "cancel_order"):
            check = check.replace(str(entry["data"]["id"]), "")
    return result.response if visible(check) == check else "[private content omitted]"


class ChatStream(StreamingResponse):
    media_type = "text/event-stream"

    def __init__(self, owner, data, provider):
        self.owner, self.data, self.provider = owner, data, provider
        self.events = Progress(data.conversation_id)
        self.sequence = 0
        self.finished = False
        super().__init__(self.frames(), media_type="text/event-stream", headers={
            "Cache-Control": "no-store, no-transform",
            "X-Accel-Buffering": "no",
            "X-Content-Type-Options": "nosniff",
        })

    def frame(self, payload):
        self.sequence += 1
        event = StreamEvent(sequence=self.sequence, conversation_id=self.events.cid, data=payload)
        body = event.model_dump(mode="json")
        data = body["data"]
        for key in ("cart", "approval"):
            if key in data:
                data[key] = _safe_fields(data[key])
        if data.get("result"):
            result = data["result"]
            result["results"] = _safe_fields(result["results"])
            result["approval"] = _safe_fields(result["approval"])
        encoded = json.dumps(body, separators=(",", ":"), allow_nan=False)
        return f"id: {self.sequence}\nevent: {payload.type}\ndata: {encoded}\n\n"

    async def produce(self):
        emit = self.events.emit
        try:
            await emit(Status(phase="processing"))
            with anyio.fail_after(settings.agent_turn_timeout + 5):
                result = await converse(self.owner, self.data, self.provider, self.events)
            self.finished = True
            if result.approval and result.approval.required_action:
                await emit(ApprovalRequired(approval=result.approval))
            text = _public_response(result)
            result = result.model_copy(update={"response": text})
            for offset in range(0, len(text), 160):
                await emit(ResponseDelta(text=text[offset:offset + 160]))
            terminal = Error(code=result.error, result=result) if result.error else Completed(result=result)
        except TimeoutError:
            terminal = Error(code="turn_timeout")
        except HTTPException as exc:
            terminal = Error(code="turn_conflict" if exc.status_code == 409 else "storage_unavailable")
        except Exception:
            terminal = Error(code="internal_error")
        await emit(terminal)

    async def frames(self):
        yield self.frame(Started())
        self.group.start_soon(self.produce)
        while True:
            try:
                payload = await asyncio.wait_for(self.events.queue.get(), timeout=HEARTBEAT)
            except TimeoutError:
                yield ": heartbeat\n\n"
                continue
            yield self.frame(payload)
            if isinstance(payload, (Completed, Error)):
                return

    async def __call__(self, scope, receive, send):
        # Listen even on ASGI 2.4, where send() may not report a dropped
        # connection until the next heartbeat. Bound stalled sends as well.
        async def watch():
            await self.listen_for_disconnect(receive)
            self.group.cancel_scope.cancel()

        async def send_bounded(message):
            with anyio.fail_after(SEND_TIMEOUT):
                await send(message)

        try:
            try:
                await anyio.to_thread.run_sync(reserve_stream, self.owner, self.data, self.events)
            except SQLAlchemyError:
                raise HTTPException(503, "Conversation storage unavailable") from None
            async with anyio.create_task_group() as group:
                self.group = group
                group.start_soon(watch)
                try:
                    await self.stream_response(send_bounded)
                except (TimeoutError, OSError):
                    pass  # The transport is no longer usable. Never rerun a turn.
                finally:
                    group.cancel_scope.cancel()
        finally:
            if not self.finished:
                with anyio.CancelScope(shield=True):
                    try:
                        await anyio.to_thread.run_sync(release_stream, self.owner, self.events)
                    except SQLAlchemyError:
                        # The existing expiring lease is the fallback during outages.
                        pass
