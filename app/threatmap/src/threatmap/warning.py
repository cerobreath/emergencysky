from __future__ import annotations

import math
import sys
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

try:
    import camf
except ModuleNotFoundError as error:
    if error.name != "camf":
        raise
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    import camf

from .geo import EARTH_R_KM, dist_to_city_km
from .tracker import Track

HORIZON_MIN = 15
POSITION_UNCERTAINTY_KM = 10.0


class WarningText(str):
    warning: dict | None
    def __new__(cls, text: str, warning: dict | None = None):
        instance = super().__new__(cls, text)
        instance.warning = warning
        return instance


def track_speed_kmh(track: Track) -> float | None:
    for speed in (track.speed.value, track.speed_stated.value):
        if isinstance(speed, (int, float)) and not isinstance(speed, bool) and math.isfinite(speed) and speed > 0:
            return float(speed)
    return None


def eta_range_minutes(track: Track, position_uncertainty_km: float = POSITION_UNCERTAINTY_KM) -> list[int] | None:
    speed = track.speed.value
    if not track.last or not isinstance(speed, (int, float)) or not math.isfinite(speed) or speed <= 0:
        return None
    distance = dist_to_city_km(track.last.latlon)
    lower = max(0, math.floor((distance - position_uncertainty_km) / speed * 60))
    upper = max(lower + 1, math.ceil((distance + position_uncertainty_km) / speed * 60))
    return [lower, upper]


def project_position(latitude: float, longitude: float, distance_km: float, bearing_deg: float) -> tuple[float, float]:
    lat, lon, bearing = map(math.radians, (latitude, longitude, bearing_deg))
    arc = distance_km / EARTH_R_KM
    projected_lat = math.asin(math.sin(lat) * math.cos(arc) + math.cos(lat) * math.sin(arc) * math.cos(bearing))
    projected_lon = lon + math.atan2(
        math.sin(bearing) * math.sin(arc) * math.cos(lat),
        math.cos(arc) - math.sin(lat) * math.sin(projected_lat),
    )
    return math.degrees(projected_lat), (math.degrees(projected_lon) + 180) % 360 - 180


def warning_ellipse(track: Track, position_uncertainty_km: float = POSITION_UNCERTAINTY_KM) -> dict:
    if track.last is None:
        raise ValueError("a warning ellipse requires a known track position")
    if not math.isfinite(position_uncertainty_km) or position_uncertainty_km <= 0:
        raise ValueError("position uncertainty must be finite and positive")
    latitude, longitude = track.last.latlon
    if not math.isfinite(latitude) or not math.isfinite(longitude) or not -90 <= latitude <= 90 or not -180 <= longitude <= 180:
        raise ValueError("invalid track position")
    speed = track_speed_kmh(track)
    travel_km = (speed or 0.0) * HORIZON_MIN / 60
    along = position_uncertainty_km + travel_km / 2
    heading = track.heading.value
    if heading is not None and (not isinstance(heading, (int, float)) or not math.isfinite(heading)):
        raise ValueError("heading must be finite or unknown")
    cross = along if heading is None else position_uncertainty_km + travel_km * math.tan(math.radians(30))
    bearing = 0.0 if heading is None else float(heading) % 360
    if heading is not None:
        latitude, longitude = project_position(latitude, longitude, travel_km / 2, bearing)
    major, minor = along, cross
    if minor > major:
        major, minor = minor, major
        bearing = (bearing + 90) % 360
    return {
        "latitude_deg": latitude,
        "longitude_deg": longitude,
        "semi_major_km": major,
        "semi_minor_km": minor,
        "azimuth_deg": (90 - bearing + 90) % 180 - 90,
        "bearing_deg": bearing,
        "heading_deg": heading,
        "along_heading_km": along,
        "cross_heading_km": cross,
        "position_uncertainty_km": position_uncertainty_km,
        "horizon_min": HORIZON_MIN,
        "speed_kmh": speed,
    }


