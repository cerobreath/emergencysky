from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path

from ..config import ROOT
from ..models import RawMessage
from ..store import Store

log = logging.getLogger(__name__)
REFERENCE_DIR = Path(os.environ.get("REFERENCE_DIR", ROOT / "var" / "reference"))


def load_raids(path: Path = REFERENCE_DIR) -> list[dict]:
    raids = []
    for p in sorted(path.glob("*.json")):
        d = json.loads(p.read_text(encoding="utf-8"))
        d["messages"] = [RawMessage(r["source"], r["msg_id"], r["ts"], r["text"] or "", reply_to=r.get("reply_to"),
                                    edited_ts=r.get("edited_ts"), author=r.get("author")) for r in d["messages"]]
        raids.append(d)
    return raids


async def replay_raid(raid: dict, api_key: str | None, agent=None) -> dict:
    from ..bot import RecordingSender
    from ..pipeline import Pipeline
    from . import make_agent

    agent = agent or make_agent(Store(":memory:"), api_key)
    store = agent.store
    pipe = Pipeline(store, RecordingSender(), agent=agent)
    try:
        for m in raid["messages"]:
            await pipe.process(m)
    finally:
        await agent.close()
    r = store.q("SELECT COUNT(*) n, SUM(ok) ok, SUM(calls) calls, SUM(rejected) rej, SUM(cost_usd) usd FROM agent_runs")[0]
    ms = sorted(x["ms"] for x in store.q("SELECT ms FROM agent_runs WHERE ms IS NOT NULL"))
    st = agent.state
    kept = sorted((t for t in st.tracks.values() if t.id not in st.redirect), key=lambda t: t.id)
    sent = {x["kind"]: x["n"] for x in store.q("SELECT kind, COUNT(*) n FROM sent GROUP BY kind")}
    return {
        "runs": r["n"], "ok": r["ok"] or 0, "calls_per_run": round((r["calls"] or 0) / max(1, r["n"]), 1),
        "rejected": r["rej"] or 0, "usd": round(r["usd"] or 0, 4),
        "p95_s": round(ms[int(len(ms) * .95)] / 1000, 1) if ms else None,
        "targets": len(kept), "alerts": sent.get("alert", 0), "explosions": sent.get("explosion", 0),
        "routes": [f"T{t.id}: " + (" → ".join(p.place for p in t.points) or "без места") for t in kept],
    }


def _line(name: str, m: dict, prev: dict | None) -> str:
    def v(k, fmt="{}"):
        cur = fmt.format(m[k])
        return f"{cur} (было {fmt.format(prev[k])})" if prev and prev.get(k) != m[k] else cur

    warn = prev and (m["runs"] - m["ok"] > prev["runs"] - prev["ok"]
                     or abs(m["targets"] - prev["targets"]) > max(1, prev["targets"] * 0.3)
                     or m["explosions"] > prev["explosions"] or m["alerts"] > prev["alerts"])
    runs = f"{m['ok']}/{m['runs']}"
    if prev and (prev["ok"], prev["runs"]) != (m["ok"], m["runs"]):
        runs += f" (было {prev['ok']}/{prev['runs']})"
    return (f"{'⚠️' if warn else '•'} {name}: целей {v('targets')}, проходов {runs}, отклонено {v('rejected')}, "
            f"алертов {v('alerts')}, взрывов {v('explosions')}, p95 {v('p95_s')} с, ${m['usd']:.3f}")


async def replay_and_compare(store: Store, api_key: str | None, fingerprint: str, raids: list[dict] | None = None) -> str:
    lines = []
    for raid in raids if raids is not None else load_raids():
        m = await replay_raid(raid, api_key)
        prev = store.q("SELECT metrics FROM agent_replays WHERE raid = ? AND fingerprint != ? ORDER BY id DESC LIMIT 1",
                       raid["name"], fingerprint)
        store.db.execute("INSERT INTO agent_replays (ts, fingerprint, raid, metrics) VALUES (?,?,?,?)",
                         (int(time.time()), fingerprint, raid["name"], json.dumps(m, ensure_ascii=False)))
        store.commit()
        lines.append(_line(raid.get("about") or raid["name"], m, json.loads(prev[0]["metrics"]) if prev else None))
        log.info("reference replay %s under %s: %s", raid["name"], fingerprint, m)
    return "\n".join(lines)


def new_fingerprint(store: Store) -> tuple[str | None, str] | None:
    row = store.q("SELECT fingerprint FROM agent_runs WHERE fingerprint IS NOT NULL ORDER BY id DESC LIMIT 1")
    if not row:
        return None
    fp = row[0]["fingerprint"]
    done = [r["text"] for r in store.q("SELECT text FROM sent WHERE kind = 'model' ORDER BY id")]
    return None if fp in done else ((done[-1] if done else None), fp)


def marked(store: Store, fp: str, kind: str) -> bool:
    return bool(store.q("SELECT 1 FROM sent WHERE kind = ? AND text = ?", kind, fp))


def mark(store: Store, fp: str, kind: str) -> None:
    store.save_sent(int(time.time()), kind, 0, None, fp)
    store.commit()
