from __future__ import annotations

import asyncio
import logging
import time
from collections import deque

from .agent import history as track_history
from .agent.queue import AgentQueue, Item, text_hash
from .alert import AlertEngine, AlertPolicy
from .bot import Sender
from .config import NEAR_RING_KM
from .explosions import ExplosionTracker
from .filter import JunkFilter
from .geo import dist_to_city_km
from .learning.online import OnlineConformal
from .llm.base import LLMParser, NoLLM, ParseContext
from .models import MessageKind, RawMessage
from .motion import track_dist_km
from .parse_rules import RuleParser
from .store import Store
from .tracker import Tracker

log = logging.getLogger(__name__)
WINDOW_S = 30 * 60
TICK_NEAR_KM, TICK_EVERY_S, EPISODE_QUIET_S = 40.0, 120, 30 * 60
STALE_ALERT_S = 5 * 60
STALE_EXPLOSION_S = 30 * 60
BACKLOG_WARN_S = 60
QUEUE_BATCH = 10
RETRY_S, RETRY_MAX_S = 5, 60
FAR_BATCH_S = 120


def _city_first(pr) -> bool:
    if pr.city_threat_explicit or pr.shelter_call:
        return True
    return any(p.located and dist_to_city_km((p.lat, p.lon)) <= NEAR_RING_KM for t in pr.targets for p in t.places)


