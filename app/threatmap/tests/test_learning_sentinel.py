import asyncio
import csv
import json
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import h3
import pytest

from threatmap.confirmation import Confirmation, ConfirmationJobs, Evidence
from threatmap.learning.harvest import KYIV
from threatmap.learning.job import paired_scores, run_daily
from threatmap.learning.policy import policies
from threatmap.learning.sentinel import S1_PWTT, S3_FRP, read_detections
from threatmap.risk import RiskModel
from threatmap.store import Store

EVENT = datetime(2030, 1, 16, 10, 42, 17, tzinfo=UTC)
CITY_FIRE = (51.50, 31.30)


@pytest.fixture(autouse=True)
def learning_environment(monkeypatch):
    monkeypatch.delenv("LEARNING_ENABLED", raising=False)
    monkeypatch.delenv("CONFIRMATION_RUNNER", raising=False)


def hotspot(lat, lon, moment, frp=20.0, uncertainty=2.0, product="S3B_SL_2_FRP____20261116"):
    return {"type": "Feature", "geometry": {"type": "Point", "coordinates": [lon, lat]},
            "properties": {"product": product, "time": moment, "frp_mw": frp, "frp_uncertainty_mw": uncertainty,
                           "is_day": False}}


def write_geojson(path, features):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"type": "FeatureCollection", "features": features}))


def sentinel_fixture(tmp_path):
    run = tmp_path / "confirmations" / "20300116T1042_51.5_31.3"
    run.mkdir(parents=True)
    (run / "request.json").write_text(json.dumps({"event_utc": EVENT.isoformat(), "area": "Чернігів"}))
    write_geojson(run / "s3_hotspots.geojson", [
        hotspot(*CITY_FIRE, "2030-01-16T19:30:00Z"),
        hotspot(51.48, 31.27, "2030-01-16T19:30:00Z", frp=5.0, uncertainty=5.0),
    ])
    square = [[31.27, 51.48], [31.29, 51.48], [31.29, 51.50], [31.27, 51.50], [31.27, 51.48]]
    write_geojson(run / "s1" / "zones.geojson", [{
        "type": "Feature", "geometry": {"type": "Polygon", "coordinates": [square]},
        "properties": {"tracks_agree": 2, "tracks_total": 2, "max_abs_z": 5, "area_m2": 10000, "mean_db": -2.1},
    }])
    (run / "s1" / "manifest.json").write_text(json.dumps({"post_event_scenes": [{"acquired": "2030-01-17T04:10:00Z"}]}))
    write_geojson(tmp_path / "eo" / "fires-oblast.geojson", [
        hotspot(*CITY_FIRE, "2030-01-16T19:30:00Z"),
        hotspot(50.0, 30.0, "2030-01-15T08:00:00Z"),
        hotspot(51.89, 31.59, "2030-01-15T08:00:00Z"),
        hotspot(51.6, 31.4, "2030-01-15T08:00:00Z", product="S2A_MSIL2A"),
    ])
    return [tmp_path / "eo", tmp_path / "confirmations"]


def ova_fixture(tmp_path):
    path = tmp_path / "ova.csv"
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, ["post_utc", "place", "lat", "lon"])
        writer.writeheader()
        writer.writerow({"post_utc": "2030-01-15T09:00:00Z", "place": "Городня", "lat": 51.89154, "lon": 31.59555})
    return path


def test_detections_are_anchored_to_the_explosion_and_deduplicated(tmp_path):
    detections, summary = read_detections(sentinel_fixture(tmp_path))
    assert summary["detections"] == {S3_FRP: 4, S1_PWTT: 1}
    assert summary["anchored_to_explosion"] == 3
    city = [d for d in detections if (d.latitude, d.longitude) == CITY_FIRE]
    assert len(city) == 1 and city[0].event_ts == int(EVENT.timestamp())
    radar = next(d for d in detections if d.source == S1_PWTT)
    assert radar.observed_ts == int(datetime(2030, 1, 17, 4, 10, tzinfo=UTC).timestamp())
    assert radar.latitude == pytest.approx(51.49) and radar.longitude == pytest.approx(31.28)
    assert radar.confidence > 0.3


def test_run_directory_name_anchors_detections_without_a_request_file(tmp_path):
    run = tmp_path / "20300110T0300_51.5_31.3"
    write_geojson(run / "s3_hotspots.geojson", [hotspot(*CITY_FIRE, "2030-01-10T09:00:00Z")])
    detections, _ = read_detections([tmp_path])
    assert detections[0].event_ts == int(datetime(2030, 1, 10, 3, tzinfo=UTC).timestamp())


