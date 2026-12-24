from collections import OrderedDict, deque
from math import ceil
from threading import Lock
from time import monotonic

from fastapi import HTTPException, Request


class RateLimiter:
    def __init__(self, max_keys=10000, clock=monotonic):
        self.max_keys = max_keys
        self.clock = clock
        self._entries = OrderedDict()
        self._lock = Lock()

    def check(self, scope, identity, limit, window=60):
        if limit <= 0:
            return

        key = (scope, identity)

        with self._lock:
            now = self.clock()
            cutoff = now - window

            if key not in self._entries:
                if len(self._entries) >= self.max_keys:
                    expired = [
                        k for k, timestamps in self._entries.items()
                        if not timestamps or timestamps[-1] <= cutoff
                    ]
                    for k in expired:
                        del self._entries[k]

                if len(self._entries) >= self.max_keys:
                    raise HTTPException(
                        429,
                        "Too many requests",
                        headers={"Retry-After": str(window)},
                    )

                self._entries[key] = deque()

            timestamps = self._entries[key]

            while timestamps and timestamps[0] <= cutoff:
                timestamps.popleft()

            if len(timestamps) >= limit:
                retry_after = max(
                    1, ceil(timestamps[0] + window - now)
                )
                raise HTTPException(
                    429,
                    "Too many requests",
                    headers={"Retry-After": str(retry_after)},
                )

            timestamps.append(now)
            self._entries.move_to_end(key)

    def clear(self):
        with self._lock:
            self._entries.clear()


limiter = RateLimiter()


def client_identity(request: Request) -> str:
    return request.client.host if request.client else "unknown"
