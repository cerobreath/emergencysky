from __future__ import annotations

import json

from ..store import Store
from .persist import _track
from .state import MapState


def snapshot(t) -> dict:
    d = {k: v for k, v in _track(t).items() if k not in ("points", "msg_keys")}
    d["n_points"] = len(t.points)
    return d


def flush(store: Store, st: MapState, run_id: int | None, now: int, touched=()) -> int:
    db = store.db
    for e in st.journal:
        if e["kind"] == "point":
            db.execute(
                "INSERT INTO agent_track_points (run_id, track_id, ts, lat, lon, place, zone_km, source, msg_key, "
                "merged_from) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (run_id, e["track"], e["ts"], e["lat"], e["lon"], e["place"], e["zone"], e["source"], e["msg"] or None,
                 e["from"]))
            continue
        db.execute(
            "INSERT INTO agent_track_changes (run_id, ts, track_id, kind, other_id, msg_key, data) VALUES (?,?,?,?,?,?,?)",
            (None if e.get("code") else run_id, now, e["track"], e["kind"], e.get("other"), e.get("msg"),
             json.dumps(e["data"], ensure_ascii=False) if e.get("data") else None))
        if e["kind"] == "retract":
            db.execute("UPDATE agent_track_points SET removed_run = ? WHERE track_id = ? AND msg_key = ? "
                       "AND removed_run IS NULL", (run_id or 0, e["track"], e["msg"]))
    for t in touched:
        db.execute("INSERT INTO agent_track_changes (run_id, ts, track_id, kind, data) VALUES (?,?,?,'state',?)",
                   (run_id, now, t.id, json.dumps(snapshot(t), ensure_ascii=False, default=sorted)))
    n = len(st.journal)
    st.journal.clear()
    return n
