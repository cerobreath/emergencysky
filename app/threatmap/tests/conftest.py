import asyncio
import socket
from datetime import UTC, datetime

import pytest

from threatmap import config
from threatmap.models import PlaceRole, Valued
from threatmap.tracker import Track, TrackPoint


class FakeClock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    async def sleep(self, delay):
        self.now += delay
        await asyncio.sleep(0)


@pytest.fixture
def fake_clock():
    return FakeClock()


TEST_SOURCE_KINDS = {
    "alpha": "channel", "bravo": "channel", "charlie": "channel", "delta": "channel",
    "group": "group", "citychat": "city_chat",
    "news_a": "news", "news_b": "news", "news_c": "news", "news_d": "news", "news_e": "news",
}
TEST_SOURCE_WEIGHTS = {"alpha": 0.75, "bravo": 0.75}


@pytest.fixture(autouse=True)
def test_sources():
    config.configure_sources(TEST_SOURCE_KINDS, TEST_SOURCE_WEIGHTS)
    yield
    config.configure_sources(TEST_SOURCE_KINDS, TEST_SOURCE_WEIGHTS)


@pytest.fixture(autouse=True)
def forbid_network(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("network calls are forbidden in offline tests")

    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(socket.socket, "connect_ex", forbidden)
    monkeypatch.setattr(socket, "getaddrinfo", forbidden)


@pytest.fixture
def now():
    return int(datetime(2026, 11, 28, 12, 34, 56, tzinfo=UTC).timestamp())


@pytest.fixture
def track(now):
    return Track(
        id=7, created_ts=now - 60, updated_ts=now, type_candidates=["shahed"],
        points=[TrackPoint(now, 51.7, 31.3, "Ріпки", PlaceRole.AT, "alpha", "alpha:1")],
        stated_to=["Чернігів"], speed=Valued(180, "computed"), heading=Valued(180, "computed"),
        source_hits={"alpha": now}, msg_keys=["alpha:1"],
    )
