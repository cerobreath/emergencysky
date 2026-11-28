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
from .learning.online import bounded_scale, offline_scale
from .learning.policy import COST_LOSS, policies
from .population import PopulationGrid
from .tracker import Track
from .users import User
from .warning import track_speed_kmh, warning_ellipse

KYIV = ZoneInfo("Europe/Kyiv")
PRIOR_ORDER = {"high": 0, "elevated": 1, "low": 2}
SENSITIVITY_ORDER = {"direct": 0, "standard": 1, "sensitive": 2}


def _oblast_rings(data_dir: Path) -> list | None:
    path = data_dir / "oblast_boundary.json"
    if not path.exists():
        return None
    boundary = json.loads(path.read_text(encoding="utf-8"))
    return boundary["outer"] + boundary["inner"]


def load_prior(path: Path) -> dict[str, dict]:
    if not path.is_file():
        return {}
    with path.open(encoding="utf-8") as stream:
        return {row["h3"]: row for row in csv.DictReader(stream)}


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
    if eta is None:
        return False
    if sensitivity == "sensitive":
        return eta[1] <= 30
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
    def __init__(self, data_dir: Path = DATA_DIR, store=None):
        self.data_dir = Path(data_dir)
        self.store = store
        self.offline_scale = offline_scale(self.data_dir)
        self.prior = load_prior(self.data_dir / "risk_prior_h3r7.csv")
        self._cached_people_in_zone = lru_cache(maxsize=256)(self._people_in_zone)
        self.population = PopulationGrid.load(self.data_dir / "ghsl_chernihiv_1km.npz", clip_rings=_oblast_rings(self.data_dir))

    @property
    def scale(self):
        state = self.store.learning_state("conformal", {}) if self.store is not None else {}
        return bounded_scale(state.get("scale", self.offline_scale), self.offline_scale)

    def ellipse(self, track: Track, r0: float = 10.0) -> dict:
        ellipse = warning_ellipse(track, r0)
        scale = self.scale
        for axis in ("semi_major_km", "semi_minor_km", "along_heading_km", "cross_heading_km"):
            ellipse[axis] *= scale
        ellipse["conformal_scale"] = scale
        return ellipse

    def people_in_zone(self, ellipse: dict) -> int | None:
        return self._cached_people_in_zone(*(ellipse[field] for field in (
            "latitude_deg", "longitude_deg", "semi_major_km", "semi_minor_km", "bearing_deg")))

    def _people_in_zone(self, latitude: float, longitude: float, major: float, minor: float, bearing: float) -> int | None:
        ellipse = dict(zip(("latitude_deg", "longitude_deg", "semi_major_km", "semi_minor_km", "bearing_deg"),
                           (latitude, longitude, major, minor, bearing), strict=True))
        return self.population.people_in_zone(ellipse) if self.population is not None else None

    def evaluate(self, track: Track, subscriber: User, now: int, ellipse: dict | None = None,
                 people: int | None = None, policy=None) -> AddressRisk:
        if track.last is None or subscriber.latitude is None or subscriber.longitude is None:
            return AddressRisk(False, None, "low", False)
        ellipse = ellipse or self.ellipse(track)
        inside = ellipse_contains(ellipse, subscriber.latitude, subscriber.longitude)
        eta = address_eta(track, subscriber.latitude, subscriber.longitude)
        cell = h3.latlng_to_cell(subscriber.latitude, subscriber.longitude, 7)
        prior_tier = self.prior.get(cell, {}).get("tier", "low")
        policy = policy or policies(self.store)[0]
        ratio = policy.threshold(subscriber.sensitivity) / COST_LOSS[subscriber.sensitivity]
        policy_eta = tuple(value * ratio for value in eta) if eta is not None else None
        send = tier_allows(subscriber.sensitivity, inside, policy_eta, prior_tier)
        if in_quiet_hours(subscriber, now) and (eta is None or eta[1] > 10):
            send = False
        return AddressRisk(inside, eta, prior_tier, send, people)


@lru_cache(maxsize=1)
def default_risk_model() -> RiskModel:
    return RiskModel()
