from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timedelta
from datetime import time as day_time
from typing import TypedDict

from .analytics import budget_exceeded, budget_share, budget_tier, cost_report, day_window, stats_report
from .bot import ADMIN_CMDS, MAP_VIEWS, Broadcast, CommandHandler, Photo, Sender, TelegramBot, map_keyboard, menu_keyboard
from .config import Settings
from .learning.harvest import KYIV
from .learning.job import run_daily
from .llm.base import make_llm
from .pipeline import Pipeline
from .sources.userbot import UserbotSource
from .store import Store
from .users import User, Users

log = logging.getLogger(__name__)


def next_learning_run(now):
    local = datetime.fromtimestamp(now, KYIV)
    scheduled = datetime.combine(local.date(), day_time(4), KYIV)
    if scheduled.timestamp() <= now:
        scheduled = datetime.combine(local.date() + timedelta(days=1), day_time(4), KYIV)
    return scheduled.timestamp()


def learn_database(path, now):
    store = Store(path)
    try:
        return run_daily(store, now)
    finally:
        store.db.close()


async def _daily_learning(pipe):
    due = next_learning_run(time.time())
    while True:
        delay = due - time.time()
        if delay > 0:
            await asyncio.sleep(min(60, delay))
            continue
        try:
            if pipe.delivery is not None:
                checked = await pipe.delivery.confirmations.recheck_with_later_passes(pipe.filter.gaz, time.time())
                log.info("sentinel re-checks: %d", checked)
        except Exception:
            log.exception("sentinel re-check failed")
        try:
            result = await asyncio.to_thread(learn_database, pipe.store.path, int(time.time()))
            log.info("daily learning: %s", result)
        except Exception:
            log.exception("daily learning failed")
        due = next_learning_run(time.time())


async def _health(pipe: Pipeline, bot: Sender, src: UserbotSource, s: Settings) -> None:
    warned: set[str] = set()
    while True:
        await asyncio.sleep(300)
        now = int(time.time())
        b = budget_exceeded(pipe.store, s.budget_daily_usd, s.budget_monthly_usd, now)
        tier = budget_tier(budget_share(pipe.store, s.budget_daily_usd, s.budget_monthly_usd, now))
        if b and "budget" not in warned:
            warned.add("budget")
            far = " Далекі від міста повідомлення ШІ розбирає пачками раз на 2 хв." if pipe.agent is not None else ""
            await bot.send(f"ℹ️ {b}.{far} Оцінка загрози місту працює далі.", silent=True)
        elif tier == 1 and pipe.agent is not None and "economy" not in warned:
            warned.add("economy")
            await bot.send("ℹ️ Витрачено понад 70% бюджету: далекі від міста цілі ШІ розбирає економніше. "
                           "Загрози місту економія не торкається.", silent=True)
        elif tier == 0:
            warned -= {"budget", "economy"}
        pipe.store.commit()


MAP_MIN_INTERVAL_S = 60
RESUME_MAX_GAP_S = 6 * 3600
MENU = [("map", "Карта області"), ("city", "Карта Чернігова"), ("stats", "Робота за добу"),
        ("cost", "Витрати за добу")]
WHY_MENU = ("why", "Звідки ціль на карті: /why T12")
AGENT_MENU = [("agentmap", "Карта агента (тест)"), ("why", "Звідки ціль на карті агента: /why T12")]
MENU_KEYBOARD_VERSION = 1
HOUSEKEEPING_S = 60
MODEL_WATCH_S = 300


async def _model_watch(pipe: Pipeline, bot: Sender, api_key: str) -> None:
    from .agent import drift

    while True:
        await asyncio.sleep(MODEL_WATCH_S)
        try:
            got = drift.new_fingerprint(pipe.store)
            if not got:
                continue
            old, new = got
            if old and not drift.marked(pipe.store, new, "model_note"):
                await bot.send(f"ℹ️ У DeepSeek нова модель (відбиток {old[:8]} → {new[:8]}), проганяю еталонні нальоти",
                               silent=True)
                drift.mark(pipe.store, new, "model_note")
            report = await drift.replay_and_compare(pipe.store, api_key, new)
            drift.mark(pipe.store, new, "model")
            if old:
                await bot.send("Еталонні нальоти на новій моделі:\n" + report, silent=True)
            else:
                log.info("model baseline %s:\n%s", new, report)
        except Exception:
            log.exception("model watch failed")


