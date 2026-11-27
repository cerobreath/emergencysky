import asyncio
import sqlite3
import time

import h3
import pytest

from threatmap.bot import RecordingSender
from threatmap import animation
from threatmap.delivery import DeliveryQueue, RateLimiter
from threatmap.models import TargetStatus
from threatmap.store import MIGRATIONS, SCHEMA, SCHEMA_VERSION, Store
from threatmap.targeting import TargetedDelivery
from threatmap.users import Users


@pytest.fixture
def subscribers(track):
    store = Store(":memory:")
    users = Users(store, 0)
    for chat, position in ((1, track.last.latlon), (2, (0, 0))):
        users.join(chat)
        users.set_location(chat, *position)
        users.update(chat, sensitivity="sensitive")
    yield users
    store.db.close()


def make_delivery(users, clock, sender=None):
    sender = sender or RecordingSender()
    queue = DeliveryQueue(RateLimiter(clock, clock.sleep))
    return TargetedDelivery(users, sender, queue=queue), sender


def test_first_alert_loud_then_edit_same_animation_and_end_caption(track, subscribers, fake_clock):
    delivery, sender = make_delivery(subscribers, fake_clock)

    async def run():
        delivery.update([track], track.updated_ts)
        await delivery.queue.drain()
        delivery.update([track], track.updated_ts)
        await delivery.queue.drain()
        track.updated_ts += 60
        delivery.update([track], track.updated_ts)
        await delivery.queue.drain()
        track.closed = True
        delivery.update([track], track.updated_ts)
        await delivery.queue.drain()
        delivery.update([track], track.updated_ts + 60)
        await delivery.queue.drain()

    asyncio.run(run())
    assert len(sender.sent) == 1
    message = sender.sent[0]
    assert message["chat"] == 1
    assert message["silent"] is False
    assert message["animation"]
    assert len(message["edits"]) == 2
    assert message["text"].warning["data"]["revision"] == 1
    assert message["edits"][0].warning["data"]["revision"] == 2
    assert "не скасування офіційної" in message["edits"][1]
    state = subscribers.store.delivery(1, track.id)
    assert (state["message_id"], state["revision"], state["ended"]) == (1, 3, 1)
    assert subscribers.get(1).last_alert_ts == track.created_ts + 60
    assert subscribers.store.delivery(2, track.id) is None


@pytest.mark.parametrize("ending", ["lost", "expired", "outside"])
def test_warning_ends_when_lost_stale_or_subscriber_leaves_zone(ending, track, subscribers, fake_clock):
    delivery, sender = make_delivery(subscribers, fake_clock)

    async def run():
        delivery.update([track], track.updated_ts)
        await delivery.queue.drain()
        now = track.updated_ts
        if ending == "lost":
            track.status = TargetStatus.LOST
        elif ending == "expired":
            now += 20 * 60
        else:
            subscribers.set_location(1, 0, 0)
        delivery.update([track], now)
        await delivery.queue.drain()

    asyncio.run(run())
    assert len(sender.sent[0]["edits"]) == 1
    assert subscribers.store.delivery(1, track.id)["ended"]


def test_pending_first_alert_is_cancelled_if_track_ends(track, subscribers, fake_clock):
    delivery, sender = make_delivery(subscribers, fake_clock)
    delivery.update([track], track.updated_ts)
    track.closed = True
    delivery.update([track], track.updated_ts)
    asyncio.run(delivery.queue.drain())
    assert sender.sent == []


@pytest.mark.parametrize("failure", ["encoder", "timeout"])
def test_png_fallback_sends_and_edits_when_animation_fails(failure, track, subscribers, fake_clock, monkeypatch):
    calls = []

    def render(*args):
        if failure == "timeout":
            time.sleep(0.1)
            return b"too late"
        raise FileNotFoundError("ffmpeg unavailable")

    monkeypatch.setattr(animation, "render_animation", render)
    sender = RecordingSender(on_delivery=lambda action, *args: calls.append(action))
    delivery, _ = make_delivery(subscribers, fake_clock, sender)
    if failure == "timeout":
        delivery.animations.timeout = 0.02

    async def run():
        delivery.update([track], track.updated_ts)
        await delivery.queue.drain()
        track.updated_ts += 60
        delivery.update([track], track.updated_ts)
        await delivery.queue.drain()

    asyncio.run(run())
    assert calls == ["send_photo", "edit_photo"]
    assert sender.sent[0]["photo"] > 1000
    assert sender.sent[0]["silent"] is False
    assert subscribers.store.delivery(1, track.id)["revision"] == 2


def test_restart_reuses_saved_message_and_revision(track, subscribers, fake_clock):
    first, sender = make_delivery(subscribers, fake_clock)
    first.update([track], track.updated_ts)
    asyncio.run(first.queue.drain())
    restarted, sender = make_delivery(subscribers, fake_clock, sender)
    track.updated_ts += 60
    restarted.update([track], track.updated_ts)
    asyncio.run(restarted.queue.drain())
    assert len(sender.sent) == 1
    assert len(sender.sent[0]["edits"]) == 1
    assert subscribers.store.delivery(1, track.id)["revision"] == 2


def test_v7_database_migration_preserves_users_and_creates_backup(tmp_path):
    path = tmp_path / "subscribers.sqlite3"
    db = sqlite3.connect(path)
    db.executescript(SCHEMA)
    for version, migration in MIGRATIONS.items():
        if version < 8:
            db.executescript(migration)
    db.execute("INSERT INTO bot_users(chat_id,role) VALUES(1,'user')")
    db.execute("PRAGMA user_version=7")
    db.commit()
    db.close()
    store = Store(path)
    users = Users(store, 0)
    users.set_location(1, 51.4941, 31.29433, "UA7410013")
    users.update(1, sensitivity="direct", quiet_start="22:00", quiet_end="07:00")
    saved = users.get(1)
    assert saved.h3_r10 == h3.latlng_to_cell(saved.latitude, saved.longitude, 10)
    assert saved.sensitivity == "direct"
    assert saved.hromada_pcode == "UA7410013"
    assert store.q("PRAGMA user_version")[0][0] == SCHEMA_VERSION
    assert path.with_name(path.name + f".pre-v{SCHEMA_VERSION}.bak").exists()
    store.db.close()
    reopened = Store(path)
    assert Users(reopened, 0).get(1).quiet_end == "07:00"
    reopened.db.close()
