import asyncio
import csv
import json
from dataclasses import asdict, replace
from datetime import datetime, timedelta
from types import SimpleNamespace

import h3
import pytest

from threatmap.bot import RecordingSender
from threatmap.cli import main
from threatmap.config import Settings
from threatmap.delivery import DeliveryQueue, RateLimiter
from threatmap.learning.harvest import KYIV, day_of
from threatmap.learning.job import paired_scores, run_daily
from threatmap.learning.online import SCORE_WINDOW, OnlineConformal, normalized_distance
from threatmap.learning.policy import TierPolicy, policies, promotion_gate, rollback
from threatmap.learning.promotion import DailyScore
from threatmap.live import next_learning_run
from threatmap.models import RawMessage
from threatmap.pipeline import Pipeline
from threatmap.risk import RiskModel
from threatmap.store import Store
from threatmap.targeting import TargetedDelivery
from threatmap.users import User, Users
from threatmap.warning import project_position, warning_ellipse


@pytest.fixture(autouse=True)
def learning_environment(monkeypatch):
    monkeypatch.delenv("LEARNING_ENABLED", raising=False)
    monkeypatch.delenv("LEARNING_PROMOTION", raising=False)


def advance(track, distance=5, seconds=60):
    point = track.last
    lat, lon = project_position(*point.latlon, distance, 180)
    track.points.append(replace(point, ts=point.ts + seconds, lat=lat, lon=lon,
                                msg_key=f"alpha:{len(track.points) + 1}"))
    track.updated_ts = track.last.ts


def improving_scores():
    start = datetime(2026, 9, 1)
    champion = [DailyScore((start + timedelta(days=i)).date().isoformat(), 0.3, 0.6, 0.4,
                           {"low": 0.6, "medium": 0.3, "high": 0.3}, 1, str(i)) for i in range(30)]
    challenger = [replace(row, brier=0.2, log_loss=0.4, expected_cost=0.3,
                          tier_costs={"low": 0.3, "medium": 0.3, "high": 0.3}) for row in champion]
    return champion, challenger


def test_online_conformal_uses_saved_prediction_and_survives_restart(tmp_path, track):
    path = tmp_path / "online.sqlite"
    store = Store(path)
    online = OnlineConformal(store)
    online.observe(track)
    previous = warning_ellipse(track)
    scale = online.scale
    advance(track, 80)
    expected = normalized_distance(previous, *track.last.latlon)
    online.observe(track)
    state = store.learning_state("conformal")
    assert state["scores"] == pytest.approx([expected])
    assert state["alpha_t"] == pytest.approx(0.1 + 0.005 * (0.1 - int(expected > scale)))
    event = json.loads(store.q("SELECT event FROM model_changes")[0]["event"])
    assert event["type"] == "ua.chernihiv.model.conformal.v1"
    assert event["specversion"] == "1.0"
    assert event["data"]["prediction_scale"] == scale
    store.db.close()
    reopened = Store(path)
    restored = OnlineConformal(reopened)
    assert reopened.learning_state("conformal") == state
    assert RiskModel(store=reopened).scale == restored.scale
    restored.observe(track)
    assert len(reopened.q("SELECT * FROM learning_feedback")) == 1
    advance(track)
    restored.observe(track)
    assert reopened.learning_state("conformal")["evaluated"] == 2


@pytest.mark.parametrize("score,multiplier", [(0.001, 0.8), (100000, 1.5)])
def test_conformal_scale_is_bounded_and_history_window_is_persistent(score, multiplier, track, tmp_path):
    path = tmp_path / "bounds.sqlite"
    store = Store(path)
    online = OnlineConformal(store)
    with store.learning_transaction():
        for index in range(SCORE_WINDOW + 5):
            online._update(track.id, str(index), track.updated_ts + index, score, online.scale)
    assert online.scale == pytest.approx(online.baseline * multiplier)
    assert len(store.learning_state("conformal")["scores"]) == SCORE_WINDOW
    assert len(store.q("SELECT * FROM model_changes")) == SCORE_WINDOW + 5
    store.db.close()
    store = Store(path)
    assert RiskModel(store=store).scale == pytest.approx(online.baseline * multiplier)
    with store.db:
        store.save_learning_state("conformal", {"scale": score})
    assert RiskModel(store=store).scale == pytest.approx(online.baseline * multiplier)


