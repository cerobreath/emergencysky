from __future__ import annotations

import csv
import json
import math
from dataclasses import dataclass
from datetime import datetime, time
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

import h3

from .config import DATA_DIR
from .geo import haversine_km
from .tracker import Track
from .users import User
from .warning import ellipse_polygon, track_speed_kmh, warning_ellipse

KYIV = ZoneInfo("Europe/Kyiv")
PRIOR_ORDER = {"high": 0, "elevated": 1, "low": 2}
SENSITIVITY_ORDER = {"direct": 0, "standard": 1, "sensitive": 2}


def parse_quiet_time(value: str) -> time:
    parsed = time.fromisoformat(value)
    if len(value) != 5 or parsed.tzinfo is not None or parsed.second or parsed.microsecond:
        raise ValueError("quiet hours must use HH:MM")
    return parsed


def in_quiet_hours(subscriber: User, now: int) -> bool:
    if not subscriber.quiet_start or not subscriber.quiet_end:
        return False
    start, end = map(parse_quiet_time, (subscriber.quiet_start, subscriber.quiet_end))
    current = datetime.fromtimestamp(now, KYIV).time()
    return start <= current < end if start < end else current >= start or current < end if start > end else False


def ellipse_contains(ellipse: dict, latitude: float, longitude: float) -> bool:
    lat0, lon0 = ellipse["latitude_deg"], ellipse["longitude_deg"]
    distance = haversine_km((lat0, lon0), (latitude, longitude))
    lat1, lat2 = math.radians(lat0), math.radians(latitude)
    delta = math.radians(longitude - lon0)
    bearing = math.atan2(math.sin(delta) * math.cos(lat2),
                         math.cos(lat1) * math.sin(lat2) - math.sin(lat1) * math.cos(lat2) * math.cos(delta))
    angle = bearing - math.radians(ellipse["bearing_deg"])
    along, across = distance * math.cos(angle), distance * math.sin(angle)
    return (along / ellipse["semi_major_km"]) ** 2 + (across / ellipse["semi_minor_km"]) ** 2 <= 1 + 1e-10


def address_eta(track: Track, latitude: float, longitude: float) -> tuple[float, float] | None:
    speed = track_speed_kmh(track)
    if track.last is None or speed is None:
        return None
    minutes = haversine_km(track.last.latlon, (latitude, longitude)) / speed * 60
    return minutes * 0.7, minutes * 1.3


def tier_allows(sensitivity: str, inside: bool, eta: tuple[float, float] | None, prior_tier: str) -> bool:
    if not inside:
        return False
    if sensitivity == "sensitive":
        return True
    if eta is None:
        return False
    if sensitivity == "standard":
        return eta[1] <= 15
    if sensitivity == "direct":
        return eta[1] <= 10 and prior_tier in ("high", "elevated")
    raise ValueError("invalid sensitivity")


@dataclass(frozen=True)
class AddressRisk:
    inside_ellipse: bool
    eta_minutes: tuple[float, float] | None
    prior_tier: str
    send: bool
    people_in_zone: int | None = None


class RiskModel:
    def __init__(self, data_dir: Path = DATA_DIR):
        self.data_dir = Path(data_dir)
        calibration = json.loads((self.data_dir / "aci_ellipse.json").read_text())
        if calibration["target_coverage"] != 0.9:
            raise ValueError("expected 90 percent calibration")
        self.scale = next(run["scale_90"] for run in calibration["aci"] if run["gamma"] == 0.005)
        if not math.isfinite(self.scale) or self.scale <= 0:
            raise ValueError("invalid conformal scale")
        with (self.data_dir / "risk_prior_h3r7.csv").open(encoding="utf-8") as stream:
            self.prior = {row["h3"]: row for row in csv.DictReader(stream)}
        metadata = self.data_dir / "targeting_metadata.json"
        self.bounds = json.loads(metadata.read_text()).get("population_bounds") if metadata.exists() else None
        self.population = [(*h3.cell_to_latlng(cell), float(row["population_2025"]))
                           for cell, row in self.prior.items() if float(row.get("population_2025") or 0) > 0]

    def ellipse(self, track: Track, r0: float = 10.0) -> dict:
        ellipse = warning_ellipse(track, r0)
        for axis in ("semi_major_km", "semi_minor_km", "along_heading_km", "cross_heading_km"):
            ellipse[axis] *= self.scale
        ellipse["conformal_scale"] = self.scale
        return ellipse

    def people_in_zone(self, ellipse: dict) -> int | None:
        return self._people_in_zone(*(ellipse[field] for field in (
            "latitude_deg", "longitude_deg", "semi_major_km", "semi_minor_km", "bearing_deg")))

    @lru_cache(maxsize=256)
    def _people_in_zone(self, latitude: float, longitude: float, major: float, minor: float, bearing: float) -> int | None:
        ellipse = dict(zip(("latitude_deg", "longitude_deg", "semi_major_km", "semi_minor_km", "bearing_deg"),
                           (latitude, longitude, major, minor, bearing)))
        if not self.population or not self.bounds:
            return None
        west, south, east, north = self.bounds
        if any(not south <= lat <= north or not west <= lon <= east for lat, lon in ellipse_polygon(ellipse, 64)):
            return None
        return round(sum(people for lat, lon, people in self.population if ellipse_contains(ellipse, lat, lon)))

    def evaluate(self, track: Track, subscriber: User, now: int, ellipse: dict | None = None,
                 people: int | None = None) -> AddressRisk:
        if track.last is None or subscriber.latitude is None or subscriber.longitude is None:
            return AddressRisk(False, None, "low", False)
        ellipse = ellipse or self.ellipse(track)
        inside = ellipse_contains(ellipse, subscriber.latitude, subscriber.longitude)
        eta = address_eta(track, subscriber.latitude, subscriber.longitude)
        cell = h3.latlng_to_cell(subscriber.latitude, subscriber.longitude, 7)
        prior_tier = self.prior.get(cell, {}).get("tier", "low")
        send = tier_allows(subscriber.sensitivity, inside, eta, prior_tier)
        if in_quiet_hours(subscriber, now) and (eta is None or eta[1] > 10):
            send = False
        return AddressRisk(inside, eta, prior_tier, send, people)


@lru_cache(maxsize=1)
def default_risk_model() -> RiskModel:
    return RiskModel()
