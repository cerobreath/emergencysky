import asyncio
import json
import sqlite3
import threading
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from threatmap import confirmation
from threatmap.bot import RecordingSender, SilentSender
from threatmap.delivery import DeliveryQueue, RateLimiter
from threatmap.explosions import ExplosionEvent
from threatmap.gazetteer import default_gazetteer
from threatmap.models import RawMessage
from threatmap.pipeline import Pipeline
from threatmap.store import MIGRATIONS, SCHEMA, SCHEMA_VERSION, Store
from threatmap.targeting import TargetedDelivery
from threatmap.users import Users


def fake_runner(tmp_path, zones, hotspots):
    def run(args):
        if args[0] == "fires":
            out = args[args.index("--out") + 1]
            open(out, "w").write(json.dumps({"features": hotspots}))
        else:
            from pathlib import Path
            out = Path(args[args.index("--out") + 1])
            out.mkdir(parents=True, exist_ok=True)
            (out / "zones.geojson").write_text(json.dumps({"features": zones}))
            (out / "manifest.json").write_text(json.dumps({"post_event_scenes": [{"acquired": "2030-01-17T04:10:52+00:00"}]}))
        return type("Result", (), {"returncode": 0})()
    return run


def test_card_has_no_coordinates_and_fuses_confidence(tmp_path, monkeypatch):
    monkeypatch.setattr(confirmation, "WORK_DIR", tmp_path)
    zone = {"properties": {"tracks_agree": 3, "tracks_total": 4, "max_abs_z": 5.0, "area_m2": 9000, "mean_db": 6.0}}
    hotspot = {"properties": {"time": "2030-01-16T19:12:00+00:00", "frp_mw": 12.0, "frp_uncertainty_mw": 2.0, "is_day": False}}
    monkeypatch.setattr(confirmation, "run_tool", fake_runner(tmp_path, [zone], [hotspot]))
    monkeypatch.setattr(confirmation, "WORK_DIR", tmp_path)
    result = confirmation.confirm(51.5100, 31.2900, datetime(2030, 1, 16, 10, 42, tzinfo=timezone.utc), "Чернігів")
    card = result.card()
    assert "51.52" not in card and "31.27" not in card
    assert "на перевірці" in card
    assert len(result.evidence) == 2
    assert 0.6 < result.confidence < 1


def test_small_zone_is_down_weighted(tmp_path, monkeypatch):
    monkeypatch.setattr(confirmation, "WORK_DIR", tmp_path)
    small = {"properties": {"tracks_agree": 4, "tracks_total": 4, "max_abs_z": 8.0, "area_m2": 600, "mean_db": 7.0}}
    big = {"properties": {"tracks_agree": 4, "tracks_total": 4, "max_abs_z": 8.0, "area_m2": 9000, "mean_db": 7.0}}
    monkeypatch.setattr(confirmation, "run_tool", fake_runner(tmp_path, [small], []))
    low = confirmation.confirm(51.5, 31.3, datetime(2030, 1, 16, tzinfo=timezone.utc), "a", ("s1",)).confidence
    monkeypatch.setattr(confirmation, "run_tool", fake_runner(tmp_path, [big], []))
    high = confirmation.confirm(51.5, 31.3, datetime(2030, 1, 16, tzinfo=timezone.utc), "b", ("s1",)).confidence
    assert low < high


def test_event_schema():
    c = confirmation.Confirmation("2030-01-16T10:42:00+00:00", "Чернігів")
    e = c.event()
    assert {"specversion", "type", "source", "id", "time", "data"} <= set(e)
    assert e["data"]["status"] == "pending_review"


@pytest.fixture
def delivery(fake_clock):
    store = Store(":memory:")
    users = Users(store, 0)
    users.join(1)
    users.set_location(1, 51.5, 31.29)
    users.join(2)
    users.set_location(2, 50.59, 32.39)
    queue = DeliveryQueue(RateLimiter(fake_clock, fake_clock.sleep))
    result = TargetedDelivery(users, RecordingSender(), queue=queue, confirmation_runner=confirmation.fake_confirm,
                              online_tiles=False)
    yield result
    store.db.close()


def test_slow_confirmation_does_not_block_pipeline_and_uses_gazetteer_area(delivery, now):
    started, release = threading.Event(), threading.Event()
    calls = []

    def runner(lat, lon, event, area):
        calls.append((lat, lon, event, area, threading.get_ident()))
        started.set()
        if not release.wait(5):
            raise TimeoutError("test runner was not released")
        return confirmation.fake_confirm(lat, lon, event, area)

    delivery.confirmations.runner = runner
    pipeline = Pipeline(delivery.store, SilentSender(), delivery=delivery)

    async def run():
        try:
            await pipeline.process(RawMessage("citychat", 1, now, "ВИБУХ"))
            assert delivery.store.q("SELECT * FROM explosions")
            assert await asyncio.to_thread(started.wait, 2)
            await pipeline.process(RawMessage("citychat", 2, now + 1, "ВИБУХ"))
            assert not delivery.store.q("SELECT * FROM confirmation_events")
        finally:
            release.set()
            await delivery.confirmations.wait()
        await delivery.queue.drain()

    main_thread = threading.get_ident()
    asyncio.run(run())
    assert len(calls) == 1
    area, _ = default_gazetteer().resolve("Чернігів")
    assert calls[0][:4] == (*area.latlon, datetime.fromtimestamp(now, timezone.utc), area.name)
    assert calls[0][4] != main_thread
    assert {item["chat"] for item in delivery.sender.sent} == {1}