def test_conformal_skips_equal_times_and_predictions_outside_horizon(track):
    store = Store(":memory:")
    online = OnlineConformal(store)
    online.observe(track)
    advance(track, seconds=0)
    online.observe(track)
    assert store.learning_state("conformal") is None
    advance(track, seconds=901)
    online.observe(track)
    assert store.learning_state("conformal") is None
    advance(track)
    online.observe(track)
    assert store.learning_state("conformal")["evaluated"] == 1


def test_persisted_forecast_scores_new_point_even_if_old_point_is_no_longer_in_memory(track):
    store = Store(":memory:")
    OnlineConformal(store).observe(track)
    advance(track)
    track.points = [track.last]
    OnlineConformal(store).observe(track)
    assert store.learning_state("conformal")["evaluated"] == 1


def test_rules_and_agent_commit_paths_feed_online_conformal(now, track):
    store = Store(":memory:")
    pipe = Pipeline(store, RecordingSender(), send_alerts=False)
    asyncio.run(pipe.process(RawMessage("alpha", 1, now, "Шахед біля Ріпок курсом на Чернігів.")))
    assert store.q("SELECT * FROM learning_predictions")
    commit = SimpleNamespace(changed=True, touched=[track], proposals=[], explosions=[])
    asyncio.run(pipe._apply_commit(commit, now, 301))
    advance(track)
    asyncio.run(pipe._apply_commit(commit, track.updated_ts, 301))
    assert store.learning_state("conformal")["evaluated"] == 1


def test_failed_learning_does_not_discard_message_or_stop_bot(now, monkeypatch):
    store = Store(":memory:")
    pipe = Pipeline(store, RecordingSender())

    def fail(track):
        with store.learning_transaction():
            store.save_learning_state("conformal", {"scale": 999})
            raise ValueError("invalid learning fixture")

    monkeypatch.setattr(pipe.learning, "observe", fail)
    asyncio.run(pipe.process(RawMessage("alpha", 1, now, "Шахед біля Ріпок курсом на Чернігів.")))
    assert store.q("SELECT * FROM messages")
    assert store.q("SELECT * FROM tracks")
    assert store.learning_state("conformal") is None


DEFAULT_PRODUCTION_POLICY = TierPolicy()
DEFAULT_CHALLENGER_POLICY = TierPolicy("challenger", 0.016)


def make_delivery(track, fake_clock, production=DEFAULT_PRODUCTION_POLICY, challenger=DEFAULT_CHALLENGER_POLICY):
    store = Store(":memory:")
    users = Users(store, 0)
    users.join(1)
    users.set_location(1, *project_position(*track.last.latlon, 70, 180))
    users.update(1, sensitivity="sensitive")
    with store.db:
        store.save_learning_state("policy", {"production": asdict(production), "challenger": asdict(challenger)})
    sender = RecordingSender()
    queue = DeliveryQueue(RateLimiter(fake_clock, fake_clock.sleep))
    return TargetedDelivery(users, sender, queue=queue, online_tiles=False), sender, store


def test_shadow_can_alert_when_production_does_not_but_never_sends(track, fake_clock):
    delivery, sender, store = make_delivery(track, fake_clock)
    delivery.update([track], track.updated_ts)
    asyncio.run(delivery.queue.drain())
    pair = json.loads(store.q("SELECT data FROM learning_shadow")[0]["data"])
    assert pair["challenger"]["send"]
    assert not pair["production"]["send"]
    assert not sender.sent
    assert not store.q("SELECT * FROM subscriber_deliveries")
    delivery.update([track], track.updated_ts + 5)
    assert len(store.q("SELECT * FROM learning_shadow")) == 1


