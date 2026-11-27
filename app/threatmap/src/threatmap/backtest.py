from __future__ import annotations

import asyncio
import csv
import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from .alert import AlertPolicy
from .bot import RecordingSender
from .config import ROOT
from .pipeline import Pipeline
from .sources.export import merge_streams, read_export
from .store import Store

KYIV = ZoneInfo("Europe/Kyiv")
EXPORTS = {
    "alpha": "alpha", "bravo": "bravo", "group": "relay",
    "citychat": "citychat", "charlie": "charlie",
}
TRUTH = ROOT / "kb" / "research" / "explosion-events.csv"


@dataclass
class Truth:
    ts: int
    outcome: str


def load_truth(path: Path = TRUTH) -> list[Truth]:
    out = []
    m = {"прилёт": "hit", "сбитие": "shot_down", "непонятно": "unclear"}
    with open(path, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r.get("time_exact") not in ("1", "True", "true"):
                continue
            dt = datetime.strptime(r["start_kyiv"], "%Y-%m-%d %H:%M").replace(tzinfo=KYIV)
            out.append(Truth(int(dt.timestamp()), m.get(r["outcome"], "unclear")))
    return sorted(out, key=lambda t: t.ts)


@dataclass
class Score:
    alerts: int = 0
    good: int = 0
    late: int = 0
    false: int = 0
    hits: int = 0
    hits_warned: int = 0
    months: float = 1.0
    leads: list[float] = field(default_factory=list)

    @property
    def precision(self) -> float:
        return self.good / self.alerts if self.alerts else 0.0

    @property
    def recall(self) -> float:
        return self.hits_warned / self.hits if self.hits else 0.0

    def summary(self) -> str:
        leads = sorted(self.leads)
        med = leads[len(leads) // 2] if leads else None
        return (
            f"алертов {self.alerts} ({self.alerts / self.months:.1f}/мес) · по делу {self.good} · опоздали {self.late} · "
            f"ложных {self.false} ({self.false / self.months:.1f}/мес) · точность {self.precision:.0%} · "
            f"полнота по прилётам {self.hits_warned}/{self.hits} = {self.recall:.0%} · "
            f"запас медиана {med if med is None else round(med, 1)} мин"
        )


def score(alert_ts: list[int], truth: list[Truth], start: int, end: int) -> Score:
    s = Score(months=max((end - start) / (30 * 86400), 1e-9))
    events = [t for t in truth if start <= t.ts <= end and t.outcome in ("hit", "shot_down")]
    for a in alert_ts:
        s.alerts += 1
        nxt = [e for e in events if 0 <= e.ts - a <= 15 * 60]
        if not nxt:
            s.false += 1
        elif nxt[0].ts - a < 60:
            s.late += 1
        else:
            s.good += 1
            s.leads.append((nxt[0].ts - a) / 60)
    for e in events:
        if e.outcome != "hit":
            continue
        s.hits += 1
        if any(60 <= e.ts - a <= 15 * 60 for a in alert_ts):
            s.hits_warned += 1
    return s


async def _replay(exports_dir: Path, db: str, start: int | None, end: int | None, policy: AlertPolicy | None,
                  sources: list[str], llm=None) -> tuple[Pipeline, RecordingSender]:
    streams = []
    for key in sources:
        p = exports_dir / EXPORTS[key] / "result.json"
        if p.exists():
            streams.append(read_export(p, key))
    msgs = merge_streams(*streams)
    sender = RecordingSender()
    pipe = Pipeline(Store(db), sender, llm=llm, policy=policy)
    n = 0
    for m in msgs:
        if (start and m.ts < start) or (end and m.ts > end):
            continue
        await pipe.process(m)
        n += 1
        if n % 5000 == 0:
            pipe.store.commit()
    pipe.store.commit()
    return pipe, sender


def run_backtest(exports_dir: str | Path, db: str = ":memory:", start: str | None = None, end: str | None = None,
                 policy: AlertPolicy | None = None, sources: list[str] | None = None,
                 llm_cache: Path | None = None) -> tuple[Score, Pipeline]:
    s_ts = int(datetime.fromisoformat(start).replace(tzinfo=KYIV).timestamp()) if start else None
    e_ts = int(datetime.fromisoformat(end).replace(tzinfo=KYIV).timestamp()) if end else None
    chosen = sources or list(EXPORTS)
    llm = asyncio.run(_prefetched_llm(Path(exports_dir), s_ts, e_ts, policy, chosen, llm_cache)) if llm_cache else None
    pipe, sender = asyncio.run(_replay(Path(exports_dir), db, s_ts, e_ts, policy, chosen, llm))
    rows = pipe.store.q("SELECT ts FROM decisions WHERE send=1 ORDER BY ts")
    alert_ts = [r["ts"] for r in rows]
    span = pipe.store.q("SELECT MIN(ts) a, MAX(ts) b FROM messages")[0]
    sc = score(alert_ts, load_truth(), s_ts or span["a"], e_ts or span["b"])
    return sc, pipe


async def _prefetched_llm(exports_dir: Path, start: int | None, end: int | None, policy: AlertPolicy | None,
                          sources: list[str], cache: Path):
    from .config import Settings
    from .llm.deepseek import DeepSeekParser
    from .llm.prefetch import CachedLLM, RecordingLLM, fetch_all, summary_json

    recorder = RecordingLLM()
    await _replay(exports_dir, ":memory:", start, end, policy, sources, recorder)
    settings = Settings.from_env()
    answers = await fetch_all(DeepSeekParser(settings.deepseek_api_key), recorder.requests, cache)
    print("llm", summary_json({k: answers[k] for k in recorder.requests}))
    return CachedLLM(answers)


def explain_false(pipe: Pipeline, limit: int = 10) -> list[str]:
    truth = load_truth()
    out = []
    for r in pipe.store.q("SELECT ts, track_id, features, text FROM decisions WHERE send=1 ORDER BY ts"):
        if any(0 <= t.ts - r["ts"] <= 15 * 60 and t.outcome != "unclear" for t in truth):
            continue
        f = json.loads(r["features"])
        when = datetime.fromtimestamp(r["ts"], KYIV).strftime("%Y-%m-%d %H:%M")
        out.append(f"{when} T{r['track_id']} {r['text']} · dist={f['dist_km']} ring={f['ring']} "
                   f"src={f['explicit_threat_sources']} conf={f['confidence']}")
        if len(out) >= limit:
            break
    return out