def test_confirmation_is_queued_silent_and_replies_to_warning(delivery, now):
    delivery.store.save_delivery(1, 7, 123, 1, False, "warning", now - 10)
    explosion = ExplosionEvent(1, now, alert_track_id=7)

    async def run():
        delivery.confirmations.enqueue(explosion, default_gazetteer())
        delivery.confirmations.enqueue(explosion, default_gazetteer())
        delivery.store.save_delivery(1, 7, 123, 2, False, "later warning", now + 60)
        await delivery.confirmations.wait()
        assert delivery.sender.sent == []
        assert len(delivery.queue.pending) == 1
        delivery.confirmations.enqueue(explosion, default_gazetteer())
        await delivery.confirmations.wait()
        await delivery.queue.drain()

    asyncio.run(run())
    assert len(delivery.sender.sent) == 1
    card = delivery.sender.sent[0]
    assert (card["chat"], card["silent"], card["reply_to"]) == (1, True, 123)
    assert "Чернігів" in card["text"] and "на перевірці" in card["text"]
    assert "51.5" not in card["text"] and "31.29" not in card["text"]
    assert "51.4941" not in card["text"] and "31.29433" not in card["text"]
    events = delivery.store.q("SELECT event FROM confirmation_events")
    assert len(events) == 1
    assert json.loads(events[0]["event"])["data"]["event_utc"] == datetime.fromtimestamp(now, timezone.utc).isoformat()


@pytest.mark.parametrize("age,expected", [(0, True), (1800, True), (1801, False), (-1, False)])
def test_linked_recipients_require_recent_warning_for_same_track(delivery, now, age, expected):
    delivery.store.save_delivery(2, 7, 55, 1, False, "linked", now - age)
    delivery.store.save_delivery(1, 8, 66, 1, False, "other", now - 1)
    explosion = ExplosionEvent(1, now, alert_track_id=7)
    assert delivery.confirmations.recipients(explosion, (51.5, 31.3)) == ([(2, 55)] if expected else [])


def test_ending_warning_does_not_refresh_recipient_window(delivery, now):
    delivery.store.save_delivery(1, 7, 55, 1, False, "warning", now - 1801)
    delivery.store.save_delivery(1, 7, 55, 2, True, "end", now)
    assert delivery.confirmations.recipients(ExplosionEvent(1, now, alert_track_id=7), (51.5, 31.3)) == []
    assert delivery.last_warning(now) is None


def test_recent_ended_warning_remains_a_confirmation_recipient(delivery, now):
    delivery.store.save_delivery(1, 7, 55, 1, False, "warning", now - 1800)
    delivery.store.save_delivery(1, 7, 55, 2, True, "end", now)
    assert delivery.confirmations.recipients(ExplosionEvent(1, now, alert_track_id=7), (51.5, 31.3)) == [(1, 55)]


@pytest.mark.parametrize("distance,expected", [(14.99, True), (15, True), (15.01, False)])
def test_unlinked_recipients_use_15km_radius(delivery, now, distance, expected):
    center = (51.4941, 31.29433)
    delivery.users.set_location(1, center[0] + distance / 6371 * 180 / 3.141592653589793, center[1])
    assert delivery.confirmations.recipients(ExplosionEvent(1, now), center) == ([(1, None)] if expected else [])


@pytest.mark.parametrize("linked", [True, False])
def test_inactive_users_are_excluded(delivery, now, linked):
    delivery.store.save_delivery(1, 7, 55, 1, False, "warning", now)
    delivery.users.deactivate(1)
    explosion = ExplosionEvent(1, now, alert_track_id=7 if linked else None)
    assert delivery.confirmations.recipients(explosion, (51.5, 31.3)) == []


def test_deactivation_after_scheduling_prevents_card(delivery, now):
    async def run():
        delivery.confirmations.enqueue(ExplosionEvent(1, now), default_gazetteer())
        await delivery.confirmations.wait()
        delivery.users.deactivate(1)
        await delivery.queue.drain()

    asyncio.run(run())
    assert delivery.sender.sent == []


def test_cached_result_is_reused_and_event_time_separates_jobs(delivery, now):
    calls = []

    def runner(*args):
        calls.append(args)
        return confirmation.fake_confirm(*args)

    async def run():
        for timestamp in (now, now, now + 301):
            delivery.confirmations = confirmation.ConfirmationJobs(delivery, runner)
            delivery.confirmations.enqueue(ExplosionEvent(1, timestamp), default_gazetteer())
            await delivery.confirmations.wait()
            await delivery.queue.drain()

    asyncio.run(run())
    assert len(calls) == 2
    assert len(delivery.store.q("SELECT * FROM confirmation_events")) == 2


