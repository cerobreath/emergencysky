from __future__ import annotations

import copy
import json
import math
from dataclasses import dataclass

from .geo import angle_diff, bearing_deg, dist_to_city_km, haversine_km
from .models import TargetStatus, Valued
from .tracker import Track

KYIV_LATLON = (50.4501, 30.5234)
SAME_SPOT_KM = 3
TRACK_LEG_KM = 12
EST_MIN_AGE_S = 60
EST_MAX_KM = 20.0
EST_DEST_MAX_KM = 60.0
EST_MIN_KM = 1.0
CLASS_SPEED_KMH = {"strike_uav_piston": 165.0, "strike_uav_jet": 300.0}
NEAR_GUARD_KM = 15.0
GUARD_PALE_S = 10 * 60


def dest_latlon(t: Track, gaz) -> tuple[float, float] | None:
    for name in t.stated_to:
        parts: str | list[str] = name
        if isinstance(name, str) and name.strip().startswith("["):
            try:
                parts = json.loads(name)
            except ValueError:
                parts = name
        if isinstance(parts, str):
            parts = parts.split("/")
        pts = []
        for x in parts:
            x = str(x).strip()
            pl = gaz.by_pid.get(int(x[1:])) if x[:1] == "P" and x[1:].isdigit() else gaz.resolve(x)[0]
            if pl and pl.latlon:
                pts.append(pl.latlon)
            elif "Київ" in (pl.name if pl else x):
                pts.append(KYIV_LATLON)
        if pts:
            return sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)
    return None


def _leg(t: Track) -> float | None:
    return next((bearing_deg(p.latlon, t.last.latlon) for p in reversed(t.points[:-1])
                 if haversine_km(p.latlon, t.last.latlon) >= TRACK_LEG_KM), None) if t.last else None


def _stated(t: Track, gaz) -> float | None:
    dest = dest_latlon(t, gaz)
    if not (t.last and dest and dist_to_city_km(dest) < 200 and haversine_km(t.last.latlon, dest) >= SAME_SPOT_KM):
        return None
    b, leg = bearing_deg(t.last.latlon, dest), _leg(t)
    return b if leg is None or angle_diff(leg, b) <= 90 else None


def warning_view(t: Track, tax, gaz) -> Track:
    if t.heading.known or not t.last:
        return t
    b = _stated(t, gaz)
    dest = dest_latlon(t, gaz)
    v = speed_for(t, tax)
    if b is None or v is None or dest is None or haversine_km(t.last.latlon, dest) > EST_DEST_MAX_KM:
        return t
    view = copy.copy(t)
    view.heading = Valued(float(round(b)), "stated")
    if not t.speed.known and not t.speed_stated.known:
        view.speed = Valued(float(round(v)), "prior")
    return view


def course(t: Track, gaz) -> tuple[float | None, str]:
    if t.heading.value is not None:
        return float(t.heading.value), "computed"
    if not t.last:
        return None, "none"
    b = _stated(t, gaz)
    if b is not None:
        return b, "stated"
    leg = _leg(t)
    if leg is not None:
        return leg, "track"
    return bearing_deg(t.last.latlon, KYIV_LATLON), "prior"


def move(p: tuple[float, float], bearing: float, km: float) -> tuple[float, float]:
    b = math.radians(bearing)
    return (p[0] + km * math.cos(b) / 111.32, p[1] + km * math.sin(b) / (111.32 * math.cos(math.radians(p[0]))))


@dataclass
class Estimate:
    lat: float
    lon: float
    km: float
    age_min: float
    how: str
    speed_kmh: float
    deg: float = 0.0
    held: bool = False

    @property
    def latlon(self) -> tuple[float, float]:
        return self.lat, self.lon


def type_speed(type_id: str, tax) -> float | None:
    return CLASS_SPEED_KMH.get(tax.cls(type_id) or "") or tax.prior_speed_kmh(type_id)


def speed_for(t: Track, tax) -> float | None:
    if isinstance(t.speed.value, (int, float)) and t.speed.value > 0:
        return float(t.speed.value)
    if isinstance(t.speed_stated.value, (int, float)) and t.speed_stated.value > 0:
        return float(t.speed_stated.value)
    speeds = [v for x in t.type_candidates if (v := type_speed(x, tax))]
    return min(speeds) if speeds else None


def guarded(t: Track) -> bool:
    return bool(not t.route and t.last and (dist_to_city_km(t.last.latlon) <= NEAR_GUARD_KM or t.city_threat_sources))