def test_daily_job_learns_from_sentinel_votes_and_located_outcomes(tmp_path):
    store = Store(":memory:")
    now = int(datetime(2030, 1, 20, 4, tzinfo=KYIV).timestamp())
    result = run_daily(store, now, ova_fixture(tmp_path), tmp_path / "absent", sentinel_fixture(tmp_path))
    satellite = result["ingestion"]["sentinel"]
    assert (satellite["votes"], satellite["outcomes"], satellite["unmatched"]) == (4, 2, 1)
    sources = store.learning_state("reliability")["sources"]
    assert sources[S3_FRP]["labelled_items"] == 2 and sources[S1_PWTT]["labelled_items"] == 1
    outcomes = [json.loads(row["data"]) | {"ts": row["ts"]} for row in store.q("SELECT ts,data FROM learning_outcomes")]
    assert {o["source"] for o in outcomes} == {S3_FRP, S1_PWTT}
    assert all(o["precision"] == "satellite" and o["ts"] == int(EVENT.timestamp()) for o in outcomes)
    fire = next(o for o in outcomes if o["source"] == S3_FRP)
    assert fire["cell"] == h3.latlng_to_cell(*CITY_FIRE, 7)
    assert "Чернігів" not in store.learning_state("prior")["names"]


def test_daily_job_ignores_passes_sensed_after_its_cutoff(tmp_path):
    store = Store(":memory:")
    now = int(datetime(2030, 1, 17, 4, tzinfo=KYIV).timestamp())
    result = run_daily(store, now, ova_fixture(tmp_path), tmp_path / "absent", sentinel_fixture(tmp_path))
    assert result["ingestion"]["sentinel"]["outcomes"] == 1
    assert S1_PWTT not in store.learning_state("reliability")["sources"]


def test_satellite_outcomes_count_towards_ellipse_coverage(track):
    store = Store(":memory:")
    base, challenger = policies(store)
    cell = h3.latlng_to_cell(*track.last.latlon, 7)
    payload = {"track_id": track.id, "cell": cell, "tier": "low", "cost_loss": 0.02,
               "ellipse": RiskModel().ellipse(track),
               "production": {**asdict(base), "send": True}, "challenger": {**asdict(challenger), "send": False}}
    outcome = {"label": 1, "independent": True, "source": S3_FRP, "cell": cell, "precision": "satellite",
               "latitude": track.last.lat, "longitude": track.last.lon}
    with store.db:
        store.db.execute("INSERT INTO learning_shadow VALUES (?,?,?)", ("pair", track.updated_ts, json.dumps(payload)))
        store.db.execute("INSERT INTO learning_outcomes VALUES (?,?,?)",
                         ("fire", track.updated_ts + 120, json.dumps(outcome)))
    assert paired_scores(store, track.updated_ts, track.updated_ts + 901)[1] == 1


class Recorder:
    def __init__(self, result=True):
        self.calls, self.result = [], result

    def __call__(self, lat, lon, event, area):
        self.calls.append(event)
        if not self.result:
            return None
        return Confirmation(event.isoformat(), area, [Evidence("Sentinel-1 PWTT", "2030-01-17T04:10:00+00:00", 0.52, "new")])


def recheck_fixture():
    store = Store(":memory:")
    store.save_confirmation(Confirmation(EVENT.isoformat(), "Чернігів",
                                         [Evidence("Sentinel-3 SLSTR", "2030-01-16T19:30:00+00:00", 0.77, "old")]).event())
    gazetteer = SimpleNamespace(resolve=lambda name: (SimpleNamespace(latlon=(51.494, 31.294)), None))
    return store, gazetteer, ConfirmationJobs(SimpleNamespace(store=store))


def test_recheck_runs_once_per_stage_and_keeps_earlier_evidence():
    store, gazetteer, jobs = recheck_fixture()
    runner = Recorder()
    later = EVENT.timestamp() + timedelta(days=2).total_seconds()
    assert asyncio.run(jobs.recheck_with_later_passes(gazetteer, later, runner)) == 1
    assert asyncio.run(jobs.recheck_with_later_passes(gazetteer, later, runner)) == 0
    data = store.confirmation(EVENT.isoformat(), "Чернігів")["data"]
    assert data["rechecks"] == ["first_passes"]
    assert {e["detail"] for e in data["evidence"]} == {"old", "new"}
    final = EVENT.timestamp() + timedelta(days=9).total_seconds()
    assert asyncio.run(jobs.recheck_with_later_passes(gazetteer, final, runner)) == 1
    assert store.confirmation(EVENT.isoformat(), "Чернігів")["data"]["rechecks"] == ["final", "first_passes"]
    assert runner.calls == [EVENT, EVENT]


def test_recheck_stops_on_exhausted_budget_and_never_runs_simulated():
    store, gazetteer, jobs = recheck_fixture()
    later = EVENT.timestamp() + timedelta(days=2).total_seconds()
    assert asyncio.run(jobs.recheck_with_later_passes(gazetteer, later, Recorder(result=False))) == 0
    assert "rechecks" not in store.confirmation(EVENT.isoformat(), "Чернігів")["data"]
    assert asyncio.run(jobs.recheck_with_later_passes(gazetteer, later)) == 0
    stale = EVENT.timestamp() + timedelta(days=20).total_seconds()
    assert asyncio.run(jobs.recheck_with_later_passes(gazetteer, stale, Recorder())) == 0
