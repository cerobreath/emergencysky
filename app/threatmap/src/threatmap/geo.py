from __future__ import annotations

import math

from .config import CITY_LATLON, NEAR_RING_KM

EARTH_R_KM = 6371.0
_DIRS_RU = ["севера", "северо-востока", "востока", "юго-востока", "юга", "юго-запада", "запада", "северо-запада"]

MIN_SPEED_DIST_KM = 8.0
MIN_SPEED_DT_S = 60
MAX_PLAUSIBLE_KMH = 1200.0


def haversine_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    la1, lo1 = map(math.radians, a)
    la2, lo2 = map(math.radians, b)
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * EARTH_R_KM * math.asin(math.sqrt(h))


def bearing_deg(a: tuple[float, float], b: tuple[float, float]) -> float:
    la1, lo1 = map(math.radians, a)
    la2, lo2 = map(math.radians, b)
    y = math.sin(lo2 - lo1) * math.cos(la2)
    x = math.cos(la1) * math.sin(la2) - math.sin(la1) * math.cos(la2) * math.cos(lo2 - lo1)
    return (math.degrees(math.atan2(y, x)) + 360) % 360


def angle_diff(a: float, b: float) -> float:
    d = abs(a - b) % 360
    return 360 - d if d > 180 else d


def from_direction_ru(point: tuple[float, float], center: tuple[float, float] = CITY_LATLON) -> str:
    b = bearing_deg(center, point)
    return _DIRS_RU[int((b + 22.5) // 45) % 8]


def dist_to_city_km(point: tuple[float, float]) -> float:
    return haversine_km(point, CITY_LATLON)


def ring(point: tuple[float, float]) -> str:
    d = dist_to_city_km(point)
    if d <= 3:
        return "city"
    if d <= NEAR_RING_KM:
        return "near"
    if d <= 40:
        return "mid"
    return "far"


ORIGINS = {"bryansk": (53.243, 34.364), "kursk": (51.730, 36.193), "sumy": (50.907, 34.798),
           "belarus": (52.424, 31.014), "kyiv": (50.450, 30.523)}


def kinematics(
    p1: tuple[float, float], t1: int, p2: tuple[float, float], t2: int
) -> tuple[float | None, float | None]:
    dt = t2 - t1
    if dt < MIN_SPEED_DT_S:
        return None, None
    d = haversine_km(p1, p2)
    if d < MIN_SPEED_DIST_KM:
        return None, None
    v = d / dt * 3600
    if v > MAX_PLAUSIBLE_KMH:
        return None, None
    return v, bearing_deg(p1, p2)


def eta_min(point: tuple[float, float], speed_kmh: float | None) -> float | None:
    if not speed_kmh:
        return None
    return dist_to_city_km(point) / speed_kmh * 60


def heading_to_city(point: tuple[float, float], heading: float | None, tol_deg: float = 35) -> bool | None:
    if heading is None:
        return None
    return angle_diff(heading, bearing_deg(point, CITY_LATLON)) <= tol_deg
