import csv
import importlib.util
import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pytest


@pytest.fixture
def runner():
    path = Path(__file__).resolve().parents[3] / "model" / "chernihiv" / "learning_run.py"
    spec = importlib.util.spec_from_file_location("learning_run_tests", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_harvest_reuses_replay_regexes_and_does_not_label_silence(runner, tmp_path, monkeypatch):
    data = tmp_path / "data" / "telegram"
    data.mkdir(parents=True)
    records = [
        {"date": "2025-01-01T10:00:00+00:00", "text": "У Чернігові вибух"},
        {"date": "2025-01-02T10:00:00+00:00", "text": "Спокійний день"},
        {"date": "2024-01-01T10:00:00+00:00", "text": "У Чернігові вибух"},
        {"date": "2025-01-03T10:00:00+00:00", "text": "Вчора у Чернігові вибух"},
    ]
    (data / "news_a.jsonl").write_text("\n".join(json.dumps(r) for r in records))
    monkeypatch.setattr(runner, "ROOT", tmp_path)
    votes, metadata, _ = runner.telegram_votes()
    assert len(votes) == 1
    assert votes[0].item == ("2025-01-01", "Чернігів")
    assert votes[0].label == 1
    assert metadata["news_a"]["posts_in_period"] == 3


def test_sentinel_requires_sensor_identity_date_and_nearby_settlement(runner, tmp_path, monkeypatch):
    folder = tmp_path / "data" / "chernihiv-eo"
    folder.mkdir(parents=True)
    features = []
    for product, coords in [("S3A_SL_2_FRP", [31.3, 51.5]), ("S3A_SL_2_FRP", [0, 0]),
                            ("S1_GRD", [31.3, 51.5])]:
        features.append({"type": "Feature", "properties": {"product": product, "time": "2025-01-01T10:00:00Z"},
                         "geometry": {"type": "Point", "coordinates": coords}})
    (folder / "fires.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": features}))
    monkeypatch.setattr(runner, "ROOT", tmp_path)
    votes, summary = runner.sentinel_votes([{"place": "city", "lat": "51.5", "lon": "31.3"}])
    assert len(votes) == 1
    assert summary["detections"] == 2
    assert summary["unmatched"] == 1


def test_prior_floor_excludes_future_counts_and_advances_empty_days(runner):
    rows = [
        {"post_utc": "2024-12-30T12:00:00Z", "targets": "energy", "place": "a"},
        {"post_utc": "2025-01-01T12:00:00Z", "targets": "industry,residential", "place": "b"},
        {"post_utc": "2025-01-03T12:00:00Z", "targets": "", "place": "b"},
    ]
    result = runner.run_prior(rows)
    assert result["historical_floor_rows"] == 1
    assert result["updated_rows"] == 2
    assert result["class_alpha0"]["energy"] == 1.5
    assert result["class_alpha0"]["industry"] == 0.5
    assert len(result["daily"]) == 3
    assert result["daily"][1]["events"] == 0
    assert sum(result["class_probabilities"].values()) == pytest.approx(1)
    assert sum(result["place_probabilities"].values()) == pytest.approx(1)


def test_daily_share_uses_one_to_fifteen_minutes_and_missing_days_abstain(runner, tmp_path, monkeypatch):
    import sqlite3

    path = tmp_path / "replay.sqlite"
    base = int(datetime(2025, 1, 1, 12, tzinfo=timezone.utc).timestamp())
    connection = sqlite3.connect(path)
    connection.execute("create table decisions (id integer, ts integer, track_id integer, send integer, features text)")
    rows = [(1, base, 1, 0, "{}"), (2, base + 1, 2, 0, "{}"),
            (3, base + 2 * 86400, 3, 0, "{}"), (4, base + 2 * 86400 + 901, 4, 0, "{}")]
    connection.executemany("insert into decisions values (?, ?, ?, ?, ?)", rows)
    connection.commit()
    connection.close()
    truth = tmp_path / "truth.csv"
    with truth.open("w") as stream:
        writer = csv.writer(stream)
        writer.writerow(["start_kyiv", "outcome", "time_exact"])
        when = datetime.fromtimestamp(base + 60, runner.KYIV).strftime("%Y-%m-%d %H:%M")
        writer.writerow([when, "непонятно", "1"])
    monkeypatch.setattr(runner, "ROOT", tmp_path)
    monkeypatch.setattr(runner, "DB", path)
    monkeypatch.setattr(runner, "TRUTH", truth)
    decisions, _, labels, _ = runner.load_replay()
    np.testing.assert_array_equal(labels, [1, 0, 0])
    drift = runner.run_drift(decisions, labels)
    assert drift["missing_days"] == 1
    assert drift["daily"][1]["share_followed_by_explosion"] is None
    assert drift["daily"][0]["share_followed_by_explosion"] == 0.5


def test_duplicate_timestamps_do_not_duplicate_an_alert_forecast(runner):
    decisions = [(10, 1, 0, {}), (10, 2, 1, {}), (10, 3, 1, {}), (20, 4, 1, {})]
    np.testing.assert_array_equal(runner.policy_predictions(decisions, [10, 20], None), [0, 1, 0, 1])


def test_alert_forecast_skips_previously_alerted_track_at_same_timestamp(runner):
    decisions = [(10, 1, 1, {}), (1000, 1, 1, {}), (1000, 2, 1, {})]
    np.testing.assert_array_equal(runner.policy_predictions(decisions, [10, 1000], None), [1, 0, 1])


def test_heading_rule_has_explicit_angle_boundary_and_stated_destination(runner):
    assert runner.heading_to_city({"heading_to_city": 45})
    assert not runner.heading_to_city({"heading_to_city": 46})
    assert not runner.heading_to_city({})
    assert runner.heading_to_city({"stated_to_city": True})