def ellipse_polygon(ellipse: dict, vertices: int = 32) -> list[list[float]]:
    if vertices < 16:
        raise ValueError("a warning polygon needs at least 16 vertices")
    polygon = []
    bearing = math.radians(ellipse["bearing_deg"])
    for index in range(vertices):
        angle = math.tau * index / vertices
        along = ellipse["semi_major_km"] * math.cos(angle)
        across = ellipse["semi_minor_km"] * math.sin(angle)
        north = along * math.cos(bearing) - across * math.sin(bearing)
        east = along * math.sin(bearing) + across * math.cos(bearing)
        lat, lon = project_position(
            ellipse["latitude_deg"], ellipse["longitude_deg"], math.hypot(north, east),
            math.degrees(math.atan2(east, north)),
        )
        polygon.append([lat, lon])
    return [*polygon, polygon[0].copy()]


def camf_fields(alert: camf.CamfAlert) -> dict:
    fields = asdict(alert)
    for name in ("onset_utc", "reference_utc"):
        fields[name] = fields[name].isoformat() if fields[name] is not None else None
    fields["specific_settings_type"] = int(alert.specific_settings_type)
    return fields


def warning_event(track: Track, revision: int = 1, now: int | None = None, msg_type: str = "Alert",
                  position_uncertainty_km: float = POSITION_UNCERTAINTY_KM,
                  ellipse: dict | None = None, eta: list[int] | None = None,
                  area_description: str = "Зона загрози для Чернігова") -> dict:
    if isinstance(revision, bool) or not isinstance(revision, int) or revision < 1:
        raise ValueError("revision must be a positive integer")
    message_types = {"Alert": camf.MessageType.ALERT, "Update": camf.MessageType.UPDATE, "Cancel": camf.MessageType.ALL_CLEAR}
    if msg_type not in message_types:
        raise ValueError("msg_type must be Alert, Update or Cancel")
    timestamp = track.updated_ts if now is None else now
    issued = datetime.fromtimestamp(timestamp, UTC)
    eta_range = eta if ellipse is not None else eta_range_minutes(track, position_uncertainty_km)
    ellipse = ellipse or warning_ellipse(track, position_uncertainty_km)
    frame, error_km = camf.from_track(
        lat=ellipse["latitude_deg"], lon=ellipse["longitude_deg"],
        semi_major_km=ellipse["semi_major_km"], semi_minor_km=ellipse["semi_minor_km"],
        azimuth_deg=ellipse["azimuth_deg"], onset_utc=issued, duration_min=HORIZON_MIN,
        reference_utc=issued, hazard=camf.Hazard.CBRNE_AIR_STRIKE,
        severity=camf.Severity.SEVERE, instructions=camf.Instructions(primary=3),
        simulation_message_type=message_types[msg_type],
    )
    payload = camf.encode(frame)
    identifier = f"warning:{track.id}:{revision}"
    return {
        "specversion": "1.0", "type": "ua.chernihiv.warning.v1", "id": identifier,
        "source": "threatmap", "subject": f"track:{track.id}", "time": issued.isoformat(),
        "datacontenttype": "application/json",
        "data": {
            "warning_id": f"warning:{track.id}", "track_id": track.id, "revision": revision,
            "status": {"Alert": "warn", "Update": "update", "Cancel": "end"}[msg_type],
            "observation_ids": list(track.msg_keys), "eta_range_min": eta_range,
            "cap": {
                "identifier": identifier, "sender": "threatmap", "sent": issued.isoformat(),
                "status": "Test", "msgType": msg_type, "scope": "Public",
                "info": [{
                    "language": "uk-UA", "category": ["Safety"], "event": "Повітряна загроза",
                    "urgency": "Immediate", "severity": "Severe",
                    "certainty": "Likely" if track.confidence(timestamp) >= 0.55 else "Possible",
                    "instruction": "В укриття.",
                    "area": [{"areaDesc": area_description, "polygon": ellipse_polygon(ellipse), "ellipse": ellipse}],
                }],
            },
            "camf": {
                "camf_hex": payload.hex(), "bits": camf.to_bitstring(payload),
                "is_spec_compliant_provider": frame.is_spec_compliant_provider,
                "quantisation_error_km": error_km, "fields": camf_fields(frame),
            },
        },
    }
