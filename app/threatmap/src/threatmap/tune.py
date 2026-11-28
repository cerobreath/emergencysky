from __future__ import annotations

import itertools
import json
from datetime import datetime

from .backtest import KYIV, Score, load_truth, score
from .store import Store

COOLDOWN_S = 8 * 60
GRID: dict[str, list[float]] = {
    "near_km": [3, 5, 8, 10, 15],
    "eta_max": [0, 3, 5, 8],
    "second_far": [True, False],
    "authors_min": [2, 3, 99],
    "min_conf": [0.3, 0.55, 0.7],
    "sources_trigger": [2, 99],
}


def load_log(db: str) -> list[tuple[int, int, dict]]:
    return [(r["ts"], r["track_id"], json.loads(r["features"]))
            for r in Store(db).q("SELECT ts, track_id, features FROM decisions ORDER BY ts, id")]


def fires(f: dict, p: dict) -> bool:
    d, eta = f.get("dist_km"), f.get("eta_min")
    explicit = bool(f.get("explicit_threat_sources")) or f.get("stated_to_city")
    if f.get("independent_threat_sources", 0) >= p["sources_trigger"]:
        return True
    near = d is not None and d <= p["near_km"]
    eta_ok = bool(p["eta_max"]) and eta is not None and eta <= p["eta_max"]
    toward = explicit or f.get("heading_to_city") is True or f.get("approaching")
    if not ((near or eta_ok or f.get("lost_near_city")) and toward and f.get("confidence", 0) >= p["min_conf"]):
        return False
    corroborated = f.get("independent_threat_sources", 0) >= 2 or f.get("group_authors", 0) >= p["authors_min"]
    return near or not p["second_far"] or corroborated


def simulate(log: list[tuple[int, int, dict]], p: dict) -> list[int]:
    alerted, out, last = set(), [], None
    for ts, tid, f in log:
        if tid in alerted or (last is not None and ts - last < COOLDOWN_S) or not fires(f, p):
            continue
        alerted.add(tid)
        out.append(ts)
        last = ts
    return out


def _ok(s: Score) -> bool:
    return s.false / s.months <= 3 and s.recall >= 0.25


def tune(db: str, split: str, top: int = 5) -> str:
    log, truth = load_log(db), load_truth()
    if not log:
        return "журнал пуст: сначала backtest с политикой, которая только пишет"
    cut = int(datetime.fromisoformat(split).replace(tzinfo=KYIV).timestamp())
    start, end = log[0][0], log[-1][0]
    results = []
    for values in itertools.product(*GRID.values()):
        p = dict(zip(GRID, values, strict=True))
        alerts = simulate(log, p)
        tr = score([a for a in alerts if a < cut], truth, start, cut)
        te = score([a for a in alerts if a >= cut], truth, cut, end)
        results.append((p, tr, te))
    ranked = sorted(results, key=lambda r: (_ok(r[1]), r[1].precision, r[1].recall), reverse=True)
    lines = [f"вариантов {len(results)}, подбор до {split}, проверка после; цель: ≤3 ложных/мес, точность ≥50%, "
             "полнота ≥25%"]
    for p, tr, te in ranked[:top]:
        lines += [f"{'✅' if _ok(tr) else '·'} {p}", f"   подбор:   {tr.summary()}", f"   проверка: {te.summary()}"]
    return "\n".join(lines)