async def _agent_housekeeping(pipe: Pipeline) -> None:
    while True:
        await asyncio.sleep(HOUSEKEEPING_S)
        try:
            did = await pipe.agent_housekeeping()
            if did:
                log.info("agent housekeeping: %s", did)
        except Exception:
            log.exception("agent housekeeping failed")


FRAME_TTL_S = 10


class Frames:
    def __init__(self, pipe: Pipeline):
        self.pipe = pipe
        self.cache: dict[str, tuple[int, Photo, str]] = {}

    def get(self, view: str, now: int) -> tuple[Photo, str]:
        hit = self.cache.get(view)
        if hit is None or now - hit[0] >= FRAME_TTL_S:
            png, cap = self.pipe.map_png(now, view)
            hit = self.cache[view] = (now, Photo(png), cap)
        return hit[1], hit[2]

    def clear(self) -> None:
        self.cache.clear()


async def show_map(pipe: Pipeline, bot: TelegramBot, users: Users, frames: Frames, u: User, view: str) -> None:
    now = int(time.time())
    photo, cap = frames.get(view, now)
    new = await bot.send_photo(photo, cap, silent=True, markup=map_keyboard(view), chat=u.chat_id)
    if new is None:
        return
    old = _board_id(users, u)
    users.update(u.chat_id, msg_id=new, view=view, had_targets=bool(pipe.tracker.active(now)))
    if old is not None and old != new:
        await bot.delete(old, chat=u.chat_id)


async def map_button(bot: TelegramBot, users: Users, frames: Frames, data: str, msg_id: int, u: User) -> None:
    kind, _, view = data.partition(":")
    if kind != "map" or view not in MAP_VIEWS:
        return
    if msg_id == _board_id(users, u):
        users.update(u.chat_id, view=view)
    photo, cap = frames.get(view, int(time.time()))
    await bot.edit_photo(msg_id, photo, cap, map_keyboard(view), chat=u.chat_id)


def _board_id(users: Users, u: User) -> int | None:
    cur = users.get(u.chat_id)
    return cur.msg_id if cur else None


async def _board(bot: TelegramBot, users: Users, frames: Frames, u: User, active: bool, dirty: bool,
                 now: int) -> bool:
    new_raid = active and (not u.had_targets or u.msg_id is None)
    if not (new_raid or (dirty and u.had_targets) or (u.had_targets and not active)):
        return True
    if new_raid:
        photo, cap = frames.get("auto", now)
        new = await bot.send_photo(photo, cap, silent=True, markup=map_keyboard("auto"), chat=u.chat_id)
        if new is None:
            return False
        old = _board_id(users, u)
        users.update(u.chat_id, msg_id=new, view="auto", had_targets=active)
        if old is not None and old != new:
            await bot.delete(old, chat=u.chat_id)
        return True
    if u.msg_id is not None:
        photo, cap = frames.get(u.view, now)
        await bot.edit_photo(u.msg_id, photo, cap, map_keyboard(u.view), chat=u.chat_id)
    users.update(u.chat_id, had_targets=active)
    return True


async def _live_map(pipe: Pipeline, bot: TelegramBot, users: Users, frames: Frames, notes: Sender | None = None) -> None:
    notes = notes or Broadcast(bot, users, admins=True)
    note_msg, last_note = None, None
    while True:
        await asyncio.sleep(MAP_MIN_INTERVAL_S)
        try:
            now = int(time.time())
            note = pipe.health_note()
            if note != last_note:
                text = f"⚠️ {note}: карта не обновляется" if note else "✅ Разбор снова работает"
                if note_msg is None:
                    note_msg = await notes.send(text, silent=True)
                else:
                    await notes.edit(note_msg, text)
                if not note:
                    note_msg = None
                pipe.map_dirty = True
                last_note = note
            active = bool(pipe.tracker.active(now))
            moving = getattr(pipe, "map_moving", None)
            dirty, pipe.map_dirty = pipe.map_dirty or (active and bool(moving and moving(now))), False
            frames.clear()
            for u in users.active():
                if not await _board(bot, users, frames, u, active, dirty, now) and _still_active(users, u):
                    pipe.map_dirty = True
        except Exception:
            log.exception("live map update failed")