class Pipeline:
    def __init__(self, store: Store, sender: Sender, llm: LLMParser | None = None,
                 policy: AlertPolicy | None = None, live: bool = False, send_alerts: bool = True, agent=None,
                 delivery=None):
        self.store = store
        self.learning = OnlineConformal(store)
        self.delivery = delivery
        self.sender = sender
        self.llm = llm or NoLLM()
        self.filter = JunkFilter()
        self.rules = RuleParser(self.filter.gaz, self.filter.tax)
        next_track = (store.q("SELECT MAX(id) m FROM tracks")[0]["m"] or 0) + 1
        next_expl = (store.q("SELECT MAX(id) m FROM explosions")[0]["m"] or 0) + 1
        self.tracker = Tracker(self.filter.tax, start_id=next_track)
        self.alerts = AlertEngine(policy, self.filter.tax)
        self.explosions = ExplosionTracker(start_id=next_expl)
        self.live = live
        self.send_alerts = send_alerts
        self.window: deque[RawMessage] = deque()
        self.by_key: dict[str, RawMessage] = {}
        self.alert_msgs: dict[int, int | None] = {}
        self.last_alert: tuple[int, int] | None = None
        self.explosion_msgs: dict[int, int | None] = {}
        self.map_dirty = False
        self._pale_ids: set[int] = set()
        self.llm_enabled = not isinstance(self.llm, NoLLM)
        self.agent = agent
        if agent is not None:
            self.tracker = agent.state
            self.explosions = agent.state.expl
        self.history: deque[RawMessage] = deque(maxlen=3000)
        self.agent_lock = asyncio.Lock()
        self.last_turn_wall = 0.0
        self.last_msg_ts = 0
        self._seen_text: dict[str, str] = {}
        self.llm_fail_since: float | None = None
        self.llm_fail_streak = 0
        self.backlog_since: float | None = None
        self.queue = AgentQueue(store) if agent is not None else None
        self.wake = asyncio.Event()
        self.budget_tier = lambda: 0

    def _stage(self, m: RawMessage, stage: str) -> None:
        if self.live:
            self.store.stage(m.key, stage, time.time(), m.edited_ts or m.ts, m.via)

    def _learn_track(self, track):
        try:
            self.learning.observe(track)
        except Exception:
            log.exception("online conformal update failed for track %s", track.id)

    def _remember(self, m: RawMessage) -> None:
        self.window.append(m)
        self.by_key[m.key] = m
        while self.window and m.ts - self.window[0].ts > WINDOW_S:
            old = self.window.popleft()
            self.by_key.pop(old.key, None)

    def _admit(self, m: RawMessage):
        f = self.filter.check(m.text, m.source)
        text = f.text if f.reason == "mixed_promo_stripped" else m.text
        prev = self._seen_text.get(m.key)
        if prev is None and self.live:
            row = self.store.q("SELECT text FROM messages WHERE source=? AND msg_id=?", m.source, m.msg_id)
            prev = row[0]["text"] if row else None
        if prev == text:
            return None
        edit_of = prev
        self._seen_text[m.key] = text
        if len(self._seen_text) > 20000:
            for k in list(self._seen_text)[:10000]:
                del self._seen_text[k]
        if not f.keep:
            self.store.save_message(m, False, f.reason, None, None)
            return None
        if f.reason == "mixed_promo_stripped":
            m.text = f.text
        self._remember(m)
        return self.rules.parse(m), f, edit_of

    async def process(self, m: RawMessage) -> None:
        self._stage(m, "received")
        a = self._admit(m)
        if a is None:
            return
        pr, f, edit_of = a
        if self.agent is not None:
            if self._agent_admit(m, pr, f):
                await self._agent_turn([Item(m, text_hash(m.text), f.reason, edit_of, False, 0, time.time())])
            return
        if self.llm_enabled and pr.kind not in (MessageKind.OFFICIAL_ALERT, MessageKind.JUNK):
            ctx = ParseContext(window=list(self.window)[-40:],
                               reply_target=self.by_key.get(f"{m.source}:{m.reply_to}") if m.reply_to else None)
            llm_pr, usage = await self.llm.parse(m, ctx)
            if usage:
                self._log_llm(m, usage, used=llm_pr is not None)
            if llm_pr is None:
                self.llm_fail_streak += 1
                self.llm_fail_since = self.llm_fail_since or time.time()
                log.warning("DeepSeek failed on %s: the message does not reach the map", m.key)
                self.store.save_message(m, True, f.reason, "llm_failed", None)
                self._stage(m, "parsed")
                return
            pr = llm_pr
            self.llm_fail_streak, self.llm_fail_since = 0, None
        self._stage(m, "parsed")
        age = time.time() - (m.edited_ts or m.ts) if self.live else 0
        self.store.save_message(m, True, f.reason, pr.kind.value, pr.parser)

        if pr.kind == MessageKind.OFFICIAL_ALERT and pr.official:
            self.store.save_official(m, pr.official)
            return

        touched = self.tracker.update(pr)
        self.map_dirty |= bool(touched)
        for t in touched:
            self._learn_track(t)
            self.store.save_track(t)
        for obs in pr.targets:
            tid = None
            for t in touched:
                if m.key in t.msg_keys:
                    tid = t.id
                    break
            self.store.save_observation(m, obs, tid)

        if self.delivery is not None and age <= STALE_ALERT_S:
            self.delivery.update(list(self.tracker.tracks.values()), m.ts, send_alerts=self.send_alerts)
        for t in (touched if age <= STALE_ALERT_S and self.delivery is None else []):
            d = self.alerts.evaluate(t, m.ts)
            if d is None:
                continue
            self.store.save_decision(d)
            if d.send and not self.send_alerts:
                self.store.save_sent(m.ts, "alert_shadow", t.id, None, d.text or "")
            elif d.send:
                chat_id = await self.sender.send(d.text or "")
                self.alert_msgs[t.id] = chat_id
                self.last_alert = (m.ts, t.id)
                self.store.save_sent(m.ts, "alert", t.id, chat_id, d.text or "")
        self._stage(m, "decided")

        last_alert = self.delivery.last_warning(m.ts) if self.delivery is not None else self.last_alert
        ev = self.explosions.update(pr, last_alert)
        if ev is not None and age > STALE_EXPLOSION_S:
            self._save_explosion(ev)
            ev = None
        if ev is not None:
            self._save_explosion(ev)
        if ev is not None:
            text = ev.text()
            if ev.id in self.explosion_msgs:
                await self.sender.edit(self.explosion_msgs[ev.id], text)
            else:
                reply = self.alert_msgs.get(ev.alert_track_id) if ev.alert_track_id else None
                chat_id = await self.sender.send(text, reply_to=reply, silent=True)
                self.explosion_msgs[ev.id] = chat_id
                self.store.save_sent(m.ts, "explosion", ev.id, chat_id, text)

    def _save_explosion(self, event) -> None:
        if self.delivery is not None and event.alert_track_id is None:
            last_alert = self.delivery.last_warning(event.ts)
            if last_alert is not None:
                event.alert_track_id, event.with_warning = last_alert[1], True
        self.store.save_explosion(event)
        if self.delivery is not None and self.send_alerts:
            self.delivery.confirmations.enqueue(event, self.filter.gaz)

    def _agent_admit(self, m: RawMessage, pr, f) -> bool:
        self.history.append(m)
        if pr.kind == MessageKind.OFFICIAL_ALERT and pr.official:
            self.store.save_message(m, True, f.reason, pr.kind.value, "rules")
            self.store.save_official(m, pr.official)
            return False
        if pr.kind == MessageKind.JUNK:
            self.store.save_message(m, False, "junk_rules", None, None)
            return False
        return True

    def enqueue(self, m: RawMessage) -> bool:
        self.store.stage(m.key, "enqueued", time.time(), m.edited_ts or m.ts, m.via)
        queued = False
        a = self._admit(m)
        if a is not None and self._agent_admit(m, a[0], a[1]):
            pr, f, edit_of = a
            assert self.queue is not None
            queued = self.queue.put(m, f.reason, edit_of, _city_first(pr))
            self.wake.set()
        self.store.commit()
        return queued

    def recover_queue(self) -> int:
        assert self.queue is not None
        items = self.queue.recover()
        for i in items:
            self._remember(i.m)
            self.history.append(i.m)
            self._seen_text[i.m.key] = i.m.text
        self.store.commit()
        if items:
            self.wake.set()
        return len(items)

    async def drain(self) -> None:
        streak = 0
        while True:
            r = await self.drain_step()
            if r is None or isinstance(r, float):
                self.wake.clear()
                try:
                    await asyncio.wait_for(self.wake.wait(), r)
                except TimeoutError:
                    pass
                continue
            streak = streak + 1 if r == "retry" else 0
            if streak:
                await asyncio.sleep(min(RETRY_MAX_S, RETRY_S * 2 ** (streak - 1)))

    def _city_mode(self, items: list[Item], now: int) -> bool:
        st = self.agent.state
        return any(i.city for i in items) or any(
            st.near_or_threat(t, now) or (track_dist_km(t) or 1e9) <= TICK_NEAR_KM for t in st.active(now))

    async def drain_step(self) -> str | float | None:
        assert self.queue is not None
        tier = self.budget_tier()
        if tier >= 2:
            w = self.queue.waiting()
            if w and not w["city"] and not self._city_mode([], int(time.time())) \
                    and time.time() - w["oldest"] < FAR_BATCH_S:
                return FAR_BATCH_S - (time.time() - w["oldest"])
        items = self.queue.take(QUEUE_BATCH)
        if not items:
            self.backlog_since = None
            return None
        self.backlog_since = self.queue.waiting_since()
        economy = 0 if self._city_mode(items, int(time.time())) else tier
        try:
            res = await self._agent_turn(items, economy)
        except Exception:
            log.exception("agent turn crashed on %s", ", ".join(i.m.key for i in items))
            res = None
        if res is not None and res.ok:
            self.queue.done(items, res.run_id)
            self.store.commit()
            return "ok"
        err = res.error if res is not None else "exception"
        transient = res is not None and (res.api_failed or (err or "").startswith("api:") or err == "deadline")
        for i in self.queue.failed(items, res.run_id if res else None, err, transient):
            log.warning("agent queue: gave up on %s after %d attempts (%s)", i.m.key, i.attempts + 1, err)
            self.store.save_message(i.m, True, i.reason, "agent_failed", err)
        self.store.commit()
        return "retry" if transient else "failed"

    async def _agent_turn(self, items: list[Item], economy: int = 0):
        new = [i.m for i in items]
        for i in items:
            if i.attempts == 0:
                self._stage(i.m, "received")
        last = max(new, key=lambda m: m.edited_ts or m.ts)
        now = int(time.time()) if self.live else (last.edited_ts or last.ts)
        fast = bool(self.backlog_since and time.time() - self.backlog_since > 30)
        history = [] if economy else list(self.history)
        have = {h.key for h in history}
        for m in new:
            parent = self._reply_parent(m)
            if parent is not None and parent.key not in have:
                history.insert(0, parent)
                have.add(parent.key)
        edits = {i.m.key: i.edit_of for i in items if i.edit_of}
        async with self.agent_lock:
            res = await self.agent.run_turn(new, now, list(self.window), history=history,
                                            last_alert=self.last_alert, fast=fast, edits=edits or None,
                                            max_rounds={1: 2, 2: 1}.get(economy))
            self.last_turn_wall, self.last_msg_ts = time.time(), max(self.last_msg_ts, *(m.ts for m in new))
            if res.ok and self.live:
                from .agent.persist import save

                save(self.store, self.agent.state, now)
        for m in new:
            self._stage(m, "parsed")
        if not res.ok:
            if res.api_failed:
                self.llm_fail_streak += 1
                self.llm_fail_since = self.llm_fail_since or time.time()
            log.warning("agent turn failed on %s: %s", ", ".join(m.key for m in new), res.error)
            for i in items:
                self.store.save_message(i.m, True, i.reason, "agent_failed", res.error)
            return res
        self.llm_fail_streak, self.llm_fail_since = 0, None
        self._flush_history(res.run_id, now, res.commit.touched)
        for i in items:
            self.store.save_message(i.m, True, i.reason, "agent", f"agent:{res.model}")
        age = time.time() - (last.edited_ts or last.ts) if self.live else 0
        await self._apply_commit(res.commit, last.ts, age)
        for m in new:
            self._stage(m, "decided")
        return res

    async def _apply_commit(self, c, ts: int, age: float) -> None:
        self.map_dirty |= c.changed
        for t in c.touched:
            self._learn_track(t)
            self.store.save_track(t)
        if self.delivery is not None and age <= STALE_ALERT_S:
            self.delivery.update(list(self.tracker.tracks.values()), ts, send_alerts=self.send_alerts)
        for t in (c.touched if age <= STALE_ALERT_S and self.delivery is None else []):
            if t.closed:
                continue
            d = self.alerts.evaluate(t, ts)
            if d is None:
                continue
            d.features["agent_proposed"] = any(p["track"] == t.id for p in c.proposals)
            self.store.save_decision(d)
            if d.send and not self.send_alerts:
                self.store.save_sent(ts, "alert_shadow", t.id, None, d.text or "")
            elif d.send:
                chat_id = await self.sender.send(d.text or "")
                self.alert_msgs[t.id] = chat_id
                self.last_alert = (ts, t.id)
                self.store.save_sent(ts, "alert", t.id, chat_id, d.text or "")
        for ev in c.explosions:
            self._save_explosion(ev)
            if age > STALE_EXPLOSION_S:
                continue
            text = ev.text()
            if ev.id in self.explosion_msgs:
                await self.sender.edit(self.explosion_msgs[ev.id], text)
            else:
                reply = self.alert_msgs.get(ev.alert_track_id) if ev.alert_track_id else None
                chat_id = await self.sender.send(text, reply_to=reply, silent=True)
                self.explosion_msgs[ev.id] = chat_id
                self.store.save_sent(ts, "explosion", ev.id, chat_id, text)

    async def agent_housekeeping(self, now: int | None = None) -> str | None:
        if self.agent is None:
            return None
        now = now or int(time.time())
        st = self.agent.state
        async with self.agent_lock:
            active = st.active(now)
            if st.journal:
                self._flush_history(None, now)
                if self.live:
                    from .agent.persist import save

                    save(self.store, st, now)
            due = st.due_reminders(now)
            near = [t for t in active if st.threatened(t) or (track_dist_km(t) or 1e9) <= TICK_NEAR_KM]
            fresh_boom = any(now - e.ts <= 30 * 60 for e in st.expl.events)
            reason = None
            if due:
                for n in due:
                    n.remind_at = None
                reason = "нагадування: " + "; ".join(n.text for n in due)
            elif (near or fresh_boom) and time.time() - self.last_turn_wall >= TICK_EVERY_S:
                reason = ("тік: перевір цілі біля міста — де вони зараз (est_now), чи ще є загроза місту (червона ціль, "
                          "що віддалилась, — no_city_threat), ETA, зниклі, вибухи; якщо змін немає — лише finish")
            if reason is None:
                if not active and self.agent.conv and now - self.last_msg_ts >= EPISODE_QUIET_S:
                    for n in st.notes.values():
                        n.done = True
                    self.agent.reset_session("кінець нальоту")
                    return "episode end"
                return None
            res = await self.agent.run_turn([], now, list(self.window), reason=reason, history=list(self.history),
                                            last_alert=self.last_alert, tick=True)
            self.last_turn_wall = time.time()
            if res.ok:
                if self.live:
                    from .agent.persist import save

                    save(self.store, st, now)
                self._flush_history(res.run_id, now, res.commit.touched)
                await self._apply_commit(res.commit, now, 0)
            self.store.commit()
            return reason.split(":")[0]

    def _flush_history(self, run_id: int | None, now: int, touched=()) -> None:
        st = self.agent.state
        for e in st.journal:
            if e["kind"] == "timeout" and e["track"] in st.tracks:
                self.store.save_track(st.tracks[e["track"]])
        track_history.flush(self.store, st, run_id, now, touched)

    def _reply_parent(self, m: RawMessage) -> RawMessage | None:
        if not m.reply_to:
            return None
        key = f"{m.source}:{m.reply_to}"
        if key in self.by_key:
            return self.by_key[key]
        for h in reversed(self.history):
            if h.key == key:
                return h
        row = self.store.q("SELECT source, msg_id, ts, edited_ts, reply_to, author, text FROM messages "
                           "WHERE source=? AND msg_id=?", m.source, m.reply_to)
        if not row or (m.ts - row[0]["ts"]) > 2 * 3600:
            return None
        r = row[0]
        return RawMessage(r["source"], r["msg_id"], r["ts"], r["text"] or "", reply_to=r["reply_to"],
                          edited_ts=r["edited_ts"], author=r["author"])

    def health_note(self, now: float | None = None) -> str | None:
        from datetime import datetime

        from .maprender import KYIV

        now = now or time.time()
        if self.llm_fail_since and self.llm_fail_streak >= 2:
            return f"ШІ не відповідає з {datetime.fromtimestamp(self.llm_fail_since, KYIV):%H:%M}"
        if self.backlog_since and now - self.backlog_since > BACKLOG_WARN_S:
            return f"розбір відстає на {max(1, round((now - self.backlog_since) / 60))} хв"
        return None

    def map_moving(self, now: int) -> bool:
        from .motion import estimate, pale

        gaz, tax = self.filter.gaz, self.filter.tax
        active = self.tracker.active(now)
        faded = {t.id for t in active if t.last and pale(t, now, tax, gaz)}
        changed, self._pale_ids = faded != self._pale_ids, faded
        return changed or any(estimate(t, now, tax, gaz) is not None for t in active)

    def map_png(self, now: int, view: str = "auto") -> tuple[bytes, str]:
        from .maprender import caption, render

        active = self.tracker.active(now)
        threat = self.agent.state.threat_ids(active) if self.agent is not None else self.alerts.threat_ids(active, now)
        note = self.health_note() if self.live else None
        alarm = self.agent.state.city_alarm(now) if self.agent is not None else None
        return (render(active, now, threat, view, self.filter.tax, degraded=note, city_alarm=bool(alarm)),
                caption(active, now, threat, self.filter.tax, degraded=note, city_alarm=alarm))

    def _log_llm(self, m: RawMessage, u, used: bool) -> None:
        from .analytics import call_cost

        self.store.save_llm_call(
            ts=m.ts, task="parse", provider=u.provider, model=u.model, prompt_version=getattr(self.llm, "prompt_version", "v0"), source=m.source,
            msg_key=m.key, in_uncached=u.in_uncached, in_cached=u.in_cached, out_tokens=u.out_tokens,
            cost_usd=call_cost(u.model, u.in_uncached, u.in_cached, u.out_tokens), latency_ms=u.latency_ms,
            ok=int(u.ok), retries=u.retries, used=int(used),
        )