def test_production_sends_when_shadow_declines(track, fake_clock, monkeypatch):
    delivery, sender, store = make_delivery(track, fake_clock, challenger=TierPolicy("challenger", 0.024))
    delivery.users.set_location(1, *project_position(*track.last.latlon, 60, 180))

    delivery.update([track], track.updated_ts)
    asyncio.run(delivery.queue.drain())
    pair = json.loads(store.q("SELECT data FROM learning_shadow")[0]["data"])
    assert pair["production"]["send"] and not pair["challenger"]["send"]
    assert len(sender.sent) == 1


def test_alerts_disabled_still_evaluates_shadow_and_never_queues_delivery(track, fake_clock):
    delivery, sender, store = make_delivery(track, fake_clock)
    delivery.users.set_location(1, *track.last.latlon)
    delivery.update([track], track.updated_ts, send_alerts=False)
    asyncio.run(delivery.queue.drain())
    assert store.q("SELECT * FROM learning_shadow")
    assert not sender.sent
    pipe = Pipeline(store, sender, delivery=delivery, send_alerts=False)
    commit = SimpleNamespace(changed=True, touched=[track], proposals=[], explosions=[])
    pipe.tracker.tracks[track.id] = track
    advance(track)
    asyncio.run(pipe._apply_commit(commit, track.updated_ts, 0))
    asyncio.run(delivery.queue.drain())
    assert len(store.q("SELECT * FROM learning_shadow")) == 2
    assert not sender.sent


@pytest.mark.parametrize("flag", ["active", "drift", "changepoint"])
def test_gate_freezes_on_persisted_alarm_even_with_promotion_enabled(flag, monkeypatch, now):
    store = Store(":memory:")
    monkeypatch.setenv("LEARNING_PROMOTION", "1")
    with store.db:
        store.save_learning_state("alarms", {flag: True})
        result = promotion_gate(store, *improving_scores(), 0.9, now)
    assert not result["promote"]
    assert "active_drift_alarm" in result["reasons"]
    assert policies(store)[0] == TierPolicy()


def test_gate_requires_explicit_opt_in_and_independent_label_support(now):
    store = Store(":memory:")
    with store.db:
        result = promotion_gate(store, *improving_scores(), 0.9, now, label_support=False)
    assert not result["promote"]
    assert "promotion_not_enabled" in result["reasons"]
    assert "independent_positive_and_negative_labels_required" in result["reasons"]


def test_promotion_and_one_command_rollback_restore_policy_without_restart(tmp_path, now, track, monkeypatch, capsys):
    path = tmp_path / "rollback.sqlite"
    store = Store(path)
    model = RiskModel(store=store)
    lat, lon = project_position(*track.last.latlon, 60, 180)
    subscriber = User(1, latitude=lat, longitude=lon, sensitivity="sensitive")
    assert model.evaluate(track, subscriber, now).send
    baseline, candidate = policies(store)
    monkeypatch.setenv("LEARNING_PROMOTION", "1")
    with store.db:
        result = promotion_gate(store, *improving_scores(), 0.9, now)
    assert result["promote"]
    assert policies(model.store)[0] == candidate
    assert not model.evaluate(track, subscriber, now).send
    assert main(["model", "rollback", "--db", str(path)]) == 0
    assert json.loads(capsys.readouterr().out)["rolled_back"]
    assert policies(model.store)[0] == baseline
    assert model.evaluate(track, subscriber, now).send
    assert len(store.q("SELECT * FROM model_changes")) == 2
    assert not rollback(store, now)["rolled_back"]


@pytest.mark.parametrize("threshold", [0.0159, 0.0241, float("nan")])
def test_challenger_cannot_escape_cost_loss_band(threshold):
    with pytest.raises(ValueError):
        TierPolicy("invalid", threshold)


