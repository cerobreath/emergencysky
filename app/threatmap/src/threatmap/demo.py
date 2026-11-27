from __future__ import annotations

import argparse
import asyncio
import math
import os
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .backtest import EXPORTS
from .bot import RecordingSender, SilentSender, TelegramBot
from .config import ROOT
from .delivery import DeliveryQueue, RateLimiter
from .pipeline import Pipeline
from .risk import KYIV
from .sources.export import merge_streams, read_export
from .store import Store
from .targeting import TargetedDelivery
from .users import Users


def parse_subscriber(value: str) -> tuple[float, float, str]:
    try:
        latitude, longitude, tier = value.split(",")
        latitude, longitude = float(latitude), float(longitude)
        if not math.isfinite(latitude) or not -90 <= latitude <= 90 or not math.isfinite(longitude) or not -180 <= longitude <= 180:
            raise ValueError("invalid coordinates")
        if tier not in ("sensitive", "standard", "direct"):
            raise ValueError("invalid sensitivity")
        return latitude, longitude, tier
    except ValueError as error:
        raise argparse.ArgumentTypeError("expected latitude,longitude,sensitive|standard|direct") from error


def kyiv_timestamp(value: str) -> int:
    parsed = datetime.fromisoformat(value)
    return int((parsed.replace(tzinfo=KYIV) if parsed.tzinfo is None else parsed).timestamp())


@dataclass
class DemoResult:
    messages: int
    sender: object
    store: Store
    pipeline: Pipeline


async def replay(start: str, end: str, speed: float = 10, fake_subscribers=(), exports: Path | None = None,
                 store: Store | None = None, sender=None, clock=time.monotonic, sleep=asyncio.sleep,
                 on_delivery=None) -> DemoResult:
    if not math.isfinite(speed) or speed <= 0:
        raise ValueError("demo speed must be finite and positive")
    first, last = kyiv_timestamp(start), kyiv_timestamp(end)
    if last <= first:
        raise ValueError("demo end must be after start")
    exports = Path(exports or ROOT / "kb/data-samples/exports")
    paths = [(key, exports / directory / "result.json") for key, directory in EXPORTS.items()]
    streams = [read_export(path, key) for key, path in paths if path.exists()]
    if not streams:
        raise ValueError("no Telegram exports found")
    messages = [message for message in merge_streams(*streams) if first <= message.ts <= last]
    store = store or Store(":memory:")
    users = Users(store, 0)
    for number, (latitude, longitude, tier) in enumerate(fake_subscribers, 1):
        chat = -number
        while users.get(chat) is not None:
            chat -= len(fake_subscribers) + 1
        users.join(chat)
        users.set_location(chat, latitude, longitude)
        users.update(chat, sensitivity=tier)
    sender = sender or RecordingSender(on_delivery=on_delivery)
    limiter = sender.limiter if isinstance(sender, TelegramBot) else RateLimiter(clock, sleep)
    queue = DeliveryQueue(limiter, transport_limited=isinstance(sender, TelegramBot))
    delivery = TargetedDelivery(users, sender, queue=queue)
    pipeline = Pipeline(store, SilentSender(), delivery=delivery)
    beginning = clock()
    index = 0
    tick = first
    while tick <= last:
        wait = beginning + (tick - first) / speed - clock()
        if wait > 0:
            await sleep(wait)
        while index < len(messages) and messages[index].ts <= tick:
            await pipeline.process(messages[index])
            index += 1
        delivery.update(list(pipeline.tracker.tracks.values()), tick)
        await queue.drain()
        store.commit()
        if tick == last:
            break
        tick = min(last, tick + 1)
    return DemoResult(len(messages), sender, store, pipeline)


def cmd_demo(options) -> int:
    token = os.environ.get("BOT_TOKEN")
    if token and options.fake_subscriber:
        raise ValueError("fake subscribers require an offline demo with BOT_TOKEN unset")
    database = options.db or (os.environ.get("DB_PATH", str(ROOT / "var/threatmap.sqlite3")) if token else ":memory:")
    store = Store(database)
    labels = {}

    def show(action, chat, text):
        labels.setdefault(chat, len(labels) + 1)
        print(f"[subscriber {labels[chat]} · {action}]\n{text}\n", flush=True)

    async def run():
        sender = TelegramBot(token, "0") if token else RecordingSender(on_delivery=show)
        try:
            return await replay(options.start, options.end, options.speed, options.fake_subscriber,
                                Path(options.exports), store, sender)
        finally:
            if isinstance(sender, TelegramBot):
                await sender.close()

    try:
        result = asyncio.run(run())
        deliveries = store.q("SELECT COUNT(*) AS n, COALESCE(SUM(revision - 1), 0) AS edits FROM subscriber_deliveries")[0]
        print(f"Demo: {result.messages} source messages; {deliveries['n']} warnings; {deliveries['edits']} edits.")
        return 0
    finally:
        store.db.close()
