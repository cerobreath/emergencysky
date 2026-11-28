from __future__ import annotations

import argparse
import asyncio
import logging
import json
import os
import sys
from pathlib import Path

from .analytics import cost_report, day_window, month_window, stats_report
from .backtest import TRUTH
from .config import DEFAULT_EXPORTS, ROOT, Settings
from .store import Store


def learning_db():
    if os.environ.get("AGENT_ENABLED", "0").lower() in {"1", "true", "yes"}:
        return os.environ.get("AGENT_DB_PATH", "var/agent.sqlite3")
    return os.environ.get("DB_PATH", "var/threatmap.sqlite3")


def cmd_learn(a) -> int:
    from .learning.harvest import timestamp
    from .learning.job import run_daily

    store = Store(a.db)
    try:
        result = run_daily(store, timestamp(a.as_of) if a.as_of else None, a.ova, a.news_dir, a.sentinel_dir)
        print(json.dumps(result, ensure_ascii=False, allow_nan=False))
    finally:
        store.db.close()
    return 0


def cmd_model_rollback(a) -> int:
    import time

    from .learning.policy import rollback

    store = Store(a.db)
    try:
        result = rollback(store, int(time.time()))
        print(json.dumps(result, ensure_ascii=False, allow_nan=False))
    finally:
        store.db.close()
    return 0 if result["rolled_back"] else 1


def cmd_backtest(a) -> int:
    from .backtest import explain_false, run_backtest

    from pathlib import Path as _Path

    sc, pipe = run_backtest(a.exports, a.db, a.start, a.end, sources=a.sources.split(",") if a.sources else None,
                            llm_cache=_Path(a.llm_cache) if a.llm_cache else None, truth=a.truth)
    print(sc.summary())
    if a.explain:
        print("\nЛожные (первые):")
        for line in explain_false(pipe, a.explain, a.truth):
            print("  ", line)
    return 0


def cmd_tune(a) -> int:
    from .tune import tune

    print(tune(a.db, a.split, a.top))
    return 0


def cmd_render(a) -> int:
    from datetime import datetime

    from .backtest import KYIV, run_backtest

    at = datetime.fromisoformat(a.at).replace(tzinfo=KYIV)
    start = (at.timestamp() - 3 * 3600)
    _, pipe = run_backtest(a.exports, ":memory:", datetime.fromtimestamp(start, KYIV).isoformat(timespec="minutes"),
                           at.isoformat(timespec="minutes"))
    png, cap = pipe.map_png(int(at.timestamp()), a.view)
    with open(a.out, "wb") as f:
        f.write(png)
    print(cap)
    print("saved", a.out)
    return 0


def cmd_agent_replay(a) -> int:
    import json as _json
    from datetime import datetime

    from .agent import make_agent
    from .backtest import KYIV, load_exports
    from .bot import RecordingSender
    from .models import RawMessage
    from .pipeline import Pipeline

    s = Settings.from_env()
    if a.json:
        rows = _json.load(open(a.json, encoding="utf-8"))
        msgs = [RawMessage(r["source"], r["msg_id"], r["ts"], r["text"] or "", reply_to=r.get("reply_to"),
                           edited_ts=r.get("edited_ts"), author=r.get("author")) for r in rows]
    else:
        msgs = load_exports(a.exports)
    t0 = datetime.fromisoformat(a.start).replace(tzinfo=KYIV).timestamp() if a.start else 0
    t1 = datetime.fromisoformat(a.end).replace(tzinfo=KYIV).timestamp() if a.end else 1e12
    msgs = sorted((m for m in msgs if t0 <= m.ts <= t1), key=lambda m: m.ts)
    store = Store(a.db)
    agent = make_agent(store, s.deepseek_api_key)
    sender = RecordingSender()
    pipe = Pipeline(store, sender, agent=agent)

    pending = sorted(int(datetime.fromisoformat(at).replace(tzinfo=KYIV).timestamp()) for at in a.render or [])
    shots = []

    def shoot(ts):
        png, cap = pipe.map_png(ts)
        out = f"{a.out_prefix}-{datetime.fromtimestamp(ts, KYIV):%H%M}.png"
        open(out, "wb").write(png)
        shots.append(f"карта {datetime.fromtimestamp(ts, KYIV):%H:%M} → {out} | " + cap.replace("\n", " / "))

    async def go():
        for m in msgs:
            while pending and pending[0] <= m.ts:
                shoot(pending.pop(0))
            await pipe.process(m)
        while pending:
            shoot(pending.pop(0))
        await agent.close()

    asyncio.run(go())
    store.commit()
    r = store.q("SELECT COUNT(*) n, SUM(ok) ok, AVG(rounds) rnd, AVG(calls) calls, SUM(rejected) rej, SUM(cost_usd) usd "
                "FROM agent_runs")[0]
    ms = sorted(x["ms"] for x in store.q("SELECT ms FROM agent_runs WHERE ms IS NOT NULL"))
    print(f"сообщений {len(msgs)}, проходов агента {r['n']}, успешных {r['ok']}, раундов {r['rnd'] or 0:.1f}, "
          f"вызовов {r['calls'] or 0:.1f} в среднем, отклонено {r['rej']}, ${r['usd'] or 0:.4f}")
    if ms:
        print(f"проход: p50 {ms[len(ms) // 2] / 1000:.1f} с, p95 {ms[int(len(ms) * .95)] / 1000:.1f} с, макс {ms[-1] / 1000:.1f} с")
    for e in store.q("SELECT msg_keys, error FROM agent_runs WHERE ok=0"):
        print("  не применено:", e["msg_keys"], e["error"])
    print("цели:")
    for t in sorted(agent.state.tracks.values(), key=lambda t: t.id):
        route = " → ".join(p.place for p in t.points) or "без места"
        if t.route:
            route = "поток " + " → ".join(r[2] for r in t.route) + (f"; точки: {route}" if t.points else "")
        if t.city_threat_sources:
            route += f"; угроза городу ({', '.join(t.city_threat_sources)})"
        merged = f" (слита в T{agent.state.resolve(t.id)})" if t.id in agent.state.redirect else ""
        print(f"  T{t.id} {','.join(t.type_candidates) or '?'} ×{t.count or 1} {t.status.value}"
              f"{' закрыта' if t.closed else ''}{merged}: {route}")
    print("отправлено:", [x["text"] for x in sender.sent] or "ничего")
    for line in shots:
        print(line)
    return 0


