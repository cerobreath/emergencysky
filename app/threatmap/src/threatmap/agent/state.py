from __future__ import annotations

import math
from dataclasses import dataclass, field

from ..config import is_channel, is_group
from ..explosions import ALERT_LINK_WINDOW_S, GROUP_WINDOW_S, ExplosionEvent, ExplosionTracker
from ..gazetteer import Gazetteer, Place
from ..geo import dist_to_city_km, haversine_km, kinematics
from ..models import ExplosionStatus, PlaceRole, RawMessage, TargetStatus, Valued
from ..motion import NEAR_GUARD_KM, track_dist_km
from ..taxonomy import Taxonomy
from ..tracker import ACTIVE_WINDOW_S, Track, TrackPoint

THREAT_MEMORY_S = 10 * 60
RECEDE_KM = 2.0
REVIVE_S = 60 * 60
CLEAR_OTHER_SOURCE_S = 10 * 60
OFFSET_ZONE_KM = 10.0


@dataclass
class Position:
    kind: str
    place: Place | None = None
    place2: Place | None = None
    direction: str | None = None
    area: str | None = None

    def point(self) -> tuple[float, float, str, float | None] | None:
        p, q = self.place, self.place2
        if self.kind == "place" and p and p.latlon:
            return *p.latlon, p.name, None
        if self.kind == "between" and p and q and p.latlon and q.latlon:
            return ((p.latlon[0] + q.latlon[0]) / 2, (p.latlon[1] + q.latlon[1]) / 2, f"{p.name}/{q.name}",
                    haversine_km(p.latlon, q.latlon) / 2)
        if self.kind == "offset" and p and p.latlon:
            return *p.latlon, f"{self.direction or ''} {p.name}".strip(), OFFSET_ZONE_KM
        return None


@dataclass
class Note:
    id: int
    text: str
    created: int
    expires: int
    remind_at: int | None = None
    track_id: int | None = None
    msgs: list[str] = field(default_factory=list)
    done: bool = False


@dataclass
class Commit:
    touched: list[Track] = field(default_factory=list)
    explosions: list[ExplosionEvent] = field(default_factory=list)
    city_events: list[dict] = field(default_factory=list)
    proposals: list[dict] = field(default_factory=list)
    changed: bool = False
    tmp_ids: dict[str, int] = field(default_factory=dict)


