from __future__ import annotations

import json
import time

from ..explosions import ExplosionEvent
from ..models import ExplosionStatus, PlaceRole, TargetStatus, Valued
from ..store import Store
from ..tracker import Track, TrackPoint
from .state import MapState, Note

KEEP_S = 3 * 3600


def _v(x: Valued) -> list:
    return [x.value, x.source]


def _track(t: Track) -> dict:
    return {
        "id": t.id, "created_ts": t.created_ts, "updated_ts": t.updated_ts, "types": t.type_candidates,
        "type_evidence": t.type_evidence, "count": t.count, "status": t.status.value,
        "points": [[p.ts, p.lat, p.lon, p.place, p.role.value, p.source, p.msg_key] for p in t.points],
        "stated_to": t.stated_to, "origin": t.origin, "speed_stated": _v(t.speed_stated), "altitude": _v(t.altitude),
        "speed": _v(t.speed), "heading": _v(t.heading), "msg_keys": t.msg_keys, "source_hits": t.source_hits,
        "group_authors": sorted(t.group_authors), "city_threat_sources": t.city_threat_sources,
        "lost_since": t.lost_since, "closed": t.closed, "alerted": t.alerted, "area": t.area,
        "route": [list(r) for r in t.route],
    }


def _untrack(d: dict) -> Track:
    t = Track(id=d["id"], created_ts=d["created_ts"], updated_ts=d["updated_ts"])
    t.type_candidates, t.type_evidence, t.count = d["types"], d["type_evidence"], d["count"]
    t.status = TargetStatus(d["status"])
    t.points = [TrackPoint(p[0], p[1], p[2], p[3], PlaceRole(p[4]), p[5], p[6]) for p in d["points"]]
    t.stated_to, t.origin = d["stated_to"], d["origin"]
    t.speed_stated, t.altitude = Valued(*d["speed_stated"]), Valued(*d["altitude"])
    t.speed, t.heading = Valued(*d["speed"]), Valued(*d["heading"])
    t.msg_keys, t.source_hits = d["msg_keys"], d["source_hits"]
    t.group_authors = set(d["group_authors"])
    t.city_threat_sources = d["city_threat_sources"]
    t.lost_since, t.closed, t.alerted, t.area = d["lost_since"], d["closed"], d["alerted"], d.get("area")
    t.route = [tuple(r) for r in d.get("route") or []]
    return t


def dump(st: MapState, now: int) -> dict:
    keep = {i: t for i, t in st.tracks.items() if not t.closed or now - t.updated_ts <= KEEP_S}
    keys = {k for t in keep.values() for k in t.msg_keys}
    return {
        "version": st.version, "next_track": st._next_track, "next_note": st._next_note, "next_expl": st.expl._next,
        "tracks": [_track(t) for t in keep.values()],
        "redirect": {str(k): v for k, v in st.redirect.items() if v in keep},
        "parents": {str(k): v for k, v in st.parents.items() if k in keep},
        "msg_to_tracks": {k: v for k, v in st.msg_to_tracks.items() if k in keys},
        "zone_km": [[k[0], k[1], v] for k, v in st.zone_km.items() if k[0] in keep],
        "speed_basis": {str(k): v for k, v in st.speed_basis.items() if k in keep},
        "notes": [n.__dict__ for n in st.notes.values() if not n.done and n.expires > now],
        "situations": [s for s in st.situations if now - s["ts"] <= KEEP_S],
        "city_events": [e for e in st.city_events if now - e["ts"] <= KEEP_S],
        "explosions": [{"id": e.id, "ts": e.ts, "status": e.status.value, "hedged": e.hedged, "msg_keys": e.msg_keys,
                        "alert_track_id": e.alert_track_id, "with_warning": e.with_warning, "updated_ts": e.updated_ts}
                       for e in st.expl.events if now - e.ts <= KEEP_S],
    }


def load(st: MapState, d: dict) -> None:
    st.version = d["version"]
    st._next_track = max(st._next_track, d["next_track"])
    st._next_note = d["next_note"]
    st.expl._next = max(st.expl._next, d["next_expl"])
    st.tracks = {t.id: t for t in map(_untrack, d["tracks"])}
    st.redirect = {int(k): v for k, v in d["redirect"].items()}
    st.parents = {int(k): v for k, v in d["parents"].items()}
    st.msg_to_tracks = d["msg_to_tracks"]
    st.zone_km = {(a, b): v for a, b, v in d["zone_km"]}
    st.speed_basis = {int(k): tuple(v) for k, v in d["speed_basis"].items()}
    st.notes = {n["id"]: Note(**n) for n in d["notes"]}
    st.situations, st.city_events = d["situations"], d["city_events"]
    st.expl.events = [ExplosionEvent(id=e["id"], ts=e["ts"], status=ExplosionStatus(e["status"]), hedged=e["hedged"],
                                     msg_keys=e["msg_keys"], alert_track_id=e["alert_track_id"],
                                     with_warning=e["with_warning"], updated_ts=e["updated_ts"]) for e in d["explosions"]]


def save(store: Store, st: MapState, now: int | None = None) -> None:
    now = now or int(time.time())
    store.db.execute("INSERT OR REPLACE INTO agent_state (id, saved_ts, data) VALUES (1, ?, ?)",
                     (time.time(), json.dumps(dump(st, now), ensure_ascii=False)))


def restore(store: Store, st: MapState) -> bool:
    row = store.q("SELECT data FROM agent_state WHERE id = 1")
    if not row:
        return False
    load(st, json.loads(row[0]["data"]))
    return True
