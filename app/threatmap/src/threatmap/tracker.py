from __future__ import annotations

import itertools
from dataclasses import dataclass, field

from .config import CITY_NAME, source_profile
from .geo import dist_to_city_km, haversine_km, kinematics
from .models import ParseResult, PlaceRole, RawMessage, TargetObs, TargetStatus, Valued
from .taxonomy import Taxonomy, default_taxonomy

ACTIVE_WINDOW_S = 25 * 60
ASSOC_MAX_KM = 45.0
ASSOC_MAX_KM_FAST = 90.0
CONF_HALF_LIFE_S = 8 * 60
_FAST_CLASSES = {"strike_uav_jet", "light_cruise_missile", "cruise_missile", "ballistic"}
_CLOSING = {TargetStatus.SHOT_DOWN, TargetStatus.HIT, TargetStatus.LEFT_AREA}
_VMAX = {"strike_uav_piston": 250, "decoy": 250, "recon_uav": 200, "loitering_munition": 200,
         "strike_uav_jet": 700, "light_cruise_missile": 750, "cruise_missile": 1000, "ballistic": 3000,
         "guided_bomb": 900, "unknown": 700}


@dataclass
class TrackPoint:
    ts: int
    lat: float
    lon: float
    place: str
    role: PlaceRole
    source: str
    msg_key: str

    @property
    def latlon(self) -> tuple[float, float]:
        return (self.lat, self.lon)


@dataclass
class Track:
    id: int
    created_ts: int
    updated_ts: int
    type_candidates: list[str] = field(default_factory=list)
    type_evidence: str | None = None
    count: int | None = None
    status: TargetStatus = TargetStatus.MOVING
    points: list[TrackPoint] = field(default_factory=list)
    stated_to: list[str] = field(default_factory=list)
    origin: str | None = None
    speed_stated: Valued[float | str] = field(default_factory=Valued)
    altitude: Valued[float | str] = field(default_factory=Valued)
    speed: Valued[float] = field(default_factory=Valued)
    heading: Valued[float] = field(default_factory=Valued)
    msg_keys: list[str] = field(default_factory=list)
    source_hits: dict[str, int] = field(default_factory=dict)
    group_authors: set[str] = field(default_factory=set)
    city_threat_sources: dict[str, int] = field(default_factory=dict)
    lost_since: int | None = None
    area: str | None = None
    route: list = field(default_factory=list)
    closed: bool = False
    alerted: bool = False

    @property
    def last(self) -> TrackPoint | None:
        return self.points[-1] if self.points else None

    def dist_to_city(self) -> float | None:
        return dist_to_city_km(self.last.latlon) if self.last else None

    def to_city_stated(self) -> bool:
        return CITY_NAME in self.stated_to

    def confidence(self, now: int) -> float:
        miss = 1.0
        for src, ts in self.source_hits.items():
            w = source_profile(src).evidence_weight
            decay = 0.5 ** (max(0, now - ts) / CONF_HALF_LIFE_S)
            miss *= 1 - w * decay
        return 1 - miss

    def uncertainty_km(self, now: int, prior_speed_kmh: float | None) -> float | None:
        if not self.last:
            return None
        v = self.speed.value if isinstance(self.speed.value, (int, float)) else prior_speed_kmh
        if not v:
            return None
        return v * max(0, now - self.last.ts) / 3600


SUMMARY_SPREAD_KM = 20.0


def _scattered(places) -> bool:
    return any(haversine_km((a.lat, a.lon), (b.lat, b.lon)) > SUMMARY_SPREAD_KM
               for a, b in itertools.combinations(places, 2))