class MapState:
    def __init__(self, gaz: Gazetteer, tax: Taxonomy, start_track_id: int = 1, start_expl_id: int = 1):
        self.gaz, self.tax = gaz, tax
        self.tracks: dict[int, Track] = {}
        self.redirect: dict[int, int] = {}
        self.parents: dict[int, int] = {}
        self.msg_to_tracks: dict[str, list[int]] = {}
        self.expl = ExplosionTracker(start_id=start_expl_id)
        self.notes: dict[int, Note] = {}
        self.situations: list[dict] = []
        self.city_events: list[dict] = []
        self.zone_km: dict[tuple[int, int], float] = {}
        self.speed_basis: dict[int, tuple[float, int]] = {}
        self.code_events: list[str] = []
        self.journal: list[dict] = []
        self._next_track = start_track_id
        self._next_note = 1
        self.version = 0

    def resolve(self, tid: int) -> int:
        seen = set()
        while tid in self.redirect and tid not in seen:
            seen.add(tid)
            tid = self.redirect[tid]
        return tid

    def active(self, now: int) -> list[Track]:
        out = []
        for t in self.tracks.values():
            if not t.closed and now - t.updated_ts > ACTIVE_WINDOW_S:
                t.closed = True
                self.code_events.append(f"T{t.id} закрита кодом: {ACTIVE_WINDOW_S // 60} хв без оновлень")
                self.journal.append({"kind": "timeout", "track": t.id, "code": True})
            if not t.closed:
                self._threat_safety(t, now)
                out.append(t)
        return out

    @staticmethod
    def threatened(t: Track) -> bool:
        return bool(t.city_threat_sources)

    def threat_ids(self, tracks: list[Track]) -> set[int]:
        return {t.id for t in tracks if not t.closed and self.threatened(t)}

    def _threat_safety(self, t: Track, now: int) -> None:
        if t.city_threat_sources and t.route and now - max(t.city_threat_sources.values()) > THREAT_MEMORY_S:
            t.city_threat_sources.clear()
            self.code_events.append(f"T{t.id}: загрозу місту на потоці знято кодом — {THREAT_MEMORY_S // 60} хв без "
                                    "нового слова про місто")
            self.journal.append({"kind": "threat_off", "track": t.id, "code": True, "data": {"stream": True}})
            return
        if not t.city_threat_sources or t.route or len(t.points) < 2:
            return
        last, prev = t.points[-1], t.points[-2]
        d, d_prev = dist_to_city_km(last.latlon), dist_to_city_km(prev.latlon)
        if d > NEAR_GUARD_KM and d >= d_prev + RECEDE_KM and last.ts > max(t.city_threat_sources.values()):
            t.city_threat_sources.clear()
            self.code_events.append(f"T{t.id}: загрозу місту знято кодом — віддаляється, {d:.0f} км від міста")
            self.journal.append({"kind": "threat_off", "track": t.id, "code": True, "data": {"km": round(d, 1)}})

    def quiet_streams(self, now: int) -> list[Track]:
        return [t for t in self.tracks.values() if t.closed and t.route and self.timed_out(t)
                and now - (t.updated_ts + ACTIVE_WINDOW_S) <= REVIVE_S]

    @staticmethod
    def timed_out(t: Track) -> bool:
        return t.closed and t.status in (TargetStatus.MOVING, TargetStatus.CIRCLING, TargetStatus.LOST)

    def _revive(self, t: Track, m: RawMessage | None) -> None:
        if t.closed and t.route and self.timed_out(t):
            t.closed = False
            self.journal.append({"kind": "revive", "track": t.id, "msg": m.key if m else None, "data": None})

    def near_or_threat(self, t: Track, now: int) -> bool:
        d = track_dist_km(t)
        return (d is not None and d <= NEAR_GUARD_KM) or self.threatened(t)

    def city_alarm(self, now: int) -> dict | None:
        for e in reversed(self.city_events):
            if now - e["ts"] > THREAT_MEMORY_S:
                return None
            return e if e["kind"] == "threat" else None
        return None

    def open_explosions(self, now: int, window_s: int = 3 * 3600) -> list[ExplosionEvent]:
        return [e for e in self.expl.events if now - e.ts <= window_s]

    def live_notes(self, now: int) -> list[Note]:
        return [n for n in self.notes.values() if not n.done and n.expires > now]

    def due_reminders(self, now: int) -> list[Note]:
        return [n for n in self.live_notes(now) if n.remind_at and n.remind_at <= now]

    def apply(self, ops: list[dict], msgs: dict[str, RawMessage], now: int, last_alert: tuple[int, int] | None) -> Commit:
        c = Commit()
        touched: dict[int, Track] = {}

        def log(kind: str, t: Track, m: RawMessage | None, other: int | None = None, **data) -> None:
            self.journal.append({"kind": kind, "track": t.id, "other": other, "msg": data.pop("msg", None) or
                                 (m.key if m else None), "data": data or None})

        def tid_of(ref) -> int | None:
            if isinstance(ref, str) and ref in c.tmp_ids:
                return c.tmp_ids[ref]
            if isinstance(ref, str) and ref[:1] in ("N", "S"):
                return None
            try:
                return self.resolve(int(str(ref).lstrip("T")))
            except ValueError:
                return None

        def track_of(ref) -> Track | None:
            tid = tid_of(ref)
            return self.tracks.get(tid) if tid is not None else None

        t: Track | None
        for op in ops:
            kind = op["op"]
            m = msgs.get(op.get("msg", ""))
            if kind == "create":
                t = Track(id=self._next_track, created_ts=m.ts if m else now, updated_ts=m.ts if m else now)
                self._next_track += 1
                self.tracks[t.id] = t
                c.tmp_ids[op["tmp"]] = t.id
                t.type_candidates = list(op.get("types") or [])
                t.type_evidence = op.get("type_conf")
                t.count = op.get("count")
                if op.get("status") == "lost":
                    t.status, t.lost_since = TargetStatus.LOST, m.ts if m else now
                if op.get("parent") is not None:
                    self.parents[t.id] = op["parent"]
                self._set_dest(t, op.get("dest"))
                t.origin = op.get("origin")
                self._values(t, op.get("values"))
                if op.get("route"):
                    t.route = list(op["route"])
                log("create", t, m, op.get("parent"), **({"route": [r[2] for r in t.route]} if t.route else {}))
                self._evidence(t, m, op.get("position"), op.get("role", "position"), now)
                touched[t.id] = t
            elif kind == "observe":
                t = track_of(op["track"])
                if t:
                    self._revive(t, m)
                    log("observe", t, m, role=op["role"])
                    self._evidence(t, m, op.get("position"), op["role"], now)
                    touched[t.id] = t
            elif kind == "update":
                t = track_of(op["track"])
                if t:
                    self._revive(t, m)
                    if op.get("types"):
                        t.type_candidates = list(op["types"])
                        t.type_evidence = op.get("type_conf") or t.type_evidence
                    if op.get("count"):
                        t.count = op["count"]
                    if op.get("speed_reliable") is False:
                        t.speed = Valued()
                        self.speed_basis.pop(t.id, None)
                    self._set_dest(t, op.get("dest"))
                    if op.get("origin"):
                        t.origin = op["origin"]
                    self._values(t, op.get("values"))
                    if op.get("route") is not None:
                        t.route = list(op["route"])
                    self._touch(t, m)
                    if op.get("route") is not None:
                        log("update", t, m, route=[r[2] for r in t.route])
                    else:
                        log("update", t, m)
                    touched[t.id] = t
            elif kind == "merge":
                keep, drop = track_of(op["keep"]), track_of(op["drop"])
                if keep and drop and keep is not drop:
                    log("merge", keep, m, drop.id)
                    self._merge(keep, drop)
                    touched[keep.id] = keep
            elif kind == "split":
                t = track_of(op["track"])
                if t:
                    for i in range(max(1, op["n"]) - 1):
                        nt = Track(id=self._next_track, created_ts=t.created_ts, updated_ts=t.updated_ts,
                                   type_candidates=list(t.type_candidates), points=list(t.points[-1:]))
                        self._next_track += 1
                        self.tracks[nt.id] = nt
                        self.parents[nt.id] = t.id
                        c.tmp_ids[f"{op['tmp']}.{i + 1}"] = nt.id
                        log("split", nt, m, t.id)
                        for p in nt.points:
                            self._point(nt, p, self.zone_km.get((t.id, len(t.points) - 1)), t.id)
                        touched[nt.id] = nt
                    if t.count:
                        t.count = max(1, t.count - (op["n"] - 1))
                    self._touch(t, m)
                    touched[t.id] = t
            elif kind == "close":
                t = track_of(op["track"])
                if t:
                    self._touch(t, m)
                    t.closed = True
                    t.status = {"shot_down": TargetStatus.SHOT_DOWN, "hit": TargetStatus.HIT,
                                "left_area": TargetStatus.LEFT_AREA}.get(op["reason"], TargetStatus.UNKNOWN)
                    log("close", t, m, status=t.status.value)
                    touched[t.id] = t
            elif kind == "lost":
                t = track_of(op["track"])
                if t:
                    self._touch(t, m)
                    t.status, t.lost_since = TargetStatus.LOST, (m.ts if m else now)
                    log("lost", t, m)
                    touched[t.id] = t
            elif kind == "city_event":
                e = {"kind": op["kind"], "ts": m.ts if m else now, "source": m.source if m else None,
                     "msg": op.get("msg"), "why": op.get("why")}
                self.city_events.append(e)
                c.city_events.append(e)
            elif kind == "explosion":
                ev = self._explosion(op, m, now, last_alert)
                if ev and ev not in c.explosions:
                    c.explosions.append(ev)
            elif kind == "explosion_update":
                ev = next((e for e in self.expl.events if e.id == op["id"]), None)
                if ev and self._may_set_status(m) and ExplosionTracker._upgrade(
                        ev, ExplosionStatus(op["status"]), op.get("hedged", True)):
                    ev.msg_keys.append(op["msg"])
                    ev.updated_ts = m.ts if m else now
                    if ev not in c.explosions:
                        c.explosions.append(ev)
            elif kind == "situation":
                self.situations.append({**op, "ts": m.ts if m else now})
            elif kind == "propose_alert":
                c.proposals.append({"track": tid_of(op.get("track")), "why": op.get("why")})
            elif kind == "note":
                n = Note(self._next_note, op["text"][:200], now, now + 60 * min(180, max(5, op.get("ttl_min") or 60)),
                         op.get("remind_at"), tid_of(op["track"]) if op.get("track") else None, op.get("msgs") or [])
                self._next_note += 1
                self.notes[n.id] = n
            elif kind == "note_done":
                if op["id"] in self.notes:
                    self.notes[op["id"]].done = True
            elif kind == "retract":
                for tid in self.msg_to_tracks.get(op["msg"], []):
                    t = self.tracks.get(self.resolve(tid))
                    if t:
                        log("retract", t, None, msg=op["msg"])
                        self._retract(t, op["msg"])
                        touched[t.id] = t
        c.touched = list(touched.values())
        c.changed = bool(c.touched or c.explosions or c.city_events)
        if c.changed:
            self.version += 1
        return c

    def _touch(self, t: Track, m: RawMessage | None) -> None:
        if not m:
            return
        t.updated_ts = max(t.updated_ts, m.edited_ts or m.ts)
        if m.key not in t.msg_keys:
            t.msg_keys.append(m.key)
        self.msg_to_tracks.setdefault(m.key, [])
        if t.id not in self.msg_to_tracks[m.key]:
            self.msg_to_tracks[m.key].append(t.id)
        t.source_hits[m.source] = m.ts
        if m.author:
            t.group_authors.add(m.author)

    def _evidence(self, t: Track, m: RawMessage | None, pos: Position | None, role: str, now: int) -> None:
        self._touch(t, m)
        ts = (m.ts if m else now)
        if pos is not None:
            pt = pos.point()
            if pt:
                lat, lon, label, zone = pt
                prev = t.last
                tp = TrackPoint(ts, lat, lon, label, PlaceRole.AT, m.source if m else "agent", m.key if m else "")
                idx = len(t.points)
                while idx > 0 and t.points[idx - 1].ts > ts:
                    idx -= 1
                t.points.insert(idx, tp)
                if zone:
                    self.zone_km[(t.id, idx)] = zone
                self._point(t, tp, zone)
                if prev and idx == len(t.points) - 1:
                    exact = not zone and (t.id, idx - 1) not in self.zone_km
                    v, h = kinematics(prev.latlon, prev.ts, (lat, lon), ts) if exact else (None, None)
                    if v is not None and h is not None:
                        t.speed, t.heading = Valued(float(round(v)), "computed"), Valued(float(round(h)), "computed")
                        self.speed_basis[t.id] = (haversine_km(prev.latlon, (lat, lon)), ts - prev.ts)
                    else:
                        t.speed, t.heading = Valued(), Valued()
                        self.speed_basis.pop(t.id, None)
                t.lost_since = None
                t.area = None
                if t.status == TargetStatus.LOST:
                    t.status = TargetStatus.MOVING
            else:
                t.area = pos.area or (pos.place.name if pos.place else None) or t.area
        if role == "city_threat" and m:
            if not is_group(m.source):
                t.city_threat_sources[m.source] = ts
        elif role == "no_city_threat":
            t.city_threat_sources.clear()
        elif role == "lost":
            t.status, t.lost_since = TargetStatus.LOST, ts

    def _point(self, t: Track, p: TrackPoint, zone: float | None, copied_from: int | None = None) -> None:
        self.journal.append({"kind": "point", "track": t.id, "ts": p.ts, "lat": p.lat, "lon": p.lon, "place": p.place,
                             "zone": zone, "source": p.source, "msg": p.msg_key, "from": copied_from})

    def _set_dest(self, t: Track, dest: str | None) -> None:
        if dest:
            t.stated_to = [dest]

    def _values(self, t: Track, values: dict | None) -> None:
        for k, v in (values or {}).items():
            if v is None:
                continue
            try:
                val = Valued(v if v == "low" else float(v), "stated")
            except (TypeError, ValueError):
                continue
            if k == "speed_kmh":
                t.speed_stated = val
            elif k == "altitude_m":
                t.altitude = val

    def _merge(self, keep: Track, drop: Track) -> None:
        for i, p in enumerate(drop.points):
            self._point(keep, p, self.zone_km.get((drop.id, i)), drop.id)
        pts = sorted(keep.points + drop.points, key=lambda p: p.ts)
        keep.points = pts
        keep.msg_keys += [k for k in drop.msg_keys if k not in keep.msg_keys]
        for s, ts in drop.source_hits.items():
            keep.source_hits[s] = max(ts, keep.source_hits.get(s, 0))
        for s, ts in drop.city_threat_sources.items():
            keep.city_threat_sources[s] = max(ts, keep.city_threat_sources.get(s, 0))
        keep.group_authors |= drop.group_authors
        keep.alerted = keep.alerted or drop.alerted
        keep.type_candidates = keep.type_candidates or drop.type_candidates
        keep.route = keep.route or drop.route
        keep.updated_ts = max(keep.updated_ts, drop.updated_ts)
        drop.closed = True
        self.redirect[drop.id] = keep.id
        for k in drop.msg_keys:
            self.msg_to_tracks[k] = [keep.id if i == drop.id else i for i in self.msg_to_tracks.get(k, [])]
        for e in self.expl.events:
            if e.alert_track_id == drop.id:
                e.alert_track_id = keep.id

    def _retract(self, t: Track, msg_key: str) -> None:
        t.points = [p for p in t.points if p.msg_key != msg_key]
        t.msg_keys = [k for k in t.msg_keys if k != msg_key]
        if not t.points and not t.msg_keys:
            t.closed = True

    @staticmethod
    def _may_set_status(m: RawMessage | None) -> bool:
        return m is not None and is_channel(m.source)

    def _explosion(self, op: dict, m: RawMessage | None, now: int, last_alert) -> ExplosionEvent | None:
        if op["where"] != "city" or not m:
            return None
        ts = m.ts
        ev = next((e for e in reversed(self.expl.events) if ts - e.ts <= GROUP_WINDOW_S), None)
        if ev is None:
            ev = ExplosionEvent(id=self.expl._next, ts=ts, updated_ts=ts)
            self.expl._next += 1
            if last_alert and ts - last_alert[0] <= ALERT_LINK_WINDOW_S:
                ev.alert_track_id, ev.with_warning = last_alert[1], True
            self.expl.events.append(ev)
        ev.msg_keys.append(m.key)
        status = op.get("status") or "unclear"
        if status != "unclear" and self._may_set_status(m):
            ExplosionTracker._upgrade(ev, ExplosionStatus(status), op.get("hedged", True))
        return ev


def bearing_name(deg: float) -> str:
    names = ["север", "северо-восток", "восток", "юго-восток", "юг", "юго-запад", "запад", "северо-запад"]
    return names[int(((deg % 360) + 22.5) // 45) % 8]


def point_in_rings(lat: float, lon: float, rings: list[list[tuple[float, float]]]) -> bool:
    inside = False
    for ring in rings:
        n = len(ring)
        for i in range(n):
            x1, y1 = ring[i]
            x2, y2 = ring[(i + 1) % n]
            if (y1 > lat) != (y2 > lat) and lon < (x2 - x1) * (lat - y1) / ((y2 - y1) or 1e-12) + x1:
                inside = not inside
    return inside


def km_to_rings(lat: float, lon: float, rings: list[list[tuple[float, float]]]) -> float:
    best = math.inf
    for ring in rings:
        for x, y in ring[::3]:
            best = min(best, haversine_km((lat, lon), (y, x)))
    return best
