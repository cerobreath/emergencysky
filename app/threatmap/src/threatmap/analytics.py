from __future__ import annotations

import math
import time
from dataclasses import dataclass

from .store import Store

PRICES = {
    "deepseek-flash": (0.30, 0.006, 1.20, "2026-11-15"),
    "deepseek-v4-pro": (None, None, None, "2026-11-15"),
    "claude-opus-5-5": (4.00, 0.20, 20.00, "2026-11-03"),
    "claude-sonnet-5-5": (2.00, 0.10, 10.00, "2026-11-03"),
    "claude-haiku-5-5": (0.10, None, 0.50, "2026-11-03"),
}


def call_cost(model: str, in_uncached: int, in_cached: int, out_tokens: int) -> float | None:
    p = PRICES.get(model)
    if not p or p[0] is None or p[2] is None:
        return None
    cached_price = p[1] if p[1] is not None else p[0]
    return (in_uncached * p[0] + in_cached * cached_price + out_tokens * p[2]) / 1e6


@dataclass
class Window:
    start: int
    end: int
    label: str


def day_window(now: int | None = None) -> Window:
    now = now or int(time.time())
    return Window(now - 86400, now, "добу")


def month_window(now: int | None = None) -> Window:
    now = now or int(time.time())
    return Window(now - 30 * 86400, now, "30 днів")


def cost_report(store: Store, w: Window) -> str:
    rows = store.q(
        "SELECT task, provider, model, COUNT(*) n, SUM(cost_usd) usd, SUM(in_uncached) iu, SUM(in_cached) ic, "
        "SUM(out_tokens) o, SUM(1-ok) fails FROM llm_calls WHERE ts BETWEEN ? AND ? GROUP BY task, model "
        "ORDER BY usd DESC",
        w.start, w.end,
    )
    by_src = store.q(
        "SELECT source, SUM(cost_usd) usd, COUNT(*) n FROM llm_calls WHERE ts BETWEEN ? AND ? "
        "GROUP BY source ORDER BY usd DESC",
        w.start, w.end,
    )
    dropped = store.q(
        "SELECT filter_reason, COUNT(*) n FROM messages WHERE ts BETWEEN ? AND ? AND kept=0 GROUP BY filter_reason",
        w.start, w.end,
    )
    by_rules = store.q(
        "SELECT parser, COUNT(*) n FROM messages WHERE ts BETWEEN ? AND ? AND kept=1 GROUP BY parser",
        w.start, w.end,
    )
    total = sum((r["usd"] or 0) for r in rows)
    lines = [f"💸 Витрати за {w.label}: ${total:.3f}"]
    if not rows:
        lines.append("Викликів LLM не було.")
    for r in rows:
        tok_in = (r["iu"] or 0) + (r["ic"] or 0)
        cache = (r["ic"] or 0) / tok_in if tok_in else 0
        lines.append(f"• {r['task']} · {r['model']}: {r['n']} вик., ${r['usd'] or 0:.3f}, кеш {cache:.0%}, помилок {r['fails']}")
    if by_src:
        lines.append("За джерелами: " + ", ".join(f"{r['source'] or 'тіки агента'} ${r['usd'] or 0:.3f}"
                                                   for r in by_src))
    if dropped:
        lines.append("Відсічено фільтром: " + ", ".join(f"{r['filter_reason']} {r['n']}" for r in dropped))
    if by_rules:
        lines.append("Розібрано: " + ", ".join(f"{r['parser'] or '—'} {r['n']}" for r in by_rules))
    return "\n".join(lines)


def stats_report(store: Store, w: Window) -> str:
    msgs = store.q(
        "SELECT source, COUNT(*) n, SUM(kept) kept, MAX(ts) last FROM messages WHERE ts BETWEEN ? AND ? GROUP BY source",
        w.start, w.end,
    )
    dec = store.q(
        "SELECT SUM(send) sent, COUNT(*) n FROM decisions WHERE ts BETWEEN ? AND ?", w.start, w.end
    )[0]
    exp = store.q(
        "SELECT status, SUM(with_warning) warned, COUNT(*) n FROM explosions WHERE ts BETWEEN ? AND ? GROUP BY status",
        w.start, w.end,
    )
    lines = [f"📊 Робота за {w.label}"]
    for r in msgs:
        lines.append(f"• {r['source']}: {r['n']} повідомл., залишено {r['kept']}")
    lines.append(f"Рішень щодо тривоги: {dec['n'] or 0}, надіслано тривог: {dec['sent'] or 0}")
    if exp:
        lines.append("Вибухи: " + ", ".join(f"{r['status']} {r['n']} (з попередж. {r['warned']})" for r in exp))
    lat = latency_report(store, w)
    if lat:
        lines.append(lat)
    ag = agent_report(store, w)
    if ag:
        lines.append(ag)
    return "\n".join(lines)


