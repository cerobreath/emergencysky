import asyncio
from pathlib import Path
from datetime import datetime, timezone

import pytest

from threatmap.demo import parse_subscriber, replay
from threatmap import confirmation, demo

SYNTHETIC_RAID = Path(__file__).resolve().parents[1] / "examples" / "synthetic-raid"


def test_synthetic_raid_delivers_only_to_inside_fake_subscriber(fake_clock):
    result = asyncio.run(replay(
        "2030-01-16 12:15", "2030-01-16 12:55", 10,
        fake_subscribers=[(51.4941, 31.29433, "sensitive"), (49.84, 24.03, "sensitive")],
        clock=fake_clock, sleep=fake_clock.sleep, exports=SYNTHETIC_RAID,
    ))
    assert result.messages > 0
    assert result.sender.sent
    assert {row["chat"] for row in result.sender.sent} == {-1}
    warnings = [row for row in result.sender.sent if "animation" in row or "photo" in row]
    cards = [row for row in result.sender.sent if row["text"].startswith("🛰")]
    assert all(row["silent"] is False for row in warnings)
    assert len(cards) == 1
    assert cards[0]["silent"] is True
    assert cards[0]["reply_to"] in [result.sender.sent.index(row) + 1 for row in warnings]
    assert "на перевірці" in cards[0]["text"]
    assert "51.49" not in cards[0]["text"] and "31.29" not in cards[0]["text"]
    assert len(result.confirmations) == 1
    assert result.confirmations[0]["data"]["area"] == "Чернігів"
    explosion = result.store.q("SELECT * FROM explosions")[0]
    assert explosion["alert_track_id"] is not None
    assert result.confirmations[0]["data"]["event_utc"] == datetime.fromtimestamp(explosion["ts"], timezone.utc).isoformat()
    assert sum(len(row["edits"]) for row in result.sender.sent) > 0
    assert fake_clock() >= 240
    assert not result.store.q("SELECT * FROM llm_calls")
    result.store.db.close()


@pytest.mark.parametrize("mode", ["fake", "real"])
def test_demo_confirmation_mode_selects_runner(mode, fake_clock, monkeypatch):
    calls = []

    def runner(lat, lon, event, area):
        calls.append((lat, lon, event, area))
        return confirmation.Confirmation(event.isoformat(), area)

    if mode == "fake":
        monkeypatch.setattr(demo, "fake_confirm", runner)
    else:
        monkeypatch.setattr(demo, "guarded_confirm", runner)
    result = asyncio.run(replay(
        "2030-01-16 12:15", "2030-01-16 12:55", 1000,
        fake_subscribers=[(51.5, 31.29, "standard"), (50.59, 32.39, "direct")],
        clock=fake_clock, sleep=fake_clock.sleep, confirmation=mode, exports=SYNTHETIC_RAID,
    ))
    assert len(calls) == 1
    assert len(result.confirmations) == 1
    cards = [row for row in result.sender.sent if row["text"].startswith("🛰")]
    assert len(cards) == 1
    assert (cards[0]["chat"], cards[0]["silent"]) == (-1, True)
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
