import json
from datetime import datetime, timezone

from threatmap import confirmation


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
