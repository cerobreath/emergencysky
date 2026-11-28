import math
from datetime import datetime

import h3
import pytest

from threatmap.population import PopulationGrid

from threatmap.models import Valued
from threatmap.risk import KYIV, address_eta, default_risk_model, ellipse_contains, in_quiet_hours, tier_allows
from threatmap.users import User
from threatmap.warning import ellipse_polygon, project_position, warning_ellipse


def test_conformal_ellipse_uses_selected_run_and_shared_geometry(track):
    model = default_risk_model()
    base = warning_ellipse(track, 8)
    actual = model.ellipse(track, 8)
    assert model.scale == pytest.approx(1.4806939186398225)
    for field in ("latitude_deg", "longitude_deg", "bearing_deg"):
        assert actual[field] == base[field]
    for field in ("semi_major_km", "semi_minor_km", "along_heading_km", "cross_heading_km"):
        assert actual[field] == pytest.approx(base[field] * model.scale)
    assert ellipse_contains(actual, actual["latitude_deg"], actual["longitude_deg"])
    assert all(ellipse_contains(actual, *point) for point in ellipse_polygon(actual, 64))
    outside = project_position(actual["latitude_deg"], actual["longitude_deg"], actual["semi_major_km"] * 1.01,
                               actual["bearing_deg"])
    assert not ellipse_contains(actual, *outside)


def test_headingless_ellipse_is_circle_and_unknown_speed_has_no_eta(track):
    track.heading = Valued()
    track.speed = Valued()
    ellipse = default_risk_model().ellipse(track)
    assert ellipse["semi_major_km"] == ellipse["semi_minor_km"]
    assert address_eta(track, *track.last.latlon) is None


def test_eta_is_address_distance_over_speed_plus_minus_thirty_percent(track):
    destination = project_position(*track.last.latlon, 30, 180)
    assert address_eta(track, *destination) == pytest.approx((7, 13))
    assert address_eta(track, *track.last.latlon) == (0, 0)


@pytest.mark.parametrize(("tier", "eta", "prior", "allowed"), [
    ("sensitive", None, "low", False), ("sensitive", (30, 40), "low", False),
    ("sensitive", (20, 30), "low", True), ("sensitive", (20, 30.001), "high", False),
    ("standard", (8, 15), "low", True), ("standard", (8, 15.001), "high", False),
    ("standard", None, "high", False), ("direct", (5, 10), "high", True),
    ("direct", (5, 10), "elevated", True), ("direct", (5, 10), "low", False),
    ("direct", (5, 10.001), "high", False), ("direct", None, "high", False),
])
def test_tier_rules(tier, eta, prior, allowed):
    assert tier_allows(tier, True, eta, prior) is allowed
    assert tier_allows(tier, False, eta, prior) is False


@pytest.mark.parametrize(("moment", "quiet"), [
    ("2030-01-16 21:59", False), ("2030-01-16 22:00", True),
    ("2030-01-17 00:30", True), ("2030-01-17 06:59", True), ("2030-01-17 07:00", False),
    ("2026-07-16 22:30", True),
])
def test_overnight_quiet_hours_follow_kyiv_timezone(moment, quiet):
    user = User(1, quiet_start="22:00", quiet_end="07:00")
    timestamp = int(datetime.fromisoformat(moment).replace(tzinfo=KYIV).timestamp())
    assert in_quiet_hours(user, timestamp) is quiet


def test_quiet_hours_still_require_tier_rule(track):
    model = default_risk_model()
    when = int(datetime(2030, 1, 16, 23, tzinfo=KYIV).timestamp())
    lat, lon = track.last.latlon
    user = User(1, latitude=lat, longitude=lon, sensitivity="sensitive", quiet_start="22:00", quiet_end="07:00")
    assert model.evaluate(track, user, when).send
    user.latitude, user.longitude = project_position(lat, lon, 45, 180)
    assert model.evaluate(track, user, when).inside_ellipse
    assert not model.evaluate(track, user, when).send
    user.latitude, user.longitude = lat, lon
    cell = h3.latlng_to_cell(lat, lon, 7)
    original = model.prior.get(cell)
    try:
        model.prior[cell] = {"tier": "low"}
        user.sensitivity = "direct"
        assert not model.evaluate(track, user, when).send
    finally:
        if original is None:
            model.prior.pop(cell)
        else:
            model.prior[cell] = original


def test_exported_prior_is_probability_mass_and_has_area_tiers():
    model = default_risk_model()
    assert len(model.prior) == 7396
    assert math.fsum(float(row["probability_mass"]) for row in model.prior.values()) == pytest.approx(1)
    assert sum(row["tier"] == "high" for row in model.prior.values()) == 73
    assert sum(row["tier"] == "elevated" for row in model.prior.values()) == 296


def test_daytime_quiet_hours_and_missing_hours():
    user = User(1, quiet_start="09:00", quiet_end="17:00")
    timestamp = int(datetime(2030, 1, 16, 12, tzinfo=KYIV).timestamp())
    assert in_quiet_hours(user, timestamp)
    user.quiet_start = None
    assert not in_quiet_hours(user, timestamp)


def test_ghsl_population_counts_only_the_oblast_part_of_the_zone(track):
    model = default_risk_model()
    ellipse = model.ellipse(track)
    assert model.people_in_zone(ellipse) > 0
    ellipse["latitude_deg"] = 20
    assert model.people_in_zone(ellipse) == 0
    border = dict(latitude_deg=52.3, longitude_deg=32.4, semi_major_km=40, semi_minor_km=25, bearing_deg=0)
    clipped = model.people_in_zone(border)
    unclipped = PopulationGrid.load(model.data_dir / "ghsl_chernihiv_1km.npz").people_in_zone(border)
    assert 0 < clipped < unclipped
