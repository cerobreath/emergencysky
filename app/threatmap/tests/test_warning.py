import json
import math
from datetime import UTC, datetime

import pytest

from threatmap.geo import haversine_km
from threatmap.models import Valued
from threatmap.warning import camf, ellipse_polygon, warning_ellipse, warning_event


def test_warning_schema_and_closed_polygon(track, now):
    event = warning_event(track, revision=3, now=now)
    assert event["specversion"] == "1.0"
    assert event["type"] == "ua.chernihiv.warning.v1"
    assert event["id"] == "warning:7:3"
    assert event["source"] == "threatmap"
    assert event["subject"] == "track:7"
    assert datetime.fromisoformat(event["time"]).utcoffset().total_seconds() == 0
    data = event["data"]
    assert (data["track_id"], data["revision"], data["status"]) == (7, 3, "warn")
    assert data["observation_ids"] == track.msg_keys
    alert = data["cap"]
    assert alert["msgType"] == "Alert"
    info = alert["info"][0]
    assert (info["urgency"], info["severity"], info["certainty"]) == ("Immediate", "Severe", "Likely")
    area = info["area"][0]
    assert len(area["polygon"]) >= 17
    assert len({tuple(point) for point in area["polygon"][:-1]}) >= 16
    assert area["polygon"][0] == area["polygon"][-1]
    assert area["ellipse"]["horizon_min"] == 15
    assert json.loads(json.dumps(event)) == event


def test_ellipse_preserves_formula_when_cross_axis_is_longer(track):
    ellipse = warning_ellipse(track)
    travel = 180 * 15 / 60
    along = travel / 2 + 10
    across = 10 + travel * math.tan(math.radians(30))
    assert ellipse["along_heading_km"] == pytest.approx(along)
    assert ellipse["cross_heading_km"] == pytest.approx(across)
    assert ellipse["semi_major_km"] == pytest.approx(across)
    assert ellipse["semi_minor_km"] == pytest.approx(along)
    assert ellipse["bearing_deg"] == 270
    assert ellipse["azimuth_deg"] == 0
    center = ellipse["latitude_deg"], ellipse["longitude_deg"]
    assert center[0] < track.last.lat
    assert haversine_km(track.last.latlon, center) == pytest.approx(travel / 2)
    distances = [haversine_km(center, point) for point in ellipse_polygon(ellipse)[:-1]]
    assert min(distances) == pytest.approx(along)
    assert max(distances) == pytest.approx(across)


@pytest.mark.parametrize("heading", [0, 45, 90, 180, 270, 359])
def test_projected_center_and_camf_orientation(track, heading):
    track.heading = Valued(heading)
    ellipse = warning_ellipse(track)
    assert ellipse["bearing_deg"] == (heading + 90) % 360
    assert ellipse["azimuth_deg"] == pytest.approx((90 - ellipse["bearing_deg"] + 90) % 180 - 90)
    assert -90 <= ellipse["latitude_deg"] <= 90
    assert -180 <= ellipse["longitude_deg"] <= 180


def test_unknown_heading_uses_circle(track):
    track.heading = Valued()
    ellipse = warning_ellipse(track)
    assert (ellipse["latitude_deg"], ellipse["longitude_deg"]) == track.last.latlon
    assert ellipse["semi_major_km"] == ellipse["semi_minor_km"] == 32.5


def test_unknown_speed_preserves_position_uncertainty(track):
    track.speed = Valued()
    ellipse = warning_ellipse(track, position_uncertainty_km=12)
    assert ellipse["semi_major_km"] == ellipse["semi_minor_km"] == 12
    assert ellipse["speed_kmh"] is None


def test_stated_speed_can_define_ellipse_without_inventing_eta(track):
    track.speed = Valued()
    track.speed_stated = Valued(200, "stated")
    event = warning_event(track)
    assert event["data"]["cap"]["info"][0]["area"][0]["ellipse"]["speed_kmh"] == 200
    assert event["data"]["eta_range_min"] is None


def test_camf_roundtrip_equals_encoded_fields(track, now):
    event = warning_event(track, now=now)
    encoded = event["data"]["camf"]
    payload = bytes.fromhex(encoded["camf_hex"])
    reference = datetime.fromtimestamp(now, UTC)
    decoded = camf.decode(payload, reference_utc=reference)
    assert decoded == camf.decode(encoded["bits"], reference_utc=reference)
    assert camf.encode(decoded) == payload
    assert len(encoded["bits"]) == 122
    assert set(encoded["bits"]) <= {"0", "1"}
    assert encoded["is_spec_compliant_provider"] is False
    assert encoded["quantisation_error_km"] >= 0
    assert decoded.instructions.primary == 3
    assert decoded.severity == camf.Severity.SEVERE
    assert decoded.hazard == camf.Hazard.CBRNE_AIR_STRIKE
    fields = encoded["fields"]
    for name in ("latitude_deg", "longitude_deg", "semi_major_km", "semi_minor_km", "azimuth_deg",
                 "country_code", "provider_id", "message_type", "hazard", "severity", "duration", "library_version"):
        assert getattr(decoded, name) == fields[name]
    assert decoded.onset_utc.isoformat() == fields["onset_utc"]
    assert decoded.reference_utc.isoformat() == fields["reference_utc"]
    assert decoded.onset_utc.second == 0


@pytest.mark.parametrize("msg_type,status,camf_type", [
    ("Alert", "warn", camf.MessageType.ALERT),
    ("Update", "update", camf.MessageType.UPDATE),
    ("Cancel", "end", camf.MessageType.ALL_CLEAR),
])
def test_warning_lifecycle_types(track, msg_type, status, camf_type):
    event = warning_event(track, msg_type=msg_type)
    assert event["data"]["cap"]["msgType"] == msg_type
    assert event["data"]["status"] == status
    assert event["data"]["camf"]["fields"]["message_type"] == camf_type


def test_low_confidence_is_possible(track):
    track.source_hits.clear()
    assert warning_event(track)["data"]["cap"]["info"][0]["certainty"] == "Possible"


def test_warning_requires_position(track):
    track.points.clear()
    with pytest.raises(ValueError, match="known track position"):
        warning_event(track)


@pytest.mark.parametrize("revision", [0, -1, 1.5, True])
def test_revision_must_be_positive_integer(track, revision):
    with pytest.raises(ValueError, match="revision"):
        warning_event(track, revision=revision)