def small_daily_fixture(store, tmp_path):
    start = datetime(2026, 11, 1, 12, tzinfo=KYIV)
    for index in range(5):
        store.save_message(RawMessage("alpha", index, int((start + timedelta(days=index)).timestamp()),
                                     "У Чернігові вибух"), True, "fixture", "explosion", "rules")
    store.save_message(RawMessage("threatmap", 99, int(start.timestamp()), "У Чернігові вибух"),
                       True, "fixture", "explosion", "rules")
    ova = tmp_path / "ova.csv"
    with ova.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=["post_utc", "place"])
        writer.writeheader()
        writer.writerow({"post_utc": "2026-01-01T12:00:00Z", "place": "Чернігів"})
        writer.writerow({"post_utc": "2026-11-03T12:00:00Z", "place": "Чернігів"})
    news = tmp_path / "news"
    news.mkdir()
    (news / "news_a.jsonl").write_text(json.dumps({
        "date": "2026-11-03T12:01:00Z", "text": "У Чернігові вибух",
    }))
    store.commit()
    return int(datetime(2026, 11, 7, 4, tzinfo=KYIV).timestamp()), ova, news


def test_daily_job_reads_90_days_and_is_idempotent_with_optional_sources(tmp_path):
    store = Store(":memory:")
    now, ova, news = small_daily_fixture(store, tmp_path)
    result = run_daily(store, now, ova, news)
    assert result["labels"] == {"items": 5, "sources": 3}
    assert result["ingestion"]["stored_messages"] == 6
    assert store.learning_state("prior")["alpha0"] == {"Чернігів": 1.5}
    assert store.learning_state("prior")["alpha"]["Чернігів"] > 1.5
    assert "threatmap" not in store.learning_state("reliability")["sources"]
    assert not result["promotion"]["promote"]
    before = store.learning_state("prior")["alpha"]
    run_daily(store, now, ova, news)
    assert store.learning_state("prior")["alpha"] == before
    assert len(store.q("SELECT * FROM model_changes")) == 8
    assert run_daily(Store(":memory:"), now, tmp_path / "absent", tmp_path / "absent")["labels"]["items"] == 0


def test_daily_drift_stream_raises_alarm_and_does_not_clear_without_observations(tmp_path):
    store = Store(":memory:")
    start = datetime(2026, 8, 1, tzinfo=KYIV)
    stream = {(start + timedelta(days=i)).date().isoformat(): float(i >= 40) for i in range(80)}
    with store.db:
        store.save_learning_state("metrics", {"parser_error": stream})
    now = int(datetime(2026, 11, 7, tzinfo=KYIV).timestamp())
    result = run_daily(store, now, tmp_path / "absent", tmp_path / "absent")
    assert store.learning_state("drift")["alarm_days"]
    assert "parser_error" in store.learning_state("drift")["streams"]
    with store.db:
        store.save_learning_state("alarms", {"active": True, "clean_days": 0})
    result = run_daily(store, now + 86400, tmp_path / "absent", tmp_path / "absent")
    assert result["drift"]["active_alarm"]
    assert "active_drift_alarm" in result["promotion"]["reasons"]


def test_paired_scores_abstain_without_independent_delayed_labels(track):
    store = Store(":memory:")
    base, challenger = policies(store)
    payload = {"track_id": track.id, "cell": h3.latlng_to_cell(*track.last.latlon, 7),
               "tier": "low", "cost_loss": 0.02, "ellipse": RiskModel().ellipse(track),
               "production": {**asdict(base), "send": True},
               "challenger": {**asdict(challenger), "send": False}}
    with store.db:
        store.db.execute("INSERT INTO learning_shadow VALUES (?,?,?)", ("pair", track.updated_ts, json.dumps(payload)))
    assert paired_scores(store, track.updated_ts, track.updated_ts + 901)[0] == [[], []]
    outcome = {"label": 1, "independent": True, "source": "news", "cell": payload["cell"],
               "precision": "observed", "latitude": track.last.lat, "longitude": track.last.lon}
    with store.db:
        store.db.execute("INSERT INTO learning_outcomes VALUES (?,?,?)",
                          ("event", track.updated_ts + 120, json.dumps(outcome)))
    scores, coverage, metrics, support = paired_scores(store, track.updated_ts, track.updated_ts + 901)
    assert scores[0][0].label_key == scores[1][0].label_key
    assert scores[0][0].brier == 0 and scores[1][0].brier == 1
    assert coverage == 1 and not support
    assert day_of(track.updated_ts) in metrics


