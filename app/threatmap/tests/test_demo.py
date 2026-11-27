import asyncio

import pytest

from threatmap.demo import parse_subscriber, replay


def test_november_16_demo_delivers_only_to_inside_fake_subscriber(fake_clock):
    result = asyncio.run(replay(
        "2030-01-16 12:15", "2030-01-16 12:55", 10,
        fake_subscribers=[(51.4941, 31.29433, "sensitive"), (49.84, 24.03, "sensitive")],
        clock=fake_clock, sleep=fake_clock.sleep,
    ))
    assert result.messages > 0
    assert result.sender.sent
    assert {row["chat"] for row in result.sender.sent} == {-1}
    assert all(row["silent"] is False for row in result.sender.sent)
    assert sum(len(row["edits"]) for row in result.sender.sent) > 0
    assert fake_clock() >= 240
    assert not result.store.q("SELECT * FROM llm_calls")
    result.store.db.close()


@pytest.mark.parametrize("speed", [0, -1, float("inf"), float("nan")])
def test_invalid_demo_speed_is_rejected(speed):
    with pytest.raises(ValueError, match="speed"):
        asyncio.run(replay("2030-01-16 12:15", "2030-01-16 12:55", speed))


def test_invalid_demo_window_is_rejected():
    with pytest.raises(ValueError, match="end"):
        asyncio.run(replay("2030-01-16 12:55", "2030-01-16 12:15"))


@pytest.mark.parametrize("value", ["51,31,bad", "nan,31,sensitive", "91,31,standard", "51,181,direct"])
def test_invalid_fake_subscriber_is_rejected(value):
    import argparse

    with pytest.raises(argparse.ArgumentTypeError):
        parse_subscriber(value)