def cmd_reference_replay(a) -> int:
    from .agent import drift

    s = Settings.from_env()
    print(asyncio.run(drift.replay_and_compare(Store(a.db), s.deepseek_api_key, a.fingerprint)))
    return 0


def cmd_red_team(a) -> int:
    from .agent import redteam

    report = asyncio.run(redteam.run_all(Settings.from_env().deepseek_api_key))
    print(report)
    return 0 if report.endswith("всё выдержал") else 1


def cmd_run(a) -> int:
    from .live import run_live

    if a.log_file:
        from logging.handlers import RotatingFileHandler
        from pathlib import Path

        Path(a.log_file).parent.mkdir(parents=True, exist_ok=True)
        h = RotatingFileHandler(a.log_file, maxBytes=5_000_000, backupCount=5, encoding="utf-8")
        h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        logging.getLogger().addHandler(h)
    for noisy in ("httpx", "httpcore"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    return asyncio.run(run_live(Settings.from_env()))


def cmd_latency(a) -> int:
    import time

    from .analytics import Window, latency_report

    now = int(time.time())
    print(latency_report(Store(Settings.from_env().db_path), Window(now - int(a.hours * 3600), now, "")) or "нет данных")
    return 0


def cmd_report(a, which: str) -> int:
    st = Store(Settings.from_env().db_path)
    w = month_window() if a.month else day_window()
    print(stats_report(st, w) if which == "stats" else cost_report(st, w))
    return 0


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    ap = argparse.ArgumentParser(prog="threatmap")
    sub = ap.add_subparsers(dest="cmd", required=True)

    learn = sub.add_parser("learn", help="daily local learning and shadow promotion gate; no network calls")
    learn.add_argument("--db", default=learning_db())
    learn.add_argument("--as-of", help="ISO timestamp; train on the previous 90 complete Kyiv days")
    learn.add_argument("--ova", help="CSV of officially reported strikes: post_utc, place, lat, lon")
    learn.add_argument("--news-dir", help="local news JSONL directory")
    learn.add_argument("--sentinel-dir", action="append",
                       help="directory with firepoint-eo Sentinel-3 FRP / Sentinel-1 PWTT GeoJSON; repeatable")
    learn.set_defaults(func=cmd_learn)

    model = sub.add_parser("model", help="manage the active alert tier policy")
    model_commands = model.add_subparsers(dest="model_command", required=True)
    rollback = model_commands.add_parser("rollback", help="restore the previous production policy")
    rollback.add_argument("--db", default=learning_db())
    rollback.set_defaults(func=cmd_model_rollback)

    from .demo import cmd_demo, parse_subscriber

    demo = sub.add_parser("demo", help="replay exports to address subscribers without LLM calls")
    demo.add_argument("--start", required=True, help="YYYY-MM-DD HH:MM (Kyiv time)")
    demo.add_argument("--end", required=True, help="YYYY-MM-DD HH:MM (Kyiv time)")
    demo.add_argument("--speed", type=float, default=10)
    demo.add_argument("--exports", default=str(DEFAULT_EXPORTS))
    demo.add_argument("--db", help="subscriber SQLite database; offline default is in memory")
    demo.add_argument("--fake-subscriber", action="append", type=parse_subscriber, default=[])
    demo.add_argument("--confirmation", choices=("fake", "real"), default="fake")
    demo.add_argument("--feed-port", type=int, help="serve the replayed zones to the mobile app on this port")
    demo.add_argument("--feed-host", default="0.0.0.0")
    demo.set_defaults(func=cmd_demo)

    b = sub.add_parser("backtest", help="replay channel exports through the pipeline and score the alert")
    b.add_argument("--exports", default=str(DEFAULT_EXPORTS))
    b.add_argument("--db", default=":memory:")
    b.add_argument("--start", help="YYYY-MM-DD (Kyiv time)")
    b.add_argument("--end", help="YYYY-MM-DD (Kyiv time)")
    b.add_argument("--sources", help="comma-separated source keys; default: every export found in --exports")
    b.add_argument("--explain", type=int, default=0, help="print N false alerts with features")
    b.add_argument("--truth", default=str(TRUTH),
                   help="CSV of observed explosions: start_kyiv (YYYY-MM-DD HH:MM), outcome, time_exact")
    b.add_argument("--llm-cache", help="parse with DeepSeek (prefetched in parallel, cached in this file)")
    b.set_defaults(func=cmd_backtest)

    tu = sub.add_parser("tune", help="phase 3: choose the alert policy on a log-only backtest (--db)")
    tu.add_argument("--db", required=True)
    tu.add_argument("--split", default="2026-08-01", help="train before, held-out check after (Kyiv date)")
    tu.add_argument("--top", type=int, default=5)
    tu.set_defaults(func=cmd_tune)

    m = sub.add_parser("render", help="replay up to a moment and save the Telegram map PNG")
    m.add_argument("--at", required=True, help="YYYY-MM-DD HH:MM (Kyiv time)")
    m.add_argument("--view", default="auto", choices=["auto", "oblast", "city"])
    m.add_argument("--out", default="var/map.png")
    m.add_argument("--exports", default=str(DEFAULT_EXPORTS))
    m.set_defaults(func=cmd_render)

    ar = sub.add_parser("agent-replay", help="replay messages through the agent on a virtual clock (real DeepSeek)")
    ar.add_argument("--json", help="messages as JSON rows (source,msg_id,ts,text,reply_to,edited_ts,author)")
    ar.add_argument("--exports", default=str(DEFAULT_EXPORTS))
    ar.add_argument("--start", help="YYYY-MM-DD[ HH:MM] Kyiv")
    ar.add_argument("--end", help="YYYY-MM-DD[ HH:MM] Kyiv")
    ar.add_argument("--db", default=":memory:")
    ar.add_argument("--render", action="append", help="YYYY-MM-DD HH:MM: save the map as it was at this moment")
    ar.add_argument("--out-prefix", default="var/agent-map")
    ar.set_defaults(func=cmd_agent_replay)

    r = sub.add_parser("run", help="live: userbot -> pipeline -> bot")
    r.add_argument("--log-file", help="also log to this file (rotated, 5 x 5 MB)")
    r.set_defaults(func=cmd_run)

    lt = sub.add_parser("latency", help="live latency p50/p95: post -> received -> decided")
    lt.add_argument("--hours", type=float, default=24)
    lt.set_defaults(func=cmd_latency)

    rr = sub.add_parser("reference-replay", help="reference raids through the agent, compared with the last replay")
    rr.add_argument("--db", default="var/agent.sqlite3")
    rr.add_argument("--fingerprint", default="manual", help="label the replay is stored under")
    rr.set_defaults(func=cmd_reference_replay)

    sub.add_parser("red-team", help="instruction-like / fake posts in the group must not change the map").set_defaults(
        func=cmd_red_team)

    for name in ("stats", "cost"):
        p = sub.add_parser(name)
        p.add_argument("--month", action="store_true")
        p.set_defaults(func=lambda a, n=name: cmd_report(a, n))

    a = ap.parse_args(argv)
    return a.func(a)


if __name__ == "__main__":
    sys.exit(main())