def _still_active(users: Users, u: User) -> bool:
    cur = users.get(u.chat_id)
    return bool(cur and cur.active)


MENU_SYNC_S = 10


def menu_tag(u: User) -> str:
    return f"{u.role}:{MENU_KEYBOARD_VERSION}"


async def send_menu(bot: TelegramBot, users: Users, menus: dict[bool, list], u: User, text: str) -> None:
    await bot.set_commands(menus[u.admin], chat=u.chat_id)
    if await bot.send(text, silent=True, markup=menu_keyboard(u.admin), chat=u.chat_id):
        users.update(u.chat_id, menu=menu_tag(u))


async def _menu_sync(bot: TelegramBot, users: Users, menus: dict[bool, list]) -> None:
    while True:
        await asyncio.sleep(MENU_SYNC_S)
        try:
            for u in users.active():
                if u.menu != menu_tag(u):
                    await send_menu(bot, users, menus, u, "Меню обновлено 👇")
        except Exception:
            log.exception("menu sync failed")


class BudgetCache(TypedDict):
    tier: int
    at: float


async def run_live(s: Settings) -> int:
    missing = [k for k, v in {"TG_API_ID": s.tg_api_id, "TG_API_HASH": s.tg_api_hash, "BOT_TOKEN": s.bot_token,
                              "BOT_CHAT_ID": s.bot_chat_id,
                              "DEEPSEEK_API_KEY": s.deepseek_api_key or not s.agent_enabled}.items() if not v]
    if missing or not s.sources:
        log.error("missing settings: %s%s (see .env.example)", ", ".join(missing), " SOURCES" if not s.sources else "")
        return 2
    assert s.bot_token is not None and s.bot_chat_id is not None
    assert s.tg_api_id is not None and s.tg_api_hash is not None
    bot = TelegramBot(s.bot_token, s.bot_chat_id)
    out = Broadcast(bot)

    def agent_pipeline(sender, send_alerts: bool, what: str) -> Pipeline:
        from .agent import make_agent
        from .agent.persist import restore

        astore = Store(s.agent_db_path)
        assert s.deepseek_api_key is not None
        agent = make_agent(astore, s.deepseek_api_key)
        log.info("%s: state %s", what, "restored" if restore(astore, agent.state) else "new")
        p = Pipeline(astore, sender, live=True, send_alerts=send_alerts, agent=agent)
        n = p.recover_queue()
        if n:
            log.info("%s: %d queued messages from before the restart", what, n)
        return p

    def tier_of(store: Store):
        cache: BudgetCache = {"tier": 0, "at": 0.0}

        def tier() -> int:
            if time.time() - cache["at"] > 60:
                cache["tier"] = budget_tier(budget_share(store, s.budget_daily_usd, s.budget_monthly_usd))
                cache["at"] = time.time()
            return cache["tier"]
        return tier

    agent_pipe = None
    if s.agent_enabled:
        pipe = agent_pipe = agent_pipeline(out, s.alerts_enabled, "agent")
        store = pipe.store
        pipe.budget_tier = tier_of(store)
    else:
        store = Store(s.db_path)
        pipe = Pipeline(store, out, llm=make_llm(s.llm_provider, api_key=s.deepseek_api_key), live=True,
                        send_alerts=s.alerts_enabled)
        if s.agent_shadow and s.deepseek_api_key:
            from .bot import SilentSender

            agent_pipe = agent_pipeline(SilentSender(), False, "agent shadow")
    queue: asyncio.Queue = asyncio.Queue()

    async def on_message(m):
        if s.agent_enabled:
            try:
                pipe.enqueue(m)
            except Exception:
                log.exception("agent enqueue failed on %s", m.key)
            return
        t = time.time()
        store.stage(m.key, "enqueued", t, m.edited_ts or m.ts, m.via)
        await queue.put((t, m))
        if agent_pipe is not None:
            from dataclasses import replace

            try:
                agent_pipe.enqueue(replace(m))
            except Exception:
                log.exception("agent enqueue failed on %s", m.key)

    async def worker():
        while True:
            t_enq, m = await queue.get()
            pipe.backlog_since = t_enq
            try:
                await pipe.process(m)
                store.commit()
            except Exception:
                log.exception("pipeline failed on %s", m.key)
            finally:
                pipe.backlog_since = None if queue.empty() else pipe.backlog_since

    resume = {r["source"]: r["mid"] for r in store.q(
        "SELECT source, MAX(msg_id) mid, MAX(ts) t FROM messages GROUP BY source")
        if r["t"] and time.time() - r["t"] <= RESUME_MAX_GAP_S}
    src = UserbotSource(s.tg_api_id, s.tg_api_hash, s.tg_session, s.sources, on_message, s.tg_session_string,
                        resume=resume)
    users = Users(store, s.bot_chat_id)
    out.users, bot.on_forbidden = users, users.deactivate
    from .feed import ZoneFeed, serve
    from .targeting import TargetedDelivery

    feed = ZoneFeed() if s.feed_port is not None else None
    if feed is not None:
        assert s.feed_port is not None
        serve(feed, s.feed_host, s.feed_port)
    pipe.delivery = TargetedDelivery(users, bot, now=time.time, feed=feed)
    notes = Broadcast(bot, users, admins=True)
    frames = Frames(pipe)
    admin = users.get(s.bot_chat_id)
    assert admin is not None
    if admin.menu is None and store.get_kv("menu_keyboard") == MENU_KEYBOARD_VERSION:
        users.update(s.bot_chat_id, menu=menu_tag(admin))

    async def start(_: str, u: User) -> None:
        await send_menu(bot, users, menus, u, "Карта загроз Чернігівської області. Жива карта прийде сама, коли "
                        "в області з'являться цілі.\nМеню — кнопки внизу 👇")
        if pipe.tracker.active(int(time.time())):
            await show_map(pipe, bot, users, frames, u, "auto")

    menus: dict[bool, list] = {}
    handlers: dict[str, CommandHandler] = {
        "/start": start,
        "/stats": lambda _, u: stats_report(store, day_window()),
        "/cost": lambda _, u: cost_report(store, day_window()),
        "/map": lambda _, u: show_map(pipe, bot, users, frames, u, "oblast"),
        "/city": lambda _, u: show_map(pipe, bot, users, frames, u, "city"),
    }

    tasks = [src.run(), _health(pipe, notes, src, s), _live_map(pipe, bot, users, frames, notes),
             pipe.delivery.queue.run(), _daily_learning(pipe),
             pipe.delivery.watch(pipe.tracker, send_alerts=s.alerts_enabled)]
    menu = list(MENU)
    menu.append(("settings", "Чутливість і тихі години"))
    if not s.agent_enabled:
        tasks.append(worker())
    if agent_pipe is not None:
        assert s.deepseek_api_key is not None
        from .agent.why import why_report

        handlers["/why"] = lambda arg, u: why_report(agent_pipe.store, agent_pipe.agent.state, arg)
        tasks += [agent_pipe.drain(), _agent_housekeeping(agent_pipe), _model_watch(agent_pipe, notes, s.deepseek_api_key)]
        if s.agent_enabled:
            menu.append(WHY_MENU)
        else:
            handlers["/agentmap"] = lambda _, u: agent_pipe.map_png(int(time.time()))
            menu += AGENT_MENU
    menus.update({True: menu, False: [c for c in menu if "/" + c[0] not in ADMIN_CMDS]})

    async def fallback(u: User) -> None:
        await send_menu(bot, users, menus, u, "Меню — кнопки внизу 👇")

    async def on_button(data: str, msg_id: int, u: User) -> None:
        await map_button(bot, users, frames, data, msg_id, u)
    tasks += [bot.poll_commands(handlers, users, on_button=on_button, fallback=fallback),
              _menu_sync(bot, users, menus)]
    await bot.set_commands(menus[False])
    for a in users.admins():
        await bot.set_commands(menus[True], chat=a.chat_id)
    await asyncio.gather(*tasks)
    return 0