def agent_report(store: Store, w: Window) -> str:
    from .agent.loop import MAX_CALLS, MAX_ROUNDS

    r = store.q("SELECT COUNT(*) n, SUM(ok) ok, AVG(calls) calls, SUM(rejected) rej, "
                "SUM(calls >= ? OR rounds >= ?) lim FROM agent_runs WHERE ts BETWEEN ? AND ?",
                MAX_CALLS, MAX_ROUNDS, w.start, w.end)[0]
    if not r["n"]:
        return ""
    ch = {x["kind"]: x["n"] for x in store.q(
        "SELECT kind, COUNT(*) n FROM agent_track_changes WHERE kind IN ('create', 'timeout') AND ts BETWEEN ? AND ? "
        "GROUP BY kind", w.start, w.end)}
    kept = store.q("SELECT COUNT(*) n FROM messages WHERE kept = 1 AND ts BETWEEN ? AND ?", w.start, w.end)[0]["n"]
    c = store.q("SELECT SUM(in_cached) hit, SUM(in_cached + in_uncached) tot FROM llm_calls WHERE task = 'agent' "
                "AND ts BETWEEN ? AND ?", w.start, w.end)[0]
    fps = [x["fingerprint"][:8] for x in store.q(
        "SELECT fingerprint, MAX(id) last FROM agent_runs WHERE fingerprint IS NOT NULL AND ts BETWEEN ? AND ? "
        "GROUP BY fingerprint ORDER BY last", w.start, w.end)]
    created = ch.get("create", 0)
    lines = [f"🤖 Агент: проходів {r['n']} (відкатів {r['n'] - (r['ok'] or 0)}, на ліміті {r['lim'] or 0}), "
             f"викликів на прохід {r['calls'] or 0:.1f}, відхилено {r['rej'] or 0}",
             f"• цілей {created}" + (f" ({created * 100 / kept:.0f} на 100 повідомл.)" if kept else "")
             + f", закрито за тайм-аутом {ch.get('timeout', 0)}"
             + (f", кеш {100 * c['hit'] / c['tot']:.0f}%" if c["tot"] else "")]
    if fps:
        lines.append("• модель: відбиток " + " → ".join(fps))
    return "\n".join(lines)


def _pct(xs: list[float], p: float) -> float:
    xs = sorted(xs)
    return xs[min(len(xs) - 1, max(0, math.ceil(p * len(xs)) - 1))]


def latency_report(store: Store, w: Window) -> str:
    rows = store.q(
        "SELECT r.via via, COALESCE(e.ts, r.ts) - r.post_ts deliv, r.ts - e.ts queue, d.ts - r.ts proc "
        "FROM pipeline_events r "
        "LEFT JOIN pipeline_events e ON e.msg_key = r.msg_key AND e.post_ts = r.post_ts AND e.stage = 'enqueued' "
        "LEFT JOIN pipeline_events d ON d.msg_key = r.msg_key AND d.post_ts = r.post_ts AND d.stage = 'decided' "
        "WHERE r.stage = 'received' AND r.post_ts BETWEEN ? AND ?",
        w.start, w.end,
    )
    if not rows:
        return ""
    total = [r["deliv"] + (r["queue"] or 0) + r["proc"] for r in rows if r["proc"] is not None]
    deliv = [r["deliv"] for r in rows]
    queue = [r["queue"] for r in rows if r["queue"] is not None]
    lines = [f"⏱ Задержка (p50 / p95 / макс), {len(rows)} сообщ.:"]
    lines.append(f"• пост → получено: {_pct(deliv, .5):.1f} / {_pct(deliv, .95):.1f} / {max(deliv):.0f} с")
    if queue:
        lines.append(f"• ожидание в очереди: {_pct(queue, .5):.1f} / {_pct(queue, .95):.1f} / {max(queue):.0f} с")
    if total:
        lines.append(f"• пост → решение: {_pct(total, .5):.1f} / {_pct(total, .95):.1f} / {max(total):.0f} с")
    by_via: dict[str, list[float]] = {}
    for r in rows:
        by_via.setdefault(r["via"] or "?", []).append(r["deliv"])
    if len(by_via) > 1 or "poll" in by_via:
        lines.append("• по пути: " + ", ".join(
            f"{k} {len(v)} (p50 {_pct(v, .5):.1f} с)" for k, v in sorted(by_via.items())))
    return "\n".join(lines)


ECONOMY_AT = 0.7


def budget_share(store: Store, daily_usd: float, monthly_usd: float, now: int | None = None) -> float:
    now = now or int(time.time())
    d = store.q("SELECT SUM(cost_usd) s FROM llm_calls WHERE ts > ?", now - 86400)[0]["s"] or 0
    m = store.q("SELECT SUM(cost_usd) s FROM llm_calls WHERE ts > ?", now - 30 * 86400)[0]["s"] or 0
    return max(d / daily_usd if daily_usd else 0, m / monthly_usd if monthly_usd else 0)


def budget_tier(share: float) -> int:
    return 2 if share >= 1 else 1 if share >= ECONOMY_AT else 0


def budget_exceeded(store: Store, daily_usd: float, monthly_usd: float, now: int | None = None) -> str | None:
    now = now or int(time.time())
    d = store.q("SELECT SUM(cost_usd) s FROM llm_calls WHERE ts > ?", now - 86400)[0]["s"] or 0
    m = store.q("SELECT SUM(cost_usd) s FROM llm_calls WHERE ts > ?", now - 30 * 86400)[0]["s"] or 0
    if d > daily_usd:
        return f"денний бюджет перевищено: ${d:.2f} > ${daily_usd:.2f}"
    if m > monthly_usd:
        return f"місячний бюджет перевищено: ${m:.2f} > ${monthly_usd:.2f}"
    return None