class Tracker:
    def __init__(self, tax: Taxonomy | None = None, start_id: int = 1):
        self.tax = tax or default_taxonomy()
        self.tracks: dict[int, Track] = {}
        self.msg_to_track: dict[str, list[int]] = {}
        self._ids = itertools.count(start_id)

    def active(self, now: int) -> list[Track]:
        out = []
        for t in self.tracks.values():
            if not t.closed and now - t.updated_ts > ACTIVE_WINDOW_S:
                t.closed = True
            if not t.closed:
                out.append(t)
        return out

    def _new(self, ts: int) -> Track:
        t = Track(id=next(self._ids), created_ts=ts, updated_ts=ts)
        self.tracks[t.id] = t
        return t

    def _type_compatible(self, track: Track, obs: TargetObs) -> bool:
        if not track.type_candidates or not obs.type_candidates:
            return True
        tc = {self.tax.cls(x) for x in track.type_candidates}
        oc = {self.tax.cls(x) for x in obs.type_candidates}
        return bool(tc & oc) or "unknown" in tc | oc

    def _gate_km(self, track: Track, obs: TargetObs, dt: int) -> float:
        classes = {self.tax.cls(x) for x in (track.type_candidates or obs.type_candidates)}
        vmax = max((_VMAX.get(c, 250) if c is not None else 250 for c in classes), default=400) if classes else 400
        reach = vmax * max(dt, 60) / 3600 * 1.3 + 15
        cap = ASSOC_MAX_KM_FAST if classes & _FAST_CLASSES else ASSOC_MAX_KM
        return min(cap, reach)

    def _speed_cap(self, t: Track) -> float | None:
        caps = [self.tax.max_speed_kmh(x) for x in t.type_candidates]
        if not caps or not all(caps):
            return None
        return max(cap for cap in caps if cap is not None)

    def _position(self, obs: TargetObs):
        for role in (PlaceRole.AT, PlaceRole.VIA):
            located = [p for p in obs.places_with(role) if p.located]
            if role == PlaceRole.AT and _scattered(located):
                continue
            if located:
                return located[0]
        return None

    def _associate(self, msg: RawMessage, obs: TargetObs, n_targets: int) -> tuple[Track | None, str]:
        now = msg.ts
        active = self.active(now)
        if msg.reply_to is not None:
            ids = self.msg_to_track.get(f"{msg.source}:{msg.reply_to}", [])
            cands = [self.tracks[i] for i in ids if not self.tracks[i].closed]
            if len(cands) == 1 or (cands and n_targets == 1):
                best = self._closest(cands, obs) if len(cands) > 1 else cands[0]
                if best and self._type_compatible(best, obs):
                    return best, "reply"
        pos = self._position(obs)
        if pos:
            scored = []
            for t in active:
                if not t.last or not self._type_compatible(t, obs):
                    continue
                d = haversine_km(t.last.latlon, (pos.lat, pos.lon))
                if d <= self._gate_km(t, obs, now - t.updated_ts):
                    scored.append((d + (now - t.updated_ts) / 60, t))
            if scored:
                return min(scored, key=lambda x: x[0])[1], "spatial"
            return None, "new"
        if obs.status != TargetStatus.MOVING or obs.speed_kmh.known or obs.altitude.known:
            same = [t for t in active if msg.source in t.source_hits and now - t.source_hits[msg.source] <= 10 * 60]
            if len(same) >= 1:
                return max(same, key=lambda t: t.source_hits[msg.source]), "recent_same_source"
        return None, "unplaced"

    def _closest(self, tracks: list[Track], obs: TargetObs) -> Track | None:
        pos = self._position(obs)
        if not pos:
            return max(tracks, key=lambda t: t.updated_ts)
        with_pts = [t for t in tracks if t.last]
        if not with_pts:
            return tracks[0]

        def distance(t: Track) -> float:
            last = t.last
            assert last is not None
            return haversine_km(last.latlon, (pos.lat, pos.lon))

        return min(with_pts, key=distance)

    def update(self, pr: ParseResult) -> list[Track]:
        msg = pr.msg
        touched: list[Track] = []
        for obs in pr.targets:
            track, how = self._associate(msg, obs, len(pr.targets))
            if track is None:
                if how == "unplaced" and not obs.places and not obs.type_candidates:
                    continue
                if not obs.places and obs.status != TargetStatus.MOVING:
                    continue
                track = self._new(msg.ts)
            self._apply(track, msg, obs, how, pr)
            touched.append(track)
        return touched

    def _apply(self, t: Track, msg: RawMessage, obs: TargetObs, how: str, pr: ParseResult) -> None:
        now = msg.ts
        t.updated_ts = max(t.updated_ts, now)
        t.msg_keys.append(msg.key)
        self.msg_to_track.setdefault(msg.key, []).append(t.id)
        t.source_hits[msg.source] = now
        if msg.author:
            t.group_authors.add(msg.author)
        if obs.type_candidates:
            if not t.type_candidates:
                t.type_candidates = list(obs.type_candidates)
                t.type_evidence = obs.type_evidence
            else:
                common = [x for x in t.type_candidates if x in obs.type_candidates]
                specific = self.tax.resolve(t.type_candidates + obs.type_candidates)
                t.type_candidates = common or specific
        t.count = obs.count or t.count
        if obs.speed_kmh.known:
            t.speed_stated = obs.speed_kmh
        if obs.altitude.known:
            t.altitude = obs.altitude
        for p in obs.places:
            if p.role == PlaceRole.TO and p.name:
                t.stated_to = [p.name] + p.alternatives
            elif p.role == PlaceRole.FROM and p.name and not t.origin:
                t.origin = p.name
        pos = self._position(obs)
        if pos:
            prev = t.last
            t.points.append(TrackPoint(now, pos.lat, pos.lon, pos.name or pos.raw, pos.role, msg.source, msg.key))
            if prev:
                v, h = kinematics(prev.latlon, prev.ts, (pos.lat, pos.lon), now)
                if v is not None and h is not None:
                    v = min(v, self._speed_cap(t) or v)
                    t.speed, t.heading = Valued(float(round(v)), "computed"), Valued(float(round(h)), "computed")
            t.lost_since = None
        if obs.city_threat_explicit or (pr.city_threat_explicit and len(pr.targets) == 1):
            t.city_threat_sources[msg.source] = now
        if obs.status == TargetStatus.LOST:
            t.status, t.lost_since = TargetStatus.LOST, now
        elif obs.status in _CLOSING:
            t.status, t.closed = obs.status, True
        elif obs.status != TargetStatus.MOVING or pos:
            t.status = obs.status if obs.status != TargetStatus.MOVING else TargetStatus.MOVING


def eta_minutes(track: Track) -> Valued[float]:
    if not track.last or not isinstance(track.speed.value, (int, float)):
        return Valued()
    d = dist_to_city_km(track.last.latlon)
    return Valued(round(d / track.speed.value * 60, 1), "computed")