def test_daily_job_promotes_only_from_matched_shadow_days_and_observed_coverage(track, tmp_path, monkeypatch):
    store = Store(":memory:")
    baseline, challenger = policies(store)
    cell = h3.latlng_to_cell(*track.last.latlon, 7)
    first = datetime(2026, 10, 1, 12, tzinfo=KYIV)
    with store.db:
        for index in range(30):
            ts = int((first + timedelta(days=index)).timestamp())
            label = int(index % 3 == 0)
            ellipse = RiskModel().ellipse(track)
            if index == 27:
                ellipse["latitude_deg"] += 5
            payload = {"track_id": index, "cell": cell, "tier": "low", "cost_loss": 0.02, "ellipse": ellipse,
                       "production": {**asdict(baseline), "send": index != 27},
                       "challenger": {**asdict(challenger), "send": bool(label and index != 27)}}
            outcome = {"label": label, "independent": True, "source": "trusted_fixture", "cell": cell,
                       "precision": "observed", "latitude": track.last.lat, "longitude": track.last.lon}
            store.db.execute("INSERT INTO learning_shadow VALUES (?,?,?)", (str(index), ts, json.dumps(payload)))
            store.db.execute("INSERT INTO learning_outcomes VALUES (?,?,?)", (str(index), ts + 120, json.dumps(outcome)))
    monkeypatch.setenv("LEARNING_PROMOTION", "1")
    result = run_daily(store, int(datetime(2026, 11, 1, 4, tzinfo=KYIV).timestamp()),
                       tmp_path / "absent", tmp_path / "absent")
    assert result["promotion"]["coverage"] == 0.9
    assert result["promotion"]["days"] == 30
    assert result["promotion"]["promote"], result["promotion"]["reasons"]
    assert policies(store)[0] == challenger
    assert store.learning_state("policy")["previous"] == asdict(baseline)


def test_kill_switch_stops_conformal_shadow_daily_and_promotion(track, fake_clock, tmp_path, monkeypatch):
    delivery, sender, store = make_delivery(track, fake_clock)
    online = OnlineConformal(store)
    online.observe(track)
    before = store.q("SELECT * FROM learning_predictions")[0]["data"]
    monkeypatch.setenv("LEARNING_ENABLED", "0")
    monkeypatch.setenv("LEARNING_PROMOTION", "1")
    advance(track)
    online.observe(track)
    delivery.update([track], track.updated_ts)
    assert run_daily(store, track.updated_ts, tmp_path / "absent", tmp_path / "absent")["status"] == "learning_disabled"
    assert store.q("SELECT * FROM learning_predictions")[0]["data"] == before
    assert not store.q("SELECT * FROM learning_feedback")
    assert not store.q("SELECT * FROM learning_shadow")
    assert not store.q("SELECT * FROM model_changes")
    with store.db:
        result = promotion_gate(store, *improving_scores(), 0.9, track.updated_ts)
    assert "learning_disabled" in result["reasons"]
    assert policies(store)[0] == TierPolicy()


def test_learn_cli_does_not_load_credentials(tmp_path, monkeypatch, capsys):
    def forbidden(*args, **kwargs):
        raise AssertionError("learning must not load credential files")

    monkeypatch.setattr(Settings, "from_env", forbidden)
    assert main(["learn", "--db", str(tmp_path / "cli.sqlite"), "--as-of", "2026-11-28T04:00:00+02:00",
                 "--ova", str(tmp_path / "absent"), "--news-dir", str(tmp_path / "absent")]) == 0
    assert json.loads(capsys.readouterr().out)["enabled"]


@pytest.mark.parametrize("day,hours", [("2026-03-28", 23), ("2026-10-24", 25), ("2026-11-28", 24)])
def test_kyiv_daily_schedule_handles_dst(day, hours):
    now = datetime.fromisoformat(day + "T04:00:00").replace(tzinfo=KYIV).timestamp()
    due = next_learning_run(now)
    assert due - now == hours * 3600
    assert datetime.fromtimestamp(due, KYIV).hour == 4
