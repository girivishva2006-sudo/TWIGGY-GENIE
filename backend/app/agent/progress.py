"""One bounded progress channel per streaming turn. No model or tool arguments."""
import asyncio
from time import monotonic
from uuid import UUID, uuid4

from ..schemas.agent import ToolTrace
from ..schemas.commerce import Basket
from ..schemas.stream import CartUpdated, Payload, ToolCompleted, ToolStarted
from ..services.catalog import CommerceError


class Progress:
    def __init__(self, cid: UUID | None):
        self.cid = cid or uuid4()
        self.token = uuid4()
        self.loop = asyncio.get_running_loop()
        self.queue: asyncio.Queue[Payload] = asyncio.Queue(maxsize=16)
        self.services: list[ToolTrace] = []
        self.cart: Basket | None = None

    async def emit(self, event: Payload):
        await self.queue.put(event)

    def service(self, name, function, *args, **kwargs):
        """Direct checkout worker: at most two starts, before any graph events.
        Never wait for network backpressure while holding the transaction.
        """
        self.loop.call_soon_threadsafe(self.queue.put_nowait, ToolStarted(tool=name))
        start = monotonic()
        code = "operation_failed"
        try:
            value = function(*args, **kwargs)
            code = None
            return value
        except CommerceError as exc:
            code = exc.code
            raise
        finally:
            self.services.append(ToolTrace(tool=name, ok=code is None, code=code,
                                           latency_ms=round((monotonic() - start) * 1000)))

    async def committed(self):
        # Savepoint releases alone do not guarantee a durable checkout.
        for trace in self.services:
            await self.emit(ToolCompleted(trace=trace))
        if self.cart is not None:
            await self.emit(CartUpdated(cart=self.cart))
