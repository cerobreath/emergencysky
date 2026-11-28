import asyncio

import pytest

from threatmap.delivery import DeliveryQueue, RateLimiter, RetryAfter


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    async def sleep(self, delay):
        assert delay >= 0
        self.now += delay


def test_queue_prioritises_eta_then_risk_and_sends_edits_after_warnings():
    clock = Clock()
    queue = DeliveryQueue(RateLimiter(clock, clock.sleep))
    order = []
    for chat, eta, tier, revision in [(1, 10, 0, False), (2, 5, 2, False), (3, 5, 0, False), (4, 0, 0, True)]:
        async def operation(chat=chat):
            order.append(chat)
        queue.put((chat, 1), chat, eta, tier, operation, revision)
    asyncio.run(queue.drain())
    assert order == [3, 2, 1, 4]


def test_queue_global_and_chat_limits_and_no_blocking_behind_busy_chat():
    clock = Clock()
    queue = DeliveryQueue(RateLimiter(clock, clock.sleep))
    sent = []
    for number in range(30):
        chat = 1 if number < 2 else number
        async def operation(chat=chat):
            sent.append((chat, clock()))
        queue.put((chat, number), chat, number, 0, operation)
    asyncio.run(queue.drain())
    times = [when for _, when in sent]
    assert all(b - a >= 1 / 25 - 1e-9 for a, b in zip(times, times[1:], strict=False))
    chat_times = [when for chat, when in sent if chat == 1]
    assert chat_times[1] - chat_times[0] >= 1 - 1e-9
    assert sent[1][0] != 1
    assert all(sum(t <= moment < t + 1 - 1e-9 for moment in times) <= 25 for t in times)


def test_429_retries_without_losing_job_and_pauses_other_chats():
    clock = Clock()
    queue = DeliveryQueue(RateLimiter(clock, clock.sleep))
    attempts, sent = [], []

    async def retrying():
        attempts.append(clock())
        if len(attempts) == 1:
            raise RetryAfter(3)
        sent.append((1, clock()))

    async def other():
        sent.append((2, clock()))

    queue.put((1, 1), 1, 1, 0, retrying)
    queue.put((2, 1), 2, 2, 0, other)
    asyncio.run(queue.drain())
    assert attempts == pytest.approx([0, 3])
    assert sent[1][1] >= 3.04 - 1e-9
    assert not queue.pending


def test_newer_pending_revision_replaces_older_and_cancellation_drops_it():
    clock = Clock()
    queue = DeliveryQueue(RateLimiter(clock, clock.sleep))
    sent = []

    async def old():
        sent.append("old")

    async def new():
        sent.append("new")

    queue.put((1, 1), 1, 5, 0, old)
    queue.put((1, 1), 1, 5, 0, new)
    queue.put((2, 1), 2, 5, 0, old)
    queue.cancel((2, 1))
    asyncio.run(queue.drain())
    assert sent == ["new"]


def test_failed_job_does_not_stop_delivery_to_other_subscribers():
    clock = Clock()
    queue = DeliveryQueue(RateLimiter(clock, clock.sleep))
    sent = []

    async def failing():
        raise OSError("temporary transport failure")

    async def succeeding():
        sent.append("received")

    queue.put((1, 1), 1, 1, 0, failing)
    queue.put((2, 1), 2, 2, 0, succeeding)
    asyncio.run(queue.drain())
    assert sent == ["received"]
    assert not queue.pending
