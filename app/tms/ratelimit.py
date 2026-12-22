"""A sliding-window rate limiter: at most `limit` calls in any `window` seconds.

The TMS allows 30 requests per minute *per API key*, so we keep one limiter per key.
`clock` and `sleep` can be swapped out in tests so they run instantly.
"""
import asyncio
import time
from collections import deque
from typing import Awaitable, Callable


class RateLimiter:
    def __init__(
        self,
        limit: int,
        window: float = 60.0,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ):
        self.limit = limit
        self.window = window
        self._clock = clock
        self._sleep = sleep
        self._calls: deque[float] = deque()
        self._lock = asyncio.Lock()

    async def acquire(self) -> None:
        """Wait until a request is allowed, then record it."""
        async with self._lock:
            while True:
                now = self._clock()
                # Forget calls that have left the window.
                while self._calls and now - self._calls[0] >= self.window:
                    self._calls.popleft()
                if len(self._calls) < self.limit:
                    self._calls.append(now)
                    return
                # Wait until the oldest call leaves the window.
                await self._sleep(self.window - (now - self._calls[0]))

    async def pause(self, seconds: float) -> None:
        """Server said 429: block everyone using this key for `seconds`."""
        async with self._lock:
            await self._sleep(seconds)
