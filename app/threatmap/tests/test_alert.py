import asyncio
from copy import deepcopy
from types import SimpleNamespace

import pytest

from threatmap.alert import AlertEngine, AlertPolicy, SOURCE_LINE, alert_text, end_text, main
from threatmap.bot import RecordingSender
from threatmap.config import CITY_LATLON
from threatmap.models import RawMessage, TargetStatus, Valued
from threatmap.pipeline import Pipeline
from threatmap.store import Store


def test_heading_to_city_ignores_placeholder_thresholds(track, now):
    track.points.clear()
    track.type_candidates.clear()
    track.source_hits.clear()
    engine = AlertEngine(AlertPolicy(heading_to_city=True))
    decision = engine.evaluate(track, now)
    assert decision.send
    assert decision.reason == "heading_to_city"
    assert decision.features["stated_to_city"] is True
    assert track.alerted
    assert engine.evaluate(track, now + 1000) is None


def test_heading_rule_requires_stated_destination(track, now):
    track.stated_to.clear()
    track.city_threat_sources = {"alpha": now, "bravo": now}
    track.group_authors = {"observer-a", "observer-b"}
    decision = AlertEngine(AlertPolicy(heading_to_city=True)).evaluate(track, now)
    assert not decision.send
    assert decision.features["heading_to_city"] is True
    assert decision.reason == "not_stated_to_city"


def test_global_cooldown_boundary(track, now):
    engine = AlertEngine(AlertPolicy(heading_to_city=True))
    second = deepcopy(track)
    second.id += 1
    assert engine.evaluate(track, now).send
    assert engine.evaluate(second, now + 479).reason == "cooldown"
    assert not second.alerted
    assert engine.evaluate(second, now + 480).send


def test_closed_track_never_alerts(track, now):
    track.closed = True
    assert AlertEngine(AlertPolicy(heading_to_city=True)).evaluate(track, now) is None


def test_placeholder_is_default_and_keeps_thresholds(track, now):
    assert AlertPolicy().heading_to_city is False
    decision = AlertEngine().evaluate(track, now)
    assert not decision.send
    assert "no_second_source" in decision.reason
    track.points[-1].lat, track.points[-1].lon = CITY_LATLON
    assert AlertEngine().evaluate(track, now).send


def test_ukrainian_template_content_and_order(track, now):
    text = alert_text(track, now=now, user_location="Чернігів, ціль північніше тебе")
    lines = text.splitlines()
    assert lines[0].startswith("🔴 Шахед")
    assert "летить на Чернігів, ~" in lines[0]
    assert "–" in lines[0]
    assert lines[0].endswith("хв. В укриття.")
    assert "північніше тебе" in lines[1]
    assert "28.11.2026 14:34:56 (Київ)" in lines[2]
    assert lines[-1] == SOURCE_LINE
    assert text.warning["time"] == "2026-11-28T12:34:56+00:00"


@pytest.mark.parametrize("speed", [None, 0, -10, float("nan"), float("inf")])
def test_unknown_eta_is_explicit(track, speed):
    track.speed = Valued(speed)
    text = alert_text(track)
    assert "ETA невідомий. В укриття." in text.splitlines()[0]


def test_no_position_does_not_invent_camf(track):
    track.points.clear()
    text = alert_text(track)
    assert "ETA невідомий" in text
    assert text.warning is None


@pytest.mark.parametrize("location", ["район " * 1000, "📍" * 2000])
def test_template_caption_limit_keeps_source_and_time(track, location):
    text = alert_text(track, user_location=location)
    assert len(text) <= 1024
    assert len(text.encode("utf-16-le")) // 2 <= 1024
    assert "В укриття." in text.splitlines()[0]
    assert "(Київ)" in text
    assert text.endswith(SOURCE_LINE)


@pytest.mark.parametrize("status,closed,reason", [
    (TargetStatus.LOST, False, "втрачена з моніторингу"),
    (TargetStatus.SHOT_DOWN, True, "збита"),
    (TargetStatus.LEFT_AREA, True, "залишила зону"),
    (TargetStatus.MOVING, True, "трек закрито"),
])
def test_end_template(track, status, closed, reason):
    track.status, track.closed = status, closed
    text = end_text(track)
    assert text.startswith("✅ Загроза для Чернігова минула: ціль ")
    assert reason in text
    assert text.endswith(SOURCE_LINE)
    assert len(text.encode("utf-16-le")) // 2 <= 1024


def test_active_track_requires_end_reason(track):
    with pytest.raises(ValueError):
        end_text(track)


@pytest.mark.parametrize("policy,enabled", [("heading_to_city", True), ("placeholder", False), (None, False)])
def test_backtest_cli_selects_policy(monkeypatch, capsys, policy, enabled):
    captured = {}

    def fake_backtest(*args, **kwargs):
        captured.update(kwargs)
        return SimpleNamespace(summary=lambda: "offline result"), None

    monkeypatch.setattr("threatmap.backtest.run_backtest", fake_backtest)
    args = ["backtest", "--start", "2030-01-15", "--end", "2030-01-24"]
    if policy:
        args.extend(["--policy", policy])
    assert main(args) == 0
    assert captured["policy"].heading_to_city is enabled
    assert captured["llm_cache"] is None
    assert "offline result" in capsys.readouterr().out


def test_backtest_cli_rejects_unknown_policy():
    with pytest.raises(SystemExit) as error:
        main(["backtest", "--policy", "unknown"])
    assert error.value.code == 2


def test_other_cli_commands_are_delegated(monkeypatch):
    calls = []
    monkeypatch.setattr("threatmap.cli.main", lambda args: calls.append(args) or 0)
    assert main(["render", "--help"]) == 0
    assert calls == [["render", "--help"]]


def test_pipeline_preserves_alert_button_and_persists_text(now):
    sender = RecordingSender()
    store = Store(":memory:")
    pipe = Pipeline(store, sender, policy=AlertPolicy(heading_to_city=True))
    asyncio.run(pipe.process(RawMessage("alpha", 1, now, "Шахед біля Ріпок курсом на Чернігів.")))
    assert len(sender.sent) == 1
    assert sender.sent[0]["markup"]["inline_keyboard"][0][0]["text"] == "📡 Без інтернету (Galileo)"
    assert store.q("SELECT send FROM decisions WHERE send=1")[0]["send"] == 1
    assert store.q("SELECT text FROM sent WHERE kind='alert'")[0]["text"].startswith("🔴")