def _approach_km(p: tuple[float, float], bearing: float) -> float:
    from .config import CITY_LATLON

    b = math.radians(bearing)
    dy = (CITY_LATLON[0] - p[0]) * 111.32
    dx = (CITY_LATLON[1] - p[1]) * 111.32 * math.cos(math.radians(p[0]))
    return max(0.0, dx * math.sin(b) + dy * math.cos(b))


def estimate(t: Track, now: int, tax, gaz) -> Estimate | None:
    if t.closed or t.route or not t.last or t.status != TargetStatus.MOVING:
        return None
    age = now - t.last.ts
    if age < EST_MIN_AGE_S:
        return None
    rot, how = course(t, gaz)
    dest = dest_latlon(t, gaz)
    if how == "stated" and dest is not None and haversine_km(t.last.latlon, dest) > EST_DEST_MAX_KM:
        rot = _leg(t)
        how = "track" if rot is not None else "none"
    guard = guarded(t)
    if guard and how != "stated" and dest and haversine_km(t.last.latlon, dest) <= EST_DEST_MAX_KM:
        b = _stated(t, gaz)
        if b is not None:
            rot, how = b, "stated"
    if rot is None or how not in ("computed", "stated", "track"):
        return None
    v = speed_for(t, tax)
    if not v:
        return None
    km = min(v * age / 3600, EST_MAX_KM)
    if how == "stated" and dest is not None:
        km = min(km, haversine_km(t.last.latlon, dest))
    held = False
    if guard and how != "stated":
        near = _approach_km(t.last.latlon, rot)
        held = near < km
        km = min(km, near)
    if km < EST_MIN_KM:
        return None
    lat, lon = move(t.last.latlon, rot, km)
    return Estimate(lat, lon, km, age / 60, how, v, rot, held)


def pale(t: Track, now: int, tax, gaz) -> bool:
    if not guarded(t) or now - t.updated_ts <= GUARD_PALE_S:
        return False
    e = estimate(t, now, tax, gaz)
    return e is None or e.held


PAWNS_MAX = 20
PAWN_STEP_KM = 2.5
PAWN_CLUSTER_KM = 2.0


def pawn_spots(t: Track, now: int, tax, gaz, est: Estimate | None = None) -> list[tuple[float, float]]:
    if not t.last:
        return []
    est = est if est is not None else estimate(t, now, tax, gaz)
    head = est.latlon if est else t.last.latlon
    n = max(1, min(t.count or 1, PAWNS_MAX))
    rot, how = (est.deg, est.how) if est else course(t, gaz)
    if rot is not None and how in ("computed", "stated", "track"):
        return [move(head, (rot + 180) % 360, PAWN_STEP_KM * i) for i in range(n)]
    if n == 1:
        return [head]
    return [move(head, (i * 137.508) % 360, PAWN_CLUSTER_KM * math.sqrt((i + 0.5) / n)) for i in range(n)]


def _seg_dist_km(p: tuple[float, float], a: tuple[float, float], b: tuple[float, float]) -> float:
    k = math.cos(math.radians(p[0]))
    ax, ay = (a[1] - p[1]) * 111.32 * k, (a[0] - p[0]) * 111.32
    bx, by = (b[1] - p[1]) * 111.32 * k, (b[0] - p[0]) * 111.32
    dx, dy = bx - ax, by - ay
    L2 = dx * dx + dy * dy
    u = 0.0 if L2 == 0 else max(0.0, min(1.0, -(ax * dx + ay * dy) / L2))
    return math.hypot(ax + u * dx, ay + u * dy)


def route_dist_km(route: list, p: tuple[float, float]) -> float | None:
    pts = [(r[0], r[1]) for r in route]
    if not pts:
        return None
    if len(pts) == 1:
        return haversine_km(p, pts[0])
    return min(_seg_dist_km(p, a, b) for a, b in zip(pts, pts[1:], strict=False))


def track_dist_km(t: Track, p: tuple[float, float] | None = None) -> float | None:
    from .config import CITY_LATLON

    p = p or CITY_LATLON
    if t.route:
        return route_dist_km(t.route, p)
    if t.last:
        return haversine_km(t.last.latlon, p) if p != CITY_LATLON else dist_to_city_km(t.last.latlon)
    return None


def nearest_place(gaz, p: tuple[float, float], max_km: float = 15.0) -> str | None:
    best, best_d = None, max_km
    for q in gaz.by_pid.values():
        if not (q.latlon and q.in_oblast and q.kind.startswith("НП")):
            continue
        d = haversine_km(p, q.latlon) - min(q.mentions, 500) / 250
        if d < best_d:
            best, best_d = q.name, d
    return best