def test_failed_runner_leaves_pipeline_usable_and_can_retry(delivery, now, caplog):
    def failing_runner(*args):
        raise RuntimeError("runner failed")

    delivery.confirmations.runner = failing_runner

    async def run():
        explosion = ExplosionEvent(1, now)
        delivery.confirmations.enqueue(explosion, default_gazetteer())
        await delivery.confirmations.wait()
        assert not delivery.store.q("SELECT * FROM confirmation_events")
        assert not delivery.queue.pending
        delivery.confirmations.runner = confirmation.fake_confirm
        delivery.confirmations.enqueue(explosion, default_gazetteer())
        await delivery.confirmations.wait()
        await delivery.queue.drain()

    asyncio.run(run())
    assert "confirmation failed (RuntimeError)" in caplog.text
    assert len(delivery.sender.sent) == 1


@pytest.mark.parametrize("agent_commit", [False, True])
def test_pipeline_links_sent_subscriber_warning_and_schedules_confirmation(delivery, now, agent_commit):
    delivery.store.save_delivery(2, 7, 55, 1, False, "warning", now - 25 * 60)
    pipeline = Pipeline(delivery.store, SilentSender(), delivery=delivery)

    async def run():
        if agent_commit:
            commit = SimpleNamespace(changed=False, touched=[], explosions=[ExplosionEvent(1, now)])
            await pipeline._apply_commit(commit, now, 0)
        else:
            await pipeline.process(RawMessage("citychat", 1, now, "ВИБУХ"))
        await delivery.confirmations.wait()
        await delivery.queue.drain()

    asyncio.run(run())
    explosion = delivery.store.q("SELECT * FROM explosions")[0]
    assert explosion["alert_track_id"] == 7
    assert explosion["with_warning"] == 1
    assert [(row["chat"], row["reply_to"]) for row in delivery.sender.sent] == [(2, 55)]


def test_v8_migration_preserves_deliveries_and_persists_confirmation(tmp_path, now):
    path = tmp_path / "confirmations.sqlite3"
    db = sqlite3.connect(path)
    db.executescript(SCHEMA)
    for version, migration in MIGRATIONS.items():
        if version <= 8:
            db.executescript(migration)
    db.execute("INSERT INTO bot_users(chat_id) VALUES(1)")
    db.execute("INSERT INTO subscriber_deliveries VALUES(1,7,55,1,0,'warning',?)", (now,))
    db.execute("PRAGMA user_version=8")
    db.commit()
    db.close()
    store = Store(path)
    assert store.q("PRAGMA user_version")[0][0] == SCHEMA_VERSION
    assert store.delivery(1, 7)["warned_ts"] == now
    assert store.delivery(1, 7)["message_id"] == 55
    assert path.with_name(path.name + f".pre-v{SCHEMA_VERSION}.bak").exists()
    event = confirmation.Confirmation(datetime.fromtimestamp(now, timezone.utc).isoformat(), "Чернігів").event()
    store.save_confirmation(event)
    store.db.close()
    reopened = Store(path)
    assert reopened.confirmation(event["data"]["event_utc"], "Чернігів") == event
    reopened.db.close()


def test_default_runner_is_fake_without_opt_in(monkeypatch):
    monkeypatch.delenv("CONFIRMATION_RUNNER", raising=False)
    assert confirmation.default_runner() is confirmation.fake_confirm
    monkeypatch.setenv("CONFIRMATION_RUNNER", "real")
    assert confirmation.default_runner() is confirmation.guarded_confirm


def test_guarded_runner_respects_daily_caps(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(confirmation, "WORK_DIR", tmp_path)
    monkeypatch.setattr(confirmation, "confirm", lambda *a, **k: calls.append(a) or confirmation.Confirmation("t", "x"))
    monkeypatch.setenv("CONFIRMATION_S1", "1")
    monkeypatch.setenv("CONFIRMATION_MAX_REAL_PER_DAY", "5")
    monkeypatch.setenv("CONFIRMATION_MAX_PU_PER_DAY", "300")
    for minute in range(4):
        confirmation.guarded_confirm(51.5, 31.3 + minute, datetime(2030, 1, 16, 10, minute, tzinfo=timezone.utc), "a")
    assert len(calls) == 2


def test_guarded_runner_default_is_sentinel3_only(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(confirmation, "WORK_DIR", tmp_path)
    monkeypatch.delenv("CONFIRMATION_S1", raising=False)
    monkeypatch.setattr(confirmation, "confirm", lambda lat, lon, ev, area, sensors: seen.append(sensors) or confirmation.Confirmation("t", area))
    confirmation.guarded_confirm(51.5, 31.3, datetime(2030, 1, 16, tzinfo=timezone.utc), "a")
    assert seen == [("s3",)]
