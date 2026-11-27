from __future__ import annotations

import json

from ..store import Store
from .state import MapState
from .tools import _hhmm

WRITE = ("create_track", "observe", "update_track", "merge_tracks", "split_track", "close_track")


def why_report(store: Store, state: MapState, arg: str) -> str:
    try:
        tid = state.resolve(int(arg.strip().lstrip("TtТт")))
    except ValueError:
        return "Формат: /why T12"
    t = state.tracks.get(tid)
    if not t:
        return f"T{tid}: такой цели нет (или она старше 3 часов)"
    status = "закрыта" if t.closed else t.status.value
    lines = [f"T{tid} · {', '.join(t.type_candidates) or '?'} · {status}"]
    texts = {}
    for k in t.msg_keys:
        src, mid = k.split(":", 1)
        row = store.q("SELECT text FROM messages WHERE source=? AND msg_id=?", src, int(mid))
        texts[k] = (row[0]["text"] or "").replace("\n", " ")[:80] if row else "?"
    if t.points:
        lines.append("Точки:")
        lines += [f"• {_hhmm(p.ts)} {p.place} — {p.source}: «{texts.get(p.msg_key, '?')}»" for p in t.points[-8:]]
    elif t.area:
        lines.append(f"Без точки: {t.area}")
    reasons = []
    for k in t.msg_keys[-10:]:
        for c in store.q("SELECT r.ts, c.name, c.args FROM agent_calls c JOIN agent_runs r ON r.id = c.run_id "
                         "WHERE r.msg_keys LIKE ? AND c.ok = 1 ORDER BY c.rowid", f'%"{k}"%'):
            if c["name"] not in WRITE:
                continue
            a = json.loads(c["args"] or "{}")
            if a.get("msg") == k:
                reasons.append(f"• {_hhmm(c['ts'])} {c['name']} ({k}): {a.get('why') or ''}"[:160])
    if reasons:
        lines.append("Решения агента:")
        lines += reasons[-8:]
    return "\n".join(lines)
