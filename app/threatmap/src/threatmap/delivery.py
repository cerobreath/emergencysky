from __future__ import annotations

import asyncio
import heapq
import itertools
import logging
import math
import time
from dataclasses import dataclass, field
from collections.abc import Awaitable, Callable

log = logging.getLogger(__name__)


class RetryAfter(Exception):
    def __init__(self, seconds: float):
        self.seconds = max(0.0, float(seconds))
        super().__init__("Telegram rate limit")


class RateLimiter:
    def __init__(self, clock=time.monotonic, sleep=asyncio.sleep):
        self.clock, self.sleep = clock, sleep
        self.global_next = 0.0
        self.chat_next: dict[int, float] = {}
        self.lock = asyncio.Lock()

    def ready_at(self, chat: int) -> float:
        return max(self.global_next, self.chat_next.get(chat, 0.0))

    async def acquire(self, chat: int) -> None:
        while True:
            async with self.lock:
                now = self.clock()
                delay = self.ready_at(chat) - now
                if delay <= 1e-9:
                    self.global_next = now + 1 / 25
                    self.chat_next[chat] = now + 1
                    return
            await self.sleep(delay)

    def defer(self, seconds: float) -> None:
        self.global_next = max(self.global_next, self.clock() + seconds)


@dataclass(order=True)
class DeliveryJob:
    priority: tuple
    sequence: int
    key: tuple = field(compare=False)
    chat: int = field(compare=False)
    operation: Callable[[], Awaitable[None]] = field(compare=False)


class DeliveryQueue:
    def __init__(self, limiter: RateLimiter | None = None, transport_limited: bool = False):
        self.limiter = limiter or RateLimiter()
        self.transport_limited = transport_limited
        self.heap: list[DeliveryJob] = []
        self.pending: dict[tuple, DeliveryJob] = {}
        self.sequence = itertools.count()
        self.wake = asyncio.Event()
        self.lock = asyncio.Lock()

    def put(self, key: tuple, chat: int, eta: float, tier: int, operation, revision: bool = False) -> None:
        eta = eta if math.isfinite(eta) else math.inf
        job = DeliveryJob((int(revision), eta, tier), next(self.sequence), key, chat, operation)
        self.pending[key] = job
        heapq.heappush(self.heap, job)
        self.wake.set()

    def cancel(self, key: tuple) -> None:
        self.pending.pop(key, None)

    async def drain(self) -> None:
        async with self.lock:
            while self.pending:
                jobs = []
                while self.heap:
                    job = heapq.heappop(self.heap)
                    if self.pending.get(job.key) is job:
                        jobs.append(job)
                now = self.limiter.clock()
                ready = [job for job in jobs if self.limiter.ready_at(job.chat) <= now + 1e-9]
                if not ready:
                    self.heap = jobs
                    heapq.heapify(self.heap)
                    await self.limiter.sleep(max(0.0, min(self.limiter.ready_at(job.chat) for job in jobs) - now))
                    continue
                selected = min(ready)
                for job in jobs:
                    if job is not selected:
                        heapq.heappush(self.heap, job)
                if not self.transport_limited:
                    await self.limiter.acquire(selected.chat)
                if self.pending.get(selected.key) is not selected:
                    continue
                try:
                    await selected.operation()
                except RetryAfter as error:
                    self.limiter.defer(error.seconds)
                    if self.pending.get(selected.key) is selected:
                        heapq.heappush(self.heap, selected)
                    continue
                except Exception as error:
                    if self.pending.get(selected.key) is selected:
                        self.pending.pop(selected.key)
                    log.error("alert delivery failed (%s)", type(error).__name__)
                    continue
                if self.pending.get(selected.key) is selected:
                    self.pending.pop(selected.key)
            self.heap.clear()

    async def run(self) -> None:
        while True:
            await self.wake.wait()
            self.wake.clear()
            await self.drain()
